import asyncio
from typing import Annotated, Literal

import docker
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

from kor_travel_docker_manager.api.roles import require_admin_role, require_viewer
from kor_travel_docker_manager.services._common.health import ProbeFailure, bounded_probe
from kor_travel_docker_manager.services.admin_password_service import (
    MIN_NEW_PASSWORD_LENGTH,
    AdminPasswordError,
    change_admin_password,
)
from kor_travel_docker_manager.services.auth_service import (
    AdminSessionContext,
    admin_username,
    list_login_audit_events,
    login_attempt,
    login_bucket_is_shared_fallback,
    record_login_audit_event,
    record_login_result,
)
from kor_travel_docker_manager.services.public_api_key_service import (
    create_public_api_key,
    list_public_api_keys,
    revoke_public_api_key,
)

router = APIRouter(
    prefix="/admin",
    tags=["admin"],
)


class AdminCheckResult(BaseModel):
    id: str
    status: Literal["ok", "failed", "timeout", "unconfigured"]
    elapsed_ms: float


def _docker_ping() -> bool:
    client = docker.from_env(timeout=2)
    try:
        return client.ping()
    finally:
        client.close()


@router.post("/api-checks/{check_id}")
async def run_admin_check(
    check_id: str,
    _session: Annotated[AdminSessionContext, Depends(require_admin_role)],
) -> AdminCheckResult:
    # Manager는 Common의 health 모듈만 내장한다. 요청에서 대상이나 옵션을 받지 않는다.
    checks = {"docker": _docker_ping}
    if check_id not in checks:
        raise HTTPException(status_code=404, detail="Unknown API check")
    probe = await bounded_probe(lambda: asyncio.to_thread(checks[check_id]))
    result = AdminCheckResult(id=check_id, status="failed", elapsed_ms=probe.latency_ms)
    if isinstance(probe, ProbeFailure):
        if probe.error_type == "TimeoutError":
            result.status = "timeout"
    elif probe.value is True:
        result.status = "ok"
    return result


class PublicApiKeyCreateRequest(BaseModel):
    label: str | None = Field(default=None, min_length=1, max_length=80)


class AdminPasswordChangeRequest(BaseModel):
    current_password: str = Field(min_length=1, max_length=200)
    new_password: str = Field(min_length=MIN_NEW_PASSWORD_LENGTH, max_length=200)


@router.get("/login-audit-events")
def get_login_audit_events(
    _session: Annotated[AdminSessionContext, Depends(require_admin_role)],
    limit: int = Query(default=100, ge=1, le=500),
    event_type: str | None = Query(default=None, max_length=20),
    outcome: str | None = Query(default=None, max_length=20),
):
    return list_login_audit_events(limit=limit, event_type=event_type, outcome=outcome)


@router.get("/public-api-keys")
def get_public_api_keys(
    _session: Annotated[AdminSessionContext, Depends(require_viewer)],
    limit: int = Query(default=100, ge=1, le=500),
):
    return list_public_api_keys(limit=limit)


@router.post("/public-api-keys")
def post_public_api_key(
    payload: PublicApiKeyCreateRequest,
    request: Request,
    session: Annotated[AdminSessionContext, Depends(require_admin_role)],
):
    result = create_public_api_key(label=payload.label, created_by=session.username)
    item = result["item"]
    record_login_audit_event(
        request,
        event_type="api_key",
        outcome="succeeded",
        attempted_username=session.username,
        reason="public_api_key_created",
        session_id_hash=session.session_id_hash,
        detail={"label": payload.label, "key_hint": item["key_hint"]},
    )
    return result


@router.delete("/public-api-keys/{public_api_key_id}")
def delete_public_api_key(
    public_api_key_id: str,
    request: Request,
    session: Annotated[AdminSessionContext, Depends(require_admin_role)],
):
    try:
        result = revoke_public_api_key(public_api_key_id, revoked_by=session.username)
    except KeyError as exc:
        raise HTTPException(
            status_code=404,
            detail={
                "code": "PUBLIC_API_KEY_NOT_FOUND",
                "message": "해당 공개 API 키를 찾을 수 없습니다.",
            },
        ) from exc
    record_login_audit_event(
        request,
        event_type="api_key",
        outcome="succeeded",
        attempted_username=session.username,
        reason="public_api_key_revoked",
        session_id_hash=session.session_id_hash,
        detail={"key_hint": result["key_hint"]},
    )
    return result


@router.post("/password")
def post_admin_password(
    payload: AdminPasswordChangeRequest,
    request: Request,
    session: Annotated[AdminSessionContext, Depends(require_admin_role)],
):
    """관리자 비밀번호를 `.env` 단일 키로 회전한다.

    현재 비밀번호 재검증이 typed confirmation 역할을 하지만, 세션을 쥔 상대가 현재
    비밀번호를 무제한 시도하는 것은 막아야 한다. 로그인과 같은 durable 카운터를 쓰려면
    실패 행의 `event_type`이 `login`이어야 하므로 그 경우에만 그렇게 기록한다."""
    with login_attempt(request) as retry_after:
        return _change_admin_password(payload, request, session, retry_after)


def _change_admin_password(
    payload: AdminPasswordChangeRequest, request: Request, session: AdminSessionContext, retry_after: int | None,
):
    if retry_after is not None:
        record_login_result(
            request,
            event_type="login",
            outcome="denied",
            attempted_username=session.username,
            reason="rate_limited",
            session_id_hash=session.session_id_hash,
            detail={"shared_ip_bucket": login_bucket_is_shared_fallback(request)},
        )
        raise HTTPException(
            status_code=429,
            detail={
                "code": "RATE_LIMITED",
                "message": "요청이 너무 많습니다. 잠시 후 다시 시도하세요.",
            },
            headers={"Retry-After": str(retry_after)},
        )
    try:
        change_admin_password(
            current_password=payload.current_password,
            new_password=payload.new_password,
        )
    except AdminPasswordError as exc:
        record_login_result(
            request,
            # 잘못된 현재 비밀번호만 로그인 카운터에 합류시킨다. 나머지 거부는 자격증명
            # 추측이 아니므로 브루트포스 카운터를 오염시키면 안 된다.
            event_type="login" if exc.code == "INVALID_CREDENTIALS" else "admin_password",
            outcome="denied",
            attempted_username=admin_username(),
            reason=(
                "invalid_credentials"
                if exc.code == "INVALID_CREDENTIALS"
                else exc.code.lower()[:80]
            ),
            session_id_hash=session.session_id_hash,
            detail={"code": exc.code},
        )
        raise HTTPException(
            status_code=exc.status_code,
            detail={"code": exc.code, "message": str(exc)},
        ) from exc
    # 비밀번호도 해시도 `.env` 경로도 감사에 넣지 않는다 — detail에는 상관관계 ID만 남는다.
    record_login_result(
        request,
        event_type="admin_password",
        outcome="succeeded",
        attempted_username=session.username,
        reason="admin_password_changed",
        session_id_hash=session.session_id_hash,
    )
    return {"ok": True}
