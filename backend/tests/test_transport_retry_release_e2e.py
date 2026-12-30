"""격리된 승인 자료·Dagster·Docker로 plan부터 current 발행 경계까지 검사한다."""

from copy import deepcopy

import pytest
import test_transport_core_candidate as transport
import test_transport_retry_migration as migration

from kor_travel_docker_manager.services import service_release_core_candidate as core
from kor_travel_docker_manager.services.service_release import ServiceReleaseError

scenario = transport.scenario
core_case = transport.core_case


def test_target_drift_invalidates_plan_until_repaired(core_case, monkeypatch):
    """계획 뒤 기존 센서의 대상만 바뀌어도 스냅샷 전 차단하고, 복구 후 새로 승인한다."""
    s = core_case
    migration.prepare(s, monkeypatch, migration.SPLIT, migration.MERGED, "RUNNING")
    receipt = deepcopy(s.runtime)
    plan = transport.apply_core(s, execute=False)
    assert plan["result"] == "planned" and "transport_retry_restore" not in plan
    catalog = core._graphql

    def swap_jobs(query, records, config):
        result = catalog(query, records, config)
        if "repositoriesOrError" in result:
            own = result["repositoriesOrError"]["nodes"][0]
            split = {row["name"]: row for row in own["sensors"] if row["name"] in migration.SPLIT}
            first, second, _ = migration.SPLIT
            a, b = split[first], split[second]
            a["targets"], b["targets"] = b["targets"], a["targets"]
        return result

    with monkeypatch.context() as patch:
        patch.setattr(core, "_graphql", swap_jobs)
        with pytest.raises(ServiceReleaseError, match="대상 작업"):
            transport.apply_core(s)
    assert "snapshot" not in s.steps and not s.calls
    assert transport.release.read_current_release("transport", root=s.root) == s.current
    assert s.runtime == receipt

    # GraphQL에는 정렬 보장이 없다. 같은 세 작업의 역순은 허용한다.
    def reorder(own, other):
        merged = next(row for row in own["sensors"] if row["name"] == migration.MERGED[0])
        merged["targets"].reverse()

    s.hooks["catalog"] = reorder
    result = transport.apply_core(s)
    assert result["success"] and result["phase"] == "published"
    assert result["transport_retry_restore"] == {migration.MERGED[0]: "RUNNING"}
    assert s.sensors == {migration.MERGED[0]: "STOPPED"}
    assert transport.release.read_current_release("transport", root=s.root) == result["current"]


def test_duplicate_target_after_stale_catalog_cannot_replace_current(core_case, monkeypatch):
    """구 목록 한 번 → 정상 후보 → 최종 포인터 교체 직전 중복. 집합만 비교하면 놓친다."""
    s = core_case
    migration.prepare(s, monkeypatch, migration.SPLIT, migration.MERGED, "STOPPED")

    def drift(own, other):
        if s.post_reads == 1:
            own["sensors"] = [
                {"name": name, "sensorState": {"status": "STOPPED"}, "targets": [{"pipelineName": job}]}
                for name, job in zip(migration.SPLIT, migration.JOBS, strict=True)
            ]
        elif s.post_reads == 4:
            merged = next(row for row in own["sensors"] if row["name"] == migration.MERGED[0])
            merged["targets"].append(dict(merged["targets"][0]))

    s.hooks["catalog"] = drift
    result = transport.apply_core(s)
    assert s.post_reads == 4
    assert not result["success"] and result["phase"] == "postproof"
    assert result["error_type"] == "ServiceReleaseError"
    assert "대상 작업" in result["message"]
    assert "transport_retry_restore" not in result
    assert transport.release.read_current_release("transport", root=s.root) == s.current
