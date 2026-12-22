"""두 소비처가 사라진 Map 전용 Valkey는 배포·재구축에서 다시 시작하지 않는다."""

from pathlib import Path

from kor_travel_docker_manager.services import plane_watchdog
from kor_travel_docker_manager.services._common.yaml_strict import (
    load_yaml_rejecting_duplicate_keys,
)
from kor_travel_docker_manager.services.runtime_topology import (
    derive_pinned_infrastructure,
    runtime_topology,
)

_ROOT = Path(__file__).resolve().parents[2]
_SERVICE = "kor-travel-map-valkey"


def test_no_map_valkey_or_retired_consumers() -> None:
    for path in ["docker-compose.yml", ".env.example", "config/docker-targets.yml"]:
        text = (_ROOT / path).read_text(encoding="utf-8")
        for retired in (
            _SERVICE,
            "KOR_TRAVEL_MAP_VALKEY_",
            "KOR_TRAVEL_MAP_KOR_TRAVEL_WEATHER_",
            "KOR_TRAVEL_MAP_KOR_TRAVEL_TRANSPORT_",
        ):
            assert retired not in text, (path, retired)


def test_no_implicit_infrastructure_after_retirement() -> None:
    targets = load_yaml_rejecting_duplicate_keys(
        (_ROOT / "config/docker-targets.yml").read_text(encoding="utf-8")
    )
    topology = runtime_topology()
    excluded = (
        *topology.runtime_services,
        *(name for family in topology.families.values() for name in family.names),
    )
    assert derive_pinned_infrastructure(targets, excluded=excluded) == ()
    # 옛 registry의 선언이 남아 있으면 파생은 여전히 그것을 잡아야 한다.
    targets["targets"]["map"]["runtime_services"].append(_SERVICE)
    assert derive_pinned_infrastructure(targets, excluded=excluded) == (_SERVICE,)


def test_a_leftover_container_is_neither_watched_nor_restarted() -> None:
    """새 Manager를 설치한 뒤에도 옛 컨테이너가 잠시 남는다(docs/prod-deployment.md). 경보와 자동 재시작의 대상이 아니다."""

    config = plane_watchdog.load_config(_ROOT / "config" / "plane-watchdog.yml")
    assert not any("valkey" in rule for rule in config.rules)
    targets = load_yaml_rejecting_duplicate_keys(
        (_ROOT / "config/docker-targets.yml").read_text(encoding="utf-8")
    )
    assert all(spec["name"] != _SERVICE and spec.get("role") != "map-valkey" for spec in targets["containers"].values())
    for rules in (_ROOT / "config" / "prometheus" / "rules").glob("*.yml"):
        assert _SERVICE not in rules.read_text(encoding="utf-8")
