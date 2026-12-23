"""Forest #36 교체로 새로 생기는 일정·센서만 받는지 본다."""

from __future__ import annotations

import pytest
import test_transport_core_candidate as transport

from kor_travel_docker_manager.services import core_candidate_profile as profiles
from kor_travel_docker_manager.services import service_release_core_candidate as core
from kor_travel_docker_manager.services.service_release import ServiceReleaseError

scenario = transport.scenario
forest_case = transport.forest_case
LOCATION = profiles.FOREST.location
OLD_JOBS = ("recreation_forest_collection_job", "mountain_course_collection_job", "trail_point_collection_job")
#: forest의 backend/tests/test_dagster_definitions.py가 고정한 이름에서 이미 배포한 셋을 뺀 것이다. 한쪽만 바꾸면 배포가 멈춘다.
NEW_JOBS = (
    "arboretum_collection_job", "campground_collection_job", "dulle_trail_collection_job", "forest_welfare_collection_job",
    "geosite_collection_job", "landslide_forecast_collection_job", "mountain_trail_collection_job", "park_trail_collection_job",
    "protected_area_collection_job", "restroom_collection_job", "shelter_collection_job", "visitor_center_collection_job",
)


def names(jobs):
    return {("schedule", f"{job}_schedule"): "STOPPED" for job in jobs} | {
        ("sensor", f"forest_infra_retry_{job}"): "RUNNING" for job in jobs}


BEFORE = {**dict.fromkeys(names(OLD_JOBS), "STOPPED"), ("sensor", "forest_worker_recovery"): "STOPPED",
          ("sensor", "forest_collection_rerun"): "STOPPED"}
NEW = names(NEW_JOBS)
AFTER = {**BEFORE, **NEW}
SCHEDULE, SENSOR = ("schedule", "arboretum_collection_job_schedule"), ("sensor", "forest_infra_retry_arboretum_collection_job")


def check(monkeypatch, before, after, *, location=LOCATION, post=True):
    runtime = {"instigators": [dict(location=location, repository="repo", kind=kind, name=name, status=status)
                               for (kind, name), status in before.items()]}
    repo = {"name": "repo", "location": {"name": location}, **{
        f"{kind}s": [{"name": name, f"{kind}State": {"status": status}} for (item, name), status in after.items() if item == kind]
        for kind in ("schedule", "sensor")}}

    def graphql(query, records, config):
        if query == "{version}":
            return {"version": "1.13.35"}
        if "repositoriesOrError" in query:
            return {"repositoriesOrError": {"__typename": "RepositoryConnection", "nodes": [repo]}}
        return {"runsOrError": {"__typename": "Runs", "results": []}}

    monkeypatch.setattr(core, "_graphql", graphql)
    monkeypatch.setattr(core, "_probe", lambda *args: [])
    return core._quiet(runtime, "new", [], {}, 42, location=location, transport_post=post)


def test_the_twelve_new_jobs_arrive_together(monkeypatch):
    assert len(NEW) == 24
    assert check(monkeypatch, BEFORE, AFTER) == {name for _, name in NEW}
    assert check(monkeypatch, BEFORE, BEFORE) == check(monkeypatch, AFTER, dict.fromkeys(AFTER, "STOPPED")) == frozenset()


@pytest.mark.parametrize("after", [
    {**AFTER, SCHEDULE: "RUNNING"},
    {**AFTER, SENSOR: "STOPPED"},
    {key: value for key, value in AFTER.items() if key != SENSOR},
    {**AFTER, ("schedule", "extra_collection_job_schedule"): "STOPPED"},
    {**AFTER, ("sensor", "forest_collection_rerun"): "RUNNING"},
    {key: value for key, value in AFTER.items() if key != ("sensor", "forest_worker_recovery")},
    {**BEFORE, **{(("sensor" if kind == "schedule" else "schedule"), name): value for (kind, name), value in NEW.items()}},
], ids=["schedule-running", "sensor-stopped", "partial", "extra", "old-running", "old-removed", "kinds-swapped"])
def test_anything_else_is_refused(monkeypatch, after):
    with pytest.raises(ServiceReleaseError, match="instigator"):
        check(monkeypatch, BEFORE, after)


def test_new_names_are_refused_before_the_swap_for_other_apps_and_when_they_disappear(monkeypatch):
    for before, after, options in (
        (BEFORE, AFTER, {"post": False}), (BEFORE, AFTER, {"location": core.LOCATION}), (AFTER, BEFORE, {}),
    ):
        with pytest.raises(ServiceReleaseError, match="instigator"):
            check(monkeypatch, before, after, **options)


@pytest.mark.parametrize("complete", [True, False])
def test_the_release_is_published_only_with_the_whole_group(forest_case, monkeypatch, complete):
    s = forest_case
    graphql = core._graphql

    def catalog(query, records, config):
        response = graphql(query, records, config)
        if "repositoriesOrError" in response and "start" in s.steps:
            node, = [item for item in response["repositoriesOrError"]["nodes"] if item["location"]["name"] == LOCATION]
            for (kind, name), status in list(NEW.items())[0 if complete else 1:]:
                node[f"{kind}s"].append({"name": name, f"{kind}State": {"status": status}})
        return response

    monkeypatch.setattr(core, "_graphql", catalog)
    result = transport.apply_core(s)
    assert result["success"] is complete, result
