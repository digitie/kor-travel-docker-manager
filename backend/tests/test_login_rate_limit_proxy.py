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


def _fail(peer: str, count: int, *, seconds_ago: int = 0) -> None:
    import datetime
    from uuid import uuid4

    from kor_travel_docker_manager import database
    from kor_travel_docker_manager._time import utcnow
    from kor_travel_docker_manager.models import LoginAuditEvent
    from kor_travel_docker_manager.services import auth_service

    auth_service._ensure_db()
    with database.get_db_session() as session:
        session.add_all(LoginAuditEvent(
            audit_event_id=str(uuid4()), event_type="login", outcome="denied", reason="invalid_credentials",
            client_ip_hash=auth_service._hash_value(peer),
            occurred_at=utcnow() - datetime.timedelta(seconds=seconds_ago),
        ) for _ in range(count))
        session.commit()


def test_an_unknown_address_is_counted_together_with_a_short_window(monkeypatch: pytest.MonkeyPatch) -> None:
    from kor_travel_docker_manager.services import auth_service

    monkeypatch.delenv("KTDM_TRUSTED_PROXY_CIDRS", raising=False)
    monkeypatch.delenv("KTDM_TRUSTED_PROXY_SECRET", raising=False)
    peer = "192.0.2.201"
    behind_proxy = _request(client_ip=peer, headers=[(b"x-forwarded-for", b"198.51.100.5")])
    _fail(peer, auth_service.LOGIN_FAILURE_LIMIT)
    # 주소를 아는 접속은 막히지만, 여럿이 함께 쓰는 묶음은 아직 막히지 않는다.
    assert auth_service.check_login_rate_limit(_request(client_ip=peer)) is not None
    assert auth_service.check_login_rate_limit(behind_proxy) is None
    _fail(peer, auth_service.SHARED_LOGIN_FAILURE_LIMIT - auth_service.LOGIN_FAILURE_LIMIT)
    retry_after = auth_service.check_login_rate_limit(behind_proxy)
    assert retry_after is not None and 0 < retry_after <= auth_service.SHARED_LOGIN_FAILURE_WINDOW_SECONDS
    # 다른 접속은 그대로 로그인할 수 있다.
    assert auth_service.check_login_rate_limit(_request(client_ip="192.0.2.202")) is None


def test_the_shared_limit_opens_again_after_its_own_window(monkeypatch: pytest.MonkeyPatch) -> None:
    from kor_travel_docker_manager.services import auth_service

    monkeypatch.delenv("KTDM_TRUSTED_PROXY_CIDRS", raising=False)
    peer = "192.0.2.203"
    _fail(peer, auth_service.SHARED_LOGIN_FAILURE_LIMIT, seconds_ago=auth_service.SHARED_LOGIN_FAILURE_WINDOW_SECONDS + 1)
    assert auth_service.check_login_rate_limit(
        _request(client_ip=peer, headers=[(b"x-forwarded-for", b"198.51.100.5")])) is None
    assert auth_service.check_login_rate_limit(_request(client_ip=peer)) is not None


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
