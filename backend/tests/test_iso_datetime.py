"""Python 3.14가 `24:00:00`을 다음 날 0시로 받아들여도 검증 코드는 계속 거부하는지 본다."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from kor_travel_docker_manager.services import (
    c6c_deployment,
    persistent_dagster_state,
    pinned_runtime_generation,
    service_release,
)
from kor_travel_docker_manager.services.iso_datetime import parse_iso_datetime

_DAY = "2026-01-01T{}:00:00+00:00"


@pytest.mark.parametrize("value", [
    "2026-01-01T24:00:00+00:00", "2026-01-01 24:00", "2026-01-01T24", "20260101T240000Z",
    "2026-W01-4T24:00:00", "2026W014T24:00:00",
    # 구분자는 아무 글자나 된다.
    "2026-01-01-24:00:00+00:00", "2026-01-01W24:00:00+00:00", "20260101-240000Z", "2026-01-01\n24:00",
])
def test_hour_24_is_refused(value: str) -> None:
    with pytest.raises(ValueError):
        parse_iso_datetime(value)


@pytest.mark.parametrize("value", [
    "2026-01-24T00:24:24.242424+09:00", "2024-12-24 23:24:00Z", "20240124T002400Z", "2026-W24-1T00:24", "2026-12-24",
])
def test_other_values_read_like_fromisoformat(value: str) -> None:
    assert parse_iso_datetime(value) == datetime.fromisoformat(value)


def test_release_manifest_time_refuses_hour_24() -> None:
    service_release._timestamp(_DAY.format("23"))
    with pytest.raises(ValueError):
        service_release._timestamp(_DAY.format("24"))


def test_c6c_contract_time_refuses_hour_24() -> None:
    assert c6c_deployment._parse_iso8601_datetime(_DAY.format("23")) == datetime(2026, 1, 1, 23, tzinfo=UTC)
    assert c6c_deployment._parse_iso8601_datetime(_DAY.format("24")) is None
    assert not c6c_deployment._is_nullable_iso8601("2026-01-01t24:00:00z")


def test_pinned_generation_time_refuses_hour_24() -> None:
    pinned_runtime_generation._validate_utc_timestamp(_DAY.format("23"), "generation")
    with pytest.raises(c6c_deployment.DeploymentContractError, match="generation is invalid"):
        pinned_runtime_generation._validate_utc_timestamp(_DAY.format("24"), "generation")


def test_dagster_volume_proof_refuses_hour_24() -> None:
    target, role = next(iter(persistent_dagster_state._VOLUME_POLICIES))
    policy = persistent_dagster_state.policy_for(target, role)
    proof = {
        "name": policy.name, "driver": "local", "scope": "local", "generation": "0" * 32,
        "mountpoint": f"/var/lib/docker/volumes/{policy.name}/_data", "createdAt": _DAY.format("23"),
    }
    persistent_dagster_state.validate_volume_proof(policy, proof)
    with pytest.raises(service_release.ServiceReleaseError):
        persistent_dagster_state.validate_volume_proof(policy, {**proof, "createdAt": _DAY.format("24")})
