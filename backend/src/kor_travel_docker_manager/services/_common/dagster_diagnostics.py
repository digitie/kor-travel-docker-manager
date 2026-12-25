# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Youn-sok Choi (digitie)
"""Dagster 읽기 전용 진단. 조회 범위·권한·경보와 회수 처리는 앱이 정한다."""

from __future__ import annotations

import math
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Final, Literal

ACTIVE_RUN_STATUSES: Final = frozenset(
    {"QUEUED", "NOT_STARTED", "STARTING", "STARTED", "CANCELING"}
)
"""GraphQL 조회 조건에 그대로 넣어도 되는 상태. 어느 버전의 host나 안다."""
UNFINISHED_RUN_STATUSES: Final = ACTIVE_RUN_STATUSES | {"SUSPENDED"}
"""받아 온 상태를 가를 때 쓴다. `SUSPENDED`는 외부 작업을 기다리며 멈춘 실행이고 옛 Dagster에는
없다. 조회 조건에 넣으면 옛 host가 조회 전체를 거절한다."""
TERMINAL_RUN_STATUSES: Final = frozenset({"SUCCESS", "FAILURE", "CANCELED"})
TICK_STATUSES: Final = ("STARTED", "SKIPPED", "SUCCESS", "FAILURE")


@dataclass(frozen=True, slots=True, kw_only=True)
class RecoveryObservation:
    """한 회차의 대상 순회와 별도 잔여 조회. 회수 수에는 앞 단계의 확정분도 가능하다.

    빈 페이지를 읽으면 순회에 착수한 것이다. 제한 조회는 remaining_complete를
    거짓으로 둔다. 잔여 조회 실패 시 이전 관측의 건수나 경과 시간을 전달하지 않는다.
    """

    scan_started: bool
    scan_complete: bool
    recovered_count: int
    lookup_failed: bool = False
    remaining_count: int | None = None
    remaining_complete: bool = False
    oldest_age_seconds: float | None = None

    def __post_init__(self) -> None:
        flags = (self.scan_started, self.scan_complete, self.lookup_failed, self.remaining_complete)
        if not all(isinstance(flag, bool) for flag in flags):
            raise ValueError("점검 여부는 참 또는 거짓이어야 합니다.")
        if self.scan_complete and not self.scan_started:
            raise ValueError("미착수 순회를 완료로 기록할 수 없습니다.")
        count = self.remaining_count
        if type(self.recovered_count) is not int or self.recovered_count < 0:
            raise ValueError("회수 건수는 0 이상 정수여야 합니다.")
        if count is not None and (type(count) is not int or count < 0):
            raise ValueError("잔여 건수는 0 이상 정수여야 합니다.")
        if (self.lookup_failed and count is not None) or (
            self.remaining_complete and count is None
        ):
            raise ValueError("잔여 조회 결과와 건수가 일치하지 않습니다.")
        age = self.oldest_age_seconds
        if age is not None and (
            not count
            or type(age) not in (int, float)
            or age < 0
            or (isinstance(age, float) and not math.isfinite(age))
        ):
            raise ValueError("잔여가 있을 때만 유한한 0 이상 경과 초를 기록합니다.")

    @property
    def scan_state(self) -> Literal["unchecked", "partial", "complete"]:
        """회수 수와 무관한 이번 순회의 범위."""
        if not self.scan_started:
            return "unchecked"
        return "complete" if self.scan_complete else "partial"

    @property
    def remaining_state(self) -> Literal["present", "clear", "unknown"]:
        """잔여 증거를 우선하고 두 범위 모두 끝까지 확인한 경우만 없음을 확정한다."""
        if self.remaining_count:
            return "present"
        if self.scan_complete and self.remaining_complete:
            return "clear"
        return "unknown"


def has_tick_failure_streak(statuses: Iterable[str], *, count: int) -> bool | None:
    """한 선택자의 최신순 평가 상태 중 첫 count건만 본다. 부족·미상은 None이다.

    평가 중·건너뜀도 순서에 포함한다. 조회 실패와 권한 상실은 호출자가 따로 처리한다.
    """
    if type(count) is not int or count <= 0:
        raise ValueError("평가 횟수는 양의 정수여야 합니다.")
    history = iter(statuses)
    failing = True
    for _ in range(count):
        status = next(history, None)
        if not isinstance(status, str) or status not in TICK_STATUSES:
            return None
        if status != "FAILURE":
            failing = False
    return failing


def run_phase(status: object) -> Literal["active", "terminal", "unknown"]:
    """운영 화면의 실행 상태를 구분한다. 소유자 생존·취소 가능 여부를 판정하지 않는다."""
    if isinstance(status, str):
        if status in UNFINISHED_RUN_STATUSES:
            return "active"
        if status in TERMINAL_RUN_STATUSES:
            return "terminal"
    return "unknown"


def step_status(
    status: object,
) -> Literal["PENDING", "RUNNING", "SUCCEEDED", "FAILED", "SKIPPED"] | None:
    """GraphQL 단계 요약의 기본 상태. 미지원 값의 대체와 재시도 해석은 앱에 둔다."""
    if status is None:
        return "PENDING"
    if not isinstance(status, str):
        return None
    match status:
        case "IN_PROGRESS":
            return "RUNNING"
        case "SUCCESS":
            return "SUCCEEDED"
        case "FAILURE":
            return "FAILED"
        case "SKIPPED":
            return "SKIPPED"
        case _:
            return None
