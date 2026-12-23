# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Youn-sok Choi (digitie)
"""운영 상관 키 contextvar — 표준 라이브러리만(설계 §9.1·§9.4).

요청 ID 미들웨어·호출 로그·로그 handler·요청 로그가 이 한 곳의 변수를 읽고 쓴다.
"""

from __future__ import annotations

import contextlib
import contextvars
from collections.abc import Iterator

__all__ = [
    "action_id_var",
    "actor_scope",
    "actor_var",
    "bind_call_context",
    "request_id_var",
    "run_id_var",
    "step_key_var",
    "writing_var",
]

request_id_var: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "kt_ops_request_id", default=None
)
run_id_var: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "kt_ops_run_id", default=None
)
step_key_var: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "kt_ops_step_key", default=None
)
actor_var: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "kt_ops_actor", default=None
)
"""앱이 인증 뒤 설정하는 불투명 사용자 id(이메일 아님)."""
action_id_var: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "kt_ops_action_id", default=None
)
"""동작 router가 실행기 호출 동안 설정하는 멱등 키(`action_id`). 실행기가 Dagster 제출 키·run tag를
만들 때 읽는다(실행기 서명을 바꾸지 않고 키를 넘긴다)."""
writing_var: contextvars.ContextVar[bool] = contextvars.ContextVar(
    "kt_ops_writing", default=False
)
"""싱크가 기록을 쓰는 중이면 참 — 그동안 나온 로그(DB 드라이버 경고 등)를 다시 큐에 넣지 않는다."""


@contextlib.contextmanager
def bind_call_context(
    *, request_id: str | None = None, run_id: str | None = None, step_key: str | None = None
) -> Iterator[None]:
    """이 블록 안의 기록에 상관 키를 단다(Dagster 자원·요청 미들웨어가 부른다)."""
    tokens = [
        (var, var.set(value))
        for var, value in (
            (request_id_var, request_id),
            (run_id_var, run_id),
            (step_key_var, step_key),
        )
        if value is not None
    ]
    try:
        yield
    finally:
        for var, reset_to in reversed(tokens):
            var.reset(reset_to)


@contextlib.contextmanager
def actor_scope(*, outermost: bool = False) -> Iterator[None]:
    """요청 하나의 ``actor_var``. 끝나면 들어올 때의 값으로 되돌린다.

    ``outermost``면 이름이 없는 상태로 시작한다. 서버(uvicorn)는 응답의 마지막 조각을 보내는 도중에
    다음 요청을 준비하고, 그 요청은 앞 요청의 context를 물려받는다. 되돌리기만 하면 늦는다.
    """
    previous = actor_var.set(None if outermost else actor_var.get())
    try:
        yield
    finally:
        actor_var.reset(previous)
