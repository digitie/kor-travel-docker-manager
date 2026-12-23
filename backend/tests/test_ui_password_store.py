"""비밀번호 저장소의 준비·켜기·관문·백업(docs/ui-password.md). docker는 가짜로 두고 실물은 문서의 리허설이 본다."""

from __future__ import annotations

import base64
import hashlib
import io
import json
import os
import subprocess
from collections.abc import Sequence
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from kor_travel_docker_manager import cli, service_release_cli
from kor_travel_docker_manager.services import (
    h1_preflight,
    registry,
    service_release_compose,
)
from kor_travel_docker_manager.services import ui_password_rotation as rotation
from kor_travel_docker_manager.services import ui_password_store as store
from kor_travel_docker_manager.services.compose_service import get_env_path
from kor_travel_docker_manager.services.service_release import ServiceReleaseError

pytestmark = pytest.mark.skipif(not hasattr(os, "geteuid"), reason="POSIX 소유권과 권한을 쓴다")

_WEATHER = rotation.BY_APP["weather"]
_VOLUME = "kor-travel-odroid_kor-travel-weather-ui-auth"
_HASH = "pbkdf2_sha256$600000$" + "S" * 22 + "$" + "D" * 43
_PASSWORD = "현재 비밀번호 $1'"
_NEW_PASSWORD = "새로 정한 비밀번호 $2'"


class _Daemon:
    """볼륨 하나와 저장소 상태를 가진 가짜 daemon."""

    def __init__(self, *, volume: bool = True, state: dict[str, Any] | None = None, live: dict[str, str] | None = None,
                 names: str = "") -> None:
        self.volume, self.state, self.live, self.names = volume, state, live, names
        #: 백업 내용 → 그 파일을 검사한 결과. 볼륨에 쓰면 그대로 저장소의 상태가 된다.
        self.files: dict[bytes, dict[str, Any]] = {b"sqlite": {"version": 3}, b"fresh": {"version": 0}, b"edited": {"version": 7}}
        self.written: list[bytes] = []
        #: 비밀번호 변경 기능이 없는 이미지.
        self.old: set[str] = set()
        self.interrupt = self.partial = False
        #: 깨진 저장소의 사본 이름. None을 넣으면 사본을 남기지 못한다.
        self.kept: list[str] | None = []
        self.calls: list[list[str]] = []
        self.inputs: list[bytes] = []

    def __call__(self, argv: Sequence[str], *, env: Any = None, input: bytes | None = None) -> Any:
        self.calls.append(list(argv))
        if input is not None:
            self.inputs.append(input)
        code, out = 0, b""
        words = list(argv)[1:]
        writable = any(word.startswith("type=volume") and not word.endswith(",readonly") for word in words)
        if words[:2] == ["volume", "inspect"]:
            code = 0 if self.volume else 1
        elif words[:2] == ["volume", "create"]:
            self.volume = True
        elif words[:2] == ["container", "inspect"]:
            code = 0 if self.live is not None else 1
            out = json.dumps([{"Image": "sha256:live", "Config": {
                "Env": [f"{key}={value}" for key, value in (self.live or {}).items()]}}]).encode()
        elif words[:2] == ["container", "ls"]:
            out = self.names.encode() if "{{.Names}}" in words else b"sha256:live\n"
        elif input is not None and writable:
            self.written.append(input)
            self.state = self.files.get(input, {"error": "unreadable"})
        elif words[:2] == ["image", "inspect"]:
            out = words[-1].encode()
        elif any("existsSync(process.argv[1])?0:3" in word for word in words):
            code = 3 if any(image in words for image in self.old) else 0
        elif store._KEEP in words:
            assert writable and self.written == [] or self.kept, "덮은 뒤에 사본을 남겼다"
            code = 1 if self.kept is None else 0
            if self.kept is not None:
                self.kept.append(words[-1])
        elif store._EDIT in words:
            asked = json.loads(input or b"{}")
            data = base64.b64decode(asked["data"]) if asked["data"] else b"edited"
            state = {"version": 0} if asked["data"] else self.state or {"error": "missing"}
            out = json.dumps(state if "error" in state else {
                "others": 0, "ended": True, "data": base64.b64encode(data).decode()}).encode()
        elif getattr(store, "_CHECK_CANDIDATE", None) in words:
            out = json.dumps(self.files.get(input or b"", {"error": "unreadable"})).encode()
        elif store._CHECK in words:
            out = json.dumps(self.state or {"error": "missing"}).encode()
        elif store._INITIALIZE in words:
            # 볼륨에 바로 만들다 끊기면 빈 파일이 남는다.
            code, self.partial = (137, writable) if self.interrupt else (0, self.partial)
            out = base64.b64encode(b"fresh")
            if writable and not self.interrupt:
                self.state = {"version": 0}
        elif any("process.exit(4)" in word for word in words):
            code = 4 if self.partial and "1" in words[words.index("1000:1000"):] else 0
        elif store._BACKUP in words:
            out = json.dumps({"version": 3, "data": base64.b64encode(b"sqlite").decode()}).encode()
        elif any("getuid()+" in word for word in words):
            out = b"1000:1000\n"
        return subprocess.CompletedProcess(argv, code, out, b"")

    def ran(self, script: str) -> bool:
        return any(script in call for call in self.calls)


@pytest.fixture(autouse=True)
def _records(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    monkeypatch.setattr(rotation, "RECORD_ROOT", tmp_path / "records")
    monkeypatch.setattr(store.os, "geteuid", lambda: 0)
    monkeypatch.setattr(service_release_cli, "assert_recreatable", lambda *args, **kwargs: None, raising=False)
    return tmp_path / "records"


def _record(records: Path, app: str = "weather", volume: str = _VOLUME) -> None:
    records.mkdir(exist_ok=True)
    (records / f"{app}.json").write_text(json.dumps({"app": app, "volume": volume, "image": "sha256:old"}), encoding="utf-8")


def _document(env: dict[str, str | None] | None = None, *, volumes: bool = True, app: rotation.RotationApp = _WEATHER,
              volume: str = _VOLUME) -> dict[str, Any]:
    environment = {app.store_env: app.store, app.login_envs[0]: _HASH.replace("$", "$$"), **(env or {})}
    service: dict[str, Any] = {"image": "sha256:new", "environment": environment}
    if volumes:
        service["volumes"] = [{"type": "volume", "source": app.volume_suffix, "target": app.root, "volume": {"nocopy": True}}]
    return {"services": {app.service: service}, "volumes": {app.volume_suffix: {"name": volume}}}


def _gate(document: dict[str, Any], daemon: _Daemon) -> list[str]:
    return store.problems(document, list(document["services"]), docker=store.Docker(runner=daemon))


def test_an_app_that_was_never_turned_on_passes() -> None:
    daemon = _Daemon(volume=False)
    assert _gate({"services": {"kor-travel-weather-api": {}}}, daemon) == []
    assert daemon.calls == []
    # 볼륨이 없으면 거기까지다. `docker run`은 없는 볼륨을 만든다.
    assert _gate(_document({"WEATHER_UI_PASSWORD_DB": None}), daemon) == []
    assert [call[1:3] for call in daemon.calls] == [["volume", "inspect"]]


def test_a_ready_store_passes_and_is_read_with_the_image_being_deployed(_records: Path) -> None:
    _record(_records)
    daemon = _Daemon(state={"version": 2})
    assert _gate(_document(), daemon) == []
    [check] = [call for call in daemon.calls if store._CHECK in call]
    assert "sha256:new" in check and any(word.endswith("volume-nocopy,readonly") for word in check)


@pytest.mark.parametrize(("env", "volumes", "daemon", "expected"), [
    ({"WEATHER_UI_PASSWORD_DB": None}, True, _Daemon(state={"version": 1}), "처음 비밀번호가 다시 통한다"),
    ({"WEATHER_UI_PASSWORD_DB": ""}, True, _Daemon(state={"version": 1}), "비우지 말고"),
    ({}, False, _Daemon(state={"version": 1}), "전용 볼륨이 없다"),
    ({}, True, _Daemon(volume=False), "백업에서 복구한다"),
    ({}, True, _Daemon(state={"error": "missing"}), "새로 만들지 말고"),
    # 기능이 없는 옛 이미지로 되돌리는 것.
    ({}, True, _Daemon(state={"error": "route"}), "이미지에 비밀번호 변경 기능이 없다"),
    ({}, True, _Daemon(state={"error": "처음 보는 값"}), "읽지 못했다"),
    ({"WEATHER_UI_PASSWORD_HASH": ""}, True, _Daemon(state={"version": 0}), "아무도 로그인할 수 없다"),
])
def test_a_deploy_that_would_lose_the_store_is_stopped(
    _records: Path, env: dict[str, str | None], volumes: bool, daemon: _Daemon, expected: str
) -> None:
    _record(_records)
    [problem] = _gate(_document(env, volumes=volumes), daemon)
    assert expected in problem and problem.startswith("Weather: ")
    if not daemon.volume:
        # 없는 볼륨에 `docker run --mount`을 하면 빈 볼륨이 생긴다.
        assert not any(call[1] == "run" for call in daemon.calls)


@pytest.mark.parametrize(("state", "expected"), [
    ({"version": 1}, "이미 바뀌었다(버전 1)"),
    ({"error": "unreadable"}, "버전을 확인하지 못했다"),
    ({"version": 0}, None),
    ({"error": "missing"}, None),  # compose가 만든 빈 볼륨
])
def test_a_password_changed_after_turning_off_is_not_forgotten(state: dict[str, Any], expected: str | None) -> None:
    """끄고 다시 만들기 전에 화면에서 바꾸면 경로도 기록도 없다. 저장소의 버전이 남은 유일한 근거다."""

    found = _gate(_document({"WEATHER_UI_PASSWORD_DB": None}), _Daemon(state=state))
    assert found == [] if expected is None else expected in found[0]


def test_a_path_without_a_record_is_stopped() -> None:
    [problem] = _gate(_document(), _Daemon(state={"version": 0}))
    assert "켠 기록이 없다" in problem


def test_a_retired_hash_is_not_a_login_at_version_zero(_host: Any, _records: Path) -> None:
    _record(_records)
    host = _host("weather", _Daemon(state={"version": 1}, live={}), f"WEATHER_UI_PASSWORD_HASH='{_HASH}'\n")
    store.retire_initial("weather", host=host)
    [problem] = _gate(_document({"WEATHER_UI_PASSWORD_HASH": host.values()["WEATHER_UI_PASSWORD_HASH"]}), _Daemon(state={"version": 0}))
    assert "아무도 로그인할 수 없다" in problem


def test_a_different_volume_or_an_unreadable_record_is_stopped(_records: Path) -> None:
    _record(_records)
    [problem] = _gate(_document(volume="other_kor-travel-weather-ui-auth"), _Daemon(state={"version": 1}))
    assert "켤 때와 다르다" in problem
    (_records / "weather.json").write_text("{", encoding="utf-8")
    [problem] = _gate(_document({"WEATHER_UI_PASSWORD_DB": None}), _Daemon())
    assert "켠 기록을 읽지 못했다" in problem


def test_an_empty_plaintext_hash_after_the_first_change_is_allowed(_records: Path) -> None:
    _record(_records)
    assert _gate(_document({"WEATHER_UI_PASSWORD_HASH": ""}), _Daemon(state={"version": 1})) == []


def test_forest_never_deploys_without_a_store() -> None:
    forest = rotation.BY_APP["forest"]
    document = _document({forest.store_env: None}, app=forest, volume="kor-travel-forest_kor-travel-forest-ui-auth")
    [problem] = _gate(document, _Daemon())
    assert "FOREST_UI_PASSWORD_DB가 없다" in problem


_PINVI = rotation.BY_APP["pinvi"]
_PINVI_VOLUME = "kor-travel-odroid_kor-travel-pinvi-ui-auth"


def _pinvi(image: str, **env: str | None) -> dict[str, Any]:
    document = _document(dict.fromkeys(_PINVI.secrets, "s" * 32) | env, app=_PINVI, volume=_PINVI_VOLUME)
    document["services"]["pinvi-web"]["image"] = image
    return document


def test_pinvi_needs_a_store_only_for_an_image_that_uses_it() -> None:
    daemon = _Daemon(volume=False)
    daemon.old = {"sha256:before"}
    assert _gate(_pinvi("sha256:before", PINVI_ADMIN_UI_PASSWORD_DB=None), daemon) == []
    [refused] = _gate(_pinvi("sha256:after", PINVI_ADMIN_UI_PASSWORD_DB=None), daemon)
    assert "prepare pinvi" in refused and "PinVi 웹 전체" in refused
    # 이미지를 돌려 보지 못하면 필요 없다고 보지 않는다.
    unknown = store.Docker(runner=lambda argv, **_: subprocess.CompletedProcess(argv, 125, b"", b""))
    [refused] = store.problems(_pinvi("sha256:gone", PINVI_ADMIN_UI_PASSWORD_DB=None), ["pinvi-web"], docker=unknown)
    assert "확인하지 못했다" in refused


def test_pinvi_goes_back_only_to_the_image_it_came_from(_host: Any, _records: Path) -> None:
    text = f"PINVI_ADMIN_UI_PASSWORD_HASH='{_HASH}'\nPINVI_ADMIN_UI_USERNAME=admin\n"
    daemon = _Daemon(state={"version": 0}, live={})
    daemon.old = {"sha256:live", "sha256:older"}
    host = _host("pinvi", daemon, text)
    assert "sha256:live" in store.enable("pinvi", image="sha256:new", host=host)[1]
    # 이전 이미지는 변경 기능이 없어도 된다. 저장소는 똑같이 본다.
    assert _gate(_pinvi("sha256:live"), daemon) == [] == _gate(_pinvi("sha256:new"), daemon)
    routes = {call[call.index("sha256:live") + 3] for call in daemon.calls if store._CHECK in call and "sha256:live" in call}
    assert routes == {"/"}
    [check] = [call for call in daemon.calls if store._CHECK in call and "sha256:new" in call][-1:]
    assert _PINVI.route in check
    # 로그인에 꼭 필요한 값이 비면 새 이미지만 막는다.
    for name in _PINVI.secrets:
        assert name in _gate(_pinvi("sha256:new", **{name: ""}), daemon)[0]
        assert _gate(_pinvi("sha256:live", **{name: ""}), daemon) == []
    daemon.state = {"error": "owner"}
    assert _gate(_pinvi("sha256:live"), daemon)
    daemon.state = {"error": "route"}  # 다른 이미지는 저장소 검사가 기능을 본다
    assert "변경 기능이 없다" in _gate(_pinvi("sha256:older"), daemon)[0]

    daemon.state = {"version": 0}
    with pytest.raises(store.UiPasswordError, match="이전 이미지로 돌고 있다"):
        store.forget_previous("pinvi", host=host)
    daemon.old = {"sha256:older"}  # 새 이미지를 배포했다
    store.forget_previous("pinvi", host=host)
    assert "previous_image" not in rotation.enabled_record(_PINVI)
    # 다시 켜도 허용이 되살아나지 않는다.
    daemon.old = {"sha256:live"}
    store.enable("pinvi", image="sha256:new", host=host)
    assert "previous_image" not in rotation.enabled_record(_PINVI)
    with pytest.raises(store.UiPasswordError, match="끌 수 없다"):
        store.disable("pinvi", host=host)


@pytest.mark.real_h1_preflight
def test_the_gate_runs_at_the_boundary_every_compose_change_crosses(_records: Path) -> None:
    _record(_records)
    command = ["docker", "compose", "--project-name", "kor-travel-odroid", "-f", "-", "up", "-d", "--no-deps", "--no-build",
               _WEATHER.service]
    document = json.dumps(_document({"WEATHER_UI_PASSWORD_DB": None}))
    with pytest.raises(h1_preflight.H1PreflightError, match="비밀번호 저장소"):
        h1_preflight.assert_render_capabilities(command, document, runner=lambda argv, env=None: _Daemon()(argv))
    # 멈추거나 지우는 명령은 막지 않는다.
    assert h1_preflight.assert_render_capabilities([*command[:6], "stop", _WEATHER.service], document) == []


def test_gate_command_reads_a_rendered_compose_without_printing_it(
    _records: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Transport 배포 스크립트처럼 Manager 밖에서 compose를 돌리는 쪽이 쓴다."""

    _record(_records)
    daemon = _Daemon(state={"version": 1})
    monkeypatch.setattr(store, "_runner", daemon)
    monkeypatch.setattr(store.Docker.__init__, "__kwdefaults__", {"env": None, "runner": daemon})

    def gate(document: dict[str, Any]) -> int:
        monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(document)))
        return cli.main(["ui-password", "gate", "weather", "--image", "sha256:built"])

    assert gate(_document()) == 0
    assert any("sha256:built" in call for call in daemon.calls)
    assert gate(_document({"WEATHER_UI_PASSWORD_DB": None, "WEATHER_UI_PASSWORD": _PASSWORD})) == 1
    assert gate({"services": {}}) == 2
    captured = capsys.readouterr()
    assert _PASSWORD not in captured.out + captured.err and "S" * 22 not in captured.out + captured.err


# ── 준비·켜기·끄기 ─────────────────────────────────────────────────────────────


@pytest.fixture
def _host(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Any:
    env_file = tmp_path / ".env"

    def build(name: str, daemon: _Daemon, text: str) -> store.Host:
        env_file.write_text(text, encoding="utf-8")
        env_file.chmod(0o600)
        monkeypatch.setattr(registry, "current_host", lambda config=None: "n150" if name in {"forest", "pinvi"} else "odroid")
        monkeypatch.setattr(store, "_deployment", lambda app, config: (env_file, "kor-travel-odroid"))
        return store.Host(name, docker=store.Docker(runner=daemon))

    return build


def test_each_app_edits_the_env_file_its_deploy_reads(monkeypatch: pytest.MonkeyPatch) -> None:
    config = registry.load_targets_config()
    found = {}
    for name, app in rotation.BY_APP.items():
        monkeypatch.setenv("KTDM_HOST", "odroid" if name in {"geo", "weather", "transport"} else "n150")
        found[name] = store._deployment(app, config)
    manager = (Path(get_env_path()), "kor-travel-docker-manager")
    assert found == {
        "map": manager,
        "concierge": manager,
        "geo": (Path("/opt/kor-travel-odroid/geo-ui.env"), "kor-travel-odroid"),
        "weather": (Path("/opt/kor-travel-odroid/.env"), "kor-travel-odroid"),
        "transport": (Path("/home/digitie/apps/kor-travel-transport/.env.prod"), "kor-travel-transport"),
        "forest": (Path("/home/digitie/apps/kor-travel-forest/.env.prod"), "kor-travel-forest"),
        "pinvi": manager,
    }


def _verify(password: str, encoded: str) -> bool:
    _, iterations, salt, digest = encoded.split("$")
    raw = base64.urlsafe_b64decode(salt + "=" * (-len(salt) % 4))
    actual = hashlib.pbkdf2_hmac("sha256", password.encode(), raw, int(iterations))
    return base64.urlsafe_b64encode(actual).rstrip(b"=").decode() == digest


def test_prepare_converts_plaintext_and_repeats_safely(_host: Any, _records: Path) -> None:
    daemon = _Daemon(volume=False, live={"WEATHER_UI_PASSWORD": _PASSWORD, "WEATHER_UI_PASSWORD_HASH": ""})
    host = _host("weather", daemon, f'# 주석\nWEATHER_UI_PASSWORD="{_PASSWORD}"\nOTHER=1\n')
    report = store.prepare("weather", host=host)

    values = host.values()
    assert values["WEATHER_UI_PASSWORD"] == _PASSWORD  # Dagster도 쓰므로 원래 키는 그대로다.
    assert values["WEATHER_WEB_UI_PASSWORD"] == ""
    assert _verify(_PASSWORD, values["WEATHER_UI_PASSWORD_HASH"])
    text = host.env_file.read_text(encoding="utf-8")
    assert text.startswith("# 주석\n") and "OTHER=1\n" in text
    assert "WEATHER_UI_PASSWORD_HASH='pbkdf2_sha256$" in text  # compose가 `$`를 보간하지 않게.
    assert "WEATHER_UI_PASSWORD_DB" not in text and not _records.exists()  # 준비만 하고 켜지 않는다.
    assert host.env_file.stat().st_mode & 0o777 == 0o600
    # 비밀은 표준 입력으로만 간다.
    said = json.dumps([report, daemon.calls], ensure_ascii=False)
    assert _PASSWORD not in said and values["WEATHER_UI_PASSWORD_HASH"] not in said

    assert all(call[call.index("--log-driver") + 1] == "none" for call in daemon.calls if call[1] == "run")
    initialized = sum(store._INITIALIZE in call for call in daemon.calls)
    again = store.prepare("weather", host=host)
    assert host.env_file.read_text(encoding="utf-8") == text
    assert initialized == 1 == sum(store._INITIALIZE in call for call in daemon.calls)
    assert "그대로 뒀다" in again[1]


def test_prepare_refuses_to_recreate_a_lost_store(_host: Any, _records: Path) -> None:
    _record(_records)
    daemon = _Daemon(volume=False, live={"WEATHER_UI_PASSWORD_HASH": _HASH})
    host = _host("weather", daemon, f"WEATHER_UI_PASSWORD_HASH='{_HASH}'\nWEATHER_WEB_UI_PASSWORD=\n")
    with pytest.raises(store.UiPasswordError, match="백업에서 복구"):
        store.prepare("weather", host=host)
    assert not daemon.volume and not daemon.ran(store._INITIALIZE)


@pytest.mark.parametrize("trace", ["env file", "container", "retired hash"])
def test_prepare_recognises_an_enabled_app_without_its_record(_host: Any, trace: str) -> None:
    """켜는 중에 끊기거나 기록을 잃은 뒤 볼륨까지 사라졌다. 버전 0을 새로 만들면 처음 비밀번호가 되살아난다."""

    path = f"WEATHER_UI_PASSWORD_DB={_WEATHER.store}\n"
    retired = f"pbkdf2_sha256$600000${getattr(store, '_RETIRED_SALT', 'r' * 24)}${'x' * 43}"
    live = {"WEATHER_UI_PASSWORD_HASH": _HASH}
    if trace == "container":
        live["WEATHER_UI_PASSWORD_DB"] = _WEATHER.store
    daemon = _Daemon(volume=False, live=live)
    host = _host("weather", daemon, f"WEATHER_UI_PASSWORD_HASH='{retired if trace == 'retired hash' else _HASH}'\n"
                 "WEATHER_WEB_UI_PASSWORD=\n" + (path if trace == "env file" else ""))
    with pytest.raises(store.UiPasswordError, match="백업에서 복구"):
        store.prepare("weather", host=host)
    assert not daemon.volume and not daemon.written


def test_an_interrupted_enable_is_never_silent(_host: Any, _records: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """env 파일을 쓰다 끊긴다. 기록이 먼저 남아 관문이 배포를 막고, 다시 하면 이어진다."""

    daemon = _Daemon(state={"version": 0}, live={"WEATHER_UI_PASSWORD_HASH": _HASH})
    host = _host("weather", daemon, f"WEATHER_UI_PASSWORD_HASH='{_HASH}'\n")
    order: list[str] = []
    write, record = host.write, store.atomic_write_json
    monkeypatch.setattr(host, "write", lambda changes: (order.append("env"), write(changes)))
    monkeypatch.setattr(store, "atomic_write_json", lambda *args, **kwargs: (order.append("record"), record(*args, **kwargs)))
    store.enable("weather", host=host)
    assert order == ["record", "env"]
    host = _host("weather", daemon, f"WEATHER_UI_PASSWORD_HASH='{_HASH}'\n")  # env만 못 쓴 상태
    [problem] = _gate(_document({"WEATHER_UI_PASSWORD_DB": None}), daemon)
    assert "켠 앱인데" in problem
    store.enable("weather", host=host)
    assert host.values()["WEATHER_UI_PASSWORD_DB"] == _WEATHER.store


def test_an_interrupted_store_creation_can_be_repeated(_host: Any) -> None:
    daemon = _Daemon(volume=False, live={"WEATHER_UI_PASSWORD_HASH": _HASH})
    daemon.interrupt = True
    host = _host("weather", daemon, f"WEATHER_UI_PASSWORD_HASH='{_HASH}'\nWEATHER_WEB_UI_PASSWORD=\n")
    with pytest.raises(store.UiPasswordError, match="만들지 못했다"):
        store.prepare("weather", host=host)
    daemon.interrupt = False
    assert "버전 0" in store.prepare("weather", host=host)[-1]


@pytest.mark.parametrize("command", ["prepare", "enable"])
def test_nothing_changes_when_the_app_cannot_be_recreated(
    _host: Any, _records: Path, monkeypatch: pytest.MonkeyPatch, command: str
) -> None:
    """current 표식과 실행 이미지가 다르면 재생성이 막힌다. env와 기록을 바꾼 뒤에 알면 켜다 만 앱이 남는다."""

    asked: list[tuple[str, str]] = []

    def refuse(service: str, runtime: str) -> None:
        asked.append((service, runtime))
        raise ServiceReleaseError("현재 release가 healthy여야 재생성할 수 있습니다: map")

    monkeypatch.setattr(service_release_cli, "assert_recreatable", refuse, raising=False)
    daemon = _Daemon(volume=command == "enable", state={"version": 0} if command == "enable" else None,
                     live={"WEATHER_UI_PASSWORD": _PASSWORD} if command == "prepare" else {})
    text = f'WEATHER_UI_PASSWORD="{_PASSWORD}"\n' if command == "prepare" else f"WEATHER_UI_PASSWORD_HASH='{_HASH}'\n"
    host = _host("weather", daemon, text)
    with pytest.raises(ServiceReleaseError):
        getattr(store, command)("weather", host=host)
    assert asked == [("weather", _WEATHER.service)]
    assert host.env_file.read_text(encoding="utf-8") == text and not _records.exists()
    assert daemon.volume is (command == "enable") and not daemon.written


def test_prepare_stops_when_the_file_and_the_running_login_differ(_host: Any) -> None:
    host = _host("weather", _Daemon(live={"WEATHER_UI_PASSWORD": "running"}), "WEATHER_UI_PASSWORD=in-file\n")
    with pytest.raises(store.UiPasswordError) as caught:
        store.prepare("weather", host=host)
    assert "다르다" in str(caught.value) and "running" not in str(caught.value) and "in-file" not in str(caught.value)


def test_enable_then_disable_only_before_the_first_change(_host: Any, _records: Path) -> None:
    daemon = _Daemon(state={"version": 0}, live={"WEATHER_UI_PASSWORD_HASH": _HASH})
    host = _host("weather", daemon, f"WEATHER_UI_PASSWORD_HASH='{_HASH}'\n")
    store.enable("weather", host=host)
    assert host.values()["WEATHER_UI_PASSWORD_DB"] == _WEATHER.store
    record = json.loads((_records / "weather.json").read_text(encoding="utf-8"))
    assert record["volume"] == host.volume == _VOLUME and "pbkdf2" not in json.dumps(record)
    with pytest.raises(store.UiPasswordError, match="버전 0"):
        store.retire_initial("weather", host=host)

    daemon.state = {"version": 1}
    with pytest.raises(store.UiPasswordError, match="끄지 않는다"):
        store.disable("weather", host=host)
    store.retire_initial("weather", host=host)
    retired = host.values()["WEATHER_UI_PASSWORD_HASH"]
    assert retired != _HASH and store._HASH.fullmatch(retired)

    daemon.state = {"version": 0}
    store.disable("weather", host=host)
    assert "WEATHER_UI_PASSWORD_DB" not in host.values() and not (_records / "weather.json").exists()


def test_enable_needs_a_hash_and_a_store(_host: Any) -> None:
    host = _host("weather", _Daemon(live={}), "WEATHER_UI_PASSWORD=x\n")
    with pytest.raises(store.UiPasswordError, match="저장소 파일이 없다"):
        store.enable("weather", host=host)
    host = _host("weather", _Daemon(live={}, state={"version": 0}), "WEATHER_UI_PASSWORD=x\n")
    with pytest.raises(store.UiPasswordError, match="prepare"):
        store.enable("weather", host=host)


def test_forest_is_prepared_before_its_first_deploy(_host: Any) -> None:
    daemon = _Daemon(volume=False)
    host = _host("forest", daemon, "FOREST_UI_PASSWORD=\nFOREST_UI_USER=admin\n")
    with pytest.raises(store.UiPasswordError, match="--image"):
        store.prepare("forest", host=host)
    store.prepare("forest", image="sha256:first", host=host, ask=lambda: _NEW_PASSWORD)
    assert _verify(_NEW_PASSWORD, host.values()["FOREST_UI_PASSWORD"])
    [created] = [call for call in daemon.calls if call[1:3] == ["volume", "create"]]
    assert created[-1] == host.volume and "com.docker.compose.volume=kor-travel-forest-ui-auth" in created
    with pytest.raises(store.UiPasswordError, match="끌 수 없다"):
        store.disable("forest", host=host)


def test_a_leftover_temporary_env_file_does_not_block_the_next_command(_host: Any) -> None:
    host = _host("weather", _Daemon(live={}), "A=1\n")
    leftover = host.env_file.with_name(".env.ui-password.tmp")
    leftover.write_text("half", encoding="utf-8")
    host.write({"B": "2"})
    assert host.env_file.read_text(encoding="utf-8") == "A=1\nB=2\n" and not leftover.exists()


@pytest.mark.parametrize("damage", ["duplicate", "mode"])
def test_an_ambiguous_or_readable_env_file_is_not_edited(_host: Any, damage: str) -> None:
    text = "WEATHER_UI_PASSWORD_DB=a\n" * (2 if damage == "duplicate" else 1)
    host = _host("weather", _Daemon(live={}), text)
    if damage == "mode":
        host.env_file.chmod(0o644)
    with pytest.raises(store.UiPasswordError):
        host.write({"WEATHER_UI_PASSWORD_DB": "b"})
    assert host.env_file.read_text(encoding="utf-8") == text


def test_the_raw_env_file_gets_no_quotes(_host: Any) -> None:
    host = _host("geo", _Daemon(live={}), "KTG_UI_ADMIN_PASSWORD_HASH=old\n")
    host.write({"KTG_UI_ADMIN_PASSWORD_HASH": _HASH})
    assert host.env_file.read_text(encoding="utf-8") == f"KTG_UI_ADMIN_PASSWORD_HASH={_HASH}\n"
    assert host.values()["KTG_UI_ADMIN_PASSWORD_HASH"] == _HASH


# ── 백업 ──────────────────────────────────────────────────────────────────────


def test_backup_keeps_private_copies_and_reports_each_failure(
    _records: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("KTDM_BACKUP_ROOT", str(tmp_path / "backups"))
    clock = iter(range(100, 200))
    monkeypatch.setattr(store.time, "time", lambda: next(clock))
    docker = store.Docker(runner=_Daemon())
    assert store.backup(keep=2, docker=docker) == ["켠 앱이 없다"]
    # 경로는 있는데 기록이 없다. 건너뛰면 백업이 없는 줄 모른다.
    lost = _Daemon(live={"WEATHER_UI_PASSWORD_DB": _WEATHER.store}, names="kor-travel-weather-web-latest\n")
    with pytest.raises(store.UiPasswordError, match="백업 실패 — Weather: .*켠 기록이 없다"):
        store.backup(keep=2, docker=store.Docker(runner=lost))
    _record(_records)
    for _ in range(3):
        [line] = store.backup(keep=2, docker=docker)
        assert "버전 3" in line
    root = tmp_path / "backups" / "ui_password"
    assert sorted(path.name for path in root.iterdir()) == [
        "weather-101.json", "weather-101.sqlite", "weather-102.json", "weather-102.sqlite"]
    manifest = json.loads((root / "weather-102.json").read_text(encoding="utf-8"))
    assert manifest["sha256"] == hashlib.sha256(b"sqlite").hexdigest() and manifest["version"] == 3
    assert (root / "weather-102.sqlite").stat().st_mode & 0o777 == 0o600
    with pytest.raises(store.UiPasswordError, match="백업 실패 — Weather: 볼륨"):
        store.backup(keep=2, docker=store.Docker(runner=_Daemon(volume=False)))


def _backup_file(root: Path, data: bytes, **extra: Any) -> Path:
    source = root / "weather-1.sqlite"
    source.write_bytes(data)
    source.with_suffix(".json").write_text(json.dumps({"app": "weather", "sha256": hashlib.sha256(data).hexdigest(), **extra}),
                                           encoding="utf-8")
    return source


def _stopped(host: Any) -> Any:
    host.live = {**(host.live or {}), "State": {"Running": False}}
    return host


def test_restore_needs_a_stopped_app_and_the_matching_backup(_host: Any, tmp_path: Path) -> None:
    daemon = _Daemon(state={"version": 5}, live={"WEATHER_UI_PASSWORD_HASH": _HASH})
    host = _host("weather", daemon, "WEATHER_UI_USER=admin\n")
    source = _backup_file(tmp_path, b"sqlite")
    with pytest.raises(store.UiPasswordError, match="실행 중"):
        store.restore("weather", source, host=host)
    report = store.restore("weather", source, host=_stopped(host))
    assert daemon.written == [b"sqlite"] and "버전 3" in report[0] and "다시 통한다" in report[1]
    for wrong in ({"app": "geo"}, {"sha256": "0" * 64}):
        with pytest.raises(store.UiPasswordError, match="다른 앱의 백업"):
            store.restore("weather", _backup_file(tmp_path, b"sqlite", **wrong), host=host)
    assert len(daemon.written) == 1


def test_a_backup_the_app_cannot_read_never_replaces_the_store(_host: Any, tmp_path: Path) -> None:
    daemon = _Daemon(state={"version": 5}, live={"WEATHER_UI_PASSWORD_HASH": _HASH})
    host = _stopped(_host("weather", daemon, f"WEATHER_UI_PASSWORD_HASH='{_HASH}'\n"))
    with pytest.raises(store.UiPasswordError, match="지금 저장소는 그대로다"):
        store.restore("weather", _backup_file(tmp_path, b"broken"), host=host)
    assert daemon.written == [] and daemon.state == {"version": 5}


def test_a_version_zero_backup_after_retiring_is_refused(_host: Any, tmp_path: Path) -> None:
    daemon = _Daemon(state={"version": 1}, live={"WEATHER_UI_PASSWORD_HASH": _HASH})
    host = _stopped(_host("weather", daemon, f"WEATHER_UI_PASSWORD_HASH='{_HASH}'\n"))
    source = _backup_file(tmp_path, b"fresh")
    store.retire_initial("weather", host=host)
    with pytest.raises(store.UiPasswordError, match="아무도 로그인할 수 없다"):
        store.restore("weather", source, host=host)
    assert daemon.written == [] and daemon.state == {"version": 1}
    # 처음 해시가 살아 있으면 복원할 수 있고, 통하는 비밀번호를 바르게 말한다.
    host.write({"WEATHER_UI_PASSWORD_HASH": _HASH})
    assert "처음 비밀번호로 로그인" in store.restore("weather", source, host=host)[1]


def test_reset_sets_a_new_password_when_nobody_can_log_in(_host: Any) -> None:
    daemon = _Daemon(state={"version": 1}, live={"WEATHER_UI_PASSWORD_HASH": _HASH})
    host = _host("weather", daemon, f"WEATHER_UI_PASSWORD_HASH='{_HASH}'\n")
    store.retire_initial("weather", host=host)
    with pytest.raises(store.UiPasswordError, match="실행 중"):
        store.reset("weather", host=host, ask=lambda: _NEW_PASSWORD)
    _stopped(host)
    retired = host.values()["WEATHER_UI_PASSWORD_HASH"]
    report = store.reset("weather", host=host, ask=lambda: _NEW_PASSWORD)
    assert daemon.written == [b"edited"] and host.values()["WEATHER_UI_PASSWORD_HASH"] == retired
    [hashed] = [asked["hash"] for call in daemon.inputs if b'"hash"' in call and "data" in (asked := json.loads(call))]
    assert _verify(_NEW_PASSWORD, hashed) and hashed not in json.dumps([report, daemon.calls])
    # 저장소가 없으면 처음 해시와 저장소를 새로 만든다.
    daemon.state = None
    report += store.reset("weather", host=host, ask=lambda: _NEW_PASSWORD)
    assert daemon.state == {"version": 0} and _verify(_NEW_PASSWORD, host.values()["WEATHER_UI_PASSWORD_HASH"])
    assert _NEW_PASSWORD not in json.dumps([report, daemon.calls], ensure_ascii=False)


def _created(daemon: _Daemon) -> bool:
    """볼륨이나 저장소를 만들었거나 썼는가."""

    return bool(daemon.written) or daemon.ran(store._INITIALIZE) or any(call[1:3] == ["volume", "create"] for call in daemon.calls)


@pytest.mark.parametrize("action", ["prepare", "enable", "reset"])
def test_two_different_usernames_stop_before_anything_is_made(_host: Any, action: str) -> None:
    text = f"WEATHER_UI_PASSWORD_HASH='{_HASH}'\nWEATHER_UI_USER=owner\n"
    daemon = _Daemon(volume=action == "enable", state={"version": 0} if action == "enable" else None, live={"WEATHER_UI_USER": "admin"})
    host = _host("weather", daemon, text)
    if action == "reset":
        _stopped(host)
    with pytest.raises(store.UiPasswordError, match="WEATHER_UI_USER가 다르다"):
        getattr(store, action)("weather", host=host, **({"ask": lambda: _NEW_PASSWORD} if action != "enable" else {}))
    assert not _created(daemon) and host.env_file.read_text(encoding="utf-8") == text and not host.was_enabled()


@pytest.mark.parametrize(("file", "live", "enabled", "expected"), [
    ("owner", "", False, "owner"), ("", "owner", False, "owner"), ("", "", False, "admin"),
    # 켠 앱의 저장소는 도는 컨테이너의 아이디로 만들어져 있다.
    ("typo", "owner", True, "owner"), ("owner", "", True, "owner"),
])
def test_the_first_account_is_the_one_the_next_deploy_uses(
    _host: Any, monkeypatch: pytest.MonkeyPatch, file: str, live: str, enabled: bool, expected: str
) -> None:
    host = _host("weather", _Daemon(live={"WEATHER_UI_USER": live}), f"WEATHER_UI_USER={file}\n")
    monkeypatch.setattr(host, "was_enabled", lambda: enabled)
    host.require_one_username()
    assert host.actor == expected


def test_an_unreadable_store_is_copied_before_it_is_replaced(_host: Any, tmp_path: Path) -> None:
    daemon = _Daemon(state={"error": "unreadable"}, live={"WEATHER_UI_PASSWORD_HASH": _HASH})
    host = _stopped(_host("weather", daemon, f"WEATHER_UI_PASSWORD_HASH='{_HASH}'\n"))
    text = host.env_file.read_text(encoding="utf-8")
    source = _backup_file(tmp_path, b"sqlite")
    daemon.kept = None
    for run in (lambda: store.reset("weather", host=host, ask=lambda: _NEW_PASSWORD), lambda: store.restore("weather", source, host=host)):
        with pytest.raises(store.UiPasswordError, match="사본을 남기지 못했다"):
            run()
    assert daemon.written == [] and host.env_file.read_text(encoding="utf-8") == text
    daemon.kept = []
    [report] = [line for line in store.reset("weather", host=host, ask=lambda: _NEW_PASSWORD) if "남겼다" in line]
    [kept] = daemon.kept
    assert kept.startswith("password.sqlite.broken-") and kept in report
    # 읽을 수 있는 저장소는 사본을 남기지 않는다.
    store.reset("weather", host=host, ask=lambda: _NEW_PASSWORD)
    assert daemon.kept == [kept]


def test_pinvi_says_that_the_user_screen_stops_too(_host: Any, tmp_path: Path) -> None:
    text = f"PINVI_ADMIN_UI_PASSWORD_HASH='{_HASH}'\n"
    host = _host("pinvi", _Daemon(state={"version": 1}, live={}), text)
    with pytest.raises(store.UiPasswordError, match="PinVi 사용자 화면도 열리지 않는다"):
        store.reset("pinvi", host=host, ask=lambda: _NEW_PASSWORD)
    assert "PinVi 사용자 화면" in store.reset("pinvi", host=_stopped(host), ask=lambda: _NEW_PASSWORD)[-1]
    weather = _host("weather", _Daemon(state={"version": 1}, live={}), "")
    assert "사용자 화면" not in str(store.reset("weather", host=_stopped(weather), ask=lambda: _NEW_PASSWORD))


_REFUSED = {"short": "열한 글자 비밀번호", "bytes": "가" * 342, "blank": " " * 12, "tab": "tab\t" + "x" * 12, "escape": "\x1b[D" + "x" * 12,
            "undecodable": "\udcff" + "x" * 12, "hash": _HASH, "empty": ""}


@pytest.mark.parametrize("password", list(_REFUSED.values()), ids=list(_REFUSED))
def test_a_newly_chosen_password_meets_the_screen_policy(_host: Any, password: str) -> None:
    """화면은 12자 이상, 1024바이트 이하를 받는다. 여기서 더 약한 값을 넣을 수 있으면 화면의 기준이 소용없다."""

    text = f"WEATHER_UI_PASSWORD_HASH='{_HASH}'\n"
    daemon = _Daemon(state={"version": 1}, live={"WEATHER_UI_PASSWORD_HASH": _HASH})
    host = _stopped(_host("weather", daemon, text))
    with pytest.raises(store.UiPasswordError, match="새 비밀번호") as refused:
        store.reset("weather", host=host, ask=lambda: password)
    assert not password or password not in str(refused.value)
    assert daemon.written == [] and host.env_file.read_text(encoding="utf-8") == text
    first = _host("forest", _Daemon(volume=False), "FOREST_UI_PASSWORD=\nFOREST_UI_USER=admin\n")
    with pytest.raises(store.UiPasswordError, match="새 비밀번호"):
        store.prepare("forest", image="sha256:first", host=first, ask=lambda: password)
    assert first.values()["FOREST_UI_PASSWORD"] == ""


def test_the_shortest_and_longest_new_passwords_are_accepted() -> None:
    for password in ("x" * 12, "가" * 341 + "x"):
        assert store._new_password(lambda value=password: value) == password


def test_a_short_password_in_use_can_still_become_a_hash(_host: Any) -> None:
    """이미 쓰는 비밀번호는 바꾸지 않는다. 짧다고 막으면 켤 수 없다."""

    host = _host("weather", _Daemon(volume=False, live={"WEATHER_UI_PASSWORD": "short"}), "WEATHER_UI_PASSWORD=short\n")
    store.prepare("weather", host=host)
    assert _verify("short", host.values()["WEATHER_UI_PASSWORD_HASH"])


@pytest.mark.real_h1_preflight
@pytest.mark.parametrize("command", ["restore", "reset"])
def test_a_stopped_app_is_recreated_with_the_restored_store(
    _host: Any, _records: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, command: str
) -> None:
    """멈춤 → restore/reset → 재생성. 실제 재생성 검사와 관문을 지나고, 새 컨테이너는 바뀐 env 파일로 만들어진다."""

    image, old_hash = "sha256:" + "a" * 64, _HASH
    daemon = _Daemon(state={"version": 5}, live={"WEATHER_UI_PASSWORD_HASH": old_hash})
    monkeypatch.setattr(store.Docker.__init__, "__kwdefaults__", {"env": None, "runner": daemon})
    _record(_records)
    host = _host("weather", daemon, f"WEATHER_UI_PASSWORD_DB={_WEATHER.store}\nWEATHER_UI_PASSWORD_HASH='{old_hash}'\n")
    states = {"api": True, _WEATHER.service: True}
    group = {"project": "kor-travel-odroid", "working_dir": str(tmp_path), "env_file": ".env",
             "runtime_services": list(states), "oneshot_images": {}}
    manifests = {"weather": {"service": "weather", "release_directory": "/releases/weather", "groups": {"main": group},
                             "images": {name: {"id": image} for name in states}}}
    plan = {"service": "weather", "group": "main", "project": group["project"], "runtime_services": list(states),
            "argv": ["docker", "compose", "-f", "compose.yml"]}

    def listed(*, all: bool, filters: dict[str, list[str]]) -> list[Any]:
        name = filters["label"][1].partition("=")[2]
        state = {"Running": states[name], "Status": "running" if states[name] else "exited", "StartedAt": "2026-12-22T00:00:00Z"}
        return [SimpleNamespace(attrs={"Id": name, "Image": image, "Config": {}, "State": state})]

    client = SimpleNamespace(containers=SimpleNamespace(list=listed),
                             images=SimpleNamespace(get=lambda ref: SimpleNamespace(attrs={"Id": ref})))
    created: list[dict[str, Any]] = []

    def run(argv: list[str], **kwargs: Any) -> Any:
        if "config" in argv:
            values = host.values()
            document = _document({key: values[key].replace("$", "$$") for key in ("WEATHER_UI_PASSWORD_DB", "WEATHER_UI_PASSWORD_HASH")})
            document["services"][_WEATHER.service]["image"] = image
            document["services"]["api"] = {"image": image}
            return subprocess.CompletedProcess(argv, 0, json.dumps(document), "")
        assert argv[-1] == _WEATHER.service
        created.append(json.loads(kwargs["input"])["services"][_WEATHER.service]["environment"])
        states[_WEATHER.service] = True
        return subprocess.CompletedProcess(argv, 0, "", "")

    monkeypatch.setattr(service_release_compose.subprocess, "run", run)
    monkeypatch.setattr(service_release_compose, "_mutation_lock_fd", lambda: 0)

    def recreate(only: str | None) -> dict[str, Any]:
        return service_release_compose.recreate_current(plan, manifests, client=client, execute=True, only=only)

    states[_WEATHER.service] = False
    _stopped(host)
    if command == "restore":
        report = store.restore("weather", _backup_file(tmp_path, b"sqlite"), host=host)
    else:
        report = store.reset("weather", host=host, ask=lambda: _NEW_PASSWORD)
    assert "docker start로 띄우지 않는다" in report[-1]
    with pytest.raises(ServiceReleaseError, match="healthy"):
        recreate(None)
    assert not created and recreate(_WEATHER.service)["result"] == "healthy"
    [environment] = created
    assert environment["WEATHER_UI_PASSWORD_DB"] == _WEATHER.store
    deployed = environment["WEATHER_UI_PASSWORD_HASH"].replace("$$", "$")
    assert deployed == old_hash  # 저장소가 남아 있으면 처음 해시는 바꾸지 않는다.
    # 저장소가 없으면 멈춘 앱이라도 관문이 막는다.
    states[_WEATHER.service], daemon.state = False, None
    with pytest.raises(ServiceReleaseError, match="비밀번호 저장소"):
        recreate(_WEATHER.service)
    assert len(created) == 1


def test_an_unset_store_path_does_not_break_the_release_checks() -> None:
    """compose의 값 없는 선언(`KEY:`)은 채워지지 않아도 `docker inspect`의 Env에 `=` 없이 남는다(compose 5.1.4 실측)."""

    from kor_travel_docker_manager.services import (
        c6c_deployment,
        service_release_component_candidate,
    )

    entries = ["A=1", "WEATHER_UI_PASSWORD_DB", "B="]
    assert service_release_component_candidate._environment_values(entries) == {"A": "1", "B": ""}
    assert [item[:2] for item in c6c_deployment._runtime_environment_entries(entries)] == [("A", "1"), ("B", "")]
    name = "WEATHER_UI_PASSWORD_DB"
    for broken in (["OTHER"], [name, name], [name, f"{name}=x"], [f"{name}=x", name], ["=1"], [""]):
        with pytest.raises(ServiceReleaseError):
            service_release_component_candidate._environment_values(broken)
    with pytest.raises(c6c_deployment.DeploymentContractError):
        c6c_deployment._runtime_environment_entries(["OTHER"])
