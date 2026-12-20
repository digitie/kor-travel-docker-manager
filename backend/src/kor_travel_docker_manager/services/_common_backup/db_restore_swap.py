# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Youn-sok Choi (digitie)
"""DB 복원 교체(hot-swap) — 계획·실행·되돌림·latch 해소·drill.

설계 `docs/architecture/backup-restore.md` §5.

표준 라이브러리와 같은 디렉터리의 `db_backup`만 쓴다(Manager `services/_common/` 사본 호환).

교체는 staging DB 복원 → DB 수준 속성 이월 → 검증 → 쓰기 정지·세션 종료 → **한 transaction 안의
재이월 + 두 rename + 연결 허용** → 확인 → 실패 시 수동 확인이다. 어떤 경로로 끝나든 `<db>` 이름의
DB는 연결을 받는 상태로 남긴다(불변식). 실행자는 superuser여야 한다.

덤프는 manifest v2(directory 또는 custom 한 파일)만 받는다. 복원 뒤에는
덤프 TOC의 테이블이 모두 생겼는지 확인한다(`RESTORE_INCOMPLETE`, 설계 §5.3).
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import stat
import time
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol

from .db_backup import (
    ADVISORY_CLASS_INSTANCE,
    DEFAULT_MODES,
    ArtifactModes,
    BackupError,
    DatabaseInfo,
    Finding,
    Manifest,
    PgSession,
    PgTools,
    RetentionPolicy,
    TrustPolicy,
    VerifyResult,
    _artifact_dir,
    _fsync_dir,
    _ident,
    _margin,
    _mkdir,
    _role,
    check_trust,
    dump_path,
    load_manifest,
    missing_tables,
    read_database_info,
    redact,
    role_advisory_key,
    role_lock,
    toc_tables,
    verify_backup,
)

__all__ = [
    "PHASES",
    "PLAN_TOKEN_VERSION",
    "RUN_STATES",
    "DbOnlyHooks",
    "HookResult",
    "RestoreHooks",
    "RestorePlan",
    "SwapTarget",
    "check_serving",
    "drill_name",
    "previous_name",
    "staging_name",
    "drill_backup",
    "drop_previous",
    "gc_databases",
    "list_runs",
    "load_run",
    "new_run_id",
    "plan_restore_swap",
    "resolve_latched_run",
    "rollback_restore_swap",
    "run_restore_swap",
]

#: 계획 token(`plan_digest`)에 들어가는 token 구성 판(manifest의 작성 엔진 판
#: `db_backup.BACKUP_ENGINE_VERSION`과 다르다). 바뀌면 옛 엔진이 낸 계획으로 실행할 수 없다.
PLAN_TOKEN_VERSION = "2"
PHASES = ("preflight", "restoring", "carrying", "validating", "draining", "switching",
          "verifying", "done")
RUN_STATES = ("running", "done", "failed", "rolled_back", "failed_latched")
_RUN_ID = re.compile(r"^[0-9]{8}T[0-9]{6}Z-[0-9a-f]{8}\Z")
_LIST_GUC = re.compile(
    r'^(?:"(?:[^"]|"")*"|[A-Za-z0-9_$]+)(?:\s*,\s*(?:"(?:[^"]|"")*"|[A-Za-z0-9_$]+))*\Z'
)


@dataclass(frozen=True)
class HookResult:
    ok: bool
    code: str | None = None
    failed_writers: tuple[str, ...] = ()


class RestoreHooks(Protocol):
    """앱·실행자 hook(설계 §5.4). 각 호출은 실행자가 시간 상한을 지킨다."""

    def drain(self) -> HookResult: ...

    def undrain(self) -> HookResult: ...

    def validate(self, database: str) -> HookResult: ...

    def smoke(self, database: str) -> HookResult: ...

    def schema_revision(self, database: str) -> str | None: ...


class _SafeHooks:
    """hook 예외(`docker exec` 시간 초과 등)를 `HOOK_FAILED`로 바꾼다. 실행 기록이 `running`으로
    남아 latch되지 않게 한다."""

    def __init__(self, inner: RestoreHooks) -> None:
        self._inner = inner

    def _call(self, name: str, *args: object) -> Any:
        try:
            return getattr(self._inner, name)(*args)
        except BackupError:
            raise
        except Exception as exc:
            raise BackupError("HOOK_FAILED", f"{name}: {type(exc).__name__}") from exc

    def drain(self) -> HookResult:
        return self._call("drain")  # type: ignore[no-any-return]

    def drain_recorded(self, run: _Run) -> HookResult:
        if not hasattr(self._inner, "drain_with_intent"):
            return self.drain()

        def persist(names: tuple[str, ...]) -> None:
            run.set(writer_intent=list(names))

        return self._call("drain_with_intent", persist)  # type: ignore[no-any-return]

    def undrain(self) -> HookResult:
        try:
            return self._call("undrain")  # type: ignore[no-any-return]
        except BackupError as exc:
            return HookResult(False, exc.code)

    def validate(self, database: str) -> HookResult:
        return self._call("validate", database)  # type: ignore[no-any-return]

    def smoke(self, database: str) -> HookResult:
        try:
            return self._call("smoke", database)  # type: ignore[no-any-return]
        except BackupError as exc:
            return HookResult(False, exc.code)

    def schema_revision(self, database: str) -> str | None:
        return self._call("schema_revision", database)  # type: ignore[no-any-return]


class DbOnlyHooks:
    """기본 hook: 쓰기 정지는 실행자 밖 책임, 확인은 엔진의 DB 전용 검사만."""

    def drain(self) -> HookResult:
        return HookResult(True)

    def undrain(self) -> HookResult:
        return HookResult(True)

    def validate(self, database: str) -> HookResult:
        return HookResult(True)

    def smoke(self, database: str) -> HookResult:
        return HookResult(True)

    def schema_revision(self, database: str) -> str | None:
        return None


@dataclass(frozen=True)
class SwapTarget:
    """교체 대상과 실행 설정."""

    root: Path
    role: str
    database: str
    trust: TrustPolicy
    maintenance_db: str = "postgres"
    jobs: int = 4
    drain_timeout: float = 30.0
    modes: ArtifactModes = DEFAULT_MODES

    def __post_init__(self) -> None:
        _role(self.role)
        _ident(self.database, "DB")
        _ident(self.maintenance_db, "maintenance DB")
        if self.database == self.maintenance_db:
            raise BackupError("NAME_INVALID", "maintenance DB는 교체할 수 없습니다")
        if type(self.jobs) is not int or not 1 <= self.jobs <= 32:
            raise BackupError("NAME_INVALID", "jobs는 1~32여야 합니다")


def new_run_id(now: datetime | None = None) -> str:
    stamp = (now or datetime.now(UTC)).astimezone(UTC).strftime("%Y%m%dT%H%M%SZ")
    return f"{stamp}-{secrets.token_hex(4)}"


def _check_run_id(run_id: str) -> str:
    if not isinstance(run_id, str) or not _RUN_ID.match(run_id):
        raise BackupError("NAME_INVALID", "run_id 형식이 올바르지 않습니다")
    return run_id


def _cut(base: str, suffix: str) -> str:
    raw = base.encode()[: 63 - len(suffix.encode())].decode(errors="ignore")
    return _ident(raw + suffix, "DB")


def staging_name(database: str, run_id: str) -> str:
    return _cut(database, f"__rs_{_check_run_id(run_id)[-8:]}")


def previous_name(database: str, run_id: str) -> str:
    stamp = _check_run_id(run_id)[:15].replace("T", "")
    return _cut(database, f"__prev_{stamp}")


def drill_name(database: str, run_id: str) -> str:
    return _cut(database, f"__drill_{_check_run_id(run_id)[-8:]}")


def _app(run_id: str) -> str:
    return f"ktdb:{run_id}"


# --- 실행 기록 -----------------------------------------------------------------------------


def _runs_dir(target: SwapTarget) -> Path:
    path = target.root / target.role / ".runs"
    if path.is_symlink():
        raise BackupError("UNTRUSTED_ARTIFACT", "실행 기록 디렉터리가 symlink입니다")
    _mkdir(path, target.modes, exist_ok=True)
    return path


def _now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _write_run(target: SwapTarget, record: dict[str, Any]) -> None:
    path = _runs_dir(target) / f"{record['run_id']}.json"
    tmp = path.with_suffix(f".{secrets.token_hex(4)}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            os.fchmod(handle.fileno(), target.modes.file_mode)
            json.dump(record, handle, ensure_ascii=False, indent=2, sort_keys=True)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    # 처음 쓰는 역할·.runs도 전원 장애 뒤에 다시 찾을 수 있게 부모까지 기록한다.
    # 실패했을 때에는 교체된 실행 기록을 지우지 않고 호출자에게 알린다.
    _fsync_dir(path.parent)
    _fsync_dir(path.parent.parent)
    _fsync_dir(target.root)


def _read_run(target: SwapTarget, path: Path) -> dict[str, Any]:
    """symlink를 따르지 않고 읽고, 이 대상(역할·DB)의 기록인지 확인한다."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | getattr(os, "O_NOFOLLOW", 0))
        with os.fdopen(fd, encoding="utf-8") as handle:
            info = os.fstat(handle.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_size > 4 * 1024 * 1024:
                raise BackupError("RUN_MISSING", "실행 기록의 종류 또는 크기를 확인하세요")
            data = json.load(handle)
    except (OSError, ValueError, RecursionError) as exc:
        raise BackupError("RUN_MISSING", "실행 기록을 읽지 못했습니다") from exc
    if (not isinstance(data, dict) or data.get("role") != target.role
            or not isinstance(data.get("database"), dict)
            or data["database"].get("name") != target.database
            or data.get("state") not in RUN_STATES
            or data.get("kind") not in ("drill", "restore_swap", "rollback")
            or (data["kind"] == "rollback"
                and not _RUN_ID.fullmatch(str(data.get("parent_run_id"))))
            or data.get("run_id") != path.stem):
        raise BackupError("RUN_MISSING", "이 대상의 실행 기록이 아닙니다")
    return dict(data)


def load_run(target: SwapTarget, run_id: str) -> dict[str, Any]:
    return _read_run(target, _runs_dir(target) / f"{_check_run_id(run_id)}.json")


def list_runs(target: SwapTarget) -> list[dict[str, Any]]:
    """화면 목록만 부분 결과를 허용한다. 변경·감시 경로는 전체 기록이 필요하다."""
    return _scan_runs(target, strict=False)


def _scan_runs(target: SwapTarget, *, strict: bool = True) -> list[dict[str, Any]]:
    runs = []
    try:
        paths = sorted(_runs_dir(target).iterdir(), reverse=True)
    except OSError as exc:
        raise BackupError("RUN_MISSING", "실행 기록 목록을 확인하지 못했습니다") from exc
    for path in paths:
        if path.suffix != ".json" or not _RUN_ID.fullmatch(path.stem):
            continue
        try:
            runs.append(_read_run(target, path))
        except BackupError:
            if strict:
                raise
    return runs


def _latched(target: SwapTarget) -> list[str]:
    return [r["run_id"] for r in _scan_runs(target)
            if r.get("kind") != "drill" and r.get("state") in ("running", "failed_latched")]


class _Run:
    """단계 기록과 callback."""

    def __init__(self, target: SwapTarget, record: dict[str, Any],
                 on_phase: Callable[[dict[str, Any]], None] | None) -> None:
        self.target, self.record, self._on_phase = target, record, on_phase
        if (_runs_dir(target) / f"{record['run_id']}.json").exists():
            raise BackupError("RUN_EXISTS", "같은 run_id의 실행 기록이 이미 있습니다")
        _write_run(target, record)

    @classmethod
    def resume(cls, target: SwapTarget, record: dict[str, Any]) -> _Run:
        """기존 기록을 이어서 쓴다(latch 해소)."""
        run = cls.__new__(cls)
        run.target, run.record, run._on_phase = target, record, None
        return run

    def phase(self, name: str, status: str, code: str | None = None, message: str = "") -> None:
        phases = self.record["phases"]
        entry = next((p for p in phases if p["name"] == name), None)
        if entry is None:
            entry = {"name": name, "status": status, "started_at": _now(), "finished_at": None,
                     "code": None, "message": ""}
            phases.append(entry)
        entry["status"] = status
        if status in ("done", "failed", "rolled_back"):
            entry["finished_at"] = _now()
        entry["code"], entry["message"] = code, redact(message)
        _write_run(self.target, self.record)
        if self._on_phase is not None:
            try:
                self._on_phase(dict(entry))
            except Exception:  # noqa: BLE001 - 진행 표시 실패가 교체를 멈추지 않는다
                pass

    def set(self, **values: Any) -> None:
        self.record.update(values)
        _write_run(self.target, self.record)

    def finish(self, state: str) -> None:
        if state == "failed_latched":
            self.record["ever_latched"] = True
        self.set(state=state, finished_at=_now())


# --- SQL 도우미 ----------------------------------------------------------------------------


def _q(tools: PgTools, target: SwapTarget, script: str, app: str = "ktdb",
       **variables: str) -> list[list[str]]:
    return tools.sql(target.maintenance_db, script, variables=variables, application_name=app)


def _oid_of(tools: PgTools, target: SwapTarget, name: str) -> int | None:
    rows = _q(tools, target, "SELECT oid FROM pg_catalog.pg_database WHERE datname = :'n'",
              n=name)
    return int(rows[0][0]) if rows else None


def _name_of(tools: PgTools, target: SwapTarget, oid: int) -> str | None:
    rows = _q(tools, target, "SELECT datname FROM pg_catalog.pg_database WHERE oid = :'o'",
              o=str(oid))
    return rows[0][0] if rows else None


def _set_connections(tools: PgTools, target: SwapTarget, name: str, allow: bool,
                     app: str = "ktdb") -> None:
    _q(tools, target, f"ALTER DATABASE :\"n\" ALLOW_CONNECTIONS {'true' if allow else 'false'}",
       app, n=name)


def _terminate_until_empty(tools: PgTools, target: SwapTarget, names: list[str],
                           app: str) -> bool:
    deadline = time.monotonic() + target.drain_timeout
    while True:
        rows = tools.sql(
            target.maintenance_db,
            "SELECT count(pg_catalog.pg_terminate_backend(pid)) FROM pg_catalog.pg_stat_activity "
            "WHERE datname = ANY(string_to_array(:'names', ',')) AND pid <> pg_backend_pid()",
            variables={"names": ",".join(names)}, application_name=app,
        )
        if int(rows[0][0]) == 0:
            left = tools.sql(
                target.maintenance_db,
                "SELECT count(*) FROM pg_catalog.pg_stat_activity "
                "WHERE datname = ANY(string_to_array(:'names', ','))",
                variables={"names": ",".join(names)}, application_name=app,
            )
            if int(left[0][0]) == 0:
                return True
        if time.monotonic() > deadline:
            return False
        time.sleep(0.2)


def _derived_names(target: SwapTarget, run_id: str) -> set[str]:
    return {staging_name(target.database, run_id), previous_name(target.database, run_id),
            drill_name(target.database, run_id)}


def _drop_by_oid(tools: PgTools, target: SwapTarget, name: str, oid: int, app: str,
                 run_id: str) -> bool:
    """이름→OID가 같고 이름이 그 실행에서 파생된 이름일 때만 지운다.

    실행 기록 파일이 손상·위조돼도 다른 앱의 DB 이름을 지우지 않는다.
    """
    if (name in (target.database, target.maintenance_db)
            or name not in _derived_names(target, run_id)
            or _oid_of(tools, target, name) != oid):
        return False
    _q(tools, target, "DROP DATABASE :\"n\" WITH (FORCE)", app, n=name)
    return True


_CARRY_SQL = r"""
SELECT set_config('ktdb.cur', :'cur', true), set_config('ktdb.stg', :'stg', true);
DO $ktdb$
DECLARE
  cur text := current_setting('ktdb.cur');
  stg text := current_setting('ktdb.stg');
  d record; a record; s record; c text; k text; v text; who text;
BEGIN
  SELECT * INTO d FROM pg_catalog.pg_database WHERE datname = cur;
  EXECUTE format('ALTER DATABASE %I OWNER TO %I', stg, pg_catalog.pg_get_userbyid(d.datdba));
  EXECUTE format('ALTER DATABASE %I CONNECTION LIMIT %s', stg, d.datconnlimit);
  FOR a IN SELECT DISTINCT x.grantee FROM pg_catalog.pg_database db,
      pg_catalog.aclexplode(COALESCE(db.datacl, pg_catalog.acldefault('d', db.datdba))) x
      WHERE db.datname = stg LOOP
    who := CASE WHEN a.grantee = 0 THEN 'PUBLIC'
                ELSE quote_ident(pg_catalog.pg_get_userbyid(a.grantee)) END;
    EXECUTE format('REVOKE ALL ON DATABASE %I FROM %s CASCADE', stg, who);
  END LOOP;
  FOR a IN SELECT x.grantee, x.privilege_type, x.is_grantable
      FROM pg_catalog.aclexplode(COALESCE(d.datacl, pg_catalog.acldefault('d', d.datdba))) x LOOP
    who := CASE WHEN a.grantee = 0 THEN 'PUBLIC'
                ELSE quote_ident(pg_catalog.pg_get_userbyid(a.grantee)) END;
    EXECUTE format('GRANT %s ON DATABASE %I TO %s%s', a.privilege_type, stg, who,
                   CASE WHEN a.is_grantable THEN ' WITH GRANT OPTION' ELSE '' END);
  END LOOP;
  FOR s IN SELECT r.setrole FROM pg_catalog.pg_db_role_setting r
      JOIN pg_catalog.pg_database db ON db.oid = r.setdatabase WHERE db.datname = stg LOOP
    IF s.setrole = 0 THEN
      EXECUTE format('ALTER DATABASE %I RESET ALL', stg);
    ELSE
      EXECUTE format('ALTER ROLE %I IN DATABASE %I RESET ALL',
                     pg_catalog.pg_get_userbyid(s.setrole), stg);
    END IF;
  END LOOP;
  FOR s IN SELECT r.setrole, unnest(r.setconfig) AS item FROM pg_catalog.pg_db_role_setting r
      WHERE r.setdatabase = d.oid LOOP
    k := split_part(s.item, '=', 1);
    v := substr(s.item, length(k) + 2);
    -- 목록형 GUC(search_path 등)는 인용된 카탈로그 값이 형식에 맞을 때만 그대로 쓴다.
    IF v = '""' THEN
      c := quote_literal('');
    ELSIF k IN ('search_path', 'temp_tablespaces', 'session_preload_libraries',
             'local_preload_libraries') AND v ~ current_setting('ktdb.listre') THEN
      c := v;
    ELSE
      c := quote_literal(v);
    END IF;
    IF s.setrole = 0 THEN
      EXECUTE format('ALTER DATABASE %I SET %I = %s', stg, k, c);
    ELSE
      EXECUTE format('ALTER ROLE %I IN DATABASE %I SET %I = %s',
                     pg_catalog.pg_get_userbyid(s.setrole), stg, k, c);
    END IF;
  END LOOP;
  EXECUTE format('COMMENT ON DATABASE %I IS %L', stg,
                 pg_catalog.shobj_description(d.oid, 'pg_database'));
  FOR s IN SELECT l.provider, l.label FROM pg_catalog.pg_shseclabel l
      WHERE l.objoid = d.oid AND l.classoid = 'pg_catalog.pg_database'::regclass LOOP
    EXECUTE format('SECURITY LABEL FOR %I ON DATABASE %I IS %L', s.provider, stg, s.label);
  END LOOP;
END
$ktdb$;
"""


def _carry_script() -> str:
    return (f"SELECT set_config('ktdb.listre', {_sql_literal(_LIST_GUC.pattern)}, true);\n"
            + _CARRY_SQL)


def _sql_literal(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def _carry(tools: PgTools, target: SwapTarget, staging: str, app: str) -> None:
    tools.sql(target.maintenance_db, _carry_script(),
              variables={"cur": target.database, "stg": staging},
              single_transaction=True, application_name=app)


def _create_vars(name: str, db: Mapping[str, Any]) -> dict[str, str]:
    return {"stg": name, "own": db["owner"], "enc": db["encoding"],
            "prov": db["locale_provider"], "coll": db["collate"], "ctype": db["ctype"],
            "spc": db["tablespace"], "loc": db.get("locale") or "",
            "rules": db.get("icu_rules") or ""}


def _create_clause(info: Mapping[str, Any]) -> str:
    clause = (" TEMPLATE template0 ENCODING :'enc' LOCALE_PROVIDER :'prov'"
              " LC_COLLATE :'coll' LC_CTYPE :'ctype' TABLESPACE :\"spc\"")
    if info["locale_provider"] == "builtin":
        clause += " BUILTIN_LOCALE :'loc'"
    elif info["locale_provider"] == "icu":
        clause += " ICU_LOCALE :'loc'"
        if info.get("icu_rules"):
            clause += " ICU_RULES :'rules'"
    return clause


# --- 계획 ----------------------------------------------------------------------------------


@dataclass(frozen=True)
class RestorePlan:
    run_id: str
    backup_id: str
    database: str
    staging: str
    previous: str
    confirm_phrase: str
    plan_digest: str
    findings: tuple[Finding, ...]
    steps: tuple[str, ...] = PHASES
    notes: tuple[str, ...] = ()
    current_oid: int | None = None
    dump_sha256: str | None = None
    manifest_version: int | None = None
    dump_format: str | None = None
    dump_file_count: int | None = None
    restore_jobs: int | None = None

    @property
    def can_run(self) -> bool:
        return not any(f.blocking for f in self.findings)

    def to_json(self) -> dict[str, Any]:
        return {
            "run_id": self.run_id, "backup_id": self.backup_id, "database": self.database,
            "staging": self.staging, "previous": self.previous,
            "confirm_phrase": self.confirm_phrase, "plan_digest": self.plan_digest,
            "findings": [f.to_json() for f in self.findings], "steps": list(self.steps),
            "notes": list(self.notes), "can_run": self.can_run,
            "current_oid": self.current_oid, "dump_sha256": self.dump_sha256,
            "manifest_version": self.manifest_version, "dump_format": self.dump_format,
            "dump_file_count": self.dump_file_count, "restore_jobs": self.restore_jobs,
        }


def _major_minor(version: str | None) -> tuple[int, ...] | None:
    if not version:
        return None
    parts = re.findall(r"\d+", version)[:2]
    return tuple(int(p) for p in parts) if parts else None


def _scalar(rows: list[list[str]]) -> str:
    return rows[0][0] if rows and rows[0] else ""


def _instance_lock_holder(tools: PgTools, target: SwapTarget) -> list[list[str]]:
    return _q(tools, target,
              "SELECT pid, backend_start FROM pg_catalog.pg_locks l "
              "JOIN pg_catalog.pg_stat_activity a USING (pid) WHERE l.locktype = 'advisory' "
              "AND l.granted AND l.classid = :'c'::oid AND l.objid = 0 AND l.objsubid = 2",
              c=str(ADVISORY_CLASS_INSTANCE))


def plan_restore_swap(
    tools: PgTools,
    target: SwapTarget,
    backup_id: str,
    *,
    run_id: str | None = None,
    hooks: RestoreHooks | None = None,
    allow_postgis_mismatch: bool = False,
    check_busy: bool = True,
) -> RestorePlan:
    """쓰기 없는 계획(설계 §5.2). 같은 `run_id`로 다시 계산하면 같은 이름·token이 나온다."""
    return _plan(tools, target, backup_id, run_id=run_id, hooks=hooks,
                 allow_postgis_mismatch=allow_postgis_mismatch, check_busy=check_busy)[0]


def _plan(
    tools: PgTools,
    target: SwapTarget,
    backup_id: str,
    *,
    run_id: str | None,
    hooks: RestoreHooks | None,
    allow_postgis_mismatch: bool,
    check_busy: bool,
) -> tuple[RestorePlan, Manifest | None]:
    """계획과 그 계획이 읽은 manifest 객체. 실행은 이 객체를 다시 읽지 않고 쓴다(설계 §12.4)."""
    hooks = _SafeHooks(hooks or DbOnlyHooks())
    run_id = _check_run_id(run_id) if run_id else new_run_id()
    staging, previous = staging_name(target.database, run_id), previous_name(target.database,
                                                                             run_id)
    findings: list[Finding] = []
    notes = ["덤프의 subscription은 비활성으로 복원되고 다시 켜지지 않습니다.",
             "교체 뒤 이전 DB가 보존 기간 동안 남아 같은 DB가 두 벌이 됩니다.",
             "수동 되돌림은 교체 뒤 쓰기를 이전 DB 쪽에 두고 떠납니다."]
    current_oid: int | None = None
    sha: str | None = None
    manifest_sha: str | None = None
    loaded: Manifest | None = None
    summary: dict[str, Any] = {}
    try:
        _artifact_dir(target.root, target.role, backup_id)
        for problem in check_trust(target.root, target.role, backup_id, target.trust):
            findings.append(Finding("UNTRUSTED_ARTIFACT", True, problem))
        verified = verify_backup(tools, target.root, target.role, backup_id, level="toc")
        findings += [f for f in verified.findings if f.code != "UNTRUSTED_ARTIFACT"]
        manifest = loaded = load_manifest(target.root, target.role, backup_id)
        sha = manifest.dump["sha256"]
        manifest_sha = manifest.manifest_sha256
        summary = {"manifest_version": manifest.schema_version,
                   "dump_format": manifest.dump_format,
                   "dump_file_count": len(manifest.payload_files), "restore_jobs": target.jobs}
        db = manifest.database
        if manifest.dump.get("no_owner"):
            findings.append(Finding("NO_OWNER_DUMP", True,
                                    "소유자 없는 덤프는 교체에 쓸 수 없습니다"))
        if manifest.role != target.role:
            findings.append(Finding("ROLE_MISMATCH", True, "manifest 역할이 대상과 다릅니다"))
        if _scalar(_q(tools, target, "SELECT rolsuper FROM pg_catalog.pg_roles "
                                     "WHERE rolname = current_user")) != "t":
            findings.append(Finding("INSUFFICIENT_PRIVILEGE", True, "superuser가 필요합니다"))
        roles = {r[0] for r in _q(tools, target, "SELECT rolname FROM pg_catalog.pg_roles")}
        missing = sorted(set(manifest.dump.get("owners") or []) - roles)
        if missing:
            findings.append(Finding("ROLE_MISSING", True, ", ".join(missing)[:200]))
        info: DatabaseInfo | None = read_database_info(tools, target.database,
                                                       maintenance_db=target.maintenance_db)
        if info is None:
            findings.append(Finding("TARGET_MISSING", True, "현재 DB가 없습니다"))
        else:
            current_oid = info.oid
            server_major = info.server_version_num // 10000
            dump_major = int(db["server_version_num"]) // 10000
            if server_major < dump_major:
                findings.append(Finding("PG_MAJOR_DOWNGRADE", True, "대상 서버 major가 낮습니다"))
            elif server_major > dump_major:
                findings.append(Finding("PG_MAJOR_UPGRADE", False, "높은 major로 복원합니다"))
            majors = tools.tool_majors()
            if min(majors.values()) < server_major:
                findings.append(Finding("CLIENT_TOO_OLD", True, "도구 major가 서버보다 낮습니다"))
            if info.is_template:
                findings.append(Finding("NAME_INVALID", True, "template DB는 교체할 수 없습니다"))
            expected = (db["encoding"], db["locale_provider"], db["collate"], db["ctype"],
                        db.get("locale"), db.get("icu_rules"), db["tablespace"])
            if expected != info.locale_tuple:
                findings.append(Finding("LOCALE_MISMATCH", True,
                                        "encoding·locale·tablespace가 manifest와 다릅니다"))
            if db.get("postgis_version"):
                available = _scalar(_q(tools, target,
                                       "SELECT default_version FROM pg_catalog."
                                       "pg_available_extensions WHERE name = 'postgis'"))
                if _major_minor(available) != _major_minor(db["postgis_version"]):
                    findings.append(Finding("POSTGIS_MISMATCH", not allow_postgis_mismatch,
                                            "PostGIS major.minor가 다릅니다"))
            if (manifest.source.get("system_identifier")
                    and manifest.source.get("system_identifier") != info.system_identifier):
                findings.append(Finding("SOURCE_INSTANCE_DIFFERS", False, "다른 instance의 덤프"))
            counts = _q(
                tools, target,
                "SELECT (SELECT count(*) FROM pg_catalog.pg_replication_slots "
                "WHERE database = :'db'), (SELECT count(*) FROM pg_catalog.pg_subscription "
                "WHERE subdbid = :'oid'::oid), (SELECT count(*) FROM pg_catalog.pg_prepared_xacts"
                " WHERE database = :'db'), (SELECT count(*) FROM pg_catalog.pg_database d, "
                "pg_catalog.aclexplode(d.datacl) x WHERE d.oid = :'oid'::oid "
                "AND x.grantor <> d.datdba)",
                db=target.database, oid=str(info.oid),
            )[0]
            for value, code in zip(counts[:3], ("LOGICAL_SLOTS_PRESENT", "ACTIVE_SUBSCRIPTIONS",
                                                "PREPARED_XACTS_PRESENT"), strict=True):
                if int(value):
                    findings.append(Finding(code, True, f"{value}건"))
            if int(counts[3]):
                findings.append(Finding("ACL_GRANTOR_FLATTENED", False,
                                        "다른 grantor의 권한은 소유자 grantor로 이월됩니다"))
            for name in (staging, previous):
                if _oid_of(tools, target, name) is not None:
                    findings.append(Finding("NAME_TAKEN", True, name))
            findings += _space_findings(tools, target, int(db["size_bytes"]),
                                        tools.restore_copy_bytes(
                                            dump_path(target.root, manifest)))
            current_revision = hooks.schema_revision(target.database)
            if (current_revision is not None and manifest.schema_revision is not None
                    and current_revision != manifest.schema_revision):
                findings.append(Finding("SCHEMA_REVISION_DIFFERS", False,
                                        "복원 뒤 앱 migration이 필요할 수 있습니다"))
        latched = _latched(target)
        if latched:
            findings.append(Finding("RUN_LATCHED", True, ", ".join(latched)[:200]))
        if check_busy and _instance_lock_holder(tools, target):
            findings.append(Finding("INSTANCE_BUSY", True, "다른 복원·drill이 진행 중입니다"))
    except BackupError as exc:
        findings.append(Finding(exc.code, True, exc.message))
    # token은 manifest 파일 bytes·확인한 경고·복원 병렬 수까지 묶는다: 계획 뒤 manifest가 바뀌거나
    # 경고가 달라지면 `PLAN_CHANGED`다.
    warnings = sorted(f.code for f in findings if not f.blocking)
    digest = hashlib.sha256(json.dumps(
        [sha, current_oid, staging, previous, backup_id, PLAN_TOKEN_VERSION, manifest_sha,
         warnings, target.jobs]).encode()).hexdigest()
    plan = RestorePlan(
        run_id=run_id, backup_id=backup_id, database=target.database, staging=staging,
        previous=previous, confirm_phrase=f"RESTORE {target.database} FROM {backup_id}",
        plan_digest=digest, findings=tuple(findings), notes=tuple(notes),
        current_oid=current_oid, dump_sha256=sha, **summary,
    )
    return plan, loaded


def _space_findings(tools: PgTools, target: SwapTarget, size: int,
                    copy_bytes: int) -> list[Finding]:
    findings = []
    free = tools.free_bytes("data")
    if free is not None and free < int(size * 1.2) + copy_bytes + _margin(free):
        findings.append(Finding("INSUFFICIENT_SPACE", True, "데이터 디렉터리 공간이 부족합니다"))
    wal_free = tools.free_bytes("wal")
    row = _q(tools, target,
             "SELECT pg_catalog.pg_size_bytes(current_setting('max_wal_size')), "
             "pg_catalog.pg_size_bytes(current_setting('wal_keep_size')), "
             "(SELECT COALESCE(last_failed_time > COALESCE(last_archived_time, "
             "'-infinity'::timestamptz), false) FROM pg_catalog.pg_stat_archiver), "
             "(SELECT count(*) FROM pg_catalog.pg_replication_slots WHERE slot_type = 'physical' "
             "AND NOT active)")[0]
    max_wal, keep, archive_failing, idle_slots = int(row[0]), int(row[1]), row[2] == "t", int(
        row[3])
    need = min(max_wal, size) + _margin(wal_free)
    if archive_failing or idle_slots or keep > 0:
        need = size + keep + _margin(wal_free)
    if wal_free is not None and wal_free < need:
        findings.append(Finding("WAL_RETENTION_RISK" if need > min(max_wal, size) + _margin(
            wal_free) else "INSUFFICIENT_SPACE", True, "WAL 공간이 부족합니다"))
    return findings


# --- 잠금 ----------------------------------------------------------------------------------


@contextmanager
def _locks(tools: PgTools, target: SwapTarget, run: _Run | None, app: str) -> Iterator[PgSession]:
    """인스턴스·역할 advisory 잠금을 쥔 maintenance DB 세션."""
    session = tools.session(target.maintenance_db, application_name=app)
    try:
        cls, key = role_advisory_key(target.role)
        rows = session.query(
            f"SELECT pg_try_advisory_lock({ADVISORY_CLASS_INSTANCE}, 0), "
            f"pg_try_advisory_lock({cls}, {key})"
            ", pg_backend_pid(), (SELECT backend_start FROM pg_catalog.pg_stat_activity "
            "WHERE pid = pg_backend_pid())")
        if rows[0][0] != "t" or rows[0][1] != "t":
            raise BackupError("INSTANCE_BUSY", "다른 복원·drill이 진행 중입니다")
        if run is not None:
            run.set(lock_session={"pid": int(rows[0][2]), "backend_start": rows[0][3]})
        yield session
    finally:
        session.close()


def _assert_locked(session: PgSession, target: SwapTarget) -> None:
    rows = session.query(
        "SELECT count(*) FROM pg_catalog.pg_locks WHERE locktype = 'advisory' AND granted "
        f"AND pid = pg_backend_pid() AND classid = {ADVISORY_CLASS_INSTANCE}::oid AND objid = 0")
    if rows[0][0] != "1":
        raise BackupError("LOCK_LOST", "advisory 잠금을 잃었습니다")


# --- 실행 ----------------------------------------------------------------------------------


def _writes(tools: PgTools, target: SwapTarget, oid: int, app: str) -> tuple[int, int]:
    """(행 변경 누계, 엔진 표시 없는 backend 수). 통계는 새로 읽는다."""
    tools.sql(target.maintenance_db, "SELECT pg_catalog.pg_stat_clear_snapshot()",
              application_name=app)
    row = _q(tools, target,
             "SELECT COALESCE((SELECT tup_inserted + tup_updated + tup_deleted "
             "FROM pg_catalog.pg_stat_database WHERE datid = :'o'::oid), 0), "
             "(SELECT count(*) FROM pg_catalog.pg_stat_activity WHERE datid = :'o'::oid "
             "AND backend_type = 'client backend' AND application_name <> :'tag' "
             "AND pid <> pg_backend_pid())",
             app, o=str(oid), tag=app)[0]
    return int(row[0]), int(row[1])


def _swap_names(tools: PgTools, target: SwapTarget, app: str, *, away: str, back: str,
                carry_into: str | None = None) -> None:
    """한 transaction: (재이월) `<db>`→`away`, `back`→`<db>`, `<db>` 연결 허용."""
    script = (_carry_script() if carry_into else "") + (
        "ALTER DATABASE :\"db\" RENAME TO :\"away\";\n"
        "ALTER DATABASE :\"back\" RENAME TO :\"db\";\n"
        "ALTER DATABASE :\"db\" ALLOW_CONNECTIONS true;\n"
    )
    variables = {"db": target.database, "away": away, "back": back}
    if carry_into:
        variables.update(cur=target.database, stg=carry_into)
    tools.sql(target.maintenance_db, script, variables=variables, single_transaction=True,
              application_name=app)


def _ensure_serving(tools: PgTools, target: SwapTarget, app: str,
                    record: dict[str, Any]) -> None:
    try:
        current = _oid_of(tools, target, target.database)
        alternate = "previous" if record["kind"] == "rollback" else "staging"
        if current is not None and current in (
                record["database"]["oid"], (record.get(alternate) or {}).get("oid")):
            _set_connections(tools, target, target.database, True, app)
    except BackupError:
        # ALTER 응답 유실과 미적용은 재개 후 카탈로그에서 구분한다.
        pass


def _serving_matches(tools: PgTools, target: SwapTarget, app: str,
                     expected: int | None) -> bool:
    try:
        rows = _q(tools, target,
                  "SELECT oid, datallowconn FROM pg_catalog.pg_database WHERE datname = :'n'",
                  app, n=target.database)
    except BackupError:
        return False
    return expected is not None and rows == [[str(expected), "t"]]


@contextmanager
def _sigterm_raises() -> Iterator[None]:
    """SIGTERM에도 `finally`(연결 허용·undrain)가 돌게 한다. 주 thread에서만 바꾼다."""
    import signal
    import threading

    if threading.current_thread() is not threading.main_thread() or not hasattr(
            signal, "SIGTERM"):
        yield
        return

    def _raise(signum: int, frame: object) -> None:
        raise SystemExit(128 + signum)

    previous = signal.signal(signal.SIGTERM, _raise)
    try:
        yield
    finally:
        signal.signal(signal.SIGTERM, previous)


def _confirm(given: str, expected: str) -> None:
    if given != expected:
        raise BackupError("CONFIRM_MISMATCH", "확인 문구가 다릅니다")


def _check_reason(reason: str) -> str:
    text = (reason or "").strip()
    if not 5 <= len(text) <= 500:
        raise BackupError("REASON_INVALID", "사유는 5~500자여야 합니다")
    return redact(" ".join(text.split()), limit=500)


def _new_record(kind: str, run_id: str, target: SwapTarget, *, executor: str,
                requester: str | None, reason: str, **extra: Any) -> dict[str, Any]:
    return {"run_id": run_id, "kind": kind, "role": target.role,
            "database": {"name": target.database, "oid": None}, "state": "running",
            "phases": [], "executor": executor, "requester": requester, "reason": reason,
            "started_at": _now(), "finished_at": None, **extra}


def run_restore_swap(
    tools: PgTools,
    target: SwapTarget,
    backup_id: str,
    *,
    run_id: str,
    plan_digest: str,
    confirm: str,
    executor: str,
    reason: str,
    requester: str | None = None,
    hooks: RestoreHooks | None = None,
    on_phase: Callable[[dict[str, Any]], None] | None = None,
    allow_postgis_mismatch: bool = False,
) -> dict[str, Any]:
    """계획을 다시 계산해 같은 token·문구일 때만 교체한다. 끝난 실행 기록을 돌려준다."""
    safe = _SafeHooks(hooks or DbOnlyHooks())
    reason = _check_reason(reason)
    app = _app(run_id)
    with role_lock(target.root, target.role, target.modes):
        plan, manifest = _plan(tools, target, backup_id, run_id=run_id, hooks=safe,
                               allow_postgis_mismatch=allow_postgis_mismatch, check_busy=True)
        if plan.plan_digest != plan_digest:
            raise BackupError("PLAN_CHANGED", "계획이 바뀌었습니다. 다시 확인하세요")
        _confirm(confirm, plan.confirm_phrase)
        if not plan.can_run:
            codes = ",".join(f.code for f in plan.findings if f.blocking)
            raise BackupError("PLAN_BLOCKED", codes)
        if manifest is None:  # can_run이면 manifest를 읽었다
            raise BackupError("MANIFEST_INVALID", "계획에 manifest가 없습니다")
        record = _new_record("restore_swap", run_id, target, executor=executor,
                             requester=requester, reason=reason, backup_id=backup_id,
                             plan_digest=plan_digest,
                             staging={"name": plan.staging, "oid": None},
                             previous={"name": plan.previous, "oid": None})
        record["database"]["oid"] = plan.current_oid
        run = _Run(target, record, on_phase)
        return _execute(tools, target, run, manifest.to_json(),
                        dump_path(target.root, manifest), safe, app)


def _check_restored(tools: PgTools, database: str, dump: Path, app: str,
                    table_count: int) -> None:
    """복원 확인(설계 §5.3·§12.4): 덤프 TOC의 테이블이 모두 생겼는지. 빠지면 `RESTORE_INCOMPLETE`.

    fail-open을 막는다: 파싱한 테이블 수가 manifest `table_count`와 같아야 한다.
    """
    listing = tools.list_toc(dump)
    tables = toc_tables(listing)
    if len(tables) != table_count:
        raise BackupError("RESTORE_INCOMPLETE",
                          f"TOC에서 읽은 테이블 {len(tables)}개가 manifest의 {table_count}개와 "
                          "다릅니다")
    missing = missing_tables(tools, database, tables, application_name=app)
    if missing:
        raise BackupError("RESTORE_INCOMPLETE",
                          f"복원에서 빠진 테이블 {len(missing)}개: {', '.join(missing[:5])}")


def _execute(tools: PgTools, target: SwapTarget, run: _Run, manifest: dict[str, Any],
             dump: Path, hooks: _SafeHooks, app: str) -> dict[str, Any]:
    staging, previous = run.record["staging"]["name"], run.record["previous"]["name"]
    db = manifest["database"]
    drained = False
    switched = False
    phase = "preflight"
    try:
        with _sigterm_raises(), _locks(tools, target, run, app) as session:
            run.phase("preflight", "done")
            phase = "restoring"
            _assert_locked(session, target)
            run.phase(phase, "running")
            tools.sql(target.maintenance_db,
                      "CREATE DATABASE :\"stg\" OWNER :\"own\"" + _create_clause(db),
                      variables=_create_vars(staging, db), application_name=app)
            run.record["staging"]["oid"] = _oid_of(tools, target, staging)
            run.set()
            tools.restore_from(dump, staging, jobs=target.jobs, application_name=app)
            run.phase(phase, "done")

            phase = "carrying"
            _assert_locked(session, target)
            run.phase(phase, "running")
            _carry(tools, target, staging, app)
            run.phase(phase, "done")

            phase = "validating"
            _assert_locked(session, target)
            run.phase(phase, "running")
            tools.sql(staging, "ANALYZE", application_name=app)
            _check_restored(tools, staging, dump, app, manifest["dump"]["table_count"])
            size = int(_scalar(_q(tools, target,
                                  "SELECT pg_catalog.pg_database_size(:'n')", app, n=staging)))
            if size < int(db["size_bytes"]) * 0.5:
                raise BackupError("VALIDATION_FAILED", "복원 크기가 원본의 50% 미만입니다")
            revision = hooks.schema_revision(staging)
            if (revision is not None and manifest.get("schema_revision") is not None
                    and revision != manifest["schema_revision"]):
                raise BackupError("VALIDATION_FAILED", "schema revision이 덤프와 다릅니다")
            result = hooks.validate(staging)
            if not result.ok:
                raise BackupError("VALIDATION_FAILED", result.code or "validate hook")
            run.phase(phase, "done")

            phase = "draining"
            _assert_locked(session, target)
            run.phase(phase, "running")
            drained = True
            result = hooks.drain_recorded(run)
            if not result.ok:
                raise BackupError("DRAIN_FAILED", result.code or "drain hook")
            for name in (target.database, staging):
                _set_connections(tools, target, name, False, app)
            if not _terminate_until_empty(tools, target, [target.database, staging], app):
                raise BackupError("DRAIN_TIMEOUT", "세션이 남아 있습니다")
            # 세션 0인 지금 기준값을 잡는다. commit 직후에 잡으면 그 사이 쓰기를 놓친다.
            baseline = _writes(tools, target, run.record["staging"]["oid"], app)
            run.phase(phase, "done")

            phase = "switching"
            _assert_locked(session, target)
            run.phase(phase, "running")
            old_oid = run.record["database"]["oid"]
            try:
                _swap_names(tools, target, app, away=previous, back=staging,
                            carry_into=staging)
            except BackupError:
                # 연결이 끊겨 commit 여부를 모르면 OID로 판정한다.
                if _name_of(tools, target, run.record["staging"]["oid"]) != target.database:
                    raise
            switched = True
            run.record["previous"]["oid"] = old_oid
            run.set()
            run.phase(phase, "done")
            seen_untagged = _writes(tools, target, run.record["staging"]["oid"], app)[1] > 0

            phase = "verifying"
            run.phase(phase, "running")
            problem = _smoke(tools, target, run, manifest, hooks, app)
            if problem is not None:
                # 연결을 허용한 뒤에는 마지막 통계 조회 직후에도 쓰기가 가능하다.
                # 통계는 진단에만 쓰고, 서비스 DB를 자동으로 바꾸지 않는다.
                after = _writes(tools, target, run.record["staging"]["oid"], app)
                writes = after[0] != baseline[0] or seen_untagged or after[1] > 0
                code = "WRITES_AFTER_SWAP" if writes else "SMOKE_FAILED"
                run.phase(phase, "failed", code, problem)
            else:
                run.phase("verifying", "done")
            drained = False
            if (not _undrain(run, hooks) or problem is not None
                    or not _serving_matches(tools, target, app, run.record["staging"]["oid"])):
                run.finish("failed_latched")
                return run.record
            run.phase("done", "done")
            run.finish("done")
            return run.record
    except BackupError as exc:
        run.phase(phase, "failed", exc.code, exc.message)
        _ensure_serving(tools, target, app, run.record)
        restart_ok = True
        if drained:
            drained = False
            restart_ok = _undrain(run, hooks)
        if (switched or phase == "switching"
                or not _serving_matches(tools, target, app, run.record["database"]["oid"])):
            # 교체 결과가 불확실할 때에도 실제 OID 대조 전에는 정리하지 않는다.
            run.finish("failed_latched")
            return run.record
        _cleanup_failed(tools, target, run, app)
        run.finish("failed" if restart_ok else "failed_latched")
        return run.record
    finally:
        if drained:
            _ensure_serving(tools, target, app, run.record)
            if not _undrain(run, hooks):
                run.finish("failed_latched")


def _smoke(tools: PgTools, target: SwapTarget, run: _Run, manifest: dict[str, Any],
           hooks: RestoreHooks, app: str) -> str | None:
    if _oid_of(tools, target, target.database) != run.record["staging"]["oid"]:
        return "새 DB OID가 다릅니다"
    try:
        tools.sql(target.database, "SELECT 1", application_name=app)
    except BackupError:
        return "새 DB에 연결하지 못했습니다"
    revision = hooks.schema_revision(target.database)
    if (revision is not None and manifest.get("schema_revision") is not None
            and revision != manifest["schema_revision"]):
        return "schema revision이 다릅니다"
    result = hooks.smoke(target.database)
    return None if result.ok else (result.code or "smoke hook 실패")


def _cleanup_failed(tools: PgTools, target: SwapTarget, run: _Run, app: str) -> None:
    """교체 전 실패: staging을 OID로 확인해 지운다. 교체 뒤라면 지우지 않는다."""
    staging = run.record.get("staging") or {}
    try:
        oid = staging.get("oid")
        if oid is None:
            # CREATE 직후 OID 기록 전에 멈췄다. 이름은 실행에서 파생된 것이라 이름으로 찾는다.
            oid = _oid_of(tools, target, staging["name"])
            if oid is None:
                return
        if _name_of(tools, target, oid) == staging["name"]:
            _drop_by_oid(tools, target, staging["name"], oid, app, run.record["run_id"])
    except BackupError:
        pass


def _undrain(run: _Run, hooks: RestoreHooks) -> bool:
    """재개 실패는 원래 실패 단계와 별도로 남긴다."""
    result = hooks.undrain()
    if result.ok:
        return True
    run.set(failed_writers=list(result.failed_writers))
    run.phase("undraining", "failed", "UNDRAIN_FAILED", result.code or "undrain hook")
    return False


# --- 수동 되돌림·latch 해소·삭제 -----------------------------------------------------------


def rollback_restore_swap(
    tools: PgTools,
    target: SwapTarget,
    run_id: str,
    *,
    confirm: str,
    executor: str,
    reason: str,
    requester: str | None = None,
    hooks: RestoreHooks | None = None,
) -> dict[str, Any]:
    """완료된 교체를 되돌린다. 교체 뒤 쓰기는 지금 DB(복원본) 쪽에 남는다(UI가 경고한다)."""
    safe = _SafeHooks(hooks or DbOnlyHooks())
    reason = _check_reason(reason)
    with role_lock(target.root, target.role, target.modes):
        original = load_run(target, run_id)
        previous, staging = original["previous"], original["staging"]
        _confirm(confirm, f"ROLLBACK {target.database} TO {previous['name']}")
        kept = original.get("state") == "failed" and original.get("resolution") == "kept_restored"
        if (original.get("kind") != "restore_swap" or original.get("rolled_back_by")
                or original.get("previous_dropped")
                or (original.get("state") != "done" and not kept)):
            raise BackupError("RUN_STATE", "완료되거나 복원본을 유지한 교체만 되돌릴 수 있습니다")
        new_id = new_run_id()
        app = _app(new_id)
        if _latched(target):
            raise BackupError("RUN_LATCHED", "해소되지 않은 실행 기록이 있습니다")
        record = _new_record("rollback", new_id, target, executor=executor,
                             requester=requester, reason=reason, parent_run_id=run_id,
                             staging={"name": staging["name"], "oid": staging["oid"]},
                             previous={"name": previous["name"], "oid": previous["oid"]})
        record["database"]["oid"] = staging["oid"]
        if (_runs_dir(target) / f"{new_id}.json").exists():
            raise BackupError("RUN_EXISTS", "같은 run_id의 실행 기록이 이미 있습니다")
        # 사전 검증 중 죽어도 오래된 부모로부터 해소 불가능한 실행이 생기지 않게 한다.
        run = _Run.resume(target, record)
        drained = False
        try:
            with _sigterm_raises(), _locks(tools, target, None, app) as session:
                # 확인은 잠금 안에서 한다(확인과 rename 사이 경쟁 방지).
                if (_oid_of(tools, target, previous["name"]) != previous["oid"]
                        or _oid_of(tools, target, target.database) != staging["oid"]):
                    raise BackupError("NAME_TAKEN", "이전 DB 또는 현재 DB가 실행 기록과 다릅니다")
                if _oid_of(tools, target, staging["name"]) is not None:
                    raise BackupError("NAME_TAKEN", staging["name"])
                owner = session.query(
                    "SELECT pg_backend_pid(), backend_start FROM pg_catalog.pg_stat_activity "
                    "WHERE pid = pg_backend_pid()")
                record["lock_session"] = {"pid": int(owner[0][0]), "backend_start": owner[0][1]}
                run.phase("draining", "running")
                drained = True
                result = safe.drain_recorded(run)
                if not result.ok:
                    raise BackupError("DRAIN_FAILED", result.code or "drain hook")
                _set_connections(tools, target, target.database, False, app)
                if not _terminate_until_empty(tools, target, [target.database], app):
                    raise BackupError("DRAIN_TIMEOUT", "세션이 남아 있습니다")
                run.phase("draining", "done")
                _assert_locked(session, target)
                run.phase("switching", "running")
                _swap_names(tools, target, app, away=staging["name"], back=previous["name"])
                _set_connections(tools, target, staging["name"], False, app)
                run.phase("switching", "done")
                run.phase("verifying", "running")
                ok = (_oid_of(tools, target, target.database) == previous["oid"]
                      and safe.smoke(target.database).ok)
                if not ok:
                    run.phase("verifying", "failed", "SMOKE_FAILED")
                else:
                    run.phase("verifying", "done")
                drained = False
                if (not _undrain(run, safe) or not ok
                        or not _serving_matches(tools, target, app, previous["oid"])):
                    run.finish("failed_latched")
                    return run.record
                original["rolled_back_by"] = new_id
                _write_run(target, original)
                run.finish("done")
                return run.record
        except BackupError as exc:
            if not run.record["phases"]:
                # 실패한 사전 검사의 첫 영속 기록부터 종료 상태로 남긴다.
                run.record.update(state="failed", finished_at=_now())
                run.phase("preflight", "failed", exc.code, exc.message)
                return run.record
            run.phase(run.record["phases"][-1]["name"], "failed", exc.code, exc.message)
            uncertain = any(p["name"] == "switching" for p in run.record["phases"])
            if not drained and not uncertain:
                # 아직 연결을 막지 않았다. 더 최근 교체의 서비스 DB는 건드리지 않는다.
                run.finish("failed")
                return run.record
            _ensure_serving(tools, target, app, run.record)
            restart_ok = True
            if drained:
                drained = False
                restart_ok = _undrain(run, safe)
            serving = _serving_matches(tools, target, app, staging["oid"])
            run.finish("failed" if restart_ok and serving and not uncertain else "failed_latched")
            return run.record
        finally:
            if drained:
                _ensure_serving(tools, target, app, run.record)
                if not _undrain(run, safe):
                    run.finish("failed_latched")


def _terminate_run_backends(tools: PgTools, target: SwapTarget, record: dict[str, Any]) -> int:
    lock = record.get("lock_session") or {}
    rows = _q(
        tools, target,
        "SELECT count(pg_catalog.pg_terminate_backend(pid)) FROM pg_catalog.pg_stat_activity "
        "WHERE pid <> pg_backend_pid() AND (application_name = :'tag' "
        "OR (pid::text = :'pid' AND backend_start::text = :'bs'))",
        tag=_app(record["run_id"]), pid=str(lock.get("pid", -1)),
        bs=str(lock.get("backend_start", "")),
    )
    return int(rows[0][0])


def _resolve_rollback(tools: PgTools, target: SwapTarget, run: _Run, safe: RestoreHooks,
                      executor: str, app: str, current: int | None) -> dict[str, Any]:
    record = run.record
    previous, staging = record["previous"], record["staging"]
    parent = load_run(target, record["parent_run_id"])
    if (parent.get("kind") != "restore_swap" or current is None
            or parent.get("rolled_back_by") not in (None, record["run_id"])
            or any(parent[key].get(field) != record[key].get(field)
                   for key in ("previous", "staging") for field in ("name", "oid"))):
        raise BackupError("RUN_STATE", "되돌림의 원본 실행을 확인할 수 없습니다")
    switched = current == previous["oid"]
    other, absent = (staging, previous) if switched else (previous, staging)
    if ((not switched and current != staging["oid"]) or other["oid"] is None
            or _oid_of(tools, target, other["name"]) != other["oid"]
            or _oid_of(tools, target, absent["name"]) is not None):
        raise BackupError("RUN_STATE", "되돌림 대상 DB의 이름과 OID가 다릅니다")
    _set_connections(tools, target, other["name"], False, app)
    _ensure_serving(tools, target, app, record)
    if not safe.smoke(target.database).ok:
        run.phase("verifying", "failed", "SMOKE_FAILED")
        run.finish("failed_latched")
        return record
    if not _undrain(run, safe) or not _serving_matches(tools, target, app, current):
        run.finish("failed_latched")
        return record
    if switched:
        parent["rolled_back_by"] = record["run_id"]
        _write_run(target, parent)
    run.set(resolved_by=executor, resolved_at=_now(), ever_latched=True, serving_oid=current,
            resolution="rollback_completed" if switched else "not_swapped")
    run.finish("done" if switched else "failed")
    return record


def resolve_latched_run(
    tools: PgTools,
    target: SwapTarget,
    run_id: str,
    *,
    confirm: str,
    executor: str,
    hooks: RestoreHooks | None = None,
) -> dict[str, Any]:
    """멈춘 실행을 카탈로그 기준으로 복구한다(설계 §5.6 표).

    역할 잠금을 잡지 못하면(`ROLE_BUSY`) 원래 프로세스가 살아 있는 것이므로 거부한다.
    교체 뒤 쓰기가 있었던 실행은 자동으로 되돌리지 않는다(쓰기를 staging 쪽에 버리지 않는다).
    """
    safe = _SafeHooks(hooks or DbOnlyHooks())
    _confirm(confirm, f"RESOLVE {run_id}")
    app = _app(new_run_id())
    with role_lock(target.root, target.role, target.modes):
        record = load_run(target, run_id)
        if record.get("state") not in ("running", "failed_latched"):
            raise BackupError("RUN_STATE", "latch된 실행이 아닙니다")
        _terminate_run_backends(tools, target, record)
        run = _Run.resume(target, record)
        with _sigterm_raises(), _locks(tools, target, None, app):
            staging = record.get("staging") or {}
            current = _oid_of(tools, target, target.database)
            if record.get("kind") == "rollback":
                return _resolve_rollback(tools, target, run, safe, executor, app, current)
            swapped = (record.get("kind") == "restore_swap" and staging.get("oid") is not None
                       and current == staging["oid"])
            if swapped:
                previous = record["previous"]
                expected = record["database"].get("oid")
                if expected is None or _oid_of(tools, target, previous["name"]) != expected:
                    raise BackupError("RUN_STATE", "이전 DB의 OID를 확인할 수 없습니다")
                if previous.get("oid") is None:
                    run.set(previous={**previous, "oid": expected})
                elif previous["oid"] != expected:
                    raise BackupError("RUN_STATE", "이전 DB의 OID가 기록과 다릅니다")
                manifest = load_manifest(target.root, target.role, record["backup_id"]).to_json()
                problem = _smoke(tools, target, run, manifest, safe, app)
            elif record.get("kind") == "restore_swap" and (
                current is None or current != record["database"].get("oid")
            ):
                raise BackupError("RUN_STATE", "서비스 DB의 OID가 기록과 다릅니다")
            _ensure_serving(tools, target, app, run.record)
            if not _undrain(run, safe) or not _serving_matches(tools, target, app, current):
                run.finish("failed_latched")
                return run.record
            if swapped:
                run.set(resolved_by=executor, resolved_at=_now(), ever_latched=True,
                        resolution="kept_restored" if problem else "smoke_passed")
                run.finish("done" if problem is None else "failed")
                return run.record
            if record.get("kind") == "restore_swap":
                _cleanup_failed(tools, target, run, app)
            run.set(resolved_by=executor, resolved_at=_now(), resolution="not_swapped",
                    serving_oid=current)
            run.finish("failed")
            return run.record


def drop_previous(tools: PgTools, target: SwapTarget, run_id: str, *, confirm: str,
                  executor: str) -> bool:
    """실행 기록의 이전 DB를 OID 확인 뒤 지운다."""
    app = _app(new_run_id())
    with role_lock(target.root, target.role, target.modes), _locks(tools, target, None, app):
        record = load_run(target, run_id)
        previous = record.get("previous") or {}
        _confirm(confirm, f"DROP {previous.get('name')}")
        if record.get("state") not in ("done", "rolled_back") or previous.get(
                "oid") is None:
            raise BackupError("RUN_STATE", "완료된 실행의 이전 DB만 지울 수 있습니다")
        return _drop_candidate(tools, target, app, record, "previous", previous, executor)


def _drop_candidate(tools: PgTools, target: SwapTarget, app: str, record: dict[str, Any],
                    kind: str, entry: dict[str, Any], executor: str) -> bool:
    """역할·인스턴스 잠금 안에서 미해결 되돌림의 양쪽 DB를 보존한다."""
    run_id = record["run_id"]
    if _latched(target):
        return False
    if kind != "drill" and not _closed(tools, target, entry["oid"], app):
        return False
    dropped = _drop_by_oid(tools, target, entry["name"], entry["oid"], app, run_id)
    if dropped and kind == "previous":
        record["previous_dropped"] = {"by": executor, "at": _now()}
        _write_run(target, record)
    return dropped


def _closed(tools: PgTools, target: SwapTarget, oid: int, app: str) -> bool:
    rows = _q(tools, target,
              "SELECT datallowconn FROM pg_catalog.pg_database WHERE oid = :'o'::oid",
              app, o=str(oid))
    return bool(rows) and rows[0][0] == "f"


def _process_alive(target: SwapTarget) -> bool:
    try:
        with role_lock(target.root, target.role, target.modes):
            return False
    except BackupError as exc:
        return exc.code == "ROLE_BUSY"


def check_serving(tools: PgTools, target: SwapTarget) -> dict[str, Any]:
    """감시용: `<db>`가 연결을 받는지와 latch된 실행.

    `running` 기록은 역할 잠금이 비어 있을 때(실행 프로세스가 없을 때)만 latch로 센다.
    """
    rows = _q(tools, target,
              "SELECT oid, datallowconn FROM pg_catalog.pg_database WHERE datname = :'n'",
              n=target.database)
    alive = _process_alive(target)
    latched = [r["run_id"] for r in _scan_runs(target) if r.get("kind") != "drill" and (
        r.get("state") == "failed_latched" or (r.get("state") == "running" and not alive))]
    exists = bool(rows)
    allow = exists and rows[0][1] == "t"
    return {"database": target.database, "exists": exists, "allow_connections": allow,
            "oid": int(rows[0][0]) if rows else None, "latched_runs": latched,
            "running": alive, "ok": allow and not latched}


# --- drill·DB 보존 정리 --------------------------------------------------------------------


def drill_backup(tools: PgTools, target: SwapTarget, backup_id: str, *,
                 hooks: RestoreHooks | None = None) -> VerifyResult:
    """scratch DB에 복원해 확인하고 항상 지운다(설계 §4.4)."""
    hooks = hooks or DbOnlyHooks()
    base = verify_backup(tools, target.root, target.role, backup_id, level="toc",
                         trust=target.trust, block_untrusted=True)
    if not base.ok:
        return VerifyResult(False, "drill", base.findings, base.trusted)
    findings = list(base.findings)
    hooks = _SafeHooks(hooks)
    run_id = new_run_id()
    app = _app(run_id)
    name = drill_name(target.database, run_id)
    oid: int | None = None
    run = _Run(target, _new_record("drill", run_id, target, executor="drill", requester=None,
                                   reason="drill", backup_id=backup_id,
                                   staging={"name": name, "oid": None}), None)
    try:
        loaded = load_manifest(target.root, target.role, backup_id)
        dump = dump_path(target.root, loaded)
        manifest = loaded.to_json()
        db = manifest["database"]
        with role_lock(target.root, target.role, target.modes), \
                _locks(tools, target, run, app) as session:
            findings += _space_findings(tools, target, int(db["size_bytes"]),
                                        tools.restore_copy_bytes(dump))
            if any(f.blocking for f in findings):
                run.finish("failed")
                return VerifyResult(False, "drill", tuple(findings), base.trusted)
            try:
                tools.sql(target.maintenance_db,
                          "CREATE DATABASE :\"stg\" OWNER :\"own\"" + _create_clause(db),
                          variables=_create_vars(name, db), application_name=app)
                oid = _oid_of(tools, target, name)
                run.record["staging"]["oid"] = oid
                run.set()
                tools.restore_from(dump, name, jobs=target.jobs, application_name=app)
                tools.sql(name, "ANALYZE", application_name=app)
                try:
                    _check_restored(tools, name, dump, app, manifest["dump"]["table_count"])
                except BackupError as exc:
                    findings.append(Finding(exc.code, True, exc.message))
                size = int(_scalar(_q(tools, target, "SELECT pg_catalog.pg_database_size(:'n')",
                                      app, n=name)))
                if size < int(db["size_bytes"]) * 0.5:
                    findings.append(Finding("VALIDATION_FAILED", True, "복원 크기가 50% 미만"))
                revision = hooks.schema_revision(name)
                if (revision is not None and manifest.get("schema_revision") is not None
                        and revision != manifest["schema_revision"]):
                    findings.append(Finding("VALIDATION_FAILED", True,
                                            "schema revision이 다릅니다"))
                result = hooks.validate(name)
                if not result.ok:
                    findings.append(Finding("VALIDATION_FAILED", True,
                                            result.code or "validate"))
            finally:
                # 잠금을 쥔 채 지운다. 실패하면 실행 기록의 OID로 보존 정리가 다시 지운다.
                if oid is None:
                    oid = _oid_of(tools, target, name)
                if oid is not None:
                    _assert_locked(session, target)
                    _drop_by_oid(tools, target, name, oid, app, run_id)
                run.finish("done")
    except BackupError as exc:
        findings.append(Finding(exc.code, True, exc.message))
        if run.record["state"] == "running":
            run.finish("failed")
    return VerifyResult(not any(f.blocking for f in findings), "drill", tuple(findings),
                        base.trusted)


def gc_databases(tools: PgTools, target: SwapTarget, policy: RetentionPolicy, *,
                 drop_databases: bool = False,
                 now: datetime | None = None) -> list[dict[str, Any]]:
    """끝난 실행의 남은 staging·drill·기한 지난 이전 DB를 보고(·삭제)한다.

    - 실패·되돌림 실행의 staging(복원본)은 조사용으로 `previous_keep` 동안 남긴다.
    - latch된 적 있거나 교체 뒤 쓰기가 있었던 실행의 DB는 건드리지 않는다.
    - 지우는 DB는 그 실행에서 파생된 이름이고, 이름→OID가 기록과 같고, 연결을 받지 않아야
      한다.
    """
    current = now or datetime.now(UTC)
    report = []
    app = _app(new_run_id())
    alive = _process_alive(target)
    for record in _scan_runs(target, strict=drop_databases):
        state = record.get("state")
        finished = record.get("finished_at") or record.get("started_at")
        try:
            age = current - datetime.strptime(str(finished), "%Y-%m-%dT%H:%M:%SZ").replace(
                tzinfo=UTC)
        except (TypeError, ValueError):
            continue
        if record.get("ever_latched"):
            continue
        candidates = []
        staging = record.get("staging") or {}
        previous = record.get("previous") or {}
        if record.get("kind") == "drill":
            stale = state == "running" and age >= policy.stale_partial_after and not alive
            if staging.get("oid") is not None and (state != "running" or stale):
                candidates.append(("drill", staging))
        elif record.get("kind") == "restore_swap":
            if (state in ("failed", "rolled_back") and staging.get("oid") is not None
                    and age >= policy.previous_keep):
                candidates.append(("staging", staging))
            if (state == "done" and previous.get("oid") is not None
                    and not record.get("previous_dropped") and age >= policy.previous_keep):
                candidates.append(("previous", previous))
        for kind, entry in candidates:
            if _oid_of(tools, target, entry["name"]) != entry["oid"]:
                continue
            item = {"run_id": record["run_id"], "kind": kind, "name": entry["name"],
                    "oid": entry["oid"], "dropped": False}
            if drop_databases:
                with role_lock(target.root, target.role, target.modes), \
                        _locks(tools, target, None, app):
                    # 보고용 목록을 읽은 뒤 실행 상태가 바뀌었다면 다음 정리로 미룬다.
                    if load_run(target, record["run_id"]) == record:
                        item["dropped"] = _drop_candidate(
                            tools, target, app, record, kind, entry, "gc")
            report.append(item)
    return report
