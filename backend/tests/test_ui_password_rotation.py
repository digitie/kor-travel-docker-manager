"""비밀번호 변경 기능 상태 — 로그인 방식과 따로 판정하고 값을 내보내지 않는다."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from kor_travel_docker_manager import cli
from kor_travel_docker_manager.services import registry
from kor_travel_docker_manager.services import ui_password_rotation as rotation

_BY_APP = rotation.BY_APP
_READY = ("route", "store-ok")
_HASH = "pbkdf2_sha256$600000$SALTSALT$DIGESTDIGEST"
_STORE = "/var/lib/kor-travel/weather-ui/auth/password.sqlite"
_VOLUME = "kor-travel-odroid_kor-travel-weather-ui-auth"


def _observed(env: dict[str, str], *mounts: dict[str, Any]) -> dict[str, Any]:
    return {"Env": [f"{key}={value}" for key, value in env.items()], "Mounts": list(mounts)}


def _mount(rw: bool = True) -> dict[str, Any]:
    return {"Type": "volume", "Name": _VOLUME, "Destination": "/var/lib/kor-travel/weather-ui", "RW": rw}


@pytest.mark.parametrize(("env", "mounts", "volumes", "expected"), [
    ({"WEATHER_UI_PASSWORD_HASH": _HASH}, [], [], ("off", "hash")),
    # 해시가 비고 평문만 있는 모양.
    ({"WEATHER_UI_PASSWORD_HASH": "", "WEATHER_UI_PASSWORD": "plain-secret"}, [], [], ("needs_hash", "plain")),
    ({}, [], [], ("needs_hash", "none")),
    ({"WEATHER_UI_PASSWORD_DB": _STORE}, [_mount()], [_VOLUME], ("configured", "rotation_store")),
    ({"WEATHER_UI_PASSWORD_DB": _STORE}, [_mount(rw=False)], [_VOLUME], ("misconfigured", "rotation_store")),
    ({"WEATHER_UI_PASSWORD_DB": _STORE}, [], [], ("misconfigured", "rotation_store")),
    # 빈 값은 끈 것이 아니다 — 앱은 로그인까지 막는다.
    ({"WEATHER_UI_PASSWORD_DB": "", "WEATHER_UI_PASSWORD_HASH": _HASH}, [], [], ("misconfigured", "none")),
    # 켰던 앱을 override 없이 다시 만들었다: 이전 비밀번호가 되살아난다.
    ({"WEATHER_UI_PASSWORD_HASH": _HASH}, [], [_VOLUME], ("misconfigured", "hash")),
    # 볼륨을 먼저 붙이고 아직 켜지 않은 것은 도입 절차의 정상 단계다(Geo는 늘 이 모양이다).
    ({"WEATHER_UI_PASSWORD_HASH": _HASH}, [_mount()], [_VOLUME], ("off", "hash")),
    ({"WEATHER_UI_PASSWORD_HASH": _HASH}, [], ["x_kor-travel-map-ui-auth"], ("off", "hash")),
])
def test_rotation_and_login_are_judged_separately(
    env: dict[str, str], mounts: list[dict[str, Any]], volumes: list[str], expected: tuple[str, str]
) -> None:
    row = rotation.decide(_BY_APP["weather"], _observed(env, *mounts), volumes, _READY,
                          enabled=expected[0] == "configured")
    assert (row.rotation, row.login) == expected
    assert row.action
    rendered = json.dumps(rotation.payload([row]), ensure_ascii=False) + row.text
    for value in ("plain-secret", "SALTSALT", "DIGESTDIGEST"):
        assert value not in rendered


def test_a_configured_store_without_a_hash_names_the_lockout() -> None:
    env = {"WEATHER_UI_PASSWORD_DB": _STORE}
    without = rotation.decide(_BY_APP["weather"], _observed(env, _mount()), [], _READY, enabled=True)
    with_hash = rotation.decide(
        _BY_APP["weather"], _observed({**env, "WEATHER_UI_PASSWORD_HASH": _HASH}, _mount()), [], _READY, enabled=True)
    assert "로그인할 수 없다" in without.action and "로그인할 수 없다" not in with_hash.action


def test_only_a_broken_setup_is_a_warning() -> None:
    def row(state: rotation.RotationState) -> rotation.RotationStatus:
        return rotation.RotationStatus("map", "Map", "hash", state, "x")

    assert rotation.overall([row("off"), row("needs_hash"), row("configured"), row("other_host")]) == "ok"
    assert rotation.overall([row("off"), row("unknown")]) == "unknown"
    assert rotation.overall([row("unknown"), row("misconfigured")]) == "warn"


@pytest.mark.parametrize(("env", "probed", "enabled", "expected"), [
    # 기능이 없는 이미지는 꺼짐도 고장도 아니다.
    ({"WEATHER_UI_PASSWORD_HASH": _HASH}, (), False, "unsupported"),
    ({"WEATHER_UI_PASSWORD_DB": _STORE}, ("route", "store-missing"), True, "misconfigured"),
    ({"WEATHER_UI_PASSWORD_DB": _STORE}, ("route", "store-readonly"), True, "misconfigured"),
    ({"WEATHER_UI_PASSWORD_DB": _STORE}, ("route", "store-mode"), True, "misconfigured"),
    ({"WEATHER_UI_PASSWORD_DB": _STORE}, None, True, "unknown"),
    ({"WEATHER_UI_PASSWORD_HASH": _HASH}, None, False, "unknown"),
    # 켠 기록이 있는데 경로가 빠졌다: 볼륨이 붙어 있어도 이전 비밀번호가 다시 통한다.
    ({"WEATHER_UI_PASSWORD_HASH": _HASH}, ("route",), True, "misconfigured"),
    # 경로는 있는데 기록이 없다: 백업과 관문이 이 앱을 켠 앱으로 보지 못한다.
    ({"WEATHER_UI_PASSWORD_DB": _STORE}, _READY, False, "misconfigured"),
    # 끈 뒤 다시 만들기 전에 비밀번호를 바꿨다: 처음 비밀번호가 되살아난 상태다.
    ({"WEATHER_UI_PASSWORD_HASH": _HASH}, ("route", "store-left-changed"), False, "misconfigured"),
    ({"WEATHER_UI_PASSWORD_HASH": _HASH}, ("route", "store-left-unread"), False, "unknown"),
])
def test_unsupported_off_and_broken_stores_are_told_apart(
    env: dict[str, str], probed: tuple[str, ...] | None, enabled: bool, expected: str
) -> None:
    row = rotation.decide(_BY_APP["weather"], _observed(env, _mount()), [_VOLUME], probed, enabled=enabled)
    assert row.rotation == expected
    [item] = rotation.payload([row])
    assert item["rotation_text"] and item["login_text"] and item["action"]


def test_table_matches_the_registry() -> None:
    """앱 표는 registry에 묶인다 — 한쪽만 이름을 바꾸면 조용히 '꺼짐'이 된다."""

    config = registry.load_targets_config()
    assert "forest" not in config["targets"]  # 등록을 켜기 전이라 상태 목록에도 나오지 않는다.
    config = registry.with_registrations(config, "forest")
    for app in rotation.APPS:
        assert app.target in config["targets"]
        if app.container_id:
            assert config["containers"][app.container_id]["compose_service"] == app.service
        else:
            assert app.name in config["observed_public_url_envs"]
        if app.group is not None:
            assert app.service in config["service_releases"][app.target]["groups"][app.group]["runtime_services"]


def test_reader_covers_every_app_and_says_where_the_others_run(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    monkeypatch.setenv("KTDM_HOST", "n150")
    monkeypatch.setattr(rotation.registry, "current_host", lambda config=None: "n150")
    monkeypatch.setattr(rotation, "docker_daemon_reachable", lambda: True)
    monkeypatch.setattr(rotation, "_read_only_text", lambda argv, timeout: "route" if "exec" in argv else "")
    monkeypatch.setattr(rotation, "RECORD_ROOT", tmp_path)
    monkeypatch.setattr(rotation, "_inspect", lambda name: _observed({
        "KOR_TRAVEL_MAP_UI_ADMIN_PASSWORD_HASH": _HASH, "KTC_ADMIN_PASSWORD_HASH": _HASH}))

    states = {row.app: row.rotation for row in rotation.read_statuses()}
    assert states == {"map": "off", "concierge": "off", "geo": "other_host", "weather": "other_host",
                      "transport": "other_host"}
    assert cli.main(["ui-password", "status"]) == 0
    assert "odroid에서 ktdctl ui-password status" in capsys.readouterr().out

    monkeypatch.setattr(rotation, "docker_daemon_reachable", lambda: None)
    assert cli.main(["ui-password", "status", "--json"]) == 2
