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
}
CREDENTIALS = {
    "kor-travel-map-metrics-token": "KOR_TRAVEL_MAP_API_METRICS_TOKEN",
    "kor-travel-weather-metrics-token": "KOR_TRAVEL_WEATHER_METRICS_TOKEN",
    "kor-travel-transport-metrics-token": "TRANSPORT_METRICS_TOKEN",
}
JOBS = {
    **{app: {job} for app, job in TARGETS.items()},
    "geo": {"kor-travel-geo-api", "kor-travel-geo-ui"},
    "pinvi": {"pinvi-api"},
    "weather": {"kor-travel-weather-api", "kor-travel-weather-dagster"},
    "manager": {"kor-travel-docker-manager", "kor-travel-node-exporter"},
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
    for app in ("map", "transport", "weather"):
        job = TARGETS.get(app, "kor-travel-weather-api")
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
    selected = set()
    for rule in groups[0]["rules"]:
        for op, value in re.findall(r'\bjob\s*(=~|=)\s*"([^"]+)"', rule["expr"]):
            matches = {
                job
                for job in available
                if (value == job if op == "=" else re.fullmatch(value, job))
            }
            _require(bool(matches), "unknown job")
            selected.update(matches)
    _require(
        JOBS[app] <= selected <= JOBS[app] | {"kor-travel-node-exporter"}, "unexpected rule jobs"
    )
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
