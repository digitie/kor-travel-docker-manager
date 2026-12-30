"""Transport T-482b 교체 전 정지부터 발행 후 복원 인계까지의 양방향 검증."""

from copy import deepcopy

import pytest
import test_transport_core_candidate as transport

from kor_travel_docker_manager.services import service_release_core_candidate as core
from kor_travel_docker_manager.services.service_release import ServiceReleaseError

scenario = transport.scenario
core_case = transport.core_case
volume_case = transport.volume_case

JOBS = ("realtime_collection_job", "rest_area_reference_collection_job", "rest_area_food_collection_job")
SPLIT = tuple(f"transport_infra_retry_{job}" for job in JOBS)
MERGED = ("transport_infra_retry",)


def prepare(s, monkeypatch, before, after, status, *, default="STOPPED"):
    """가짜 승인 소스와 공용 GraphQL. 멈추기 전 receipt와 지금 보이는 상태를 분리한다."""
    template = dict(s.runtime["instigators"][0], kind="sensor")
    s.runtime["instigators"].extend(dict(template, name=name, status=status) for name in before)
    s.sensors = dict.fromkeys(before, "STOPPED")
    s.hooks["start"] = lambda: setattr(s, "sensors", dict.fromkeys(after, "STOPPED"))
    git = core._git

    def source(path, *args):
        if args != ("show", s.sha + ":backend/app/dagster/definitions.py"):
            return git(path, *args)
        option = f"default_status=DefaultSensorStatus.{default}," if default else ""
        if after == MERGED:
            return f'infrastructure_retry_sensor_for_jobs(name="transport_infra_retry", {option})'
        return f'infrastructure_retry_sensor(name=f"transport_infra_retry_{{retry_job.name}}", {option})'

    graphql = core._graphql
    s.post_reads = 0

    def catalog(query, records, config):
        result = graphql(query, records, config)
        if "repositoriesOrError" in result:
            own, other = result["repositoriesOrError"]["nodes"]
            if before != after:
                assert "defaultStatus targets{pipelineName}" in query
            for name, current in s.sensors.items():
                jobs = JOBS if name in MERGED else [name.removeprefix("transport_infra_retry_")]
                own["sensors"].append(dict(
                    name=name, sensorState={"status": current}, targets=[{"pipelineName": job} for job in jobs],
                    defaultStatus=default if "start" in s.steps else "RUNNING",
                ))
            if "start" in s.steps:
                s.post_reads += 1
                if hook := s.hooks.get("catalog"):
                    hook(own, other)
        return result

    monkeypatch.setattr(core, "_git", source)
    monkeypatch.setattr(core, "_graphql", catalog)


@pytest.mark.parametrize(("before", "after"), [(SPLIT, MERGED), (MERGED, SPLIT)])
@pytest.mark.parametrize("status", ["RUNNING", "STOPPED"])
def test_transport_retry_publication(core_case, monkeypatch, before, after, status):
    s = core_case
    prepare(s, monkeypatch, before, after, status)
    original = deepcopy(s.runtime)
    plan = transport.apply_core(s, execute=False)
    assert plan["success"] and not s.calls
    result = transport.apply_core(s)
    assert result["success"], result
    assert s.runtime == original
    assert s.post_reads == 3
    assert s.sensors == dict.fromkeys(after, "STOPPED")
    assert result["instigators_removed"] == sorted(before)
    assert result["instigators_added"] == sorted(after)
    assert result["scheduler_resume_required"]
    assert result["transport_retry_restore"] == dict.fromkeys(after, status)
    assert transport.release.read_current_release("transport", root=s.root) == result["current"]


@pytest.mark.parametrize("change", ["mixed", "partial", "overlap", "running", "default", "implicit", "worker"])
def test_refuse_before_snapshot(core_case, monkeypatch, change):
    s = core_case
    before = {"partial": SPLIT[:2], "overlap": SPLIT + MERGED}.get(change, SPLIT)
    default = {"default": "RUNNING", "implicit": None}.get(change, "STOPPED")
    prepare(s, monkeypatch, before, MERGED, "RUNNING", default=default)
    if change == "mixed":
        s.runtime["instigators"][-1]["status"] = "STOPPED"
    elif change == "running":
        s.sensors[SPLIT[0]] = "RUNNING"
    elif change == "worker":
        s.workers.append(1)
    for execute in (False, True):
        with pytest.raises(ServiceReleaseError):
            transport.apply_core(s, execute=execute)
    assert "snapshot" not in s.steps and not s.calls
    assert transport.release.read_current_release("transport", root=s.root) == s.current


@pytest.mark.parametrize("change", [
    "partial", "overlap", "running", "wrong-name", "kind", "repository", "unrelated",
    "allowed-schedule", "foreign", "duplicate", "target", "worker", "run", "late", "default",
])
def test_refuse_changed_catalog_or_activity(core_case, monkeypatch, change):
    s = core_case
    prepare(s, monkeypatch, MERGED, SPLIT, "RUNNING")

    def drift(own, other):
        sensors = own["sensors"]
        if change == "partial":
            sensors.pop()
        elif change == "overlap":
            sensors.append(dict(name=MERGED[0], sensorState={"status": "STOPPED"}))
        elif change == "running" or (change == "late" and s.post_reads == 3):
            sensors[0]["sensorState"]["status"] = "RUNNING"
        elif change == "wrong-name":
            sensors[0]["name"] += "_extra"
        elif change == "kind":
            own["schedules"].append(dict(name=sensors.pop()["name"], scheduleState={"status": "STOPPED"}))
        elif change == "repository":
            own["name"] = "other-repo"
        elif change in {"unrelated", "allowed-schedule"}:
            name = "extra" if change == "unrelated" else "kric_route_collection_job_schedule"
            own["schedules"].append(dict(name=name, scheduleState={"status": "STOPPED"}))
        elif change == "foreign":
            other["sensors"][0]["sensorState"]["status"] = "STOPPED"
        elif change == "duplicate":
            sensors.append(sensors[0])
        elif change == "default":
            sensors[0]["defaultStatus"] = "RUNNING"
        elif change == "target":
            sensors[0]["targets"] = sensors[1]["targets"]
        elif change == "worker":
            s.workers.append(1)
        elif change == "run":
            s.runs.append(dict(runId="busy", repositoryOrigin={"repositoryLocationName": core.LOCATION}, tags=[]))

    s.hooks["catalog"] = drift
    result = transport.apply_core(s)
    assert not result["success"] and result["phase"] == "postproof", result
    assert result["error_type"] == ("_ActiveWork" if change in {"worker", "run"} else "ServiceReleaseError")
    assert "transport_retry_restore" not in result
    assert transport.release.read_current_release("transport", root=s.root) == s.current


@pytest.mark.parametrize("layout", [MERGED, SPLIT])
def test_same_layout_keeps_existing_pause_contract(core_case, monkeypatch, layout):
    prepare(core_case, monkeypatch, layout, layout, "RUNNING", default=None)
    result = transport.apply_core(core_case)
    assert result["success"] and "transport_retry_restore" not in result
    assert core_case.sensors == dict.fromkeys(layout, "STOPPED")


@pytest.mark.parametrize("status", ["RUNNING", "STOPPED"])
def test_restore_then_roll_back_on_persistent_volume(volume_case, monkeypatch, status):
    """배포 도구가 복원한 상태를 다음 배포 직전 다시 읽는다. 운영자가 바꾼 상태도 따른다."""
    s = volume_case
    s.mount_state_volume()
    base = deepcopy(s.runtime["instigators"])
    live = dict.fromkeys(SPLIT, status)
    for after in (MERGED, SPLIT, MERGED):
        s.steps.clear()
        s.runtime["instigators"] = deepcopy(base)
        s.runtime["state"]["source_container"] = s.records["dagster-code-server"]["Id"]
        with monkeypatch.context() as patch:
            prepare(s, patch, tuple(live), after, status)
            result = transport.apply_core(s)
        assert result["success"] and result["state_handoff"] == "persistent_volume", result
        assert set(result["instigators_removed"]) == live.keys()
        assert s.sensors == dict.fromkeys(after, "STOPPED")
        for name, desired in result["transport_retry_restore"].items():
            assert name in s.sensors
            if desired == "RUNNING":
                s.sensors[name] = "RUNNING"
        assert s.sensors == dict.fromkeys(after, status)
        live = s.sensors
        if after == MERGED:
            status = "STOPPED" if status == "RUNNING" else "RUNNING"
            live[MERGED[0]] = status
        for role, image in result["current"]["images"].items():
            s.resolved["services"][role]["image"] = image["id"]


@pytest.mark.parametrize("stale", ["first", "always", "last"])
def test_only_initial_stale_catalog_may_settle(core_case, monkeypatch, stale):
    s = core_case
    prepare(s, monkeypatch, MERGED, SPLIT, "RUNNING")

    def drift(own, other):
        if stale == "always" or s.post_reads == (1 if stale == "first" else 3):
            own["sensors"] = [dict(name=MERGED[0], sensorState={"status": "STOPPED"},
                                   targets=[{"pipelineName": job} for job in JOBS])]

    s.hooks["catalog"] = drift
    if stale == "always":
        monkeypatch.setattr(core, "_compose_wait_timeout_seconds", lambda services: 0)
    result = transport.apply_core(s)
    assert result["success"] is (stale == "first"), result
    if stale == "first":
        assert s.post_reads == 4
    else:
        assert result["error_type"] == "_StaleRetryCatalog"
        assert transport.release.read_current_release("transport", root=s.root) == s.current


def test_rollback_to_running_default_is_refused_before_create(volume_case, monkeypatch):
    s = volume_case
    s.mount_state_volume()
    prepare(s, monkeypatch, MERGED, SPLIT, "STOPPED", default=None)
    with pytest.raises(ServiceReleaseError, match="STOPPED"):
        transport.apply_core(s)
    assert not s.calls
    assert transport.release.read_current_release("transport", root=s.root) == s.current
