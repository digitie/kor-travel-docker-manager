"""수집 경보의 중앙 Prometheus 경보 옮기기(ADR-70, `prometheus_alerts`·`prometheus_unreachable`).

경보 모양은 Prometheus `GET /api/v1/alerts`의 실제 응답 모양(weather 규칙 이름·label)을 따른다.
"""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest
from test_plane_watchdog import REPO_ROOT, FakeProbes, _watchdog

from kor_travel_docker_manager.services import plane_watchdog as wd
from kor_travel_docker_manager.services import plane_watchdog_probe as pr
from kor_travel_docker_manager.services import plane_watchdog_telegram as tg

#: Prometheus 2.53 기본 `--rules.alert.for-grace-period`.
GRACE = 600.0


@pytest.fixture(scope="module")
def config() -> wd.WatchdogConfig:
    return wd.load_config(REPO_ROOT / "config" / "plane-watchdog.yml")


def _alert(name: str, state: str = "firing", severity: str = "warning", **labels: str) -> dict[str, Any]:
    return {
        "labels": {"alertname": name, "severity": severity, **labels},
        "annotations": {"summary": f"{name} summary", "description": f"{name} description"},
        "state": state,
        "activeAt": "2026-12-03T01:00:00Z",
        "value": "1e+00",
    }


def _snapshot(alerts: list[Any], started_at: float = -86_400.0) -> pr.PrometheusAlerts:
    """기본은 하루 전에 기동한 Prometheus(재시작 유예 밖)."""
    return pr.PrometheusAlerts(alerts=alerts, started_at=started_at, for_grace_seconds=GRACE)


def _raw(config: wd.WatchdogConfig) -> dict[str, Any]:
    return json.loads(json.dumps({
        "version": 1, "interval_seconds": config.interval_seconds, "storage": dict(config.storage),
        "rules": {name: dict(value) for name, value in config.rules.items()},
        "diagnostics": dict(config.diagnostics),
        "notifiers": {name: dict(item) for name, item in config.notifiers.items()},
        "auto_restart": dict(config.auto_restart),
    }))


def _with_rule(config: wd.WatchdogConfig, **rule: Any) -> dict[str, Any]:
    document = _raw(config)
    document["rules"]["prometheus_alerts"].update(rule)
    return document


def _checks(watchdog: wd.PlaneWatchdog) -> dict[str, dict[str, Any]]:
    return {check["rule"]: check for check in watchdog.status_payload()["checks"]}


def _active(watchdog: wd.PlaneWatchdog) -> list[tuple[str, str, str]]:
    return sorted((item["rule"], item["subject"], item["severity"]) for item in watchdog.status_payload()["alerts"])


# --- 설정 ------------------------------------------------------------------------------------------------------


def test_repository_config_relays_prometheus_alerts(config):
    rule = config.rule("prometheus_alerts")
    assert rule["enabled"] is True
    assert rule["critical_severities"] == ["critical"]


@pytest.mark.parametrize(
    ("key", "value"),
    [("timeout_seconds", 0), ("timeout_seconds", 31), ("unreachable_after_failures", 0),
     ("critical_severities", [""]), ("critical_severities", [1])],
)
def test_config_rejects_bad_prometheus_rule(config, key, value):
    with pytest.raises(wd.ConfigError, match="prometheus_alerts"):
        wd.parse_config(_with_rule(config, **{key: value}))


# --- 판정(순수 함수) ---------------------------------------------------------------------------------------------


def test_only_firing_alerts_become_findings_with_owner_severity(config):
    rule = config.rule("prometheus_alerts")
    findings = wd.evaluate_prometheus_alerts([
        _alert("KorTravelWeatherSyncFailed", job="kor-travel-weather-api", cause="unclassified"),
        _alert("KorTravelWeatherProviderSchemaDrift", provider="kma", dataset="ultra_short"),
        _alert("KorTravelWeatherProviderSchemaDrift", provider="kma", dataset="short"),
        _alert("KorTravelWeatherScrapeDown", state="pending"),
        _alert("SomethingCritical", severity="critical"),
    ], rule)
    assert [item.subject for item in findings] == [
        'KorTravelWeatherSyncFailed{cause="unclassified",job="kor-travel-weather-api"}',
        'KorTravelWeatherProviderSchemaDrift{dataset="ultra_short",provider="kma"}',
        'KorTravelWeatherProviderSchemaDrift{dataset="short",provider="kma"}',
        "SomethingCritical{}",
    ]
    assert [item.severity for item in findings] == ["warning", "warning", "warning", "critical"]
    assert findings[0].title == "KorTravelWeatherSyncFailed: KorTravelWeatherSyncFailed summary"
    assert findings[0].detail == "KorTravelWeatherSyncFailed description"
    assert {item.rule for item in findings} == {"prometheus_alerts"}


@pytest.mark.parametrize("order", [("warning", "critical"), ("critical", "warning")])
def test_same_subject_keeps_the_highest_severity(config, order):
    """대상에서 severity를 빼므로 같은 이름·label에 심각도가 둘이면 하나가 된다 — 순서와 무관하게 위험이 남는다."""

    findings = wd.evaluate_prometheus_alerts(
        [_alert("Dup", severity=severity, job="x") for severity in order], config.rule("prometheus_alerts"))
    assert [(item.subject, item.severity) for item in findings] == [('Dup{job="x"}', "critical")]


def test_malformed_items_are_skipped_not_fatal(config):
    findings = wd.evaluate_prometheus_alerts([
        {"labels": ["not", "a", "mapping"], "state": "firing"},
        {"labels": None, "state": "firing"},
        {"labels": {}, "state": "firing"},
        {"labels": {"alertname": "NoAnnotations"}, "state": "firing", "annotations": "junk"},
        "not-a-dict",
        _alert("Good"),
    ], config.rule("prometheus_alerts"))
    assert [item.subject for item in findings] == ["NoAnnotations{}", "Good{}"]
    assert findings[0].title == "NoAnnotations"


def test_a_pending_alert_that_is_already_active_stays(config):
    rule = config.rule("prometheus_alerts")
    first = wd.evaluate_prometheus_alerts([_alert("SyncFailed", severity="critical")], rule)
    active = {item.subject: item for item in first}
    again = wd.evaluate_prometheus_alerts([_alert("SyncFailed", state="pending")], rule, active)
    assert again == first  # 이전 Finding(위험) 그대로 — pending의 label로 내려가지 않는다
    assert wd.evaluate_prometheus_alerts([_alert("Other", state="pending")], rule, active) == []


# --- 감시자 흐름 --------------------------------------------------------------------------------------------------


def test_firing_alert_is_raised_and_resolved_when_prometheus_clears_it(config):
    probes = FakeProbes()
    probes.prometheus_value = _snapshot([_alert("KorTravelWeatherSyncFailed", severity="critical")])
    watchdog = _watchdog(config, probes)
    watchdog.evaluate_once()
    assert _active(watchdog) == [("prometheus_alerts", "KorTravelWeatherSyncFailed{}", "critical")]
    assert _checks(watchdog)["prometheus_alerts"]["state"] == "firing"

    probes.now += 120
    probes.prometheus_value = _snapshot([])
    watchdog.evaluate_once()
    payload = watchdog.status_payload()
    assert payload["alerts"] == []
    assert payload["recent_resolved"][0]["rule"] == "prometheus_alerts"
    assert _checks(watchdog)["prometheus_alerts"]["detail"] == "발화 0 · 대기(pending) 0"


def test_prometheus_restart_does_not_resolve_or_quiet_a_real_outage(config, tmp_path, monkeypatch):
    """재시작 시나리오: 위험 경보 발송 → Prometheus 재시작(첫 평가 전 빈 목록 → `for` 재계산 중 pending, 5~10분)
    → 다시 firing. 그동안 해소도, 해소 통지도, 6시간 억제도 없다. 유예가 끝난 뒤에 풀리면 그때 해소한다."""

    monkeypatch.setenv("PINVI_TELEGRAM_BOT_TOKEN_DEFAULT", "123:TOKEN")
    monkeypatch.setenv("KTDM_ALERT_TELEGRAM_CHAT_ID", "42")
    sent: list[str] = []
    probes = FakeProbes()
    probes.now = 1_000_000.0
    watchdog = _watchdog(config, probes)
    watchdog._telegram = tg.TelegramNotifier(
        config.notifiers["telegram"], host="n150", state_path=tmp_path / "telegram.json",
        transport=httpx.MockTransport(
            lambda request: (sent.append(json.loads(request.content)["text"]), httpx.Response(200, json={"ok": True}))[1]),
        clock=lambda: probes.now)
    down = _alert("KorTravelWeatherScrapeDown", severity="critical", job="kor-travel-weather-api")
    subject = 'KorTravelWeatherScrapeDown{job="kor-travel-weather-api"}'

    probes.prometheus_value = _snapshot([down])
    watchdog.evaluate_once()
    assert [text.splitlines()[0] for text in sent] == ["[위험] 수집 경보 · test-host"]

    restarted = probes.now + 60
    timeline = [
        (restarted + 5, []),                                              # 첫 규칙 평가 전
        (restarted + 120, [{**down, "state": "pending"}]),               # `for: 5m`를 처음부터
        (restarted + 330, [down]),                                        # 다시 firing
    ]
    for moment, alerts in timeline:
        probes.now = moment
        probes.prometheus_value = _snapshot(alerts, started_at=restarted)
        watchdog.evaluate_once()
        assert _active(watchdog) == [("prometheus_alerts", subject, "critical")], moment - restarted
    assert len(sent) == 1  # 해소도, 다시 울림도 보내지 않았다
    assert "재시작 직후" in _checks(watchdog)["prometheus_alerts"]["detail"]

    # 유예(for-grace-period + 여유)가 지난 뒤 정말로 풀리면 해소한다.
    probes.now = restarted + GRACE + 120
    probes.prometheus_value = _snapshot([], started_at=restarted)
    watchdog.evaluate_once()
    assert _active(watchdog) == []
    assert sent[-1].startswith("[해소]")


def test_new_alerts_fire_during_the_restart_grace(config):
    probes = FakeProbes()
    probes.now = 1_000_000.0
    probes.prometheus_value = _snapshot([_alert("Fresh", severity="critical")], started_at=probes.now - 30)
    watchdog = _watchdog(config, probes)
    watchdog.evaluate_once()
    assert _active(watchdog) == [("prometheus_alerts", "Fresh{}", "critical")]


def test_other_hosts_are_not_applicable(config):
    probes = FakeProbes()  # prometheus_value None = 중앙 Prometheus는 다른 호스트
    watchdog = _watchdog(config, probes)
    watchdog.evaluate_once()
    checks = _checks(watchdog)
    assert checks["prometheus_alerts"]["state"] == "not_applicable"
    assert checks["prometheus_unreachable"]["state"] == "not_applicable"


def test_read_failures_keep_alerts_and_escalate_after_the_limit(config):
    limit = int(config.rule("prometheus_alerts")["unreachable_after_failures"])
    probes = FakeProbes()
    probes.prometheus_value = _snapshot([_alert("KorTravelWeatherSyncFailed")])
    watchdog = _watchdog(config, probes)
    watchdog.evaluate_once()
    probes.prometheus_error = "Prometheus에 닿지 못했습니다: ConnectError"
    for index in range(limit):
        probes.now += 120
        watchdog.evaluate_once()
        rules = sorted(item["rule"] for item in watchdog.status_payload()["alerts"])
        # 읽지 못하는 동안 기존 규칙 경보는 풀리지 않는다(거짓 해소 없음).
        expected = ["prometheus_alerts"] + (["prometheus_unreachable"] if index + 1 >= limit else [])
        assert rules == expected
    assert _checks(watchdog)["prometheus_alerts"]["state"] == "unavailable"

    probes.prometheus_error = None
    probes.prometheus_value = _snapshot([])
    probes.now += 120
    watchdog.evaluate_once()
    assert watchdog.status_payload()["alerts"] == []


def test_watchdog_restart_does_not_falsely_resolve_unreachable(config, tmp_path, monkeypatch):
    """Telegram이 안다고 기록한(상태 파일) `prometheus_unreachable`은 Manager 재시작 뒤 첫 실패(1회 < 한도)로 해소되지 않는다."""

    monkeypatch.setenv("PINVI_TELEGRAM_BOT_TOKEN_DEFAULT", "123:TOKEN")
    monkeypatch.setenv("KTDM_ALERT_TELEGRAM_CHAT_ID", "42")
    sent: list[str] = []
    state = tmp_path / "telegram.json"

    def notifier(probes: FakeProbes) -> tg.TelegramNotifier:
        return tg.TelegramNotifier(
            config.notifiers["telegram"], host="n150", state_path=state,
            transport=httpx.MockTransport(
                lambda request: (sent.append(json.loads(request.content)["text"]),
                                 httpx.Response(200, json={"ok": True}))[1]),
            clock=lambda: probes.now)

    limit = int(config.rule("prometheus_alerts")["unreachable_after_failures"])
    probes = FakeProbes()
    probes.now = 1_000_000.0
    probes.prometheus_error = "Prometheus에 닿지 못했습니다: ConnectError"
    before = _watchdog(config, probes)
    before._telegram = notifier(probes)
    for _ in range(limit):
        probes.now += 120
        before.evaluate_once()
    assert len(sent) == 1 and "중앙 Prometheus" in sent[0]

    # Manager 재시작: 새 감시자(실패 횟수 0), 같은 Telegram 상태 파일.
    after = _watchdog(config, probes)
    after._telegram = notifier(probes)
    probes.now += 120
    after.evaluate_once()
    assert len(sent) == 1  # "[해소]"를 보내지 않았다
    assert _checks(after)["prometheus_unreachable"]["state"] == "unavailable"


def test_disabled_rule_does_not_read_prometheus(config):
    probes = FakeProbes()
    probes.prometheus_error = "must not be called"
    watchdog = _watchdog(wd.parse_config(_with_rule(config, enabled=False)), probes)
    watchdog.evaluate_once()
    assert _checks(watchdog)["prometheus_alerts"]["state"] == "disabled"
    assert watchdog.status_payload()["alerts"] == []


def test_an_unexpected_failure_stays_in_this_rule(config, monkeypatch):
    """이 규칙의 예상 밖 예외가 같은 평가의 다른 점검(storage 등)을 멈추지 않는다."""

    def boom(*args, **kwargs):
        raise RuntimeError("bad payload")

    monkeypatch.setattr(wd, "evaluate_prometheus_alerts", boom)
    probes = FakeProbes()
    probes.prometheus_value = _snapshot([_alert("X")])
    watchdog = _watchdog(config, probes)
    watchdog.evaluate_once()
    payload = watchdog.status_payload()
    checks = _checks(watchdog)
    assert checks["prometheus_alerts"]["state"] == "unavailable"
    assert checks["storage_unreachable"]["state"] == "ok"
    assert payload["evaluation_error"] is None


# --- HostProbes ----------------------------------------------------------------------------------------------------


class _Registry:
    def __init__(self, here: str, home: str = "n150", port: int = 12102, error: Exception | None = None) -> None:
        self.here, self.home, self.port, self.error = here, home, port, error

    def install(self, monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, float]]:
        from kor_travel_docker_manager.services import prometheus_targets, registry

        calls: list[tuple[str, float]] = []

        def load():
            if self.error:
                raise self.error
            return {"marker": True}

        monkeypatch.setattr(registry, "load_targets_config", load)
        monkeypatch.setattr(registry, "current_host", lambda config=None: self.here)
        monkeypatch.setattr(prometheus_targets, "prometheus_host", lambda config: self.home)
        monkeypatch.setattr(prometheus_targets, "prometheus_port", lambda config: self.port)

        def read(base_url, timeout_seconds, transport=None):
            calls.append((base_url, timeout_seconds))
            return _snapshot([])

        monkeypatch.setattr(pr, "read_prometheus_alerts", read)
        return calls


def test_host_probe_reads_loopback_with_the_registry_port(config, monkeypatch):
    calls = _Registry(here="n150", port=12102).install(monkeypatch)
    result = wd.HostProbes.__new__(wd.HostProbes)
    result._config = config
    assert result.prometheus_alerts() == _snapshot([])
    assert calls == [("http://127.0.0.1:12102", float(config.rule("prometheus_alerts")["timeout_seconds"]))]


def test_host_probe_is_not_applicable_on_another_host(config, monkeypatch):
    calls = _Registry(here="odroid").install(monkeypatch)
    probes = wd.HostProbes.__new__(wd.HostProbes)
    probes._config = config
    assert probes.prometheus_alerts() is None
    assert calls == []


def test_host_probe_reports_registry_failure_as_probe_error(config, monkeypatch):
    _Registry(here="n150", error=RuntimeError("broken registry")).install(monkeypatch)
    probes = wd.HostProbes.__new__(wd.HostProbes)
    probes._config = config
    with pytest.raises(pr.ProbeError, match="registry"):
        probes.prometheus_alerts()


# --- probe(HTTP) ---------------------------------------------------------------------------------------------------


def _api(responses: dict[str, tuple[int, Any]]) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        status, body = responses[request.url.path]
        return httpx.Response(status, json=body)
    return httpx.MockTransport(handler)


def _healthy(**override: tuple[int, Any]) -> dict[str, tuple[int, Any]]:
    responses = {
        "/api/v1/alerts": (200, {"status": "success", "data": {"alerts": [_alert("A"), "junk"]}}),
        "/api/v1/status/runtimeinfo": (200, {"status": "success",
                                             "data": {"startTime": "2026-12-03T01:02:03.123456789Z"}}),
        "/api/v1/status/flags": (200, {"status": "success", "data": {"rules.alert.for-grace-period": "10m"}}),
    }
    responses.update(override)
    return responses


def test_probe_reads_alerts_start_time_and_grace():
    result = pr.read_prometheus_alerts("http://127.0.0.1:12102", 5, transport=_api(_healthy()))
    assert [item["labels"]["alertname"] for item in result.alerts] == ["A"]
    assert result.started_at == pytest.approx(1796259723.123456)
    assert result.for_grace_seconds == 600.0


@pytest.mark.parametrize(("text", "seconds"), [("10m", 600.0), ("1h0m0s", 3600.0), ("90s", 90.0), ("1m30s", 90.0),
                                                ("500ms", 0.5)])
def test_go_durations(text, seconds):
    assert pr.parse_go_duration(text) == seconds


@pytest.mark.parametrize("text", ["", "10", "ten", "10m junk"])
def test_bad_go_durations(text):
    with pytest.raises(ValueError):
        pr.parse_go_duration(text)


@pytest.mark.parametrize(
    ("override", "match"),
    [({"/api/v1/alerts": (503, {})}, "HTTP 503"),
     ({"/api/v1/alerts": (200, {"status": "error"})}, "모양"),
     ({"/api/v1/alerts": (200, ["x"])}, "모양"),
     ({"/api/v1/alerts": (200, {"status": "success", "data": {"alerts": {}}})}, "모양"),
     ({"/api/v1/status/runtimeinfo": (200, {"status": "success", "data": {}})}, "기동 시각"),
     ({"/api/v1/status/flags": (200, {"status": "success", "data": {"rules.alert.for-grace-period": "x"}})}, "grace")],
)
def test_probe_rejects_unusable_answers(override, match):
    with pytest.raises(pr.ProbeError, match=match):
        pr.read_prometheus_alerts("http://127.0.0.1:12102", 5, transport=_api(_healthy(**override)))


def test_probe_reports_connection_errors_without_detail():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("secret-ish detail")

    with pytest.raises(pr.ProbeError, match="ConnectError") as caught:
        pr.read_prometheus_alerts("http://127.0.0.1:1", 1, transport=httpx.MockTransport(handler))
    assert "secret-ish" not in str(caught.value)


def test_manager_side_critical_alertnames_promote_without_touching_the_copy(config):
    """사본의 `severity: warning`이어도 `critical_alertnames`에 있으면 위험(바로 발송) — 수집·token 단절은 09시를 기다리지 않는다."""

    rule = config.rule("prometheus_alerts")
    assert {"KorTravelWeatherScrapeDown", "KorTravelWeatherSyncStateUnknown"} <= set(rule["critical_alertnames"])
    findings = wd.evaluate_prometheus_alerts([
        _alert("KorTravelWeatherScrapeDown", job="kor-travel-weather-api"),
        _alert("KorTravelWeatherSyncStateUnknown"),
        _alert("KorTravelWeatherSyncFailed", cause="unclassified"),
    ], rule)
    assert [item.severity for item in findings] == ["critical", "critical", "warning"]
    relaxed = wd.parse_config(_with_rule(config, critical_alertnames=[])).rule("prometheus_alerts")
    assert {item.severity for item in wd.evaluate_prometheus_alerts([_alert("KorTravelWeatherScrapeDown")], relaxed)} == {
        "warning"}


def test_config_rejects_bad_critical_alertnames(config):
    with pytest.raises(wd.ConfigError, match="critical_alertnames"):
        wd.parse_config(_with_rule(config, critical_alertnames=[""]))
