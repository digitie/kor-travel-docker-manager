import base64
import datetime
import hashlib
import hmac
import ipaddress
import json
import logging
import os
import secrets
import threading
from collections.abc import Iterator
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass
from typing import Annotated
from uuid import uuid4

from fastapi import HTTPException, Request, Response, Security, WebSocket, status
from fastapi.security import APIKeyCookie
from sqlalchemy import delete, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from kor_travel_docker_manager import database
from kor_travel_docker_manager._time import utc_iso, utcnow
from kor_travel_docker_manager.models import AdminSession, Base, LoginAuditEvent
from kor_travel_docker_manager.services._common.auth import constant_time_equal, peer_in_networks
from kor_travel_docker_manager.services._common.client_ip import parse_ip
from kor_travel_docker_manager.services._common.origins import normalize_origin
from kor_travel_docker_manager.services._common.request_id import current_request_id

logger = logging.getLogger(__name__)

SESSION_COOKIE_NAME = "ktdm_admin_session"
# OpenAPI에 인증 방식을 적기 위한 선언이다(Common openapi M8). 검사는 `require_admin_session`이 한다.
_SESSION_COOKIE_SCHEME = APIKeyCookie(name=SESSION_COOKIE_NAME, scheme_name="AdminSession", auto_error=False)
SESSION_TTL_SECONDS = 8 * 60 * 60
SESSION_AUDIENCE = "kor-travel-docker-manager-dashboard"
SESSION_VERSION = 1
PASSWORD_HASH_ALGORITHM = "pbkdf2_sha256"
PASSWORD_HASH_ITERATIONS = 310_000
PASSWORD_SALT_BYTES = 16
SESSION_ID_BYTES = 32
SESSION_SECRET_MIN_LENGTH = 32
LOGIN_FAILURE_LIMIT = 5
LOGIN_FAILURE_WINDOW_SECONDS = 10 * 60
LOGIN_AUDIT_MAX_ROWS = 5000
# brute-force 카운트로 집계하는 로그인 실패 사유(rate_limited 응답 행은 제외).
LOGIN_FAILURE_REASONS = ("invalid_credentials", "misconfigured")
# 제한에 걸린 로그인은 접속자마다 이 시간에 한 줄만 남기고, 나머지는 건수만 한 줄에 센다(Common 관리자 표준 AC-21).
# 위 두 사유는 로그인 제한이 행을 세므로 줄이지 않는다.
LOGIN_DENIED_RECORD_SECONDS = 60
DROPPED_REASON = "records_dropped"
TRUSTED_PROXY_SECRET_HEADER = "x-ktdm-proxy-secret"
DEFAULT_FRONTEND_ORIGINS = ("http://localhost:12905", "http://127.0.0.1:12905")
DEFAULT_TRUSTED_PROXY_CIDRS = ("127.0.0.1/32", "::1/128")

_db_initialized = False
_db_engine_id: int | None = None
_login_buckets_in_use: set[str | None] = set()
_login_buckets_lock = threading.Lock()
#: 저장하지 못한 로그인 실패의 때. 저장이 안 되는 동안에도 로그인 제한이 이어지게 함께 센다.
_unrecorded_failures: dict[str | None, list[datetime.datetime]] = {}
#: 저장하지 못한 로그인 성공의 때. 그 전의 실패는 저장된 것도 더 세지 않는다.
_unrecorded_successes: dict[str | None, datetime.datetime] = {}
_login_records_lock = threading.Lock()


@dataclass(frozen=True, slots=True)
class AdminSessionContext:
    username: str
    session_id_hash: str
    expires_at: datetime.datetime


def admin_username() -> str:
    return os.environ.get("KTDM_ADMIN_USERNAME", "admin").strip() or "admin"


def hash_password_for_env(password: str) -> str:
    salt = secrets.token_bytes(PASSWORD_SALT_BYTES)
    digest = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt,
        PASSWORD_HASH_ITERATIONS,
    )
    return ":".join(
        (
            PASSWORD_HASH_ALGORITHM,
            str(PASSWORD_HASH_ITERATIONS),
            _base64url_encode(salt),
            _base64url_encode(digest),
        )
    )


def verify_admin_password(username: str, password: str) -> str:
    """호출 시마다 `os.environ`에서 hash를 읽는다.

    이 성질이 `POST /api/v1/admin/password`가 재기동 없이 즉시 적용되는 근거이므로
    모듈 상수로 캐시하지 않는다.
    """

    expected_username = admin_username()
    password_hash = os.environ.get("KTDM_ADMIN_PASSWORD_HASH", "").strip()
    session_secret = _session_secret()
    if not password_hash or session_secret is None:
        return "misconfigured"
    # 사용자명이 불일치하더라도 PBKDF2 검증을 항상 수행한다. 사용자명 불일치 시 즉시 반환하면
    # 응답 시간이 사용자명 일치 여부에 의존해 username 열거 타이밍 사이드채널이 된다.
    username_ok = hmac.compare_digest(
        username.strip().encode("utf-8"), expected_username.encode("utf-8")
    )
    password_ok = _verify_password(password, password_hash)
    return "ok" if (username_ok and password_ok) else "invalid"


def require_frontend_origin(request: Request) -> None:
    if not _origin_allowed(request.headers.get("origin")):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="INVALID_ORIGIN")


def websocket_origin_allowed(websocket: WebSocket) -> bool:
    return _origin_allowed(websocket.headers.get("origin"))


def _origin_allowed(origin: str | None) -> bool:
    normalized = _normalize_origin(origin) if origin else None
    return normalized is not None and normalized in allowed_frontend_origins()


def allowed_frontend_origins() -> tuple[str, ...]:
    raw = os.environ.get("KTDM_FRONTEND_ORIGINS") or os.environ.get("KTDM_CORS_ALLOW_ORIGINS")
    if not raw or raw.strip() == "*":
        return DEFAULT_FRONTEND_ORIGINS
    items = [item for item in raw.split(",") if item.strip() and item.strip() != "*"]
    if not items:
        return DEFAULT_FRONTEND_ORIGINS
    # 형식이 틀린 항목(경로·쿼리·userinfo 포함 등)은 어떤 브라우저 Origin과도 맞을 수 없으므로 뺀다.
    # 명시한 항목이 전부 틀렸으면 기본 localhost 목록으로 넓히지 않고 빈 목록(전부 거부)을 둔다 —
    # 예전에도 틀린 항목은 어떤 Origin과도 맞지 않아 같은 결과였다.
    return tuple(
        normalized
        for item in items
        # 설정값은 탭·개행이 섞일 수 있다 — 고정 사본은 공백만 벗기므로 여기서 먼저 벗긴다.
        if (normalized := _normalize_origin(item.strip())) is not None
    )


def create_admin_session(request: Request, response: Response, username: str) -> AdminSessionContext:
    _ensure_db()
    secret = _require_session_secret()
    now = utcnow()
    expires_at = now + datetime.timedelta(seconds=SESSION_TTL_SECONDS)
    session_id = _base64url_encode(secrets.token_bytes(SESSION_ID_BYTES))
    session_id_hash = _hash_value(session_id)
    payload = {
        "aud": SESSION_AUDIENCE,
        "exp": int(expires_at.timestamp()),
        "fp": _session_fingerprint(request, secret),
        "iat": int(now.timestamp()),
        "sid": session_id,
        "sub": username,
        "v": SESSION_VERSION,
    }
    payload_part = _base64url_encode(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    cookie_value = f"{payload_part}.{_sign(payload_part, secret)}"
    with database.get_db_session() as session:
        session.add(
            AdminSession(
                session_id_hash=session_id_hash,
                username=username,
                expires_at=expires_at,
                client_ip_hash=_client_ip_hash(request),
                user_agent_hash=_user_agent_hash(request),
                origin=_safe_header(request.headers.get("origin"), 255),
            )
        )
        session.commit()
    response.set_cookie(
        SESSION_COOKIE_NAME,
        cookie_value,
        httponly=True,
        max_age=SESSION_TTL_SECONDS,
        path="/",
        samesite="strict",
        secure=_is_https(request),
    )
    return AdminSessionContext(username=username, session_id_hash=session_id_hash, expires_at=expires_at)


def require_admin_session(
    request: Request, cookie: Annotated[str | None, Security(_SESSION_COOKIE_SCHEME)] = None,
) -> AdminSessionContext:
    require_frontend_origin(request)
    context = validate_session_cookie(cookie, request)
    if context is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="AUTH_REQUIRED")
    return context


def validate_session_cookie(value: str | None, request: Request | WebSocket) -> AdminSessionContext | None:
    _ensure_db()
    secret = _session_secret()
    if not value or secret is None:
        return None
    payload = _decode_session_cookie(value, secret)
    if payload is None:
        return None
    now = utcnow()
    now_epoch = int(now.timestamp())
    if payload.get("aud") != SESSION_AUDIENCE or payload.get("v") != SESSION_VERSION:
        return None
    if payload.get("sub") != admin_username():
        return None
    if not isinstance(payload.get("exp"), int) or payload["exp"] <= now_epoch:
        return None
    if not isinstance(payload.get("iat"), int) or payload["iat"] > now_epoch + 60:
        return None
    if not isinstance(payload.get("sid"), str) or not payload["sid"]:
        return None
    if payload.get("fp") != _session_fingerprint(request, secret):
        return None
    session_id_hash = _hash_value(payload["sid"])
    with database.get_db_session() as session:
        row = session.scalars(
            select(AdminSession).where(AdminSession.session_id_hash == session_id_hash)
        ).first()
        if row is None or row.revoked_at is not None or row.expires_at <= now:
            return None
        return AdminSessionContext(
            username=row.username,
            session_id_hash=row.session_id_hash,
            expires_at=row.expires_at,
        )


def revoke_admin_session(value: str | None, request: Request) -> str | None:
    _ensure_db()
    secret = _session_secret()
    if not value or secret is None:
        return None
    payload = _decode_session_cookie(value, secret)
    if payload is None or not isinstance(payload.get("sid"), str):
        return None
    session_id_hash = _hash_value(payload["sid"])
    with database.get_db_session() as session:
        row = session.scalars(
            select(AdminSession).where(AdminSession.session_id_hash == session_id_hash)
        ).first()
        if row is not None and row.revoked_at is None:
            row.revoked_at = utcnow()
            session.commit()
    return session_id_hash


def expire_admin_cookie(request: Request, response: Response) -> None:
    response.delete_cookie(
        SESSION_COOKIE_NAME,
        path="/",
        httponly=True,
        samesite="strict",
        secure=_is_https(request),
    )


def check_login_rate_limit(request: Request) -> int | None:
    """최근 로그인 실패 횟수를 감사 로그(durable, 워커 공유)에서 계산해 제한한다.

    인메모리 카운터와 달리 백엔드 재시작·다중 워커에서도 유지된다. 동일 client IP 해시의
    마지막 로그인 성공 이후 실패만 집계해, 성공 시 카운터가 리셋되는 효과를 보존한다.
    실패 행(invalid_credentials/misconfigured)은 호출부의 record_login_audit_event 가 남기므로
    별도 카운터 기록이 필요 없다.
    """
    _ensure_db()
    client_hash = _client_ip_hash(request)
    if client_hash is None:
        return None
    now = utcnow()
    window_start = now - datetime.timedelta(seconds=LOGIN_FAILURE_WINDOW_SECONDS)
    with database.get_db_session() as session:
        last_success = session.scalars(
            select(LoginAuditEvent.occurred_at)
            .where(
                LoginAuditEvent.client_ip_hash == client_hash,
                LoginAuditEvent.event_type == "login",
                LoginAuditEvent.outcome == "succeeded",
                LoginAuditEvent.occurred_at >= window_start,
            )
            .order_by(LoginAuditEvent.occurred_at.desc())
            .limit(1)
        ).first()
        with _login_records_lock:
            unrecorded_success = _unrecorded_successes.get(client_hash)
        effective_start = max(filter(None, (window_start, last_success, unrecorded_success)))
        failure_times = session.scalars(
            select(LoginAuditEvent.occurred_at)
            .where(
                LoginAuditEvent.client_ip_hash == client_hash,
                LoginAuditEvent.event_type == "login",
                LoginAuditEvent.reason.in_(LOGIN_FAILURE_REASONS),
                LoginAuditEvent.occurred_at > effective_start,
            )
            .order_by(LoginAuditEvent.occurred_at.asc())
        ).all()
    with _login_records_lock:
        unrecorded = [at for at in _unrecorded_failures.get(client_hash, ()) if at > effective_start]
    failure_times = sorted([*failure_times, *unrecorded])
    if len(failure_times) < LOGIN_FAILURE_LIMIT:
        return None
    # 창 안에 남는 실패가 한도보다 적어지는 때.
    oldest = failure_times[-LOGIN_FAILURE_LIMIT]
    retry_after = int(
        (oldest + datetime.timedelta(seconds=LOGIN_FAILURE_WINDOW_SECONDS) - now).total_seconds()
    )
    return max(retry_after, 1)


@contextmanager
def login_attempt(request: Request) -> Iterator[int | None]:
    """로그인 시도 하나를 감싸고, 막아야 하면 다시 시도할 때까지의 초를 준다.

    확인과 실패 기록 사이에 같은 주소의 다른 시도가 끼면 함께 확인을 통과해 한도를 넘긴다. 그래서 주소마다 한 번에
    하나만 검증하고, 겹친 시도는 1초 뒤로 돌린다. 이 자리는 프로세스 안에서만 지킨다.
    """

    bucket = _client_ip_hash(request)
    with _login_buckets_lock:
        busy = bucket in _login_buckets_in_use
        if not busy:
            _login_buckets_in_use.add(bucket)
    if busy:
        yield 1
        return
    try:
        try:
            retry_after = check_login_rate_limit(request)
        except SQLAlchemyError as exc:
            # 몇 번 틀렸는지 모르면 비밀번호를 확인하지 않는다. 실패로 세지도 않는다.
            logger.error("로그인 실패 횟수를 읽지 못했습니다: %s", type(exc).__name__)
            raise HTTPException(
                status_code=503,
                detail={
                    "code": "AUTH_UNAVAILABLE",
                    "message": "로그인 기록을 읽지 못했습니다. 잠시 후 다시 시도하세요.",
                },
            ) from exc
        yield retry_after
    finally:
        with _login_buckets_lock:
            _login_buckets_in_use.discard(bucket)


def record_login_result(request: Request, *, event_type: str, outcome: str, reason: str, **fields) -> None:
    """로그인, 로그아웃, 비밀번호 변경의 결과를 남긴다. 저장하지 못해도 그 결과는 바뀌지 않는다."""

    client_hash = _client_ip_hash(request)
    try:
        if reason != "rate_limited" or not _counted_as_dropped(client_hash):
            record_login_audit_event(request, event_type=event_type, outcome=outcome, reason=reason, **fields)
    except SQLAlchemyError as exc:
        logger.error("로그인 기록을 저장하지 못했습니다(%s, %s): %s", event_type, reason, type(exc).__name__)
        if event_type == "login" and reason in LOGIN_FAILURE_REASONS:
            _remember_unrecorded_failure(client_hash)
        elif event_type == "login" and outcome == "succeeded":
            _remember_unrecorded_success(client_hash)
    if event_type == "login" and outcome == "succeeded":
        with _login_records_lock:
            _unrecorded_failures.pop(client_hash, None)


def _remember_unrecorded_success(client_hash: str | None) -> None:
    now = utcnow()
    window_start = now - datetime.timedelta(seconds=LOGIN_FAILURE_WINDOW_SECONDS)
    with _login_records_lock:
        for key in [key for key, at in _unrecorded_successes.items() if at <= window_start]:
            del _unrecorded_successes[key]
        _unrecorded_successes[client_hash] = now


def _remember_unrecorded_failure(client_hash: str | None) -> None:
    now = utcnow()
    window_start = now - datetime.timedelta(seconds=LOGIN_FAILURE_WINDOW_SECONDS)
    with _login_records_lock:
        for key, times in list(_unrecorded_failures.items()):
            kept = [at for at in times if at > window_start]
            if kept:
                _unrecorded_failures[key] = kept
            else:
                del _unrecorded_failures[key]
        _unrecorded_failures.setdefault(client_hash, []).append(now)


def _counted_as_dropped(client_hash: str | None) -> bool:
    """이 접속자의 거절을 방금 남겼으면 새로 적지 않고 버린 건수(`records_dropped.<건수>`)만 올린다."""

    _ensure_db()
    since = utcnow() - datetime.timedelta(seconds=LOGIN_DENIED_RECORD_SECONDS)

    def latest(session, *conditions) -> LoginAuditEvent | None:
        return session.scalars(
            select(LoginAuditEvent)
            .where(LoginAuditEvent.client_ip_hash == client_hash, LoginAuditEvent.event_type == "login", *conditions)
            .order_by(LoginAuditEvent.id.desc())
            .limit(1)
        ).first()

    with _login_records_lock, database.get_db_session() as session:
        kept = latest(session, LoginAuditEvent.reason == "rate_limited", LoginAuditEvent.occurred_at > since)
        if kept is None:
            return False
        dropped = latest(session, LoginAuditEvent.reason.startswith(f"{DROPPED_REASON}.", autoescape=True), LoginAuditEvent.id > kept.id)
        if dropped is None:
            dropped = LoginAuditEvent(
                audit_event_id=str(uuid4()), event_type="login", outcome="denied", client_ip_hash=client_hash,
                reason=f"{DROPPED_REASON}.0",
            )
            session.add(dropped)
        dropped.reason = f"{DROPPED_REASON}.{int(dropped.reason.rpartition('.')[2]) + 1}"
        session.commit()
    return True


def record_login_audit_event(
    request: Request,
    *,
    event_type: str,
    outcome: str,
    attempted_username: str | None = None,
    reason: str | None = None,
    next_path: str | None = None,
    session_id_hash: str | None = None,
    detail: dict[str, object] | None = None,
    transaction: Session | None = None,
    audit_id: str | None = None,
) -> None:
    """외부 트랜잭션을 받으면 호출자가 변경과 감사를 함께 확정한다."""
    _ensure_db()
    with (
        nullcontext(transaction) if transaction is not None else database.get_db_session()
    ) as session:
        session.add(
            LoginAuditEvent(
                audit_event_id=audit_id or str(uuid4()),
                event_type=event_type,
                outcome=outcome,
                attempted_username=_safe_value(attempted_username, 120),
                reason=_safe_value(reason, 80),
                next_path=_safe_value(next_path, 500),
                client_ip_hash=_client_ip_hash(request),
                user_agent_hash=_user_agent_hash(request),
                origin=_safe_header(request.headers.get("origin"), 255),
                request_path=_safe_value(str(request.url.path), 500),
                session_id_hash=session_id_hash,
                # GM-16: 호출부가 신경 쓰지 않아도 모든 감사 행이 그 요청의
                # HTTP 상관관계 ID를 갖도록 여기서 주입한다 — UI가 받은 오류
                # 응답의 request_id와 이 값이 같으면 감사 행과 직접 조인된다.
                # 키 이름을 "request_id"가 아니라 "http_request_id"로 둔다 —
                # runtime-pin 회전 요청 같은 도메인 객체는 자기 고유 id를 이미
                # "request_id"라는 이름으로 detail에 싣는다(routes.py의
                # RuntimePinRequest.request_id, 나중에 DELETE .../requests/{id}로
                # 그대로 넘겨야 하는 값). 같은 키 이름을 쓰면 dict unpacking에서
                # 뒤에 오는 이 값이 이겨 그 도메인 id를 조용히 지워 버린다 —
                # 적대적 리뷰가 실제로 재현해 찾은 결함이다.
                detail_json=json.dumps(
                    {**(detail or {}), "http_request_id": current_request_id()},
                    ensure_ascii=False,
                    sort_keys=True,
                ),
            )
        )
        if transaction is None:
            session.commit()
            prune_committed_audit(session)


def prune_committed_audit(session: Session) -> None:
    # 정리 실패가 이미 커밋한 변경의 실패로 보고되어서는 안 된다.
    try:
        _prune_login_audit_events(session)
    except SQLAlchemyError as exc:
        logger.error("오래된 로그인 기록을 정리하지 못했습니다: %s", type(exc).__name__)


def _login_audit_max_rows() -> int:
    raw = os.environ.get("KTDM_LOGIN_AUDIT_MAX_ROWS", str(LOGIN_AUDIT_MAX_ROWS))
    try:
        return int(raw)
    except (TypeError, ValueError):
        return LOGIN_AUDIT_MAX_ROWS


def _prune_login_audit_events(session) -> None:
    """감사 로그 테이블이 무한 증식하지 않도록 보존 상한 초과분(오래된 행)을 정리한다.

    로그아웃/오설정 로그인 등 미인증 경로도 감사 행을 남기므로, 상한이 없으면 테이블이
    무제한으로 커질 수 있다. ``KTDM_LOGIN_AUDIT_MAX_ROWS`` 로 상한을 조정할 수 있다(<=0 이면 비활성).
    """
    max_rows = _login_audit_max_rows()
    if max_rows <= 0:
        return
    # 비밀번호 변경의 유일한 영속 증거인 미확정 행은 결과 대조 전까지
    # 완료 건수에 포함하지 않고, 정리 시점에도 상태를 다시 확인한다.
    finalized = (LoginAuditEvent.event_type != "admin_password") | (
        LoginAuditEvent.outcome != "pending"
    )
    threshold_id = session.scalars(
        select(LoginAuditEvent.id)
        .where(finalized)
        .order_by(LoginAuditEvent.id.desc())
        .offset(max_rows - 1)
        .limit(1)
    ).first()
    if threshold_id is None:
        return
    session.execute(delete(LoginAuditEvent).where(LoginAuditEvent.id < threshold_id, finalized))
    session.commit()


def list_login_audit_events(
    *, limit: int = 100, event_type: str | None = None, outcome: str | None = None
) -> list[dict[str, object]]:
    _ensure_db()
    with database.get_db_session() as session:
        stmt = select(LoginAuditEvent).order_by(LoginAuditEvent.occurred_at.desc()).limit(limit)
        if event_type:
            stmt = stmt.where(LoginAuditEvent.event_type == event_type)
        if outcome:
            stmt = stmt.where(LoginAuditEvent.outcome == outcome)
        rows = session.scalars(stmt).all()
        return [
            {
                "audit_event_id": row.audit_event_id,
                "occurred_at": utc_iso(row.occurred_at),
                "event_type": row.event_type,
                "outcome": row.outcome,
                "attempted_username": row.attempted_username,
                "reason": row.reason,
                "next_path": row.next_path,
                "client_ip_hash": row.client_ip_hash,
                "user_agent_hash": row.user_agent_hash,
                "origin": row.origin,
                "request_path": row.request_path,
                "session_id_hash": row.session_id_hash,
                "detail": json.loads(row.detail_json or "{}"),
            }
            for row in rows
        ]


def sanitize_local_path(value: str | None, fallback: str = "/") -> str:
    if not value:
        return fallback
    if not value.startswith("/") or value.startswith("//") or "\\" in value:
        return fallback
    return value[:500]


def _ensure_db() -> None:
    global _db_engine_id, _db_initialized
    engine_id = id(database.engine)
    if _db_initialized and _db_engine_id == engine_id:
        return
    Base.metadata.create_all(bind=database.engine)
    _db_initialized = True
    _db_engine_id = engine_id


def _verify_password(password: str, encoded: str) -> bool:
    delimiter = "$" if "$" in encoded else ":"
    parts = encoded.split(delimiter)
    if len(parts) != 4 or parts[0] != PASSWORD_HASH_ALGORITHM:
        return False
    try:
        iterations = int(parts[1])
        salt = _base64url_decode(parts[2])
        expected = _base64url_decode(parts[3])
    except (ValueError, TypeError):
        return False
    if iterations < 100_000:
        return False
    actual = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    return hmac.compare_digest(actual, expected)


def _decode_session_cookie(value: str, secret: str) -> dict[str, object] | None:
    parts = value.split(".")
    if len(parts) != 2:
        return None
    payload_part, signature = parts
    if not hmac.compare_digest(_sign(payload_part, secret), signature):
        return None
    try:
        payload = json.loads(_base64url_decode(payload_part).decode("utf-8"))
    except (ValueError, json.JSONDecodeError, UnicodeDecodeError):
        return None
    return payload if isinstance(payload, dict) else None


def _session_secret() -> str | None:
    value = os.environ.get("KTDM_SESSION_SECRET", "").strip()
    return value if len(value) >= SESSION_SECRET_MIN_LENGTH else None


def _require_session_secret() -> str:
    secret = _session_secret()
    if secret is None:
        # bare 문자열이면 frontend/src/lib/api.ts의 parseErrorBody가 `code`를 꺼내지 못해
        # humanizeError가 이 machine token을 그대로 사용자에게 보여준다(auth.py의 동일 코드
        # 수정과 같은 사유). verify_admin_password가 로그인 경로에서 먼저 이 조건을 걸러내
        # 지금은 도달하지 않지만, create_admin_session의 다른 호출부나 두 검사 사이 TOCTOU
        # 창이 생기면 이 경로도 같은 형태의 봉투여야 한다.
        raise HTTPException(
            status_code=503,
            detail={
                "code": "AUTH_MISCONFIGURED",
                "message": "관리자 인증 설정이 완전하지 않습니다.",
            },
        )
    return secret


def _session_fingerprint(request: Request | WebSocket, secret: str) -> str:
    user_agent = (request.headers.get("user-agent") or "")[:300]
    return _sign(f"fingerprint:{user_agent}", secret)


def _sign(value: str, secret: str) -> str:
    digest = hmac.new(secret.encode("utf-8"), value.encode("utf-8"), hashlib.sha256).digest()
    return _base64url_encode(digest)


def _hash_value(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _client_ip_hash(request: Request) -> str | None:
    client_ip = _client_ip(request)
    return _hash_value(_client_bucket(client_ip)) if client_ip else None


def _client_bucket(client_ip: str) -> str:
    """한 접속자로 셀 묶음. IPv4는 주소 하나, IPv6는 한 회선이 받는 `/64`다(Common `clientIpBucket`과 같은 규칙)."""

    address = parse_ip(client_ip)
    if address is None:
        return client_ip
    if address.version == 4:
        return str(address)
    return str(ipaddress.ip_network((int(address), 64), strict=False))


def _user_agent_hash(request: Request) -> str | None:
    user_agent = request.headers.get("user-agent")
    return _hash_value(user_agent[:500]) if user_agent else None


def _forwarded_for(request: Request) -> list[str]:
    """`X-Forwarded-For`의 비어 있지 않은 값을 온 순서대로 준다.

    같은 이름의 헤더가 여러 줄이면 이어 붙인 한 줄과 같다(RFC 9110 §5.3).
    """

    joined = ",".join(request.headers.getlist("x-forwarded-for"))
    return [part.strip() for part in joined.split(",") if part.strip()]


def _client_ip(request: Request) -> str | None:
    if _request_from_trusted_proxy(request):
        # 프록시가 붙인 값은 맨 끝에 있다.
        forwarded = _forwarded_for(request)
        if forwarded:
            return forwarded[-1][:128]
        real_ip = request.headers.get("x-real-ip")
        if real_ip:
            return real_ip.strip()[:128]
    return request.client.host if request.client else None


def _normalize_origin(value: str) -> str | None:
    """Common `normalize_origin`으로 설정값과 요청 Origin을 같은 형식으로 맞춘다.

    LAN·로컬 대시보드가 http로 접속하므로 http를 허용한다. 기본 포트(:80·:443)는 브라우저가
    보내는 Origin처럼 생략한다. 형식이 틀리면 None — 허용 목록과 절대 맞지 않는다.
    """

    return normalize_origin(value, http="allow")


def _safe_header(value: str | None, max_length: int) -> str | None:
    return _safe_value(value.strip() if value else None, max_length)


def _safe_value(value: str | None, max_length: int) -> str | None:
    if value is None:
        return None
    trimmed = value.strip()
    return trimmed[:max_length] if trimmed else None


def _is_https(request: Request) -> bool:
    forwarded = request.headers.get("x-forwarded-proto") if _request_from_trusted_proxy(request) else None
    if forwarded:
        return forwarded.split(",")[0].strip().lower() == "https"
    if request.url.scheme == "https":
        return True
    # TLS 종단 프록시(라우터의 HAProxy 등)가 신뢰되는 X-Forwarded-Proto를 주입하지 않아 백엔드에는
    # http로 보여도, 브라우저 Origin이 설정된 https 공개 origin(allowed_frontend_origins)과 일치하면
    # https 요청으로 간주해 세션 쿠키에 Secure 플래그를 부여한다. 브라우저가 보낸 Origin을
    # 화이트리스트와 대조하므로 위조 위험이 없고, LAN http origin은 https가 아니라 영향이 없다.
    origin = request.headers.get("origin")
    if origin:
        normalized = _normalize_origin(origin)
        if (
            normalized is not None
            and normalized.startswith("https://")
            and normalized in allowed_frontend_origins()
        ):
            return True
    return False


def _request_from_trusted_proxy(request: Request) -> bool:
    if request.client is None:
        return False
    if not peer_in_networks(request.client.host, _trusted_proxy_networks()):
        return False
    # KTDM_TRUSTED_PROXY_SECRET 가 설정되어 있으면, 신뢰 CIDR(기본 loopback) 매칭만으로는 부족하고
    # 리버스 프록시가 설정한 시크릿 헤더가 일치해야 X-Forwarded-* 를 신뢰한다. host 네트워크의 로컬
    # 프로세스가 loopback 출처로 X-Forwarded-* 를 위조하는 것을 차단한다(미설정 시 기존 동작 유지).
    secret = _trusted_proxy_secret()
    if secret is not None:
        provided = request.headers.get(TRUSTED_PROXY_SECRET_HEADER, "")
        return constant_time_equal(provided, secret)
    return True


def _trusted_proxy_secret() -> str | None:
    value = os.environ.get("KTDM_TRUSTED_PROXY_SECRET", "").strip()
    return value or None


def _trusted_proxy_networks() -> tuple[ipaddress._BaseNetwork, ...]:
    raw = os.environ.get("KTDM_TRUSTED_PROXY_CIDRS", ",".join(DEFAULT_TRUSTED_PROXY_CIDRS))
    networks: list[ipaddress._BaseNetwork] = []
    for item in raw.split(","):
        item = item.strip()
        if not item:
            continue
        try:
            networks.append(ipaddress.ip_network(item, strict=False))
        except ValueError:
            continue
    if not networks:
        return tuple(ipaddress.ip_network(item) for item in DEFAULT_TRUSTED_PROXY_CIDRS)
    return tuple(networks)


def login_bucket_is_shared_fallback(request: Request) -> bool:
    """이 요청의 rate-limit 버킷이 신뢰되지 않은 프록시 뒤에서 공유되는지 판정한다.

    엣지 프록시가 X-Forwarded-For를 붙여 보내는데 그 프록시가 신뢰 대상이 아니면,
    ``_client_ip``는 XFF를 무시하고 프록시의 소켓 IP 하나로 떨어진다 — 그러면 WAN의
    모든 클라이언트가 같은 버킷을 공유해, 외부인의 실패가 진짜 관리자까지
    잠글 수 있다(GM-05). 이 사실을 감사 detail에 남겨 운영자가 원인을 알게 한다.
    """

    has_forwarded = bool(_forwarded_for(request) or request.headers.get("x-real-ip"))
    return has_forwarded and not _request_from_trusted_proxy(request)


def trusted_proxy_posture() -> dict[str, object]:
    """신뢰 프록시 설정 자세를 요약한다(요청 무관, readiness 진단용).

    production에서 신뢰 CIDR이 loopback 전용이면 엣지 프록시의 XFF를 신뢰하지 못해
    per-IP rate limit이 공유 버킷으로 붕괴한다. 광역 CIDR(/24 등)은 LAN 피어의 XFF
    위조로 rate limit을 우회당하므로 secret 동반이 아니면 그것도 위험하다.
    """

    raw = os.environ.get("KTDM_TRUSTED_PROXY_CIDRS", "").strip()
    configured = [item.strip() for item in raw.split(",") if item.strip()]
    networks = _trusted_proxy_networks()
    loopback_only = all(net.is_loopback for net in networks)
    secret_set = _trusted_proxy_secret() is not None
    # /32(v4)·/128(v6) 이 아닌 광역 CIDR이 있는가.
    wide = any(
        (not net.is_loopback) and net.num_addresses > 1 for net in networks
    )
    return {
        "configured_cidrs": configured,
        "loopback_only": loopback_only,
        "secret_set": secret_set,
        "has_wide_cidr": wide,
    }


def _base64url_encode(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).decode("ascii").rstrip("=")


def _base64url_decode(value: str) -> bytes:
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))
