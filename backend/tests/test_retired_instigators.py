"""새 버전이 지운 일정이 교체로 사라지고, 되돌리면 꺼진 채 돌아오는지 본다."""

from __future__ import annotations

import pytest
import test_weather_core_candidate as candidate
from test_forest_added_instigators import check

from kor_travel_docker_manager.services import core_candidate_profile as profiles
from kor_travel_docker_manager.services import service_release_core_candidate as core
from kor_travel_docker_manager.services import service_release_weather_candidate as weather
from kor_travel_docker_manager.services.service_release import ServiceReleaseError

scenario = candidate.scenario
core_case = candidate.core_case
weather_case = candidate.weather_case
NAME = "weather_export_prebuild"
RETIRED, KEPT, OFF = ("schedule", NAME), ("schedule", "collect"), ("schedule", "paused_by_owner")
WITHOUT = {KEPT: "STOPPED", OFF: "STOPPED"}
BEFORE = {**WITHOUT, KEPT: "RUNNING", RETIRED: "STOPPED"}
SWAPPED = {**WITHOUT, RETIRED: "STOPPED"}


def run(monkeypatch, before, after, **options):
    return check(monkeypatch, before, after, **{"location": weather.LOCATION, **options})


def test_only_weather_has_a_retired_schedule():
    assert core._RETIRED == {weather.LOCATION: {RETIRED}}


def test_a_stopped_retired_schedule_may_disappear_stay_or_come_back_stopped(monkeypatch):
    assert run(monkeypatch, BEFORE, WITHOUT) == {NAME}
    assert run(monkeypatch, BEFORE, SWAPPED) == frozenset()
    # 사라진 뒤의 다음 배포와, 이전 이미지로 되돌리는 배포다.
    assert run(monkeypatch, WITHOUT, WITHOUT) == frozenset()
    assert run(monkeypatch, WITHOUT, SWAPPED) == {NAME}


@pytest.mark.parametrize(("before", "after", "options"), [
    ({**BEFORE, RETIRED: "RUNNING"}, WITHOUT, {}),
    (BEFORE, {KEPT: "STOPPED"}, {}),
    (BEFORE, {OFF: "STOPPED"}, {}),
    (BEFORE, {**WITHOUT, KEPT: "RUNNING"}, {}),
    (BEFORE, {**WITHOUT, ("schedule", "extra"): "STOPPED"}, {}),
    ({**WITHOUT, ("sensor", NAME): "STOPPED"}, WITHOUT, {}),
    ({**WITHOUT, ("schedule", NAME + "_2"): "STOPPED"}, WITHOUT, {}),
    (BEFORE, {**WITHOUT, RETIRED: "RUNNING"}, {}),
    (BEFORE, WITHOUT, {"post": False}),
    (WITHOUT, SWAPPED, {"post": False}),
    (BEFORE, WITHOUT, {"location": core.LOCATION}),
    (BEFORE, WITHOUT, {"location": profiles.FOREST.location}),
], ids=["was-running", "unlisted-stopped-too", "unlisted-running-too", "kept-is-running", "extra-added", "other-kind",
        "similar-name", "still-there-running", "before-the-swap", "back-before-the-swap", "transport", "forest"])
def test_anything_else_is_refused(monkeypatch, before, after, options):
    with pytest.raises(ServiceReleaseError, match="instigator"):
        run(monkeypatch, before, after, **options)


def test_the_refusal_names_what_is_gone_new_or_different(monkeypatch):
    with pytest.raises(ServiceReleaseError, match=r"\(없어짐: paused_by_owner; 생김: extra; 상태 다름: collect\)$"):
        run(monkeypatch, BEFORE, {KEPT: "RUNNING", ("schedule", "extra"): "STOPPED"})
    # 앱의 일정과 이름이 같아도 다른 앱의 것임을 알 수 있어야 한다.
    other = {("other.definitions", "repo", "schedule", "collect"): "RUNNING"}
    assert core._difference(other, {}, weather.LOCATION) == "없어짐: other.definitions/collect"


def test_a_retired_schedule_that_comes_back_running_is_named(monkeypatch):
    with pytest.raises(ServiceReleaseError, match=f"{NAME}이 켜진 채 되살아났습니다"):
        run(monkeypatch, WITHOUT, {**WITHOUT, RETIRED: "RUNNING"})


@pytest.fixture
def case(weather_case, monkeypatch):
    """공용 대역은 일정마다 저장소를 하나씩 만든다. 실제처럼 한 위치의 일정을 한 저장소로 모은다."""
    graphql = core._graphql

    def merged(query, records, config):
        response = graphql(query, records, config)
        if "repositoriesOrError" in response:
            nodes = {}
            for node in response["repositoriesOrError"]["nodes"]:
                first = nodes.setdefault((node["location"]["name"], node["name"]), node)
                if first is not node:
                    for kind in ("schedules", "sensors"):
                        first[kind] += node[kind]
            response["repositoriesOrError"]["nodes"] = list(nodes.values())
        return response

    monkeypatch.setattr(core, "_graphql", merged)
    return weather_case


def row(name, status):
    return {"location": weather.LOCATION, "repository": "weather-repo", "kind": "schedule", "name": name, "status": status}


@pytest.mark.parametrize(("name", "status", "published"), [
    (NAME, "STOPPED", True), (NAME, "RUNNING", False), ("paused_by_owner", "STOPPED", False),
])
def test_the_release_is_published_only_when_the_retired_schedule_was_stopped(case, name, status, published):
    s = case
    s.runtime["instigators"].append(row(name, status))
    live = row(name, "STOPPED")
    s.live_instigators.append(live)
    s.hooks["start"] = lambda: s.live_instigators.remove(live)
    result = candidate.apply_weather(s)
    assert result["success"] is published, result
    if published:
        assert (result["instigators_removed"], result["instigators_added"]) == ([NAME], [])
    else:
        assert "instigator" in result["message"] and "instigators_removed" not in result


def test_a_receipt_without_the_live_schedule_is_refused_before_anything_stops(case):
    s = case
    s.live_instigators.append(row(NAME, "STOPPED"))
    with pytest.raises(ServiceReleaseError, match="instigator"):
        candidate.apply_weather(s)
    assert not s.calls


@pytest.mark.parametrize("status", ["STOPPED", "RUNNING"])
def test_going_back_to_the_old_image_needs_the_schedule_stopped(case, status):
    s = case
    s.hooks["start"] = lambda: s.live_instigators.append(row(NAME, status))
    result = candidate.apply_weather(s)
    assert result["success"] is (status == "STOPPED"), result
    if status == "STOPPED":
        assert (result["instigators_removed"], result["instigators_added"]) == ([], [NAME])
    else:
        assert f"{NAME}이 켜진 채 되살아났습니다" in result["message"]
