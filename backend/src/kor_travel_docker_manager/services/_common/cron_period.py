# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Youn-sok Choi (digitie)
# ruff: noqa: E501
# Origin: kor-travel-docker-manager@917126a backend/src/kor_travel_docker_manager/services/cron_period.py
# Derived-From: CronPeriod, cron_period
# Modified: 2026-12-17 — 앱 설명을 걷어내고 입력 길이·식 개수 상한을 더했다.
# Modified: 2026-12-23 — 기간 안의 실행 시각(`cron_fires`)과 하루 최대 실행 수를 더하고, Dagster가
#   거절하거나 다르게 읽는 꼴(`*/`, `7-7`, `23/1`)을 해석하지 않는다.
"""cron 식에서 연속 실행 사이 간격, 기간 안의 실행 시각, 하루 최대 실행 수를 구한다(표준 라이브러리만).

`cron_period`는 정체 감시(`kortravelcommon.stall`, "k주기 동안 성공이 없다",
"N분간 tick이 없다")가 주기의 길이만 필요할 때 쓴다. 계절마다 주기가 다르거나 쉬는 달이 있는 일정은
`cron_season`을 쓴다. 시각대는 받지 않는다 — 일광 절약 시간이 없는
시각대(한국)에서는 간격이 시각대와 무관하다. DST가 있는 시각대의 전환일 간격은 반영하지 않는다.

지원: Dagster(croniter)가 받는 5필드 표준식(`*`·목록·범위·`/` 간격·월/요일 영문 약자,
요일 7=일요일), `@hourly` 등 별칭, Dagster가 저장하는 cron 목록(JSON 배열 문자열). 일(day-of-month)과 요일이
둘 다 제한되면 표준 cron처럼 OR이다. `L`·`W`·`#`·초 필드 같은 확장은 해석하지 않는다.
해석할 수 없는 식은 `None`이다 — 잘못된 주기로 경보하는 것보다 그 규칙을 건너뛰는 편이 낫다.
입력이 2000자를 넘거나 cron 목록이 16개를 넘어도 `None`이다(Manager 원본에는 없던 상한 — 그런
schedule은 감시 대상에서 빠지므로 이관 시 운영 schedule 목록의 최대 길이를 확인한다).
정해진 간격을 만드는 쪽은 `kortravelcommon.scheduling.staggered_cron`이다.
"""

from __future__ import annotations

import datetime as _dt
import json
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, replace
from functools import lru_cache

__all__ = [
    "CronFields", "CronPeriod", "CronSeason", "cron_expressions", "cron_fields", "cron_fires",
    "cron_key", "cron_period", "cron_season", "max_daily_runs",
]

_ALIASES = {
    "@yearly": "0 0 1 1 *",
    "@annually": "0 0 1 1 *",
    "@monthly": "0 0 1 * *",
    "@weekly": "0 0 * * 0",
    "@daily": "0 0 * * *",
    "@midnight": "0 0 * * *",
    "@hourly": "0 * * * *",
}
_MONTH_NAMES = {name: index for index, name in enumerate(
    ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), start=1)}
_DOW_NAMES = {
    name: index
    for index, name in enumerate(("sun", "mon", "tue", "wed", "thu", "fri", "sat"))
}

#: 첫 실행을 찾는 기준 시각. 1월 1일에서 시작하면 지평 안에 길이가 다른 달이 모두 든다.
_REFERENCE = _dt.datetime(2026, 1, 1)
#: 연 1회 미만 식(2월 29일 등)은 간격을 정할 수 없다 — 지평 안에서 실행이 둘 미만이면 None이다.
_HORIZON_DAYS = 400
#: 간격은 두 해를 본다. 한 해 남짓이면 여름에만 도는 일정의 겨울(10월 말~다음 해 5월)이 빠진다.
_GAP_DAYS = 740
_DAY_MINUTES = 24 * 60
_EVERY_MONTH = frozenset(range(1, 13))


#: 입력 상한. 감시 루프가 손상된 저장값 하나 때문에 오래 돌지 않게 한다.
_MAX_RAW_CHARS = 2000
_MAX_EXPRESSIONS = 16


@dataclass(frozen=True)
class CronPeriod:
    """연속 실행 사이 간격(초)의 최소·최대."""

    min_gap_seconds: float
    max_gap_seconds: float


@dataclass(frozen=True)
class CronSeason:
    """지금 철의 실행 간격. `cron_season`이 준다."""

    #: 이 간격으로 돌기 시작한 달의 1일 0시(현지 시각). 늦었는지는 마지막 성공과 이 시각 중 늦은 쪽부터 센다.
    starts_at: _dt.datetime
    min_gap_seconds: float
    max_gap_seconds: float


def _parse_value(token: str, names: dict[str, int]) -> int:
    lowered = token.lower()
    if lowered in names:
        return names[lowered]
    if not (token.isascii() and token.isdigit()):
        raise ValueError(token)
    return int(token)


def _parse_field(field: str, low: int, high: int, names: dict[str, int] | None = None) -> set[int]:
    names = names or {}
    values: set[int] = set()
    for part in field.split(","):
        if not part:
            raise ValueError(field)
        base, slash, step_text = part.partition("/")
        step = 1
        # 빈 간격(`*/`)은 Dagster가 거절해 코드 위치가 실리지 않는다.
        if slash:
            if not (step_text.isascii() and step_text.isdigit()) or int(step_text) <= 0:
                raise ValueError(part)
            step = int(step_text)
        whole = False
        if base == "*":
            start, end = low, high
        elif "-" in base:
            first, _, last = base.partition("-")
            start, end = _parse_value(first, names), _parse_value(last, names)
            whole = start == end
        else:
            start = _parse_value(base, names)
            # `5/15`는 5부터 끝까지 15 간격이다(croniter와 같다).
            end = high if slash else start
            whole = bool(slash) and start == end
        # 시작과 끝이 같은 범위(`7-7`, `23/1`)를 Dagster는 그 값 하나가 아니라 전체로 읽는다.
        if whole or start < low or end > high or start > end:
            raise ValueError(part)
        values.update(range(start, end + 1, step))
    return values


@dataclass(frozen=True)
class CronFields:
    """cron 하나를 풀어 놓은 값. 요일은 0(일)~6(토)이다."""

    minutes: tuple[int, ...]
    hours: tuple[int, ...]
    days: frozenset[int]
    months: frozenset[int]
    weekdays: frozenset[int]
    any_day: bool
    any_weekday: bool

    def on(self, day: _dt.date) -> bool:
        """그날 도는지."""
        if day.month not in self.months:
            return False
        by_day, by_weekday = day.day in self.days, day.isoweekday() % 7 in self.weekdays
        # 표준 cron(croniter 기본값)은 일과 요일이 둘 다 제한되면 OR이다.
        if self.any_day or self.any_weekday:
            return by_day and by_weekday
        return by_day or by_weekday


@lru_cache(maxsize=512)
def cron_fields(expression: str) -> CronFields:
    """cron 하나를 푼다. 해석할 수 없으면 ``ValueError``다."""
    text = _ALIASES.get(expression.strip().lower(), expression.strip())
    fields = text.split()
    if len(fields) != 5:
        raise ValueError(expression)
    return CronFields(
        minutes=tuple(sorted(_parse_field(fields[0], 0, 59))),
        hours=tuple(sorted(_parse_field(fields[1], 0, 23))),
        days=frozenset(_parse_field(fields[2], 1, 31)),
        months=frozenset(_parse_field(fields[3], 1, 12, _MONTH_NAMES)),
        weekdays=frozenset(v % 7 for v in _parse_field(fields[4], 0, 7, _DOW_NAMES)),
        any_day=fields[2] == "*", any_weekday=fields[4] == "*",
    )


def _fires(
    expression: str, start: _dt.datetime = _REFERENCE, days_ahead: int = _HORIZON_DAYS,
) -> Iterable[_dt.datetime]:
    fields = cron_fields(expression)
    for offset in range(days_ahead):
        day = start + _dt.timedelta(days=offset)
        if not fields.on(day):
            continue
        for hour in fields.hours:
            for minute in fields.minutes:
                yield day.replace(hour=hour, minute=minute)


def _expressions(raw: str) -> list[str]:
    """Dagster는 cron 문자열 하나 또는 문자열 목록을 저장한다(목록은 JSON 문자열로 온다)."""

    text = raw.strip()
    if text.startswith("["):
        decoded = json.loads(text)
        if not isinstance(decoded, list) or not all(isinstance(item, str) for item in decoded):
            raise ValueError(raw)
        if not decoded or len(decoded) > _MAX_EXPRESSIONS:
            raise ValueError(raw)
        return decoded
    return [text]


def cron_key(cron: str | Sequence[str]) -> str:
    """cron 하나 또는 여럿을 비교하고 저장할 문자열 하나로 바꾼다. 여럿이면 JSON 목록이다.

    계절마다 주기가 다른 일정은 cron이 여럿이다. Dagster GraphQL이 목록을 Python 표기
    (``['a', 'b']``)로 돌려주는 것도 같은 모양으로 맞춘다.
    """
    if not isinstance(cron, str):
        parts = [" ".join(part.split()) for part in cron]
        return parts[0] if len(parts) == 1 else json.dumps(parts)
    text = cron.strip()
    if text.startswith("['") and text.endswith("']"):
        return cron_key(text[2:-2].split("', '"))
    if text.startswith("["):
        return cron_key(_expressions(text))
    return " ".join(text.split())


def cron_expressions(raw: str) -> list[str]:
    """`cron_key` 문자열을 cron 하나씩으로 나눈다."""
    return _expressions(raw)


def _days(
    parts: Sequence[CronFields], days: int = _HORIZON_DAYS,
) -> Iterable[tuple[int, tuple[int, ...]]]:
    """도는 날마다 (며칠째, 그날 도는 분). 날마다 같은 식이 돌면 같은 목록을 다시 쓴다."""
    minutes: dict[tuple[int, ...], tuple[int, ...]] = {(): ()}
    for offset in range(days):
        day = _REFERENCE + _dt.timedelta(days=offset)
        active = tuple(index for index, part in enumerate(parts) if part.on(day))
        if active not in minutes:
            minutes[active] = tuple(sorted({
                hour * 60 + minute for index in active
                for hour in parts[index].hours for minute in parts[index].minutes
            }))
        if minutes[active]:
            yield offset, minutes[active]


def _period(parts: Sequence[CronFields]) -> CronPeriod | None:
    # 하루 안의 간격은 같은 날끼리 한 번만 보고, 날을 넘는 간격은 이어진 두 날의 끝과 처음으로 본다.
    gaps: set[int] = set()
    inside: set[tuple[int, ...]] = set()
    previous: int | None = None
    for offset, minutes in _days(parts, _GAP_DAYS):
        if minutes not in inside:
            inside.add(minutes)
            gaps.update(b - a for a, b in zip(minutes, minutes[1:], strict=False))
        if previous is not None:
            gaps.add(offset * _DAY_MINUTES + minutes[0] - previous)
        previous = offset * _DAY_MINUTES + minutes[-1]
    if not gaps:
        return None
    return CronPeriod(min_gap_seconds=min(gaps) * 60.0, max_gap_seconds=max(gaps) * 60.0)


def _parse(raw: str) -> list[CronFields]:
    if not isinstance(raw, str) or not raw.strip() or len(raw) > _MAX_RAW_CHARS:
        raise ValueError("cron 식이 비었거나 너무 깁니다.")
    return [cron_fields(expression) for expression in _expressions(raw)]


def cron_period(raw: str | None) -> CronPeriod | None:
    """**한 해 전체**에서 연속 실행 간격의 최소·최대(초). 쉬는 달의 긴 간격도 센다.

    지금 늦었는지는 이 값이 아니라 `cron_season`으로 본다. 여름에만 도는 일정의 최대는 반년이다.
    해석할 수 없거나 실행이 둘 미만이면 ``None``.
    """
    return _year_period(raw) if isinstance(raw, str) else None


@lru_cache(maxsize=512)
def _year_period(raw: str) -> CronPeriod | None:
    try:
        return _period(_parse(raw))
    except ValueError:
        return None


def cron_season(raw: str, at: _dt.datetime) -> CronSeason | None:
    """``at``이 든 달의 실행 간격. 그달에 돌지 않는 일정이면 ``None``(지금은 돌지 않는 때).

    지금 늦었는지, 멈췄는지를 볼 때 쓴다. 여름 1시간, 겨울 4시간인 일정은 7월에 1시간, 1월에
    4시간이다. 5~10월에만 도는 일정은 7월에 1시간, 1월에 ``None``이다::

        season = cron_season(cron, now)
        late = season is not None and (
            now - max(last_success, season.starts_at)
        ).total_seconds() > season.max_gap_seconds + grace

    ``starts_at``부터 세므로 쉬는 달이나 앞 철이 섞이지 않는다. 철이 바뀐 직후에 거짓 경보가 나지
    않고, 새 철의 첫 회차를 놓치면 한 간격 뒤에 안다.

    **몇 달에 한 번 도는 일정에는 쓰지 않는다.** 분기 첫 달에만 도는 일정은 놓쳐도 다음 달이면
    ``None``이 되어 잊는다. `cron_fires`로 지난 회차를 구해 그 뒤에 성공했는지 본다
    (`docs/architecture/schedule-settings.md`의 "지연 판정과 경보").

    ``at``은 `cron_fires`처럼 시간대가 없는 현지 시각이다. 해석할 수 없는 식은 ``ValueError``다.
    """
    if at.tzinfo is not None:
        raise ValueError("시간대가 없는 현지 시각을 받습니다.")
    parts = _parse(raw)

    def running(month: int) -> tuple[int, ...]:
        return tuple(index for index, part in enumerate(parts) if month in part.months)

    active = running(at.month)
    if not active:
        return None
    # 그달의 cron이 일 년 내내 돈다고 보고 잰다. 달의 처음과 끝도 이 간격을 넘지 않는다.
    period = _period([replace(parts[index], months=_EVERY_MONTH) for index in active])
    if period is None:
        raise ValueError("실행 간격을 정할 수 없습니다.")
    start = at.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    for _ in range(11):
        before = (start - _dt.timedelta(days=1)).replace(day=1)
        if running(before.month) != active:
            break
        start = before
    return CronSeason(start, period.min_gap_seconds, period.max_gap_seconds)


def cron_fires(raw: str, start: _dt.datetime, end: _dt.datetime) -> list[_dt.datetime]:
    """``start`` 이상 ``end`` 미만의 실행 시각을 이른 순으로 돌려준다.

    두 시각은 시간대가 없는 그 일정의 현지 시각이다. 한국처럼 일광 절약 시간이 없는 곳에만 쓴다.
    해석할 수 없는 식과 400일을 넘는 기간은 ``ValueError``다.
    """
    if start.tzinfo is not None or end.tzinfo is not None:
        raise ValueError("시간대가 없는 현지 시각을 받습니다.")
    if end - start > _dt.timedelta(days=_HORIZON_DAYS):
        raise ValueError(f"기간은 {_HORIZON_DAYS}일 이하여야 합니다.")
    if not isinstance(raw, str) or not raw.strip() or len(raw) > _MAX_RAW_CHARS:
        raise ValueError("cron 식이 비었거나 너무 깁니다.")
    if end <= start:
        return []
    midnight = start.replace(hour=0, minute=0, second=0, microsecond=0)
    days = (end - midnight).days + 1
    moments: set[_dt.datetime] = set()
    for expression in _expressions(raw):
        moments.update(m for m in _fires(expression, midnight, days) if start <= m < end)
    return sorted(moments)


@lru_cache(maxsize=512)
def max_daily_runs(raw: str) -> int:
    """하루에 가장 많이 실행되는 날의 실행 수. 400일 안에 한 번도 실행되지 않으면 0이다."""
    parts = _parse(raw)
    return max((len(minutes) for _, minutes in _days(parts)), default=0)
