"""GM-05 회귀: 프록시 뒤 로그인 rate-limit 공유 버킷 감지.

check_login_rate_limit이 client IP 단일 키라, 신뢰되지 않은 엣지 프록시 뒤에서는
모든 WAN 클라이언트가 프록시 소켓 IP 하나로 수렴해 외부인이 관리자 로그인을 잠글 수
있다. 코드 측 방어는 (1) readiness가 이 misconfiguration을 노출하고, (2) 429 감사에
shared-IP bucket 사실을 남기는 것이다. 근본 해법은 prod 프록시 설정(문서).
"""

from __future__ import annotations

from pathlib import Path

import pytest
from starlette.requests import Request

from kor_travel_docker_manager.services.auth_service import (
    login_bucket_is_shared_fallback,
    trusted_proxy_posture,
)


def _request(*, client_ip: str, headers: list[tuple[bytes, bytes]] | None = None) -> Request:
    return Request(
        {
            "type": "http",
            "method": "POST",
            "path": "/api/v1/auth/login",
            "headers": headers or [],
            "client": (client_ip, 55555),
            "scheme": "http",
            "server": ("testserver", 80),
        }
    )


def test_shared_bucket_detected_when_xff_present_but_proxy_untrusted(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # 기본 신뢰 CIDR은 loopback 전용. 엣지 프록시가 WAN IP에서 접속하며 XFF를 붙였다.
    monkeypatch.delenv("KTDM_TRUSTED_PROXY_CIDRS", raising=False)
    monkeypatch.delenv("KTDM_TRUSTED_PROXY_SECRET", raising=False)
    req = _request(
        client_ip="203.0.113.9",  # 엣지 프록시(신뢰 대상 아님)
        headers=[(b"x-forwarded-for", b"198.51.100.5")],
    )
    assert login_bucket_is_shared_fallback(req) is True


@pytest.mark.parametrize(("lines", "expected"), [
    (["", "198.51.100.5"], True),
    (["198.51.100.5", ""], True),
    (["", " , "], False),
])
def test_shared_bucket_looks_at_every_forwarded_line(
    monkeypatch: pytest.MonkeyPatch, lines: list[str], expected: bool
) -> None:
    monkeypatch.delenv("KTDM_TRUSTED_PROXY_CIDRS", raising=False)
    monkeypatch.delenv("KTDM_TRUSTED_PROXY_SECRET", raising=False)
    req = _request(
        client_ip="203.0.113.9",
        headers=[(b"x-forwarded-for", line.encode()) for line in lines],
    )
    assert login_bucket_is_shared_fallback(req) is expected


def test_not_shared_bucket_when_no_forwarded_header(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("KTDM_TRUSTED_PROXY_CIDRS", raising=False)
    req = _request(client_ip="203.0.113.9")
    assert login_bucket_is_shared_fallback(req) is False


def test_not_shared_bucket_when_proxy_is_trusted(monkeypatch: pytest.MonkeyPatch) -> None:
    # 프록시 IP를 exact /32로 신뢰하면 XFF가 반영돼 per-client 버킷이 된다.
    monkeypatch.setenv("KTDM_TRUSTED_PROXY_CIDRS", "203.0.113.9/32")
    monkeypatch.delenv("KTDM_TRUSTED_PROXY_SECRET", raising=False)
    req = _request(
        client_ip="203.0.113.9",
        headers=[(b"x-forwarded-for", b"198.51.100.5")],
    )
    assert login_bucket_is_shared_fallback(req) is False


def test_posture_flags_loopback_only(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("KTDM_TRUSTED_PROXY_CIDRS", raising=False)
    monkeypatch.delenv("KTDM_TRUSTED_PROXY_SECRET", raising=False)
    posture = trusted_proxy_posture()
    assert posture["loopback_only"] is True
    assert posture["secret_set"] is False


def test_posture_flags_wide_cidr(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("KTDM_TRUSTED_PROXY_CIDRS", "10.0.0.0/24")
    posture = trusted_proxy_posture()
    assert posture["has_wide_cidr"] is True
    assert posture["loopback_only"] is False


def test_posture_exact_proxy_with_secret_is_clean(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("KTDM_TRUSTED_PROXY_CIDRS", "203.0.113.9/32")
    monkeypatch.setenv("KTDM_TRUSTED_PROXY_SECRET", "s3cret")
    posture = trusted_proxy_posture()
    assert posture["loopback_only"] is False
    assert posture["has_wide_cidr"] is False
    assert posture["secret_set"] is True


def _install_release(monkeypatch: pytest.MonkeyPatch, root: Path) -> None:
    (root / ".ktdm-source-revision").write_text("0" * 40)
    monkeypatch.setenv("KOR_TRAVEL_DOCKER_MANAGER_PROJECT_ROOT", str(root))


def test_readiness_warns_on_installed_loopback_only(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from kor_travel_docker_manager.services.deployment_readiness import (
        _check_login_rate_limit_proxy,
    )

    monkeypatch.delenv("KTDM_TRUSTED_PROXY_CIDRS", raising=False)
    monkeypatch.delenv("KTDM_TRUSTED_PROXY_SECRET", raising=False)
    _install_release(monkeypatch, tmp_path)
    check = _check_login_rate_limit_proxy()
    assert check.state == "warn"
    assert "rate limit" in check.detail


def test_readiness_ok_in_development(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    from kor_travel_docker_manager.services.deployment_readiness import (
        _check_login_rate_limit_proxy,
    )

    monkeypatch.delenv("KTDM_TRUSTED_PROXY_CIDRS", raising=False)
    monkeypatch.setenv("KOR_TRAVEL_DOCKER_MANAGER_PROJECT_ROOT", str(tmp_path))
    check = _check_login_rate_limit_proxy()
    assert check.state == "ok"


def test_readiness_ok_with_exact_proxy_and_secret(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from kor_travel_docker_manager.services.deployment_readiness import (
        _check_login_rate_limit_proxy,
    )

    monkeypatch.setenv("KTDM_TRUSTED_PROXY_CIDRS", "203.0.113.9/32")
    monkeypatch.setenv("KTDM_TRUSTED_PROXY_SECRET", "s3cret")
    _install_release(monkeypatch, tmp_path)
    check = _check_login_rate_limit_proxy()
    assert check.state == "ok"


def _record(peer: str, ages: list[int], *, success_age: int | None = None) -> None:
    import datetime
    from uuid import uuid4

    from kor_travel_docker_manager import database
    from kor_travel_docker_manager._time import utcnow
    from kor_travel_docker_manager.models import LoginAuditEvent
    from kor_travel_docker_manager.services import auth_service

    auth_service._ensure_db()
    rows = [("denied", "invalid_credentials", age) for age in ages]
    if success_age is not None:
        rows.append(("succeeded", "authenticated", success_age))
    with database.get_db_session() as session:
        session.query(LoginAuditEvent).filter(
            LoginAuditEvent.client_ip_hash == auth_service._hash_value(peer)).delete()
        session.add_all(LoginAuditEvent(
            audit_event_id=str(uuid4()), event_type="login", outcome=outcome, reason=reason,
            client_ip_hash=auth_service._hash_value(peer), occurred_at=utcnow() - datetime.timedelta(seconds=age),
        ) for outcome, reason, age in rows)
        session.commit()


def _previous_retry_after(ages: list[int], success_age: int | None) -> int | None:
    """공용 부품을 맞추기 전의 규칙. 지금 코드의 상수를 쓰지 않아야 기준이 바뀐 것도 잡는다."""

    counted = [age for age in ages if age < 600 and (success_age is None or age < success_age)]
    return max(600 - max(counted), 1) if len(counted) >= 5 else None


_HISTORIES = [
    ([0] * 4, None), ([0] * 5, None), ([0] * 19, None), ([0] * 20, None),
    ([90] * 5, None), ([590] * 5, None), ([610] * 20, None),
    ([500, 400, 300, 200, 100], None), ([500, 400, 300, 200, 100, 50, 10], None), ([550, 20, 20, 20, 20], None),
    ([100] * 20, 50), ([100] * 20 + [10] * 4, 50), ([10] * 5, 50),
]


@pytest.mark.parametrize(("ages", "success_age"), _HISTORIES)
@pytest.mark.parametrize(("trusted", "headers"), [
    ("", []),
    ("", [(b"x-forwarded-for", b"198.51.100.5")]),
    ("", [(b"x-forwarded-for", b"198.51.100.5, 198.51.100.6")]),
    ("", [(b"x-forwarded-for", b"198.51.100.5"), (b"x-forwarded-for", b"198.51.100.6")]),
    ("", [(b"x-real-ip", b"198.51.100.5")]),
    ("192.0.2.254/32", [(b"x-forwarded-for", b"198.51.100.5")]),  # 믿는 프록시가 아닌 곳에서 직접 온 요청
    ("192.0.2.254/32", [(b"x-ktdm-proxy-secret", b"guess"), (b"x-forwarded-for", b"198.51.100.5")]),
])
def test_no_untrusted_request_gets_a_looser_limit_than_before(
    monkeypatch: pytest.MonkeyPatch, trusted: str, headers: list[tuple[bytes, bytes]],
    ages: list[int], success_age: int | None,
) -> None:
    from kor_travel_docker_manager.services.auth_service import check_login_rate_limit

    monkeypatch.setenv("KTDM_TRUSTED_PROXY_CIDRS", trusted)
    monkeypatch.setenv("KTDM_TRUSTED_PROXY_SECRET", "s3cret" if trusted else "")
    peer = "192.0.2.201"
    _record(peer, ages, success_age=success_age)
    before = _previous_retry_after(ages, success_age)
    after = check_login_rate_limit(_request(client_ip=peer, headers=headers))
    if before is None:
        assert after is None
    else:
        # 기다릴 시간은 전과 같거나 길다(기록과 확인 사이의 몇 초는 뺀다).
        assert after is not None and after >= before - 5


def test_changing_the_forwarded_address_does_not_start_a_new_count(monkeypatch: pytest.MonkeyPatch) -> None:
    from kor_travel_docker_manager.services.auth_service import (
        LOGIN_FAILURE_LIMIT,
        check_login_rate_limit,
    )

    monkeypatch.delenv("KTDM_TRUSTED_PROXY_CIDRS", raising=False)
    monkeypatch.delenv("KTDM_TRUSTED_PROXY_SECRET", raising=False)
    peer = "192.0.2.202"
    _record(peer, [0] * LOGIN_FAILURE_LIMIT)
    for forwarded in (b"198.51.100.5", b"198.51.100.6", b"127.0.0.1"):
        assert check_login_rate_limit(_request(client_ip=peer, headers=[(b"x-forwarded-for", forwarded)])) is not None
    assert check_login_rate_limit(_request(client_ip="192.0.2.203")) is None


def test_attempts_from_one_address_are_verified_one_at_a_time() -> None:
    from kor_travel_docker_manager.services.auth_service import login_attempt

    first, other = _request(client_ip="192.0.2.204"), _request(client_ip="192.0.2.205")
    with login_attempt(first) as retry_after:
        assert retry_after is None
        with login_attempt(first) as overlapped:
            assert overlapped == 1
        # 겹친 시도가 끝나도 먼저 온 시도의 자리는 남는다.
        with login_attempt(first) as still_overlapped:
            assert still_overlapped == 1
        with login_attempt(other) as separate:
            assert separate is None
    with pytest.raises(RuntimeError), login_attempt(first):
        raise RuntimeError
    with login_attempt(first) as after_error:
        assert after_error is None


@pytest.mark.parametrize(("left", "right", "same"), [
    ("2001:db8:1:2::1", "2001:db8:1:2:ffff:ffff:ffff:ffff", True),
    ("2001:db8:1:2::1", "2001:0DB8:1:2::1%eth0", True),
    ("2001:db8:1:2::1", "2001:db8:1:3::1", False),
    ("::ffff:198.51.100.5", "198.51.100.5", True),
    ("198.51.100.5", "198.51.100.6", False),
    ("198.51.100.5:51234", "198.51.100.5", True),
    ("[2001:db8:1:2::1]:51234", "2001:db8:1:2::2", True),
    ("[2001:db8:1:2::1]", "2001:db8:1:3::1", False),
    ("testclient", "testclient", True),
])
def test_one_visitor_is_one_ipv4_address_or_one_ipv6_network(left: str, right: str, same: bool) -> None:
    from kor_travel_docker_manager.services.auth_service import _client_ip_hash

    assert (_client_ip_hash(_request(client_ip=left)) == _client_ip_hash(_request(client_ip=right))) is same


def _reasons(request: Request) -> list[str]:
    from kor_travel_docker_manager import database
    from kor_travel_docker_manager.models import LoginAuditEvent
    from kor_travel_docker_manager.services import auth_service

    with database.get_db_session() as session:
        rows = session.query(LoginAuditEvent).filter(
            LoginAuditEvent.client_ip_hash == auth_service._client_ip_hash(request)).order_by(LoginAuditEvent.id)
        return [row.reason for row in rows]


def _login_result(request: Request, reason: str) -> None:
    from kor_travel_docker_manager.services.auth_service import record_login_result

    record_login_result(request, event_type="login", outcome="succeeded" if reason == "authenticated" else "denied",
                        reason=reason)


def test_repeated_denials_of_one_visitor_are_counted_in_one_row() -> None:
    import datetime

    from kor_travel_docker_manager import database
    from kor_travel_docker_manager.models import LoginAuditEvent
    from kor_travel_docker_manager.services import auth_service

    first, other = _request(client_ip="192.0.2.50"), _request(client_ip="192.0.2.51")
    _record("192.0.2.50", [])
    _record("192.0.2.51", [])
    for _ in range(12):
        _login_result(first, "rate_limited")
    _login_result(other, "rate_limited")
    assert _reasons(first) == ["rate_limited", "records_dropped.11"]
    assert _reasons(other) == ["rate_limited"]
    # 1분이 지나면 다시 한 줄을 남긴다. 앞의 건수는 그대로다.
    with database.get_db_session() as session:
        for row in session.query(LoginAuditEvent).filter(
                LoginAuditEvent.client_ip_hash == auth_service._client_ip_hash(first)):
            row.occurred_at -= datetime.timedelta(seconds=61)
        session.commit()
    for _ in range(3):
        _login_result(first, "rate_limited")
    assert _reasons(first) == ["rate_limited", "records_dropped.11", "rate_limited", "records_dropped.2"]


def test_wrong_passwords_are_always_recorded_because_the_limit_counts_them() -> None:
    from kor_travel_docker_manager.services.auth_service import (
        LOGIN_FAILURE_LIMIT,
        check_login_rate_limit,
    )

    visitor = _request(client_ip="192.0.2.52")
    _record("192.0.2.52", [])
    for _ in range(LOGIN_FAILURE_LIMIT):
        assert check_login_rate_limit(visitor) is None
        _login_result(visitor, "invalid_credentials")
    assert _reasons(visitor) == ["invalid_credentials"] * LOGIN_FAILURE_LIMIT
    assert check_login_rate_limit(visitor) is not None


def test_a_saved_failure_counts_once_when_the_cleanup_after_it_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    from sqlalchemy.exc import OperationalError

    from kor_travel_docker_manager.services import auth_service

    visitor = _request(client_ip="192.0.2.54")
    _record("192.0.2.54", [])

    def broken(_session) -> None:
        raise OperationalError("delete", {}, Exception("locked"))

    monkeypatch.setattr(auth_service, "_prune_login_audit_events", broken)
    for _ in range(auth_service.LOGIN_FAILURE_LIMIT):
        assert auth_service.check_login_rate_limit(visitor) is None
        _login_result(visitor, "invalid_credentials")
    assert auth_service.check_login_rate_limit(visitor) is not None
    assert _reasons(visitor) == ["invalid_credentials"] * auth_service.LOGIN_FAILURE_LIMIT


def test_a_login_that_worked_clears_saved_failures_even_when_it_cannot_be_saved(monkeypatch: pytest.MonkeyPatch) -> None:
    from sqlalchemy.exc import OperationalError

    from kor_travel_docker_manager.services import auth_service

    visitor, other = _request(client_ip="192.0.2.55"), _request(client_ip="192.0.2.56")
    for request in (visitor, other):
        _record(request.client.host, [])
        for _ in range(auth_service.LOGIN_FAILURE_LIMIT - 1):
            _login_result(request, "invalid_credentials")

    def broken(*_args, **_kwargs):
        raise OperationalError("insert", {}, Exception("disk full"))

    with monkeypatch.context() as patch:
        patch.setattr(auth_service, "record_login_audit_event", broken)
        _login_result(visitor, "authenticated")
    for request in (visitor, other):
        _login_result(request, "invalid_credentials")
    assert auth_service.check_login_rate_limit(visitor) is None
    assert auth_service.check_login_rate_limit(other) is not None


def test_a_record_that_cannot_be_saved_changes_neither_the_result_nor_the_limit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from sqlalchemy.exc import OperationalError

    from kor_travel_docker_manager.services import auth_service

    visitor, other = _request(client_ip="2001:db8:9:9::1"), _request(client_ip="192.0.2.53")

    def broken(*_args, **_kwargs):
        raise OperationalError("insert", {}, Exception("disk full"))

    monkeypatch.setattr(auth_service, "record_login_audit_event", broken)
    for _ in range(auth_service.LOGIN_FAILURE_LIMIT):
        assert auth_service.check_login_rate_limit(visitor) is None
        _login_result(visitor, "invalid_credentials")
    assert auth_service.check_login_rate_limit(_request(client_ip="2001:db8:9:9::2")) is not None
    assert auth_service.check_login_rate_limit(other) is None
    _login_result(visitor, "authenticated")
    assert auth_service.check_login_rate_limit(visitor) is None


def test_login_is_refused_while_the_failure_count_cannot_be_read(monkeypatch: pytest.MonkeyPatch) -> None:
    from fastapi import HTTPException
    from sqlalchemy.exc import OperationalError

    from kor_travel_docker_manager.services import auth_service

    def broken(_request: Request) -> None:
        raise OperationalError("select", {}, Exception("locked"))

    monkeypatch.setattr(auth_service, "check_login_rate_limit", broken)
    visitor = _request(client_ip="192.0.2.54")
    for _ in range(2):  # 자리도 돌려준다
        with pytest.raises(HTTPException) as caught, auth_service.login_attempt(visitor):
            pytest.fail("비밀번호를 확인했다")
        assert caught.value.status_code == 503 and caught.value.detail["code"] == "AUTH_UNAVAILABLE"
