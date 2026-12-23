# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Youn-sok Choi (digitie)
"""DB 백업 엔진 — manifest v2·백업·검증·보존 정리.

설계는 `docs/architecture/backup-restore.md`.

표준 라이브러리만 쓴다. Manager가 `services/_common/`에 같은 bytes로 두고 쓸 수 있어야 하므로
`kortravelcommon`의 다른 모듈을 import하지 않는다(시험이 import 목록을 검사한다).

DB 하나 = 백업 하나. artifact 배치(설계 §4.1):

    <root>/<role>/<backup_id>/{db.dir/…, manifest.json, SHA256SUMS}   # directory(기본)
    <root>/<role>/<backup_id>/{db.dump, manifest.json, SHA256SUMS}    # custom(명시 선택)

형식은 manifest v2 하나다. 기본 출력은 directory(`pg_dump --jobs`)이고, custom 한 파일은
`create_backup(dump_format="custom")`로 고른다(어댑터가 directory 출력 hook을 아직 못 줄 때).
`schema_version`이 2가 아닌 artifact(옛 1·모르는 3 이상 등)는 `MANIFEST_UNSUPPORTED`로
`unreadable`이고 보존 정리가 지우지 않는다(설계 §12).

도구는 `PgTools`가 실행한다. 기본 `LocalPgTools`는 로컬 `pg_dump`·`pg_restore`·`psql`을 argv로
실행하고(shell 없음) 비밀번호는 `PGPASSFILE`·`PGSERVICEFILE`로만 받는다.
"""

from __future__ import annotations

import difflib
import errno
import hashlib
import json
import os
import re
import secrets
import shutil
import stat
import subprocess
import time
import zlib
from collections.abc import Iterator, Mapping, Sequence
from contextlib import ExitStack, contextmanager, suppress
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal, Protocol

__all__ = [
    "ADVISORY_CLASS_INSTANCE",
    "ADVISORY_CLASS_ROLE",
    "BACKUP_ENGINE_VERSION",
    "DUMP_DIR_NAME",
    "DUMP_FORMATS",
    "DUMP_NAME",
    "MANIFEST_KIND",
    "MAX_DUMP_FILES",
    "SCHEMA_VERSION",
    "SUPPORTED_FEATURES",
    "SUPPORTED_SCHEMA_VERSIONS",
    "BackupError",
    "ArtifactModes",
    "BackupRecord",
    "DatabaseInfo",
    "Finding",
    "GcResult",
    "LocalPgTools",
    "Manifest",
    "PgSession",
    "PgTools",
    "RetentionPolicy",
    "TrustPolicy",
    "VerifyResult",
    "artifact_files",
    "check_trust",
    "content_digest",
    "create_backup",
    "dump_bytes",
    "dump_path",
    "estimate_backup_bytes",
    "gc_backups",
    "list_backups",
    "load_manifest",
    "missing_tables",
    "read_database_info",
    "redact",
    "role_advisory_key",
    "role_lock",
    "toc_digest",
    "toc_tables",
    "verify_backup",
]

MANIFEST_KIND = "kor-travel-db-backup"
#: manifest 판. 읽기·쓰기 모두 이 판 하나다(그 밖은 `MANIFEST_UNSUPPORTED`).
SCHEMA_VERSION = 2
SUPPORTED_SCHEMA_VERSIONS = (SCHEMA_VERSION,)
#: manifest v2 `engine_version`에 남는 작성 엔진 판(형식 판과 따로 센다).
BACKUP_ENGINE_VERSION = "2"
DUMP_NAME = "db.dump"
DUMP_DIR_NAME = "db.dir"
DUMP_FORMATS = ("directory", "custom")
#: 한 덤프가 가질 수 있는 파일 수 상한(큰 객체가 많은 DB의 directory 출력 보호, 설계 §12.8).
MAX_DUMP_FILES = 50_000
# 최대 5만 개의 덤프 파일 목록과 서식을 수용하되 손상된 메타데이터는 제한한다.
_MAX_METADATA_BYTES = 32 * 1024 * 1024
#: 이 엔진이 이해하는 manifest v2 `requires` 기능 이름. 지금은 없다(`requires: []`만 쓴다).
SUPPORTED_FEATURES: frozenset[str] = frozenset()
MANIFEST_NAME = "manifest.json"
SUMS_NAME = "SHA256SUMS"
ADVISORY_CLASS_ROLE = 0x6B746462  # 'ktdb'
ADVISORY_CLASS_INSTANCE = 0x6B746469  # 'ktdi'
GIB = 1024**3

# 끝은 `$`가 아니라 `\Z`다: `$`는 끝의 줄바꿈 하나를 더 받는다(`"x` + 줄바꿈).
_IDENT = re.compile(r"^[a-z_][a-z0-9_]{0,62}\Z")
_ROLE = re.compile(r"^[a-z][a-z0-9_]{0,62}\Z")
_BACKUP_ID = re.compile(r"^[0-9]{8}T[0-9]{6}Z-[0-9a-f]{8}\Z")
_LABEL_KEY = re.compile(r"^[a-z][a-z0-9_.-]{0,63}\Z")
_FEATURE = _LABEL_KEY
_SHA = re.compile(r"^[0-9a-f]{64}\Z")
_RETENTION = ("default", "scheduled", "pinned")
_COMPRESSION = re.compile(r"^(?:zstd|gzip|lz4):[0-9]{1,2}\Z|^none\Z")
# artifact 안 상대 경로: 최상위 파일 또는 한 단계 하위 디렉터리의 파일. 점으로 시작하는 이름·
# `..`·빈 조각·역슬래시는 없다.
_NAME_PART = r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}"
_REL_PATH = re.compile(rf"^{_NAME_PART}(?:/{_NAME_PART})?\Z")
_DIR_MEMBER = re.compile(rf"^{re.escape(DUMP_DIR_NAME)}/{_NAME_PART}\Z")
_MAX_JOBS = 32


class BackupError(Exception):
    """제한된 코드와 가린 한 줄 메시지를 가진 실패."""

    def __init__(self, code: str, message: str = "") -> None:
        # str(exc)·traceback에도 가린 문장만 남긴다(도구 stderr 원문 금지).
        self.code = code
        self.message = redact(message)
        super().__init__(f"{code}: {self.message}" if self.message else code)


def _ident(value: str, what: str) -> str:
    if not isinstance(value, str) or not _IDENT.match(value) or len(value.encode()) > 63:
        raise BackupError("NAME_INVALID", f"{what} 이름 형식이 올바르지 않습니다")
    return value


def _role(value: str) -> str:
    if not isinstance(value, str) or not _ROLE.match(value):
        raise BackupError("NAME_INVALID", "역할 이름 형식이 올바르지 않습니다")
    return value


def quote_ident(value: str) -> str:
    """검증한 식별자만 큰따옴표로 감싼다."""
    return '"' + _ident(value, "식별자") + '"'


_REDACTIONS = (
    (re.compile(r"postgres(?:ql)?(?:\+\w+)?://[^\s'\"]+"), "postgresql://[REDACTED]"),
    (re.compile(r"(password\s*=\s*)\S+", re.IGNORECASE), r"\1[REDACTED]"),
    (re.compile(r"/(?:home|root|Users)/[^/\s]+"), "/~"),
)


def redact(text: str, limit: int = 200) -> str:
    """연결 문자열·비밀번호·홈 디렉터리를 가린 첫 줄(`limit`자)."""
    line = (text or "").strip().splitlines()[0] if (text or "").strip() else ""
    for pattern, replacement in _REDACTIONS:
        line = pattern.sub(replacement, line)
    return line[:limit]


@dataclass(frozen=True)
class Finding:
    code: str
    blocking: bool
    message: str = ""

    def to_json(self) -> dict[str, Any]:
        return {"code": self.code, "blocking": self.blocking, "message": self.message}


# --- 도구 어댑터 ---------------------------------------------------------------------------


class PgSession(Protocol):
    def query(self, script: str) -> list[list[str]]:
        ...

    def close(self) -> None:
        ...


class PgTools(Protocol):
    """도구 실행 어댑터(설계 §3.1). 반환 행은 `psql -At`의 열 목록이다.

    `dump_directory_to`는 directory 형식 백업에만 쓴다(없으면 `FORMAT_UNSUPPORTED`).

    디렉터리 계약(설계 §12.4): v2 directory 덤프에서 `list_toc`·`restore_from`·
    `restore_copy_bytes`의 `host_path`는 파일이 아니라 **디렉터리**(`db.dir`)다.
    `restore_copy_bytes`는 컨테이너로 복사한다면 트리의 파일 크기 합(`dump_bytes`)을 돌려준다.

    선택 hook(설계 §12.1): `prepare_output(partial)`는 directory 덤프 직전에, `adopt_output(path)`는
    덤프 직후와 실패한 덤프의 partial을 지우기 직전에 부른다(컨테이너 uid가 쓰는 어댑터가 partial을
    쓰게 하고 출력의 소유자를 실행 uid로 돌려받는 용도). `adopt_output`은 멱등이고 없는 경로에도
    안전해야 한다. 어댑터가 클래스 속성 `needs_output_hooks = True`를 선언하면 두 메서드가
    필수이고, 없으면 `OUTPUT_HOOK_MISSING`이다.
    """

    def dump_to(self, database: str, host_path: Path, *, compression: str,
                no_owner: bool) -> None: ...

    def dump_directory_to(self, database: str, host_path: Path, *, compression: str,
                          jobs: int, no_owner: bool) -> None: ...

    def list_toc(self, host_path: Path) -> str: ...

    def restore_from(self, host_path: Path, database: str, *, jobs: int,
                     application_name: str) -> None: ...

    def restore_copy_bytes(self, host_path: Path) -> int: ...

    def sql(self, database: str, script: str, *, variables: Mapping[str, str] | None = None,
            single_transaction: bool = False,
            application_name: str = "ktdb") -> list[list[str]]: ...

    def session(self, database: str, *, application_name: str) -> PgSession: ...

    def free_bytes(self, kind: Literal["backup", "data", "wal"]) -> int | None: ...

    def tool_majors(self) -> dict[str, int]: ...


_SEP = "\x1f"
_ALLOWED_ENV = ("PGHOST", "PGPORT", "PGUSER", "PGPASSFILE", "PGSERVICEFILE", "PGSERVICE",
                "PGSSLMODE", "PGCONNECT_TIMEOUT", "PATH", "HOME")


def _tool_failure(code: str, completed: subprocess.CompletedProcess[bytes]) -> BackupError:
    # stderr에 COPY 행이 섞일 수 있어 첫 줄만, 가린 뒤 남긴다.
    return BackupError(code, completed.stderr.decode(errors="replace"))


def _parse_rows(output: str) -> list[list[str]]:
    return [line.split(_SEP) for line in output.splitlines() if line != ""]


def _psql_variables(variables: Mapping[str, str] | None) -> list[str]:
    argv: list[str] = []
    for key, value in (variables or {}).items():
        if not re.fullmatch(r"[a-z_][a-z0-9_]{0,30}", key):
            raise BackupError("NAME_INVALID", "psql 변수 이름 형식이 올바르지 않습니다")
        if "\n" in value or "\x00" in value:
            raise BackupError("NAME_INVALID", "psql 변수 값에 줄바꿈을 넣을 수 없습니다")
        argv += ["-v", f"{key}={value}"]
    return argv


class _LocalSession:
    """실행 동안 열어 두는 psql 세션. 스크립트마다 끝 표시를 출력해 결과를 나눈다."""

    def __init__(self, argv: list[str], env: dict[str, str]) -> None:
        # stderr는 읽지 않으므로 버린다(채워진 pipe로 세션이 멈추지 않게). 실패는 LOCK_LOST로 본다.
        self._proc = subprocess.Popen(  # noqa: S603 - argv 목록, shell 없음
            argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            env=env, text=True, bufsize=1,
        )
        self._n = 0

    def query(self, script: str) -> list[list[str]]:
        if self._proc.poll() is not None or self._proc.stdin is None or self._proc.stdout is None:
            raise BackupError("LOCK_LOST", "잠금 세션이 끝났습니다")
        self._n += 1
        marker = f"__ktdb_end_{self._n}_{secrets.token_hex(4)}__"
        self._proc.stdin.write(f"{script.rstrip().rstrip(';')};\n\\echo {marker}\n")
        self._proc.stdin.flush()
        lines: list[str] = []
        while True:
            line = self._proc.stdout.readline()
            if line == "":
                raise BackupError("LOCK_LOST", "잠금 세션이 끝났습니다")
            if line.rstrip("\n") == marker:
                break
            lines.append(line.rstrip("\n"))
        return _parse_rows("\n".join(lines))

    def close(self) -> None:
        if self._proc.poll() is None:
            try:
                if self._proc.stdin is not None:
                    self._proc.stdin.close()
                self._proc.wait(timeout=5)
            except (OSError, subprocess.TimeoutExpired):
                self._proc.kill()
                self._proc.wait()


def _conninfo(database: str, application_name: str) -> str:
    """`--dbname` 연결 문자열. 실행 표시(application_name)를 환경이 아니라 argv로 넘겨
    `docker exec` 같은 argv 접두사로 감싸도 유지된다. 두 값은 검증된 식별자·실행 표시다."""
    _ident(database, "DB")
    if not re.fullmatch(r"ktdb(?::[0-9A-Za-z-]{1,40})?", application_name):
        raise BackupError("NAME_INVALID", "application_name 형식이 올바르지 않습니다")
    return f"dbname={database} application_name={application_name}"


@dataclass
class LocalPgTools:
    """PostgreSQL 도구 실행. 연결은 `PGHOST`·`PGPORT`·`PGUSER`·`PGPASSFILE` 등 환경으로 준다.

    - `PGPASSWORD`는 이 도구 설정으로 받지 않고 프로세스 환경에 있어도 자식에게 넘기지 않는다.
    - `argv_prefix`를 주면 모든 도구를 그 접두사로 감싼다(예 Manager
      `["docker", "exec", "-i", "--user", "postgres", "<컨테이너>"]`).
      덤프는 stdout, TOC는 stdin으로 주고받으므로 그대로 동작한다. `restore_from`은
      도구가 파일을 직접 읽어야 하므로(`--jobs`)
      `container_path()`·`restore_copy_bytes()`를 하위 클래스가 바꾼다.
    """

    bin_dir: Path | None = None
    env: Mapping[str, str] = field(default_factory=dict)
    backup_dir: Path | None = None
    data_dir: Path | None = None
    wal_dir: Path | None = None
    timeout: float = 6 * 3600
    argv_prefix: Sequence[str] = ()

    def __post_init__(self) -> None:
        if "PGPASSWORD" in self.env:
            raise BackupError("INSECURE_PASSWORD", "PGPASSWORD 대신 PGPASSFILE을 쓰세요")

    def _bin(self, name: str) -> list[str]:
        return [*self.argv_prefix, str(self.bin_dir / name) if self.bin_dir else name]

    def _env(self) -> dict[str, str]:
        base = {key: os.environ[key] for key in _ALLOWED_ENV if key in os.environ}
        base.update({k: v for k, v in self.env.items() if k in _ALLOWED_ENV})
        base["LC_ALL"] = "C"
        return base

    def container_path(self, host_path: Path) -> str:
        """도구가 읽을 경로. 로컬 실행은 호스트 경로 그대로."""
        return str(host_path)

    def _run(self, argv: list[str], code: str, *, stdout: Any = subprocess.PIPE,
             stdin: Any = None) -> subprocess.CompletedProcess[bytes]:
        try:
            completed = subprocess.run(  # noqa: S603 - argv 목록, shell 없음
                argv, stdout=stdout, stdin=stdin, stderr=subprocess.PIPE, env=self._env(),
                timeout=self.timeout, check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise BackupError(code, "도구 실행 시간이 초과됐습니다") from exc
        except OSError as exc:
            raise BackupError(code, type(exc).__name__) from exc
        if completed.returncode != 0:
            raise _tool_failure(code, completed)
        return completed

    def dump_to(self, database: str, host_path: Path, *, compression: str,
                no_owner: bool) -> None:
        argv = [*self._bin("pg_dump"), "--format=custom", f"--compress={compression}",
                "--no-sync", "--dbname", _conninfo(database, "ktdb")]
        if no_owner:
            argv += ["--no-owner", "--no-privileges"]
        fd = os.open(host_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as handle:
            self._run(argv, "DUMP_FAILED", stdout=handle)
            handle.flush()
            os.fsync(handle.fileno())

    def dump_directory_to(self, database: str, host_path: Path, *, compression: str,
                          jobs: int, no_owner: bool) -> None:
        """`pg_dump --format=directory --jobs N`. 도구가 경로에 직접 쓰므로 `container_path`를
        쓴다. 대상 디렉터리는 아직 없어야 한다(pg_dump가 만든다)."""
        if type(jobs) is not int or not 1 <= jobs <= _MAX_JOBS:
            raise BackupError("NAME_INVALID", f"jobs는 1~{_MAX_JOBS}여야 합니다")
        argv = [*self._bin("pg_dump"), "--format=directory", f"--jobs={jobs}",
                f"--compress={compression}", "--no-sync",
                f"--file={self.container_path(host_path)}",
                "--dbname", _conninfo(database, "ktdb")]
        if no_owner:
            argv += ["--no-owner", "--no-privileges"]
        self._run(argv, "DUMP_FAILED", stdout=subprocess.DEVNULL)

    def list_toc(self, host_path: Path) -> str:
        if host_path.is_dir():
            # directory 덤프는 stdin으로 줄 수 없다(toc.dat와 데이터 파일이 따로 있다).
            return self._run([*self._bin("pg_restore"), "--list",
                              self.container_path(host_path)], "TOC_UNREADABLE").stdout.decode()
        with host_path.open("rb") as handle:
            return self._run([*self._bin("pg_restore"), "--list"], "TOC_UNREADABLE",
                             stdin=handle).stdout.decode()

    def restore_from(self, host_path: Path, database: str, *, jobs: int,
                     application_name: str) -> None:
        self._run([*self._bin("pg_restore"), "--exit-on-error", f"--jobs={jobs}",
                   "--dbname", _conninfo(database, application_name),
                   self.container_path(host_path)], "RESTORE_FAILED")

    def restore_copy_bytes(self, host_path: Path) -> int:
        return 0

    def prepare_output(self, partial: Path) -> None:
        """directory 덤프 직전에 엔진이 부른다. 로컬 실행은 실행 uid가 쓰므로 할 일이 없다."""

    def adopt_output(self, host_path: Path) -> None:
        """덤프 직후(와 실패한 덤프를 지우기 직전)에 엔진이 부른다. 로컬 실행은 실행 uid가 이미
        소유자라 할 일이 없다."""

    def _psql_argv(self, database: str, variables: Mapping[str, str] | None,
                   application_name: str) -> list[str]:
        return [*self._bin("psql"), "-X", "--no-psqlrc", "-v", "ON_ERROR_STOP=1", "-q", "-At",
                "-F", _SEP, "--dbname", _conninfo(database, application_name),
                *_psql_variables(variables)]

    def sql(self, database: str, script: str, *, variables: Mapping[str, str] | None = None,
            single_transaction: bool = False,
            application_name: str = "ktdb") -> list[list[str]]:
        argv = self._psql_argv(database, variables, application_name)
        if single_transaction:
            argv.append("--single-transaction")
        try:
            completed = subprocess.run(  # noqa: S603
                argv, input=script.encode(), capture_output=True,
                env=self._env(), timeout=self.timeout, check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise BackupError("SQL_FAILED", "SQL 실행 시간이 초과됐습니다") from exc
        except OSError as exc:
            raise BackupError("TOOL_MISSING", type(exc).__name__) from exc
        if completed.returncode != 0:
            raise _tool_failure("SQL_FAILED", completed)
        return _parse_rows(completed.stdout.decode())

    def session(self, database: str, *, application_name: str) -> PgSession:
        return _LocalSession(self._psql_argv(database, None, application_name), self._env())

    def free_bytes(self, kind: Literal["backup", "data", "wal"]) -> int | None:
        path = {"backup": self.backup_dir, "data": self.data_dir,
                "wal": self.wal_dir or self.data_dir}[kind]
        return shutil.disk_usage(path).free if path is not None else None

    def tool_majors(self) -> dict[str, int]:
        majors = {}
        for name in ("pg_dump", "pg_restore", "psql"):
            out = self._run([*self._bin(name), "--version"], "TOOL_MISSING").stdout.decode()
            match = re.search(r"\s(\d+)(?:\.\d+)?", out)
            if not match:
                raise BackupError("TOOL_MISSING", f"{name} 버전을 읽지 못했습니다")
            majors[name] = int(match.group(1))
        return majors


# --- 카탈로그 정보 -------------------------------------------------------------------------


@dataclass(frozen=True)
class DatabaseInfo:
    name: str
    oid: int
    owner: str
    encoding: str
    locale_provider: str
    collate: str
    ctype: str
    locale: str | None
    icu_rules: str | None
    tablespace: str
    allow_connections: bool
    is_template: bool
    size_bytes: int
    server_version: str
    server_version_num: int
    system_identifier: str | None
    postgis_version: str | None = None

    @property
    def locale_tuple(self) -> tuple[Any, ...]:
        return (self.encoding, self.locale_provider, self.collate, self.ctype, self.locale,
                self.icu_rules, self.tablespace)


_PROVIDERS = {"c": "libc", "i": "icu", "b": "builtin"}

_DB_INFO_SQL = """SELECT d.oid, d.datname, pg_catalog.pg_get_userbyid(d.datdba),
  pg_catalog.pg_encoding_to_char(d.encoding), d.datlocprovider, d.datcollate, d.datctype,
  COALESCE(d.datlocale, E'\\\\N'), COALESCE(d.daticurules, E'\\\\N'), t.spcname,
  d.datallowconn, d.datistemplate, pg_catalog.pg_database_size(d.oid),
  current_setting('server_version'), current_setting('server_version_num'),
  COALESCE((SELECT system_identifier::text FROM pg_catalog.pg_control_system()), E'\\\\N')
FROM pg_catalog.pg_database d JOIN pg_catalog.pg_tablespace t ON t.oid = d.dattablespace
WHERE d.datname = :'db'"""


def _opt(value: str) -> str | None:
    return None if value == "\\N" else value


def read_database_info(tools: PgTools, database: str, *,
                       maintenance_db: str = "postgres") -> DatabaseInfo | None:
    rows = tools.sql(maintenance_db, _DB_INFO_SQL, variables={"db": _ident(database, "DB")})
    if not rows:
        return None
    r = rows[0]
    postgis = None
    if r[10] == "t":
        found = tools.sql(database, "SELECT extversion FROM pg_catalog.pg_extension "
                                    "WHERE extname = 'postgis'")
        postgis = found[0][0] if found else None
    return DatabaseInfo(
        name=r[1], oid=int(r[0]), owner=r[2], encoding=r[3],
        locale_provider=_PROVIDERS.get(r[4], r[4]), collate=r[5], ctype=r[6],
        locale=_opt(r[7]), icu_rules=_opt(r[8]), tablespace=r[9],
        allow_connections=r[10] == "t", is_template=r[11] == "t", size_bytes=int(r[12]),
        server_version=r[13], server_version_num=int(r[14]), system_identifier=_opt(r[15]),
        postgis_version=postgis,
    )


# --- manifest ------------------------------------------------------------------------------

_TOC_LINE = re.compile(r"^(\d+);\s+\d+\s+\d+\s+(.*)$")


def toc_digest(listing: str) -> tuple[str, int, list[str]]:
    """`pg_restore --list` 항목 줄을 정규화한 sha256, 항목 수, 소유자 집합.

    머리말 주석(`;`)과 tableoid·oid는 뺀다. 남는 필드(dumpId·종류·스키마·이름·소유자)는
    같은 도구 major에서 같은 덤프를 다시 나열해도 같다.
    """
    digest = hashlib.sha256()
    owners: set[str] = set()
    entries = 0
    for raw in listing.splitlines():
        line = raw.rstrip("\r\n")
        match = _TOC_LINE.match(line.lstrip())
        if not match:
            continue
        entries += 1
        fields = match.group(2).split()
        digest.update(f"{match.group(1)}\t{' '.join(fields)}\n".encode())
        # 소유자가 없는 항목(EXTENSION·그 COMMENT 등)은 줄이 공백으로 끝난다. 그때 마지막
        # 토큰은 이름이므로 소유자로 세지 않는다.
        if fields and not line.endswith(" ") and _IDENT.match(fields[-1]):
            owners.add(fields[-1])
    return digest.hexdigest(), entries, sorted(owners)


# 필드 구분은 공백 하나다. 공백이 연속하거나 탭 등이 있으면 식별자 안의 공백과 구별할 수 없다.
_AMBIGUOUS_TOC_SPACE = re.compile(r"\s\s|[^\S ]")


def toc_tables(listing: str) -> list[tuple[str, str]]:
    """`pg_restore --list`의 `TABLE` 항목(스키마, 이름). 복원 뒤 빠진 테이블 확인(설계 §5.3)에 쓴다.

    이름에 공백이 있으면 필드 경계를 알 수 없으므로 건너뛴다(확인이 느슨해질 뿐 틀리지 않는다).
    앞뒤에 공백이 붙은 식별자(`"trail "`)도 `split()`으로는 공백 없는 이름과 구별되지 않으므로
    — 줄에 공백이 연속하거나 공백 아닌 공백 문자가 있으면 — 마찬가지로 건너뛴다.
    `TABLE DATA`·`FOREIGN TABLE` 등은 대상이 아니다.
    """
    tables: list[tuple[str, str]] = []
    for raw in listing.splitlines():
        line = raw.rstrip("\r\n")
        match = _TOC_LINE.match(line.lstrip())
        if not match:
            continue
        rest = match.group(2)
        if _AMBIGUOUS_TOC_SPACE.search(rest):
            continue
        fields = rest.split()
        if len(fields) < 3 or fields[0] != "TABLE" or fields[1] == "DATA":
            continue
        # 소유자가 없는 항목은 줄이 공백으로 끝난다(toc_digest와 같은 규칙).
        if len(fields) == (3 if line.endswith(" ") else 4):
            tables.append((fields[1], fields[2]))
    return tables


_MISSING_TABLES_SQL = (
    "SELECT x->>0, x->>1 FROM pg_catalog.jsonb_array_elements(:'rels'::jsonb) x "
    "WHERE NOT EXISTS (SELECT 1 FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n "
    "ON n.oid = c.relnamespace WHERE n.nspname = x->>0 AND c.relname = x->>1)"
)


def missing_tables(tools: PgTools, database: str, tables: Sequence[tuple[str, str]], *,
                   application_name: str = "ktdb") -> list[str]:
    """`tables` 가운데 `database`에 없는 것(`스키마.이름`). 값은 JSON 한 변수로 넘긴다."""
    missing: list[str] = []
    for start in range(0, len(tables), 200):
        chunk = json.dumps([list(t) for t in tables[start:start + 200]], ensure_ascii=True,
                           separators=(",", ":"))
        rows = tools.sql(database, _MISSING_TABLES_SQL, variables={"rels": chunk},
                         application_name=application_name)
        missing += [f"{row[0]}.{row[1]}" for row in rows]
    return missing


def content_digest(dump_format: str, files: Sequence[Mapping[str, Any]]) -> str:
    """덤프 내용 digest(manifest `dump.sha256`).

    custom은 그 파일 하나의 sha256, directory는 파일 목록을 경로순으로
    `<sha256>  <경로>\n`(sha256sum 출력 형식)으로 이어 붙인 sha256이다. 그래서
    `grep ' db.dir/' SHA256SUMS | sha256sum`으로 다시 만들 수 있다.
    """
    if dump_format == "custom":
        if len(files) != 1:
            raise BackupError("MANIFEST_INVALID", "custom 덤프는 파일 하나입니다")
        return str(files[0]["sha256"])
    lines = "".join(f"{f['sha256']}  {f['path']}\n"
                    for f in sorted(files, key=lambda f: str(f["path"]).encode()))
    return hashlib.sha256(lines.encode()).hexdigest()


_DATABASE_STR_KEYS = ("name", "owner", "encoding", "locale_provider", "collate", "ctype",
                      "tablespace", "server_version")
_DATABASE_INT_KEYS = ("oid", "size_bytes", "server_version_num")


def _check_database(database: Any) -> None:
    for key in _DATABASE_STR_KEYS:
        if not isinstance(database[key], str):
            raise BackupError("MANIFEST_INVALID", key)
    for key in _DATABASE_INT_KEYS:
        if type(database[key]) is not int:
            raise BackupError("MANIFEST_INVALID", key)


def _nonneg_int(value: Any, what: str) -> int:
    if type(value) is not int or value < 0:
        raise BackupError("MANIFEST_INVALID", what)
    return value


def _check_source(source: Any) -> None:
    """`source`의 형: `instance`는 문자열, `system_identifier`는 문자열 또는 null.
    (보존 정리가 `system_identifier`를 집합 원소로 쓰므로 list·dict가 오면 TypeError가 난다.)"""
    if not isinstance(source, dict):
        raise BackupError("MANIFEST_INVALID", "source")
    if "instance" in source and not isinstance(source["instance"], str):
        raise BackupError("MANIFEST_INVALID", "source.instance")
    sid = source.get("system_identifier")
    if sid is not None and not isinstance(sid, str):
        raise BackupError("MANIFEST_INVALID", "source.system_identifier")


def _check_dump_common(dump: Any) -> None:
    """덤프 필드의 형(`owners`는 복원 계획이 집합 연산에 쓴다)."""
    if not isinstance(dump, dict):
        raise BackupError("MANIFEST_INVALID", "dump")
    owners = dump.get("owners", [])
    if not isinstance(owners, list) or not all(isinstance(o, str) for o in owners):
        raise BackupError("MANIFEST_INVALID", "owners")
    if "no_owner" in dump and type(dump["no_owner"]) is not bool:
        raise BackupError("MANIFEST_INVALID", "no_owner")


def _check_requires(data: Mapping[str, Any]) -> tuple[str, ...]:
    """`requires`: 읽는 엔진이 모르는 기능이 있으면 `MANIFEST_UNSUPPORTED`(지우지 않음)."""
    requires = data.get("requires", [])
    if not isinstance(requires, list) or not all(
            isinstance(r, str) and _FEATURE.match(r) for r in requires) or len(requires) > 32:
        raise BackupError("MANIFEST_INVALID", "requires")
    if not set(requires) <= SUPPORTED_FEATURES:
        raise BackupError("MANIFEST_UNSUPPORTED", "모르는 기능 요구")
    return tuple(requires)


def _check_files(dump: Mapping[str, Any], files: Any) -> tuple[dict[str, Any], ...]:
    """`files`: 덤프를 이루는 파일마다 경로·크기·sha256. dump 요약과 서로 맞아야 한다."""
    if not isinstance(files, list) or not files:
        raise BackupError("MANIFEST_INVALID", "files")
    if len(files) > MAX_DUMP_FILES:
        raise BackupError("TOO_MANY_FILES", f"덤프 파일이 {MAX_DUMP_FILES}개를 넘습니다")
    checked: list[dict[str, Any]] = []
    for entry in files:
        if not isinstance(entry, dict):
            raise BackupError("MANIFEST_INVALID", "files 항목")
        path = entry["path"]
        if not isinstance(path, str) or not _REL_PATH.match(path):
            raise BackupError("MANIFEST_INVALID", "files 경로")
        if not (isinstance(entry["sha256"], str) and _SHA.match(entry["sha256"])):
            raise BackupError("MANIFEST_INVALID", "files sha256")
        checked.append({"path": path, "size_bytes": _nonneg_int(entry["size_bytes"], "files 크기"),
                        "sha256": entry["sha256"]})
    checked.sort(key=lambda f: f["path"].encode())
    paths = [f["path"] for f in checked]
    if len(set(paths)) != len(paths):
        raise BackupError("MANIFEST_INVALID", "files 경로 중복")
    if dump["format"] == "custom":
        if paths != [DUMP_NAME]:
            raise BackupError("MANIFEST_INVALID", "custom 덤프 파일 목록")
    elif not all(_DIR_MEMBER.match(p) for p in paths) or f"{DUMP_DIR_NAME}/toc.dat" not in paths:
        raise BackupError("MANIFEST_INVALID", "directory 덤프 파일 목록")
    if dump["file_count"] != len(checked):
        raise BackupError("MANIFEST_INVALID", "file_count")
    if dump["size_bytes"] != sum(f["size_bytes"] for f in checked):
        raise BackupError("MANIFEST_INVALID", "size_bytes 합")
    if dump["sha256"] != content_digest(dump["format"], checked):
        raise BackupError("MANIFEST_INVALID", "dump sha256")
    return tuple(checked)


@dataclass(frozen=True)
class Manifest:
    """manifest(설계 §12.2). 덤프 위치·형식·파일 목록은 `dump_relpath`·`dump_format`·
    `payload_files`로 읽는다."""

    backup_id: str
    role: str
    created_at: str
    duration_ms: int
    database: dict[str, Any]
    source: dict[str, Any]
    schema_revision: str | None
    dump: dict[str, Any]
    retention: str = "default"
    labels: dict[str, str] = field(default_factory=dict)
    schema_version: int = SCHEMA_VERSION
    files: tuple[dict[str, Any], ...] = ()
    engine_version: str | None = None
    requires: tuple[str, ...] = ()
    #: 디스크의 `manifest.json`·`SHA256SUMS` bytes의 sha256(감사 로그·계획 token용). JSON에는
    #: 없고 비교에도 쓰지 않는다. 읽거나 쓸 때만 채워진다. manifest는 인증되지 않는다(설계 §12.2).
    manifest_sha256: str | None = field(default=None, compare=False)
    sums_sha256: str | None = field(default=None, compare=False)

    @property
    def dump_format(self) -> str:
        return str(self.dump["format"])

    @property
    def dump_relpath(self) -> str:
        """artifact 디렉터리 기준 덤프 경로(`db.dump` 또는 `db.dir`)."""
        return str(self.dump["path"])

    @property
    def payload_files(self) -> tuple[dict[str, Any], ...]:
        """덤프를 이루는 파일(경로·크기·sha256)."""
        return self.files

    def to_json(self) -> dict[str, Any]:
        body: dict[str, Any] = {
            "kind": MANIFEST_KIND, "schema_version": self.schema_version,
            "backup_id": self.backup_id, "role": self.role, "created_at": self.created_at,
            "duration_ms": self.duration_ms, "database": self.database, "source": self.source,
            "schema_revision": self.schema_revision, "dump": self.dump,
            "retention": self.retention, "labels": self.labels,
            "engine_version": self.engine_version, "requires": list(self.requires),
            "files": [dict(f) for f in self.files],
        }
        return body

    @classmethod
    def from_json(cls, data: Any) -> Manifest:
        """필수 키를 검증한다. 판 안에서 모르는 키는 무시한다(설계 §12.2).

        `schema_version`이 2가 아닌 것(옛 1, 3 이상, 0, bool 등)은 `MANIFEST_UNSUPPORTED` —
        목록에서는 `unreadable`이고 보존 정리가 지우지 않는다(fail-closed).
        """
        try:
            if data.get("kind") != MANIFEST_KIND:
                raise BackupError("MANIFEST_UNSUPPORTED")
            version = data.get("schema_version")
            if type(version) is not int or version not in SUPPORTED_SCHEMA_VERSIONS:
                raise BackupError("MANIFEST_UNSUPPORTED")
            requires = _check_requires(data)
            dump, database, source = data["dump"], data["database"], data["source"]
            if not (isinstance(data["backup_id"], str) and isinstance(data["role"], str)
                    and _BACKUP_ID.match(data["backup_id"]) and _ROLE.match(data["role"])):
                raise BackupError("MANIFEST_INVALID", "식별자")
            _check_dump_common(dump)
            _check_source(source)
            if not (isinstance(dump["sha256"], str) and isinstance(dump["toc_sha256"], str)
                    and _SHA.match(dump["sha256"]) and _SHA.match(dump["toc_sha256"])):
                raise BackupError("MANIFEST_INVALID", "sha256")
            for key in ("size_bytes", "toc_entries", "pg_dump_major", "pg_restore_major"):
                _nonneg_int(dump[key], key)
            duration_ms = _nonneg_int(data.get("duration_ms", 0), "duration_ms")
            expected_path = {"custom": DUMP_NAME, "directory": DUMP_DIR_NAME}.get(dump["format"])
            if expected_path is None or dump["path"] != expected_path:
                raise BackupError("MANIFEST_INVALID", "덤프 형식")
            if not (isinstance(dump["compression"], str)
                    and _COMPRESSION.match(dump["compression"])):
                raise BackupError("MANIFEST_INVALID", "compression")
            if type(dump["jobs"]) is not int or not 1 <= dump["jobs"] <= _MAX_JOBS:
                raise BackupError("MANIFEST_INVALID", "jobs")
            _nonneg_int(dump["file_count"], "file_count")
            _nonneg_int(dump["table_count"], "table_count")
            if type(dump["no_owner"]) is not bool or "owners" not in dump:
                raise BackupError("MANIFEST_INVALID", "no_owner")
            files = _check_files(dump, data["files"])
            engine_version = data.get("engine_version")
            if engine_version is not None and not isinstance(engine_version, str):
                raise BackupError("MANIFEST_INVALID", "engine_version")
            _check_database(database)
            datetime.strptime(data["created_at"], "%Y-%m-%dT%H:%M:%SZ")
            retention = data.get("retention", "default")
            if retention not in _RETENTION:
                raise BackupError("MANIFEST_INVALID", "retention")
            labels = data.get("labels") or {}
            _check_labels(labels)
            revision = data.get("schema_revision")
            if revision is not None and not isinstance(revision, str):
                raise BackupError("MANIFEST_INVALID", "schema_revision")
            return cls(
                backup_id=data["backup_id"], role=data["role"], created_at=data["created_at"],
                duration_ms=duration_ms, database=dict(database),
                source=dict(source), schema_revision=revision, dump=dict(dump),
                retention=retention, labels=dict(labels), schema_version=version,
                files=files, engine_version=engine_version, requires=requires,
            )
        except BackupError:
            raise
        except (KeyError, TypeError, AttributeError, ValueError, RecursionError,
                OverflowError) as exc:
            raise BackupError("MANIFEST_INVALID", type(exc).__name__) from exc


def _check_labels(labels: Any) -> None:
    if not isinstance(labels, dict) or len(labels) > 32:
        raise BackupError("MANIFEST_INVALID", "labels")
    for key, value in labels.items():
        if not (isinstance(key, str) and _LABEL_KEY.match(key)):
            raise BackupError("MANIFEST_INVALID", "labels 키")
        if not isinstance(value, str) or len(value) > 200:
            raise BackupError("MANIFEST_INVALID", "labels 값")


# --- 경로·신뢰 -----------------------------------------------------------------------------


def _artifact_dir(root: Path, role: str, backup_id: str) -> Path:
    _role(role)
    if not _BACKUP_ID.match(backup_id):
        raise BackupError("NAME_INVALID", "backup_id 형식이 올바르지 않습니다")
    return root / role / backup_id


def dump_path(root: Path, manifest: Manifest) -> Path:
    """manifest의 덤프 경로(`db.dump` 또는 `db.dir`)."""
    return _artifact_dir(root, manifest.role, manifest.backup_id) / manifest.dump_relpath


def _walk_entries(artifact: Path) -> Iterator[tuple[str, Path, os.stat_result]]:
    """artifact 디렉터리 항목을 symlink를 따라가지 않고 한 단계 하위까지 돈다(경로순).

    정렬 키는 `os.fsencode`다 — UTF-8이 아닌 파일 이름(surrogateescape)도 `UnicodeEncodeError` 없이
    정렬된다. 항목이 `MAX_DUMP_FILES`를 넘으면 `TOO_MANY_FILES`다.
    """
    seen = 0
    for entry in sorted(artifact.iterdir(), key=lambda p: os.fsencode(p.name)):
        st = entry.lstat()
        yield entry.name, entry, st
        if stat.S_ISDIR(st.st_mode):
            for sub in sorted(entry.iterdir(), key=lambda p: os.fsencode(p.name)):
                seen += 1
                if seen > MAX_DUMP_FILES:
                    raise BackupError("TOO_MANY_FILES", f"파일이 {MAX_DUMP_FILES}개를 넘습니다")
                yield f"{entry.name}/{sub.name}", sub, sub.lstat()


def artifact_files(artifact: Path) -> dict[str, Path]:
    """artifact 안 일반 파일(상대 경로 → 경로). symlink·특수 파일·두 단계 이상 하위 디렉터리·
    형식 밖 이름은 `CHECKSUM_MISMATCH`다(SHA256SUMS가 덮을 수 없는 배치)."""
    files: dict[str, Path] = {}
    for rel, path, st in _walk_entries(artifact):
        if stat.S_ISDIR(st.st_mode) and "/" not in rel:
            continue
        if not stat.S_ISREG(st.st_mode):
            raise BackupError("CHECKSUM_MISMATCH", f"{rel}: 일반 파일이 아닙니다")
        if not _REL_PATH.match(rel):
            raise BackupError("CHECKSUM_MISMATCH", f"{rel}: 이름 형식")
        files[rel] = path
    return files


def dump_bytes(path: Path) -> int:
    """덤프의 총 크기: 파일이면 그 크기, 디렉터리면 일반 파일 크기의 합(symlink는 세지 않는다).

    `PgTools.restore_copy_bytes`를 구현하는 어댑터가 쓴다 — directory 덤프는 inode 크기가 아니라
    트리를 세야 한다(설계 §12.4).
    """
    st = path.lstat()
    if stat.S_ISREG(st.st_mode):
        return st.st_size
    if not stat.S_ISDIR(st.st_mode):
        return 0
    total = 0
    for _, _, sub in _walk_entries(path):
        if stat.S_ISREG(sub.st_mode):
            total += sub.st_size
    return total


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


@dataclass(frozen=True)
class TrustPolicy:
    """복원해도 되는 artifact의 소유자와 group(설계 §4.1).

    소유자 ∈ `trusted_uids`, other 쓰기 없음, symlink 없음, 파일 group 쓰기 없음. 디렉터리
    group 쓰기는 group이 `trusted_gid`일 때만 허용한다(Manager 공유 그룹 배치).
    """

    trusted_uids: frozenset[int]
    trusted_gid: int | None = None

    @classmethod
    def current_user(cls) -> TrustPolicy:
        return cls(frozenset({os.getuid()}) if hasattr(os, "getuid") else frozenset())


def check_trust(root: Path, role: str, backup_id: str, policy: TrustPolicy) -> list[str]:
    """신뢰 위반 사유 목록(비면 신뢰). 경로마다 lstat로 symlink를 막는다."""
    problems: list[str] = []
    artifact = _artifact_dir(root, role, backup_id)
    entries: list[tuple[str, os.stat_result | None]] = []
    for path in (root, root / role, artifact):
        try:
            entries.append((path.name, path.lstat()))
        except OSError:
            entries.append((path.name, None))
    if artifact.is_dir() and not artifact.is_symlink():
        # directory 덤프(`db.dir/…`)까지 본다. symlink 디렉터리는 따라가지 않는다.
        try:
            entries += [(rel, st) for rel, _, st in _walk_entries(artifact)]
        except OSError:
            problems.append(f"{artifact.name}: 읽을 수 없음")
    for name, st in entries:
        if st is None:
            problems.append(f"{name}: 없음")
            continue
        if stat.S_ISLNK(st.st_mode):
            problems.append(f"{name}: symlink")
            continue
        if st.st_uid not in policy.trusted_uids:
            problems.append(f"{name}: 신뢰하지 않는 소유자")
        if st.st_mode & stat.S_IWOTH:
            problems.append(f"{name}: other 쓰기 권한")
        if st.st_mode & stat.S_IWGRP:
            directory = stat.S_ISDIR(st.st_mode)
            if not directory or policy.trusted_gid is None or st.st_gid != policy.trusted_gid:
                problems.append(f"{name}: group 쓰기 권한")
    return problems


# --- 잠금 ----------------------------------------------------------------------------------


def role_advisory_key(role: str) -> tuple[int, int]:
    return ADVISORY_CLASS_ROLE, zlib.crc32(_role(role).encode()) & 0x7FFFFFFF


@dataclass(frozen=True)
class ArtifactModes:
    """디렉터리·파일·잠금 파일 권한. 기본은 실행 uid 전용.

    Manager 공유 그룹 배치는 `ArtifactModes(0o2770, 0o640, 0o660)`처럼 준다. 파일에 group 쓰기를
    주면 신뢰 검사(`check_trust`)가 막는다.
    """

    dir_mode: int = 0o700
    file_mode: int = 0o600
    lock_mode: int = 0o600

    def __post_init__(self) -> None:
        if self.file_mode & 0o022 or self.dir_mode & 0o002 or self.lock_mode & 0o002:
            raise BackupError("NAME_INVALID",
                              "artifact 권한에 other 쓰기·파일 group 쓰기를 줄 수 없습니다")


DEFAULT_MODES = ArtifactModes()


def _mkdir(path: Path, modes: ArtifactModes, *, exist_ok: bool = False) -> None:
    existed = path.is_dir()
    path.mkdir(mode=0o700, parents=True, exist_ok=exist_ok)
    if not existed:
        os.chmod(path, modes.dir_mode)  # umask와 무관하게 정한 권한(setgid 포함)


@contextmanager
def role_lock(root: Path, role: str, modes: ArtifactModes = DEFAULT_MODES) -> Iterator[None]:
    """같은 호스트·같은 mount의 역할 잠금(`fcntl.flock`). 잡지 못하면 즉시 `ROLE_BUSY`."""
    import fcntl

    directory = root / _role(role)
    _mkdir(directory, modes, exist_ok=True)
    path = directory / ".lock"
    try:
        fd = os.open(path, os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0),
                     modes.lock_mode)
    except OSError as exc:
        raise BackupError("LOCK_UNAVAILABLE", "역할 잠금 파일을 열지 못했습니다") from exc
    try:
        if os.fstat(fd).st_uid == os.getuid():
            os.fchmod(fd, modes.lock_mode)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise BackupError("ROLE_BUSY", "같은 역할의 다른 작업이 진행 중입니다") from exc
        yield
    finally:
        os.close(fd)


@contextmanager
def _role_advisory(tools: PgTools, role: str, maintenance_db: str) -> Iterator[PgSession]:
    """다른 호스트·mount의 같은 역할 작업과도 겹치지 않게 advisory 역할 잠금을 함께 쥔다.

    잠금 세션을 돌려준다 — 오래 걸리는 작업은 공개·삭제 직전에 `_assert_role_locked`로
    세션이 살아 있는지 다시 확인한다(`idle_session_timeout`·연결 끊김으로 조용히 풀릴 수 있다).
    """
    cls, key = role_advisory_key(role)
    session = tools.session(maintenance_db, application_name="ktdb")
    try:
        rows = session.query(f"SELECT pg_try_advisory_lock({cls}, {key})")
        if not rows or rows[0][0] != "t":
            raise BackupError("ROLE_BUSY", "같은 역할의 다른 작업이 진행 중입니다")
        yield session
    finally:
        session.close()


def _assert_role_locked(session: PgSession, role: str) -> None:
    cls, key = role_advisory_key(role)
    rows = session.query(
        "SELECT count(*) FROM pg_catalog.pg_locks WHERE locktype = 'advisory' AND granted "
        f"AND pid = pg_backend_pid() AND classid = {cls}::oid AND objid = {key}::oid "
        "AND objsubid = 2")
    if not rows or not rows[0] or rows[0][0] != "1":
        raise BackupError("LOCK_LOST", "역할 advisory 잠금을 잃었습니다")


# --- 기록 ----------------------------------------------------------------------------------


@dataclass(frozen=True)
class BackupRecord:
    role: str
    backup_id: str
    state: Literal["available", "unreadable"]
    manifest: Manifest | None = None
    reason: str | None = None

    @property
    def pinned(self) -> bool:
        return self.manifest is not None and self.manifest.retention == "pinned"

    def to_json(self) -> dict[str, Any]:
        m = self.manifest
        return {
            "role": self.role, "backup_id": self.backup_id, "state": self.state,
            "reason": self.reason, "pinned": self.pinned,
            "created_at": m.created_at if m else None,
            "database": m.database.get("name") if m else None,
            "size_bytes": m.dump.get("size_bytes") if m else None,
            "sha256": m.dump.get("sha256") if m else None,
            # `sha256`의 뜻: custom은 덤프 파일 sha256, directory는 파일 목록의 내용 digest.
            "sha256_kind": (("content_digest" if m.dump_format == "directory" else "file")
                            if m else None),
            "schema_revision": m.schema_revision if m else None,
            "server_version": m.database.get("server_version") if m else None,
            "source_instance": m.source.get("instance") if m else None,
            "retention": m.retention if m else None,
            "labels": m.labels if m else {},
            "schema_version": m.schema_version if m else None,
            "dump_format": m.dump_format if m else None,
            "file_count": len(m.payload_files) if m else None,
        }


def _read_metadata(path: Path) -> bytes:
    """POSIX에서 루트부터 각 경로를 고정한다. 링크·FIFO·과대 파일을 읽지 않는다."""
    if os.open in os.supports_dir_fd and hasattr(os, "O_NOFOLLOW"):
        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
        with ExitStack() as stack:
            parent = None
            for directory in (path.parents[2], path.parents[1].name, path.parent.name):
                parent = os.open(directory, flags | os.O_DIRECTORY, dir_fd=parent)
                stack.callback(os.close, parent)
            fd = os.open(path.name, flags, dir_fd=parent)
    else:
        for entry in (*path.parents[:3], path):
            if entry.is_symlink():
                raise ValueError("metadata link")
        if not stat.S_ISREG(path.lstat().st_mode):
            raise ValueError("metadata type")
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_BINARY", 0))
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_size > _MAX_METADATA_BYTES:
            raise ValueError("metadata size or type")
        with os.fdopen(fd, "rb", closefd=False) as handle:
            data = handle.read(_MAX_METADATA_BYTES + 1)
        if len(data) > _MAX_METADATA_BYTES:
            raise ValueError("metadata size")
        return data
    finally:
        os.close(fd)


def load_manifest(root: Path, role: str, backup_id: str) -> Manifest:
    """디스크의 manifest. `manifest_sha256`에 읽은 파일 bytes의 sha256이 들어 있다(같은 bytes로
    해석하므로 digest와 내용이 어긋나지 않는다)."""
    path = _artifact_dir(root, role, backup_id) / MANIFEST_NAME
    try:
        raw = _read_metadata(path)
        data = json.loads(raw.decode("utf-8"))
    except (OSError, ValueError, RecursionError, OverflowError) as exc:
        # 깊이 중첩(RecursionError)·거대한 정수(OverflowError)도 manifest 오류다.
        raise BackupError("MANIFEST_INVALID", type(exc).__name__) from exc
    manifest = Manifest.from_json(data)
    if manifest.role != role or manifest.backup_id != backup_id:
        raise BackupError("MANIFEST_INVALID", "디렉터리와 manifest가 다릅니다")
    return replace(manifest, manifest_sha256=hashlib.sha256(raw).hexdigest())


def _is_dir(path: Path, *, skip_loop: bool = False) -> bool:
    """없으면 False, 확인할 수 없으면 OSError. 3.14의 `Path.is_dir()`은 권한 오류도 False다."""
    try:
        return stat.S_ISDIR(path.stat().st_mode)
    except (FileNotFoundError, NotADirectoryError):
        return False
    except OSError as exc:
        if skip_loop and exc.errno == errno.ELOOP:  # 끊어진 링크처럼 건너뛴다.
            return False
        raise


def _entries(directory: Path) -> list[Path]:
    """디렉터리 항목. 없거나 디렉터리가 아니면 빈 목록, 읽을 수 없으면 OSError."""
    return list(directory.iterdir()) if _is_dir(directory) else []


def list_backups(root: Path, role: str | None = None) -> list[BackupRecord]:
    """최신순. 깨진 artifact는 목록을 실패시키지 않고 `unreadable`로 보인다.

    root나 역할 디렉터리가 없으면 빈 목록이고, 읽거나 확인할 수 없으면 `ARTIFACT_UNREADABLE`이다.
    """
    if role:
        roles = [_role(role)]
    else:
        try:
            roles = sorted(p.name for p in _entries(root)
                           if _ROLE.match(p.name) and _is_dir(p, skip_loop=True))
        except OSError as exc:
            raise BackupError("ARTIFACT_UNREADABLE", type(exc).__name__) from exc
    records = []
    for name in roles:
        try:
            entries = _entries(root / name)
        except OSError as exc:
            raise BackupError("ARTIFACT_UNREADABLE", type(exc).__name__) from exc
        for entry in entries:
            if not _BACKUP_ID.match(entry.name):
                continue
            try:
                if stat.S_ISLNK(entry.lstat().st_mode):
                    continue
            except FileNotFoundError:
                pass  # 목록을 읽은 뒤 사라졌다. 아래에서 unreadable이 된다.
            except OSError as exc:
                raise BackupError("ARTIFACT_UNREADABLE", type(exc).__name__) from exc
            try:
                records.append(BackupRecord(name, entry.name, "available",
                                            load_manifest(root, name, entry.name)))
            except BackupError as exc:
                records.append(BackupRecord(name, entry.name, "unreadable", reason=exc.code))
            except (OSError, ValueError, TypeError, AttributeError, KeyError,
                    RecursionError, OverflowError):
                # 한 artifact의 읽기 실패(권한 등)가 목록 전체를 막지 않는다. 지우지도 않는다.
                records.append(BackupRecord(name, entry.name, "unreadable",
                                            reason="ARTIFACT_UNREADABLE"))
    records.sort(key=lambda r: r.backup_id, reverse=True)
    return records


# --- 공간 ----------------------------------------------------------------------------------


def _margin(free: int | None) -> int:
    return max(2 * GIB, int((free or 0) * 0.02))


def estimate_backup_bytes(records: Sequence[BackupRecord], role: str, system_identifier: str
                          | None, db_size: int) -> int:
    """직전 같은 instance 덤프를 DB 크기 증가율로 늘린 값. 첫 백업이면 DB 크기의 절반."""
    for record in records:
        m = record.manifest
        if (record.role == role and m is not None
                and m.source.get("system_identifier") == system_identifier):
            previous_db = max(int(m.database.get("size_bytes") or 1), 1)
            return int(m.dump["size_bytes"] * max(db_size / previous_db, 1.0))
    return db_size // 2


# --- 백업 ----------------------------------------------------------------------------------


def _write_file(path: Path, data: bytes, mode: int = 0o600) -> None:
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    os.fchmod(fd, mode)
    with os.fdopen(fd, "wb") as handle:
        handle.write(data)
        handle.flush()
        os.fsync(handle.fileno())


def _fsync_dir(path: Path) -> None:
    if os.name != "posix":
        return
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _now_utc() -> datetime:
    return datetime.now(UTC).replace(microsecond=0)


def new_backup_id(now: datetime | None = None) -> str:
    stamp = (now or _now_utc()).astimezone(UTC).strftime("%Y%m%dT%H%M%SZ")
    return f"{stamp}-{secrets.token_hex(4)}"


def _settle_dump(path: Path, modes: ArtifactModes) -> list[dict[str, Any]]:
    """덤프 출력의 배치·권한을 고정하고 fsync한 뒤 파일 목록(경로·크기·sha256)을 돌려준다.

    directory 덤프 안에는 일반 파일만 있어야 한다(pg_dump는 하위 디렉터리·symlink를 만들지
    않는다). 권한은 `modes`로 맞춘다 — 실행 uid가 소유자가 아니면 `ARTIFACT_MODE`(어댑터의
    `adopt_output`이 소유자를 넘겨야 한다).
    """
    base = path.parent
    try:
        st = path.lstat()
        if stat.S_ISREG(st.st_mode):
            members = [path]
        elif stat.S_ISDIR(st.st_mode):
            os.chmod(path, modes.dir_mode)
            members = sorted(path.iterdir(), key=lambda p: os.fsencode(p.name))
            if len(members) > MAX_DUMP_FILES:
                raise BackupError("TOO_MANY_FILES", f"덤프 파일이 {MAX_DUMP_FILES}개를 넘습니다")
            for member in members:
                if not stat.S_ISREG(member.lstat().st_mode):
                    raise BackupError("DUMP_FAILED", f"{member.name}: 일반 파일이 아닙니다")
        else:
            raise BackupError("DUMP_FAILED", "덤프 출력이 일반 파일·디렉터리가 아닙니다")
        files = []
        for member in members:
            os.chmod(member, modes.file_mode)
            fd = os.open(member, os.O_RDONLY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
            rel = member.relative_to(base).as_posix()
            if not _REL_PATH.match(rel):
                raise BackupError("DUMP_FAILED", f"{member.name}: 이름 형식")
            files.append({"path": rel, "size_bytes": member.stat().st_size,
                          "sha256": _sha256_file(member)})
        if stat.S_ISDIR(st.st_mode):
            _fsync_dir(path)
    except PermissionError as exc:
        raise BackupError("ARTIFACT_MODE", "덤프 파일 권한을 맞추지 못했습니다") from exc
    return files


def _fix_partial_mode(partial: Path, modes: ArtifactModes) -> None:
    """partial 디렉터리 자체의 권한을 다시 맞춘다.

    `prepare_output`·`adopt_output`(컨테이너 어댑터)이 mode를 넓힐 수 있다. 그대로 rename하면
    group/other 쓰기 가능한 artifact가 공개되므로 manifest를 쓰기 전에 `modes.dir_mode`로 돌린다.
    """
    try:
        os.chmod(partial, modes.dir_mode)
    except PermissionError as exc:
        raise BackupError("ARTIFACT_MODE", "artifact 디렉터리 권한을 맞추지 못했습니다") from exc


def _remove(path: Path) -> None:
    if path.is_dir() and not path.is_symlink():
        shutil.rmtree(path)
    else:
        path.unlink(missing_ok=True)


_OUTPUT_HOOKS = ("prepare_output", "adopt_output")


def _output_hooks(tools: Any) -> tuple[Any, Any]:
    """directory 덤프의 선택 hook `(prepare_output, adopt_output)`.

    어댑터가 `needs_output_hooks = True`를 선언했는데 없거나, 정확한 이름은 없는데 이름이 비슷한
    메서드(`adopt_outputs` 등 오타)가 있으면 조용히 건너뛰지 않고 `OUTPUT_HOOK_MISSING`이다.
    """
    hooks = tuple(getattr(tools, name, None) for name in _OUTPUT_HOOKS)
    missing = [name for name, fn in zip(_OUTPUT_HOOKS, hooks, strict=True) if not callable(fn)]
    if missing:
        if getattr(tools, "needs_output_hooks", False) is True:
            raise BackupError("OUTPUT_HOOK_MISSING", f"어댑터에 {', '.join(missing)}가 필요합니다")
        public = [n for n in dir(tools) if not n.startswith("_") and n not in _OUTPUT_HOOKS]
        for name in missing:
            close = difflib.get_close_matches(name, public, n=1, cutoff=0.8)
            if close:
                raise BackupError("OUTPUT_HOOK_MISSING",
                                  f"{close[0]}는 hook 이름이 아닙니다 — {name}이어야 합니다")
    return tuple(fn if callable(fn) else None for fn in hooks)  # type: ignore[return-value]


def _call_hook(fn: Any, name: str, path: Path) -> None:
    """어댑터 hook 호출. 예외는 `OUTPUT_HOOK_FAILED`로 감싼다(raw 예외를 내지 않는다)."""
    try:
        fn(path)
    except BackupError:
        raise
    except Exception as exc:
        raise BackupError("OUTPUT_HOOK_FAILED", f"{name}: {type(exc).__name__}") from exc


def create_backup(
    tools: PgTools,
    root: Path,
    role: str,
    database: str,
    *,
    instance: str,
    schema_revision: str | None = None,
    labels: Mapping[str, str] | None = None,
    retention: str = "default",
    no_owner: bool = False,
    compression: str = "zstd:3",
    maintenance_db: str = "postgres",
    modes: ArtifactModes = DEFAULT_MODES,
    dump_format: Literal["directory", "custom"] = "directory",
    jobs: int = 4,
) -> Manifest:
    """DB 하나를 백업한다(설계 §4.3·§12.1). 실패하면 `.partial`을 지우고 `BackupError`.

    manifest는 항상 v2다. 기본은 directory(`pg_dump --jobs`)이고, `dump_format="custom"`은 v2
    manifest에 `db.dump` 한 파일을 담는다(`jobs` 무시 — directory 출력 hook을 아직 못 주는
    어댑터, 예 Manager `docker exec`가 쓴다). 돌려주는 `Manifest`에 `manifest_sha256`·
    `sums_sha256`이 붙는다(감사 로그용, manifest는 인증되지 않는다).
    """
    _role(role)
    _ident(database, "DB")
    if retention not in _RETENTION or not _COMPRESSION.match(compression):
        raise BackupError("NAME_INVALID", "retention 또는 compression 값이 올바르지 않습니다")
    if dump_format not in DUMP_FORMATS:
        raise BackupError("FORMAT_UNSUPPORTED", "덤프 형식이 올바르지 않습니다")
    if type(jobs) is not int or not 1 <= jobs <= _MAX_JOBS:
        raise BackupError("NAME_INVALID", f"jobs는 1~{_MAX_JOBS}여야 합니다")
    if dump_format == "custom":
        jobs = 1  # custom 형식 pg_dump는 병렬이 없다
    prepare: Any = None
    adopt: Any = None
    if dump_format == "directory":
        # 시작 전에 어댑터가 directory를 지원하는지 본다(도중에 AttributeError가 나지 않게).
        if not callable(getattr(tools, "dump_directory_to", None)):
            raise BackupError("FORMAT_UNSUPPORTED", "어댑터에 dump_directory_to가 없습니다")
        prepare, adopt = _output_hooks(tools)
    _check_labels(dict(labels or {}))
    started = datetime.now(UTC)
    start_ns = time.monotonic_ns()
    with role_lock(root, role, modes), _role_advisory(tools, role, maintenance_db) as lock:
        majors = tools.tool_majors()
        info = read_database_info(tools, database, maintenance_db=maintenance_db)
        if info is None:
            raise BackupError("TARGET_MISSING", "DB가 없습니다")
        server_major = info.server_version_num // 10000
        if min(majors["pg_dump"], majors["pg_restore"]) < server_major:
            raise BackupError("CLIENT_TOO_OLD", "도구 major가 서버보다 낮습니다")
        expected = estimate_backup_bytes(list_backups(root, role), role,
                                         info.system_identifier, info.size_bytes)
        free = tools.free_bytes("backup")
        if free is not None and free < int(expected * 1.3) + _margin(free):
            raise BackupError("INSUFFICIENT_SPACE", "백업 디렉터리 공간이 부족합니다")
        backup_id = new_backup_id()
        partial = root / role / f".{backup_id}.partial"
        final = _artifact_dir(root, role, backup_id)
        _mkdir(partial, modes)
        rel = DUMP_DIR_NAME if dump_format == "directory" else DUMP_NAME
        dump = partial / rel
        try:
            if prepare is not None:
                _call_hook(prepare, "prepare_output", partial)

            def run_dump(level: str) -> None:
                if dump_format == "directory":
                    tools.dump_directory_to(database, dump, compression=level, jobs=jobs,
                                            no_owner=no_owner)
                else:
                    tools.dump_to(database, dump, compression=level, no_owner=no_owner)

            used = compression
            try:
                run_dump(compression)
            except BackupError as exc:
                if not compression.startswith("zstd") or "zstd" not in exc.message.lower():
                    raise
                if adopt is not None:
                    _call_hook(adopt, "adopt_output", dump)  # 지우기 전에 소유자를 돌려받는다
                _remove(dump)
                used = "gzip:6"
                run_dump(used)
            if adopt is not None:
                _call_hook(adopt, "adopt_output", dump)
            _fix_partial_mode(partial, modes)
            if {p.name for p in partial.iterdir()} != {rel}:
                raise BackupError("DUMP_FAILED", "어댑터가 덤프 외의 항목을 남겼습니다")
            files = _settle_dump(dump, modes)
            after = read_database_info(tools, database, maintenance_db=maintenance_db)
            if after is None or (after.oid, after.system_identifier) != (
                info.oid, info.system_identifier
            ):
                raise BackupError("SOURCE_CHANGED", "덤프 중 원본 DB가 바뀌었습니다")
            listing = tools.list_toc(dump)
            toc_sha, toc_entries, owners = toc_digest(listing)
            if toc_entries == 0:
                raise BackupError("TOC_UNREADABLE", "TOC가 비었습니다")
            dump_summary: dict[str, Any] = {
                "format": dump_format, "compression": used,
                "size_bytes": sum(f["size_bytes"] for f in files),
                "sha256": content_digest(dump_format, files),
                "toc_sha256": toc_sha, "toc_entries": toc_entries, "owners": owners,
                "pg_dump_major": majors["pg_dump"],
                "pg_restore_major": majors["pg_restore"], "no_owner": no_owner,
                "path": rel, "jobs": jobs, "file_count": len(files),
                "table_count": len(toc_tables(listing)),
            }
            manifest = Manifest(
                backup_id=backup_id, role=role,
                created_at=started.strftime("%Y-%m-%dT%H:%M:%SZ"),
                duration_ms=(time.monotonic_ns() - start_ns) // 1_000_000,
                database={
                    "name": info.name, "oid": info.oid, "owner": info.owner,
                    "server_version": info.server_version,
                    "server_version_num": info.server_version_num,
                    "postgis_version": info.postgis_version, "size_bytes": info.size_bytes,
                    "encoding": info.encoding, "locale_provider": info.locale_provider,
                    "collate": info.collate, "ctype": info.ctype, "locale": info.locale,
                    "icu_rules": info.icu_rules, "tablespace": info.tablespace,
                },
                source={"instance": instance, "system_identifier": info.system_identifier},
                schema_revision=schema_revision,
                dump=dump_summary,
                retention=retention, labels=dict(labels or {}),
                schema_version=SCHEMA_VERSION, files=tuple(files),
                engine_version=BACKUP_ENGINE_VERSION,
            )
            # 쓴 manifest를 읽기 쪽 검증으로 한 번 돌려 자기모순(크기 합·digest)을 막는다.
            Manifest.from_json(json.loads(json.dumps(manifest.to_json())))
            body = (json.dumps(manifest.to_json(), ensure_ascii=False, indent=2, sort_keys=True)
                    .encode() + b"\n")
            if len(body) > _MAX_METADATA_BYTES:
                raise BackupError("MANIFEST_INVALID", "manifest 크기 초과")
            _write_file(partial / MANIFEST_NAME, body, modes.file_mode)
            digests = {f["path"]: f["sha256"] for f in files}
            digests[MANIFEST_NAME] = hashlib.sha256(body).hexdigest()
            sums = "".join(f"{digests[name]}  {name}\n"
                           for name in sorted(digests, key=lambda n: n.encode())).encode()
            if len(sums) > _MAX_METADATA_BYTES:
                raise BackupError("MANIFEST_INVALID", "SHA256SUMS 크기 초과")
            _write_file(partial / SUMS_NAME, sums, modes.file_mode)
            if ({p.name for p in partial.iterdir()} != {rel, MANIFEST_NAME, SUMS_NAME}
                    or set(artifact_files(partial)) != set(digests) | {SUMS_NAME}):
                raise BackupError("DUMP_FAILED", "공개할 파일 목록이 일치하지 않습니다")
            _fsync_dir(partial)
            # 공개는 디렉터리 rename 한 번이다. 오래 걸린 덤프 사이 advisory 세션이 끊겼으면
            # 다른 실행이 같은 역할을 잡았을 수 있으므로 공개하지 않는다. 같은 이름이 이미
            # 있으면(있을 수 없지만) 덮지 않는다.
            _assert_role_locked(lock, role)
            if final.exists() or final.is_symlink():
                raise BackupError("NAME_TAKEN", "같은 backup_id가 이미 있습니다")
            os.rename(partial, final)
            _fsync_dir(final.parent)
            return replace(manifest, manifest_sha256=digests[MANIFEST_NAME],
                           sums_sha256=hashlib.sha256(sums).hexdigest())
        except BaseException:
            if adopt is not None and dump.exists():
                # 컨테이너 uid 소유 파일을 실행 uid가 지울 수 있게 한다(원래 예외를 가리지 않는다).
                with suppress(Exception):
                    adopt(dump)
            shutil.rmtree(partial, ignore_errors=True)
            raise


# --- 검증 ----------------------------------------------------------------------------------


@dataclass(frozen=True)
class VerifyResult:
    ok: bool
    level: str
    findings: tuple[Finding, ...]
    trusted: bool | None = None

    def to_json(self) -> dict[str, Any]:
        return {"ok": self.ok, "level": self.level, "trusted": self.trusted,
                "findings": [f.to_json() for f in self.findings]}


def _read_sums(path: Path) -> dict[str, str]:
    """`sha256sum` 형식(`<hex>  <상대 경로>`). `db.dir/…`처럼 한 단계 하위 경로가 있다."""
    sums: dict[str, str] = {}
    for line in _read_metadata(path).decode("utf-8").splitlines():
        digest, _, name = line.partition("  ")
        if not _SHA.match(digest) or not _REL_PATH.match(name) or name in sums:
            raise BackupError("CHECKSUM_MISMATCH", "SHA256SUMS 형식")
        sums[name] = digest
    return sums


def verify_backup(
    tools: PgTools | None,
    root: Path,
    role: str,
    backup_id: str,
    *,
    level: Literal["quick", "toc"] = "quick",
    trust: TrustPolicy | None = None,
    block_untrusted: bool = False,
) -> VerifyResult:
    """quick·toc 검증(설계 §4.4). 예외를 던지지 않는다. drill은 `db_restore_swap.drill_backup`.

    디스크의 파일 집합 = SHA256SUMS 목록(자기 자신 제외), 각 sha256 일치, manifest 파일 목록이
    SHA256SUMS·디스크 크기와 같고 덤프 경로 아래에 다른 파일이 없다. `toc`는 덤프(파일 또는
    디렉터리)를 `pg_restore --list`로 다시 읽어 대조한다.
    """
    findings: list[Finding] = []
    trusted: bool | None = None
    try:
        artifact = _artifact_dir(root, role, backup_id)
        if trust is not None:
            problems = check_trust(root, role, backup_id, trust)
            trusted = not problems
            if problems:
                findings.append(Finding("UNTRUSTED_ARTIFACT", block_untrusted,
                                        redact("; ".join(problems))))
        manifest = load_manifest(root, role, backup_id)
        sums = _read_sums(artifact / SUMS_NAME)
        present = artifact_files(artifact)
        present.pop(SUMS_NAME, None)
        if set(sums) != set(present):
            findings.append(Finding("CHECKSUM_MISMATCH", True, "SHA256SUMS 파일 목록이 다릅니다"))
        for name, digest in sorted(sums.items()):
            path = present.get(name)
            if path is None or _sha256_file(path) != digest:
                findings.append(Finding("CHECKSUM_MISMATCH", True, f"{name} sha256이 다릅니다"))
        rel = manifest.dump_relpath
        expected = {f["path"]: f for f in manifest.payload_files}
        under_dump = {name for name in sums if name == rel or name.startswith(rel + "/")}
        mismatch = under_dump != set(expected)
        for name, entry in expected.items():
            path = present.get(name)
            if (sums.get(name) != entry["sha256"] or path is None
                    or path.stat().st_size != entry["size_bytes"]):
                mismatch = True
        if mismatch:
            findings.append(Finding("CHECKSUM_MISMATCH", True, "manifest와 덤프가 다릅니다"))
        if level == "toc" and not any(f.blocking for f in findings):
            if tools is None:
                raise BackupError("TOOL_MISSING", "toc 검증에는 PgTools가 필요합니다")
            major = tools.tool_majors()["pg_restore"]
            if major != manifest.dump["pg_restore_major"]:
                findings.append(Finding("TOC_TOOL_CHANGED", False,
                                        "pg_restore major가 달라 TOC를 비교하지 않았습니다"))
            elif toc_digest(tools.list_toc(artifact / rel))[0] != manifest.dump["toc_sha256"]:
                findings.append(Finding("TOC_MISMATCH", True, "TOC가 manifest와 다릅니다"))
    except BackupError as exc:
        findings.append(Finding(exc.code, True, exc.message))
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
        # 권한·UTF-8이 아닌 이름 등 한 artifact의 읽기 실패는 예외가 아니라 blocking finding이다.
        findings.append(Finding("ARTIFACT_UNREADABLE", True, type(exc).__name__))
    return VerifyResult(not any(f.blocking for f in findings), level, tuple(findings), trusted)


# --- 보존 정리 -----------------------------------------------------------------------------


@dataclass(frozen=True)
class RetentionPolicy:
    keep_count: int = 7
    keep_days: int | None = None
    previous_keep: timedelta = timedelta(days=7)
    stale_partial_after: timedelta = timedelta(hours=6)
    adopt_instances: frozenset[str] = frozenset()

    def __post_init__(self) -> None:
        if type(self.keep_count) is not int or self.keep_count < 1:
            raise BackupError("NAME_INVALID", "keep_count는 1 이상이어야 합니다")


@dataclass(frozen=True)
class GcResult:
    delete: tuple[str, ...]
    kept: dict[str, str]
    unreadable: tuple[str, ...]
    other_instance_kept: tuple[str, ...]
    #: 정리 대상 흔적 이름: 오래된 `.partial` 디렉터리와 삭제 중이던 `.deleting` tombstone을
    #: 모두 담는다(필드 이름은 호환을 위해 그대로다).
    stale_partials: tuple[str, ...]
    freed_bytes: int
    dry_run: bool
    #: 지우려다 실패해 남은 artifact id·흔적 이름. 다음 정리가 다시 시도한다.
    delete_failed: tuple[str, ...] = ()

    def to_json(self) -> dict[str, Any]:
        return {"delete": list(self.delete), "kept": self.kept,
                "unreadable": list(self.unreadable),
                "other_instance_kept": list(self.other_instance_kept),
                "stale_partials": list(self.stale_partials), "freed_bytes": self.freed_bytes,
                "dry_run": self.dry_run, "delete_failed": list(self.delete_failed)}


def _dir_bytes(path: Path) -> int:
    """artifact 크기(`db.dir/…` 포함). symlink는 따라가지도 세지도 않는다."""
    total = 0
    for _, _, st in _walk_entries(path):
        if stat.S_ISREG(st.st_mode):
            total += st.st_size
    return total


def _newest_mtime(path: Path) -> float:
    """트리 전체의 최신 mtime. 실행 중인 `pg_dump`가 하위 파일을 써도 디렉터리 mtime은 변하지
    않으므로 재귀로 본다(symlink는 따라가지 않는다)."""
    newest = path.lstat().st_mtime
    stack = [path]
    while stack:
        try:
            with os.scandir(stack.pop()) as entries:
                for entry in entries:
                    try:
                        st = entry.stat(follow_symlinks=False)
                    except OSError:
                        continue
                    newest = max(newest, st.st_mtime)
                    if stat.S_ISDIR(st.st_mode):
                        stack.append(Path(entry.path))
        except OSError:
            continue
    return newest


def _safe_bytes(path: Path) -> int:
    try:
        return _dir_bytes(path)
    except (OSError, BackupError):
        return 0


_RUN_STATES = ("running", "done", "failed", "rolled_back", "failed_latched")


def _read_role_run(role: str, path: Path) -> dict[str, Any]:
    """symlink를 따르지 않고 읽고, 해당 역할의 기록인지 확인한다."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | getattr(os, "O_NOFOLLOW", 0))
        with os.fdopen(fd, encoding="utf-8") as handle:
            info = os.fstat(handle.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_size > 4 * 1024 * 1024:
                raise BackupError("RUN_MISSING", "실행 기록의 종류 또는 크기를 확인하세요")
            data = json.load(handle)
    except (OSError, ValueError, RecursionError) as exc:
        raise BackupError("RUN_MISSING", "실행 기록을 읽지 못했습니다") from exc
    if (not isinstance(data, dict) or data.get("role") != role
            or not isinstance(data.get("database"), dict)
            or not isinstance(data["database"].get("name"), str)
            or data.get("state") not in _RUN_STATES
            or data.get("kind") not in ("drill", "restore_swap", "rollback")
            or (data["kind"] == "rollback"
                and not _BACKUP_ID.fullmatch(str(data.get("parent_run_id"))))
            or data.get("run_id") != path.stem):
        raise BackupError("RUN_MISSING", "이 대상의 실행 기록이 아닙니다")
    return dict(data)


def _assert_retention_safe(root: Path, role: str) -> None:
    """복원 해소가 manifest를 다시 읽을 수 있도록 역할 잠금 안에서 확인한다."""
    directory = root / role / ".runs"
    try:
        mode = directory.lstat().st_mode
    except FileNotFoundError:
        return
    except OSError as exc:
        raise BackupError("RUN_MISSING", "실행 기록 경로를 확인하지 못했습니다") from exc
    if not stat.S_ISDIR(mode):
        raise BackupError("RUN_MISSING", "실행 기록 디렉터리를 확인하세요")
    try:
        paths = list(directory.iterdir())
    except OSError as exc:
        raise BackupError("RUN_MISSING", "실행 기록 목록을 확인하지 못했습니다") from exc
    for path in paths:
        if path.suffix != ".json" or not _BACKUP_ID.fullmatch(path.stem):
            continue
        record = _read_role_run(role, path)
        if record["kind"] != "drill" and record["state"] in ("running", "failed_latched"):
            raise BackupError("RUN_LATCHED", "복원 실행을 해소한 뒤 보존 정리를 다시 시도하세요")


def gc_backups(
    root: Path,
    role: str,
    policy: RetentionPolicy,
    *,
    system_identifier: str | None,
    verified: frozenset[str] = frozenset(),
    dry_run: bool = True,
    now: datetime | None = None,
    modes: ArtifactModes = DEFAULT_MODES,
    tools: PgTools | None = None,
    maintenance_db: str = "postgres",
) -> GcResult:
    """파일 artifact 보존 정리(설계 §6·§12.5). DB(staging·이전 DB) 정리는 `db_restore_swap`.

    custom·directory artifact를 한 묶음으로 센다(같은 역할·같은 instance). 읽지 못하는
    artifact(옛 1·모르는 manifest 판 포함)는 지우지 않는다. 지울 때는 먼저 `.<id>.deleting`으로
    rename해 목록에서 한 번에 빼고 지운다 — 파일이 많은 directory 덤프를 지우다 멈춰도 반쯤 지운
    artifact가 `unreadable`로 남아 영영 정리되지 않는 일이 없다. 남은 `.deleting`은 다음 정리가
    지운다(역할 잠금 안에서만 생기므로 나이와 무관하다).

    한 artifact의 rename·삭제 실패는 `delete_failed`로 보고하고 나머지를 계속 처리한다.
    지우는 정리(`dry_run=False`)는 flock에 더해 advisory 역할 잠금을 쥐어야 하므로 `tools`가
    필요하다(`TOOL_MISSING`). 오래된 `.partial`은 트리 전체의 최신 mtime으로 판정하고 기준은
    `max(stale_partial_after, tools.timeout + 1시간)`이다.
    """
    if not dry_run and tools is None:
        raise BackupError("TOOL_MISSING", "지우는 정리에는 advisory 잠금용 PgTools가 필요합니다")
    current = now or datetime.now(UTC)
    stale_after = policy.stale_partial_after.total_seconds()
    timeout = getattr(tools, "timeout", None)
    if isinstance(timeout, int | float) and not isinstance(timeout, bool):
        stale_after = max(stale_after, float(timeout) + 3600)
    with ExitStack() as stack:
        stack.enter_context(role_lock(root, role, modes))
        lock = (stack.enter_context(_role_advisory(tools, role, maintenance_db))
                if tools is not None else None)
        _assert_retention_safe(root, role)
        records = list_backups(root, role)
        instances = {system_identifier, *policy.adopt_instances}
        mine = [r for r in records if r.manifest is not None
                and r.manifest.source.get("system_identifier") in instances]
        other = tuple(r.backup_id for r in records if r.manifest is not None and r not in mine)
        unreadable = tuple(r.backup_id for r in records if r.state == "unreadable")
        kept: dict[str, str] = {}
        for index, record in enumerate(mine):  # 최신순
            assert record.manifest is not None
            created = datetime.strptime(record.manifest.created_at,
                                        "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)
            if index < policy.keep_count:
                kept[record.backup_id] = "keep_count"
            elif policy.keep_days is not None and current - created <= timedelta(
                    days=policy.keep_days):
                kept[record.backup_id] = "keep_days"
            elif record.pinned:
                kept[record.backup_id] = "pinned"
        newest_verified = next((r.backup_id for r in mine if r.backup_id in verified), None)
        if newest_verified is not None and newest_verified not in kept:
            kept[newest_verified] = "newest_verified"
        delete = tuple(r.backup_id for r in mine if r.backup_id not in kept)
        # 이전 검증 ID는 추가 보존에만 쓴다. 보존본의 현재 무결성은 잠금 안에서 다시 확인한다.
        if delete and kept:
            if not any(verify_backup(None, root, role, key).ok for key in kept):
                delete = ()
        if not kept:
            delete = ()
        partials: list[str] = []
        try:
            leftovers = sorted(p for p in (root / role).iterdir()
                               if p.name.startswith(".") and p.is_dir() and not p.is_symlink())
        except OSError as exc:
            raise BackupError("ARTIFACT_UNREADABLE", type(exc).__name__) from exc
        for p in leftovers:
            if p.name.endswith(".deleting"):
                partials.append(p.name)
            elif p.name.endswith(".partial"):
                try:
                    if current.timestamp() - _newest_mtime(p) > stale_after:
                        partials.append(p.name)
                except OSError:
                    continue
        sizes = {b: _safe_bytes(root / role / b) for b in delete}
        failed: list[str] = []
        freed = 0
        if dry_run:
            freed = sum(sizes.values())
        else:
            for backup_id in delete:
                path = _artifact_dir(root, role, backup_id)
                tomb = root / role / f".{backup_id}.deleting"
                try:
                    if path.is_symlink():
                        continue
                    if lock is not None:
                        _assert_role_locked(lock, role)
                    os.rename(path, tomb)
                    _fsync_dir(root / role)
                    shutil.rmtree(tomb)
                except OSError:
                    failed.append(backup_id)
                    continue
                if tomb.exists():  # rmtree가 조용히 끝났는데 남았으면 지운 것으로 세지 않는다
                    failed.append(backup_id)
                else:
                    freed += sizes[backup_id]
            for name in partials:
                leftover = root / role / name
                with suppress(OSError):
                    shutil.rmtree(leftover)
                if leftover.exists():
                    failed.append(name)
        return GcResult(delete, kept, unreadable, other, tuple(partials), freed, dry_run,
                        tuple(failed))
