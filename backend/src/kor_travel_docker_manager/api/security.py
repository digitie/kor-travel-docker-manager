from fastapi import HTTPException, Request
from fastapi.security import APIKeyHeader

from kor_travel_docker_manager.services.auth_service import (
    SESSION_COOKIE_NAME,
    validate_session_cookie,
)
from kor_travel_docker_manager.services.public_api_key_service import (
    PUBLIC_API_KEY_HEADER,
    public_api_key_is_valid,
)

PUBLIC_API_KEY_SCHEME = APIKeyHeader(name=PUBLIC_API_KEY_HEADER, scheme_name="PublicApiKey", auto_error=False)


def require_metrics_session_or_key(request: Request, header_key: str | None) -> None:
    """Bearer가 없는 요청에서 세션을 먼저 보고, 발급 키는 지표 조회에만 허용한다."""
    if validate_session_cookie(request.cookies.get(SESSION_COOKIE_NAME), request) is not None:
        return

    # APIKeyHeader는 첫 값만 돌려준다. 원래 헤더가 하나인지 확인한 뒤에만
    # 공용 지문으로 활성 키를 조회한다. 프록시가 쉼표로 합친 값도 거부한다.
    if (
        request.method != "GET"
        or getattr(request.scope.get("route"), "path", None) != "/metrics"
        or not header_key
        or request.headers.getlist(PUBLIC_API_KEY_HEADER) != [header_key]
        or "," in header_key
        or not public_api_key_is_valid(header_key)
    ):
        raise HTTPException(status_code=401, detail="INVALID_API_KEY")
