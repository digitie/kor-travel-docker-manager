# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Youn-sok Choi (digitie)
"""요청 ID 미들웨어(openapi M4·M4.1, ADR-023 결정 1, 설계 §9.1) — 표준 라이브러리만.

- 순수 ASGI `RequestIdMiddleware`: 수신 `X-Request-ID`가 M4.1 형식(UUID v4/v7·ULID)이고
  그 요청을 믿을 때(`trust_incoming`)만 재사용하고, 아니면 UUID v4를 발급한다. 응답 헤더
  `X-Request-ID`·`scope["state"]["request_id"]`·contextvar에 같은 값을 둔다.
- `trust_incoming`은 bool 또는 `scope → bool` callable이고 **기본은 False**(서버 발급)다.
  브라우저가 고른 값으로 남의 타임라인을 섞지 못하게 믿을 peer(서비스 호출자)만 참으로 둔다
  (§9.1). 브라우저 값을 그대로 넘기는 BFF는 운영 타임라인용으로 자기 ID를 발급해 보내야 한다.
- `RequestIdLogFilter`: 로그 레코드에 `request_id`를 붙인다(로깅 설정은 앱 소유, ADR-023 결정 3).

호출 로그(`ops.calllog`)·로그 handler가 같은 contextvar를 읽는다.
"""

from __future__ import annotations

import logging
import re
import uuid
from collections.abc import Awaitable, Callable, MutableMapping
from typing import Any

from .context import actor_scope, actor_var, request_id_var

__all__ = [
    "REQUEST_ID_HEADER",
    "RequestIdLogFilter",
    "RequestIdMiddleware",
    "actor_var",
    "current_request_id",
    "is_valid_request_id",
]

REQUEST_ID_HEADER = "x-request-id"
_VALID = re.compile(
    r"^(?:[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[47][0-9a-fA-F]{3}-[89abAB][0-9a-fA-F]{3}-[0-9a-fA-F]{12}"
    r"|[0-9A-HJKMNP-TV-Za-hjkmnp-tv-z]{26})$"
)

Scope = MutableMapping[str, Any]
Message = MutableMapping[str, Any]
ASGIApp = Callable[[Scope, Callable[[], Awaitable[Message]], Callable[[Message], Awaitable[None]]], Awaitable[None]]  # noqa: E501


def is_valid_request_id(value: object) -> bool:
    """M4.1: UUID v4/v7(하이픈 36자) 또는 ULID(26자)."""
    return isinstance(value, str) and _VALID.fullmatch(value) is not None


def current_request_id() -> str | None:
    return request_id_var.get()


class RequestIdMiddleware:
    """HTTP·WebSocket 요청마다 요청 ID를 정한다(순수 ASGI)."""

    def __init__(
        self,
        app: ASGIApp,
        *,
        trust_incoming: bool | Callable[[Scope], bool] = False,
        generator: Callable[[], str] = lambda: str(uuid.uuid4()),
    ) -> None:
        self.app = app
        self.trust_incoming = trust_incoming
        self.generator = generator

    def _trusted(self, scope: Scope) -> bool:
        if callable(self.trust_incoming):
            try:
                return bool(self.trust_incoming(scope))
            except Exception:  # 판정 실패는 믿지 않는다
                return False
        return bool(self.trust_incoming)

    def _incoming(self, scope: Scope) -> str | None:
        for name, value in scope.get("headers") or []:
            if name.lower() == REQUEST_ID_HEADER.encode():
                try:
                    return value.decode("ascii")
                except UnicodeDecodeError:
                    return None
        return None

    async def __call__(self, scope: Scope, receive: Any, send: Any) -> None:
        if scope.get("type") not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return
        incoming = self._incoming(scope)
        trusted = incoming is not None and self._trusted(scope)
        rid = incoming if trusted and is_valid_request_id(incoming) else self.generator()
        state = scope.setdefault("state", {})
        state["request_id"] = rid
        header = (REQUEST_ID_HEADER.encode(), rid.encode("ascii"))

        async def send_with_id(message: Message) -> None:
            if message.get("type") in ("http.response.start", "websocket.accept"):
                headers = [
                    (k, v) for k, v in (message.get("headers") or [])
                    if k.lower() != REQUEST_ID_HEADER.encode()
                ]
                headers.append(header)
                message["headers"] = headers
            await send(message)

        reset_to = request_id_var.set(rid)
        try:
            with actor_scope(outermost=True):
                await self.app(scope, receive, send_with_id)
        finally:
            request_id_var.reset(reset_to)


class RequestIdLogFilter(logging.Filter):
    """로그 레코드에 `request_id`(없으면 `-`)를 붙인다. 레코드를 거르지 않는다."""

    def filter(self, record: logging.LogRecord) -> bool:
        record.request_id = request_id_var.get() or "-"
        return True
