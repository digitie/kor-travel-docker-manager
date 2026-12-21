# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Youn-sok Choi (digitie)
# Origin: kor-travel-weather@7e6d4bd src/kortravelweather/providers/base.py
# Derived-From: retry_after_seconds
# Modified: 2026-12-14 — 날짜의 기본 시간대와 숫자 헤더 정책을 분리했다.
"""재시도 간격 계산. Dagster·HTTP 의존성이 없는 순수 함수다.

- `backoff_seconds`: `base × 2^(attempt-1)`를 `cap`에서 자른 값에 jitter를 섞는다.
  `jitter`는 무작위로 흩뜨리는 비율이다. 0이면 고정 간격, 1이면 full jitter(0~간격),
  기본 0.5는 간격의 절반은 지키고 나머지 절반만 흩뜨린다(equal jitter). 같은 순간에 실패한
  여러 호출·행이 같은 시각에 다시 몰리지 않게 한다.
- `retry_after_seconds`: HTTP `Retry-After` 값(초 또는 HTTP-date)을 대기 초로 바꾼다.
  해석할 수 없으면 None이다. 상한은 호출자가 정한다(서버 값을 무한정 따르지 않는다).

재시도 여부·횟수·대상 오류의 분류는 호출자가 소유한다.
"""

import math
import random
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from time import time as wall_clock

__all__ = [
    "backoff_seconds",
    "bridge_backoff",
    "exponential_delay",
    "retry_after_integer",
    "retry_after_number",
    "retry_after_seconds",
]

_EXPONENT_CAP = 62


def _positive(value: object, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name}는 유한한 양수여야 합니다.")
    if not math.isfinite(value) or value <= 0:
        raise ValueError(f"{name}는 유한한 양수여야 합니다.")
    return float(value)


def exponential_delay(base: float, exponent: int, *, cap: float | None = None) -> float:
    """0부터 세는 지수 간격. 호출자가 정한 0초·상한·별도 jitter 순서를 보존한다."""
    try:
        delay = math.ldexp(base, exponent)
    except OverflowError:
        if cap is None or base < 0:
            raise
        return cap
    return delay if cap is None else min(cap, delay)


def bridge_backoff(current: float) -> tuple[float, float]:
    """브리지 조회 실패 시 이번 대기와 다음 대기. 성공·리더 변경의 처리는 호출자가 맡는다."""
    return current, exponential_delay(current, 1, cap=60.0)


def backoff_seconds(
    attempt: int,
    *,
    base_seconds: float,
    cap_seconds: float,
    jitter: float = 0.5,
    rng: random.Random | None = None,
) -> float:
    """attempt번째(1부터) 재시도 전 대기 초. 결과는 `[간격×(1-jitter), 간격]` 안이다."""
    if type(attempt) is not int or attempt < 1:
        raise ValueError("attempt는 1 이상의 정수여야 합니다.")
    base = _positive(base_seconds, "base_seconds")
    cap = _positive(cap_seconds, "cap_seconds")
    if base > cap:
        raise ValueError("base_seconds는 cap_seconds 이하여야 합니다.")
    if (
        isinstance(jitter, bool)
        or not isinstance(jitter, (int, float))
        or not 0 <= jitter <= 1
    ):
        raise ValueError("jitter는 0~1 사이 비율이어야 합니다.")
    # 큰 attempt에서도 float overflow 없이 cap으로 수렴한다.
    delay = exponential_delay(base, min(attempt - 1, _EXPONENT_CAP), cap=cap)
    if not jitter:
        return delay
    spread = delay * jitter
    return delay - spread + (rng or random).uniform(0, spread)


def retry_after_number(value: object) -> float | None:
    """SDK가 넘긴 0 이상의 유한한 대기 초만 허용한다. 문자열·불리언은 제외한다."""
    if isinstance(value, bool) or not isinstance(value, (float, int)):
        return None
    try:
        seconds = float(value)
    except OverflowError:
        return None
    return seconds if math.isfinite(seconds) and seconds >= 0 else None


def retry_after_integer(
    value: str | None,
    *,
    ascii_digits_only: bool = True,
    minimum: int | None = None,
    maximum: int | None = None,
) -> int | None:
    """정수 헤더만 읽는다. 범위 밖은 거부하며 보정이 필요한 곳은 호출자가 처리한다."""
    if value is None or (ascii_digits_only and not (value.isascii() and value.isdecimal())):
        return None
    try:
        seconds = int(value)
    except ValueError:
        return None
    if minimum is not None and seconds < minimum:
        return None
    if maximum is not None and seconds > maximum:
        return None
    return seconds


def retry_after_seconds(
    value: str | None, *, now: float | datetime | None = None, assume_utc: bool = False
) -> float | None:
    """`Retry-After` 헤더 값을 0 이상의 대기 초로 바꾼다. 없거나 잘못되면 None."""
    if value is None:
        return None
    text = value.strip()
    if not text:
        return None
    if text.isascii() and text.isdecimal():
        # 지나치게 긴 숫자는 의미 있는 대기가 아니다(int 변환 비용도 막는다).
        return float(int(text)) if len(text) <= 9 else None
    try:
        moment = parsedate_to_datetime(text)
    except (TypeError, ValueError, IndexError, OverflowError):
        return None
    if moment is None:
        return None
    if moment.tzinfo is None:
        if not assume_utc:
            return None
        moment = moment.replace(tzinfo=UTC)
    if isinstance(now, datetime):
        return max(0.0, (moment - now).total_seconds())
    current = wall_clock() if now is None else now
    return max(0.0, moment.timestamp() - current)
