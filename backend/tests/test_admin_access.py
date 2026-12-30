"""관리 화면 접속 제한(docs/admin-access.md)의 단위 시험.

실제 nftables와 systemd로 보는 시험은 `scripts/admin-access-isolated-e2e`가 한다(자동 해제, 재부팅, IPv6).
"""

from __future__ import annotations

import configparser
import json
import subprocess
from collections.abc import Sequence
from copy import deepcopy
from pathlib import Path
from typing import Any

import pytest
import yaml

from kor_travel_docker_manager import admin_access_cli
from kor_travel_docker_manager.services import admin_access as aa
from kor_travel_docker_manager.services import registry
from kor_travel_docker_manager.services.registry import TargetsConfigError

ROOT = Path(__file__).resolve().parents[2]
PROXIES = ("192.0.2.1",)
MANAGER = (aa.MANAGER_UI, aa.MANAGER_API)
CONFIG: dict[str, Any] = {
    "version": 2,
    "hosts": {"alpha": {"addr": "192.0.2.10", "default": True}, "beta": {"addr": "192.0.2.20"}},
    "containers": {
        "one-ui": {"connection": "http://{host}:20005", "expected_ports": ["20005:20005"]},
        "one-api": {"connection": "http://{host}:20001", "expected_ports": ["20001:20001"], "metrics_port": 20003},
        "far-ui": {"connection": "http://{host}:20105"},
    },
    "targets": {
        "one": {"host": "alpha", "containers": ["one-ui", "one-api"], "admin_access": {"container": "one-ui"}},
        "two": {"host": "alpha", "admin_access": {"port": 20205}},
        "far": {"host": "beta", "containers": ["far-ui"], "admin_access": {"container": "far-ui"}},
        "none": {"host": "alpha", "consumer_origin": "http://{host}:20301"},
    },
}


class Server:
    """nft와 systemd 흉내. 표는 넣은 문서에서 상태 줄을 뺀 글자 그대로다."""

    def __init__(self, tmp_path: Path) -> None:
        self.table: str | None = None
        self.timer: list[str] | None = None
        self.enabled = True
        self.fail: str | None = None
        self.events: list[str] = []
        self.dir = tmp_path / "admin-access"
        self.manager = aa.AdminAccess(state_dir=self.dir, runner=self)

    @staticmethod
    def _table(path: str) -> str | None:
        text = Path(path).read_text(encoding="utf-8")
        return text.split("\n", 1)[1] if text.startswith("# ") else None

    def _listing(self, table: str) -> str:
        return json.dumps({"nftables": [{"metainfo": {}}, {"table": {"handle": len(self.events), "body": table}}]})

    def __call__(self, argv: Sequence[str]) -> subprocess.CompletedProcess[str]:
        def done(code: int = 0, out: str = "", err: str = "") -> subprocess.CompletedProcess[str]:
            return subprocess.CompletedProcess(list(argv), code, out, err)

        name, action = Path(argv[0]).name, argv[1]
        if name == "unshare":
            table = self._table(argv[-1])
            return done(out=self._listing(table)) if table else done(1, err="syntax error")
        if name == "systemd-run":
            self.events.append("arm")
            if self.fail == "arm":
                return done(1, err="no bus")
            self.timer = list(argv)
            return done()
        if name == "systemctl":
            if action == "is-enabled":
                return done(0 if self.enabled else 1)
            if action == "is-active":
                return done(0 if self.timer else 3)
            if action == "stop":
                self.timer = None
            return done()
        assert name == "nft"
        if action == aa._DELETE_TABLE:
            self.events.append("clear")
            if self.fail == "clear":
                return done(1, err="Error: could not process rule")
            self.table = None
            return done()
        if action == "-f":
            self.events.append(Path(argv[2]).name)
            if self.fail == Path(argv[2]).name:
                return done(1, err="Error: could not process rule")
            self.table = self._table(argv[2])
            return done()
        if self.table is None:
            return done(1, err="Error: No such file or directory")
        if argv[3] == "counter":
            return done(out=json.dumps({"nftables": [{"counter": {"packets": 7}}]}))
        return done(out=self._listing(self.table))

    def fire(self) -> None:
        """시간이 지나 타이머가 돈다."""
        assert self.timer and self.timer[-1] == str(self.dir / "confirmed.nft")
        self.reboot()

    def reboot(self) -> None:
        self.timer = None
        confirmed = self.dir / "confirmed.nft"
        self.table = self._table(str(confirmed)) if confirmed.exists() else None

    def apply(self, target: str) -> aa.Ruleset:
        return self.manager.apply(target, host="alpha", config=CONFIG, proxies=PROXIES)

    def status(self, proxies: tuple[str, ...] | None = PROXIES, config: dict[str, Any] = CONFIG) -> dict[str, Any]:
        return self.manager.status(host="alpha", config=config, proxies=proxies)

    def limited(self) -> list[str]:
        return [item["target"] for item in self.status()["targets"] if item["limited"]]


@pytest.fixture
def server(tmp_path: Path) -> Server:
    return Server(tmp_path)


# --- 등록 ---------------------------------------------------------------------


def test_committed_targets_resolve_to_admin_ports_only() -> None:
    config = registry.load_targets_config()
    hosts = config["hosts"]
    seen = {
        target: aa.guard_for(target, host, config)
        for host in hosts for target in aa.targets_on_host(host, config)
    }
    assert {target: guard.port for target, guard in seen.items() if target in {"storage", "gra", "dagster", *MANAGER}} == {
        "storage": 12105, "gra": 12104, "dagster": 11001, "manager-ui": 12905, "manager-api": 12901,
    }
    apps = {target: guard for target, guard in seen.items() if target not in {"storage", "gra", "dagster", *MANAGER}}
    assert sorted(apps) == ["conc", "forest", "geo", "map", "transport", "weather"]
    assert all(guard.port % 100 == 5 for guard in apps.values())
    for target, guard in seen.items():
        if target in MANAGER:
            continue
        own = registry.target_hosts(target, config)
        others = {str(spec["addr"]) for name, spec in hosts.items() if name not in own}
        # Manager에 등록된 화면만 다른 서버의 Manager가 들여다본다.
        assert set(guard.peers) == (others if set(config["targets"][target]["admin_access"]) == {"container"} else set())


@pytest.mark.parametrize("block", [
    None, {}, [], {"port": 20205, "container": "one-ui"}, {"port": "20205"}, {"port": True}, {"port": 22}, {"port": 70000},
    {"port": 20001}, {"port": 20003}, {"port": 20005}, {"port": 20301}, {"container": "far-ui"}, {"container": "missing"},
    {"port": 20205, "peers": []},
])
def test_registration_rejects_anything_but_one_admin_port(block: Any) -> None:
    config = deepcopy(CONFIG)
    config["targets"]["one"]["admin_access"] = block
    with pytest.raises(TargetsConfigError):
        aa.validate_admin_access_field(config, "one", label="t")


def test_a_screen_port_beside_an_api_port_is_limited_alone() -> None:
    config = deepcopy(CONFIG)
    config["containers"]["one-api"]["expected_ports"].append("20007:20007")
    config["targets"]["one"]["admin_access"] = {"container": "one-api", "port": 20007}
    aa.validate_admin_access_field(config, "one", label="t")
    assert aa.guard_for("one", "alpha", config) == aa.Guard("one", 20007)
    for wrong in (20001, 20003, 20009):
        config["targets"]["one"]["admin_access"]["port"] = wrong
        with pytest.raises(TargetsConfigError):
            aa.validate_admin_access_field(config, "one", label="t")


def test_manager_api_stays_open_to_the_other_servers_only() -> None:
    ui, api = (aa.guard_for(name, "alpha", CONFIG) for name in MANAGER)
    assert ui.peers == () and api.peers == ("192.0.2.20",)
    assert ui.port != api.port


def test_manager_ports_come_from_the_installed_release(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "frontend").mkdir()
    (tmp_path / "deploy/systemd").mkdir(parents=True)
    (tmp_path / "frontend/package.json").write_text('{"scripts": {"start": "next start -p 20905"}}')
    (tmp_path / "deploy/systemd/ktdm-backend.service").write_text("ExecStart=/x uvicorn app --port 20901\n")
    monkeypatch.setattr(registry, "get_project_root", lambda: str(tmp_path))
    assert [aa.guard_for(name, "alpha", CONFIG).port for name in MANAGER] == [20905, 20901]
    (tmp_path / "frontend/package.json").write_text('{"scripts": {"start": "next start"}}')
    with pytest.raises(aa.AdminAccessError):
        aa.guard_for(aa.MANAGER_UI, "alpha", CONFIG)


def test_registration_accepts_the_two_shapes() -> None:
    for target in CONFIG["targets"]:
        aa.validate_admin_access_field(CONFIG, target, label="t")


@pytest.mark.parametrize(("target", "message"), [("none", "등록이 없습니다"), ("far", "beta에 있습니다")])
def test_guard_refuses_other_targets_and_hosts(target: str, message: str) -> None:
    with pytest.raises(aa.AdminAccessError, match=message):
        aa.guard_for(target, "alpha", CONFIG)


@pytest.mark.parametrize("value", ["", " , ", "192.0.2.0/24", "proxy.example.org", "0.0.0.0", "::", "127.0.0.1", "224.0.0.1", "fe80::1",
                                   "::ffff:192.0.2.1", "255.255.255.255", "240.0.0.1", "2001:db8::1%eth0"])
def test_proxy_addresses_must_name_one_machine(value: str) -> None:
    with pytest.raises(aa.AdminAccessError):
        aa.proxies_from_env(value)


def test_proxy_addresses_are_ordered_and_deduplicated() -> None:
    assert aa.proxies_from_env("2001:db8::1, 192.0.2.9,192.0.2.1,192.0.2.9") == ("192.0.2.1", "192.0.2.9", "2001:db8::1")


# --- 규칙 문서 -------------------------------------------------------------------


def test_rules_touch_only_the_admin_ports_of_our_own_table() -> None:
    rules = aa.Ruleset((aa.Guard("one", 20005, ("192.0.2.20",)), aa.Guard("two", 20205)), ("192.0.2.1", "2001:db8::1"))
    text = aa.render(rules)
    assert aa.parse_state(text) == rules
    lines = [line.strip() for line in text.splitlines()[1:]]
    assert "flush" not in text and all(line.split()[-2:] != ["ip", "filter"] for line in lines)
    assert {line for line in lines if line.startswith(("table", "delete"))} == {
        "table inet ktdm_admin_access", "delete table inet ktdm_admin_access", "table inet ktdm_admin_access {"
    }
    # 기본은 통과이고, 막는 줄은 관리 화면 포트에서만 들어가는 chain의 마지막이다.
    hook = lines[lines.index("chain input {") + 1:lines.index("}", lines.index("chain input {"))]
    assert hook == ["type filter hook input priority filter - 10; policy accept;", "tcp dport { 20005, 20205 } jump guard"]
    guard = lines[lines.index("chain guard {") + 1:lines.index("}", lines.index("chain guard {"))]
    assert guard == [
        'iif "lo" accept', "ip saddr 192.0.2.1 accept", "ip6 saddr 2001:db8::1 accept",
        "ip saddr 192.0.2.20 tcp dport 20005 accept", "counter name blocked reject with tcp reset",
    ]


# --- 적용, 확정, 해제 -----------------------------------------------------------------


def test_apply_arms_the_release_before_the_rules_and_expires(server: Server) -> None:
    server.apply("one")
    assert server.events == ["arm", "pending.nft"]
    assert server.timer and f"--on-active={aa.HOLD_SECONDS}" in server.timer and aa.HOLD_SECONDS == 180
    status = server.status()
    assert (status["state"], status["problems"], server.limited()) == ("pending", [], ["one"])
    assert 0 < status["seconds_left"] <= aa.HOLD_SECONDS
    server.fire()
    assert server.table is None and server.status()["state"] == "off"
    with pytest.raises(aa.AdminAccessError, match="확인을 기다리는 규칙이 없습니다"):
        server.manager.confirm()
    server.reboot()
    assert server.table is None


def test_confirm_survives_a_reboot(server: Server) -> None:
    server.apply("one")
    server.manager.confirm()
    assert server.timer is None and server.status()["state"] == "on"
    server.reboot()
    status = server.status()
    assert (status["state"], status["problems"], status["blocked_packets"]) == ("on", [], 7)


def test_a_failed_second_app_keeps_the_first(server: Server) -> None:
    server.apply("one")
    server.manager.confirm()
    server.apply("two")
    assert server.limited() == ["one", "two"]
    server.fire()
    assert server.limited() == ["one"] and server.status()["state"] == "on"


def test_reapplying_a_confirmed_app_changes_nothing(server: Server) -> None:
    server.apply("one")
    server.manager.confirm()
    before = server.table
    server.apply("one")
    server.manager.confirm()
    assert server.table == before and server.limited() == ["one"]


def test_apply_waits_for_the_pending_one(server: Server) -> None:
    server.apply("one")
    with pytest.raises(aa.AdminAccessError, match="확인을 기다리는 규칙"):
        server.apply("two")
    assert server.limited() == ["one"]


@pytest.mark.parametrize("step", ["arm", "pending.nft"])
def test_a_failure_midway_returns_to_the_confirmed_rules(server: Server, step: str) -> None:
    server.apply("one")
    server.manager.confirm()
    before, server.fail = server.table, step
    with pytest.raises(aa.AdminAccessError):
        server.apply("two")
    assert server.table == before and server.timer is None and server.limited() == ["one"]


def test_the_timer_stays_when_the_return_itself_fails(server: Server) -> None:
    server.apply("one")
    server.fail = "clear"
    with pytest.raises(aa.AdminAccessError):
        server.manager.off()
    assert server.timer is not None


class Killed(BaseException):
    """명령이 그 자리에서 죽는다."""


def _confirm_killed_at(server: Server, step: int) -> bool:
    """`confirm`이 부작용(명령 실행, 파일 바꾸기)을 `step`번째 하려는 순간 죽는다. 끝까지 갔으면 참이다."""

    calls, real_replace = 0, aa.os.replace

    def count() -> None:
        nonlocal calls
        calls += 1
        if calls >= step:  # 죽은 뒤에는 뒷정리도 돌지 않는다.
            raise Killed

    def run(argv: Sequence[str]) -> subprocess.CompletedProcess[str]:
        count()
        return server(argv)

    def replace(source: Any, target: Any) -> None:
        count()
        real_replace(source, target)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(server.manager, "_runner", run)
        patch.setattr(aa.os, "replace", replace)
        try:
            server.manager.confirm()
        except Killed:
            return False
    return True


@pytest.mark.parametrize("confirmed_before", [False, True])
def test_a_confirm_killed_at_any_step_ends_released_or_confirmed(tmp_path: Path, confirmed_before: bool) -> None:
    """어디서 죽어도 타이머가 끝나면 걸린 규칙과 확정본이 같고, 재부팅해도 그대로다."""

    ends, finished, step = set(), False, 0
    while not finished:
        step += 1
        server = Server(tmp_path / str(step))
        if confirmed_before:
            server.apply("one")
            server.manager.confirm()
        server.apply("two")
        finished = _confirm_killed_at(server, step)
        if server.timer:
            server.fire()
        assert server.status()["problems"] == [], step
        ends.add(tuple(server.limited()))
        before = server.table
        server.reboot()
        assert server.table == before
    assert step > 5
    assert ends == ({("one",), ("one", "two")} if confirmed_before else {(), ("two",)})


def test_a_timer_that_fires_while_confirming_does_not_win(server: Server, monkeypatch: pytest.MonkeyPatch) -> None:
    server.apply("one")
    write = server.manager._write

    def late(path: Path, text: str) -> None:
        server.table = None  # 확정본이 바뀌기 직전에 타이머가 옛 상태로 돌렸다.
        write(path, text)

    monkeypatch.setattr(server.manager, "_write", late)
    server.manager.confirm()
    assert server.limited() == ["one"] and server.status()["state"] == "on"


def test_rules_that_differ_from_the_file_are_not_kept(server: Server, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(server.manager, "_live", lambda: [])
    with pytest.raises(aa.AdminAccessError, match="예상과 다릅니다"):
        server.apply("one")
    assert server.table is None and server.timer is None


def test_confirm_refuses_rules_that_changed_meanwhile(server: Server) -> None:
    server.apply("one")
    server.table = None
    with pytest.raises(aa.AdminAccessError, match="풀렸거나 바뀌었습니다"):
        server.manager.confirm()
    assert not (server.dir / "confirmed.nft").exists() and server.timer is None


def test_apply_needs_the_boot_unit(server: Server) -> None:
    server.enabled = False
    with pytest.raises(aa.AdminAccessError, match="재부팅하면"):
        server.apply("one")
    assert server.events == [] and server.table is None


def test_off_one_app_or_everything(server: Server) -> None:
    for target in ("one", "two"):
        server.apply(target)
        server.manager.confirm()
    left = server.manager.off("one")
    assert left and [guard.target for guard in left.guards] == ["two"] and server.limited() == ["two"]
    server.reboot()
    assert server.limited() == ["two"]
    with pytest.raises(aa.AdminAccessError, match="걸린 규칙이 없습니다"):
        server.manager.off("one")
    assert server.manager.off() is None and server.table is None
    server.reboot()
    assert server.table is None and server.manager.off() is None


def test_off_works_while_waiting_and_with_a_broken_file(server: Server) -> None:
    server.apply("one")
    assert server.manager.off("one") is None
    assert server.table is None and server.timer is None
    server.apply("one")
    server.manager.confirm()
    (server.dir / "confirmed.nft").write_text("# broken\n", encoding="utf-8")
    server.manager.off()
    assert server.table is None and not (server.dir / "confirmed.nft").exists()


def test_status_reports_drift_and_outdated_registration(server: Server) -> None:
    server.apply("one")
    server.manager.confirm()
    moved = deepcopy(CONFIG)
    moved["containers"]["one-ui"]["connection"] = "http://{host}:20006"
    assert server.status(config=moved)["state"] == "outdated"
    assert server.status(proxies=("192.0.2.2",))["state"] == "outdated"
    gone = deepcopy(CONFIG)
    del gone["targets"]["one"]
    assert server.status(config=gone)["state"] == "outdated"
    with pytest.raises(aa.AdminAccessError, match="등록이 없습니다"):
        server.manager.apply("two", host="alpha", config=gone, proxies=PROXIES)
    server.enabled = False
    assert server.status()["problems"]
    server.enabled, table = True, server.table
    server.table = None
    assert server.status()["state"] == "drift"
    server.manager.off()
    server.table = table
    assert server.status()["state"] == "drift"


# --- 명령과 unit -----------------------------------------------------------------


def test_cli_prints_no_address_and_maps_exit_codes(
    server: Server, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from kor_travel_docker_manager.cli import build_parser

    monkeypatch.setattr(admin_access_cli.admin_access, "AdminAccess", lambda: server.manager)
    monkeypatch.setattr(admin_access_cli.registry, "load_targets_config", lambda: CONFIG)
    monkeypatch.setattr(admin_access_cli.registry, "current_host", lambda config: "alpha")
    monkeypatch.setattr(admin_access_cli.registry, "resolve_target_name", lambda name: name)
    monkeypatch.setattr(admin_access_cli.registry, "root_env_value", lambda name: ",".join(PROXIES))
    monkeypatch.setattr(admin_access_cli.os, "geteuid", lambda: 0, raising=False)

    def run(*argv: str) -> int:
        args = build_parser().parse_args(["admin-access", *argv])
        return int(args.func(args))

    assert run("status") == 0
    assert run("apply", "one") == 0
    assert run("status") == 0 and run("confirm") == 0
    server.table = None
    assert run("status", "--json") == 1
    assert run("apply", "far") == 2 and run("off", "two") == 2
    assert run("off", "all") == 0 and run("off") == 0
    assert not any(address in "".join(capsys.readouterr()) for address in ("192.0.2.1", "192.0.2.20"))
    monkeypatch.setattr(admin_access_cli.os, "geteuid", lambda: 1000, raising=False)
    assert run("status") == 2


@pytest.mark.parametrize("error", [TargetsConfigError("broken"), FileNotFoundError("gone"), yaml.YAMLError("broken")])
@pytest.mark.parametrize("words", [["off"], ["off", "all"], ["off", "ONE"]])
def test_off_needs_no_registration_file(
    server: Server, monkeypatch: pytest.MonkeyPatch, error: Exception, words: list[str]
) -> None:
    from kor_travel_docker_manager import cli

    server.apply("one")
    server.manager.confirm()

    def broken() -> Any:
        raise error

    monkeypatch.setattr(registry, "load_targets_config", broken)
    monkeypatch.setattr(cli, "list_targets", broken)
    monkeypatch.setattr(admin_access_cli.admin_access, "AdminAccess", lambda: server.manager)
    monkeypatch.setattr(admin_access_cli.os, "geteuid", lambda: 0, raising=False)
    assert cli.main(["admin-access", *words]) == 0
    assert server.table is None and not (server.dir / "confirmed.nft").exists()
    assert cli.main(["admin-access", "status"]) == 2


def test_boot_unit_loads_exactly_the_confirmed_file_and_is_installed() -> None:
    unit = configparser.ConfigParser(strict=False, interpolation=None)
    unit.optionxform = str  # type: ignore[assignment,method-assign]
    unit.read(ROOT / "deploy/systemd" / aa.BOOT_UNIT, encoding="utf-8")
    confirmed = str(aa.STATE_DIR / "confirmed.nft")
    assert unit["Service"]["ExecStart"] == f"/usr/sbin/nft -f {confirmed}"
    assert unit["Unit"]["ConditionPathExists"] == confirmed
    assert unit["Unit"]["Before"].split()[0] == "network-pre.target"
    installer = (ROOT / "scripts/install-ktdm-trusted-release").read_text(encoding="utf-8")
    assert f"/etc/systemd/system/{aa.BOOT_UNIT}" in installer
    assert f"units+=({aa.BOOT_UNIT})" in installer
    # 설치가 지금 걸린 규칙을 바꾸지 않는다.
    assert f"start {aa.BOOT_UNIT}" not in installer


def test_pinvi_admin_web_is_a_separate_opt_in_guard(server: Server, monkeypatch: pytest.MonkeyPatch) -> None:
    from kor_travel_docker_manager.cli import build_parser

    config = registry.load_targets_config()
    monkeypatch.setattr(admin_access_cli.os, "geteuid", lambda: 0)
    monkeypatch.setattr(registry, "current_host", lambda config: "n150")
    monkeypatch.setattr(registry, "root_env_value", lambda name: ",".join(PROXIES) if name == aa.PROXY_ENV else "")
    monkeypatch.setattr(aa, "AdminAccess", lambda: server.manager)
    target = "pinvi-admin-web"

    def run(action: str, *targets: str) -> int:
        args = build_parser().parse_args(["admin-access", action, *targets])
        return int(args.func(args))

    assert run("apply", "pinvi") == 2
    assert server.table is None
    assert run("plan", target) == 0
    assert server.table is None
    assert run("apply", target) == 0
    assert run("confirm") == 0
    status = server.manager.status(host="n150", config=config, proxies=PROXIES)
    assert status["state"] == "on" and not status["problems"]
    assert [row for row in status["targets"] if row["limited"]] == [
        {"target": target, "port": 12806, "limited": True, "confirmed": True}
    ]
    guard = aa.guard_for(target, "n150", config)
    assert not guard.peers
    rules = aa.render(aa.Ruleset((guard,), PROXIES))
    assert "tcp dport { 12806 } jump guard" in rules
    assert "12805" not in rules and "12801" not in rules
    assert run("off", target) == 0
    assert server.table is None


@pytest.mark.parametrize(("name", "value"), [
    ("KTDM_DOCKER_NETWORK_MODE", "bridge"),
    ("PINVI_ADMIN_WEB_PORT", "12805"),
    ("PINVI_WEB_PORT", "12806"),
    ("PINVI_API_PORT", "12806"),
])
def test_pinvi_guard_rejects_unsafe_overrides(name: str, value: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(registry, "root_env_value", lambda key: value if key == name else "")
    with pytest.raises(aa.AdminAccessError):
        aa.guard_for("pinvi-admin-web", "n150", registry.load_targets_config())


def test_pinvi_guard_checks_host_and_port_ownership(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(registry, "root_env_value", lambda key: "")
    config = deepcopy(registry.load_targets_config())
    with pytest.raises(aa.AdminAccessError):
        aa.guard_for("pinvi-admin-web", "odroid", config)
    config["containers"]["pinvi-web"]["expected_ports"].append("12806:12806")
    with pytest.raises(aa.AdminAccessError):
        aa.guard_for("pinvi-admin-web", "n150", config)


def test_pinvi_drift_preserves_existing_limits(server: Server, monkeypatch: pytest.MonkeyPatch) -> None:
    env: dict[str, str] = {}
    monkeypatch.setattr(registry, "root_env_value", lambda key: env.get(key, ""))
    config = registry.load_targets_config()
    manager = server.manager
    manager.apply(aa.MANAGER_UI, host="n150", config=config, proxies=PROXIES)
    original = manager.confirm()
    manager.apply("pinvi-admin-web", host="n150", config=config, proxies=PROXIES)
    manager.confirm()
    env["PINVI_ADMIN_WEB_PORT"] = "12805"
    status = manager.status(host="n150", config=config, proxies=PROXIES)
    assert status["state"] == "outdated" and status["problems"]
    with pytest.raises(aa.AdminAccessError):
        manager.apply(aa.MANAGER_API, host="n150", config=config, proxies=PROXIES)
    assert manager.off("pinvi-admin-web") == original
