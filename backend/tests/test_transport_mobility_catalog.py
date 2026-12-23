"""Transport #430·#455·#473 교체 전후의 예약 목록과 발행 조건."""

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


KRIC = "kric_route_collection_job_schedule"
AMENITY = "rail_amenity_collection_job_schedule"


def schedules(names=NAMES):
    return [{"name": name, "scheduleState": {"status": "STOPPED"}} for name in names]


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
        if query == "{version}":
            return {"version": "1.13.35"}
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


def quiet(monkeypatch, before, after, *, kind="schedule"):
    """운영처럼 이동 자료 일곱 건이 이미 있는 목록에서 `after`로 바뀐 것을 교체 뒤 검사로 본다."""
    row = dict(location=core.LOCATION, repository="repo", kind="schedule")
    runtime = {"instigators": [dict(row, name=name, status=status) for name, status in before.items()]}
    repo = dict(name="repo", location={"name": core.LOCATION}, schedules=[], sensors=[])
    for name, status in after.items():
        kind_ = kind if name == KRIC else "schedule"
        repo[kind_ + "s"].append({"name": name, kind_ + "State": {"status": status}})

    def graphql(query, records, config):
        if query == "{version}":
            return {"version": "1.13.35"}
        if "repositoriesOrError" in query:
            return {"repositoriesOrError": {"__typename": "RepositoryConnection", "nodes": [repo]}}
        return {"runsOrError": {"__typename": "Runs", "results": []}}

    monkeypatch.setattr(core, "_graphql", graphql)
    monkeypatch.setattr(core, "_probe", lambda *args: [])
    return lambda post=True: core._quiet(runtime, "new", [], {}, 42, transport_post=post)


LIVE = {"old": "RUNNING", **dict.fromkeys(NAMES, "RUNNING")}
PAUSED = dict.fromkeys(LIVE, "STOPPED")


@pytest.mark.parametrize("name", [KRIC, AMENITY])
def test_single_schedule_may_appear_only_after_the_change(monkeypatch, name):
    check = quiet(monkeypatch, LIVE, {**PAUSED, name: "STOPPED"})
    assert check() == {name}
    with pytest.raises(ServiceReleaseError):  # 교체 전에는 없어야 한다.
        check(post=False)
    assert quiet(monkeypatch, LIVE, PAUSED)() == frozenset()
    # 이동 자료 일곱 건이 아직 없는 목록에서는 두 묶음이 함께 생길 수 있다.
    both = {"old": "STOPPED", **dict.fromkeys(NAMES, "STOPPED"), KRIC: "STOPPED"}
    assert quiet(monkeypatch, {"old": "RUNNING"}, both)() == {KRIC, *NAMES}


def test_rail_amenity_schedule_joins_or_follows_the_kric_route_schedule(monkeypatch):
    # #455가 먼저 배포됐으면 하나만, 함께 배포하면 둘이 생긴다.
    assert quiet(monkeypatch, {**LIVE, KRIC: "RUNNING"}, {**PAUSED, KRIC: "STOPPED", AMENITY: "STOPPED"})() == {AMENITY}
    assert quiet(monkeypatch, LIVE, {**PAUSED, KRIC: "STOPPED", AMENITY: "STOPPED"})() == {KRIC, AMENITY}


@pytest.mark.parametrize(
    ("before", "after", "kind"),
    [
        # 코드 기본값이 RUNNING이면 교체 직후 이 상태다. 조건을 늦추지 않고 거절한다.
        (LIVE, {**PAUSED, KRIC: "RUNNING"}, "schedule"),
        (LIVE, {**PAUSED, KRIC: "STOPPED"}, "sensor"),
        (LIVE, {**PAUSED, KRIC + "_2": "STOPPED"}, "schedule"),
        (LIVE, {**PAUSED, "kric_route_collection_job": "STOPPED"}, "schedule"),
        (LIVE, {**PAUSED, KRIC: "STOPPED", "extra": "STOPPED"}, "schedule"),
        (LIVE, {**PAUSED, KRIC: "STOPPED", "old": "RUNNING"}, "schedule"),
        (LIVE, {**PAUSED, KRIC: "STOPPED", NAMES[0]: "RUNNING"}, "schedule"),
        (LIVE, {KRIC: "STOPPED", **dict.fromkeys(NAMES, "STOPPED")}, "schedule"),
        (LIVE, {"old": "STOPPED", KRIC: "STOPPED"}, "schedule"),
        ({**LIVE, KRIC: "RUNNING"}, PAUSED, "schedule"),
        (LIVE, {**PAUSED, AMENITY: "RUNNING"}, "schedule"),
        ({**LIVE, AMENITY: "RUNNING"}, PAUSED, "schedule"),
        ({"old": "RUNNING"}, {"old": "STOPPED", KRIC: "STOPPED", NAMES[0]: "STOPPED"}, "schedule"),
    ],
    ids=["running", "sensor", "similar", "job-name", "extra", "old-running", "mobility-running",
         "old-removed", "mobility-removed", "kric-removed", "amenity-running", "amenity-removed", "mobility-partial"],
)
def test_kric_route_schedule_scope(monkeypatch, before, after, kind):
    with pytest.raises(ServiceReleaseError, match="instigator"):
        quiet(monkeypatch, before, after, kind=kind)()


@pytest.mark.parametrize(
    ("change", "added"),
    [("stopped", [[KRIC]] * 3), ("running", [[KRIC]] * 3), ("late-group", [NAMES, NAMES, [*NAMES, KRIC]])],
)
def test_kric_route_schedule_publication(core_case, monkeypatch, change, added):
    s = core_case
    graphql = core._graphql
    reads = 0

    def catalog(query, records, config):
        nonlocal reads
        response = graphql(query, records, config)
        if "repositoriesOrError" in response and "start" in s.steps:
            items = schedules(added[min(reads, 2)])
            reads += 1
            if change == "running":
                items[0]["scheduleState"]["status"] = "RUNNING"
            response["repositoriesOrError"]["nodes"][0]["schedules"].extend(items)
        return response

    monkeypatch.setattr(core, "_graphql", catalog)
    result = transport.apply_core(s)
    assert result["success"] is (change == "stopped"), result
    if change != "stopped":
        assert transport.release.read_current_release("transport", root=s.root) == s.current
    if change == "running":
        # start와 첫 검사 사이에 멈출 기회가 없다. 새 일정은 기본값이 STOPPED여야 교체할 수 있다.
        assert reads == 1
