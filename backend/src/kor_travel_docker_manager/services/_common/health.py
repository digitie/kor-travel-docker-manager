# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Youn-sok Choi (digitie)
"""생존 확인과 비동기 의존성 점검을 분리한다. 준비 판정은 앱이 맡는다."""

from __future__ import annotations

import asyncio
import math
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from time import perf_counter
from typing import Generic, TypeVar

_T = TypeVar("_T")


def liveness(*, service: str | None = None) -> dict[str, str]:
    """외부 의존성을 조회하지 않는 생존 응답."""
    body = {"status": "ok"}
    if service is not None:
        body["service"] = service
    return body


def readiness_status_code(ready: bool) -> int:
    """진단용 부가 정보와 별개로 필수 조건 충족 여부만 반영한다."""
    return 200 if ready else 503


@dataclass(frozen=True, slots=True)
class ProbeSuccess(Generic[_T]):
    value: _T
    latency_ms: float


@dataclass(frozen=True, slots=True)
class ProbeFailure:
    error_type: str
    latency_ms: float


async def bounded_probe(
    check: Callable[[], Awaitable[_T]], *, timeout_seconds: float = 2.0
) -> ProbeSuccess[_T] | ProbeFailure:
    """취소에 협조하는 점검을 한 번 실행한다. 외부 취소는 호출자에게 전파한다.

    실패 시 예외 원문·인자·트레이스백은 보관하지 않는다. 성공 값은 앱에서
    필요한 필드만 골라 응답으로 변환한다.
    """
    if not math.isfinite(timeout_seconds) or timeout_seconds <= 0:
        raise ValueError("점검 시간은 유한한 양수여야 합니다.")
    started = perf_counter()
    try:
        async with asyncio.timeout(timeout_seconds) as deadline:
            value = await check()
        if deadline.expired():
            raise TimeoutError
    except Exception as exc:
        return ProbeFailure(type(exc).__name__, round((perf_counter() - started) * 1000, 3))
    return ProbeSuccess(value, round((perf_counter() - started) * 1000, 3))
