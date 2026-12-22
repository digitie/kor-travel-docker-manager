"""꺼 둔 등록(`disabled_registrations`) — 켜기 전에는 아무 영향이 없다. 지금은 비어 있다."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml

from kor_travel_docker_manager.services import ops_console, registry, standalone_backup
from kor_travel_docker_manager.services.registry import TargetsConfigError, with_registrations

_REPO = Path(__file__).resolve().parents[2]


def _document() -> dict[str, Any]:
    return yaml.safe_load((_REPO / "config" / "docker-targets.yml").read_text(encoding="utf-8"))


def _disabled() -> dict[str, Any]:
    return _document()[registry.DISABLED_REGISTRATIONS] or {}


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
        text = (_REPO / path).read_text(encoding="utf-8")
        assert not [name for name in names if name in text], path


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


def test_a_registration_moves_into_the_active_sections() -> None:
    document = _document()
    target = document["targets"].pop("fuel")
    document["dependency_order"].remove("fuel")
    document[registry.DISABLED_REGISTRATIONS] = {"fuel": {"targets": {"fuel": target}, "dependency_order": ["fuel"]}}
    merged = with_registrations(document, "fuel")
    assert merged["targets"]["fuel"] == target
    assert merged["dependency_order"][-1] == "fuel"
    assert merged[registry.DISABLED_REGISTRATIONS] == {}


def test_prepared_backup_roles_are_exactly_the_disabled_registrations() -> None:
    """켤 때 `BACKUP_ROLES`를 빠뜨리면 여기서 떨어진다."""

    prepared = set(standalone_backup._ROLE_CONFIG) - set(standalone_backup.BACKUP_ROLES)
    assert prepared == {name for name, block in _disabled().items() if "ops_console" in block["targets"][name]}
