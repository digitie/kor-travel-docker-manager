"""중앙 Prometheus의 경보 규칙과 그 배선(ADR-70).

- 규칙 사본(`config/prometheus/rules/*.yml`)이 고르는 job 이름은 registry 파생 job이어야 한다 — 아니면 규칙은 조용히
  아무것도 고르지 않는다(weather 규칙의 `kor-travel-weather-dagster`는 `metrics_job`이 맞춘다).
- 규칙 디렉터리가 Prometheus에 붙고 `rule_files`가 그것을 읽는다.
- bearer 토큰 job(`metrics_bearer_secret`)의 credentials 파일은 `prometheus` 서비스의 compose secret이다(값은 root `.env`).
"""

from __future__ import annotations

import copy
import re
from itertools import product
from pathlib import Path
from typing import Any

import pytest
import yaml

from kor_travel_docker_manager.services import c6c_deployment, prometheus_targets, registry
from kor_travel_docker_manager.services._common.yaml_strict import (
    load_yaml_rejecting_duplicate_keys,
)

_ROOT = Path(__file__).resolve().parents[2]
_RULES_DIR = _ROOT / "config" / "prometheus" / "rules"
_JOB_MATCHER = re.compile(r'\bjob\s*(=~|=)\s*"([^"]*)"')
# 사본 머리 `# source: <repo>@<40자 sha> <정본 경로>` — 사본 파일 이름은 `<repo>.yml`(geo·weather·이후 pinvi 등 디렉터리 전체).
_SOURCE = re.compile(r"^# source: ([a-z0-9-]+)@([0-9a-f]{40}) ([\w./-]+\.ya?ml)$", re.MULTILINE)


def _registry() -> dict[str, Any]:
    return load_yaml_rejecting_duplicate_keys((_ROOT / "config/docker-targets.yml").read_text(encoding="utf-8"))


def _rule_files() -> list[Path]:
    files = sorted(_RULES_DIR.glob("*.yml"))
    assert files, "규칙 파일이 하나도 없다 — 아래 대조가 항진이다"
    return files


def _exprs(path: Path) -> list[str]:
    document = load_yaml_rejecting_duplicate_keys(path.read_text(encoding="utf-8"))
    return [str(rule["expr"]) for group in document["groups"] for rule in group["rules"]]


#: 규칙이 경로 label로 점검 경로를 빼는 앱. weather와 pinvi는 앱이 점검 경로를 세지 않고 map은 `surface`로 고른다.
_ROUTE_RULES = {"kor-travel-concierge": "path", "kor-travel-forest": "route", "kor-travel-geo": "route", "kor-travel-transport": "route"}


@pytest.mark.parametrize(("app", "label"), _ROUTE_RULES.items())
def test_a_failing_readiness_check_is_not_counted_as_a_server_error(app: str, label: str) -> None:
    """`/readyz`는 의존 서비스가 끊기면 503을 준다. 그것은 준비 상태 경보가 알리므로 5xx 경보에 다시 세지 않는다."""

    excluded = [value for expr in _exprs(_RULES_DIR / f"{app}.yml") if "5.." in expr
                for value in re.findall(rf'\b{label}!~"([^"]*)"', expr)]
    assert excluded, "5xx 규칙이 경로를 거르지 않는다"
    for pattern in excluded:
        for route in ("/health", "/readyz"):
            assert re.fullmatch(pattern, route), (app, route)
        for route in ("/v1/service/places", "/v1/admin/readyz-report", "/readyz/extra", ""):
            assert not re.fullmatch(pattern, route), (app, route)


def _compose_prometheus() -> dict[str, Any]:
    compose = yaml.safe_load((_ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
    return compose


def test_every_job_a_rule_selects_is_a_derived_job() -> None:
    jobs = {job["job_name"] for job in prometheus_targets.derived_scrape_configs(_registry())}
    seen = 0
    for path in _rule_files():
        for expr in _exprs(path):
            for operator, value in _JOB_MATCHER.findall(expr):
                seen += 1
                if operator == "=":
                    assert value in jobs, (path.name, expr)
                else:
                    assert any(re.fullmatch(value, job) for job in jobs), (path.name, expr)
    assert seen >= 5, seen  # 하한은 본 것에 — 패턴이 빗나가면 위 대조가 항진이다


def test_weather_rules_need_both_weather_jobs() -> None:
    """weather 규칙의 수집 job 둘(API·code-server)이 registry 파생물에 있다 — 하나를 빼면(또는 이름을 되돌리면) 빨강."""

    config = _registry()
    jobs = {job["job_name"] for job in prometheus_targets.derived_scrape_configs(config)}
    assert {"kor-travel-weather-api", "kor-travel-weather-dagster"} <= jobs
    reverted = copy.deepcopy(config)
    del reverted["containers"]["kor-travel-weather-dagster-code-server"]["metrics_job"]
    reverted_jobs = {job["job_name"] for job in prometheus_targets.derived_scrape_configs(reverted)}
    assert "kor-travel-weather-dagster" not in reverted_jobs


def test_every_rule_copy_names_its_source_commit() -> None:
    """디렉터리의 모든 사본(`<repo>.yml`)이 머리에 자기 저장소의 정본 commit을 한 줄로 적는다 — 새 사본(pinvi 등)도 목록 수정 없이 검사된다."""

    files = _rule_files()
    assert {path.name for path in files} >= {"kor-travel-weather.yml", "kor-travel-geo.yml"}
    for path in files:
        text = path.read_text(encoding="utf-8")
        sources = _SOURCE.findall(text)
        assert len(sources) == 1, (path.name, "머리에 `# source: <repo>@<40자 sha> <정본 경로>` 한 줄이 없다")
        repo, sha, source_path = sources[0]
        assert repo == path.stem, (path.name, repo)
        assert sha != "0" * 40
        assert source_path == ("infra/prometheus/alerts.yml" if repo == "pinvi" else "deploy/prometheus/alerts.yml")
        assert text.index("# source: ") < text.index("groups:"), path.name


def test_rule_directory_is_mounted_and_loaded() -> None:
    prometheus = load_yaml_rejecting_duplicate_keys((_ROOT / "config/prometheus/prometheus.yml").read_text(encoding="utf-8"))
    assert prometheus["rule_files"] == ["/etc/prometheus/rules/*.yml"]
    service = _compose_prometheus()["services"]["prometheus"]
    assert "./config/prometheus/rules:/etc/prometheus/rules:ro" in [str(volume) for volume in service["volumes"]]
    binds = _registry()["compose_binds"]["prometheus"]
    assert {"container_path": "/etc/prometheus/rules", "read_only": True, "source": "./config/prometheus/rules"} in binds


def test_inactive_scrape_tokens_are_not_required_for_deployment() -> None:
    _check_scrape_credentials(_compose_prometheus())


def _check_scrape_credentials(compose: dict[str, Any]) -> None:
    env = {
        secret["environment"]: "test-only"
        for secret in compose["secrets"].values()
        if "environment" in secret
    }
    validate = c6c_deployment._validate_candidate_external_resource_references
    pending = compose.get("x-pending-secrets", {})
    for entry in pending.values():
        assert entry["environment"] not in env
    validate(compose, services=compose["services"], environment=env)
    for mount in compose["services"]["prometheus"]["secrets"]:
        alias = mount["source"]
        key = compose["secrets"][alias]["environment"]
        without = env.copy()
        del without[key]
        with pytest.raises(c6c_deployment.ComposeCandidateContractError, match=rf"{re.escape(alias)} environment is unresolved"):
            validate(compose, services=compose["services"], environment=without)


def test_bearer_jobs_read_a_prometheus_compose_secret() -> None:
    config = _registry()
    compose = _compose_prometheus()
    fragments = prometheus_targets.scrape_fragments(config)
    for field, mounts in fragments["services"]["prometheus"].items():
        actual = compose["services"]["prometheus"].get(field, [])
        assert sorted(actual, key=lambda m: m["target"]) == sorted(mounts, key=lambda m: m["target"])
    service_secrets = {item["target"]: item["source"] for item in compose["services"]["prometheus"].get("secrets", [])}
    with_secret = {
        name: spec["metrics_bearer_secret"] for name, spec in config["containers"].items()
        if spec.get("metrics_bearer_secret")
    }
    assert with_secret == {
        "kor-travel-geo-api": "kor-travel-geo-metrics-token",
        "kor-travel-weather-api": "kor-travel-weather-metrics-token",
        "kor-travel-map-api": "kor-travel-map-metrics-token",
        "kor-travel-transport-backend": "kor-travel-transport-metrics-token",
        "kor-travel-forest-backend": "kor-travel-forest-metrics-token",
        "pinvi-api": "pinvi-metrics-token",
    }
    pending = {
        item["target"]: item["source"]
        for item in compose["services"]["prometheus"].get("x-pending-metrics-secrets", [])
    }
    assert not pending.keys() & service_secrets.keys()
    own = prometheus_targets.MANAGER_BEARER_SECRET
    assert compose["secrets"][own] == {"environment": prometheus_targets.MANAGER_METRICS_TOKEN_ENV}
    assert pending.keys() | service_secrets.keys() == {*with_secret.values(), own}
    for name, secret in with_secret.items():
        mounts = service_secrets if config["containers"][name].get("metrics_enabled", True) else pending
        assert mounts.get(secret) == secret
        declarations = compose["secrets"] if mounts is service_secrets else compose["x-pending-secrets"]
        assert secret in declarations
    assert not compose["secrets"].keys() & compose.get("x-pending-secrets", {}).keys()
    assert pending.keys() == compose.get("x-pending-secrets", {}).keys()
    for job in prometheus_targets.derived_scrape_configs(config):
        authorization = job.get("authorization")
        if authorization:
            assert job["follow_redirects"] is False
            assert authorization["type"] == "Bearer"
            target = authorization["credentials_file"].removeprefix(prometheus_targets.SECRETS_DIR + "/")
            assert target in service_secrets
        else:
            assert "follow_redirects" not in job


@pytest.mark.parametrize("replacement", ["", "    follow_redirects: true\n", '    follow_redirects: "false"\n'])
def test_bearer_redirect_policy_cannot_drift(replacement: str) -> None:
    from kor_travel_docker_manager.services import prometheus_stage as stage

    files = {p: (_ROOT / p).read_text() for p in (stage.COMPOSE, stage.CONFIG, stage.REGISTRY)}
    original = files[stage.CONFIG]
    matches = list(re.finditer(r"^    follow_redirects: false\n", original, re.MULTILINE))
    assert matches
    for match in matches:
        files[stage.CONFIG] = original[:match.start()] + replacement + original[match.end():]
        with pytest.raises(ValueError, match="drift"):
            stage.check_sources(files)


def test_the_prometheus_port_is_the_registry_metrics_port() -> None:
    config = _registry()
    assert prometheus_targets.prometheus_port(config) == config["containers"]["prometheus"]["metrics_port"] == 12102
    # 자기 수집 job도 같은 포트다 — 수집 경보와 자기 수집이 다른 포트를 보지 않는다.
    job = next(job for job in prometheus_targets.derived_scrape_configs(config) if job["job_name"] == "prometheus")
    assert job["static_configs"] == [{"targets": ["127.0.0.1:12102"], "labels": {"host": "n150"}}]


def test_the_prometheus_port_falls_back_to_the_connection_port() -> None:
    config = copy.deepcopy(_registry())
    spec = config["containers"]["prometheus"]
    del spec["metrics_port"]
    spec["connection"] = "http://{host}:12345"
    assert prometheus_targets.prometheus_port(config) == 12345


def test_prometheus_listens_on_loopback_only_without_the_lifecycle_api() -> None:
    """ADR-73 후속(적대 리뷰 #691): UI·전체 API·인증 없는 `/-/quit`·`/-/reload`를 LAN·공개 host에 열지 않는다.

    host network라 `ports:`는 문서일 뿐이고 실제 경계는 `--web.listen-address`다 — 둘 다 loopback이어야 한다.
    """
    services = _compose_prometheus()["services"]
    # 이름이 아니라 이미지로 고른다 — 다른 이름의 Prometheus(옛 weather Prometheus처럼)가 다시 붙어도 같은 경계를 지킨다.
    prometheuses = {name: spec for name, spec in services.items() if "prom/prometheus" in str(spec.get("image", ""))}
    assert "prometheus" in prometheuses, sorted(prometheuses)
    for name, service in prometheuses.items():
        command = [str(arg) for arg in service.get("command") or []]
        assert not any(arg.startswith("--web.enable-lifecycle") for arg in command), (name, command)
        assert not any(arg.startswith("--web.enable-admin-api") for arg in command), (name, command)
        listen = [arg for arg in command if arg.startswith("--web.listen-address=")]
        assert len(listen) == 1 and listen[0].startswith("--web.listen-address=127.0.0.1:"), (name, listen)
        assert all(str(port).startswith("127.0.0.1:") for port in service.get("ports") or []), (name, service.get("ports"))
    service = prometheuses["prometheus"]
    assert [str(port) for port in service["ports"]] == ["127.0.0.1:${PROMETHEUS_PORT:-12102}:${PROMETHEUS_PORT:-12102}"]


def test_the_registry_does_not_advertise_a_lan_or_public_prometheus() -> None:
    """다른 호스트의 Manager가 원격 HTTP 관측으로 loopback Prometheus를 `unreachable`로 띄우지 않고, 공개 host 링크도 없다."""
    spec = _registry()["containers"]["prometheus"]
    assert "http://" not in spec["connection"] and "https://" not in spec["connection"]
    assert "prod_url_env" not in spec
    assert spec["expected_ports"] == []


@pytest.mark.parametrize("field", ["metrics_job", "metrics_bearer_secret"])
@pytest.mark.parametrize("value", ["Upper", "", 1, "has space"])
def test_registry_rejects_bad_metrics_names(field: str, value: Any) -> None:
    config = _registry()
    config["containers"]["kor-travel-weather-api"][field] = value
    with pytest.raises(registry.TargetsConfigError, match=field):
        registry._validate_targets_config(config, label="test")


@pytest.mark.parametrize("field", ["metrics_job", "metrics_bearer_secret"])
def test_metrics_names_need_a_metrics_path(field: str) -> None:
    config = _registry()
    container = next(name for name, spec in config["containers"].items() if not spec.get("metrics_path"))
    config["containers"][container][field] = "something"
    with pytest.raises(registry.TargetsConfigError, match=field):
        registry._validate_targets_config(config, label="test")


def test_a_metrics_job_that_collides_is_rejected() -> None:
    config = _registry()
    config["containers"]["kor-travel-weather-dagster-code-server"]["metrics_job"] = "kor-travel-weather-api"
    with pytest.raises(registry.TargetsConfigError, match="unique"):
        prometheus_targets.derived_scrape_configs(config)


def test_ci_checks_with_the_production_prometheus_image() -> None:
    """CI promtool 이미지 == compose `prometheus` 기본 이미지(다른 버전으로 검사하면 운영에서 깨지는 규칙을 놓친다)."""

    service = _compose_prometheus()["services"]["prometheus"]
    default = re.fullmatch(r"\$\{PROMETHEUS_IMAGE:-([^}]+)\}", service["image"])
    assert default, service["image"]
    workflow = (_ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    used = re.findall(r"(prom/prometheus:\S+) check config", workflow)
    assert used == [default.group(1)], used


def test_the_weather_api_is_scraped_at_its_own_interval() -> None:
    """weather API `/metrics`는 수집마다 DB를 읽는다 — weather 자신의 주기(30초)로, 전역(15초)으로 두 배 읽지 않는다."""

    jobs = {job["job_name"]: job for job in prometheus_targets.derived_scrape_configs(_registry())}
    assert jobs["kor-travel-weather-api"]["scrape_interval"] == "30s"
    assert "scrape_interval" not in jobs["kor-travel-weather-dagster"]


@pytest.mark.parametrize("value", ["5s", "30", "1h", 30, "0m", "30 s"])
def test_registry_rejects_a_bad_metrics_interval(value: Any) -> None:
    config = _registry()
    config["containers"]["kor-travel-weather-api"]["metrics_interval"] = value
    with pytest.raises(registry.TargetsConfigError, match="metrics_interval"):
        registry._validate_targets_config(config, label="test")


@pytest.mark.parametrize(
    ("name", "host", "port", "path", "source"),
    [
        ("kor-travel-geo-api", "odroid", 12501, "/metrics", "KOR_TRAVEL_GEO_METRICS_TOKEN"),
        ("kor-travel-map-api", "n150", 12701, "/metrics", "KOR_TRAVEL_MAP_API_METRICS_TOKEN"),
        ("pinvi-api", "n150", 12801, "/metrics", "PINVI_METRICS_TOKEN"),
        ("kor-travel-concierge-api", "n150", 12601, "/metrics", None),
        ("kor-travel-transport-backend", "odroid", 12302, "/v1/ops/metrics", "TRANSPORT_METRICS_TOKEN"),
        ("kor-travel-forest-backend", "n150", 12402, "/v1/ops/metrics", "FOREST_METRICS_TOKEN"),
    ],
)
def test_staged_scrape(name: str, host: str, port: int, path: str, source: str | None) -> None:
    config = _registry()
    spec = config["containers"][name]
    # 전환한 앱도 보류·활성 양쪽을 계속 검사한다. 실제 상태는 커밋한 파생 설정과 대조한다.
    enabled = spec.get("metrics_enabled", True)
    spec["metrics_enabled"] = False
    assert name not in {job["job_name"] for job in prometheus_targets.derived_scrape_configs(config)}
    spec["metrics_enabled"] = True
    registry._validate_targets_config(config, label="test")
    jobs = {job["job_name"]: job for job in prometheus_targets.derived_scrape_configs(config)}
    job = jobs[name]
    addr = "127.0.0.1" if host == "n150" else config["hosts"][host]["addr"]
    assert job["metrics_path"] == path
    assert job["static_configs"] == [{"targets": [f"{addr}:{port}"], "labels": {"host": host}}]
    assert host in {row["labels"]["host"] for row in jobs["kor-travel-node-exporter"]["static_configs"]}
    if name in {"kor-travel-transport-backend", "kor-travel-forest-backend"}:
        assert job["scrape_interval"] == "30s"
    if source:
        secret = spec["metrics_bearer_secret"]
        declarations = _compose_prometheus()["secrets" if enabled else "x-pending-secrets"]
        assert declarations[secret] == {"environment": source}
        assert job["authorization"] == {"type": "Bearer", "credentials_file": f"/run/secrets/{secret}"}
    else:
        assert "authorization" not in job


@pytest.mark.parametrize("value", ["false", 0, None])
def test_metrics_enabled_requires_boolean(value: Any) -> None:
    config = _registry()
    config["containers"]["kor-travel-map-api"]["metrics_enabled"] = value
    with pytest.raises(registry.TargetsConfigError, match="metrics_enabled"):
        registry._validate_targets_config(config, label="test")


@pytest.mark.parametrize("states", product((False, True), repeat=3))
def test_scrape_transitions_preserve_unrelated_jobs_and_credentials(states: tuple[bool, ...]) -> None:
    names = ("kor-travel-map-api", "kor-travel-transport-backend", "kor-travel-concierge-api")
    config = _registry()
    baseline = [j for j in prometheus_targets.derived_scrape_configs(config) if j["job_name"] not in names]
    for name, enabled in zip(names, states, strict=True):
        config["containers"][name]["metrics_enabled"] = enabled
    registry._validate_targets_config(config, label="test")
    fragments = prometheus_targets.scrape_fragments(config)
    jobs = fragments["scrape_configs"]
    assert [j for j in jobs if j["job_name"] not in names] == baseline
    added = {j["job_name"] for j in jobs if j["job_name"] in names}
    assert added == {name for name, value in zip(names, states, strict=True) if value}
    mounts = fragments["services"]["prometheus"]
    active = {m["target"] for m in mounts["secrets"]}
    inactive = {m["target"] for m in mounts["x-pending-metrics-secrets"]}
    assert not active & inactive
    assert "kor-travel-weather-metrics-token" in active
    for name in names[:2]:
        secret = config["containers"][name]["metrics_bearer_secret"]
        assert secret in (active if name in added else inactive)
    assert all(j["follow_redirects"] is False for j in jobs if "authorization" in j)
    assert all(set(j["authorization"]) == {"type", "credentials_file"} for j in jobs if "authorization" in j)

    # 사본을 먼저 싣지 않는다. 수집만 켠 각 후보의 최상위 선언도 실제 후보 검사기로 확인한다.
    compose = _compose_prometheus()
    service = compose["services"]["prometheus"]
    service.update(mounts)
    pending = compose.setdefault("x-pending-secrets", {})
    declarations = compose["secrets"]
    for alias in sorted(active | inactive):
        source = declarations.pop(alias) if alias in declarations else pending.pop(alias)
        (declarations if alias in active else pending)[alias] = source
    _check_scrape_credentials(compose)


def test_shared_scrape_secret_is_rejected_even_when_pending() -> None:
    config = _registry()
    config["containers"]["kor-travel-map-api"]["metrics_bearer_secret"] = "kor-travel-weather-metrics-token"
    with pytest.raises(registry.TargetsConfigError, match="distinct"):
        prometheus_targets.scrape_fragments(config)


def test_ci_provides_only_dummy_scrape_credentials() -> None:
    workflow = load_yaml_rejecting_duplicate_keys((_ROOT / ".github/workflows/ci.yml").read_text())
    step = workflow["jobs"]["prometheus"]["steps"][-1]["run"]
    aliases = {spec["metrics_bearer_secret"] for spec in _registry()["containers"].values()
               if spec.get("metrics_bearer_secret")}
    assert set(re.findall(r"[a-z][a-z-]+-metrics-token", step)) == {*aliases, prometheus_targets.MANAGER_BEARER_SECRET}
    assert "ci-placeholder" in step and "secrets." not in step


def test_single_target_promotions_are_order_independent() -> None:
    from kor_travel_docker_manager.services import prometheus_stage as stage

    files = {p: (_ROOT / p).read_text() for p in (stage.COMPOSE, stage.CONFIG, stage.REGISTRY)}
    pending = [app for app, job in stage.TARGETS.items()
               if _registry()["containers"][job].get("metrics_enabled") is False]
    final = []
    for order in (pending, reversed(pending)):
        current = files
        for app in order:
            updated = stage.enable_scrape(current, app)
            _check_scrape_credentials(yaml.safe_load(updated[stage.COMPOSE]))
            assert (updated[stage.COMPOSE] == current[stage.COMPOSE]) == (app == "concierge")
            current = updated
        final.append(current)
    assert final[0] == final[1]
    for app in stage.TARGETS:
        with pytest.raises(ValueError, match="pending"):
            stage.enable_scrape(final[0], app)


def test_prometheus_stage_rejects_drift_and_premature_import() -> None:
    from kor_travel_docker_manager.services import prometheus_stage as stage

    files = {p: (_ROOT / p).read_text() for p in (stage.COMPOSE, stage.CONFIG, stage.REGISTRY)}
    jobs = stage.check_sources(files)
    body = (_ROOT / "deploy/prometheus/alerts.yml").read_text()
    sha = "a" * 40
    copy = stage.rule_copy("manager", sha, body, jobs)
    assert copy == f"# source: kor-travel-docker-manager@{sha} deploy/prometheus/alerts.yml\n{body}"
    with pytest.raises(ValueError, match="registration"):
        stage.rule_copy("manager", sha, body, [])
    with pytest.raises(ValueError, match="unknown job"):
        stage.rule_copy("manager", sha, body.replace('job="kor-travel-node-exporter"', 'job="bad"'), jobs)
    with pytest.raises(ValueError, match="header"):
        stage.rule_copy("manager", sha, copy, jobs)
    with pytest.raises(ValueError, match="commit"):
        stage.rule_copy("manager", "HEAD", body, jobs)
    files[stage.CONFIG] = files[stage.CONFIG].replace("127.0.0.1:12901", "127.0.0.1:1")
    with pytest.raises(ValueError, match="drift"):
        stage.check_sources(files)


@pytest.mark.parametrize(
    "selector",
    [
        "up",
        'up{job!="kor-travel-docker-manager"}',
        'up{job!~"kor-travel-geo-.*"}',
        'up{job=~".*"}',
        'up{job=~"kor-travel-docker-manager|future-app"}',
        'up{job="kor-travel-geo-api"}',
        'up{job="kor-travel-node-exporter"}',
        'up{job="kor-travel-docker-manager",job!="bad"}',
        'up{exported_job="kor-travel-docker-manager"}',
        'up{job="kor-travel-docker-manager"} or up',
    ],
)
def test_rule_copy_requires_scoped_scrape_selector(selector: str) -> None:
    from kor_travel_docker_manager.services import prometheus_stage as stage

    jobs = prometheus_targets.derived_scrape_configs(_registry())
    body = (_ROOT / "deploy/prometheus/alerts.yml").read_text()
    changed = body.replace('up{job="kor-travel-docker-manager"} == 0', selector + " == 0", 1)
    assert changed != body
    with pytest.raises(ValueError):
        stage.rule_copy("manager", "a" * 40, changed, jobs)


@pytest.mark.parametrize(
    "extra",
    [
        "or up == 0",
        "< up",
        "* up",
        '< 0.7 * up{job="kor-travel-geo-api"}',
        "or sum(rate(other_total[5m])) > 0",
        'or up{job="kor-travel-geo-api"} == 0',
        'or up{job="kor-travel-node-exporter"} == 0',
        'or up{job!="other"} == 0',
        'or up == 0 # job="kor-travel-docker-manager"',
        'or up{note=\'job="kor-travel-docker-manager"\'} == 0',
        'or sum == 0',
        'or {job="kor-travel-docker-manager"} == 0',
        'or up{job="kor-travel-docker-manager"} @ end()',
        'or up{job="kor-travel-docker-manager"} offset 1w == 0',
        'or up{job="kor-travel-docker-manager"} offset -1d == 0',
        'or up{job="kor-travel-geo-api"} offset 1d == 0',
        "or up offset 1d == 0",
    ],
)
def test_rule_copy_checks_each_operand_even_with_valid_sibling(extra: str) -> None:
    from kor_travel_docker_manager.services import prometheus_stage as stage

    jobs = prometheus_targets.derived_scrape_configs(_registry())
    body = (_ROOT / "deploy/prometheus/alerts.yml").read_text()
    original = 'ktdm_docker_daemon_up{job="kor-travel-docker-manager"} == 0'
    assert body.count(original) == 1
    with pytest.raises(ValueError):
        stage.rule_copy("manager", "a" * 40, body.replace(original, f"{original} {extra}"), jobs)


@pytest.mark.parametrize("suffix", ["", " offset 7d", " offset 1h", " offset 1h30m", "[5m] offset 1d"])
def test_rule_copy_accepts_comparison_with_the_past(suffix: str) -> None:
    from kor_travel_docker_manager.services import prometheus_stage as stage

    jobs = prometheus_targets.derived_scrape_configs(_registry())
    body = (_ROOT / "deploy/prometheus/alerts.yml").read_text()
    original = 'ktdm_docker_daemon_up{job="kor-travel-docker-manager"} == 0'
    changed = body.replace(original, f'{original} or max_over_time(up{{job="kor-travel-docker-manager"}}{suffix}) == 0')
    assert changed != body
    assert stage.rule_copy("manager", "a" * 40, changed, jobs).endswith(changed)


def test_rule_copy_restricts_weather_jobs_and_host_suppression() -> None:
    from kor_travel_docker_manager.services import prometheus_stage as stage

    jobs = prometheus_targets.derived_scrape_configs(_registry())
    body = """groups:
  - name: kor-travel-weather
    rules:
      - alert: WeatherDown
        expr: |
          up{job=~"kor-travel-weather-(api|dagster)"} == 0
          unless on(host) up{job="kor-travel-node-exporter"} == 0
      - alert: Errors
        expr: |
          # 주석은 선택자가 아니다.
          sum(rate(ktw_http_requests_total{job="kor-travel-weather-api",status_class="5xx"}[5m])) > 0
"""
    assert stage.rule_copy("weather", "a" * 40, body, jobs).endswith(body)
    for changed in (
        body.replace("unless on(host)", "or on(host)"),
        body.replace("unless on(host)", "unless on(instance)"),
        body.replace('job="kor-travel-weather-api",', ""),
        body.replace("api|dagster", "api|dagster|other"),
    ):
        with pytest.raises(ValueError):
            stage.rule_copy("weather", "a" * 40, changed, jobs)
    with pytest.raises(ValueError):
        stage.rule_copy("weather", "a" * 40, body, [job for job in jobs if job["job_name"] != "kor-travel-node-exporter"])


def test_central_rule_bundle_matches_active_scrapes() -> None:
    from kor_travel_docker_manager.services import prometheus_stage as stage

    files = {p: (_ROOT / p).read_text() for p in (stage.COMPOSE, stage.CONFIG, stage.REGISTRY)}
    jobs = stage.check_sources(files)
    names = {job["job_name"] for job in jobs}
    assert {"kor-travel-map-api", "kor-travel-concierge-api", "kor-travel-transport-backend"} <= names
    counts = {"manager": 7, "geo": 5, "weather": 19, "pinvi": 3, "map": 7, "concierge": 6, "forest": 11,
              "transport": 10}
    assert set(_rule_files()) == {_ROOT / stage.rule_paths(app)[0] for app in counts}
    for app, count in counts.items():
        path = _ROOT / stage.rule_paths(app)[0]
        assert len(_exprs(path)) == count
        text = path.read_text()
        header, body = text.split("\n", 1)
        source = _SOURCE.fullmatch(header)
        assert source and stage.rule_copy(app, source.group(2), body, jobs) == text
        if app == "manager":
            assert body == (_ROOT / stage.rule_paths(app)[1]).read_text()
