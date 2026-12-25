"""운영 경로(M5), 응답 시각(M7), 인증 선언(M8)이 Common openapi 규약과 맞는지 본다."""

import datetime
import json
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from kor_travel_docker_manager import database
from kor_travel_docker_manager._time import utc_iso
from kor_travel_docker_manager.api import system
from kor_travel_docker_manager.main import app
from kor_travel_docker_manager.models import LoginAuditEvent, Metric, PublicApiKey
from kor_travel_docker_manager.services import auth_service, public_api_key_service
from kor_travel_docker_manager.services.metrics_collector import MetricsCollector, metrics_collector
from kor_travel_docker_manager.services.metrics_service import metrics_service

SCHEMA = json.loads((Path(__file__).resolve().parents[1] / "openapi.json").read_text(encoding="utf-8"))
client = TestClient(app)


@pytest.mark.parametrize(("docker_up", "db_up"), [(True, True), (False, True), (True, False)])
def test_readyz_reports_each_dependency(monkeypatch, docker_up, db_up):
    def broken():
        raise RuntimeError("internal detail")

    monkeypatch.setattr(metrics_collector, "docker_is_reachable", lambda: docker_up)
    monkeypatch.setattr(system, "_read_database", (lambda: None) if db_up else broken)
    response = client.get("/readyz")
    ready = docker_up and db_up
    assert response.status_code == (200 if ready else 503)
    assert response.headers["cache-control"] == "no-store"
    assert response.json() == {
        "status": "ok" if ready else "degraded", "ready": ready,
        "components": [{"name": "db", "status": "ok" if db_up else "failed"},
                       {"name": "docker", "status": "ok" if docker_up else "failed"}],
    }
    # 준비되지 않아도 살아 있다는 답은 그대로다.
    assert client.get("/health").status_code == 200


def test_docker_state_follows_the_last_collection():
    collector = MetricsCollector()
    assert not collector.docker_is_reachable()  # 아직 수집한 적이 없다
    collector._docker_daemon_up = 1
    assert collector.docker_is_reachable()  # 첫 수집이 도는 중
    collector._last_collection_timestamp = time.time()
    assert collector.docker_is_reachable()
    collector._last_collection_timestamp = time.time() - 3600
    assert not collector.docker_is_reachable()  # 수집이 멈췄다


def test_version_reports_the_running_commit(monkeypatch):
    monkeypatch.setattr(system, "_COMMIT", "a" * 40)
    assert client.get("/version").json() == {
        "service": "kor-travel-docker-manager-backend", "version": app.version, "commit": "a" * 40}


def test_response_times_are_marked_utc():
    moment = datetime.datetime(2026, 12, 25, 3, 4, 5)
    kst = moment.replace(tzinfo=datetime.UTC).astimezone(datetime.timezone(datetime.timedelta(hours=9)))
    assert utc_iso(moment) == utc_iso(kst) == "2026-12-25T03:04:05Z"

    metrics_service.init_db()
    recent = datetime.datetime.now(datetime.UTC).replace(microsecond=0, tzinfo=None)
    # 저장한 값의 소수 초는 실시간 값과 같은 점으로 보이도록 버린다.
    stored = recent.replace(microsecond=123456)
    with database.get_db_session() as session:
        session.add(Metric(container_id="utc-check", timestamp=stored, cpu_pct=0, mem_usage=0, mem_limit=0,
                           mem_pct=0, io_read=0, io_write=0))
        session.add(LoginAuditEvent(audit_event_id="utc-check", occurred_at=recent, event_type="utc-check", outcome="x"))
        session.commit()
    assert metrics_service.get_recent_metrics("utc-check")[0]["timestamp"] == recent.isoformat() + "Z"
    assert auth_service.list_login_audit_events(event_type="utc-check")[0]["occurred_at"] == recent.isoformat() + "Z"
    row = PublicApiKey(public_api_key_id="x", key_hint="x", state="revoked", created_at=moment, revoked_at=moment)
    summary = public_api_key_service._public_api_key_summary(row)
    assert summary["created_at"] == summary["revoked_at"] == "2026-12-25T03:04:05Z"


def test_every_guarded_operation_declares_the_session_cookie():
    assert SCHEMA["components"]["securitySchemes"] == {
        "AdminSession": {"type": "apiKey", "in": "cookie", "name": auth_service.SESSION_COOKIE_NAME}}
    open_operations = {f"{method} {path}" for path, item in SCHEMA["paths"].items() for method, operation in item.items()
                       if operation.get("security") != [{"AdminSession": []}]}
    assert open_operations == {
        "get /health", "get /readyz", "get /version", "post /api/v1/auth/login", "post /api/v1/auth/logout"}
