"""임시 설정 파일과 SQLite를 다시 열어 관리자 API의 응답과 실제 변경을 대조한다."""

import os
import secrets
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from kor_travel_docker_manager import database
from kor_travel_docker_manager.main import app
from kor_travel_docker_manager.models import Base, LoginAuditEvent
from kor_travel_docker_manager.services.auth_service import hash_password_for_env
from kor_travel_docker_manager.services.public_api_key_service import public_api_key_is_valid

ADMIN = "/api/v1/admin"
KEYS = ADMIN + "/public-api-keys"
PASSWORD = ADMIN + "/password"
AUDIT = ADMIN + "/login-audit-events"
ORIGIN = "http://localhost:12905"


@pytest.fixture
def isolated_admin(tmp_path, monkeypatch):
    db = tmp_path / "settings.sqlite"
    engine = create_engine(f"sqlite:///{db}", connect_args={"check_same_thread": False})
    monkeypatch.setattr(database, "engine", engine)
    monkeypatch.setattr(database, "SessionLocal", sessionmaker(bind=engine, autoflush=False))
    Base.metadata.create_all(bind=engine)
    path = tmp_path / ".env"
    old = secrets.token_hex(20)
    digest = hash_password_for_env(old)
    path.write_text(f"KTDM_DEPLOYMENT_ENVIRONMENT=local\nKTDM_ADMIN_PASSWORD_HASH={digest}\n")
    path.chmod(0o600)
    for key, value in {
        "HOME": str(tmp_path),
        "KOR_TRAVEL_DOCKER_MANAGER_ENV_FILE": str(path),
        "KTDM_ADMIN_USERNAME": "admin",
        "KTDM_ADMIN_PASSWORD_HASH": digest,
        "KTDM_SESSION_SECRET": secrets.token_hex(32),
        "KTDM_FRONTEND_ORIGINS": ORIGIN,
        "KTDM_ADMIN_SESSION_ROLES": "admin",
    }.items():
        monkeypatch.setenv(key, value)
    client = TestClient(app, headers={"Origin": ORIGIN}, raise_server_exceptions=False)
    try:
        yield client, path, db, old
    finally:
        client.close()
        engine.dispose()


def login(client, password):
    client.cookies.clear()
    return client.post("/api/v1/auth/login", json={"username": "admin", "password": password})


def change(client, old, new):
    return client.post(PASSWORD, json={"current_password": old, "new_password": new})


def read(db, sql):
    connection = sqlite3.connect(db)
    try:
        return connection.execute(sql).fetchall()
    finally:
        connection.close()


@pytest.mark.parametrize("role", ["viewer", "operator", "unknown"])
def test_role_denies_admin_mutations(isolated_admin, monkeypatch, role):
    client, path, db, old = isolated_admin
    monkeypatch.setenv("KTDM_ADMIN_SESSION_ROLES", role)
    assert login(client, old).status_code == 200
    original = path.read_bytes()
    assert client.get(KEYS).status_code == (403 if role == "unknown" else 200)
    assert client.post(KEYS, json={"label": "demo"}).status_code == 403
    assert client.delete(KEYS + "/absent").status_code == 403
    assert client.get(AUDIT).status_code == 403
    assert change(client, old, secrets.token_hex(20)).status_code == 403
    assert path.read_bytes() == original
    assert read(db, "select count(*) from public_api_keys") == [(0,)]


def test_failed_replace_and_retry_with_durable_audit(isolated_admin, monkeypatch):
    client, path, db, old = isolated_admin
    new = "한글" + secrets.token_hex(20)
    original = path.read_bytes()
    assert change(client, old, new).status_code == 401
    assert login(client, old).status_code == 200
    replace = os.replace

    def fail_replace(src, dst, *args, **kwargs):
        if Path(dst) == path:
            raise OSError("synthetic replace failure")
        return replace(src, dst, *args, **kwargs)

    with monkeypatch.context() as scope:
        scope.setattr(os, "replace", fail_replace)
        response = change(client, old, new)
        assert response.status_code == 409
        assert str(path) not in response.text
    assert path.read_bytes() == original
    assert login(client, new).status_code == 401
    assert login(client, old).status_code == 200
    assert change(client, old, new).status_code == 200
    assert path.read_bytes() != original
    assert os.environ["KTDM_ADMIN_PASSWORD_HASH"] in path.read_text()
    assert login(client, old).status_code == 401
    assert login(client, new).status_code == 200
    assert client.get(AUDIT).status_code == 200
    rows = read(
        db,
        "select attempted_username,outcome,reason from login_audit_events "
        "where event_type='admin_password' order by id",
    )
    assert rows == [
        ("admin", "denied", "env_write_failed"),
        ("admin", "succeeded", "admin_password_changed"),
    ]
    records = repr(read(db, "select * from login_audit_events"))
    assert not any(value in records for value in (old, new, os.environ["KTDM_ADMIN_PASSWORD_HASH"]))


def test_issue_revoke_failure_and_retry(isolated_admin):
    client, _, db, old = isolated_admin
    assert login(client, old).status_code == 200

    def issue():
        return client.post(KEYS, json={"label": "demo"})

    first = issue().json()
    read(
        db,
        "create trigger fail_issue before insert on public_api_keys "
        "begin select raise(abort,'injected'); end",
    )
    assert issue().status_code == 500
    assert public_api_key_is_valid(first["key"])
    read(db, "drop trigger fail_issue")
    second = issue().json()
    assert public_api_key_is_valid(first["key"]) and public_api_key_is_valid(second["key"])
    endpoint = KEYS + "/" + first["item"]["public_api_key_id"]
    read(
        db,
        "create trigger fail_revoke before update on public_api_keys "
        "begin select raise(abort,'injected'); end",
    )
    assert client.delete(endpoint).status_code == 500
    assert public_api_key_is_valid(first["key"])
    read(db, "drop trigger fail_revoke")
    assert client.delete(endpoint).status_code == 200
    assert not public_api_key_is_valid(first["key"])
    assert public_api_key_is_valid(second["key"])
    rows = read(
        db,
        "select reason from login_audit_events where event_type='api_key' and outcome='succeeded' order by id",
    )
    assert rows == [
        ("public_api_key_created",),
        ("public_api_key_created",),
        ("public_api_key_revoked",),
    ]
    records = repr(read(db, "select * from login_audit_events")) + client.get(KEYS).text
    assert not any(item["key"] in records for item in (first, second))


def test_session_secret_reread(isolated_admin, monkeypatch):
    client, _, _, old = isolated_admin
    assert login(client, old).status_code == 200
    assert client.get("/api/v1/auth/me").status_code == 200
    monkeypatch.setenv("KTDM_SESSION_SECRET", secrets.token_hex(32))
    assert client.get("/api/v1/auth/me").status_code == 401
    assert login(client, old).status_code == 200
    assert client.get("/api/v1/auth/me").status_code == 200


def block_audit(db):
    read(
        db,
        "create trigger no_audit before insert on login_audit_events "
        "when new.event_type in ('admin_password','api_key') "
        "begin select raise(abort,'synthetic audit failure'); end",
    )


def test_password_audit_unavailable(isolated_admin):
    client, path, db, old = isolated_admin
    assert login(client, old).status_code == 200
    block_audit(db)
    original = path.read_bytes()
    new = secrets.token_hex(20)
    status = change(client, old, new).status_code
    record = read(db, "select count(*) from login_audit_events where event_type='admin_password'")
    old_login = login(client, old).status_code
    new_login = login(client, new).status_code
    assert (status, path.read_bytes() == original, record[0][0], old_login, new_login) == (
        503,
        True,
        0,
        200,
        401,
    )


def test_api_issue_audit_unavailable(isolated_admin):
    client, _, db, old = isolated_admin
    assert login(client, old).status_code == 200
    block_audit(db)
    status = client.post(KEYS, json={"label": "demo"}).status_code
    count = read(db, "select count(*) from public_api_keys where state='active'")[0][0]
    assert status == 500
    assert count == 0


def test_api_revoke_audit_unavailable(isolated_admin):
    client, _, db, old = isolated_admin
    assert login(client, old).status_code == 200
    first = client.post(KEYS, json={"label": "demo"}).json()
    block_audit(db)
    status = client.delete(KEYS + "/" + first["item"]["public_api_key_id"]).status_code
    count = read(db, "select count(*) from public_api_keys where state='active'")[0][0]
    assert status == 500
    assert count == 1


def test_stale_verified_request_cannot_replace_newer_password(isolated_admin, monkeypatch):
    from kor_travel_docker_manager.services import admin_password_service as service

    client, path, _, old = isolated_admin
    assert login(client, old).status_code == 200
    first, other = secrets.token_hex(20), secrets.token_hex(20)
    derive = service.hash_password_for_env

    def finish_other_while_deriving(password):
        if password == first:
            service.change_admin_password(current_password=old, new_password=other)
        return derive(password)

    monkeypatch.setattr(service, "hash_password_for_env", finish_other_while_deriving)
    status = change(client, old, first).status_code
    winner = login(client, other).status_code
    assert (status, winner) == (409, 200)
    assert login(client, first).status_code == 401


@pytest.mark.parametrize("block_all", [False, True])
def test_password_update_failure_uses_one_reservation(isolated_admin, block_all):
    client, path, db, old = isolated_admin
    assert login(client, old).status_code == 200
    original = path.read_bytes()
    condition = "" if block_all else "and new.outcome='succeeded'"
    read(
        db,
        "create trigger fail_finish before update on login_audit_events "
        f"when new.event_type='admin_password' {condition} begin select raise(abort,'test'); end",
    )
    new = secrets.token_hex(20)
    assert change(client, old, new).status_code == 503
    assert path.read_bytes() == original
    assert login(client, new).status_code == 401
    assert login(client, old).status_code == 200
    assert events(db, "admin_password") == [("pending" if block_all else "denied",)]
    read(db, "drop trigger fail_finish")
    assert change(client, old, new).status_code == 200
    assert events(db, "admin_password") == [("pending" if block_all else "denied",), ("succeeded",)]


def events(db, kind):
    assert kind in {"admin_password", "api_key"}
    return read(db, f"select outcome from login_audit_events where event_type='{kind}' order by id")


@pytest.mark.parametrize("ack_lost", [False, True])
@pytest.mark.parametrize("revoke", [False, True])
def test_key_commit_error_matches_durable_state(isolated_admin, monkeypatch, ack_lost, revoke):
    client, _, db, old = isolated_admin
    assert login(client, old).status_code == 200
    if revoke:
        first = client.post(KEYS, json={"label": "demo"}).json()
        url = KEYS + "/" + first["item"]["public_api_key_id"]
    original = Session.commit
    injected = False

    def commit(session):
        nonlocal injected
        if not injected and any(
            isinstance(item, LoginAuditEvent) and item.event_type == "api_key"
            for item in session.new
        ):
            injected = True
            if ack_lost:
                original(session)
            raise SQLAlchemyError("모의 커밋 장애")
        original(session)

    monkeypatch.setattr(Session, "commit", commit)
    response = client.delete(url) if revoke else client.post(KEYS, json={"label": "demo"})
    assert injected
    assert response.status_code == (200 if ack_lost else 500)
    prior = [("succeeded",)] if revoke else []
    assert events(db, "api_key") == prior + [("succeeded" if ack_lost else "failed",)]
    if revoke:
        assert public_api_key_is_valid(first["key"]) is not ack_lost
        if ack_lost:
            assert client.delete(url).status_code == 404
            assert len(events(db, "api_key")) == 2
    else:
        assert read(db, "select count(*) from public_api_keys") == [(int(ack_lost),)]
        if ack_lost:
            assert public_api_key_is_valid(response.json()["key"])
        else:
            assert "key" not in response.json()


@pytest.mark.parametrize("fault", ["before", "after", "persistent"])
def test_password_post_replace_commit_is_idempotent(isolated_admin, monkeypatch, fault):
    client, path, db, old = isolated_admin
    assert login(client, old).status_code == 200
    original = Session.commit
    initial = path.read_bytes()
    injected = 0

    def commit(session):
        nonlocal injected
        if path.read_bytes() != initial and (not injected or fault == "persistent"):
            injected += 1
            if fault == "after":
                original(session)
            raise SQLAlchemyError("모의 커밋 장애")
        original(session)

    new = secrets.token_hex(20)
    with monkeypatch.context() as scope:
        scope.setattr(Session, "commit", commit)
        response = change(client, old, new)
    assert injected == (2 if fault == "persistent" else 1)
    assert response.status_code == 200
    assert response.json() == {"ok": True}
    assert login(client, old).status_code == 401
    assert login(client, new).status_code == 200
    assert events(db, "admin_password") == [("pending" if fault == "persistent" else "succeeded",)]
    if fault == "persistent":
        monkeypatch.setenv("KTDM_LOGIN_AUDIT_MAX_ROWS", "1")
        _rotate_audit_tail()
        _rotate_audit_tail()
        assert events(db, "admin_password") == [("pending",)]
        assert read(db, "select count(*) from login_audit_events") == [(2,)]


def test_failed_key_operations_are_audited_without_input(isolated_admin):
    client, _, db, old = isolated_admin
    assert login(client, old).status_code == 200
    first = client.post(KEYS, json={"label": "demo"}).json()
    label = secrets.token_hex(10)
    for action in ("insert", "update"):
        read(
            db,
            f"create trigger fail_{action} before {action} on public_api_keys "
            "begin select raise(abort,'synthetic failure'); end",
        )
    failure = client.post(KEYS, json={"label": label})
    assert failure.status_code == 500
    assert client.delete(KEYS + "/" + first["item"]["public_api_key_id"]).status_code == 500
    assert public_api_key_is_valid(first["key"])
    rows = read(
        db,
        "select attempted_username,reason from login_audit_events "
        "where event_type='api_key' and outcome='failed' order by id",
    )
    assert rows == [
        ("admin", "public_api_key_create_failed"),
        ("admin", "public_api_key_revoke_failed"),
    ]
    recorded = repr(read(db, "select * from login_audit_events")) + failure.text
    assert label not in recorded and first["key"] not in recorded


def test_another_process_already_replaced_the_file(isolated_admin):
    client, path, db, old = isolated_admin
    assert login(client, old).status_code == 200
    other = hash_password_for_env(secrets.token_hex(20))
    path.write_text(f"KTDM_DEPLOYMENT_ENVIRONMENT=local\nKTDM_ADMIN_PASSWORD_HASH={other}\n")
    original = path.read_bytes()
    assert change(client, old, secrets.token_hex(20)).status_code == 409
    assert path.read_bytes() == original
    assert events(db, "admin_password") == [("denied",)]


def test_tempfile_failure_never_reports_success(isolated_admin, monkeypatch):
    import tempfile

    client, path, db, old = isolated_admin
    assert login(client, old).status_code == 200
    original = path.read_bytes()

    def refuse(*args, **kwargs):
        raise OSError("임시 파일 생성 거부")

    with monkeypatch.context() as scope:
        scope.setattr(tempfile, "mkstemp", refuse)
        response = change(client, old, secrets.token_hex(20))
    assert response.status_code == 409
    assert path.read_bytes() == original
    assert login(client, old).status_code == 200
    assert events(db, "admin_password") == [("denied",)]


def test_key_unknown_commit_does_not_issue_twice(isolated_admin, monkeypatch):
    client, _, db, old = isolated_admin
    assert login(client, old).status_code == 200
    original_commit = Session.commit
    original_scalar = Session.scalar
    committed = False

    def commit(session):
        nonlocal committed
        is_key = any(
            isinstance(item, LoginAuditEvent) and item.event_type == "api_key"
            for item in session.new
        )
        original_commit(session)
        if is_key:
            committed = True
            raise SQLAlchemyError("확인 응답 유실")

    def scalar(session, *args, **kwargs):
        if committed:
            raise SQLAlchemyError("재조회 실패")
        return original_scalar(session, *args, **kwargs)

    with monkeypatch.context() as scope:
        scope.setattr(Session, "commit", commit)
        scope.setattr(Session, "scalar", scalar)
        response = client.post(KEYS, json={"label": "demo"})
    assert response.status_code == 503
    assert response.json()["detail"]["code"] == "API_KEY_STATE_UNKNOWN"
    assert "key" not in response.json()
    assert len(client.get(KEYS).json()) == 1
    assert events(db, "api_key") == [("succeeded",)]


def _rotate_audit_tail():
    from uuid import uuid4

    from kor_travel_docker_manager.services.auth_service import prune_committed_audit

    with database.get_db_session() as session:
        session.add(
            LoginAuditEvent(audit_event_id=str(uuid4()), event_type="logout", outcome="succeeded")
        )
        session.commit()
        prune_committed_audit(session)


@pytest.mark.parametrize("operation", ["issue", "revoke", "issue_then_revoke"])
def test_key_commit_survives_pruning_before_recheck(isolated_admin, monkeypatch, operation):
    from kor_travel_docker_manager.services.public_api_key_service import revoke_public_api_key

    revoke = operation == "revoke"
    client, _, db, old = isolated_admin
    assert login(client, old).status_code == 200
    monkeypatch.setenv("KTDM_LOGIN_AUDIT_MAX_ROWS", "1")
    if revoke:
        first = client.post(KEYS, json={"label": "demo"}).json()
        url = KEYS + "/" + first["item"]["public_api_key_id"]
    original = Session.commit
    injected = False

    def commit(session):
        nonlocal injected
        key_event = any(
            isinstance(row, LoginAuditEvent) and row.event_type == "api_key" for row in session.new
        )
        original(session)
        if key_event and not injected:
            injected = True
            if operation == "issue_then_revoke":
                key_id = read(db, "select public_api_key_id from public_api_keys")[0][0]
                revoke_public_api_key(key_id, revoked_by="other")
            _rotate_audit_tail()
            raise SQLAlchemyError("감사 보존 정리 직후 커밋 응답 유실")

    monkeypatch.setattr(Session, "commit", commit)
    response = client.delete(url) if revoke else client.post(KEYS, json={"label": "demo"})
    assert injected
    assert events(db, "api_key") == []
    assert read(db, "select event_type from login_audit_events") == [("logout",)]
    if operation == "issue_then_revoke":
        assert response.status_code == 503
        assert response.json()["detail"]["code"] == "API_KEY_STATE_UNKNOWN"
        assert read(db, "select state from public_api_keys") == [("revoked",)]
        return
    assert response.status_code == 200
    key = first["key"] if revoke else response.json()["key"]
    assert public_api_key_is_valid(key) is not revoke


def test_password_reservation_ack_lost_finalizes_only_the_original_row(isolated_admin, monkeypatch):
    client, path, db, old = isolated_admin
    assert login(client, old).status_code == 200
    original = Session.commit
    before = path.read_bytes()
    ids = []

    def commit(session):
        pending = [
            item.audit_event_id
            for item in session.new
            if isinstance(item, LoginAuditEvent) and item.outcome == "pending"
        ]
        original(session)
        if pending:
            ids.extend(pending)
            raise SQLAlchemyError("감사 예약 확인 응답 유실")

    monkeypatch.setattr(Session, "commit", commit)
    new = secrets.token_hex(20)
    assert change(client, old, new).status_code == 503
    assert path.read_bytes() == before
    assert len(ids) == 1
    assert read(
        db,
        "select audit_event_id,outcome from login_audit_events where event_type='admin_password'",
    ) == [(ids[0], "denied")]
    assert login(client, new).status_code == 401
    assert login(client, old).status_code == 200


@pytest.mark.parametrize("fault", ["acquire", "unlock", "close"])
def test_password_lock_fault_tracks_actual_replacement(isolated_admin, monkeypatch, fault, caplog):
    import fcntl

    client, path, db, old = isolated_admin
    assert login(client, old).status_code == 200
    original, close = fcntl.flock, os.close
    locked = None
    injected = False

    def flock(fd, flags):
        nonlocal locked, injected
        if flags & fcntl.LOCK_EX:
            if fault == "acquire":
                injected = True
                raise OSError("잠금 획득 실패")
            locked = fd
        original(fd, flags)
        if fd == locked and flags == fcntl.LOCK_UN and fault == "unlock":
            injected = True
            raise OSError("잠금 해제 실패")

    def close_fd(fd):
        nonlocal injected
        close(fd)
        if fd == locked and fault == "close" and not injected:
            injected = True
            raise OSError("잠금 파일 정리 실패")

    new = secrets.token_hex(20)
    before = path.read_bytes()
    with monkeypatch.context() as scope:
        scope.setattr(fcntl, "flock", flock)
        scope.setattr(os, "close", close_fd)
        response = change(client, old, new)
    assert injected
    changed = fault != "acquire"
    assert response.status_code == (200 if changed else 409)
    assert (path.read_bytes() != before) is changed
    assert os.environ["KTDM_ADMIN_PASSWORD_HASH"] in path.read_text()
    assert login(client, old).status_code == (401 if changed else 200)
    assert login(client, new).status_code == (200 if changed else 401)
    assert events(db, "admin_password") == [("succeeded" if changed else "denied",)]
    assert ("변경 잠금 정리 실패" in caplog.text) is changed
