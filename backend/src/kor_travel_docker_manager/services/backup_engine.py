"""Common 백업 엔진(manifest v2·directory 형식) 위의 Manager 실행자.

공용 instance(`kor-travel-shared-postgres`)에서 파괴적 복원(교체·되돌림·이전 DB 삭제·drill)의 실행자는
Manager뿐이다(Common 설계 `backup-restore.md` §2). 이 모듈은 엔진 사본(`services/_common_backup/`)에

- `DockerExecPgTools` — 모든 도구를 `docker exec --user postgres <컨테이너>` 안에서 unix socket·trust로
  돌린다(비밀번호를 읽지 않는다, `standalone_backup`과 같은 연결). 엔진이 파일 경로를 직접 읽어야 하는
  도구(directory 덤프·`pg_restore`)는 컨테이너 임시 디렉터리로 `docker cp`해 넘긴다.
- `ContainerWriterHooks` — 복원 교체의 `drain`·`undrain`을 그 role DB에 쓰는 컨테이너의
  `docker stop`·`docker start`로 한다. 쓰는 컨테이너 목록은 운영자가 `KTDM_RESTORE_WRITERS_<ROLE>`로
  정한다. 정하지 않은 role은 계획 단계에서 `WRITERS_UNCONFIGURED`(blocking)다 — 추측해 멈추지 않는다.

을 붙이고, API·CLI가 쓰는 계획·실행·조회·drill·생성·옛 백업 등록 함수를 둔다.

artifact 배치는 엔진 규칙(`<KTDM_BACKUP_ROOT>/<role>/<backup_id>/`)이다. 엔진 root는 옛 3종 세트
(`<role>/<role>-<ts>.dump`)가 사는 role 디렉터리의 부모라서, 같은 role 디렉터리 안에 옛 파일과 엔진
artifact 하위 디렉터리가 함께 있다. 옛 목록·gc는 `*.manifest`·`*.dump` glob만 보므로 엔진 artifact를
건드리지 않고, 엔진 목록은 `backup_id` 형식 디렉터리만 본다. 같은 role의 옛 작업과 엔진 작업이 겹치지
않도록 엔진 작업은 옛 role 잠금(`.backup.lock`)도 함께 쥔다.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import secrets
import shutil
import stat
import subprocess
import time
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from kor_travel_docker_manager.services._common_backup import db_backup as eng
from kor_travel_docker_manager.services._common_backup.db_backup import (
    DUMP_NAME,
    ArtifactModes,
    BackupError,
    BackupRecord,
    Finding,
    LocalPgTools,
    Manifest,
    RetentionPolicy,
    TrustPolicy,
    create_backup,
    gc_backups,
    list_backups,
    load_manifest,
    read_database_info,
    toc_digest,
    verify_backup,
)
from kor_travel_docker_manager.services._common_backup.db_restore_swap import (
    DbOnlyHooks,
    HookResult,
    RestorePlan,
    SwapTarget,
    check_serving,
    drill_backup,
    drop_previous,
    list_runs,
    load_run,
    plan_restore_swap,
    resolve_latched_run,
    rollback_restore_swap,
    run_restore_swap,
)
from kor_travel_docker_manager.services.errors import DeploymentContractError
from kor_travel_docker_manager.services.registry import TargetsConfigError, require_local_container
from kor_travel_docker_manager.services.standalone_backup import (
    BACKUP_ROLES,
    EXCLUDED_TABLE_DATA,
    BackupRole,
    StandaloneBackupError,
    StandaloneBackupInProgressError,
    _artifact_mode_policy,
    _discover_admin_role,
    _discover_alembic_head,
    _discover_port,
    _manifest_paths,
    _read_manifest,
    _role_config,
    _role_lock,
    backup_root_for_role,
    require_local_backup_role,
)

ENGINE_ROOT_ENV = "KTDM_BACKUP_ROOT"
WRITERS_ENV_PREFIX = "KTDM_RESTORE_WRITERS_"
TRUSTED_UIDS_ENV = "KTDM_BACKUP_TRUSTED_UIDS"
DUMP_FORMAT_ENV = "KTDM_BACKUP_ENGINE_FORMAT"
MANIFEST_VERSION_ENV = "KTDM_BACKUP_ENGINE_MANIFEST"
JOBS_ENV = "KTDM_BACKUP_ENGINE_JOBS"

_CONTAINER = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,127}$")
_BACKUP_ID = re.compile(r"^[0-9]{8}T[0-9]{6}Z-[0-9a-f]{8}$")
_CONTAINER_TMP_ROOT = "/tmp"
_EXEC_USER = "postgres"


class BackupEngineError(RuntimeError):
    """API·CLI가 그대로 옮기는 실패. `code`는 엔진 코드 또는 Manager 코드다."""

    def __init__(self, code: str, message: str = "") -> None:
        self.code = code
        self.message = message
        super().__init__(f"{code}: {message}" if message else code)


def engine_error(exc: BackupError | StandaloneBackupError) -> BackupEngineError:
    if isinstance(exc, BackupError):
        return BackupEngineError(exc.code, exc.message)
    if isinstance(exc, StandaloneBackupInProgressError):
        return BackupEngineError("ROLE_BUSY", "같은 역할의 다른 작업이 진행 중입니다")
    # 자르지 않는다. 비밀값 가운데에서 잘리면 뒤의 가림이 남은 조각을 찾지 못한다.
    return BackupEngineError("MANAGER_BACKUP_ERROR", str(exc))


def _check_role(role: str) -> BackupRole:
    if role not in BACKUP_ROLES:
        raise BackupEngineError("ROLE_UNKNOWN", f"unknown backup role: {role}")
    return role  # type: ignore[return-value]


def _check_backup_id(backup_id: str) -> str:
    if not isinstance(backup_id, str) or not _BACKUP_ID.fullmatch(backup_id):
        raise BackupEngineError("NAME_INVALID", "backup_id 형식이 올바르지 않습니다")
    return backup_id


# --- 설정 ----------------------------------------------------------------------------------


def engine_root() -> Path:
    """엔진 root. 옛 role 디렉터리(`backup_root_for_role`)의 부모와 같다."""
    return backup_root_for_role("geo").parent


def engine_modes() -> ArtifactModes:
    """옛 백업과 같은 소유 모드 정책(`KTDM_BACKUP_SHARED_GROUP`)을 엔진 권한으로 옮긴다."""
    policy = _artifact_mode_policy()
    return ArtifactModes(policy.directory_mode, policy.file_mode, policy.lock_mode)


def engine_trust() -> TrustPolicy:
    """복원해도 되는 artifact 소유자: 실행 uid + `KTDM_BACKUP_TRUSTED_UIDS`(backend·cron uid).

    공유 그룹(`KTDM_BACKUP_SHARED_GROUP`)이 있으면 그 group의 디렉터리 group 쓰기를 받는다.
    앱 uid는 넣지 않는다(설계 §4.1).
    """
    uids = {os.getuid()} if hasattr(os, "getuid") else set()
    raw = os.environ.get(TRUSTED_UIDS_ENV, "").strip()
    for part in filter(None, (piece.strip() for piece in raw.split(","))):
        if not part.isdigit():
            raise BackupEngineError("CONFIG_INVALID", f"{TRUSTED_UIDS_ENV}는 숫자 uid 목록입니다")
        uids.add(int(part))
    return TrustPolicy(frozenset(uids), _artifact_mode_policy().shared_gid)


def writer_containers(role: BackupRole) -> tuple[str, ...] | None:
    """복원 교체 동안 멈출 컨테이너. 정하지 않았으면 None(계획이 막는다), 빈 값이면 ()."""
    raw = os.environ.get(WRITERS_ENV_PREFIX + role.upper())
    if raw is None:
        return None
    names = tuple(part.strip() for part in raw.split(",")) if raw else ()
    for name in names:
        if not _CONTAINER.fullmatch(name):
            raise BackupEngineError("CONFIG_INVALID", f"{WRITERS_ENV_PREFIX}{role.upper()} 형식")
    return names


@dataclass(frozen=True)
class CreateOptions:
    """생성 형식. 기본은 운영 전환 전 안전값(custom·v2 manifest·병렬 없음)."""

    dump_format: Literal["directory", "custom"] = "custom"
    manifest_version: Literal[2] = 2
    jobs: int = 1

    @classmethod
    def from_env(cls) -> CreateOptions:
        fmt = os.environ.get(DUMP_FORMAT_ENV, "custom").strip() or "custom"
        version = os.environ.get(MANIFEST_VERSION_ENV, "2").strip() or "2"
        jobs = os.environ.get(JOBS_ENV, "1").strip() or "1"
        if fmt not in ("directory", "custom") or version != "2" or not jobs.isdigit():
            raise BackupEngineError("CONFIG_INVALID", "백업 엔진 형식 설정이 올바르지 않습니다")
        return cls(fmt, int(version), int(jobs))  # type: ignore[arg-type]


# --- 도구 어댑터 ---------------------------------------------------------------------------


def _docker(arguments: list[str], *, label: str, timeout: float) -> bytes:
    try:
        completed = subprocess.run(  # noqa: S603 - argv 목록, shell 없음
            ["docker", *arguments], capture_output=True, check=False, timeout=timeout
        )
    except subprocess.TimeoutExpired as exc:
        raise BackupError("DOCKER_FAILED", f"{label} 시간 초과") from exc
    except OSError as exc:
        raise BackupError("DOCKER_FAILED", f"{label}: {type(exc).__name__}") from exc
    if completed.returncode != 0:
        raise BackupError("DOCKER_FAILED", f"{label} 실패(exit {completed.returncode})")
    return completed.stdout


def _tree_bytes(path: Path) -> int:
    if path.is_file():
        return path.stat().st_size
    return sum(p.stat().st_size for p in path.rglob("*") if p.is_file() and not p.is_symlink())


@dataclass
class DockerExecPgTools(LocalPgTools):
    """`docker exec --user postgres <컨테이너>` 안의 PostgreSQL 도구(설계 §3.1 Manager 어댑터).

    연결은 컨테이너 안 unix socket + trust이고 port·superuser 이름은 살아 있는 컨테이너에서 읽는다
    (`-e PGPORT`·`-e PGUSER`). 도구가 경로를 직접 읽거나 쓰는 동작은 컨테이너 `/tmp/ktdb-<난수>/`를
    거친다: 들일 때 `docker cp` 뒤 소유자만 postgres로 넘기고(권한은 그대로), 낼 때는 `docker cp`가
    실행 uid 소유로 쓴다. 임시 디렉터리는 항상 지운다. 들인 크기는 `restore_copy_bytes`로 공간 점검에
    더한다(n150은 컨테이너 쓰기 층과 PGDATA가 같은 파일시스템).
    """

    container: str = ""
    excluded_table_data: tuple[str, ...] = ()
    _paths: dict[Path, str] = field(default_factory=dict)

    @classmethod
    def for_role(cls, role: BackupRole, *, timeout: float = 6 * 3600) -> DockerExecPgTools:
        container, _ = _role_config(role)
        if not _CONTAINER.fullmatch(container):
            raise BackupEngineError("CONFIG_INVALID", "container name is invalid")
        port = _discover_port(container)
        admin = _discover_admin_role(container)
        root = engine_root()
        return cls(
            argv_prefix=("docker", "exec", "-i", "--user", _EXEC_USER, "-e", f"PGPORT={port}",
                         "-e", f"PGUSER={admin}", container),
            backup_dir=root, data_dir=root, wal_dir=root, timeout=timeout, container=container,
            excluded_table_data=EXCLUDED_TABLE_DATA.get(role, ()),
        )

    def _run(self, argv: list[str], code: str, *, stdout: Any = subprocess.PIPE,
             stdin: Any = None) -> subprocess.CompletedProcess[bytes]:
        # 엔진 사본에는 행을 빼는 인자가 없다. 덤프 두 형식 모두 이 코드로 실행한다.
        if code == "DUMP_FAILED":
            argv = [*argv, *(f"--exclude-table-data={name}" for name in self.excluded_table_data)]
        return super()._run(argv, code, stdout=stdout, stdin=stdin)

    def container_path(self, host_path: Path) -> str:
        try:
            return self._paths[host_path]
        except KeyError:
            raise BackupError("TOOL_PATH", "컨테이너 경로가 준비되지 않았습니다") from None

    @contextlib.contextmanager
    def _container_tmp(self) -> Iterator[str]:
        tmp = f"{_CONTAINER_TMP_ROOT}/ktdb-{secrets.token_hex(6)}"
        _docker(["exec", "--user", _EXEC_USER, self.container, "mkdir", "-m", "0700", tmp],
                label="container tmp", timeout=60)
        try:
            yield tmp
        finally:
            with contextlib.suppress(BackupError):
                _docker(["exec", "--user", "root", self.container, "rm", "-rf", "--", tmp],
                        label="container tmp cleanup", timeout=300)

    @contextlib.contextmanager
    def _staged(self, host_path: Path) -> Iterator[str]:
        """호스트 덤프(파일·디렉터리)를 컨테이너로 들인다. 끝나면 지운다."""
        with self._container_tmp() as tmp:
            target = f"{tmp}/{host_path.name}"
            _docker(["cp", str(host_path), f"{self.container}:{target}"], label="copy-in",
                    timeout=self.timeout)
            # docker cp는 호스트 소유자(root·cron uid)를 그대로 둔다. 읽을 수 있는 주체를 늘리지
            # 않도록 권한은 두고 소유자만 postgres로 넘긴다(standalone 리허설과 같은 방식).
            _docker(["exec", "--user", "root", self.container, "chown", "-R",
                     f"{_EXEC_USER}:{_EXEC_USER}", target], label="ownership handover",
                    timeout=300)
            self._paths[host_path] = target
            try:
                yield target
            finally:
                self._paths.pop(host_path, None)

    def dump_directory_to(self, database: str, host_path: Path, *, compression: str,
                          jobs: int, no_owner: bool) -> None:
        with self._container_tmp() as tmp:
            self._paths[host_path] = f"{tmp}/{host_path.name}"
            try:
                super().dump_directory_to(database, host_path, compression=compression,
                                          jobs=jobs, no_owner=no_owner)
                _docker(["cp", f"{self.container}:{tmp}/{host_path.name}", str(host_path)],
                        label="copy-out", timeout=self.timeout)
            finally:
                self._paths.pop(host_path, None)

    def list_toc(self, host_path: Path) -> str:
        """directory 덤프의 TOC 나열에는 `toc.dat`만 있으면 된다(데이터 파일은 복원 때만 읽는다).
        그래서 덤프 전체가 아니라 `toc.dat` 하나만 들인다 — 계획·검증마다 수 GB를 복사하지 않는다.
        custom 파일은 stdin으로 넘긴다(어댑터 기본)."""
        if not host_path.is_dir():
            return super().list_toc(host_path)
        with self._container_tmp() as tmp:
            target = f"{tmp}/{host_path.name}"
            _docker(["exec", "--user", _EXEC_USER, self.container, "mkdir", "-m", "0700", target],
                    label="container toc dir", timeout=60)
            _docker(["cp", str(host_path / "toc.dat"), f"{self.container}:{target}/toc.dat"],
                    label="toc copy-in", timeout=300)
            _docker(["exec", "--user", "root", self.container, "chown", "-R",
                     f"{_EXEC_USER}:{_EXEC_USER}", target], label="ownership handover",
                    timeout=60)
            self._paths[host_path] = target
            try:
                return super().list_toc(host_path)
            finally:
                self._paths.pop(host_path, None)

    def restore_from(self, host_path: Path, database: str, *, jobs: int,
                     application_name: str) -> None:
        with self._staged(host_path):
            super().restore_from(host_path, database, jobs=jobs,
                                 application_name=application_name)

    def restore_copy_bytes(self, host_path: Path) -> int:
        return _tree_bytes(host_path)

    def adopt_output(self, host_path: Path) -> None:
        """copy-out은 실행 uid 소유로 쓰므로 넘길 것이 없다. 공유 그룹이면 group을 맞춘다."""
        gid = _artifact_mode_policy().shared_gid
        if gid is None or not hasattr(os, "chown"):
            return
        paths = [host_path, *host_path.rglob("*")] if host_path.is_dir() else [host_path]
        for path in paths:
            os.chown(path, -1, gid)


def _writer_state(name: str) -> bytes:
    return _docker(["inspect", "--type", "container", "--format", "{{.State.Status}}", name],
                   label=f"inspect {name}", timeout=15).strip()


def _unverified_writers(names: tuple[str, ...]) -> set[str]:
    """전체 기동 직후와 1초 뒤 모두 running인 대상만 재개로 인정한다."""
    failed: set[str] = set()
    for attempt in range(2):
        if len(failed) == len(names):
            break
        if attempt:
            time.sleep(1)
        for name in names:
            if name in failed:
                continue
            try:
                if _writer_state(name) == b"running":
                    continue
            except BackupError:
                pass
            failed.add(name)
    return failed


@dataclass
class ContainerWriterHooks(DbOnlyHooks):
    """쓰는 컨테이너 정지·재개 + alembic head(`schema_revision`). 나머지는 DB만 보는 기본값."""

    writers: tuple[str, ...] = ()
    revision: Callable[[str], str | None] | None = None
    stop_timeout: int = 60
    _stopped: list[str] = field(default_factory=list)
    _uncertain: str | None = None

    def drain(self) -> HookResult:
        # 실행 기록을 남길 수 없는 엔진에서는 정지하지 않는다.
        return HookResult(False, "WRITER_INTENT_REQUIRED") if self.writers else HookResult(True)

    def drain_with_intent(self, persist: Callable[[tuple[str, ...]], None]) -> HookResult:
        for name in self.writers:
            try:
                state = _writer_state(name)
            except BackupError:
                return HookResult(False, f"WRITER_STATE_UNKNOWN:{name}")
            if state in (b"created", b"exited"):
                continue
            if state != b"running":
                return HookResult(False, f"WRITER_STATE_UNKNOWN:{name}")

            persist((*self._stopped, name))
            self._uncertain = name
            try:
                _docker(["stop", "--time", str(self.stop_timeout), name], label=f"stop {name}",
                        timeout=self.stop_timeout + 30)
            except BackupError:
                # 응답을 잃으면 running이어도 뒤늦게 멈출 수 있다. 재확인 결과와 무관하게 잠근다.
                try:
                    state = _writer_state(name)
                except BackupError:
                    state = b"unknown"
                code = "WRITER_STOP_FAILED" if state == b"running" else "WRITER_STOP_UNCERTAIN"
                return HookResult(False, f"{code}:{name}")
            self._stopped.append(name)
            self._uncertain = None
        return HookResult(True)

    def undrain(self) -> HookResult:
        order = tuple(reversed(self._stopped))
        start_failed: set[str] = set()
        # 정지 성공을 확인한 것만 역순으로 한 번씩 켠다. 실패한 대상은 운영자가 확인한다.
        while self._stopped:
            name = self._stopped.pop()
            try:
                _docker(["start", name], label=f"start {name}", timeout=120)
            except BackupError:
                # 응답 유실은 재시도하지 않고 이후 running이어도 실패로 남긴다.
                start_failed.add(name)
        failed = [self._uncertain] if self._uncertain else []
        start_failed.update(_unverified_writers(order))
        failed.extend(name for name in order if name in start_failed)
        code = "WRITER_STOP_UNCERTAIN" if self._uncertain else "WRITER_START_FAILED"
        self._uncertain = None
        return HookResult(not failed, f"{code}:{','.join(failed)}" if failed else None,
                          tuple(failed))

    def schema_revision(self, database: str) -> str | None:
        return self.revision(database) if self.revision is not None else None


def _revision_reader(role: BackupRole) -> Callable[[str], str | None]:
    container, _ = _role_config(role)

    def read(database: str) -> str | None:
        try:
            return _discover_alembic_head(container, _discover_port(container),
                                          _discover_admin_role(container), database)
        except StandaloneBackupError:
            return None

    return read


# --- 대상·잠금 -----------------------------------------------------------------------------


def swap_target(role: BackupRole, *, jobs: int = 4) -> SwapTarget:
    _, database = _role_config(role)
    return SwapTarget(root=engine_root(), role=role, database=database, trust=engine_trust(),
                      jobs=jobs, modes=engine_modes())


@contextlib.contextmanager
def _legacy_lock(role: BackupRole, label: str) -> Iterator[None]:
    """옛 3종 세트 작업(`ktdctl db-backup create`·cron)과 겹치지 않게 옛 role 잠금도 쥔다."""
    root = backup_root_for_role(role)
    root.mkdir(parents=True, exist_ok=True)
    with _role_lock(root, label=label):
        yield


@dataclass
class EngineContext:
    """한 role의 엔진 실행 묶음. 시험은 `tools`·`hooks`를 바꿔 끼운다."""

    role: BackupRole
    tools: Any
    target: SwapTarget
    hooks: Any
    writers: tuple[str, ...] | None

    @classmethod
    def for_role(cls, role: str, *, jobs: int = 4) -> EngineContext:
        checked = _check_role(role)
        require_local_backup_role(checked)
        writers = writer_containers(checked)
        # ADR-58: 멈출 수 있는 것은 이 host가 소유한 컨테이너뿐이다. 관찰 집합으로 넓히지 않는다.
        for name in writers or ():
            try:
                require_local_container(name)
            except (DeploymentContractError, TargetsConfigError) as exc:
                raise BackupEngineError("WRITER_NOT_LOCAL", f"{name}: {exc}"[:300]) from exc
        return cls(
            role=checked, tools=DockerExecPgTools.for_role(checked),
            target=swap_target(checked, jobs=jobs),
            hooks=ContainerWriterHooks(writers=writers or (),
                                       revision=_revision_reader(checked)),
            writers=writers,
        )


# --- 조회 ----------------------------------------------------------------------------------


def list_engine_backups(role: str | None = None) -> list[dict[str, Any]]:
    """엔진 artifact 목록(최신순). 깨진 artifact는 `unreadable` 행이다(엔진 규칙)."""
    roles = BACKUP_ROLES if role is None else (_check_role(role),)
    root = engine_root()
    rows: list[dict[str, Any]] = []
    for name in roles:
        try:
            records: list[BackupRecord] = list_backups(root, name)
        except (BackupError, OSError) as exc:
            reason = exc.message if isinstance(exc, BackupError) else type(exc).__name__
            raise BackupEngineError("BACKUP_ROOT_UNREADABLE", f"{name}: {reason}") from exc
        rows.extend(record.to_json() for record in records)
    rows.sort(key=lambda row: row["backup_id"], reverse=True)
    return rows


def plan(ctx: EngineContext, backup_id: str, *, run_id: str | None = None) -> RestorePlan:
    """엔진 계획 + Manager 차단(쓰는 컨테이너 미설정)."""
    _check_backup_id(backup_id)
    result = plan_restore_swap(ctx.tools, ctx.target, backup_id, run_id=run_id, hooks=ctx.hooks)
    if ctx.writers is None:
        extra = Finding("WRITERS_UNCONFIGURED", True,
                        f"{WRITERS_ENV_PREFIX}{ctx.role.upper()}로 복원 동안 멈출 컨테이너를 정하세요"
                        "(쓰는 컨테이너가 없으면 빈 값)")
        result = RestorePlan(**{**result.__dict__, "findings": (*result.findings, extra)})
    elif ctx.writers:
        notes = (*result.notes, f"복원 동안 멈추는 컨테이너: {', '.join(ctx.writers)}")
        result = RestorePlan(**{**result.__dict__, "notes": notes})
    if ctx.role in EXCLUDED_TABLE_DATA:
        notes = (*result.notes, "내 차 연결은 백업에 없어 복원하면 모두 사라집니다. 먼저 앱의 명령으로 모두 끊으세요")
        result = RestorePlan(**{**result.__dict__, "notes": notes})
    return result


def plan_json(ctx: EngineContext, backup_id: str, *, run_id: str | None = None) -> dict[str, Any]:
    return plan(ctx, backup_id, run_id=run_id).to_json()


def execute_restore(ctx: EngineContext, backup_id: str, *, run_id: str, plan_digest: str,
                    confirm: str, reason: str, executor: str,
                    on_phase: Callable[[dict[str, Any]], None] | None = None) -> dict[str, Any]:
    """계획을 다시 계산해 같은 token·문구일 때만 교체한다(엔진 `run_restore_swap`)."""
    _check_backup_id(backup_id)
    if ctx.writers is None:
        raise BackupEngineError("PLAN_BLOCKED", "WRITERS_UNCONFIGURED")
    try:
        with _legacy_lock(ctx.role, "restore"):
            return run_restore_swap(
                ctx.tools, ctx.target, backup_id, run_id=run_id, plan_digest=plan_digest,
                confirm=confirm, executor=executor, reason=reason, hooks=ctx.hooks,
                on_phase=on_phase)
    except (BackupError, StandaloneBackupError) as exc:
        raise engine_error(exc) from exc


def read_run(role: str, run_id: str) -> dict[str, Any] | None:
    target = swap_target(_check_role(role))
    try:
        record = load_run(target, run_id)
        if (record.get("state") != "running" or record.get("kind") == "drill"
                or os.name != "posix"):
            return record
        try:
            # 중지된 실행을 감지한다. 잠금 획득 직전 완료됐을 수 있어 다시 읽는다.
            with eng.role_lock(target.root, target.role, target.modes):
                latest = load_run(target, run_id)
                if latest.get("state") == "running":
                    return {**latest, "abandoned": True}
                return latest
        except BackupError as exc:
            if exc.code == "ROLE_BUSY":
                return record
            raise
    except BackupError as exc:
        if exc.code in ("RUN_MISSING", "NAME_INVALID"):
            return None
        raise engine_error(exc) from exc
    except FileNotFoundError:
        return None


def runs(role: str) -> list[dict[str, Any]]:
    return list_runs(swap_target(_check_role(role)))


def serving_status(ctx: EngineContext) -> dict[str, Any]:
    return check_serving(ctx.tools, ctx.target)


def drill(ctx: EngineContext, backup_id: str) -> dict[str, Any]:
    _check_backup_id(backup_id)
    try:
        with _legacy_lock(ctx.role, "restore rehearsal"):
            return drill_backup(ctx.tools, ctx.target, backup_id, hooks=ctx.hooks).to_json()
    except (BackupError, StandaloneBackupError) as exc:
        raise engine_error(exc) from exc


def verify(ctx: EngineContext, backup_id: str, *, level: Literal["quick", "toc"] = "toc"
           ) -> dict[str, Any]:
    _check_backup_id(backup_id)
    return verify_backup(ctx.tools, ctx.target.root, ctx.role, backup_id, level=level,
                         trust=ctx.target.trust, block_untrusted=True).to_json()


def rollback(ctx: EngineContext, run_id: str, *, confirm: str, reason: str, executor: str
             ) -> dict[str, Any]:
    if ctx.writers is None:
        raise BackupEngineError("PLAN_BLOCKED", "WRITERS_UNCONFIGURED")
    try:
        with _legacy_lock(ctx.role, "restore rollback"):
            return rollback_restore_swap(ctx.tools, ctx.target, run_id, confirm=confirm,
                                         executor=executor, reason=reason, hooks=ctx.hooks)
    except (BackupError, StandaloneBackupError) as exc:
        raise engine_error(exc) from exc


def resolve(ctx: EngineContext, run_id: str, *, confirm: str, executor: str) -> dict[str, Any]:
    try:
        with _legacy_lock(ctx.role, "restore resolve"):
            # 강제 종료 시 재개 실패 목록이 없을 수 있다. 정지 시도 전체를 대조하되
            # 기록으로 컨테이너를 기동하지 않는다.
            saved = load_run(ctx.target, run_id)
            names = (*saved.get("writer_intent", []), *saved.get("failed_writers", []))
            intended = tuple(dict.fromkeys(names))
            for name in intended:
                if not ctx.writers or name not in ctx.writers:
                    raise BackupEngineError("PLAN_BLOCKED", "WRITER_NOT_CONFIGURED")
            failed = _unverified_writers(intended)
            if failed:
                raise BackupEngineError("UNDRAIN_FAILED", ",".join(sorted(failed)))
            record = resolve_latched_run(ctx.tools, ctx.target, run_id, confirm=confirm,
                                        executor=executor, hooks=ctx.hooks)
            if record["state"] == "failed_latched":
                raise BackupEngineError("RESTORE_UNRESOLVED", run_id)
            return record
    except (BackupError, StandaloneBackupError) as exc:
        raise engine_error(exc) from exc


def drop_previous_db(ctx: EngineContext, run_id: str, *, confirm: str, executor: str) -> bool:
    try:
        return drop_previous(ctx.tools, ctx.target, run_id, confirm=confirm, executor=executor)
    except BackupError as exc:
        raise engine_error(exc) from exc


# --- 생성·보존 정리·옛 백업 등록 -----------------------------------------------------------


def create(ctx: EngineContext, *, options: CreateOptions | None = None,
           schema_revision: str | None = None) -> Manifest:
    opts = options or CreateOptions.from_env()
    container, _ = _role_config(ctx.role)
    try:
        with _legacy_lock(ctx.role, "backup"):
            return create_backup(
                ctx.tools, ctx.target.root, ctx.role, ctx.target.database,
                instance=container, schema_revision=schema_revision,
                modes=ctx.target.modes, dump_format=opts.dump_format, jobs=opts.jobs)
    except (BackupError, StandaloneBackupError) as exc:
        raise engine_error(exc) from exc


def gc(ctx: EngineContext, *, keep: int, system_identifier: str | None, dry_run: bool = True
       ) -> dict[str, Any]:
    checked = ctx.role
    try:
        with _legacy_lock(checked, "gc"):
            return gc_backups(ctx.target.root, checked, RetentionPolicy(keep_count=keep),
                              system_identifier=system_identifier, dry_run=dry_run,
                              modes=ctx.target.modes, tools=None if dry_run else ctx.tools).to_json()
    except (BackupError, StandaloneBackupError) as exc:
        raise engine_error(exc) from exc


def adopt_legacy(ctx: EngineContext, backup_filename: str) -> Manifest:
    """옛 3종 세트(`<role>-<ts>.dump`·`.sha256`·`.manifest`)를 엔진 v2 artifact로 등록한다.

    덤프 bytes는 다시 쓰지 않는다(독립 복사). 옛 manifest가 없는 값
    (DB 소유자·encoding·locale·tablespace·서버 버전·OID)은 **지금 대상 DB**에서 읽어 채우고
    `labels.legacy_db_info=current`로 표시한다 — 백업 시점 값이 아니므로 계획의 `LOCALE_MISMATCH`가
    그 차이를 잡지 못한다는 뜻이다. sha256은 옛 manifest 값과 실측이 같을 때만 등록한다. 옛 파일은
    그대로 둔다(옛 gc가 지워도 복사본은 남는다).
    """
    if not re.fullmatch(r"[a-z][a-z0-9_]{0,32}-[0-9]{1,20}\.dump", backup_filename):
        raise BackupEngineError("NAME_INVALID", "옛 백업 파일 이름 형식이 아닙니다")
    legacy_root = backup_root_for_role(ctx.role)
    stem = backup_filename[: -len(".dump")]
    manifest_path = legacy_root / f"{stem}.manifest"
    source = legacy_root / backup_filename
    trust = ctx.target.trust
    for path in (legacy_root.parent, legacy_root, manifest_path, source):
        try:
            st = path.lstat()
        except OSError as exc:
            raise BackupEngineError("TARGET_MISSING", path.name) from exc
        directory = path in (legacy_root.parent, legacy_root)
        if (not (stat.S_ISDIR if directory else stat.S_ISREG)(st.st_mode)
                or st.st_uid not in trust.trusted_uids
                or st.st_mode & stat.S_IWOTH
                or (st.st_mode & stat.S_IWGRP and (not directory or st.st_gid != trust.trusted_gid))):
            raise BackupEngineError("ARTIFACT_UNTRUSTED", path.name)
    try:
        legacy = _read_manifest(manifest_path, expected_role=ctx.role)
    except StandaloneBackupError as exc:
        raise engine_error(exc) from exc
    actual = eng._sha256_file(source)
    if actual != legacy.sha256 or source.stat().st_size != legacy.byte_size:
        raise BackupEngineError("CHECKSUM_MISMATCH", "옛 manifest와 덤프가 다릅니다")
    root = ctx.target.root
    modes = ctx.target.modes
    created = datetime.fromtimestamp(legacy.created_at_unix, UTC).replace(microsecond=0)
    backup_id = f"{created.strftime('%Y%m%dT%H%M%SZ')}-{actual[:8]}"
    final = root / ctx.role / backup_id
    try:
        with _legacy_lock(ctx.role, "legacy adopt"), eng.role_lock(root, ctx.role, modes):
            if final.exists():
                raise BackupEngineError("NAME_TAKEN", backup_id)
            info = read_database_info(ctx.tools, ctx.target.database)
            if info is None:
                raise BackupEngineError("TARGET_MISSING", "대상 DB가 없습니다")
            majors = ctx.tools.tool_majors()
            partial = root / ctx.role / f".{backup_id}.partial"
            eng._mkdir(partial, modes)
            try:
                dump = partial / DUMP_NAME
                with source.open("rb") as src, dump.open("xb") as dst:
                    shutil.copyfileobj(src, dst)
                    dst.flush()
                    os.fchmod(dst.fileno(), modes.file_mode)
                    os.fsync(dst.fileno())
                if eng._sha256_file(dump) != actual:
                    raise BackupEngineError("CHECKSUM_MISMATCH", backup_filename)
                listing = ctx.tools.list_toc(dump)
                toc_sha, entries, owners = toc_digest(listing)
                if not entries:
                    raise BackupEngineError("TOC_UNREADABLE", backup_filename)
                manifest = Manifest(
                    backup_id=backup_id, role=ctx.role,
                    created_at=created.strftime("%Y-%m-%dT%H:%M:%SZ"),
                    duration_ms=int(legacy.duration_sec * 1000),
                    database={
                        "name": info.name, "oid": info.oid, "owner": info.owner,
                        "server_version": info.server_version,
                        "server_version_num": info.server_version_num,
                        "postgis_version": info.postgis_version,
                        "size_bytes": legacy.db_size_bytes, "encoding": info.encoding,
                        "locale_provider": info.locale_provider, "collate": info.collate,
                        "ctype": info.ctype, "locale": info.locale, "icu_rules": info.icu_rules,
                        "tablespace": info.tablespace,
                    },
                    source={"instance": legacy.instance.partition(":")[0],
                            "system_identifier": info.system_identifier},
                    schema_revision=legacy.alembic_head,
                    dump={"format": "custom", "compression": "gzip:6", "path": DUMP_NAME,
                          "jobs": 1, "file_count": 1, "table_count": len(eng.toc_tables(listing)),
                          "size_bytes": legacy.byte_size, "sha256": actual,
                          "toc_sha256": toc_sha, "toc_entries": entries, "owners": owners,
                          "pg_dump_major": majors["pg_dump"],
                          "pg_restore_major": majors["pg_restore"], "no_owner": False},
                    labels={"legacy_manifest": f"{stem}.manifest", "legacy_db_info": "current"},
                    engine_version=eng.BACKUP_ENGINE_VERSION,
                    files=({"path": DUMP_NAME, "size_bytes": legacy.byte_size, "sha256": actual},),
                )
                Manifest.from_json(manifest.to_json())
                body = json.dumps(manifest.to_json(), ensure_ascii=False, indent=2, sort_keys=True)
                eng._write_file(partial / eng.MANIFEST_NAME, body.encode() + b"\n",
                                modes.file_mode)
                sums = "".join(f"{eng._sha256_file(partial / n)}  {n}\n"
                               for n in sorted((DUMP_NAME, eng.MANIFEST_NAME)))
                eng._write_file(partial / eng.SUMS_NAME, sums.encode(), modes.file_mode)
                eng._fsync_dir(partial)
                os.rename(partial, final)
                eng._fsync_dir(final.parent)
            except BaseException:
                shutil.rmtree(partial, ignore_errors=True)
                raise
        return load_manifest(root, ctx.role, backup_id)
    except (BackupError, StandaloneBackupError) as exc:
        raise engine_error(exc) from exc


def legacy_candidates(role: str) -> list[dict[str, Any]]:
    """엔진에 아직 등록하지 않은 옛 백업(읽을 수 있는 manifest만)."""
    checked = _check_role(role)
    legacy_root = backup_root_for_role(checked)
    adopted = {
        (row.get("labels") or {}).get("legacy_manifest")
        for row in list_engine_backups(checked)
    }
    out = []
    try:
        paths = _manifest_paths(checked, legacy_root) or []
    except StandaloneBackupError as exc:
        raise engine_error(exc) from exc
    for path in paths:
        try:
            legacy = _read_manifest(path, expected_role=checked)
        except StandaloneBackupError:
            continue
        if path.name not in adopted:
            out.append({"backup_filename": legacy.backup_filename,
                        "created_at_unix": legacy.created_at_unix,
                        "byte_size": legacy.byte_size})
    return out


def phase_summary(record: Mapping[str, Any]) -> str:
    """CLI 한 줄 요약."""
    phases = ", ".join(f"{p.get('name')}={p.get('status')}" + (f"({p.get('code')})" if p.get("code")
                       else "") for p in record.get("phases", []))
    return f"{record.get('state')} — {phases}"
