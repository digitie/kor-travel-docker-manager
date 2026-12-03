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


def _document(document: dict[str, Any], **rule: Any) -> dict[str, Any]:
    return {**document, "rules": {**document["rules"], "prometheus_alerts": {**document["rules"]["prometheus_alerts"], **rule}}}


def _raw(config: wd.WatchdogConfig) -> dict[str, Any]:
    return json.loads(json.dumps({
        "version": 1, "interval_seconds": config.interval_seconds, "storage": dict(config.storage),
        "rules": {name: dict(value) for name, value in config.rules.items()},
        "diagnostics": dict(config.diagnostics),
        "notifiers": {name: dict(item) for name, item in config.notifiers.items()},
        "auto_restart": dict(config.auto_restart),
    }))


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
        wd.parse_config(_document(_raw(config), **{key: value}))


def test_only_firing_alerts_become_findings_with_owner_severity(config):
    rule = config.rule("prometheus_alerts")
    findings = wd.evaluate_prometheus_alerts([
        _alert("KorTravelWeatherSyncFailed", job="kor-travel-weather-dagster", host="odroid"),
        _alert("KorTravelWeatherProviderSchemaDrift", provider="kma", dataset="ultra_short"),
        _alert("KorTravelWeatherProviderSchemaDrift", provider="kma", dataset="short"),
        _alert("KorTravelWeatherScrapeDown", state="pending"),
        _alert("SomethingCritical", severity="critical"),
        {"labels": {}, "state": "firing"},  # 이름 없는 것은 버린다
    ], rule)
    assert [item.subject for item in findings] == [
        'KorTravelWeatherSyncFailed{host="odroid",job="kor-travel-weather-dagster"}',
        'KorTravelWeatherProviderSchemaDrift{dataset="ultra_short",provider="kma"}',
        'KorTravelWeatherProviderSchemaDrift{dataset="short",provider="kma"}',
        "SomethingCritical{}",
    ]
    assert [item.severity for item in findings] == ["warning", "warning", "warning", "critical"]
    assert findings[0].title == "KorTravelWeatherSyncFailed: KorTravelWeatherSyncFailed summary"
    assert findings[0].detail == "KorTravelWeatherSyncFailed description"
    assert {item.rule for item in findings} == {"prometheus_alerts"}


def _checks(watchdog: wd.PlaneWatchdog) -> dict[str, dict[str, Any]]:
    return {check["rule"]: check for check in watchdog.status_payload()["checks"]}


def test_firing_alert_is_raised_and_resolved_when_prometheus_clears_it(config):
    probes = FakeProbes()
    probes.prometheus_value = [_alert("KorTravelWeatherSyncFailed", severity="critical")]
    watchdog = _watchdog(config, probes)
    watchdog.evaluate_once()
    alerts = watchdog.status_payload()["alerts"]
    assert [(item["rule"], item["severity"]) for item in alerts] == [("prometheus_alerts", "critical")]
    assert _checks(watchdog)["prometheus_alerts"]["state"] == "firing"

    probes.now += 120
    probes.prometheus_value = [_alert("KorTravelWeatherSyncFailed", state="pending")]
    watchdog.evaluate_once()
    payload = watchdog.status_payload()
    assert payload["alerts"] == []
    assert payload["recent_resolved"][0]["rule"] == "prometheus_alerts"
    assert _checks(watchdog)["prometheus_alerts"]["detail"] == "발화 0 · 대기(pending) 1"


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
    probes.prometheus_value = [_alert("KorTravelWeatherSyncFailed")]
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
    probes.prometheus_value = []
    probes.now += 120
    watchdog.evaluate_once()
    assert watchdog.status_payload()["alerts"] == []


def test_disabled_rule_does_not_read_prometheus(config):
    document = _document(_raw(config), enabled=False)
    probes = FakeProbes()
    probes.prometheus_error = "must not be called"
    watchdog = _watchdog(wd.parse_config(document), probes)
    watchdog.evaluate_once()
    assert _checks(watchdog)["prometheus_alerts"]["state"] == "disabled"
    assert watchdog.status_payload()["alerts"] == []


def _transport(status: int, body: Any) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/v1/alerts"
        return httpx.Response(status, json=body)
    return httpx.MockTransport(handler)


def test_probe_reads_the_alerts_api():
    body = {"status": "success", "data": {"alerts": [_alert("A"), "junk"]}}
    alerts = pr.read_prometheus_alerts("http://127.0.0.1:12102/api/v1/alerts", 5, transport=_transport(200, body))
    assert [item["labels"]["alertname"] for item in alerts] == ["A"]


@pytest.mark.parametrize(
    ("status", "body", "match"),
    [(503, {}, "HTTP 503"), (200, {"status": "error"}, "모양"), (200, ["x"], "모양"),
     (200, {"status": "success", "data": {"alerts": {}}}, "모양")],
)
def test_probe_rejects_unusable_answers(status, body, match):
    with pytest.raises(pr.ProbeError, match=match):
        pr.read_prometheus_alerts("http://127.0.0.1:12102/api/v1/alerts", 5, transport=_transport(status, body))


def test_probe_reports_connection_errors_without_detail():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("secret-ish detail")

    with pytest.raises(pr.ProbeError, match="ConnectError") as caught:
        pr.read_prometheus_alerts("http://127.0.0.1:1/api/v1/alerts", 1, transport=httpx.MockTransport(handler))
    assert "secret-ish" not in str(caught.value)
