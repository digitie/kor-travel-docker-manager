"""`scripts/dagster-shared-cutover.sh`의 파생(derive)과 소비자 대조를 체크아웃 모델 위에서 돌린다(ADR-54).

창 스크립트는 n150에서만 실행되지만, 무엇을 무엇과 비교하는지는 compose·targets에서 파생한다. 그 파생이 계약과 어긋나면
(리뷰 H1: `internal/graphql` 종류의 경로를 버려 Map의 내부 GraphQL URL을 항상 틀렸다고 판정) 전환이 펜스 뒤에 실패한다.
그래서 스크립트의 derive 프로그램을 그대로 꺼내 렌더된 모델(기본값으로 보간)에 돌리고, 스크립트가 할 비교 — 소비자 env의
값이 derive가 낸 기대값과 같은가 — 를 여기서 한다.
"""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
import yaml

_ROOT = Path(__file__).resolve().parents[2]
_SCRIPT = _ROOT / "scripts" / "dagster-shared-cutover.sh"
_COMPOSE = _ROOT / "docker-compose.yml"
_TARGETS = _ROOT / "config" / "docker-targets.yml"
_DEFAULT = re.compile(r"\$\{[A-Za-z0-9_]+:-([^${}]*)\}")
_REQUIRED = re.compile(r"\$\{[A-Za-z0-9_]+(?::?\?[^${}]*)?\}")


def _derive_program() -> str:
    text = _SCRIPT.read_text(encoding="utf-8")
    begin = text.index("DERIVE_PY='") + len("DERIVE_PY='")
    return text[begin : text.index("\n'\n", begin)]


def _resolve(value: Any) -> Any:
    if isinstance(value, dict):
        return {key: _resolve(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_resolve(item) for item in value]
    if isinstance(value, str):
        previous = None
        while previous != value:
            previous = value
            value = _DEFAULT.sub(r"\1", value)
        return _REQUIRED.sub("x", value)
    return value


def _rendered() -> dict[str, Any]:
    document = yaml.safe_load(_COMPOSE.read_text(encoding="utf-8"))
    document = {key: value for key, value in document.items() if not str(key).startswith("x-")}
    return _resolve(document)


def _run_derive(
    target: str, document: dict[str, Any], target_document: Path | None = None
) -> subprocess.CompletedProcess[str]:
    """스크립트의 derive 프로그램 — stdin은 Manager 렌더, 셋째 인자는 형제 프로젝트의 렌더(없으면 `-`)."""

    return subprocess.run(
        [sys.executable, "-I", "-c", _derive_program(), target, str(_TARGETS), str(target_document or "-")],
        input=json.dumps(document),
        text=True,
        capture_output=True,
        check=False,
        timeout=60,
    )


def _facts(target: str, document: dict[str, Any], target_document: Path | None = None) -> dict[str, str]:
    # 기존 family/소비자 회귀는 해당 target을 소유한 호스트의 plane을 사용한다.
    # off-host 거절 자체는 아래 _run_derive 직접 호출의 음성 회귀에서 확인한다.
    targets = yaml.safe_load(_TARGETS.read_text())
    default = next(name for name, spec in targets["hosts"].items() if spec.get("default"))
    host = targets["targets"][target].get("host", default)
    if host == "all":
        host = default
    document = json.loads(json.dumps(document))
    path = _ROOT / "config/dagster-shared" / f"workspace.{host}.yaml"
    for service in document["services"].values():
        if "KOR_TRAVEL_DAGSTER_WORKSPACE_DIGEST" in (service.get("environment") or {}):
            service["environment"]["KOR_TRAVEL_DAGSTER_WORKSPACE_DIGEST"] = hashlib.sha256(path.read_bytes()).hexdigest()[:16]
            service["volumes"] = [
                f"{path}:{volume.split(':', 1)[1]}"
                if isinstance(volume, str) and "/config/dagster-shared/workspace" in volume else volume
                for volume in service.get("volumes", [])
            ]
    completed = _run_derive(target, document, target_document)
    assert completed.returncode == 0, completed.stderr
    return dict(line.split("=", 1) for line in completed.stdout.splitlines() if "=" in line)


def test_cutover_cannot_adopt_a_foreign_hosts_workspace() -> None:
    targets = yaml.safe_load(_TARGETS.read_text())
    default = next(name for name, spec in targets["hosts"].items() if spec.get("default"))
    foreign = next(name for name, spec in targets["targets"].items() if spec.get("dagster") and not spec.get("external_project") and spec.get("host", default) not in {default, "all"})
    result = _run_derive(foreign, _rendered())
    assert result.returncode != 0
    assert "does not belong" in result.stderr


def test_cutover_checks_both_plane_digests_before_fencing() -> None:
    document = _rendered()
    names = [name for name, service in document["services"].items() if "KOR_TRAVEL_DAGSTER_WORKSPACE_DIGEST" in (service.get("environment") or {})]
    for name in names:
        changed = json.loads(json.dumps(document))
        changed["services"][name]["environment"]["KOR_TRAVEL_DAGSTER_WORKSPACE_DIGEST"] = "0" * 16
        result = _run_derive("map", changed)
        assert result.returncode != 0 and "frozen plane digest" in result.stderr


@pytest.mark.parametrize("target", ["map", "pinvi", "geo", "weather"])
def test_every_internal_consumer_matches_what_the_script_expects(target: str) -> None:
    document = _rendered()
    facts = _facts(target, document)
    assert facts["CONTROL_PLANE"] == "shared"
    entries = [entry for entry in facts["INTERNAL_CONSUMERS"].split(";") if entry]
    assert entries, facts
    for entry in entries:
        service, variable, want = entry.split(" ")
        got = document["services"][service]["environment"][variable]
        assert got == want, (service, variable, got, want)


def test_the_map_internal_graphql_url_keeps_its_path() -> None:
    """리뷰 H1: `internal/graphql` 종류는 공용 webserver loopback 뒤에 `/graphql`을 붙인 값을 기대한다."""

    facts = _facts("map", _rendered())
    port = facts["PLANE_WEBSERVER_PORT"]
    entries = set(facts["INTERNAL_CONSUMERS"].split(";"))
    assert (
        f"kor-travel-map-api KOR_TRAVEL_MAP_API_DAGSTER_INTERNAL_GRAPHQL_URL http://127.0.0.1:{port}/graphql"
        in entries
    ), entries
    assert f"kor-travel-map-api KOR_TRAVEL_MAP_API_DAGSTER_URL http://127.0.0.1:{port}" in entries


def test_the_script_reads_the_role_connection_limit_from_the_db_init() -> None:
    """G3-a: 창 스크립트가 live role에 걸 연결 상한은 db-init one-shot의 연결 한도 env 렌더 값이다(기본 60)."""

    document = _rendered()
    facts = _facts("map", document)
    assert facts["PLANE_DB_INIT"] == "kor-travel-shared-db-init-dagster"
    assert facts["PLANE_ROLE_CONNECTION_LIMIT"] == "60"
    # root `.env`가 바꾼 값을 그대로 읽는다.
    overridden = json.loads(json.dumps(document))
    environment = overridden["services"]["kor-travel-shared-db-init-dagster"]["environment"]
    environment["KOR_TRAVEL_DAGSTER_SHARED_APP_CONNECTION_LIMIT"] = "50"
    assert _facts("map", overridden)["PLANE_ROLE_CONNECTION_LIMIT"] == "50"
    # 숫자가 아니면(SQL에 그대로 들어간다) 펜스 전에 멈춘다.
    environment["KOR_TRAVEL_DAGSTER_SHARED_APP_CONNECTION_LIMIT"] = "60 SUPERUSER"
    result = _run_derive("map", overridden)
    assert result.returncode != 0 and "not a positive integer" in result.stderr


# ── 형제 프로젝트(transport): 그 프로젝트의 렌더에서 파생하고 targets의 선언과 대조한다 ──────────────


def _shared_code_servers() -> list[dict[str, Any]]:
    """Manager compose의 공용 plane code-server(`code-server start`) — 형제 프로젝트가 따를 모양의 정본."""

    return [
        service
        for service in _rendered()["services"].values()
        if " code-server start " in " " + " ".join(str(w) for w in service.get("command") or []) + " "
    ]


#: H1: 공용 plane code-server는 Common heartbeat 래퍼가 같은 프로세스에서 실행하고 healthcheck은 파일 신선도만 본다.
_HEARTBEAT_TEST = ["CMD", "find", "/tmp/kt-heartbeat", "-mmin", "+2", "-exec", "python", "-I", "-m", "kortravelcommon.heartbeat", "check", "--max-age", "120",
    "--escalate-after", "600", "--escalate-never-healthy-after", "1800", "--hold-while-run-workers",
    "--escalate-ceiling", "7200", "--file", "{}", "+"]
_HEARTBEAT_RUN = ["python", "-m", "kortravelcommon.heartbeat", "run", "--file", "/tmp/kt-heartbeat"]
_HEARTBEAT_PROXY = [*_HEARTBEAT_RUN, "--probe", "kortravelcommon.dagster_heartbeat:code_server_probe", "--"]


def _shared_probe() -> list[str]:
    probes = {tuple(str(w) for w in service["healthcheck"]["test"]) for service in _shared_code_servers()}
    assert len(probes) == 1, len(probes)
    return list(next(iter(probes)))


def _shared_heartbeat() -> str:
    values = {str(service["environment"]["DAGSTER_GRPC_PROXY_HEARTBEAT_TTL_SECONDS"]) for service in _shared_code_servers()}
    assert len(values) == 1, values
    return next(iter(values))


def _sibling_render(**changes: Any) -> dict[str, Any]:
    """transport `docker-compose.shared.yml`의 공용 plane 모양(렌더된 JSON) — 그 저장소의 계약 테스트가 정본을 본다."""

    code_command = [
        *_HEARTBEAT_PROXY,
        "dagster", "code-server", "start", "-h", "127.0.0.1", "-p", "12306",
        "-m", "app.dagster.definitions", "--location-name", "kor-travel-transport",
        "--inject-env-vars-from-instance",
    ]
    services: dict[str, Any] = {
        "backend": {"image": "kor-travel-transport-backend:rel-x", "command": ["uvicorn", "app.main:app"]},
        "frontend": {"image": "kor-travel-transport-frontend", "command": ["next", "start"]},
        "migrate": {"image": "kor-travel-transport-backend:rel-x", "command": ["alembic", "upgrade", "head"]},
        "dagster-migrate": {
            "image": "kor-travel-transport-backend:rel-x",
            "profiles": ["legacy-dagster"],
            "command": ["dagster", "instance", "migrate"],
        },
        "dagster-code-server": {
            "image": "kor-travel-transport-backend:rel-x",
            "command": code_command,
            "depends_on": {"migrate": {"condition": "service_completed_successfully"}},
            "environment": {
                "KOR_TRAVEL_DAGSTER_SHARED_PG_URL": "postgresql+psycopg2://u:p@127.0.0.1:11000/dagster_shared",
                "DAGSTER_GRPC_PROXY_HEARTBEAT_TTL_SECONDS": _shared_heartbeat(),
            },
            "init": True,
            "healthcheck": {"test": _shared_probe()},
        },
        "dagster-webserver": {
            "image": "kor-travel-transport-backend:rel-x",
            "profiles": ["legacy-dagster"],
            "command": ["dagster-webserver", "-h", "127.0.0.1", "-p", "14004", "-w", "/app/dagster_home/workspace.yaml"],
            "depends_on": {"dagster-code-server": {"condition": "service_healthy"}, "dagster-migrate": {}},
        },
        "dagster-daemon": {
            "image": "kor-travel-transport-backend:rel-x",
            "profiles": ["legacy-dagster"],
            "command": ["dagster-daemon", "run", "-w", "/app/dagster_home/workspace.yaml"],
            "depends_on": {"dagster-code-server": {"condition": "service_healthy"}},
        },
        "dagster-gateway": {
            "image": "kor-travel-transport-dagster-gateway",
            "profiles": ["legacy-dagster"],
            "depends_on": {"dagster-webserver": {"condition": "service_healthy"}},
        },
    }
    for path, value in changes.items():
        service, key = path.split(".", 1)
        services[service][key] = value
    return {"services": services}


def _write(tmp_path: Path, document: dict[str, Any]) -> Path:
    path = tmp_path / "sibling.json"
    path.write_text(json.dumps(document), encoding="utf-8")
    return path


def test_a_sibling_projects_family_comes_from_its_own_render(tmp_path: Path) -> None:
    facts = _facts("transport", _rendered(), _write(tmp_path, _sibling_render()))
    assert facts["CODE"] == "dagster-code-server"
    assert facts["OLD_WEBSERVER"] == "dagster-webserver"
    assert facts["OLD_DAEMON"] == "dagster-daemon"
    assert facts["OLD_GATEWAYS"] == "dagster-gateway"
    assert facts["LOCATION"] == "kor-travel-transport"
    assert facts["OLD_WEBSERVER_PORT"] == "14004"
    assert facts["CODE_HAS_SHARED_URL"] == "yes"
    assert facts["CODE_IMAGE"] == "kor-travel-transport-backend:rel-x"
    assert facts["CONSUMERS"] == ""
    # 공용 plane은 Manager 렌더에서 찾는다.
    assert facts["PLANE_WEBSERVER"] == "kor-travel-dagster-webserver"


def test_the_own_sibling_render_is_recognised_for_a_rollback(tmp_path: Path) -> None:
    """되돌리기 release의 렌더(옛 `api grpc`, 공용 URL 없음)도 같은 family로 읽는다."""

    own = _sibling_render(**{
        "dagster-code-server.command": [
            "dagster", "api", "grpc", "-h", "127.0.0.1", "-p", "12306", "-m", "app.dagster.definitions",
            "--location-name", "kor-travel-transport",
        ],
        "dagster-code-server.environment": {"DAGSTER_POSTGRES_URL": "postgresql://x"},
        "dagster-code-server.healthcheck": {"test": ["CMD", "python", "-I", "-c", "old probe", "12306"]},
        "dagster-code-server.init": None,
    })
    facts = _facts("transport", _rendered(), _write(tmp_path, own))
    assert facts["CODE"] == "dagster-code-server" and facts["CODE_HAS_SHARED_URL"] == "no"


@pytest.mark.parametrize(
    ("changes", "said"),
    [
        ({"dagster-code-server.command": [
            "dagster", "code-server", "start", "-h", "127.0.0.1", "-p", "12306", "-m", "app.dagster.definitions",
        ]}, "differs from targets.transport.dagster.external in ['location_name']"),
        ({"dagster-code-server.command": [
            "dagster", "code-server", "start", "-h", "127.0.0.1", "-p", "14015", "-m", "app.dagster.definitions",
            "--location-name", "kor-travel-transport",
        ]}, "differs from targets.transport.dagster.external in ['port']"),
        ({"dagster-code-server.command": [
            "dagster", "code-server", "start", "-h", "0.0.0.0", "-p", "12306", "-m", "app.dagster.definitions",
            "--location-name", "kor-travel-transport",
        ]}, "does not listen on 127.0.0.1 only"),
        ({"dagster-daemon.container_name": "transport-daemon"}, "set container_name"),
        ({"dagster-gateway.depends_on": {}}, "differs from targets.transport.dagster.external in ['gateways']"),
    ],
)
def test_a_sibling_render_that_drifts_from_the_declaration_stops_the_cutover(
    tmp_path: Path, changes: dict[str, Any], said: str
) -> None:
    """빨간 대조군: 그 프로젝트의 compose가 Manager의 선언과 어긋나면 펜스 전에 멈춘다."""

    completed = _run_derive("transport", _rendered(), _write(tmp_path, _sibling_render(**changes)))
    assert completed.returncode != 0
    assert said in completed.stderr, completed.stderr


def test_a_sibling_target_without_its_render_is_refused() -> None:
    completed = _run_derive("transport", _rendered())
    assert completed.returncode != 0
    assert "no compose rendering for the sibling project" in completed.stderr


def _code_with(**changes: Any) -> dict[str, Any]:
    """공용 plane 모양의 code-server 하나를 바꾼 형제 렌더 — 위 `_sibling_render`의 `서비스.키` 대신 깊은 값."""

    document = _sibling_render()
    code = document["services"]["dagster-code-server"]
    for key, value in changes.items():
        if key == "command":
            code["command"] = value
        elif key == "probe":
            code["healthcheck"]["test"][2] = value
        elif key == "probe_port":
            code["command"] = [*_HEARTBEAT_RUN, "--grpc-port", value, "--", *code["command"][len(_HEARTBEAT_PROXY):]]
        elif key == "unwrapped":
            code["command"] = code["command"][len(_HEARTBEAT_PROXY):]
        elif key == "shell":
            code["healthcheck"]["test"] = ["CMD-SHELL", "find /tmp/kt-heartbeat -mmin -2"]
        elif key == "ttl":
            code["environment"].pop("DAGSTER_GRPC_PROXY_HEARTBEAT_TTL_SECONDS")
        elif key == "init":
            code.pop("init")
    return document


@pytest.mark.parametrize(
    ("changes", "said"),
    [
        ({"command": ["dagster", "api", "grpc", "-h", "127.0.0.1", "-p", "12306", "-m", "app.dagster.definitions",
                      "--location-name", "kor-travel-transport"]}, "does not run `dagster code-server start`"),
        ({"probe": "/tmp/other"}, "is not the shared probe"),
        ({"probe_port": "14015"}, "is not the shared probe"),
        ({"unwrapped": True}, "is not the shared probe"),
        ({"shell": True}, "is not the shared probe"),
        ({"ttl": True}, "DAGSTER_GRPC_PROXY_HEARTBEAT_TTL_SECONDS differs"),
        ({"init": True}, "does not run under init"),
    ],
)
def test_a_sibling_code_server_on_the_shared_plane_follows_the_shared_code_server_rules(
    tmp_path: Path, changes: dict[str, Any], said: str
) -> None:
    """빨간 대조군: 공용 plane의 형제 code-server도 `api grpc`가 아니고 Manager의 공용 probe·heartbeat·init을 쓴다.

    Manager의 규칙 테스트(`test_every_shared_plane_code_server_reloads_its_definitions`, liveness 계약)는 이 저장소의
    compose만 본다 — 형제 프로젝트는 창 스크립트가 그 렌더에서 효과로 막는다.
    """

    completed = _run_derive("transport", _rendered(), _write(tmp_path, _code_with(**changes)))
    assert completed.returncode != 0
    assert said in completed.stderr, completed.stderr


def test_the_shared_probe_the_sibling_must_carry_is_the_heartbeat_freshness_check() -> None:
    """형제가 맞출 기준은 Manager 공용 code-server의 heartbeat 신선도 점검이다(H1, 본 것에 하한)."""

    assert len(_shared_code_servers()) >= 4
    assert _shared_probe() == _HEARTBEAT_TEST


# ── 펜스 전 가드(2026-10-03 적대 리뷰 H1·M1) ──────────────────────────────────────


def _bash_function(name: str) -> str:
    """스크립트의 bash 함수 하나 — 여러 줄(닫는 `}` 줄)이든 python 래퍼(`'; }`로 끝남)이든 먼저 끝나는 쪽."""

    text = _SCRIPT.read_text(encoding="utf-8")
    start = text.index(f"\n{name}() {{") + 1
    ends = [end + 3 for end in (text.find("\n}\n", start),) if end >= 0]
    ends += [end + 5 for end in (text.find("'; }\n", start),) if end >= 0]
    return text[start : min(ends)]


def _instigators(*rows: tuple[str, str, str, str]) -> str:
    """(kind, name, status, default) → 옛 webserver GraphQL 응답."""

    schedules = [{"name": n, "defaultStatus": d, "scheduleState": {"status": s}} for k, n, s, d in rows if k == "schedule"]
    sensors = [{"name": n, "defaultStatus": d, "sensorState": {"status": s}} for k, n, s, d in rows if k == "sensor"]
    return json.dumps({"data": {"repositoryOrError": {"__typename": "Repository", "schedules": schedules, "sensors": sensors}}})


@pytest.mark.parametrize(
    ("rows", "drift"),
    [
        ([("schedule", "a", "RUNNING", "RUNNING"), ("sensor", "s", "STOPPED", "STOPPED")], ""),
        ([("schedule", "a", "STOPPED", "RUNNING"), ("schedule", "b", "RUNNING", "RUNNING")], "schedule:a STOPPED!=RUNNING"),
        ([("sensor", "s", "RUNNING", "STOPPED")], "sensor:s RUNNING!=STOPPED"),
    ],
)
def test_instigators_off_their_code_default_are_named_before_the_fence(rows: list[tuple[str, str, str, str]], drift: str) -> None:
    """M1: 옛 instance에서 손으로 멈춘 schedule은 공용 instance(새로 시작)에서 코드 기본값으로 쏜다 — 펜스 전에 멈춘다."""

    result = subprocess.run(
        ["bash", "-c", _bash_function("instigators_off_their_code_default") + "instigators_off_their_code_default"],
        input=_instigators(*rows), capture_output=True, text=True, check=False,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == drift


def test_an_instigator_without_a_default_status_fails_closed() -> None:
    payload = json.dumps({"data": {"repositoryOrError": {"__typename": "Repository", "schedules": [
        {"name": "a", "scheduleState": {"status": "RUNNING"}}], "sensors": []}}})
    result = subprocess.run(
        ["bash", "-c", _bash_function("instigators_off_their_code_default") + "instigators_off_their_code_default"],
        input=payload, capture_output=True, text=True, check=False,
    )
    assert result.returncode != 0 and "no defaultStatus" in result.stderr


def test_the_instigator_and_version_guards_run_before_the_fence() -> None:
    text = _SCRIPT.read_text(encoding="utf-8")
    fence = text.index('PHASE="c-fence"')
    assert "defaultStatus" in text[text.index("instigators_q() {") : text.index("instigators_q() {") + 400]
    assert text.index('drift="$(instigators_off_their_code_default') < fence
    assert text.index('[[ -z "$drift" ]] || fail') < fence
    # 버전 대조는 derive 직후(forward·rollback·resume 갈래 전)에 — 형제 프로젝트 이미지마다.
    version = text.index('dagster_versions_match "$CODE_IMAGE" || fail')
    assert version < text.index('PHASE="f-precheck"') < fence


@pytest.mark.parametrize(("image", "host", "ok"),
    [
        ("1.13.24", "1.13.24", True),  # 같은 버전
        ("1.13.24", "1.13.35", True),  # patch가 낮음
        ("1.13.9", "1.13.35", True),  # 글자 순서가 아니라 숫자로 비교한다
        ("1.13.36", "1.13.35", False),  # patch가 높음
        ("1.13.35", "1.13.9", False),
        ("1.12.40", "1.13.35", False),  # minor가 다름
        ("1.14.0", "1.13.35", False),
        ("2.13.24", "1.13.35", False),
        ("", "1.13.35", False),  # 못 읽음
        ("1.13.24", "", False),
        ("1.13.35rc1", "1.13.35", False),  # 사전 배포 버전
        ("1.13.24", "1.13.35rc1", False),
        ("1.13.24+local", "1.13.35", False),
    ],
)
def test_a_sibling_image_the_plane_cannot_run_is_refused(image: str, host: str, ok: bool) -> None:
    """H1: 형제 이미지의 dagster가 공용 plane보다 높거나 minor가 다르면 펜스 전에 멈춘다. host를 먼저 올리므로 낮은 패치는 받는다."""

    fakes = (
        f'docker() {{ printf "%s" "{image}"; }}\n'
        f"graphql() {{ printf '%s' '{{\"data\": {{\"version\": \"{host}\"}}}}'; }}\n"
        "say() { echo \"$*\"; }\n"
    )
    result = subprocess.run(
        ["bash", "-c", fakes + _bash_function("dagster_runs_on_host") + _bash_function("dagster_versions_match") + "dagster_versions_match img"],
        capture_output=True, text=True, check=False,
    )
    assert (result.returncode == 0) is ok, result.stdout + result.stderr


@pytest.mark.parametrize("target", ["geo", "weather"])
def test_common_live_probe_matches_code_server_port_and_keeps_timing(target: str) -> None:
    """Geo·Weather는 래퍼의 `--grpc-port`(옛 `grpc_health --check live`와 같은 판정)가 command의 `-p`와 같다."""
    service = _rendered()["services"][f"kor-travel-{target}-dagster-code-server"]
    command = [str(w) for w in service["command"]]
    port = command[command.index("-p") + 1]
    assert command[: len(_HEARTBEAT_RUN) + 3] == [*_HEARTBEAT_RUN, "--grpc-port", port, "--"]
    health = service["healthcheck"]
    assert health == {
        "test": _HEARTBEAT_TEST,
        "interval": "90s", "timeout": "10s", "retries": 5,
        "start_period": "600s", "start_interval": "5s",
    }


@pytest.mark.parametrize("replacement", [
    ["CMD", "python", "-I", "-m", "kortravelcommon.grpc_health", "12503", "--check", "live"],
    ["CMD", "find", "/tmp/kt-heartbeat", "-mmin", "+5", "-exec", "python", "-I", "-m", "kortravelcommon.heartbeat", "check", "--max-age", "120",
    "--escalate-after", "600", "--escalate-never-healthy-after", "1800", "--hold-while-run-workers",
    "--escalate-ceiling", "7200", "--file", "{}", "+"],
    ["CMD", "find", "/tmp/kt-heartbeat", "-mmin", "-2"],
    ["CMD-SHELL", "find /tmp/kt-heartbeat -mmin +2 -exec false {} +"],
])
def test_cutover_does_not_hide_malformed_common_probe(
    tmp_path: Path, replacement: list[str],
) -> None:
    document = _rendered()
    document["services"]["kor-travel-geo-dagster-code-server"]["healthcheck"]["test"] = replacement
    completed = _run_derive("transport", document, _write(tmp_path, _sibling_render()))
    assert completed.returncode != 0
    assert "do not share one probe" in completed.stderr


def test_other_code_servers_use_the_heartbeat_code_server_probe_and_transport_is_external() -> None:
    document = yaml.safe_load(_COMPOSE.read_text(encoding="utf-8"))
    opted = {"kor-travel-geo-dagster-code-server", "kor-travel-weather-dagster-code-server"}
    assert "x-dagster-code-server-probe" not in document
    for name, service in document["services"].items():
        if " code-server start " in " " + " ".join(str(w) for w in service.get("command") or []) + " ":
            assert service["healthcheck"]["test"] == _HEARTBEAT_TEST, name
            if name not in opted:
                command = [str(w) for w in service["command"]]
                command[0] = command[0].rsplit("/", 1)[-1]  # Map은 `/usr/local/bin/python`(이미지 entrypoint 규칙)
                assert command[: len(_HEARTBEAT_PROXY)] == _HEARTBEAT_PROXY, name
    assert not any("transport" in name and "code-server" in name for name in document["services"])
    targets = yaml.safe_load(_TARGETS.read_text())
    assert targets["targets"]["transport"]["external_project"]


def test_every_tup_recreate_is_guarded_by_the_h1_preflight_on_the_same_render() -> None:
    """재리뷰 P1-1: 컷오버의 `tup`(compose up -d --no-deps)은 Manager compose 경계를 지나지 않는다 — 같은 compose
    파일·env로 렌더한 문서를 설치본 H1 CLI에 넣어 막고, 펜스·되돌리기 재생성 **전**에도 한 번 본다."""
    text = _SCRIPT.read_text(encoding="utf-8")
    tup = text.split("\ntup() {", 1)[1].split("\n}", 1)[0]
    assert tup.lstrip().startswith("#") and tup.splitlines()[1].strip() == 'h1_guard "$@"'
    guard = text.split("\nh1_guard() {", 1)[1].split("\n}", 1)[0]
    assert 'scripts/h1-image-capability-preflight.py' in guard and '<<<"$render"' in guard
    assert "tcompose --profile legacy-dagster config --format json" in guard
    assert "compose --profile legacy-dagster config --format json" in guard
    assert "|| fail" in guard and "--may-build" in guard
    forward_fence = text.index('PHASE="b-drain"')
    assert text.rindex('h1_guard "$CODE" $CONSUMERS', 0, forward_fence) > text.index('PHASE="a-precheck"')
    rollback = text.index('PHASE="f-precheck"')
    assert rollback < text.index('h1_guard "$CODE" "$OLD_WEBSERVER"') < text.index('PHASE="f-plane"')


@pytest.mark.parametrize(("code", "goes_on"), [(0, True), (3, True), (2, False), (126, False)])
def test_the_cutover_goes_on_after_a_rebuild_that_only_warned(tmp_path: Path, code: int, goes_on: bool) -> None:
    """3은 배포가 끝났다는 뜻이다. 크게 알리고 전환을 이어 간다."""

    source = _SCRIPT.read_text(encoding="utf-8")
    start = source.index("pinned_rebuild() {")
    (tmp_path / "scripts").mkdir()
    launcher = tmp_path / "scripts" / "run-pinned-rebuild-once"
    launcher.write_text(f"#!/bin/sh\nexit {code}\n")
    launcher.chmod(0o755)
    done = subprocess.run(
        ["bash", "-c", "set -euo pipefail\nsay() { echo \"$*\"; }\nfail() { echo \"FAIL $*\"; exit 1; }\ninstalled_rev() { echo r; }\n"
         f"MODE=forward ROOT={tmp_path} STATE={tmp_path}\n" + source[start : source.index("\n}\n", start) + 3]
         + "pinned_rebuild\necho NEXT"],
        text=True, capture_output=True, check=False,
    )
    assert ("NEXT" in done.stdout, done.returncode == 0) == (goes_on, goes_on)
    assert ("WARNING" in done.stdout) is (code == 3)


def test_a_suspended_run_counts_as_live_and_is_closed() -> None:
    """멈춰 둔 run을 세지 않으면 옛 DB에 끝나지 않은 run을 남긴 채 옮긴다."""

    script = _SCRIPT.read_text(encoding="utf-8")
    [live] = re.findall(r"^LIVE=\"\((.*?)\)\"", script, re.MULTILINE)
    assert {word.strip("'") for word in live.split(",")} == {
        "QUEUED", "NOT_STARTED", "STARTING", "STARTED", "CANCELING", "SUSPENDED"}
    body = _bash_function("cancel_runs_py")
    assert 'if hasattr(DagsterRunStatus, "SUSPENDED")' in body and "live.append(DagsterRunStatus.SUSPENDED)" in body
