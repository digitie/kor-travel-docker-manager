# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Youn-sok Choi (digitie)
# Origin: kor-travel-docker-manager@917126a6 backend/src/kor_travel_docker_manager/services/plane_watchdog.py
# 원천 경로를 정확히 보존하는 출처 주석은 한 줄 길이 예외다.
# ruff: noqa: E501
# Modified: 2026-12-17 — Finding 문구·cron 해석을 걷어내고 간격을 입력으로 받는 순수 판정만 남겼다.
"""공용 Dagster plane의 schedule·sensor tick 정지 판정(순수 함수, Dagster import 없음).

daemon의 scheduler·sensor 스레드가 멈추거나 code server가 응답하지 못하면 컨테이너는 healthy인 채
어느 instigator도 tick을 남기지 않는다(2026-11-13~19 Manager 실측). location 단위로 "활성 instigator
중 가장 최근 tick"이 기대 간격의 배수를 넘게 조용하면 정지다.

- 활성: 한 번이라도 tick했고, RUNNING이거나 lookback 안에 tick했다. DB status만 믿지 않는다(STOPPED로
  기록된 채 tick하는 instigator가 있었다). 사람이 끈 instigator는 lookback이 지나면 빠진다.
- 기대 간격: sensor는 ``min_gap_seconds``(없으면 Dagster 기본 30초), schedule은 cron의 최소 간격이다.
  간격을 모르는 instigator(해석 못 한 cron)만 있는 location은 판정하지 않는다.
- 임계: ``max(min_silence_minutes·60, cadence_multiplier × 가장 짧은 기대 간격)``.

``schedules_needing_backfill``은 증분 run feed가 덮지 못하는 긴 창의 schedule을 고른다 — "k주기 동안
성공 없음" 판정 창(``cycles × cron 최대 간격 + grace``)이 feed 수집 시작보다 앞서는 schedule이다.

cron 간격 계산은 소비자(Manager ``cron_period``)가 맡아 ``InstigatorTicks``에 넣는다. 저장소 행을
옮기는 어댑터는 유한하지 않은 간격(NaN·inf)을 None으로 바꾼다 — 형식 오류 행은 ``ValueError``다.
경보 문구·심각도·진단 파일·재시작 제안은 소비자 소유다.
"""

from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

#: Dagster sensor의 기본 ``minimum_interval_seconds``.
SENSOR_DEFAULT_INTERVAL_SECONDS = 30.0


def _finite(value: object, name: str, *, positive: bool = False) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError(f"{name}는 유한한 숫자여야 합니다.")
    if positive and value <= 0:
        raise ValueError(f"{name}는 양수여야 합니다.")
    return float(value)


@dataclass(frozen=True)
class InstigatorTicks:
    """instigator 하나의 tick 관측. 시각은 epoch 초(UTC).

    ``type``은 Dagster ``InstigatorType`` 값을 그대로 넣는다(SCHEDULE·SENSOR·AUTO_MATERIALIZE 등).
    SCHEDULE·SENSOR 밖의 종류는 활성 판정에만 들어가고 기대 간격은 없다.
    """

    location: str
    name: str
    type: str
    status: str
    last_tick: float | None
    #: 기대 tick 간격(초). sensor는 최소 평가 간격, schedule은 cron 최소 간격. 모르면 None.
    min_gap_seconds: float | None = None
    #: schedule cron의 최대 간격(초). 모르면 None.
    max_gap_seconds: float | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.type, str) or not self.type:
            raise ValueError("type은 비어 있지 않은 문자열입니다.")
        if self.last_tick is not None:
            _finite(self.last_tick, "last_tick")
        for value, name in (
            (self.min_gap_seconds, "min_gap_seconds"),
            (self.max_gap_seconds, "max_gap_seconds"),
        ):
            if value is not None and _finite(value, name) < 0:
                raise ValueError(f"{name}는 0 이상이어야 합니다.")

    @property
    def expected_interval(self) -> float | None:
        if self.type == "SENSOR":
            return self.min_gap_seconds or SENSOR_DEFAULT_INTERVAL_SECONDS
        return self.min_gap_seconds if self.type == "SCHEDULE" else None


def active_instigators(
    items: Iterable[InstigatorTicks], now: float, lookback_hours: float
) -> list[InstigatorTicks]:
    """한 번이라도 tick했고, RUNNING이거나 lookback 안에 tick한 instigator."""
    horizon = _finite(now, "now") - _finite(lookback_hours, "lookback_hours", positive=True) * 3600
    return [
        item
        for item in items
        if item.last_tick is not None and (item.status == "RUNNING" or item.last_tick >= horizon)
    ]


@dataclass(frozen=True)
class LocationSilence:
    location: str
    last_tick: float
    silence_seconds: float
    threshold_seconds: float
    active_instigators: int

    @property
    def stalled(self) -> bool:
        return self.silence_seconds > self.threshold_seconds


def location_tick_silences(
    items: Sequence[InstigatorTicks],
    now: float,
    *,
    activity_lookback_hours: float,
    min_silence_minutes: float,
    cadence_multiplier: float,
) -> list[LocationSilence]:
    """location마다 마지막 tick 뒤 침묵과 임계. ``stalled``가 참인 것이 정지다(location 이름순)."""
    now = _finite(now, "now")
    floor = _finite(min_silence_minutes, "min_silence_minutes", positive=True) * 60
    multiplier = _finite(cadence_multiplier, "cadence_multiplier", positive=True)
    by_location: dict[str, list[InstigatorTicks]] = defaultdict(list)
    for item in active_instigators(items, now, activity_lookback_hours):
        if item.location:
            by_location[item.location].append(item)
    result = []
    for location, group in sorted(by_location.items()):
        last_tick = max(item.last_tick for item in group if item.last_tick is not None)
        intervals = [value for value in (item.expected_interval for item in group) if value]
        if not intervals:
            continue  # 기대 간격을 모르면(해석 못 한 cron뿐) 정지를 판정하지 않는다.
        threshold = max(floor, multiplier * min(intervals))
        result.append(LocationSilence(location, last_tick, now - last_tick, threshold, len(group)))
    return result


def schedules_needing_backfill(
    items: Sequence[InstigatorTicks],
    now: float,
    coverage_start: float,
    *,
    cycles: int,
    grace_minutes: float,
    lookback_hours: float,
) -> list[tuple[str, str]]:
    """증분 feed가 덮지 못하는 긴 창의 활성 schedule ``(location, 이름)``(정렬·중복 제거)."""
    if type(cycles) is not int or cycles < 1:
        raise ValueError("cycles는 1 이상 정수여야 합니다.")
    grace = _finite(grace_minutes, "grace_minutes") * 60
    if grace < 0:
        raise ValueError("grace_minutes는 0 이상이어야 합니다.")
    now = _finite(now, "now")
    coverage_start = _finite(coverage_start, "coverage_start")
    wanted = set()
    for item in active_instigators(items, now, lookback_hours):
        if item.type != "SCHEDULE" or not item.location or not item.max_gap_seconds:
            continue
        window = cycles * item.max_gap_seconds + grace
        if now - window < coverage_start:
            wanted.add((item.location, item.name))
    return sorted(wanted)
