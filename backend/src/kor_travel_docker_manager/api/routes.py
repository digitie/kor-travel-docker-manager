import asyncio
import logging
from typing import Annotated, Any
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field, field_validator

from kor_travel_docker_manager.api.roles import (
    require_admin_role,
    require_operator,
    require_viewer,
)
from kor_travel_docker_manager.services.auth_service import (
    AdminSessionContext,
    record_login_audit_event,
)
from kor_travel_docker_manager.services.c6c_deployment import DeploymentContractError
from kor_travel_docker_manager.services.compose_service import (
    compose_service,
    get_env_path,
)
from kor_travel_docker_manager.services.deployment_readiness import (
    read_deployment_readiness,
)
from kor_travel_docker_manager.services.disk_usage import read_disk_usage
from kor_travel_docker_manager.services.docker_service import (
    ContainerConfigValidationError,
    docker_service,
    is_dagster_control_target,
)
from kor_travel_docker_manager.services.job_runner import (
    JobConflictError,
    JobNotFoundError,
    job_runner,
)
from kor_travel_docker_manager.services.metrics_service import metrics_service
from kor_travel_docker_manager.services.offbox_backup_sync import (
    OffboxSyncError,
    offbox_sync_is_configured,
    read_offbox_sync_status,
)
from kor_travel_docker_manager.services.pinned_rebuild_preflight import (
    read_pinned_rebuild_preflight,
)
from kor_travel_docker_manager.services.pinned_runtime_release import (
    RuntimeSourceRole,
)
from kor_travel_docker_manager.services.plane_watchdog import plane_watchdog
from kor_travel_docker_manager.services.registry import list_targets
from kor_travel_docker_manager.services.runtime_pin_registry import (
    read_published_runtime_pins,
)
from kor_travel_docker_manager.services.runtime_pin_request import (
    RuntimePinRequest,
    RuntimePinRequestError,
    clear_runtime_pin_request,
    prospective_pinset_sha256,
    read_runtime_pin_request,
    runtime_pin_request_path,
    utc_timestamp,
    write_runtime_pin_request,
)
from kor_travel_docker_manager.services.secret_scrub import scrub_failure_structure
from kor_travel_docker_manager.services.source_status import collect_source_status
from kor_travel_docker_manager.services.standalone_backup import (
    BACKUP_ROLES,
    StandaloneBackupError,
    create_standalone_backup,
    list_standalone_backups_for_display,
    require_local_backup_role,
    ui_backup_owner_conflict,
)
from kor_travel_docker_manager.services.status_snapshot import StatusSnapshotUnavailableError

logger = logging.getLogger(__name__)

# 모든 경로는 세션 + viewer 이상이다. 운영 조작은 operator, 설정 변경·초기화는 admin(`api/roles.py`).
router = APIRouter(dependencies=[Depends(require_viewer)])


class ActionRequest(BaseModel):
    action: str = Field(..., description="Action to perform: 'start', 'stop', or 'restart'")


class EnsureTargetRequest(BaseModel):
    build: bool = Field(False, description="Run docker compose up with --build")
    recreate: bool = Field(False, description="Run docker compose up with --force-recreate")


class ContainerConfigUpdate(BaseModel):
    ports: list[Any] = Field(..., description="Compose ports list, e.g. ['5432:5432']")
    env: dict[str, Any] = Field(..., description="Compose environment variables dict")
    volumes: list[Any] = Field(
        ...,
        description=(
            "Immutable Compose volumes list; callers must echo the current exact value"
        ),
    )
    networks: list[str] = Field(..., description="Compose networks list, e.g. ['default']")


class BackupCreateRequest(BaseModel):
    # geo 실측 소요가 879초~22분이고 기본 상한이 4시간이다. 24시간을 넘기면 job이
    # 재기동에 걸릴 확률이 사실상 1이라 상한을 둔다.
    timeout_seconds: int = Field(default=14_400, ge=60, le=86_400)


class RuntimePinRotationRequestBody(BaseModel):
    """UI가 남기는 회전 **요청** 본문. 이 값이 pin이 되지는 않는다."""

    # GM-18: 정본은 pinned_runtime_release.RuntimeSourceRole이다 — 여기서
    # Literal["map", "pinvi"]를 다시 적으면 그 타입과 독립적으로 어긋날 수 있다.
    role: RuntimeSourceRole
    revision: str = Field(..., min_length=40, max_length=40, pattern=r"^[0-9a-f]{40}$")
    reason: str = Field(..., min_length=1, max_length=500)

    @field_validator("reason")
    @classmethod
    def _single_line(cls, value: str) -> str:
        # runtime_pin_request._require_text와 같은 규칙이어야 한다 — 여기서 통과시킨
        # 값을 CLI가 읽지 못하면 요청은 영원히 적용되지 않는다.
        text = value.strip()
        if not text:
            raise ValueError("reason must not be empty")
        if any(character in text for character in ("\n", "\r", "\x00")):
            raise ValueError("reason must be a single line")
        return text


def _config_failure_detail(result: dict[str, Any]) -> Any:
    detail = {
        "message": result.get("error"),
        "restoration": result.get("restoration"),
    }
    for field in ("command", "returncode", "stdout", "stderr"):
        if field in result:
            detail[field] = result.get(field)
    # compose 출력과 명령은 보간된 값을 담을 수 있다 — 구조째 비밀만 가린다(ADR-51 잃는 보장 G).
    return scrub_failure_structure(detail, get_env_path())


@router.get("/targets")
def get_targets():
    """Retrieve application-oriented infrastructure targets for UI and CLI parity."""
    return list_targets()


@router.get("/backups")
def get_backups(role: str | None = Query(default=None)):
    """The durable record of what backups actually exist on disk.

    Creation now has its own route (`POST /backups/{role}`); `gc` and restore stay
    CLI-only. `ktdctl db-backup restore-plan` *judges* whether a backup could be
    restored, and `ktdctl db-backup rehearse-restore` actually restores it into a
    throwaway scratch database on the same instance to prove it — but restoring
    over the real application database itself is still unimplemented by design
    (deferred pending a writer stop/start procedure). This listing is the
    authority: job records are process-local and vanish on restart, manifests do
    not.

    GM-13: a single corrupt/malformed/wrong-role manifest no longer erases this
    whole listing with a 409 — it degrades to one `{"state": "unreadable", ...}`
    row and every other manifest still renders. Only a role's backup directory
    itself being unreadable (e.g. a permission problem) is fail-close (503) —
    that is a storage-layer problem, not a single bad file."""
    roles = BACKUP_ROLES if role is None else (role,)
    if role is not None and role not in BACKUP_ROLES:
        raise HTTPException(status_code=400, detail=f"unknown backup role: {role}")
    backups: list[dict[str, Any]] = []
    for backup_role in roles:
        try:
            backups.extend(list_standalone_backups_for_display(backup_role))
        except StandaloneBackupError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
    # GM-13 리뷰: "unreadable" 행은 created_at_unix가 없다 — 기본값을 0으로 두면
    # 실제 시각(항상 훨씬 큰 unix timestamp)보다 앞으로 밀려나 role을 섞어 볼 때
    # 손상된 항목들이 실제 발생 시점과 무관하게 응답 맨 앞에 뭉친다. +inf를 써서
    # 항상 맨 뒤로 보낸다(정렬 키로만 쓰이고 응답 JSON에는 들어가지 않는다).
    backups.sort(key=lambda item: item.get("created_at_unix", float("inf")))
    # GM-18: role 목록의 정본은 이 모듈이 이미 파생하는 BACKUP_ROLES 하나다 — 프론트가
    # select/생성 버튼 목록을 별도로 하드코딩하지 않고 여기서 파생하도록 함께 싣는다.
    # `role` 필터 유무와 무관하게 항상 전체 canonical 목록을 싣는다(필터링된 응답이라도
    # "무엇을 고를 수 있는가"는 바뀌지 않는다).
    return {"backups": backups, "roles": list(BACKUP_ROLES)}


@router.get("/backups/offbox-sync-status")
def get_offbox_sync_status() -> dict[str, Any]:
    """Last `ktdctl offbox-sync run` result, if any (GM-08). Read-only, CLI-only trigger.

    `status: None` with `configured: False` means nobody has set `KTDM_OFFBOX_HOST`
    — an intentionally-unused feature, not a problem. `status: None` with
    `configured: True` means the env is set but `offbox-sync run` has never
    actually executed (no cron/systemd timer wires this — that step is still
    manual) — the dashboard should tell these two apart instead of showing the
    same neutral message for both. A half-set env (host without user/remote_root)
    is a misconfiguration, not a 500 — `offbox_sync_is_configured` can raise for
    exactly that, so this route treats "misconfigured" the same as "not configured"
    rather than crashing a read-only status check the operator didn't cause."""

    try:
        configured = offbox_sync_is_configured()
    except OffboxSyncError:
        configured = False
    return {"status": read_offbox_sync_status(), "configured": configured}


@router.post("/backups/{role}", status_code=202)
async def post_backup(
    role: str,
    payload: BackupCreateRequest,
    request: Request,
    session: Annotated[AdminSessionContext, Depends(require_operator)],
) -> dict[str, Any]:
    """Start a standalone dump asynchronously and return 202 + a job id.

    A `def` handler runs in the threadpool where there is no running loop, so this one
    must be `async def` — `asyncio.create_task` inside the runner would raise otherwise.
    That means any *synchronous* call made directly in this body runs on the event
    loop itself, not a worker thread — the audit write below is pushed to a thread
    (`asyncio.to_thread`) so a slow/contended SQLite write here cannot stall every
    other request and WebSocket the loop is serving (GM-14).

    Only the *start* is audited. The job finishes in a worker thread with no `Request`
    object, and the audit helper needs one. Completion is observable through
    `GET /backups/{role}/jobs/{job_id}`, the runner's log line, and — the durable record
    — the manifest that `GET /backups` lists.

    The audit write happens *after* the job is already submitted and running — if it
    fails, the backup itself is unaffected, so this does not fail the request (GM-14):
    a 500 here would make the caller think the backup never started when it already
    has.

    Without `KTDM_BACKUP_SHARED_GROUP`, a backup this process writes is private to its
    uid. When another account (the cron user) owns the role directory — or its parent,
    before the first backup — that write breaks the account's periodic backup, so the
    request is refused with 409 before any job starts (`ui_backup_owner_conflict`)."""
    if role not in BACKUP_ROLES:
        raise HTTPException(status_code=400, detail=f"unknown backup role: {role}")
    try:
        # 실제 host 식별은 subprocess를 포함할 수 있어 event loop 밖에서 확인한다.
        await asyncio.to_thread(require_local_backup_role, role)
    except StandaloneBackupError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    owner_conflict = ui_backup_owner_conflict(role)
    if owner_conflict is not None:
        raise HTTPException(status_code=409, detail=owner_conflict)

    timeout_seconds = payload.timeout_seconds

    def run() -> dict[str, Any]:
        return create_standalone_backup(role, timeout=timeout_seconds).to_json()

    try:
        record = await job_runner.submit(kind="db_backup_create", key=role, run=run)
    except JobConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc

    result = record.to_json()
    try:
        await asyncio.to_thread(
            record_login_audit_event,
            request,
            event_type="backup",
            outcome="succeeded",
            attempted_username=session.username,
            reason="db_backup_create_started",
            session_id_hash=session.session_id_hash,
            detail={
                "role": role,
                "job_id": record.job_id,
                "timeout_seconds": timeout_seconds,
            },
        )
    except Exception:
        logger.critical(
            "db_backup_create audit event failed to record (role=%s, job_id=%s) — "
            "the backup itself started successfully and is unaffected",
            role,
            record.job_id,
            exc_info=True,
        )
        result["audit_warning"] = "backup started, but the audit log entry failed to record"
    return result


@router.get("/backups/{role}/jobs")
async def get_latest_backup_job(role: str) -> dict[str, Any]:
    """Page reloads lose the job id; this lets the panel re-attach to a running job."""
    if role not in BACKUP_ROLES:
        raise HTTPException(status_code=400, detail=f"unknown backup role: {role}")
    record = job_runner.latest(kind="db_backup_create", key=role)
    return {"job": None if record is None else record.to_json()}


@router.get("/backups/{role}/jobs/{job_id}")
async def get_backup_job(role: str, job_id: str) -> dict[str, Any]:
    if role not in BACKUP_ROLES:
        raise HTTPException(status_code=400, detail=f"unknown backup role: {role}")
    try:
        return job_runner.get(job_id, kind="db_backup_create", key=role).to_json()
    except JobNotFoundError as exc:
        raise HTTPException(status_code=404, detail="BACKUP_JOB_NOT_FOUND") from exc


@router.get("/runtime-pins")
def get_runtime_pins():
    """Read-only view of the Map/PinVi runtime pin registry.

    Rotation stays root-only via `ktdctl pin rotate` — the API process cannot write
    the registry, and that boundary is the cheapest safety we have. When the
    published copy is missing or malformed the payload says `unknown` instead of
    guessing a value."""
    payload = read_published_runtime_pins()
    # degraded/stale은 값이 있으므로 그대로 보여주되 상태를 그대로 전달한다.
    # unknown만 값 자체가 없다.
    if payload.get("status") == "unknown":
        return {
            "status": payload.get("status", "unknown"),
            "source": payload.get("source"),
            "detail": payload.get("detail"),
            "pins": None,
            # 요청 파일의 가독성은 registry의 가독성과 무관하다. 여기서 None으로
            # 잘라 버리면 대기 중인 요청이 화면에서 사라지고, id를 볼 수 없으니
            # 취소도 못 하게 된다 — 정작 그 상태에서 가장 필요한 정보다.
            "pending_request": _pending_request_payload(current_pinset=None),
        }
    blocked = payload.get("blocked_pinsets", [])
    pinset_sha256 = payload.get("pinset_sha256")
    # Only entries without a phase count. Since ADR-51 such an entry no longer stops
    # rebuild-pinned — the deploy records it as a warning — but it still asks for a root
    # `pin verify`. A phase-scoped entry recorded a block on one journal resume state;
    # journal resume is gone, so it is audit history only.
    current_is_blocked = any(
        entry.get("pinset_sha256") == pinset_sha256 and entry.get("phase") is None
        for entry in blocked
    )
    return {
        "status": payload.get("status", "ok"),
        "source": payload.get("source"),
        "published_at": payload.get("published_at"),
        "pins": {
            "release_version": payload.get("release_version"),
            "pinset_sha256": pinset_sha256,
            "sources": payload.get("sources", []),
            "rotated_at": payload.get("rotated_at"),
            "rotated_by": payload.get("rotated_by"),
            "reason": payload.get("reason"),
        },
        "lifecycle": {
            "current_pinset_is_blocked": current_is_blocked,
            "blocked_pinsets": blocked,
            "history": payload.get("history", []),
        },
        "pending_request": _pending_request_payload(current_pinset=pinset_sha256),
        "summary": _runtime_pin_summary(
            status=payload.get("status", "ok"),
            current_is_blocked=current_is_blocked,
            rotated_at=payload.get("rotated_at"),
        ),
    }


def _pending_request_payload(*, current_pinset: str | None) -> dict[str, Any] | None:
    """UI가 남긴 대기 요청. 읽지 못하면 값을 지어내지 않고 그 사실을 말한다."""

    try:
        request = read_runtime_pin_request()
    except RuntimePinRequestError as exc:
        return {"status": "unreadable", "detail": str(exc)}
    if request is None:
        return None
    # base가 어긋난 요청을 'pending'이라 부르지 않는다 — apply-pending이 반드시 거부할
    # 요청을 UI가 적용 가능한 것처럼 보여주면 안 된다.
    stale = current_pinset is not None and request.base_pinset_sha256 != current_pinset
    return {
        "status": "stale" if stale else "pending",
        "request_id": request.request_id,
        "role": request.role,
        "revision": request.revision,
        "reason": request.reason,
        "requested_by": request.requested_by,
        "requested_at": request.requested_at,
        "base_pinset_sha256": request.base_pinset_sha256,
        "prospective_pinset_sha256": request.prospective_pinset_sha256,
    }


def _runtime_pin_summary(
    *,
    status: str,
    current_is_blocked: bool,
    rotated_at: str | None,
) -> dict[str, str]:
    """Plain-language status for operators who do not read digests."""
    if status != "ok":
        return {
            "state": "unverified",
            "text": (
                "표시된 값이 이 호스트의 최신 고정 값이 아닐 수 있습니다. "
                "SSH에서 확인이 필요합니다."
            ),
            "next_action": "sudo -n backend/.venv/bin/ktdctl pin verify",
        }
    if current_is_blocked:
        return {
            "state": "action_required",
            "text": (
                "현재 고정된 pinset에는 legacy terminal 기록이 있습니다. 현재 trusted "
                "execution의 실행 가능 여부를 root 검증으로 확인해야 합니다."
            ),
            "next_action": "sudo -n backend/.venv/bin/ktdctl pin verify",
        }
    return {
        "state": "ok",
        "text": f"고정된 pinset이 정상 등록돼 있습니다. 마지막 회전: {rotated_at or '알 수 없음'}",
        "next_action": "",
    }


@router.get("/source-status")
def get_source_status(refresh: bool = Query(default=False)):
    """Read-only deployment provenance card (design P3/P4).

    Observation only — git and docker are invoked read-only and nothing is written.
    A collection failure degrades that one row to `확인할 수 없습니다`, so this
    handler has no try/except: the service is total by contract.

    `refresh=true` bypasses the TTL cache. That still spawns no mutation, so there
    is no audit row; the durable-audit pattern belongs to mutations."""
    return collect_source_status(force_refresh=refresh)


@router.get("/pinned-rebuild/preflight")
def get_pinned_rebuild_preflight(refresh: bool = Query(default=False)):
    """Read-only "can a pinned rebuild start right now?" verdict (KUM-M14 / design Q5).

    Deliberately **not** a rebuild trigger. `rebuild-pinned` requires root and redeploys
    the whole pinned pair (with `--restart` it also recreates three databases); letting
    one HTTP request start that removes a boundary rather than adding convenience. This
    route judges, and the operator executes over SSH with the command the payload carries.

    Observation only — no mutation, so no audit row."""
    return read_pinned_rebuild_preflight(force_refresh=refresh)


@router.get("/system/disk-usage")
def get_disk_usage(refresh: bool = Query(default=False)):
    """Read-only Docker disk usage (design P8b).

    "디스크 참"이 비전문 관리자가 이 시스템을 죽이는 가장 그럴듯한 경로인데, 지금까지
    어느 화면도 그것을 보여 주지 않았다. 관측만 한다 — `prune`은 파괴적이라 CLI 전용이고
    이 카드는 실행할 명령만 알려 준다."""
    return read_disk_usage(force_refresh=refresh)


@router.get("/plane-alerts")
def get_plane_alerts():
    """공용 Dagster plane 수집 감시의 현재 경보와 점검 상태(읽기 전용).

    Manager 백그라운드 루프가 마지막으로 평가한 결과를 그대로 돌려준다 — 요청이 storage를
    질의하지 않는다. 진단 파일 경로 같은 호스트 내부 경로가 들어 있으므로 관리자 세션 뒤에만 둔다."""
    return plane_watchdog.status_payload()


@router.get("/deployment-readiness")
def get_deployment_readiness(refresh: bool = Query(default=False)):
    """Read-only preflight readiness rows (KUM-M7 / design P10-4).

    Answers "would a rebuild fail right now?" without touching anything. There is no
    mutation, so there is no audit row. The service never raises — an unreadable host
    degrades to `unknown` rows rather than a 500 that hides the whole panel.

    The payload carries absolute host paths and sibling revisions, so it must stay on
    this router, whose `require_viewer` (session + role) dependency gates every route."""
    # `refresh=true`는 30초 TTL을 건너뛴다. 관측만 하므로 mutation도 감사 행도 없다.
    return read_deployment_readiness(force_refresh=refresh)


# `--expect-revision`(또는 `--any-revision`)이 없으면 CLI가 거부한다. 안내 문자열이
# 그 요구를 반영하지 않으면 운영자는 붙여넣고 exit 2를 받는다.
APPLY_PENDING_COMMAND = (
    "sudo -n backend/.venv/bin/ktdctl pin apply-pending "
    "--expect-revision <40-hex> --confirm"
)


def _reject_runtime_pin_request(
    request: Request,
    session: AdminSessionContext,
    *,
    code: str,
    message: str,
    extra: dict[str, Any] | None = None,
    status_code: int = 409,
) -> HTTPException:
    """거부도 감사에 남긴다 — 남지 않은 거부는 조사할 수 없다."""

    record_login_audit_event(
        request,
        event_type="runtime_pin",
        outcome="rejected",
        attempted_username=session.username,
        reason="runtime_pin_rotation_request_rejected",
        session_id_hash=session.session_id_hash,
        detail={"code": code, **(extra or {})},
    )
    detail: dict[str, Any] = {"code": code, "message": message}
    if extra:
        detail.update(extra)
    return HTTPException(status_code=status_code, detail=detail)


@router.post("/runtime-pins/requests", status_code=201)
def post_runtime_pin_request(
    payload: RuntimePinRotationRequestBody,
    request: Request,
    session: Annotated[AdminSessionContext, Depends(require_operator)],
) -> dict[str, Any]:
    """Record a pin rotation **request**; applying it stays root-only.

    The registry is root-owned `0600`, so this process cannot write it even if this
    handler were wrong. What lands here is a proposal: `ktdctl pin apply-pending
    --confirm` re-derives the canonical URLs, recomputes the digest and re-checks the
    block list from the root registry before anything changes."""
    published = read_published_runtime_pins()
    if published.get("status") != "ok":
        # stale/degraded 값을 base로 삼으면 apply-pending이 반드시 거부한다.
        raise _reject_runtime_pin_request(
            request,
            session,
            code="RUNTIME_PINS_UNVERIFIED",
            message=(
                "현재 고정 값을 확인할 수 없어 회전 요청을 받을 수 없습니다. "
                "SSH에서 'ktdctl pin verify'로 공개 사본을 갱신하세요."
            ),
            extra={"published_status": published.get("status")},
        )

    sources = published.get("sources", [])
    revisions = {
        entry.get("role"): entry.get("revision")
        for entry in sources
        if isinstance(entry, dict)
    }
    if set(revisions) != {"map", "pinvi"} or not all(
        isinstance(value, str) and len(value) == 40 for value in revisions.values()
    ):
        raise _reject_runtime_pin_request(
            request,
            session,
            code="RUNTIME_PINS_MALFORMED",
            message="공개된 고정 값의 형식이 올바르지 않습니다. SSH에서 확인이 필요합니다.",
        )

    next_map = payload.revision if payload.role == "map" else revisions["map"]
    next_pinvi = payload.revision if payload.role == "pinvi" else revisions["pinvi"]
    try:
        prospective = prospective_pinset_sha256(
            release_version=published["release_version"],
            map_revision=next_map,
            pinvi_revision=next_pinvi,
        )
    except DeploymentContractError as exc:
        raise _reject_runtime_pin_request(
            request,
            session,
            code="RUNTIME_PINS_MALFORMED",
            message=str(exc),
        ) from exc

    if payload.revision == revisions[payload.role] or prospective == published.get(
        "pinset_sha256"
    ):
        raise _reject_runtime_pin_request(
            request,
            session,
            code="RUNTIME_PIN_UNCHANGED",
            message="이미 그 revision이 고정돼 있습니다 — 바뀌는 것이 없습니다.",
        )

    # 현재 pinset이 terminal이면 단일 role 회전이 registry에서 거부된다
    # (`rotate_runtime_pin`). 그 상태의 요청은 **결코 적용될 수 없으므로** 기록하지
    # 않는다 — 적용 불가능한 요청을 화면에 대기 중으로 남기면 그 자체가 거짓말이다.
    if any(
        entry.get("pinset_sha256") == published.get("pinset_sha256")
        and entry.get("phase") is None
        for entry in published.get("blocked_pinsets", [])
        if isinstance(entry, dict)
    ):
        raise _reject_runtime_pin_request(
            request,
            session,
            code="RUNTIME_PIN_TERMINAL_REQUIRES_PAIR",
            message=(
                "지금 고정된 세트가 재시도 금지 상태라 한쪽만 회전할 수 없습니다. "
                "SSH에서 Map과 PinVi를 한 번에 회전해야 합니다: "
                "ktdctl pin rotate-pair --map-revision <40-hex> "
                "--pinvi-revision <40-hex> --reason \"...\" --confirm"
            ),
        )

    # phase 유무와 무관하게 차단한다: 그 pinset을 다시 고정하는 것 자체가 금지다.
    if any(
        entry.get("pinset_sha256") == prospective
        for entry in published.get("blocked_pinsets", [])
        if isinstance(entry, dict)
    ):
        raise _reject_runtime_pin_request(
            request,
            session,
            code="RUNTIME_PIN_BLOCKED_TARGET",
            message=(
                "이 조합은 재시도가 영구 금지된 세트입니다. 다른 revision을 지정하세요."
            ),
            extra={"prospective_pinset_sha256": prospective},
        )

    try:
        existing = read_runtime_pin_request()
    except RuntimePinRequestError as exc:
        raise _reject_runtime_pin_request(
            request,
            session,
            code="RUNTIME_PIN_REQUEST_UNREADABLE",
            message=str(exc),
        ) from exc
    if existing is not None:
        # 조용히 덮어쓰지 않는다 — 대기 중인 요청을 없앨지는 사람이 정한다.
        raise _reject_runtime_pin_request(
            request,
            session,
            code="RUNTIME_PIN_REQUEST_EXISTS",
            message="이미 대기 중인 회전 요청이 있습니다. 먼저 적용하거나 취소하세요.",
            extra={
                "request_id": existing.request_id,
                "role": existing.role,
                "revision": existing.revision,
            },
        )

    pending = RuntimePinRequest(
        request_id=str(uuid4()),
        role=payload.role,
        revision=payload.revision,
        reason=payload.reason,
        requested_by=session.username,
        requested_at=utc_timestamp(),
        base_pinset_sha256=published["pinset_sha256"],
        prospective_pinset_sha256=prospective,
    )
    try:
        written = write_runtime_pin_request(pending)
    except (RuntimePinRequestError, OSError) as exc:
        # 경로만 말한다. 파일 내용이나 uid는 오류 메시지에 넣지 않는다.
        raise _reject_runtime_pin_request(
            request,
            session,
            code="RUNTIME_PIN_REQUEST_NOT_WRITABLE",
            message=(
                "요청을 저장할 수 없습니다. 요청 디렉터리를 백엔드 사용자 소유로 한 번 "
                "만들어 주세요: sudo install -d -o <backend-user> -g <backend-user> "
                f"-m 0700 {runtime_pin_request_path().parent}"
            ),
            extra={"directory": str(runtime_pin_request_path().parent)},
            status_code=503,
        ) from exc

    # 감사 기록은 파일 쓰기 뒤에 남긴다 — 존재하지 않는 요청을 기록하면 안 된다.
    record_login_audit_event(
        request,
        event_type="runtime_pin",
        outcome="succeeded",
        attempted_username=session.username,
        reason="runtime_pin_rotation_requested",
        session_id_hash=session.session_id_hash,
        detail={
            "request_id": pending.request_id,
            "role": pending.role,
            "revision": pending.revision,
            "base_pinset_sha256": pending.base_pinset_sha256,
            "prospective_pinset_sha256": pending.prospective_pinset_sha256,
            "operator_reason": pending.reason,
            "stored_in": written.parent.name,
        },
    )
    return {
        "status": "pending",
        "request": pending.to_payload(),
        "next_action": APPLY_PENDING_COMMAND,
    }


@router.delete("/runtime-pins/requests/{request_id}")
def delete_runtime_pin_request(
    request_id: str,
    request: Request,
    session: Annotated[AdminSessionContext, Depends(require_operator)],
) -> dict[str, Any]:
    """Discard the pending rotation request identified by `request_id`.

    The id must match what is on disk, so a stale browser tab cannot delete a newer
    request someone else just filed."""
    # 거부도 남긴다. 남지 않은 거부는 조사할 수 없고, id를 바꿔 가며 두드리는 시도가
    # 흔적 없이 지나가면 안 된다.
    try:
        cleared = clear_runtime_pin_request(expect_request_id=request_id)
    except RuntimePinRequestError as exc:
        raise _reject_runtime_pin_request(
            request,
            session,
            code="RUNTIME_PIN_REQUEST_UNREADABLE",
            message=str(exc),
        ) from exc
    if not cleared:
        raise _reject_runtime_pin_request(
            request,
            session,
            code="RUNTIME_PIN_REQUEST_NOT_FOUND",
            message="그 id의 대기 중인 요청이 없습니다. 화면을 새로 고치세요.",
            status_code=404,
        )
    record_login_audit_event(
        request,
        event_type="runtime_pin",
        outcome="succeeded",
        attempted_username=session.username,
        reason="runtime_pin_rotation_request_cancelled",
        session_id_hash=session.session_id_hash,
        detail={"request_id": request_id},
    )
    return {"status": "cancelled", "request_id": request_id}


@router.post("/targets/{target}/ensure", dependencies=[Depends(require_operator)])
def ensure_target(target: str, payload: EnsureTargetRequest):
    """Ensure a dependency target is running through docker compose."""
    try:
        result = compose_service.ensure_target(
            target,
            build=payload.build,
            recreate=payload.recreate,
        )
    except DeploymentContractError:
        # GM-12: main.py의 app 레벨 핸들러 3종(post-mutation/candidate/base)이 처리한다.
        # 여기서 다시 잡지 않으면 아래 bare ValueError 절이 하위클래스인 이 예외까지
        # 삼켜 404로 잘못 바꿔 버린다.
        raise
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e

    if not result.get("success"):
        # compose stderr와 명령(argv 목록의 목록)은 보간된 값을 담을 수 있다 — 모양은 두고 비밀만 가린다.
        raise HTTPException(
            status_code=500,
            detail=scrub_failure_structure(
                {
                    "message": "docker compose ensure failed",
                    "stderr": result.get("stderr"),
                    "command": result.get("command"),
                },
                get_env_path(),
            ),
        )

    return result


@router.get("/containers")
def list_containers():
    """Retrieve state and ports for managed PostgreSQL and RustFS services."""
    try:
        return docker_service.get_containers_status()
    except StatusSnapshotUnavailableError as e:
        raise HTTPException(
            status_code=503, detail="Container status is temporarily unavailable; retry the request"
        ) from e
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e)) from e


@router.post("/containers/{container_id}/action", dependencies=[Depends(require_operator)])
def control_container(container_id: str, payload: ActionRequest):
    """Start, stop, or restart a specific infrastructure service."""
    action = payload.action.lower()
    if action in {"force-stop", "dagster-restart"} and not is_dagster_control_target(container_id):
        raise HTTPException(status_code=400, detail="Action is limited to supported Dagster services")
    if action not in {"start", "stop", "restart", "force-stop", "dagster-restart"}:
        raise HTTPException(status_code=400, detail="Action must be start, stop, or restart")

    # GM-12: DeploymentContractError(및 그 하위클래스인 candidate/post-mutation 계약
    # 위반)는 여기서 잡지 않는다 — main.py의 app 레벨 핸들러 3종이 처리한다.
    result = docker_service.control_container(container_id, action)
    if not result.get("success"):
        detail: Any = result.get("error")
        if "restoration" in result:
            detail = _config_failure_detail(result)
        raise HTTPException(status_code=500, detail=detail)

    return {"status": "success", "message": result.get("message")}


@router.get("/containers/{container_id}/logs")
def get_container_logs(container_id: str, tail: int = 100):
    """Retrieve recent console output logs from a container."""
    result = docker_service.get_container_logs(container_id, tail=tail)
    if not result.get("success"):
        raise HTTPException(status_code=500, detail=result.get("error"))

    return {"logs": result.get("logs")}


@router.get("/containers/{container_id}/inspect")
def inspect_container(container_id: str):
    """Retrieve a sanitized Docker inspect summary for a managed container."""
    result = docker_service.inspect_container(container_id)
    if not result.get("success"):
        raise HTTPException(status_code=500, detail=result.get("error"))

    return result.get("container")


@router.post("/containers/{container_id}/config", dependencies=[Depends(require_admin_role)])
def update_container_config(container_id: str, payload: ContainerConfigUpdate):
    """Update container configurations (docker-compose) and recreate the container using Docker SDK."""
    try:
        result = docker_service.update_container_config(
            container_id, payload.ports, payload.env, payload.volumes, payload.networks
        )
    except ContainerConfigValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if not result.get("success"):
        raise HTTPException(status_code=500, detail=_config_failure_detail(result))

    return {"status": "success", "message": result.get("message")}


@router.post("/containers/{container_id}/reset", dependencies=[Depends(require_admin_role)])
def reset_container_config(container_id: str):
    """Reset container configurations to default and recreate the container using Docker SDK."""
    # GM-12: DeploymentContractError 계열은 여기서 잡지 않는다 — main.py의 app 레벨
    # 핸들러 3종이 처리한다.
    result = docker_service.reset_container_config(container_id)
    if not result.get("success"):
        raise HTTPException(status_code=500, detail=_config_failure_detail(result))

    return {"status": "success", "message": result.get("message")}


@router.get("/containers/{container_id}/metrics")
def get_container_metrics_history(container_id: str, hours: int = 1):
    """Retrieve historical metrics (CPU, Memory, IO) for a container over the last N hours."""
    try:
        return metrics_service.get_recent_metrics(container_id, hours=hours)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e)) from e
