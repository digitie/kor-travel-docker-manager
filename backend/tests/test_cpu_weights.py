"""CPU 비중·상한 정책(`docs/cpu-weights.md`) — 공용 plane이 batch code-server에 밀리지 않는다.

2026-12-03 odroid(4코어) 96.5% 포화. 규칙: plane(daemon·webserver)은 2048, batch code-server는 기본 비중(1024) 이하이고
compose가 CPU 상한을 둔 code-server는 그 상한이 호스트 코어 수(4)보다 작다. weather code-server에는 상한을 두지 않는다.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import yaml

from kor_travel_docker_manager.services._common.yaml_strict import (
    load_yaml_rejecting_duplicate_keys,
)
from kor_travel_docker_manager.services.runtime_topology import derive_shared_dagster_plane

ROOT = Path(__file__).resolve().parents[2]
_DEFAULT_SHARES = 1024
_PLANE_SHARES = 2048
#: odroid·n150 둘 다 4코어다. 상한이 이 값 이상이면 상한이 아니다.
_HOST_CORES = 4


def _compose() -> dict[str, Any]:
    return load_yaml_rejecting_duplicate_keys((ROOT / "docker-compose.yml").read_text(encoding="utf-8"))


def _plane_services(compose: dict[str, Any]) -> set[str]:
    rendered = re.sub(r"\$\{[A-Z0-9_]+:-([^${}]*)\}", r"\1", yaml.safe_dump(compose))
    return set(derive_shared_dagster_plane(yaml.safe_load(rendered)).services)


def _code_servers(services: dict[str, Any]) -> list[str]:
    return sorted(name for name in services if name.endswith("-code-server"))


def test_shared_plane_outranks_batch_code_servers():
    services = _compose()["services"]
    plane = _plane_services(_compose())
    assert {"kor-travel-dagster-daemon", "kor-travel-dagster-webserver"} <= plane
    for name in ("kor-travel-dagster-daemon", "kor-travel-dagster-webserver"):
        assert services[name]["cpu_shares"] == _PLANE_SHARES, name
        # plane은 상한을 두지 않는다 — tick·StartRun이 스스로 throttle되면 안 된다.
        assert "cpus" not in services[name], name


def test_no_code_server_outweighs_the_default():
    services = _compose()["services"]
    names = _code_servers(services)
    assert "kor-travel-weather-dagster-code-server" in names
    for name in names:
        assert int(services[name].get("cpu_shares", _DEFAULT_SHARES)) <= _DEFAULT_SHARES, name


def test_weather_code_server_has_default_weight_and_no_cap():
    # 상한을 두지 않는다 — weather batch는 I/O·DB 대기 위주라 상한은 CPU를 아끼지 못하고 run이 슬롯을 더 오래
    # 쥐어 5분 특보의 큐 대기만 키운다(2026-12-03 odroid 실측, docs/cpu-weights.md).
    service = _compose()["services"]["kor-travel-weather-dagster-code-server"]
    assert "cpu_shares" not in service
    assert "cpus" not in service


def test_code_server_caps_leave_headroom():
    services = _compose()["services"]
    for name in _code_servers(services):
        if "cpus" in services[name]:
            assert 0 < float(services[name]["cpus"]) < _HOST_CORES, name
