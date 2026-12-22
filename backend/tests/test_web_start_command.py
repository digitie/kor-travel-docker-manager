"""웹 시작 명령. 실행 파일만 담은 이미지와 그 전 이미지를 같은 compose로 띄운다."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest
import yaml

from kor_travel_docker_manager.services.c6c_deployment import _CONCIERGE_UI_PREBUILT_COMMAND

_ROOT = Path(__file__).resolve().parents[2]
_SECRETS = {name: "x" * 32 for name in ("KTC_ADMIN_PASSWORD_HASH", "KTC_UI_SESSION_SECRET", "KTC_ADMIN_PROXY_SECRET")}
#: 서비스: (포트, 옛 이미지에서 차례로 부르는 명령)
_WEBS = {
    "kor-travel-concierge-ui": (
        "12605", ["npm run build", "npm run start -- -H 0.0.0.0 -p 12605"]),
    "kor-travel-weather-web": (
        "12205", ["npm run start -- --hostname 0.0.0.0 --port 12205"]),
    "pinvi-web": ("12805", ["npx next start -p 12805 -H 0.0.0.0"]),
}


def _command(service: str) -> list[str]:
    services = yaml.safe_load((_ROOT / "docker-compose.yml").read_text(encoding="utf-8"))["services"]
    # compose는 `$$`를 `$`로 바꾸고 `${이름:-기본값}`을 채운다. 뒤의 것은 셸이 같은 뜻으로 채운다.
    return [part.replace("$$", "$") for part in services[service]["command"]]


def _start(command: list[str], app: Path, secrets: dict[str, str]) -> tuple[subprocess.Popen[str], str, str]:
    tools = app.parent / "bin"
    tools.mkdir()
    for name in ("node", "npm", "npx"):
        tool = tools / name
        tool.write_text(f'#!/bin/sh\necho "$$ ${{HOSTNAME-}} ${{PORT-}} {name} $*"\n', encoding="utf-8")
        tool.chmod(0o755)
    process = subprocess.Popen(
        command, cwd=app, env={"PATH": f"{tools}:{os.environ['PATH']}", **secrets},
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    )
    out, err = process.communicate(timeout=20)
    return process, out, err


@pytest.mark.parametrize("service", [*_WEBS, "concierge-prebuilt"])
@pytest.mark.parametrize("standalone", [True, False])
def test_the_image_decides_how_the_web_starts(tmp_path: Path, service: str, standalone: bool) -> None:
    app = tmp_path / "app"
    app.mkdir()
    if standalone:
        (app / "server.js").touch()
    if service == "concierge-prebuilt":
        command, port, legacy = list(_CONCIERGE_UI_PREBUILT_COMMAND), "12605", _WEBS["kor-travel-concierge-ui"][1][1:]
    else:
        command, (port, legacy) = _command(service), _WEBS[service]
    process, out, err = _start(command, app, _SECRETS)
    assert process.returncode == 0, err
    calls = [line.split(" ", 3) for line in out.splitlines()]
    if standalone:
        assert [call[1:] for call in calls] == [["0.0.0.0", port, "node server.js"]]
    else:
        assert [call[3] for call in calls] == legacy
    # 마지막 프로세스가 셸을 대신한다(exec). 그래야 컨테이너의 PID 1이 종료 신호를 직접 받는다.
    assert int(calls[-1][0]) == process.pid


def test_the_odroid_weather_patch_carries_the_same_command() -> None:
    patch = (_ROOT / "deploy/web-start/odroid-host-compose.weather.patch").read_text(encoding="utf-8")
    after = [line[1:] for line in patch.splitlines() if line.startswith(("+", " ")) and not line.startswith("+++")]
    applied = yaml.safe_load("\n".join(after[after.index("    init: true"):after.index("    environment:")]))
    removed = "\n".join(line[1:] for line in patch.splitlines() if line.startswith("-") and not line.startswith("---"))
    compose = yaml.safe_load((_ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
    service = compose["services"]["kor-travel-weather-web"]
    assert applied == {key: service[key] for key in ("init", "healthcheck", "command")}
    assert " ".join(yaml.safe_load(removed)) == (
        "npm run start -- --hostname 0.0.0.0 --port ${KOR_TRAVEL_WEATHER_WEB_PORT:-12205}")


def test_concierge_still_refuses_to_start_without_its_secrets(tmp_path: Path) -> None:
    app = tmp_path / "app"
    app.mkdir()
    (app / "server.js").touch()
    process, out, err = _start(_command("kor-travel-concierge-ui"), app, {**_SECRETS, "KTC_UI_SESSION_SECRET": "short"})
    assert (process.returncode, out) == (1, "")
    assert "auth env invalid" in err
