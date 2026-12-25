"""승인된 배포 health 간격만 고정하고 Weather를 다시3배로 늘리지 않는다."""

import subprocess
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

from kor_travel_docker_manager.services._common.yaml_strict import (
    load_yaml_rejecting_duplicate_keys,
)

_ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize(
    ("service_name", "interval"),
    [
        ("kor-travel-geo-api", "30s"),
        ("kor-travel-geo-dagster-code-server", "90s"),
        ("kor-travel-geo-ui", "30s"),
        ("kor-travel-weather-api", "90s"),
        ("kor-travel-weather-dagster-code-server", "90s"),
        ("kor-travel-dagster-webserver", "90s"),
        ("kor-travel-shared-postgres", "30s"),
        ("rustfs", "30s"),
        # 2026-12-03 호스트 fork 감축(n150 Manager 자신의 상주 probe).
        ("kor-travel-concierge-api", "30s"),
        ("cadvisor", "30s"),
        ("kor-travel-map-api", "30s"),
        ("kor-travel-map-ui", "30s"),
        ("kor-travel-concierge-ui", "30s"),
        ("kor-travel-weather-web", "90s"),
    ],
)
def test_approved_health_intervals(service_name: str, interval: str) -> None:
    """기존 서비스 키를 검사하므로 운영 별칭으로 새 서비스를 만들지 않는다."""
    services = load_yaml_rejecting_duplicate_keys(
        (_ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    )["services"]
    assert services[service_name]["healthcheck"]["interval"] == interval


def test_no_always_on_probe_runs_more_often_than_every_30_seconds() -> None:
    """기동 창은 `start_interval`이 빠르게 덮는다 — 상주 간격은 30초 이상(호스트 fork 감축, 2026-12-03)."""
    services = load_yaml_rejecting_duplicate_keys(
        (_ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    )["services"]
    seconds = {"s": 1, "m": 60}
    too_fast = []
    for name, service in services.items():
        healthcheck = service.get("healthcheck") or {}
        interval = healthcheck.get("interval")
        if not interval or "profiles" in service:  # legacy profile은 기본 기동에서 돌지 않는다
            continue
        value = int(interval[:-1]) * seconds[interval[-1]]
        if value < 30:
            too_fast.append(f"{name}={interval}")
    assert too_fast == []


_CURL = [
    "CMD", "curl", "-q", "--silent", "--fail", "--location", "--max-redirs", "0", "--max-time",
]
_CURL_TAIL = ["--max-filesize", "1048576", "--noproxy", "*", "--output", "/dev/null"]


@pytest.mark.parametrize(
    ("service_name", "seconds", "url"),
    [
        ("kor-travel-geo-api", "4", "http://127.0.0.1:${KOR_TRAVEL_GEO_API_CONTAINER_PORT:-12501}/v1/healthz"),
        ("kor-travel-geo-ui", "4", "http://127.0.0.1:${KOR_TRAVEL_GEO_UI_CONTAINER_PORT:-12505}/login"),
        ("kor-travel-concierge-api", "2", "http://127.0.0.1:${KOR_TRAVEL_CONCIERGE_API_PORT:-12601}/health"),
        ("kor-travel-concierge-mcp", "2", "http://127.0.0.1:${KOR_TRAVEL_CONCIERGE_MCP_PORT:-12602}/health"),
        ("kor-travel-map-api", "4", "http://127.0.0.1:${KOR_TRAVEL_MAP_API_CONTAINER_PORT:-12701}/health"),
        ("kor-travel-map-ui", "4", "http://127.0.0.1:${KOR_TRAVEL_MAP_UI_CONTAINER_PORT:-12705}/login"),
        ("pinvi-api", "4", "http://127.0.0.1:${PINVI_API_PORT:-12801}/health"),
        ("kor-travel-weather-api", "3", "http://127.0.0.1:${KOR_TRAVEL_WEATHER_API_PORT:-14101}/health"),
        ("kor-travel-weather-web", "4", "http://127.0.0.1:${KOR_TRAVEL_WEATHER_WEB_PORT:-12205}/login"),
    ],
)
def test_http_probes_are_exec_form_curl_and_apps_run_under_init(service_name: str, seconds: str, url: str) -> None:
    """H1: 점검마다 Python/Node/셸을 띄우지 않는다 — curl exec(strict 2xx·redirect 비추종·1MiB(Content-Length 있을 때)·시간 상한)·init."""
    service = load_yaml_rejecting_duplicate_keys(
        (_ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    )["services"][service_name]
    assert service["healthcheck"]["test"] == [*_CURL, seconds, *_CURL_TAIL, url]
    timeout = int(service["healthcheck"]["timeout"][:-1])
    assert int(seconds) < timeout
    assert service["init"] is True


@pytest.mark.parametrize(("answer", "code"), [(200, 0), (404, 22), (503, 22), ("refused", 7), ("silent", 28)])
def test_mcp_probe_accepts_only_a_healthy_answer(answer: int | str, code: int) -> None:
    """200번대만 정상이다. 오류로 답하거나, 연결을 거부하거나, 연결만 받고 답하지 않으면 비정상이다. 실제 curl로 확인한다."""
    service = load_yaml_rejecting_duplicate_keys((_ROOT / "docker-compose.yml").read_text(encoding="utf-8"))["services"]["kor-travel-concierge-mcp"]
    kind, *command, url = service["healthcheck"]["test"]
    assert kind == "CMD" and command[0] == "curl" and service["init"] is True
    assert url == "http://127.0.0.1:" + service["environment"]["MCP_PORT"] + "/health"

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            self.send_response(int(answer))
            self.end_headers()

        def log_message(self, *_: object) -> None:
            pass

    with HTTPServer(("127.0.0.1", 0), Handler, bind_and_activate=False) as server:
        server.server_bind()
        address = f"http://127.0.0.1:{server.server_port}/health"
        if answer != "refused":  # refused는 포트를 쥔 채 listen하지 않는다. 닫으면 다른 프로세스가 그 포트를 쓸 수 있다
            server.server_activate()
        if isinstance(answer, int):  # silent는 listen만 하고 요청을 읽지 않는다
            threading.Thread(target=server.handle_request, daemon=True).start()
        assert subprocess.run([*command, address], check=False, timeout=10).returncode == code


@pytest.mark.parametrize(("service_name", "url"), [
    ("pinvi-web", "http://127.0.0.1:${PINVI_WEB_PORT:-12805}/"),
    ("kor-travel-concierge-ui", "http://127.0.0.1:${KOR_TRAVEL_CONCIERGE_UI_PORT:-12605}/login"),
])
def test_web_probe_is_transitional_curl_or_node_until_the_curl_image_rolls(service_name: str, url: str) -> None:
    """H1 리뷰 P1(배포 순서 교착): n150의 지금 pinvi-web 이미지엔 curl이 없고, curl 이미지는 compose healthcheck이
    없으면 자기 HEALTHCHECK(포트 3000)으로 unhealthy다. concierge-ui의 지금 이미지에도 curl이 없다. 그래서 두 웹은 curl이 있으면 curl, 없으면 Node fetch다
    — 어느 쪽을 먼저 배포해도 healthy. 두 갈래 모두 같은 포트·strict 2xx·redirect 비추종·4초 상한이다."""
    service = load_yaml_rejecting_duplicate_keys(
        (_ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    )["services"][service_name]
    test = service["healthcheck"]["test"]
    assert test[0] == "CMD-SHELL" and len(test) == 2
    script = test[1]
    assert script.startswith("if command -v curl >/dev/null 2>&1; then exec curl ")
    curl_branch, node_branch = script.split("; else ", 1)
    assert " ".join([*_CURL[1:], "4", *_CURL_TAIL]).replace("*", "'*'") + f" {url}" in curl_branch
    assert node_branch.startswith('exec node -e "fetch(' + "'" + url + "', {redirect: 'manual',")
    assert "AbortSignal.timeout(4000)" in node_branch and node_branch.endswith('; fi')
    assert int(service["healthcheck"]["timeout"][:-1]) > 4
    assert service["init"] is True
