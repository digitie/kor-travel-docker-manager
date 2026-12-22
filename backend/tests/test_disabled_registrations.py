"""꺼 둔 등록(`disabled_registrations`) — 지금은 아무 영향이 없고, 켜면 맞물린다."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml

from kor_travel_docker_manager.services import (
    core_candidate_profile,
    ops_console,
    registry,
    standalone_backup,
)
from kor_travel_docker_manager.services import persistent_dagster_state as dagster_state
from kor_travel_docker_manager.services.registry import TargetsConfigError, with_registrations

_REPO = Path(__file__).resolve().parents[2]
_BAND = range(12400, 12500)


def _document() -> dict[str, Any]:
    return yaml.safe_load((_REPO / "config" / "docker-targets.yml").read_text(encoding="utf-8"))


def _disabled() -> dict[str, Any]:
    return _document()[registry.DISABLED_REGISTRATIONS]


def _ports(config: dict[str, Any], target: str) -> set[int]:
    return {int(port.split(":")[0]) for container in config["targets"][target]["containers"]
            for port in config["containers"][container]["expected_ports"]}


def test_each_registration_and_all_together_are_valid() -> None:
    document = _document()
    before = yaml.safe_dump(document, sort_keys=True)
    for name in _disabled():
        with_registrations(document, name)
    merged = with_registrations(document, *_disabled())
    assert merged[registry.DISABLED_REGISTRATIONS] == {}
    assert yaml.safe_dump(document, sort_keys=True) == before


def test_disabled_names_reach_no_active_surface() -> None:
    config = registry.load_targets_config()
    names = set(_disabled())
    assert not names & {*config["targets"], *config["dependency_order"], *config["service_releases"],
                        *config["dagster_compute_log_retention"]}
    assert not names & set(standalone_backup.BACKUP_ROLES)
    assert not names & {item.app for item in ops_console.apps(config)}
    for path in ("config/dagster-shared/workspace.n150.yaml", "config/dagster-shared/workspace.odroid.yaml",
                 "config/dagster-shared/dagster.yaml", "config/prometheus/prometheus.yml",
                 "config/plane-watchdog.yml"):
        assert "forest" not in (_REPO / path).read_text(encoding="utf-8"), path


def test_the_loader_ignores_a_broken_disabled_block() -> None:
    """꺼 둔 앱의 오타가 운영 중인 앱의 명령을 멈추지 않는다. 고르면 그때 거부한다."""

    document = _document()
    document[registry.DISABLED_REGISTRATIONS] = {"broken": {"targets": {"broken": {}}}}
    registry._validate_targets_config(document, label="targets")
    with pytest.raises(TargetsConfigError):
        with_registrations(document, "broken")


@pytest.mark.parametrize(("block", "message"), [
    ({"target": {}}, "unknown keys"),
    ({"targets": {"map": {}}}, "new names"),
    ({"dependency_order": ["map"]}, "new names"),
])
def test_a_registration_cannot_replace_an_active_entry(block: dict[str, Any], message: str) -> None:
    document = _document()
    document[registry.DISABLED_REGISTRATIONS] = {"x": block}
    with pytest.raises(TargetsConfigError, match=message):
        with_registrations(document, "x")
    with pytest.raises(TargetsConfigError, match="no such"):
        with_registrations(document, "missing")


def test_forest_uses_its_own_port_band() -> None:
    merged = with_registrations(_document(), *_disabled())
    bands = {name: spec.get("port_band") for name, spec in merged["targets"].items()}
    assert bands["prom"] == "12100-12199"
    assert {name for name, band in bands.items() if band == "12400-12499"} == {"forest", "forest-public"}
    external = merged["targets"]["forest"]["dagster"]["external"]
    ports = [*_ports(merged, "forest"), *_ports(merged, "forest-public"), external["port"]]
    assert sorted(ports) == [12402, 12406, 12407, 12408]
    others = {port for name in merged["targets"] if not name.startswith("forest")
              and not merged["targets"][name].get("include") for port in _ports(merged, name)}
    assert not others & set(_BAND)


def test_forest_matches_the_deploy_profile_and_state_volume() -> None:
    merged = with_registrations(_document(), "forest")
    profile = core_candidate_profile.FOREST
    target = merged["targets"]["forest"]
    assert registry.target_hosts("forest", merged) == {"n150"}
    assert target["external_project"]["project"] == profile.project
    assert target["dagster"]["external"]["location_name"] == profile.location
    groups = merged["service_releases"]["forest"]["groups"]
    assert set(groups["core"]["runtime_services"]) == set(profile.runtime)
    admin = target["ui_candidate"]["components"]["admin"]["runtime"]
    assert admin in groups["admin"]["runtime_services"]
    assert dagster_state.policy_for("forest", "dagster-code-server") is not None
    assert "frontend" not in {name for group in groups.values() for name in group["runtime_services"]}


def test_forest_run_limits_stay_below_the_shared_plane() -> None:
    limits = _disabled()["forest"][registry.REGISTRATION_DAGSTER_LIMITS]
    instance = yaml.safe_load((_REPO / "config/dagster-shared/dagster.yaml").read_text(encoding="utf-8"))
    queue = instance["concurrency"]["runs"]
    by_key = {(item["key"], item["value"]): item["limit"] for item in limits}
    location = by_key.pop(("dagster/code_location", "kor-travel-forest"))
    assert location < queue["max_concurrent_runs"]
    assert by_key == {("kortravelforest/run_group", "realtime"): 1, ("kortravelforest/run_group", "reference"): 1}
    active = {(item["key"], str(item.get("value"))) for item in queue["tag_concurrency_limits"]}
    assert not active & {(item["key"], item["value"]) for item in limits}


def test_forest_console_and_backup_name_the_same_database() -> None:
    merged = with_registrations(_document(), "forest")
    (console,) = [item for item in ops_console.apps(merged) if item.app == "forest"]
    compose = yaml.safe_load((_REPO / "docker-compose.yml").read_text(encoding="utf-8"))
    init = compose["services"]["kor-travel-shared-db-init-forest"]
    assert standalone_backup._ROLE_CONFIG["forest"][2] == console.database == init["environment"]["APP_DB"]
    assert list(console.runtime_roles) == [init["environment"]["OWNER_ROLE"]]


def test_prepared_backup_roles_are_exactly_the_disabled_registrations() -> None:
    """켤 때 `BACKUP_ROLES`를 빠뜨리면 여기서 떨어진다."""

    prepared = set(standalone_backup._ROLE_CONFIG) - set(standalone_backup.BACKUP_ROLES)
    assert prepared == {name for name in _disabled() if "ops_console" in _disabled()[name]["targets"][name]}


def test_the_db_one_shot_needs_no_secret_from_other_commands() -> None:
    """등록 전 root `.env`에는 forest 값이 없다. compose가 요구하면 모든 명령이 멈춘다."""

    text = (_REPO / "docker-compose.yml").read_text(encoding="utf-8")
    init = yaml.safe_load(text)["services"]["kor-travel-shared-db-init-forest"]
    assert init["profiles"] == ["forest-init"]
    assert "${KOR_TRAVEL_FOREST_SHARED_APP_PASSWORD" not in text
    assert "${KOR_TRAVEL_FOREST_RUSTFS_BUCKET:-}" in text
