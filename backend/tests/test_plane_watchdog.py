"""공용 Dagster plane 수집 감시(plane watchdog) — 규칙별 단위 시험과 감사 당시 실제 사건 재생.

fixture(`fixtures/plane_watchdog/`)는 2026-11-24 두 호스트의 Dagster storage에서 읽기 전용으로 뽑은
실물이다: odroid 특보 이벤트 11-18 07:05Z부터 100% 실패, odroid weather location 11-19 17:15~20:20 정지,
n150 PinVi code-server fd 고갈(11-13 19:36~) 동안의 launch 실패와 sensor tick 실패. 공항 통계 사전집계
규칙은 odroid transport 공항 수집 run 40개(11-24 01:21~07:26Z)의 실물 모양·간격 위에 시나리오 태그를 덧씌운다
(transport #283 태그는 그 시점 아직 배포 전이었다).
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import json
import subprocess
from pathlib import Path
from typing import Any

import httpx
import pytest
import yaml
from psql_session_fake import runner_client

from kor_travel_docker_manager.services import plane_watchdog as wd
from kor_travel_docker_manager.services import plane_watchdog_diagnostics as diag
from kor_travel_docker_manager.services import plane_watchdog_probe as pr
from kor_travel_docker_manager.services._common.cron_period import cron_period

FIXTURES = Path(__file__).parent / "fixtures" / "plane_watchdog"
REPO_ROOT = Path(__file__).resolve().parents[2]


def _epoch(text: str) -> float:
    return dt.datetime.fromisoformat(text.replace("Z", "+00:00")).timestamp()


def _fixture(name: str) -> dict[str, Any]:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def config() -> wd.WatchdogConfig:
    return wd.load_config(REPO_ROOT / "config" / "plane-watchdog.yml")


def _runs(name: str, now: float) -> list[pr.RunRecord]:
    """그 시각까지 종료된 run만(감시자는 미래를 못 본다)."""

    return [pr.run_from_row(row) for row in _fixture(name)["runs"] if row["updated"] <= now]


def _stall_instigators(now: float) -> list[pr.Instigator]:
    data = _fixture("weather_location_stall_20261119.json")
    result = []
    for row in data["instigators"]:
        last = _epoch(row["last_before"])
        if row["first_after"] and _epoch(row["first_after"]) <= now:
            last = _epoch(row["first_after"])
        result.append(pr.Instigator(
            selector=row["name"], type=row["type"], status=row["status"], name=row["name"],
            location=data["location"], cron=row.get("cron"), min_interval=row.get("min_interval"),
            last_tick=last if last <= now else None,
        ))
    return result


# ---------------------------------------------------------------------------
# 설정·cron
# ---------------------------------------------------------------------------


def test_repository_config_parses_and_keeps_external_delivery_off(config):
    assert config.interval_seconds >= 30
    assert set(config.rules) == set(wd._RULE_KEYS)
    # 발송 채널은 소유자 결정이다 — 기본은 꺼져 있어야 한다.
    assert config.notifiers["webhook"]["enabled"] is False
    # fd 경보는 프로세스별 50% 주의·80% 위험(부모 분석, 평소 13~24개).
    assert config.rule("dagster_fd_usage")["warning_ratio"] == 0.5
    assert config.rule("dagster_fd_usage")["critical_ratio"] == 0.8


def test_config_rejects_unknown_and_missing_keys(config):
    document = json.loads(json.dumps({
        "version": 1, "interval_seconds": 120, "schedule_overrides": [], "stopped_schedules": [], "storage": dict(config.storage),
        "rules": {name: dict(value) for name, value in config.rules.items()},
        "diagnostics": dict(config.diagnostics), "notifiers": {name: dict(item) for name, item in config.notifiers.items()}, "auto_restart": dict(config.auto_restart),
    }))
    wd.parse_config(document)
    document["rules"]["io_pressure"]["typo"] = 1
    with pytest.raises(wd.ConfigError, match="모름"):
        wd.parse_config(document)
    del document["rules"]["io_pressure"]["typo"]
    document["rules"]["io_pressure"]["for_evaluations"] = True
    with pytest.raises(wd.ConfigError, match="형식"):
        wd.parse_config(document)


@pytest.mark.parametrize(("rule", "key", "value"), [
    ("location_tick_stall", "min_silence_minutes", 0),
    ("location_tick_stall", "cadence_multiplier", 0),
    ("location_tick_stall", "activity_lookback_hours", float("inf")),
    ("location_tick_stall", "min_silence_minutes", float("nan")),
    ("schedule_no_success", "cycles", 0),
    ("schedule_no_success", "grace_minutes", float("inf")),
])
def test_config_rejects_values_the_common_tick_watch_refuses(config, rule, key, value):
    # Common `dagster_tick_watch`는 이 값들에 ValueError를 낸다 — 평가 루프가 아니라 설정 단계에서 막는다.
    document = {
        "version": 1, "interval_seconds": 120, "schedule_overrides": [], "stopped_schedules": [], "storage": dict(config.storage),
        "rules": {name: dict(item) for name, item in config.rules.items()},
        "diagnostics": dict(config.diagnostics),
        "notifiers": {name: dict(item) for name, item in config.notifiers.items()},
        "auto_restart": dict(config.auto_restart),
    }
    document["rules"][rule][key] = value
    with pytest.raises(wd.ConfigError, match=key):
        wd.parse_config(document)


def test_non_finite_storage_values_are_unknown_not_fatal():
    # 저장소 행의 NaN·inf는 Common 판정 입력에서 "모름"이 된다 — 감시 루프가 멈추지 않는다.
    nan_tick = pr.Instigator("n", "SENSOR", "RUNNING", "nan", "loc", None, float("nan"), last_tick=float("nan"))
    live = pr.Instigator("l", "SENSOR", "RUNNING", "live", "loc", None, float("inf"), last_tick=100.0)
    assert wd.active_instigators([nan_tick, live], now=200.0, lookback_hours=24) == [live]
    findings, states = wd.evaluate_location_stalls(
        [nan_tick, live], 100.0 + 31 * 60,
        {"severity": "critical", "min_silence_minutes": 30, "cadence_multiplier": 3, "activity_lookback_hours": 24},
    )
    assert [state.threshold_seconds for state in states] == [1800]  # 간격을 모르는 sensor는 기본 30초
    assert [item.subject for item in findings] == ["loc"]


def test_missing_config_is_visible_not_silent(tmp_path):
    with pytest.raises(wd.ConfigError):
        wd.load_config(tmp_path / "nope.yml")
    watchdog = wd.PlaneWatchdog(None, config_error="plane-watchdog.yml을 읽을 수 없습니다")
    payload = watchdog.status_payload()
    assert payload["enabled"] is False
    assert payload["summary"]["state"] == "error"
    assert "설정 오류" in payload["summary"]["text"]


@pytest.mark.parametrize(("expression", "minimum", "maximum"), [
    ("*/5 * * * *", 300, 300),
    ("15 2,5,8,11,14,17,20,23 * * *", 3 * 3600, 3 * 3600),
    ("30 6,18 * * *", 12 * 3600, 12 * 3600),
    ("15 4 4 * *", 28 * 86400, 31 * 86400),
    ("0 3 */3 * *", 86400, 3 * 86400),
    ("@hourly", 3600, 3600),
    ("0 9 * * MON-FRI", 86400, 3 * 86400),
    ('["0 * * * *", "30 3 * * *"]', 1800, 3600),
])
def test_cron_period_is_timezone_free_gap(expression, minimum, maximum):
    period = cron_period(expression)
    assert period is not None
    assert (period.min_gap_seconds, period.max_gap_seconds) == (minimum, maximum)


@pytest.mark.parametrize("expression", ["", "not cron", "61 * * * *", "* * *", "0 0 30 2 *"])
def test_cron_period_refuses_what_it_cannot_read(expression):
    assert cron_period(expression) is None


# ---------------------------------------------------------------------------
# location tick 정지 — odroid weather 11-19 17:15~20:20 재생
# ---------------------------------------------------------------------------


def test_weather_location_stall_fires_after_thirty_minutes_and_clears_on_resume(config):
    rule = config.rule("location_tick_stall")
    before, _ = wd.evaluate_location_stalls(_stall_instigators(_epoch("2026-11-19T17:44:00Z")), _epoch("2026-11-19T17:44:00Z"), rule)
    assert before == []  # 마지막 tick 17:15:32 → 28분 30초, 아직 임계 30분 안

    now = _epoch("2026-11-19T17:50:00Z")
    findings, states = wd.evaluate_location_stalls(_stall_instigators(now), now, rule)
    assert [item.subject for item in findings] == ["kortravelweather_dagster.definitions"]
    assert findings[0].severity == "critical"
    assert findings[0].evidence["last_tick_at"] == "2026-11-19T17:15:32Z"
    assert states[0].threshold_seconds == 1800  # 60초 sensor × 3 < 30분 → 30분

    after = _epoch("2026-11-19T20:22:00Z")
    assert wd.evaluate_location_stalls(_stall_instigators(after), after, rule)[0] == []


def test_stopped_instigator_outside_lookback_does_not_keep_a_location_alive():
    old = pr.Instigator("s", "SCHEDULE", "STOPPED", "old", "loc", "*/5 * * * *", None, last_tick=0.0)
    assert wd.active_instigators([old], now=10 * 86400, lookback_hours=24) == []
    # DB가 STOPPED라고 적어도 최근에 tick했으면 활성이다(odroid transport 실측).
    ticking = pr.Instigator("t", "SCHEDULE", "STOPPED", "live", "loc", "*/5 * * * *", None, last_tick=100.0)
    assert wd.active_instigators([ticking], now=200.0, lookback_hours=24) == [ticking]


# ---------------------------------------------------------------------------
# schedule 주기 내 성공 없음 · 연속 실패 — odroid 특보 이벤트 11-18 재생
# ---------------------------------------------------------------------------


def _alert_schedule() -> pr.Instigator:
    schedule = _fixture("weather_regional_alert_runs_20261118.json")["schedule"]
    return pr.Instigator("sel", "SCHEDULE", "RUNNING", schedule["name"], schedule["location"],
                         schedule["cron"], None, last_tick=_epoch("2026-11-18T09:25:00Z"))


def _no_success(config, now: float) -> list[wd.Finding]:
    feed = _runs("weather_regional_alert_runs_20261118.json", now)
    return wd.evaluate_schedule_no_success(
        [_alert_schedule()], feed, {}, now, coverage_start=_epoch("2026-11-18T05:00:00Z"),
        rule=config.rule("schedule_no_success"), lookback_hours=24)


def test_regional_alert_events_no_success_within_three_cycles(config):
    # 창 = 3 × 5분 + 30분 = 45분. 07:00 성공이 창 안이면 울리지 않는다.
    assert _no_success(config, _epoch("2026-11-18T07:44:00Z")) == []
    findings = _no_success(config, _epoch("2026-11-18T07:52:00Z"))
    assert len(findings) == 1
    finding = findings[0]
    assert finding.subject == "kortravelweather_dagster.definitions/regional_alert_events_every_five_minutes"
    assert finding.evidence["jobs"] == ["kma_regional_alert_events_job"]
    assert finding.evidence["last_success_at"].startswith("2026-11-18T07:00")


def test_window_older_than_coverage_needs_backfill_before_judging(config):
    daily = pr.Instigator("d", "SCHEDULE", "RUNNING", "daily", "loc", "0 3 * * *", None, last_tick=1.0)
    now = 10 * 86400.0
    failure = pr.RunRecord("r1", "job", "loc", "daily", "FAILURE", now - 3600, now - 3500, False)
    # 창(3일+30분)이 feed 범위(12시간)보다 길다 — 앞부분을 모르면 울리지 않는다.
    assert wd.evaluate_schedule_no_success([daily], [failure], {}, now, now - 12 * 3600,
                                           config.rule("schedule_no_success"), 24) == []
    assert wd.schedules_needing_backfill([daily], now, now - 12 * 3600, config.rule("schedule_no_success"), 24) \
        == [("loc", "daily")]
    # backfill이 그 job의 수동 성공을 보여 주면 울리지 않는다(MCST 11-16 수동 성공 실측).
    manual = pr.RunRecord("r0", "job", "loc", None, "SUCCESS", now - 2 * 86400, now - 2 * 86400 + 60, False)
    assert wd.evaluate_schedule_no_success([daily], [failure], {("loc", "daily"): pr.ScheduleHistory((manual, failure), 0.0)}, now,
                                           now - 12 * 3600, config.rule("schedule_no_success"), 24) == []
    findings = wd.evaluate_schedule_no_success([daily], [failure], {("loc", "daily"): pr.ScheduleHistory((failure,), 0.0)}, now,
                                               now - 12 * 3600, config.rule("schedule_no_success"), 24)
    assert [item.rule for item in findings] == ["schedule_no_success"]


def test_consecutive_failures_fire_on_fifth_failure(config):
    rule = config.rule("consecutive_failures")
    fourth = _epoch("2026-11-18T07:21:30Z")
    assert wd.evaluate_consecutive_failures(_runs("weather_regional_alert_runs_20261118.json", fourth), fourth, rule) == []
    now = _epoch("2026-11-18T07:35:00Z")
    findings = wd.evaluate_consecutive_failures(_runs("weather_regional_alert_runs_20261118.json", now), now, rule)
    assert [item.subject for item in findings] == ["kortravelweather_dagster.definitions/kma_regional_alert_events_job"]
    assert findings[0].evidence["streak"] >= 5
    # schedule 경보가 같은 job을 덮으면 두 번 울리지 않는다.
    assert wd.evaluate_consecutive_failures(
        _runs("weather_regional_alert_runs_20261118.json", now), now, rule,
        {("kortravelweather_dagster.definitions", "kma_regional_alert_events_job")}) == []


# ---------------------------------------------------------------------------
# schedule별 간격 지정 — 재시도 시각을 더한 유가 cron(transport #471)
# ---------------------------------------------------------------------------

_FUEL = ("kor-travel-transport", "fuel_collection_job_schedule")
_FUEL_BEFORE = "0 */8 * * *"
_FUEL_AFTER = "0,15 0,1,3,8,9,11,16,17,19 * * *"
_FUEL_MOVED = "0,15,40,55 0,1,3,6,7,9,16,17,19 * * *"
_FUEL_WINDOW = 29 * 3600
_NOW = _epoch("2026-12-23T00:00:00Z")


def _schedule(name: str, cron: str, *, location: str = _FUEL[0], last_tick: float | None = 0.0) -> pr.Instigator:
    return pr.Instigator(name, "SCHEDULE", "RUNNING", name, location, cron, None, last_tick=last_tick)


@pytest.mark.parametrize("cron", [_FUEL_BEFORE, _FUEL_AFTER, _FUEL_MOVED])
def test_fuel_schedule_keeps_its_window_when_retry_times_join_the_cron(config, cron):
    rule = config.rule("schedule_no_success")
    assert wd._schedule_window(_schedule(_FUEL[1], cron), rule, _NOW, config.schedule_overrides) == _FUEL_WINDOW
    # 지정이 없으면 재시도 시각 때문에 창이 줄어든다. 이 지정이 필요한 이유다.
    assert wd._schedule_window(_schedule(_FUEL[1], cron), rule, _NOW) == {
        _FUEL_BEFORE: 24.5, _FUEL_AFTER: 14.75, _FUEL_MOVED: 18.75}[cron] * 3600


def test_a_slower_cron_wins_over_the_override(config):
    # 정기 주기가 하루 한 번으로 느려지면 지정한 간격이 아니라 cron을 따른다. 읽지 못한 cron은 지정으로 본다.
    rule, overrides = config.rule("schedule_no_success"), config.schedule_overrides
    assert wd._schedule_window(_schedule(_FUEL[1], "0 3 * * *"), rule, _NOW, overrides) == 3 * 86400 + 1800
    assert wd._schedule_window(_schedule(_FUEL[1], "읽을 수 없음"), rule, _NOW, overrides) == _FUEL_WINDOW


@pytest.mark.parametrize("cron", [_FUEL_BEFORE, _FUEL_AFTER, _FUEL_MOVED, "25 */4 * * *", "*/5 * * * *", "0 3 * * *", "0 4 1 * *", "읽을 수 없음"])
@pytest.mark.parametrize(("location", "name"), [
    (_FUEL[0], "rest_area_fuel_price_collection_job_schedule"),
    ("kortravelweather_dagster.definitions", _FUEL[1]),
])
def test_other_schedules_keep_the_window_their_cron_gives(config, location, name, cron):
    rule = config.rule("schedule_no_success")
    period = cron_period(cron)
    expected = None if period is None else 3 * period.max_gap_seconds + 1800
    assert wd._schedule_window(_schedule(name, cron, location=location), rule, _NOW, config.schedule_overrides) == expected


@pytest.mark.parametrize("cron", [_FUEL_BEFORE, _FUEL_AFTER, _FUEL_MOVED])
def test_fuel_alert_and_backfill_use_the_same_window(config, cron):
    rule, now = config.rule("schedule_no_success"), _epoch("2026-12-23T00:00:00Z")
    fuel = _schedule(_FUEL[1], cron, last_tick=now - 60)

    def run(name: str, status: str, age: float) -> pr.RunRecord:
        at = now - age
        return pr.RunRecord(name, "fuel_collection_job", _FUEL[0], _FUEL[1], status, at, at, at)

    failure = run("f", "FAILURE", 3600)
    # 15시간 전 성공은 창 안이다 — 울리지 않는다. 창을 넘긴 성공만 남으면 울린다.
    for age, fires in ((15 * 3600, False), (_FUEL_WINDOW - 60, False), (_FUEL_WINDOW + 60, True)):
        findings = wd.evaluate_schedule_no_success(
            [fuel], [failure, run("s", "SUCCESS", age)], {}, now, now - 48 * 3600, rule, 24, config.schedule_overrides)
        assert bool(findings) is fires, age
        assert not fires or "29시간" in findings[0].title
    # 창을 다 읽지 못했으면 따로 읽게 하고, 읽기 전에는 판정하지 않는다.
    assert wd.schedules_needing_backfill([fuel], now, now - 20 * 3600, rule, 24, config.schedule_overrides) == [_FUEL]
    assert wd.schedules_needing_backfill([fuel], now, now - 30 * 3600, rule, 24, config.schedule_overrides) == []
    assert wd.evaluate_schedule_no_success(
        [fuel], [failure], {}, now, now - 20 * 3600, rule, 24, config.schedule_overrides) == []


_AMENITY = (_FUEL[0], "rail_amenity_collection_job_schedule")
_AMENITY_CRON = "20 4 2-8 1,7 *"
_DAY = 86400.0


@pytest.mark.parametrize(("cron", "days"), [
    (_AMENITY_CRON, 200),  # 설정에 따로 적은 값
    ("50 21 12-16 1,4,7,10 *", 100),  # 7월 12일 성공 → 10월 16일 96일, 여유 4일
    ("0 4 1 1,4,7,10 *", 96),
    ("50 5,21 * * *", 2 + 1 / 48),  # 앱이 주기를 짧게 바꾸면 곧 3주기로 돌아온다
    ("20 4 2-8 * *", 75 + 1 / 48),
    ("0 4 1 * *", 93 + 1 / 48),
])
def test_the_window_follows_the_period_the_app_runs(config, cron, days):
    name = _AMENITY[1] if cron == _AMENITY_CRON else "other_job_schedule"
    rule, row = config.rule("schedule_no_success"), _schedule(name, cron)
    assert wd._schedule_window(row, rule, _NOW, config.schedule_overrides) == pytest.approx(days * _DAY)


_SEASONAL = '["0 * * 5-10 *", "0 */4 * 1-4,11,12 *"]'


@pytest.mark.parametrize(("last_at", "now_at", "stalled"), [
    ("2027-01-10T00:00:00Z", "2027-01-10T04:05:00Z", False),  # 겨울의 4시간 간격은 정상이다
    ("2027-01-10T00:00:00Z", "2027-01-10T12:05:00Z", True),
    ("2027-07-10T00:00:00Z", "2027-07-10T03:05:00Z", True),  # 여름에는 3시간이면 멈춘 것이다
    ("2027-04-30T11:00:00Z", "2027-04-30T15:30:00Z", False),  # 20시에 돈 뒤 5월로 바뀐 00시 30분. 앞 달의 주기로 본다
])
def test_seasonal_schedule_is_judged_by_the_period_of_the_month(config, last_at, now_at, stalled):
    row, now = _schedule("season", _SEASONAL, last_tick=_epoch(last_at)), _epoch(now_at)
    findings, _ = wd.evaluate_location_stalls([row], now, config.rule("location_tick_stall"))
    assert bool(findings) is stalled


@pytest.mark.parametrize(("cron", "now_at", "hours"), [
    (_SEASONAL, "2027-01-10T00:00:00Z", 12.5),
    (_SEASONAL, "2027-07-10T00:00:00Z", 3.5),
    (_SEASONAL, "2027-04-30T16:00:00Z", 12.5),  # 5월 1일 01시. 창이 4월에 걸친다
    (_SEASONAL, "2027-04-30T19:00:00Z", 3.5),
    ("0 * * 5-10 *", "2027-07-10T00:00:00Z", 3.5),  # 여름에만 도는 것도 쉬는 철을 간격으로 세지 않는다
])
def test_seasonal_success_window_uses_the_period_of_the_month(config, cron, now_at, hours):
    rule, now = config.rule("schedule_no_success"), _epoch(now_at)
    assert wd._schedule_window(_schedule("season", cron), rule, now) == hours * 3600


@pytest.mark.parametrize(("now_at", "fires"), [
    ("2027-07-08T20:00:00Z", False),  # 7월 회차가 모두 실패했다. 연속 실패가 먼저 알린다
    ("2027-07-26T19:00:00Z", False),
    ("2027-07-27T20:00:00Z", True),
])
def test_amenity_alert_fires_after_a_missed_round(config, now_at, fires):
    rule, now = config.rule("schedule_no_success"), _epoch(now_at)
    success = _epoch("2027-01-07T19:20:00Z")  # 1월 8일 04:20 KST
    july = [_epoch(f"2027-07-{day:02d}T19:20:00Z") for day in range(1, 8)]
    values = {"job": "rail_amenity_collection_job", "schedule": _AMENITY[1]}
    runs = (*_fuel_runs([now - at for at in july], now, **values), *_fuel_runs([now - success], now, "SUCCESS", **values))
    row = _schedule(_AMENITY[1], _AMENITY_CRON, last_tick=july[-1])
    start = now - 48 * 3600
    assert wd.schedules_needing_backfill([row], now, start, rule, 24, config.schedule_overrides) == [_AMENITY]
    findings = wd.evaluate_schedule_no_success(
        [row], [], {_AMENITY: pr.ScheduleHistory(runs, 0.0)}, now, start, rule, 24, config.schedule_overrides)
    assert bool(findings) is fires
    assert not fires or "최근 200.0일 동안" in findings[0].title


_KRIC = (_FUEL[0], "kric_route_collection_job_schedule")
_KRIC_CRON = "50 21 12-16 1,4,7,10 *"


@pytest.mark.parametrize(("success_at", "now_at", "fires"), [
    ("2027-07-12T12:50:00Z", "2027-10-16T12:40:00Z", False),  # 성공 사이가 가장 긴 정상 회차: 12일 성공, 다음 회차는 16일 21:50 KST
    ("2027-07-16T12:50:00Z", "2027-10-16T13:00:00Z", False),  # 10월 회차가 모두 실패한 날. 연속 실패가 먼저 알린다
    ("2027-07-16T12:50:00Z", "2027-10-24T13:00:00Z", True),
])
def test_kric_route_alert_fires_only_after_a_missed_quarter(config, success_at, now_at, fires):
    rule, now = config.rule("schedule_no_success"), _epoch(now_at)
    values = {"job": "kric_route_collection_job", "schedule": _KRIC[1]}
    october = [at for day in range(12, 17) if (at := _epoch(f"2027-10-{day:02d}T12:50:00Z")) <= now]
    row = _schedule(_KRIC[1], _KRIC_CRON, last_tick=october[-1])
    runs = (*_fuel_runs([now - at for at in october], now, **values),
            *_fuel_runs([now - _epoch(success_at)], now, "SUCCESS", **values))
    findings = wd.evaluate_schedule_no_success(
        [row], [], {_KRIC: pr.ScheduleHistory(runs, 0.0)}, now, now - 48 * 3600, rule, 24, config.schedule_overrides)
    assert bool(findings) is fires
    # 하루 한 번이라 최근 48시간에는 실패가 두 건까지만 남는다. 그 두 건에서 먼저 알린다.
    feed = [run for run in runs if run.updated >= now - 48 * 3600]
    counts = wd.consecutive_failure_counts([row], feed, {}, now, config.rule("consecutive_failures"), config.schedule_overrides)
    alerts = wd.evaluate_consecutive_failures(feed, now, config.rule("consecutive_failures"), (), counts)
    assert bool(alerts) is (len(feed) >= 2)


def test_gap_override_does_not_change_the_tick_stall_threshold(config):
    rule, now = config.rule("location_tick_stall"), 10_000_000.0
    _, states = wd.evaluate_location_stalls([_schedule(_FUEL[1], _FUEL_AFTER, last_tick=now)], now, rule)
    assert states[0].threshold_seconds == 3 * cron_period(_FUEL_AFTER).min_gap_seconds


@pytest.mark.parametrize(("own_age", "other_age", "watched", "says"), [
    (60, 0, 0, False),  # 돈다
    (_FUEL_WINDOW, 0, 0, False),
    (_FUEL_WINDOW + 60, 0, 0, True),  # 이름이 바뀌거나 꺼져 옛 행만 남았다
    (None, 0, _FUEL_WINDOW, False),  # 행은 있지만 첫 tick 전이다
    ("absent", 0, _FUEL_WINDOW, False),  # 새 plane — 행도 아직 없다
    (None, 0, _FUEL_WINDOW + 60, True),  # 창만큼 지켜봤는데도 tick이 없다
    ("absent", 0, _FUEL_WINDOW + 60, True),
    ("absent", 0, None, False),  # 언제부터 돌았는지 모른다
    (_FUEL_WINDOW + 60, 24 * 3600, 0, True),  # 24시간 안의 tick까지는 도는 location으로 본다
    (60 * 86400, 24 * 3600 + 60, 0, False),  # 다른 서버로 옮기고 남은 옛 행, 또는 location 전체가 멈춤
    ("absent", 30 * 86400, 30 * 86400, False),
])
def test_override_for_a_schedule_that_no_longer_runs_is_reported(config, own_age, other_age, watched, says):
    rule, now = config.rule("schedule_no_success"), 10_000_000.0
    rows = [_schedule("renamed_fuel_schedule", _FUEL_AFTER, last_tick=now - other_age)]
    if own_age != "absent":
        rows.append(_schedule(_FUEL[1], _FUEL_AFTER, last_tick=None if own_age is None else now - own_age))
    since = {} if watched is None else {_FUEL[0]: now - watched}
    findings = wd.evaluate_schedule_override_targets(rows, now, rule, "warning", 24, config.schedule_overrides, since)
    assert [(item.rule, item.severity, item.subject) for item in findings] == (
        [("schedule_override_unused", "warning", "/".join(_FUEL))] if says else [])
    assert all("일부러 껐다면 지정을 지우세요" in item.detail for item in findings)


def test_the_fixed_window_yields_when_the_schedule_starts_running_often(config):
    rule, now = config.rule("schedule_no_success"), _epoch("2027-03-10T00:00:00Z")
    window = wd._schedule_window(_schedule(_AMENITY[1], "20 4 * * *"), rule, now, config.schedule_overrides)
    assert window == 3 * 86400 + 1800


@pytest.mark.parametrize(("cron", "running", "stopped", "now_at", "says"), [
    (_AMENITY_CRON, False, None, "2027-03-10T00:00:00Z", True),
    (_AMENITY_CRON, True, None, "2027-03-10T00:00:00Z", False),
    ("15 4 4 * *", False, None, "2027-03-10T00:00:00Z", True),  # 한 달에 한 번
    ("0 4 * * 1", False, None, "2027-03-10T00:00:00Z", True),  # 일주일에 한 번부터 본다
    ("0 4 * * 1", True, None, "2027-03-10T00:00:00Z", False),
    ("0 4 * * 1,2", False, None, "2027-03-10T00:00:00Z", False),  # 길어야 엿새
    (_AMENITY_CRON, False, wd.StoppedSchedule("이유"), "2027-03-10T00:00:00Z", False),
    (_AMENITY_CRON, False, wd.StoppedSchedule("이유", dt.date(2027, 3, 11)), "2027-03-10T14:59:00Z", False),
    (_AMENITY_CRON, False, wd.StoppedSchedule("이유", dt.date(2027, 3, 11)), "2027-03-10T15:00:00Z", True),  # KST로 그날이 됐다
])
def test_a_rare_schedule_that_is_off_is_reported_unless_it_was_meant(config, cron, running, stopped, now_at, says):
    known = {} if stopped is None else {_AMENITY: stopped}
    findings = wd.evaluate_long_schedules_off(
        {_AMENITY: pr.LoadedSchedule(cron, running)}, _epoch(now_at), config.rule("long_schedule_off"), known)
    assert [(item.severity, item.subject) for item in findings] == ([("warning", "/".join(_AMENITY))] if says else [])


@pytest.mark.parametrize(("item", "message"), [
    ({"location": "a", "schedules": ["b"]}, "키가 다릅니다"),
    ({"location": "a", "reason": " ", "schedules": ["b"]}, "reason"),
    ({"location": "a", "reason": "r", "schedules": []}, "비울 수"),
    ({"location": "a", "reason": "r", "schedules": ["b "]}, "schedules"),
    ({"location": "a", "reason": "r", "schedules": ["b", "b"]}, "두 번"),
    ({"location": "a", "reason": "r", "schedules": ["b"], "until": "2027-02-01"}, "until"),
    ({"location": "a", "reason": "r", "schedules": ["b"], "until": dt.datetime(2027, 2, 1)}, "날짜만"),
])
def test_config_rejects_broken_stopped_schedules(item, message):
    document = yaml.safe_load((REPO_ROOT / "config" / "plane-watchdog.yml").read_text(encoding="utf-8"))
    document["stopped_schedules"] = [item]
    with pytest.raises(wd.ConfigError, match=message):
        wd.parse_config(document)


def _off_grace(config, minutes):
    rule = {**config.rules["long_schedule_off"], "grace_minutes": minutes}
    return dataclasses.replace(config, rules={**config.rules, "long_schedule_off": rule})


@pytest.mark.parametrize("minutes", [-1, 1441, float("nan"), float("inf"), True, "60"])
def test_config_rejects_a_broken_off_grace(minutes):
    document = yaml.safe_load((REPO_ROOT / "config" / "plane-watchdog.yml").read_text(encoding="utf-8"))
    document["rules"]["long_schedule_off"]["grace_minutes"] = minutes
    with pytest.raises(wd.ConfigError, match="grace_minutes"):
        wd.parse_config(document)


def test_a_schedule_paused_by_a_deploy_is_reported_only_after_the_grace(config, tmp_path):
    """배포가 잠시 멈춘 schedule은 알리지 않는다. 계속 꺼져 있으면 알리고, Manager를 다시 시작해도 이어서 센다."""

    path, key, step = tmp_path / "state" / "off.json", "/".join(_AMENITY), wd._LOADED_CRONS_REFRESH_SECONDS
    start = FakeProbes().now
    grace = config.rule("long_schedule_off")["grace_minutes"] * 60
    assert 0 < grace and grace % step == 0

    def run(probes: FakeProbes, states: list) -> list[list[str]]:
        watchdog = _watchdog(config, probes, off_schedules_path=path)
        seen = []
        for running in states:
            probes.crons = running if isinstance(running, str) else {_AMENITY: pr.LoadedSchedule(_AMENITY_CRON, running)}
            watchdog.evaluate_once()
            seen.append([alert["subject"] for alert in watchdog.status_payload()["alerts"] if alert["rule"] == "long_schedule_off"])
            probes.now += step
        return seen

    rounds = int(grace / step)
    probes = FakeProbes()
    # 유예 안에 다시 켜면 조용하고, 다시 꺼지면 처음부터 센다.
    assert run(probes, [False] * rounds + [True] + [False] * rounds) == [[]] * (2 * rounds + 1)
    # 다시 시작한 Manager가 webserver를 바로 읽지 못해도 처음 본 때를 잊지 않는다.
    assert run(probes, ["닿지 못했습니다", False]) == [[], [key]]
    assert json.loads(path.read_text(encoding="utf-8")) == [[*_AMENITY, start + (rounds + 1) * step]]
    assert run(probes, [True, False]) == [[], []]
    for broken in ("[[1]]", "[" * 200_000, '{"a": 1}', '[["a", "b", 1e999]]', "null"):
        path.write_text(broken, encoding="utf-8")
        assert run(probes, [False] * (rounds + 1)) == [[]] * rounds + [[key]]
    # 앞날의 시각이 남아 있어도 유예보다 오래 조용하지 않다.
    path.write_text(json.dumps([[*_AMENITY, probes.now + 86400 * 365]]), encoding="utf-8")
    assert run(probes, [False] * (rounds + 1)) == [[]] * rounds + [[key]]


def test_watchdog_reports_a_rare_schedule_that_is_off(config):
    probes = FakeProbes()
    watchdog = _watchdog(_off_grace(config, 0), probes)

    def seen() -> tuple[list[str], str]:
        watchdog.evaluate_once()
        payload = watchdog.status_payload()
        state = next(item["state"] for item in payload["checks"] if item["rule"] == "long_schedule_off")
        return [alert["subject"] for alert in payload["alerts"] if alert["rule"] == "long_schedule_off"], state

    probes.crons = "닿지 못했습니다"
    assert seen() == ([], "unavailable")
    probes.crons = {_AMENITY: pr.LoadedSchedule(_AMENITY_CRON, False), _KRIC: pr.LoadedSchedule(_KRIC_CRON, True)}
    assert seen() == (["/".join(_AMENITY)], "firing")
    probes.now += wd._LOADED_CRONS_REFRESH_SECONDS
    probes.crons = "닿지 못했습니다"
    assert seen() == (["/".join(_AMENITY)], "unavailable")  # 읽지 못했다고 경보가 풀리지 않는다
    probes.crons = {_KRIC: pr.LoadedSchedule(_KRIC_CRON, True)}  # 정의에서 없어졌다
    assert seen() == ([], "ok")


def test_a_stopped_schedule_that_was_turned_on_is_watched_again(config, tmp_path):
    """끈 목록에 있어도 한 번 켜진 뒤 꺼지면 알린다. Manager를 다시 시작해도 기억하고, 이유를 고쳐 적으면 새로 시작한다."""

    path, key = tmp_path / "state" / "resumed.json", "/".join(_AMENITY)

    def run(states: list[bool], reason: str = "첫 적재를 확인한 뒤 켠다") -> list[list[str]]:
        probes = FakeProbes()
        listed = dataclasses.replace(_off_grace(config, 0), stopped_schedules={_AMENITY: wd.StoppedSchedule(reason)})
        watchdog = _watchdog(listed, probes, resumed_schedules_path=path)
        seen = []
        for running in states:
            probes.crons = {_AMENITY: pr.LoadedSchedule(_AMENITY_CRON, running)}
            watchdog.evaluate_once()
            seen.append([alert["subject"] for alert in watchdog.status_payload()["alerts"] if alert["rule"] == "long_schedule_off"])
            probes.now += wd._LOADED_CRONS_REFRESH_SECONDS
        return seen

    assert run([False]) == [[]]
    assert run([False, True, False]) == [[], [f"stopped_schedules/{key}"], [key]]
    assert run([False]) == [[key]]
    assert run([False], "이유를 고쳐 다시 껐다") == [[]]
    assert run([False]) == [[]]
    for broken in ("[[1]]", "[" * 200_000):
        path.write_text(broken, encoding="utf-8")
        assert run([False]) == [[]]


def test_unused_override_has_its_own_name_on_screen():
    assert wd.RULE_LABELS["schedule_override_unused"] != wd.RULE_LABELS["schedule_no_success"]


def test_schedule_overrides_name_a_location_some_host_loads(config):
    locations = {entry["grpc_server"]["location_name"]
                 for path in (REPO_ROOT / "config" / "dagster-shared").glob("workspace.*.yaml")
                 for entry in yaml.safe_load(path.read_text(encoding="utf-8")).get("load_from") or []}
    named = {location for location, _ in (*config.schedule_overrides, *config.stopped_schedules)}
    assert named <= locations


_BAD = {"location": "a", "schedule": "b", "max_gap_hours": 8, "consecutive_failures": 9}


@pytest.mark.parametrize(("items", "message"), [
    ("a/b", "목록이어야"),
    (["a/b"], "mapping"),
    ([{"location": "a", "schedule": "b"}], "키가 다릅니다"),
    ([{**_BAD, "x": 1}], "키가 다릅니다"),
    ([{**_BAD, "location": " "}], "location"),
    ([{**_BAD, "schedule": "b "}], "schedule"),
    *(([{**_BAD, "max_gap_hours": value}], "max_gap_hours") for value in (
        0, -1, -0.5, 168.1, 10**400, float("inf"), float("nan"), True, "8", None)),
    *(([{**_BAD, "consecutive_failures": value}], "consecutive_failures") for value in (
        0, -1, 51, 10**400, 9.0, True, "9", None)),
    ([{"location": "a", "schedule": "b", "max_gap_hours": 8, "window_days": 200}], "키가 다릅니다"),
    *(([{"location": "a", "schedule": "b", "window_days": value}], "window_days") for value in (0, 1, 400.1, float("inf"), float("nan"), True, "200", None)),
    ([_BAD] * 2, "두 번"),
])
def test_config_rejects_broken_schedule_overrides(items, message):
    document = yaml.safe_load((REPO_ROOT / "config" / "plane-watchdog.yml").read_text(encoding="utf-8"))
    document["schedule_overrides"] = items
    with pytest.raises(wd.ConfigError, match=message):
        wd.parse_config(document)


def _fuel_runs(ages: list[float], now: float, status: str = "FAILURE", **changes) -> list[pr.RunRecord]:
    values = {"job": "fuel_collection_job", "location": _FUEL[0], "schedule": _FUEL[1], **changes}
    return [pr.RunRecord(f"{status}-{age}-{values['job']}", values["job"], values["location"], values["schedule"], status,
                         now - age, now - age, False) for age in ages]


def test_only_the_named_schedules_job_waits_for_nine_failures(config):
    rule, now = config.rule("consecutive_failures"), 10_000_000.0

    def subjects(feed: list[pr.RunRecord], backfill=None) -> list[str]:
        counts = wd.consecutive_failure_counts([], feed, backfill or {}, now, rule, config.schedule_overrides)
        return [item.subject for item in wd.evaluate_consecutive_failures(feed, now, rule, (), counts)]

    ages = [600.0 * index for index in range(1, 10)]
    fuel = _fuel_runs(ages, now)
    assert subjects(fuel[:8]) == [] and subjects(fuel) == ["kor-travel-transport/fuel_collection_job"]
    # 같은 location의 다른 job, 다른 location의 같은 이름은 전처럼 5회다.
    other = _fuel_runs(ages[:5], now, job="other_job", schedule="other_schedule")
    elsewhere = _fuel_runs(ages[:5], now, location="elsewhere")
    assert subjects(fuel[:8] + other + elsewhere) == ["elsewhere/fuel_collection_job", "kor-travel-transport/other_job"]
    # feed에 수동 실행만 있어도 따로 읽은 run으로 그 schedule의 job을 안다.
    manual = _fuel_runs(ages[:8], now, schedule=None)
    history = {_FUEL: pr.ScheduleHistory(tuple(fuel[:1]), 0.0)}
    assert subjects(manual, history) == [] and subjects(manual) == ["kor-travel-transport/fuel_collection_job"]


def _fuel_shortage_ages(now: float, since: float) -> list[float]:
    """#471 뒤 지역 목록 부족이 이어질 때 유가 run이 생기는 때(회차마다 정기와 재시도 세 번)."""

    offsets = [hour * 3600 + retry for hour in (0, 8, 16) for retry in (0, 900, 4500, 11700)]
    midnight = _epoch("2026-12-21T15:00:00Z")  # 12-22 00시 KST
    times = [midnight + day * 86400 + offset for day in range(4) for offset in offsets]
    return [now - at for at in times if since < at <= now]


def test_restart_during_a_long_shortage_does_not_hide_the_success_inside_the_window(config):
    """재기동하면 feed에는 최근 12시간만 있다. 따로 읽은 run이 창 안의 성공까지 닿아야 한다."""

    now, success = _epoch("2026-12-23T15:20:00Z"), _epoch("2026-12-22T15:00:00Z")  # 12-24 00:20, 성공은 12-23 00시
    fuel = _schedule(_FUEL[1], _FUEL_AFTER, last_tick=now - 300)
    failures = _fuel_runs(_fuel_shortage_ages(now, success + 7 * 3600), now)  # 08시 회차부터 모두 실패
    success_run = _fuel_runs([now - success], now, "SUCCESS")
    assert len(failures) == 10  # 옛 한도 10이면 실패만 읽혀 성공이 잘린다.

    def judge(history: pr.ScheduleHistory) -> list[wd.Finding]:
        return wd.evaluate_schedule_no_success(
            [fuel], [run for run in failures if run.created > now - 12 * 3600], {_FUEL: history}, now, now - 12 * 3600,
            config.rule("schedule_no_success"), 24, config.schedule_overrides)

    assert wd._SCHEDULE_BACKFILL_LIMIT == 30
    assert judge(pr.ScheduleHistory((*failures, *success_run), 0.0)) == []
    # 읽은 run이 창을 다 덮지 못하면 성공이 없다고 말하지 않는다. 다 덮었는데 성공이 없으면 울린다.
    oldest = min(run.created for run in failures)
    assert judge(pr.ScheduleHistory(tuple(failures), oldest)) == []
    assert [item.severity for item in judge(pr.ScheduleHistory(tuple(failures), now - _FUEL_WINDOW))] == ["critical"]


def test_schedule_history_says_how_far_back_it_read(monkeypatch):
    storage = object.__new__(pr.StorageClient)
    run = {"run_id": "r", "job": "j", "status": "FAILURE", "created": 100.0, "updated": 101.0, "never_started": False,
           "location": "loc", "schedule": "s"}
    seen: list[dict[str, str]] = []

    def answer(rows):
        def query(sql, variables=None):
            seen.append(variables)
            return rows
        monkeypatch.setattr(storage, "query_json", query, raising=False)
        return storage.schedule_runs([("loc", "s")], limit=3)

    row = {"want_location": "loc", "want_schedule": "s", "scanned": 3, "scanned_from": 90.5, "runs": [run]}
    full = answer([row])[("loc", "s")]
    assert [item.run_id for item in full.runs] == ["r"] and full.covered_from == 90.5
    assert seen[0]["limit"] == "3"
    # 한도보다 적게 읽었으면 그 job의 기록을 다 읽은 것이다.
    assert answer([{**row, "scanned": 2}])[("loc", "s")].covered_from == 0.0
    assert answer([]) == {}
    assert answer([{**row, "want_schedule": "other"}]) == {}
    with pytest.raises(pr.ProbeError):
        answer([{**row, "scanned_from": None}])


# ---------------------------------------------------------------------------
# launch 실패 — n150 PinVi code-server fd 고갈 11-13 19:36~ 재생
# ---------------------------------------------------------------------------


def test_pinvi_launch_failure_streak_fires_on_fifth_launch_failure(config):
    rule = config.rule("launch_failure_streak")
    early = _epoch("2026-11-13T19:53:30Z")  # launch 실패 4건째(19:52:56)까지
    assert wd.evaluate_launch_failure_streak(_runs("launch_failure_runs_20261113.json", early), early, rule) == []
    now = _epoch("2026-11-13T19:57:30Z")
    findings = wd.evaluate_launch_failure_streak(
        _runs("launch_failure_runs_20261113.json", now), now, rule,
        {"pinvi.etl.definitions": "pinvi-dagster-code-server-latest"})
    assert [item.subject for item in findings] == ["pinvi.etl.definitions"]
    assert findings[0].evidence["first_failure_at"].startswith("2026-11-13T19:40")
    # 재시작은 제안만 한다 — 대상 컨테이너가 문구에 있다.
    assert "docker restart pinvi-dagster-code-server-latest" in findings[0].detail
    assert "자동 재시작은 조건이 맞을 때만" in findings[0].detail


def test_plane_wide_launch_rate_is_diluted_early_which_is_why_the_streak_rule_exists(config):
    # 사건 첫 시간(19:30~20:30)은 다른 location의 성공에 묽어져 13/67(19%)로 20% 임계 아래다. 그래서
    # location별 연속 실패 규칙(위 시험, 19:57에 발화)이 따로 있다.
    now = _epoch("2026-11-13T20:30:00Z")
    rule = config.rule("launch_failure_rate")
    assert wd.evaluate_launch_failures(_runs("launch_failure_runs_20261113.json", now), now, rule) == []


def test_launch_failure_rate_fires_on_the_audited_hour(config):
    # 감사가 센 n150 2026-11-14 12:00~13:00Z: 종료 46건 중 launch 실패 28건(concierge 13, PinVi 15).
    now = _epoch("2026-11-14T13:00:00Z")
    runs = []
    for index in range(46):
        if index < 13:
            location, status, never = "ktc.dagster.definitions", "FAILURE", True
        elif index < 28:
            location, status, never = "pinvi.etl.definitions", "FAILURE", True
        elif index == 28:
            location, status, never = "kortravelmap.dagster.definitions", "FAILURE", False
        else:
            location, status, never = "kortravelmap.dagster.definitions", "SUCCESS", False
        runs.append(pr.RunRecord(f"r{index}", "job", location, None, status, now - 3500 + index, now - 3400 + index, never))
    [finding] = wd.evaluate_launch_failures(runs, now, config.rule("launch_failure_rate"))
    assert finding.evidence["launch_failures"] == 28 and finding.evidence["terminal_runs"] == 46
    assert finding.evidence["by_location"] == {"ktc.dagster.definitions": 13, "pinvi.etl.definitions": 15}
    # 정상 시간대(19:00~19:36)는 launch 실패가 없다.
    quiet = _epoch("2026-11-13T19:36:30Z")
    assert wd.evaluate_launch_failures(_runs("launch_failure_runs_20261113.json", quiet), quiet,
                                       config.rule("launch_failure_rate")) == []


def test_pinvi_sensor_ticks_failing_with_unreachable_code_server(config):
    data = _fixture("pinvi_sensor_tick_failures_20261114.json")
    instigators = [pr.instigator_from_row({**row, "selector": row["name"]}) for row in data["instigators"]]
    now = _epoch("2026-11-14T05:13:00Z")
    findings = wd.evaluate_tick_failures(instigators, now, config.rule("tick_failures"), 24,
                                         {"pinvi.etl.definitions": "pinvi-dagster-code-server-latest"})
    assert [item.subject for item in findings] == ["pinvi.etl.definitions"]
    finding = findings[0]
    # 마지막 3 tick이 모두 FAILURE인 infra retry sensor 다섯. run failure sensor는 3번째가 SUCCESS라 빠진다.
    assert len(finding.evidence["instigators"]) == 5
    assert "pinvi_run_failure_sensor" not in finding.evidence["instigators"]
    assert finding.evidence["code_server_unreachable"] is True
    assert "docker restart pinvi-dagster-code-server-latest" in finding.detail


def test_tick_failure_recognises_emfile_text():
    assert wd.is_emfile("OSError: [Errno 24] Too many open files")
    assert wd.is_code_server_unreachable("dagster._core.errors.DagsterUserCodeUnreachableError: x")
    assert not wd.is_code_server_unreachable("kortravelcommon.deadline.DeadlineExceeded")


# ---------------------------------------------------------------------------
# 호스트: 디스크·PSI·fd
# ---------------------------------------------------------------------------


def test_disk_thresholds(config):
    rule = config.rule("disk_usage")
    gib = 1024**3
    observations = [
        pr.DiskObservation("/a", 100 * gib, 80 * gib, 20 * gib),
        pr.DiskObservation("/b", 100 * gib, 91 * gib, 9 * gib),
        pr.DiskObservation("/c", 100 * gib, 96 * gib, 4 * gib),
    ]
    findings = {item.subject: item.severity for item in wd.evaluate_disks(observations, rule)}
    assert findings == {"/b": "warning", "/c": "critical"}


def test_io_pressure_parse_and_sustain(config):
    sample = ("some avg10=15.67 avg60=7.36 avg300=2.16 total=1669483908436\n"
              "full avg10=14.74 avg60=6.90 avg300=31.01 total=1134767026336\n")
    pressure = pr.parse_pressure(sample)
    assert pressure["full"]["avg300"] == pytest.approx(31.01)
    findings = wd.evaluate_io_pressure(pressure, config.rule("io_pressure"))
    assert [item.rule for item in findings] == ["io_pressure"]
    book = wd.AlertBook()
    required = {"io_pressure": config.rule("io_pressure")["for_evaluations"]}
    events = [book.apply(findings, {"io_pressure"}, float(i), required) for i in range(3)]
    assert [len(item) for item in events] == [0, 0, 1]  # 세 번째 연속 관측에서 처음 낸다


def test_io_pressure_missing_on_kernel_without_psi(tmp_path):
    assert pr.read_io_pressure(str(tmp_path / "absent")) is None


def _fake_proc(root: Path, pid: int, fds: int, soft: int) -> None:
    (root / str(pid) / "fd").mkdir(parents=True)
    for index in range(fds):
        (root / str(pid) / "fd" / str(index)).write_text("")
    (root / str(pid) / "limits").write_text(
        "Limit                     Soft Limit           Hard Limit           Units\n"
        f"Max open files            {soft}                 524288               files\n")


def _docker_runner(tops: dict[str, str]):
    def runner(argv, **kwargs):
        if argv[:2] == ["docker", "ps"]:
            return subprocess.CompletedProcess(argv, 0, "\n".join(tops) + "\n", "")
        if argv[:2] == ["docker", "top"]:
            return subprocess.CompletedProcess(argv, 0, "PID ARGS\n" + tops[argv[2]], "")
        return subprocess.CompletedProcess(argv, 0, "", "")
    return runner


def test_fd_probe_judges_per_process_ratio_and_maps_location(tmp_path, config):
    _fake_proc(tmp_path, 11, 30, 1024)       # code-server start
    _fake_proc(tmp_path, 12, 700, 1024)      # dagster api grpc — 68%
    _fake_proc(tmp_path, 13, 900, 1048576)   # 더 많지만 한도가 커서 비율은 작다
    runner = _docker_runner({
        "pinvi-dagster-code-server-latest": (
            "11 /usr/local/bin/python /usr/local/bin/dagster code-server start -h 127.0.0.1 -p 12803 -m pinvi.etl.definitions\n"
            "12 /usr/local/bin/python -m dagster api grpc --lazy-load-user-code --location-name pinvi.etl.definitions\n"
            "13 /usr/local/bin/python -c helper\n"),
    })
    observations, unreadable = pr.read_dagster_fds(runner=runner, proc_root=tmp_path)
    assert unreadable == []
    [item] = observations
    assert (item.process_kind, item.pid, item.open_fds, item.nofile_soft_limit) == ("grpc", 12, 700, 1024)
    assert item.locations == ("pinvi.etl.definitions",)
    assert item.open_fds_total == 1630
    [finding] = wd.evaluate_fds(observations, config.rule("dagster_fd_usage"))
    assert finding.severity == "warning"
    critical = pr.ContainerFds("c", 900, 1024, 900, 1, "grpc", 12, ("pinvi.etl.definitions",))
    [finding] = wd.evaluate_fds([critical], config.rule("dagster_fd_usage"))
    assert finding.severity == "critical"
    assert "docker restart c" in finding.detail


def test_fd_probe_reports_unreadable_proc(tmp_path):
    runner = _docker_runner({"kor-travel-dagster-daemon": "99 /usr/local/bin/python kor-travel-dagster-daemon run\n"})
    observations, unreadable = pr.read_dagster_fds(runner=runner, proc_root=tmp_path)
    assert observations == [] and unreadable == ["kor-travel-dagster-daemon"]


# ---------------------------------------------------------------------------
# storage 질의
# ---------------------------------------------------------------------------


def test_storage_query_is_read_only_and_parses_json(monkeypatch):
    monkeypatch.setattr(pr.standalone_backup, "_discover_admin_role", lambda container: "shared_admin")
    monkeypatch.setattr(pr.standalone_backup, "_discover_port", lambda container: 11000)
    seen: dict[str, Any] = {}

    replies = iter([
        '[{"selector": "s", "type": "SENSOR", "status": "RUNNING", "name": "n", "location": "l", '
        '"min_interval": "60", "recent_ticks": [{"at": 10, "status": "FAILURE", "error": "e"}]}]\n',
        "[]\n",
        '[{"selector": "s"}]\n',
    ])

    def runner(argv, **kwargs):
        seen["argv"], seen["input"] = argv, kwargs["input"]
        return subprocess.CompletedProcess(argv, 0, next(replies), "")

    client = runner_client(pr, runner)
    [item] = client.instigators()
    assert item.last_tick == 10 and item.recent_ticks == ((10.0, "FAILURE", "e"),)
    assert seen["input"].startswith("BEGIN READ ONLY;\nSET LOCAL statement_timeout = '7s';")
    assert "--user" in seen["argv"] and "postgres" in seen["argv"]
    assert "PGAPPNAME=ktdm-plane-watchdog" in seen["argv"]
    assert "dagster_shared" in seen["argv"]
    # 비밀번호·DSN은 argv에도 입력에도 없다.
    assert not any("password" in part.lower() for part in seen["argv"])

    assert client.runs_since(123.5) == []
    # 변수는 argv가 아니라 세션 입력의 `\set`으로 간다(세션 하나가 여러 질의를 받는다).
    assert seen["input"].startswith("\\set since '123.500'\nBEGIN READ ONLY;\n")
    # 모양이 틀린 결과는 KeyError로 루프를 깨지 않고 측정 실패가 된다.
    with pytest.raises(pr.ProbeError, match="모양"):
        client.runs_since(1.0)


def test_storage_query_failure_is_a_probe_error(monkeypatch):
    monkeypatch.setattr(pr.standalone_backup, "_discover_admin_role", lambda container: "shared_admin")
    monkeypatch.setattr(pr.standalone_backup, "_discover_port", lambda container: 11000)
    client = runner_client(pr, lambda argv, **kw: subprocess.CompletedProcess(
        argv, 3, "", "ERROR:  canceling statement due to statement timeout\n"))
    with pytest.raises(pr.ProbeError, match="statement timeout"):
        client.instigators()


# ---------------------------------------------------------------------------
# 감시자 전체(가짜 측정)
# ---------------------------------------------------------------------------


def _role(connections: int, limit: int = 60, client: int | None = None) -> pr.RoleConnections:
    """n150·odroid 공용 instance 모양: max_connections 100, superuser_reserved 3(2026-11-25 실측)."""

    return pr.RoleConnections(
        role="kor_travel_dagster_shared_app", connections=connections, limit=limit,
        client_connections=client if client is not None else connections + 23,
        max_connections=100, reserved_connections=3)


class FakeProbes:
    def __init__(self) -> None:
        self.now = 0.0
        self.instigator_source = lambda now: []
        self.run_source = lambda since, now: []
        # 공용 webserver가 읽어 둔 cron. 글자면 읽지 못한 이유다.
        self.crons: dict[tuple[str, str], str | pr.LoadedSchedule] | str = {}
        self.cron_reads = 0
        self.schedule_source = lambda schedules: {}
        self.storage_error: str | None = None
        self.captures: list[str] = []
        self.fds: list[pr.ContainerFds] = []
        self.tagged_source = lambda now: []
        self.tagged_error: str | None = None
        self.tagged_calls: list[tuple[str, str, str, float, int]] = []
        # 공용 Dagster role 연결 수(기본: n150 2026-11-25 실측 13/45 — 평소 값).
        self.role_connections_value: list[int] = []
        self.role_limit = 45
        self.role_error: str | None = None
        # 중앙 Prometheus 경보(ADR-70). None이면 "이 호스트에 Prometheus 없음".
        self.prometheus_value: list[dict[str, Any]] | None = None
        self.prometheus_error: str | None = None
        # 관리 화면 접속 제한. None이면 켠 앱이 없고, 글자면 볼 수 없는 이유다.
        self.access: dict[str, Any] | str | None = None

    def host(self) -> str:
        return "test-host"

    def role_connections(self):
        if self.role_error:
            raise pr.ProbeError(self.role_error)
        connections = self.role_connections_value.pop(0) if self.role_connections_value else 13
        return _role(connections, self.role_limit)

    def prometheus_alerts(self):
        if self.prometheus_error:
            raise pr.ProbeError(self.prometheus_error)
        return self.prometheus_value

    def plane_expected(self) -> bool:
        return True

    def instigators(self):
        if self.storage_error:
            raise pr.ProbeError(self.storage_error)
        return self.instigator_source(self.now)

    def loaded_schedules(self):
        self.cron_reads += 1
        if isinstance(self.crons, str):
            raise pr.ProbeError(self.crons)
        return {key: value if isinstance(value, pr.LoadedSchedule) else pr.LoadedSchedule(value, True)
                for key, value in self.crons.items()}

    def runs_since(self, since):
        return self.run_source(since, self.now)

    def schedule_runs(self, schedules):
        return self.schedule_source(schedules)

    def tagged_job_runs(self, location, job, tag_key, since, limit):
        self.tagged_calls.append((location, job, tag_key, since, limit))
        if self.tagged_error:
            raise pr.ProbeError(self.tagged_error)
        return self.tagged_source(self.now)

    def disks(self, paths):
        return [pr.DiskObservation("/", 100, 10, 90)], []

    def io_pressure(self):
        return None

    def admin_access(self):
        if isinstance(self.access, str):
            raise pr.ProbeError(self.access)
        return self.access

    def dagster_fds(self):
        return self.fds, []

    def capture(self, location, context):
        self.captures.append(location)
        return {"location": location, "directory": "/x", "captured_at": "t", "py_spy": "missing"}

    def capture_fds(self, container, context):
        self.captures.append(f"fd:{container}:{context['alert']['severity']}")
        return {"location": container, "directory": "/y", "captured_at": "t", "py_spy": "n/a"}


def _watchdog(config, probes: FakeProbes, sent: list[dict[str, Any]] | None = None, **paths: Path) -> wd.PlaneWatchdog:
    watchdog = wd.PlaneWatchdog(config, probes=probes, clock=lambda: probes.now, run_diagnostics_inline=True, **paths)
    if sent is not None:
        def handler(request: httpx.Request) -> httpx.Response:
            sent.append(json.loads(request.content))
            return httpx.Response(204)
        settings = {**config.notifiers["webhook"], "enabled": True}
        watchdog._notifier = wd.WebhookNotifier(settings, host="test-host", transport=httpx.MockTransport(handler))
    return watchdog


def test_changed_schedule_is_judged_by_the_loaded_cron(config):
    """storage 행에는 일정을 켤 때의 매시간 cron이 남아 있고, 앱은 그 뒤 하루 한 번으로 바꿨다."""

    probes = FakeProbes()
    probes.now = 1_795_500_000.0
    ticked = probes.now - 5 * 3600
    probes.instigator_source = lambda now: [_schedule("daily", "0 * * * *", location="app", last_tick=ticked)]
    watchdog = _watchdog(config, probes)

    def stalled() -> tuple[bool, str]:
        watchdog.evaluate_once()
        payload = watchdog.status_payload()
        detail = next(item["detail"] for item in payload["checks"] if item["rule"] == "location_tick_stall")
        return any(alert["rule"] == "location_tick_stall" for alert in payload["alerts"]), detail

    probes.crons = "닿지 못했습니다"
    firing, detail = stalled()  # 읽은 적이 없으면 storage 행으로 본다
    assert firing and "닿지 못했습니다" in detail
    probes.crons = {("app", "daily"): "0 3 * * *", ("other", "daily"): "* * * * *"}
    assert stalled() == (False, "") == stalled()
    assert probes.cron_reads == 2  # 읽었으면 잠시 다시 묻지 않는다
    probes.now += wd._LOADED_CRONS_REFRESH_SECONDS
    probes.crons = "닿지 못했습니다"
    firing, detail = stalled()  # 다시 못 읽어도 마지막 값을 쓴다
    assert not firing and "닿지 못했습니다" in detail
    probes.crons = {}  # 그 앱의 코드 위치만 읽히지 않는다
    assert stalled() == (False, "")
    probes.now += wd._LOADED_CRONS_REFRESH_SECONDS
    probes.crons = {("app", "daily"): "*/30 * * * *"}
    assert stalled() == (False, "")
    probes.now += 2 * 3600
    assert stalled()[0]


def _loaded_crons(body: Any, *, status: int = 200, command: str | None = '["dagster-webserver", "-h", "127.0.0.1", "-p", "11002"]'):
    def handler(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == "http://127.0.0.1:11002/graphql"
        return httpx.Response(status, json=body)

    def runner(argv, **_):
        assert argv[:2] == ["docker", "inspect"] and argv[-1] == "webserver"
        return subprocess.CompletedProcess(argv, 0 if command else 1, command or "", "")

    return pr.read_loaded_crons("webserver", runner=runner, transport=httpx.MockTransport(handler))


def test_loaded_crons_come_from_the_shared_webserver(monkeypatch):
    client = httpx.Client
    # 환경 변수의 프록시를 따르면 이 서버 안의 주소를 밖에 묻는다.
    monkeypatch.setattr(httpx, "Client", lambda **options: client(**options) if options["trust_env"] is False else None)
    body = {"data": {"repositoriesOrError": {"__typename": "RepositoryConnection", "nodes": [
        {"location": {"name": "a"}, "schedules": [{"name": "one", "cronSchedule": "0 3 * * *", "scheduleState": {"status": "RUNNING"}}]},
        {"location": {"name": "b"}, "schedules": [
            {"name": "season", "cronSchedule": "['0 * * 5-10 *', '0 */4 * 1-4,11,12 *']",
             "scheduleState": {"status": "STOPPED"}}]}]}}}
    loaded = _loaded_crons(body)
    assert loaded[("a", "one")] == ("0 3 * * *", True) and not loaded[("b", "season")].running
    assert wd.cron_period(loaded[("b", "season")].cron).max_gap_seconds == 4 * 3600


@pytest.mark.parametrize("bad", [
    {"body": {}, "status": 500}, {"body": []}, {"body": {"data": None, "errors": [{}]}},
    {"body": {"data": {"repositoriesOrError": {"__typename": "PythonError"}}}},
    {"body": {}, "command": None}, {"body": {}, "command": "[]"},
])
def test_unreadable_loaded_crons_are_a_probe_error(bad):
    with pytest.raises(pr.ProbeError):
        _loaded_crons(bad.pop("body"), **bad)


def _access(state: str, *problems: str) -> dict[str, Any]:
    return {"state": state, "problems": list(problems), "targets": [{"target": "one", "limited": True},
                                                                     {"target": "two", "limited": False}]}


@pytest.mark.parametrize(("access", "severity"), [
    (_access("drift", "저장된 규칙이 걸려 있지 않습니다"), "critical"), ("nft 실행 실패", "critical"),
    (_access("outdated", "프록시 주소가 바뀌었습니다"), "warning"), (_access("on", "재부팅하면 규칙이 사라집니다"), "warning"),
])
def test_lost_admin_access_rules_are_reported(config, access, severity):
    probes = FakeProbes()
    watchdog = _watchdog(config, probes)

    def evaluate(value) -> tuple[str, list[str]]:
        probes.access = value
        watchdog.evaluate_once()
        payload = watchdog.status_payload()
        state = next(item["state"] for item in payload["checks"] if item["rule"] == "admin_access")
        return state, [alert["severity"] for alert in payload["alerts"] if alert["rule"] == "admin_access"]

    assert evaluate(None) == ("not_applicable", [])
    assert evaluate(_access("on")) == ("ok", []) == evaluate(_access("pending"))
    assert evaluate(access) == ("unavailable", [])  # 넣는 순간과 겹쳤을 수 있다
    assert evaluate(_access("on")) == ("ok", [])
    assert evaluate(access)[1] == [] and evaluate(access) == ("firing", [severity])
    assert evaluate(_access("on")) == ("ok", [])


def test_a_restarted_manager_does_not_resolve_lost_admin_access_rules(config):
    probes = FakeProbes()
    probes.access = _access("drift", "저장된 규칙이 걸려 있지 않습니다")
    watchdog = _watchdog(config, probes)
    seen: list[set[str]] = []
    watchdog._telegram.reconcile = lambda alerts, observed: seen.append(set(observed))
    watchdog.evaluate_once()
    watchdog.evaluate_once()
    assert ["admin_access" in observed for observed in seen] == [False, True]


def test_the_host_probe_uses_the_command_status(config, monkeypatch, tmp_path):
    from kor_travel_docker_manager.services import admin_access

    manager = admin_access.AdminAccess(state_dir=tmp_path)
    monkeypatch.setattr(admin_access, "AdminAccess", lambda: manager)
    probes = wd.HostProbes(config)
    result: Any = {"state": "off", "problems": []}

    def status(used):
        assert used is manager
        if isinstance(result, Exception):
            raise result
        return result

    monkeypatch.setattr(admin_access, "current_status", status)
    assert probes.admin_access() is None
    result = _access("drift", "사라짐")
    assert probes.admin_access() == result
    result = admin_access.AdminAccessError("nft 실행 실패: FileNotFoundError")
    assert probes.admin_access() is None  # 켠 적이 없는 서버
    (tmp_path / "confirmed.nft").write_text("", encoding="utf-8")
    with pytest.raises(pr.ProbeError, match="nft 실행 실패"):
        probes.admin_access()
    result = ValueError("내용을 옮기지 않는다")
    with pytest.raises(pr.ProbeError, match="^ValueError$"):
        probes.admin_access()


def test_stall_fires_once_captures_diagnostics_and_resolves(config, monkeypatch):
    probes = FakeProbes()
    probes.instigator_source = _stall_instigators
    sent: list[dict[str, Any]] = []
    monkeypatch.setenv("KTDM_ALERT_WEBHOOK_URL", "https://hooks.invalid/secret-path")
    watchdog = _watchdog(config, probes, sent)

    for moment in ("2026-11-19T17:40:00Z", "2026-11-19T17:50:00Z", "2026-11-19T17:52:00Z", "2026-11-19T18:30:00Z"):
        probes.now = _epoch(moment)
        watchdog.evaluate_once()
    payload = watchdog.status_payload()
    assert [alert["rule"] for alert in payload["alerts"]] == ["location_tick_stall"]
    assert payload["alerts"][0]["since"] == "2026-11-19T17:50:00Z"
    assert probes.captures == ["kortravelweather_dagster.definitions"]  # 정지 경보 한 번에 한 번
    assert [event["event"] for batch in sent for event in batch["events"]] == ["firing"]

    probes.now = _epoch("2026-11-19T20:22:00Z")
    watchdog.evaluate_once()
    payload = watchdog.status_payload()
    assert payload["alerts"] == []
    assert payload["recent_resolved"][0]["rule"] == "location_tick_stall"
    assert [event["event"] for batch in sent for event in batch["events"]] == ["firing", "resolved"]
    assert payload["notifiers"][0]["enabled"] is True
    assert "secret-path" not in json.dumps(payload)


def test_webhook_is_off_by_default_and_hides_url_on_error(config, monkeypatch):
    calls: list[httpx.Request] = []
    transport = httpx.MockTransport(lambda request: calls.append(request) or httpx.Response(204))
    notifier = wd.WebhookNotifier(config.notifiers["webhook"], host="h", transport=transport)
    alert = wd.Alert(wd.Finding("io_pressure", "io", "warning", "t", "d"), since=1.0, last_seen=1.0)
    notifier.send([wd.Transition("firing", alert)])
    assert calls == [] and notifier.state()["enabled"] is False

    monkeypatch.setenv("KTDM_ALERT_WEBHOOK_URL", "https://hooks.invalid/secret-path")

    def broken(request):
        raise httpx.ConnectError("cannot reach https://hooks.invalid/secret-path")

    notifier = wd.WebhookNotifier({**config.notifiers["webhook"], "enabled": True}, host="h",
                                  transport=httpx.MockTransport(broken))
    notifier.send([wd.Transition("firing", alert)])
    assert notifier.last_error == "ConnectError"


def test_storage_outage_keeps_existing_alerts_and_fires_after_two_failures(config):
    probes = FakeProbes()
    probes.instigator_source = _stall_instigators
    watchdog = _watchdog(config, probes)
    probes.now = _epoch("2026-11-19T17:50:00Z")
    watchdog.evaluate_once()
    assert [alert["rule"] for alert in watchdog.status_payload()["alerts"]] == ["location_tick_stall"]

    probes.storage_error = "storage 질의 실패(exit 2): connection refused"
    probes.now += 120
    watchdog.evaluate_once()
    payload = watchdog.status_payload()
    # 측정하지 못한 규칙의 경보는 풀리지 않는다. 한 번의 실패로는 storage 경보를 내지 않는다.
    assert [alert["rule"] for alert in payload["alerts"]] == ["location_tick_stall"]
    checks = {check["rule"]: check["state"] for check in payload["checks"]}
    assert checks["location_tick_stall"] == "unavailable"
    probes.now += 120
    watchdog.evaluate_once()
    rules = sorted(alert["rule"] for alert in watchdog.status_payload()["alerts"])
    assert rules == ["location_tick_stall", "storage_unreachable"]


def test_payload_reports_a_dead_watcher(config):
    probes = FakeProbes()
    watchdog = _watchdog(config, probes)
    probes.now = 1000.0
    watchdog.evaluate_once()
    assert watchdog.status_payload()["summary"]["state"] == "ok"
    probes.now = 1000.0 + 4 * config.interval_seconds
    payload = watchdog.status_payload()
    assert payload["stale"] is True and payload["summary"]["state"] == "unknown"


def test_prometheus_metrics_expose_fds_and_tick_age(config):
    probes = FakeProbes()
    probes.instigator_source = _stall_instigators
    probes.fds = [pr.ContainerFds("pinvi-dagster-code-server-latest", 21, 1024, 60, 4, "grpc", 12,
                                  ("pinvi.etl.definitions",))]
    watchdog = _watchdog(config, probes)
    probes.now = _epoch("2026-11-19T17:50:00Z")
    watchdog.evaluate_once()
    text = watchdog.render_prometheus_metrics()
    assert 'ktdm_dagster_container_open_fds{container="pinvi-dagster-code-server-latest"} 21' in text
    assert 'ktdm_dagster_container_nofile_soft_limit{container="pinvi-dagster-code-server-latest"} 1024' in text
    assert 'ktdm_plane_alerts_firing{rule="location_tick_stall",severity="critical"} 1' in text
    assert "ktdm_dagster_location_tick_age_seconds" in text


# ---------------------------------------------------------------------------
# 진단 수집
# ---------------------------------------------------------------------------


def test_diagnostics_without_py_spy_record_threads_and_logs(tmp_path, monkeypatch):
    proc = tmp_path / "proc"
    task = proc / "21" / "task" / "21"
    task.mkdir(parents=True)
    (proc / "21" / "cmdline").write_bytes(b"python\0-m\0dagster\0api\0grpc")
    (task / "comm").write_text("python\n")
    (task / "stat").write_text("21 (python) S 1 2 3\n")
    (task / "wchan").write_text("futex_wait_queue\n")
    calls: list[list[str]] = []

    def runner(argv, **kwargs):
        calls.append(argv)
        if argv[:2] == ["docker", "ps"]:
            return subprocess.CompletedProcess(argv, 0, "kor-travel-dagster-daemon\nweather-code-server\nother-dagster\n", "")
        if argv[:2] == ["docker", "top"]:
            body = {"kor-travel-dagster-daemon": "20 /usr/local/bin/python3.14 kor-travel-dagster-daemon run\n",
                    "weather-code-server": "21 /opt/venv/bin/python -m dagster api grpc --location-name kortravelweather_dagster.definitions\n",
                    "other-dagster": "22 /opt/venv/bin/python -m dagster api grpc --location-name other.location\n"}[argv[2]]
            return subprocess.CompletedProcess(argv, 0, "PID ARGS\n" + body, "")
        if argv[:2] == ["docker", "logs"]:
            return subprocess.CompletedProcess(argv, 0, "log line\n", "")
        raise AssertionError(f"unexpected command {argv}")

    monkeypatch.setattr(diag.shutil, "which", lambda name: None)
    result = diag.capture_location_stall(
        "kortravelweather_dagster.definitions", tmp_path / "out", runner=runner, proc_root=proc,
        now=dt.datetime(2026, 11, 19, 17, 50, tzinfo=dt.UTC))
    assert result.py_spy == "missing"
    assert result.containers == ["kor-travel-dagster-daemon", "weather-code-server"]
    target = Path(result.directory)
    assert target.name == "20261119T175000Z-kortravelweather_dagster.definitions"
    report = (target / "threads-weather-code-server-21.txt").read_text(encoding="utf-8")
    assert "state=S" in report and "futex_wait_queue" in report
    assert (target / "docker-logs-weather-code-server.txt").read_text() == "log line\n"
    assert json.loads((target / "summary.json").read_text(encoding="utf-8"))["py_spy"] == "missing"
    # 진단은 읽기만 한다 — kill·restart·exec signal 같은 명령은 없다.
    assert all(argv[1] in {"ps", "top", "logs"} for argv in calls)


def test_diagnostics_use_py_spy_dump_when_available(tmp_path, monkeypatch):
    calls: list[list[str]] = []

    def runner(argv, **kwargs):
        calls.append(argv)
        if argv[:2] == ["docker", "ps"]:
            return subprocess.CompletedProcess(argv, 0, "kor-travel-dagster-daemon\n", "")
        if argv[:2] == ["docker", "top"]:
            return subprocess.CompletedProcess(argv, 0, "PID ARGS\n20 /usr/local/bin/python3.14 kor-travel-dagster-daemon run\n", "")
        if argv[1:3] == ["dump", "--pid"]:
            return subprocess.CompletedProcess(argv, 0, "Thread 0x1 (idle): \"SchedulerDaemon\"\n", "")
        return subprocess.CompletedProcess(argv, 0, "", "")

    monkeypatch.setattr(diag.shutil, "which", lambda name: "/usr/bin/py-spy")
    result = diag.capture_location_stall("loc", tmp_path / "out", runner=runner, proc_root=tmp_path)
    assert result.py_spy == "used"
    assert ["/usr/bin/py-spy", "dump", "--pid", "20"] in calls
    assert "SchedulerDaemon" in (Path(result.directory) / "py-spy-kor-travel-dagster-daemon-20.txt").read_text()


def test_location_names_and_process_kind():
    assert pr.location_names("dagster code-server start -h 127.0.0.1 -p 1 -m a.b --location-name x-y") == ["a.b", "x-y"]
    assert pr.process_kind("python -m dagster api grpc --lazy-load-user-code") == "grpc"
    assert pr.process_kind("python /usr/local/bin/kor-travel-dagster-daemon run") == "daemon"



# ---------------------------------------------------------------------------
# fd 누수 진단(경보 때 grpc 프로세스의 fd 내역·스레드 수·패키지 버전)
# ---------------------------------------------------------------------------


def test_fd_alert_captures_inventory_once_per_severity(config):
    probes = FakeProbes()
    watchdog = _watchdog(config, probes)
    container = "pinvi-dagster-code-server-latest"
    for now, fds in ((1000.0, 600), (1120.0, 610), (1240.0, 900), (1360.0, 905)):
        probes.now = now
        probes.fds = [pr.ContainerFds(container, fds, 1024, fds + 40, 4, "grpc", 12, ("pinvi.etl.definitions",))]
        watchdog.evaluate_once()
    # 주의(50%)에서 한 번, 위험(80%)으로 올라갈 때 한 번 — 같은 경보 key라도 두 시점을 남긴다.
    assert probes.captures == [f"fd:{container}:warning", f"fd:{container}:critical"]
    assert [item["directory"] for item in watchdog.status_payload()["diagnostics"]] == ["/y", "/y"]


TCP_TABLE = (
    "  sl  local_address rem_address   st tx_queue rx_queue tr tm->when retrnsmt   uid  timeout inode\n"
    "   0: 0100007F:2EE3 0100007F:2AF8 08 00000000:00000000 00:00000000 00000000 0 0 1001 1\n"
    "   1: 0100007F:2EE4 0100007F:2AF8 01 00000000:00000000 00:00000000 00000000 0 0 1002 1\n"
)
UNIX_TABLE = (
    "Num RefCount Protocol Flags Type St Inode Path\n"
    "0000: 00000002 00000000 00010000 0001 03 2001 /tmp/tmpabc\n"
)


def test_fd_inventory_groups_sockets_by_remote_and_state(tmp_path):
    proc = tmp_path / "proc"
    fd_dir = proc / "77" / "fd"
    fd_dir.mkdir(parents=True)
    targets = ["socket:[1001]", "socket:[1001]", "socket:[1002]", "socket:[2001]", "socket:[9999]",
               "pipe:[5]", "anon_inode:[eventpoll]", "/opt/dagster/state/compute_logs/x.out", "/dev/null"]
    for index, target in enumerate(targets):
        (fd_dir / str(index)).symlink_to(target)
    net = proc / "77" / "net"
    net.mkdir()
    (net / "tcp").write_text(TCP_TABLE)
    (net / "unix").write_text(UNIX_TABLE)
    (proc / "77" / "status").write_text("Name:\tpython\nThreads:\t23\n")
    (proc / "77" / "limits").write_text("Max open files            1024                 524288               files\n")
    inventory = diag.fd_inventory(77, proc)
    assert inventory["threads"] == "23"
    assert inventory["open_fds"] == 9
    assert inventory["kinds"]["socket"] == 5
    assert inventory["sockets"]["tcp CLOSE_WAIT 127.0.0.1:12003 -> 127.0.0.1:11000"] == 2
    assert inventory["sockets"]["unix CONNECTED /tmp/tmpabc -> -"] == 1
    assert inventory["unresolved_sockets"] == 1
    assert inventory["files"]["/opt/dagster/state/compute_logs/x.out"] == 1
    assert inventory["limits"].startswith("Max open files")


TOP_OUTPUT = (
    "PID ARGS\n"
    "11 /usr/local/bin/python /usr/local/bin/dagster code-server start -m pinvi.etl.definitions\n"
    "12 /usr/local/bin/python -m dagster api grpc --location-name pinvi.etl.definitions\n"
)


def test_fd_capture_targets_grpc_process_and_records_packages(tmp_path):
    proc = tmp_path / "proc"
    for pid in (11, 12):
        (proc / str(pid) / "fd").mkdir(parents=True)
        (proc / str(pid) / "fd" / "0").symlink_to("pipe:[1]")
        (proc / str(pid) / "status").write_text("Threads:\t5\n")
    calls: list[list[str]] = []

    def runner(argv, **kwargs):
        calls.append(argv)
        if argv[:2] == ["docker", "top"]:
            return subprocess.CompletedProcess(argv, 0, TOP_OUTPUT, "")
        if argv[:2] == ["docker", "exec"]:
            return subprocess.CompletedProcess(
                argv, 0, '{"python": "3.12.14", "grpcio": "1.84.0", "dagster": "1.13.24"}\n', "")
        raise AssertionError(argv)

    result = diag.capture_fd_usage("pinvi-code-server", tmp_path / "out", runner=runner, proc_root=proc,
                                   now=dt.datetime(2026, 11, 14, 0, 0, tzinfo=dt.UTC))
    target = Path(result.directory)
    assert target.name == "20261114T000000Z-fd-pinvi-code-server"
    assert [path.name for path in sorted(target.glob("fd-*.txt"))] == ["fd-pinvi-code-server-12.txt"]
    report = (target / "fd-pinvi-code-server-12.txt").read_text(encoding="utf-8")
    assert "threads 5, open fds 1" in report and "grpcio 1.84.0" in report
    # 대상 프로세스와 같은 인터프리터로 새 프로세스 하나를 띄워 버전만 읽는다 — signal·restart 없음.
    assert calls[1][:4] == ["docker", "exec", "pinvi-code-server", "/usr/local/bin/python"]
    assert all(argv[1] in {"top", "exec"} for argv in calls)


# ---------------------------------------------------------------------------
# 공항 통계 사전집계 갱신 — odroid transport 공항 수집 run(11-24) 위 시나리오 태그
# ---------------------------------------------------------------------------

_AIRPORT = "airport_analytics_runs_20261124.json"
#: 시나리오: run 순번(오래된 것부터) → (태그, status). 나머지는 실물 그대로(SUCCESS, 태그 없음 = 정상).
#: 20 한 번 튄 delayed → 21 정상(오탐 억제 확인), 24~25 delayed(주의 발화), 26 stale(아직 주의),
#: 27 태그 없는 FAILURE(건너뜀), 28 stale(위험으로 오름), 29 missing(위험 유지), 30 정상(해소).
_SCENARIO: dict[int, tuple[str | None, str]] = {
    20: ("delayed", "SUCCESS"), 24: ("delayed", "SUCCESS"), 25: ("delayed", "SUCCESS"),
    26: ("stale", "SUCCESS"), 27: (None, "FAILURE"), 28: ("stale", "SUCCESS"), 29: ("missing", "SUCCESS"),
}


def _airport_runs(now: float, scenario: dict[int, tuple[str | None, str]] | None = None) -> list[pr.TaggedRun]:
    """그 시각까지 끝난 run만, 최신 10개(운영 질의의 limit = 연속 2 + 여유 8과 같다)."""

    rows = _fixture(_AIRPORT)["runs"]
    result = []
    for index, row in enumerate(rows):
        if row["updated"] > now:
            continue
        tag, status = (scenario or {}).get(index, (None, row["status"]))
        result.append(pr.TaggedRun(record=pr.run_from_row({**row, "status": status}), tag=tag))
    return sorted(result, key=lambda item: item.record.created, reverse=True)[:10]


def _airport_moment(index: int) -> float:
    return _fixture(_AIRPORT)["runs"][index]["updated"] + 1


def test_airport_fixture_is_the_real_cadence():
    data = _fixture(_AIRPORT)
    runs = data["runs"]
    assert (data["location"], data["job"]) == ("kor-travel-transport", "realtime_collection_job")
    assert len(runs) == 40 and all(run["location"] == "kor-travel-transport" for run in runs)
    gaps = [later["created"] - earlier["created"] for earlier, later in zip(runs, runs[1:], strict=False)]
    assert 290 <= min(gaps) and max(gaps) <= 960  # 5분 cron, coalescing으로 5~15분 간격


def test_repository_config_carries_the_analytics_refresh_rule(config):
    rule = config.rule("analytics_refresh_lag")
    assert rule["enabled"] is True
    assert (rule["location"], rule["job"], rule["tag_key"]) == (
        "kor-travel-transport", "realtime_collection_job", "kortravel/analytics-refresh")
    # 소유자 결정: delayed=주의, stale·missing=위험, 연속 N회로 오탐 억제.
    assert rule["warning_values"] == ["delayed"] and sorted(rule["critical_values"]) == ["missing", "stale"]
    assert rule["consecutive_runs"] >= 2
    assert wd.RULE_LABELS["analytics_refresh_lag"] == "공항 통계 사전집계 갱신"


@pytest.mark.parametrize(("key", "value", "message"), [
    ("critical_values", ["stale", "delayed"], "겹칩니다"),
    ("warning_values", [], "문자열 목록"),
    ("job", " ", "비울 수 없습니다"),
    ("consecutive_runs", 0, "1~"),
    ("consecutive_runs", 23, "1~"),
    ("ok_values", ["ok", "delayed"], "겹칩니다"),
    ("active_hours", 0, "0보다"),
    ("warning_values", "delayed", "형식"),
])
def test_analytics_refresh_config_is_validated(config, key, value, message):
    document = json.loads(json.dumps({
        "version": 1, "interval_seconds": 120, "schedule_overrides": [], "stopped_schedules": [], "storage": dict(config.storage),
        "rules": {name: dict(item) for name, item in config.rules.items()},
        "diagnostics": dict(config.diagnostics), "notifiers": {name: dict(item) for name, item in config.notifiers.items()}, "auto_restart": dict(config.auto_restart),
    }))
    document["rules"]["analytics_refresh_lag"][key] = value
    with pytest.raises(wd.ConfigError, match=message):
        wd.parse_config(document)


def test_analytics_refresh_needs_consecutive_runs_and_takes_the_lowest_severity(config):
    rule = config.rule("analytics_refresh_lag")
    assert rule["consecutive_runs"] == 2  # 아래 기대값은 기본 2회 기준

    def judge(index: int) -> list[wd.Finding]:
        now = _airport_moment(index)
        return wd.evaluate_analytics_refresh(_airport_runs(now, _SCENARIO), now, rule)

    assert judge(19) == []  # 태그 없음 = 정상
    assert judge(20) == []  # 한 번 튄 delayed는 내지 않는다
    assert judge(21) == []  # 태그 없는 SUCCESS가 연속을 끊는다
    assert judge(24) == []
    [warning] = judge(25)
    assert warning.severity == "warning" and warning.subject == "kor-travel-transport/realtime_collection_job"
    assert warning.evidence["statuses"] == ["delayed", "delayed"]
    assert "갱신 지연" in warning.title and "SUCCESS일 수 있습니다" in warning.detail
    # stale 한 번으로는 위험이 아니다 — 최근 2회 중 낮은 쪽(delayed).
    [mixed] = judge(26)
    assert mixed.severity == "warning" and mixed.evidence["latest_status"] == "stale"
    # 태그 없는 FAILURE run은 판정 자료가 아니라 건너뛴다(연속을 끊지도, 늘리지도 않는다).
    [skipped] = judge(27)
    assert skipped.evidence["streak"] == 3 and skipped.severity == "warning"
    [critical] = judge(28)
    assert critical.severity == "critical" and critical.evidence["statuses"][:2] == ["stale", "stale"]
    [missing] = judge(29)
    assert missing.severity == "critical" and "사전집계 없음" in missing.title
    assert judge(30) == []


def test_analytics_refresh_ignores_old_runs_and_other_locations(config):
    rule = config.rule("analytics_refresh_lag")
    # n150: 공항 job은 10-14 odroid로 옮긴 뒤 없다 — 옛 run만 남았다(2026-11-24 실측 3,268건, 마지막 10-14).
    old = [pr.TaggedRun(pr.RunRecord("old", "realtime_collection_job", "kor-travel-transport", None, "SUCCESS",
                                     _epoch("2026-10-14T21:10:00Z"), _epoch("2026-10-14T21:14:00Z"), False),
                        "stale")] * 3
    now = _epoch("2026-11-24T08:00:00Z")
    assert wd.relevant_analytics_runs(old, now, rule) == []
    assert wd.evaluate_analytics_refresh(old, now, rule) == []
    # 다른 location의 같은 이름 job은 보지 않는다.
    other = [pr.TaggedRun(pr.RunRecord(f"o{i}", "realtime_collection_job", "elsewhere", None, "SUCCESS",
                                       now - 600 * (i + 1), now - 600 * i - 60, False), "stale") for i in range(3)]
    assert wd.evaluate_analytics_refresh(other, now, rule) == []


def test_watchdog_escalates_resolves_and_marks_n150_not_applicable(config):
    probes = FakeProbes()
    probes.tagged_source = lambda now: _airport_runs(now, _SCENARIO)
    watchdog = _watchdog(config, probes)

    def step(index: int) -> dict[str, Any]:
        probes.now = _airport_moment(index)
        watchdog.evaluate_once()
        return watchdog.status_payload()

    payload = step(21)
    checks = {check["rule"]: check for check in payload["checks"]}
    assert checks["analytics_refresh_lag"]["state"] == "ok"
    assert "SUCCESS 정상(태그 없음)" in checks["analytics_refresh_lag"]["detail"]
    assert payload["alerts"] == []
    assert probes.tagged_calls[-1] == ("kor-travel-transport", "realtime_collection_job",
                                       "kortravel/analytics-refresh", probes.now - 2 * 3600,
                                       2 + wd._ANALYTICS_RUN_MARGIN)

    payload = step(25)
    [alert] = payload["alerts"]
    assert alert["rule"] == "analytics_refresh_lag" and alert["severity"] == "warning"
    assert alert["rule_label"] == "공항 통계 사전집계 갱신"
    since = alert["since"]
    # 같은 경보 key가 위험으로 오른다(새 경보가 아니다 — since는 그대로).
    [alert] = step(28)["alerts"]
    assert alert["severity"] == "critical" and alert["since"] == since
    assert step(30)["alerts"] == []
    assert watchdog.status_payload()["recent_resolved"][0]["rule"] == "analytics_refresh_lag"

    # n150: 최근 run이 없다 → 해당 없음(경보 없음).
    probes.tagged_source = lambda now: []
    payload = step(39)
    checks = {check["rule"]: check for check in payload["checks"]}
    assert checks["analytics_refresh_lag"]["state"] == "not_applicable"
    assert "kor-travel-transport/realtime_collection_job run이 없습니다" in checks["analytics_refresh_lag"]["detail"]
    assert payload["alerts"] == []


def test_analytics_query_failure_only_blinds_that_rule_and_keeps_its_alert(config):
    probes = FakeProbes()
    probes.tagged_source = lambda now: _airport_runs(now, _SCENARIO)
    watchdog = _watchdog(config, probes)
    probes.now = _airport_moment(28)
    watchdog.evaluate_once()
    assert [alert["rule"] for alert in watchdog.status_payload()["alerts"]] == ["analytics_refresh_lag"]

    probes.tagged_error = "storage 질의 실패(exit 3): canceling statement due to statement timeout"
    probes.now += 120
    watchdog.evaluate_once()
    payload = watchdog.status_payload()
    checks = {check["rule"]: check["state"] for check in payload["checks"]}
    assert checks["analytics_refresh_lag"] == "unavailable"
    assert checks["storage_unreachable"] == "ok" and checks["location_tick_stall"] == "ok"
    # 측정하지 못한 규칙의 경보는 풀리지 않는다.
    assert [alert["rule"] for alert in payload["alerts"]] == ["analytics_refresh_lag"]


def test_tagged_job_runs_query_is_read_only_and_filters_location(monkeypatch):
    monkeypatch.setattr(pr.standalone_backup, "_discover_admin_role", lambda container: "shared_admin")
    monkeypatch.setattr(pr.standalone_backup, "_discover_port", lambda container: 11000)
    seen: dict[str, Any] = {}
    reply = json.dumps([
        {"run_id": "a", "job": "realtime_collection_job", "status": "SUCCESS", "created": 2.0, "updated": 3.0,
         "never_started": False, "location": "kor-travel-transport", "schedule": "s", "tag_value": "stale"},
        {"run_id": "b", "job": "realtime_collection_job", "status": "SUCCESS", "created": 1.0, "updated": 1.5,
         "never_started": False, "location": "kor-travel-transport", "schedule": "s", "tag_value": None,
         "retry_of": "p"},
        {"run_id": "c", "job": "realtime_collection_job", "status": "SUCCESS", "created": 0.5, "updated": 0.7,
         "never_started": False, "location": "elsewhere", "schedule": None, "tag_value": "stale"},
    ])

    def runner(argv, **kwargs):
        seen["argv"], seen["input"] = argv, kwargs["input"]
        return subprocess.CompletedProcess(argv, 0, reply + "\n", "")

    client = runner_client(pr, runner)
    runs = client.tagged_job_runs("kor-travel-transport", "realtime_collection_job",
                                  "kortravel/analytics-refresh", since=100.25, limit=10)
    assert [(item.record.run_id, item.tag, item.retry_of) for item in runs] == [("a", "stale", None), ("b", None, "p")]
    assert "\\set since '100.250'\n" in seen["input"]
    assert "'dagster/parent_run_id', 'kortravelcommon/infra_retry_parent'" in seen["input"]
    assert "\nBEGIN READ ONLY;\n" in seen["input"]
    assert "t.key = :'tag_key'" in seen["input"] and "r.pipeline_name = :'job'" in seen["input"]
    for expected in ("location=kor-travel-transport", "job=realtime_collection_job",
                     "tag_key=kortravel/analytics-refresh", "limit=10"):
        name, _, value = expected.partition("=")
        assert f"\\set {name} '{value}'\n" in seen["input"]
    assert not any("password" in part.lower() for part in seen["argv"])


def _tagged(run_id: str, at: float, tag: str | None, status: str = "SUCCESS", retry_of: str | None = None) -> pr.TaggedRun:
    record = pr.RunRecord(run_id, "realtime_collection_job", "kor-travel-transport", None, status, at - 300, at, False)
    return pr.TaggedRun(record=record, tag=tag, retry_of=retry_of)


def test_retry_child_inheriting_the_parent_tag_is_not_a_second_judgement(config):
    # 재시도 run은 부모의 `kortravel/analytics-refresh`를 물려받는다(Common 재실행이 dagster/ 밖 태그를 복사).
    # 부모 한 번의 stale + 물려받은 자식 stale을 연속 2회로 세면 거짓 위험이다.
    rule = config.rule("analytics_refresh_lag")
    now = _epoch("2026-11-24T08:00:00Z")
    runs = [_tagged("child", now - 60, "stale", retry_of="parent"),
            _tagged("parent", now - 600, "stale", status="FAILURE"),
            _tagged("before", now - 1200, None)]
    judgement = wd.judge_analytics_refresh(runs, now, rule)
    assert judgement.state == "ok" and judgement.findings == ()
    assert "경보 태그 1회" in judgement.detail and "건너뜀" in judgement.detail
    # ok_values 태그(transport가 정상 판정도 남길 때)는 연속을 끊는다. 모르는 값은 건너뛴다.
    assert wd.judge_analytics_refresh(
        [_tagged("a", now - 60, "stale"), _tagged("b", now - 600, "ok"), _tagged("c", now - 1200, "stale")],
        now, rule).state == "ok"
    assert wd.judge_analytics_refresh(
        [_tagged("a", now - 60, "stale"), _tagged("b", now - 600, "check_error"), _tagged("c", now - 1200, "stale")],
        now, rule).state == "firing"


def test_failures_after_an_alert_keep_it_instead_of_resolving(config):
    # 지연 중 공항 run이 계속 실패하면(태그 없음) 판정 자료가 없다 — "해소"가 아니라 판정 보류로 경보를 유지한다.
    probes = FakeProbes()
    base = _epoch("2026-11-24T08:00:00Z")
    probes.tagged_source = lambda now: [_tagged("s2", base - 60, "stale"), _tagged("s1", base - 600, "stale")]
    watchdog = _watchdog(config, probes)
    probes.now = base
    watchdog.evaluate_once()
    assert [alert["severity"] for alert in watchdog.status_payload()["alerts"]] == ["critical"]

    failures = [_tagged(f"f{i}", base + 3 * 3600 - 600 * i, None, status="FAILURE") for i in range(10)]
    probes.tagged_source = lambda now: failures
    probes.now = base + 3 * 3600
    watchdog.evaluate_once()
    payload = watchdog.status_payload()
    assert [alert["rule"] for alert in payload["alerts"]] == ["analytics_refresh_lag"]
    check = {item["rule"]: item for item in payload["checks"]}["analytics_refresh_lag"]
    assert check["state"] == "unavailable" and "판정 보류" in check["detail"]


def test_watchdog_uses_the_fuel_overrides_after_a_restart(config):
    """설정의 지정이 실제 평가까지 닿는다: 실패 8건과 창 안의 성공이면 조용하고, 9건째에 연속 실패만 알린다."""

    now = _epoch("2026-12-23T08:30:00Z")
    probes = FakeProbes()
    probes.now = now
    probes.instigator_source = lambda now: [_schedule(_FUEL[1], _FUEL_AFTER, last_tick=now)]
    ages = [600.0 * index for index in range(1, 10)]
    for count, expected in ((8, []), (9, [("consecutive_failures", "warning")])):
        failures = _fuel_runs(ages[-count:], now)
        success = _fuel_runs([20 * 3600.0], now, "SUCCESS")
        probes.run_source = lambda since, now, runs=failures: runs
        asked: list[tuple[str, str]] = []

        def history(schedules, runs=(*failures, *success), asked=asked):
            asked.extend(schedules)
            return {_FUEL: pr.ScheduleHistory(runs, 0.0)}

        probes.schedule_source = history
        watchdog = _watchdog(config, probes)
        watchdog.evaluate_once()
        fuel = [(alert["rule"], alert["severity"]) for alert in watchdog.status_payload()["alerts"]
                if alert["subject"].startswith("kor-travel-transport/fuel")]
        assert asked == [_FUEL] and fuel == expected


def test_watchdog_reports_an_amenity_round_that_fails_every_day(config):
    """7월 2~8일이 모두 실패하면 둘째 날부터 알린다. 하루 한 번이라 48시간 feed에는 두 건까지만 남는다."""

    success = _epoch("2027-01-07T19:20:00Z")
    july = [_epoch(f"2027-07-{day:02d}T19:20:00Z") for day in range(1, 8)]  # 7월 2~8일 04:20 KST
    values = {"job": "rail_amenity_collection_job", "schedule": _AMENITY[1]}
    probes = FakeProbes()

    def runs(now: float) -> list[pr.RunRecord]:
        failed = [dataclasses.replace(run, run_id=f"f{run.created}")
                  for run in _fuel_runs([now - at for at in july if at <= now], now, **values)]
        return failed + _fuel_runs([now - success], now, "SUCCESS", **values)

    probes.run_source = lambda since, now: [run for run in runs(now) if run.updated >= since]
    probes.schedule_source = lambda schedules: {key: pr.ScheduleHistory(tuple(runs(probes.now)), 0.0) for key in schedules}
    probes.instigator_source = lambda now: [
        _schedule(_AMENITY[1], _AMENITY_CRON, last_tick=max(at for at in (success, *july) if at <= now))]
    watchdog = _watchdog(config, probes)
    seen = []
    probes.now = july[0] - 3600
    while probes.now < july[-1] + 3600:
        watchdog.evaluate_once()
        fired = [alert["rule"] for alert in watchdog.status_payload()["alerts"] if "amenity" in alert["subject"]]
        seen.append((probes.now, fired))
        probes.now += 3600
    assert all(fired == [] for at, fired in seen if at < july[1])
    assert all(fired == ["consecutive_failures"] for at, fired in seen if at >= july[1])


def test_watchdog_reports_an_unused_override_only_after_watching_for_the_window(config):
    base = _epoch("2026-11-24T08:00:00Z")
    probes = FakeProbes()
    watchdog = _watchdog(config, probes)

    def rules_at(seconds: float, *rows: pr.Instigator) -> list[tuple[str, str]]:
        probes.now = base + seconds
        probes.instigator_source = lambda now: list(rows)
        watchdog.evaluate_once()
        return [(alert["rule"], alert["severity"]) for alert in watchdog.status_payload()["alerts"]
                if alert["rule"] == "schedule_override_unused"]

    def renamed(seconds: float) -> pr.Instigator:
        return _schedule("renamed", "*/5 * * * *", last_tick=base + seconds)

    unused = [("schedule_override_unused", "warning")]
    assert rules_at(0, renamed(0)) == []
    assert rules_at(_FUEL_WINDOW, renamed(_FUEL_WINDOW)) == []
    later = _FUEL_WINDOW + 120
    assert rules_at(later, renamed(later)) == unused
    assert rules_at(later + 600, renamed(later + 600), _schedule(_FUEL[1], _FUEL_AFTER, last_tick=base + later)) == []
    # location이 멈췄다가 새로 돌기 시작하면 다시 처음부터 센다.
    gone = later + 3 * 86400
    assert rules_at(gone, renamed(0)) == []
    assert rules_at(gone + 600, renamed(gone + 600)) == []


def test_missing_runs_resolve_on_a_plane_without_the_location_but_not_where_it_is_active(config):
    base = _epoch("2026-11-24T08:00:00Z")
    stale = [_tagged("s2", base - 60, "stale"), _tagged("s1", base - 600, "stale")]
    active_transport = [pr.Instigator("sel", "SCHEDULE", "RUNNING", "realtime_collection_job_schedule",
                                      "kor-travel-transport", "*/5 * * * *", None, base),
                        _schedule(_FUEL[1], _FUEL_BEFORE, last_tick=base)]

    for instigators, expected_state, alerts_after in (
        ([], "not_applicable", []),  # n150 — transport location이 없다: 남은 경보는 풀린다.
        (active_transport, "unavailable", ["analytics_refresh_lag"]),  # job 이름 변경·job만 정지: 조용히 "해당 없음"이 되지 않는다.
    ):
        probes = FakeProbes()
        probes.tagged_source = lambda now: stale
        watchdog = _watchdog(config, probes)
        probes.now = base
        watchdog.evaluate_once()
        assert len(watchdog.status_payload()["alerts"]) == 1
        probes.tagged_source = lambda now: []
        probes.instigator_source = lambda now, items=instigators: items
        probes.now = base + 600
        watchdog.evaluate_once()
        payload = watchdog.status_payload()
        assert {item["rule"]: item for item in payload["checks"]}["analytics_refresh_lag"]["state"] == expected_state
        assert [alert["rule"] for alert in payload["alerts"]] == alerts_after


def test_escalation_from_warning_to_critical_is_announced_once(config, monkeypatch):
    probes = FakeProbes()
    probes.tagged_source = lambda now: _airport_runs(now, _SCENARIO)
    sent: list[dict[str, Any]] = []
    monkeypatch.setenv("KTDM_ALERT_WEBHOOK_URL", "https://hooks.invalid/secret-path")
    watchdog = _watchdog(config, probes, sent)
    for index in (25, 26, 27, 28, 29, 30):
        probes.now = _airport_moment(index)
        watchdog.evaluate_once()
    events = [(event["event"], event["severity"]) for batch in sent for event in batch["events"]]
    assert events == [("firing", "warning"), ("escalated", "critical"), ("resolved", "critical")]


# ---------------------------------------------------------------------------
# 공용 Dagster role 연결 수(소유자 결정 2026-11-25 — 한도 60, 80% 주의·95% 위험, 연속 조건)
# ---------------------------------------------------------------------------


def test_repository_config_carries_the_role_connection_rule(config):
    rule = config.rule("dagster_role_connections")
    assert rule["enabled"] is True
    assert (rule["warning_ratio"], rule["critical_ratio"]) == (0.8, 0.95)
    assert rule["for_evaluations"] >= 2  # 연속 조건 — 한 번 튄 값으로 울리지 않는다


@pytest.mark.parametrize(("key", "value", "message"), [
    ("warning_ratio", 0.96, "warning_ratio ≤ critical_ratio"),
    ("critical_ratio", 1.5, "critical_ratio ≤ 1"),
    ("warning_ratio", 0, "0 < warning_ratio"),
    ("for_evaluations", 0, "for_evaluations"),
])
def test_role_connection_config_is_validated(key, value, message):
    document = yaml.safe_load((REPO_ROOT / "config" / "plane-watchdog.yml").read_text(encoding="utf-8"))
    document["rules"]["dagster_role_connections"][key] = value
    with pytest.raises(wd.ConfigError, match=message):
        wd.parse_config(document)


def test_role_connections_need_consecutive_samples_and_take_the_lowest_severity(config):
    rule = config.rule("dagster_role_connections")  # 0.8·0.95·3회

    def judge(*values: int) -> list[wd.Finding]:
        return wd.evaluate_role_connections([_role(value) for value in values], rule)

    # 한도 60: 48 = 80%, 57 = 95%.
    assert judge(47, 47, 47) == []
    assert judge(48, 48) == []  # 아직 두 번
    assert judge(60, 10, 60) == []  # 중간에 내려갔다 — 연속이 아니다
    [warning] = judge(48, 50, 52)
    assert (warning.severity, warning.subject) == ("warning", "kor_travel_dagster_shared_app")
    assert "52/60(87%)" in warning.title and "최근 3회 평가 연속 80% 이상" in warning.title
    assert "too many connections for role" in warning.detail and "instance 전체 client 연결 75/97" in warning.detail
    assert warning.evidence["recent_ratios"] == [0.8, 0.833, 0.867]
    # 위험은 최근 세 번 모두 95% 이상일 때만 — 한 번 튄 60/60은 주의에 머문다.
    assert judge(50, 50, 60)[0].severity == "warning"
    assert judge(57, 58, 60)[0].severity == "critical"
    # 한도 없음(-1)이면 instance 비-superuser 자리(97)를 분모로 쓴다.
    [finding] = wd.evaluate_role_connections([_role(93, limit=-1)] * 3, rule)
    assert finding.severity == "critical" and "93/97" in finding.title and "한도 없음" in finding.detail


def _role_check(watchdog: wd.PlaneWatchdog) -> dict[str, Any]:
    return {check["rule"]: check for check in watchdog.status_payload()["checks"]}["dagster_role_connections"]


def _severities(watchdog: wd.PlaneWatchdog) -> list[str]:
    return [alert["severity"] for alert in watchdog.status_payload()["alerts"]]


def _events(sent: list[dict[str, Any]]) -> list[tuple[str, str]]:
    return [(event["event"], event["severity"]) for batch in sent for event in batch["events"]]


def test_role_connection_alert_fires_escalates_and_resolves_only_after_three_evaluations(config, monkeypatch):
    probes = FakeProbes()
    probes.role_limit = 60
    sent: list[dict[str, Any]] = []
    monkeypatch.setenv("KTDM_ALERT_WEBHOOK_URL", "https://hooks.invalid/secret-path")
    watchdog = _watchdog(config, probes, sent)
    probes.role_connections_value = [50, 52, 55, 57, 58, 59, 20, 20, 20]

    def step() -> dict[str, Any]:
        probes.now += 120
        watchdog.evaluate_once()
        return _role_check(watchdog)

    first = step()
    assert first["state"] == "ok" and "50/60(83%)" in first["detail"] and "주의선 넘음 1/3회 연속" in first["detail"]
    assert "instance 73/97" in first["detail"]
    assert step()["state"] == "ok"
    assert step()["state"] == "firing"  # 세 번째 연속 관측에서 주의
    assert _severities(watchdog) == ["warning"]
    step()
    step()  # 57·58 — 최근 셋(55·57·58) 중 가장 낮은 55는 아직 95% 밑
    assert _severities(watchdog) == ["warning"]
    step()  # 57·58·59 → 위험
    assert _severities(watchdog) == ["critical"]
    # 해소에도 같은 연속 조건 — 주의선 밑 한두 번으로는 풀리지 않는다.
    held = step()
    assert held["state"] == "firing" and "해소 대기(주의선 밑 1/3회 연속)" in held["detail"]
    assert _severities(watchdog) == ["critical"]
    step()
    resolved = step()
    assert resolved["state"] == "ok" and _severities(watchdog) == []
    assert _events(sent) == [("firing", "warning"), ("escalated", "critical"), ("resolved", "critical")]


def test_role_connection_alert_does_not_flap_around_the_warning_line(config, monkeypatch):
    probes = FakeProbes()
    probes.role_limit = 60
    sent: list[dict[str, Any]] = []
    monkeypatch.setenv("KTDM_ALERT_WEBHOOK_URL", "https://hooks.invalid/secret-path")
    watchdog = _watchdog(config, probes, sent)
    probes.role_connections_value = [50, 50, 50, 45, 50, 45, 50, 45]  # 50 = 83%, 45 = 75%
    for _ in range(8):
        probes.now += 120
        watchdog.evaluate_once()
    assert _severities(watchdog) == ["warning"]
    assert _events(sent) == [("firing", "warning")]


def test_role_connection_probe_failure_or_restart_does_not_resolve_a_high_alert(config, monkeypatch):
    """측정 실패 뒤 다시 모으는 동안·Manager 재시작 직후 높은 값이 "정상"으로 읽혀 해소가 나가지 않는다(적대 리뷰 H1)."""

    probes = FakeProbes()
    probes.role_limit = 60
    sent: list[dict[str, Any]] = []
    monkeypatch.setenv("KTDM_ALERT_WEBHOOK_URL", "https://hooks.invalid/secret-path")
    watchdog = _watchdog(config, probes, sent)
    probes.role_connections_value = [58, 58, 58]
    for _ in range(3):
        probes.now += 120
        watchdog.evaluate_once()
    assert _severities(watchdog) == ["critical"]

    probes.role_error = "storage 질의 실패(exit 2): connection refused"
    probes.now += 120
    watchdog.evaluate_once()
    assert _role_check(watchdog)["state"] == "unavailable"
    assert _severities(watchdog) == ["critical"]  # 측정 실패로 풀리지 않는다

    # 돌아온 높은 관측 둘 — 연속은 처음부터 다시 세지만 경보는 그대로다(판정 대기).
    probes.role_error = None
    probes.role_connections_value = [58, 58, 58]
    for expected in (1, 2):
        probes.now += 120
        watchdog.evaluate_once()
        check = _role_check(watchdog)
        assert check["state"] == "firing" and f"판정 대기(관측 {expected}/3회)" in check["detail"]
        assert _severities(watchdog) == ["critical"]
    probes.now += 120
    watchdog.evaluate_once()
    assert _severities(watchdog) == ["critical"]
    assert _events(sent) == [("firing", "critical")]  # 해소·재발화가 없다

    # storage 질의가 실패한 평가에서는 같은 PG에 role 질의를 더 얹지 않는다.
    calls: list[int] = []
    original = probes.role_connections
    probes.role_connections = lambda: calls.append(1) or original()  # type: ignore[method-assign]
    probes.storage_error = "storage 질의 실패(exit 2): connection refused"
    probes.now += 120
    watchdog.evaluate_once()
    assert calls == [] and "storage에 닿지 못해" in _role_check(watchdog)["detail"]

    # 재시작(새 감시자) 직후 높은 값 — 첫 관측들은 "관측"이 아니므로 해소를 보내지 않는다.
    restarted_sent: list[dict[str, Any]] = []
    fresh = FakeProbes()
    fresh.role_limit = 60
    fresh.role_connections_value = [58, 58]
    restarted = _watchdog(config, fresh, restarted_sent)
    for _ in range(2):
        fresh.now += 120
        restarted.evaluate_once()
    assert _events(restarted_sent) == []
    assert "주의선 넘음 2/3회 연속" in _role_check(restarted)["detail"]


def test_a_zero_role_limit_is_critical_at_once(config):
    rule = config.rule("dagster_role_connections")
    [finding] = wd.evaluate_role_connections([_role(0, limit=0)], rule)
    assert finding.severity == "critical" and "새 접속이 모두 거절" in finding.title
    probes = FakeProbes()
    probes.role_limit = 0
    watchdog = _watchdog(config, probes)
    watchdog.evaluate_once()
    assert _severities(watchdog) == ["critical"]
    assert "ktdm_dagster_role_connection_ratio" not in watchdog.render_prometheus_metrics()


def test_role_connections_are_not_applicable_without_a_plane_and_forget_old_samples(config):
    probes = FakeProbes()
    watchdog = _watchdog(config, probes)
    watchdog.evaluate_once()
    assert "ktdm_dagster_role_connections" in watchdog.render_prometheus_metrics()
    probes.plane_expected = lambda: False  # type: ignore[method-assign]
    watchdog.evaluate_once()
    assert _role_check(watchdog)["state"] == "not_applicable"
    assert "ktdm_dagster_role_connections" not in watchdog.render_prometheus_metrics()
    assert len(watchdog._role_samples) == 0


def test_a_disabled_role_connection_rule_does_not_query(config):
    document = yaml.safe_load((REPO_ROOT / "config" / "plane-watchdog.yml").read_text(encoding="utf-8"))
    document["rules"]["dagster_role_connections"]["enabled"] = False
    probes = FakeProbes()
    probes.role_error = "불리면 안 된다"
    watchdog = _watchdog(wd.parse_config(document), probes)
    watchdog.evaluate_once()
    assert _role_check(watchdog)["state"] == "disabled"


def test_prometheus_metrics_expose_the_role_connections(config):
    probes = FakeProbes()
    probes.role_connections_value = [13]
    watchdog = _watchdog(config, probes)
    watchdog.evaluate_once()
    text = watchdog.render_prometheus_metrics()
    assert 'ktdm_dagster_role_connections{role="kor_travel_dagster_shared_app"} 13' in text
    assert 'ktdm_dagster_role_connection_limit{role="kor_travel_dagster_shared_app"} 45' in text
    assert 'ktdm_dagster_role_connection_ratio{role="kor_travel_dagster_shared_app"} 0.2889' in text
    assert "ktdm_shared_postgres_client_connections 36" in text
    assert "ktdm_shared_postgres_connection_capacity 97" in text
    # 측정이 실패하면 옛 값을 내지 않는다.
    probes.role_error = "storage 질의 실패"
    watchdog.evaluate_once()
    assert "ktdm_dagster_role_connections" not in watchdog.render_prometheus_metrics()


_ROLE_ROW = {"role": "kor_travel_dagster_shared_app", "superuser": False, "limit": 45, "connections": 13,
             "max_connections": 100, "client_connections": 26, "reserved_connections": 3}


def test_role_connection_query_is_read_only_and_derives_the_role_from_the_storage_owner(monkeypatch):
    monkeypatch.setattr(pr.standalone_backup, "_discover_admin_role", lambda container: "shared_admin")
    monkeypatch.setattr(pr.standalone_backup, "_discover_port", lambda container: 11000)
    seen: dict[str, Any] = {}
    replies = iter([
        json.dumps(_ROLE_ROW),
        json.dumps({**_ROLE_ROW, "limit": "45"}),  # 숫자가 아닌 한도
        json.dumps({**_ROLE_ROW, "superuser": True}),  # owner가 superuser(복원·수동 변경)
        json.dumps([_ROLE_ROW]),
    ])

    def runner(argv, **kwargs):
        seen["argv"], seen["input"] = argv, kwargs["input"]
        return subprocess.CompletedProcess(argv, 0, next(replies) + "\n", "")

    client = runner_client(pr, runner)
    sample = client.role_connections()
    assert (sample.connections, sample.limit, sample.capacity, sample.effective_limit) == (13, 45, 97, 45)
    assert seen["input"].startswith("BEGIN READ ONLY;")
    # role 이름을 설정에 다시 적지 않는다 — storage DB의 owner에서 유도하고(OID로 맞춤), 한도가 세는 client 연결만 센다.
    assert "r.oid = d.datdba" in seen["input"] and "current_database()" in seen["input"]
    assert "a.usesysid = r.oid" in seen["input"]
    assert "backend_type = 'client backend'" in seen["input"]
    assert "kor_travel_dagster_shared_app" not in seen["input"]
    with pytest.raises(pr.ProbeError, match="모양"):
        client.role_connections()
    with pytest.raises(pr.ProbeError, match="superuser"):
        client.role_connections()
    with pytest.raises(pr.ProbeError, match="객체가 아닙니다"):
        client.role_connections()


def test_stop_closes_the_storage_session(config):
    # 감시를 멈추면 오래 사는 storage psql 세션(`docker exec` 하나)도 닫는다. close가 없는 probes도 받는다.
    class ClosingProbes(FakeProbes):
        closed = 0

        def close(self) -> None:
            ClosingProbes.closed += 1

    _watchdog(config, ClosingProbes()).stop()
    assert ClosingProbes.closed == 1
    _watchdog(config, FakeProbes()).stop()


@pytest.mark.parametrize("other_stalled", [False, True])
def test_shorter_loaded_cron_gives_only_that_schedule_time_to_tick(config, other_stalled):
    probes = FakeProbes()
    probes.now = 1_795_500_000.0
    ticked = probes.now - 5 * 3600
    rows = [_schedule("daily", "0 3 * * *", location="app", last_tick=ticked)]
    if other_stalled:
        rows.append(_schedule("sibling", "*/15 * * * *", location="app", last_tick=ticked))
    probes.instigator_source = lambda now: rows
    probes.crons = {("app", "daily"): "0 3 * * *"}
    watchdog = _watchdog(config, probes)

    def stalled():
        watchdog.evaluate_once()
        return any(a["rule"] == "location_tick_stall" for a in watchdog.status_payload()["alerts"])

    assert stalled() is other_stalled
    probes.now += wd._LOADED_CRONS_REFRESH_SECONDS
    probes.crons = {("app", "daily"): "*/30 * * * *"}
    assert stalled() is other_stalled
    probes.now += wd._LOADED_CRONS_REFRESH_SECONDS
    assert stalled() is other_stalled
    probes.now += 2 * 3600
    assert stalled()


def test_resumed_schedule_gets_one_window_even_if_the_webserver_then_fails(config):
    probes = FakeProbes()
    probes.now = 1_795_500_000.0
    row = _schedule("paused", "*/30 * * * *", location="app", last_tick=probes.now - 5 * 3600)
    probes.instigator_source = lambda now: [row]
    key = ("app", "paused")
    probes.crons = {key: pr.LoadedSchedule(row.cron, False)}
    watchdog = _watchdog(config, probes)
    watchdog.evaluate_once()
    probes.now += wd._LOADED_CRONS_REFRESH_SECONDS
    probes.crons = {key: pr.LoadedSchedule(row.cron, True)}
    watchdog.evaluate_once()
    assert not any(a["rule"] == "location_tick_stall" for a in watchdog.status_payload()["alerts"])
    probes.crons = "offline"
    probes.now += 2 * 3600
    watchdog.evaluate_once()
    assert any(a["rule"] == "location_tick_stall" for a in watchdog.status_payload()["alerts"])
