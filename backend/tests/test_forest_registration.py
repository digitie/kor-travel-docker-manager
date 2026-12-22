"""forest 등록(docs/forest-onboarding.md)이 배포 프로필·포트·DB·공용 Dagster와 맞물리는지 본다."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from kor_travel_docker_manager.services import (
    core_candidate_profile,
    ops_console,
    registry,
    standalone_backup,
)
from kor_travel_docker_manager.services import persistent_dagster_state as dagster_state

_REPO = Path(__file__).resolve().parents[2]
_BAND = range(12400, 12500)


def _ports(config: dict[str, Any], target: str) -> set[int]:
    return {int(port.split(":")[0]) for container in config["targets"][target]["containers"]
            for port in config["containers"][container]["expected_ports"]}


def test_forest_uses_its_own_port_band() -> None:
    config = registry.load_targets_config()
    bands = {name: spec.get("port_band") for name, spec in config["targets"].items()}
    assert bands["prom"] == "12100-12199"
    assert {name for name, band in bands.items() if band == "12400-12499"} == {"forest"}
    external = config["targets"]["forest"]["dagster"]["external"]
    ports = [*_ports(config, "forest"), external["port"]]
    assert sorted(ports) == [12402, 12406]
    others = {port for name in config["targets"] if not name.startswith("forest")
              and not config["targets"][name].get("include") for port in _ports(config, name)}
    assert not others & set(_BAND)


def test_forest_matches_the_deploy_profile_and_state_volume() -> None:
    config = registry.load_targets_config()
    profile = core_candidate_profile.FOREST
    target = config["targets"]["forest"]
    assert registry.target_hosts("forest", config) == {"n150"}
    assert target["external_project"]["project"] == profile.project
    assert target["dagster"]["external"]["location_name"] == profile.location
    groups = config["service_releases"]["forest"]["groups"]
    assert set(groups["core"]["runtime_services"]) == set(profile.runtime)
    admin = target["ui_candidate"]["components"]["admin"]["runtime"]
    assert admin in groups["admin"]["runtime_services"]
    assert dagster_state.policy_for("forest", "dagster-code-server") is not None
    assert "frontend" not in {name for group in groups.values() for name in group["runtime_services"]}


def test_forest_runs_one_at_a_time_on_the_shared_plane() -> None:
    instance = yaml.safe_load((_REPO / "config/dagster-shared/dagster.yaml").read_text(encoding="utf-8"))
    limits = instance["concurrency"]["runs"]["tag_concurrency_limits"]
    assert [item["limit"] for item in limits if item.get("value") == "kor-travel-forest"] == [1]
    # 위치 상한이 1이라 실행 묶음 상한은 없다. 위치 상한을 올리면 `reference` 묶음의 1을 함께 넣는다.
    assert not [item for item in limits if item["key"].startswith("kortravelforest/")]


def test_forest_console_and_backup_name_the_same_database() -> None:
    config = registry.load_targets_config()
    (console,) = [item for item in ops_console.apps(config) if item.app == "forest"]
    compose = yaml.safe_load((_REPO / "docker-compose.yml").read_text(encoding="utf-8"))
    init = compose["services"]["kor-travel-shared-db-init-forest"]
    assert standalone_backup._ROLE_CONFIG["forest"][2] == console.database == init["environment"]["APP_DB"]
    assert list(console.runtime_roles) == [init["environment"]["OWNER_ROLE"]]


def test_the_db_one_shot_needs_no_secret_from_other_commands() -> None:
    """등록 전 root `.env`에는 forest 값이 없다. compose가 요구하면 모든 명령이 멈춘다."""

    text = (_REPO / "docker-compose.yml").read_text(encoding="utf-8")
    init = yaml.safe_load(text)["services"]["kor-travel-shared-db-init-forest"]
    assert init["profiles"] == ["forest-init"]
    assert "${KOR_TRAVEL_FOREST_" not in text
