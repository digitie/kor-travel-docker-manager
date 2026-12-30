"""격리 DB와 ASGI 앱에서 지표 인증 순서와 발급 키의 권한을 확인한다."""

from unittest.mock import Mock
from uuid import uuid4

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from kor_travel_docker_manager import database, main
from kor_travel_docker_manager.api import security
from kor_travel_docker_manager.services import auth_service
from kor_travel_docker_manager.services import public_api_key_service as keys

HEADER = keys.PUBLIC_API_KEY_HEADER


@pytest.fixture
def metrics(monkeypatch):
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    monkeypatch.setattr(database, "engine", engine)
    monkeypatch.setattr(database, "SessionLocal", sessionmaker(bind=engine))
    monkeypatch.setattr(keys, "_db_initialized", False)
    monkeypatch.setattr(keys, "_db_engine_id", None)
    session = Mock(return_value=None)
    monkeypatch.setattr(security, "validate_session_cookie", session)
    monkeypatch.delenv("KTDM_METRICS_TOKEN", raising=False)
    for source in (main.metrics_collector, main.plane_watchdog):
        monkeypatch.setattr(source, "render_prometheus_metrics", lambda: "")
    # TestClient를 컨텍스트로 열지 않아 lifespan과 수집 작업은 실행하지 않는다.
    client = TestClient(main.app)
    reads = Mock()

    @event.listens_for(engine, "before_cursor_execute")
    def count(_conn, _cursor, statement, *_args):
        if statement.lstrip().upper().startswith("SELECT") and "public_api_key" in statement:
            reads()

    try:
        issued = keys.create_public_api_key(label="fixture", created_by=None)
        reads.reset_mock()
        yield client, issued, reads, session
    finally:
        client.close()
        engine.dispose()


def test_metrics_rejects_ambiguous_keys_without_lookup(metrics):
    client, issued, reads, _ = metrics
    key = issued["key"]
    for first, second in ((key, key), (key, "wrong"), ("wrong", key), ("", key), (key, "")):
        response = client.get("/metrics", headers=[(HEADER, first), (HEADER.lower(), second)])
        assert response.status_code == 401
        assert key not in response.text
    for value in ("", "  ", "x" * 129, f"{key}, {key}"):
        assert client.get("/metrics", headers={HEADER: value}).status_code == 401
    assert client.get("/metrics", params={"key": key}).status_code == 401
    reads.assert_not_called()


def test_metrics_checks_active_key_once_per_request_and_observes_revocation(metrics):
    client, issued, reads, _ = metrics
    headers = {HEADER: f" {issued['key']} "}
    for count in (1, 2):
        assert client.get("/metrics", headers=headers).status_code == 200
        assert reads.call_count == count
    assert client.get("/metrics", headers={HEADER: "unknown"}).status_code == 401
    assert reads.call_count == 3
    keys.revoke_public_api_key(issued["item"]["public_api_key_id"], revoked_by=None)
    reads.reset_mock()
    response = client.get("/metrics", headers=headers)
    assert response.status_code == 401
    assert issued["key"] not in response.text
    reads.assert_called_once_with()


def test_metrics_bearer_then_session_before_issued_key(metrics, monkeypatch):
    client, issued, reads, session = metrics
    client.cookies.set(security.SESSION_COOKIE_NAME, "fixture")
    session.return_value = object()
    duplicate = [(HEADER, issued["key"])] * 2
    token = uuid4().hex
    valid = ("Authorization", f"Bearer {token}")
    assert client.get("/metrics", headers=[valid, *duplicate]).status_code == 404
    monkeypatch.setenv("KTDM_METRICS_TOKEN", token)
    for auth in ([valid, valid], [("Authorization", "")], [("Authorization", "Bearer wrong")]):
        response = client.get("/metrics", headers=[*auth, *duplicate])
        assert response.status_code == 401
        assert response.headers["www-authenticate"] == "Bearer"
    assert client.get("/metrics", headers=[valid, *duplicate]).status_code == 200
    monkeypatch.setenv("KTDM_METRICS_TOKEN", token + "changed")
    assert client.get("/metrics", headers=[valid, (HEADER, issued["key"])]).status_code == 401
    session.assert_not_called()
    assert client.get("/metrics", headers=duplicate).status_code == 200
    session.assert_called_once()
    assert session.call_args.args[0] == "fixture"
    reads.assert_not_called()


def test_metrics_key_does_not_grant_admin_read(metrics, monkeypatch):
    client, issued, reads, _ = metrics
    origin = "https://console.test"
    monkeypatch.setenv("KTDM_FRONTEND_ORIGINS", origin)
    monkeypatch.setattr(auth_service, "validate_session_cookie", lambda *_: None)
    response = client.get(
        "/api/v1/admin/public-api-keys", headers={HEADER: issued["key"], "Origin": origin}
    )
    assert response.status_code == 401
    reads.assert_not_called()


def test_issued_key_fails_closed_if_gate_is_reused_elsewhere(metrics):
    _, issued, reads, _ = metrics
    other = FastAPI(dependencies=[Depends(main._metrics_auth_gate)])

    @other.get("/other")
    @other.post("/metrics")
    def unrelated():
        return {}

    headers = {HEADER: issued["key"]}
    with TestClient(other) as client:
        assert client.get("/other", headers=headers).status_code == 401
        assert client.post("/metrics", headers=headers).status_code == 401
    reads.assert_not_called()
