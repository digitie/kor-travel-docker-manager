#!/usr/local/bin/python -I
"""공용 daemon의 StartRun 응답이 늦어도 같은 run을 다시 보내지 않는다."""

import logging
import sys

import grpc
from dagster._core.errors import DagsterUserCodeUnreachableError
from dagster._core.launcher import DefaultRunLauncher
from kortravelcommon import daemon_pool


def _deadline(error: DagsterUserCodeUnreachableError) -> bool:
    rpc = error.__cause__
    if not isinstance(rpc, grpc.RpcError):
        return False
    if rpc.code() == grpc.StatusCode.DEADLINE_EXCEEDED:
        return True
    # 1.13.24 proxy.StartRun은 자식의 _InactiveRpcError를 그대로 던진다.
    # grpcio가 바깥 RPC를 UNKNOWN으로 바꾸므로 내부 상태 줄만 확인한다.
    return rpc.code() == grpc.StatusCode.UNKNOWN and any(
        line.strip() == "status = StatusCode.DEADLINE_EXCEEDED"
        for line in (rpc.details() or "").splitlines()
    )


def main():
    if sys.argv[1:2] != ["run"]:
        return daemon_pool.main()

    # 공유 instance_ref에 전용 launcher를 넣으면 각 코드 서버에도 설치해야 한다.
    # 데몬 시작 시 한 번만 감싸 두 dequeue 스레드 모두에 적용한다.
    launch = DefaultRunLauncher.launch_run_from_grpc_client

    def launch_once(instance, run, grpc_client):
        try:
            return launch(instance, run, grpc_client)
        except DagsterUserCodeUnreachableError as error:
            if not _deadline(error):
                raise
            # start_run이 원래 오류를 ENGINE_EVENT로 남겼다. 상태를 쓰지 않아
            # 늦은 START/종료를 보존하고 미기동은 기존 START_TIMEOUT으로 실패시킨다.
            logging.getLogger(__name__).warning(
                "StartRun deadline exceeded run_id=%s; not resubmitting, "
                "leaving outcome to worker and run monitoring",
                run.run_id,
            )

    DefaultRunLauncher.launch_run_from_grpc_client = staticmethod(launch_once)
    try:
        return daemon_pool.main()
    finally:
        DefaultRunLauncher.launch_run_from_grpc_client = staticmethod(launch)


if __name__ == "__main__":
    sys.exit(main())
