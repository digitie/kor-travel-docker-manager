from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field

from kor_travel_docker_manager._time import utc_iso
from kor_travel_docker_manager.api.roles import session_roles
from kor_travel_docker_manager.services.auth_service import (
    SESSION_COOKIE_NAME,
    AdminSessionContext,
    admin_username,
    create_admin_session,
    expire_admin_cookie,
    login_attempt,
    login_bucket_is_shared_fallback,
    record_login_result,
    require_admin_session,
    require_frontend_origin,
    revoke_admin_session,
    sanitize_local_path,
    verify_admin_password,
)

router = APIRouter(prefix="/auth", tags=["auth"])


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=120)
    password: str = Field(min_length=1, max_length=200)
    next: str | None = Field(default="/", max_length=500)


def _audited_username(username: str) -> str:
    """로그인 기록에 적을 아이디(Common 관리자 표준 AC-20). 아이디 칸에 잘못 넣은 비밀번호가 기록에 남지 않게 한다."""
    return admin_username() if username.strip() == admin_username() else "다른 아이디"


@router.post("/login")
def login(payload: LoginRequest, request: Request, response: Response):
    require_frontend_origin(request)
    with login_attempt(request) as retry_after:
        return _login(payload, request, response, retry_after)


def _login(payload: LoginRequest, request: Request, response: Response, retry_after: int | None):
    next_path = sanitize_local_path(payload.next)
    if retry_after is not None:
        record_login_result(
            request,
            event_type="login",
            outcome="denied",
            attempted_username=_audited_username(payload.username),
            reason="rate_limited",
            next_path=next_path,
            # 신뢰되지 않은 프록시 뒤 공유 버킷이면 이 잠금이 외부 DoS일 수 있음을
            # 감사에 남긴다 — 운영자가 "진짜 관리자가 왜 잠겼나"를 추적할 단서다(GM-05).
            detail={"shared_ip_bucket": login_bucket_is_shared_fallback(request)},
        )
        # Retry-After는 HTTPException의 headers로 전달해야 한다. 주입된 response 객체에 설정해도
        # 예외 발생 시 응답에 반영되지 않아 클라이언트가 재시도 시점을 알 수 없다.
        raise HTTPException(
            status_code=429,
            detail={
                "code": "RATE_LIMITED",
                "message": "로그인 시도가 너무 많습니다. 잠시 후 다시 시도하세요.",
            },
            headers={"Retry-After": str(retry_after)},
        )

    result = verify_admin_password(payload.username, payload.password)
    if result == "misconfigured":
        # 실패 사유 'misconfigured'/'invalid_credentials' 감사 행을 check_login_rate_limit 가
        # durable 카운트로 집계하므로 별도 실패 카운터 기록이 필요 없다.
        record_login_result(
            request,
            event_type="login",
            outcome="failed",
            attempted_username=_audited_username(payload.username),
            reason="misconfigured",
            next_path=next_path,
        )
        raise HTTPException(
            status_code=503,
            detail={
                "code": "AUTH_MISCONFIGURED",
                "message": "관리자 인증 설정이 완전하지 않습니다.",
            },
        )
    if result != "ok":
        record_login_result(
            request,
            event_type="login",
            outcome="denied",
            attempted_username=_audited_username(payload.username),
            reason="invalid_credentials",
            next_path=next_path,
        )
        raise HTTPException(
            status_code=401,
            detail={
                "code": "INVALID_CREDENTIALS",
                "message": "아이디 또는 비밀번호가 올바르지 않습니다.",
            },
        )

    old_session_hash = revoke_admin_session(request.cookies.get(SESSION_COOKIE_NAME), request)
    session = create_admin_session(request, response, admin_username())
    record_login_result(
        request,
        event_type="login",
        outcome="succeeded",
        attempted_username=_audited_username(payload.username),
        reason="authenticated",
        next_path=next_path,
        session_id_hash=session.session_id_hash,
        detail={"replaced_session": old_session_hash is not None},
    )
    return {"ok": True, "username": session.username, "next": next_path}


@router.post("/logout")
def logout(request: Request, response: Response):
    require_frontend_origin(request)
    session_hash = revoke_admin_session(request.cookies.get(SESSION_COOKIE_NAME), request)
    expire_admin_cookie(request, response)
    # 유효 서명된 세션 쿠키가 제시된 경우에만 감사 행을 남긴다. 쿠키 없는/위조된 미인증
    # 호출이 logout으로 감사 테이블을 무제한 적재하는 것을 막는다.
    if session_hash is not None:
        record_login_result(
            request,
            event_type="logout",
            outcome="succeeded",
            attempted_username=admin_username(),
            reason="user_logout",
            session_id_hash=session_hash,
        )
    return {"ok": True}


@router.get("/me")
def me(session: Annotated[AdminSessionContext, Depends(require_admin_session)]):
    # 역할 가드 없이 세션만 본다 — 역할이 없는(설정 오류) 세션도 rail의 AdminIdentity가
    # "권한 없음"을 보여 줄 수 있어야 한다. `roles`는 위계를 펼친 낮은 순 목록이다.
    return {
        "authenticated": True,
        "username": session.username,
        "expires_at": utc_iso(session.expires_at),
        "roles": list(session_roles()),
    }
