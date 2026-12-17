"""호스트별 PG 수치·이미지·메모리 정책(ADR-58 결정 3·8·9, R6, T-MGR-03).

n150 무변경이 핵심이다: env 재정의가 없으면(오늘 n150 root `.env`) 모든 값이 종전 값이거나 효과 0이어야 한다. 렌더 차이는
ADR-58 결정 1의 허용 diff ⑥(oom·memswap)·⑦(서버 기본값 키 6개)·⑧(db-init-geo 확장)뿐이다.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest
import yaml
from test_shared_postgres_runtime_contract import compose_default
from test_workspace_digest_validate import project  # noqa: F401 - fixture

from kor_travel_docker_manager.services import registry
from kor_travel_docker_manager.services._common.yaml_strict import (
    load_yaml_rejecting_duplicate_keys,
)
from kor_travel_docker_manager.services.memswap_policy import memswap_violations
from kor_travel_docker_manager.services.runtime_topology import derive_shared_dagster_plane

ROOT = Path(__file__).resolve().parents[2]
_PG = "kor-travel-shared-postgres"

#: PG 16 서버 기본값(문서 `runtime-config-*`) — n150 compose에 없던 키라 기본값이 이것이어야 n150 효과가 0이다(결정 1 ⑦).
#: PG18 업그레이드(2026-10-27) 뒤에도 같은 값을 명시로 유지한다 — PG18 기본 `effective_io_concurrency`는 16이지만
#: 업그레이드가 튜닝까지 바꾸지 않게 오늘 값을 그대로 둔다.
_PG16_SERVER_DEFAULTS = {
    "max_parallel_workers": "8",
    "max_parallel_workers_per_gather": "2",
    "effective_io_concurrency": "1",
    "checkpoint_timeout": "5min",
    "wal_compression": "off",
    "autovacuum_max_workers": "3",
}


def _compose() -> dict[str, Any]:
    return load_yaml_rejecting_duplicate_keys((ROOT / "docker-compose.yml").read_text(encoding="utf-8"))


def _settings(service: dict[str, Any]) -> dict[str, str]:
    command = service["command"]
    pairs = [command[i + 1] for i, token in enumerate(command) if token == "-c"]
    return dict(pair.partition("=")[::2] for pair in pairs)


def test_new_server_keys_default_to_the_pg16_server_defaults():
    settings = _settings(_compose()["services"][_PG])
    for key, default in _PG16_SERVER_DEFAULTS.items():
        assert compose_default(settings[key]) == default, key
        assert settings[key].startswith(f"${{KTDM_PG_{key.upper()}:-"), key


#: 질의 관측을 켜는 값(Map 읽기 성능 계획 T-READ-MGR-01, 2026-11-18) — n150 실측(2026-11-16: duration -1, io timing·lock
#: waits off)을 **바꾸는** 값이다. 서버 기본값과의 같음을 단언하는 위 여섯 키와 다르다.
#: 값은 `pg_settings`의 `current_setting`이 돌려주는 모양으로 적는다(`1000`이 아니라 `1s`) — 격리 실행 테스트
#: (`test_shared_postgres_runtime_integration.py`)가 기본값으로 푼 명령과 그 문자열을 그대로 대조한다.
_QUERY_OBSERVATION_DEFAULTS = {
    "log_min_duration_statement": "1s",
    "log_parameter_max_length": "0",
    "track_io_timing": "on",
    "log_lock_waits": "on",
    "log_temp_files": "0",
}


def test_query_observation_is_on_by_default_and_host_overridable():
    """재생성만으로 관측이 켜지고(n150 `.env`에는 값이 없다), 호스트가 `KTDM_PG_<KEY>`로 끄거나 문턱을 올린다."""
    settings = _settings(_compose()["services"][_PG])
    for key, default in _QUERY_OBSERVATION_DEFAULTS.items():
        assert settings[key] == f"${{KTDM_PG_{key.upper()}:-{default}}}", key
    env_example = (ROOT / ".env.example").read_text(encoding="utf-8").splitlines()
    for key in _QUERY_OBSERVATION_DEFAULTS:
        # 빈 줄로만 둔다 — 값을 적은 `.env.example`을 베낀 `.env`가 compose 기본값을 가리지 않게.
        assert f"KTDM_PG_{key.upper()}=" in env_example, key


def test_idle_in_transaction_sessions_are_cut_after_ten_minutes_by_default():
    """트랜잭션을 연 채 비어 있는 세션을 끊는다(2026-11-23 수집 실패 감사 §2.6 9) — 서버 기본값(0, 끄기)을 **바꾸는** 값이다.

    너무 짧으면 문장 사이에 외부 호출을 끼우는 정상 배치가 끊기고, 없으면 lock을 쥔 유령 세션이 남는다. 10분은 감사가 본 긴
    트랜잭션(odroid highway 4분 남짓)보다 넉넉하다. 호스트가 `.env`로 끄거나(0) 바꾼다.
    """
    settings = _settings(_compose()["services"][_PG])
    assert settings["idle_in_transaction_session_timeout"] == "${KTDM_PG_IDLE_IN_TRANSACTION_SESSION_TIMEOUT:-10min}"
    assert "KTDM_PG_IDLE_IN_TRANSACTION_SESSION_TIMEOUT=" in (ROOT / ".env.example").read_text(encoding="utf-8").splitlines()
    # 세션 단위 다른 끊기(문장·lock 대기·유휴 세션)는 두지 않는다 — 긴 적재 문장과 연결 풀의 유휴 연결은 정상이다.
    for key in ("statement_timeout", "lock_timeout", "idle_session_timeout", "transaction_timeout"):
        assert key not in settings, key


def test_n150_memory_and_jit_tuning_defaults():
    """2026-12-12 n150 실측(`shared-postgres-onboarding.md` §16): 계획기 캐시 힌트를 실제 page cache에 맞추고(1536MB→4GB),
    WAL 버퍼를 넓히고(`wal_buffers_full` 27일 18.5만 번), 짧은 OLTP 문장의 JIT 컴파일을 끈다. 셋 다 호스트가 `.env`로 바꾼다."""
    settings = _settings(_compose()["services"][_PG])
    assert settings["effective_cache_size"] == "${KTDM_PG_EFFECTIVE_CACHE_SIZE:-4GB}"
    assert settings["wal_buffers"] == "${KTDM_PG_WAL_BUFFERS:-64MB}"
    assert settings["jit"] == "${KTDM_PG_JIT:-off}"
    env_example = (ROOT / ".env.example").read_text(encoding="utf-8").splitlines()
    for key in ("KTDM_PG_WAL_BUFFERS=", "KTDM_PG_JIT="):
        assert key in env_example, key
    # pg_stat_statements 상한은 그대로다 — dealloc의 원인은 정규화되지 않는 Dagster `NOTIFY run_events, '<id>'`라 상한을 올려도
    # 다시 찬다(§16).
    assert settings["pg_stat_statements.max"] == "10000"


def test_max_connections_is_not_set():
    # compose에 없다(서버 기본 100) — 결정 8 ⅰ은 추가하지 않는다.
    assert "max_connections" not in _settings(_compose()["services"][_PG])


def test_postgres_images_are_host_overridable_with_todays_defaults():
    services = _compose()["services"]
    assert compose_default(services[_PG]["image"]).startswith("postgis/postgis:18-3.6@sha256:")
    init = [name for name, service in services.items()
            if name.startswith("kor-travel-shared-db-init-")]
    assert len(init) >= 6
    for name in init:
        assert services[name]["image"] == "${KTDM_POSTGRES_CLIENT_IMAGE:-postgis/postgis:18-3.6}", name


_ENV_LIMIT = re.compile(r"\$\{(KTDM_[A-Z0-9_]+)_MEM_LIMIT:-([^}]+)\}")
_ENV_SWAP = re.compile(r"\$\{(KTDM_[A-Z0-9_]+)_MEMSWAP_LIMIT:-([^}]+)\}")


def _host_limited(services: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """`mem_limit`가 호스트별 env(`KTDM_*_MEM_LIMIT`)에서 오는 서비스."""
    return {name: service for name, service in services.items()
            if _ENV_LIMIT.fullmatch(str(service.get("mem_limit", "")))}


def _with_memory_keys(services: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """`mem_limit`·`memswap_limit`·`deploy.resources.limits.memory` 중 하나라도 가진 서비스 — memswap만 있는 서비스도 잰다."""
    return {name: service for name, service in services.items()
            if {"mem_limit", "memswap_limit"} & set(service)
            or (service.get("deploy") or {}).get("resources", {}).get("limits", {}).get("memory") is not None}


def test_every_host_limited_service_pairs_a_memswap_variable():
    """호스트별 상한마다 같은 접두의 `KTDM_*_MEMSWAP_LIMIT` 한 쌍(ADR-58 결정 8 ⅳ) — compose 보간은 더하기를 못 한다.
    기본값끼리도 규칙을 지킨다: 상한 없음 `0`이면 `0`, 아니면 상한 + 1m."""
    services = _compose()["services"]
    limited = _host_limited(services)
    assert {_PG, "kor-travel-geo-dagster-code-server", "kor-travel-weather-dagster-code-server",
            "kor-travel-map-api", "pinvi-api"} <= set(limited)
    for name, service in limited.items():
        memory = _ENV_LIMIT.fullmatch(str(service["mem_limit"]))
        swap = _ENV_SWAP.fullmatch(str(service.get("memswap_limit", "")))
        assert memory and swap and swap.group(1) == memory.group(1), name
        assert not memswap_violations({name: {"mem_limit": memory.group(2), "memswap_limit": swap.group(2)}}), name


def test_every_memory_limit_in_the_compose_keeps_swap_at_one_mebibyte():
    """상한이 있는 **모든** 서비스(리터럴 포함 — concierge cs·map valkey)가 기본값 렌더에서 memswap = 상한 + 1m.
    `memswap == mem`은 systemd cgroup driver에서 swap 무제한이 된다(`docs/memswap-systemd.md`)."""
    services = {
        name: {key: compose_default(str(service[key])) if key != "deploy" else service[key]
               for key in ("mem_limit", "memswap_limit", "deploy") if key in service}
        for name, service in _with_memory_keys(_compose()["services"]).items()
    }
    assert {"kor-travel-concierge-dagster-code-server", "kor-travel-map-valkey"} <= set(services)
    assert memswap_violations(services) == []


def test_the_real_compose_render_obeys_the_memswap_rule(tmp_path):
    """원문 compose를 실제 `docker compose config`로 렌더한 문서(모든 profile, 기본값)에 같은 검사를 돌린다 — Manager가
    해석 단계에서 보는 것과 같은 모양(바이트 문자열)이다. Docker가 없으면 건너뛴다."""
    from test_compose_log_limits import _rendered_services

    rendered = _rendered_services(tmp_path)
    limited = {name for name, service in rendered.items() if service.get("mem_limit")}
    assert {"kor-travel-map-api", "pinvi-api", "kor-travel-map-valkey"} <= limited
    assert memswap_violations(rendered) == []


@pytest.mark.parametrize(
    ("memory", "swap", "ok"),
    [
        ("3g", "3073m", True), ("3221225472", "3222274048", True), ("0", "0", True), (None, None, True),
        ("3g", "3g", False),  # 옛 규칙 — systemd driver에서 swap 무제한
        ("3g", None, False),  # memswap 변수를 빠뜨린 `.env` — Docker 기본 2배
        ("3g", "6g", False), ("0", "1m", False), ("3g", "lots", False),
        (None, "1025m", False),  # `KTDM_*_MEM_LIMIT=0`만 주고 memswap 변수는 기본값 — memswap만 남는다
    ],
)
def test_memswap_policy_judges_resolved_values(memory, swap, ok):
    service = {key: value for key, value in (("mem_limit", memory), ("memswap_limit", swap)) if value is not None}
    assert (memswap_violations({"svc": service}) == []) is ok


@pytest.mark.parametrize(
    "service",
    [
        {"deploy": {"resources": {"limits": {"memory": "512m"}}}},
        {"mem_limit": "512m", "memswap_limit": "513m", "deploy": {"resources": {"limits": {"memory": "512m"}}}},
    ],
)
def test_memswap_policy_rejects_deploy_memory_limits(service):
    """`deploy.resources.limits.memory`에는 memswap 짝이 없다(Docker 기본 2배) — 상한은 `mem_limit` 한 자리로만."""
    assert memswap_violations({"svc": service}) == ["svc"]


def test_memswap_policy_ignores_deploy_reservations():
    service = {"mem_limit": "512m", "memswap_limit": "513m", "deploy": {"resources": {"reservations": {"memory": "256m"}}}}
    assert memswap_violations({"svc": service}) == []


@pytest.mark.parametrize("name", [_PG, "kor-travel-geo-dagster-code-server"])
def test_pg_and_geo_code_server_have_no_effective_limit_on_the_default_host(name):
    # 기본 `0` = 상한 없음(compose가 렌더에서 지운다) — n150에서 실효 mem_limit가 생기면 빨강.
    service = _compose()["services"][name]
    assert compose_default(service["mem_limit"]) == "0"
    assert compose_default(service["memswap_limit"]) == "0"


def test_weather_code_server_keeps_todays_limit_by_default():
    service = _compose()["services"]["kor-travel-weather-dagster-code-server"]
    assert compose_default(service["mem_limit"]) == "4g"
    assert compose_default(service["memswap_limit"]) == "4097m"
    assert service["oom_score_adj"] == -500


@pytest.mark.parametrize("name", ["kor-travel-map-api", "pinvi-api"])
def test_api_processes_are_kept_out_of_swap_by_default(name):
    # T-READ-MGR-03(F-02): 기본 호스트(n150)에서도 실효 상한이 있어야 memswap 규칙이 swap을 막는다 — `0`이면 둘 다 빠진다.
    service = _compose()["services"][name]
    assert name in _host_limited(_compose()["services"])
    assert compose_default(service["mem_limit"]) not in {"0", ""}


def test_oom_priorities():
    compose = _compose()
    services = compose["services"]
    assert services[_PG]["oom_score_adj"] == -800
    # plane은 렌더된 모델에서 파생한다(`compose config`처럼 기본값으로 보간한 문서 — 이름을 적지 않는다).
    rendered = re.sub(r"\$\{[A-Z0-9_]+:-([^${}]*)\}", r"\1", yaml.safe_dump(compose))
    plane = derive_shared_dagster_plane(yaml.safe_load(rendered))
    for name in plane.services:
        assert services[name]["oom_score_adj"] == -600, name


def test_db_init_geo_creates_the_four_extensions_in_x_extension():
    script = _compose()["services"]["kor-travel-shared-db-init-geo"]["command"][-1]
    assert 'CREATE SCHEMA IF NOT EXISTS x_extension' in script
    assert 'for extension in postgis pg_trgm unaccent pg_stat_statements; do' in script
    assert 'CREATE EXTENSION IF NOT EXISTS $$extension WITH SCHEMA x_extension' in script
    assert 'GRANT USAGE ON SCHEMA x_extension TO' in script
    # 확장 생성이 role·DB·CONNECT 뒤에 온다(DB가 있어야 한다).
    assert script.index("createdb") < script.index("CREATE SCHEMA IF NOT EXISTS x_extension")


@pytest.mark.parametrize(
    ("image", "refused"),
    [
        (None, False),  # 기본값(n150 digest 핀)
        ("imresamu/postgis:18-3.6@sha256:" + "a" * 64, False),  # odroid 형태
        ("postgis/postgis:17-3.5@sha256:" + "a" * 64, True),  # 다른 major — PGDATA(18)를 거부한다
        ("postgis/postgis:16-3.5@sha256:" + "a" * 64, True),  # 옛 major — 업그레이드된 PGDATA(18)를 거부한다
        ("imresamu/postgis:18-3.6", True),  # floating tag
        ("postgis/postgis:latest@sha256:" + "a" * 64, True),  # major가 태그에 없다
    ],
)
def test_the_server_image_must_be_a_digest_pinned_pgdata_major(project, capsys, image, refused):  # noqa: F811
    """`.env`의 `KTDM_POSTGRES_IMAGE`가 다른 major·floating tag면 재생성된 공용 PG가 전 테넌트를 끊는다 — `targets validate`
    (설치기 flip 전)와 `ensure` 프리플라이트가 같은 규칙으로 거부한다. 대상은 registry가 PostgreSQL로 선언한 서비스다."""
    from test_workspace_digest_validate import _validate

    from kor_travel_docker_manager.services.ensure_preflight import ensure_preflight
    from kor_travel_docker_manager.services.errors import DeploymentContractError
    from kor_travel_docker_manager.services.postgres_image import (
        declared_postgres_services,
        postgres_image_violations,
    )

    if image is not None:
        (project / ".env").write_text(f"KTDM_POSTGRES_IMAGE={image}\n", encoding="utf-8")
    code, _out, err = _validate(capsys)
    assert (code == 1 and "digest-pinned major" in err) if refused else code == 0, err

    declared = declared_postgres_services(registry.load_targets_config())
    assert declared == {_PG}
    default = compose_default(_compose()["services"][_PG]["image"])
    rendered = {"services": {_PG: {"image": image or default}}}
    no_docker = lambda _command: pytest.fail("이미지 가드는 docker를 부르기 전에 끝난다")  # noqa: E731
    if refused:
        with pytest.raises(DeploymentContractError, match="digest-pinned major"):
            ensure_preflight(rendered, [_PG], {}, run=no_docker, postgres_services=declared)
    else:
        assert postgres_image_violations(rendered["services"], declared) == []


def test_no_service_disables_the_oom_killer():
    # -1000은 커널 OOM killer에서 아예 빠진다(호스트 전체가 대신 죽는다) — 우선순위는 -999까지만.
    for name, service in _compose()["services"].items():
        assert int(service.get("oom_score_adj", 0)) >= -999, name
