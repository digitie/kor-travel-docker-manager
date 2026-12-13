"""호스트 이미지 안에서 실행한다. 임시 SQLite와 로컬 gRPC만 사용한다."""

import logging
import runpy
import shutil
import sys
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import Mock, patch

import grpc
import yaml
from dagster import DagsterEvent, DagsterEventType, DagsterRunStatus
from dagster._core.errors import DagsterUserCodeUnreachableError
from dagster._core.remote_origin import (
    GrpcServerCodeLocationOrigin,
    RemoteJobOrigin,
    RemoteRepositoryOrigin,
)
from dagster._core.remote_representation.code_location import GrpcServerCodeLocation
from dagster._core.storage.tags import RUN_FAILURE_REASON_TAG
from dagster._core.test_utils import create_run_for_test, instance_for_test
from dagster._daemon.monitoring import run_monitoring
from dagster._daemon.run_coordinator.queued_run_coordinator_daemon import (
    QueuedRunCoordinatorDaemon,
)
from dagster._grpc.__generated__ import dagster_api_pb2, dagster_api_pb2_grpc
from dagster._grpc.client import DagsterGrpcClient
from dagster._grpc.proxy_server import DagsterProxyApiServicer
from dagster._grpc.server import DagsterApiServer
from dagster._grpc.types import StartRunResult
from dagster._serdes import serialize_value

CONFIG = yaml.safe_load(Path(sys.argv.pop(1)).read_text())
ENTRY = shutil.which("kor-travel-dagster-daemon")


@contextmanager
def server(service):
    with ThreadPoolExecutor(2) as pool:
        rpc = grpc.server(pool)
        dagster_api_pb2_grpc.add_DagsterApiServicer_to_server(service, rpc)
        port = rpc.add_insecure_port("127.0.0.1:0")
        rpc.start()
        try:
            yield DagsterGrpcClient(host="127.0.0.1", port=port)
        finally:
            rpc.stop(0).wait()


class StartRunTest(unittest.TestCase):
    def setUp(self):
        self.instance = self.enterContext(
            instance_for_test(
                overrides={key: CONFIG[key] for key in ("run_queue", "run_monitoring")}
            )
        )
        # 등록 확인은 설치본의 실제 CanCancelExecution 메서드에 맡긴다.
        self.child = object.__new__(DagsterApiServer)
        self.child._execution_lock = threading.Lock()
        self.child._executions = {}
        self.child._termination_events = {}
        self.child.StartRun = Mock()
        self.location = Mock(spec=GrpcServerCodeLocation)
        self.location.client = self.enterContext(server(self.child))
        self.workspace = Mock()
        self.workspace.get_code_location.return_value = self.location
        origin = GrpcServerCodeLocationOrigin(
            "127.0.0.1", port=self.location.client.port
        )
        self.run = create_run_for_test(
            self.instance,
            job_name="probe",
            remote_job_origin=RemoteJobOrigin(
                RemoteRepositoryOrigin(origin, "repo"), "probe"
            ),
        )
        self.instance.report_dagster_event(
            DagsterEvent.job_enqueue(self.run), run_id=self.run.run_id
        )
        self.daemon = QueuedRunCoordinatorDaemon(interval_seconds=1)

    def dequeue(self, now):
        self.daemon._dequeue_run(
            self.instance,
            self.workspace,
            self.run,
            self.instance.get_concurrency_config(),
            now,
        )

    @property
    def status(self):
        return self.instance.get_run_by_id(self.run.run_id).status

    def abort(self, code):
        self.child.StartRun.side_effect = lambda request, context: context.abort(
            code, "probe"
        )

    def test_direct_timeout_then_late_worker(self):
        self.abort(grpc.StatusCode.DEADLINE_EXCEEDED)
        self.dequeue(100)
        self.dequeue(200)
        self.child.StartRun.assert_called_once()
        self.assertEqual(self.status, DagsterRunStatus.STARTING)
        records = self.instance.get_records_for_run(
            self.run.run_id, of_type=DagsterEventType.ENGINE_EVENT
        ).records
        self.assertTrue(
            any(
                "Unexpected error in IPC client" in r.event_log_entry.message
                for r in records
            )
        )
        for event in (
            DagsterEventType.PIPELINE_START,
            DagsterEventType.PIPELINE_SUCCESS,
        ):
            self.instance.report_dagster_event(
                DagsterEvent(event_type_value=event.value, job_name="probe"),
                run_id=self.run.run_id,
            )
        self.assertEqual(self.status, DagsterRunStatus.SUCCESS)

    def use_proxy(self):
        # 실제 proxy 메서드가 자식의 RPC 오류를 바깥 UNKNOWN으로 바꾼다.
        proxy = object.__new__(DagsterProxyApiServicer)
        proxy._shutdown_once_executions_finish_event = threading.Event()
        proxy._run_clients = {}
        proxy._client = self.location.client
        self.location.client = self.enterContext(server(proxy))

    def test_proxy_timeout_without_worker(self):
        self.use_proxy()
        self.abort(grpc.StatusCode.DEADLINE_EXCEEDED)
        self.dequeue(100)
        self.dequeue(200)
        self.child.StartRun.assert_called_once()
        self.assertEqual(self.status, DagsterRunStatus.STARTING)
        record = self.instance.get_run_record_by_id(self.run.run_id)
        launch = self.instance.get_run_stats(self.run.run_id).launch_time
        with patch.object(
            run_monitoring, "get_current_timestamp", return_value=launch + 601
        ):
            run_monitoring.monitor_starting_run(
                self.instance, record, logging.getLogger()
            )
        self.assertEqual(self.status, DagsterRunStatus.FAILURE)
        failed = self.instance.get_run_by_id(self.run.run_id)
        self.assertEqual(failed.tags[RUN_FAILURE_REASON_TAG], "START_TIMEOUT")

    def record_event(self, event):
        self.instance.report_dagster_event(
            DagsterEvent(event_type_value=event.value, job_name="probe"),
            run_id=self.run.run_id,
        )

    def test_worker_started_during_timeout_check(self):
        self.abort(grpc.StatusCode.DEADLINE_EXCEEDED)
        self.dequeue(100)
        record = self.instance.get_run_record_by_id(self.run.run_id)
        launch = self.instance.get_run_stats(self.run.run_id).launch_time

        # 감시가 STARTING을 읽고 만료를 계산한 뒤, 실패 기록 바로 앞에서 시작한다.
        def start_worker(run):
            self.record_event(DagsterEventType.PIPELINE_START)

        with (
            patch.object(
                run_monitoring, "get_current_timestamp", return_value=launch + 601
            ),
            patch.object(
                self.instance.run_launcher, "get_run_worker_debug_info", start_worker
            ),
        ):
            run_monitoring.monitor_starting_run(
                self.instance, record, logging.getLogger()
            )
        current = self.instance.get_run_by_id(self.run.run_id)
        self.assertEqual(current.status, DagsterRunStatus.STARTED)
        self.assertNotIn(RUN_FAILURE_REASON_TAG, current.tags)
        self.assertFalse(
            self.instance.get_records_for_run(
                self.run.run_id, of_type=DagsterEventType.PIPELINE_FAILURE
            ).records
        )
        self.record_event(DagsterEventType.PIPELINE_SUCCESS)

    def lose_response(self, request, context):
        with self.child._execution_lock:
            self.child._executions[self.run.run_id] = object()
            self.child._termination_events[self.run.run_id] = threading.Event()
        context.abort(grpc.StatusCode.UNAVAILABLE, "Socket closed")

    def test_worker_registered_before_proxy_response_loss(self):
        self.use_proxy()
        self.child.StartRun.side_effect = self.lose_response
        self.dequeue(100)
        self.assertEqual(self.status, DagsterRunStatus.STARTING)
        self.dequeue(161)
        self.assertEqual(self.child.StartRun.call_count, 1)
        self.record_event(DagsterEventType.PIPELINE_START)
        self.record_event(DagsterEventType.PIPELINE_SUCCESS)

    def test_registration_visible_only_after_reconnect(self):
        self.child.StartRun.side_effect = self.lose_response
        with patch.object(
            self.location.client,
            "can_cancel_execution",
            side_effect=DagsterUserCodeUnreachableError("disconnected"),
        ):
            self.dequeue(100)
        self.assertEqual(self.status, DagsterRunStatus.QUEUED)
        self.dequeue(161)
        self.assertEqual(self.child.StartRun.call_count, 1)
        self.assertEqual(self.status, DagsterRunStatus.STARTING)
        self.record_event(DagsterEventType.PIPELINE_START)
        self.record_event(DagsterEventType.PIPELINE_SUCCESS)

    def test_unreachable_before_delivery(self):
        with server(self.child) as disconnected:
            pass
        self.location.client = disconnected
        self.dequeue(100)
        self.child.StartRun.assert_not_called()
        self.assertEqual(self.status, DagsterRunStatus.QUEUED)

    def test_unavailable_retries_after_pause(self):
        self.abort(grpc.StatusCode.UNAVAILABLE)
        self.dequeue(100)
        self.dequeue(159)
        self.child.StartRun.assert_called_once()
        self.assertEqual(self.status, DagsterRunStatus.QUEUED)
        self.child.StartRun.side_effect = None
        self.child.StartRun.return_value = dagster_api_pb2.StartRunReply(
            serialized_start_run_result=serialize_value(
                StartRunResult(success=True, message=None, serializable_error_info=None)
            )
        )
        self.dequeue(161)
        self.assertEqual(self.child.StartRun.call_count, 2)
        self.assertEqual(self.status, DagsterRunStatus.STARTING)
        self.instance.report_dagster_event(
            DagsterEvent(
                event_type_value=DagsterEventType.PIPELINE_SUCCESS.value,
                job_name="probe",
            ),
            run_id=self.run.run_id,
        )

    def test_unavailable_exhausts_retry_budget(self):
        self.abort(grpc.StatusCode.UNAVAILABLE)
        for attempt in range(11):
            self.assertEqual(self.status, DagsterRunStatus.QUEUED)
            self.dequeue(100 + attempt * 61)
        self.assertEqual(self.child.StartRun.call_count, 11)
        self.assertEqual(self.status, DagsterRunStatus.FAILURE)

    def test_other_unknown_requeues(self):
        self.abort(grpc.StatusCode.UNKNOWN)
        self.dequeue(100)
        self.assertEqual(self.status, DagsterRunStatus.QUEUED)

    def test_explicit_rejection_fails(self):
        self.child.StartRun.return_value = dagster_api_pb2.StartRunReply(
            serialized_start_run_result=serialize_value(
                StartRunResult(
                    success=False, message="probe", serializable_error_info=None
                )
            )
        )
        self.dequeue(100)
        self.assertEqual(self.status, DagsterRunStatus.FAILURE)


if __name__ == "__main__":
    # Common에 제어가 넘어간 시점에 실제 큐와 launcher를 실행한다.
    module = sys.modules[__name__]

    def exercise():
        unittest.main(module=module, argv=["probe"])

    with (
        patch("kortravelcommon.daemon_pool.main", exercise),
        patch.object(sys, "argv", [ENTRY, "run"]),
    ):
        runpy.run_path(ENTRY, run_name="__main__")
