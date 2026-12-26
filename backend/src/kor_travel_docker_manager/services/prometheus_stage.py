"""중앙 수집·경보의 검토용 변경을 한 앱씩 계산한다. 운영 파일과 자격 값은 읽지 않는다."""

from __future__ import annotations

import difflib
import re
import textwrap
from pathlib import Path

import yaml

from . import prometheus_targets, registry
from ._common.yaml_strict import load_strict

REGISTRY = "config/docker-targets.yml"
CONFIG = "config/prometheus/prometheus.yml"
COMPOSE = "docker-compose.yml"
RULES = "config/prometheus/rules"
TARGETS = {
    "map": "kor-travel-map-api",
    "transport": "kor-travel-transport-backend",
    "concierge": "kor-travel-concierge-api",
    "forest": "kor-travel-forest-backend",
}
CREDENTIALS = {
    prometheus_targets.MANAGER_BEARER_SECRET: prometheus_targets.MANAGER_METRICS_TOKEN_ENV,
    "kor-travel-geo-metrics-token": "KOR_TRAVEL_GEO_METRICS_TOKEN",
    "kor-travel-map-metrics-token": "KOR_TRAVEL_MAP_API_METRICS_TOKEN",
    "kor-travel-weather-metrics-token": "KOR_TRAVEL_WEATHER_METRICS_TOKEN",
    "kor-travel-transport-metrics-token": "TRANSPORT_METRICS_TOKEN",
    "kor-travel-forest-metrics-token": "FOREST_METRICS_TOKEN",
    "pinvi-metrics-token": "PINVI_METRICS_TOKEN",
}
_NODE = "kor-travel-node-exporter"
_MANAGER = "kor-travel-docker-manager"
JOBS = {
    **{app: {job} for app, job in TARGETS.items()},
    "geo": {"kor-travel-geo-api", "kor-travel-geo-ui"},
    "pinvi": {"pinvi-api"},
    "weather": {"kor-travel-weather-api", "kor-travel-weather-dagster"},
    "manager": {_MANAGER, _NODE},
}


def _require(ok: bool, message: str) -> None:
    if not ok:
        raise ValueError(message)


def _replace(text: str, old: str, new: str) -> str:
    _require(text.count(old) == 1, "unexpected source layout")
    return text.replace(old, new, 1)


def check_sources(files: dict[str, str]) -> list[dict]:
    config = load_strict(files[REGISTRY])
    registry._validate_targets_config(config, label=REGISTRY)
    for app in ("geo", "map", "transport", "forest", "weather"):
        job = TARGETS.get(app, f"kor-travel-{app}-api")
        expected = f"kor-travel-{app}-metrics-token"
        _require(
            config["containers"][job].get("metrics_bearer_secret") == expected,
            "unexpected credential for target",
        )
    parts = prometheus_targets.scrape_fragments(config)
    prom = load_strict(files[CONFIG])
    _require(prom["scrape_configs"] == parts["scrape_configs"], "scrape configuration drift")
    _require(prom["rule_files"] == ["/etc/prometheus/rules/*.yml"], "unexpected rule directory")
    compose = load_strict(files[COMPOSE])
    service = compose["services"]["prometheus"]
    for key, mounts in parts["services"]["prometheus"].items():
        actual = service.get(key, [])
        _require(
            sorted(actual, key=lambda m: m["target"]) == sorted(mounts, key=lambda m: m["target"]),
            "scrape mounts differ from registry",
        )
        for mount in mounts:
            alias = mount["source"]
            declared, other = ("secrets", "x-pending-secrets")
            if key != "secrets":
                declared, other = other, declared
            _require(
                alias not in compose.get(other, {})
                and compose[declared][alias] == {"environment": CREDENTIALS[alias]},
                "scrape secret declaration drift",
            )
    return parts["scrape_configs"]


def enable_scrape(files: dict[str, str], app: str) -> dict[str, str]:
    """단일 대상을 등록한다. 다른 job과 Compose 서비스, 기존 주석은 보존한다."""
    previous = check_sources(files)
    name = TARGETS[app]
    config = load_strict(files[REGISTRY])
    spec = config["containers"][name]
    _require(spec.get("metrics_enabled") is False, "target must be pending")
    spec["metrics_enabled"] = True
    jobs = prometheus_targets.derived_scrape_configs(config)
    index = next(i for i, job in enumerate(jobs) if job["job_name"] == name)
    _require(jobs[:index] + jobs[index + 1 :] == previous, "unrelated job change")
    updated = files.copy()
    block = re.search(rf"^  {re.escape(name)}:\n(?:    .*\n)+", files[REGISTRY], re.M)
    if block is None:
        raise ValueError("target not found")
    new = _replace(block[0], "    metrics_enabled: false", "    metrics_enabled: true")
    updated[REGISTRY] = _replace(files[REGISTRY], block[0], new)
    snippet = textwrap.indent(yaml.safe_dump([jobs[index]], sort_keys=False), "  ")
    if index == len(previous):
        updated[CONFIG] += "\n" + snippet
    else:
        anchor = "  - job_name: " + previous[index]["job_name"] + "\n"
        updated[CONFIG] = _replace(files[CONFIG], anchor, snippet + "\n" + anchor)
    if alias := spec.get("metrics_bearer_secret"):
        compose = load_strict(files[COMPOSE])
        service = compose["services"]["prometheus"]
        mount = {"source": alias, "target": alias}
        service["x-pending-metrics-secrets"].remove(mount)
        # 활성화 순서에 관계없이 Weather, Map, Transport 순서다.
        previous_alias = "kor-travel-weather-metrics-token"
        if app == "transport" and "kor-travel-map-metrics-token" in compose["secrets"]:
            previous_alias = "kor-travel-map-metrics-token"
        anchor_mount = {"source": previous_alias, "target": previous_alias}
        service["secrets"].insert(service["secrets"].index(anchor_mount) + 1, mount)
        compose["secrets"][alias] = compose["x-pending-secrets"].pop(alias)
        for indent, pending, anchor, item, empty in (
            (
                "    ",
                "x-pending-metrics-secrets",
                f"      target: {previous_alias}\n",
                f"    - source: {alias}\n      target: {alias}\n",
                "[]",
            ),
            (
                "",
                "x-pending-secrets",
                f"    environment: {CREDENTIALS[previous_alias]}\n",
                f"  {alias}:\n    environment: {CREDENTIALS[alias]}\n",
                "{}",
            ),
        ):
            text = _replace(updated[COMPOSE], item, "")
            text = _replace(text, anchor, anchor + item)
            if not compose["x-pending-secrets"]:
                key = f"\n{indent}{pending}:"
                text = _replace(text, key + "\n", key + " " + empty + "\n")
            updated[COMPOSE] = text
        _require(load_strict(updated[COMPOSE]) == compose, "unexpected Compose change")
    _require(load_strict(updated[REGISTRY]) == config, "unexpected registry change")
    _require(check_sources(updated) == jobs, "unexpected scrape change")
    return updated


def rule_paths(app: str) -> tuple[str, str]:
    repo = {"manager": "kor-travel-docker-manager", "pinvi": "pinvi"}.get(app, f"kor-travel-{app}")
    source = ("infra" if app == "pinvi" else "deploy") + "/prometheus/alerts.yml"
    return f"{RULES}/{repo}.yml", source


# 중앙 반입에 쓰는 PromQL 부분집합만 읽는다. 토큰 사이를 건너뛰지 않으며
# 전체 문법과 형식 검사는 별도 promtool 단계에서 수행한다.
_NAME = r"[a-zA-Z_][a-zA-Z_0-9]*"
_MATCHER = re.compile(rf'\s*({_NAME})\s*(=~|!~|!=|=)\s*"([^"\\{{}}#\n]*)"\s*')
_LABELS = rf"\(\s*(?:{_NAME}(?:\s*,\s*{_NAME})*)?\s*\)"
_OPERAND = re.compile(
    rf"(?P<metric>{_NAME})\{{(?P<labels>[^{{}}]+)\}}"
    r"(?:\[\d+[mh]\](?:\s+offset\s+(?:\d+h)?\d+m|\s+offset\s+\d+h)?)?"
    r"|time\(\)|\d+(?:\.\d+)?(?:e-\d+)?"
    rf"|(?P<open>(?:(?:sum|max|count)(?:\s+by\s*{_LABELS})?"
    r"|rate|increase|absent|max_over_time|count_over_time|clamp_min|clamp_max|month|vector)?\s*\()"
)
_OPERATOR = re.compile(rf"(?:and\b|or\b|unless\b|==|>=|<=|>|<|\+|-|\*|/)(?:\s+on\s*{_LABELS})?")


def _selector_jobs(labels: str) -> set[str]:
    matches: list[tuple[str, str]] = []
    pos = 0
    while True:
        matcher = _MATCHER.match(labels, pos)
        if matcher is None:
            raise ValueError("unsupported label matcher")
        if matcher[1] == "job":
            matches.append((matcher[2], matcher[3]))
        pos = matcher.end()
        if pos == len(labels):
            break
        _require(labels[pos] == ",", "unsupported label separator")
        pos += 1
    _require(len(matches) == 1, "one job per selector required")
    op, value = matches[0]
    # 런타임 job 추가로 선택 범위가 넓어지는 패턴은 허용하지 않는다.
    if (op, value) == ("=~", "kor-travel-weather-(api|dagster)"):
        return {f"kor-travel-weather-{suffix}" for suffix in ("api", "dagster")}
    _require(op == "=", "unsupported job matcher")
    return {value}


def _rule_jobs(app: str, alert: str, expr: str, available: set[str]) -> set[str]:
    _require(isinstance(expr, str) and isinstance(alert, str), "invalid expression")
    text = " ".join(
        line.strip()
        for line in expr.split("\n")
        if line.strip() and not line.lstrip().startswith("#")
    )
    node = f'up{{job="{_NODE}"}}'
    manager = f'up{{job="{_MANAGER}"}}'
    if app == "manager" and alert == "KorTravelManagerNodeScrapeDown":
        _require(text == f"{node} == 0", "unknown job or invalid node alert")
        return {_NODE}
    if app == "manager" and alert == "KorTravelManagerTargetMissing":
        _require(
            text == f"({node} == 1 unless on(host) {manager}) or "
            f"({manager} == 1 unless on(host) {node})",
            "invalid host pairing",
        )
        return {_MANAGER, _NODE}

    # 다른 앱은 호스트 장애 억제식에서만 node-exporter를 참조한다.
    suffix = f" unless on(host) {node} == 0"
    if text.endswith(suffix):
        text = text.removesuffix(suffix)
        _require(
            _NODE in available and bool(re.fullmatch(r"up\{[^{}]+\} == 0", text)),
            "invalid host suppression",
        )

    selected: set[str] = set()
    depth = pos = 0
    operand = True
    while pos < len(text):
        if text[pos] == " ":
            pos += 1
            continue
        if not operand and text[pos] == ")" and depth:
            depth -= 1
            pos += 1
            continue
        if not operand and text.startswith("or vector(0)", pos):
            pos += len("or vector(0)")
            continue
        if not operand and text[pos] == "," and depth:
            operand = True
            pos += 1
            continue
        token = (_OPERAND if operand else _OPERATOR).match(text, pos)
        if token is None:
            raise ValueError("unsupported PromQL or unscoped selector")
        pos = token.end()
        if operand and token["open"]:
            depth += 1
            continue
        if operand and token["metric"]:
            jobs = _selector_jobs(token["labels"])
            _require(jobs <= available, "unknown job")
            _require(jobs <= JOBS[app] - {_NODE}, "unexpected rule jobs")
            selected.update(jobs)
        operand = not operand
    _require(not operand and depth == 0 and bool(selected), "incomplete or unscoped rule")
    return selected


def rule_copy(app: str, sha: str, body: str, jobs: list[dict]) -> str:
    """배포한 commit의 본문을 그대로 두고 source 머리만 붙인다."""
    _require(bool(re.fullmatch("[a-f0-9]{40}", sha)) and sha != "0" * 40, "invalid source commit")
    dest, source = rule_paths(app)
    repo = Path(dest).stem
    _require(
        body.endswith("\n") and not re.search(r"^# source:", body, re.M),
        "unexpected source header or EOF",
    )
    groups = load_strict(body)["groups"]
    _require([g["name"] for g in groups] == [repo], "wrong rule group")
    available = {job["job_name"] for job in jobs}
    _require(JOBS[app] <= available, "scrape registration required first")
    selected: set[str] = set()
    for rule in groups[0]["rules"]:
        _require("alert" in rule and "expr" in rule and "record" not in rule, "invalid alert")
        selected.update(_rule_jobs(app, rule["alert"], rule["expr"], available))
    _require(JOBS[app] <= selected, "unexpected rule jobs")
    return f"# source: {repo}@{sha} {source}\n" + body


def patch(before: dict[str, str], after: dict[str, str]) -> str:
    """승인자가 검토할 unified diff. 서비스나 파일을 변경하지 않는다."""
    return "".join(
        line
        for name, value in after.items()
        for line in difflib.unified_diff(
            before.get(name, "").splitlines(keepends=True),
            value.splitlines(keepends=True),
            "a/" + name if name in before else "/dev/null",
            "b/" + name,
        )
    )
