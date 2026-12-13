#!/usr/local/bin/python -I
"""공용 daemon의 StartRun 응답이 늦거나 끊겨도 등록된 워커를 다시 띄우지 않는다."""

import logging
import sys

import grpc
from dagster import DagsterRunStatus
from dagster._core.errors import DagsterUserCodeUnreachableError
from dagster._core.launcher import DefaultRunLauncher
from dagster._core.storage.tags import GRPC_INFO_TAG
from dagster._daemon.monitoring import run_monitoring
from dagster._grpc.types import CanCancelExecutionRequest, CanCancelExecutionResult
from dagster._serdes import deserialize_value
from kortravelcommon import daemon_pool

_logger = logging.getLogger(__name__)


def _rpc_status(error: DagsterUserCodeUnreachableError):
    rpc = error.__cause__
    if not isinstance(rpc, grpc.RpcError):
        return None
    # 1.13.24 proxy.StartRun은 자식의 _InactiveRpcError를 그대로 던진다.
    # grpcio가 바깥 RPC를 UNKNOWN으로 바꾸므로 내부 상태 줄만 확인한다.
    if rpc.code() == grpc.StatusCode.UNKNOWN:
        for line in (rpc.details() or "").splitlines():
            for code in (grpc.StatusCode.DEADLINE_EXCEEDED, grpc.StatusCode.UNAVAILABLE):
                if line.strip() == f"status = {code}":
                    return code
    return rpc.code()


def _registered(client, run_id):
    # 읽기 전용이다. proxy가 전달한 자식은 실행 잠금 안에서 run_id를 확인한다.
    try:
        result = client.can_cancel_execution(CanCancelExecutionRequest(run_id=run_id), timeout=3)
    except DagsterUserCodeUnreachableError:
        _logger.warning("Cannot confirm StartRun registration run_id=%s", run_id)
        return False
    return deserialize_value(result, CanCancelExecutionResult).can_cancel


class _StartingCheck:
    """이 감시 호출에만 적용한다. 다른 스레드와 공유하는 instance는 변경하지 않는다."""

    def __init__(self, instance):
        self._instance = instance

    def __getattr__(self, name):
        return getattr(self._instance, name)

    def report_run_failed(self, dagster_run, message, job_failure_data):
        # 감시 일괄 조회와 디버그 정보 수집 사이에 시작·종료된 워커를 보호한다.
        # SDK가 이벤트와 상태를 별도로 쓰므로 이것은 원자적 조건부 쓰기가 아니다.
        current = self._instance.get_run_by_id(dagster_run.run_id)
        if current is None or current.status != DagsterRunStatus.STARTING:
            _logger.info("Skipping stale START_TIMEOUT run_id=%s", dagster_run.run_id)
            return
        return self._instance.report_run_failed(current, message, job_failure_data)


def main():
    if sys.argv[1:2] != ["run"]:
        return daemon_pool.main()

    # 공유 instance_ref에 전용 launcher를 넣으면 각 코드 서버에도 설치해야 한다.
    # 데몬 시작 시 한 번만 감싸 두 dequeue 스레드 모두에 적용한다.
    launch = DefaultRunLauncher.launch_run_from_grpc_client
    monitor = run_monitoring.monitor_starting_run

    def check_start(instance, run_record, logger):
        if run_record.dagster_run.status == DagsterRunStatus.STARTING:
            instance = _StartingCheck(instance)
        return monitor(instance, run_record, logger)

    def launch_once(instance, run, grpc_client):
        # 기본 launcher는 첫 RPC 직전에 이 태그를 저장한다. 응답과 확인 RPC가
        # 모두 끊겼다면 다음 시도에서 다시 확인한다. 최초 요청에는 조회가 없다.
        if GRPC_INFO_TAG in run.tags and _registered(grpc_client, run.run_id):
            _logger.warning("StartRun already registered run_id=%s, skipping retry", run.run_id)
            return
        try:
            return launch(instance, run, grpc_client)
        except DagsterUserCodeUnreachableError as error:
            status = _rpc_status(error)
            if status == grpc.StatusCode.UNAVAILABLE and _registered(grpc_client, run.run_id):
                _logger.warning("StartRun response lost after registration run_id=%s", run.run_id)
                return
            if status != grpc.StatusCode.DEADLINE_EXCEEDED:
                raise
            # start_run이 원래 오류를 ENGINE_EVENT로 남겼다. 상태를 쓰지 않아
            # 늦은 START/종료를 보존하고 미기동은 기존 START_TIMEOUT으로 실패시킨다.
            _logger.warning(
                "StartRun deadline exceeded run_id=%s; not resubmitting, "
                "leaving outcome to worker and run monitoring",
                run.run_id,
            )

    DefaultRunLauncher.launch_run_from_grpc_client = staticmethod(launch_once)
    run_monitoring.monitor_starting_run = check_start
    try:
        return daemon_pool.main()
    finally:
        run_monitoring.monitor_starting_run = monitor
        DefaultRunLauncher.launch_run_from_grpc_client = staticmethod(launch)


if __name__ == "__main__":
    sys.exit(main())
