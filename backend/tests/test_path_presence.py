"""상위 폴더에 들어갈 권한이 없는 파일을 "없음"으로 보고 지나가지 않는지 본다.

Python 3.14의 `Path.exists()`·`is_file()`·`is_dir()`은 이때 PermissionError 대신 False를 돌려준다.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace

import pytest

from kor_travel_docker_manager import cli
from kor_travel_docker_manager.services import (
    backup_engine,
    compose_service,
    offbox_backup_sync,
    registry,
    runtime_pair_rotation,
    standalone_backup,
)
from kor_travel_docker_manager.services.errors import ComposeCandidateContractError
from kor_travel_docker_manager.services.path_presence import (
    path_exists,
    path_is_file,
    path_may_exist,
)

pytestmark = pytest.mark.skipif(
    not hasattr(os, "geteuid") or os.geteuid() == 0, reason="root는 권한이 없는 폴더도 읽는다"
)


@pytest.fixture
def locked(tmp_path: Path) -> Iterator[Path]:
    """`present` 파일과 `geo` 폴더가 들어 있지만 들어갈 수 없는 폴더."""
    directory = tmp_path / "locked"
    (directory / "geo").mkdir(parents=True)
    (directory / "present").write_text("{}", encoding="utf-8")
    directory.chmod(0)
    try:
        yield directory
    finally:
        directory.chmod(0o700)


def test_unverifiable_is_not_reported_as_missing(locked: Path) -> None:
    for check in (path_exists, path_is_file):
        with pytest.raises(PermissionError):
            check(locked / "present")
    assert path_may_exist(locked / "present")


def test_missing_and_present_paths(tmp_path: Path) -> None:
    file = tmp_path / "file"
    file.write_text("x", encoding="utf-8")
    dangling = tmp_path / "dangling"
    dangling.symlink_to(tmp_path / "gone")
    assert path_exists(file) and path_is_file(file) and path_may_exist(file)
    assert path_exists(tmp_path) and not path_is_file(tmp_path)
    for missing in (tmp_path / "gone", tmp_path / "gone/child", file / "child"):
        assert not path_exists(missing) and not path_is_file(missing) and not path_may_exist(missing)
    assert not path_exists(dangling) and path_exists(dangling, follow_symlinks=False)
    assert path_may_exist(dangling)


def test_unreadable_pending_rotation_is_not_treated_as_none(
    locked: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    env = runtime_pair_rotation.RUNTIME_PAIR_ROTATION_FILE_ENV
    monkeypatch.setenv(env, str(locked / "present"))
    with pytest.raises(runtime_pair_rotation.RuntimePairRotationError, match="cannot be read"):
        runtime_pair_rotation.require_no_pending_runtime_pair_rotation()
    dangling = tmp_path / "dangling"
    dangling.symlink_to(tmp_path / "gone")
    monkeypatch.setenv(env, str(dangling))
    with pytest.raises(runtime_pair_rotation.RuntimePairRotationError, match="unsafe"):
        runtime_pair_rotation.require_no_pending_runtime_pair_rotation()
    monkeypatch.setenv(env, str(tmp_path / "gone"))
    runtime_pair_rotation.require_no_pending_runtime_pair_rotation()


@pytest.mark.parametrize("root", ["geo", "."], ids=["parent-locked", "itself-locked"])
def test_unreadable_backup_directory_is_not_an_empty_list(
    locked: Path, root: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    directory = locked / root
    monkeypatch.setattr(standalone_backup, "require_local_backup_role", lambda _role: None)
    for call in (
        lambda: standalone_backup.list_standalone_backups("geo", backup_root=directory),
        lambda: standalone_backup.list_standalone_backups_for_display("geo", backup_root=directory),
        lambda: standalone_backup.gc_standalone_backups("geo", keep=1, backup_root=directory),
    ):
        with pytest.raises(standalone_backup.StandaloneBackupError, match="unreadable"):
            call()
    monkeypatch.setattr(backup_engine, "backup_root_for_role", lambda _role: directory)
    monkeypatch.setattr(backup_engine, "list_engine_backups", lambda _role: [])
    with pytest.raises(backup_engine.BackupEngineError, match="unreadable"):
        backup_engine.legacy_candidates("geo")


def test_unreadable_engine_backup_root_is_an_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """들어갈 수 있는 root의 역할 폴더를 못 읽는 경우. 이유는 원래 오류 이름을 보인다."""
    root = tmp_path / "engine"
    (root / "geo").mkdir(parents=True)
    (root / "geo").chmod(0)
    monkeypatch.setattr(backup_engine, "engine_root", lambda: root)
    try:
        with pytest.raises(backup_engine.BackupEngineError) as caught:
            backup_engine.list_engine_backups("geo")
    finally:
        (root / "geo").chmod(0o700)
    assert (caught.value.code, caught.value.message) == ("BACKUP_ROOT_UNREADABLE", "geo: PermissionError")


@pytest.mark.xfail(
    strict=True,
    raises=pytest.fail.Exception,  # 오류가 나지 않는 경우만 예상한 실패다.
    reason="Common 사본의 list_backups가 3.14에서 빈 목록을 준다. Common Python 1.11.0 사본을 받으면 이 표시를 지운다.",
)
def test_unverifiable_engine_backup_root_is_an_error(
    locked: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """engine root에 들어갈 수 없으면 "백업 없음"이 아니라 오류여야 한다."""
    monkeypatch.setattr(backup_engine, "engine_root", lambda: locked)
    with pytest.raises(backup_engine.BackupEngineError) as caught:
        backup_engine.list_engine_backups("geo")
    assert caught.value.code == "BACKUP_ROOT_UNREADABLE"


def test_unverifiable_compose_override_stops_the_mutation(locked: Path, tmp_path: Path) -> None:
    compose = tmp_path / "docker-compose.yml"
    compose.write_text("services: {}\n", encoding="utf-8")
    snapshot = SimpleNamespace(compose_path=str(compose), override_path=str(locked / "present"))
    with pytest.raises(ComposeCandidateContractError, match="cannot be revalidated"):
        compose_service.ComposeService._revalidate_mutation_single_file_boundary(
            None, compose.read_bytes(), environment_snapshot=snapshot,  # type: ignore[arg-type]
            environment_override=None, external_input_snapshot=None,
        )


def test_unverifiable_execution_registry_is_not_a_legacy_host(
    locked: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail() -> None:
        raise registry.DeploymentContractError("cannot read")

    monkeypatch.setattr(cli, "load_runtime_execution_registry", fail)
    monkeypatch.setattr(cli, "runtime_execution_registry_path", lambda: locked / "present")
    with pytest.raises(registry.DeploymentContractError, match="cannot read"):
        cli._uses_execution_registry()
    monkeypatch.setattr(cli, "runtime_execution_registry_path", lambda: locked.parent / "gone")
    assert cli._uses_execution_registry() is False


def test_unverifiable_password_backups_are_reported_not_skipped(
    locked: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(offbox_backup_sync.OFFBOX_HOST_ENV, "backup-vault.internal")
    monkeypatch.setenv(offbox_backup_sync.OFFBOX_USER_ENV, "backup")
    monkeypatch.setenv(offbox_backup_sync.OFFBOX_REMOTE_ROOT_ENV, "/srv/backups")
    monkeypatch.setattr(offbox_backup_sync, "ui_password_backup_root", lambda: locked / "geo")
    monkeypatch.setenv("KTDM_BACKUP_ROOT", str(tmp_path))
    outcome = offbox_backup_sync.sync_backups_offbox(roles=(), include_pin_registry=False)
    assert [(t.label, t.verified) for t in outcome.targets] == [("ui_password", False)]
    assert outcome.all_verified is False


def test_unverifiable_root_env_is_reported_on_an_operating_host(
    locked: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("KOR_TRAVEL_DOCKER_MANAGER_ENV_FILE", str(locked / "present"))
    with pytest.raises(registry.RootEnvUnreadableError, match="unreadable by this user"):
        registry._root_env_file_value("KTDM_HOST", root=locked, trusted=False, operating=True)
    monkeypatch.setenv("KOR_TRAVEL_DOCKER_MANAGER_ENV_FILE", str(locked.parent / "gone"))
    assert registry._root_env_file_value("KTDM_HOST", root=locked, trusted=False, operating=True) == ""
