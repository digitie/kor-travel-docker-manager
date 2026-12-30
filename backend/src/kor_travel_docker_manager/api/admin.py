import asyncio
import logging
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Annotated, Literal
from uuid import uuid4

import docker
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import select, update
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from kor_travel_docker_manager import database
from kor_travel_docker_manager._time import utc_iso
from kor_travel_docker_manager.api.roles import require_admin_role, require_viewer
from kor_travel_docker_manager.models import LoginAuditEvent, PublicApiKey
from kor_travel_docker_manager.services._common.health import ProbeFailure, bounded_probe
from kor_travel_docker_manager.services.admin_password_service import (
    MIN_NEW_PASSWORD_LENGTH,
    AdminPasswordError,
    change_admin_password,
)
from kor_travel_docker_manager.services.auth_service import (
    AdminSessionContext,
    admin_username,
    list_login_audit_events,
    login_attempt,
    login_bucket_is_shared_fallback,
    prune_committed_audit,
    record_login_audit_event,
    record_login_result,
)
from kor_travel_docker_manager.services.public_api_key_service import (
    create_public_api_key,
    list_public_api_keys,
    revoke_public_api_key,
)

router = APIRouter(
    prefix="/admin",
    tags=["admin"],
)


class AdminCheckResult(BaseModel):
    id: str
    status: Literal["ok", "failed", "timeout", "unconfigured"]
    elapsed_ms: float


def _docker_ping() -> bool:
    client = docker.from_env(timeout=2)
    try:
        return client.ping()
    finally:
        client.close()


@router.post("/api-checks/{check_id}")
async def run_admin_check(
    check_id: str,
    _session: Annotated[AdminSessionContext, Depends(require_admin_role)],
) -> AdminCheckResult:
    # Manager는 Common의 health 모듈만 내장한다. 요청에서 대상이나 옵션을 받지 않는다.
    checks = {"docker": _docker_ping}
    if check_id not in checks:
        raise HTTPException(status_code=404, detail="Unknown API check")
    probe = await bounded_probe(lambda: asyncio.to_thread(checks[check_id]))
    result = AdminCheckResult(id=check_id, status="failed", elapsed_ms=probe.latency_ms)
    if isinstance(probe, ProbeFailure):
        if probe.error_type == "TimeoutError":
            result.status = "timeout"
    elif probe.value is True:
        result.status = "ok"
    return result


class PublicApiKeyCreateRequest(BaseModel):
    label: str | None = Field(default=None, min_length=1, max_length=80)


class AdminPasswordChangeRequest(BaseModel):
    current_password: str = Field(min_length=1, max_length=200)
    new_password: str = Field(min_length=MIN_NEW_PASSWORD_LENGTH, max_length=200)


@router.get("/login-audit-events")
def get_login_audit_events(
    _session: Annotated[AdminSessionContext, Depends(require_admin_role)],
    limit: int = Query(default=100, ge=1, le=500),
    event_type: str | None = Query(default=None, max_length=20),
    outcome: str | None = Query(default=None, max_length=20),
):
    return list_login_audit_events(limit=limit, event_type=event_type, outcome=outcome)


@router.get("/public-api-keys")
def get_public_api_keys(
    _session: Annotated[AdminSessionContext, Depends(require_viewer)],
    limit: int = Query(default=100, ge=1, le=500),
):
    return list_public_api_keys(limit=limit)


@dataclass
class _KeyChange:
    db: Session
    audit_id: str
    item: dict[str, object] | None = None


def _committed_key_change(check: Session, change: _KeyChange) -> bool:
    # 감사 보존 상한에 의해 성공 행이 벌써 정리됐을 수 있다. 키는 삭제하지
    # 않으므로 발급 ID와 생성 시각, 폐기 시각을 해당 요청의 결과와 대조한다.
    if (
        check.scalar(
            select(LoginAuditEvent.id).where(
                LoginAuditEvent.audit_event_id == change.audit_id,
                LoginAuditEvent.outcome == "succeeded",
            )
        )
        is not None
    ):
        return True
    item = change.item
    if item is None:
        raise SQLAlchemyError("변경 대상을 확인할 수 없습니다.")
    row = check.scalar(
        select(PublicApiKey).where(PublicApiKey.public_api_key_id == item["public_api_key_id"])
    )
    if row is None and item["state"] == "active":
        return False
    if row is not None and utc_iso(row.created_at) == item["created_at"]:
        if item["state"] == "revoked" and row.state == "active":
            return False
        if row.state == item["state"] and (
            row.state == "active"
            or (
                row.revoked_at is not None
                and utc_iso(row.revoked_at) == item["revoked_at"]
                and row.revoked_by == item["revoked_by"]
            )
        ):
            return True
    raise SQLAlchemyError("다른 변경과 구별할 수 없습니다.")


@contextmanager
def _key_change(request: Request, actor: AdminSessionContext, failure: str) -> Iterator[_KeyChange]:
    audit_id = str(uuid4())
    committing = False
    try:
        with database.get_db_session() as db:
            change = _KeyChange(db, audit_id)
            yield change
            committing = True
            db.commit()
            prune_committed_audit(db)
    except SQLAlchemyError:
        if committing:
            try:
                with database.get_db_session() as check:
                    if _committed_key_change(check, change):
                        return
            except SQLAlchemyError:
                raise HTTPException(
                    status_code=503,
                    detail={
                        "code": "API_KEY_STATE_UNKNOWN",
                        "message": "키 변경 결과를 확인할 수 없습니다. 목록을 확인하세요.",
                    },
                ) from None
        record_login_result(
            request,
            audit_id=audit_id,
            event_type="api_key",
            outcome="failed",
            attempted_username=actor.username,
            reason=failure,
            session_id_hash=actor.session_id_hash,
        )
        raise HTTPException(
            status_code=500,
            detail={"code": "API_KEY_WRITE_FAILED", "message": "키 변경을 저장하지 못했습니다."},
        ) from None


@router.post("/public-api-keys")
def post_public_api_key(
    payload: PublicApiKeyCreateRequest,
    request: Request,
    session: Annotated[AdminSessionContext, Depends(require_admin_role)],
):
    with _key_change(request, session, "public_api_key_create_failed") as change:
        result = create_public_api_key(
            label=payload.label, created_by=session.username, transaction=change.db
        )
        change.item = result["item"]
        record_login_audit_event(
            request,
            transaction=change.db,
            audit_id=change.audit_id,
            event_type="api_key",
            outcome="succeeded",
            attempted_username=session.username,
            reason="public_api_key_created",
            session_id_hash=session.session_id_hash,
            detail={"label": payload.label, "key_hint": change.item["key_hint"]},
        )
    return result


@router.delete("/public-api-keys/{public_api_key_id}")
def delete_public_api_key(
    public_api_key_id: str,
    request: Request,
    session: Annotated[AdminSessionContext, Depends(require_admin_role)],
):
    try:
        with _key_change(request, session, "public_api_key_revoke_failed") as change:
            result = revoke_public_api_key(
                public_api_key_id, revoked_by=session.username, transaction=change.db
            )
            change.item = result
            record_login_audit_event(
                request,
                transaction=change.db,
                audit_id=change.audit_id,
                event_type="api_key",
                outcome="succeeded",
                attempted_username=session.username,
                reason="public_api_key_revoked",
                session_id_hash=session.session_id_hash,
                detail={"key_hint": result["key_hint"]},
            )
    except KeyError as exc:
        raise HTTPException(
            status_code=404,
            detail={
                "code": "PUBLIC_API_KEY_NOT_FOUND",
                "message": "해당 공개 API 키를 찾을 수 없습니다.",
            },
        ) from exc
    return result


@router.post("/password")
def post_admin_password(
    payload: AdminPasswordChangeRequest,
    request: Request,
    session: Annotated[AdminSessionContext, Depends(require_admin_role)],
):
    """관리자 비밀번호를 `.env` 단일 키로 회전한다.

    현재 비밀번호 재검증이 typed confirmation 역할을 하지만, 세션을 쥔 상대가 현재
    비밀번호를 무제한 시도하는 것은 막아야 한다. 로그인과 같은 durable 카운터를 쓰려면
    실패 행의 `event_type`이 `login`이어야 하므로 그 경우에만 그렇게 기록한다."""
    with login_attempt(request) as retry_after:
        return _change_admin_password(payload, request, session, retry_after)


def _change_admin_password(
    payload: AdminPasswordChangeRequest, request: Request, session: AdminSessionContext, retry_after: int | None,
):
    if retry_after is not None:
        record_login_result(
            request,
            event_type="login",
            outcome="denied",
            attempted_username=session.username,
            reason="rate_limited",
            session_id_hash=session.session_id_hash,
            detail={"shared_ip_bucket": login_bucket_is_shared_fallback(request)},
        )
        raise HTTPException(
            status_code=429,
            detail={
                "code": "RATE_LIMITED",
                "message": "요청이 너무 많습니다. 잠시 후 다시 시도하세요.",
            },
            headers={"Retry-After": str(retry_after)},
        )
    audit_id = str(uuid4())
    reserved = False
    replaced = False

    def reserve() -> None:
        # 현재 자격과 정책을 검증한 경우에만 시도를 남긴다. 느린 해시 계산 중에는
        # DB 쓰기 잠금을 잡지 않는다. 성공 UPDATE는 파일 반영 전까지 미커밋이다.
        nonlocal reserved
        record_login_audit_event(
            request,
            audit_id=audit_id,
            event_type="admin_password",
            outcome="pending",
            reason="admin_password_pending",
            attempted_username=session.username,
            session_id_hash=session.session_id_hash,
        )
        reserved = True
        _finish_password(db, audit_id, "succeeded", "admin_password_changed")

    try:
        with database.get_db_session() as db:
            change_admin_password(
                current_password=payload.current_password,
                new_password=payload.new_password,
                before_write=reserve,
            )
            if reserved:
                replaced = True
                db.commit()
                return {"ok": True}
    except SQLAlchemyError:
        if replaced:
            # 파일과 프로세스는 이미 바뀌었다. 커밋 응답 유실 때도 같은 행만 갱신한다.
            _recover_password(audit_id, "succeeded", "admin_password_changed")
            return {"ok": True}
        # 예약 INSERT의 커밋 확인만 유실됐을 수도 있다. 새 행을 만들지 않는다.
        _recover_password(audit_id, "denied", "audit_unavailable", missing_ok=not reserved)
        raise HTTPException(
            status_code=503,
            detail={"code": "AUDIT_UNAVAILABLE", "message": "변경 기록을 저장할 수 없습니다."},
        ) from None
    except AdminPasswordError as exc:
        if reserved:
            _recover_password(audit_id, "denied", exc.code.lower()[:80])
        else:
            record_login_result(
                request,
                # 잘못된 현재 비밀번호만 로그인 카운터에 합류시킨다. 나머지 거부는 자격증명
                # 추측이 아니므로 브루트포스 카운터를 오염시키면 안 된다.
                event_type="login" if exc.code == "INVALID_CREDENTIALS" else "admin_password",
                outcome="denied",
                attempted_username=admin_username(),
                reason=(
                    "invalid_credentials"
                    if exc.code == "INVALID_CREDENTIALS"
                    else exc.code.lower()[:80]
                ),
                session_id_hash=session.session_id_hash,
                detail={"code": exc.code},
            )
        message = "비밀번호 저장에 실패했습니다." if exc.code.startswith("ENV_") else str(exc)
        raise HTTPException(
            status_code=exc.status_code,
            detail={"code": exc.code, "message": message},
        ) from None
    # 비밀번호도 해시도 `.env` 경로도 감사에 넣지 않는다 — detail에는 상관관계 ID만 남는다.
    record_login_result(
        request,
        event_type="admin_password",
        outcome="succeeded",
        attempted_username=session.username,
        reason="admin_password_changed",
        session_id_hash=session.session_id_hash,
    )
    return {"ok": True}


def _finish_password(db: Session, audit_id: str, outcome: str, reason: str) -> None:
    result = db.execute(
        update(LoginAuditEvent)
        .where(LoginAuditEvent.audit_event_id == audit_id, LoginAuditEvent.outcome == "pending")
        .values(outcome=outcome, reason=reason)
    )
    if result.rowcount != 1:
        # 커밋은 됐지만 응답만 실패했다면 기존 결과를 그대로 둔다.
        existing = db.scalar(
            select(LoginAuditEvent.outcome).where(LoginAuditEvent.audit_event_id == audit_id)
        )
        if existing != outcome:
            raise SQLAlchemyError("감사 예약을 찾을 수 없습니다.")


def _recover_password(
    audit_id: str, outcome: str, reason: str, *, missing_ok: bool = False
) -> None:
    try:
        with database.get_db_session() as db:
            if missing_ok and db.scalar(
                select(LoginAuditEvent.id).where(LoginAuditEvent.audit_event_id == audit_id)
            ) is None:
                return
            _finish_password(db, audit_id, outcome, reason)
            db.commit()
    except SQLAlchemyError:
        logging.getLogger(__name__).error("비밀번호 변경 감사가 미확정 상태입니다.")
