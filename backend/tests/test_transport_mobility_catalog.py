"""Transport #430 교체 전후의 예약 목록과 발행 조건."""

from copy import deepcopy

import pytest
import test_transport_core_candidate as transport

from kor_travel_docker_manager.services import service_release_core_candidate as core
from kor_travel_docker_manager.services.service_release import ServiceReleaseError

scenario = transport.scenario
core_case = transport.core_case
NAMES = (
    "mobility_parking_collection_job_schedule",
    "mobility_parking_live_collection_job_schedule",
    "mobility_shelters_collection_job_schedule",
    "mobility_ev_collection_job_schedule",
    "mobility_ferry_collection_job_schedule",
    "mobility_specs_collection_job_schedule",
    "mobility_forecast_collection_job_schedule",
)


def schedules():
    return [{"name": name, "scheduleState": {"status": "STOPPED"}} for name in NAMES]


@pytest.mark.parametrize("change", ["upgrade", "before", "disappear", "late", "worker"])
def test_transport_mobility_publication(core_case, monkeypatch, change):
    s = core_case
    original = deepcopy(s.runtime["instigators"])
    graphql = core._graphql
    reads = 0

    def catalog(query, records, config):
        nonlocal reads
        response = graphql(query, records, config)
        if "repositoriesOrError" in response:
            if "start" in s.steps:
                reads += 1
            if (change == "before" or reads) and not (
                (change == "disappear" and reads == 3) or (change == "late" and reads == 1)
            ):
                response["repositoriesOrError"]["nodes"][0]["schedules"].extend(schedules())
        return response

    monkeypatch.setattr(core, "_graphql", catalog)
    if change == "worker":
        s.hooks["start"] = lambda: s.workers.append(123)
    if change == "before":
        with pytest.raises(ServiceReleaseError, match="instigator"):
            transport.apply_core(s)
        assert "create" not in s.steps
        assert transport.release.read_current_release("transport", root=s.root) == s.current
        return
    result = transport.apply_core(s)
    assert s.runtime["instigators"] == original
    assert result["success"] is (change == "upgrade"), result
    if change == "upgrade":
        assert reads == 3
    else:
        assert transport.release.read_current_release("transport", root=s.root) == s.current


@pytest.mark.parametrize(
    "change",
    [
        "partial",
        "extra",
        "running",
        "duplicate",
        "sensor",
        "rename",
        "foreign",
        "repository",
        "location",
        "weather",
        "overlap",
        "removal",
        "rollback",
    ],
)
def test_transport_catalog_scope(monkeypatch, change):
    location = "kor-travel-weather" if change == "weather" else core.LOCATION
    old = dict(location=location, repository="repo", kind="schedule", name="old", status="RUNNING")
    foreign = dict(old, location="other", kind="sensor")
    runtime = {"instigators": [old, foreign]}
    items = schedules()
    repo = dict(name="repo", location={"name": location}, schedules=items, sensors=[])
    other = dict(
        name="repo",
        location={"name": "other"},
        schedules=[],
        sensors=[dict(name="old", sensorState={"status": "RUNNING"})],
    )
    if change == "partial":
        items.pop()
    elif change == "extra":
        items.append(dict(items[0], name="extra"))
    elif change == "running":
        items[0]["scheduleState"]["status"] = "RUNNING"
    elif change == "duplicate":
        items.append(items[0])
    elif change == "sensor":
        repo["sensors"].append(dict(name=items.pop()["name"], sensorState={"status": "STOPPED"}))
    elif change == "foreign":
        other["sensors"][0]["sensorState"]["status"] = "STOPPED"
    elif change == "repository":
        repo["name"] = "another"
    elif change == "location":
        other["schedules"].append(items.pop())
    elif change == "overlap":
        runtime["instigators"].append(dict(old, name=NAMES[0], status="STOPPED"))
    elif change == "removal":
        runtime["instigators"].extend(dict(old, name=n, status="STOPPED") for n in NAMES)
        items.clear()
    elif change == "rollback":
        items.clear()
    items.append(
        dict(name="renamed" if change == "rename" else "old", scheduleState={"status": "STOPPED"})
    )

    def graphql(query, records, config):
        if "repositoriesOrError" in query:
            return {
                "repositoriesOrError": {
                    "__typename": "RepositoryConnection",
                    "nodes": [repo, other],
                }
            }
        return {"runsOrError": {"__typename": "Runs", "results": []}}

    monkeypatch.setattr(core, "_graphql", graphql)
    monkeypatch.setattr(core, "_probe", lambda *args: [])
    if change == "rollback":
        core._quiet(runtime, "restored", [], {}, 42)
    else:
        with pytest.raises(ServiceReleaseError):
            core._quiet(runtime, "new", [], {}, 42, location=location, transport_post=True)
