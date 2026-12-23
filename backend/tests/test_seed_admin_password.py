"""scripts/seed-admin-password.py. 가짜 ssh와 docker, 가짜 값으로 처음부터 끝까지 돌린다."""

from __future__ import annotations

import base64
import fcntl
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
from kor_travel_docker_manager.services.trusted_install import GLOBAL_MUTATION_LOCK_PATH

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
                             'exec) cat "$BED/stored" ;; volume) [ "$2" = ls ] && cat "$BED/volumes" 2>/dev/null; '
                             '[ "$2" = ls ] || echo "$BED/volume" ;; esac\n')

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
    Path(f"{bed.env_file}.ui-password.tmp").touch()  # Manager 명령의 것은 건드리지도, 이것에 막히지도 않는다
    Path(f"{bed.env_file}.ui-password-seed.tmp").touch()
    assert "ui-password-seed.tmp가 남아 있다" in bed.run().stderr
    assert Path(f"{bed.env_file}.ui-password.tmp").exists()


def test_the_app_table_matches_the_manager(monkeypatch: pytest.MonkeyPatch) -> None:
    module = runpy.run_path(str(_SCRIPT))
    config = registry.load_targets_config()
    assert module["SOURCES"] == {
        app.app: (rotation.container_name(app, config), app.store_env, app.user_env, app.login_envs) for app in rotation.APPS}
    for name, (path, key) in module["TARGETS"].items():
        app = rotation.BY_APP[name]
        monkeypatch.setenv("KTDM_HOST", next(iter(registry.target_hosts(app.target, config))))
        deployed = str(store._deployment(app, config)[0])
        assert key == app.hash_key and path == ("/opt/kor-travel-docker-manager/.env" if app.group is None else deployed)
    for name, (user, volume, inside) in module["LOCAL"].items():
        app = rotation.BY_APP[name]
        assert (user, volume) == (app.user_env, f"{store._deployment(app, config)[1]}_{app.volume_suffix}")
        assert f"{app.root}/{inside}" == app.store


# ── 서버 안에서 PinVi로 ───────────────────────────────────────────────────────

_MAP = [f"KOR_TRAVEL_MAP_UI_ADMIN_PASSWORD_HASH={_STORED}", "KOR_TRAVEL_MAP_UI_ADMIN_USERNAME=owner"]
_VOLUME = "kor-travel-docker-manager_kor-travel-pinvi-ui-auth"


def _here(bed: _Bed, *argv: str) -> subprocess.CompletedProcess[str]:
    # 진짜 잠금은 root만 연다. 경로만 바꾼 사본을 돌린다.
    text, script = _SCRIPT.read_text(encoding="utf-8"), bed.root / "seed.py"
    assert text.count(f'"{GLOBAL_MUTATION_LOCK_PATH}"') == 1
    script.write_text(text.replace(str(GLOBAL_MUTATION_LOCK_PATH), str(bed.root / "lock/global.lock")), encoding="utf-8")
    return subprocess.run([sys.executable, str(script), *(argv or ("map", "pinvi")), "--env-file", str(bed.env_file)],
                          capture_output=True, text=True, check=False,
                          env={**os.environ, "BED": str(bed.root), "PATH": f"{bed.binaries}:{os.environ['PATH']}"})


@pytest.mark.parametrize(("env", "stored"), [
    (_MAP, None),
    ([*_MAP, "KOR_TRAVEL_MAP_UI_PASSWORD_DB=/x"], ""),  # 켰지만 아직 안 바꿈
    (["KOR_TRAVEL_MAP_UI_ADMIN_PASSWORD_HASH=pbkdf2_sha256$1$old$old", _MAP[1], "KOR_TRAVEL_MAP_UI_PASSWORD_DB=/x"], _STORED),
])
@pytest.mark.parametrize("before", ["A=1\n", "A=1\nPINVI_ADMIN_UI_USERNAME=owner\nPINVI_ADMIN_UI_PASSWORD_HASH=\n"])
def test_pinvi_gets_the_hash_and_the_username_inside_the_server(bed: _Bed, env: list[str], stored: str | None, before: str) -> None:
    bed.transport(*env, stored=stored)
    bed.forest(before)
    (bed.root / "volumes").write_text(f"other\n{_VOLUME}\n", encoding="utf-8")  # compose가 만든 빈 볼륨
    done = _here(bed)
    assert done.returncode == 0, done.stderr
    lines = bed.env_file.read_text(encoding="utf-8").splitlines()
    assert sorted(lines) == ["A=1", f"PINVI_ADMIN_UI_PASSWORD_HASH='{_STORED}'", "PINVI_ADMIN_UI_USERNAME='owner'"]
    calls = bed.calls.read_text(encoding="utf-8")
    assert _STORED not in done.stdout + done.stderr + calls and "-T" not in calls.splitlines()  # ssh를 부르지 않는다
    # 다시 돌리면 그대로 둔다.
    again = _here(bed)
    assert again.returncode == 1 and "이미 있다" in again.stderr
    assert bed.env_file.read_text(encoding="utf-8").splitlines() == lines


@pytest.mark.parametrize(("env", "before", "store_file", "reason"), [
    (["KOR_TRAVEL_MAP_UI_ADMIN_PASSWORD_HASH=plain-secret"], "", False, "해시가 아니다"),
    (["KOR_TRAVEL_MAP_UI_ADMIN_PASSWORD_HASH=pbkdf2_sha256$600000$x$y"], "", False, "해시 형식"),
    ([_MAP[0], "KOR_TRAVEL_MAP_UI_ADMIN_USERNAME=o'wner"], "", False, "아이디"),
    (_MAP, "PINVI_ADMIN_UI_USERNAME=someone\n", False, "PINVI_ADMIN_UI_USERNAME가 이미 있다"),
    (_MAP, "", True, "관리자 계정이 이미 있다"),
])
def test_pinvi_stays_untouched_when_anything_is_off(bed: _Bed, env: list[str], before: str, store_file: bool, reason: str) -> None:
    bed.transport(*env)
    bed.forest(before)
    if store_file:
        (bed.root / "volumes").write_text(f"{_VOLUME}\n", encoding="utf-8")
        (bed.root / "volume/auth").mkdir(parents=True)
        (bed.root / "volume/auth/password.sqlite").touch()
    done = _here(bed)
    assert done.returncode == 1 and reason in done.stderr and "plain-secret" not in done.stderr
    assert bed.env_file.read_text(encoding="utf-8") == before


def test_a_running_deploy_keeps_the_env_file_untouched(bed: _Bed) -> None:
    bed.transport(*_MAP)
    bed.forest("")
    lock = bed.root / "lock/global.lock"
    lock.parent.mkdir()
    with lock.open("w") as held:
        fcntl.flock(held, fcntl.LOCK_EX)
        done = _here(bed)
        assert done.returncode == 1 and "다른 배포" in done.stderr and bed.env_file.read_text(encoding="utf-8") == ""
    assert _here(bed).returncode == 0


def test_pinvi_is_never_seeded_over_ssh(bed: _Bed) -> None:
    bed.forest("")
    for argv in (("map@a", "pinvi@b"), ("map", "pinvi@b")):
        assert _here(bed, *argv).returncode == 2
    assert not bed.calls.exists()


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
