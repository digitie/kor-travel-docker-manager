"""승인받은 실행과 직전 배포 세대를 쓰기 잠금 안에서 대조한다."""

import hashlib
import re

from .c6c_deployment import DeploymentContractError
from .compose_service import _capture_pinned_runtime_rebuild_environment_snapshot
from .deploy_status import deploy_status_path, read_deploy_status
from .pinned_runtime_generation import pinned_runtime_state_root
from .runtime_execution_registry import (
    load_runtime_execution_registry,
    verify_runtime_execution_registry,
)
from .runtime_pair_rotation import require_no_pending_runtime_pair_rotation
from .runtime_pin_registry import (
    clear_runtime_pin_registry_cache,
    load_runtime_pin_registry,
    require_published_pin_parity,
    verify_runtime_pin_registry,
)


def check_rotation_precondition(expected: str, manager: str) -> None:
    """호출자는 전역 쓰기 잠금을 회전 완료까지 보유한다. 미완료 작업의 복구에는 사용하지 않는다."""
    if not re.fullmatch(r"[0-9a-f]{64}:[0-9a-f]{64}", expected):
        raise DeploymentContractError("expected execution and deployment digests are required")
    execution, generation = expected.split(":")
    require_no_pending_runtime_pair_rotation()
    clear_runtime_pin_registry_cache()
    pins = load_runtime_pin_registry()
    verified = verify_runtime_pin_registry()
    require_published_pin_parity(pins)
    bound = load_runtime_execution_registry()
    report = verify_runtime_execution_registry()
    if not (
        verified["published_copy"] == "current"
        and verified["current_pinset_is_blocked"] is False
        and verified["pinset_sha256"] == pins.pinset_sha256
        and report["execution_public_copy"] == "current"
        and bound.current_matches(pins=pins, manager_source_revision=manager)
        and report["execution_identity_sha256"]
        == execution
        == bound.current.execution_identity_sha256
        and not bound.is_unconditionally_blocked_current()
        and not bound.has_block_for_current(phase="execution_identity_consumed")
    ):
        raise DeploymentContractError("pair rotation execution precondition failed")
    env = _capture_pinned_runtime_rebuild_environment_snapshot().effective
    path = deploy_status_path(pinned_runtime_state_root(env))
    status = read_deploy_status(path)
    if not (
        status
        and status.state == "committed"
        and status.databases
        and status.restart is None
        and status.pinset_sha256 == pins.pinset_sha256
        and status.map_revision == pins.map_revision
        and status.pinvi_revision == pins.pinvi_revision
        and hashlib.sha256(path.read_bytes()).hexdigest() == generation
    ):
        raise DeploymentContractError("pair rotation committed generation changed")
