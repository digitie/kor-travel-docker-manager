"""scripts/seed-admin-password.py. 가짜 ssh와 docker, 가짜 값으로 처음부터 끝까지 돌린다."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import runpy
import subprocess
import sys
from pathlib import Path

import pytest

from kor_travel_docker_manager.services import registry
from kor_travel_docker_manager.services import ui_password_rotation as rotation
from kor_travel_docker_manager.services import ui_password_store as store

_SCRIPT = Path(__file__).resolve().parents[2] / "scripts/seed-admin-password.py"
_PASSWORD = "fake-'pass$word\" 1!"
_STORED = "pbkdf2_sha256$600000$" + "s" * 22 + "$" + "h" * 43


def _verify(password: str, value: str) -> bool:
    _, rounds, salt, digest = value.split("$")
    raw = base64.urlsafe_b64decode(salt + "=" * (-len(salt) % 4))
    made = hashlib.pbkdf2_hmac("sha256", password.encode(), raw, int(rounds))
    return base64.urlsafe_b64encode(made).rstrip(b"=").decode() == digest


class _Bed:
    def __init__(self, root: Path) -> None:
        self.root, self.env_file = root, root / "forest.env"
        self.calls = root / "calls"
        self.binaries = root / "bin"
        self.binaries.mkdir()
        self._tool("ssh", 'printf "%s\\n" "$@" >>"$BED/calls"; shift 2; exec bash -c "$1"\n')
        self._tool("docker", 'printf "%s\\n" "$@" >>"$BED/calls"\ncase "$1" in container) cat "$BED/inspect" ;; '
                             'exec) cat "$BED/stored" ;; esac\n')

    def _tool(self, name: str, body: str) -> None:
        path = self.binaries / name
        path.write_text("#!/usr/bin/env bash\n" + body, encoding="utf-8")
        path.chmod(0o755)

    def transport(self, *env: str, stored: str | None = None) -> None:
        (self.root / "inspect").write_text(json.dumps([{"Config": {"Env": list(env)}}]), encoding="utf-8")
        if stored is not None:
            (self.root / "stored").write_text(stored, encoding="utf-8")

    def forest(self, text: str, mode: int = 0o600) -> None:
        self.env_file.write_text(text, encoding="utf-8")
        self.env_file.chmod(mode)

    def run(self) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(_SCRIPT), "transport@from", "forest@to", "--env-file", str(self.env_file)], capture_output=True, text=True, check=False,
            env={**os.environ, "BED": str(self.root), "PATH": f"{self.binaries}:{os.environ['PATH']}"})

    def value(self) -> str:
        [line] = [line for line in self.env_file.read_text(encoding="utf-8").splitlines() if "FOREST_UI_PASSWORD=" in line]
        return line.removeprefix("FOREST_UI_PASSWORD='").removesuffix("'")


@pytest.fixture
def bed(tmp_path: Path) -> _Bed:
    return _Bed(tmp_path)


@pytest.mark.parametrize("before", ["A=1\nFOREST_UI_PASSWORD=\nB=2\n", "A=1\nB=2", "A=1\nFOREST_UI_PASSWORD=''\nB=2\n"])
def test_the_plaintext_becomes_a_hash_and_shows_up_nowhere_else(bed: _Bed, before: str) -> None:
    bed.transport(f"TRANSPORT_UI_PASSWORD={_PASSWORD}", "TRANSPORT_UI_PASSWORD_DB")
    bed.forest(before)
    done = bed.run()
    assert done.returncode == 0, done.stderr
    assert _verify(_PASSWORD, bed.value())
    text = bed.env_file.read_text(encoding="utf-8")
    assert {"A=1", "B=2"} < set(text.splitlines()) and len(text.splitlines()) == 3
    assert bed.env_file.stat().st_mode & 0o777 == 0o600
    # 화면, 원격 명령의 인자, 남은 파일 어디에도 없다.
    seen = done.stdout + done.stderr + bed.calls.read_text(encoding="utf-8")
    assert _PASSWORD not in seen and bed.value() not in seen
    assert not list(bed.root.glob("*.tmp"))


@pytest.mark.parametrize(("env", "stored"), [
    ([f"TRANSPORT_UI_PASSWORD={_STORED}"], None),
    ([f"TRANSPORT_UI_PASSWORD={_STORED}", "TRANSPORT_UI_PASSWORD_DB=/x"], ""),  # 켰지만 아직 안 바꿈
    (["TRANSPORT_UI_PASSWORD=pbkdf2_sha256$1$old$old", "TRANSPORT_UI_PASSWORD_DB=/x"], _STORED),  # 화면에서 바꿈
])
def test_an_existing_hash_of_the_current_password_is_used_as_is(bed: _Bed, env: list[str], stored: str | None) -> None:
    bed.transport(*env, stored=stored)
    bed.forest("FOREST_UI_PASSWORD=\n")
    assert bed.run().returncode == 0
    assert bed.value() == _STORED


@pytest.mark.parametrize(("text", "mode", "reason"), [
    ("FOREST_UI_PASSWORD='already'\n", 0o600, "이미 있다"),
    ("export FOREST_UI_PASSWORD=already\n", 0o600, "이미 있다"),
    ("FOREST_UI_PASSWORD=\nFOREST_UI_PASSWORD=\n", 0o600, "두 번"),
    ("FOREST_UI_PASSWORD=\n", 0o640, "600"),
])
def test_it_stops_without_touching_the_file(bed: _Bed, text: str, mode: int, reason: str) -> None:
    bed.transport(f"TRANSPORT_UI_PASSWORD={_PASSWORD}")
    bed.forest(text, mode)
    done = bed.run()
    assert done.returncode == 1 and reason in done.stderr
    assert bed.env_file.read_text(encoding="utf-8") == text
    assert "already" not in done.stderr


@pytest.mark.parametrize("env", [
    ["TRANSPORT_UI_PASSWORD=pbkdf2_sha256$600000$short$short"],
    ["TRANSPORT_UI_PASSWORD=" + _STORED.replace("$", "$$")],
])
def test_a_broken_hash_is_not_hashed_again(bed: _Bed, env: list[str]) -> None:
    bed.transport(*env)
    bed.forest("FOREST_UI_PASSWORD=\n")
    done = bed.run()
    assert done.returncode == 1 and "해시 형식" in done.stderr and env[0].partition("=")[2] not in done.stderr
    assert bed.env_file.read_text(encoding="utf-8") == "FOREST_UI_PASSWORD=\n"


def test_a_leftover_temporary_file_is_named(bed: _Bed) -> None:
    bed.transport(f"TRANSPORT_UI_PASSWORD={_PASSWORD}")
    bed.forest("FOREST_UI_PASSWORD=\n")
    Path(f"{bed.env_file}.ui-password.tmp").touch()
    assert "ui-password.tmp가 남아 있다" in bed.run().stderr


def test_the_app_table_matches_the_manager(monkeypatch: pytest.MonkeyPatch) -> None:
    module = runpy.run_path(str(_SCRIPT))
    config = registry.with_registrations(registry.load_targets_config(), "forest")
    assert module["SOURCES"] == {
        app.app: (rotation.container_name(app, config), app.store_env, app.user_env, app.login_envs) for app in rotation.APPS}
    for name, (path, key) in module["TARGETS"].items():
        app = rotation.BY_APP[name]
        monkeypatch.setenv("KTDM_HOST", next(iter(registry.target_hosts(app.target, config))))
        assert (path, key) == (str(store._deployment(app, config)[0]), app.hash_key)


def test_a_failed_read_leaves_the_file_alone(bed: _Bed) -> None:
    bed.transport("OTHER=1")
    bed.forest("FOREST_UI_PASSWORD=\n")
    done = bed.run()
    assert done.returncode == 1 and "받지 못했다" in done.stderr
    assert bed.env_file.read_text(encoding="utf-8") == "FOREST_UI_PASSWORD=\n"


def test_a_missing_env_file_is_not_created(bed: _Bed) -> None:
    bed.transport(f"TRANSPORT_UI_PASSWORD={_PASSWORD}")
    assert "가 없다" in bed.run().stderr
    assert not bed.env_file.exists()
