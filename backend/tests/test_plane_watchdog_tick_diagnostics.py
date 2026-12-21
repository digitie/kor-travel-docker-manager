"""평가 상태만 Common에 전달하고 위치·활성·통지 정책은 Manager에서 유지한다."""

from dataclasses import replace
from pathlib import Path

import pytest
import yaml

from kor_travel_docker_manager.services import plane_watchdog as wd
from kor_travel_docker_manager.services.plane_watchdog_probe import Instigator

NOW = 1800000000.0
RULE = {"count": 3, "severity": "critical"}


def _item(*statuses: str) -> Instigator:
    return Instigator(
        selector="sel", type="SENSOR", status="RUNNING", name="check", location="one",
        cron=None, min_interval=60, last_tick=NOW,
        recent_ticks=tuple((NOW - i, status, "OSError: hidden") for i, status in enumerate(statuses)),
    )


@pytest.mark.parametrize("middle", ["SKIPPED", "STARTED", "SUCCESS", "UNKNOWN", ""])
def test_non_failure_breaks_the_latest_window(middle: str) -> None:
    item = _item("FAILURE", middle, "FAILURE", "FAILURE", "FAILURE")
    assert wd.evaluate_tick_failures([item], NOW, RULE, 24) == []


def test_incomplete_histories_are_not_pooled_across_selectors() -> None:
    item = _item("FAILURE", "FAILURE")
    other = replace(item, selector="second", type="SCHEDULE")
    assert wd.evaluate_tick_failures([item, other, _item()], NOW, RULE, 24) == []


def test_recent_stopped_items_and_location_boundaries() -> None:
    item = _item("FAILURE", "FAILURE", "FAILURE", "SUCCESS")
    recent = replace(item, status="STOPPED", last_tick=NOW - 86400)
    old = replace(recent, selector="old", name="old", last_tick=NOW - 86401)
    other = replace(item, selector="other", location="two")
    empty = replace(item, selector="none", location="")
    found = wd.evaluate_tick_failures([other, recent, old, empty], NOW, RULE, 24)
    assert [entry.subject for entry in found] == ["one", "two"]
    for entry in found:
        assert entry.rule == "tick_failures" and entry.severity == "critical"
        assert entry.evidence["instigators"] == ["check"]
        assert entry.evidence["common_error"] == "OSError"
        assert "hidden" not in entry.detail


def test_only_statuses_reach_common_and_unknown_never_alerts(monkeypatch) -> None:
    seen = []

    def unknown(statuses, *, count):
        seen.append((list(statuses), count))
        return None

    monkeypatch.setattr(wd, "has_tick_failure_streak", unknown)
    item = _item("FAILURE", "FAILURE", "FAILURE")
    assert wd.evaluate_tick_failures([item], NOW, RULE, 24) == []
    assert seen == [(["FAILURE"] * 3, 3)]


def test_zero_window_is_rejected_before_evaluation() -> None:
    path = Path(__file__).resolve().parents[2] / "config" / "plane-watchdog.yml"
    document = yaml.safe_load(path.read_text(encoding="utf-8"))
    document["rules"]["tick_failures"]["count"] = 0
    with pytest.raises(wd.ConfigError, match=r"rules[.]tick_failures[.]count"):
        wd.parse_config(document)
