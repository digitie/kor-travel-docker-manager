# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Youn-sok Choi (digitie)
"""Prometheus ``/metrics``용 Bearer 토큰 의존성(extra ``web``).

Manager가 파생하는 수집 job은 **Bearer 하나**만 보낸다(``metrics_bearer_secret`` →
``authorization.credentials_file``) — 앱 고유 header(``X-API-Key``·관리 쓰기 토큰·역할 header)는
실을 수 없다(PA-5, ``docs/standards/prometheus-alerting.md``). 이 의존성은 지표 **전용** 토큰만
받는다.

- **fail-closed**: 설정한 토큰이 없거나 ``min_length``(기본 32)보다 짧거나 ASCII가 아니면 endpoint는
  없는 것처럼 404다(``disabled_status``). 짧은 토큰으로 조용히 열리지 않는다. 앱은 시작 때
  :func:`require_usable_metrics_token`로 기동을 거부할 수도 있다.
- 비교는 :func:`kortravelcommon.auth.constant_time_equal`(상수 시간)이다. 헤더가 없거나 scheme이
  ``Bearer``가 아니거나 값이 다르면 401 + ``WWW-Authenticate: Bearer``다.
- 토큰은 로그·오류 본문에 싣지 않는다.
"""

from __future__ import annotations

from collections.abc import Callable

from fastapi import HTTPException
from starlette.requests import Request

from ..auth import constant_time_equal

__all__ = [
    "MIN_METRICS_TOKEN_LENGTH",
    "bearer_metrics_dependency",
    "matches_metrics_bearer",
    "is_usable_metrics_token",
    "require_usable_metrics_token",
]

#: 지표 토큰 최소 길이(문자). Map의 운영 규칙(32자 이상)과 같다.
MIN_METRICS_TOKEN_LENGTH = 32


def is_usable_metrics_token(
    token: str | None, *, min_length: int = MIN_METRICS_TOKEN_LENGTH
) -> bool:
    """토큰이 설정돼 있고 ``min_length`` 이상이며 ASCII인가(공백뿐인 값은 아니다)."""
    return (
        isinstance(token, str)
        and token != ""
        and token == token.strip()
        and len(token) >= min_length
        and token.isascii()
        and token.isprintable()
        and " " not in token
    )


def require_usable_metrics_token(
    token: str | None, *, min_length: int = MIN_METRICS_TOKEN_LENGTH, name: str = "metrics token"
) -> str:
    """시작 때 부른다. 쓸 수 없는 토큰이면 값을 싣지 않고 ``ValueError``."""
    if not is_usable_metrics_token(token, min_length=min_length):
        raise ValueError(f"{name}은 공백 없는 ASCII {min_length}자 이상이어야 합니다.")
    assert token is not None
    return token


def matches_metrics_bearer(
    request: Request, expected: str | None, *, min_length: int = MIN_METRICS_TOKEN_LENGTH
) -> bool:
    """지표 토큰의 기본 요건과 단일 Bearer 일치를 확인한다. 추가 정책은 앱이 결정한다.

    중복 헤더와 비ASCII 공백을 포함한 모호한 입력은 거부한다. 실패 시 다른
    권한으로 전환하지 않도록 인증 수단 선택은 비교 전에 마친다.
    """
    if not is_usable_metrics_token(expected, min_length=min_length):
        return False
    assert expected is not None
    return _matches_header(request, expected)


def _matches_header(request: Request, expected: str) -> bool:
    headers = request.headers.getlist("authorization")
    if len(headers) != 1 or not headers[0].isascii():
        return False
    scheme, _, value = headers[0].partition(" ")
    credential = value.strip(" \t")
    return (
        scheme.lower() == "bearer"
        and credential.isprintable()
        and " " not in credential
        and constant_time_equal(credential, expected)
    )


def bearer_metrics_dependency(
    token: str | None | Callable[[], str | None],
    *,
    min_length: int = MIN_METRICS_TOKEN_LENGTH,
    disabled_status: int = 404,
) -> Callable[[Request], None]:
    """``Depends(...)``로 ``/metrics``에 거는 의존성을 만든다.

    ``token``은 값 또는 요청마다 읽는 함수(설정을 늦게 읽는 앱)다. 반환한 함수는 통과하면 ``None``,
    아니면 :class:`fastapi.HTTPException`을 낸다.
    """
    read = token if callable(token) else (lambda: token)

    def dependency(request: Request) -> None:
        expected = read()
        if not is_usable_metrics_token(expected, min_length=min_length):
            raise HTTPException(status_code=disabled_status, detail="Not Found")
        assert expected is not None
        if not _matches_header(request, expected):
            raise HTTPException(
                status_code=401, detail="Unauthorized", headers={"WWW-Authenticate": "Bearer"}
            )

    return dependency
