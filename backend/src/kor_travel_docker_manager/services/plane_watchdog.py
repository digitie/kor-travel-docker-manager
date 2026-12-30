"""공용 Dagster plane 수집 감시(plane watchdog) — Dagster 밖에서 도는 경보(감사 §4 #1·#3·#19).

2026-11-23 수집 실패 감사는 두 plane 모두 경보가 없어 PinVi(11-13~16)·concierge(11-14~18) run 전부
실패, odroid 특보 이벤트 11-18부터 100% 실패를 아무도 몰랐다고 적었다. 이 모듈은 Manager backend
(systemd)의 백그라운드 루프에서 돌며 다음을 판정한다.

| 규칙 | 근거 자료 |
|---|---|
| location별 N분간 tick 없음 | instigator별 마지막 tick |
| schedule별 k주기 동안 SUCCESS 없음 | schedule tag가 붙은 종료 run + cron 주기 |
| job별 연속 실패 N회 | 종료 run |
| run launch 실패율 | 시작 없이 FAILURE가 된 run의 비율 |
| 공항 통계 사전집계 갱신 지연 | transport 공항 수집 run의 `kortravel/analytics-refresh` 태그 |
| 디스크 사용률·IO 압력(PSI) | statvfs·`/proc/pressure/io` |
| Dagster 컨테이너 열린 fd / nofile 한도 | `/proc/<pid>/fd`·`limits` |
| 공용 Dagster role 연결 수 / CONNECTION LIMIT | `pg_stat_activity`·`pg_roles`(storage DB owner) |
| storage에 닿지 못함 | 위 질의의 연속 실패 |

설계 원칙:

1. **측정과 판정을 나눈다.** 판정 함수(`evaluate_*`)는 시계·파일·네트워크를 만지지 않는 순수
   함수다 — 감사 당시 실제 사건을 fixture로 재생해 결박한다.
2. **Dagster를 믿지 않는다.** Dagster sensor로 만들지 않는다(그 plane이 멈추면 경보도 멈춘다).
   storage는 공용 PostgreSQL을 읽기 전용 트랜잭션으로 직접 읽는다.
3. **죽음이 보이게 한다.** 상태 API는 마지막 평가 시각과 나이를 싣는다. 감시자가 멈추면 화면이
   "마지막 평가 N분 전"으로 그것을 보여 준다. 측정이 실패한 규칙은 "확인 불가"로 보이고, 그 규칙의
   기존 경보는 측정이 돌아올 때까지 그대로 둔다(측정 실패로 경보가 조용히 풀리지 않는다).
4. **발송은 플러그형, 기본 꺼짐.** 기본 경로는 화면 경보 패널·상태 API·Manager 로그다.
"""

from __future__ import annotations

import asyncio
import datetime as _dt
import json
import logging
import math
import os
import threading
import time
from collections import defaultdict, deque
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from functools import lru_cache
from pathlib import Path
from typing import Any, Protocol

import httpx

from kor_travel_docker_manager.services import plane_watchdog_probe as probe_module
from kor_travel_docker_manager.services._common import dagster_tick_watch as tick_watch
from kor_travel_docker_manager.services._common.cron_period import (
    cron_fires,
    cron_period,
    cron_season,
    max_daily_runs,
)
from kor_travel_docker_manager.services._common.dagster_diagnostics import has_tick_failure_streak
from kor_travel_docker_manager.services._common.yaml_strict import (
    load_yaml_rejecting_duplicate_keys,
)
from kor_travel_docker_manager.services.plane_watchdog_probe import (
    ContainerFds,
    DiskObservation,
    Instigator,
    LoadedSchedule,
    ProbeError,
    PrometheusAlerts,
    RoleConnections,
    RunRecord,
    ScheduleHistory,
    TaggedRun,
)
from kor_travel_docker_manager.services.plane_watchdog_restart import (
    RestartCandidate,
    RestartLedger,
    format_restart_message,
    restart_candidates,
)
from kor_travel_docker_manager.services.plane_watchdog_telegram import (
    TelegramNotifier,
    dashboard_link,
)

logger = logging.getLogger(__name__)

PLANE_ALERTS_SCHEMA = "kor-travel-docker-manager.plane-alerts.v1"
CONFIG_RELATIVE_PATH = Path("config/plane-watchdog.yml")

#: 규칙 id → 화면 이름. 순서가 화면의 점검 목록 순서다.
RULE_LABELS: dict[str, str] = {
    "storage_unreachable": "Dagster storage 접근",
    "location_tick_stall": "location tick 정지",
    "schedule_no_success": "schedule 주기 내 성공 없음",
    "schedule_override_unused": "따로 정한 경보 기준이 쓰이지 않음",
    "long_schedule_off": "주기가 긴 schedule이 꺼져 있음",
    "tick_failures": "schedule·sensor tick 연속 실패",
    "consecutive_failures": "job 연속 실패",
    "launch_failure_streak": "location launch 연속 실패",
    "launch_failure_rate": "run launch 실패율",
    "analytics_refresh_lag": "공항 통계 사전집계 갱신",
    "disk_usage": "디스크 사용률",
    "io_pressure": "IO 압력(PSI)",
    "admin_access": "관리 화면 접속 제한",
    "dagster_fd_usage": "Dagster 열린 fd",
    "dagster_role_connections": "공용 Dagster role 연결 수",
    "prometheus_unreachable": "중앙 Prometheus 경보 읽기",
    "prometheus_alerts": "Prometheus 경보 규칙(weather 등)",
}
_STORAGE_RULES = ("location_tick_stall", "schedule_no_success", "schedule_override_unused",
                  "long_schedule_off", "tick_failures",
                  "consecutive_failures", "launch_failure_streak", "launch_failure_rate", "analytics_refresh_lag")
_SEVERITIES = ("warning", "critical")
_RESOLVED_HISTORY = 50
_RETAIN_FEED_HOURS = 48
_FEED_OVERLAP_SECONDS = 300
#: 따로 읽는 schedule 하나의 run 수. 유가는 하루 12회까지 돌아(정기 3회와 재시도 9회) 29시간 창에 15회가 들어간다.
_SCHEDULE_BACKFILL_LIMIT = 30
#: `window_days`의 상한. 일 년에 한 번 도는 schedule까지 받는다.
_OVERRIDE_MAX_WINDOW_DAYS = 400
#: `schedule_overrides` 값의 상한. 7일 넘는 간격이나 50회 넘는 연속 실패는 경보를 끄는 것과 같다.
_OVERRIDE_MAX_GAP_HOURS = 168
_OVERRIDE_MAX_FAILURES = 50
#: 최대 간격이 이보다 긴 schedule은 몇 달에 한 번 도는 것으로 본다. 한 달에 한 번(최대 31일)은 들지 않는다.
_SPARSE_GAP_SECONDS = 31 * 86400
#: 그런 schedule이 며칠 잇달아 도는 한 회차. 실행 사이가 이보다 길면 다른 회차다.
_SPARSE_ROUND_GAP = _dt.timedelta(days=2)
#: 한 회차를 놓쳤다고 보기 전에 더 기다리는 시간.
_SPARSE_SLACK_SECONDS = 4 * 86400
_KST = _dt.timezone(_dt.timedelta(hours=9))
#: 긴 창 schedule의 최근 run을 다시 읽는 간격. feed가 이보다 길게(_RETAIN_FEED_HOURS) 남으므로
#: 두 자료의 합집합은 끊기지 않는다.
_SCHEDULE_BACKFILL_REFRESH_SECONDS = 6 * 3600
#: 공용 webserver가 읽어 둔 일정의 cron을 다시 묻는 간격. 실패하면 다음 평가에서 다시 묻는다.
_LOADED_CRONS_REFRESH_SECONDS = 600
#: cron으로 창이나 임계를 정하는 규칙.
_CRON_RULES = ("location_tick_stall", "schedule_no_success", "schedule_override_unused")
#: 사전집계 규칙이 연속 횟수 외에 더 읽는 run 수(태그 없는 실패 run을 건너뛰고도 연속을 셀 여유).
_ANALYTICS_RUN_MARGIN = 8
#: 질의가 job의 최근 종료 run 30행만 읽으므로(`plane_watchdog_probe._TAGGED_JOB_RUNS_SQL`) 연속 + 여유가 그 안에 들어야 한다.
_ANALYTICS_MAX_CONSECUTIVE = 30 - _ANALYTICS_RUN_MARGIN
#: 아무것도 바꾸지 않은 자동 재시작 거부(C6c lock 경합 등)·직전 재확인 멈춤 뒤 다시 볼 때까지(초).
_RESTART_RETRY_SECONDS = 1800


# ---------------------------------------------------------------------------
# 설정
# ---------------------------------------------------------------------------


class ConfigError(ValueError):
    pass


@dataclass(frozen=True)
class ScheduleOverride:
    """schedule 하나에만 쓰는 경보 기준(`schedule_overrides`)."""

    #: cron에서 구한 최대 간격이 이보다 짧으면 이 값을 쓴다. `window_seconds`와 둘 중 하나만 있다.
    max_gap_seconds: float | None
    #: 몇 달에 한 번 도는 schedule의 창. cron이 그보다 자주 돌게 바뀌면 쓰지 않는다.
    window_seconds: float | None
    #: 그 schedule의 job에 `consecutive_failures.count` 대신 쓴다. 없으면 바꾸지 않는다.
    consecutive_failures: int | None

    def window(self, rule: Mapping[str, Any]) -> float:
        if self.window_seconds is not None:
            return self.window_seconds
        assert self.max_gap_seconds is not None
        return _window_seconds(self.max_gap_seconds, rule)


ScheduleOverrides = Mapping[tuple[str, str], ScheduleOverride]
_NO_OVERRIDES: ScheduleOverrides = {}


@dataclass(frozen=True)
class StoppedSchedule:
    """일부러 꺼 둔 schedule(`stopped_schedules`)."""

    reason: str
    #: 이날(KST)부터는 다시 켜져 있어야 한다. 없으면 계속 꺼 둔다.
    until: _dt.date | None = None

    def expected(self, now: float) -> bool:
        return self.until is None or _dt.datetime.fromtimestamp(now, _KST).date() < self.until


StoppedSchedules = Mapping[tuple[str, str], StoppedSchedule]


@dataclass(frozen=True)
class WatchdogConfig:
    interval_seconds: int
    storage: Mapping[str, Any]
    rules: Mapping[str, Mapping[str, Any]]
    diagnostics: Mapping[str, Any]
    notifiers: Mapping[str, Mapping[str, Any]]
    auto_restart: Mapping[str, Any] = field(default_factory=dict)
    schedule_overrides: ScheduleOverrides = field(default_factory=dict)
    stopped_schedules: StoppedSchedules = field(default_factory=dict)

    def rule(self, name: str) -> Mapping[str, Any]:
        return self.rules[name]

    def enabled(self, name: str) -> bool:
        return bool(self.rules.get(name, {}).get("enabled", False))


_RULE_KEYS: dict[str, dict[str, type | tuple[type, ...]]] = {
    "location_tick_stall": {"enabled": bool, "severity": str, "min_silence_minutes": (int, float),
                            "cadence_multiplier": (int, float), "activity_lookback_hours": (int, float)},
    "schedule_no_success": {"enabled": bool, "severity": str, "cycles": int, "grace_minutes": (int, float)},
    "schedule_override_unused": {"enabled": bool, "severity": str},
    "long_schedule_off": {"enabled": bool, "severity": str, "min_gap_days": (int, float),
                          "grace_minutes": (int, float)},
    "tick_failures": {"enabled": bool, "severity": str, "count": int},
    "consecutive_failures": {"enabled": bool, "severity": str, "count": int, "active_hours": (int, float)},
    "launch_failure_streak": {"enabled": bool, "severity": str, "count": int, "active_hours": (int, float)},
    "launch_failure_rate": {"enabled": bool, "severity": str, "window_minutes": (int, float),
                            "min_failures": int, "min_ratio": (int, float)},
    "analytics_refresh_lag": {"enabled": bool, "location": str, "job": str, "tag_key": str,
                              "warning_values": list, "critical_values": list, "ok_values": list,
                              "consecutive_runs": int, "active_hours": (int, float)},
    "disk_usage": {"enabled": bool, "warning_used_percent": (int, float),
                   "critical_used_percent": (int, float), "paths": list},
    "io_pressure": {"enabled": bool, "severity": str, "full_avg300_percent": (int, float),
                    "for_evaluations": int},
    "admin_access": {"enabled": bool, "for_evaluations": int},
    "dagster_fd_usage": {"enabled": bool, "warning_ratio": (int, float), "critical_ratio": (int, float)},
    "dagster_role_connections": {"enabled": bool, "warning_ratio": (int, float), "critical_ratio": (int, float),
                                 "for_evaluations": int},
    "prometheus_alerts": {"enabled": bool, "timeout_seconds": (int, float), "unreachable_after_failures": int,
                          "critical_severities": list, "critical_alertnames": list},
}
_SECTION_KEYS: dict[str, dict[str, type | tuple[type, ...]]] = {
    "storage": {"statement_timeout_seconds": int, "bootstrap_hours": (int, float),
                "unreachable_after_failures": int},
    "diagnostics": {"enabled": bool, "directory": str, "py_spy": str, "min_interval_minutes": (int, float),
                    "max_captures": int, "log_tail_minutes": int},
    "auto_restart": {"enabled": bool, "hosts": list, "fd_ratio": (int, float), "on_launch_failure_streak": bool,
                     "min_interval_hours": (int, float), "post_restart_capture_seconds": (int, float)},
}
_WEBHOOK_KEYS: dict[str, type | tuple[type, ...]] = {"enabled": bool, "url_env": str,
                                                      "timeout_seconds": (int, float)}
_TELEGRAM_KEYS: dict[str, type | tuple[type, ...]] = {
    "enabled": bool, "token_env": str, "chat_id_env": str, "api_base": str, "timeout_seconds": (int, float),
    "digest_hour_kst": int, "repeat_suppress_minutes": (int, float), "dashboard_url_env": str,
}


def _check_mapping(value: Any, keys: Mapping[str, type | tuple[type, ...]], where: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ConfigError(f"{where}: mapping이어야 합니다")
    if set(value) != set(keys):
        missing = sorted(set(keys) - set(value))
        extra = sorted(set(value) - set(keys))
        raise ConfigError(f"{where}: 키가 다릅니다(빠짐 {missing}, 모름 {extra})")
    for key, expected in keys.items():
        item = value[key]
        # bool은 int의 하위형이다 — 숫자 자리에 true를 쓰면 거부한다.
        if isinstance(item, bool) and expected is not bool:
            raise ConfigError(f"{where}.{key}: 형식이 틀렸습니다")
        if not isinstance(item, expected):
            raise ConfigError(f"{where}.{key}: 형식이 틀렸습니다")
        if isinstance(item, (int, float)) and not isinstance(item, bool) and item < 0:
            raise ConfigError(f"{where}.{key}: 음수일 수 없습니다")
    if "severity" in value and value["severity"] not in _SEVERITIES:
        raise ConfigError(f"{where}.severity: {_SEVERITIES} 중 하나여야 합니다")
    return dict(value)


def _parse_schedule_overrides(items: Any) -> dict[tuple[str, str], ScheduleOverride]:
    if not isinstance(items, list):
        raise ConfigError("schedule_overrides: 목록이어야 합니다")
    limits = {"max_gap_hours": (0, _OVERRIDE_MAX_GAP_HOURS, 3600), "window_days": (1, _OVERRIDE_MAX_WINDOW_DAYS, 86400)}
    parsed: dict[tuple[str, str], ScheduleOverride] = {}
    for index, raw in enumerate(items):
        where = f"schedule_overrides[{index}]"
        basis = "window_days" if isinstance(raw, dict) and "window_days" in raw else "max_gap_hours"
        keys: dict[str, type | tuple[type, ...]] = {"location": str, "schedule": str, basis: (int, float)}
        if isinstance(raw, dict) and "consecutive_failures" in raw:
            keys["consecutive_failures"] = int
        item = _check_mapping(raw, keys, where)
        for key in ("location", "schedule"):
            _check_name(item[key], f"{where}.{key}")
        # nan도 비교에서 걸러진다. float로 바꾸기 전에 보므로 아주 큰 정수도 설정 오류다.
        low, high, unit = limits[basis]
        if not low < item[basis] <= high:
            raise ConfigError(f"{where}.{basis}: {low}보다 크고 {high} 이하여야 합니다")
        if not 1 <= item.get("consecutive_failures", 1) <= _OVERRIDE_MAX_FAILURES:
            raise ConfigError(f"{where}.consecutive_failures: 1~{_OVERRIDE_MAX_FAILURES}이어야 합니다")
        target = (item["location"], item["schedule"])
        if target in parsed:
            raise ConfigError(f"schedule_overrides: {'/'.join(target)}가 두 번 있습니다")
        seconds = float(item[basis]) * unit
        parsed[target] = ScheduleOverride(
            max_gap_seconds=seconds if basis == "max_gap_hours" else None,
            window_seconds=seconds if basis == "window_days" else None,
            consecutive_failures=item.get("consecutive_failures"))
    return parsed


def _check_name(value: Any, where: str) -> None:
    if not isinstance(value, str) or not value.strip() or value != value.strip():
        raise ConfigError(f"{where}: 비우거나 앞뒤에 공백을 둘 수 없습니다")


def _parse_stopped_schedules(items: Any) -> dict[tuple[str, str], StoppedSchedule]:
    if not isinstance(items, list):
        raise ConfigError("stopped_schedules: 목록이어야 합니다")
    parsed: dict[tuple[str, str], StoppedSchedule] = {}
    for index, raw in enumerate(items):
        where = f"stopped_schedules[{index}]"
        keys: dict[str, type | tuple[type, ...]] = {"location": str, "reason": str, "schedules": list}
        if isinstance(raw, dict) and "until" in raw:
            keys["until"] = _dt.date
        item = _check_mapping(raw, keys, where)
        if isinstance(item.get("until"), _dt.datetime):
            raise ConfigError(f"{where}.until: 날짜만 적습니다")
        for key in ("location", "reason"):
            _check_name(item[key], f"{where}.{key}")
        if not item["schedules"]:
            raise ConfigError(f"{where}.schedules: 비울 수 없습니다")
        for name in item["schedules"]:
            _check_name(name, f"{where}.schedules")
            if (item["location"], name) in parsed:
                raise ConfigError(f"stopped_schedules: {item['location']}/{name}가 두 번 있습니다")
            parsed[(item["location"], name)] = StoppedSchedule(item["reason"], item.get("until"))
    return parsed


def _check_analytics_refresh(rule: Mapping[str, Any]) -> None:
    where = "rules.analytics_refresh_lag"
    for key in ("location", "job", "tag_key"):
        if not str(rule[key]).strip():
            raise ConfigError(f"{where}.{key}: 비울 수 없습니다")
    for key in ("warning_values", "critical_values", "ok_values"):
        values = rule[key]
        if (not values and key != "ok_values") or not all(isinstance(value, str) and value.strip() for value in values):
            raise ConfigError(f"{where}.{key}: 비어 있지 않은 문자열 목록이어야 합니다")
    groups = [set(rule[key]) for key in ("warning_values", "critical_values", "ok_values")]
    if any(groups[i] & groups[j] for i in range(3) for j in range(i + 1, 3)):
        raise ConfigError(f"{where}: warning_values·critical_values·ok_values가 겹칩니다")
    if not 1 <= int(rule["consecutive_runs"]) <= _ANALYTICS_MAX_CONSECUTIVE:
        raise ConfigError(f"{where}.consecutive_runs: 1~{_ANALYTICS_MAX_CONSECUTIVE}이어야 합니다")
    if float(rule["active_hours"]) <= 0:
        raise ConfigError(f"{where}.active_hours: 0보다 커야 합니다")


def parse_config(document: Any) -> WatchdogConfig:
    if not isinstance(document, dict):
        raise ConfigError("최상위는 mapping이어야 합니다")
    expected = {"version", "interval_seconds", "storage", "rules", "schedule_overrides", "stopped_schedules",
                "diagnostics", "notifiers", "auto_restart"}
    if set(document) != expected:
        raise ConfigError(f"최상위 키가 다릅니다: {sorted(set(document) ^ expected)}")
    if document["version"] != 1:
        raise ConfigError("version은 1이어야 합니다")
    interval = document["interval_seconds"]
    if isinstance(interval, bool) or not isinstance(interval, int) or interval < 30:
        raise ConfigError("interval_seconds는 30 이상의 정수여야 합니다")
    rules_raw = document["rules"]
    if not isinstance(rules_raw, dict) or set(rules_raw) != set(_RULE_KEYS):
        raise ConfigError(f"rules는 {sorted(_RULE_KEYS)}를 정확히 가져야 합니다")
    rules = {name: _check_mapping(rules_raw[name], keys, f"rules.{name}") for name, keys in _RULE_KEYS.items()}
    if not all(isinstance(path, str) and path.startswith("/") for path in rules["disk_usage"]["paths"]):
        raise ConfigError("rules.disk_usage.paths는 절대 경로 목록이어야 합니다")
    if rules["disk_usage"]["warning_used_percent"] > rules["disk_usage"]["critical_used_percent"]:
        raise ConfigError("rules.disk_usage: warning이 critical보다 클 수 없습니다")
    if rules["dagster_fd_usage"]["warning_ratio"] > rules["dagster_fd_usage"]["critical_ratio"]:
        raise ConfigError("rules.dagster_fd_usage: warning이 critical보다 클 수 없습니다")
    role_rule = rules["dagster_role_connections"]
    if not 0 < float(role_rule["warning_ratio"]) <= float(role_rule["critical_ratio"]) <= 1:
        raise ConfigError("rules.dagster_role_connections: 0 < warning_ratio ≤ critical_ratio ≤ 1이어야 합니다")
    if not 1 <= role_rule["for_evaluations"] <= 30:
        raise ConfigError("rules.dagster_role_connections.for_evaluations: 1~30이어야 합니다")
    if not 1 <= rules["admin_access"]["for_evaluations"] <= 30:
        raise ConfigError("rules.admin_access.for_evaluations: 1~30이어야 합니다")
    if rules["tick_failures"]["count"] < 1:
        raise ConfigError("rules.tick_failures.count: 1 이상이어야 합니다")
    stall_rule = rules["location_tick_stall"]
    # tick 정지 판정(Common `dagster_tick_watch`)은 유한한 양수만 받는다 — 평가 중 예외 대신 설정 오류로 막는다.
    for key in ("min_silence_minutes", "cadence_multiplier", "activity_lookback_hours"):
        if not (math.isfinite(stall_rule[key]) and stall_rule[key] > 0):
            raise ConfigError(f"rules.location_tick_stall.{key}: 유한한 양수여야 합니다")
    no_success_rule = rules["schedule_no_success"]
    if no_success_rule["cycles"] < 1:
        raise ConfigError("rules.schedule_no_success.cycles: 1 이상이어야 합니다")
    if not math.isfinite(no_success_rule["grace_minutes"]):
        raise ConfigError("rules.schedule_no_success.grace_minutes: 유한한 수여야 합니다")
    schedule_overrides = _parse_schedule_overrides(document["schedule_overrides"])
    if not (math.isfinite(rules["long_schedule_off"]["min_gap_days"]) and rules["long_schedule_off"]["min_gap_days"] >= 1):
        raise ConfigError("rules.long_schedule_off.min_gap_days: 1 이상이어야 합니다")
    if not 0 <= rules["long_schedule_off"]["grace_minutes"] <= 1440:
        raise ConfigError("rules.long_schedule_off.grace_minutes: 0 이상 1440 이하여야 합니다")
    _check_analytics_refresh(rules["analytics_refresh_lag"])
    prom_rule = rules["prometheus_alerts"]
    if not 1 <= float(prom_rule["timeout_seconds"]) <= 30:
        raise ConfigError("rules.prometheus_alerts.timeout_seconds는 1~30이어야 합니다")
    if not 1 <= prom_rule["unreachable_after_failures"] <= 30:
        raise ConfigError("rules.prometheus_alerts.unreachable_after_failures는 1~30이어야 합니다")
    if not all(isinstance(value, str) and value.strip() for value in prom_rule["critical_severities"]):
        raise ConfigError("rules.prometheus_alerts.critical_severities는 문자열 목록이어야 합니다")
    if not all(isinstance(value, str) and value.strip() for value in prom_rule["critical_alertnames"]):
        raise ConfigError("rules.prometheus_alerts.critical_alertnames는 문자열 목록이어야 합니다")
    storage =_check_mapping(document["storage"], _SECTION_KEYS["storage"], "storage")
    diagnostics = _check_mapping(document["diagnostics"], _SECTION_KEYS["diagnostics"], "diagnostics")
    auto_restart = _check_mapping(document["auto_restart"], _SECTION_KEYS["auto_restart"], "auto_restart")
    if not all(isinstance(host, str) and host.strip() for host in auto_restart["hosts"]):
        raise ConfigError("auto_restart.hosts는 호스트 이름 목록이어야 합니다")
    # 소유자 승인 한도(fd 90% 이상, 컨테이너당 6시간 1회)보다 느슨하게는 못 바꾼다 — 더 엄격하게만.
    if not 0.9 <= float(auto_restart["fd_ratio"]) <= 1:
        raise ConfigError("auto_restart.fd_ratio는 0.9~1이어야 합니다(소유자 승인 한도)")
    if float(auto_restart["min_interval_hours"]) < 6:
        raise ConfigError("auto_restart.min_interval_hours는 6 이상이어야 합니다(소유자 승인 한도)")
    notifiers_raw = document["notifiers"]
    if not isinstance(notifiers_raw, dict) or set(notifiers_raw) != {"webhook", "telegram"}:
        raise ConfigError("notifiers는 webhook·telegram을 가져야 합니다")
    notifiers = {"webhook": _check_mapping(notifiers_raw["webhook"], _WEBHOOK_KEYS, "notifiers.webhook"),
                 "telegram": _check_mapping(notifiers_raw["telegram"], _TELEGRAM_KEYS, "notifiers.telegram")}
    telegram = notifiers["telegram"]
    if not 1 <= float(telegram["timeout_seconds"]) <= 30:
        raise ConfigError("notifiers.telegram.timeout_seconds는 1~30이어야 합니다")
    if not 0 <= telegram["digest_hour_kst"] <= 23:
        raise ConfigError("notifiers.telegram.digest_hour_kst는 0~23이어야 합니다")
    if not str(telegram["api_base"]).startswith("https://"):
        raise ConfigError("notifiers.telegram.api_base는 https://여야 합니다")
    for key in ("token_env", "chat_id_env", "dashboard_url_env"):
        if not str(telegram[key]).strip():
            raise ConfigError(f"notifiers.telegram.{key}: 비울 수 없습니다")
    return WatchdogConfig(interval_seconds=interval, storage=storage, rules=rules,
                          diagnostics=diagnostics, notifiers=notifiers, auto_restart=auto_restart,
                          schedule_overrides=schedule_overrides,
                          stopped_schedules=_parse_stopped_schedules(document["stopped_schedules"]))


def load_config(path: Path | None = None) -> WatchdogConfig:
    if path is None:
        from kor_travel_docker_manager.services.registry import get_project_root

        path = Path(get_project_root()) / CONFIG_RELATIVE_PATH
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise ConfigError(f"{path.name}을 읽을 수 없습니다: {exc.strerror or exc}") from exc
    try:
        document = load_yaml_rejecting_duplicate_keys(text)
    except Exception as exc:  # noqa: BLE001 - YAML 오류 종류와 무관하게 설정 오류다
        raise ConfigError(f"{path.name}을 해석할 수 없습니다: {exc}") from exc
    return parse_config(document)


# ---------------------------------------------------------------------------
# 판정(순수 함수)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Finding:
    rule: str
    subject: str
    severity: str
    title: str
    detail: str
    evidence: Mapping[str, Any] = field(default_factory=dict)

    @property
    def key(self) -> str:
        return f"{self.rule}:{self.subject}"


def _iso(epoch: float | None) -> str | None:
    if epoch is None:
        return None
    return _dt.datetime.fromtimestamp(epoch, _dt.UTC).isoformat().replace("+00:00", "Z")


def _human_duration(seconds: float) -> str:
    seconds = max(0, int(seconds))
    if seconds < 3600:
        return f"{max(1, seconds // 60)}분"
    if seconds < 2 * 86400:
        hours, rest = divmod(seconds, 3600)
        return f"{hours}시간 {rest // 60}분" if rest >= 60 else f"{hours}시간"
    return f"{seconds / 86400:.1f}일"


def _finite_or_none(value: float | None) -> float | None:
    return value if value is not None and math.isfinite(value) and value >= 0 else None


@dataclass(frozen=True)
class _Cadence:
    """cron이 어느 달에 도는 간격(초)."""

    min_gap: float
    max_gap: float
    #: 몇 달에 한 번 도는 schedule만 있다. 한 회차의 첫 실행에서 성공한 뒤 다음 회차가 끝날 때까지와 여유.
    sparse_window: float | None = None
    #: 그런 schedule이 하루에 가장 많이 도는 수.
    sparse_daily_runs: int = 0


@lru_cache(maxsize=1024)
def _cadence(cron: str | None, month: int) -> _Cadence | None:
    """그달에 도는 간격. 여름과 겨울의 주기가 다른 schedule을 섞어 보지 않는다."""

    whole = cron_period(cron)
    if cron is None or whole is None:
        return None
    if whole.max_gap_seconds > _SPARSE_GAP_SECONDS and (window := _sparse_window(cron)) is not None:
        return _Cadence(whole.min_gap_seconds, whole.max_gap_seconds, window, max_daily_runs(cron))
    # 그달에 돌지 않으면(쉬는 철) 한 해 전체의 간격을 쓴다.
    period = cron_season(cron, _dt.datetime(2026, month, 1)) or whole
    return _Cadence(period.min_gap_seconds, period.max_gap_seconds)


def _sparse_window(cron: str) -> float | None:
    """몇 달에 한 번, 며칠만 도는 schedule의 창. 한 회차가 한 달을 넘으면(한 철 내내 돌면) ``None``이다."""

    # `cron_fires`는 한 번에 400일까지 준다. 두 번 이어 읽어 어느 회차도 잘린 채로만 보이지 않게 한다.
    start, step = _dt.datetime(2026, 1, 1), _dt.timedelta(days=400)
    rounds: list[list[_dt.datetime]] = []
    for at in [*cron_fires(cron, start, start + step), *cron_fires(cron, start + step, start + 2 * step)]:
        if rounds and at - rounds[-1][-1] <= _SPARSE_ROUND_GAP:
            rounds[-1].append(at)
        else:
            rounds.append([at])
    if max(days[-1] - days[0] for days in rounds).total_seconds() > _SPARSE_GAP_SECONDS:
        return None
    longest = max(later[-1] - earlier[0] for earlier, later in zip(rounds, rounds[1:], strict=False))
    return longest.total_seconds() + _SPARSE_SLACK_SECONDS


def _cadences(cron: str | None, *moments: float) -> list[_Cadence]:
    """그 시각들이 든 달마다의 간격. 달이 바뀐 직후에는 앞 달의 느린 주기도 함께 본다."""

    months = {_dt.datetime.fromtimestamp(moment, _KST).month for moment in moments}
    return [cadence for month in months if (cadence := _cadence(cron, month)) is not None]


def _tick_view(instigator: Instigator, now: float) -> tick_watch.InstigatorTicks:
    """저장소 행 → Common 판정 입력. cron 간격은 Manager가 계산해 넣는다.

    마지막 tick이 지난달이면 두 달 가운데 느린 쪽으로 본다.

    Common은 유한하지 않은 값을 `ValueError`로 거부한다 — 감시 루프가 행 하나 때문에 멈추지 않도록
    유한하지 않은 시각·간격은 "모름"(None)으로 옮긴다(어댑터 책임, Common 모듈 docstring).
    """

    last_tick = _finite_or_none(instigator.last_tick)
    if instigator.type == "SENSOR":
        min_gap, max_gap = _finite_or_none(instigator.min_interval), None
    else:
        cadences = _cadences(instigator.cron, now, now if last_tick is None else last_tick)
        min_gap = max((item.min_gap for item in cadences), default=None)
        max_gap = max((item.max_gap for item in cadences), default=None)
    return tick_watch.InstigatorTicks(
        location=instigator.location, name=instigator.name, type=instigator.type or "UNKNOWN",
        status=instigator.status,
        last_tick=last_tick,
        min_gap_seconds=min_gap, max_gap_seconds=max_gap,
    )


def active_instigators(instigators: Iterable[Instigator], now: float, lookback_hours: float) -> list[Instigator]:
    """한 번이라도 tick했고, RUNNING이거나 lookback 안에 tick한 instigator(판정은 Common `dagster_tick_watch`).

    DB의 status만 믿지 않는다 — odroid transport는 STOPPED로 기록된 채 5분마다 tick한다(2026-11-24
    실측). 거꾸로 사람이 끈 instigator는 lookback이 지나면 활성에서 빠진다.
    """

    pairs = [(item, _tick_view(item, now)) for item in instigators]
    kept = {id(view) for view in tick_watch.active_instigators([view for _, view in pairs], now, lookback_hours)}
    return [item for item, view in pairs if id(view) in kept]


#: code-server가 응답하지 못하는 흔적. EMFILE(열린 fd 한도)는 문구에 그대로 실리기도 하지만, n150 PinVi
#: 사건(11-14)의 sensor tick 오류는 `DagsterUserCodeUnreachableError` → `DagsterCodeLocationLoadError`로만
#: 남았다(2026-11-24 tick_body 실측, "Too many open files" 문구 없음). 둘 다 code-server 재시작 제안 대상이다.
_EMFILE_MARKERS = ("Too many open files", "Errno 24", "EMFILE")
_UNREACHABLE_MARKERS = ("DagsterUserCodeUnreachableError", "DagsterCodeLocationLoadError")


def is_emfile(text: str) -> bool:
    return any(marker in text for marker in _EMFILE_MARKERS)


def is_code_server_unreachable(text: str) -> bool:
    return is_emfile(text) or any(marker in text for marker in _UNREACHABLE_MARKERS)


def restart_hint(location: str, containers_by_location: Mapping[str, str]) -> str:
    """code-server 재시작 **제안** 문구. 자동 재시작은 `auto_restart` 조건(grpc fd·launch 연속 실패, 실행 중 run 0,
    컨테이너당 6시간 1회, 허용 호스트)이 맞을 때만 Manager가 한다 — 나머지는 사람 몫이다."""

    container = containers_by_location.get(location) or "<그 location의 code-server 컨테이너>"
    return ("code-server가 run을 띄우거나 sensor를 평가하지 못하고 있습니다(fd 고갈 등). 컨테이너 "
            "healthcheck는 이때도 healthy로 남습니다(2026-11-13~18 실측). Dagster 열린 fd 점검을 함께 보고 "
            "재시작을 검토하세요(자동 재시작은 조건이 맞을 때만 — 수집 경보 패널의 자동 재시작 줄): "
            f"sudo -n docker restart {container}")


#: location별 침묵과 임계(Common `dagster_tick_watch.LocationSilence`). 화면 상태 목록이 이 모양을 그대로 쓴다.
LocationTickState = tick_watch.LocationSilence


def evaluate_location_stalls(
    instigators: Sequence[Instigator], now: float, rule: Mapping[str, Any]
) -> tuple[list[Finding], list[LocationTickState]]:
    """판정은 Common `location_tick_silences`, 경보 문구·심각도는 Manager 몫이다."""

    states = tick_watch.location_tick_silences(
        [_tick_view(item, now) for item in instigators], now,
        activity_lookback_hours=float(rule["activity_lookback_hours"]),
        min_silence_minutes=float(rule["min_silence_minutes"]),
        cadence_multiplier=float(rule["cadence_multiplier"]),
    )
    findings: list[Finding] = []
    for state in states:
        if not state.stalled:
            continue
        location, last_tick, silence, threshold = (
            state.location, state.last_tick, state.silence_seconds, state.threshold_seconds)
        findings.append(Finding(
            rule="location_tick_stall", subject=location, severity=str(rule["severity"]),
            title=f"{location}: {_human_duration(silence)}째 schedule·sensor tick이 없습니다",
            detail=(f"활성 schedule·sensor {state.active_instigators}개 중 어느 것도 tick을 남기지 않았습니다. "
                    f"마지막 tick {_iso(last_tick)}, 임계 {_human_duration(threshold)}. "
                    "daemon·code-server 스레드 상태를 진단 파일로 남깁니다."),
            evidence={"last_tick_at": _iso(last_tick), "silence_seconds": round(silence),
                      "threshold_seconds": round(threshold), "active_instigators": state.active_instigators},
        ))
    return findings, states


def _no_success_view(
    instigator: Instigator, overrides: ScheduleOverrides, rule: Mapping[str, Any], now: float
) -> tick_watch.InstigatorTicks:
    # Common은 창을 cycles × 최대 간격 + grace로 센다. 정한 창이 그대로 나오는 간격을 넣는다.
    window = _schedule_window(instigator, rule, now, overrides)
    gap = None if window is None else (window - float(rule["grace_minutes"]) * 60) / int(rule["cycles"])
    return replace(_tick_view(instigator, now), max_gap_seconds=gap)


def _window_seconds(max_gap_seconds: float, rule: Mapping[str, Any]) -> float:
    return int(rule["cycles"]) * max_gap_seconds + float(rule["grace_minutes"]) * 60


def _schedule_window(
    instigator: Instigator, rule: Mapping[str, Any], now: float, overrides: ScheduleOverrides = _NO_OVERRIDES
) -> float | None:
    """성공을 찾는 창. 그달의 주기로 정하고, 창이 지난달에 걸치면 두 달 가운데 긴 쪽을 쓴다.

    `schedule_overrides`의 간격보다 짧게 두지 않는다. 몇 달에 한 번 도는 schedule은 3주기를 기다리면 너무 늦으므로
    한 회차를 놓친 때까지만 기다린다. 그런 schedule에만 `window_days`를 쓴다.
    """

    if instigator.type == "SENSOR":
        return None
    override = overrides.get((instigator.location, instigator.name))
    fixed = override.window_seconds if override else None
    least = override.window(rule) if override and fixed is None else 0.0

    def widest(*moments: float) -> float:
        cadences = _cadences(instigator.cron, *moments)
        if fixed is not None and (not cadences or any(item.sparse_window is not None for item in cadences)):
            return fixed
        windows = [_window_seconds(item.max_gap, rule) if item.sparse_window is None
                   else min(item.sparse_window, _window_seconds(item.max_gap, rule)) for item in cadences]
        return max([least, *windows])

    window = widest(now)
    return widest(now, now - window) or None


def location_recent_tick(instigators: Sequence[Instigator], location: str, since: float) -> float | None:
    """그 location의 schedule·sensor가 ``since`` 뒤에 남긴 마지막 tick."""

    ticks = [_finite_or_none(row.last_tick) for row in instigators if row.location == location]
    return max((tick for tick in ticks if tick is not None and tick >= since), default=None)


def evaluate_schedule_override_targets(
    instigators: Sequence[Instigator], now: float, no_success_rule: Mapping[str, Any], severity: str,
    lookback_hours: float, overrides: ScheduleOverrides, active_since: Mapping[str, float],
) -> list[Finding]:
    """`schedule_overrides`가 가리키는 schedule이 실제로 도는지 본다(이름이 바뀌면 지정이 조용히 풀린다).

    그 location이 `lookback_hours` 안에 tick했는데 지정한 schedule만 판정 창 넘게 tick이 없으면 낸다. 저장소에는
    없어진 schedule의 행도, 다른 서버로 옮긴 location의 행도 남으므로 행이 있는지만 보지 않는다. tick이 한 번도 없으면
    새 plane의 첫 회차 전일 수 있으므로, 이 감시가 그 location이 도는 것을 창만큼 본 뒤에(`active_since`) 낸다.
    """

    findings: list[Finding] = []
    for (location, name), override in overrides.items():
        latest = location_recent_tick(instigators, location, now - lookback_hours * 3600)
        if latest is None:
            continue
        own = max((tick for row in instigators if (row.type, row.location, row.name) == ("SCHEDULE", location, name)
                   and (tick := _finite_or_none(row.last_tick)) is not None), default=None)
        window = override.window(no_success_rule)
        if now - (own if own is not None else active_since.get(location, now)) <= window:
            continue
        findings.append(Finding(
            rule="schedule_override_unused", subject=f"{location}/{name}", severity=severity,
            title=f"경보 기준을 따로 정한 schedule {name}이 돌지 않습니다",
            detail=(f"{location}의 다른 schedule·sensor는 도는데 이 schedule의 마지막 tick은 {_iso(own) or '없음'}입니다. "
                    "이름이 바뀌었거나 꺼졌습니다. 이름이 바뀌었으면 config/plane-watchdog.yml의 "
                    "schedule_overrides를 고치세요. 고칠 때까지 새 이름은 기본 기준으로 판정합니다. "
                    "일부러 껐다면 지정을 지우세요."),
            evidence={"last_tick_at": _iso(own), "location_last_tick_at": _iso(latest),
                      "window_seconds": round(window)},
        ))
    return findings


def evaluate_long_schedules_off(
    loaded: Mapping[tuple[str, str], LoadedSchedule], now: float, rule: Mapping[str, Any], stopped: StoppedSchedules,
    resumed: Iterable[tuple[str, str]] = (), off_since: Mapping[tuple[str, str], float] | None = None,
) -> list[Finding]:
    """주기가 `min_gap_days` 이상인데 꺼져 있는 schedule. 다음 회차가 멀어 꺼진 것을 오래 모른다.

    배포는 schedule을 잠시 멈췄다 다시 켠다. 그래서 꺼진 것을 처음 본 때(`off_since`)부터 `grace_minutes`가 지나야 낸다.
    처음 본 때를 모르면 바로 낸다.

    일부러 끈 것은 `stopped_schedules`에 적는다. `until`이 지났거나, 적은 뒤 켜진 적이 있는데(`resumed`) 꺼져 있으면 낸다.
    적어 둔 것이 켜져 있으면 목록에서 지우라고 알린다.
    """

    findings: list[Finding] = []
    again = set(resumed)
    for (location, name), item in sorted(loaded.items()):
        known = stopped.get((location, name))
        if known is not None and item.running:
            findings.append(Finding(
                rule="long_schedule_off", subject=f"stopped_schedules/{location}/{name}", severity=str(rule["severity"]),
                title=f"{name}이 켜졌습니다. 끈 목록에서 지우세요",
                detail=(f"{location}의 이 schedule은 일부러 끈 목록에 있습니다(이유: {known.reason}). 지금은 켜져 있으니 "
                        "config/plane-watchdog.yml의 stopped_schedules에서 지우세요. 지우기 전에도 다시 꺼지면 알립니다."),
                evidence={"cron": item.cron},
            ))
            continue
        period = cron_period(item.cron)
        if (item.running or period is None or period.max_gap_seconds < float(rule["min_gap_days"]) * 86400
                or (known is not None and (location, name) not in again and known.expected(now))):
            continue
        since = (off_since or {}).get((location, name))
        if since is not None and now - since < float(rule["grace_minutes"]) * 60:
            continue
        findings.append(Finding(
            rule="long_schedule_off", subject=f"{location}/{name}", severity=str(rule["severity"]),
            title=f"{name}이 꺼져 있습니다",
            detail=(f"{location}의 이 schedule은 길면 {_human_duration(period.max_gap_seconds)}에 한 번 돕니다(cron {item.cron}). "
                    + ("" if known is None else "끈 목록에 있지만 한 번 켜진 뒤 다시 꺼졌습니다. " if (location, name) in again
                       else f"{known.until}부터 다시 켜기로 한 것입니다. ")
                    + "Dagster에서 켜세요. 일부러 껐다면 config/plane-watchdog.yml의 stopped_schedules에 이유와 함께 적으세요."),
            evidence={"cron": item.cron, "max_gap_seconds": round(period.max_gap_seconds), "off_seen_at": _iso(since)},
        ))
    return findings


def _jobs_by_schedule(
    feed: Iterable[RunRecord], backfill: Mapping[tuple[str, str], ScheduleHistory]
) -> dict[tuple[str, str], set[str]]:
    jobs: dict[tuple[str, str], set[str]] = defaultdict(set)
    for record in feed:
        if record.schedule:
            jobs[(record.location, record.schedule)].add(record.job)
    for key, history in backfill.items():
        jobs[key].update(record.job for record in history.runs)
    return jobs


def consecutive_failure_counts(
    instigators: Sequence[Instigator], feed: Iterable[RunRecord],
    backfill: Mapping[tuple[str, str], ScheduleHistory], now: float, rule: Mapping[str, Any],
    overrides: ScheduleOverrides = _NO_OVERRIDES,
) -> dict[tuple[str, str], int]:
    """(location, job)별로 `count`와 다른 연속 실패 횟수. job은 그 schedule의 run에서 찾는다.

    몇 달에 한 번 도는 schedule은 관측 범위에 드는 run이 `count`보다 적을 수 있어, 그 안에 들 수 있는 수로 줄인다.
    """

    wanted: dict[tuple[str, str], int] = {}
    for item in instigators:
        daily = max((cadence.sparse_daily_runs for cadence in _cadences(item.cron, now)), default=0)
        if item.type == "SCHEDULE" and daily:
            wanted[(item.location, item.name)] = min(int(rule["count"]), max(2, daily * _RETAIN_FEED_HOURS // 24))
    wanted.update({key: override.consecutive_failures for key, override in overrides.items()
                   if override.consecutive_failures is not None})
    jobs = _jobs_by_schedule(feed, backfill)
    return {(key[0], job): count for key, count in wanted.items() for job in jobs.get(key, ())}


def schedules_needing_backfill(
    instigators: Sequence[Instigator], now: float, coverage_start: float,
    rule: Mapping[str, Any], lookback_hours: float, overrides: ScheduleOverrides = _NO_OVERRIDES,
) -> list[tuple[str, str]]:
    """증분 feed가 덮지 못하는 긴 창의 schedule(location, 이름). 판정은 Common `dagster_tick_watch`."""

    return tick_watch.schedules_needing_backfill(
        [_no_success_view(item, overrides, rule, now) for item in instigators], now, coverage_start,
        cycles=int(rule["cycles"]), grace_minutes=float(rule["grace_minutes"]), lookback_hours=lookback_hours,
    )


def evaluate_schedule_no_success(
    instigators: Sequence[Instigator],
    feed: Sequence[RunRecord],
    backfill: Mapping[tuple[str, str], ScheduleHistory],
    now: float,
    coverage_start: float,
    rule: Mapping[str, Any],
    lookback_hours: float,
    overrides: ScheduleOverrides = _NO_OVERRIDES,
) -> list[Finding]:
    """창(`_schedule_window`) 안에 종료 run이 있고 성공이 0이면 낸다.

    run은 그 schedule이 띄운 run의 job(같은 location)으로 모은다 — 재실행 run은 schedule tag가
    없을 수 있으나 같은 job이므로 성공으로 센다.
    """

    jobs_by_schedule = _jobs_by_schedule(feed, backfill)
    feed_by_job: dict[tuple[str, str], list[RunRecord]] = defaultdict(list)
    for record in feed:
        feed_by_job[(record.location, record.job)].append(record)

    findings: list[Finding] = []
    for item in active_instigators(instigators, now, lookback_hours):
        if item.type != "SCHEDULE" or not item.location:
            continue
        window = _schedule_window(item, rule, now, overrides)
        if window is None:
            continue
        key = (item.location, item.name)
        start = now - window
        history = backfill.get(key)
        if start < min(coverage_start, history.covered_from if history else math.inf):
            continue  # 창 앞부분을 모른다(따로 읽은 run도 거기까지 닿지 않는다) — 모르는 것으로 경보를 내지 않는다.
        jobs = jobs_by_schedule.get(key, set())
        if not jobs:
            continue
        runs: dict[str, RunRecord] = {}
        for job in jobs:
            for record in feed_by_job.get((item.location, job), []):
                runs[record.run_id] = record
        for record in history.runs if history else ():
            runs[record.run_id] = record
        in_window = [record for record in runs.values() if record.created >= start]
        successes = [record for record in in_window if record.status == "SUCCESS"]
        failures = [record for record in in_window if record.status in ("FAILURE", "CANCELED")]
        if successes or not failures:
            continue
        last_success = max((record.created for record in runs.values() if record.status == "SUCCESS"),
                           default=None)
        job_text = ", ".join(sorted(jobs))
        findings.append(Finding(
            rule="schedule_no_success", subject=f"{item.location}/{item.name}",
            severity=str(rule["severity"]),
            title=f"{job_text}: 최근 {_human_duration(window)} 동안 성공이 없습니다",
            detail=(f"schedule {item.name}({item.location}, cron {item.cron})의 창 안 종료 run "
                    f"{len(failures)}건이 모두 실패·취소입니다. 마지막 성공: "
                    f"{_iso(last_success) or '관측 범위 밖'}."),
            evidence={"jobs": sorted(jobs), "window_seconds": round(window), "failures": len(failures),
                      "last_success_at": _iso(last_success),
                      "latest_failure_at": _iso(max(record.updated for record in failures))},
        ))
    return findings


def evaluate_tick_failures(
    instigators: Sequence[Instigator], now: float, rule: Mapping[str, Any], lookback_hours: float,
    containers_by_location: Mapping[str, str] | None = None,
) -> list[Finding]:
    """location별로, 최근 tick ``count``개가 모두 FAILURE인 schedule·sensor를 모은다.

    n150 fd 고갈 때 PinVi·concierge의 sensor tick이 같은 OSError로 55·100시간 실패했다.
    """

    containers = containers_by_location or {}
    count = int(rule["count"])
    failing: dict[str, list[Instigator]] = defaultdict(list)
    for item in active_instigators(instigators, now, lookback_hours):
        statuses = (status for _, status, _ in item.recent_ticks)
        if item.location and has_tick_failure_streak(statuses, count=count) is True:
            failing[item.location].append(item)
    findings: list[Finding] = []
    for location, items in sorted(failing.items()):
        # 오류 문구에는 instigator 이름이 섞이므로 예외 종류(첫 줄의 ':' 앞)로 묶는다.
        kinds: dict[str, int] = defaultdict(int)
        for item in items:
            first_line = (item.recent_ticks[0][2] or "(오류 문구 없음)").splitlines()[0]
            kinds[first_line.split(":", 1)[0][:160]] += 1
        common, common_count = max(kinds.items(), key=lambda pair: pair[1])
        latest_errors = [item.recent_ticks[0][2] for item in items]
        emfile = any(is_emfile(text) for text in latest_errors)
        unreachable = any(is_code_server_unreachable(text) for text in latest_errors)
        names = sorted(item.name for item in items)
        detail = (f"{', '.join(names[:8])}{' 외' if len(names) > 8 else ''}. "
                  f"가장 흔한 오류({common_count}개): {common}.")
        if unreachable:
            detail += " " + restart_hint(location, containers)
        findings.append(Finding(
            rule="tick_failures", subject=location, severity=str(rule["severity"]),
            title=f"{location}: schedule·sensor {len(items)}개가 최근 tick {count}회 연속 실패",
            detail=detail,
            evidence={"instigators": names, "common_error": common, "emfile": emfile,
                      "code_server_unreachable": unreachable,
                      "latest_failure_at": _iso(max(item.recent_ticks[0][0] for item in items))},
        ))
    return findings


def evaluate_launch_failure_streak(
    feed: Sequence[RunRecord], now: float, rule: Mapping[str, Any],
    containers_by_location: Mapping[str, str] | None = None,
) -> list[Finding]:
    """location별로 최근 종료 run이 ``count``회 연속 "시작하지 못한 FAILURE"인가.

    시작한 run(성공이든 실패든)이 끼면 끊는다. 큐에서 취소된 run은 건너뛴다.
    """

    containers = containers_by_location or {}
    by_location: dict[str, list[RunRecord]] = defaultdict(list)
    for record in feed:
        by_location[record.location].append(record)
    threshold = int(rule["count"])
    horizon = now - float(rule["active_hours"]) * 3600
    findings: list[Finding] = []
    for location, records in sorted(by_location.items()):
        if not location:
            continue
        streak: list[RunRecord] = []
        for record in sorted(records, key=lambda r: (r.updated, r.created), reverse=True):
            if record.status == "CANCELED" and record.never_started:
                continue
            if record.status == "FAILURE" and record.never_started:
                streak.append(record)
                continue
            break
        if len(streak) < threshold or streak[0].updated < horizon:
            continue
        jobs = sorted({record.job for record in streak})
        findings.append(Finding(
            rule="launch_failure_streak", subject=location, severity=str(rule["severity"]),
            title=f"{location}: run launch {len(streak)}회 연속 실패",
            detail=(f"{_iso(streak[-1].updated)}부터 이 location의 run이 하나도 시작하지 못했습니다"
                    f"(job {len(jobs)}개). " + restart_hint(location, containers)),
            evidence={"streak": len(streak), "jobs": jobs, "first_failure_at": _iso(streak[-1].updated),
                      "latest_failure_at": _iso(streak[0].updated)},
        ))
    return findings


def evaluate_consecutive_failures(
    feed: Sequence[RunRecord], now: float, rule: Mapping[str, Any],
    suppressed_jobs: Iterable[tuple[str, str]] = (), counts: Mapping[tuple[str, str], int] | None = None,
) -> list[Finding]:
    suppressed = set(suppressed_jobs)
    by_job: dict[tuple[str, str], list[RunRecord]] = defaultdict(list)
    for record in feed:
        by_job[(record.location, record.job)].append(record)
    horizon = now - float(rule["active_hours"]) * 3600
    findings: list[Finding] = []
    for (location, job), records in sorted(by_job.items()):
        if (location, job) in suppressed:
            continue
        streak: list[RunRecord] = []
        for record in sorted(records, key=lambda r: (r.created, r.updated), reverse=True):
            if record.status == "SUCCESS":
                break
            if record.status == "FAILURE":
                streak.append(record)
        threshold = (counts or {}).get((location, job), int(rule["count"]))
        if len(streak) < threshold or streak[0].updated < horizon:
            continue
        findings.append(Finding(
            rule="consecutive_failures", subject=f"{location}/{job}", severity=str(rule["severity"]),
            title=f"{job}: 최근 {len(streak)}회 연속 실패",
            detail=(f"{location}의 {job}이 {_iso(streak[-1].created)}부터 {len(streak)}회 연속 FAILURE로 "
                    f"끝났습니다(관측 범위 안). 마지막 실패 {_iso(streak[0].updated)}."),
            evidence={"streak": len(streak), "latest_failure_at": _iso(streak[0].updated),
                      "first_failure_at": _iso(streak[-1].created)},
        ))
    return findings


def evaluate_launch_failures(feed: Sequence[RunRecord], now: float, rule: Mapping[str, Any]) -> list[Finding]:
    start = now - float(rule["window_minutes"]) * 60
    recent = [record for record in feed if record.updated >= start]
    launch = [record for record in recent if record.status == "FAILURE" and record.never_started]
    if not recent or len(launch) < int(rule["min_failures"]):
        return []
    ratio = len(launch) / len(recent)
    if ratio < float(rule["min_ratio"]):
        return []
    by_location: dict[str, int] = defaultdict(int)
    for record in launch:
        by_location[record.location or "?"] += 1
    breakdown = ", ".join(f"{location} {count}" for location, count in sorted(by_location.items()))
    return [Finding(
        rule="launch_failure_rate", subject="plane", severity=str(rule["severity"]),
        title=f"run launch 실패 {len(launch)}/{len(recent)}건({ratio:.0%}, 최근 {int(rule['window_minutes'])}분)",
        detail=(f"시작하지 못하고 FAILURE가 된 run: {breakdown}. code-server fd 고갈·gRPC 단절·code-server "
                "재시작을 먼저 의심합니다(Dagster 열린 fd 점검 참고)."),
        evidence={"launch_failures": len(launch), "terminal_runs": len(recent), "ratio": round(ratio, 3),
                  "by_location": dict(by_location)},
    )]


#: transport가 공항 수집 run 태그에 싣는 사전집계 상태의 화면 이름(transport #283 `AnalyticsRefreshHealth`). 상태의
#: 기준(몇 분이면 delayed인지 등)은 transport `app/services/analytics_cache.py`가 정본이라 여기 다시 적지 않는다.
_ANALYTICS_STATUS_LABEL: dict[str, str] = {"delayed": "갱신 지연", "stale": "갱신 멈춤", "missing": "없음"}
_TAG_DISPLAY_LIMIT = 40


@dataclass(frozen=True)
class AnalyticsJudgement:
    """사전집계 규칙 한 번의 판정.

    state: ``firing``(경보) · ``ok``(최근 판정 run이 정상) · ``pending``(창 안 run이 판정 자료가 아니다 — 기존 경보 유지)
    · ``absent``(창 안 run이 없다).
    """

    state: str
    findings: tuple[Finding, ...] = ()
    detail: str = ""


def relevant_analytics_runs(runs: Sequence[TaggedRun], now: float, rule: Mapping[str, Any]) -> list[TaggedRun]:
    """설정한 (location, job)의, ``active_hours`` 안에 끝난 종료 run(최신 먼저)."""

    horizon = now - float(rule["active_hours"]) * 3600
    picked = [item for item in runs
              if item.record.location == rule["location"] and item.record.job == rule["job"]
              and horizon <= item.record.updated <= now]
    return sorted(picked, key=lambda item: (item.record.created, item.record.updated), reverse=True)


def _tag_text(tag: str | None) -> str:
    return "" if tag is None else tag[:_TAG_DISPLAY_LIMIT]


def judge_analytics_refresh(runs: Sequence[TaggedRun], now: float, rule: Mapping[str, Any]) -> AnalyticsJudgement:
    """transport 공항 수집 run의 사전집계 상태 태그가 최근 ``consecutive_runs``회 연속 경보인가.

    transport는 판정이 경보(delayed·stale·missing)일 때만 자기 run에 태그를 달고, run은 SUCCESS로 둔다
    (transport #283 — 부분 성공을 FAILURE로 올리는 소음을 피했다). 최신 run부터:

    - 경보 값(`warning_values`·`critical_values`) 태그 → 연속에 센다.
    - 태그 없이 SUCCESS로 끝난 run, 또는 `ok_values` 태그 → 그 시점 정상, 연속을 끊는다.
    - 재시도 run(`retry_of`) → 건너뛴다. 재시도 run은 부모의 태그를 물려받아(Common 재실행이 `dagster/` 밖 태그를
      복사한다) 그 태그가 자기 판정인지 알 수 없다 — 세면 한 번의 판정이 두 번이 되고, 끊으면 물려받은 경보를 정상으로 읽는다.
    - 태그 없는 FAILURE·CANCELED, 모르는 태그 값 → 판정 자료가 아니라 건너뛴다(그 실패는 다른 규칙이 본다).

    연속이 ``consecutive_runs``에 닿으면 경보, 끊는 run을 찾으면 정상, 둘 다 아니면(창 안이 건너뛴 run뿐) 판정 보류다
    — 보류는 기존 경보를 풀지 않는다(지연 중 공항 run이 계속 실패해도 "해소"로 읽지 않는다). 심각도는 연속 구간 최근
    N회 중 **가장 낮은 것**: 위험은 최근 N회가 모두 위험 값일 때만이다.

    한계: transport가 판정 자체에 실패하거나 태그 기록에 실패한 run도 태그 없는 SUCCESS라 정상으로 읽힌다(transport가
    판정마다 상태 태그를 남기면 `ok_values`로 구분된다 — 후속).
    """

    relevant = relevant_analytics_runs(runs, now, rule)
    if not relevant:
        return AnalyticsJudgement("absent")
    needed = int(rule["consecutive_runs"])
    alert_values = set(rule["warning_values"]) | set(rule["critical_values"])
    ok_values = set(rule["ok_values"])
    streak: list[TaggedRun] = []
    ended_by: TaggedRun | None = None
    skipped = 0
    for item in relevant:
        if item.retry_of is not None:
            skipped += 1
        elif item.tag in alert_values:
            streak.append(item)
        elif item.tag in ok_values or (item.tag is None and item.record.status == "SUCCESS"):
            ended_by = item
            break
        else:
            skipped += 1
    if len(streak) >= needed:
        return AnalyticsJudgement("firing", (_analytics_finding(streak, rule),),
                                  f"최근 판정 run {_tag_text(streak[0].tag)} · {_iso(streak[0].record.updated)}")
    if ended_by is not None:
        status = _tag_text(ended_by.tag) or "정상(태그 없음)"
        detail = f"최근 판정 run {ended_by.record.status} {status} · {_iso(ended_by.record.updated)}"
        if streak:
            detail += f" · 그 뒤 경보 태그 {len(streak)}회(연속 {needed}회 미만)"
        if skipped:
            detail += f" · 판정 자료가 아닌 run {skipped}건 건너뜀"
        return AnalyticsJudgement("ok", detail=detail)
    return AnalyticsJudgement(
        "pending",
        detail=(f"판정 보류: 최근 {_human_duration(float(rule['active_hours']) * 3600)} 안 run {len(relevant)}건 중 판정 자료가 "
                f"경보 태그 {len(streak)}회뿐입니다(태그 없는 실패·취소·재시도 run {skipped}건). 기존 경보는 유지합니다."))


def _analytics_finding(streak: Sequence[TaggedRun], rule: Mapping[str, Any]) -> Finding:
    needed = int(rule["consecutive_runs"])
    critical_values = set(rule["critical_values"])
    severity = "critical" if all(item.tag in critical_values for item in streak[:needed]) else "warning"
    latest = streak[0]
    tag = _tag_text(latest.tag)
    label = _ANALYTICS_STATUS_LABEL.get(tag, tag)
    location, job = str(rule["location"]), str(rule["job"])
    return Finding(
        rule="analytics_refresh_lag", subject=f"{location}/{job}", severity=severity,
        title=f"공항 통계 사전집계 {label}: {job} 최근 {len(streak)}회 연속({tag})",
        detail=(f"transport가 공항 수집 run에 사전집계 상태 `{tag}`를 남겼습니다(상태 기준은 transport 정본). 공항 수집 run "
                "자체는 SUCCESS일 수 있습니다 — 수집은 되는데 대시보드 묶음 갱신이 밀린 것입니다. transport 관리 화면 홈의 "
                "운영 상태(`/v1/transport/providers`의 `airport_analytics_cache`)와 run 로그의 `analytics_refresh_alert`"
                f"(cache_refresh_failed·cache_refresh_skipped)를 확인하세요. 최근 run {latest.record.run_id}."),
        evidence={"latest_status": tag, "streak": len(streak),
                  "statuses": [_tag_text(item.tag) for item in streak[:10]],
                  "latest_run_id": latest.record.run_id, "latest_at": _iso(latest.record.updated),
                  "first_alert_at": _iso(streak[-1].record.updated)},
    )


def evaluate_analytics_refresh(runs: Sequence[TaggedRun], now: float, rule: Mapping[str, Any]) -> list[Finding]:
    return list(judge_analytics_refresh(runs, now, rule).findings)


def evaluate_disks(observations: Sequence[DiskObservation], rule: Mapping[str, Any]) -> list[Finding]:
    findings = []
    for item in observations:
        used = item.used_percent
        if used >= float(rule["critical_used_percent"]):
            severity = "critical"
        elif used >= float(rule["warning_used_percent"]):
            severity = "warning"
        else:
            continue
        free_gb = item.available_bytes / 1024**3
        findings.append(Finding(
            rule="disk_usage", subject=item.path, severity=severity,
            title=f"디스크 {item.path} 사용률 {used:.1f}%(남은 {free_gb:.1f} GB)",
            detail="디스크가 가득 차면 PostgreSQL이 WAL을 쓰지 못해 멈춥니다(2026-11 두 호스트 모두 실측).",
            evidence={"used_percent": round(used, 1), "available_bytes": item.available_bytes},
        ))
    return findings


def evaluate_io_pressure(pressure: Mapping[str, Mapping[str, float]], rule: Mapping[str, Any]) -> list[Finding]:
    value = pressure.get("full", {}).get("avg300")
    if value is None or value < float(rule["full_avg300_percent"]):
        return []
    return [Finding(
        rule="io_pressure", subject="io", severity=str(rule["severity"]),
        title=f"IO 정체: 최근 5분 중 {value:.0f}% 동안 모든 작업이 IO를 기다렸습니다",
        detail="PSI io full avg300. 테스트 게이트·백업·대량 적재가 겹치는지 확인합니다.",
        evidence={"full_avg300": value, "some_avg300": pressure.get("some", {}).get("avg300")},
    )]


def evaluate_admin_access(status: Mapping[str, Any] | None, error: str | None) -> list[Finding]:
    """`ktdctl admin-access status`가 0이 아닌 종료 코드를 내는 경우와 같다. 규칙이 사라졌거나 볼 수 없으면 위험이다."""

    problems = [error] if error else list(status["problems"]) if status else []
    if not problems:
        return []
    state = "unknown" if error or status is None else str(status["state"])
    return [Finding(
        rule="admin_access", subject="rules", severity="critical" if state in {"unknown", "drift"} else "warning",
        title="관리 화면 접속 제한을 확인하지 못했습니다" if state == "unknown" else "관리 화면 접속 제한이 확정한 것과 다릅니다",
        detail=f"{'; '.join(problems)}. `ktdctl admin-access status`를 보고 docs/admin-access.md 4절대로 다시 넣습니다. "
               "바로 넣지 못하면 같은 절의 프록시 단 수 안내를 따릅니다.",
        evidence={"state": state},
    )]


_PROM_TEXT_LIMIT = 600
#: 재시작 판단 여유(초): for-grace-period 뒤 규칙 평가 한두 번(중앙 Prometheus evaluation_interval 15초)이 끝날 시간.
_PROM_RESTART_MARGIN_SECONDS = 60.0


def evaluate_prometheus_alerts(
    alerts: Sequence[Mapping[str, Any]], rule: Mapping[str, Any], active: Mapping[str, Finding] | None = None,
) -> list[Finding]:
    """중앙 Prometheus에서 **firing**인 경보 하나마다 Finding 하나(ADR-70). 새 pending은 `for:`가 아직 차지 않은 것이라 뺀다.

    심각도는 규칙 소유자가 정한다: 경보 label `severity`가 `critical_severities`에 있으면 위험(바로 발송), 나머지는 주의
    (하루 한 번 요약). 운영 쪽이 사본을 고치지 않고 올릴 경보는 이름으로 `critical_alertnames`에 둔다(수집·token 단절 등). 같은 경보 이름의 다른 label 조합(provider·dataset 등)은 다른 경보다. 대상은 `severity`를 빼고 만드므로
    같은 대상에 심각도가 둘이면 높은 쪽 하나만 남긴다.

    ``active``(대상 → 이미 울리는 Finding)에 있는 경보가 **pending**으로 보이면 이전 Finding을 그대로 둔다 — Prometheus 재시작은
    `for` ≤ for-grace-period인 규칙의 `for`를 처음부터 다시 세므로, 조건이 그대로인 경보가 잠시 pending이 된다(거짓 해소 방지).
    모양이 어긋난 항목은 건너뛴다(한 항목이 평가 전체를 멈추지 않는다).
    """

    critical = {str(value) for value in rule["critical_severities"]}
    critical_names = {str(value) for value in rule["critical_alertnames"]}
    kept = active or {}
    chosen: dict[str, Finding] = {}

    def keep(finding: Finding) -> None:
        previous = chosen.get(finding.subject)
        if previous is None or _SEVERITIES.index(finding.severity) > _SEVERITIES.index(previous.severity):
            chosen[finding.subject] = finding

    for item in alerts:
        raw_labels = item.get("labels") if isinstance(item, Mapping) else None
        if not isinstance(raw_labels, Mapping):
            continue
        labels = {str(key): str(value) for key, value in raw_labels.items()}
        name = labels.get("alertname", "")
        if not name:
            continue
        rest = ",".join(f'{key}="{value}"' for key, value in sorted(labels.items())
                        if key not in ("alertname", "severity"))
        subject = f"{name}{{{rest}}}"
        state = item.get("state")
        if state == "pending" and subject in kept:
            keep(kept[subject])
            continue
        if state != "firing":
            continue
        annotations = item.get("annotations")
        if not isinstance(annotations, Mapping):
            annotations = {}
        summary = str(annotations.get("summary") or "").strip()
        keep(Finding(
            rule="prometheus_alerts", subject=subject,
            severity="critical" if labels.get("severity") in critical or name in critical_names else "warning",
            title=f"{name}: {summary}"[:_PROM_TEXT_LIMIT] if summary else name,
            detail=str(annotations.get("description") or "").strip()[:_PROM_TEXT_LIMIT],
            evidence={"labels": labels, "active_at": item.get("activeAt"), "value": item.get("value")},
        ))
    return list(chosen.values())


def evaluate_fds(observations: Sequence[ContainerFds], rule: Mapping[str, Any]) -> list[Finding]:
    findings = []
    for item in observations:
        ratio = item.ratio
        if ratio is None:
            continue
        if ratio >= float(rule["critical_ratio"]):
            severity = "critical"
        elif ratio >= float(rule["warning_ratio"]):
            severity = "warning"
        else:
            continue
        detail = ("nofile soft 한도에 닿으면 run launch와 sensor tick이 `[Errno 24] Too many open files`로 "
                  "실패합니다. 평소 fd는 13~24개입니다(감사 실측).")
        if severity == "critical" and item.process_kind in {"grpc", "code-server"}:
            location = item.locations[0] if item.locations else ""
            detail += " " + restart_hint(location, {location: item.container})
        findings.append(Finding(
            rule="dagster_fd_usage", subject=item.container, severity=severity,
            title=(f"{item.container}: {item.process_kind} 프로세스(pid {item.pid}) 열린 fd "
                   f"{item.open_fds}/{item.nofile_soft_limit}({ratio:.0%})"),
            detail=detail,
            evidence={"open_fds": item.open_fds, "nofile_soft_limit": item.nofile_soft_limit,
                      "ratio": round(ratio, 3), "open_fds_total": item.open_fds_total,
                      "process_kind": item.process_kind, "pid": item.pid},
        ))
    return findings


def evaluate_role_connections(samples: Sequence[RoleConnections], rule: Mapping[str, Any]) -> list[Finding]:
    """공용 Dagster role의 연결 수 / 한도. 최근 `for_evaluations`회 관측이 **모두** 임계 이상일 때만 낸다(연속 조건).

    심각도는 그 관측들의 가장 낮은 비율로 정한다 — 위험은 최근 N회가 모두 위험선 이상일 때만이다(한 번 튄 값으로 오르지
    않는다). 해소는 이 함수가 아니라 `role_connections_settled`(최근 N회 모두 주의선 밑)가 정한다 — 그 사이에는 경보를 그대로
    둔다. 한도가 없으면(-1) instance의 비-superuser 자리를 분모로 쓴다. 한도가 0이면(모든 새 접속 거절) 연속을 기다리지 않고 위험이다.
    """

    needed = max(1, int(rule["for_evaluations"]))
    recent = list(samples)[-needed:]
    if recent and recent[-1].effective_limit <= 0:
        latest = recent[-1]
        return [Finding(
            rule="dagster_role_connections", subject=latest.role, severity="critical",
            title=f"공용 Dagster role {latest.role}의 연결 한도가 {latest.effective_limit}입니다 — 새 접속이 모두 거절됩니다",
            detail=("db-init은 0을 받지 않으므로 손으로 한 `ALTER ROLE`이거나 instance 자리 설정이 잘못됐습니다. "
                    "`KTDM_DAGSTER_SHARED_ROLE_CONNECTION_LIMIT`으로 db-init을 다시 돌립니다."),
            evidence={"connections": latest.connections, "limit": latest.limit, "capacity": latest.capacity},
        )]
    if len(recent) < needed:
        return []
    ratios = [item.ratio for item in recent]
    if any(ratio is None for ratio in ratios):
        return []
    lowest = min(ratio for ratio in ratios if ratio is not None)
    if lowest >= float(rule["critical_ratio"]):
        severity, threshold = "critical", float(rule["critical_ratio"])
    elif lowest >= float(rule["warning_ratio"]):
        severity, threshold = "warning", float(rule["warning_ratio"])
    else:
        return []
    latest = recent[-1]
    limit_text = (f"한도 {latest.limit}" if latest.limit >= 0
                  else f"한도 없음 — instance 비-superuser 자리 {latest.capacity} 기준")
    return [Finding(
        rule="dagster_role_connections", subject=latest.role, severity=severity,
        title=(f"공용 Dagster role {latest.role} 연결 {latest.connections}/{latest.effective_limit}"
               f"({latest.ratio or 0:.0%}) — 최근 {needed}회 평가 연속 {threshold:.0%} 이상"),
        detail=(f"{limit_text}. 한도에 닿으면 PostgreSQL이 이 role의 새 접속을 `too many connections for role`로 거절하고, 그때 "
                "접속하던 쪽(run worker면 그 run)이 실패합니다. daemon pool(`KOR_TRAVEL_DAGSTER_DAEMON_POOL_*`)을 줄이거나 한도"
                "(`KTDM_DAGSTER_SHARED_ROLE_CONNECTION_LIMIT`)를 올리기 전에 docs/daemon-pool-adoption.md의 접속 예산을 다시 셉니다. "
                f"instance 전체 client 연결 {latest.client_connections}/{latest.capacity}."),
        evidence={"connections": latest.connections, "limit": latest.limit,
                  "ratio": round(latest.ratio or 0, 3), "recent_ratios": [round(ratio or 0, 3) for ratio in ratios],
                  "client_connections": latest.client_connections, "capacity": latest.capacity},
    )]


def role_connections_settled(samples: Sequence[RoleConnections], rule: Mapping[str, Any]) -> bool:
    """최근 `for_evaluations`회 관측이 모두 주의선 밑인가 — 그래야 이 규칙의 경보를 푼다(해소에도 같은 연속 조건).

    관측이 모자라면(기동 직후·측정 실패 뒤) 풀지 않는다 — 다시 모으는 동안 높은 값이 "정상"으로 읽혀 해소가 나가고, 이어
    다시 울린 위험이 Telegram 반복 억제에 묶이는 것을 막는다.
    """

    needed = max(1, int(rule["for_evaluations"]))
    recent = list(samples)[-needed:]
    warning = float(rule["warning_ratio"])
    return len(recent) == needed and all(
        item.ratio is not None and item.effective_limit > 0 and item.ratio < warning for item in recent)


# ---------------------------------------------------------------------------
# 경보 상태
# ---------------------------------------------------------------------------


@dataclass
class Alert:
    finding: Finding
    since: float
    last_seen: float
    resolved_at: float | None = None

    def as_dict(self) -> dict[str, Any]:
        item = self.finding
        return {
            "key": item.key, "rule": item.rule, "rule_label": RULE_LABELS.get(item.rule, item.rule),
            "subject": item.subject, "severity": item.severity, "title": item.title,
            "detail": item.detail, "evidence": dict(item.evidence),
            "since": _iso(self.since), "last_seen": _iso(self.last_seen),
            "resolved_at": _iso(self.resolved_at),
        }


@dataclass(frozen=True)
class Transition:
    event: str  # firing | escalated | resolved
    alert: Alert


class AlertBook:
    """firing·resolved 상태 기계. 같은 상태가 계속되면 다시 통지하지 않는다."""

    def __init__(self) -> None:
        self.active: dict[str, Alert] = {}
        self.resolved: list[Alert] = []
        self._pending: dict[str, int] = {}

    def apply(
        self, findings: Sequence[Finding], observed_rules: Iterable[str], now: float,
        for_evaluations: Mapping[str, int] | None = None,
    ) -> list[Transition]:
        observed = set(observed_rules)
        required = for_evaluations or {}
        transitions: list[Transition] = []
        current = {item.key: item for item in findings}
        for key, item in current.items():
            if key in self.active:
                alert = self.active[key]
                escalated = _SEVERITIES.index(item.severity) > _SEVERITIES.index(alert.finding.severity)
                alert.finding = item
                alert.last_seen = now
                if escalated:
                    # 같은 경보가 주의→위험으로 오르면 새 경보는 아니지만 알린다(since 유지). 내려갈 때는 알리지 않는다.
                    transitions.append(Transition("escalated", alert))
                continue
            count = self._pending.get(key, 0) + 1
            if count < max(1, int(required.get(item.rule, 1))):
                self._pending[key] = count
                continue
            self._pending.pop(key, None)
            alert = Alert(finding=item, since=now, last_seen=now)
            self.active[key] = alert
            transitions.append(Transition("firing", alert))
        for key in [key for key in self._pending if key not in current]:
            if key.split(":", 1)[0] in observed:
                self._pending.pop(key)
        for key, alert in list(self.active.items()):
            if key in current or alert.finding.rule not in observed:
                continue  # 측정하지 못한 규칙의 경보는 그대로 둔다.
            alert.resolved_at = now
            del self.active[key]
            self.resolved.insert(0, alert)
            transitions.append(Transition("resolved", alert))
        del self.resolved[_RESOLVED_HISTORY:]
        return transitions


#: 재기동을 넘겨 지키는 규칙 — 판정 근거(Prometheus의 `for` 상태)가 Manager 밖에 있고, 그쪽도 재시작하면 잠시 되돌아간다.
_HELD_ACROSS_RESTART_RULES = ("prometheus_alerts",)
_HELD_STATE_VERSION = 1
#: (key, severity, since, last_seen) — 바뀌었을 때만 상태 파일을 다시 쓴다.
_HeldSignature = tuple[tuple[str, str, float, float], ...]


def load_held_alerts(path: Path | None) -> list[Alert]:
    """직전 기동이 울리던 `prometheus_alerts` 경보(ADR-70 후속). 파일이 없거나 깨졌으면 빈 목록이다.

    Manager와 Prometheus가 함께 재시작하면 메모리의 경보 장부는 비고, `for`가 긴(30분·1시간) 규칙은 유예 창이 끝난 뒤에도
    pending일 수 있다. 장부가 비어 있으면 그 pending을 "이미 울리던 경보"로 알아보지 못해 해소로 읽고 Telegram이 거짓
    "[해소]"와 6시간 억제를 보낸다. 그래서 울리던 경보를 상태 파일로 넘겨 장부를 다시 채운다 — 다음 관측이 firing·pending이면
    그대로, 정말 사라졌으면 그때 해소된다.
    """

    if path is None:
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    items = data.get("alerts") if isinstance(data, dict) and data.get("version") == _HELD_STATE_VERSION else None
    if not isinstance(items, list):
        return []
    held: list[Alert] = []
    for item in items:
        try:
            rule, subject, severity = str(item["rule"]), str(item["subject"]), str(item["severity"])
            if rule not in _HELD_ACROSS_RESTART_RULES or severity not in _SEVERITIES or not subject:
                continue
            evidence = item.get("evidence") or {}
            finding = Finding(rule=rule, subject=subject, severity=severity, title=str(item.get("title") or subject),
                              detail=str(item.get("detail") or ""),
                              evidence=dict(evidence) if isinstance(evidence, Mapping) else {})
            since, last_seen = float(item["since"]), float(item["last_seen"])
        except (KeyError, TypeError, ValueError, AttributeError):
            continue
        held.append(Alert(finding=finding, since=since, last_seen=last_seen))
    return held


#: 끈 목록의 한 줄. 이유나 날짜를 고치면 새로 적은 것으로 본다.
_StoppedEntry = tuple[str, str, str, str]


def _stopped_entry(key: tuple[str, str], stopped: StoppedSchedule) -> _StoppedEntry:
    return (*key, stopped.reason, str(stopped.until or ""))


def load_resumed_schedules(path: Path | None) -> set[_StoppedEntry]:
    """끈 목록에 있는데 켜진 것을 본 schedule. 처음이면 비어 있다. 읽지 못하면 로그에 남기고 비운다."""

    if path is None:
        return set()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return {(str(location), str(name), str(reason), str(until)) for location, name, reason, until in data}
    except FileNotFoundError:
        return set()
    except (OSError, RecursionError, TypeError, ValueError) as exc:
        logger.warning("plane watchdog resumed schedules not read: %s", type(exc).__name__)
        return set()


def save_resumed_schedules(path: Path, entries: Iterable[_StoppedEntry]) -> bool:
    try:
        _write_state(path, sorted(entries))
    except OSError as exc:
        logger.warning("plane watchdog resumed schedules not saved: %s", exc.strerror or type(exc).__name__)
        return False
    return True


def load_off_since(path: Path | None) -> dict[tuple[str, str], float]:
    """꺼진 schedule을 처음 본 때. 없으면 비어 있다. 읽지 못하면 로그에 남기고 비운다(그때부터 다시 센다)."""

    if path is None:
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return {(str(location), str(name)): since for location, name, value in data
                if math.isfinite(since := float(value))}
    except FileNotFoundError:
        return {}
    except (OSError, OverflowError, RecursionError, TypeError, ValueError) as exc:
        logger.warning("plane watchdog off schedules not read: %s", type(exc).__name__)
        return {}


def save_off_since(path: Path, entries: Mapping[tuple[str, str], float]) -> bool:
    try:
        _write_state(path, [[*key, since] for key, since in sorted(entries.items())])
    except OSError as exc:
        logger.warning("plane watchdog off schedules not saved: %s", exc.strerror or type(exc).__name__)
        return False
    return True


def _write_state(path: Path, payload: Any) -> None:
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(payload, ensure_ascii=False, default=str), encoding="utf-8")
    os.chmod(temporary, 0o600)
    os.replace(temporary, path)


def save_held_alerts(path: Path, alerts: Sequence[Alert]) -> None:
    payload = {"version": _HELD_STATE_VERSION, "alerts": [
        {"rule": alert.finding.rule, "subject": alert.finding.subject, "severity": alert.finding.severity,
         "title": alert.finding.title, "detail": alert.finding.detail, "evidence": dict(alert.finding.evidence),
         "since": alert.since, "last_seen": alert.last_seen}
        for alert in alerts]}
    try:
        _write_state(path, payload)
    except OSError as exc:
        logger.warning("plane watchdog held alerts not saved: %s", exc.strerror or type(exc).__name__)


# ---------------------------------------------------------------------------
# 발송
# ---------------------------------------------------------------------------


class WebhookNotifier:
    """일반 webhook(JSON POST). 기본 비활성. URL은 env(비밀)에서만 읽고 화면·로그에 내지 않는다."""

    name = "webhook"

    def __init__(self, settings: Mapping[str, Any], *, host: str,
                 transport: httpx.BaseTransport | None = None) -> None:
        self.enabled = bool(settings["enabled"])
        self._url_env = str(settings["url_env"])
        self._timeout = float(settings["timeout_seconds"])
        self._host = host
        self._transport = transport
        self.last_error: str | None = None
        self.last_sent_at: float | None = None

    def set_host(self, host: str) -> None:
        self._host = host

    def state(self) -> dict[str, Any]:
        configured = bool(os.environ.get(self._url_env, "").strip())
        return {"name": self.name, "enabled": self.enabled, "configured": configured,
                "url_env": self._url_env, "last_error": self.last_error,
                "last_sent_at": _iso(self.last_sent_at)}

    def send(self, transitions: Sequence[Transition]) -> None:
        if not self.enabled or not transitions:
            return
        url = os.environ.get(self._url_env, "").strip()
        if not url:
            self.last_error = f"{self._url_env}가 비어 있습니다"
            return
        payload = {
            "source": "kor-travel-docker-manager/plane-watchdog",
            "host": self._host,
            "events": [{"event": item.event, **item.alert.as_dict()} for item in transitions],
        }
        try:
            with httpx.Client(timeout=self._timeout, trust_env=False, follow_redirects=False,
                              transport=self._transport) as client:
                response = client.post(url, json=payload)
            if response.status_code >= 300:
                self.last_error = f"HTTP {response.status_code}"
            else:
                self.last_error = None
                self.last_sent_at = time.time()
        except httpx.HTTPError as exc:
            # 예외 문자열에 URL(비밀)이 섞일 수 있어 종류만 남긴다.
            self.last_error = type(exc).__name__


# ---------------------------------------------------------------------------
# 측정 묶음(테스트가 바꿔 끼운다)
# ---------------------------------------------------------------------------


class Probes(Protocol):
    def plane_expected(self) -> bool: ...
    def instigators(self) -> list[Instigator]: ...
    def loaded_schedules(self) -> dict[tuple[str, str], LoadedSchedule]: ...
    def runs_since(self, since: float) -> list[RunRecord]: ...
    def schedule_runs(self, schedules: Sequence[tuple[str, str]]) -> dict[tuple[str, str], ScheduleHistory]: ...
    def tagged_job_runs(
        self, location: str, job: str, tag_key: str, since: float, limit: int) -> list[TaggedRun]: ...
    def disks(self, paths: Sequence[str]) -> tuple[list[DiskObservation], list[str]]: ...
    def io_pressure(self) -> dict[str, dict[str, float]] | None: ...
    def admin_access(self) -> Mapping[str, Any] | None: ...
    def dagster_fds(self) -> tuple[list[ContainerFds], list[str]]: ...
    def role_connections(self) -> RoleConnections: ...
    def prometheus_alerts(self) -> PrometheusAlerts | None: ...
    def capture(self, location: str, context: dict[str, Any]) -> dict[str, Any] | None: ...
    def capture_fds(self, container: str, context: dict[str, Any]) -> dict[str, Any] | None: ...
    def running_runs(self, location: str) -> int: ...
    def run_workers(self, container: str) -> int: ...
    def restart_container(self, container: str) -> dict[str, Any]: ...
    def host(self) -> str: ...


class HostProbes:
    """운영 측정. storage는 읽기 전용 질의, 호스트는 /proc·statvfs·docker CLI 읽기뿐이다."""

    def __init__(self, config: WatchdogConfig) -> None:
        self._config = config
        self._storage = probe_module.StorageClient(
            statement_timeout_seconds=int(config.storage["statement_timeout_seconds"]))

    def close(self) -> None:
        """오래 사는 storage psql 세션을 닫는다(감시를 멈출 때)."""

        self._storage.close()

    def host(self) -> str:
        try:
            from kor_travel_docker_manager.services.registry import current_host

            return current_host()
        except Exception:  # noqa: BLE001 - 설치 전 개발 체크아웃
            return os.uname().nodename if hasattr(os, "uname") else "local"

    def plane_expected(self) -> bool:
        """registry가 이 호스트에 공용 Dagster plane(`dagster` target)을 두는가. 모르면 True(보이게)."""

        try:
            from kor_travel_docker_manager.services.registry import current_host, target_hosts

            return current_host() in target_hosts("dagster")
        except Exception:  # noqa: BLE001
            return True

    def admin_access(self) -> Mapping[str, Any] | None:
        """이 서버의 관리 화면 접속 제한. 켠 앱이 없으면 None이다."""

        from kor_travel_docker_manager.services import admin_access

        manager = admin_access.AdminAccess()
        try:
            status = admin_access.current_status(manager)
        except Exception as exc:  # noqa: BLE001 - 등록, `.env`, nft 가운데 무엇을 못 읽어도 확인 불가다
            if not manager.has_confirmed():
                return None  # nft가 없는 개발 PC 등
            reason = str(exc) if isinstance(exc, admin_access.AdminAccessError) else type(exc).__name__
            raise ProbeError(reason) from exc
        return None if status["state"] == "off" and not status["problems"] else status

    def instigators(self) -> list[Instigator]:
        return self._storage.instigators()

    def loaded_schedules(self) -> dict[tuple[str, str], LoadedSchedule]:
        from kor_travel_docker_manager.services import registry

        try:
            names = [spec["name"] for spec in registry.load_targets_config()["containers"].values()
                     if spec.get("role") == "dagster-shared-webserver"]
        except Exception as exc:  # noqa: BLE001 - registry를 못 읽어도 다른 측정은 이어 간다
            raise ProbeError(f"registry에서 공용 webserver를 찾지 못했습니다: {type(exc).__name__}") from exc
        if len(names) != 1:
            raise ProbeError("registry의 공용 webserver가 하나가 아닙니다")
        return probe_module.read_loaded_crons(names[0])

    def runs_since(self, since: float) -> list[RunRecord]:
        return self._storage.runs_since(since)

    def schedule_runs(self, schedules: Sequence[tuple[str, str]]) -> dict[tuple[str, str], ScheduleHistory]:
        return self._storage.schedule_runs(schedules, limit=_SCHEDULE_BACKFILL_LIMIT)

    def tagged_job_runs(self, location: str, job: str, tag_key: str, since: float, limit: int) -> list[TaggedRun]:
        return self._storage.tagged_job_runs(location, job, tag_key, since=since, limit=limit)

    def disks(self, paths: Sequence[str]) -> tuple[list[DiskObservation], list[str]]:
        return probe_module.read_disks(list(paths) or probe_module.default_disk_paths())

    def io_pressure(self) -> dict[str, dict[str, float]] | None:
        return probe_module.read_io_pressure()

    def dagster_fds(self) -> tuple[list[ContainerFds], list[str]]:
        return probe_module.read_dagster_fds()

    def role_connections(self) -> RoleConnections:
        return self._storage.role_connections()

    def prometheus_alerts(self) -> PrometheusAlerts | None:
        """이 호스트가 중앙 Prometheus의 호스트면 그 경보 목록, 아니면 ``None``(해당 없음). 주소·포트는 registry 파생이다."""

        from kor_travel_docker_manager.services import prometheus_targets, registry

        try:
            config = registry.load_targets_config()
            home = prometheus_targets.prometheus_host(config)
            port = prometheus_targets.prometheus_port(config)
            here = registry.current_host(config)
        except Exception as exc:  # noqa: BLE001 - registry를 못 읽으면 측정 실패다(해당 없음으로 숨기지 않는다)
            raise ProbeError(f"registry에서 Prometheus 위치를 읽지 못했습니다: {type(exc).__name__}") from exc
        if here != home:
            return None
        rule = self._config.rule("prometheus_alerts")
        return probe_module.read_prometheus_alerts(
            f"http://127.0.0.1:{port}", float(rule["timeout_seconds"]))

    def capture(self, location: str, context: dict[str, Any]) -> dict[str, Any] | None:
        from kor_travel_docker_manager.services.plane_watchdog_diagnostics import (
            capture_location_stall,
        )

        settings = self._config.diagnostics
        result = capture_location_stall(
            location, diagnostics_directory(settings), py_spy=str(settings["py_spy"]),
            log_tail_minutes=int(settings["log_tail_minutes"]), context=context,
        )
        return result.as_dict()

    def capture_fds(self, container: str, context: dict[str, Any]) -> dict[str, Any] | None:
        from kor_travel_docker_manager.services.plane_watchdog_diagnostics import capture_fd_usage

        return capture_fd_usage(container, diagnostics_directory(self._config.diagnostics), context=context).as_dict()

    def running_runs(self, location: str) -> int:
        return self._storage.running_runs(location)

    def run_workers(self, container: str) -> int:
        return probe_module.count_run_workers(container)

    def restart_container(self, container: str) -> dict[str, Any]:
        return restart_managed_code_server(container)


def restart_managed_code_server(container: str) -> dict[str, Any]:
    """registry가 관리하는 code-server 컨테이너를 정식 수명주기 경로(화면 재시작 단추와 같은 길)로 재시작한다.

    Manager compose 컨테이너면 `control_container`가 C6c host lock(비대기)과 mutation 환경 계약을 지난다 — 배포 중이면
    아무것도 바꾸지 않고 거부된다. registry 밖 컨테이너·code-server가 아닌 컨테이너는 거부한다.
    """

    from kor_travel_docker_manager.services.registry import MANAGED_CONTAINERS

    matches = [cid for cid, spec in MANAGED_CONTAINERS.items() if spec.get("name") == container]
    if len(matches) != 1:
        return {"success": False, "changed": False, "error": "registry가 관리하는 컨테이너가 아닙니다"}
    if "code-server" not in str(MANAGED_CONTAINERS[matches[0]].get("role") or ""):
        return {"success": False, "changed": False, "error": "code-server 컨테이너가 아닙니다"}
    from kor_travel_docker_manager.services.docker_service import (
        docker_service,
        external_project_for_container,
    )

    if external_project_for_container(matches[0]) is not None:
        # 형제 프로젝트 컨테이너는 `control_container`가 C6c lock 없이 SDK로 바로 다룬다 — 자동으로는 하지 않는다.
        return {"success": False, "changed": False, "error": "형제 프로젝트 컨테이너는 C6c lock 밖이라 자동 재시작하지 않습니다"}
    try:
        result = docker_service.control_container(matches[0], "restart")
    except Exception as exc:  # noqa: BLE001 - C6c 거부(DeploymentContractError 등)도 결과로 남긴다
        # lock·계약 검사는 SDK 호출 전에 끝난다 — 여기서 나온 예외는 아무것도 바꾸지 않았다.
        return {"success": False, "changed": False, "error": f"{type(exc).__name__}: {str(exc)[:300]}"}
    success = bool(result.get("success"))
    # SDK 단계의 실패는 컨테이너가 멈췄다 섰을 수 있다 — 바뀐 것으로 센다(한도를 다 쓴다).
    return {"success": success, "changed": True, "error": result.get("error"),
            "message": result.get("message"), "container_id": matches[0]}


def _state_root() -> Path:
    from kor_travel_docker_manager.services.trusted_install import TRUSTED_STATE_ROOT

    return TRUSTED_STATE_ROOT / "plane-watchdog"


def _telegram_state_path() -> Path:
    return _state_root() / "telegram-state.json"


def diagnostics_directory(settings: Mapping[str, Any]) -> Path:
    configured = str(settings.get("directory") or "").strip()
    if configured:
        return Path(configured)
    from kor_travel_docker_manager.services.trusted_install import TRUSTED_STATE_ROOT

    return TRUSTED_STATE_ROOT / "plane-watchdog" / "diagnostics"


# ---------------------------------------------------------------------------
# 감시자
# ---------------------------------------------------------------------------


@dataclass
class CheckState:
    rule: str
    state: str  # ok | firing | grace(재시작 유예 — 해소 판정 보류) | unavailable | disabled | not_applicable
    detail: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {"rule": self.rule, "label": RULE_LABELS.get(self.rule, self.rule),
                "state": self.state, "detail": self.detail}


class PlaneWatchdog:
    def __init__(
        self,
        config: WatchdogConfig | None = None,
        *,
        config_error: str | None = None,
        probes: Probes | None = None,
        clock: Callable[[], float] = time.time,
        run_diagnostics_inline: bool = False,
        telegram_state_path: Path | None = None,
        restart_ledger_path: Path | None = None,
        held_alerts_path: Path | None = None,
        resumed_schedules_path: Path | None = None,
        off_schedules_path: Path | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.config = config
        self.config_error = config_error
        self._probes = probes if probes is not None else (HostProbes(config) if config else None)
        self._clock = clock
        self._inline_diagnostics = run_diagnostics_inline
        self._lock = threading.Lock()
        self._book = AlertBook()
        self._feed: dict[str, RunRecord] = {}
        self._cursor: float | None = None
        self._coverage_start: float | None = None
        self._backfill: dict[tuple[str, str], ScheduleHistory] = {}
        #: `schedule_overrides`의 location이 도는 것을 이 프로세스가 이어서 보기 시작한 때. 멈추면 지운다.
        self._override_active_since: dict[str, float] = {}
        self._backfill_at: dict[tuple[str, str], float] = {}
        #: 읽어 둔 일정의 cron. 다시 읽지 못한 일정은 마지막 값을 쓴다.
        self._loaded: dict[tuple[str, str], LoadedSchedule] = {}
        # 첫 조회는 변경의 증거가 아니다. 연속 관측한 변경만 정지 판정에 반영한다.
        self._cron_changes: dict[tuple[str, str], tuple[float, str | None]] = {}
        self._loaded_at = float("-inf")
        if resumed_schedules_path is None and probes is None:
            resumed_schedules_path = _state_root() / "resumed-schedules.json"
        self._resumed_path = resumed_schedules_path
        self._resumed = load_resumed_schedules(resumed_schedules_path)
        self._resumed_saved = set(self._resumed)
        if off_schedules_path is None and probes is None:
            off_schedules_path = _state_root() / "off-schedules.json"
        self._off_path = off_schedules_path
        self._off_since = load_off_since(off_schedules_path)
        self._off_saved = dict(self._off_since)
        self._storage_failures = 0
        self._prometheus_failures = 0
        self._admin_access_failures = 0
        self._checks: dict[str, CheckState] = {}
        self._locations: list[LocationTickState] = []
        self._fds: list[ContainerFds] = []
        # 연속 조건을 위한 최근 관측(측정 실패면 비운다 — 끊긴 관측을 연속으로 세지 않는다).
        self._role_samples: deque[RoleConnections] = deque(
            maxlen=int(config.rule("dagster_role_connections")["for_evaluations"]) if config else 1)
        # 지표용 마지막 관측 — 한 번의 대입이라 `/metrics` 스레드가 deque를 들여다보다 경합하지 않는다.
        self._role_latest: RoleConnections | None = None
        self._evaluated_at: float | None = None
        self._evaluation_error: str | None = None
        self._last_capture: dict[str, float] = {}
        self._captures: list[dict[str, Any]] = []
        self._host = ""
        self._plane_expected = True
        self._notifier = (WebhookNotifier(config.notifiers["webhook"], host="") if config else None)
        if telegram_state_path is None and probes is None:
            telegram_state_path = _telegram_state_path()
        self._telegram = (TelegramNotifier(config.notifiers["telegram"], host="", state_path=telegram_state_path,
                                           clock=clock) if config else None)
        if restart_ledger_path is None and probes is None:
            restart_ledger_path = _state_root() / "auto-restart-state.json"
        self._ledger = RestartLedger(restart_ledger_path)
        if held_alerts_path is None and probes is None:
            held_alerts_path = _state_root() / "held-alerts.json"
        self._held_path = held_alerts_path
        # 서명 None = 아직 파일과 맞춰 보지 않았다 — 첫 평가가 한 번 쓴다. 규칙이 꺼져 있으면 옛 경보를 되살리지 않고(관측하지
        # 않으므로 영영 풀리지 않는다) 첫 평가가 빈 목록을 한 번 써서, 나중에 다시 켤 때 그 옛 경보가 되살아나지 않게 한다.
        self._held_signature: _HeldSignature | None = None
        if config is not None and config.enabled("prometheus_alerts"):
            for alert in load_held_alerts(held_alerts_path):
                self._book.active[alert.finding.key] = alert
            self._held_signature = self._held_snapshot()[0]
        self._sleep = sleep
        self._restarts: list[dict[str, Any]] = []
        self._restart_skips: list[str] = []
        self._restart_busy = threading.Lock()
        self._task: asyncio.Task | None = None

    # -- 루프 -------------------------------------------------------------

    def start(self) -> None:
        if self.config is None:
            logger.error("plane watchdog 설정 오류로 평가하지 않습니다: %s", self.config_error)
            return
        if self._task is None:
            self._task = asyncio.create_task(self._loop())
            logger.info("plane watchdog started (interval %ss)", self.config.interval_seconds)

    def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            self._task = None
        # storage psql 세션(`docker exec` 하나)을 남기지 않는다. 가짜 측정 등 close가 없는 probes도 받는다.
        close = getattr(self._probes, "close", None)
        if callable(close):
            close()

    async def _loop(self) -> None:
        assert self.config is not None
        while True:
            try:
                await asyncio.to_thread(self.evaluate_once)
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001 - 감시 루프는 죽지 않는다
                logger.exception("plane watchdog evaluation crashed")
            await asyncio.sleep(self.config.interval_seconds)

    # -- 재기동을 넘기는 경보 --------------------------------------------------

    def _held_snapshot(self) -> tuple[_HeldSignature, list[Alert]]:
        """(바뀜 판단용 서명, 넘길 경보). 호출자가 ``self._lock``을 쥐었거나 아직 루프가 돌지 않는다."""

        alerts = sorted((alert for alert in self._book.active.values()
                         if alert.finding.rule in _HELD_ACROSS_RESTART_RULES), key=lambda alert: alert.finding.key)
        # last_seen도 서명에 넣는다 — 파일의 마지막 관측 시각이 낡지 않게(경보가 울리는 동안 평가마다 한 번 쓴다, 작은 파일).
        signature = tuple((alert.finding.key, alert.finding.severity, alert.since, alert.last_seen) for alert in alerts)
        return signature, [Alert(alert.finding, alert.since, alert.last_seen) for alert in alerts]

    def _persist_held(self, signature: _HeldSignature, alerts: Sequence[Alert]) -> None:
        if self._held_path is None or self.config is None:
            return
        if signature == self._held_signature:
            return
        save_held_alerts(self._held_path, alerts)
        self._held_signature = signature

    # -- 평가 -------------------------------------------------------------

    def _retain_seconds(self) -> float:
        assert self.config is not None
        return max(_RETAIN_FEED_HOURS, float(self.config.storage["bootstrap_hours"])) * 3600

    def _feed_coverage_start(self, now: float) -> float:
        """feed가 빠짐없이 가진 구간의 시작 — 시작 시 bootstrap 범위와 보존 범위 중 늦은 쪽."""

        return max(self._coverage_start or now, now - self._retain_seconds())

    def _ingest(self, records: Sequence[RunRecord], now: float) -> None:
        for record in records:
            self._feed[record.run_id] = record
        if records:
            self._cursor = max(self._cursor or 0.0, max(record.updated for record in records))
        horizon = now - self._retain_seconds()
        for run_id in [run_id for run_id, record in self._feed.items() if record.updated < horizon]:
            del self._feed[run_id]

    def _storage_round(self, now: float, findings: list[Finding], checks: dict[str, CheckState]) -> set[str]:
        assert self.config is not None and self._probes is not None
        observed: set[str] = set()
        enabled = [rule for rule in _STORAGE_RULES if self.config.enabled(rule)]
        lookback = float(self.config.rule("location_tick_stall")["activity_lookback_hours"])
        try:
            instigators, cron_note = self._with_loaded_crons(self._probes.instigators(), now)
            if self._coverage_start is None:
                self._coverage_start = now - float(self.config.storage["bootstrap_hours"]) * 3600
                since = self._coverage_start
            else:
                since = (self._cursor or now) - _FEED_OVERLAP_SECONDS
            self._ingest(self._probes.runs_since(since), now)
            if self.config.enabled("schedule_no_success"):
                wanted = [key for key in schedules_needing_backfill(
                    instigators, now, self._feed_coverage_start(now),
                    self.config.rule("schedule_no_success"), lookback, self.config.schedule_overrides,
                ) if now - self._backfill_at.get(key, float("-inf")) >= _SCHEDULE_BACKFILL_REFRESH_SECONDS]
                if wanted:
                    self._backfill.update(self._probes.schedule_runs(wanted))
                    self._backfill_at.update(dict.fromkeys(wanted, now))
        except ProbeError as exc:
            self._storage_failures += 1
            reason = str(exc)
            for rule in enabled:
                checks[rule] = CheckState(rule, "unavailable", reason)
            limit = int(self.config.storage["unreachable_after_failures"])
            observed.add("storage_unreachable")
            if self._storage_failures >= limit:
                findings.append(Finding(
                    rule="storage_unreachable", subject="dagster_shared", severity="critical",
                    title=f"Dagster storage에 {self._storage_failures}회 연속 닿지 못했습니다",
                    detail=f"{reason} 공용 PostgreSQL이 멈췄거나 과부하일 수 있습니다. 다른 수집 점검은 확인 불가입니다.",
                    evidence={"consecutive_failures": self._storage_failures},
                ))
                checks["storage_unreachable"] = CheckState("storage_unreachable", "firing", reason)
            else:
                checks["storage_unreachable"] = CheckState(
                    "storage_unreachable", "unavailable", f"일시 실패 {self._storage_failures}회: {reason}")
            return observed

        self._storage_failures = 0
        observed.add("storage_unreachable")
        checks["storage_unreachable"] = CheckState("storage_unreachable", "ok", "읽기 전용 질의 정상")
        feed = list(self._feed.values())

        stall_findings, self._locations = evaluate_location_stalls(
            self._stall_inputs(instigators, now), now, self.config.rule("location_tick_stall"))
        schedule_findings = evaluate_schedule_no_success(
            instigators, feed, self._backfill, now, self._feed_coverage_start(now),
            self.config.rule("schedule_no_success"), lookback, self.config.schedule_overrides)
        # 같은 job을 두 번 울리지 않는다 — schedule 경보가 이미 그 job을 덮는다.
        covered_jobs = {(item.subject.split("/", 1)[0], job)
                        for item in schedule_findings for job in item.evidence.get("jobs", [])}
        self._override_active_since = {
            location: self._override_active_since.get(location, now)
            for location, _ in self.config.schedule_overrides
            if location_recent_tick(instigators, location, now - lookback * 3600) is not None}
        containers = self._containers_by_location()
        produced = {
            "location_tick_stall": stall_findings,
            "schedule_no_success": schedule_findings,
            "schedule_override_unused": evaluate_schedule_override_targets(
                instigators, now, self.config.rule("schedule_no_success"),
                str(self.config.rule("schedule_override_unused")["severity"]), lookback,
                self.config.schedule_overrides, self._override_active_since),
            "long_schedule_off": evaluate_long_schedules_off(
                self._loaded, now, self.config.rule("long_schedule_off"), self.config.stopped_schedules,
                self._remember_resumed(), self._remember_off(now)),
            "tick_failures": evaluate_tick_failures(
                instigators, now, self.config.rule("tick_failures"), lookback, containers),
            "consecutive_failures": evaluate_consecutive_failures(
                feed, now, self.config.rule("consecutive_failures"), covered_jobs,
                consecutive_failure_counts(
                    instigators, feed, self._backfill, now, self.config.rule("consecutive_failures"),
                    self.config.schedule_overrides)),
            "launch_failure_streak": evaluate_launch_failure_streak(
                feed, now, self.config.rule("launch_failure_streak"), containers),
            "launch_failure_rate": evaluate_launch_failures(feed, now, self.config.rule("launch_failure_rate")),
        }
        if self.config.enabled("analytics_refresh_lag"):
            produced["analytics_refresh_lag"] = self._analytics_round(now, checks, instigators, lookback)
        if cron_note:
            checks["long_schedule_off"] = CheckState("long_schedule_off", "unavailable", cron_note)
        for rule in _STORAGE_RULES:
            if not self.config.enabled(rule):
                checks[rule] = CheckState(rule, "disabled")
                continue
            own = checks.get(rule)  # 규칙이 자기 점검 상태를 이미 적었다(사전집계 규칙).
            if own is not None and own.state == "unavailable":
                continue  # 측정 실패면 관측하지 않은 것으로 둔다 — 기존 경보는 그대로.
            observed.add(rule)  # "해당 없음"도 관측이다 — 이 plane에 그 job이 없으면 남은 경보는 풀린다.
            findings.extend(produced[rule])
            if own is None:
                notes = [f"{len(produced[rule])}건" if produced[rule] else "", cron_note if rule in _CRON_RULES else ""]
                checks[rule] = CheckState(rule, "firing" if produced[rule] else "ok", " · ".join(filter(None, notes)))
        return observed

    def _with_loaded_crons(self, instigators: list[Instigator], now: float) -> tuple[list[Instigator], str]:
        """storage 행의 cron을 실제로 읽힌 일정의 cron으로 바꾼다. 못 읽었으면 그 사실을 함께 돌려준다.

        storage 행은 일정을 켤 때의 cron을 담아, 앱이 나중에 바꾼 주기를 모른다. 못 읽어도 판정은 이어 간다 —
        마지막으로 읽은 값을 쓰고, 읽은 적이 없는 일정만 storage 행의 값을 쓴다.
        """

        assert self._probes is not None
        note = ""
        if now - self._loaded_at >= _LOADED_CRONS_REFRESH_SECONDS:
            try:
                fresh = self._probes.loaded_schedules()
                # 읽지 못한 location의 것은 남기고, 읽은 location에서 없어진 이름은 지운다.
                read = {location for location, _ in fresh}
                for key, current in fresh.items():
                    previous = self._loaded.get(key)
                    if previous is not None and current != previous and current.running:
                        self._cron_changes[key] = (now, previous.cron if previous.running else None)
                self._loaded = {key: item for key, item in self._loaded.items() if key[0] not in read} | fresh
                self._cron_changes = {key: change for key, change in self._cron_changes.items()
                                      if key in self._loaded and self._loaded[key].running}
                self._loaded_at = now
            except ProbeError as exc:
                note = f"일정의 지금 주기를 읽지 못해 전에 읽은 주기로 봅니다: {exc}"
        return [replace(item, cron=known.cron) if item.type == "SCHEDULE"
                and (known := self._loaded.get((item.location, item.name))) is not None else item
                for item in instigators], note

    def _stall_inputs(self, rows: list[Instigator], now: float) -> list[Instigator]:
        """새 임계가 지나기 전에는 줄이기 전 간격도 인정한다. 다른 일정의 정지는 가리지 않는다."""
        if not self._cron_changes:
            return rows
        rule = self.config.rule("location_tick_stall")
        floor = float(rule["min_silence_minutes"]) * 60
        multiplier = float(rule["cadence_multiplier"])
        result = []
        for row in rows:
            key = (row.location, row.name)
            change = self._cron_changes.get(key) if row.type == "SCHEDULE" else None
            if change is not None:
                since, old_cron = change
                gap = _tick_view(row, now).expected_interval
                if (gap is not None and since <= now <= since + max(floor, gap * multiplier)
                        and (row.last_tick is None or row.last_tick < since)):
                    before = replace(row, cron=old_cron)
                    old_gap = _tick_view(before, now).expected_interval
                    if old_cron is None or (old_gap is not None and old_gap > gap):
                        row = before
            result.append(row)
        return result

    def _remember_resumed(self) -> set[tuple[str, str]]:
        """끈 목록에 있는데 한 번이라도 켜진 것을 본 schedule. Manager를 다시 시작해도 기억한다."""

        assert self.config is not None
        entries = {key: _stopped_entry(key, item) for key, item in self.config.stopped_schedules.items()}
        self._resumed = {entry for key, entry in entries.items()
                         if entry in self._resumed or ((item := self._loaded.get(key)) is not None and item.running)}
        if self._resumed != self._resumed_saved and (
                self._resumed_path is None or save_resumed_schedules(self._resumed_path, self._resumed)):
            self._resumed_saved = set(self._resumed)
        return {(location, name) for location, name, _, _ in self._resumed}

    def _remember_off(self, now: float) -> dict[tuple[str, str], float]:
        """꺼진 schedule을 처음 본 때. 켜지거나 없어지면 지운다. Manager를 다시 시작해도 기억한다.

        아직 한 번도 읽지 못했으면 기억을 그대로 둔다. 다시 시작한 직후 읽지 못했다고 처음부터 세지 않는다.
        """

        if self._loaded:
            # 시계가 뒤로 갔으면 앞날의 시각이 남아 경보가 늦어진다. 지금보다 뒤면 지금으로 본다.
            self._off_since = {key: min(self._off_since.get(key, now), now)
                               for key, item in self._loaded.items() if not item.running}
        if self._off_since != self._off_saved and (
                self._off_path is None or save_off_since(self._off_path, self._off_since)):
            self._off_saved = dict(self._off_since)
        return self._off_since

    def _analytics_round(
        self, now: float, checks: dict[str, CheckState], instigators: Sequence[Instigator], lookback_hours: float,
    ) -> list[Finding]:
        """transport 공항 수집 run의 사전집계 태그. 이 질의만 실패하면 이 규칙만 "확인 불가"다.

        창(`active_hours`) 안 run이 없을 때: 그 location의 schedule·sensor가 이 plane에서 활성이면 "확인 불가"(job 이름이
        바뀌었거나 그 job만 멈췄다 — 조용히 "해당 없음"이 되지 않게), 아니면 "해당 없음"(n150 — transport가 없다).
        """

        assert self.config is not None and self._probes is not None
        rule = self.config.rule("analytics_refresh_lag")
        name = "analytics_refresh_lag"
        location, job = str(rule["location"]), str(rule["job"])
        window = float(rule["active_hours"]) * 3600
        try:
            runs = self._probes.tagged_job_runs(
                location, job, str(rule["tag_key"]), now - window,
                int(rule["consecutive_runs"]) + _ANALYTICS_RUN_MARGIN)
        except ProbeError as exc:
            checks[name] = CheckState(name, "unavailable", str(exc))
            return []
        judgement = judge_analytics_refresh(runs, now, rule)
        if judgement.state == "absent":
            active = {item.location for item in active_instigators(instigators, now, lookback_hours)}
            text = f"최근 {_human_duration(window)} 안에 끝난 {location}/{job} run이 없습니다"
            if location in active:
                checks[name] = CheckState(name, "unavailable", f"{text} — location은 활성입니다(job 이름 변경·job 정지?)")
            else:
                checks[name] = CheckState(name, "not_applicable", text)
            return []
        if judgement.state == "pending":
            checks[name] = CheckState(name, "unavailable", judgement.detail)
            return []
        checks[name] = CheckState(name, judgement.state, judgement.detail)
        return list(judgement.findings)

    def _containers_by_location(self) -> dict[str, str]:
        return {location: item.container for item in self._fds for location in item.locations}

    def _host_round(self, findings: list[Finding], checks: dict[str, CheckState]) -> set[str]:
        assert self.config is not None and self._probes is not None
        observed: set[str] = set()
        if self.config.enabled("disk_usage"):
            observations, errors = self._probes.disks(self.config.rule("disk_usage")["paths"])
            if observations:
                produced = evaluate_disks(observations, self.config.rule("disk_usage"))
                findings.extend(produced)
                observed.add("disk_usage")
                summary = ", ".join(f"{item.path} {item.used_percent:.0f}%" for item in observations)
                checks["disk_usage"] = CheckState("disk_usage", "firing" if produced else "ok", summary)
            else:
                checks["disk_usage"] = CheckState("disk_usage", "unavailable", "; ".join(errors) or "경로 없음")
        else:
            checks["disk_usage"] = CheckState("disk_usage", "disabled")
        if self.config.enabled("io_pressure"):
            pressure = self._probes.io_pressure()
            if pressure is None:
                checks["io_pressure"] = CheckState(
                    "io_pressure", "unavailable", "/proc/pressure/io가 없습니다(커널 PSI 비활성)")
            else:
                produced = evaluate_io_pressure(pressure, self.config.rule("io_pressure"))
                findings.extend(produced)
                observed.add("io_pressure")
                value = pressure.get("full", {}).get("avg300")
                checks["io_pressure"] = CheckState(
                    "io_pressure", "firing" if produced else "ok",
                    f"full avg300 {value:.1f}%" if value is not None else "")
        else:
            checks["io_pressure"] = CheckState("io_pressure", "disabled")
        if self._admin_access_round(findings, checks):
            observed.add("admin_access")
        if self.config.enabled("dagster_fd_usage"):
            try:
                observations_fd, unreadable = self._probes.dagster_fds()
            except ProbeError as exc:
                observations_fd, unreadable = [], [str(exc)]
            self._fds = observations_fd
            if observations_fd:
                produced = evaluate_fds(observations_fd, self.config.rule("dagster_fd_usage"))
                findings.extend(produced)
                observed.add("dagster_fd_usage")
                worst = max(observations_fd, key=lambda item: item.ratio or 0)
                detail = f"최고 {worst.container} {worst.open_fds}/{worst.nofile_soft_limit}"
                if unreadable:
                    detail += f" · 읽지 못함 {len(unreadable)}"
                checks["dagster_fd_usage"] = CheckState("dagster_fd_usage", "firing" if produced else "ok", detail)
            else:
                checks["dagster_fd_usage"] = CheckState(
                    "dagster_fd_usage", "unavailable",
                    "Dagster 컨테이너 프로세스의 /proc을 읽지 못했습니다" + (f": {unreadable[0]}" if unreadable else ""))
        else:
            checks["dagster_fd_usage"] = CheckState("dagster_fd_usage", "disabled")
        return observed

    def _admin_access_round(self, findings: list[Finding], checks: dict[str, CheckState]) -> bool:
        """관리 화면 접속 제한. `apply`가 도는 순간에는 잠시 달라 보이므로 연속 N회일 때만 낸다."""

        assert self.config is not None and self._probes is not None
        if not self.config.enabled("admin_access"):
            self._admin_access_failures = 0
            checks["admin_access"] = CheckState("admin_access", "disabled")
            return False
        status, error = None, None
        try:
            status = self._probes.admin_access()
        except ProbeError as exc:
            error = str(exc)
        produced = evaluate_admin_access(status, error)
        if not produced:
            self._admin_access_failures = 0
            limited = ", ".join(item["target"] for item in status["targets"] if item["limited"]) if status else ""
            checks["admin_access"] = CheckState("admin_access", "ok" if status else "not_applicable",
                                                f"제한: {limited}" if status else "제한을 켠 앱이 없습니다")
            return True
        self._admin_access_failures += 1
        needed = int(self.config.rule("admin_access")["for_evaluations"])
        reason = error or "; ".join(status["problems"] if status else ())
        if self._admin_access_failures < needed:
            # 아직 판정하지 않았다 — 관측으로 치면 Manager 재시작 뒤 이미 알린 경보가 거짓으로 해소된다.
            checks["admin_access"] = CheckState(
                "admin_access", "unavailable", f"{reason} · {self._admin_access_failures}/{needed}회 연속")
            return False
        findings.extend(produced)
        checks["admin_access"] = CheckState("admin_access", "firing", reason)
        return True

    def _prometheus_round(self, now: float, findings: list[Finding], checks: dict[str, CheckState]) -> set[str]:
        """중앙 Prometheus의 firing 경보를 옮긴다(ADR-70). 읽지 못하면 기존 경보를 지키고, 연속 N회면 그 자체를 경보한다.

        한 번의 예상 밖 실패(모양이 어긋난 응답 등)가 같은 평가의 다른 점검(storage 등)을 멈추지 않게 여기서 거둔다.
        """

        assert self.config is not None and self._probes is not None
        try:
            return self._prometheus_round_inner(now, findings, checks)
        except Exception as exc:  # noqa: BLE001 - 이 규칙의 실패는 이 규칙에 가둔다
            logger.exception("plane watchdog prometheus round failed")
            checks["prometheus_alerts"] = CheckState("prometheus_alerts", "unavailable", type(exc).__name__)
            return set()

    def _prometheus_round_inner(self, now: float, findings: list[Finding], checks: dict[str, CheckState]) -> set[str]:
        assert self.config is not None and self._probes is not None
        rules = ("prometheus_unreachable", "prometheus_alerts")
        rule = self.config.rule("prometheus_alerts")
        if not self.config.enabled("prometheus_alerts"):
            self._prometheus_failures = 0
            for name in rules:
                checks[name] = CheckState(name, "disabled")
            return set()
        try:
            snapshot = self._probes.prometheus_alerts()
        except ProbeError as exc:
            self._prometheus_failures += 1
            reason = str(exc)
            checks["prometheus_alerts"] = CheckState("prometheus_alerts", "unavailable", reason)
            limit = int(rule["unreachable_after_failures"])
            if self._prometheus_failures < limit:
                # 한도 밑에서는 "관측했다"고 하지 않는다 — 실패 횟수는 메모리에만 있어 Manager 재시작 뒤 첫 실패가 1회로
                # 보이는데, 그때 관측으로 치면 재시작 전에 알린 `prometheus_unreachable`이 거짓으로 해소된다.
                checks["prometheus_unreachable"] = CheckState(
                    "prometheus_unreachable", "unavailable", f"일시 실패 {self._prometheus_failures}회: {reason}")
                return set()
            findings.append(Finding(
                rule="prometheus_unreachable", subject="prometheus", severity="critical",
                title=f"중앙 Prometheus 경보를 {self._prometheus_failures}회 연속 읽지 못했습니다",
                detail=f"{reason} 그동안 weather 등 Prometheus 경보 규칙은 발송되지 않습니다. "
                       "`kor-travel-prometheus` 컨테이너를 확인합니다.",
                evidence={"consecutive_failures": self._prometheus_failures},
            ))
            checks["prometheus_unreachable"] = CheckState("prometheus_unreachable", "firing", reason)
            return {"prometheus_unreachable"}
        self._prometheus_failures = 0
        if snapshot is None:
            for name in rules:
                checks[name] = CheckState(name, "not_applicable", "중앙 Prometheus는 다른 호스트에서 돕니다")
            return set(rules)
        with self._lock:
            active = {alert.finding.subject: alert.finding for alert in self._book.active.values()
                      if alert.finding.rule == "prometheus_alerts"}
        produced = evaluate_prometheus_alerts(snapshot.alerts, rule, active)
        findings.extend(produced)
        pending = sum(1 for item in snapshot.alerts if item.get("state") == "pending")
        checks["prometheus_unreachable"] = CheckState("prometheus_unreachable", "ok", "경보 API 정상")
        # 재시작 직후: `for` ≤ for-grace-period인 규칙은 `for`를 처음부터 다시 세고(pending), 첫 평가 전에는 아예 없다.
        # 그동안 "없음"을 해소로 읽지 않는다 — 새로 firing인 것은 그대로 올린다.
        settle = snapshot.started_at + snapshot.for_grace_seconds + _PROM_RESTART_MARGIN_SECONDS
        if now < settle:
            # "정상"으로 보이면 안 된다 — 이 동안은 해소를 판정하지 않고 이전 경보를 쥐고 있다(새 발화는 그대로 올린다).
            held = len(set(active) - {item.subject for item in produced})  # 이번에 보이지 않았는데 쥐고 있는 경보
            checks["prometheus_alerts"] = CheckState(
                "prometheus_alerts", "grace",
                f"Prometheus 재시작 직후 유예 중 — {_human_duration(settle - now)} 뒤부터 해소를 판정합니다 · "
                f"발화 {len(produced)} · 유지 {held}")
            return {"prometheus_unreachable"}
        checks["prometheus_alerts"] = CheckState(
            "prometheus_alerts", "firing" if produced else "ok", f"발화 {len(produced)} · 대기(pending) {pending}")
        return set(rules)

    def _forget_role_samples(self) -> None:
        """연속 관측을 처음부터 다시 센다(측정 실패·plane 없음·평가 예외). 지표도 옛 값을 내지 않는다."""

        self._role_samples.clear()
        self._role_latest = None

    def _role_connections_round(
        self, findings: list[Finding], checks: dict[str, CheckState], *, storage_reachable: bool,
    ) -> set[str]:
        """공용 Dagster role 연결 수.

        관측(observed)으로 넘기는 것은 판정이 끝났을 때뿐이다 — 경보를 낼 때, 또는 최근 N회가 모두 주의선 밑일 때(해소).
        그 사이(기동 직후·측정 실패 뒤 다시 모으는 중, 주의선 근처를 오가는 중)에는 관측으로 넘기지 않아 기존 경보를 그대로
        둔다. 이번 평가에서 storage 질의가 실패했으면 같은 PG에 이 질의를 더 얹지 않는다.
        """

        assert self.config is not None and self._probes is not None
        name = "dagster_role_connections"
        if not self.config.enabled(name):
            self._forget_role_samples()
            checks[name] = CheckState(name, "disabled")
            return set()
        if not storage_reachable:
            self._forget_role_samples()
            checks[name] = CheckState(name, "unavailable", "Dagster storage에 닿지 못해 이번 평가에서 묻지 않았습니다")
            return set()
        try:
            sample = self._probes.role_connections()
        except ProbeError as exc:
            self._forget_role_samples()
            checks[name] = CheckState(name, "unavailable", str(exc))
            return set()
        self._role_samples.append(sample)
        self._role_latest = sample
        rule = self.config.rule(name)
        needed = int(rule["for_evaluations"])
        warning = float(rule["warning_ratio"])
        produced = evaluate_role_connections(self._role_samples, rule)
        settled = role_connections_settled(self._role_samples, rule)
        findings.extend(produced)
        ratio = sample.ratio
        detail = (f"{sample.connections}/{sample.effective_limit}"
                  + (f"({ratio:.0%})" if ratio is not None else "")
                  + ("" if sample.limit >= 0 else " 한도 없음")
                  + f" · instance {sample.client_connections}/{sample.capacity}")
        active = any(alert.finding.rule == name for alert in self._book.active.values())
        if produced:
            state = "firing"
        elif settled:
            state = "ok"
        else:
            # 판정 대기 — 경보가 있으면 그대로 두고(해소 대기), 없으면 아직 울리지 않는다(연속 관측 대기).
            above = ratio is not None and ratio >= warning
            streak = 0
            for item in reversed(self._role_samples):
                if (item.ratio is not None and item.ratio >= warning) != above:
                    break
                streak += 1
            if active:
                state = "firing"
                detail += (f" · 해소 대기(주의선 밑 {streak}/{needed}회 연속)" if not above
                           else f" · 판정 대기(관측 {len(self._role_samples)}/{needed}회)")
            else:
                state = "ok"
                if above:
                    detail += f" · 주의선 넘음 {streak}/{needed}회 연속"
            checks[name] = CheckState(name, state, detail)
            return set()
        checks[name] = CheckState(name, state, detail)
        return {name}

    def evaluate_once(self) -> list[Transition]:
        if self.config is None or self._probes is None:
            return []
        now = self._clock()
        findings: list[Finding] = []
        checks: dict[str, CheckState] = {}
        observed: set[str] = set()
        error: str | None = None
        try:
            self._host = self._probes.host()
            for notifier in self._notifiers():
                notifier.set_host(self._host)
            self._plane_expected = self._probes.plane_expected()
            # 호스트 측정이 먼저다 — fd 관측의 location→컨테이너 대응을 storage 경보의 재시작 제안이 쓴다.
            observed |= self._host_round(findings, checks)
            observed |= self._prometheus_round(now, findings, checks)
            if self._plane_expected:
                observed |= self._storage_round(now, findings, checks)
                observed |= self._role_connections_round(
                    findings, checks, storage_reachable=self._storage_failures == 0)
            else:
                self._forget_role_samples()
                for rule in ("storage_unreachable", *_STORAGE_RULES, "dagster_role_connections"):
                    checks[rule] = CheckState(rule, "not_applicable", "이 호스트에는 공용 Dagster plane이 없습니다")
                    observed.add(rule)
        except Exception as exc:  # noqa: BLE001 - 한 번의 평가 실패가 루프를 죽이지 않는다
            logger.exception("plane watchdog evaluation failed")
            error = f"{type(exc).__name__}: {exc}"
            self._forget_role_samples()  # 이번 평가의 role 관측이 빠졌을 수 있다 — 끊긴 관측을 잇지 않는다.
        required = {"io_pressure": int(self.config.rule("io_pressure")["for_evaluations"])}
        with self._lock:
            transitions = self._book.apply(findings, observed, now, required)
            for rule, state in checks.items():
                if state.state == "firing" and not any(
                        alert.finding.rule == rule for alert in self._book.active.values()):
                    state.state = "ok"
                    state.detail = (state.detail + " · 연속 관측 대기").strip(" ·")
            self._checks = checks
            self._evaluated_at = now
            self._evaluation_error = error
            held_signature, held = self._held_snapshot()
        self._persist_held(held_signature, held)
        for item in transitions:
            alert = item.alert.finding
            if item.event in ("firing", "escalated"):
                logger.warning("PLANE ALERT %s [%s] %s — %s", item.event, alert.severity, alert.title, alert.detail)
            else:
                logger.info("PLANE ALERT resolved [%s] %s", alert.severity, alert.title)
        for notifier in self._notifiers():
            try:
                notifier.send(transitions)
            except Exception:  # noqa: BLE001
                logger.exception("plane watchdog notifier %s failed", notifier.name)
        if self._telegram is not None:
            with self._lock:
                active_alerts = [alert.as_dict() for alert in self._book.active.values()]
            try:
                self._telegram.reconcile(active_alerts, observed)
            except Exception:  # noqa: BLE001
                logger.exception("plane watchdog telegram delivery failed")
        self._maybe_capture(transitions, now)
        try:
            self._maybe_auto_restart(findings, now)
        except Exception:  # noqa: BLE001 - 자동 조치 실패가 감시 루프를 죽이지 않는다
            logger.exception("plane watchdog auto-restart failed")
        return transitions

    def _maybe_auto_restart(self, findings: Sequence[Finding], now: float) -> None:
        """code-server 자동 재시작(소유자 승인, 제한적 — `plane_watchdog_restart` 설명). 한 번에 하나만 돈다."""

        assert self.config is not None and self._probes is not None
        settings = self.config.auto_restart
        if not settings.get("enabled") or self._host not in settings["hosts"]:
            return
        candidates, skipped = restart_candidates(findings, self._fds, settings)
        notes = list(skipped)
        if candidates and self._ledger.unreadable:
            notes.insert(0, self._ledger.unreadable)
            candidates = []
        if candidates and (self._telegram is None or not self._telegram.active):
            # 소유자 조건은 "재시작하면 알린다"다 — 알릴 수 없으면 하지 않는다(화면·로그의 제안 문구로 사람이 한다).
            notes.insert(0, "알림 채널(Telegram)이 꺼져 있어 자동 재시작하지 않습니다")
            candidates = []
        chosen: RestartCandidate | None = None
        window = float(settings["min_interval_hours"]) * 3600
        for candidate in candidates:
            last = self._ledger.last_attempt(candidate.container)
            if last is not None and now - last < window:
                notes.append(f"{candidate.container}: 마지막 자동 재시작 시도 {_human_duration(now - last)} 전 — "
                             f"{_human_duration(window)}에 한 번")
                continue
            if (candidate.rule == "launch_failure_streak" and last is not None
                    and (candidate.latest_failure_at or 0) <= last):
                notes.append(f"{candidate.container}: 마지막 재시작 뒤 새 launch 실패가 없습니다(옛 실패로 다시 하지 않습니다)")
                continue
            blocker = self._restart_blocker(candidate)
            if blocker:
                notes.append(blocker)
                continue
            chosen = candidate
            break
        with self._lock:
            self._restart_skips = notes[:10]
        if chosen is None:
            return
        if not self._restart_busy.acquire(blocking=False):
            return  # 앞선 재시작이 아직 진단을 모으고 있다.
        if not self._ledger.record(chosen.container, now):
            self._restart_busy.release()
            with self._lock:
                self._restart_skips.insert(0, f"{chosen.container}: 재시작 기록을 남기지 못해(한도를 지킬 수 없음) 하지 않습니다")
            return
        if self._inline_diagnostics:
            self._run_restart(chosen, now)
        else:
            threading.Thread(target=self._run_restart, args=(chosen, now),
                             name=f"plane-watchdog-restart-{chosen.container}", daemon=True).start()

    def _restart_blocker(self, candidate: RestartCandidate) -> str | None:
        """실행 중 run이 있거나 확인하지 못하면 그 까닭. storage(run 상태)와 컨테이너 안 run worker를 **둘 다** 본다."""

        assert self._probes is not None
        try:
            running = self._probes.running_runs(candidate.location)
            workers = self._probes.run_workers(candidate.container)
        except ProbeError as exc:
            return f"{candidate.container}: 실행 중 run을 확인하지 못해 재시작하지 않습니다({exc})"
        if running or workers:
            return (f"{candidate.container}: {candidate.location}에 실행 중 run {running}개·컨테이너 안 run worker "
                    f"{workers}개 — 재시작하지 않습니다")
        return None

    def _run_restart(self, candidate: RestartCandidate, started: float) -> None:
        assert self.config is not None and self._probes is not None
        record: dict[str, Any] = {"container": candidate.container, "location": candidate.location,
                                  "rule": candidate.rule, "reason": candidate.reason, "at": _iso(started),
                                  "success": False, "changed": False, "error": None, "diagnostics": {}}
        try:
            context = {"host": self._host, "auto_restart": {**record, "phase": "before"}}
            record["diagnostics"]["before"] = self._capture_directory(candidate.container, context)
            # 진단(수 초~수십 초) 사이에 run이 시작됐을 수 있다 — 재시작 바로 앞에서 다시 본다.
            blocker = self._restart_blocker(candidate)
            if blocker:
                record["error"] = f"직전 재확인에서 멈춤: {blocker}"
                self._ledger.record(candidate.container, started - self._restart_window() + _RESTART_RETRY_SECONDS)
                return
            logger.warning("PLANE AUTO-RESTART %s (%s): %s", candidate.container, candidate.rule, candidate.reason)
            result = self._probes.restart_container(candidate.container)
            record["success"] = bool(result.get("success"))
            record["changed"] = bool(result.get("changed", record["success"]))
            record["error"] = None if record["success"] else str(result.get("error") or "알 수 없는 오류")
            if not record["changed"]:
                # 아무것도 바꾸지 않은 거부(C6c lock 경합·계약·registry)는 한도를 다 쓰지 않는다 — 짧게 쉬고 다시 본다.
                self._ledger.record(candidate.container, started - self._restart_window() + _RESTART_RETRY_SECONDS)
            if record["success"]:
                self._sleep(float(self.config.auto_restart["post_restart_capture_seconds"]))
                context = {"host": self._host, "auto_restart": {**record, "phase": "after"}}
                record["diagnostics"]["after"] = self._capture_directory(candidate.container, context)
        except Exception as exc:  # noqa: BLE001
            logger.exception("plane watchdog auto-restart crashed for %s", candidate.container)
            record["error"] = f"{type(exc).__name__}: {str(exc)[:300]}"
        finally:
            record["finished_at"] = _iso(self._clock())
            if record["success"]:
                logger.warning("PLANE AUTO-RESTART done %s", candidate.container)
            else:
                logger.error("PLANE AUTO-RESTART not done %s: %s", candidate.container, record["error"])
            with self._lock:
                self._restarts.insert(0, record)
                del self._restarts[20:]
            if self._telegram is not None:
                try:
                    self._telegram.notify_action(format_restart_message(
                        record, self._host, dashboard_link(self.config.notifiers["telegram"])))
                except Exception:  # noqa: BLE001
                    logger.exception("plane watchdog auto-restart notification failed")
            self._restart_busy.release()

    def _restart_window(self) -> float:
        assert self.config is not None
        return float(self.config.auto_restart["min_interval_hours"]) * 3600

    def _capture_directory(self, container: str, context: dict[str, Any]) -> str | None:
        assert self._probes is not None
        try:
            result = self._probes.capture_fds(container, context)
        except Exception as exc:  # noqa: BLE001 - 진단 실패로 재시작 판단을 바꾸지 않는다
            return f"진단 실패: {type(exc).__name__}"
        if result is None:
            return None
        with self._lock:
            self._captures.insert(0, result)
            del self._captures[20:]
        return str(result.get("directory") or result.get("error") or "")

    def _notifiers(self) -> list[Any]:
        return [notifier for notifier in (self._notifier, self._telegram) if notifier is not None]

    def _maybe_capture(self, transitions: Sequence[Transition], now: float) -> None:
        """진단 수집 시점: location 정지가 처음 울릴 때, fd 경보가 (컨테이너, 심각도)마다 처음 울릴 때.

        fd 경보는 주의(50%)에서 위험(80%)으로 올라가도 같은 경보 key라 firing 전이가 다시 없다 — 그래서 활성
        경보를 보고 (컨테이너, 심각도)로 한 번씩 뜬다. 두 시점의 fd 내역을 비교해야 누수 경로가 보인다.
        """

        assert self.config is not None
        settings = self.config.diagnostics
        if not settings["enabled"]:
            return
        jobs: list[tuple[str, str, dict[str, Any]]] = []
        for item in transitions:
            finding = item.alert.finding
            if item.event == "firing" and finding.rule == "location_tick_stall":
                jobs.append(("stall", finding.subject, item.alert.as_dict()))
        with self._lock:
            fd_alerts = [alert for alert in self._book.active.values() if alert.finding.rule == "dagster_fd_usage"]
        for alert in fd_alerts:
            jobs.append((f"fd-{alert.finding.severity}", alert.finding.subject, alert.as_dict()))
        for kind, subject, alert_dict in jobs:
            key = f"{kind}:{subject}"
            previous = self._last_capture.get(key)
            if previous is not None and now - previous < float(settings["min_interval_minutes"]) * 60:
                continue
            if self._capture_directory_full(settings):
                logger.warning("plane watchdog diagnostics skipped for %s: capture limit reached", subject)
                continue
            self._last_capture[key] = now
            context = {"alert": alert_dict, "host": self._host}
            if self._inline_diagnostics:
                self._run_capture(kind, subject, context)
            else:
                threading.Thread(target=self._run_capture, args=(kind, subject, context),
                                 name=f"plane-watchdog-capture-{subject}", daemon=True).start()

    def _capture_directory_full(self, settings: Mapping[str, Any]) -> bool:
        if not isinstance(self._probes, HostProbes):
            return False
        from kor_travel_docker_manager.services.plane_watchdog_diagnostics import count_captures

        return count_captures(diagnostics_directory(settings)) >= int(settings["max_captures"])

    def _run_capture(self, kind: str, subject: str, context: dict[str, Any]) -> None:
        assert self._probes is not None
        try:
            if kind == "stall":
                result = self._probes.capture(subject, context)
            else:
                result = self._probes.capture_fds(subject, context)
        except Exception as exc:  # noqa: BLE001
            logger.exception("plane watchdog diagnostics failed for %s", subject)
            result = {"location": subject, "captured_at": _iso(self._clock()), "error": str(exc)}
        if result is not None:
            logger.warning("plane watchdog diagnostics captured for %s: %s", subject, result.get("directory"))
            with self._lock:
                self._captures.insert(0, result)
                del self._captures[20:]

    # -- 노출 -------------------------------------------------------------

    def status_payload(self) -> dict[str, Any]:
        now = self._clock()
        with self._lock:
            active = sorted(self._book.active.values(),
                            key=lambda alert: (alert.finding.severity != "critical", alert.since))
            alerts = [alert.as_dict() for alert in active]
            resolved = [alert.as_dict() for alert in self._book.resolved[:20]]
            checks = [self._checks[rule].as_dict() for rule in RULE_LABELS if rule in self._checks]
            evaluated_at = self._evaluated_at
            error = self._evaluation_error
            locations = [
                {"location": item.location, "last_tick_at": _iso(item.last_tick),
                 "silence_seconds": round(item.silence_seconds), "threshold_seconds": round(item.threshold_seconds),
                 "active_instigators": item.active_instigators}
                for item in self._locations
            ]
            fds = [
                {"container": item.container, "process_kind": item.process_kind, "pid": item.pid,
                 "locations": list(item.locations), "open_fds": item.open_fds,
                 "nofile_soft_limit": item.nofile_soft_limit,
                 "ratio": None if item.ratio is None else round(item.ratio, 3),
                 "open_fds_total": item.open_fds_total}
                for item in self._fds
            ]
            captures = list(self._captures)
            restarts = [dict(item) for item in self._restarts]
            restart_skips = list(self._restart_skips)
        interval = self.config.interval_seconds if self.config else None
        age = None if evaluated_at is None else max(0.0, now - evaluated_at)
        stale = bool(interval and age is not None and age > 3 * interval)
        critical = sum(1 for alert in alerts if alert["severity"] == "critical")
        warning = len(alerts) - critical
        if self.config is None:
            state, text = "error", f"감시 설정 오류: {self.config_error}"
        elif evaluated_at is None:
            state, text = "unknown", "아직 첫 평가 전입니다."
        elif stale:
            state, text = "unknown", f"감시가 {_human_duration(age or 0)} 동안 평가하지 않았습니다."
        elif alerts:
            state, text = "firing", f"경보 {len(alerts)}건(심각 {critical}, 주의 {warning})"
        else:
            state, text = "ok", "경보가 없습니다."
        return {
            "schema": PLANE_ALERTS_SCHEMA,
            "host": self._host or None,
            "plane_expected": self._plane_expected,
            "enabled": self.config is not None,
            "config_error": self.config_error,
            "interval_seconds": interval,
            "evaluated_at": _iso(evaluated_at),
            "evaluation_age_seconds": None if age is None else round(age),
            "stale": stale,
            "evaluation_error": error,
            "summary": {"state": state, "text": text, "critical": critical, "warning": warning},
            "alerts": alerts,
            "recent_resolved": resolved,
            "checks": checks,
            "locations": locations,
            "dagster_fds": fds,
            "notifiers": [notifier.state() for notifier in self._notifiers()],
            "diagnostics": captures,
            "auto_restart": self._auto_restart_state(restarts, restart_skips),
        }

    def _auto_restart_state(self, restarts: list[dict[str, Any]], skips: list[str]) -> dict[str, Any]:
        settings = self.config.auto_restart if self.config else {}
        enabled = bool(settings.get("enabled"))
        allowed = enabled and self._host in settings.get("hosts", [])
        policy = ""
        if settings:
            policy = (f"grpc fd ≥ {float(settings['fd_ratio']):.0%}"
                      + (" 또는 launch 연속 실패" if settings["on_launch_failure_streak"] else "")
                      + f" · 그 location 실행 중 run 0 · 컨테이너당 {float(settings['min_interval_hours']):g}시간 1회")
        return {"enabled": enabled, "active_on_host": allowed, "hosts": list(settings.get("hosts", [])),
                "policy": policy, "recent": restarts, "skipped": skips}

    def render_prometheus_metrics(self) -> str:
        from kor_travel_docker_manager.services.metrics_collector import _metric_block

        with self._lock:
            fds = list(self._fds)
            locations = list(self._locations)
            active = list(self._book.active.values())
            evaluated_at = self._evaluated_at
            role = self._role_latest
        lines: list[str] = []
        lines.extend(_metric_block(
            "ktdm_plane_watchdog_last_evaluation_timestamp_seconds",
            "Unix timestamp of the last plane watchdog evaluation.", "gauge",
            [({}, evaluated_at or 0)]))
        counts: dict[tuple[str, str], int] = defaultdict(int)
        for alert in active:
            counts[(alert.finding.rule, alert.finding.severity)] += 1
        lines.extend(_metric_block(
            "ktdm_plane_alerts_firing", "Number of firing plane watchdog alerts.", "gauge",
            [({"rule": rule, "severity": severity}, value) for (rule, severity), value in sorted(counts.items())]
            or [({"rule": "none", "severity": "none"}, 0)]))
        lines.extend(_metric_block(
            "ktdm_dagster_container_open_fds", "Open file descriptors of the busiest process in a Dagster container.",
            "gauge", [({"container": item.container}, item.open_fds) for item in fds]))
        lines.extend(_metric_block(
            "ktdm_dagster_container_open_fds_total", "Open file descriptors summed over a Dagster container.",
            "gauge", [({"container": item.container}, item.open_fds_total) for item in fds]))
        lines.extend(_metric_block(
            "ktdm_dagster_container_nofile_soft_limit", "nofile soft limit of the busiest process in a Dagster container.",
            "gauge", [({"container": item.container}, item.nofile_soft_limit or 0) for item in fds]))
        lines.extend(_metric_block(
            "ktdm_dagster_location_tick_age_seconds", "Seconds since the newest schedule/sensor tick of a location.",
            "gauge", [({"location": item.location}, round(item.silence_seconds)) for item in locations]))
        # 마지막 관측이 실패했거나 plane이 없으면 내지 않는다(옛 값이 남아 보이지 않게).
        if role is not None:
            labels = {"role": role.role}
            lines.extend(_metric_block(
                "ktdm_dagster_role_connections", "Client connections of the shared Dagster role.", "gauge",
                [(labels, role.connections)]))
            lines.extend(_metric_block(
                "ktdm_dagster_role_connection_limit", "CONNECTION LIMIT of the shared Dagster role (-1 means none).",
                "gauge", [(labels, role.limit)]))
            if role.ratio is not None:  # 한도 0이면 비율이 없다(경보는 위험으로 따로 낸다)
                lines.extend(_metric_block(
                    "ktdm_dagster_role_connection_ratio",
                    "Client connections of the shared Dagster role over its limit (or the instance capacity without one).",
                    "gauge", [(labels, round(role.ratio, 4))]))
            lines.extend(_metric_block(
                "ktdm_shared_postgres_client_connections",
                "Client connections of the shared PostgreSQL instance (all roles).", "gauge",
                [({}, role.client_connections)]))
            lines.extend(_metric_block(
                "ktdm_shared_postgres_connection_capacity",
                "max_connections minus superuser_reserved_connections and reserved_connections.", "gauge",
                [({}, role.capacity)]))
        return "\n".join(lines) + "\n"


def _build_default() -> PlaneWatchdog:
    try:
        return PlaneWatchdog(load_config())
    except ConfigError as exc:
        return PlaneWatchdog(None, config_error=str(exc))


plane_watchdog = _build_default()


__all__ = [
    "AlertBook",
    "ConfigError",
    "Finding",
    "PlaneWatchdog",
    "RULE_LABELS",
    "WatchdogConfig",
    "WebhookNotifier",
    "evaluate_admin_access",
    "evaluate_analytics_refresh",
    "judge_analytics_refresh",
    "evaluate_consecutive_failures",
    "evaluate_disks",
    "evaluate_fds",
    "evaluate_io_pressure",
    "evaluate_launch_failure_streak",
    "evaluate_launch_failures",
    "evaluate_role_connections",
    "evaluate_tick_failures",
    "evaluate_location_stalls",
    "evaluate_schedule_no_success",
    "load_config",
    "load_held_alerts",
    "parse_config",
    "plane_watchdog",
    "save_held_alerts",
    "schedules_needing_backfill",
]
