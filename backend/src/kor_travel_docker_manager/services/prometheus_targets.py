"""중앙 Prometheus의 scrape 타깃을 registry에서 파생한다(ADR-58 결정 11·R1, `docs/bindings.md` B-8, T-MGR-04).

`config/prometheus/prometheus.yml`은 **커밋된 파생물**이다 — Prometheus는 registry를 읽지 못한다. 규칙 하나:

- registry 컨테이너 중 `metrics_path`가 있는 것마다 job 하나(`job_name` = 컨테이너 id). 수집 전환을 기다리는 `metrics_enabled: false`는 제외한다.
  포트는 connection의 포트,
  metrics가 다른 포트에서 나오면 컨테이너의 `metrics_port`. 외부 소유 rule 파일(`config/prometheus/rules/`)이 다른 job
  이름을 고르면 `metrics_job`, `/metrics`가 bearer 토큰을 요구하면 `metrics_bearer_secret`(compose secret 이름 →
  `authorization.credentials_file`; 값은 파일에도 저장소에도 없다), 전역과 다른 수집 주기는 `metrics_interval`.
- 그 컨테이너가 존재하는 호스트(`registry.container_hosts`)마다 static_config 하나 — 주소는 R1: Prometheus가 도는
  호스트면 `127.0.0.1`, 아니면 그 호스트의 `addr`; 포트는 `connection`(`scheme://{host}:<port>`)의 포트;
  `labels: {host: <호스트 이름>}`. 호스트를 하나 더하면 코드 수정 없이 static_config만 늘어난다.
- Prometheus가 도는 호스트는 이 파일을 마운트하는 compose 서비스(registry `compose_binds`)의 컨테이너 호스트다.

Manager 자신의 backend(`kor-travel-docker-manager` — compose 컨테이너가 아니라 systemd)도 같은 규칙으로 파생한다
(T-MGR-NH NH-6): Manager는 **선언된 모든 호스트**에서 돈다(ADR-58 결정 2) → `hosts:` 선언 순서로 호스트마다 static_config
하나, 주소는 R1. 포트는 그 프로세스를 띄우는 unit(`deploy/systemd/ktdm-backend.service`의 `--port`)에서 읽는다 — 손으로 쓴
job은 남지 않는다.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Final

from kor_travel_docker_manager.services import registry

PROMETHEUS_CONFIG: Final = "./config/prometheus/prometheus.yml"
#: compose secret이 컨테이너 안에 놓이는 디렉터리(`metrics_bearer_secret` → `<여기>/<secret 이름>`).
SECRETS_DIR: Final = "/run/secrets"
#: Manager backend job(NH-6). 경로는 backend의 `/metrics` route, 포트는 backend unit의 `--port`(아래 `manager_backend_port`).
MANAGER_JOB: Final = "kor-travel-docker-manager"
MANAGER_METRICS_PATH: Final = "/metrics"
#: Manager 자신의 지표 토큰. 선언된 모든 서버의 root `.env`에 같은 값이 있어야 한다(수집 job이 하나다).
MANAGER_METRICS_TOKEN_ENV: Final = "KTDM_METRICS_TOKEN"
MANAGER_BEARER_SECRET: Final = "kor-travel-docker-manager-metrics-token"
MANAGER_BACKEND_UNIT: Final = "deploy/systemd/ktdm-backend.service"
_EXEC_START = re.compile(r"^ExecStart=(.*)$", re.MULTILINE)
#: 한 ExecStart 줄 안의 `--port` **전부**(줄당 마지막 하나만 세면 `--port A --port B`가 조용히 B를 고른다).
_PORT_FLAG = re.compile(r"(?:^|\s)--port[ =](\d+)(?=\s|$)")


#: 이 코드가 들어 있는 소스 트리(`backend/src/kor_travel_docker_manager/services/` 위 네 단계). `prometheus.yml`은 커밋된
#: 파생물이라 대조는 소스 트리에서 한다 — 배포 설정 root(`KOR_TRAVEL_DOCKER_MANAGER_PROJECT_ROOT`)를 따르지 않는다.
_SOURCE_ROOT: Final = Path(__file__).resolve().parents[4]


def manager_backend_port(source_root: str | None = None) -> int:
    """Manager backend가 듣는 포트 — 그것을 띄우는 systemd unit의 `ExecStart … --port N`(하나여야 한다)."""
    unit = Path(source_root) / MANAGER_BACKEND_UNIT if source_root else _SOURCE_ROOT / MANAGER_BACKEND_UNIT
    lines = _EXEC_START.findall(unit.read_text(encoding="utf-8"))
    ports = [port for line in lines for port in _PORT_FLAG.findall(line)]
    if len(ports) != 1:
        raise registry.TargetsConfigError(f"{MANAGER_BACKEND_UNIT} must have exactly one ExecStart --port (found {ports})")
    return int(ports[0])


def prometheus_host(config: Mapping[str, Any]) -> str:
    """이 파일을 읽는 Prometheus가 도는 호스트 — 파일을 마운트하는 compose 서비스의 컨테이너 호스트(하나여야 한다)."""
    services = [
        service
        for service, entries in (config.get("compose_binds") or {}).items()
        if any(entry.get("source") == PROMETHEUS_CONFIG for entry in entries or [])
    ]
    containers = [
        name for name, spec in config["containers"].items()
        if spec["compose_service"] in services and not spec.get("external_project")
    ]
    hosts = {host for name in containers for host in registry.container_hosts(name, config)}
    if len(hosts) != 1:
        raise registry.TargetsConfigError(
            f"the Prometheus that reads {PROMETHEUS_CONFIG} must run on exactly one host (found {sorted(hosts)})"
        )
    return next(iter(hosts))


def prometheus_port(config: Mapping[str, Any]) -> int:
    """그 Prometheus가 듣는 포트(경보 API를 읽는 수집 경보가 쓴다) — 파일을 마운트하는 컨테이너의 `metrics_port`, 없으면 connection 포트.

    loopback 전용 Prometheus(ADR-73 후속)는 HTTP connection이 없고 `metrics_port`만 있다 — 자기 수집 job과 같은 규칙이다.
    Prometheus는 `/metrics`와 API가 한 listener라 이 컨테이너의 `metrics_port` = API 포트다(둘을 가르면 여기도 바꾼다).
    """
    services = {
        service
        for service, entries in (config.get("compose_binds") or {}).items()
        if any(entry.get("source") == PROMETHEUS_CONFIG for entry in entries or [])
    }
    ports = set()
    for spec in config["containers"].values():
        if spec["compose_service"] not in services or spec.get("external_project"):
            continue
        if spec.get("metrics_port") is not None:
            ports.add(int(spec["metrics_port"]))
        elif (match := registry.HOST_URL.fullmatch(str(spec["connection"]))) is not None:
            ports.add(int(match.group(1)))
    if len(ports) != 1:
        raise registry.TargetsConfigError(f"the Prometheus that reads {PROMETHEUS_CONFIG} must have one port (found {ports})")
    return next(iter(ports))


def job_name(container_id: str, spec: Mapping[str, Any]) -> str:
    """job 이름 = 컨테이너 id. 외부 소유 rule이 다른 job 이름을 고르면 `metrics_job`(weather rule의 `kor-travel-weather-dagster`)."""
    return str(spec.get("metrics_job") or container_id)


def _address(host: str, home: str, hosts: Mapping[str, Any]) -> str:
    """R1: Prometheus가 도는 호스트면 127.0.0.1, 아니면 그 호스트의 `addr`."""
    return "127.0.0.1" if host == home else str(hosts[host]["addr"])


def _bearer(secret: str) -> dict[str, Any]:
    """토큰은 compose secret 파일로만 들어온다. 같은 호스트의 다른 포트나 경로로도 인증 요청을 넘기지 않는다."""
    return {
        "follow_redirects": False,
        "authorization": {"type": "Bearer", "credentials_file": f"{SECRETS_DIR}/{secret}"},
    }


def derived_scrape_configs(config: Mapping[str, Any], *, manager_port: int | None = None) -> list[dict[str, Any]]:
    """파생한 scrape_configs — Manager backend job 먼저, 그다음 registry 컨테이너 순서. 호스트는 `hosts:` 선언 순서."""
    home = prometheus_host(config)
    hosts = config["hosts"]
    port_of_manager = manager_port if manager_port is not None else manager_backend_port()
    jobs: list[dict[str, Any]] = [
        {
            "job_name": MANAGER_JOB,
            "metrics_path": MANAGER_METRICS_PATH,
            **_bearer(MANAGER_BEARER_SECRET),
            "static_configs": [
                {"targets": [f"{_address(host, home, hosts)}:{port_of_manager}"], "labels": {"host": host}}
                for host in hosts
            ],
        }
    ]
    for name, spec in config["containers"].items():
        path = spec.get("metrics_path")
        if path is None or spec.get("metrics_enabled") is False:
            continue
        # metrics가 connection과 다른 포트에서 나오면 `metrics_port`(T-MGR-04r), 아니면 connection의 포트(형태는 로더가 강제한다).
        port = spec.get("metrics_port") or registry.HOST_URL.fullmatch(spec["connection"]).group(1)
        present = registry.container_hosts(name, config)
        static_configs = [
            {
                "targets": [f"{_address(host, home, hosts)}:{port}"],
                "labels": {"host": host},
            }
            for host in hosts
            if host in present
        ]
        if static_configs:
            job: dict[str, Any] = {"job_name": job_name(name, spec), "metrics_path": path}
            if spec.get("metrics_interval"):
                job["scrape_interval"] = spec["metrics_interval"]
            secret = spec.get("metrics_bearer_secret")
            if secret:
                job |= _bearer(secret)
            job["static_configs"] = static_configs
            jobs.append(job)
    names = [job["job_name"] for job in jobs]
    if len(names) != len(set(names)):
        # `metrics_job`이 다른 컨테이너 id·다른 `metrics_job`과 겹치면 Prometheus가 설정을 거부한다 — 파생에서 먼저 멈춘다.
        raise registry.TargetsConfigError(f"derived Prometheus job names must be unique (found {sorted(names)})")
    return jobs


def scrape_fragments(config: Mapping[str, Any]) -> dict[str, Any]:
    """파생 설정과 Prometheus 서비스 마운트 조각만 만든다. 자격 값은 읽지 않는다."""
    jobs = derived_scrape_configs(config)
    enabled = {
        job["authorization"]["credentials_file"].removeprefix(SECRETS_DIR + "/")
        for job in jobs if "authorization" in job
    }
    manager = {"source": MANAGER_BEARER_SECRET, "target": MANAGER_BEARER_SECRET}
    mounts: dict[str, list[dict[str, str]]] = {"secrets": [manager], "x-pending-metrics-secrets": []}
    names = [
        MANAGER_BEARER_SECRET,
        *(spec["metrics_bearer_secret"] for spec in config["containers"].values() if spec.get("metrics_bearer_secret")),
    ]
    if len(set(names)) != len(names):
        raise registry.TargetsConfigError("scrape identities must be distinct")
    for spec in config["containers"].values():
        name = spec.get("metrics_bearer_secret")
        if not name:
            continue
        if (name in enabled) != spec.get("metrics_enabled", True):
            raise registry.TargetsConfigError("scrape identity has no matching target")
        key = "secrets" if name in enabled else "x-pending-metrics-secrets"
        mounts[key].append({"source": name, "target": name})
    return {"scrape_configs": jobs, "services": {"prometheus": mounts}}


if __name__ == "__main__":
    import yaml

    from kor_travel_docker_manager.services._common.yaml_strict import (
        load_yaml_rejecting_duplicate_keys,
    )

    # 소스 트리만 읽는 편집용 출력이다. 운영 경로·환경·Compose를 해석하지 않는다.
    path = _SOURCE_ROOT / "config/docker-targets.yml"
    document = load_yaml_rejecting_duplicate_keys(path.read_text(encoding="utf-8"))
    registry._validate_targets_config(document, label=path.name)
    print(yaml.safe_dump(scrape_fragments(document), sort_keys=False), end="")
