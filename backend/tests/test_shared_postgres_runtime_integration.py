"""공용 PostgreSQL 서비스의 실행 형태를 **고정된 그 이미지**에서 실제로 돌린다(ADR-52·ADR-53).

단위 테스트(`test_shared_postgres_runtime_contract.py`)는 compose 문서의 모양만 본다. 문서를
읽어서는 알 수 없는 것이 있다:

- digest로 고정한 이미지에서 D4 튜닝 `command:`가 정말 뜨는가 — preload한 `pg_prewarm`이
  있고, 값마다 서버가 받아들여 `command line`에서 온 값으로 보이는가. 하나라도 틀리면 창의
  재기동이 공용 instance를 띄우지 못하고 모든 테넌트가 멈춘다.
- autoprewarm leader가 도는가(창의 A7 게이트가 보는 프로세스 제목).
- probe의 절대경로가 이미지에 있는가. 없으면 공용 instance는 영원히 unhealthy가 되고
  `service_healthy`에 걸린 모든 테넌트의 `up`이 멈춘다.
- docker-init이 stop signal을 postmaster에 넘기는가. 아니면 모든 정지가 grace 뒤 SIGKILL =
  crash recovery다.
- compose가 `stop_grace_period`·`shm_size`를 `Config.StopTimeout`·`HostConfig.ShmSize`로
  넘기는가 — Manager의 컨테이너 stop/restart가 읽는 바로 그 값이다.

그래서 정본 서비스에서 실행 형태(image·init·command·healthcheck·stop_grace_period·shm_size)를
그대로 가져오고, 호스트에 닿는 것(PGDATA bind·secret·host network·포트)만 뺀 격리 프로젝트로
띄운다. 기대값도 전부 정본 compose에서 읽는다 — 이 파일에 배포값 리터럴은 없다. gate
(`KTDM_REQUIRE_DOCKER_INTEGRATION`)는 `test_compose_readiness_integration.py`의 것을 그대로
가져다 쓴다(0은 skip, 1은 Docker를 못 쓰면 실패).
"""

from __future__ import annotations

import json
import os
import secrets
import subprocess
import time
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import docker
import pytest
import yaml
from _compose_test_residue import stamp_run, sweep_dead_runs
from test_compose_readiness_integration import _unavailable_docker_fixture
from test_shared_postgres_runtime_contract import (
    _COMPOSE,
    _SERVICE,
    _bytes,
    _seconds,
    _service,
    compose_default,
)

from kor_travel_docker_manager.services import docker_service as docker_service_module
from kor_travel_docker_manager.services._common.yaml_strict import (
    load_yaml_rejecting_duplicate_keys,
)
from kor_travel_docker_manager.services.docker_service import DockerService
from kor_travel_docker_manager.services.registry import MANAGED_CONTAINERS

#: 정본에서 그대로 가져오는 실행 형태. 빠진 키는 옮기지 않는다(변경 전 compose에서도 돈다).
_CARRIED_KEYS = ("image", "init", "command", "healthcheck", "stop_grace_period", "shm_size")
#: 격리 netns 안의 포트. command와 probe가 같은 변수에서 읽으므로 둘이 함께 바뀐다.
_ISOLATED_PORT = "15436"
#: 격리 compose 프로젝트 이름의 머리. 정지 경로가 풀 수 있는 이름은 이것으로 시작해야 한다.
_PROJECT_PREFIX = "ktdm-sharedpg-"
#: 정지 경로에 넘기는 throwaway registry 키 — 운영 키가 아니다.
_ISOLATED_KEY = "ktdm-it-sharedpg"
#: 정지를 뺀 docker 명령 하나의 상한(n150 부하에서 `docker create` 한 번이 27.8초였다).
_TIMEOUT = 180
#: 정지 명령은 컨테이너 자신의 grace만큼 기다릴 수 있다 — 그 위에 두는 여유.
_STOP_TIMEOUT_MARGIN = 30


def _run(
    *arguments: str, env: dict[str, str] | None = None, timeout: float = _TIMEOUT
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        list(arguments),
        text=True,
        capture_output=True,
        check=False,
        timeout=timeout,
        env=env,
    )


def _fixture_service() -> dict[str, Any]:
    source = _service()
    environment = source["environment"]
    service = {key: source[key] for key in _CARRIED_KEYS if key in source}
    # 이미지는 이 호스트가 `.env` 재정의 없이 쓰는 값(기본값)으로 — 가용성 검사가 `${…}` 원문을 보면 늘 skip이다.
    service["image"] = compose_default(service["image"])
    service.update(
        {
            "pull_policy": "never",
            # host network·PGDATA bind·secret·host 포트를 옮기지 않는다 — 운영 instance와
            # 아무것도 공유하지 않는다. 격리 netns에도 loopback은 있다.
            "network_mode": "none",
            "environment": {
                "POSTGRES_USER": environment["POSTGRES_USER"],
                "POSTGRES_DB": environment["POSTGRES_DB"],
                "POSTGRES_INITDB_ARGS": environment["POSTGRES_INITDB_ARGS"],
                "POSTGRES_PASSWORD": secrets.token_hex(16),
            },
        }
    )
    return service


#: (조회 명령, 제거 명령) — 컨테이너·네트워크·볼륨은 지우는 명령이 다르다.
_RESIDUE_KINDS = (
    (("ps", "--all"), ("rm", "--force")),
    (("network", "ls"), ("network", "rm")),
    (("volume", "ls"), ("volume", "rm", "--force")),
)


def _remove_project_residue(project: str) -> int:
    """compose 라벨로 남은 것을 지우고, 지우기 **전에** 본 개수를 돌려준다."""

    label = f"label=com.docker.compose.project={project}"
    seen = 0
    for listing, removal in _RESIDUE_KINDS:
        listed = _run("docker", *listing, "--quiet", "--filter", label)
        if listed.returncode != 0:
            pytest.fail("fixture residue를 조회할 수 없음")
        ids = listed.stdout.split()
        seen += len(ids)
        if ids:
            _run("docker", *removal, *ids)
    return seen


@pytest.fixture
def isolated_shared_postgres(tmp_path: Path) -> Iterator[str]:
    service = _fixture_service()
    image = service["image"]
    # docker CLI가 없거나(OSError) daemon이 응답하지 않아도(TimeoutExpired) gate 0이면 skip이다 —
    # ERROR로 새면 gate 0의 약속이 깨진다.
    try:
        available = (
            _run("docker", "compose", "version").returncode == 0
            and _run("docker", "image", "inspect", image).returncode == 0
        )
    except (OSError, subprocess.TimeoutExpired):
        available = False
    if not available:
        _unavailable_docker_fixture(
            f"Docker Compose 또는 로컬 이미지 {image}를 쓸 수 없음(pull하지 않는다)", images=(str(image),)
        )

    compose_path = tmp_path / "compose.yml"
    compose_path.write_text(
        yaml.safe_dump(stamp_run({"services": {"pg": service}}), sort_keys=False), encoding="utf-8"
    )
    sweep_dead_runs(_PROJECT_PREFIX)  # 죽은 이전 실행의 잔재(`_compose_test_residue` docstring)
    project = f"{_PROJECT_PREFIX}{os.getpid()}-{tmp_path.name[-8:]}".lower()
    env = {**os.environ, "KOR_TRAVEL_SHARED_DB_PORT": _ISOLATED_PORT}
    compose = ("docker", "compose", "--file", str(compose_path), "--project-name", project)
    stop_timeout = _seconds(service["stop_grace_period"]) + _STOP_TIMEOUT_MARGIN
    try:
        up = _run(*compose, "up", "--detach", "--pull", "never", env=env)
        assert up.returncode == 0, up.stderr
        ps = _run(*compose, "ps", "--all", "--quiet", "pg", env=env)
        assert ps.returncode == 0 and ps.stdout.strip(), ps.stderr
        yield ps.stdout.strip()
    finally:
        down = _run(
            *compose,
            "down",
            "--volumes",
            "--remove-orphans",
            "--timeout",
            "30",
            env=env,
            timeout=stop_timeout,
        )
        residue = _remove_project_residue(project)
        if down.returncode != 0 or residue or _remove_project_residue(project):
            pytest.fail(f"fixture cleanup 실패: down={down.returncode}, 잔여={residue}")


def _inspect(container: str) -> dict[str, Any]:
    result = _run("docker", "inspect", container)
    assert result.returncode == 0, result.stderr
    records = json.loads(result.stdout)
    assert isinstance(records, list) and len(records) == 1
    return records[0]


def _wait_healthy(container: str) -> dict[str, Any]:
    deadline = time.monotonic() + 300
    while time.monotonic() < deadline:
        state = _inspect(container)["State"]
        status = (state.get("Health") or {}).get("Status")
        if status == "healthy":
            return state
        if status == "unhealthy" or state.get("Status") in {"exited", "dead"}:
            break
        time.sleep(2)
    logs = _run("docker", "logs", "--tail", "40", container)
    pytest.fail(
        f"공용 서비스 형태가 healthy가 되지 않음: {_inspect(container)['State']!r}\n"
        f"{logs.stdout[-2000:]}{logs.stderr[-2000:]}"
    )


def _container_env(details: dict[str, Any], name: str) -> str:
    values = [
        entry.partition("=")[2]
        for entry in details["Config"]["Env"]
        if entry.partition("=")[0] == name
    ]
    assert len(values) == 1, name
    return values[0]


def _command_settings(command: list[str]) -> dict[str, str]:
    """정본 `command:`의 `-c name=value` 전부 — 기대값의 유일한 원천이다."""

    settings: dict[str, str] = {}
    for flag, value in zip(command, command[1:], strict=False):
        if flag == "-c":
            name, _, setting = value.partition("=")
            settings[name] = setting
    return settings


def _psql(container: str, details: dict[str, Any], sql: str) -> str:
    result = _run(
        "docker",
        "exec",
        "--user",
        "postgres",
        container,
        "psql",
        "--no-psqlrc",
        "--tuples-only",
        "--no-align",
        "--field-separator",
        "|",
        "--port",
        _ISOLATED_PORT,
        "--username",
        _container_env(details, "POSTGRES_USER"),
        "--dbname",
        _container_env(details, "POSTGRES_DB"),
        "--command",
        sql,
    )
    assert result.returncode == 0, result.stderr
    return result.stdout


def _autoprewarm_leaders(container: str) -> int:
    # leader는 database에 붙지 않아 `pg_stat_activity`에 없다 — 프로세스 제목만이 즉시 보이는
    # 검출기다(창의 A7과 같은 검사).
    titles = _run(
        "docker",
        "exec",
        container,
        "sh",
        "-c",
        'for f in /proc/[0-9]*/cmdline; do tr "\\0" " " < "$f"; echo; done',
    )
    assert titles.returncode == 0, titles.stderr
    return sum("autoprewarm leader" in line for line in titles.stdout.splitlines())


def test_the_shared_postgres_runs_its_canonical_shape_in_the_pinned_image(
    isolated_shared_postgres: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    container = isolated_shared_postgres
    source = _service()

    state = _wait_healthy(container)
    # probe가 실제로 성공했다 — 절대경로가 이 이미지에 있고 인자가 맞다.
    last = state["Health"]["Log"][-1]
    assert last["ExitCode"] == 0 and "accepting connections" in last["Output"], last

    details = _inspect(container)
    probe = details["Config"]["Healthcheck"]["Test"]
    assert probe[0] == "CMD" and probe[1] == source["healthcheck"]["test"][1], probe
    assert details["HostConfig"]["Init"] is True
    # compose가 `stop_grace_period`를 `Config.StopTimeout`(초, 정수)으로, `shm_size`를
    # `HostConfig.ShmSize`(바이트)로 넘긴다. 기대값은 정본 compose를 같은 파서로 읽은 것이다.
    grace = _seconds(source["stop_grace_period"])
    assert details["Config"]["StopTimeout"] == grace
    assert details["HostConfig"]["ShmSize"] == _bytes(source["shm_size"])

    # D4 튜닝이 서버에 그대로 들어갔다 — 값마다 `command line`에서 온 것이다.
    # 호스트별 수치(`KTDM_PG_*`, T-MGR-03)는 이 호스트의 기본값으로 — compose가 fixture에서 그렇게 보간한다.
    expected = _command_settings([compose_default(token) for token in source["command"]])
    assert expected, "전제: 정본 command에 -c 설정이 있다"
    names = ", ".join(f"'{name}'" for name in sorted(expected))
    rows = _psql(
        container,
        details,
        "SELECT name, current_setting(name), source FROM pg_settings "
        f"WHERE name IN ({names}) ORDER BY name",
    )
    observed = {
        name: (value, origin)
        for name, value, origin in (line.split("|") for line in rows.splitlines() if line)
    }
    assert observed == {name: (value, "command line") for name, value in expected.items()}

    deadline = time.monotonic() + 60
    while _autoprewarm_leaders(container) != 1 and time.monotonic() < deadline:
        time.sleep(2)
    assert _autoprewarm_leaders(container) == 1

    # PID 1은 docker-init이고, postmaster는 그 자식이다 — 고아는 docker-init이 거둔다.
    comm = _run("docker", "exec", container, "cat", "/proc/1/comm")
    assert comm.returncode == 0 and comm.stdout.strip() == "docker-init", comm
    postmaster = _run(
        "docker",
        "exec",
        container,
        "sh",
        "-c",
        'pid=$(head -1 "$PGDATA/postmaster.pid"); echo "$pid $(cut -d" " -f4 /proc/$pid/stat)"',
    )
    assert postmaster.returncode == 0, postmaster.stderr
    pid, parent = postmaster.stdout.split()
    assert pid != "1" and parent == "1", postmaster.stdout

    # 정지는 Manager의 컨테이너 정지 경로(`_control_container_unlocked`, 대시보드의 stop)로
    # 한다 — 실제 daemon의 inspect가 grace를 `Config.StopTimeout`에 보고하고, 그 값이 docker-py를
    # 거쳐 daemon에 `t`로 닿는다.
    #
    # **이름부터 격리 컨테이너로만 풀리게 한다.** 이 테스트는 n150(운영)에서 머지 gate로 돈다.
    # 운영 registry 키를 넘기면 그 이름은 운영 공용 instance이고, 격리를 지키는 것이
    # `_get_client` 패치 하나뿐이다 — 메서드가 client를 다른 길로 얻게 바뀌는 순간 운영 공용
    # instance를 grace 300초로 멈춘다(사용자 정지는 `unless-stopped`가 되살리지 않는다). 그래서
    # docker_service가 보는 registry를 throwaway 키 **하나뿐인** 사본으로 갈아 끼우고(운영 키는
    # 아예 풀리지 않는다) 그 키의 이름을 격리 컨테이너로 둔다. fake client도 받은 이름을 확인한다.
    # 패치가 우회돼도 닿을 수 있는 것은 격리 컨테이너뿐이다.
    isolated_name = str(details["Name"]).lstrip("/")
    project = details["Config"]["Labels"]["com.docker.compose.project"]
    shared_keys = [
        key for key, spec in MANAGED_CONTAINERS.items() if spec.get("compose_service") == _SERVICE
    ]
    assert len(shared_keys) == 1, shared_keys
    shared_spec = MANAGED_CONTAINERS[shared_keys[0]]
    assert project.startswith(_PROJECT_PREFIX), project
    assert isolated_name.startswith(f"{project}-"), isolated_name
    assert isolated_name != shared_spec["name"], isolated_name
    monkeypatch.setattr(
        docker_service_module,
        "MANAGED_CONTAINERS",
        {_ISOLATED_KEY: {**shared_spec, "name": isolated_name}},
    )

    real = docker.from_env().containers.get(container)
    sent: list[dict[str, Any]] = []
    real_stop = real.stop

    def recording_stop(**kwargs: Any) -> None:
        sent.append(kwargs)
        real_stop(**kwargs)

    asked: list[str] = []

    def isolated_container(name: str) -> Any:
        asked.append(name)
        assert name == isolated_name, f"격리 밖의 컨테이너 이름을 찾았다: {name}"
        return real

    monkeypatch.setattr(real, "stop", recording_stop)
    manager = DockerService()
    monkeypatch.setattr(
        manager,
        "_get_client",
        lambda: SimpleNamespace(containers=SimpleNamespace(get=isolated_container)),
    )

    # docker-init이 stop signal을 postmaster에 넘긴다 — grace 안의 깨끗한 종료다. signal이
    # 닿지 않으면 docker가 grace를 다 기다린 뒤 SIGKILL한다(exit 137, 종료 로그 없음).
    started = time.monotonic()
    stopped = manager._control_container_unlocked(
        _ISOLATED_KEY, "stop", environment_snapshot=None
    )
    elapsed = time.monotonic() - started
    assert asked == [isolated_name]
    assert stopped["success"] is True, stopped
    assert sent == [{"timeout": grace}]
    assert _inspect(container)["State"]["ExitCode"] == 0
    logs = _run("docker", "logs", container)
    assert "database system is shut down" in logs.stdout + logs.stderr
    assert elapsed < grace, f"정지가 {elapsed:.0f}초 걸렸다 — signal이 postmaster에 닿지 않았다"


#: db-init-geo가 `x_extension`에 만드는 확장(ADR-58 결정 3, T-MGR-03) — geo DDL과 같은 배치.
_GEO_EXTENSIONS = {"postgis", "pg_trgm", "unaccent", "pg_stat_statements"}


def _run_db_init_geo(container: str, details: dict[str, Any]) -> subprocess.CompletedProcess[str]:
    """정본 db-init-geo 스크립트를 격리 instance 안에서 그대로 돌린다(compose가 하듯 `$$` → `$`).

    secret 파일은 격리 컨테이너 안에만 쓴다 — 관리 비밀번호는 fixture가 만든 일회용이다.
    """

    init = _service_named("kor-travel-shared-db-init-geo")
    script = str(init["command"][-1]).replace("$$", "$")
    environment = {
        key: compose_default(value)
        for key, value in init["environment"].items()
        if key not in {"PGHOST", "PGPORT", "PGUSER", "PGDATABASE"}
    }
    # 접속은 격리 instance의 관리 계정·bootstrap DB로(fixture가 그 이름을 정본 서비스에서 가져왔다).
    environment.update(
        {
            "PGHOST": "127.0.0.1",
            "PGPORT": _ISOLATED_PORT,
            "PGUSER": _container_env(details, "POSTGRES_USER"),
            "PGDATABASE": _container_env(details, "POSTGRES_DB"),
        }
    )
    secret_paths = [entry["target"] for entry in init["secrets"]]
    admin_password = _container_env(details, "POSTGRES_PASSWORD")
    # 관리·앱 비밀번호 둘 다 같은 일회용 값이다(격리 instance에서 의미 없음 — 스크립트가 읽을 파일만 있으면 된다).
    commands = [
        "docker",
        "exec",
        "--env",
        f"KTDM_IT_SECRET={admin_password}",
        container,
        "sh",
        "-c",
        'mkdir -p /run/secrets && for path in "$@"; do printf %s "$KTDM_IT_SECRET" > "$path"; done',
        "sh",
        *secret_paths,
    ]
    written = _run(*commands)
    assert written.returncode == 0, written.stderr
    exec_env = [item for key, value in environment.items() for item in ("--env", f"{key}={value}")]
    return _run("docker", "exec", *exec_env, container, "sh", "-ec", script)


def _service_named(name: str) -> dict[str, Any]:
    document = load_yaml_rejecting_duplicate_keys(_COMPOSE.read_text(encoding="utf-8"))
    service = document["services"][name]
    assert isinstance(service, dict)
    return service


def test_db_init_geo_creates_the_extensions_on_a_fresh_cluster_and_is_a_no_op_after(
    isolated_shared_postgres: str,
) -> None:
    container = isolated_shared_postgres
    _wait_healthy(container)
    details = _inspect(container)
    init = _service_named("kor-travel-shared-db-init-geo")
    database = compose_default(init["environment"]["KOR_TRAVEL_GEO_SHARED_DB"])
    app_user = compose_default(init["environment"]["KOR_TRAVEL_GEO_SHARED_APP_USER"])

    def extensions() -> dict[str, str]:
        rows = _psql_in(
            container,
            details,
            database,
            "SELECT e.extname, n.nspname FROM pg_extension e JOIN pg_namespace n ON n.oid = e.extnamespace",
        )
        return dict(line.split("|") for line in rows.splitlines() if line)

    # fresh 경로(odroid — pg_restore 없음): 확장 4종이 `x_extension`에, app role은 그 스키마를 쓸 수 있다.
    first = _run_db_init_geo(container, details)
    assert first.returncode == 0, first.stderr[-2000:]
    created = extensions()
    assert {name: created.get(name) for name in _GEO_EXTENSIONS} == dict.fromkeys(_GEO_EXTENSIONS, "x_extension")
    usage = _psql_in(
        container, details, database, f"SELECT has_schema_privilege('{app_user}', 'x_extension', 'USAGE')"
    )
    assert usage.strip() == "t"

    # 이미 있는 경로(n150 — dump가 재생): 다시 돌려도 성공하고 아무것도 바뀌지 않는다.
    second = _run_db_init_geo(container, details)
    assert second.returncode == 0, second.stderr[-2000:]
    assert extensions() == created


def _psql_in(container: str, details: dict[str, Any], database: str, sql: str) -> str:
    result = _run(
        "docker",
        "exec",
        "--user",
        "postgres",
        container,
        "psql",
        "--no-psqlrc",
        "--tuples-only",
        "--no-align",
        "--field-separator",
        "|",
        "--port",
        _ISOLATED_PORT,
        "--username",
        _container_env(details, "POSTGRES_USER"),
        "--dbname",
        database,
        "--command",
        sql,
    )
    assert result.returncode == 0, result.stderr
    return result.stdout
