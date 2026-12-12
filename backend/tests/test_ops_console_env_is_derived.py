"""공용 운영 콘솔 Manager 몫(ADR-73) — 커밋된 파생물과 registry `ops_console`의 결박(`docs/bindings.md` B-11·B-12).

- 앱 API compose env(KT_OPS_*) == `ops_console.derived_environment`(손으로 고친 값·빠진 키·다른 서비스로 샌 토큰이 빨갛다)
- 질의 gateway 출발지 허용 목록·포트·설정 digest == registry 파생값과 파일 내용
- `ops_console.database`·`runtime_roles` == 앱 db-init(compose 기본값)·Map `.env.example`의 이름
- n150 node_exporter: `node` target이 모든 호스트, 정본 compose-mon.yml이 registry 좌표·포트와 같다
- 수집 경보 Telegram이 앱과 같은 두 키를 읽는다
"""

from __future__ import annotations

import copy
import hashlib
import re
from pathlib import Path
from typing import Any

import pytest
import yaml

from kor_travel_docker_manager.services import ops_console, ops_monitor, registry
from kor_travel_docker_manager.services.yaml_strict import load_yaml_rejecting_duplicate_keys

_ROOT = Path(__file__).resolve().parents[2]
_GATEWAY_CONF = _ROOT / "config/prometheus/query-gateway.conf"
_HOST_MONITORING = _ROOT / "deploy/host-monitoring/compose-mon.yml"


def _registry() -> dict[str, Any]:
    return load_yaml_rejecting_duplicate_keys((_ROOT / "config/docker-targets.yml").read_text(encoding="utf-8"))


def _compose() -> dict[str, Any]:
    return yaml.safe_load((_ROOT / "docker-compose.yml").read_text(encoding="utf-8"))


def _env_example() -> dict[str, str]:
    values: dict[str, str] = {}
    for line in (_ROOT / ".env.example").read_text(encoding="utf-8").splitlines():
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            values[key] = value
    return values


def test_the_registry_with_ops_console_blocks_loads() -> None:
    config = _registry()
    registry._validate_targets_config(config, label="test")
    assert {item.app for item in ops_console.apps(config)} == {
        "map", "pinvi", "geo", "weather", "transport", "concierge"}


def test_every_app_api_carries_exactly_the_derived_ops_env() -> None:
    config, services = _registry(), _compose()["services"]
    for item in ops_console.apps(config):
        if item.api_service is None:
            continue
        environment = services[item.api_service]["environment"]
        actual = {key: environment.get(key) for key in ops_console.ENV_KEYS}
        assert actual == ops_console.derived_environment(item, config), item.api_service


def test_ops_secrets_reach_only_the_app_apis() -> None:
    config, services = _registry(), _compose()["services"]
    apis = {item.api_service for item in ops_console.apps(config) if item.api_service}
    for key in (ops_console.ENV_TELEGRAM_BOT_TOKEN, ops_console.ENV_TELEGRAM_CHAT_ID):
        holders = {
            name for name, service in services.items()
            if any(key in str(value) for value in (service.get("environment") or {}).values())
            or key in (service.get("environment") or {})
        }
        assert holders == apis, key
    example = _env_example()
    assert example.get(ops_console.ENV_TELEGRAM_BOT_TOKEN) == ""
    assert example.get(ops_console.ENV_TELEGRAM_CHAT_ID) == ""


def test_the_prometheus_url_is_the_r1_rendering_of_the_gateway_origin() -> None:
    config = _registry()
    by_app = {item.app: ops_console.derived_environment(item, config)[ops_console.ENV_PROMETHEUS_URL]
              for item in ops_console.apps(config)}
    n150 = config["hosts"]["n150"]["addr"]
    assert by_app["map"] == by_app["pinvi"] == "${KT_OPS_PROMETHEUS_URL:-http://127.0.0.1:12107}"
    assert by_app["geo"] == by_app["weather"] == by_app["transport"] == f"${{KT_OPS_PROMETHEUS_URL:-http://{n150}:12107}}"


def test_the_gateway_port_is_one_fact() -> None:
    config, service = _registry(), _compose()["services"][ops_console.QUERY_GATEWAY_SERVICE]
    port = registry.HOST_URL.fullmatch(config["containers"][ops_console.QUERY_GATEWAY_SERVICE]["connection"]).group(1)
    assert config["targets"]["prom"]["consumer_origin"] == f"http://{{host}}:{port}"
    assert service["environment"]["PROM_QUERY_GATEWAY_PORT"] == port
    assert service["ports"] == [f"{port}:{port}"]
    assert f"127.0.0.1:{port}/health" in " ".join(service["healthcheck"]["test"])
    assert config["containers"][ops_console.QUERY_GATEWAY_SERVICE]["expected_ports"] == [f"{port}:{port}"]


def test_the_gateway_allow_list_is_the_registry_derivation() -> None:
    config, service = _registry(), _compose()["services"][ops_console.QUERY_GATEWAY_SERVICE]
    derived = ops_console.query_gateway_allowed_sources(config)
    assert service["environment"][ops_console.QUERY_GATEWAY_SOURCES_ENV] == " ".join(derived)
    assert derived == ["127.0.0.1", config["hosts"]["odroid"]["addr"]]
    # 앱 하나를 n150으로 옮기면(odroid 앱이 0) odroid addr이 빠져야 한다 — 파생이 소비자를 따른다.
    moved = copy.deepcopy(config)
    for target in ("geo", "weather", "transport"):
        moved["targets"][target]["host"] = "n150"
    assert ops_console.query_gateway_allowed_sources(moved) == ["127.0.0.1"]


def test_the_gateway_config_digest_follows_the_file() -> None:
    service = _compose()["services"][ops_console.QUERY_GATEWAY_SERVICE]
    expected = hashlib.sha256(_GATEWAY_CONF.read_bytes()).hexdigest()[:16]
    assert service["environment"]["PROM_QUERY_GATEWAY_CONF_DIGEST"] == expected
    assert any("config/prometheus/query-gateway.conf" in str(v) for v in service["volumes"])


def test_the_gateway_forwards_only_the_two_query_paths() -> None:
    text = _GATEWAY_CONF.read_text(encoding="utf-8")
    blocks = re.findall(r"location = (\S+) \{(.*?)\n        \}", text, flags=re.S)
    forwarded = [path for path, body in blocks if "proxy_pass" in body]
    assert sorted(forwarded) == ["/api/v1/query", "/api/v1/query_range"]
    assert text.count("proxy_pass") == 2
    assert "deny all;" in text and "include /tmp/nginx/allow.conf;" in text
    assert re.search(r"location / \{\s*return 404;", text)


def test_db_names_and_roles_match_the_app_db_init() -> None:
    config, services, example = _registry(), _compose()["services"], _env_example()
    by_app = {item.app: item for item in ops_console.apps(config)}

    def default(service: str, key: str) -> str:
        value = str(services[service]["environment"][key])
        match = re.fullmatch(r"\$\{[A-Z_]+:-(.*)\}", value)
        return match.group(1) if match else value

    assert by_app["geo"].database == default("kor-travel-shared-db-init-geo", "KOR_TRAVEL_GEO_SHARED_DB")
    # geo·concierge: [오늘 DSN 사용자 = db-init 소유 역할, ADR-74 runtime LOGIN 역할]. runtime 역할 이름과 one-shot의 대조는
    # `test_runtime_db_roles.py`가 한다.
    assert by_app["geo"].runtime_roles == (
        default("kor-travel-shared-db-init-geo", "KOR_TRAVEL_GEO_SHARED_APP_USER"), "kor_travel_geo_runtime")
    assert by_app["pinvi"].database == default("kor-travel-shared-db-init-pinvi", "PINVI_POSTGRES_DB")
    # PinVi의 runtime 역할은 운영 root `.env`의 `PINVI_APP_DB_USER`다. compose db-init·`.env.example` 기본값(`pinvi_app`)은
    # 개발 placeholder라 그것에 결박하면 운영 instance에 없는 역할이 registry에 들어간다(bc569771 배포 뒤
    # `ops-monitor provision`이 "runtime role(s) pinvi_app do not exist"로 멈췄다). 운영값은 pinvi-api DSN 사용자 실측
    # (2026-12-12)이고, 개발 기본값과 같지 않다는 사실 자체를 고정한다.
    assert by_app["pinvi"].runtime_roles == ("pinvi_application_runtime",)
    assert default("kor-travel-shared-db-init-pinvi", "PINVI_APP_DB_USER") == example["PINVI_APP_DB_USER"] == "pinvi_app"
    assert by_app["weather"].database == default("kor-travel-shared-db-init-weather", "KOR_TRAVEL_WEATHER_SHARED_APP_DB")
    assert by_app["weather"].runtime_roles == (
        default("kor-travel-shared-db-init-weather", "KOR_TRAVEL_WEATHER_SHARED_APP_USER"),)
    assert by_app["transport"].database == default("kor-travel-shared-db-init-transport",
                                                   "KOR_TRAVEL_TRANSPORT_SHARED_APP_DB")
    assert by_app["transport"].runtime_roles == (
        default("kor-travel-shared-db-init-transport", "KOR_TRAVEL_TRANSPORT_SHARED_APP_USER"),)
    assert by_app["concierge"].database == default("kor-travel-shared-db-init-concierge",
                                                   "KOR_TRAVEL_CONCIERGE_SHARED_DB")
    assert by_app["concierge"].runtime_roles == (
        default("kor-travel-shared-db-init-concierge", "KOR_TRAVEL_CONCIERGE_SHARED_APP_USER"),
        "kor_travel_concierge_runtime")
    assert by_app["map"].database == example["KOR_TRAVEL_MAP_POSTGRES_DB"]
    dsn_user = re.match(r"postgresql\+asyncpg://([^:]+):", example["KOR_TRAVEL_MAP_PG_DSN"]).group(1)
    assert by_app["map"].runtime_roles == (dsn_user,)


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (lambda b: b.update(extra=1), "unknown field"),
        (lambda b: b.update(app="Map!"), "app"),
        (lambda b: b.update(api_service="kor-travel-map-ui-typo"), "api_service"),
        (lambda b: b.update(admin_origin_env="KTDM_PROD_URL_NOWHERE"), "admin_origin_env"),
        (lambda b: b.update(database="Kor-Map"), "database"),
        (lambda b: b.update(runtime_roles=[]), "runtime_roles"),
        (lambda b: b.update(runtime_roles=["a", "a"]), "runtime_roles"),
    ],
)
def test_a_malformed_ops_console_block_is_rejected(mutate: Any, message: str) -> None:
    config = _registry()
    mutate(config["targets"]["map"]["ops_console"])
    with pytest.raises(registry.TargetsConfigError, match=message):
        registry._validate_targets_config(config, label="test")


def test_an_ops_console_app_on_two_hosts_cannot_be_rendered() -> None:
    config = _registry()
    config["targets"]["map"]["host"] = ["n150", "odroid"]
    item = next(app for app in ops_console.apps(config) if app.app == "map")
    with pytest.raises(registry.TargetsConfigError, match="exactly one host"):
        ops_console.derived_environment(item, config)


def test_render_dotenv_never_prints_the_token() -> None:
    config = _registry()
    transport = next(item for item in ops_console.apps(config) if item.app == "transport")
    secret = "123456:super-secret-token-value"
    lines = ops_console.render_dotenv(transport, config, {
        "KTDM_PROD_URL_TRANSPORT": "https://transport-admin.example.org",
        ops_console.ENV_TELEGRAM_BOT_TOKEN: secret,
        ops_console.ENV_TELEGRAM_CHAT_ID: "-100200",
    })
    text = "\n".join(lines)
    assert secret not in text
    assert "KT_OPS_LIVE_ALLOWED_ORIGINS=https://transport-admin.example.org" in lines
    assert "KT_OPS_TELEGRAM_CHAT_ID=-100200" in lines
    assert "KT_OPS_APP=transport" in lines
    assert any(line.startswith("# KT_OPS_TELEGRAM_BOT_TOKEN=") and ": set" in line for line in lines)
    empty = ops_console.render_dotenv(transport, config, {})
    assert any("EMPTY" in line for line in empty)


def test_the_watchdog_reads_the_same_two_telegram_keys() -> None:
    watchdog = yaml.safe_load((_ROOT / "config/plane-watchdog.yml").read_text(encoding="utf-8"))
    telegram = watchdog["notifiers"]["telegram"]
    assert telegram["token_env"] == ops_console.ENV_TELEGRAM_BOT_TOKEN
    assert telegram["chat_id_env"] == ops_console.ENV_TELEGRAM_CHAT_ID


def test_node_exporter_runs_on_every_host_from_the_committed_stack() -> None:
    config = _registry()
    assert registry.target_hosts("node", config) == frozenset(config["hosts"])
    stack = yaml.safe_load(_HOST_MONITORING.read_text(encoding="utf-8"))
    node = config["targets"]["node"]
    container = config["containers"]["kor-travel-node-exporter"]
    assert stack["name"] == node["external_project"]["project"] == container["external_project"]
    assert node["external_project"]["config_files"] == [_HOST_MONITORING.name]
    service = stack["services"][container["compose_service"]]
    assert service["container_name"] == container["name"]
    port = registry.HOST_URL.fullmatch(container["connection"]).group(1)
    assert f"--web.listen-address=0.0.0.0:{port}" in service["command"]
    assert re.search(r"@sha256:[0-9a-f]{64}$", service["image"])
    # 상대 경로·env 보간이 없다 — project 디렉터리가 어디든 렌더가 같다(`$$`는 regex의 `$` escape).
    raw = "\n".join(line for line in _HOST_MONITORING.read_text(encoding="utf-8").splitlines()
                    if not line.lstrip().startswith("#"))
    assert "env_file" not in raw and re.search(r"(?<!\$)\$\{", raw) is None
    assert all(str(volume).startswith("/") for volume in service["volumes"])


def test_ops_monitor_sql_defines_every_function_as_a_pinned_security_definer() -> None:
    sql = ops_monitor.provision_sql("kor_travel_map", ["ktm_feature_service"])
    bodies = re.split(r"CREATE OR REPLACE FUNCTION ", sql)[1:]
    assert {body.split("(", 1)[0].replace('"', "") for body in bodies} == {
        f"ops_monitor.{name}" for name in ops_monitor.FUNCTIONS}
    for body in bodies:
        header = body.split("AS $", 1)[0]
        assert "SECURITY DEFINER" in header and "SET search_path = pg_catalog, pg_temp" in header, header


@pytest.mark.parametrize("name", ["Kor", "a-b", "x;drop", "", "a" * 64, 'a"b'])
def test_ops_monitor_rejects_identifiers_it_would_have_to_escape(name: str) -> None:
    with pytest.raises(ops_monitor.OpsMonitorError):
        ops_monitor.provision_sql(name, ["role"])
    with pytest.raises(ops_monitor.OpsMonitorError):
        ops_monitor.provision_sql("db", [name])


def test_a_half_done_telegram_migration_is_warned_without_values() -> None:
    old_set = {"PINVI_TELEGRAM_BOT_TOKEN_DEFAULT": "123:secret"}
    warnings = ops_console.telegram_migration_warnings(lambda name: old_set.get(name, ""))
    assert len(warnings) == 1 and ops_console.ENV_TELEGRAM_BOT_TOKEN in warnings[0]
    assert "123:secret" not in warnings[0]
    done = {**old_set, ops_console.ENV_TELEGRAM_BOT_TOKEN: "x", ops_console.ENV_TELEGRAM_CHAT_ID: "y"}
    assert ops_console.telegram_migration_warnings(lambda name: done.get(name, "")) == []
    assert ops_console.telegram_migration_warnings(lambda name: "") == []


def test_the_retired_chat_key_is_warned_until_removed_without_values() -> None:
    """2026-12-12: `KT_OPS_TELEGRAM_*`가 두 호스트에서 살아 있다 — 옛 chat 키는 읽는 곳이 없고, 남아 있으면 지우라고 경고한다."""
    live = {ops_console.ENV_TELEGRAM_BOT_TOKEN: "x", ops_console.ENV_TELEGRAM_CHAT_ID: "-100200",
            "KTDM_ALERT_TELEGRAM_CHAT_ID": "-100999"}
    warnings = ops_console.telegram_migration_warnings(lambda name: live.get(name, ""))
    assert len(warnings) == 1
    assert "retired KTDM_ALERT_TELEGRAM_CHAT_ID" in warnings[0] and "(set)" in warnings[0]
    assert "-100999" not in warnings[0] and "-100200" not in warnings[0]
    # 정본이 비어 있으면 그 사실도 같은 줄에 — 지우기 전에 옮겨야 한다.
    half = {"KTDM_ALERT_TELEGRAM_CHAT_ID": "-100999"}
    (line,) = ops_console.telegram_migration_warnings(lambda name: half.get(name, ""))
    assert "EMPTY" in line and "-100999" not in line
    # 지우면 조용하다.
    removed = {k: v for k, v in live.items() if k != "KTDM_ALERT_TELEGRAM_CHAT_ID"}
    assert ops_console.telegram_migration_warnings(lambda name: removed.get(name, "")) == []


def test_nothing_reads_the_retired_chat_key() -> None:
    """퇴역 키는 경고 목록에만 남는다 — 설정·compose·코드가 다시 읽기 시작하면 빨갛다."""
    root = Path(__file__).resolve().parents[2]
    files = [path for base in ("backend/src", "config", "scripts", "deploy", "docker", "frontend/src") for path in (root / base).rglob("*")]
    files += list(root.glob("docker-compose*.yml"))
    readers = sorted(
        path.relative_to(root).as_posix()
        for path in files
        if path.is_file() and "__pycache__" not in path.parts
        and "KTDM_ALERT_TELEGRAM_CHAT_ID" in path.read_text(encoding="utf-8", errors="ignore")
    )
    # 퇴역 목록을 정의하는 모듈만 이름을 가진다(위치가 아니라 역할 — 그 모듈이 옮겨 가면 그 경로로 바뀐다).
    defining = Path(ops_console.__file__).resolve().relative_to(root).as_posix()
    assert set(readers) <= {defining}, readers


def test_the_gateway_container_is_hardened() -> None:
    service = _compose()["services"][ops_console.QUERY_GATEWAY_SERVICE]
    assert service["read_only"] is True
    assert service["cap_drop"] == ["ALL"]
    assert "no-new-privileges:true" in service["security_opt"]
    assert any(str(mount).startswith("/tmp") for mount in service["tmpfs"])
    assert service["user"] == "101:101"
    text = _GATEWAY_CONF.read_text(encoding="utf-8")
    assert re.findall(r"proxy_pass (\S+);", text) == [
        "http://127.0.0.1:${PROMETHEUS_PORT}/api/v1/query",
        "http://127.0.0.1:${PROMETHEUS_PORT}/api/v1/query_range",
    ]


def test_the_prerequisites_doc_names_the_registry_roles() -> None:
    """`docs/ops-console-prerequisites.md` §3.1의 앱별 DB·역할 줄이 registry와 같다(사람이 읽는 표가 drift하지 않게)."""

    text = (_ROOT / "docs/ops-console-prerequisites.md").read_text(encoding="utf-8")
    line = re.search(r"앱별 DB·runtime 역할은 registry `ops_console`이 정본이다:(.*?)\(앱 db-init", text, re.S)
    assert line is not None
    pairs = re.findall(r"(\w+)\s+`(\w+)`/`(\w+)`", line.group(1))
    by_app = {item.app: item for item in ops_console.apps(_registry())}
    assert {app: (db, role) for app, db, role in pairs} == {
        app: (item.database, item.runtime_roles[0]) for app, item in by_app.items()}
