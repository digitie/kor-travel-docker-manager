"""Weather API 생존 점검의 포트·비용·실패 확인 계약."""

from pathlib import Path

import yaml

_COMPOSE = Path(__file__).resolve().parents[2] / "docker-compose.yml"


def _service() -> dict:
    return yaml.safe_load(_COMPOSE.read_text())["services"]["kor-travel-weather-api"]


def test_weather_api_uses_exec_form_curl_without_an_interpreter() -> None:
    """H1: 점검마다 Python을 띄우지 않는다 — 이미지의 curl을 셸 없이(strict 2xx·redirect 비추종·3초)."""
    service = _service()
    test = service["healthcheck"]["test"]
    assert test == [
        "CMD", "curl", "-q", "--silent", "--fail", "--location", "--max-redirs", "0",
        "--max-time", "3", "--max-filesize", "1048576", "--noproxy", "*", "--output", "/dev/null",
        "http://127.0.0.1:${KOR_TRAVEL_WEATHER_API_PORT:-14101}/health",
    ]


def test_weather_api_command_mapping_and_probe_share_the_port_expression() -> None:
    service = _service()
    command = service["command"]
    port = command[command.index("--port") + 1]
    test = service["healthcheck"]["test"]
    assert test[-1] == f"http://127.0.0.1:{port}/health"
    assert service["ports"] == [f"{port}:{port}"]
    # 고정 listen 포트에 probe만 override되는 회귀를 막는다.
    assert port == "${KOR_TRAVEL_WEATHER_API_PORT:-14101}"


def test_weather_api_health_has_startup_margin_and_approved_cadence() -> None:
    health = _service()["healthcheck"]
    test = health["test"]
    http_seconds = float(test[test.index("--max-time") + 1])
    assert http_seconds == 3
    assert health["timeout"] == "12s"  # HTTP 예산을 Docker가 넉넉히 감싼다.
    assert health["interval"] == "90s"
    assert health["retries"] == 4
    assert int(health["interval"][:-1]) * health["retries"] == 360
    assert http_seconds < int(health["timeout"][:-1])
