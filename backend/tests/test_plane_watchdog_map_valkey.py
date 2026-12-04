"""수집 감시의 Map Valkey 규칙(`map_valkey_state`) — 메모리 비율과 orphan 상태 키.

fixture `map_valkey_info_memory.txt`·`map_valkey_state_audit.txt`는 `valkey/valkey:9.0-alpine`(Manager compose와 같은 이미지)을
`--port 12704 --maxmemory 1gb --maxmemory-policy noeviction`으로 띄우고, 같은 `docker exec … valkey-cli -h 127.0.0.1 -p 12704
--no-auth-warning`(비대화형 → raw 출력)으로 받은 실물이다(2026-12-04). 감사 fixture의 keyspace: `transport.fuel_stations`에 current·
previous·옛 세대 각 2키(옛 세대 2키가 TTL 없는 orphan), `weather.kma`에 TTL이 걸린 옛 세대 1키(orphan 아님).
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path
from typing import Any

import pytest
import yaml
from test_plane_watchdog import REPO_ROOT, FakeProbes, _watchdog

from kor_travel_docker_manager.services import plane_watchdog as wd
from kor_travel_docker_manager.services import plane_watchdog_probe as pr

FIXTURES = Path(__file__).parent / "fixtures" / "plane_watchdog"
MIB = 1024**2
GIB = 1024**3
FUEL = "ktm:state:v1:transport.fuel_stations"
KMA = "ktm:state:v1:weather.kma"


@pytest.fixture(scope="module")
def config() -> wd.WatchdogConfig:
    return wd.load_config(REPO_ROOT / "config" / "plane-watchdog.yml")


def _text(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


def _state(used_mib: float = 84, maxmemory: int = GIB, orphans: dict[str, int] | None = None) -> pr.MapValkeyState:
    """n150 2026-12 모양: 약 84 MB / 1 GB, 상태 키 약 115개."""

    datasets = [pr.ValkeyStateDataset(FUEL, 40, 0), pr.ValkeyStateDataset(KMA, 75, 0)]
    for prefix, count in (orphans or {}).items():
        datasets = [item for item in datasets if item.prefix != prefix]
        datasets.append(pr.ValkeyStateDataset(prefix, 40 + count, count))
    return pr.MapValkeyState("kor-travel-map-valkey", int(used_mib * MIB), maxmemory, "noeviction", tuple(datasets))


def _check(watchdog: wd.PlaneWatchdog) -> dict[str, Any]:
    return {item["rule"]: item for item in watchdog.status_payload()["checks"]}["map_valkey_state"]


def _alerts(watchdog: wd.PlaneWatchdog) -> dict[str, dict[str, Any]]:
    return {item["subject"]: item for item in watchdog.status_payload()["alerts"] if item["rule"] == "map_valkey_state"}


def _step(watchdog: wd.PlaneWatchdog, probes: FakeProbes) -> list[wd.Transition]:
    probes.now += 120
    return watchdog.evaluate_once()


# ---------------------------------------------------------------------------
# 측정: 출력 해석
# ---------------------------------------------------------------------------


def test_info_memory_fixture_parses_and_tolerates_crlf():
    text = _text("map_valkey_info_memory.txt")
    assert pr.parse_info_memory(text) == (1072448, 1073741824, "noeviction")
    # valkey-cli는 서버의 CRLF를 그대로 낸다(저장소는 LF로 정규화한다).
    assert pr.parse_info_memory(text.replace("\n", "\r\n")) == (1072448, 1073741824, "noeviction")


@pytest.mark.parametrize("text", [
    "NOAUTH Authentication required.\n",  # VALKEYCLI_AUTH가 없거나 틀림(`-e` 없이는 종료 코드 0이다 — 2026-12-04 실측)
    "# Memory\nused_memory:12\n",
    "# Memory\nused_memory:abc\nmaxmemory:0\n",
    "",
])
def test_info_memory_without_the_fields_is_a_probe_error(text):
    with pytest.raises(pr.ProbeError, match="INFO memory"):
        pr.parse_info_memory(text)


def test_state_audit_fixture_parses():
    assert pr.parse_state_audit(_text("map_valkey_state_audit.txt")) == [
        pr.ValkeyStateDataset(FUEL, 6, 2), pr.ValkeyStateDataset(KMA, 1, 0)]
    assert pr.ValkeyStateDataset(FUEL, 6, 2).dataset == "transport.fuel_stations"
    # 상태 키가 하나도 없으면 valkey-cli는 빈 줄 하나를 낸다(실측).
    assert pr.parse_state_audit("\n") == []


@pytest.mark.parametrize("text", [
    "ERR Write commands are not allowed from read-only scripts. script: 01b5, on @user_script:1.\n",
    f"{FUEL}\n6\n",  # 잘린 응답
    f"{FUEL}\n6\n7\n",  # orphan이 키 수보다 많다
    "other:prefix\n6\n2\n",
    f"{FUEL}\n-1\n0\n",
])
def test_state_audit_of_a_different_shape_is_a_probe_error(text):
    with pytest.raises(pr.ProbeError, match="상태 감사"):
        pr.parse_state_audit(text)


def test_audit_lua_is_read_only_and_matches_the_key_layout():
    lua = pr.VALKEY_STATE_AUDIT_LUA
    called = set(re.findall(r"redis\.call\('([A-Z]+)'", lua))
    assert called == {"SCAN", "GET", "TTL"}  # 쓰기 명령이 없다(EVAL_RO도 거절하지만 두 겹으로 본다)
    assert "MATCH', 'ktm:state:v*'" in lua
    assert r"(%d%d%d%d%d%d%d%dT%d%d%d%d%d%dZ%-%x%x%x%x%x%x%x%x)" in lua  # 세대 id = YYYYMMDDTHHMMSSZ-<8 hex>


def test_valkey_port_matches_the_compose_service():
    compose = (REPO_ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    assert re.search(rf"--bind 127\.0\.0\.1 --port {pr.MAP_VALKEY_PORT} ", compose)
    assert f"@127.0.0.1:{pr.MAP_VALKEY_PORT}/0" in compose  # x-map-valkey-url


# ---------------------------------------------------------------------------
# 측정: docker exec
# ---------------------------------------------------------------------------


class _Runner:
    def __init__(self, replies: list[Any]) -> None:
        self.replies = replies
        self.calls: list[tuple[list[str], dict[str, Any]]] = []

    def __call__(self, argv, **kwargs):
        self.calls.append((list(argv), kwargs))
        reply = self.replies.pop(0)
        if isinstance(reply, BaseException):
            raise reply
        return reply


def _ok(stdout: str) -> subprocess.CompletedProcess:
    return subprocess.CompletedProcess([], 0, stdout, "")


def test_read_runs_two_read_only_execs_without_a_password():
    runner = _Runner([_ok(_text("map_valkey_info_memory.txt")), _ok(_text("map_valkey_state_audit.txt"))])
    state = pr.read_map_valkey_state("kor-travel-map-valkey", 10, runner)
    assert state.used_memory == 1072448 and state.maxmemory == GIB and state.orphans == 2
    prefix = ["docker", "exec", "kor-travel-map-valkey", "valkey-cli", "-e", "-h", "127.0.0.1", "-p", "12704",
              "--no-auth-warning"]
    (info, info_kwargs), (audit, _) = runner.calls
    assert info == [*prefix, "INFO", "memory"]
    assert audit == [*prefix, "EVAL_RO", pr.VALKEY_STATE_AUDIT_LUA, "0"]
    assert info_kwargs["timeout"] == 10 and info_kwargs["check"] is False
    assert not any("-a" == arg or "AUTH" in arg.upper().split() for arg in info + audit)


@pytest.mark.parametrize(("reply", "message"), [
    (subprocess.CompletedProcess([], 1, "", "Error response from daemon: No such container: kor-travel-map-valkey"),
     "exit 1.*No such container"),
    (subprocess.CompletedProcess([], 1, "NOAUTH Authentication required.", ""), "exit 1.*NOAUTH"),
    (subprocess.TimeoutExpired(["docker"], 10), "10초 안에"),
    (FileNotFoundError("docker"), "docker exec를 실행할 수 없습니다"),
    (_ok("LOADING Valkey is loading the dataset in memory\n"), "INFO memory"),
])
def test_read_failures_are_probe_errors(reply, message):
    with pytest.raises(pr.ProbeError, match=message):
        pr.read_map_valkey_state("kor-travel-map-valkey", 10, _Runner([reply]))


def test_audit_failure_after_a_good_info_is_a_probe_error():
    runner = _Runner([_ok(_text("map_valkey_info_memory.txt")), subprocess.TimeoutExpired(["docker"], 10)])
    with pytest.raises(pr.ProbeError, match="EVAL_RO가 10초 안에"):
        pr.read_map_valkey_state("kor-travel-map-valkey", 10, runner)


# ---------------------------------------------------------------------------
# 설정·판정
# ---------------------------------------------------------------------------


def test_repository_config_carries_the_rule(config):
    rule = config.rule("map_valkey_state")
    assert rule["enabled"] is True
    assert (rule["warning_ratio"], rule["critical_ratio"], rule["for_evaluations"]) == (0.5, 0.8, 3)
    assert 1 <= rule["timeout_seconds"] <= 30


@pytest.mark.parametrize(("key", "value", "message"), [
    ("warning_ratio", 0.9, "warning_ratio ≤ critical_ratio"),
    ("critical_ratio", 1.5, "critical_ratio ≤ 1"),
    ("warning_ratio", 0, "0 < warning_ratio"),
    ("for_evaluations", 0, "for_evaluations"),
    ("critical_for_evaluations", 0, "critical_for_evaluations"),
    ("critical_for_evaluations", 4, "critical_for_evaluations"),
    ("timeout_seconds", 0, "timeout_seconds"),
    ("timeout_seconds", 60, "timeout_seconds"),
])
def test_rule_config_is_validated(key, value, message):
    document = yaml.safe_load((REPO_ROOT / "config" / "plane-watchdog.yml").read_text(encoding="utf-8"))
    document["rules"]["map_valkey_state"][key] = value
    with pytest.raises(wd.ConfigError, match=message):
        wd.parse_config(document)


def test_memory_thresholds_and_missing_maxmemory(config):
    rule = config.rule("map_valkey_state")
    assert wd.evaluate_map_valkey_state(_state(84), rule) == []  # 오늘 n150
    assert wd.evaluate_map_valkey_state(_state(511), rule) == []
    [warning] = wd.evaluate_map_valkey_state(_state(512), rule)
    assert (warning.subject, warning.severity) == ("memory", "warning")
    assert "512.0 MB/1024.0 MB(50%)" in warning.title and "noeviction" in warning.title
    assert "OOM" in warning.detail and warning.evidence["ratio"] == 0.5
    [critical] = wd.evaluate_map_valkey_state(_state(900), rule)
    assert critical.severity == "critical"
    [unbounded] = wd.evaluate_map_valkey_state(_state(84, maxmemory=0), rule)
    assert unbounded.severity == "warning" and "maxmemory가 없습니다" in unbounded.title
    assert unbounded.evidence["ratio"] is None


def test_orphans_name_datasets_and_counts(config):
    rule = config.rule("map_valkey_state")
    [finding] = wd.evaluate_map_valkey_state(_state(orphans={FUEL: 16}), rule)
    assert (finding.subject, finding.severity) == ("orphans", "warning")
    assert finding.title == "Map Valkey orphan 상태 키 16개: transport.fuel_stations 16"
    assert "최근 3회 평가 연속" in finding.detail and "valkey-state-audit.sh" in finding.detail
    assert finding.evidence == {"orphans": 16, "by_dataset": {FUEL: 16}}
    many = {f"ktm:state:v1:d{index}": index + 1 for index in range(7)}
    [crowded] = wd.evaluate_map_valkey_state(_state(orphans=many), rule)
    assert crowded.title.startswith("Map Valkey orphan 상태 키 28개: d6 7, d5 6, d4 5, d3 4, d2 3 외 2개")
    assert len(crowded.evidence["by_dataset"]) == 7


# ---------------------------------------------------------------------------
# 감시자: 연속 조건·측정 실패·해당 없음
# ---------------------------------------------------------------------------


def test_orphans_fire_only_after_three_consecutive_evaluations_and_resolve_when_swept(config):
    probes = FakeProbes()
    watchdog = _watchdog(config, probes)
    probes.valkey_value = _state()
    _step(watchdog, probes)
    check = _check(watchdog)
    assert check["state"] == "ok" and "84.0 MB/1024.0 MB(8%)" in check["detail"] and "키 115 · orphan 0" in check["detail"]

    # 적재가 비정상 종료한 직후 잠깐 보인 orphan — 다음 적재가 치웠다. 울리지 않는다.
    probes.valkey_value = _state(orphans={FUEL: 16})
    _step(watchdog, probes)
    _step(watchdog, probes)
    assert _alerts(watchdog) == {} and "연속 관측 대기" in _check(watchdog)["detail"]
    probes.valkey_value = _state()
    _step(watchdog, probes)
    assert _alerts(watchdog) == {}

    # 세 번 연속 남아 있으면 주의.
    probes.valkey_value = _state(orphans={FUEL: 16})
    events = [[item.event for item in _step(watchdog, probes)] for _ in range(3)]
    assert events == [[], [], ["firing"]]
    alert = _alerts(watchdog)["orphans"]
    assert alert["severity"] == "warning" and alert["rule_label"] == "Map Valkey 메모리·orphan 상태 키"
    assert _check(watchdog)["state"] == "firing"

    # sweep이 돌면 다음 평가에서 풀린다.
    probes.valkey_value = _state()
    assert [item.event for item in _step(watchdog, probes)] == ["resolved"]
    assert _alerts(watchdog) == {}


def test_memory_critical_fires_at_once_and_warning_waits_for_three_evaluations(config):
    """소유자 결정 2026-12-04: 메모리 위험(≥ 0.8)은 바로, 주의(≥ 0.5)는 3회 연속."""

    probes = FakeProbes()
    watchdog = _watchdog(config, probes)
    probes.valkey_value = _state(used_mib=850)  # 83% — 위험
    assert [item.event for item in _step(watchdog, probes)] == ["firing"]
    assert _alerts(watchdog)["memory"]["severity"] == "critical"
    probes.valkey_value = _state()
    assert [item.event for item in _step(watchdog, probes)] == ["resolved"]

    probes.valkey_value = _state(used_mib=600)  # 59% — 주의
    events = [[item.event for item in _step(watchdog, probes)] for _ in range(3)]
    assert events == [[], [], ["firing"]]
    assert _alerts(watchdog)["memory"]["severity"] == "warning"
    # 울리던 주의가 위험으로 오르면 승격 한 번.
    probes.valkey_value = _state(used_mib=900)
    assert [item.event for item in _step(watchdog, probes)] == ["escalated"]
    assert _alerts(watchdog)["memory"]["severity"] == "critical"


def test_measurement_failure_is_unavailable_and_keeps_the_alert(config):
    probes = FakeProbes()
    watchdog = _watchdog(config, probes)
    probes.valkey_value = _state(900)
    for _ in range(3):
        _step(watchdog, probes)
    assert _alerts(watchdog)["memory"]["severity"] == "critical"

    probes.valkey_error = "Map Valkey INFO가 10초 안에 끝나지 않았습니다"
    assert _step(watchdog, probes) == []
    check = _check(watchdog)
    assert check["state"] == "unavailable" and "10초" in check["detail"]
    assert _alerts(watchdog)["memory"]["severity"] == "critical"  # 측정 실패로 풀리지 않는다
    assert watchdog.status_payload()["evaluation_error"] is None

    probes.valkey_error = None
    probes.valkey_value = _state(84)
    assert [item.event for item in _step(watchdog, probes)] == ["resolved"]


def test_an_unexpected_probe_exception_only_blinds_this_rule(config):
    probes = FakeProbes()
    watchdog = _watchdog(config, probes)

    def broken():
        raise RuntimeError("boom")

    probes.map_valkey_state = broken  # type: ignore[method-assign]
    _step(watchdog, probes)
    assert _check(watchdog) == {"rule": "map_valkey_state", "label": "Map Valkey 메모리·orphan 상태 키",
                                "state": "unavailable", "detail": "RuntimeError"}
    checks = {item["rule"]: item for item in watchdog.status_payload()["checks"]}
    assert checks["storage_unreachable"]["state"] == "ok"


def test_not_applicable_on_a_host_without_the_valkey_and_old_alerts_resolve(config):
    probes = FakeProbes()
    watchdog = _watchdog(config, probes)
    _step(watchdog, probes)
    check = _check(watchdog)
    assert check["state"] == "not_applicable" and "map-valkey" in check["detail"]

    probes.valkey_value = _state(orphans={FUEL: 2})
    for _ in range(3):
        _step(watchdog, probes)
    assert "orphans" in _alerts(watchdog)
    probes.valkey_value = None  # registry가 Valkey를 다른 호스트로 옮겼다
    assert [item.event for item in _step(watchdog, probes)] == ["resolved"]


def test_a_disabled_rule_does_not_probe(config):
    document = yaml.safe_load((REPO_ROOT / "config" / "plane-watchdog.yml").read_text(encoding="utf-8"))
    document["rules"]["map_valkey_state"]["enabled"] = False
    probes = FakeProbes()
    probes.valkey_error = "불리면 안 된다"
    watchdog = _watchdog(wd.parse_config(document), probes)
    _step(watchdog, probes)
    assert _check(watchdog)["state"] == "disabled"


# ---------------------------------------------------------------------------
# HostProbes: registry가 정한 호스트에서만
# ---------------------------------------------------------------------------


def _host_probes(config, monkeypatch, here: str) -> tuple[wd.HostProbes, list[tuple[str, float]]]:
    from kor_travel_docker_manager.services import registry

    # 저장소의 실제 registry(자기 호스트 검사만 건너뛴다).
    targets = registry._load_targets_config_cached()
    monkeypatch.setattr(registry, "load_targets_config", lambda: targets)
    monkeypatch.setattr(registry, "current_host", lambda config=None: here)
    calls: list[tuple[str, float]] = []

    def read(container, timeout_seconds, runner=None):
        calls.append((container, timeout_seconds))
        return _state()

    monkeypatch.setattr(pr, "read_map_valkey_state", read)
    probes = wd.HostProbes.__new__(wd.HostProbes)
    probes._config = config
    return probes, calls


def test_host_probe_reads_the_registry_container_on_its_host(config, monkeypatch):
    probes, calls = _host_probes(config, monkeypatch, "n150")
    assert probes.map_valkey_state() == _state()
    assert calls == [("kor-travel-map-valkey", float(config.rule("map_valkey_state")["timeout_seconds"]))]


def test_host_probe_is_not_applicable_elsewhere(config, monkeypatch):
    probes, calls = _host_probes(config, monkeypatch, "odroid")
    assert probes.map_valkey_state() is None and calls == []


def test_host_probe_reports_registry_failure_as_probe_error(config, monkeypatch):
    from kor_travel_docker_manager.services import registry

    def broken():
        raise RuntimeError("broken registry")

    monkeypatch.setattr(registry, "load_targets_config", broken)
    probes = wd.HostProbes.__new__(wd.HostProbes)
    probes._config = config
    with pytest.raises(pr.ProbeError, match="registry"):
        probes.map_valkey_state()
