"""Common 백업 엔진 사본·Manager 실행자(`services/backup_engine.py`) 시험. Docker·PostgreSQL 없이 돈다."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
from pathlib import Path

import pytest

from kor_travel_docker_manager.services import backup_engine as be
from kor_travel_docker_manager.services import standalone_backup
from kor_travel_docker_manager.services._common_backup import _SHA256
from kor_travel_docker_manager.services._common_backup import db_backup as eng
from kor_travel_docker_manager.services._common_backup import db_restore_swap as swap

REPO = Path(__file__).resolve().parents[2]
COPY_DIR = Path(be.__file__).parent / "_common_backup"
posix = pytest.mark.skipif(os.name != "posix", reason="POSIX 권한·fcntl 필요")


# --- 사본 고정 ----------------------------------------------------------------------------


def test_engine_copies_match_pins_and_vendored_manifest():
    manifest = json.loads((REPO / "kor-travel-common.backup.vendored.json").read_text(encoding="utf-8"))
    pinned = {Path(c["path"]).name: c["sha256"] for c in manifest["copies"]
              if "/_common_backup/" in c["path"]}
    assert pinned == _SHA256
    for name, digest in _SHA256.items():
        assert hashlib.sha256((COPY_DIR / name).read_bytes()).hexdigest() == digest
    # 엔진 v2 사본이다(v1 사본이면 v2 artifact를 읽지 못한다).
    assert eng.SCHEMA_VERSION == 2 and eng.SUPPORTED_SCHEMA_VERSIONS == (2,)
    assert swap.PLAN_TOKEN_VERSION == "2"
    # Common 사본 규칙: `_common_backup/__init__.py`의 docstring이 고정 커밋을 적는다.
    init = (COPY_DIR / "__init__.py").read_text(encoding="utf-8")
    assert f"kor-travel-common@{manifest['common_commit']}" in init


# --- 설정 ---------------------------------------------------------------------------------


def test_writer_containers_and_trust_and_create_options(monkeypatch):
    monkeypatch.delenv("KTDM_RESTORE_WRITERS_GEO", raising=False)
    assert be.writer_containers("geo") is None
    monkeypatch.setenv("KTDM_RESTORE_WRITERS_GEO", " kor-travel-geo-api , kor-travel-geo-dagster ")
    assert be.writer_containers("geo") == ("kor-travel-geo-api", "kor-travel-geo-dagster")
    monkeypatch.setenv("KTDM_RESTORE_WRITERS_GEO", "")
    assert be.writer_containers("geo") == ()
    monkeypatch.setenv("KTDM_RESTORE_WRITERS_GEO", " , ")
    with pytest.raises(be.BackupEngineError, match="CONFIG_INVALID"):
        be.writer_containers("geo")
    monkeypatch.setenv("KTDM_RESTORE_WRITERS_GEO", "bad name;rm")
    with pytest.raises(be.BackupEngineError) as exc:
        be.writer_containers("geo")
    assert exc.value.code == "CONFIG_INVALID"

    monkeypatch.setenv("KTDM_BACKUP_TRUSTED_UIDS", "1001, 1002")
    trust = be.engine_trust()
    assert {1001, 1002} <= trust.trusted_uids
    monkeypatch.setenv("KTDM_BACKUP_TRUSTED_UIDS", "root")
    with pytest.raises(be.BackupEngineError):
        be.engine_trust()

    monkeypatch.delenv(be.DUMP_FORMAT_ENV, raising=False)
    assert be.CreateOptions.from_env() == be.CreateOptions("custom", 2, 1)
    monkeypatch.setenv(be.DUMP_FORMAT_ENV, "directory")
    monkeypatch.setenv(be.JOBS_ENV, "4")
    assert be.CreateOptions.from_env() == be.CreateOptions("directory", 2, 4)
    monkeypatch.setenv(be.DUMP_FORMAT_ENV, "tar")
    with pytest.raises(be.BackupEngineError):
        be.CreateOptions.from_env()


def test_engine_root_is_parent_of_legacy_role_dirs(monkeypatch, tmp_path):
    monkeypatch.setenv("KTDM_BACKUP_ROOT", str(tmp_path))
    assert be.engine_root() == tmp_path
    assert standalone_backup.backup_root_for_role("pinvi") == tmp_path / "pinvi"
    target = be.swap_target("map_application")
    assert target.database == "kor_travel_map" and target.root == tmp_path


# --- docker exec 어댑터 -------------------------------------------------------------------


class Recorder:
    def __init__(self, fail_on: str | None = None):
        self.calls: list[list[str]] = []
        self.fail_on = fail_on

    def __call__(self, argv, **kwargs):
        argv = [str(a) for a in argv]
        self.calls.append(argv)
        if argv[1] == "inspect":
            state = b"exited" if argv[-1] == "offline" else b"running"
            return subprocess.CompletedProcess(argv, 0, stdout=state, stderr=b"")
        failed = self.fail_on is not None and any(self.fail_on in a for a in argv)
        stdout = b"pg_dump (PostgreSQL) 18.1\n" if "--version" in argv else b""
        return subprocess.CompletedProcess(argv, 1 if failed else 0, stdout=stdout,
                                           stderr=b"boom" if failed else b"")


def _tools(monkeypatch, tmp_path, recorder, role="geo"):
    monkeypatch.setenv("KTDM_BACKUP_ROOT", str(tmp_path))
    monkeypatch.setattr(be, "_discover_port", lambda container: 11000)
    monkeypatch.setattr(be, "_discover_admin_role", lambda container: "postgres")
    monkeypatch.setattr(subprocess, "run", recorder)
    return be.DockerExecPgTools.for_role(role)


def test_docker_exec_prefix_and_restore_staging(monkeypatch, tmp_path):
    recorder = Recorder()
    tools = _tools(monkeypatch, tmp_path, recorder)
    assert list(tools.argv_prefix) == ["docker", "exec", "-i", "--user", "postgres", "-e",
                                       "PGPORT=11000", "-e", "PGUSER=postgres",
                                       "kor-travel-shared-postgres"]
    dump = tmp_path / "geo" / "20261217T030000Z-1a2b3c4d" / "db.dir"
    dump.mkdir(parents=True)
    (dump / "toc.dat").write_bytes(b"toc")
    tools.restore_from(dump, "kor_travel_geo__rs_1a2b3c4d", jobs=4,
                       application_name="ktdb:20261217T030000Z-1a2b3c4d")
    mkdir, copy_in, chown, restore, cleanup = recorder.calls
    tmp = mkdir[-1]
    assert mkdir[:6] == ["docker", "exec", "--user", "postgres", "kor-travel-shared-postgres",
                         "mkdir"] and tmp.startswith("/tmp/ktdb-")
    assert copy_in == ["docker", "cp", str(dump), f"kor-travel-shared-postgres:{tmp}/db.dir"]
    assert chown[2:4] == ["--user", "root"] and chown[-1] == f"{tmp}/db.dir"
    assert "pg_restore" in restore and "--jobs=4" in restore and restore[-1] == f"{tmp}/db.dir"
    assert cleanup[-3:] == ["-rf", "--", tmp] and "root" in cleanup
    assert tools.restore_copy_bytes(dump) == 3
    assert tools._paths == {}


def test_docker_exec_cleans_up_when_restore_fails(monkeypatch, tmp_path):
    recorder = Recorder(fail_on="pg_restore")
    tools = _tools(monkeypatch, tmp_path, recorder)
    dump = tmp_path / "db.dump"
    dump.write_bytes(b"x")
    with pytest.raises(eng.BackupError) as exc:
        tools.restore_from(dump, "kor_travel_geo", jobs=1, application_name="ktdb")
    assert exc.value.code == "RESTORE_FAILED"
    assert recorder.calls[-1][-3:-1] == ["-rf", "--"]  # 임시 디렉터리는 지운다
    assert tools._paths == {}


def test_docker_exec_directory_dump_copies_out(monkeypatch, tmp_path):
    recorder = Recorder()
    tools = _tools(monkeypatch, tmp_path, recorder)
    host = tmp_path / "geo" / ".x.partial" / "db.dir"
    tools.dump_directory_to("kor_travel_geo", host, compression="zstd:3", jobs=2, no_owner=False)
    mkdir, dump, copy_out, cleanup = recorder.calls
    tmp = mkdir[-1]
    assert "--format=directory" in dump and "--jobs=2" in dump
    assert f"--file={tmp}/db.dir" in dump
    assert copy_out == ["docker", "cp", f"kor-travel-shared-postgres:{tmp}/db.dir", str(host)]
    assert cleanup[-1] == tmp


@pytest.mark.parametrize(
    ("role", "excluded"),
    [("pinvi", ["--exclude-table-data=app.car_*"]),
     ("transport", ["--exclude-table-data=public.my_car_*"]), ("geo", [])],
)
def test_my_car_rows_stay_out_of_engine_dumps(monkeypatch, tmp_path, role, excluded):
    recorder = Recorder()
    tools = _tools(monkeypatch, tmp_path, recorder, role)
    tools.dump_to("db", tmp_path / "db.dump", compression="zstd:3", no_owner=False)
    tools.dump_directory_to("db", tmp_path / "db.dir", compression="zstd:3", jobs=2, no_owner=True)
    tools.list_toc(tmp_path / "db.dump")
    assert sum("pg_dump" in call for call in recorder.calls) == 2
    assert any("pg_restore" in call for call in recorder.calls)
    for call in recorder.calls:
        assert [x for x in call if x.startswith("--exclude")] == (excluded if "pg_dump" in call else [])


def test_writer_hooks_stop_and_restart_in_reverse(monkeypatch):
    recorder = Recorder(fail_on="second")
    monkeypatch.setattr(subprocess, "run", recorder)
    hooks = be.ContainerWriterHooks(writers=("first", "second", "third"))
    intents = []
    result = hooks.drain_with_intent(intents.append)
    assert intents == [("first",), ("first", "second")]
    assert not result.ok and result.code == "WRITER_STOP_FAILED:second"
    assert hooks.undrain().failed_writers == ("second",)
    assert [c[1] for c in recorder.calls] == [
        "inspect", "stop", "inspect", "stop", "inspect", "start", "inspect", "inspect",
    ]
    assert recorder.calls[-1][-1] == "first"
    ok = be.ContainerWriterHooks(writers=("a", "offline", "b"))
    recorder.calls.clear()
    recorder.fail_on = None
    intents.clear()
    assert ok.drain_with_intent(intents.append).ok and ok.undrain().ok
    assert intents == [("a",), ("a", "b")]
    assert [c[-1] for c in recorder.calls if c[1] == "start"] == ["b", "a"]
    assert not any(c[1] in ("stop", "start") and c[-1] == "offline" for c in recorder.calls)
    assert ok.schema_revision("db") is None
    assert be.ContainerWriterHooks(revision=lambda db: f"rev-{db}").schema_revision("x") == "rev-x"


@pytest.mark.parametrize("state", [b"exited", b"restarting", b"", None])
def test_restart_checks_all_writers_after_last_start(monkeypatch, state):
    starts = []
    checks = []
    waits = []

    def docker(args, **kwargs):
        name = args[-1]
        if args[0] == "start":
            starts.append(name)
            if name == "lost":
                raise eng.BackupError("DOCKER_FAILED", "timeout")
        if args[0] == "inspect" and starts:
            checks.append((tuple(starts), name))
            if name == "api" and waits:
                if state is None:
                    raise eng.BackupError("DOCKER_FAILED", "inspect")
                return state
        return b"running"

    monkeypatch.setattr(be, "_docker", docker)
    monkeypatch.setattr(be.time, "sleep", waits.append)
    hooks = be.ContainerWriterHooks(writers=("ok", "lost", "api"))
    assert hooks.drain_with_intent(lambda names: None).ok
    result = hooks.undrain()
    assert not result.ok and result.failed_writers == ("api", "lost")
    assert starts == ["api", "lost", "ok"]
    assert waits == [1]
    assert checks == [(tuple(starts), name) for name in starts * 2]


def test_resolve_keeps_latch_on_late_exit(monkeypatch, tmp_path):
    monkeypatch.setenv("KTDM_BACKUP_ROOT", str(tmp_path))
    ctx = be.EngineContext("geo", object(), be.swap_target("geo"), object(), ("api",))
    monkeypatch.setattr(be, "load_run", lambda *a: {"writer_intent": ["api"]})
    states = iter([b"running", b"exited"])
    monkeypatch.setattr(be, "_writer_state", lambda name: next(states))
    with pytest.raises(be.BackupEngineError, match="UNDRAIN_FAILED"):
        be.resolve(ctx, "run", confirm="RESOLVE run", executor="t")


def test_failed_restart_tracks_only_failed_writers(monkeypatch):
    recorder = Recorder()
    monkeypatch.setattr(subprocess, "run", recorder)
    hooks = be.ContainerWriterHooks(writers=("first", "second", "offline"))
    assert hooks.drain_with_intent(lambda names: None).ok
    recorder.fail_on = "second"
    result = hooks.undrain()
    assert not result.ok and result.failed_writers == ("second",)
    assert [c[-1] for c in recorder.calls if c[1] == "start"] == ["second", "first"]


def test_rollback_requires_explicit_inventory(monkeypatch, tmp_path):
    monkeypatch.setenv("KTDM_BACKUP_ROOT", str(tmp_path))
    ctx = be.EngineContext("geo", object(), be.swap_target("geo"), object(), None)
    calls = []

    def rollback(*args, **kwargs):
        calls.append(kwargs["confirm"])
        return {"state": "done"}

    monkeypatch.setattr(be, "rollback_restore_swap", rollback)
    args = dict(confirm="ROLLBACK geo TO previous", reason="복원 취소 시험", executor="t")
    with pytest.raises(be.BackupEngineError, match="WRITERS_UNCONFIGURED"):
        be.rollback(ctx, "run", **args)
    assert calls == []
    ctx.writers = ()
    assert be.rollback(ctx, "run", **args)["state"] == "done"
    assert calls == [args["confirm"]]


def test_resolve_requires_restarted_writers(monkeypatch, tmp_path):
    monkeypatch.setenv("KTDM_BACKUP_ROOT", str(tmp_path))
    ctx = be.EngineContext("geo", object(), be.swap_target("geo"), object(), ())
    monkeypatch.setattr(subprocess, "run", Recorder())
    saved = {"failed_writers": ["offline"]}
    monkeypatch.setattr(be, "load_run", lambda *a: saved)
    monkeypatch.setattr(be, "resolve_latched_run", lambda *a, **kw: {"state": "done"})
    with pytest.raises(be.BackupEngineError, match="WRITER_NOT_CONFIGURED"):
        be.resolve(ctx, "run", confirm="RESOLVE run", executor="t")
    ctx.writers = ("offline", "api")
    with pytest.raises(be.BackupEngineError, match="UNDRAIN_FAILED"):
        be.resolve(ctx, "run", confirm="RESOLVE run", executor="t")
    saved["failed_writers"] = ["api"]
    assert be.resolve(ctx, "run", confirm="RESOLVE run", executor="t")["state"] == "done"


# --- 계획 --------------------------------------------------------------------------------


def _plan_stub(**over):
    base = dict(run_id="20261218T040000Z-00aa11bb", backup_id="20261217T030000Z-1a2b3c4d",
                database="kor_travel_geo", staging="s", previous="p", confirm_phrase="RESTORE x",
                plan_digest="d" * 64, findings=(), notes=("n",))
    base.update(over)
    return swap.RestorePlan(**base)


def test_plan_blocks_without_writer_configuration(monkeypatch, tmp_path):
    monkeypatch.setenv("KTDM_BACKUP_ROOT", str(tmp_path))
    monkeypatch.setattr(be, "plan_restore_swap", lambda *a, **k: _plan_stub())
    ctx = be.EngineContext("geo", object(), be.swap_target("geo"), object(), None)
    plan = be.plan(ctx, "20261217T030000Z-1a2b3c4d")
    assert not plan.can_run
    assert plan.findings[-1].code == "WRITERS_UNCONFIGURED"
    with pytest.raises(be.BackupEngineError) as exc:
        be.execute_restore(ctx, "20261217T030000Z-1a2b3c4d", run_id=plan.run_id,
                           plan_digest=plan.plan_digest, confirm="x", reason="사유입니다",
                           executor="t")
    assert exc.value.code == "PLAN_BLOCKED"
    ctx.writers = ("kor-travel-geo-api",)
    plan = be.plan(ctx, "20261217T030000Z-1a2b3c4d")
    assert plan.can_run and plan.notes[-1] == "복원 동안 멈추는 컨테이너: kor-travel-geo-api"
    with pytest.raises(be.BackupEngineError) as invalid:
        be.plan(ctx, "../etc")
    assert invalid.value.code == "NAME_INVALID"


# --- 옛 백업 등록 ------------------------------------------------------------------------


class FakeTools:
    def tool_majors(self):
        return {"pg_dump": 18, "pg_restore": 18, "psql": 18}

    def sql(self, database, script, *, variables=None, single_transaction=False,
            application_name="ktdb"):
        assert "pg_database" in script
        return [["16384", variables["db"], "geo_owner", "UTF8", "c", "C.UTF-8", "C.UTF-8",
                 "\\N", "\\N", "pg_default", "f", "f", "999", "18.1", "180001", "7412"]]

    def list_toc(self, host_path):
        return "3; 2615 16390 SCHEMA - app geo_owner\n210; 1259 16391 TABLE app t geo_owner\n"


def _legacy_set(root: Path, role: str, stamp: int, data: bytes) -> str:
    directory = root / role
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    name = f"{role}-{stamp}.dump"
    (directory / name).write_bytes(data)
    os.chmod(directory / name, 0o600)
    (directory / f"{role}-{stamp}.manifest").write_text(json.dumps({
        "role": role, "created_at_unix": stamp, "duration_sec": 1.5, "byte_size": len(data),
        "sha256": hashlib.sha256(data).hexdigest(), "backup_filename": name,
        "instance": "kor-travel-shared-postgres:127.0.0.1:11000/kor_travel_geo",
        "db_size_bytes": 4096, "toc_entry_count": 2, "alembic_head": "rev7"}), encoding="utf-8")
    (directory / f"{role}-{stamp}.manifest").chmod(0o600)
    return name


@posix
def test_adopt_legacy_registers_a_v2_artifact_without_rewriting_the_dump(monkeypatch, tmp_path):
    monkeypatch.setenv("KTDM_BACKUP_ROOT", str(tmp_path))
    monkeypatch.delenv("KTDM_BACKUP_SHARED_GROUP", raising=False)
    name = _legacy_set(tmp_path, "geo", 1_797_000_000, b"legacy-dump")
    ctx = be.EngineContext("geo", FakeTools(), be.swap_target("geo"), be.ContainerWriterHooks(),
                           ())
    assert [i["backup_filename"] for i in be.legacy_candidates("geo")] == [name]
    manifest = be.adopt_legacy(ctx, name)
    assert manifest.schema_version == 2 and manifest.dump_format == "custom"
    assert manifest.schema_revision == "rev7"
    assert manifest.labels == {"legacy_manifest": "geo-1797000000.manifest",
                               "legacy_db_info": "current"}
    assert manifest.source == {"instance": "kor-travel-shared-postgres", "system_identifier": "7412"}
    artifact = tmp_path / "geo" / manifest.backup_id
    assert (artifact / "db.dump").read_bytes() == b"legacy-dump"
    assert (artifact / "db.dump").stat().st_ino != (tmp_path / "geo" / name).stat().st_ino
    (tmp_path / "geo" / name).write_bytes(b"changed after adoption")
    result = eng.verify_backup(None, tmp_path, "geo", manifest.backup_id,
                               trust=be.engine_trust(), block_untrusted=True)
    assert result.ok, result.findings
    (tmp_path / "geo" / name).write_bytes(b"legacy-dump")
    rows = be.list_engine_backups("geo")
    assert [(r["backup_id"], r["schema_version"]) for r in rows] == [(manifest.backup_id, 2)]
    assert be.legacy_candidates("geo") == []
    with pytest.raises(be.BackupEngineError) as again:
        be.adopt_legacy(ctx, name)
    assert again.value.code == "NAME_TAKEN"
    # 옛 목록은 엔진 하위 디렉터리를 보지 않는다(옛 gc가 지우지 않는다).
    assert [m.backup_filename for m in standalone_backup.list_standalone_backups("geo")] == [name]


@posix
def test_adopt_legacy_refuses_a_dump_that_does_not_match_its_manifest(monkeypatch, tmp_path):
    monkeypatch.setenv("KTDM_BACKUP_ROOT", str(tmp_path))
    name = _legacy_set(tmp_path, "geo", 1_797_000_000, b"legacy-dump")
    (tmp_path / "geo" / name).write_bytes(b"tampered!!!")
    ctx = be.EngineContext("geo", FakeTools(), be.swap_target("geo"), be.ContainerWriterHooks(),
                           ())
    with pytest.raises(be.BackupEngineError) as exc:
        be.adopt_legacy(ctx, name)
    assert exc.value.code == "CHECKSUM_MISMATCH"
    with pytest.raises(be.BackupEngineError):
        be.adopt_legacy(ctx, "../geo-1.dump")
    assert not [p for p in (tmp_path / "geo").iterdir() if p.name.startswith(".") and p.is_dir()]


def test_writers_must_be_owned_by_this_host(monkeypatch, tmp_path):
    from kor_travel_docker_manager.services.errors import DeploymentContractError

    monkeypatch.setenv("KTDM_BACKUP_ROOT", str(tmp_path))
    monkeypatch.setenv("KTDM_RESTORE_WRITERS_GEO", "kor-travel-geo-api")
    monkeypatch.setattr(be, "require_local_backup_role", lambda role: None)
    monkeypatch.setattr(be, "_discover_port", lambda container: 11000)
    monkeypatch.setattr(be, "_discover_admin_role", lambda container: "postgres")

    def remote(name):
        raise DeploymentContractError(f"{name} is owned by another host")

    monkeypatch.setattr(be, "require_local_container", remote)
    with pytest.raises(be.BackupEngineError) as exc:
        be.EngineContext.for_role("geo")
    assert exc.value.code == "WRITER_NOT_LOCAL"
    monkeypatch.setattr(be, "require_local_container", lambda name: None)
    ctx = be.EngineContext.for_role("geo")
    assert ctx.writers == ("kor-travel-geo-api",) and ctx.hooks.writers == ctx.writers


def test_directory_toc_listing_stages_only_toc_dat(monkeypatch, tmp_path):
    recorder = Recorder()
    tools = _tools(monkeypatch, tmp_path, recorder)
    dump = tmp_path / "db.dir"
    dump.mkdir()
    (dump / "toc.dat").write_bytes(b"toc")
    (dump / "3001.dat.zst").write_bytes(b"x" * 100)
    tools.list_toc(dump)
    mkdir_tmp, mkdir_dir, copy_in, chown, listing, cleanup = recorder.calls
    tmp = mkdir_tmp[-1]
    assert mkdir_dir[-1] == f"{tmp}/db.dir"
    assert copy_in == ["docker", "cp", str(dump / "toc.dat"),
                       f"kor-travel-shared-postgres:{tmp}/db.dir/toc.dat"]
    assert listing[-2:] == ["--list", f"{tmp}/db.dir"]
    assert cleanup[-1] == tmp
    # custom 파일은 복사 없이 stdin으로 넘긴다.
    recorder.calls.clear()
    single = tmp_path / "db.dump"
    single.write_bytes(b"x")
    tools.list_toc(single)
    assert len(recorder.calls) == 1 and recorder.calls[0][-1] == "--list"


def test_v2_adapter_binds_create_and_gc_to_the_local_context(monkeypatch, tmp_path):
    from unittest.mock import create_autospec

    monkeypatch.setenv("KTDM_BACKUP_ROOT", str(tmp_path))
    monkeypatch.setenv(be.MANIFEST_VERSION_ENV, "1")
    with pytest.raises(be.BackupEngineError, match="CONFIG_INVALID"):
        be.CreateOptions.from_env()
    ctx = be.EngineContext("geo", FakeTools(), be.swap_target("geo"), be.ContainerWriterHooks(), ())
    create = create_autospec(eng.create_backup)
    collect = create_autospec(eng.gc_backups)
    monkeypatch.setattr(be, "create_backup", create)
    monkeypatch.setattr(be, "gc_backups", collect)
    be.create(ctx, options=be.CreateOptions())
    assert create.call_args.kwargs["dump_format"] == "custom"
    be.gc(ctx, keep=3, system_identifier="7412")
    assert collect.call_args.kwargs["dry_run"] and collect.call_args.kwargs["tools"] is None
    be.gc(ctx, keep=3, system_identifier="7412", dry_run=False)
    assert collect.call_args.kwargs["tools"] is ctx.tools


@posix
def test_adopt_rejects_untrusted_source_before_copying(monkeypatch, tmp_path):
    monkeypatch.setenv("KTDM_BACKUP_ROOT", str(tmp_path))
    name = _legacy_set(tmp_path, "geo", 1_797_000_000, b"legacy-dump")
    ctx = be.EngineContext("geo", FakeTools(), be.swap_target("geo"), be.ContainerWriterHooks(), ())
    (tmp_path / "geo" / name).chmod(0o660)
    with pytest.raises(be.BackupEngineError, match="ARTIFACT_UNTRUSTED"):
        be.adopt_legacy(ctx, name)
    assert not be.list_engine_backups("geo")


def test_no_stop_without_durable_intent(monkeypatch):
    recorder = Recorder()
    monkeypatch.setattr(subprocess, "run", recorder)
    hooks = be.ContainerWriterHooks(writers=("api",))
    assert not hooks.drain().ok

    def reject(names):
        raise OSError("disk full")

    with pytest.raises(OSError):
        hooks.drain_with_intent(reject)
    assert hooks.undrain().ok
    assert [c[1] for c in recorder.calls] == ["inspect"]


@pytest.mark.parametrize("crash", [False, True])
def test_writer_latch_survives_lost_stop_and_fresh_cli(monkeypatch, tmp_path, crash):
    monkeypatch.setenv("KTDM_BACKUP_ROOT", str(tmp_path))
    target = be.swap_target("geo")
    run_id = swap.new_run_id()
    run = swap._Run(target, swap._new_record(
        "restore_swap", run_id, target, executor="t", requester=None, reason="시험"), None)
    states = {"manual": b"exited", "api": b"running"}
    calls = []

    def docker(argv, **kwargs):
        calls.append(argv[1])
        name = argv[-1]
        if argv[1] == "stop":
            assert swap.load_run(target, run_id)["writer_intent"] == ["api"]
            states[name] = b"exited"
            if not crash:
                raise subprocess.TimeoutExpired(argv, 90)
        else:
            assert argv[1] == "inspect"
        return subprocess.CompletedProcess(argv, 0, stdout=states[name])

    monkeypatch.setattr(subprocess, "run", docker)
    hooks = be.ContainerWriterHooks(writers=tuple(states))
    result = hooks.drain_with_intent(lambda names: run.set(writer_intent=list(names)))
    if crash:
        assert result.ok  # undrain 전에 실행자를 잃었다.
    else:
        assert not result.ok
        assert calls[-2:] == ["stop", "inspect"]
        assert not swap._undrain(run, hooks)
        run.finish("failed_latched")
        assert swap.load_run(target, run_id)["failed_writers"] == ["api"]
    assert swap._latched(target) == [run_id]
    ctx = be.EngineContext("geo", object(), target, be.ContainerWriterHooks(), ())
    args = dict(confirm=f"RESOLVE {run_id}", executor="t")
    with pytest.raises(be.BackupEngineError, match="WRITER_NOT_CONFIGURED"):
        be.resolve(ctx, run_id, **args)
    ctx.writers = tuple(states)
    with pytest.raises(be.BackupEngineError, match="UNDRAIN_FAILED"):
        be.resolve(ctx, run_id, **args)
    assert swap._latched(target) == [run_id]
    states["api"] = b"running"
    monkeypatch.setattr(be, "resolve_latched_run", lambda *a, **kw: {"state": "done"})
    assert be.resolve(ctx, run_id, **args)["state"] == "done"
    assert "start" not in calls


def test_resolve_distinguishes_unverified_database_from_stopped_writer(monkeypatch, tmp_path):
    monkeypatch.setenv("KTDM_BACKUP_ROOT", str(tmp_path))
    ctx = be.EngineContext("geo", object(), be.swap_target("geo"), object(), ())
    monkeypatch.setattr(be, "load_run", lambda *a: {})
    monkeypatch.setattr(be, "resolve_latched_run", lambda *a, **kw: {"state": "failed_latched"})
    with pytest.raises(be.BackupEngineError, match="RESTORE_UNRESOLVED"):
        be.resolve(ctx, "run", confirm="RESOLVE run", executor="t")
