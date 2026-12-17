"""v6 execution registry가 v5 source terminal을 재작성하지 않는 회귀."""

from __future__ import annotations

import json
import os
from contextlib import nullcontext
from pathlib import Path

import pytest

from kor_travel_docker_manager import cli
from kor_travel_docker_manager.cli import build_parser
from kor_travel_docker_manager.services import runtime_execution_registry as execution_registry
from kor_travel_docker_manager.services import runtime_pair_rotation as pair_rotation
from kor_travel_docker_manager.services.runtime_execution_registry import (
    RUNTIME_EXECUTIONS_ALLOW_INSECURE_MODE_ENV,
    RuntimeExecutionRegistryError,
    block_current_execution,
    load_runtime_execution_registry,
    migrate_execution_registry,
    rebind_execution_registry,
    rotate_execution_source_binding,
    trusted_manager_source_revision,
    verify_runtime_execution_registry,
    write_runtime_execution_registry,
)
from kor_travel_docker_manager.services.runtime_pair_rotation import (
    RuntimePairRotationError,
    load_pending_runtime_pair_rotation,
    require_no_pending_runtime_pair_rotation,
    rotate_pair_with_execution,
)
from kor_travel_docker_manager.services.runtime_pin_registry import (
    build_registry,
    verify_runtime_pin_registry,
)

_MAP = "a" * 40
_PINVI = "b" * 40
_MANAGER_A = "c" * 40
_MANAGER_B = "d" * 40


@pytest.fixture(autouse=True)
def _allow_drvfs_modes(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(RUNTIME_EXECUTIONS_ALLOW_INSECURE_MODE_ENV, "1")
    monkeypatch.setenv(pair_rotation.RUNTIME_PAIR_ROTATION_ALLOW_INSECURE_MODE_ENV, "1")


def _pins():
    return build_registry(
        release_version=5,
        map_revision=_MAP,
        pinvi_revision=_PINVI,
        rotated_by="tester",
        reason="seed",
    )


def test_migration_creates_manager_aware_execution_without_changing_source_pinset(
    tmp_path: Path,
) -> None:
    pins = _pins()
    registry = migrate_execution_registry(
        pins=pins, manager_source_revision=_MANAGER_A, bound_by="tester", reason="migrate"
    )
    write_runtime_execution_registry(
        registry, path=tmp_path / "private.json", public_path=tmp_path / "public.json"
    )

    loaded = load_runtime_execution_registry(path=tmp_path / "private.json")
    assert loaded.current.source_pinset_sha256 == pins.pinset_sha256
    assert loaded.current.manager_source_revision == _MANAGER_A
    assert loaded.current.execution_identity_sha256 != pins.pinset_sha256


def test_registry_writer_refuses_a_symlinked_state_directory(tmp_path: Path) -> None:
    target = tmp_path / "target"
    target.mkdir()
    linked = tmp_path / "linked"
    linked.symlink_to(target, target_is_directory=True)
    registry = migrate_execution_registry(
        pins=_pins(), manager_source_revision=_MANAGER_A, bound_by="tester", reason="migrate"
    )

    with pytest.raises(RuntimeExecutionRegistryError, match="directory is unsafe"):
        write_runtime_execution_registry(
            registry,
            path=linked / "private.json",
            public_path=tmp_path / "public.json",
        )


def test_write_fsyncs_the_state_directory_after_replace(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """GM-10 회귀: 이전에는 이 registry만 파일 fsync 뒤 디렉터리 fsync가 없어서
    crash 시 os.replace의 디렉터리 항목 갱신이 유실될 수 있었다(특히
    block-execution 경로 — terminal 차단 기록이 사라지면 fail-open이 된다).
    지금은 secure_state_file.atomic_write_json에 위임하므로 파일마다 디렉터리
    fsync가 한 번씩 일어나야 한다.

    `secure_state_file.fsync_directory` 자체를 스파이한다 — 원시 `os.fsync` 총
    호출 수를 세면(예: 파일 fsync 포함) 이 함수가 실제로 지키는 불변("쓰기마다
    디렉터리 fsync 한 번")과 무관한 이유로도 숫자가 바뀌어 나중에 무관한 변경이
    이 테스트를 헷갈리게 깨뜨릴 수 있다."""

    from kor_travel_docker_manager.services._common import secure_state_file

    real_fsync_directory = secure_state_file.fsync_directory
    fsynced_directories: list[Path] = []

    def spy_fsync_directory(path: Path) -> None:
        fsynced_directories.append(path)
        real_fsync_directory(path)

    monkeypatch.setattr(secure_state_file, "fsync_directory", spy_fsync_directory)

    registry = migrate_execution_registry(
        pins=_pins(), manager_source_revision=_MANAGER_A, bound_by="tester", reason="migrate"
    )
    write_runtime_execution_registry(
        registry,
        path=tmp_path / "private.json",
        public_path=tmp_path / "public.json",
    )

    # private.json과 public.json은 같은 디렉터리(tmp_path)에 있으므로 값 자체는
    # 두 번 다 tmp_path지만, 호출 "횟수"가 파일 개수(2)와 같아야 한다는 것이
    # 여기서 지키려는 불변이다.
    assert fsynced_directories == [tmp_path, tmp_path]


def test_pair_rotation_write_is_not_reported_as_failed_when_only_dir_fsync_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """GM-10 회귀: runtime_pair_rotation.py의 옛 `_atomic_write`는 디렉터리
    fsync를 파일 교체와 **같은** try/except 안에서 했다 — `os.replace`가 이미
    성공한 뒤 fsync만 실패해도 임시 파일 unlink(이미 rename됐으니 no-op)+재raise로
    떨어져 "성공한 쓰기"를 실패로 잘못 보고했다. `secure_state_file.atomic_write_json`은
    디렉터리 fsync를 별도 단계로 두고 실패를 조용히 삼키므로 이 오탐이 없어야
    한다."""

    from kor_travel_docker_manager.services._common import secure_state_file

    # fsync_directory 자체는 실패를 삼키는 계약이다 — 그 계약을 우회해 강제로
    # 예외를 내면 atomic_write_bytes 입장에서는 "있을 수 없는" 상황을 시험하는
    # 것이 된다. 대신 fsync_directory 내부가 실제로 쓰는 os.fsync만, 파일 자체의
    # fsync(첫 호출)는 통과시키고 디렉터리 fsync(두 번째 호출)만 실패하게 한다.
    real_fsync = secure_state_file.os.fsync
    call_count = 0

    def flaky_fsync(fd: int) -> None:
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            real_fsync(fd)
            return
        raise OSError("simulated directory fsync failure")

    monkeypatch.setattr(secure_state_file.os, "fsync", flaky_fsync)
    path = tmp_path / "pair-rotation.json"

    pair_rotation._atomic_write(path, {"a": 1})

    assert json.loads(path.read_text(encoding="utf-8")) == {"a": 1}


def test_execution_verify_requires_an_exact_public_copy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    private = tmp_path / "private.json"
    public = tmp_path / "public.json"
    monkeypatch.setenv("KTDM_RUNTIME_EXECUTIONS_FILE", str(private))
    monkeypatch.setenv("KTDM_RUNTIME_EXECUTIONS_PUBLIC_FILE", str(public))
    registry = migrate_execution_registry(
        pins=_pins(), manager_source_revision=_MANAGER_A, bound_by="tester", reason="migrate"
    )
    write_runtime_execution_registry(registry, path=private, public_path=public)

    assert verify_runtime_execution_registry()["execution_public_copy"] == "current"
    public.write_text(
        json.dumps(
            migrate_execution_registry(
                pins=_pins(), manager_source_revision=_MANAGER_B, bound_by="tester", reason="stale"
            ).to_payload()
        ),
        encoding="utf-8",
    )
    public.chmod(0o644)
    assert verify_runtime_execution_registry()["execution_public_copy"] == "stale"
    public.write_text("{", encoding="utf-8")
    public.chmod(0o644)
    assert verify_runtime_execution_registry()["execution_public_copy"] == "malformed"


def test_execution_can_rebind_only_for_new_manager_revision() -> None:
    pins = _pins()
    registry = migrate_execution_registry(
        pins=pins, manager_source_revision=_MANAGER_A, bound_by="tester", reason="migrate"
    )
    rebound = rebind_execution_registry(
        registry=registry,
        pins=pins,
        manager_source_revision=_MANAGER_B,
        bound_by="tester",
        reason="Manager fix",
    )

    assert rebound.current.source_pinset_sha256 == registry.current.source_pinset_sha256
    assert rebound.current.execution_identity_sha256 != registry.current.execution_identity_sha256
    assert not rebound.blocked_executions
    assert not rebound.is_unconditionally_blocked_current()

    terminal = block_current_execution(registry=registry, reason="terminal")
    terminal_rebound = rebind_execution_registry(
        registry=terminal,
        pins=pins,
        manager_source_revision=_MANAGER_B,
        bound_by="tester",
        reason="Manager fix",
    )
    assert len(terminal_rebound.blocked_executions) == 1
    assert not terminal_rebound.is_unconditionally_blocked_current()


def test_source_rotation_creates_a_new_execution_and_preserves_terminal_audit() -> None:
    initial = _pins()
    terminal = block_current_execution(
        registry=migrate_execution_registry(
            pins=initial, manager_source_revision=_MANAGER_A, bound_by="tester", reason="migrate"
        ),
        reason="terminal",
    )
    rotated_pins = build_registry(
        release_version=5,
        map_revision="e" * 40,
        pinvi_revision=_PINVI,
        rotated_by="tester",
        reason="source rotation",
    )

    rotated = rotate_execution_source_binding(
        registry=terminal,
        pins=rotated_pins,
        manager_source_revision=_MANAGER_A,
        bound_by="tester",
        reason="source rotation",
    )

    assert rotated.current.source_pinset_sha256 == rotated_pins.pinset_sha256
    assert not rotated.is_unconditionally_blocked_current()
    assert len(rotated.history) == 2
    assert len(rotated.blocked_executions) == 1


def test_cli_legacy_terminal_migration_creates_only_the_current_execution(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    args = build_parser().parse_args(
        ["pin", "migrate-execution-v6", "--reason", "release transition", "--confirm"]
    )
    pins = _pins()
    saved: list[object] = []

    monkeypatch.setattr(cli, "_running_as_root", lambda: True)
    monkeypatch.setattr(cli, "_runtime_pin_mutation_lock", lambda **_kwargs: nullcontext())
    monkeypatch.setattr(
        cli,
        "load_runtime_execution_registry",
        lambda: (_ for _ in ()).throw(RuntimeExecutionRegistryError("absent")),
    )
    monkeypatch.setattr(cli, "load_runtime_pin_registry", lambda: pins)
    monkeypatch.setattr(cli, "trusted_manager_source_revision", lambda: _MANAGER_B)
    monkeypatch.setattr(cli, "write_runtime_execution_registry", saved.append)

    assert cli._cmd_pin_migrate_execution(args) == 0
    migrated = saved[0]
    assert migrated.current.manager_source_revision == _MANAGER_B
    assert not migrated.is_unconditionally_blocked_current()
    assert migrated.history == (migrated.current,)
    assert not migrated.blocked_executions


def test_cli_pair_rotation_advances_an_existing_execution_binding(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    args = build_parser().parse_args(
        [
            "pin",
            "rotate-pair",
            "--map-revision",
            "e" * 40,
            "--pinvi-revision",
            _PINVI,
            "--reason",
            "correct pair",
            "--confirm",
        ]
    )
    initial = _pins()
    executions = block_current_execution(
        registry=migrate_execution_registry(
            pins=initial, manager_source_revision=_MANAGER_A, bound_by="tester", reason="migrate"
        ),
        reason="terminal",
    )
    rotated_pins = build_registry(
        release_version=5,
        map_revision="e" * 40,
        pinvi_revision=_PINVI,
        rotated_by="tester",
        reason="correct pair",
    )
    saved: list[object] = []

    monkeypatch.setattr(cli, "_runtime_pin_mutation_lock", lambda **_kwargs: nullcontext())
    monkeypatch.setattr(cli, "load_runtime_execution_registry", lambda: executions)
    monkeypatch.setattr(cli, "trusted_manager_source_revision", lambda: _MANAGER_A)
    monkeypatch.setattr(cli, "rotate_pair_with_execution", lambda **_kwargs: saved.append(_kwargs) or rotated_pins)

    assert cli._cmd_pin_rotate_pair(args) == 0
    assert saved[0]["map_revision"] == "e" * 40
    assert saved[0]["manager_source_revision"] == _MANAGER_A


def test_cli_pending_pair_recovery_never_falls_back_to_legacy_when_v6_is_missing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    args = build_parser().parse_args(
        [
            "pin",
            "rotate-pair",
            "--map-revision",
            "e" * 40,
            "--pinvi-revision",
            _PINVI,
            "--reason",
            "recover partial pair",
            "--confirm",
        ]
    )
    recovered = build_registry(
        release_version=5,
        map_revision="e" * 40,
        pinvi_revision=_PINVI,
        rotated_by="tester",
        reason="recover partial pair",
    )
    called: list[dict[str, object]] = []
    monkeypatch.setattr(cli, "_runtime_pin_mutation_lock", lambda **_kwargs: nullcontext())
    monkeypatch.setattr(cli, "load_pending_runtime_pair_rotation", lambda: object())
    monkeypatch.setattr(
        cli,
        "load_runtime_execution_registry",
        lambda: (_ for _ in ()).throw(AssertionError("must not choose legacy branch")),
    )
    monkeypatch.setattr(cli, "trusted_manager_source_revision", lambda: _MANAGER_A)
    monkeypatch.setattr(
        cli,
        "rotate_pair_with_execution",
        lambda **kwargs: called.append(kwargs) or recovered,
    )

    assert cli._cmd_pin_rotate_pair(args) == 0
    assert called[0]["map_revision"] == "e" * 40


def test_pair_rotation_recovers_partial_v5_v6_write_without_manual_state_edit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """v5가 먼저 기록돼도 intent가 남아 같은 CLI target으로 끝까지 복구한다."""

    from kor_travel_docker_manager.services import runtime_execution_registry as executions_module
    from kor_travel_docker_manager.services import runtime_pin_registry as pins_module

    pin_private = tmp_path / "pins.json"
    pin_public = tmp_path / "public" / "pins.json"
    execution_private = tmp_path / "executions.json"
    execution_public = tmp_path / "public" / "executions.json"
    transaction = tmp_path / "rotation.json"
    monkeypatch.setenv(pins_module.RUNTIME_PINS_FILE_ENV, str(pin_private))
    monkeypatch.setenv(pins_module.RUNTIME_PINS_PUBLIC_FILE_ENV, str(pin_public))
    monkeypatch.setenv(executions_module.RUNTIME_EXECUTIONS_FILE_ENV, str(execution_private))
    monkeypatch.setenv(
        executions_module.RUNTIME_EXECUTIONS_PUBLIC_FILE_ENV, str(execution_public)
    )
    monkeypatch.setenv(pair_rotation.RUNTIME_PAIR_ROTATION_FILE_ENV, str(transaction))

    initial_pins = _pins()
    from kor_travel_docker_manager.services.runtime_pin_registry import write_runtime_pin_registry

    write_runtime_pin_registry(initial_pins, preserve_previous=False)
    initial_executions = migrate_execution_registry(
        pins=initial_pins,
        manager_source_revision=_MANAGER_A,
        bound_by="tester",
        reason="migrate",
    )
    write_runtime_execution_registry(initial_executions)

    original_writer = pair_rotation.write_runtime_execution_registry
    monkeypatch.setattr(
        pair_rotation,
        "write_runtime_execution_registry",
        lambda _registry: (_ for _ in ()).throw(OSError("simulated v6 write failure")),
    )
    with pytest.raises(OSError, match="simulated"):
        rotate_pair_with_execution(
            map_revision="e" * 40,
            pinvi_revision=_PINVI,
            manager_source_revision=_MANAGER_A,
            reason="source correction",
            rotated_by="tester",
            block_previous=True,
        )

    pending = load_pending_runtime_pair_rotation()
    assert pending is not None
    assert pending.pin_registry.map_revision == "e" * 40
    assert load_runtime_execution_registry().current_matches(
        pins=initial_pins, manager_source_revision=_MANAGER_A
    )
    with pytest.raises(RuntimePairRotationError, match="incomplete"):
        require_no_pending_runtime_pair_rotation()

    monkeypatch.setattr(pair_rotation, "write_runtime_execution_registry", original_writer)
    recovered = rotate_pair_with_execution(
        map_revision="e" * 40,
        pinvi_revision=_PINVI,
        manager_source_revision=_MANAGER_A,
        reason="source correction",
        rotated_by="tester",
        block_previous=True,
    )
    assert load_pending_runtime_pair_rotation() is None
    assert load_runtime_execution_registry().current_matches(
        pins=recovered, manager_source_revision=_MANAGER_A
    )
    assert verify_runtime_pin_registry()["published_copy"] == "current"
    assert verify_runtime_execution_registry()["execution_public_copy"] == "current"


def test_pending_pair_rotation_refuses_a_different_target(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    transaction = tmp_path / "rotation.json"
    monkeypatch.setenv(pair_rotation.RUNTIME_PAIR_ROTATION_FILE_ENV, str(transaction))
    pins = _pins()
    executions = migrate_execution_registry(
        pins=pins, manager_source_revision=_MANAGER_A, bound_by="tester", reason="migrate"
    )
    target_pins = build_registry(
        release_version=5,
        map_revision="e" * 40,
        pinvi_revision=_PINVI,
        rotated_by="tester",
        reason="source correction",
    )
    target_executions = rotate_execution_source_binding(
        registry=executions,
        pins=target_pins,
        manager_source_revision=_MANAGER_A,
        bound_by="tester",
        reason="source correction",
    )
    pending = pair_rotation.RuntimePairRotation(
        created_at="2026-08-29T00:00:00Z",
        pin_registry=target_pins,
        execution_registry=target_executions,
    )
    pair_rotation._atomic_write(transaction, pending.to_payload())

    # lock은 실제로 잡힌다 — conftest가 G를 자기 소유 tmp로 옮겨 두었고, 파일이 없으면
    # 첫 획득자가 만든다(ADR-51 C-1 전에는 "lock 파일 없음"이 lock 없이 통과하는 분기였다).
    # durable intent 거부는 그 lock **안에서** 일어난다.
    with pytest.raises(RuntimePairRotationError, match="incomplete"):
        with cli._runtime_pin_mutation_lock():
            pass
    with cli._runtime_pin_mutation_lock(allow_pending_pair_recovery=True):
        pass

    with pytest.raises(RuntimePairRotationError, match="different target"):
        rotate_pair_with_execution(
            map_revision="f" * 40,
            pinvi_revision=_PINVI,
            manager_source_revision=_MANAGER_A,
            reason="wrong",
            rotated_by="tester",
            block_previous=True,
        )


def test_rebind_same_manager_revision_is_an_exact_target_repair() -> None:
    pins = _pins()
    registry = migrate_execution_registry(
        pins=pins, manager_source_revision=_MANAGER_A, bound_by="tester", reason="migrate"
    )
    assert (
        rebind_execution_registry(
            registry=registry,
            pins=pins,
            manager_source_revision=_MANAGER_A,
            bound_by="tester",
            reason="retry",
        )
        == registry
    )


def test_same_target_rebind_recovers_after_the_public_copy_write_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    private = tmp_path / "private.json"
    public = tmp_path / "public.json"
    monkeypatch.setenv("KTDM_RUNTIME_EXECUTIONS_FILE", str(private))
    monkeypatch.setenv("KTDM_RUNTIME_EXECUTIONS_PUBLIC_FILE", str(public))
    initial = migrate_execution_registry(
        pins=_pins(), manager_source_revision=_MANAGER_A, bound_by="tester", reason="migrate"
    )
    write_runtime_execution_registry(initial)
    target = rebind_execution_registry(
        registry=initial,
        pins=_pins(),
        manager_source_revision=_MANAGER_B,
        bound_by="tester",
        reason="release",
    )

    original_write = execution_registry._write

    def fail_public(path: Path, payload: object, *, mode: int) -> None:
        if path == public:
            raise OSError("simulated public copy failure")
        original_write(path, payload, mode=mode)

    monkeypatch.setattr(execution_registry, "_write", fail_public)
    with pytest.raises(OSError, match="simulated public copy failure"):
        write_runtime_execution_registry(target)

    partial = load_runtime_execution_registry()
    assert partial == target
    assert verify_runtime_execution_registry()["execution_public_copy"] != "current"

    monkeypatch.setattr(execution_registry, "_write", original_write)
    repaired = rebind_execution_registry(
        registry=partial,
        pins=_pins(),
        manager_source_revision=_MANAGER_B,
        bound_by="tester",
        reason="retry",
    )
    assert repaired == target
    write_runtime_execution_registry(repaired)
    assert verify_runtime_execution_registry()["execution_public_copy"] == "current"


def _as_root_owned(install: Path) -> Path:
    """설치 root 자신의 소유자만 root로 보이게 한다 — tmp_path는 root가 소유하지 않는다.

    `stat()`(symlink를 따라간다)만 바꾸고 파일 읽기의 `lstat()`은 그대로 둔다.
    """

    class _RootOwned(type(install)):  # type: ignore[misc,valid-type]
        def stat(self, *, follow_symlinks: bool = True) -> os.stat_result:
            real = super().stat(follow_symlinks=follow_symlinks)
            if str(self) != str(install):
                return real
            fields = list(real)[:10]
            fields[4] = 0
            return os.stat_result(fields)

    return _RootOwned(install)


def _release_with_revision(tmp_path: Path, revision: str) -> tuple[Path, Path]:
    release = tmp_path / "ktdm-release-a"
    release.mkdir()
    release.chmod(0o755)
    revision_file = release / ".ktdm-source-revision"
    revision_file.write_text(revision + "\n", encoding="utf-8")
    revision_file.chmod(0o644)
    install = tmp_path / "install"
    install.symlink_to(release.name)
    return install, revision_file


def test_trusted_manager_revision_reads_one_record_through_the_release_symlink(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """설치 root는 현재 release를 가리키는 symlink이고 revision 파일 하나가 정본이다(ADR-51 D).

    옛 installer가 남긴 release manifest가 다른 커밋을 가리켜도 판정에 쓰지 않는다.
    tmp_path는 root 소유가 아니므로 root 소유 기대값만 현재 사용자로 바꿔 읽는다.
    """

    install, revision_file = _release_with_revision(tmp_path, _MANAGER_A)
    (revision_file.parent / ".ktdm-release-manifest.json").write_text(
        '{"manager_source_revision":"' + _MANAGER_B + '"}', encoding="utf-8"
    )
    real_read = execution_registry._read_trusted_text

    def read_as_current_user(path: Path, *, expected_uid: int, expected_mode: int = 0o644) -> str:
        assert expected_uid == 0
        return real_read(path, expected_uid=os.getuid(), expected_mode=expected_mode)

    monkeypatch.setattr(execution_registry, "_read_trusted_text", read_as_current_user)

    assert trusted_manager_source_revision(install_root=_as_root_owned(install)) == _MANAGER_A

    revision_file.write_text("not-a-revision\n", encoding="utf-8")
    with pytest.raises(RuntimeExecutionRegistryError, match="40-hex revision"):
        trusted_manager_source_revision(install_root=_as_root_owned(install))


def test_trusted_manager_revision_requires_a_root_locked_root_and_record(
    tmp_path: Path,
) -> None:
    install, revision_file = _release_with_revision(tmp_path, _MANAGER_A)

    # 설치 root(가 가리키는 release)가 root 소유가 아니다.
    with pytest.raises(RuntimeExecutionRegistryError, match="install root is unsafe"):
        trusted_manager_source_revision(install_root=install)

    # root 소유여도 group 쓰기가 열린 release는 거부한다.
    revision_file.parent.chmod(0o775)
    with pytest.raises(RuntimeExecutionRegistryError, match="install root is unsafe"):
        trusted_manager_source_revision(install_root=_as_root_owned(install))

    # 디렉터리가 맞아도 revision 파일이 root 소유가 아니면 거부한다.
    revision_file.parent.chmod(0o755)
    with pytest.raises(RuntimeExecutionRegistryError, match="provenance file is unsafe"):
        trusted_manager_source_revision(install_root=_as_root_owned(install))


def test_cli_exposes_generic_execution_migration_and_rebind_commands() -> None:
    parser = build_parser()
    migrated = parser.parse_args(
        ["pin", "migrate-execution-v6", "--reason", "migration", "--confirm"]
    )
    rebound = parser.parse_args(
        [
            "pin",
            "rebind-execution",
            "--expected-manager-revision",
            _MANAGER_B,
            "--reason",
            "implementation fix",
            "--confirm",
        ]
    )
    shown = parser.parse_args(["pin", "show-execution", "--json"])
    blocked = parser.parse_args(
        ["pin", "block-execution", "--reason", "safe receipt unavailable", "--confirm"]
    )

    scoped = parser.parse_args(
        [
            "pin",
            "block-execution",
            "--reason",
            "infra phase failed",
            "--phase",
            "map_health_transport_failed",
            "--confirm",
        ]
    )

    assert migrated.pin_action == "migrate-execution-v6"
    assert rebound.expected_manager_revision == _MANAGER_B
    assert shown.pin_action == "show-execution"
    assert blocked.pin_action == "block-execution"
    # --phase 생략 = 무조건 차단(default None), 지정 = scoped 기록(I-1).
    assert blocked.phase is None
    assert scoped.phase == "map_health_transport_failed"


def test_launcher_fallback_block_execution_allows_only_the_inherited_terminal_lock(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    args = build_parser().parse_args(
        ["pin", "block-execution", "--reason", "safe receipt unavailable", "--confirm"]
    )
    registry = migrate_execution_registry(
        pins=_pins(), manager_source_revision=_MANAGER_A, bound_by="tester", reason="migrate"
    )
    seen: dict[str, object] = {}

    def lock(*, allow_inherited_terminal_block: bool = False):
        seen["allow"] = allow_inherited_terminal_block
        return nullcontext()

    monkeypatch.setattr(cli, "_running_as_root", lambda: True)
    monkeypatch.setattr(cli, "_runtime_pin_mutation_lock", lock)
    monkeypatch.setattr(cli, "load_runtime_pin_registry", _pins)
    monkeypatch.setattr(cli, "load_runtime_execution_registry", lambda: registry)
    monkeypatch.setattr(cli, "trusted_manager_source_revision", lambda: _MANAGER_A)
    def observed_block(**kwargs: object):
        seen["phase"] = kwargs.get("phase")
        return block_current_execution(
            registry=registry, reason="safe receipt unavailable"
        )

    monkeypatch.setattr(cli, "block_current_execution", observed_block)
    monkeypatch.setattr(cli, "write_runtime_execution_registry", lambda _registry: None)

    assert cli._cmd_pin_block_execution(args) == 0
    assert seen["allow"] is True
    # --phase 없는 launcher fallback은 무조건 차단으로 남는다.
    assert seen["phase"] is None


# -- phase-scoped 차단 (근본원인 감사 I-1) ----------------------------------


def _registry_with_current():
    return migrate_execution_registry(
        pins=_pins(),
        manager_source_revision="a" * 40,
        bound_by="test",
        reason="bind",
    )


def test_scoped_block_records_history_without_burning_the_execution() -> None:
    """인프라 phase 기록은 남되 execution은 살아 있어야 한다."""
    registry = _registry_with_current()
    updated = block_current_execution(
        registry=registry, reason="infra", phase="runtime_setup"
    )

    assert len(updated.blocked_executions) == 1
    assert updated.blocked_executions[0].phase == "runtime_setup"
    assert not updated.is_unconditionally_blocked_current()
    assert updated.has_block_for_current(phase="runtime_setup")
    assert not updated.has_block_for_current(phase="map_runtime")


def test_scoped_block_deduplicates_same_identity_and_phase() -> None:
    """같은 (identity, phase) 재실패가 원장을 무한히 불리지 않는다."""
    registry = _registry_with_current()
    once = block_current_execution(registry=registry, reason="x", phase="runtime_setup")
    twice = block_current_execution(registry=once, reason="y", phase="runtime_setup")

    assert len(twice.blocked_executions) == 1
    # 다른 phase는 별개 기록이다.
    third = block_current_execution(registry=twice, reason="z", phase="map_runtime")
    assert len(third.blocked_executions) == 2


def test_unconditional_block_still_terminates_the_execution() -> None:
    """phase=None(acceptance 본문 실패)은 종전과 동일하게 무조건 소각이다."""
    registry = _registry_with_current()
    updated = block_current_execution(registry=registry, reason="body", phase=None)

    assert updated.is_unconditionally_blocked_current()
    assert updated.has_block_for_current()
    # 무조건 차단 뒤에는 어떤 기록도 더해지지 않는다(종전 단락 유지).
    again = block_current_execution(registry=updated, reason="more", phase="runtime_setup")
    assert len(again.blocked_executions) == len(updated.blocked_executions)
