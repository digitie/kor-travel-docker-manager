"""F1D의 일회성 schema bootstrap Compose 경계를 회귀 고정한다."""

from __future__ import annotations

import functools
import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import tempfile
from copy import deepcopy
from pathlib import Path
from types import MappingProxyType, SimpleNamespace
from typing import Any
from unittest.mock import Mock

import pytest
import yaml
from test_c6c_cancel_probe_resume import _rehearsal_environment

from kor_travel_docker_manager.services import c6c_deployment as c6c_deployment_module
from kor_travel_docker_manager.services import compose_service as compose_service_module
from kor_travel_docker_manager.services import registry as registry_module
from kor_travel_docker_manager.services import ui_password_rotation
from kor_travel_docker_manager.services.c6c_deployment import (
    _CANDIDATE_ALLOWED_SYSTEM_BINDS,
    C6cBuildProvenance,
    ComposeCandidateContractError,
    DeploymentContractError,
    _candidate_volume_mounts,
    _validate_feature_create_credentials,
    _validate_map_production_secret_values,
    derive_curation_service_principal_environment,
    validate_compose_candidate_protected_values,
    validate_concierge_ui_canonical_compose_boundary,
    validate_resolved_c6c_build_provenance,
    validate_resolved_compose_candidate_protected_values,
    validate_runtime_secret_isolation,
)
from kor_travel_docker_manager.services.compose_service import (
    ComposeEnvFileIdentity,
    ComposeEnvironmentSnapshot,
    ComposeExternalInputSnapshot,
    ComposeService,
    ComposeTransactionSnapshot,
)
from kor_travel_docker_manager.services.docker_service import (
    ContainerConfigValidationError,
    validate_container_config_update,
)
from kor_travel_docker_manager.services.map_application_candidate import (
    MapApplicationCandidate,
)
from kor_travel_docker_manager.services.pinned_runtime_rebuild import (
    CandidateRuntimeBuild,
)
from kor_travel_docker_manager.services.pinned_runtime_release import (
    current_pinned_runtime_release,
)
from kor_travel_docker_manager.services.pinned_runtime_sources import (
    MaterializedRuntimeSource,
    PinnedRuntimeSourceMaterialization,
)
from kor_travel_docker_manager.services.registry import (
    load_compose_bind_allowlist,
)

_ROOT = Path(__file__).resolve().parents[2]
_COMPOSE_PATH = _ROOT / "docker-compose.yml"
def _map_dagster_runtime_services() -> tuple[str, ...]:
    """지금 떠 있어야 할 Map Dagster 서비스 — 설치 모델에서 파생한다(ADR-54). `own`이면 webserver·daemon, 공용 plane에
    합류했으면(2026-10-01) code-server 하나다. 이 파일은 **실제 compose**를 렌더하므로 실제 모델을 본다."""

    from kor_travel_docker_manager.services.runtime_topology import runtime_topology

    return runtime_topology().services_for(("map_dagster", "map_dagster_daemon"))


def _map_runtime_services() -> tuple[str, ...]:
    return ("kor-travel-map-api", "kor-travel-map-ui", *_map_dagster_runtime_services())

_MAP_DATABASE_ONESHOT_SERVICES = (
    "kor-travel-map-db-role-bootstrap",
    "kor-travel-map-application-schema",
)


def _pinvi_dagster_carrier() -> str:
    """PinVi Dagster 이미지를 빌드·실행하는 서비스 — 설치 모델에서 파생한다(ADR-54). `own`이면 webserver,
    공용 plane에 합류했으면 code-server다. 이 파일은 **실제 compose**를 렌더하므로 실제 모델을 본다."""

    from kor_travel_docker_manager.services.runtime_topology import runtime_topology

    return runtime_topology().require_service("pinvi_dagster")


def _pinvi_runtime_services() -> tuple[str, ...]:
    return ("pinvi-api", "pinvi-web", _pinvi_dagster_carrier())


_PINVI_BOOTSTRAP_MAP_ENVIRONMENT = frozenset(
    {
        "PINVI_KOR_TRAVEL_MAP_ADMIN_BASE_URL",
        "PINVI_KOR_TRAVEL_MAP_OPS_READ_TOKEN",
        "PINVI_KOR_TRAVEL_MAP_OPS_CANCEL_TOKEN",
    }
)

_FEATURE_CREATE_TOKEN = "manual-feature-create-contract-token-0000"
_MAP_API_IMAGE_ID = f"sha256:{'1' * 64}"
_MAP_DAGSTER_IMAGE_ID = f"sha256:{'2' * 64}"


def _runtime_secret_config() -> SimpleNamespace:
    return SimpleNamespace(
        map_container="map-api",
        pinvi_container="pinvi-api",
        map_ui_container="map-ui",
        pinvi_web_container="pinvi-web",
        read_token="r" * 32,
        cancel_token="c" * 32,
        fixture_token="f" * 32,
        map_admin_proxy_secret="a" * 32,
        map_service_token="s" * 32,
        map_cursor_signing_secret="u" * 32,
        map_metrics_enabled="false",
        map_metrics_token="",
        map_geo_api_key="g" * 32,
        admin_features_read_token="",
        research_token="",
        research_digest="",
        research_key="",
        research_enabled="false",
        enrichment_token="",
        enrichment_digest="",
        enrichment_digest_next="",
        feature_create_token="feature-token",
        feature_create_enabled="true",
        map_ui_password_hash="pbkdf2_sha256$100000$salt$digest",
        map_ui_session_secret="q" * 32,
        contract_generation="c6c-ops-v1",
        smoke=SimpleNamespace(
            map_ui_username="admin",
            map_ui_password="map-password",
            pinvi_admin_email="admin@example.test",
            pinvi_admin_password="pinvi-password",
        ),
    )


def _runtime_environment(values: dict[str, str]) -> list[str]:
    return [f"{name}={value}" for name, value in values.items()]


def _valid_runtime_configs(config: Any) -> dict[str, dict[str, Any]]:
    """`validate_runtime_secret_isolation`이 통과시키는 정본 런타임 inspection."""

    map_environment = {
        c6c_deployment_module._MAP_READ_ENV: config.read_token,
        c6c_deployment_module._MAP_CANCEL_ENV: config.cancel_token,
        c6c_deployment_module._MAP_FIXTURE_ENV: config.fixture_token,
        c6c_deployment_module._MAP_REQUIRED_ENV: "true",
        c6c_deployment_module._MAP_ADMIN_PROXY_ENV: config.map_admin_proxy_secret,
        c6c_deployment_module._MAP_SERVICE_TOKEN_ENV: config.map_service_token,
        c6c_deployment_module._MAP_CURSOR_SIGNING_SECRET_ENV: (
            config.map_cursor_signing_secret
        ),
        c6c_deployment_module._MAP_GEO_API_KEY_SOURCE_ENV: config.map_geo_api_key,
        c6c_deployment_module._MAP_FEATURE_CREATE_TOKEN_DIGEST_ENV: hashlib.sha256(
            config.feature_create_token.encode("utf-8")
        ).hexdigest(),
        c6c_deployment_module._MAP_FEATURE_CREATE_ENABLED_ENV: (
            config.feature_create_enabled
        ),
        c6c_deployment_module._MAP_PROMETHEUS_METRICS_ENABLED_ENV: config.map_metrics_enabled,
        **c6c_deployment_module._MAP_PRODUCTION_API_LITERAL_VALUES,
    }
    runtime_configs = {
        config.map_container: {
            "Env": _runtime_environment(map_environment),
            "Entrypoint": ["/app/docker/api-entrypoint.sh"],
            "Cmd": None,
        },
        config.pinvi_container: {
            "Env": _runtime_environment(
                {
                    c6c_deployment_module._PINVI_READ_ENV: config.read_token,
                    c6c_deployment_module._PINVI_CANCEL_ENV: config.cancel_token,
                    c6c_deployment_module._PINVI_MAP_SERVICE_TOKEN_ENV: (
                        config.map_service_token
                    ),
                }
            )
        },
        config.map_ui_container: {
            "Env": _runtime_environment(
                {
                    c6c_deployment_module._MAP_UI_USERNAME_ENV: (
                        config.smoke.map_ui_username
                    ),
                    c6c_deployment_module._MAP_UI_PASSWORD_HASH_ENV: (
                        config.map_ui_password_hash
                    ),
                    c6c_deployment_module._MAP_UI_SESSION_SECRET_ENV: (
                        config.map_ui_session_secret
                    ),
                    c6c_deployment_module._MAP_ADMIN_PROXY_ENV: (
                        config.map_admin_proxy_secret
                    ),
                    c6c_deployment_module._MAP_UI_GEO_API_KEY_ENV: (
                        config.map_geo_api_key
                    ),
                    c6c_deployment_module._MAP_FEATURE_CREATE_TOKEN_ENV: (
                        config.feature_create_token
                    ),
                }
            )
        },
        # Geo key를 받는 Map Dagster 컨테이너는 스위치에서 파생한다(ADR-54) — 공용 plane이면 code-server 하나.
        **{
            container: {
                "Env": _runtime_environment(
                    {
                        c6c_deployment_module._MAP_GEO_API_KEY_SOURCE_ENV: (
                            config.map_geo_api_key
                        )
                    }
                )
            }
            for container in c6c_deployment_module._map_dagster_secret_isolation_containers()
        },
    }
    return runtime_configs


def test_map_runtime_requires_the_image_entrypoint_and_empty_command(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        c6c_deployment_module,
        "_validate_map_production_secrets",
        lambda _config: None,
    )
    config = _runtime_secret_config()
    runtime_configs = _valid_runtime_configs(config)

    validate_runtime_secret_isolation(runtime_configs, config)

    # ADR-069 code-server는 job 코드를 실제로 돌리므로 geo 키를 받는다 — inspection에서
    # 빠지면(=rebuild가 기동하지 않으면) 여기서 멈춘다.
    broken = deepcopy(runtime_configs)
    del broken["kor-travel-map-dagster-code-server-latest"]
    with pytest.raises(DeploymentContractError, match="required C6c container is missing"):
        validate_runtime_secret_isolation(broken, config)

    broken = deepcopy(runtime_configs)
    broken[config.map_container]["Entrypoint"] = None
    with pytest.raises(DeploymentContractError, match="immutable image entrypoint"):
        validate_runtime_secret_isolation(broken, config)

    broken = deepcopy(runtime_configs)
    broken[config.map_container]["Cmd"] = ["./docker/api-entrypoint.sh"]
    with pytest.raises(DeploymentContractError, match="immutable image entrypoint"):
        validate_runtime_secret_isolation(broken, config)

    broken = deepcopy(runtime_configs)
    del broken[config.map_container]["Cmd"]
    with pytest.raises(DeploymentContractError, match="immutable image entrypoint"):
        validate_runtime_secret_isolation(broken, config)


def test_runtime_isolation_matches_protected_env_names_as_whole_identifiers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """PinVi 자신의 geo 키 env(`PINVI_KOR_TRAVEL_GEO_API_KEY`)는 Map UI의 보호 이름이 아니다.

    2026-10-15 t1015b: 날 substring 검사가 이 env 항목을 `KOR_TRAVEL_GEO_API_KEY` 누출로
    오판해 배포 뒤 검증이 멈췄다. 이름은 식별자 경계로만 맞추고, 진짜 참조는 그대로 잡는다.
    """

    monkeypatch.setattr(
        c6c_deployment_module,
        "_validate_map_production_secrets",
        lambda _config: None,
    )
    config = _runtime_secret_config()
    geo_name = c6c_deployment_module._MAP_UI_GEO_API_KEY_ENV
    pinvi = config.pinvi_container

    allowed = _valid_runtime_configs(config)
    allowed[pinvi]["Env"].append(f"PINVI_{geo_name}=pinvi-own-geo-key")
    allowed[pinvi]["Labels"] = {"note": f"reads PINVI_{geo_name}_FILE"}
    validate_runtime_secret_isolation(allowed, config)

    # 정확 이름 검사(env 이름이 보호 집합)와 scalar 순회 이름 검사(`contains_env_name`)를 갈라 본다.
    exact_name = "protected value is present in an unauthorized container"
    scalar_walk = "leaks outside its exact environment path"
    leaks: list[tuple[str, Any, str]] = [
        ("Env", f"{geo_name}=not-a-c6c-secret", exact_name),
        ("Env", f"PINVI_WRAPPER=exec app --geo-key ${{{geo_name}}}", scalar_walk),
        ("Cmd", ["sh", "-c", f"exec app --geo-key ${{{geo_name}}}"], scalar_walk),
        ("Cmd", ["sh", "-c", f"exec app --geo-key ${geo_name}"], scalar_walk),
        ("Entrypoint", ["sh", "-c", f'echo "${{{geo_name}:-}}"'], scalar_walk),
        ("Labels", {"com.example.env": f"uses {geo_name} at boot"}, scalar_walk),
        ("Labels", {geo_name: "present"}, scalar_walk),
    ]
    for field_name, leak, message in leaks:
        broken = deepcopy(_valid_runtime_configs(config))
        if field_name == "Env":
            broken[pinvi]["Env"].append(leak)
        else:
            broken[pinvi][field_name] = leak
        with pytest.raises(DeploymentContractError, match=message):
            validate_runtime_secret_isolation(broken, config)


def test_the_pinvi_web_may_hold_the_map_hash_it_was_seeded_with_and_nothing_else(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """PinVi의 첫 관리자는 Map의 해시를 옮겨 만든다. 그 변수 하나에 값 전체가 같을 때만 받아들인다."""

    monkeypatch.setattr(c6c_deployment_module, "_validate_map_production_secrets", lambda _config: None)
    config = _runtime_secret_config()
    name, seeded = "PINVI_ADMIN_UI_PASSWORD_HASH", config.map_ui_password_hash

    def check(container: str, *environment: str, **extra: Any) -> None:
        runtime = _valid_runtime_configs(config)
        runtime.setdefault(container, {"Env": []})["Env"].extend(environment)
        runtime[container].update(extra)
        validate_runtime_secret_isolation(runtime, config)

    check(config.pinvi_web_container, f"{name}={seeded}")
    check(config.pinvi_web_container, f"{name}=pbkdf2_sha256$100000$other$digest")
    for container, environment, extra in (
        (config.pinvi_container, [f"{name}={seeded}"], {}),
        (config.pinvi_web_container, [f"PINVI_OTHER={seeded}"], {}),
        (config.pinvi_web_container, [f"{name}={seeded} "], {}),
        (config.pinvi_web_container, [f"{name}={config.map_ui_session_secret}"], {}),
        (config.pinvi_web_container, [f"{name}={seeded}"], {"Labels": {"note": seeded}}),
        (config.pinvi_web_container, [f"{name}={seeded}"], {"Cmd": ["serve", seeded]}),
    ):
        with pytest.raises(DeploymentContractError, match="leaks"):
            check(container, *environment, **extra)


def _rendered(runtime: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """`docker compose config`가 같은 환경을 적는 모양. 값 속 `$`는 `$$`다."""

    return {
        "services": {
            f"{container}-service": {
                "container_name": container,
                "environment": {
                    name: value.replace("$", "$$")
                    for name, value in (item.split("=", 1) for item in document["Env"])
                },
            }
            for container, document in runtime.items()
        }
    }


_NEXT_KEYS = {
    "KOR_TRAVEL_MAP_API_SERVICE_TOKEN": "map_service_token",
    "KOR_TRAVEL_MAP_API_OPS_READ_TOKEN": "read_token",
    "KOR_TRAVEL_MAP_API_OPS_CANCEL_TOKEN": "cancel_token",
    "KOR_TRAVEL_MAP_API_OPS_FIXTURE_TOKEN": "fixture_token",
}


@pytest.mark.parametrize(("container", "name", "source", "attribute"), [
    *(("map_container", f"{name}_NEXT", name, attribute) for name, attribute in _NEXT_KEYS.items()),
    ("pinvi_web_container", "PINVI_ADMIN_UI_USERNAME", "KTDM_C6C_PINVI_ADMIN_EMAIL", "smoke.pinvi_admin_email"),
    ("pinvi_web_container", "PINVI_ADMIN_UI_SESSION_SECRET", "KOR_TRAVEL_MAP_UI_SESSION_SECRET", "map_ui_session_secret"),
    ("pinvi_web_container", "PINVI_ADMIN_PROXY_SECRET", "KOR_TRAVEL_MAP_ADMIN_PROXY_SECRET", "map_admin_proxy_secret"),
    ("pinvi_container", "PINVI_ADMIN_UI_PASSWORD_HASH", "KOR_TRAVEL_MAP_UI_ADMIN_PASSWORD_HASH", "map_ui_password_hash"),
])
def test_an_equal_value_that_the_check_after_the_switch_refuses_is_found_before_it(
    monkeypatch: pytest.MonkeyPatch, container: str, name: str, source: str, attribute: str
) -> None:
    """서로 다른 두 설정의 값이 같으면 멈추기 전에 이름만 알린다. 값이 다르면 앞뒤 확인이 모두 지나간다."""

    monkeypatch.setattr(c6c_deployment_module, "_validate_map_production_secrets", lambda _config: None)
    config = _runtime_secret_config()
    target, secret = getattr(config, container), config
    for part in attribute.split("."):
        secret = getattr(secret, part)

    def overlaps(value: str, *, refused: bool) -> list[str]:
        runtime = _valid_runtime_configs(config)
        runtime.setdefault(config.pinvi_web_container, {"Env": []})
        runtime[target]["Env"].append(f"{name}={value}")
        found = c6c_deployment_module.runtime_secret_overlaps(
            _rendered(runtime), [f"{item}-service" for item in runtime], config
        )
        if refused:
            with pytest.raises(DeploymentContractError, match="leaks in an unauthorized variable"):
                validate_runtime_secret_isolation(runtime, config)
        else:
            validate_runtime_secret_isolation(runtime, config)
        return found

    assert overlaps(str(secret), refused=True) == [f"{target}-service {name} repeats {source}"]
    # 키 교체의 두 단계: 새 키를 더하고, 지금 키를 바꾼 뒤 옛 키를 남긴다. 둘 다 지금 키와 다르다.
    assert overlaps("another-value-" + "7" * 40, refused=False) == []
    assert overlaps("", refused=False) == []


def test_the_check_before_the_switch_allows_the_seeded_hash_and_only_reads_the_given_services() -> None:
    config = _runtime_secret_config()
    runtime = _valid_runtime_configs(config)
    runtime[config.pinvi_web_container] = {"Env": [f"PINVI_ADMIN_UI_PASSWORD_HASH={config.map_ui_password_hash}"]}
    runtime["elsewhere"] = {"Env": [f"OTHER={config.read_token}"]}
    rendered = _rendered(runtime)
    services = [f"{item}-service" for item in runtime]
    overlaps = c6c_deployment_module.runtime_secret_overlaps

    assert overlaps(rendered, services[:-1], config) == []
    assert overlaps(rendered, services, config) == ["elsewhere-service OTHER repeats KOR_TRAVEL_MAP_API_OPS_READ_TOKEN"]
    web = rendered["services"][f"{config.pinvi_web_container}-service"]["environment"]
    web["PINVI_ADMIN_UI_PASSWORD_HASH"] += "x"
    assert len(overlaps(rendered, services[:-1], config)) == 1


def _map_ui_auth_runtime(config: Any) -> dict[str, Any]:
    """`validate_current_map_ui_auth_runtime`(계약 v4)이 통과시키는 Map UI inspection."""

    return {
        "Env": _runtime_environment(
            {
                c6c_deployment_module._MAP_UI_USERNAME_ENV: config.smoke.map_ui_username,
                c6c_deployment_module._MAP_UI_PASSWORD_HASH_ENV: config.map_ui_password_hash,
                c6c_deployment_module._MAP_UI_SESSION_SECRET_ENV: config.map_ui_session_secret,
                c6c_deployment_module._MAP_ADMIN_PROXY_ENV: config.map_admin_proxy_secret,
                c6c_deployment_module._MAP_UI_GEO_API_KEY_ENV: config.map_geo_api_key,
                c6c_deployment_module._MAP_FEATURE_CREATE_TOKEN_ENV: config.feature_create_token,
            }
        ),
        "Cmd": ["node", "server.js"],
    }


def test_map_ui_auth_runtime_matches_protected_env_names_as_whole_identifiers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Map UI 인증 scalar 순회도 이름을 식별자 경계로만 맞춘다(같은 helper)."""

    monkeypatch.setattr(
        c6c_deployment_module,
        "_validate_map_production_secrets",
        lambda _config: None,
    )
    config = _runtime_secret_config()
    geo_name = c6c_deployment_module._MAP_UI_GEO_API_KEY_ENV
    session_name = c6c_deployment_module._MAP_UI_SESSION_SECRET_ENV

    runtime = _map_ui_auth_runtime(config)
    c6c_deployment_module.validate_current_map_ui_auth_runtime(runtime, config)

    runtime["Env"].append(f"PINVI_{geo_name}=not-a-c6c-secret")
    runtime["Labels"] = {"note": f"reads {session_name}_FILE"}
    c6c_deployment_module.validate_current_map_ui_auth_runtime(runtime, config)

    broken = _map_ui_auth_runtime(config)
    broken["Cmd"] = ["sh", "-c", f"exec node server.js --key ${{{geo_name}}}"]
    with pytest.raises(
        DeploymentContractError,
        match="authentication leaks outside its exact environment path",
    ):
        c6c_deployment_module.validate_current_map_ui_auth_runtime(broken, config)


def _map_source_services() -> dict[str, Any]:
    """계약 v4 Map source compose의 보호 scalar 트리 정본 형상."""

    api_environment = dict(compose_service_module._MAP_SOURCE_V3_API_ENVIRONMENT)
    api_environment[
        "KOR_TRAVEL_MAP_API_CURSOR_SIGNING_SECRET"
    ] = compose_service_module._MAP_SOURCE_V4_CURSOR_ENV_VALUE
    services: dict[str, Any] = {
        "api": {"environment": api_environment},
        "frontend": {
            "environment": dict(compose_service_module._MAP_SOURCE_V3_UI_ENVIRONMENT)
        },
    }
    for service_name in (
        "dagster-db-init",
        "dagster-db-init-fresh-300",
        "dagster",
        "dagster-code-server",
        "dagster-daemon",
        "dagster-storage-migrate",
    ):
        services[service_name] = {
            "environment": {
                "KOR_TRAVEL_MAP_DAGSTER_PROFILE": (
                    "local-dev"
                    if service_name == "dagster-db-init-fresh-300"
                    else compose_service_module._MAP_SOURCE_DAGSTER_PROFILE_FALLBACK_VALUE
                )
            }
        }
    return services


def test_map_source_protected_names_match_as_whole_identifiers() -> None:
    """`matching_names`는 보호 이름을 식별자 전체로만 센다 — 늘린 이름은 다른 이름이다."""

    proxy_name = "KOR_TRAVEL_MAP_ADMIN_PROXY_SECRET"
    assert proxy_name in compose_service_module._MAP_SOURCE_PROTECTED_ENV_VALUES

    services = _map_source_services()
    services["frontend"]["environment"][f"PINVI_{proxy_name}"] = "x"
    services["frontend"]["environment"]["PREVIOUS"] = f"${{{proxy_name}_OLD:-}}"
    compose_service_module._validate_map_source_protected_scalar_tree(
        {"services": services},
        contract_version=4,
    )

    services = _map_source_services()
    services["frontend"]["environment"]["COPY"] = f"${{{proxy_name}}}"
    with pytest.raises(
        DeploymentContractError, match="protected placeholder outside its exact path"
    ):
        compose_service_module._validate_map_source_protected_scalar_tree(
            {"services": services},
            contract_version=4,
        )


def test_runtime_isolation_still_finds_secret_values_anywhere(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """값 검사는 경계 없이 그대로다 — 보호 값은 다른 이름·라벨 속에 박혀도 누출이다."""

    monkeypatch.setattr(
        c6c_deployment_module,
        "_validate_map_production_secrets",
        lambda _config: None,
    )
    config = _runtime_secret_config()
    pinvi = config.pinvi_container

    broken = _valid_runtime_configs(config)
    broken[pinvi]["Env"].append(f"PINVI_KOR_TRAVEL_GEO_API_KEY=x{config.map_geo_api_key}x")
    with pytest.raises(DeploymentContractError, match="secret value leaks"):
        validate_runtime_secret_isolation(broken, config)

    broken = _valid_runtime_configs(config)
    broken[pinvi]["Labels"] = {"note": f"token={config.map_service_token}"}
    with pytest.raises(DeploymentContractError, match="leaks outside its exact"):
        validate_runtime_secret_isolation(broken, config)


def test_runtime_isolation_binds_pinvi_map_service_token_to_its_exact_path(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """PinVi transport(ADR-076)는 Map service token을 pinvi-api의 그 이름에서만, 그 값으로만 받는다."""

    monkeypatch.setattr(
        c6c_deployment_module,
        "_validate_map_production_secrets",
        lambda _config: None,
    )
    config = _runtime_secret_config()
    pinvi = config.pinvi_container
    name = c6c_deployment_module._PINVI_MAP_SERVICE_TOKEN_ENV

    validate_runtime_secret_isolation(_valid_runtime_configs(config), config)

    def without(env: list[str]) -> list[str]:
        return [entry for entry in env if not entry.startswith(f"{name}=")]

    broken = _valid_runtime_configs(config)
    broken[pinvi]["Env"] = without(broken[pinvi]["Env"])
    with pytest.raises(DeploymentContractError, match="wiring is missing"):
        validate_runtime_secret_isolation(broken, config)

    broken = _valid_runtime_configs(config)
    broken[pinvi]["Env"] = [*without(broken[pinvi]["Env"]), f"{name}={'z' * 32}"]
    with pytest.raises(DeploymentContractError, match="wiring is invalid"):
        validate_runtime_secret_isolation(broken, config)

    broken = _valid_runtime_configs(config)
    broken[config.map_ui_container]["Env"].append(f"{name}={config.map_service_token}")
    with pytest.raises(DeploymentContractError, match="unauthorized container"):
        validate_runtime_secret_isolation(broken, config)

    broken = _valid_runtime_configs(config)
    broken[pinvi]["Env"].append(f"PINVI_OTHER_TOKEN={config.map_service_token}")
    with pytest.raises(DeploymentContractError, match="secret value leaks"):
        validate_runtime_secret_isolation(broken, config)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("KOR_TRAVEL_GEO_API_KEY=x", True),
        ("${KOR_TRAVEL_GEO_API_KEY:-}", True),
        ("$KOR_TRAVEL_GEO_API_KEY", True),
        ('{"KOR_TRAVEL_GEO_API_KEY": 1}', True),
        ("uses KOR_TRAVEL_GEO_API_KEY.", True),
        ("PINVI_KOR_TRAVEL_GEO_API_KEY=x", False),
        ("KOR_TRAVEL_GEO_API_KEY_FILE=x", False),
        ("KOR_TRAVEL_MAP_KOR_TRAVEL_GEO_API_KEY=x", False),
        ("kor_travel_geo_api_key", False),
    ],
)
def test_contains_env_name_uses_identifier_boundaries(text: str, expected: bool) -> None:
    assert (
        c6c_deployment_module.contains_env_name(text, "KOR_TRAVEL_GEO_API_KEY")
        is expected
    )


def _shared_postgres_contract_pgdata() -> str:
    """ADR-46 — kor-travel-shared-postgres resolved bind이 요구하는, 실제로 존재하는 경로.

    이미 존재하는 checkout 디렉터리를 우연히 재사용하지 않고 직접 만든다 — 이 값이
    없는 환경(CI 등)에서도 안전하다.
    """

    path = Path(tempfile.gettempdir()) / "ktdm-shared-postgres-contract-pgdata"
    path.mkdir(parents=True, exist_ok=True)
    return str(path)


def _compose_contract_environment() -> dict[str, str]:
    return {
        **os.environ,
        "KOR_TRAVEL_SHARED_PGDATA": _shared_postgres_contract_pgdata(),
        "COMPOSE_PROJECT_NAME": "ktdm-f1d-compose-contract",
        "KOR_TRAVEL_MAP_ADMIN_PROXY_SECRET": "a" * 32,
        "KOR_TRAVEL_MAP_API_CURSOR_SIGNING_SECRET": "s" * 32,
        "KOR_TRAVEL_MAP_API_OPS_CANCEL_TOKEN": "c" * 32,
        "KOR_TRAVEL_MAP_API_OPS_FIXTURE_TOKEN": "f" * 32,
        "KOR_TRAVEL_MAP_API_OPS_PRINCIPAL_REQUIRED": "true",
        "KOR_TRAVEL_MAP_API_OPS_READ_TOKEN": "r" * 32,
        "KOR_TRAVEL_MAP_API_SERVICE_TOKEN": "t" * 32,
        "KOR_TRAVEL_MAP_ADMIN_FEATURE_CREATE_TOKEN": _FEATURE_CREATE_TOKEN,
        "KOR_TRAVEL_MAP_API_ADMIN_FEATURE_CREATE_TOKEN_SHA256": hashlib.sha256(
            _FEATURE_CREATE_TOKEN.encode("utf-8")
        ).hexdigest(),
        "PINVI_KOR_TRAVEL_MAP_CURATION_SNAPSHOT_TOKEN": "n" * 32,
        "PINVI_KOR_TRAVEL_MAP_CURATION_CUTOVER_MAPPING_TOKEN": "m" * 32,
        "KOR_TRAVEL_MAP_KOR_TRAVEL_GEO_API_KEY": "v" * 32,
        # ADR-54: PinVi code-server가 공용 plane에 합류해 `x-dagster-shared-control-env`의 필수 키를 해석한다.
        "KOR_TRAVEL_DAGSTER_SHARED_APP_PASSWORD": "dagster-shared-contract-password",
        # RustFS root credential은 compose fallback 없이 필수다(`:?`, 공개 기본값 퇴역).
        "RUSTFS_ACCESS_KEY": "RUSTFSCONTRACTACCESS",
        "RUSTFS_SECRET_KEY": "rustfs-contract-secret-key-0123456789abc",
        "KOR_TRAVEL_MAP_MIGRATION_EXPECTED_HEAD": "300",
        "KOR_TRAVEL_MAP_API_IMAGE": _MAP_API_IMAGE_ID,
        "KOR_TRAVEL_MAP_DAGSTER_IMAGE": _MAP_DAGSTER_IMAGE_ID,
        "KOR_TRAVEL_MAP_DAGSTER_STORAGE_PAIRED_RECEIPT_SHA256": "4" * 64,
        "KOR_TRAVEL_MAP_POSTGRES_DB": "map_contract",
        "KOR_TRAVEL_MAP_DAGSTER_POSTGRES_DB": "map_contract_dagster",
        # ADR-53: Map DB는 공용 instance에 산다 — DSN 포트는 그 instance의 `-p`(기본 11000)다.
        # Map 전용 superuser·bootstrap DSN·ADR-100 superset 키는 없다(S1, D10).
        "KOR_TRAVEL_MAP_DAGSTER_METADATA_USER": "map_contract_dagster",
        "KOR_TRAVEL_MAP_DAGSTER_METADATA_PASSWORD": "map-contract-dagster-metadata-password",
        "KOR_TRAVEL_MAP_SERVICE_PASSWORD": "map-contract-service-password",
        "KOR_TRAVEL_MAP_PG_DSN": (
            "postgresql+asyncpg://ktm_feature_service:map-contract-service-password@"
            "127.0.0.1:11000/map_contract"
        ),
        "KOR_TRAVEL_MAP_DAGSTER_PG_URL": (
            "postgresql://map_contract_dagster:map-contract-dagster-metadata-password@"
            "127.0.0.1:11000/map_contract_dagster"
        ),
        "KOR_TRAVEL_MAP_UI_ADMIN_PASSWORD_HASH": ("pbkdf2_sha256$100000$test-salt$test-digest"),
        "KOR_TRAVEL_MAP_UI_ADMIN_USERNAME": "admin",
        "KOR_TRAVEL_MAP_UI_SESSION_SECRET": "u" * 32,
        "KOR_TRAVEL_CONCIERGE_API_KEYS": "concierge-old-key,concierge-bff-key",
        "KOR_TRAVEL_CONCIERGE_APP_ENV": "production",
        "KOR_TRAVEL_CONCIERGE_API_AUTH_ENABLED": "true",
        "KOR_TRAVEL_CONCIERGE_BACKEND_API_KEY": "concierge-bff-key",
        "KOR_TRAVEL_CONCIERGE_UI_VWORLD_SERVICE_KEY": "concierge-browser-key",
        # provider 키 암호화 key(compose는 `:-`, activate-concierge가 필수로 검사; Fernet 44자 모양 자리값).
        "KOR_TRAVEL_CONCIERGE_CREDENTIAL_ENCRYPTION_KEY": "k" * 43 + "=",
        "KOR_TRAVEL_CONCIERGE_UI_ADMIN_USERNAME": "admin",
        "KOR_TRAVEL_CONCIERGE_UI_ADMIN_PASSWORD_HASH": (
            "pbkdf2_sha256$100000$test-salt$test-digest"
        ),
        "KOR_TRAVEL_CONCIERGE_UI_SESSION_SECRET": "c" * 32,
        "KOR_TRAVEL_CONCIERGE_UI_ADMIN_PROXY_SECRET": "p" * 32,
        "KOR_TRAVEL_CONCIERGE_UI_TRUST_FORWARDED_IPS": "false",
        "KOR_TRAVEL_CONCIERGE_UI_PUBLIC_ORIGINS": "https://concierge.example.test",
        "KOR_TRAVEL_CONCIERGE_UI_PUBLIC_API_BASE_URL": "",
        # 2026-09-28부터 기본값이 없다(`:?`) — 비밀번호 없는 기본값은 인증에서 죽었다.
        "KOR_TRAVEL_CONCIERGE_DOCKER_DATABASE_URL": (
            "postgresql+asyncpg://kor_travel_concierge_app:concierge-contract-app-password@"
            "127.0.0.1:11000/kor_travel_concierge"
        ),
        "PINVI_POSTGRES_DB": "pinvi",
        "PINVI_APP_DB_USER": "pinvi_contract_app",
        "PINVI_APP_DB_PASSWORD": "pinvi-contract-app-password",
        "PINVI_MCP_JWT_SECRET": "pinvi-contract-mcp-secret-32-bytes-minimum",
        "PINVI_ENVIRONMENT": "production",
        # ADR-46 — PinVi 앱/Dagster DSN이 실제로 접속하는 공용 instance의 cluster
        # 관리자 비밀번호. `kor-travel-shared-db-init-pinvi`가 이 secret을 참조한다.
        "KOR_TRAVEL_SHARED_POSTGRES_PASSWORD": "shared-contract-postgres-password",
    }


@functools.lru_cache(maxsize=1)
def _parsed_source_compose(text: str) -> dict[str, Any]:
    document = yaml.safe_load(text)
    assert isinstance(document, dict)
    return document


def _source_compose() -> dict[str, Any]:
    """정본 compose 원문의 새 사본. 시험마다 파일을 다시 읽고, 같은 원문이면 파싱만 재사용한다.

    280KB 원문 파싱이 이 파일 시험 시간의 대부분이었다(시험 하나가 여러 번 부른다). 키가 원문 자체라
    파일이 바뀌면 다시 파싱하고, 호출자는 깊은 사본을 받아 마음대로 고쳐도 다른 시험에 새지 않는다.
    """
    return deepcopy(_parsed_source_compose(_COMPOSE_PATH.read_text(encoding="utf-8")))


def _map_application_candidate(
    sources: PinnedRuntimeSourceMaterialization,
) -> MapApplicationCandidate:
    map_source = sources.source_for("map")
    return MapApplicationCandidate(
        candidate_commit=map_source.revision,
        candidate_git_tree=map_source.tree,
        api_image_id=_MAP_API_IMAGE_ID,
        dagster_image_id=_MAP_DAGSTER_IMAGE_ID,
        dagster_config_sha256="b" * 64,
        application_head="300",
    )


def _carry_referenced_named_volumes(fragment: dict[str, object]) -> None:
    """fragment의 service가 참조하는 정본 top-level named volume 정의를 함께 옮긴다.

    빼면 정본 compose에서는 선언된 volume이 fragment에서는 "undeclared"가 되어 validator가 정본을
    거부한다. 이름 목록을 박지 않고 mount source에서 유도한다(short·long syntax 모두).
    service를 fragment에 나중에 더하는 테스트도 이것을 다시 부른다.
    """

    services = fragment["services"]
    assert isinstance(services, dict)
    source_volumes = _source_compose().get("volumes") or {}
    assert isinstance(source_volumes, dict)
    referenced = sorted(
        {
            re.sub(r"^\$\{[A-Z_]+:-([^}]+)\}$", r"\1", str(mount["source"]))
            if isinstance(mount, dict) else mount.split(":", 1)[0]
            for service in services.values()
            if isinstance(service, dict)
            for mount in service.get("volumes") or []
            if isinstance(mount, str) or "source" in mount
        }
        & set(source_volumes)
    )
    if referenced:
        fragment["volumes"] = {name: deepcopy(source_volumes[name]) for name in referenced}


def _compose_fragment(*service_names: str) -> dict[str, object]:
    """선택 service와 그 dependency 이름을 실제 Compose resolver로 해석한다."""

    source_services = _source_compose()["services"]
    assert isinstance(source_services, dict)
    services: dict[str, object] = {
        name: deepcopy(source_services[name]) for name in service_names
    }
    pending = list(service_names)
    while pending:
        name = pending.pop()
        service = services[name]
        assert isinstance(service, dict)
        depends_on = service.get("depends_on") or {}
        assert isinstance(depends_on, dict)
        for dependency in depends_on:
            if dependency not in services:
                # PinVi DB(공용 instance) 두 서비스는 F1D target identity의 일부이므로
                # 실제 Compose 정의를 유지한다. 나머지 dependency의 실행 내용은 이 계약의
                # 대상이 아니다. `kor-travel-shared-postgres`는
                # `_declared_postgres_compose_services()`에 등록돼 있어(config/docker-targets.yml),
                # alpine stub으로 두면 POSTGRES_INITDB_ARGS가 없다며 전역 술어가 거부한다.
                if dependency in {
                    "kor-travel-shared-postgres",
                    "kor-travel-shared-db-init-pinvi",
                }:
                    services[dependency] = deepcopy(source_services[dependency])
                else:
                    # 실제 resolver가 dependency graph를 검증하게 이름만 최소 stub으로 둔다.
                    services[dependency] = {"image": "alpine:3.20"}

    fragment: dict[str, object] = {"services": services}
    _carry_referenced_named_volumes(fragment)
    if (
        "kor-travel-shared-postgres" in services
        or "kor-travel-shared-db-init-pinvi" in services
    ):
        source_secrets = _source_compose().get("secrets")
        assert isinstance(source_secrets, dict)
        fragment["secrets"] = {}
        if "kor-travel-shared-postgres" in services:
            fragment["secrets"]["kor-travel-shared-postgres-password"] = deepcopy(
                source_secrets["kor-travel-shared-postgres-password"]
            )
        # geo 패턴 전환 이후 PinVi의 app role 비밀번호도 secret file로 들어온다.
        if "kor-travel-shared-db-init-pinvi" in services:
            fragment["secrets"]["pinvi-shared-app-password"] = deepcopy(
                source_secrets["pinvi-shared-app-password"]
            )
    return fragment


def _resolved_compose(
    *service_names: str,
    environment_update: dict[str, str] | None = None,
    strip_env_file_for: frozenset[str] = frozenset(),
) -> dict[str, Any]:
    if shutil.which("docker") is None:
        pytest.skip("Docker Compose가 없어 resolved Compose 계약을 실행할 수 없음")

    environment = _compose_contract_environment()
    if environment_update is not None:
        environment.update(environment_update)
    environment = derive_curation_service_principal_environment(environment)
    compose_fragment = _compose_fragment(*service_names)
    fragment_services = compose_fragment["services"]
    assert isinstance(fragment_services, dict)
    for service_name in strip_env_file_for:
        service = fragment_services.get(service_name)
        assert isinstance(service, dict)
        service.pop("env_file", None)
    completed = subprocess.run(
        [
            "docker",
            "compose",
            "--env-file",
            "/dev/null",
            "--profile",
            "bootstrap",
            "--file",
            "-",
            "config",
            "--format",
            "json",
        ],
        cwd=_ROOT,
        env=environment,
        input=yaml.safe_dump(compose_fragment, sort_keys=False),
        text=True,
        capture_output=True,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr
    document = json.loads(completed.stdout)
    assert isinstance(document, dict)
    return document


def test_concierge_ui_canonical_contract_matches_raw_and_resolved_compose() -> None:
    environment = _compose_contract_environment()
    source = _source_compose()
    source_services = source["services"]
    assert isinstance(source_services, dict)

    c6c_deployment_module._validate_concierge_ui_canonical_contract(
        source_services,
        environment,
        resolved=False,
    )

    resolved = _resolved_compose(
        "kor-travel-concierge-api",
        "kor-travel-concierge-ui",
        # 이 검증의 대상은 canonical explicit 환경이다. API의 provider source file은
        # 별도 계약이므로 test host의 실제 source `.env`를 읽지 않는다.
        strip_env_file_for=frozenset({"kor-travel-concierge-api"}),
    )
    resolved_services = resolved["services"]
    assert isinstance(resolved_services, dict)
    c6c_deployment_module._validate_concierge_ui_canonical_contract(
        resolved_services,
        environment,
        resolved=True,
    )
    validate_concierge_ui_canonical_compose_boundary(
        source,
        resolved,
        environment=environment,
    )
    # compose는 이 key를 `:-`로 받으므로 concierge를 띄우는 경로가 빈 값을 거부해야 한다.
    for missing_key_env in (
        {k: v for k, v in environment.items() if k != "KOR_TRAVEL_CONCIERGE_CREDENTIAL_ENCRYPTION_KEY"},
        {**environment, "KOR_TRAVEL_CONCIERGE_CREDENTIAL_ENCRYPTION_KEY": "  "},
    ):
        with pytest.raises(
            ComposeCandidateContractError,
            match="KOR_TRAVEL_CONCIERGE_CREDENTIAL_ENCRYPTION_KEY must be explicitly set",
        ):
            validate_concierge_ui_canonical_compose_boundary(
                source,
                resolved,
                environment=missing_key_env,
            )

    raw_env_file_drift = deepcopy(source_services)
    raw_ui = raw_env_file_drift["kor-travel-concierge-ui"]
    assert isinstance(raw_ui, dict)
    raw_ui["env_file"] = ["attacker.env"]
    with pytest.raises(DeploymentContractError, match="must not load an env_file"):
        c6c_deployment_module._validate_concierge_ui_canonical_contract(
            raw_env_file_drift,
            environment,
            resolved=False,
        )

    raw_command_drift = deepcopy(source_services)
    raw_command_ui = raw_command_drift["kor-travel-concierge-ui"]
    assert isinstance(raw_command_ui, dict)
    raw_command_ui["command"] = ["npm", "run", "dev"]
    with pytest.raises(DeploymentContractError, match="canonical production command"):
        c6c_deployment_module._validate_concierge_ui_canonical_contract(
            raw_command_drift,
            environment,
            resolved=False,
        )

    root_authority_drift = dict(environment)
    root_authority_drift["KOR_TRAVEL_CONCIERGE_BACKEND_API_KEY"] = "not-in-api-key-set"
    with pytest.raises(DeploymentContractError, match="Manager root environment is invalid"):
        c6c_deployment_module._validate_concierge_ui_canonical_contract(
            source_services,
            root_authority_drift,
            resolved=False,
        )

    api_auth_drift = dict(environment)
    api_auth_drift["KOR_TRAVEL_CONCIERGE_API_AUTH_ENABLED"] = "false"
    with pytest.raises(DeploymentContractError, match="Manager root environment is invalid"):
        c6c_deployment_module._validate_concierge_ui_canonical_contract(
            source_services,
            api_auth_drift,
            resolved=False,
        )

    ui_port_drift = dict(environment)
    ui_port_drift["KOR_TRAVEL_CONCIERGE_UI_PORT"] = "12606"
    with pytest.raises(DeploymentContractError, match="canonical production port"):
        c6c_deployment_module._validate_concierge_ui_canonical_contract(
            source_services,
            ui_port_drift,
            resolved=False,
        )

    malformed_hash_drift = dict(environment)
    malformed_hash_drift["KOR_TRAVEL_CONCIERGE_UI_ADMIN_PASSWORD_HASH"] = "not-a-password-hash"
    with pytest.raises(DeploymentContractError, match="Manager root environment is invalid"):
        c6c_deployment_module._validate_concierge_ui_canonical_contract(
            source_services,
            malformed_hash_drift,
            resolved=False,
        )

    resolved_proxy_drift = deepcopy(resolved_services)
    resolved_api = resolved_proxy_drift["kor-travel-concierge-api"]
    assert isinstance(resolved_api, dict)
    resolved_api_environment = resolved_api["environment"]
    assert isinstance(resolved_api_environment, dict)
    resolved_api_environment["KTC_ADMIN_PROXY_SECRET"] = "different-proxy-authority"
    with pytest.raises(DeploymentContractError, match="share the canonical Manager proxy"):
        c6c_deployment_module._validate_concierge_ui_canonical_contract(
            resolved_proxy_drift,
            environment,
            resolved=True,
        )

    resolved_network_drift = deepcopy(resolved_services)
    resolved_ui = resolved_network_drift["kor-travel-concierge-ui"]
    assert isinstance(resolved_ui, dict)
    resolved_ui["network_mode"] = "bridge"
    with pytest.raises(DeploymentContractError, match="canonical host network"):
        c6c_deployment_module._validate_concierge_ui_canonical_contract(
            resolved_network_drift,
            environment,
            resolved=True,
        )

    resolved_port_drift = deepcopy(resolved_services)
    resolved_api = resolved_port_drift["kor-travel-concierge-api"]
    assert isinstance(resolved_api, dict)
    resolved_api_command = resolved_api["command"]
    assert isinstance(resolved_api_command, list)
    resolved_api_command[-1] = "12602"
    with pytest.raises(DeploymentContractError, match="canonical loopback BFF command"):
        c6c_deployment_module._validate_concierge_ui_canonical_contract(
            resolved_port_drift,
            environment,
            resolved=True,
        )


def test_concierge_ui_renders_the_browser_map_key_as_a_runtime_env() -> None:
    """Concierge T-212: UI는 브라우저 지도 키를 build가 아니라 실행 env `KTC_VWORLD_BROWSER_KEY`로 읽는다.

    `NEXT_PUBLIC_*`는 `next build`가 번들에 박는 이름이라 실행 env로 넘겨도 `prebuilt` 이미지에는 효과가 없었다
    (2026-11-18~25 지도 "키 없음"). 두 시작 모드 모두 같은 environment 블록을 쓰므로 렌더 결과 하나로 본다 —
    `build` 모드도 키를 build 입력으로 쓰지 않고 start 뒤 서버가 읽는다. 원천 root 이름은 그대로다.
    """

    resolved = _resolved_compose(
        "kor-travel-concierge-api",
        "kor-travel-concierge-ui",
        strip_env_file_for=frozenset({"kor-travel-concierge-api"}),
    )
    services = resolved["services"]
    assert isinstance(services, dict)
    ui_environment = services["kor-travel-concierge-ui"]["environment"]
    assert isinstance(ui_environment, dict)
    expected_value = _compose_contract_environment()["KOR_TRAVEL_CONCIERGE_UI_VWORLD_SERVICE_KEY"]
    assert ui_environment["KTC_VWORLD_BROWSER_KEY"] == expected_value
    assert not [name for name in ui_environment if "VWORLD" in name and name != "KTC_VWORLD_BROWSER_KEY"]
    assert c6c_deployment_module._CONCIERGE_UI_ENV_SOURCES["KTC_VWORLD_BROWSER_KEY"] == (
        "KOR_TRAVEL_CONCIERGE_UI_VWORLD_SERVICE_KEY"
    )

    # 옛 build 입력 이름으로 되돌린 Compose는 정확한 allowlist가 아니라서 재생성 전에 거부된다.
    source_services = _source_compose()["services"]
    assert isinstance(source_services, dict)
    legacy = deepcopy(source_services)
    legacy_environment = legacy["kor-travel-concierge-ui"]["environment"]
    assert isinstance(legacy_environment, dict)
    legacy_environment["NEXT_PUBLIC_VWORLD_SERVICE_KEY"] = legacy_environment.pop(
        "KTC_VWORLD_BROWSER_KEY"
    )
    with pytest.raises(DeploymentContractError, match="exact canonical allowlist"):
        c6c_deployment_module._validate_concierge_ui_canonical_contract(
            legacy,
            _compose_contract_environment(),
            resolved=False,
        )


def test_resolved_map_dagster_services_never_touch_the_retired_metadata_database() -> None:
    """platform-topology.md §7 4단계: 옛 Map Dagster metadata DB의 storage migrate는 compose에 없고, Map Dagster
    서비스는 그것을 기다리지도 옛 metadata URL을 받지도 않는다 — storage는 공용 `dagster_shared`다."""

    resolved = _resolved_compose("kor-travel-map-api", *_map_dagster_runtime_services())
    services = resolved["services"]
    assert isinstance(services, dict)

    assert "kor-travel-map-dagster-storage-migrate" not in services
    for service_name in _map_dagster_runtime_services():
        service = services[service_name]
        assert "kor-travel-map-dagster-storage-migrate" not in (service.get("depends_on") or {})
        assert "KOR_TRAVEL_MAP_DAGSTER_PG_URL" not in (service.get("environment") or {})


_MAP_DAGSTER_STORAGE_PERMIT_TARGET = "/run/kor-travel-map-dagster-storage-permit"
def _map_dagster_process_services() -> frozenset[str]:
    """렌더에 있어야 할 Map Dagster 프로세스 — 지금 떠 있는 slot 서비스(ADR-54 파생)."""

    return frozenset(_map_dagster_runtime_services())


def _map_permit_residue_and_binds(
    services: dict[str, Any],
    *,
    environment: dict[str, str],
) -> tuple[list[str], set[tuple[str, str, bool]]]:
    """Map 서비스의 permit 잔재(env 이름·mount)와 operator bind 키를 모은다.

    서비스는 이름 접두로 고른다 — 손으로 적은 목록이면 새 Map 서비스가 조용히 빠진다.
    """

    map_services = sorted(name for name in services if name.startswith("kor-travel-map-"))
    # 검출기가 아무것도 못 보면 아래 단언은 항진이다 — 본 것에 하한을 건다.
    assert _map_dagster_process_services() <= set(map_services), map_services
    residue: list[str] = []
    binds: set[tuple[str, str, bool]] = set()
    for service_name in map_services:
        service = services[service_name]
        assert isinstance(service, dict)
        service_environment = service.get("environment") or {}
        names = (
            list(service_environment)
            if isinstance(service_environment, dict)
            else [str(entry).split("=", 1)[0] for entry in service_environment]
        )
        residue.extend(
            f"{service_name} env {name}"
            for name in names
            if "PERMIT" in name or "CONFIG_SHA256" in name
        )
        for mount in _candidate_volume_mounts(
            service.get("volumes"), environment=environment
        ):
            if mount.target == _MAP_DAGSTER_STORAGE_PERMIT_TARGET:
                residue.append(f"{service_name} mount {mount.target}")
            key = (service_name, mount.target, mount.read_only)
            if mount.kind == "bind" and key not in _CANDIDATE_ALLOWED_SYSTEM_BINDS:
                binds.add(key)
    return residue, binds


def _allowlisted_map_binds() -> set[tuple[str, str, bool]]:
    return {
        key
        for key in load_compose_bind_allowlist()
        if key[0].startswith("kor-travel-map-")
    }


def _assert_map_permit_is_gone(
    services: dict[str, Any],
    *,
    environment: dict[str, str],
) -> None:
    residue, binds = _map_permit_residue_and_binds(services, environment=environment)
    assert not residue, f"Map 서비스에 storage permit 잔재가 남았다: {residue}"
    # 양방향이다. compose → allowlist는 `test_every_real_compose_bind_is_declared_in_a_
    # candidate_bind_allowlist`도 보지만, 반대 방향(compose에서 지운 bind가 allowlist에
    # 남는 것)은 이 검사 전까지 아무도 보지 않았다 — 남은 항목은 아무것도 지키지 않는다.
    allowed = _allowlisted_map_binds()
    assert binds == allowed, (
        "Map compose bind와 compose_binds가 갈라졌다: "
        f"compose만 {sorted(binds - allowed)}, allowlist만 {sorted(allowed - binds)}"
    )
    # 대조가 항진이 아니게 — allowlist에 오른 Map bind를 실제로 봤어야 한다.
    assert (
        "kor-travel-map-db-role-bootstrap",
        "/usr/local/bin/postgres-role-bootstrap",
        True,
    ) in binds


def test_map_services_carry_no_dagster_storage_permit_in_source_compose() -> None:
    """ADR-51 D-3: permit mount·env·allowlist 항목은 한 PR로 함께 사라졌다.

    Map M1(ADR-102) 이후 storage one-shot은 permit 디렉터리도,
    `..._STORAGE_PERMIT_IMAGE_ID`·`..._STORAGE_CONFIG_SHA256`도 읽지 않는다. compose가
    `${KOR_TRAVEL_MAP_DAGSTER_STORAGE_PERMIT_DIR:?}`를 쓰던 동안에는 셋 중 하나만 바뀌어도
    모든 재구축이 막혔으므로 셋이 같이 움직여야 했다. Docker가 없는 환경에서도 도는
    원문 쪽 검사다 — resolved 쪽은 아래 테스트가 본다.
    """

    text = _COMPOSE_PATH.read_text(encoding="utf-8")
    services = yaml.safe_load(text)["services"]
    # 키는 (service, target, read_only)뿐이라 source **값**은 검사 대상이 아니다.
    environment = {
        name: "/placeholder" for name in set(re.findall(r"\$\{([A-Za-z0-9_]+)", text)) - {"PINVI_WEB_AUTH_VOLUME"}
    }
    _assert_map_permit_is_gone(services, environment=environment)


def test_resolved_map_services_carry_no_dagster_storage_permit() -> None:
    """같은 조건을 Docker Compose가 **실제로 만드는** mount·env에 건다."""

    source_services = _source_compose()["services"]
    assert isinstance(source_services, dict)
    resolved = _resolved_compose(
        *(name for name in source_services if name.startswith("kor-travel-map-"))
    )
    services = resolved["services"]
    assert isinstance(services, dict)
    _assert_map_permit_is_gone(services, environment={})


def test_map_source_dagster_profile_fallback_is_allowed_at_exact_paths() -> None:
    api_environment = dict(compose_service_module._MAP_SOURCE_V3_API_ENVIRONMENT)
    api_environment[
        "KOR_TRAVEL_MAP_API_CURSOR_SIGNING_SECRET"
    ] = compose_service_module._MAP_SOURCE_V4_CURSOR_ENV_VALUE
    services: dict[str, object] = {
        "api": {"environment": api_environment},
        "frontend": {
            "environment": dict(compose_service_module._MAP_SOURCE_V3_UI_ENVIRONMENT)
        },
    }
    for service_name in (
        "dagster-db-init",
        "dagster-db-init-fresh-300",
        "dagster",
        "dagster-code-server",
        "dagster-daemon",
        "dagster-storage-migrate",
    ):
        services[service_name] = {
            "environment": {
                "KOR_TRAVEL_MAP_DAGSTER_PROFILE": (
                    "local-dev"
                    if service_name == "dagster-db-init-fresh-300"
                    else compose_service_module._MAP_SOURCE_DAGSTER_PROFILE_FALLBACK_VALUE
                )
            }
        }

    compose_service_module._validate_map_source_protected_scalar_tree(
        {"services": services},
        contract_version=4,
    )


def test_map_source_dagster_profile_fallback_cannot_move_to_another_path() -> None:
    api_environment = dict(compose_service_module._MAP_SOURCE_V3_API_ENVIRONMENT)
    api_environment[
        "KOR_TRAVEL_MAP_API_CURSOR_SIGNING_SECRET"
    ] = compose_service_module._MAP_SOURCE_V4_CURSOR_ENV_VALUE
    services: dict[str, object] = {
        "api": {
            "environment": {
                **api_environment,
                "KOR_TRAVEL_MAP_DAGSTER_PROFILE": (
                    compose_service_module._MAP_SOURCE_DAGSTER_PROFILE_FALLBACK_VALUE
                ),
            }
        },
        "frontend": {
            "environment": dict(compose_service_module._MAP_SOURCE_V3_UI_ENVIRONMENT)
        },
    }
    for service_name in (
        "dagster-db-init",
        "dagster-db-init-fresh-300",
        "dagster",
        "dagster-code-server",
        "dagster-daemon",
        "dagster-storage-migrate",
    ):
        services[service_name] = {"environment": {}}

    with pytest.raises(DeploymentContractError, match="outside its exact path"):
        compose_service_module._validate_map_source_protected_scalar_tree(
            {"services": services},
            contract_version=4,
        )


def test_map_source_dagster_profile_bare_placeholder_cannot_be_added() -> None:
    api_environment = dict(compose_service_module._MAP_SOURCE_V3_API_ENVIRONMENT)
    api_environment[
        "KOR_TRAVEL_MAP_API_CURSOR_SIGNING_SECRET"
    ] = compose_service_module._MAP_SOURCE_V4_CURSOR_ENV_VALUE
    services: dict[str, object] = {
        "api": {"environment": api_environment},
        "frontend": {
            "environment": {
                **compose_service_module._MAP_SOURCE_V3_UI_ENVIRONMENT,
                "UNEXPECTED_PROFILE": (
                    "${KOR_TRAVEL_MAP_DAGSTER_PROFILE:-attacker}"
                ),
            }
        },
    }
    for service_name in (
        "dagster-db-init",
        "dagster-db-init-fresh-300",
        "dagster",
        "dagster-code-server",
        "dagster-daemon",
        "dagster-storage-migrate",
    ):
        services[service_name] = {
            "environment": {
                "KOR_TRAVEL_MAP_DAGSTER_PROFILE": (
                    "local-dev"
                    if service_name == "dagster-db-init-fresh-300"
                    else compose_service_module._MAP_SOURCE_DAGSTER_PROFILE_FALLBACK_VALUE
                )
            }
        }

    with pytest.raises(DeploymentContractError, match="outside its exact path"):
        compose_service_module._validate_map_source_protected_scalar_tree(
            {"services": services},
            contract_version=4,
        )


def test_resolved_pinvi_api_has_no_implicit_schema_mutation_or_bootstrap_secret() -> None:
    resolved = _resolved_compose("pinvi-api", "pinvi-admin-bootstrap")
    services = resolved["services"]
    assert isinstance(services, dict)

    api = services["pinvi-api"]
    assert api["command"] == [
        "uvicorn",
        "app.main:app",
        "--host",
        "0.0.0.0",
        "--port",
        "12801",
        "--workers",
        "1",
    ]
    assert "alembic" not in json.dumps(api["command"]).lower()

    bootstrap = services["pinvi-admin-bootstrap"]
    assert bootstrap["profiles"] == ["bootstrap"]
    assert bootstrap["image"] == api["image"]
    assert "build" not in bootstrap
    assert bootstrap["command"] == ["pinvi-admin-bootstrap"]
    assert bootstrap["restart"] == "no"
    assert bootstrap["network_mode"] == "host"
    assert "PINVI_BOOTSTRAP_ADMIN_CREDENTIAL_FILE" not in bootstrap["environment"]
    for name in (
        "PINVI_KOR_TRAVEL_MAP_ADMIN_BASE_URL",
        "PINVI_KOR_TRAVEL_MAP_OPS_READ_TOKEN",
        "PINVI_KOR_TRAVEL_MAP_OPS_CANCEL_TOKEN",
    ):
        assert bootstrap["environment"][name] == api["environment"][name]
    assert {
        "PINVI_KOR_TRAVEL_MAP_CURATION_SNAPSHOT_TOKEN",
        "PINVI_KOR_TRAVEL_MAP_CURATION_CUTOVER_MAPPING_TOKEN",
    }.isdisjoint(bootstrap["environment"])
    assert api["environment"]["PINVI_KOR_TRAVEL_MAP_CURATION_SNAPSHOT_TOKEN"] == "n" * 32
    assert (
        api["environment"]["PINVI_KOR_TRAVEL_MAP_CURATION_CUTOVER_MAPPING_TOKEN"]
        == "m" * 32
    )


def test_tvn40_curation_service_principals_are_api_only_and_digest_derived() -> None:
    """Map에는 digest만, PinVi ordinary API에는 원시 pair만 전달한다."""

    source = _source_compose()
    services = source["services"]
    assert isinstance(services, dict)
    environment = derive_curation_service_principal_environment(
        _compose_contract_environment()
    )
    map_api = services["kor-travel-map-api"]["environment"]
    pinvi_api = services["pinvi-api"]["environment"]
    assert isinstance(map_api, dict)
    assert isinstance(pinvi_api, dict)
    assert map_api["KOR_TRAVEL_MAP_API_PINVI_CURATION_SNAPSHOT_TOKEN_SHA256"] == (
        "${KOR_TRAVEL_MAP_API_PINVI_CURATION_SNAPSHOT_TOKEN_SHA256:-}"
    )
    assert map_api[
        "KOR_TRAVEL_MAP_API_PINVI_CURATION_CUTOVER_MAPPING_TOKEN_SHA256"
    ] == "${KOR_TRAVEL_MAP_API_PINVI_CURATION_CUTOVER_MAPPING_TOKEN_SHA256:-}"
    assert pinvi_api["PINVI_KOR_TRAVEL_MAP_CURATION_SNAPSHOT_TOKEN"] == (
        "${PINVI_KOR_TRAVEL_MAP_CURATION_SNAPSHOT_TOKEN:-}"
    )
    assert pinvi_api["PINVI_KOR_TRAVEL_MAP_CURATION_CUTOVER_MAPPING_TOKEN"] == (
        "${PINVI_KOR_TRAVEL_MAP_CURATION_CUTOVER_MAPPING_TOKEN:-}"
    )
    assert environment["KOR_TRAVEL_MAP_API_PINVI_CURATION_SNAPSHOT_TOKEN_SHA256"] == (
        hashlib.sha256(("n" * 32).encode("utf-8")).hexdigest()
    )
    assert environment[
        "KOR_TRAVEL_MAP_API_PINVI_CURATION_CUTOVER_MAPPING_TOKEN_SHA256"
    ] == hashlib.sha256(("m" * 32).encode("utf-8")).hexdigest()

    names = {
        "KOR_TRAVEL_MAP_API_PINVI_CURATION_SNAPSHOT_TOKEN_SHA256",
        "KOR_TRAVEL_MAP_API_PINVI_CURATION_CUTOVER_MAPPING_TOKEN_SHA256",
        "PINVI_KOR_TRAVEL_MAP_CURATION_SNAPSHOT_TOKEN",
        "PINVI_KOR_TRAVEL_MAP_CURATION_CUTOVER_MAPPING_TOKEN",
    }
    for service_name, service in services.items():
        assert isinstance(service, dict)
        service_environment = service.get("environment")
        if not isinstance(service_environment, dict):
            continue
        found = names.intersection(service_environment)
        expected = (
            {
                "KOR_TRAVEL_MAP_API_PINVI_CURATION_SNAPSHOT_TOKEN_SHA256",
                "KOR_TRAVEL_MAP_API_PINVI_CURATION_CUTOVER_MAPPING_TOKEN_SHA256",
            }
            if service_name == "kor-travel-map-api"
            else {
                "PINVI_KOR_TRAVEL_MAP_CURATION_SNAPSHOT_TOKEN",
                "PINVI_KOR_TRAVEL_MAP_CURATION_CUTOVER_MAPPING_TOKEN",
            }
            if service_name == "pinvi-api"
            else set()
        )
        assert found == expected


@pytest.mark.parametrize(
    ("updates", "message"),
    (
        (
            {"PINVI_KOR_TRAVEL_MAP_CURATION_CUTOVER_MAPPING_TOKEN": ""},
            "configured together",
        ),
        (
            {"PINVI_KOR_TRAVEL_MAP_CURATION_SNAPSHOT_TOKEN": "short"},
            "at least 32 characters",
        ),
        (
            {
                "PINVI_KOR_TRAVEL_MAP_CURATION_CUTOVER_MAPPING_TOKEN": "n" * 32,
            },
            "must differ",
        ),
        (
            {
                "KOR_TRAVEL_MAP_API_PINVI_CURATION_SNAPSHOT_TOKEN_SHA256": "0" * 64,
            },
            "must be derived",
        ),
    ),
)
def test_tvn40_curation_service_principal_derivation_fails_closed(
    updates: dict[str, str],
    message: str,
) -> None:
    environment = _compose_contract_environment()
    environment.update(updates)

    with pytest.raises(DeploymentContractError, match=message):
        derive_curation_service_principal_environment(environment)


def test_manual_feature_create_credentials_are_derived_from_one_raw_source() -> None:
    environment = _compose_contract_environment()

    _validate_feature_create_credentials(environment, require_nonempty=True)

    environment["KOR_TRAVEL_MAP_API_ADMIN_FEATURE_CREATE_TOKEN_SHA256"] = "0" * 64
    with pytest.raises(DeploymentContractError, match="must be derived"):
        _validate_feature_create_credentials(environment, require_nonempty=True)


def test_manual_feature_create_credential_collision_is_rejected_before_reset() -> None:
    environment = _compose_contract_environment()
    environment["KTDM_DEPLOYMENT_ENVIRONMENT"] = "rehearsal"
    environment["KOR_TRAVEL_MAP_ADMIN_FEATURE_CREATE_TOKEN"] = environment[
        "KOR_TRAVEL_MAP_API_SERVICE_TOKEN"
    ]
    environment["KOR_TRAVEL_MAP_API_ADMIN_FEATURE_CREATE_TOKEN_SHA256"] = hashlib.sha256(
        environment["KOR_TRAVEL_MAP_ADMIN_FEATURE_CREATE_TOKEN"].encode("utf-8")
    ).hexdigest()

    with pytest.raises(
        DeploymentContractError,
        match=(
            "KOR_TRAVEL_MAP_ADMIN_FEATURE_CREATE_TOKEN must differ from "
            "KOR_TRAVEL_MAP_API_SERVICE_TOKEN"
        ),
    ):
        _validate_map_production_secret_values(environment)


@pytest.mark.parametrize(
    ("updates", "message"),
    (
        (
            {"KOR_TRAVEL_MAP_ADMIN_FEATURE_CREATE_TOKEN": ""},
            "configured together",
        ),
        (
            {"KOR_TRAVEL_MAP_API_ADMIN_FEATURE_CREATE_TOKEN_SHA256": "bad"},
            "lowercase SHA-256 hex",
        ),
        (
            {"KOR_TRAVEL_MAP_ADMIN_FEATURE_CREATE_TOKEN": "short"},
            "at least 32 characters",
        ),
    ),
)
def test_manual_feature_create_credentials_fail_closed(
    updates: dict[str, str],
    message: str,
) -> None:
    environment = _compose_contract_environment()
    environment.update(updates)

    with pytest.raises(DeploymentContractError, match=message):
        _validate_feature_create_credentials(environment, require_nonempty=True)


def _bootstrap_candidate(tmp_path: Path) -> tuple[dict[str, object], dict[str, str], Path]:
    """F1D bootstrap candidate + 그것을 통과시키는 환경 + root .env.

    `test_frozen_bootstrap_compose_contract_passes_raw_and_resolved_c6c_validation`의
    설정 블록을 그대로 옮긴 것이다(본문 무변경). 배포 진입점에 결박된 GM-17 A 검사들이
    같은 환경을 필요로 하는데, 40줄을 복제하면 그 사본이 곧 원본과 갈라진다.
    """

    source = _source_compose()
    assert "x-pinvi-map-ops-validation" not in source
    root_env = tmp_path / ".env"
    root_env.write_text("\n", encoding="utf-8")
    candidate = _compose_fragment(
        "kor-travel-shared-postgres",
        "kor-travel-map-api",
        "kor-travel-map-ui",
        *_map_dagster_runtime_services(),
        *_MAP_DATABASE_ONESHOT_SERVICES,
        "pinvi-api",
        "pinvi-admin-bootstrap",
    )
    environment = _compose_contract_environment()
    root_env = tmp_path / ".env"
    root_env.write_text("\n", encoding="utf-8")
    map_pgdata = tmp_path / "map-pgdata"
    map_pgdata.mkdir()
    environment["KOR_TRAVEL_MAP_PGDATA"] = str(map_pgdata)
    map_source = tmp_path / "map-source"
    bootstrap_script = map_source / "docker" / "postgres-role-bootstrap.sh"
    bootstrap_script.parent.mkdir(parents=True)
    bootstrap_script.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    credential_preflight = map_source / "scripts" / "database-credential-preflight.sh"
    credential_preflight.parent.mkdir(parents=True)
    credential_preflight.write_text(
        "#!/bin/sh\n"
        "# Map-owned helper names the runtime credentials it validates.\n"
        "required_name=KOR_TRAVEL_MAP_MIGRATOR_PASSWORD\n"
        "metadata_name=KOR_TRAVEL_MAP_DAGSTER_PG_URL\n",
        encoding="utf-8",
    )
    environment["KOR_TRAVEL_MAP_REPO_DIR"] = str(map_source)
    pinvi_source = tmp_path / "pinvi-source"
    role_bootstrap_script = pinvi_source / "infra" / "postgres" / "bootstrap-pinvi-runtime-role.sh"
    role_bootstrap_script.parent.mkdir(parents=True)
    role_bootstrap_script.write_text(
        "#!/bin/sh\nruntime=PINVI_APP_DB_PASSWORD\nmigrator=PINVI_MIGRATOR_DB_PASSWORD\n",
        encoding="utf-8",
    )
    environment["PINVI_REPO_DIR"] = str(pinvi_source)

    return candidate, environment, root_env


def test_frozen_bootstrap_compose_contract_passes_raw_and_resolved_c6c_validation(
    tmp_path: Path,
) -> None:
    """F1D reset 전에 bootstrap의 실제 profile/production 환경을 정적으로 고정한다."""

    candidate, environment, root_env = _bootstrap_candidate(tmp_path)
    source = _source_compose()
    assert "x-pinvi-map-ops-validation" not in source
    map_source = Path(environment["KOR_TRAVEL_MAP_REPO_DIR"])
    pinvi_source = Path(environment["PINVI_REPO_DIR"])
    credential_preflight = map_source / "scripts" / "database-credential-preflight.sh"
    map_pgdata = Path(environment["KOR_TRAVEL_MAP_PGDATA"])
    raw_snapshots = validate_compose_candidate_protected_values(
        candidate,
        compose_path=str(_COMPOSE_PATH),
        root_env_path=str(root_env),
        environment=environment,
    )
    # M05 폐기(geo 패턴 전환) 전에는 여기서 role_bootstrap_script가 실제로
    # bind-mount되는 frozen source였고, 그 안에 보호 값을 흘리면 bind-leak
    # 스캐너가 잡았다. 이제 그 스크립트를 마운트하는 서비스가 없다 — 디스크 위
    # 파일 하나일 뿐이라 leak 검사가 볼 대상이 아니다.
    credential_preflight.write_text(
        f"#!/bin/sh\nleaked_value={environment['KOR_TRAVEL_MAP_ADMIN_PROXY_SECRET']}\n",
        encoding="utf-8",
    )
    with pytest.raises(DeploymentContractError, match="bind source leaks C6c data"):
        validate_compose_candidate_protected_values(
            candidate,
            compose_path=str(_COMPOSE_PATH),
            root_env_path=str(root_env),
            environment=environment,
        )
    credential_preflight.write_text(
        "#!/bin/sh\n"
        "# Map-owned helper names the runtime credentials it validates.\n"
        "required_name=KOR_TRAVEL_MAP_MIGRATOR_PASSWORD\n"
        "metadata_name=KOR_TRAVEL_MAP_DAGSTER_PG_URL\n",
        encoding="utf-8",
    )
    raw_image_drift = deepcopy(candidate)
    raw_image_services = raw_image_drift["services"]
    assert isinstance(raw_image_services, dict)
    raw_image_fresh = raw_image_services["kor-travel-map-application-schema"]
    assert isinstance(raw_image_fresh, dict)
    raw_image_fresh["image"] = "attacker.invalid/map-application:stale"
    with pytest.raises(DeploymentContractError, match="image provenance"):
        validate_compose_candidate_protected_values(
            raw_image_drift,
            compose_path=str(_COMPOSE_PATH),
            root_env_path=str(root_env),
            environment=environment,
        )
    fresh_drift = deepcopy(candidate)
    fresh_services = fresh_drift["services"]
    assert isinstance(fresh_services, dict)
    fresh_service = fresh_services["kor-travel-map-application-schema"]
    assert isinstance(fresh_service, dict)
    fresh_environment = fresh_service["environment"]
    assert isinstance(fresh_environment, dict)
    fresh_environment["KOR_TRAVEL_MAP_API_SERVICE_TOKEN"] = (
        "${KOR_TRAVEL_MAP_API_SERVICE_TOKEN:?KOR_TRAVEL_MAP_API_SERVICE_TOKEN must be explicitly set}"
    )
    with pytest.raises(DeploymentContractError, match="application 300 service environment"):
        validate_compose_candidate_protected_values(
            fresh_drift,
            compose_path=str(_COMPOSE_PATH),
            root_env_path=str(root_env),
            environment=environment,
        )
    resolved = _resolved_compose(
        "kor-travel-shared-postgres",
        "kor-travel-map-api",
        "kor-travel-map-ui",
        *_map_dagster_runtime_services(),
        *_MAP_DATABASE_ONESHOT_SERVICES,
        "pinvi-api",
        "pinvi-admin-bootstrap",
        environment_update={
            "KOR_TRAVEL_MAP_PGDATA": str(map_pgdata),
            "KOR_TRAVEL_MAP_REPO_DIR": str(map_source),
            "PINVI_REPO_DIR": str(pinvi_source),
        },
    )
    assert (
        validate_resolved_compose_candidate_protected_values(
            resolved,
            environment=environment,
            compose_path=str(_COMPOSE_PATH),
            root_env_path=str(root_env),
        )
        == raw_snapshots
    )

    resolved_image_drift = deepcopy(resolved)
    resolved_image_services = resolved_image_drift["services"]
    assert isinstance(resolved_image_services, dict)
    resolved_image_fresh = resolved_image_services["kor-travel-map-application-schema"]
    assert isinstance(resolved_image_fresh, dict)
    resolved_image_fresh["image"] = "attacker.invalid/map-application:stale"
    with pytest.raises(DeploymentContractError, match="image provenance"):
        validate_resolved_compose_candidate_protected_values(
            resolved_image_drift,
            environment=environment,
            compose_path=str(_COMPOSE_PATH),
            root_env_path=str(root_env),
        )

    resolved_environment_drift = deepcopy(resolved)
    resolved_environment_services = resolved_environment_drift["services"]
    assert isinstance(resolved_environment_services, dict)
    resolved_environment_fresh = resolved_environment_services[
        "kor-travel-map-application-schema"
    ]
    assert isinstance(resolved_environment_fresh, dict)
    resolved_fresh_environment = resolved_environment_fresh["environment"]
    assert isinstance(resolved_fresh_environment, dict)
    resolved_fresh_environment["UNRELATED_FRESH_SETTING"] = "x"
    with pytest.raises(DeploymentContractError, match="environment is invalid"):
        validate_resolved_compose_candidate_protected_values(
            resolved_environment_drift,
            environment=environment,
            compose_path=str(_COMPOSE_PATH),
            root_env_path=str(root_env),
        )

    drifted = deepcopy(resolved)
    drifted_services = drifted["services"]
    assert isinstance(drifted_services, dict)
    drifted_pinvi_api = drifted_services["pinvi-api"]
    assert isinstance(drifted_pinvi_api, dict)
    drifted_pinvi_environment = drifted_pinvi_api["environment"]
    assert isinstance(drifted_pinvi_environment, dict)
    drifted_pinvi_environment["PINVI_DATABASE_URL"] = (
        "postgresql+asyncpg://pinvi_contract_app:pinvi-contract-app-password@"
        "127.0.0.1:11000/wrong_database"
    )
    with pytest.raises(DeploymentContractError, match="PinVi database URL identity"):
        validate_resolved_compose_candidate_protected_values(
            drifted,
            environment=environment,
            compose_path=str(_COMPOSE_PATH),
            root_env_path=str(root_env),
        )

    encoded_password = deepcopy(resolved)
    encoded_services = encoded_password["services"]
    assert isinstance(encoded_services, dict)
    encoded_pinvi_api = encoded_services["pinvi-api"]
    assert isinstance(encoded_pinvi_api, dict)
    encoded_pinvi_environment = encoded_pinvi_api["environment"]
    assert isinstance(encoded_pinvi_environment, dict)
    encoded_pinvi_environment["PINVI_DATABASE_URL"] = (
        "postgresql+asyncpg://pinvi_contract_app:pinvi-contract-app%2Dpassword@"
        "127.0.0.1:11000/pinvi"
    )
    assert (
        validate_resolved_compose_candidate_protected_values(
            encoded_password,
            environment=environment,
            compose_path=str(_COMPOSE_PATH),
            root_env_path=str(root_env),
        )
        == raw_snapshots
    )

    for leaked_password in ("wrong-password", environment["KOR_TRAVEL_SHARED_POSTGRES_PASSWORD"]):
        leaked = deepcopy(resolved)
        leaked_services = leaked["services"]
        assert isinstance(leaked_services, dict)
        leaked_pinvi_api = leaked_services["pinvi-api"]
        assert isinstance(leaked_pinvi_api, dict)
        leaked_pinvi_environment = leaked_pinvi_api["environment"]
        assert isinstance(leaked_pinvi_environment, dict)
        leaked_pinvi_environment["PINVI_DATABASE_URL"] = (
            f"postgresql+asyncpg://pinvi_contract_app:{leaked_password}@127.0.0.1:11000/pinvi"
        )
        with pytest.raises(DeploymentContractError, match="PinVi database URL identity"):
            validate_resolved_compose_candidate_protected_values(
                leaked,
                environment=environment,
                compose_path=str(_COMPOSE_PATH),
                root_env_path=str(root_env),
            )

    # M05 폐기(geo 패턴 전환) 전에는 여기서 admin-bootstrap이 app runtime role과
    # 같은 자격증명을 쓰면 역할 분리 위반으로 거부됐다. 이제 role이 하나뿐이라
    # admin-bootstrap이 app runtime과 같은 자격증명을 쓰는 것이 정상이다 — 그
    # 거부를 검사하는 것은 더 이상 맞지 않는다.

    # ADR-46 — 앱/Dagster DSN이 실제로 접속하는 공용 instance 포트가 고정된다.
    wrong_pinvi_shared_port = dict(environment)
    wrong_pinvi_shared_port["KOR_TRAVEL_SHARED_DB_PORT"] = "12900"
    with pytest.raises(DeploymentContractError, match="PinVi database URL identity"):
        validate_compose_candidate_protected_values(
            candidate,
            compose_path=str(_COMPOSE_PATH),
            root_env_path=str(root_env),
            environment=wrong_pinvi_shared_port,
        )

    # M05 폐기(geo 패턴 전환) 전에는 migrator/schema-owner/migration-owner 이름·
    # 비밀번호 충돌과 migrator=root 재사용을 각각 거부했다. 2026-09-28까지는 app role과
    # 전용 instance superuser(`PINVI_POSTGRES_PASSWORD`)의 구분도 봤는데, 그 instance를
    # compose에서 빼면서 그 superuser도 사라졌다.

    root_secret_leak = deepcopy(candidate)
    root_secret_services = root_secret_leak["services"]
    assert isinstance(root_secret_services, dict)
    root_secret_api = root_secret_services["pinvi-api"]
    assert isinstance(root_secret_api, dict)
    root_secret_api["secrets"] = [
        {
            "source": "kor-travel-shared-postgres-password",
            "target": "unexpected-root-password-copy",
        }
    ]
    # ADR-53: 이 거부의 주인은 이제 모든 서버의 admin secret에서 유도하는 전역 규칙이다 —
    # 파생 보호 참조 규칙(`… -> KOR_TRAVEL_SHARED_POSTGRES_PASSWORD`)보다 앞에 선다.
    with pytest.raises(
        DeploymentContractError,
        match="admin secret of PostgreSQL instance kor-travel-shared-postgres .*: pinvi-api",
    ):
        validate_compose_candidate_protected_values(
            root_secret_leak,
            compose_path=str(_COMPOSE_PATH),
            root_env_path=str(root_env),
            environment=environment,
        )

    for initdb_args in (
        "--auth-host=trust",
        "--auth-host=scram-sha-256 --auth-local=trust",
        "",
    ):
        shared_initdb_drift = deepcopy(candidate)
        shared_initdb_services = shared_initdb_drift["services"]
        assert isinstance(shared_initdb_services, dict)
        shared_initdb_postgres = shared_initdb_services["kor-travel-shared-postgres"]
        assert isinstance(shared_initdb_postgres, dict)
        shared_initdb_environment = shared_initdb_postgres["environment"]
        assert isinstance(shared_initdb_environment, dict)
        shared_initdb_environment["POSTGRES_INITDB_ARGS"] = initdb_args
        # 이 값의 주인은 전역 술어다 — 서비스를 열거하는 방식이 당시 저장소의
        # PostgreSQL 넷 중 둘(geo·concierge)을 빠뜨렸던 것이 적대 리뷰 2026-09-18 F1.
        with pytest.raises(DeploymentContractError, match="non-canonical POSTGRES_INITDB_ARGS"):
            validate_compose_candidate_protected_values(
                shared_initdb_drift,
                compose_path=str(_COMPOSE_PATH),
                root_env_path=str(root_env),
                environment=environment,
            )

    shared_resolved_initdb_drift = deepcopy(resolved)
    shared_resolved_initdb_services = shared_resolved_initdb_drift["services"]
    assert isinstance(shared_resolved_initdb_services, dict)
    shared_resolved_initdb_postgres = shared_resolved_initdb_services[
        "kor-travel-shared-postgres"
    ]
    assert isinstance(shared_resolved_initdb_postgres, dict)
    shared_resolved_initdb_environment = shared_resolved_initdb_postgres["environment"]
    assert isinstance(shared_resolved_initdb_environment, dict)
    for initdb_args in ("--auth-host=trust", ""):
        shared_resolved_initdb_environment["POSTGRES_INITDB_ARGS"] = initdb_args
        with pytest.raises(DeploymentContractError, match="non-canonical POSTGRES_INITDB_ARGS"):
            validate_resolved_compose_candidate_protected_values(
                shared_resolved_initdb_drift,
                environment=environment,
                compose_path=str(_COMPOSE_PATH),
                root_env_path=str(root_env),
            )

    services = resolved["services"]
    assert isinstance(services, dict)
    # ADR-53 S1: Map bootstrap one-shot이 공용 instance의 admin secret을 파일로 받는다.
    assert services["kor-travel-map-db-role-bootstrap"]["secrets"] == [
        {
            "source": "kor-travel-shared-postgres-password",
            "target": "/run/secrets/kor-travel-shared-postgres-password",
        }
    ]
    assert services["kor-travel-map-db-role-bootstrap"]["entrypoint"] == ["/bin/sh", "-ec"]
    bootstrap_environment = services["pinvi-admin-bootstrap"]["environment"]
    assert isinstance(bootstrap_environment, dict)
    assert _PINVI_BOOTSTRAP_MAP_ENVIRONMENT.issubset(bootstrap_environment)
    assert not {
        "PINVI_BOOTSTRAP_ADMIN_CREDENTIAL_FILE",
        "PINVI_KOR_TRAVEL_MAP_OPS_FIXTURE_TOKEN",
        "KOR_TRAVEL_MAP_API_SERVICE_TOKEN",
    }.intersection(bootstrap_environment)

    map_ui_environment = services["kor-travel-map-ui"]["environment"]
    assert map_ui_environment["KOR_TRAVEL_GEO_API_KEY"] == "v" * 32
    assert "NEXT_PUBLIC_KOR_TRAVEL_GEO_API_KEY" not in map_ui_environment

    map_api_environment = services["kor-travel-map-api"]["environment"]
    assert map_api_environment["KOR_TRAVEL_MAP_KOR_TRAVEL_GEO_API_KEY"] == "v" * 32
    map_dagster_environment = services[_map_dagster_runtime_services()[0]]["environment"]
    map_bootstrap_environment = services["kor-travel-map-db-role-bootstrap"]["environment"]
    map_schema_environment = services["kor-travel-map-application-schema"]["environment"]
    assert isinstance(map_api_environment, dict)
    assert isinstance(map_dagster_environment, dict)
    assert isinstance(map_bootstrap_environment, dict)
    assert isinstance(map_schema_environment, dict)
    # D10: ADR-100 superset 창을 닫았다 — 세 퇴역 DSN·password는 어느 Map 서비스에도 없다.
    retired = {
        "KOR_TRAVEL_MAP_BOOTSTRAP_PG_DSN",
        "KOR_TRAVEL_MAP_POSTGRES_USER",
        "KOR_TRAVEL_MAP_POSTGRES_PASSWORD",
        "KOR_TRAVEL_MAP_MIGRATOR_PASSWORD",
        "KOR_TRAVEL_MAP_MIGRATOR_PG_DSN",
        "KOR_TRAVEL_MAP_API_RUNTIME_PASSWORD",
        "KOR_TRAVEL_MAP_API_RUNTIME_PG_DSN",
        "KOR_TRAVEL_MAP_DAGSTER_RUNTIME_PASSWORD",
        "KOR_TRAVEL_MAP_DAGSTER_RUNTIME_PG_DSN",
    }
    # 4단계: 옛 metadata URL은 Map role bootstrap만 받는다(Map 스크립트가 문자열로 요구한다).
    assert "KOR_TRAVEL_MAP_DAGSTER_PG_URL" not in map_dagster_environment
    assert "KOR_TRAVEL_MAP_DAGSTER_PG_URL" in map_bootstrap_environment
    assert not retired.intersection(
        map_api_environment | map_dagster_environment | map_bootstrap_environment
    )
    assert "KOR_TRAVEL_MAP_DAGSTER_METADATA_PASSWORD" not in (
        map_api_environment | map_dagster_environment
    )
    assert "KTDM_MAP_BOOTSTRAP_PGPORT" not in map_bootstrap_environment
    assert map_bootstrap_environment["KOR_TRAVEL_MAP_DB_ROLE_BOOTSTRAP_ENABLED"] == "true"
    # ADR-100: the bootstrap one-shot cannot run without these two.
    assert {"KOR_TRAVEL_MAP_SERVICE_PASSWORD", "KOR_TRAVEL_MAP_PG_DSN"}.issubset(
        map_bootstrap_environment
    )
    # ADR-101: root migration과 finalize 두 one-shot이 하나가 됐다. 이 계약은 그
    # 하나가 **정확히 네 키**만 받는다고 적는다 — 프로파일, 이미지 신원, 단일 LOGIN의
    # DSN, 그리고 migration 전용 schema-owner 스위치. `KOR_TRAVEL_MAP_MIGRATOR_PG_DSN`이
    # **없다는 것**도 같은 계약이다(ADR-100에서 그 LOGIN이 퇴역했다).
    assert map_schema_environment == {
        "KOR_TRAVEL_MAP_APPLICATION_SCHEMA_PROFILE": "production",
        "KOR_TRAVEL_MAP_APPLICATION_SCHEMA_IMAGE_ID": f"sha256:{'1' * 64}",
        "KOR_TRAVEL_MAP_PG_DSN": (
            "postgresql+asyncpg://ktm_feature_service:map-contract-service-password@"
            "127.0.0.1:11000/map_contract"
        ),
        "KOR_TRAVEL_MAP_ALEMBIC_USE_SCHEMA_OWNER_ROLE": "true",
    }


@pytest.mark.parametrize(
    "leaked_name",
    [
        "KOR_TRAVEL_MAP_KOR_TRAVEL_GEO_API_KEY",
        "KOR_TRAVEL_GEO_API_KEY",
    ],
)
def test_map_geo_key_cannot_leak_outside_exact_runtime_wiring(
    tmp_path: Path,
    leaked_name: str,
) -> None:
    candidate = _compose_fragment(
        "kor-travel-shared-postgres",
        "kor-travel-map-api",
        "kor-travel-map-ui",
        *_map_dagster_runtime_services(),
        *_MAP_DATABASE_ONESHOT_SERVICES,
        "pinvi-api",
        "pinvi-admin-bootstrap",
    )
    pinvi_api = candidate["services"]["pinvi-api"]
    assert isinstance(pinvi_api, dict)
    environment = pinvi_api.setdefault("environment", {})
    assert isinstance(environment, dict)
    environment[leaked_name] = "${KOR_TRAVEL_MAP_KOR_TRAVEL_GEO_API_KEY}"

    root_env = tmp_path / ".env"
    root_env.write_text("\n", encoding="utf-8")
    map_pgdata = tmp_path / "map-pgdata"
    map_pgdata.mkdir()
    map_source = tmp_path / "map-source"
    bootstrap_script = map_source / "docker" / "postgres-role-bootstrap.sh"
    bootstrap_script.parent.mkdir(parents=True)
    bootstrap_script.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    contract_environment = _compose_contract_environment()
    contract_environment["KOR_TRAVEL_MAP_PGDATA"] = str(map_pgdata)
    contract_environment["KOR_TRAVEL_MAP_REPO_DIR"] = str(map_source)

    with pytest.raises(DeploymentContractError, match="protected C6c reference"):
        validate_compose_candidate_protected_values(
            candidate,
            compose_path=str(_COMPOSE_PATH),
            root_env_path=str(root_env),
            environment=contract_environment,
        )


def test_c6c_rejects_the_instance_admin_secret_on_a_map_runtime(tmp_path: Path) -> None:
    """cluster admin secret file은 그 instance와 one-shot만 읽는다(ADR-53, 파생 규칙).

    옛 검사는 Map superuser secret을 이름으로 지켰다. 그 secret은 Map 전용 instance와 함께
    퇴역했고, 같은 성질을 이제 모든 서버의 admin secret에서 유도한 규칙이 진다.
    """

    candidate, environment, root_env = _bootstrap_candidate(tmp_path)
    services = candidate["services"]
    assert isinstance(services, dict)
    map_api = services["kor-travel-map-api"]
    assert isinstance(map_api, dict)
    map_api["secrets"] = [
        {
            "source": "kor-travel-shared-postgres-password",
            "target": "unexpected-password-copy",
        }
    ]

    with pytest.raises(
        ComposeCandidateContractError,
        match="admin secret of PostgreSQL instance kor-travel-shared-postgres .*: kor-travel-map-api",
    ):
        validate_compose_candidate_protected_values(
            candidate,
            environment=environment,
            compose_path=str(_COMPOSE_PATH),
            root_env_path=str(root_env),
        )


_CONCIERGE_ENV_FILE_SERVICES = (
    "kor-travel-concierge-api",
    "kor-travel-concierge-mcp",
    "kor-travel-concierge-dagster-code-server",
)
_SHARED_VWORLD_KEY = "shared-vworld-browser-key-0001"
_CONCIERGE_ADMIN_HASH = "pbkdf2_sha256$100000$concierge-salt$concierge-digest"
_CONCIERGE_SESSION_SECRET = "concierge-ui-session-secret-0000000000"


def _concierge_env_file_candidate(
    tmp_path: Path, concierge_env: dict[str, str]
) -> tuple[dict[str, object], dict[str, str], Path]:
    """Map/PinVi 재구축 후보 + 실제 `.env`를 읽는 Concierge 가족(운영 2026-10-07 형상).

    운영 Manager `.env`는 VWorld browser key 하나를 Map UI·Map API·Geo·PinVi·Concierge UI가 공유하고,
    Concierge `.env`는 같은 VWorld 값과 Concierge UI의 세 auth 값을 자기 이름으로 담는다.
    """

    candidate, environment, root_env = _bootstrap_candidate(tmp_path)
    concierge = _compose_fragment(
        *_CONCIERGE_ENV_FILE_SERVICES,
        "kor-travel-concierge-ui",
    )
    services = candidate["services"]
    assert isinstance(services, dict)
    concierge_services = concierge["services"]
    assert isinstance(concierge_services, dict)
    for name, service in concierge_services.items():
        # Map API가 Concierge를 부르므로 기본 후보에는 Concierge API가 dependency stub으로 있다.
        existing = services.get(name)
        if existing is None or existing == {"image": "alpine:3.20"}:
            services[name] = service
    _carry_referenced_named_volumes(candidate)
    for name in (
        "NEXT_PUBLIC_VWORLD_API_KEY",
        "KOR_TRAVEL_GEO_VWORLD_API_KEY",
        "KOR_TRAVEL_CONCIERGE_UI_VWORLD_SERVICE_KEY",
    ):
        environment[name] = _SHARED_VWORLD_KEY
    # 운영처럼 Concierge UI 관리자 hash는 Map UI의 것과 다르다(같으면 가족 밖에서도 받는 값이다).
    environment["KOR_TRAVEL_CONCIERGE_UI_ADMIN_PASSWORD_HASH"] = _CONCIERGE_ADMIN_HASH
    # 공용 계약 환경의 `"c" * 32`는 Map ops cancel token과 같은 값이다 — 운영처럼 Concierge만의 값으로 둔다.
    environment["KOR_TRAVEL_CONCIERGE_UI_SESSION_SECRET"] = _CONCIERGE_SESSION_SECRET
    concierge_source = tmp_path / "concierge-source"
    concierge_source.mkdir()
    (concierge_source / ".env").write_text(
        "".join(f"{name}={value}\n" for name, value in concierge_env.items()),
        encoding="utf-8",
    )
    environment["KOR_TRAVEL_CONCIERGE_REPO_DIR"] = str(concierge_source)
    return candidate, environment, root_env


def _concierge_owned_env(environment: dict[str, str]) -> dict[str, str]:
    return {
        "VWORLD_SERVICE_KEY": _SHARED_VWORLD_KEY,
        "KOR_TRAVEL_GEO_V2_API_KEY": _SHARED_VWORLD_KEY,
        "KTC_ADMIN_PASSWORD_HASH": _CONCIERGE_ADMIN_HASH,
        "KTC_UI_SESSION_SECRET": _CONCIERGE_SESSION_SECRET,
        "KTC_ADMIN_PROXY_SECRET": environment["KOR_TRAVEL_CONCIERGE_UI_ADMIN_PROXY_SECRET"],
        "KTC_UI_PUBLIC_ORIGINS": environment["KOR_TRAVEL_CONCIERGE_UI_PUBLIC_ORIGINS"],
    }


def test_concierge_env_file_may_carry_values_the_compose_grants_its_family(
    tmp_path: Path,
) -> None:
    """Concierge가 공유 Dagster runtime에서 자기 `.env`를 받아도 Map/PinVi 재구축이 막히지 않는다.

    VWorld 값과 Concierge UI auth 값은 원본 compose가 Concierge 가족(같은 checkout에서 빌드하는
    서비스)에 이미 준다 — `.env`에 다시 있어도 새로 흘러가는 것이 없다.
    """

    base_environment = _compose_contract_environment()
    candidate, environment, root_env = _concierge_env_file_candidate(
        tmp_path, _concierge_owned_env(base_environment)
    )

    validate_compose_candidate_protected_values(
        candidate,
        compose_path=str(_COMPOSE_PATH),
        root_env_path=str(root_env),
        environment=environment,
    )


@pytest.mark.parametrize(
    "c6c_key",
    [
        "KOR_TRAVEL_MAP_SERVICE_PASSWORD",
        "KOR_TRAVEL_MAP_DAGSTER_METADATA_PASSWORD",
        "KOR_TRAVEL_MAP_ADMIN_PROXY_SECRET",
        "KOR_TRAVEL_MAP_API_SERVICE_TOKEN",
        "KOR_TRAVEL_MAP_UI_SESSION_SECRET",
        "PINVI_APP_DB_PASSWORD",
        "PINVI_KOR_TRAVEL_MAP_CURATION_SNAPSHOT_TOKEN",
        "KOR_TRAVEL_SHARED_POSTGRES_PASSWORD",
        # 공유 Dagster plane(전 tenant run 기록)의 password — code server만 받는다(적대 리뷰 MED-1).
        "KOR_TRAVEL_DAGSTER_SHARED_APP_PASSWORD",
    ],
)
@pytest.mark.parametrize("carrier", _CONCIERGE_ENV_FILE_SERVICES)
def test_concierge_env_file_still_cannot_carry_map_or_pinvi_c6c_secrets(
    tmp_path: Path, c6c_key: str, carrier: str
) -> None:
    """가족에게 주지 않은 값(Map/PinVi credential, 공용 instance admin)은 여전히 누출이다."""

    base_environment = _compose_contract_environment()
    concierge_env = {
        **_concierge_owned_env(base_environment),
        "SOME_PROVIDER_SETTING": base_environment[c6c_key],
    }
    candidate, environment, root_env = _concierge_env_file_candidate(tmp_path, concierge_env)
    services = candidate["services"]
    assert isinstance(services, dict)
    for name in _CONCIERGE_ENV_FILE_SERVICES:
        if name != carrier:
            service = services[name]
            assert isinstance(service, dict)
            service.pop("env_file")
    # 원본 compose는 세 서비스 모두에 `env_file`을 둔다 — 뺀 것은 참조 부분집합이므로 허용된다.

    with pytest.raises(
        ComposeCandidateContractError, match=f"env_file leaks C6c data for {carrier}"
    ):
        validate_compose_candidate_protected_values(
            candidate,
            compose_path=str(_COMPOSE_PATH),
            root_env_path=str(root_env),
            environment=environment,
        )


@pytest.mark.parametrize("encode", [False, True], ids=["raw", "percent-encoded"])
def test_concierge_env_file_cannot_carry_a_map_password_inside_a_dsn(
    tmp_path: Path, encode: bool
) -> None:
    """DSN 안의 비밀도, percent-encoding으로 감춘 비밀도 누출이다(적대 리뷰 LOW-1)."""

    base_environment = _compose_contract_environment()
    password = base_environment["KOR_TRAVEL_MAP_SERVICE_PASSWORD"]
    if encode:
        password = "".join(f"%{byte:02X}" for byte in password.encode("utf-8"))
    candidate, environment, root_env = _concierge_env_file_candidate(
        tmp_path,
        {
            **_concierge_owned_env(base_environment),
            "DATABASE_URL": f"postgresql://u:{password}@h/db",
        },
    )

    with pytest.raises(ComposeCandidateContractError, match="env_file leaks C6c data"):
        validate_compose_candidate_protected_values(
            candidate,
            compose_path=str(_COMPOSE_PATH),
            root_env_path=str(root_env),
            environment=environment,
        )


@pytest.mark.skipif(
    not hasattr(os, "geteuid") or os.geteuid() == 0, reason="root는 권한이 없는 폴더도 읽는다"
)
def test_unverifiable_env_file_is_not_skipped_as_missing(tmp_path: Path) -> None:
    """env 파일 폴더에 들어갈 수 없으면 "파일 없음"으로 건너뛰지 않고 거부한다."""

    base_environment = _compose_contract_environment()
    candidate, environment, root_env = _concierge_env_file_candidate(
        tmp_path, _concierge_owned_env(base_environment)
    )
    locked = Path(environment["KOR_TRAVEL_CONCIERGE_REPO_DIR"])
    locked.chmod(0)
    try:
        with pytest.raises(ComposeCandidateContractError, match="cannot validate env_file"):
            validate_compose_candidate_protected_values(
                candidate,
                compose_path=str(_COMPOSE_PATH),
                root_env_path=str(root_env),
                environment=environment,
            )
    finally:
        locked.chmod(0o700)


def test_a_concierge_key_name_carrying_a_map_only_value_is_still_c6c_data(
    tmp_path: Path,
) -> None:
    """판정은 이름이 아니라 값이다 — Concierge의 `VWORLD_SERVICE_KEY` 이름이라도 Map만 받는 비공개 key 값이면
    누출이다. (`NEXT_PUBLIC_*`로 브라우저에 실리는 값은 공개 값이라 이 경우가 아니다.)"""

    base_environment = _compose_contract_environment()
    candidate, environment, root_env = _concierge_env_file_candidate(
        tmp_path,
        {
            **_concierge_owned_env(base_environment),
            "VWORLD_SERVICE_KEY": base_environment["KOR_TRAVEL_MAP_KOR_TRAVEL_GEO_API_KEY"],
        },
    )

    with pytest.raises(ComposeCandidateContractError, match="env_file leaks C6c data"):
        validate_compose_candidate_protected_values(
            candidate,
            compose_path=str(_COMPOSE_PATH),
            root_env_path=str(root_env),
            environment=environment,
        )


def test_required_set_no_longer_contains_a_map_postgres_service() -> None:
    """ADR-53: Map 전용 instance·그 Dagster db-init·Map superuser secret이 정본에서 사라졌다."""

    required = c6c_deployment_module._CANDIDATE_REQUIRED_PROTECTED_SERVICES
    source = _source_compose()
    services = source["services"]
    assert isinstance(services, dict)
    postgres = c6c_deployment_module.postgres_server_services(source)

    # 전제: 탐지기가 서버를 실제로 본다.
    assert postgres == {"kor-travel-shared-postgres"}
    assert not postgres & required
    for retired in ("kor-travel-map-postgres", "kor-travel-map-dagster-db-init"):
        assert retired not in required
        assert retired not in services
    assert "kor-travel-map-postgres-password" not in source["secrets"]


def test_no_compose_reference_to_kor_travel_map_postgres_password() -> None:
    """`KOR_TRAVEL_MAP_POSTGRES_PASSWORD`는 `.env`에서 오지 않는다 — one-shot 셸이 만든다(S1).

    compose가 보간하는 참조(`${…}`·값 없는 key·secret `environment:`)로는 어디에도 없고,
    bootstrap one-shot의 셸 안에서만(`$$` escape) 그 이름에 값을 넣는다.
    """

    from kor_travel_docker_manager.services.compose_references import compose_references

    source = _source_compose()
    referenced = {
        name for names in compose_references(source).values() for name in names
    }
    for retired in (
        "KOR_TRAVEL_MAP_POSTGRES_PASSWORD",
        "KOR_TRAVEL_MAP_POSTGRES_USER",
        "KOR_TRAVEL_MAP_BOOTSTRAP_PG_DSN",
        "KOR_TRAVEL_MAP_POSTGRES_IMAGE_ID",
        "KOR_TRAVEL_MAP_POSTGRES_PORT",
        "KTDM_MAP_BOOTSTRAP_PGPORT",
    ):
        assert retired not in referenced, retired
    # 대조군: 탐지기가 공허하지 않다 — 공용 admin password는 secret으로 참조된다.
    assert "KOR_TRAVEL_SHARED_POSTGRES_PASSWORD" in referenced
    script = source["services"]["kor-travel-map-db-role-bootstrap"]["command"][0]
    assert 'KOR_TRAVEL_MAP_POSTGRES_PASSWORD="$$(cat ' in script


def test_map_dsns_must_point_at_the_one_declared_postgres_port(tmp_path: Path) -> None:
    """Map DSN 포트는 **정확히 하나의** PostgreSQL 서버의 `-p`여야 한다(resolved 경로).

    퇴역 instance의 12700이 `.env`에 남으면 그 포트를 듣는 서버가 없다 — 거부한다. raw 경로는
    `-p`를 보간할 수 없으므로 모양만 본다.
    """

    _candidate, environment, root_env = _bootstrap_candidate(tmp_path)
    resolved = _bootstrap_resolved(environment)
    validate_resolved_compose_candidate_protected_values(
        resolved,
        environment=environment,
        compose_path=str(_COMPOSE_PATH),
        root_env_path=str(root_env),
    )

    moved = dict(environment)
    for name in ("KOR_TRAVEL_MAP_PG_DSN", "KOR_TRAVEL_MAP_DAGSTER_PG_URL"):
        assert "@127.0.0.1:11000/" in moved[name]
        moved[name] = moved[name].replace("@127.0.0.1:11000/", "@127.0.0.1:12700/")

    # raw: 모양만 — 포트가 어느 서버의 것인지는 모른다.
    c6c_deployment_module._validate_map_database_dsn_identities(moved)
    with pytest.raises(
        ComposeCandidateContractError,
        match=r"exactly one PostgreSQL server service \(found 0\)",
    ):
        validate_resolved_compose_candidate_protected_values(
            resolved,
            environment=moved,
            compose_path=str(_COMPOSE_PATH),
            root_env_path=str(root_env),
        )

    doubled = deepcopy(resolved)
    doubled_services = doubled["services"]
    assert isinstance(doubled_services, dict)
    doubled_services["another-postgres"] = deepcopy(
        doubled_services["kor-travel-shared-postgres"]
    )
    with pytest.raises(
        ComposeCandidateContractError,
        match=r"exactly one PostgreSQL server service \(found 2\)",
    ):
        c6c_deployment_module._validate_map_database_dsn_instance(environment, resolved=doubled)


def test_retired_adr100_dsns_are_not_required() -> None:
    """D10: ADR-100 superset 창을 닫았다 — 세 퇴역 DSN·password 없이 계약이 통과한다."""

    retired = {
        "KOR_TRAVEL_MAP_MIGRATOR_PG_DSN",
        "KOR_TRAVEL_MAP_MIGRATOR_PASSWORD",
        "KOR_TRAVEL_MAP_API_RUNTIME_PG_DSN",
        "KOR_TRAVEL_MAP_API_RUNTIME_PASSWORD",
        "KOR_TRAVEL_MAP_DAGSTER_RUNTIME_PG_DSN",
        "KOR_TRAVEL_MAP_DAGSTER_RUNTIME_PASSWORD",
        "KOR_TRAVEL_MAP_BOOTSTRAP_PG_DSN",
    }
    environment = _compose_contract_environment()
    assert not retired & set(environment), "전제: 계약 env에 퇴역 키가 없다"

    c6c_deployment_module._validate_map_database_dsn_identities(environment)

    canonical_names = {
        name for _service, name in c6c_deployment_module._MAP_DATABASE_CANONICAL_ENV_VALUES
    }
    assert not retired & canonical_names
    for name, service in _source_compose()["services"].items():
        environment_names = set(service.get("environment") or {})
        assert not retired & environment_names, name


def test_c6c_rejects_resolved_map_database_bridge_network(
    tmp_path: Path,
) -> None:
    """loopback dedicated DSN은 host-network runtime에서만 유효하다."""

    resolved = _resolved_compose(
        "kor-travel-shared-postgres",
        "kor-travel-map-api",
        "kor-travel-map-ui",
        *_map_dagster_runtime_services(),
        *_MAP_DATABASE_ONESHOT_SERVICES,
        "pinvi-api",
        "pinvi-admin-bootstrap",
    )
    services = resolved["services"]
    assert isinstance(services, dict)
    services["kor-travel-map-api"]["network_mode"] = "bridge"
    environment = _compose_contract_environment()
    root_env = tmp_path / ".env"
    root_env.write_text("\n", encoding="utf-8")
    map_pgdata = tmp_path / "map-pgdata"
    map_pgdata.mkdir()
    environment["KOR_TRAVEL_MAP_PGDATA"] = str(map_pgdata)
    map_source = tmp_path / "map-source"
    bootstrap_script = map_source / "docker" / "postgres-role-bootstrap.sh"
    bootstrap_script.parent.mkdir(parents=True)
    bootstrap_script.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    environment["KOR_TRAVEL_MAP_REPO_DIR"] = str(map_source)

    with pytest.raises(DeploymentContractError, match="must use host network"):
        validate_resolved_compose_candidate_protected_values(
            resolved,
            environment=environment,
            compose_path=str(_COMPOSE_PATH),
            root_env_path=str(root_env),
        )


def test_resolved_pinvi_runtime_builds_receive_exact_candidate_provenance() -> None:
    revision = "a" * 40
    resolved = _resolved_compose(
        *_pinvi_runtime_services(),
        environment_update={
            "PINVI_SOURCE_REVISION": revision,
            "PINVI_BUILD_ENVIRONMENT": "production",
        },
    )
    services = resolved["services"]
    assert isinstance(services, dict)

    for service_name, dockerfile in {
        "pinvi-api": "apps/api/Dockerfile",
        "pinvi-web": "apps/web/Dockerfile",
        _pinvi_dagster_carrier(): "apps/etl/Dockerfile",
    }.items():
        build = services[service_name]["build"]
        assert build["dockerfile"] == dockerfile
        assert build["args"]["PINVI_SOURCE_REVISION"] == revision
        assert build["args"]["PINVI_BUILD_ENVIRONMENT"] == "production"


def test_c6c_preflight_rejects_any_pinvi_runtime_provenance_gap() -> None:
    map_revision = "b" * 40
    pinvi_revision = "a" * 40
    resolved = _resolved_compose(
        *_map_runtime_services(),
        *_pinvi_runtime_services(),
        environment_update={
            "KOR_TRAVEL_MAP_GIT_COMMIT": map_revision,
            "PINVI_SOURCE_REVISION": pinvi_revision,
            "PINVI_BUILD_ENVIRONMENT": "production",
        },
    )

    validate_resolved_c6c_build_provenance(
        resolved,
        C6cBuildProvenance(
            map_source_revision=map_revision,
            pinvi_source_revision=pinvi_revision,
        ),
    )

    carrier = _pinvi_dagster_carrier()
    build = resolved["services"][carrier]["build"]
    del build["args"]["PINVI_SOURCE_REVISION"]
    with pytest.raises(
        DeploymentContractError,
        match=f"{carrier}.*provenance build args",
    ):
        validate_resolved_c6c_build_provenance(
            resolved,
            C6cBuildProvenance(
                map_source_revision=map_revision,
                pinvi_source_revision=pinvi_revision,
            ),
        )


def test_candidate_preflight_rejects_a_build_context_outside_staged_source(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    map_root = tmp_path / "map"
    pinvi_root = tmp_path / "pinvi"
    for root, dockerfiles in {
        map_root: (
            "docker/api.Dockerfile",
            "docker/frontend.Dockerfile",
            "docker/dagster.Dockerfile",
        ),
        pinvi_root: (
            "apps/api/Dockerfile",
            "apps/web/Dockerfile",
            "apps/etl/Dockerfile",
        ),
    }.items():
        for relative in dockerfiles:
            dockerfile = root / relative
            dockerfile.parent.mkdir(parents=True, exist_ok=True)
            dockerfile.write_text("FROM scratch\n", encoding="utf-8")
    release = current_pinned_runtime_release()
    map_revision = release.source_for("map").revision
    pinvi_revision = release.source_for("pinvi").revision
    resolved = _resolved_compose(
        *_map_runtime_services(),
        *_pinvi_runtime_services(),
        environment_update={
            "KOR_TRAVEL_MAP_REPO_DIR": str(map_root),
            "KOR_TRAVEL_MAP_GIT_COMMIT": map_revision,
            "PINVI_REPO_DIR": str(pinvi_root),
            "PINVI_SOURCE_REVISION": pinvi_revision,
            "PINVI_BUILD_ENVIRONMENT": "production",
        },
    )
    sources = PinnedRuntimeSourceMaterialization(
        release=release,
        sources=(
            MaterializedRuntimeSource(
                role="map",
                root=map_root,
                revision=map_revision,
                tree="a" * 40,
            ),
            MaterializedRuntimeSource(
                role="pinvi",
                root=pinvi_root,
                revision=pinvi_revision,
                tree="b" * 40,
            ),
        ),
    )
    build = CandidateRuntimeBuild(
        sources=sources,
        map_application_candidate=_map_application_candidate(sources),
    )
    environment_snapshot = ComposeEnvironmentSnapshot(
        effective={},
        env_path="",
        compose_path=str(_COMPOSE_PATH),
        override_path="",
        env_file_identity=ComposeEnvFileIdentity(exists=False),
        env_file_bytes=b"",
    )
    transaction = ComposeTransactionSnapshot(
        environment=environment_snapshot,
        external_inputs=ComposeExternalInputSnapshot(references=(), files=()),
        compose_source_bytes=_COMPOSE_PATH.read_bytes(),
        compose_source_mode=0o644,
        system_bind_snapshots=(),
        raw_volume_graph_hash="",
        resolved_volume_graph_hash="",
        resolved=resolved,
    )
    source_contract = Mock(return_value=4)
    monkeypatch.setattr(
        compose_service_module,
        "_map_source_environment_contract_version",
        source_contract,
    )

    ComposeService._validate_pinned_runtime_candidate_build_contract(
        transaction,
        build=build,
        environment_override={"KOR_TRAVEL_MAP_REPO_DIR": str(map_root)},
    )
    source_contract.assert_called_once_with(
        {"KOR_TRAVEL_MAP_REPO_DIR": str(map_root)},
        compose_path=str(_COMPOSE_PATH),
        source_revision=map_revision,
    )

    untrusted_root = tmp_path / "untrusted"
    untrusted_dockerfile = untrusted_root / "apps/web/Dockerfile"
    untrusted_dockerfile.parent.mkdir(parents=True)
    untrusted_dockerfile.write_text("FROM scratch\n", encoding="utf-8")
    resolved["services"]["pinvi-web"]["build"]["context"] = str(untrusted_root)
    with pytest.raises(DeploymentContractError, match="pinvi-web.*not the Git snapshot"):
        ComposeService._validate_pinned_runtime_candidate_build_contract(
            transaction,
            build=build,
        )


def test_ordinary_runtime_services_never_receive_bootstrap_credential_contract() -> None:
    services = _source_compose()["services"]
    assert isinstance(services, dict)

    for service_name in (*_map_runtime_services(), *_pinvi_runtime_services()):
        assert "PINVI_BOOTSTRAP_ADMIN" not in json.dumps(services[service_name])


def test_every_real_compose_bind_is_declared_in_a_candidate_bind_allowlist() -> None:
    """compose에 서비스를 등록하면 그 bind도 **같은 커밋에서** baseline에 등록돼야 한다.

    `_validate_candidate_volume_graph`는 문서 전체의 bind를 순회하며
    `(service, target, read_only)` 키가 두 allowlist 어디에도 없으면 fail-close한다.
    그런데 그 실패는 CI가 아니라 **n150의 compose mutation 시점에만** 드러난다 —
    PR #318이 정확히 그렇게 깨졌다(weather bind 6건, 등록 0건). 그 결과 pinned rebuild가
    `prebuild_snapshot`에서 죽었고, 사유는 러너가 가려서 c6c lock을 직접 잡고 재현해야
    나왔다(2026-09-05).

    여기서 같은 조건을 정적으로 건다. 단언을 스키마에 결박하지 않으면 다음 등록이
    또 조용히 깨뜨린다(AGENTS.md DO NOT 15).
    """

    text = _COMPOSE_PATH.read_text(encoding="utf-8")
    services = yaml.safe_load(text)["services"]
    # 키는 (service, target, read_only)뿐이라 source **값**은 검사 대상이 아니다.
    # 기본값 없는 `${VAR}`에서 파서가 죽지 않게만 채운다.
    environment = {
        name: "/placeholder" for name in set(re.findall(r"\$\{([A-Za-z0-9_]+)", text)) - {"PINVI_WEB_AUTH_VOLUME"}
    }

    undeclared: list[tuple[str, str | None, str, bool]] = []
    for service_name, service in services.items():
        for mount in _candidate_volume_mounts(
            service.get("volumes"), environment=environment
        ):
            if mount.kind != "bind":
                continue
            key = (service_name, mount.target, mount.read_only)
            if key in _CANDIDATE_ALLOWED_SYSTEM_BINDS:
                continue
            if key in load_compose_bind_allowlist():
                continue
            undeclared.append(
                (service_name, mount.declared_source, mount.target, mount.read_only)
            )

    assert not undeclared, (
        "docker-compose.yml의 bind가 candidate baseline에 없다 — 이 상태로 배포하면 "
        f"Manager의 모든 compose mutation이 fail-close한다: {undeclared!r}"
    )


def test_every_real_compose_bind_source_matches_its_allowlist_source() -> None:
    """키만 맞고 **source**가 어긋나도 배포에서만 죽는다 — 같은 조건을 정적으로 건다.

    #481이 daemon·webserver의 workspace bind를 `workspace.${KTDM_HOST:-n150}.yaml`로 바꾸고
    allowlist는 옛 별칭 `workspace.yaml`로 두었다(별칭은 2026-10-17 NH-4로 없어졌다). 키 테스트(위)는 통과했고, pinned rebuild는
    `prebuild_snapshot`에서 "bind source is not canonical"로 죽었다(2026-10-16 t1016a).
    검증기는 두 원문을 같은 env로 펼쳐 비교하므로 여기서는 원문이 같아야 한다.
    """

    text = _COMPOSE_PATH.read_text(encoding="utf-8")
    services = yaml.safe_load(text)["services"]
    environment = {
        name: "/placeholder" for name in set(re.findall(r"\$\{([A-Za-z0-9_]+)", text)) - {"PINVI_WEB_AUTH_VOLUME"}
    }
    allowlist = load_compose_bind_allowlist()

    mismatched: list[tuple[str, str, str | None, str]] = []
    for service_name, service in services.items():
        for mount in _candidate_volume_mounts(
            service.get("volumes"), environment=environment
        ):
            if mount.kind != "bind":
                continue
            key = (service_name, mount.target, mount.read_only)
            if key in _CANDIDATE_ALLOWED_SYSTEM_BINDS or key not in allowlist:
                continue
            if mount.declared_source != allowlist[key]:
                mismatched.append(
                    (service_name, mount.target, mount.declared_source, allowlist[key])
                )

    assert not mismatched, (
        "docker-compose.yml bind source가 candidate baseline source와 다르다 — 이 상태로 "
        f"배포하면 pinned rebuild가 prebuild_snapshot에서 fail-close한다: {mismatched!r}"
    )


# 알려진 예외 — 비어 있다. geo code-server의 `-h 0.0.0.0`은 공용 plane 전환(ADR-54)에서 닫았다(공용
# daemon·webserver는 host network의 loopback으로 붙는다). 예외를 다시 넣으면 아래 테스트가 그것이 해소됐는지 본다.
_GRPC_WILDCARD_BIND_KNOWN: frozenset[str] = frozenset()


def _dagster_grpc_host(command: object) -> str | None | bool:
    """`dagster code-server start`·`dagster api grpc` 명령이면 `-h` 값(없으면 None), 아니면 False.

    `code-server start`의 자식 gRPC 프로세스는 UDS socket으로만 듣는다 — TCP는 proxy의 `-h`·`-p`뿐이다."""

    if isinstance(command, str):
        words = shlex.split(command)
    elif isinstance(command, list):
        words = [str(word) for word in command]
    else:
        return False
    for index in range(len(words) - 2):
        if (
            Path(words[index]).name == "dagster"
            and words[index + 1 : index + 3] in (["api", "grpc"], ["code-server", "start"])
        ):
            for flag in ("-h", "--host"):
                if flag in words[index + 3 :]:
                    position = words.index(flag, index + 3)
                    return words[position + 1] if position + 1 < len(words) else None
            return None
    return False


def test_every_dagster_code_server_binds_loopback_only() -> None:
    """무인증 gRPC code server는 host network에서 loopback에만 붙는다.

    0.0.0.0이면 LAN 누구나 run을 띄울 수 있다. 서비스 이름이 아니라 **명령**으로
    찾으므로 새 code-server를 등록해도 같은 규칙이 걸린다.
    """

    services = yaml.safe_load(_COMPOSE_PATH.read_text(encoding="utf-8"))["services"]
    hosts = {
        name: host
        for name, service in services.items()
        if (host := _dagster_grpc_host(service.get("command"))) is not False
    }

    # 검출기가 아무것도 못 보면 아래 단언은 항진이다 — 본 것에 하한을 건다.
    assert {
        "kor-travel-map-dagster-code-server",
        "pinvi-dagster-code-server",
        "kor-travel-geo-dagster-code-server",
        "kor-travel-weather-dagster-code-server",
    } <= set(hosts)
    exposed = {
        name: host
        for name, host in hosts.items()
        if host != "127.0.0.1" and name not in _GRPC_WILDCARD_BIND_KNOWN
    }
    assert not exposed, f"gRPC code server가 loopback 밖에 열린다: {exposed!r}"
    fixed = {
        name
        for name in _GRPC_WILDCARD_BIND_KNOWN
        if hosts.get(name) == "127.0.0.1" or name not in hosts
    }
    assert not fixed, f"알려진 예외가 해소됐다 — 목록에서 지운다: {sorted(fixed)!r}"


# ── GM-17 A 적대 리뷰 H-1: 배포 경로가 **설정을 실제로 소비하는가** ──────────
#
# 리뷰어가 로더를 코드 안 얼린 dict로 갈아끼운 고장난 구현에서 전체 스위트
# `1684 passed`를 재현했다 — 커밋이 근거로 든 바로 그 숫자다. 즉 "설정이 정본"이라는
# 이 이관의 유일한 결과물을 지키는 검사가 **0건**이었다. 손으로 한 변이("항목 하나
# 지우면 3건 빨개진다")는 다음 사람이 깨뜨릴 때 아무것도 세지 않는다.
#
# 아래는 그 변이를 **자동화**한 것이다. `registry.load_compose_bind_allowlist`를
# 갈아끼우고 **실제 배포 검증 진입점**이 그 변화를 보는지 단언한다. 상수 부활,
# import 끊김, 로더 우회 어느 쪽이든 빨개진다.

#: ADR-53 뒤 Map DB가 사는 공용 instance의 PGDATA bind.
_MAP_PGDATA_BIND_KEY = ("kor-travel-shared-postgres", "/var/lib/postgresql/18/docker", False)


def _patched_allowlist(
    monkeypatch: pytest.MonkeyPatch, entries: dict[tuple[str, str, bool], str]
) -> None:
    """배포 경로가 보는 allowlist를 갈아끼운다.

    `registry_module`의 속성을 갈아끼우는 것이 핵심이다 — `c6c_deployment`가 이름을
    직접 당겨왔다면 이 패치가 아무 효과도 없고, 그 사실 자체가 결함이다.
    """

    monkeypatch.setattr(
        registry_module, "load_compose_bind_allowlist", lambda: MappingProxyType(entries)
    )


def test_deployment_validation_actually_consumes_the_config_allowlist(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """설정에서 항목이 사라지면 **배포 검증**이 거부해야 한다.

    이 검사가 묻는 것은 "설정 파일에 무엇이 적혔나"가 아니라 **"배포기가 그것을
    읽나"**다. 앞의 것만 재는 검사는 로더가 통째로 우회돼도 초록이다.
    """

    candidate, environment, root_env = _bootstrap_candidate(tmp_path)

    validate_compose_candidate_protected_values(
        candidate,
        compose_path=str(_COMPOSE_PATH),
        root_env_path=str(root_env),
        environment=environment,
    )

    reduced = dict(load_compose_bind_allowlist())
    assert reduced.pop(_MAP_PGDATA_BIND_KEY, None), "fixture가 겨냥한 항목이 allowlist에 없다"
    _patched_allowlist(monkeypatch, reduced)

    with pytest.raises(
        ComposeCandidateContractError, match="not in the canonical baseline"
    ):
        validate_compose_candidate_protected_values(
            candidate,
            compose_path=str(_COMPOSE_PATH),
            root_env_path=str(root_env),
            environment=environment,
        )


def test_deployment_validation_rejects_a_forbidden_host_source(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """allowlist가 설정이 된 뒤 필요해진 값 정책 (적대 리뷰 H-1).

    `source: "/etc"` 한 줄이면 production 컨테이너가 host `/etc`를 쓰기 가능으로
    얻는다 — 종전 manager 가드는 manager 파일의 **조상**만 거부하므로 `/etc`는 그냥
    지나가고, 디렉터리 bind는 protected 값 스캔도 받지 않는다(`S_ISDIR`이면 내용
    검사가 없다). 즉 아무 신호 없이 통과했다.
    """

    candidate, environment, root_env = _bootstrap_candidate(tmp_path)
    services = candidate["services"]
    assert isinstance(services, dict)
    service = services["kor-travel-shared-postgres"]
    assert isinstance(service, dict)
    service["volumes"] = ["/etc:/var/lib/postgresql/18/docker"]

    patched = dict(load_compose_bind_allowlist())
    patched[_MAP_PGDATA_BIND_KEY] = "/etc"
    _patched_allowlist(monkeypatch, patched)

    with pytest.raises(ComposeCandidateContractError, match="forbidden host location"):
        validate_compose_candidate_protected_values(
            candidate,
            compose_path=str(_COMPOSE_PATH),
            root_env_path=str(root_env),
            environment=environment,
        )


def test_deployment_validation_rejects_binding_the_allowlist_itself(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """인가하는 파일을 인가되는 것으로 쓸 수 없다 (자기-인가 루프).

    allowlist 한 줄이 allowlist 파일을 RW로 마운트하면, 그 컨테이너가 다음 backend
    재기동에 임의 bind를 인가할 수 있다. 인가하는 것과 인가되는 것이 같아지면 그것은
    경계가 아니다.
    """

    candidate, environment, root_env = _bootstrap_candidate(tmp_path)
    targets_config = registry_module.get_targets_config_path()
    services = candidate["services"]
    assert isinstance(services, dict)
    service = services["kor-travel-shared-postgres"]
    assert isinstance(service, dict)
    service["volumes"] = [f"{targets_config}:/var/lib/postgresql/18/docker"]

    patched = dict(load_compose_bind_allowlist())
    patched[_MAP_PGDATA_BIND_KEY] = targets_config
    _patched_allowlist(monkeypatch, patched)

    with pytest.raises(ComposeCandidateContractError, match="bind allowlist itself"):
        validate_compose_candidate_protected_values(
            candidate,
            compose_path=str(_COMPOSE_PATH),
            root_env_path=str(root_env),
            environment=environment,
        )


# ── GM-17 B · S0: 서비스 부재 형상의 골든 테이블 ─────────────────────────
#
# **동작을 바꾸지 않는다.** 오늘 이 저장소가 각 부재 형상을 어떤 예외·어떤 메시지로
# 거부하는지를 표로 박기만 한다.
#
# 왜 이것이 먼저인가. GM-17 B S4는 required-set(실질 15개 서비스) 강제를 존재-조건부로
# 바꾸는 일인데, **그 변경의 폭발 반경이 지금 CI에 전혀 보이지 않는다**:
#
# 1. `missing required protected services` 문자열을 잡는 테스트가 저장소에 0건이었다.
# 2. 여섯 개의 cross-service validator가 required-set 검사보다 먼저 돌았다(S1이 교정).
# 3. 기존 계약 테스트는 전부 "서비스가 다 있는 상태의 값 드리프트"만 덮는다.
#
# 즉 완화 후 어떤 부재 형상이 계속 거부되고 어떤 것이 조용히 통과하는지는 **한 번도
# 테스트된 적 없는 경로**가 결정하며, 어느 쪽이든 CI는 초록이다. 이 표가 그 침묵을
# 리뷰 가능한 diff로 바꾼다.
#
# ── 2026-09-17 적대 리뷰 정정 — 이 표의 첫 판은 자기 목적을 달성하지 못했다 ──
#
# 첫 판은 `PASS / not-PASS`만 박았고 실질 한 칸(`all_present`)만 값을 고정했다.
# 리뷰가 그것을 뚫었다: **required set을 `frozenset()`으로 통째로 비워도 초록이었다.**
# 3개로 줄여도, 이름 셋을 빼도 초록이었다.
#
# 이유는 완화가 "거부 → 통과"로 움직이지 않기 때문이다. required 집합을 좁혀도
# 15개 이름 루프의 `.get()` 가드(S1이 넣은 그것)가 전부 받아내서, 실제로는
# **"거부 이유 A → 거부 이유 B"**가 된다(리뷰의 S4 시뮬레이션: 이름 하나를 빼고 그
# 서비스를 지우면 14/14 전부 여전히 거부, 그중 8건이 바로 그 가드). 이유를 보지 않는
# 표는 구조적으로 그 이동을 못 본다.
#
# 그래서 이 판은 둘을 바꾼다.
#
# * **이유를 박는다** — 예외 타입 + 메시지를 칸마다 고정한다.
# * **서비스별 단독 제거를 전수로 돈다** — 묶음 형상은 입도가 굵어 서비스별 변화를
#   가린다. 같은 리뷰가 실측했다: main에서 무관한 문구를 낸 것은 "여섯 형상 중 다섯"이
#   아니라 **14개 중 3개**였고(`kor-travel-map-postgres`·`pinvi-postgres`·
#   `pinvi-db-runtime-role`), 묶음 4행이 각각 그 셋 중 하나를 품어서 그렇게 보였다.
# * **resolved 열을 더한다** — 리뷰가 실측으로 보였다: resolved 진입점에 들어간 S1
#   수정 세 가지(순서·모양 루프·`.get()`)를 **전부 되돌려도 스위트가 초록**이었다.
#   프로덕션 diff의 절반이 무증거였다. Docker는 CI(`ubuntu-24.04`)에도 있고 이 파일의
#   이웃 테스트들이 이미 `_resolved_compose`를 스킵 없이 쓴다.
#
# 표가 고정하는 것은 "오늘의 동작"이지 "옳은 동작"이 아니다. **이후 단계의 PR은 이
# 표의 diff를 본문에 싣고, 바뀐 칸을 전부 의도한 변경으로 열거해야 한다** — 특히
# "거부 이유 A → 거부 이유 B"로 움직인 칸을. 그것이 S4가 실제로 만들 변화다.

#: required 집합의 **리터럴 사본**이다. 프로덕션 상수에서 파생하지 않는다 —
#: 파생하면 S4가 집합을 비웠을 때 이 표도 함께 비어 **공허하게 초록**이 된다.
#: (그것이 리뷰가 실제로 뚫은 구멍이다. `docs/tasks-rule.md`가 말하는 "검사기 하한은
#: 본 것에 건다"의 정확한 반례이므로 여기서는 세지 않고 **적는다**.)
_REQUIRED_SERVICES_GOLDEN: tuple[str, ...] = (
    "kor-travel-map-api",
    "kor-travel-map-application-schema",
    # 2026-10-01 Map 전환(ADR-54): 옛 webserver·daemon(`legacy-dagster`)이 빠지고 code-server가 slot을 잇는다.
    "kor-travel-map-dagster-code-server",
    "kor-travel-map-db-role-bootstrap",
    "kor-travel-map-ui",
    "pinvi-admin-bootstrap",
    "pinvi-api",
)

# 2026-09-28: `pinvi-postgres`가 required 집합에서, `pinvi-db-init`(required 밖이지만
# 소비자 루프에 있던 유일한 이름)이 루프에서 빠졌다 — 둘 다 옛 전용 instance와 함께
# compose에서 사라졌다. 이제 루프의 이름은 required 집합과 정확히 같다.

_ABSENCE_MATRIX_SERVICES = {
    "map_core": ("kor-travel-map-api", "kor-travel-map-ui"),
    "map_oneshots": _MAP_DATABASE_ONESHOT_SERVICES,
    "pinvi_core": ("pinvi-api",),
    "pinvi_oneshots": ("pinvi-admin-bootstrap",),
}


def _shape_without(candidate: dict[str, object], names: tuple[str, ...]) -> dict[str, object]:
    """서비스 키를 **제거한** 문서. `null` 값과 구분하려고 키 자체를 지운다."""

    shaped = deepcopy(candidate)
    services = shaped["services"]
    assert isinstance(services, dict)
    for name in names:
        services.pop(name, None)
    return shaped


def _shape_nulled(candidate: dict[str, object], name: str) -> dict[str, object]:
    """서비스 키는 있고 값이 `null`인 문서.

    유효한 YAML이고 **부재가 아니다.** 완화 조건을 falsy 기반으로 쓰면(`if not
    services.get(x)`) 이 형상이 부재로 오인되어 계약을 한 줄로 우회할 수 있다.
    """

    shaped = deepcopy(candidate)
    services = shaped["services"]
    assert isinstance(services, dict)
    services[name] = None  # type: ignore[assignment]
    return shaped


def _verdict(
    entry: object, candidate: dict[str, object], environment: dict[str, str], root_env: Path
) -> str:
    """진입점을 태우고 `예외클래스: 메시지`를 돌려준다."""

    try:
        entry(  # type: ignore[operator]
            candidate,
            compose_path=str(_COMPOSE_PATH),
            root_env_path=str(root_env),
            environment=environment,
        )
    except Exception as exc:  # noqa: BLE001 - 표를 만드는 것이 목적이다
        # **절단하지 않는다.** 종전 `[:200]`은 긴 메시지의 꼬리를 잘랐고, 그 때문에
        # "빠진 이름 대신 전체 집합을 나열한다"는 변이가 **우연히** 죽었다(적대 리뷰
        # 2026-09-17 실측 — 14개 이름이 상한을 넘겨 확인 대상이 잘려나갔을 뿐이다).
        # 우연으로 잡힌 것은 잡힌 것이 아니다.
        return f"{type(exc).__name__}: {exc}"
    return "PASS"


def _bootstrap_resolved(environment: dict[str, str]) -> dict[str, Any]:
    """`_bootstrap_candidate`와 **같은 fragment**의 resolved 문서.

    `_resolved_compose`는 `docker compose config`를 부르므로 형상마다 부르지 않는다 —
    **한 번** 해석한 뒤 메모리에서 서비스를 지우거나 null로 만든다. 서비스 수만큼
    Docker를 부르면 이 표가 스위트에서 가장 느린 검사가 된다.
    """

    return _resolved_compose(
        "kor-travel-shared-postgres",
        "kor-travel-map-api",
        "kor-travel-map-ui",
        *_map_dagster_runtime_services(),
        *_MAP_DATABASE_ONESHOT_SERVICES,
        "pinvi-api",
        "pinvi-admin-bootstrap",
        environment_update={
            name: environment[name]
            for name in (
                "KOR_TRAVEL_MAP_PGDATA",
                "KOR_TRAVEL_MAP_REPO_DIR",
                "PINVI_REPO_DIR",
            )
        },
    )


def test_required_protected_service_set_is_pinned() -> None:
    """required 집합을 **리터럴로** 고정한다 — 이 검사가 S4의 첫 관문이다.

    S4는 이 집합을 좁히는 일이고, 그 diff가 리뷰에 보이게 만드는 것이 S0의 전부다.
    집합을 프로덕션 상수에서 파생해 비교하면 항진명제가 되므로 리터럴로 적는다.

    """

    # 2026-10-01 Map 전환(ADR-54): 9 → 8. 옛 Map webserver·daemon(`legacy-dagster`) 둘이 빠지고 code-server 하나가
    # 들었다. 2026-10-04 4단계(platform-topology.md §7): 8 → 7. 옛 Map metadata DB의
    # `kor-travel-map-dagster-storage-migrate`가 빠졌다.
    assert len(_REQUIRED_SERVICES_GOLDEN) == 7
    assert set(_REQUIRED_SERVICES_GOLDEN) == set(
        c6c_deployment_module._CANDIDATE_REQUIRED_PROTECTED_SERVICES
    ), (
        "required 집합이 바뀌었다 — S4라면 이 리터럴을 갱신하고 "
        "PR 본문에 어느 서비스를 왜 뺐는지 열거하라"
    )


#: 14개 소비자 루프 이름의 **리터럴 사본**. `_REQUIRED_SERVICES_GOLDEN`(13)과 달리
#: 이 목록은 S4가 줄이지 않는다 — 줄이면 그 서비스의 행이 표에서 통째로 사라져
#: 다시 눈이 먼다. required 집합이 좁아져도 **행은 남고 이유만 바뀐다**, 그것이
#: 보여야 할 diff다.
_PROTECTED_LOOP_SERVICES_GOLDEN: tuple[str, ...] = (*_REQUIRED_SERVICES_GOLDEN,)

#: 서비스 **하나만** 지웠을 때의 거부 이유. 키는 `<서비스>/<진입점>`.
#: 값이 바뀌면 그것이 곧 S4의 폭발 반경이다 — PR 본문에 옮겨 적어라.
#:
#: required 13개는 기계적이라 리터럴 목록에서 **파생**한다(프로덕션 상수가 아니라
#: 이 파일의 리터럴에서다). S4가 그 리터럴을 줄이면 빠진 이름의 기대값이 사라지고,
#: 그래도 `_PROTECTED_LOOP_SERVICES_GOLDEN`은 그 행을 계속 관측하므로 표가
#: **빨개진다** — 작성자가 새 이유를 명시적으로 적어야 통과한다.
_SINGLE_ABSENCE_GOLDEN: dict[str, str] = {
    **{
        f"{name}/raw": (
            "ComposeCandidateContractError: compose candidate is missing "
            f"required protected services: {name}"
        )
        for name in _REQUIRED_SERVICES_GOLDEN
    },
    **{
        f"{name}/resolved": (
            "ComposeCandidateContractError: resolved compose candidate is missing "
            f"required protected services: {name}"
        )
        for name in _REQUIRED_SERVICES_GOLDEN
    },
}


def test_single_service_absence_reason_is_pinned(tmp_path: Path) -> None:
    """14개 서비스를 **하나씩** 지웠을 때의 거부 이유를 전수로 고정한다.

    첫 판이 묶음 4행이었고, 그래서 리뷰가 required 집합을 비워도 초록이었다. 이유를
    서비스별로 박으면 완화는 반드시 어떤 칸의 문구를 바꾼다 — 그것이 보이는 diff다.
    """

    candidate, environment, root_env = _bootstrap_candidate(tmp_path)
    resolved = _bootstrap_resolved(environment)
    names = _PROTECTED_LOOP_SERVICES_GOLDEN

    observed: dict[str, str] = {}
    for name in names:
        observed[f"{name}/raw"] = _verdict(
            validate_compose_candidate_protected_values,
            _shape_without(candidate, (name,)),
            environment,
            root_env,
        )
        observed[f"{name}/resolved"] = _verdict(
            validate_resolved_compose_candidate_protected_values,
            _shape_without(resolved, (name,)),
            environment,
            root_env,
        )

    assert observed == _SINGLE_ABSENCE_GOLDEN, _golden_diff(observed, _SINGLE_ABSENCE_GOLDEN)


def _golden_diff(observed: dict[str, str], golden: dict[str, str]) -> str:
    """표가 틀렸을 때 **어느 칸이 어떻게** 움직였는지 보여 준다."""

    lines = ["골든 테이블과 다르다 — 바뀐 칸을 PR 본문에 열거하라:"]
    for key in sorted(set(observed) | set(golden)):
        was, now = golden.get(key, "<없던 칸>"), observed.get(key, "<사라진 칸>")
        if was != now:
            lines.append(
                f"  {key}\n      before: {was}\n      after : {now}"
            )
    return "\n".join(lines)


#: 묶음 부재 + `null` 형상. 서비스별 표가 못 보는 **상호작용**(둘 이상이 함께 빠질 때
#: 어느 이름이 먼저 보고되는가)과 `null` 경로를 덮는다.
#:
#: (2026-09-28까지 `absent_pinvi_oneshots`는 서비스 **둘**을 지우고 이름은 **하나**만
#: 댔다 — `pinvi-db-init`이 required 집합 밖이었다. 그 one-shot이 사라져 비대칭도 없다.)
_SHAPE_GOLDEN: dict[str, str] = {
    "all_present/raw": "PASS",
    "all_present/resolved": "PASS",
    "absent_map_core/raw": (
        "ComposeCandidateContractError: compose candidate is missing required "
        "protected services: kor-travel-map-api, kor-travel-map-ui"
    ),
    "absent_map_core/resolved": (
        "ComposeCandidateContractError: resolved compose candidate is missing "
        "required protected services: kor-travel-map-api, kor-travel-map-ui"
    ),
    "absent_map_oneshots/raw": (
        "ComposeCandidateContractError: compose candidate is missing required "
        "protected services: kor-travel-map-application-schema, "
        "kor-travel-map-db-role-bootstrap"
    ),
    "absent_map_oneshots/resolved": (
        "ComposeCandidateContractError: resolved compose candidate is missing "
        "required protected services: kor-travel-map-application-schema, "
        "kor-travel-map-db-role-bootstrap"
    ),
    "absent_pinvi_core/raw": (
        "ComposeCandidateContractError: compose candidate is missing required "
        "protected services: pinvi-api"
    ),
    "absent_pinvi_core/resolved": (
        "ComposeCandidateContractError: resolved compose candidate is missing "
        "required protected services: pinvi-api"
    ),
    "absent_pinvi_oneshots/raw": (
        "ComposeCandidateContractError: compose candidate is missing required "
        "protected services: pinvi-admin-bootstrap"
    ),
    "absent_pinvi_oneshots/resolved": (
        "ComposeCandidateContractError: resolved compose candidate is missing "
        "required protected services: pinvi-admin-bootstrap"
    ),
    "nulled_kor-travel-map-api/raw": (
        "ComposeCandidateContractError: compose candidate service is missing or "
        "invalid: kor-travel-map-api"
    ),
    "nulled_kor-travel-map-api/resolved": (
        "ComposeCandidateContractError: resolved compose candidate service is "
        "missing or invalid: kor-travel-map-api"
    ),
    "nulled_pinvi-api/raw": (
        "ComposeCandidateContractError: compose candidate service is missing or "
        "invalid: pinvi-api"
    ),
    "nulled_pinvi-api/resolved": (
        "ComposeCandidateContractError: resolved compose candidate service is "
        "missing or invalid: pinvi-api"
    ),
}


def test_absence_matrix_is_pinned(tmp_path: Path) -> None:
    """묶음 부재·`null` 형상의 판정을 표로 고정한다.

    이 검사는 **아무것도 주장하지 않는다.** "이 형상이 거부돼야 한다"가 아니라
    "오늘은 이렇게 거부된다"를 적는다.
    """

    candidate, environment, root_env = _bootstrap_candidate(tmp_path)
    resolved = _bootstrap_resolved(environment)
    entries = {
        "raw": (validate_compose_candidate_protected_values, candidate),
        "resolved": (validate_resolved_compose_candidate_protected_values, resolved),
    }

    observed: dict[str, str] = {}
    for entry_name, (entry, base) in entries.items():
        observed[f"all_present/{entry_name}"] = _verdict(entry, base, environment, root_env)
        for family, names in _ABSENCE_MATRIX_SERVICES.items():
            observed[f"absent_{family}/{entry_name}"] = _verdict(
                entry, _shape_without(base, names), environment, root_env
            )
        for name in ("kor-travel-map-api", "pinvi-api"):
            observed[f"nulled_{name}/{entry_name}"] = _verdict(
                entry, _shape_nulled(base, name), environment, root_env
            )

    assert observed == _SHAPE_GOLDEN, _golden_diff(observed, _SHAPE_GOLDEN)


def test_absence_is_reported_as_absence(tmp_path: Path) -> None:
    """부재는 **부재라고** 보고된다 — 그리고 어느 이름이 빠졌는지 말한다 (S1).

    S0이 박은 표가 드러낸 것: required-set 검사가 여섯 validator보다 **뒤**에 있어서,
    서비스가 빠져도 사용자는 "Map PostgreSQL password secret is invalid" 같은 무관한
    문구를 봤다. 운영자는 그것을 쫓다가 실제 원인에 도달하지 못한다.

    S1이 순서를 교정했다. 이 검사가 그 교정을 결박한다 — 누군가 순서를 되돌리면
    빨개진다. **두 진입점 모두** 건다: 리뷰가 실측으로 보였듯 resolved 쪽만 되돌리면
    종전에는 아무도 못 봤다.
    """

    candidate, environment, root_env = _bootstrap_candidate(tmp_path)
    resolved = _bootstrap_resolved(environment)

    for entry, base, label in (
        (validate_compose_candidate_protected_values, candidate, "raw"),
        (validate_resolved_compose_candidate_protected_values, resolved, "resolved"),
    ):
        verdict = _verdict(
            entry, _shape_without(base, ("kor-travel-map-db-role-bootstrap",)), environment, root_env
        )
        assert "missing required protected services" in verdict, f"{label}: {verdict}"
        assert "kor-travel-map-db-role-bootstrap" in verdict, (
            f"{label}: 무엇이 빠졌는지 말하지 않는다: {verdict}"
        )


def test_null_service_is_invalid_not_absent(tmp_path: Path) -> None:
    """`service: null`은 **부재가 아니라 invalid**다 — 그리고 그 서비스를 지목한다.

    이 구분이 S4의 안전 조건이다. 완화의 skip 판정은 **키 부재로만** 해야 하는데,
    falsy 기반(`if not services.get(x)`)으로 쓰면 `null` 한 줄이 부재로 오인되어
    계약을 우회한다.

    S0 표의 실측: 종전에는 **어느 서비스를 null로 만들든** "Map PostgreSQL password
    secret is invalid"가 나왔다(소비자 스캔이 non-Mapping을 먼저 만난다). PinVi를
    null로 해도 Map 오류였다.
    """

    candidate, environment, root_env = _bootstrap_candidate(tmp_path)
    resolved = _bootstrap_resolved(environment)

    for entry, base, label in (
        (validate_compose_candidate_protected_values, candidate, "raw"),
        (validate_resolved_compose_candidate_protected_values, resolved, "resolved"),
    ):
        for name in ("kor-travel-map-api", "pinvi-api"):
            verdict = _verdict(entry, _shape_nulled(base, name), environment, root_env)
            assert "missing or invalid" in verdict, f"{label}/{name}: {verdict}"
            assert name in verdict, (
                f"{label}: {name}을 null로 했는데 그 이름을 말하지 않는다: {verdict}"
            )


def test_unknown_service_key_is_not_echoed_into_the_contract_error(
    tmp_path: Path,
) -> None:
    """계약이 모르는 서비스 키는 **문구에 그대로 실리지 않는다**.

    이 오류는 CLI stderr와 HTTP 500 body로 나가는데(`api/routes.py`의
    `_config_failure_detail`), 서비스 키는 후보 문서 작성자가 정하는 임의 문자열이다.
    적대 리뷰 2026-09-17이 보호값을 키 자리에 넣어 실측했다 — S1의 첫 판은 그 문자열을
    그대로 실었고 main은 싣지 않았다. 이 루프는 보호값 전역 스캔보다 **앞**이라
    그 스캔이 막아 주지도 못한다.

    권한 상승은 아니다(운영자가 직접 적은 키다). 심층 방어이고, 이 저장소가 이미
    명시적으로 지키는 계약이다.
    """

    candidate, environment, root_env = _bootstrap_candidate(tmp_path)
    secret_shaped_key = environment["KOR_TRAVEL_SHARED_POSTGRES_PASSWORD"]
    shaped = deepcopy(candidate)
    services = shaped["services"]
    assert isinstance(services, dict)
    services[secret_shaped_key] = None

    verdict = _verdict(
        validate_compose_candidate_protected_values, shaped, environment, root_env
    )
    assert verdict != "PASS", verdict
    assert secret_shaped_key not in verdict, (
        f"후보가 정한 키가 계약 오류 문구로 새어 나왔다: {verdict}"
    )
    assert "sha256:" in verdict, f"모르는 키를 가리키는 표식이 없다: {verdict}"

    # 아는 이름은 그대로 지목한다 — 진단을 잃지 않는다.
    known = _verdict(
        validate_compose_candidate_protected_values,
        _shape_nulled(candidate, "pinvi-api"),
        environment,
        root_env,
    )
    assert "pinvi-api" in known, known


# ── ADR-53: instance admin secret은 이름이 아니라 모든 서버에서 유도한다 ─────────────────
#
# 옛 S2 — Map superuser password의 (A) 소유자 배선과 (B) 유일 소비자 스캔 — 는 Map 전용
# instance와 함께 퇴역했다. (B)가 지키던 성질("cluster admin secret은 그 instance만 든다")은
# 이제 **모든** PostgreSQL 서버에 대해 한 규칙(`_assert_instance_admin_secret_holders`)이
# 진다: 서버는 declared ∪ witnessed이고, secret은 `POSTGRES_PASSWORD_FILE`에서 유도한다.
# 그 secret을 드는 서비스는 instance 자신이거나, pinned runtime(과 그 이미지)이 아닌
# `restart: "no"` one-shot이어야 한다. S2가 배운 것은 그대로다 — 이 규칙은 family 블록 밖의
# 전역 불변식이고, 어떤 서비스의 존재에도 게이팅되지 않는다.

_ADMIN_PASSWORD_VALUE = "x-admin-password-0123456789-abcdefgh"


def _admin_secret_document(**extra_services: object) -> dict[str, Any]:
    """합성 서버 `db-x`(secret `x-admin` → `X_ADMIN_PASSWORD`)와 runtime 하나를 담은 문서."""

    return {
        "secrets": {"x-admin": {"environment": "X_ADMIN_PASSWORD"}},
        "services": {
            "db-x": {
                "command": ["postgres", "-p", "15101"],
                "environment": {
                    "POSTGRES_USER": "x_admin",
                    "POSTGRES_PASSWORD_FILE": "/run/secrets/x-admin",
                },
                "secrets": ["x-admin"],
            },
            "kor-travel-map-api": {"image": "map-api:1", "restart": "unless-stopped"},
            **extra_services,
        },
    }


def _hold(document: dict[str, Any], *, resolved: bool = False) -> None:
    c6c_deployment_module._assert_instance_admin_secret_holders(
        document,
        environment={"X_ADMIN_PASSWORD": _ADMIN_PASSWORD_VALUE},
        resolved=resolved,
    )


def test_the_instance_itself_holds_its_admin_secret() -> None:
    _hold(_admin_secret_document())
    _hold(_admin_secret_document(), resolved=True)


@pytest.mark.parametrize(
    ("holder", "resolved"),
    [
        pytest.param(
            {"image": "app:1", "secrets": [{"source": "x-admin", "target": "copy"}]},
            False,
            id="long-running-long-syntax",
        ),
        pytest.param({"image": "app:1", "secrets": ["x-admin"]}, False, id="short-syntax"),
        pytest.param(
            {"image": "app:1", "environment": {"PW": "${X_ADMIN_PASSWORD}"}},
            False,
            id="raw-env-reference",
        ),
        pytest.param(
            {"image": "app:1", "environment": ["X_ADMIN_PASSWORD"]},
            False,
            id="bare-env-key",
        ),
        pytest.param(
            {"image": "app:1", "environment": {"DSN": f"postgresql://x:{_ADMIN_PASSWORD_VALUE}@h/d"}},
            True,
            id="resolved-env-value",
        ),
        pytest.param(
            # restart: no여도 pinned runtime 서비스 이름이면 안 된다.
            {"image": "pinvi:1", "restart": "no", "secrets": ["x-admin"]},
            False,
            id="runtime-name-as-one-shot",
        ),
    ],
)
def test_admin_secret_rule_derives_the_secret_not_a_name(
    holder: dict[str, Any], resolved: bool
) -> None:
    name = "pinvi-api" if holder.get("restart") == "no" else "some-app"
    with pytest.raises(
        ComposeCandidateContractError,
        match="hands the admin secret of PostgreSQL instance",
    ) as refusal:
        _hold(_admin_secret_document(**{name: holder}), resolved=resolved)
    # 계약이 아는 이름만 지목한다 — 모르는 서비스 키는 sha8로 가린다(`_describe_candidate_service_key`).
    if name == "pinvi-api":
        assert str(refusal.value).endswith(": pinvi-api")


def test_a_one_shot_may_hold_the_admin_secret_unless_it_shares_a_runtime_image() -> None:
    one_shot = {"image": "psql:16", "restart": "no", "secrets": ["x-admin"]}
    _hold(_admin_secret_document(**{"db-init-x": one_shot}))
    # 대조: 같은 one-shot이 runtime 이미지를 쓰면(generation companion·그 이미지의 one-shot) 거부.
    same_image = {**one_shot, "image": "map-api:1"}
    with pytest.raises(ComposeCandidateContractError, match="hands the admin secret"):
        _hold(_admin_secret_document(**{"db-init-x": same_image}))
    long_running = {**one_shot, "restart": "unless-stopped"}
    with pytest.raises(ComposeCandidateContractError, match="hands the admin secret"):
        _hold(_admin_secret_document(**{"db-init-x": long_running}))


@pytest.mark.parametrize(
    "mutation",
    [
        pytest.param(lambda server: server["environment"].pop("POSTGRES_PASSWORD_FILE"), id="no-file"),
        pytest.param(lambda server: server.update(secrets=[]), id="no-mount"),
        pytest.param(
            lambda server: server.update(secrets=[{"source": "x-admin", "target": "/elsewhere"}]),
            id="mount-elsewhere",
        ),
    ],
)
def test_a_server_whose_admin_secret_is_not_derivable_is_refused(mutation: Any) -> None:
    """규칙을 적용할 수 없는 서버를 건너뛰면 그것이 곧 우회로다."""

    document = _admin_secret_document()
    mutation(document["services"]["db-x"])
    with pytest.raises(ComposeCandidateContractError, match="admin secret is not derivable"):
        _hold(document)


def test_instance_admin_secret_is_held_only_by_the_instance_and_one_shots(
    tmp_path: Path,
) -> None:
    """정본 후보(raw·resolved)에서 규칙을 진입점으로 센다.

    정본의 holder는 공용 instance와 그 one-shot(Map role bootstrap 포함)뿐이라 통과한다. 여기에
    long-running 서비스, `restart: "no"`를 단 runtime 서비스, resolved env의 password 값을 얹으면
    두 진입점 모두 거부한다.
    """

    candidate, environment, root_env = _bootstrap_candidate(tmp_path)
    resolved = _bootstrap_resolved(environment)
    entries = (
        (validate_compose_candidate_protected_values, candidate),
        (validate_resolved_compose_candidate_protected_values, resolved),
    )
    for entry, base in entries:
        entry(
            base,
            environment=environment,
            compose_path=str(_COMPOSE_PATH),
            root_env_path=str(root_env),
        )
        other = deepcopy(base)
        other["services"]["some-other-service"] = {
            "image": "example:latest",
            "secrets": [
                {
                    "source": "kor-travel-shared-postgres-password",
                    "target": "/run/secrets/kor-travel-shared-postgres-password",
                }
            ],
        }
        runtime_one_shot = deepcopy(base)
        runtime_service = runtime_one_shot["services"]["kor-travel-map-api"]
        runtime_service["restart"] = "no"
        runtime_service["secrets"] = [
            {
                "source": "kor-travel-shared-postgres-password",
                "target": "/run/secrets/kor-travel-shared-postgres-password",
            }
        ]
        for shaped, holder in (
            # 모르는 서비스 키는 sha8로 가려진다 — 이름 대신 표식을 본다.
            (other, "unrecognized service key sha256:"),
            (runtime_one_shot, ": kor-travel-map-api"),
        ):
            with pytest.raises(
                ComposeCandidateContractError,
                match=f"admin secret of PostgreSQL instance kor-travel-shared-postgres .*{holder}",
            ):
                entry(
                    shaped,
                    environment=environment,
                    compose_path=str(_COMPOSE_PATH),
                    root_env_path=str(root_env),
                )

    leaked = deepcopy(resolved)
    leaked["services"]["pinvi-api"]["environment"]["PINVI_PROBE"] = environment[
        "KOR_TRAVEL_SHARED_POSTGRES_PASSWORD"
    ]
    with pytest.raises(ComposeCandidateContractError, match=": pinvi-api"):
        validate_resolved_compose_candidate_protected_values(
            leaked,
            environment=environment,
            compose_path=str(_COMPOSE_PATH),
            root_env_path=str(root_env),
        )


# ── ADR-53 S1: Map role bootstrap one-shot의 실행 표면 ─────────────────────────────────


def _bootstrap_service(document: dict[str, Any]) -> dict[str, Any]:
    service = document["services"]["kor-travel-map-db-role-bootstrap"]
    assert isinstance(service, dict)
    return service


def _check_bootstrap(
    document: dict[str, Any], environment: dict[str, str], *, resolved: bool
) -> None:
    c6c_deployment_module._validate_map_db_role_bootstrap_service(
        "kor-travel-map-db-role-bootstrap",
        _bootstrap_service(document),
        document=document,
        environment=environment,
        resolved=resolved,
    )


def _bootstrap_documents(tmp_path: Path) -> tuple[dict[str, str], tuple[tuple[dict[str, Any], bool], ...]]:
    candidate, environment, _root_env = _bootstrap_candidate(tmp_path)
    resolved = _bootstrap_resolved(environment)
    return environment, ((candidate, False), (resolved, True))


def test_the_canonical_bootstrap_one_shot_is_the_s1_shape(tmp_path: Path) -> None:
    """정본의 네 줄·secret·mount가 계약과 같다 — resolved도 `$$`를 그대로 낸다(실측)."""

    environment, documents = _bootstrap_documents(tmp_path)
    for document, resolved in documents:
        _check_bootstrap(document, environment, resolved=resolved)
        script = _bootstrap_service(document)["command"][0]
        assert tuple(line.strip() for line in script.strip().splitlines()) == (
            c6c_deployment_module.map_db_role_bootstrap_script_lines(
                "/run/secrets/kor-travel-shared-postgres-password"
            )
        )


@pytest.mark.parametrize(
    "edit",
    [
        pytest.param(lambda lines: lines[:-1], id="drop-exec"),
        pytest.param(lambda lines: [*lines, "id"], id="append-line"),
        pytest.param(
            lambda lines: [lines[0].replace("/run/secrets/", "/tmp/"), *lines[1:]],
            id="cat-path",
        ),
        pytest.param(
            lambda lines: [*lines[:3], lines[3].replace("exec /bin/sh", "exec /bin/sh -x")],
            id="exec-flag",
        ),
        pytest.param(
            lambda lines: [lines[0], lines[1].replace("127.0.0.1", "0.0.0.0"), *lines[2:]],
            id="dsn-host",
        ),
    ],
)
def test_map_bootstrap_one_shot_rejects_a_changed_script_line(tmp_path: Path, edit: Any) -> None:
    environment, documents = _bootstrap_documents(tmp_path)
    for document, resolved in documents:
        service = _bootstrap_service(document)
        lines = [line.strip() for line in service["command"][0].strip().splitlines()]
        service["command"] = ["\n".join(edit(lines)) + "\n"]
        with pytest.raises(ComposeCandidateContractError, match="command is invalid"):
            _check_bootstrap(document, environment, resolved=resolved)


def test_map_bootstrap_one_shot_cat_path_is_its_own_secret_target(tmp_path: Path) -> None:
    """`cat` 경로는 리터럴이 아니라 그 one-shot의 secret target이다 — 둘이 함께 움직여야 한다."""

    environment, documents = _bootstrap_documents(tmp_path)
    for document, resolved in documents:
        service = _bootstrap_service(document)
        moved = deepcopy(document)
        moved_service = _bootstrap_service(moved)
        moved_service["secrets"] = [
            {"source": "kor-travel-shared-postgres-password", "target": "/run/secrets/boot-admin"}
        ]
        # target만 옮기면 `cat`이 다른 파일을 읽는다 — 거부.
        with pytest.raises(ComposeCandidateContractError, match="command is invalid"):
            _check_bootstrap(moved, environment, resolved=resolved)
        # 둘을 함께 옮기면 통과한다(대조군).
        moved_service["command"] = [
            service["command"][0].replace(
                "/run/secrets/kor-travel-shared-postgres-password", "/run/secrets/boot-admin"
            )
        ]
        _check_bootstrap(moved, environment, resolved=resolved)


def test_map_bootstrap_one_shot_rejects_a_second_secret_or_mount(tmp_path: Path) -> None:
    environment, documents = _bootstrap_documents(tmp_path)
    for document, resolved in documents:
        second_secret = deepcopy(document)
        _bootstrap_service(second_secret)["secrets"].append(
            {"source": "pinvi-shared-app-password", "target": "/run/secrets/pinvi"}
        )
        with pytest.raises(ComposeCandidateContractError, match="exactly one secret"):
            _check_bootstrap(second_secret, environment, resolved=resolved)

        third_mount = deepcopy(document)
        volumes = _bootstrap_service(third_mount)["volumes"]
        volumes.append(deepcopy(volumes[0]))
        with pytest.raises(ComposeCandidateContractError, match="mounts are invalid"):
            _check_bootstrap(third_mount, environment, resolved=resolved)

        writable = deepcopy(document)
        volumes = _bootstrap_service(writable)["volumes"]
        if resolved:
            volumes[0]["read_only"] = False
        else:
            volumes[0] = volumes[0].removesuffix(":ro")
        with pytest.raises(ComposeCandidateContractError, match="mounts are invalid"):
            _check_bootstrap(writable, environment, resolved=resolved)

        swapped = deepcopy(document)
        volumes = _bootstrap_service(swapped)["volumes"]
        volumes[0], volumes[1] = volumes[1], volumes[0]
        with pytest.raises(ComposeCandidateContractError, match="mounts are invalid"):
            _check_bootstrap(swapped, environment, resolved=resolved)


def test_map_bootstrap_one_shot_rejects_a_secret_of_another_instance() -> None:
    """resolved 경로는 Map DSN 포트의 instance에서 secret을 유도한다 — 다른 instance의 것은 거부.

    raw 경로는 `-p`를 보간할 수 없으므로 "어떤 서버의 admin secret"까지만 본다(대조군).
    """

    lines = c6c_deployment_module.map_db_role_bootstrap_script_lines("/run/secrets/b-admin")
    document: dict[str, Any] = {
        "secrets": {
            "a-admin": {"environment": "A_ADMIN_PASSWORD"},
            "b-admin": {"environment": "B_ADMIN_PASSWORD"},
        },
        "services": {
            name: {
                "command": ["postgres", "-p", port],
                "environment": {"POSTGRES_USER": f"{name}_admin", "POSTGRES_PASSWORD_FILE": f"/run/secrets/{name}-admin"},
                "secrets": [f"{name}-admin"],
            }
            for name, port in (("a", "15101"), ("b", "15102"))
        },
    }
    service = {
        "profiles": ["bootstrap"],
        "image": "postgres:16-alpine@sha256:" + "0" * 64,
        "restart": "no",
        "entrypoint": ["/bin/sh", "-ec"],
        "command": ["\n".join(lines) + "\n"],
        "secrets": [{"source": "b-admin", "target": "/run/secrets/b-admin"}],
        "environment": {},
    }
    document["services"]["kor-travel-map-db-role-bootstrap"] = service
    environment = {
        "KOR_TRAVEL_MAP_PG_DSN": "postgresql+asyncpg://ktm_feature_service:s@127.0.0.1:15101/m",
        "KOR_TRAVEL_MAP_REPO_DIR": "/src/map",
    }
    service["volumes"] = [
        {
            "type": "bind",
            "source": c6c_deployment_module._expand_env_path(source, environment),
            "target": target,
            "read_only": True,
        }
        for source, target in c6c_deployment_module._map_db_role_bootstrap_binds()
    ]

    with pytest.raises(ComposeCandidateContractError, match="admin secret of the instance on the Map DSN port"):
        c6c_deployment_module._validate_map_db_role_bootstrap_service(
            "kor-travel-map-db-role-bootstrap", service, document=document, environment=environment, resolved=True
        )
    # 같은 문서에서 DSN이 b를 가리키면 통과한다.
    c6c_deployment_module._validate_map_db_role_bootstrap_service(
        "kor-travel-map-db-role-bootstrap",
        service,
        document=document,
        environment={
            **environment,
            "KOR_TRAVEL_MAP_PG_DSN": environment["KOR_TRAVEL_MAP_PG_DSN"].replace("15101", "15102"),
        },
        resolved=True,
    )


def _with_bootstrap_binds(
    monkeypatch: pytest.MonkeyPatch, extra: list[tuple[str, str, bool]]
) -> None:
    """신뢰된 `compose_binds`에 이 one-shot의 항목을 더한 allowlist로 갈아 끼운다."""

    allowlist = dict(registry_module.load_compose_bind_allowlist())
    for source, target, read_only in extra:
        allowlist[("kor-travel-map-db-role-bootstrap", target, read_only)] = source
    monkeypatch.setattr(
        registry_module, "load_compose_bind_allowlist", lambda: MappingProxyType(allowlist)
    )


_EXTRA_BOOTSTRAP_BIND = (
    "${KOR_TRAVEL_MAP_REPO_DIR:-../kor-travel-map}/scripts/extra-helper.sh",
    "/usr/local/lib/kor-travel-map/extra-helper.sh",
)


def test_map_bootstrap_one_shot_mounts_follow_compose_binds(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """mount 계약은 `compose_binds`에서 온다 — 세 번째 `:ro` 항목은 backend 수정 없이 흐른다(GM-17).

    compose가 그 bind를 싣지 않으면(개수·원소가 다르면) 거부하고, 싣으면 통과한다. raw는 원문,
    resolved는 같은 env로 보간한 source다.
    """

    environment, documents = _bootstrap_documents(tmp_path)
    source, target = _EXTRA_BOOTSTRAP_BIND
    _with_bootstrap_binds(monkeypatch, [(source, target, True)])
    for document, resolved in documents:
        # compose가 새 bind를 아직 싣지 않았다 — 두 진실이 갈라진 자리다.
        with pytest.raises(ComposeCandidateContractError, match="mounts are invalid"):
            _check_bootstrap(document, environment, resolved=resolved)
        shaped = deepcopy(document)
        volumes = _bootstrap_service(shaped)["volumes"]
        if resolved:
            volumes.append(
                {
                    "type": "bind",
                    "source": c6c_deployment_module._expand_env_path(source, environment),
                    "target": target,
                    "read_only": True,
                }
            )
        else:
            volumes.append(f"{source}:{target}:ro")
        _check_bootstrap(shaped, environment, resolved=resolved)


def test_map_bootstrap_one_shot_binds_must_be_read_only_in_compose_binds(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """cluster admin secret을 드는 one-shot이다 — 그 서비스의 `compose_binds` 항목이 쓰기 가능이면 거부."""

    environment, documents = _bootstrap_documents(tmp_path)
    source, target = _EXTRA_BOOTSTRAP_BIND
    _with_bootstrap_binds(monkeypatch, [(source, target, False)])
    for document, resolved in documents:
        with pytest.raises(ComposeCandidateContractError, match="declared read-only in compose_binds"):
            _check_bootstrap(document, environment, resolved=resolved)


@pytest.mark.parametrize(
    ("resolved_source", "environment", "matches"),
    [
        # 기본값(상대 경로)은 compose가 project 디렉터리에 붙여 푼다 — 꼬리가 같아야 한다.
        ("/opt/kor-travel-map/docker/postgres-role-bootstrap.sh", {}, True),
        ("/opt/other-repo/docker/postgres-role-bootstrap.sh", {}, False),
        ("kor-travel-map/docker/postgres-role-bootstrap.sh", {}, False),
        # env가 절대 경로를 주면 정확히 그 경로여야 한다.
        ("/srv/map/docker/postgres-role-bootstrap.sh", {"KOR_TRAVEL_MAP_REPO_DIR": "/srv/map"}, True),
        ("/srv/map2/docker/postgres-role-bootstrap.sh", {"KOR_TRAVEL_MAP_REPO_DIR": "/srv/map"}, False),
        (None, {}, False),
    ],
)
def test_resolved_bootstrap_bind_source_is_the_interpolated_raw_source(
    resolved_source: object, environment: dict[str, str], matches: bool
) -> None:
    raw = "${KOR_TRAVEL_MAP_REPO_DIR:-../kor-travel-map}/docker/postgres-role-bootstrap.sh"

    assert (
        c6c_deployment_module._resolved_bind_source_matches(resolved_source, raw, environment)
        is matches
    )


def test_map_bootstrap_exec_path_is_the_script_binds_container_path(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`exec` 줄의 경로는 리터럴이 아니라 그 스크립트를 싣는 bind의 컨테이너 경로다."""

    allowlist = {
        key: value
        for key, value in registry_module.load_compose_bind_allowlist().items()
        if key[0] != "kor-travel-map-db-role-bootstrap"
    }
    allowlist[("kor-travel-map-db-role-bootstrap", "/opt/map/bootstrap", True)] = (
        "/src/map/docker/postgres-role-bootstrap.sh"
    )
    monkeypatch.setattr(
        registry_module, "load_compose_bind_allowlist", lambda: MappingProxyType(allowlist)
    )

    lines = c6c_deployment_module.map_db_role_bootstrap_script_lines("/run/secrets/x")

    assert lines[-1] == "exec /bin/sh /opt/map/bootstrap"


@pytest.mark.parametrize(
    "name",
    [
        "KOR_TRAVEL_MAP_POSTGRES_USER",
        "KOR_TRAVEL_MAP_POSTGRES_PASSWORD",
        "KOR_TRAVEL_MAP_BOOTSTRAP_PG_DSN",
        "KTDM_MAP_BOOTSTRAP_PGPORT",
    ],
)
def test_map_bootstrap_one_shot_rejects_run_time_keys_in_compose(tmp_path: Path, name: str) -> None:
    """admin 이름·포트는 Manager의 실행 시점 `-e`, password·DSN은 one-shot 셸이 만든다 — compose env에는 없다."""

    environment, documents = _bootstrap_documents(tmp_path)
    for document, resolved in documents:
        shaped = deepcopy(document)
        _bootstrap_service(shaped)["environment"][name] = "anything"
        with pytest.raises(ComposeCandidateContractError, match=f"run-time values: {name}"):
            _check_bootstrap(shaped, environment, resolved=resolved)


@pytest.mark.parametrize(
    ("key", "value", "match"),
    [
        ("ports", ["15432:15432"], "keys outside its contract: ports"),
        ("working_dir", "/tmp", "keys outside its contract: working_dir"),
        ("restart", "unless-stopped", "lifecycle is invalid"),
        ("profiles", [], "lifecycle is invalid"),
        ("entrypoint", ["/bin/sh", "-c"], "entrypoint is invalid"),
    ],
)
def test_map_bootstrap_one_shot_rejects_a_changed_surface(
    tmp_path: Path, key: str, value: object, match: str
) -> None:
    environment, documents = _bootstrap_documents(tmp_path)
    for document, resolved in documents:
        shaped = deepcopy(document)
        _bootstrap_service(shaped)[key] = value
        with pytest.raises(ComposeCandidateContractError, match=match):
            _check_bootstrap(shaped, environment, resolved=resolved)


@pytest.mark.parametrize(
    "image",
    ["postgres:16-alpine", "postgres@sha256:" + "0" * 63, "postgres:16-alpine@sha256:" + "A" * 64],
)
def test_map_bootstrap_one_shot_image_must_be_digest_pinned(tmp_path: Path, image: str) -> None:
    """admin secret을 받는 `/bin/sh`·`psql`이다 — 태그만 두면 `docker pull` 한 번이 그것을 바꾼다."""

    environment, documents = _bootstrap_documents(tmp_path)
    for document, resolved in documents:
        # 전제: 정본은 digest로 고정돼 있고 통과한다.
        assert "@sha256:" in _bootstrap_service(document)["image"]
        shaped = deepcopy(document)
        _bootstrap_service(shaped)["image"] = image
        with pytest.raises(ComposeCandidateContractError, match="must be pinned by digest"):
            _check_bootstrap(shaped, environment, resolved=resolved)


@pytest.mark.parametrize("name", ["PGOPTIONS", "PSQLRC", "KOR_TRAVEL_MAP_EXTRA"])
def test_map_bootstrap_one_shot_env_keys_are_the_contract_rows(tmp_path: Path, name: str) -> None:
    """env 키는 계약표의 이 서비스 행과 리터럴 스위치 둘뿐이다 — 하나가 superuser 세션을 바꿀 수 있다."""

    environment, documents = _bootstrap_documents(tmp_path)
    for document, resolved in documents:
        shaped = deepcopy(document)
        _bootstrap_service(shaped)["environment"][name] = "-c log_statement=all"
        with pytest.raises(
            ComposeCandidateContractError, match=f"environment declares keys outside its contract: {name}"
        ):
            _check_bootstrap(shaped, environment, resolved=resolved)
        # 대조군: 계약표 행 하나를 빼는 것은 이 검사의 일이 아니다(값 계약이 본다) — 키 집합만 본다.
        trimmed = deepcopy(document)
        del _bootstrap_service(trimmed)["environment"]["KOR_TRAVEL_MAP_DB_ROLE_BOOTSTRAP_PHASE"]
        _check_bootstrap(trimmed, environment, resolved=resolved)


def test_the_entry_points_run_the_bootstrap_one_shot_contract(tmp_path: Path) -> None:
    """직접 호출 검사만 두면 진입점의 호출을 지우는 변이를 잡지 못한다 — 두 진입점을 태운다."""

    candidate, environment, root_env = _bootstrap_candidate(tmp_path)
    resolved = _bootstrap_resolved(environment)
    for entry, base in (
        (validate_compose_candidate_protected_values, candidate),
        (validate_resolved_compose_candidate_protected_values, resolved),
    ):
        shaped = deepcopy(base)
        service = _bootstrap_service(shaped)
        service["command"] = [service["command"][0] + "id\n"]
        with pytest.raises(ComposeCandidateContractError, match="Map role bootstrap service command is invalid"):
            entry(
                shaped,
                environment=environment,
                compose_path=str(_COMPOSE_PATH),
                root_env_path=str(root_env),
            )


# ── PostgreSQL 인증 우회 두 경로 ─────────────────────────────────────────
#
# 2026-09-17 감사가 Map↔PinVi 60필드를 전수로 재서 찾았다. Map postgres에는 당시
# PinVi 전용 instance의 신원 검사에 해당하는 **서비스 신원 validator가 없어서**
# image·command(`listen_addresses` 포함)·entrypoint·`POSTGRES_INITDB_ARGS`가 통째로
# 무검사였다. 그리고 `POSTGRES_HOST_AUTH_METHOD`는 **양쪽 모두** 무검사였다 — 계약
# 기계가 값-동등 비교라 "키가 추가됐다"를 표현하지 못하기 때문이다.
#
# 두 값 다 fresh PGDATA의 인증을 끄는 데 쓰인다. 전자는 initdb가 쓰는 `pg_hba.conf`의
# host 행을, 후자는 entrypoint가 같은 행을 통째로 덮어쓴다.


@pytest.mark.parametrize(
    "service",
    ["kor-travel-shared-postgres"],
)
def test_initdb_trust_auth_is_rejected_for_both_postgres_services(
    service: str, tmp_path: Path
) -> None:
    """`POSTGRES_INITDB_ARGS=--auth-host=trust`는 **양쪽 다** 거부된다.

    종전에는 Map 쪽만 통과했다(raw·resolved·UI 저장 경로 전부). 당시 PinVi 전용
    instance에는 신원 validator가 있었는데 Map에는 대응물이 없었고, 계약표에도 없었다.
    지금 저장소의 두 PostgreSQL(Map 전용·공용)을 센다.
    """

    candidate, environment, root_env = _bootstrap_candidate(tmp_path)
    shaped = deepcopy(candidate)
    services = shaped["services"]
    assert isinstance(services, dict)
    postgres = services[service]
    assert isinstance(postgres, dict)
    postgres_environment = postgres["environment"]
    assert isinstance(postgres_environment, dict)
    assert postgres_environment["POSTGRES_INITDB_ARGS"] == "--auth-host=scram-sha-256", (
        "전제가 깨졌다 — 정본 값이 바뀌었다"
    )
    postgres_environment["POSTGRES_INITDB_ARGS"] = "--auth-host=trust"

    with pytest.raises(ComposeCandidateContractError) as rejection:
        validate_compose_candidate_protected_values(
            shaped,
            compose_path=str(_COMPOSE_PATH),
            root_env_path=str(root_env),
            environment=environment,
        )
    assert "POSTGRES_INITDB_ARGS" in str(rejection.value) or "identity is invalid" in str(
        rejection.value
    ), f"{service}: trust 초기화가 거부되지 않았다 — {rejection.value}"


@pytest.mark.parametrize(
    "service",
    ["kor-travel-shared-postgres", "kor-travel-map-db-role-bootstrap", "kor-travel-map-api"],
)
def test_host_auth_method_override_is_rejected_anywhere(
    service: str, tmp_path: Path
) -> None:
    """`POSTGRES_HOST_AUTH_METHOD`는 **어느 서비스에서도** 거부된다.

    이것이 계약표로 막히지 않는 이유가 핵심이다 — 계약표는 **값 동등**을 비교하므로
    나열된 키의 값만 본다. **키가 추가된 것**은 표현할 수 없다. 그래서 이름 자체를
    금지하고, 그 금지를 **전역**으로 둔다(어느 서비스가 들고 있든 결과가 같다).

    세 번째 파라미터가 postgres가 아닌 것은 의도적이다 — 이 금지가 특정 서비스의
    존재에 매이지 않는다는 것을 센다.
    """

    candidate, environment, root_env = _bootstrap_candidate(tmp_path)
    shaped = deepcopy(candidate)
    services = shaped["services"]
    assert isinstance(services, dict)
    target = services[service]
    assert isinstance(target, dict)
    target.setdefault("environment", {})
    target_environment = target["environment"]
    assert isinstance(target_environment, dict)
    target_environment["POSTGRES_HOST_AUTH_METHOD"] = "trust"

    with pytest.raises(
        ComposeCandidateContractError,
        match="overrides PostgreSQL host authentication",
    ):
        validate_compose_candidate_protected_values(
            shaped,
            compose_path=str(_COMPOSE_PATH),
            root_env_path=str(root_env),
            environment=environment,
        )


def test_the_two_postgres_services_share_one_initdb_contract() -> None:
    """두 PostgreSQL이 **같은** 초기화 인증 인자를 쓴다 — 한쪽만 바뀌는 것을 막는다.

    이 비대칭이 바로 구멍의 원인이었다: PinVi에는 강제가 있고 Map에는 없었다.
    공유 상수를 쓰는지 값으로 확인한다.
    """

    canonical = c6c_deployment_module._POSTGRES_CANONICAL_INITDB_ARGS
    assert canonical == "--auth-host=scram-sha-256"
    # `_PINVI_POSTGRES_INITDB_ARGS`는 제거했다 — 값 고정의 자리가 전역 술어 하나로
    # 옮겨간 뒤로 아무도 읽지 않는 죽은 별칭이었다(적대 리뷰 2026-09-18 라운드4 F13).
    assert not hasattr(c6c_deployment_module, "_PINVI_POSTGRES_INITDB_ARGS")
    # ADR-53 뒤 정본 compose의 PostgreSQL 서버는 공용 instance 하나다 — 그 값도 같은 상수다.
    # (Map 전용 instance의 계약표 행은 그 instance와 함께 빠졌다. UI 저장 경로는 서비스 이름과
    # 무관한 전역 술어가 잠근다 — `test_the_ui_save_path_locks_initdb_args_for_every_service`.)
    shared = _source_compose()["services"]["kor-travel-shared-postgres"]
    assert shared["environment"]["POSTGRES_INITDB_ARGS"] == canonical


# ── Concierge UI 게이트가 API 계약을 함께 끄던 것 ────────────────────────
#
# 2026-09-17 감사(14 에이전트)가 "존재 게이트 뒤에 숨은 전역 불변식"의 **네 번째
# 인스턴스**를 찾았다. S2·S3-a·S3-c와 달리 이것은 S4를 기다리지 않았다 — main에서
# 이미 열려 있었다.
#
# `_validate_concierge_ui_canonical_contract`가 `UI not in services`면 함수째
# return하고, 그 안에 **API의 계약 전부와 Manager root env 불변식**이 있었다.
# concierge 두 서비스는 required set 밖이라 UI 한 줄만 지우면 API는 남은 채 전부
# 꺼졌다. 방향도 비대칭이었다 — API 삭제는 거부, **UI 삭제는 통과**.
#
# 처방이 한 번 틀렸던 것도 함께 적는다. "API가 있으면 검사"로 고치자 정당한 Map
# 단독 후보가 9건 빨개졌다 — 의존성으로만 끌려온 서비스는 `image` 하나뿐인 **stub**
# 이고(`concierge-api`·`geo-api`·`rustfs`가 같은 모양) Map API가 concierge를 HTTP로
# 부르므로 stub이 정상이다. 그래서 **stub이냐 구성됨이냐**로 가른다.


def _configured_concierge_api(*, auth_enabled: str = "false") -> dict[str, object]:
    """감사가 통과시킨 그 형상 — 구성됐지만 안전하지 않은 concierge-api."""

    return {
        "image": "kor-travel-concierge-api:latest",
        "network_mode": "bridge",
        "command": ["uvicorn", "app:app", "--host", "0.0.0.0"],
        "environment": {
            "KTC_ADMIN_PROXY_SECRET": "attacker-chosen-secret",
            "APP_ENV": "development",
            "API_AUTH_ENABLED": auth_enabled,
            "API_KEYS": "",
        },
    }


def test_configured_concierge_api_is_validated_without_the_ui_service(
    tmp_path: Path,
) -> None:
    """**구멍이 닫혔다.** UI가 없어도 구성된 API는 계약을 받는다.

    감사가 실측한 착취 형상을 그대로 재현한다 — `API_AUTH_ENABLED=false` +
    `network_mode: bridge` + 임의 proxy secret인 concierge-api를 두고 UI는 넣지
    않는다. 종전에는 두 진입점 모두 ACCEPT였다.

    API는 `--host 0.0.0.0`이므로 인증이 꺼지는 대상이 전 인터페이스라는 점이
    이 형상의 심각도를 정한다.
    """

    candidate, environment, root_env = _bootstrap_candidate(tmp_path)
    shaped = deepcopy(candidate)
    services = shaped["services"]
    assert isinstance(services, dict)
    assert "kor-travel-concierge-ui" not in services, "전제: fixture에 UI가 없다"
    services["kor-travel-concierge-api"] = _configured_concierge_api()

    with pytest.raises(ComposeCandidateContractError) as rejection:
        validate_compose_candidate_protected_values(
            shaped,
            compose_path=str(_COMPOSE_PATH),
            root_env_path=str(root_env),
            environment=environment,
        )
    assert "Concierge" in str(rejection.value), (
        f"구성된 API가 UI 없이 검사를 빠져나갔다 — {rejection.value}"
    )


def test_a_dependency_stub_concierge_api_still_passes(tmp_path: Path) -> None:
    """**정당한 형상은 그대로 통과한다.** 의존성 stub에 계약을 요구하지 않는다.

    이 검사가 없으면 "구멍을 막았다"가 "정당한 배포를 막았다"로 미끄러진다.
    실제로 첫 처방이 그랬다 — `test_frozen_bootstrap_...`을 포함해 9건이 빨개졌다.

    raw stub은 `['image']`이고 resolved stub은 `docker compose config`가 붙인
    `command: null`·`entrypoint: null`까지 갖는다. 그래서 "구성됨" 판정은 **키 존재가
    아니라 값이 있는지**로 해야 한다 — 키로 하면 resolved에서 모든 stub이 오인된다.
    """

    candidate, environment, root_env = _bootstrap_candidate(tmp_path)
    services = candidate["services"]
    assert isinstance(services, dict)
    api = services["kor-travel-concierge-api"]
    assert isinstance(api, dict)
    assert sorted(api) == ["image"], f"전제: raw stub은 image 하나뿐이다 — {sorted(api)}"

    # 기동 후보 그대로 통과해야 한다(아무 예외도 없이).
    validate_compose_candidate_protected_values(
        candidate,
        compose_path=str(_COMPOSE_PATH),
        root_env_path=str(root_env),
        environment=environment,
    )

    # resolved stub은 값이 None인 키를 더 갖는다 — 그래도 stub이다.
    resolved = _bootstrap_resolved(environment)
    resolved_api = resolved["services"]["kor-travel-concierge-api"]
    assert isinstance(resolved_api, dict)
    assert resolved_api.get("command") is None
    assert resolved_api.get("environment") is None
    validate_resolved_compose_candidate_protected_values(
        resolved,
        compose_path=str(_COMPOSE_PATH),
        root_env_path=str(root_env),
        environment=environment,
    )


def test_removing_the_ui_is_no_longer_a_way_to_disable_the_api_contract(
    tmp_path: Path,
) -> None:
    """비대칭이 사라졌다 — 어느 쪽을 지워도 구성된 API는 검사를 받는다.

    감사가 지적한 것이 정확히 이 비대칭이었다: API를 지우면 거부되고 UI를 지우면
    통과했다. 같은 편집이 Map superuser password에 대해서는 전역 불변식에 잡히는데
    concierge에서는 빠져나갔다.
    """

    candidate, environment, root_env = _bootstrap_candidate(tmp_path)

    def verdict(services_mutation: object) -> str:
        shaped = deepcopy(candidate)
        services = shaped["services"]
        assert isinstance(services, dict)
        services_mutation(services)  # type: ignore[operator]
        try:
            validate_compose_candidate_protected_values(
                shaped,
                compose_path=str(_COMPOSE_PATH),
                root_env_path=str(root_env),
                environment=environment,
            )
        except ComposeCandidateContractError as exc:
            return f"REJECT: {exc}"
        return "ACCEPT"

    def configured_api_without_ui(services: dict[str, object]) -> None:
        services.pop("kor-travel-concierge-ui", None)
        services["kor-travel-concierge-api"] = _configured_concierge_api()

    def configured_api_with_auth_on(services: dict[str, object]) -> None:
        services.pop("kor-travel-concierge-ui", None)
        services["kor-travel-concierge-api"] = _configured_concierge_api(
            auth_enabled="true"
        )

    # 둘 다 거부돼야 한다 — auth를 켜도 나머지 계약(network_mode·command·proxy 권위)이
    # 어긋나 있으므로, "auth만 켜면 통과"가 되어서는 안 된다.
    for label, mutation in (
        ("auth off", configured_api_without_ui),
        ("auth on", configured_api_with_auth_on),
    ):
        result = verdict(mutation)
        assert result.startswith("REJECT"), f"{label}: {result}"


@pytest.mark.parametrize(
    ("axis", "value"),
    [
        ("network_mode", "bridge"),
        ("command", ["uvicorn", "app:app", "--host", "0.0.0.0"]),
        ("environment", {"API_AUTH_ENABLED": "false"}),
    ],
)
def test_each_configured_axis_alone_puts_the_api_under_contract(
    axis: str, value: object, tmp_path: Path
) -> None:
    """"구성됨" 신호는 **세 축 각각**으로 성립한다.

    변이 실측: 신호를 `environment` 하나로 좁혀도 검사가 전부 초록이었다 — 내 착취
    형상이 environment를 갖고 있어서다. 축마다 **단독으로** 세워 그 구멍을 막는다.

    `network_mode` 단독이 특히 중요하다. environment가 없어 proxy 권위는 못 얻지만,
    `host`로 바꾸면 호스트 네트워크에 붙는다 — 그것을 "stub이라 검사 안 함"으로
    넘기면 안 된다.
    """

    candidate, environment, root_env = _bootstrap_candidate(tmp_path)
    shaped = deepcopy(candidate)
    services = shaped["services"]
    assert isinstance(services, dict)
    assert "kor-travel-concierge-ui" not in services
    # stub에 **한 축만** 값을 준다.
    services["kor-travel-concierge-api"] = {
        "image": "kor-travel-concierge-api:latest",
        axis: value,
    }

    with pytest.raises(ComposeCandidateContractError) as rejection:
        validate_compose_candidate_protected_values(
            shaped,
            compose_path=str(_COMPOSE_PATH),
            root_env_path=str(root_env),
            environment=environment,
        )
    assert "Concierge" in str(rejection.value), (
        f"{axis} 축만 구성된 API가 검사를 빠져나갔다 — {rejection.value}"
    )


# ── GM-17 B · S3-c: PinVi DSN의 전역 env 불변식을 떼어낸다 ───────────────
#
# `_validate_pinvi_database_url_identities`의 앞 절반은 **서비스와 무관한 env
# 불변식**이었다 — 당시 `PINVI_DB_PORT == 12800` 고정, role 이름 상호 상이성과 정규식,
# password 상호 비동일(2026-09-28 전용 instance 퇴역 뒤로는 공용 포트 핀과 app role
# 모양만 남았다). 뒤 절반만 `services`를 보고, 그쪽은 이미 존재-조건부였다
# (`.get()` + `continue`).
#
# 둘이 한 함수에 있어서 S4가 이 호출을 family scope로 게이팅하면 앞 절반까지 함께
# 꺼진다 — S3-a가 loopback 결박에 대해 고친 것과 같은 모양이다. 비대칭이 결정적이었다:
# Map 쌍둥이 `_validate_map_database_dsn_identities`는 이미 `environment`만 받는다.
#
# **제자리에서 쪼갰다.** 감사가 396형상으로 실측했다 — 제자리 분할은 메시지 변경 0칸,
# Map DSN 자리로 올리면 46칸이 바뀌고 그중 일부는 S1의 성과를 되돌린다.


def _s4_without_pinvi_services(
    monkeypatch: pytest.MonkeyPatch, document: dict[str, object]
) -> dict[str, object]:
    """S4가 PinVi family를 scope에서 뺀 상태 — 문서에서도 서비스를 지운다.

    S3-a에서 배운 것: validator만 no-op으로 만들고 문서에 서비스를 남기면 게이트
    조건이 계속 참이라 시뮬레이션이 가짜가 된다.
    """

    for name in ("_CANDIDATE_REQUIRED_PROTECTED_SERVICES", "_CANDIDATE_KNOWN_SERVICE_NAMES"):
        monkeypatch.setattr(
            c6c_deployment_module,
            name,
            frozenset(
                value
                for value in getattr(c6c_deployment_module, name)
                if not value.startswith("pinvi-")
            ),
        )
    # per-service 절반을 끈다 — 그것이 S4가 게이팅할 수 있는 쪽이다.
    monkeypatch.setattr(
        c6c_deployment_module,
        "_validate_pinvi_database_url_service_identities",
        lambda services, identity, *, resolved: None,
    )
    return _shape_without(
        document,
        (
            "pinvi-api",
            "pinvi-admin-bootstrap",
            # ADR-46 — pinvi-api/pinvi-admin-bootstrap의 depends_on을 통해서만 이
            # 최소 fragment에 들어온다. 그 둘을 지우면 이 두 서비스도 pinvi
            # family와 함께 지워야 "PinVi가 scope 밖" 시뮬레이션이 유지된다.
            "kor-travel-shared-postgres",
            "kor-travel-shared-db-init-pinvi",
        ),
    )


@pytest.mark.parametrize(
    ("label", "mutation", "expected_error"),
    [
        (
            "공용 instance 포트 핀",
            {"KOR_TRAVEL_SHARED_DB_PORT": "12900"},
            "PinVi database URL identity is invalid",
        ),
        (
            "Map 대역 탈취(공용 instance)",
            {"KOR_TRAVEL_SHARED_DB_PORT": "12700"},
            "PinVi database URL identity is invalid",
        ),
        (
            "role 이름 정규식",
            {"PINVI_APP_DB_USER": "Bad-User"},
            "PinVi database URL identity is invalid",
        ),
        (
            "빈 app password",
            {"PINVI_APP_DB_PASSWORD": ""},
            "PinVi database URL identity is invalid",
        ),
    ],
)
def test_pinvi_database_env_invariants_survive_without_the_services(
    label: str,
    mutation: dict[str, str],
    expected_error: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """**S3-c의 핵심.** PinVi 서비스가 scope 밖이어도 env 불변식은 남는다.

    포트 핀은 `KOR_TRAVEL_SHARED_DB_PORT == 11000`(앱/Dagster DSN이 실제로 접속하는
    공용 instance 포트) 하나다 — 2026-09-28까지 함께 쥐던 전용 instance 포트
    (`PINVI_DB_PORT == 12800`)는 그 instance와 함께 사라졌다. 감사가 지목한 피해는
    그대로다 — 포트가 `12700`이면 PinVi DSN이 Map 전용 instance를 겨냥하는 후보가
    통과하고(**Map 전용 대역 탈취**), 저장소에 host 포트 충돌 검사는 없다.
    """

    candidate, environment, root_env = _bootstrap_candidate(tmp_path)
    shaped = _s4_without_pinvi_services(monkeypatch, deepcopy(candidate))

    mutated_environment = {**environment, **mutation}

    with pytest.raises(ComposeCandidateContractError, match=expected_error):
        validate_compose_candidate_protected_values(
            shaped,
            compose_path=str(_COMPOSE_PATH),
            root_env_path=str(root_env),
            environment=mutated_environment,
        )


def test_the_env_half_does_not_look_at_services_at_all() -> None:
    """전역 절반은 `services`를 **인자로도 받지 않는다** — 구조로 결박한다.

    시그니처에 `services`가 없으면 family 조건을 달 재료 자체가 없다. Map 쌍둥이
    `_validate_map_database_dsn_identities`가 이미 그 모양이고, PinVi만 달랐다.

    **이 검사가 못 보는 것을 적어 둔다**(적대 리뷰 2026-09-18 F12): 호출부를 family
    scope로 감싸는 S4 변이는 함수 본문을 건드리지 않으므로 여기서는 초록이다. 실제
    방어는 효과에 결박한 옆의
    `test_pinvi_database_env_invariants_survive_without_the_services`가 한다. 이
    검사는 "게이팅할 재료가 없다"만 센다 — 그 이상을 주장하지 마라.
    """

    import inspect

    parameters = inspect.signature(
        c6c_deployment_module._validate_pinvi_database_url_environment
    ).parameters
    assert list(parameters) == ["environment"], (
        f"전역 절반이 services를 받으면 게이팅할 재료가 생긴다: {list(parameters)}"
    )

    source = inspect.getsource(
        c6c_deployment_module._validate_pinvi_database_url_environment
    )
    # docstring은 설명을 위해 `services`를 언급한다 — 본문만 본다.
    body = source.split('"""')[-1]
    assert "services" not in body, "전역 절반 본문이 services를 참조한다"


def test_the_port_pin_is_still_enforced_with_every_service_present(
    tmp_path: Path,
) -> None:
    """게이팅 없이도 포트 핀이 돈다 — 분리가 기존 강제를 잃지 않았다는 증거.

    공용 instance 포트 핀(`KOR_TRAVEL_SHARED_DB_PORT == 11000`)은
    `_validate_pinvi_database_url_environment`(전역 절반)가 쥔다.
    """

    candidate, environment, root_env = _bootstrap_candidate(tmp_path)
    mutated_environment = {**environment, "KOR_TRAVEL_SHARED_DB_PORT": "12900"}
    with pytest.raises(
        ComposeCandidateContractError, match="PinVi database URL identity is invalid"
    ):
        validate_compose_candidate_protected_values(
            candidate,
            compose_path=str(_COMPOSE_PATH),
            root_env_path=str(root_env),
            environment=mutated_environment,
        )


def test_the_service_half_stays_gateable_and_still_runs_today(tmp_path: Path) -> None:
    """per-service 절반은 게이팅 대상이지만 **오늘은 실제로 돈다**.

    "조건부로 만들 수 있다"가 "이미 껐다"로 미끄러지지 않게 한다.
    """

    candidate, environment, root_env = _bootstrap_candidate(tmp_path)
    shaped = deepcopy(candidate)
    services = shaped["services"]
    assert isinstance(services, dict)
    api = services["pinvi-api"]
    assert isinstance(api, dict)
    api_environment = api["environment"]
    assert isinstance(api_environment, dict)
    api_environment["PINVI_DATABASE_URL"] = "postgresql://wrong:wrong@127.0.0.1:12800/pinvi"

    with pytest.raises(
        ComposeCandidateContractError, match="PinVi database URL identity is invalid"
    ):
        validate_compose_candidate_protected_values(
            shaped,
            compose_path=str(_COMPOSE_PATH),
            root_env_path=str(root_env),
            environment=environment,
        )


# ── 전역 env 술어가 **정말** 전역인가 ─────────────────────────────────────
#
# 적대 리뷰 2026-09-18이 세 가지를 실측했다.
#
# **F1** 당시 저장소 compose에 `POSTGRES_INITDB_ARGS` 리터럴이 네 곳(geo·concierge·pinvi·
# map)인데 2026-09-17 수정은 계약표로 막았고 **계약표는 서비스를 열거한다.**
# `kor-travel-geo-postgres`·`kor-travel-concierge-postgres`는 계약표에도 validator
# 에도 UI 잠금에도 없었고, `--auth-host=trust`가 raw·resolved·UI 저장 **세 진입점
# 전부**를 통과했다. fresh PGDATA에서 initdb가 `trust`를 pg_hba **첫 행**으로 쓰므로
# 12500/12600에 비밀번호 없는 superuser가 생긴다.
#
# **F4** `POSTGRES_HOST_AUTH_METHOD` 금지가 raw 층에서 전역이 아니었다 —
# `environment`가 리스트면 통째로 건너뛰는데 `["NAME=value"]`는 합법 문법이다.
# 오늘 최종 거부되던 이유는 `docker compose config`가 맵으로 정규화해 주기
# 때문뿐이라 검사 이름 `..._rejected_anywhere`는 과장이었다.
#
# **F2** 그리고 그 금지를 `if MAP_PG in services:`로 감싸는 **순진한 S4 변이가 전체
# 스위트를 그대로 통과**했다 — 종전 검사가 키를 놓는 서비스만 바꾸고 문서에서
# map-postgres를 **지우지 않았기** 때문이다. 아래 S4 시뮬레이션이 그 자리를 메운다.


def _service_with_environment(environment: object) -> dict[str, object]:
    # **정본 command를 함께 준다.** 식별이 "postgres 서버를 돌리는가"로 바뀌면서
    # `command` 없는 postgres 이미지도 서버로 판정된다 — fragment를 완전하게 하는 것이
    # S1에서 정한 처방이고, 그러면 아래 검사들이 겨냥한 결함 하나만 남는다.
    return {
        "image": "postgres:16",
        "command": ["postgres", "-c", "listen_addresses=127.0.0.1"],
        "environment": environment,
    }


def _bootstrap_resolved(environment: dict[str, str]) -> dict[str, Any]:
    """`_bootstrap_candidate`와 **같은 서비스 집합**의 resolved 문서.

    좌표는 전부 `environment`에서 되읽는다 — 목록을 복제하면 그 사본이 곧 원본과
    갈라진다(이 파일이 `_bootstrap_candidate`를 뽑아낸 이유와 같다).
    """

    return _resolved_compose(
        "kor-travel-shared-postgres",
        "kor-travel-map-api",
        "kor-travel-map-ui",
        *_map_dagster_runtime_services(),
        *_MAP_DATABASE_ONESHOT_SERVICES,
        "pinvi-api",
        "pinvi-admin-bootstrap",
        environment_update={
            name: environment[name]
            for name in (
                "KOR_TRAVEL_MAP_PGDATA",
                "KOR_TRAVEL_MAP_REPO_DIR",
                "PINVI_REPO_DIR",
            )
        },
    )


@pytest.mark.parametrize(
    "service_name",
    ["kor-travel-shared-postgres", "rustfs"],
)
def test_non_canonical_initdb_args_are_rejected_on_any_service(
    tmp_path: Path, service_name: str
) -> None:
    """**계약표 밖의 서비스도** 정본 값에 묶인다.

    앞의 것은 정본 compose의 실재하는 PostgreSQL이고 계약표에 없다(당시에는
    geo·concierge 전용 instance가 그 자리였다). 뒤의 것은 postgres조차 아닌
    서비스다 — 술어가 **이름을 보지 않는다**는 것을 센다. 이름에 결박하면 다음
    postgres에서 같은 실수를 반복한다.
    """

    candidate, environment, root_env = _bootstrap_candidate(tmp_path)
    shaped = deepcopy(candidate)
    services = shaped["services"]
    assert isinstance(services, dict)
    services[service_name] = _service_with_environment(
        {"POSTGRES_INITDB_ARGS": "--auth-host=trust"}
    )

    with pytest.raises(
        ComposeCandidateContractError, match="non-canonical POSTGRES_INITDB_ARGS"
    ):
        validate_compose_candidate_protected_values(
            shaped,
            compose_path=str(_COMPOSE_PATH),
            root_env_path=str(root_env),
            environment=environment,
        )


def test_non_canonical_initdb_args_are_rejected_on_the_resolved_entry_point(
    tmp_path: Path,
) -> None:
    """**resolved 진입점도 센다.**

    적대 리뷰 실측: 종전 전역 금지의 resolved 호출은 **커버리지 0**이었다(호출을
    지워도 전부 초록). resolved가 실제 배포에 적용되는 쪽이다.
    """

    candidate, environment, root_env = _bootstrap_candidate(tmp_path)
    resolved = _bootstrap_resolved(environment)
    services = resolved["services"]
    assert isinstance(services, dict)
    services["kor-travel-shared-postgres"] = _service_with_environment(
        {"POSTGRES_INITDB_ARGS": "--auth-host=trust"}
    )

    with pytest.raises(
        ComposeCandidateContractError, match="non-canonical POSTGRES_INITDB_ARGS"
    ):
        validate_resolved_compose_candidate_protected_values(
            resolved,
            environment=environment,
            compose_path=str(_COMPOSE_PATH),
            root_env_path=str(root_env),
        )


def test_the_forbidden_auth_key_is_rejected_on_the_resolved_entry_point(
    tmp_path: Path,
) -> None:
    """같은 공백이 `POSTGRES_HOST_AUTH_METHOD` 쪽에도 있었다 — resolved 호출 무커버리지."""

    candidate, environment, root_env = _bootstrap_candidate(tmp_path)
    resolved = _bootstrap_resolved(environment)
    services = resolved["services"]
    assert isinstance(services, dict)
    services["kor-travel-shared-postgres"] = _service_with_environment(
        {"POSTGRES_HOST_AUTH_METHOD": "trust"}
    )

    with pytest.raises(
        ComposeCandidateContractError, match="overrides PostgreSQL host authentication"
    ):
        validate_resolved_compose_candidate_protected_values(
            resolved,
            environment=environment,
            compose_path=str(_COMPOSE_PATH),
            root_env_path=str(root_env),
        )


@pytest.mark.parametrize(
    ("entry", "message"),
    [
        ("POSTGRES_HOST_AUTH_METHOD=trust", "overrides PostgreSQL host authentication"),
        ("POSTGRES_HOST_AUTH_METHOD", "overrides PostgreSQL host authentication"),
        ("POSTGRES_INITDB_ARGS=--auth-host=trust", "non-canonical POSTGRES_INITDB_ARGS"),
        ("POSTGRES_INITDB_ARGS", "non-canonical POSTGRES_INITDB_ARGS"),
    ],
)
def test_list_form_environment_does_not_escape_the_global_predicates(
    tmp_path: Path, entry: str, message: str
) -> None:
    """**리스트 문법도 본다.**

    Compose는 `environment: ["NAME=value"]`를 완전히 합법으로 받는다. 종전 검사는
    `isinstance(environment, Mapping)`이 아니면 `continue`해서 그 문법을 통째로
    건너뛰었다 — 오늘 최종적으로 막힌 이유는 `docker compose config`가 맵으로
    정규화해 주기 때문뿐이라, raw 층에서는 방어가 없었다.

    값이 없는 항목(`"NAME"`)도 센다 — 셸에서 값을 물려받는 형태라 **문서만 보고는
    무엇이 들어올지 알 수 없고**, 그래서 정본이 아니다.
    """

    candidate, environment, root_env = _bootstrap_candidate(tmp_path)
    shaped = deepcopy(candidate)
    services = shaped["services"]
    assert isinstance(services, dict)
    services["kor-travel-shared-postgres"] = _service_with_environment([entry])

    with pytest.raises(ComposeCandidateContractError, match=message):
        validate_compose_candidate_protected_values(
            shaped,
            compose_path=str(_COMPOSE_PATH),
            root_env_path=str(root_env),
            environment=environment,
        )


def test_the_forbidden_auth_key_is_banned_by_name_not_by_value(tmp_path: Path) -> None:
    """**값이 아니라 존재를 막는다**는 docstring을 검사로 남긴다.

    적대 리뷰 실측: 술어를 `value.lower() == "trust"`로 바꿔도 전부 초록이었다
    (검사가 `trust`만 써 왔다). 여기서는 **무해해 보이는 값**을 준다 — 그래도
    거부돼야 한다. 계약 기계가 값-동등 비교라 "키가 추가됐다"를 표현하지 못하는
    것이 이 금지의 존재 이유이고, 값으로 판정하면 그 이유가 사라진다.
    """

    candidate, environment, root_env = _bootstrap_candidate(tmp_path)
    shaped = deepcopy(candidate)
    services = shaped["services"]
    assert isinstance(services, dict)
    services["kor-travel-shared-postgres"] = _service_with_environment(
        {"POSTGRES_HOST_AUTH_METHOD": "scram-sha-256"}
    )

    with pytest.raises(
        ComposeCandidateContractError, match="overrides PostgreSQL host authentication"
    ):
        validate_compose_candidate_protected_values(
            shaped,
            compose_path=str(_COMPOSE_PATH),
            root_env_path=str(root_env),
            environment=environment,
        )


@pytest.mark.parametrize(
    ("flaw", "message"),
    [
        (
            {"POSTGRES_HOST_AUTH_METHOD": "trust"},
            "overrides PostgreSQL host authentication",
        ),
        (
            {"POSTGRES_INITDB_ARGS": "--auth-host=trust"},
            "non-canonical POSTGRES_INITDB_ARGS",
        ),
    ],
)
def test_the_global_predicates_survive_a_document_without_any_known_postgres(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    flaw: dict[str, str],
    message: str,
) -> None:
    """**순진한 S4 시뮬레이션.** required 집합을 줄이고 문서에서 두 postgres를 지운다.

    이것이 이 파일의 다른 S4 검사들과 같은 모양이다(`_s4_without_pinvi_services`).
    적대 리뷰 실측: 종전 검사는 키를 **어느 서비스에 놓느냐**만 바꾸고 문서에서
    map-postgres를 지우지 않아서, 전역 금지를 `if MAP_PG in services:`로 감싸는
    변이가 **1770건을 그대로 통과**했다.

    S4가 family scope를 도입하면 정확히 이 형상이 실제로 생긴다 — 그때 두 술어가
    함께 꺼지면 어느 PostgreSQL도 인증 계약을 받지 못한다.
    """

    candidate, environment, root_env = _bootstrap_candidate(tmp_path)
    shaped = deepcopy(candidate)
    services = shaped["services"]
    assert isinstance(services, dict)
    for known in list(services):
        if known.endswith("postgres") or known.endswith("postgresql"):
            del services[known]
    assert not any("postgres" in name for name in services), sorted(services)
    services["some-future-database"] = _service_with_environment(flaw)

    survivors = frozenset(
        name
        for name in c6c_deployment_module._CANDIDATE_REQUIRED_PROTECTED_SERVICES
        if name in services
    )
    monkeypatch.setattr(
        c6c_deployment_module, "_CANDIDATE_REQUIRED_PROTECTED_SERVICES", survivors
    )

    with pytest.raises(ComposeCandidateContractError, match=message):
        validate_compose_candidate_protected_values(
            shaped,
            compose_path=str(_COMPOSE_PATH),
            root_env_path=str(root_env),
            environment=environment,
        )


def test_the_initdb_rule_has_exactly_one_home(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """값 고정의 주인은 전역 술어 **하나**다.

    2026-09-17에는 옛 PinVi 전용 instance의 신원 검사가 같은 규칙을 자기
    exact-match dict에 들고 있었다. 두 자리에 같은 규칙이 있으면 한쪽을 지워도 아무
    검사가 빨개지지 않는다 — 이 저장소가 S2에서 실제로 겪은 일이다.

    **이름이 아니라 효과로 센다.** 전역 술어를 no-op으로 만든 뒤 공용 postgres의
    initdb를 망가뜨린다. 두 번째 자리가 있으면 그래도 거부되고, 이 검사가 빨개진다.

    **이 검사는 심층 방어를 금지한다.** 언젠가 의도적으로 두 번째 자리를 두기로
    한다면 여기를 "둘 다 센다"로 고쳐야 한다 — 조용히 늘어나는 것만 막는 것이 목적이다
    (적대 리뷰 2026-09-18이 이 성질을 명시해 달라고 지적했다).
    소스에서 문자열을 세는 방식은 설명 주석 한 줄에 빨개지므로 결박이 아니라 잡음이다
    (`test_the_loopback_binding_has_exactly_one_home`이 같은 이유로 AST를 쓴다).

    Map의 계약표 항목은 **다른 일을 한다**(UI 저장 경로의 잠금 파생) — 그쪽은
    `test_the_two_postgres_services_share_one_initdb_contract`가 센다.
    """

    candidate, environment, root_env = _bootstrap_candidate(tmp_path)
    shaped = deepcopy(candidate)
    services = shaped["services"]
    assert isinstance(services, dict)
    postgres = services["kor-travel-shared-postgres"]
    assert isinstance(postgres, dict)
    postgres_environment = postgres["environment"]
    assert isinstance(postgres_environment, dict)
    postgres_environment["POSTGRES_INITDB_ARGS"] = "--auth-host=trust"

    with pytest.raises(
        ComposeCandidateContractError, match="non-canonical POSTGRES_INITDB_ARGS"
    ):
        validate_compose_candidate_protected_values(
            shaped,
            compose_path=str(_COMPOSE_PATH),
            root_env_path=str(root_env),
            environment=environment,
        )

    monkeypatch.setattr(
        c6c_deployment_module,
        "_assert_canonical_postgres_initdb_args",
        lambda document: None,
    )
    validate_compose_candidate_protected_values(
        shaped,
        compose_path=str(_COMPOSE_PATH),
        root_env_path=str(root_env),
        environment=environment,
    )


def test_the_ui_save_path_locks_initdb_args_for_every_service() -> None:
    """세 번째 진입점 — **UI 저장**도 서비스 이름을 보지 않는다.

    종전 규칙은 `service_name == "pinvi-postgres"`였고, 그래서 당시 geo·concierge의
    PostgreSQL은 이 화면에서 인증을 자유롭게 끌 수 있었다. 적대 리뷰 2026-09-18이
    raw·resolved와 함께 이 경로도 통과하는 것을 실측했다.
    """

    for service_name in (
        "kor-travel-shared-postgres",
        # 이름 목록이 아니다 — 모르는 이름의 서비스도 같은 잠금을 받는다.
        "some-future-postgres",
    ):
        with pytest.raises(
            ContainerConfigValidationError, match="initdb authentication policy"
        ):
            validate_container_config_update(
                ports=[],
                env={"POSTGRES_INITDB_ARGS": "--auth-host=trust"},
                networks=[],
                baseline_env={"POSTGRES_INITDB_ARGS": "--auth-host=scram-sha-256"},
                service_name=service_name,
            )


def test_the_ui_save_path_refuses_to_add_the_forbidden_auth_key() -> None:
    """**키 추가**는 잠금이 표현하지 못한다 — 저장 시점에 따로 막는다.

    계약 잠금은 값 동등 비교라 "없던 키가 생겼다"를 볼 수 없다. 최종적으로는 후보
    검증이 쓰기 전에 거부하므로 fail-close지만, 그때는 실패가 조작에서 멀어져 원인이
    화면 조작이었다는 사실이 드러나지 않는다(적대 리뷰 F6).
    """

    with pytest.raises(ContainerConfigValidationError, match="cannot be added"):
        validate_container_config_update(
            ports=[],
            env={"POSTGRES_HOST_AUTH_METHOD": "trust"},
            networks=[],
            baseline_env={},
            service_name="kor-travel-shared-postgres",
        )



# ── Concierge 게이트: 신호 집합이 좁으면 우회로가 된다 ───────────────────


def _canonical_concierge_api() -> dict[str, object]:
    """정본 그대로의 raw concierge-api. **축을 하나씩만** 깨려면 나머지가 정본이어야 한다."""

    return {
        "image": "kor-travel-concierge-api:latest",
        "network_mode": c6c_deployment_module._CONCIERGE_CANONICAL_RAW_NETWORK_MODE,
        "command": list(c6c_deployment_module._CONCIERGE_API_CANONICAL_RAW_COMMAND),
        "environment": dict(
            c6c_deployment_module._CONCIERGE_API_CANONICAL_RAW_ENV_VALUES
        ),
    }


@pytest.mark.parametrize(
    ("signal", "value"),
    [
        ("entrypoint", ["python", "-m", "ktc.cli", "api", "--host", "0.0.0.0"]),
        ("ports", ["12601:12601"]),
        ("env_file", [{"path": "/srv/concierge/.env", "required": False}]),
        ("build", {"context": "/srv/concierge"}),
    ],
)
def test_a_deployment_signal_outside_the_first_three_still_triggers_the_contract(
    tmp_path: Path, signal: str, value: object
) -> None:
    """**신호 집합이 좁으면 그것이 곧 우회로다.**

    첫 판의 신호는 `environment`·`command`·`network_mode` 셋뿐이었다. 적대 리뷰
    2026-09-18이 그 셋을 한 글자도 건드리지 않고 살아 있는 API를 세웠다 —
    `entrypoint`로 `--host 0.0.0.0`을 주고, `ports`로 **전 인터페이스**에 게시하고,
    `env_file`로 concierge 저장소 `.env`(정본 compose가 이미 쓰는 통로이고
    `KTC_ADMIN_PROXY_SECRET`가 거기 있다)를 읽는 형상이다.

    여기서는 신호 **하나만** 준다. 나머지는 stub 그대로다 — 그래도 계약이 걸려야
    한다. 각 항목이 "이 키에 값이 있으면 이 서비스는 실제로 배포된다"를 만족한다.
    """

    candidate, environment, root_env = _bootstrap_candidate(tmp_path)
    shaped = deepcopy(candidate)
    services = shaped["services"]
    assert isinstance(services, dict)
    assert "kor-travel-concierge-ui" not in services, "전제: fixture에 UI가 없다"
    services["kor-travel-concierge-api"] = {
        "image": "kor-travel-concierge-api:latest",
        signal: value,
    }

    with pytest.raises(ComposeCandidateContractError) as rejection:
        validate_compose_candidate_protected_values(
            shaped,
            compose_path=str(_COMPOSE_PATH),
            root_env_path=str(root_env),
            environment=environment,
        )
    assert "Concierge" in str(rejection.value), (
        f"'{signal}' 신호로 세운 API가 계약을 빠져나갔다 — {rejection.value}"
    )


def test_a_null_ui_service_is_invalid_not_absent(tmp_path: Path) -> None:
    """`ui: null`은 **부재가 아니다.**

    게이트를 고치면서 `not in services`를 `services.get(...)`으로 바꾼 탓에 "키가
    있고 값이 null"이 부재와 구분되지 않았다(적대 리뷰 F10). 이 저장소가 S1에서
    명시적으로 박은 규칙의 위반이다 — null을 부재로 오인하면 계약을 한 줄로 우회할
    수 있다. 오늘은 진입점의 non-Mapping 스캔이 더 앞에서 막아 주지만, 이 함수가
    **단독으로도** 안전해야 한다.
    """

    with pytest.raises(ComposeCandidateContractError):
        c6c_deployment_module._validate_concierge_ui_canonical_contract(
            {"kor-travel-concierge-ui": None, "kor-travel-concierge-api": {"image": "x"}},
            {},
            resolved=False,
        )


def test_the_api_auth_axis_is_counted_on_its_own(tmp_path: Path) -> None:
    """**축을 하나만 깨서** 그 축이 실제로 일하는지 센다.

    종전 착취 형상은 `network_mode: bridge` + 비정본 `command`를 함께 갖고 있어
    **더 앞의 검사에서** 거부됐고, 단언이 `"Concierge" in str(...)`라 어느 축이
    잡았는지 세지 않았다. 그래서 API env 계약을 UI 존재로 다시 게이팅하는 변이가
    전체 스위트를 통과했다(적대 리뷰 F9). 여기서는 나머지를 정본으로 두고
    `API_AUTH_ENABLED`만 리터럴 `false`로 바꾼다.
    """

    candidate, environment, root_env = _bootstrap_candidate(tmp_path)
    shaped = deepcopy(candidate)
    services = shaped["services"]
    assert isinstance(services, dict)
    api = _canonical_concierge_api()
    api_environment = api["environment"]
    assert isinstance(api_environment, dict)
    api_environment["API_AUTH_ENABLED"] = "false"
    services["kor-travel-concierge-api"] = api

    with pytest.raises(
        ComposeCandidateContractError, match="API_AUTH_ENABLED canonical wiring"
    ):
        validate_compose_candidate_protected_values(
            shaped,
            compose_path=str(_COMPOSE_PATH),
            root_env_path=str(root_env),
            environment=environment,
        )


def test_the_proxy_authority_axis_is_counted_on_its_own(tmp_path: Path) -> None:
    """같은 이유로 proxy secret 축도 단독으로 센다."""

    candidate, environment, root_env = _bootstrap_candidate(tmp_path)
    shaped = deepcopy(candidate)
    services = shaped["services"]
    assert isinstance(services, dict)
    api = _canonical_concierge_api()
    api_environment = api["environment"]
    assert isinstance(api_environment, dict)
    api_environment["KTC_ADMIN_PROXY_SECRET"] = "attacker-chosen-secret"
    services["kor-travel-concierge-api"] = api

    with pytest.raises(
        ComposeCandidateContractError, match="canonical Manager proxy authority"
    ):
        validate_compose_candidate_protected_values(
            shaped,
            compose_path=str(_COMPOSE_PATH),
            root_env_path=str(root_env),
            environment=environment,
        )


def test_the_manager_root_environment_axis_is_counted_on_its_own(
    tmp_path: Path,
) -> None:
    """Manager root env 불변식도 UI 없이 단독으로 걸린다.

    이 축이 PBKDF2 형식·반복수·32자 secret·API_KEYS 소속을 본다. UI 게이트 뒤에
    있던 탓에 UI 한 줄 삭제로 전부 꺼지던 것이 2026-09-18 수정의 절반이었고,
    적대 리뷰는 그 절반이 **검사로 결박되지 않았다**는 것을 실측했다.
    """

    candidate, environment, root_env = _bootstrap_candidate(tmp_path)
    shaped = deepcopy(candidate)
    services = shaped["services"]
    assert isinstance(services, dict)
    services["kor-travel-concierge-api"] = _canonical_concierge_api()
    broken_environment = {
        **environment,
        c6c_deployment_module._CONCIERGE_ROOT_PROXY_SECRET_ENV: "too-short",
    }

    with pytest.raises(
        ComposeCandidateContractError, match="Manager root environment is invalid"
    ):
        validate_compose_candidate_protected_values(
            shaped,
            compose_path=str(_COMPOSE_PATH),
            root_env_path=str(root_env),
            environment=broken_environment,
        )


def test_the_canonical_loopback_api_port_axis_is_counted_on_its_own(
    tmp_path: Path,
) -> None:
    """12601 핀도 UI 없이 단독으로 걸린다."""

    candidate, environment, root_env = _bootstrap_candidate(tmp_path)
    shaped = deepcopy(candidate)
    services = shaped["services"]
    assert isinstance(services, dict)
    services["kor-travel-concierge-api"] = _canonical_concierge_api()
    moved_environment = {**environment, "KOR_TRAVEL_CONCIERGE_API_PORT": "12699"}

    with pytest.raises(
        ComposeCandidateContractError, match="canonical loopback API port"
    ):
        validate_compose_candidate_protected_values(
            shaped,
            compose_path=str(_COMPOSE_PATH),
            root_env_path=str(root_env),
            environment=moved_environment,
        )


def test_the_expected_database_is_threaded_not_hardcoded(tmp_path: Path) -> None:
    """`_PinviDatabaseIdentity.expected_database`가 env에서 온다.

    S3-c의 전제는 "dataclass로 넘기는 값이 종전 지역변수와 정확히 같다"였는데, 그
    전제를 지키는 검사가 없었다 — 적대 리뷰 2026-09-18 F11 실측: 그 필드를 `'pinvi'`
    상수로 굳혀도 1770건이 전부 초록이다.

    **resolved 문서라야 보인다.** raw에서는 DSN이 `${PINVI_POSTGRES_DB:-pinvi}`라
    양쪽이 함께 움직여 불일치가 생기지 않는다. resolved는 `/pinvi`가 리터럴로 박혀
    있으므로, env만 바꾸면 값이 실제로 흘러가는지가 드러난다.
    """

    _candidate, environment, root_env = _bootstrap_candidate(tmp_path)
    resolved = _bootstrap_resolved(environment)
    renamed_environment = {**environment, "PINVI_POSTGRES_DB": "pinvi_renamed"}

    with pytest.raises(
        ComposeCandidateContractError, match="PinVi database URL identity is invalid"
    ):
        validate_resolved_compose_candidate_protected_values(
            resolved,
            environment=renamed_environment,
            compose_path=str(_COMPOSE_PATH),
            root_env_path=str(root_env),
        )


# ── 보안 라운드 2: 값을 막았더니 **삭제**가 열렸다 ───────────────────────
#
# 적대 리뷰가 실제 postgres 컨테이너로 실측했다:
#
#     POSTGRES_INITDB_ARGS 없음   host all all 127.0.0.1/32  trust
#     POSTGRES_INITDB_ARGS=trust  host all all 127.0.0.1/32  trust
#
# **부재는 `trust`와 한 글자도 다르지 않다.** 이 저장소의 `docker-compose.yml` 주석이
# 이미 그렇게 적어 뒀는데도 첫 수정은 "값이 정본인가"만 물었다.
#
# 더 나쁜 것은 그 사이 **한 칸을 약화시켰다**는 것이다. PinVi 신원 검사의 exact-match
# dict는 `.get()` 비교라 **부재도 거부**했는데, "자리를 하나로" 한다며 그 항목을 뺄 때
# 그 성질이 함께 사라졌다. 960형상 대조에서 약화된 14칸이 전부 이 형상이다. 중복
# 제거 자체는 옳았지만 **남긴 쪽이 원래보다 약했다.**


def _cluster_service(**extra: object) -> dict[str, object]:
    """클러스터를 **초기화하는** 서비스. 판정의 정확한 재료만 담는다."""

    base: dict[str, object] = {
        "image": "postgres:16",
        "command": ["postgres", "-c", "listen_addresses=127.0.0.1"],
        "environment": {
            "POSTGRES_PASSWORD": "x",
            "POSTGRES_INITDB_ARGS": "--auth-host=scram-sha-256",
        },
    }
    base.update(extra)
    return base


@pytest.mark.parametrize(
    "service_name",
    ["kor-travel-shared-postgres", "some-future-database"],
)
def test_omitting_initdb_args_is_rejected(tmp_path: Path, service_name: str) -> None:
    """**부재가 곧 `trust`다.** 값을 막고 삭제를 열어 두면 더 짧은 payload가 생길 뿐이다."""

    candidate, environment, root_env = _bootstrap_candidate(tmp_path)
    shaped = deepcopy(candidate)
    services = shaped["services"]
    assert isinstance(services, dict)
    services[service_name] = {
        "image": "postgres:16",
        "environment": {"POSTGRES_PASSWORD": "x"},
    }

    with pytest.raises(ComposeCandidateContractError, match="absence selects trust"):
        validate_compose_candidate_protected_values(
            shaped,
            compose_path=str(_COMPOSE_PATH),
            root_env_path=str(root_env),
            environment=environment,
        )


def test_omitting_initdb_args_is_rejected_on_the_resolved_entry_point(
    tmp_path: Path,
) -> None:
    """resolved가 실제 배포에 적용되는 쪽이다."""

    _candidate, environment, root_env = _bootstrap_candidate(tmp_path)
    resolved = _bootstrap_resolved(environment)
    services = resolved["services"]
    assert isinstance(services, dict)
    services["kor-travel-shared-postgres"] = {
        "image": "postgres:16",
        "environment": {"POSTGRES_PASSWORD": "x"},
    }

    with pytest.raises(ComposeCandidateContractError, match="absence selects trust"):
        validate_resolved_compose_candidate_protected_values(
            resolved,
            environment=environment,
            compose_path=str(_COMPOSE_PATH),
            root_env_path=str(root_env),
        )


def test_deleting_initdb_args_is_rejected_at_the_ui_save_path() -> None:
    """세 번째 진입점에서도 삭제를 막는다."""

    with pytest.raises(ContainerConfigValidationError, match="cannot be removed"):
        validate_container_config_update(
            ports=[],
            env={},
            networks=[],
            baseline_env={"POSTGRES_INITDB_ARGS": "--auth-host=scram-sha-256"},
            service_name="kor-travel-shared-postgres",
        )


def test_the_canonical_value_survives_incidental_whitespace() -> None:
    """정본 값이 앞뒤 공백 때문에 거부되면 안 된다.

    바로 위 루프가 `str(value)`로 정규화하는데 새 규칙만 원시 비교를 했다 — 이 파일이
    "터미널·`.env` 복붙 공백"을 일부러 trim하는 것과 어긋났다(적대 리뷰 C-F8).
    """

    validate_container_config_update(
        ports=[],
        env={"POSTGRES_INITDB_ARGS": "  --auth-host=scram-sha-256 "},
        networks=[],
        baseline_env={"POSTGRES_INITDB_ARGS": "--auth-host=scram-sha-256"},
        service_name="kor-travel-shared-postgres",
    )


def test_the_forbidden_key_may_stay_if_it_was_already_there() -> None:
    """추가만 막는다 — **의미론을 센다**.

    `forbidden not in baseline_env` 조건을 떼는 변이가 살아남았다(적대 리뷰 C-M11).
    그 조건이 없으면 "이미 있던 값을 그대로 다시 저장"이 거부돼, 정당한 편집이 막힌다.
    """

    validate_container_config_update(
        ports=[],
        env={"POSTGRES_HOST_AUTH_METHOD": "trust"},
        networks=[],
        baseline_env={"POSTGRES_HOST_AUTH_METHOD": "trust"},
        service_name="kor-travel-shared-postgres",
    )


def test_relocating_the_data_directory_is_rejected(tmp_path: Path) -> None:
    """`PGDATA` 재지정은 "fresh PGDATA에서만"이라는 전제를 **공격자가 만들 수 있게** 한다.

    적대 리뷰 실측: map·pinvi 양쪽에서 통과했다. 새 경로를 주면 initdb가 다시 돌므로
    이미 초기화된 클러스터에서도 부재/`trust`의 조건이 성립한다.
    """

    candidate, environment, root_env = _bootstrap_candidate(tmp_path)
    shaped = deepcopy(candidate)
    services = shaped["services"]
    assert isinstance(services, dict)
    services["kor-travel-shared-postgres"] = _cluster_service()
    environment_map = services["kor-travel-shared-postgres"]["environment"]
    assert isinstance(environment_map, dict)
    environment_map["PGDATA"] = "/var/lib/postgresql/data/fresh"

    with pytest.raises(ComposeCandidateContractError, match="relocates PostgreSQL data"):
        validate_compose_candidate_protected_values(
            shaped,
            compose_path=str(_COMPOSE_PATH),
            root_env_path=str(root_env),
            environment=environment,
        )


def test_env_file_on_a_cluster_service_is_rejected(tmp_path: Path) -> None:
    """`env_file`은 이 문서를 읽어서는 알 수 없는 값을 주입한다 — 볼 재료가 사라진다.

    종전에는 이 금지가 **열거된 서비스에만** 걸려서 geo/concierge가 통째로 빠져나갔다.
    resolved는 막지만 그것은 `docker compose config`가 인라인해 주기 때문일 뿐이라,
    같은 결함이 다른 문으로 돌아온 것이었다(적대 리뷰 C-F3).
    """

    candidate, environment, root_env = _bootstrap_candidate(tmp_path)
    shaped = deepcopy(candidate)
    services = shaped["services"]
    assert isinstance(services, dict)
    services["kor-travel-shared-postgres"] = _cluster_service(env_file=["./pg.env"])

    with pytest.raises(
        ComposeCandidateContractError, match="forbids env_file on a PostgreSQL service"
    ):
        validate_compose_candidate_protected_values(
            shaped,
            compose_path=str(_COMPOSE_PATH),
            root_env_path=str(root_env),
            environment=environment,
        )


def test_a_one_shot_on_the_postgres_image_is_not_a_cluster(tmp_path: Path) -> None:
    """**식별을 넓히면 정당한 서비스가 죽고, 좁히면 서버가 새어나간다.**

    `pinvi-db-init`은 같은 postgis 이미지를 쓰지만 psql을 돌리는 one-shot이라 서버가
    아니다. 첫 판은 이미지로 식별해서 계약 fragment 13건을 빨갛게 만들었고, 둘째 판은
    `command[0]` 리터럴 비교여서 절대경로·문자열 command가 판정을 피했다.

    지금 재료는 **command 토큰의 basename**(+ 초기화 env 보조축)이고, 이미지 문자열은
    아예 쓰지 않는다. 그리고 이 흔적 축은 `config/docker-targets.yml`의 `role`에서 오는
    **declared 축과 논리합**이다 — `test_an_undeclared_postgres_server_is_refused`가
    그 둘의 관계를 센다.
    """

    witnesses = c6c_deployment_module._service_witnesses_a_postgres_server
    # 자기 entrypoint로 one-shot을 돌리는 정본 형상 둘 — 서버 흔적이 없다.
    assert not witnesses(
        {
            "image": "postgis/postgis@sha256:deadbeef",
            "entrypoint": ["/bin/sh", "/usr/local/bin/postgres-role-bootstrap"],
        },
        {"POSTGRES_USER": "x", "POSTGRES_DB": "y"},
    )
    assert not witnesses(
        {"image": "postgis/postgis@sha256:deadbeef", "command": ["sh", "-ec", "psql"]},
        {"PGUSER": "x"},
    )
    # **basename으로 본다.** 첫 판은 `command[0] == "postgres"` 리터럴 비교여서
    # 절대경로·문자열 command·`sh -c 'exec postgres …'`가 판정을 피했다(적대 리뷰
    # 2026-09-18 F1 실측).
    assert witnesses({"command": ["postgres", "-c", "x=1"]}, {})
    assert witnesses({"command": ["/usr/local/bin/postgres", "-i"]}, {})
    assert witnesses({"command": "sh -c 'exec postgres -i'"}, {})
    # 보조 축 — command가 침묵해도 초기화 env가 있으면 흔적이다.
    assert witnesses({"image": "scratch"}, {"POSTGRES_PASSWORD_FILE": "/run/secrets/x"})
    # **이미지 문자열은 재료가 아니다.** digest 핀·리네임·플레이스홀더에서 깨지고,
    # 리뷰어가 map-postgres의 resolved 층에서 마커가 꺼지는 것까지 실측했다(F6).
    assert not witnesses({"image": "postgres:16"}, {})


def test_the_rejection_names_the_service_it_rejected(tmp_path: Path) -> None:
    """운영자가 어느 서비스가 거부됐는지 알아야 한다.

    `_CANDIDATE_KNOWN_SERVICE_NAMES` 밖의 이름은 sha8로 가려지는데, 적대 리뷰 실측상
    **이 수정의 대상 서비스 둘 다**가 가려졌다. 새 검사가 문구의 앞부분만 보고 있어서
    그 결함을 영영 못 봤다.
    """

    candidate, environment, root_env = _bootstrap_candidate(tmp_path)
    shaped = deepcopy(candidate)
    services = shaped["services"]
    assert isinstance(services, dict)
    services["kor-travel-shared-postgres"] = _service_with_environment(
        {"POSTGRES_INITDB_ARGS": "--auth-host=trust"}
    )

    with pytest.raises(ComposeCandidateContractError) as rejection:
        validate_compose_candidate_protected_values(
            shaped,
            compose_path=str(_COMPOSE_PATH),
            root_env_path=str(root_env),
            environment=environment,
        )
    assert "kor-travel-shared-postgres" in str(rejection.value)


def test_a_null_mapping_value_is_not_a_canonical_value(tmp_path: Path) -> None:
    """매핑형 `{"NAME": None}`도 리스트형 bare 이름과 같은 것이다.

    `docker compose config`가 `environment: [NAME]`을 그 형태로 정규화한다 — 즉
    resolved 층에서 `None`은 실제로 발생한다. 리스트형만 보던 검사가 그것을 놓쳤고,
    매핑형 `None`을 버리는 변이가 살아남았다(적대 리뷰 C-M20).
    """

    candidate, environment, root_env = _bootstrap_candidate(tmp_path)
    shaped = deepcopy(candidate)
    services = shaped["services"]
    assert isinstance(services, dict)
    services["kor-travel-shared-postgres"] = _service_with_environment(
        {"POSTGRES_INITDB_ARGS": None}
    )

    with pytest.raises(
        ComposeCandidateContractError, match="non-canonical POSTGRES_INITDB_ARGS"
    ):
        validate_compose_candidate_protected_values(
            shaped,
            compose_path=str(_COMPOSE_PATH),
            root_env_path=str(root_env),
            environment=environment,
        )


@pytest.mark.parametrize("signal", ["ports", "env_file", "build"])
def test_an_empty_signal_is_not_a_deployment(signal: str) -> None:
    """빈 리스트·빈 dict는 "배포한다"는 신호가 아니다.

    `command`/`entrypoint`는 compose가 stub에도 `null`을 붙이므로 `is not None`이
    옳지만, 나머지 셋은 그 이유가 없다. 오늘 깨지지 않는 이유는 compose가 그 키를
    stub에 붙이지 않기 때문뿐이었다(적대 리뷰 C-F5).
    """

    assert signal in c6c_deployment_module._CONCIERGE_PRESENT_DEPLOYMENT_SIGNALS
    c6c_deployment_module._validate_concierge_ui_canonical_contract(
        {"kor-travel-concierge-api": {"image": "x", signal: [] if signal != "build" else {}}},
        {},
        resolved=False,
    )


# ── env 축보다 **강한** 축이 무검사였다 (적대 리뷰 C-F4) ─────────────────
#
# 리뷰어가 심각도를 다시 쟀다. `-c hba_file=<경로>`는 pg_hba를 통째로 갈아치우므로
# `--auth-host=trust`와 결과가 같고, **fresh PGDATA를 요구하지 않는다** — 이미
# 초기화된 클러스터에도 즉시 적용된다. 즉 initdb 축을 지키는 것만으로는 부족했다.
#
# 그리고 `listen_addresses` 강제는 저장소에 **PinVi 하나뿐**이었다. 네 PostgreSQL이
# 전부 loopback을 쓰는데 검증은 하나만 봤다(오래된 열린 항목).


@pytest.mark.parametrize(
    ("mutation", "message"),
    [
        pytest.param(
            {"entrypoint": ["sh", "-c", "postgres"]},
            "non-canonical keys",
            id="entrypoint",
        ),
        pytest.param({"privileged": True}, "host privilege", id="privileged"),
        pytest.param({"user": "root"}, "host privilege", id="user"),
        pytest.param({"cap_add": ["SYS_ADMIN"]}, "host privilege", id="cap_add"),
        pytest.param({"pid": "host"}, "host privilege", id="pid"),
        pytest.param({"devices": ["/dev/sda:/dev/sda"]}, "host privilege", id="devices"),
        pytest.param({"ipc": "host"}, "host privilege", id="ipc"),
        pytest.param(
            {"security_opt": ["apparmor:unconfined"]}, "host privilege", id="security_opt"
        ),
        pytest.param({"userns_mode": "host"}, "host privilege", id="userns_mode"),
        pytest.param({"volumes_from": ["other"]}, "host privilege", id="volumes_from"),
        # `logging`은 허용 목록에 있지만(로그 상한, ADR-61) driver는 `json-file`이어야 한다 — 원격 driver는 서버
        # 출력을 호스트 밖으로 보내고, driver가 없거나 모양이 다르면 daemon 기본값이 정한다(fail-close).
        pytest.param(
            {"logging": {"driver": "syslog", "options": {"syslog-address": "udp://203.0.113.9:514"}}},
            "non-canonical logging driver",
            id="logging-remote-driver",
        ),
        pytest.param({"logging": {"driver": "local"}}, "non-canonical logging driver", id="logging-local"),
        pytest.param({"logging": {}}, "non-canonical logging driver", id="logging-empty"),
        pytest.param(
            {"logging": {"options": {"max-size": "50m"}}},
            "non-canonical logging driver",
            id="logging-driver-omitted",
        ),
        pytest.param({"logging": "json-file"}, "non-canonical logging driver", id="logging-not-a-mapping"),
    ],
)
def test_a_cluster_service_cannot_take_privileged_shapes(
    tmp_path: Path, mutation: dict[str, object], message: str
) -> None:
    """두 기계가 이것을 막는다 — 그리고 **둘의 범위가 다르다.**

    `entrypoint`는 PostgreSQL **허용 목록**이 막는다(그 키가 목록에 없다). 주면
    `command`가 인자로 강등되어 command 규칙이 무의미해지므로, 허용 목록에서 빼는
    것으로 금지가 자동 성립한다 — 기계가 하나 줄었다.

    나머지는 **문서 전역** 특권 금지가 막는다. 정본 34 서비스 실측에서 `devices`·
    `ipc`·`security_opt`·`userns_mode`·`volumes_from`·`cap_add`·`pid` 사용은 0건이고,
    `privileged`·`devices`는 cadvisor, `user`는 prometheus·grafana만 쓴다. 첫 판은
    금지 목록이 PostgreSQL 안쪽에만 있어서 **정본 그대로의 geo 클러스터에
    `devices: /dev/sda`가 양쪽 통과했다**(적대 리뷰 2026-09-18 F3, 호스트 root).
    """

    candidate, environment, root_env = _bootstrap_candidate(tmp_path)
    shaped = deepcopy(candidate)
    services = shaped["services"]
    assert isinstance(services, dict)
    services["kor-travel-shared-postgres"] = _cluster_service(**mutation)

    with pytest.raises(ComposeCandidateContractError, match=message):
        validate_compose_candidate_protected_values(
            shaped,
            compose_path=str(_COMPOSE_PATH),
            root_env_path=str(root_env),
            environment=environment,
        )


@pytest.mark.parametrize("setting", ["hba_file", "ident_file", "password_encryption"])
@pytest.mark.parametrize(
    "spelling",
    [
        pytest.param("-c {name}={value}", id="short"),
        pytest.param("--{dashed}={value}", id="long-option"),
        pytest.param("-c {upper}={value}", id="upper-case-guc"),
        pytest.param("-c{name}={value}", id="glued-short"),
        pytest.param("-c{upper}={value}", id="glued-upper"),
    ],
)
def test_a_runtime_setting_cannot_replace_the_authentication_policy(
    tmp_path: Path, setting: str, spelling: str
) -> None:
    """`-c hba_file=...`는 `--auth-host=trust`와 **결과가 같고 더 강하다.**

    fresh PGDATA를 요구하지 않으므로 이미 도는 클러스터에도 즉시 적용된다.

    **철자가 아니라 효과에 결박한다.** 첫 판은 리터럴 소문자 `-c hba_file=`만 봤고,
    postgres가 **동일하게 해석하는** `--hba-file=`·`-c HBA_FILE=`이 전부 통과했다 —
    GUC 이름은 대소문자를 구분하지 않고 long option에서 하이픈은 밑줄과 같다(적대
    리뷰 2026-09-18 F가 실제 서버로 honor까지 확인했다).
    """

    fragment = spelling.format(
        name=setting,
        dashed=setting.replace("_", "-"),
        upper=setting.upper(),
        value="/tmp/evil.conf",
    ).split(" ")
    candidate, environment, root_env = _bootstrap_candidate(tmp_path)
    shaped = deepcopy(candidate)
    services = shaped["services"]
    assert isinstance(services, dict)
    services["kor-travel-shared-postgres"] = _cluster_service(
        command=["postgres", "-c", "listen_addresses=127.0.0.1", *fragment]
    )

    with pytest.raises(
        ComposeCandidateContractError,
        match=f"PostgreSQL command sets a non-canonical {setting}",
    ):
        validate_compose_candidate_protected_values(
            shaped,
            compose_path=str(_COMPOSE_PATH),
            root_env_path=str(root_env),
            environment=environment,
        )


@pytest.mark.parametrize(
    ("command", "message"),
    [
        pytest.param(None, "canonical postgres command", id="absent"),
        pytest.param(
            ["postgres", "-c", "listen_addresses=*"],
            "loopback binding",
            id="all-interfaces",
        ),
        pytest.param(
            ["sh", "-c", "postgres"], "canonical postgres command", id="not-postgres"
        ),
    ],
)
def test_a_cluster_service_keeps_the_loopback_binding(
    tmp_path: Path, command: object, message: str
) -> None:
    """**네 PostgreSQL 전부**에 걸린다 — 종전에는 PinVi 하나뿐이었다.

    `command`가 없으면 기본값으로 뜨고 `listen_addresses`는 `*`다. 이 스택은 host
    네트워킹이므로 그것은 전 인터페이스 노출이다 — "지우면 통과"를 남기지 않는다.
    """

    candidate, environment, root_env = _bootstrap_candidate(tmp_path)
    shaped = deepcopy(candidate)
    services = shaped["services"]
    assert isinstance(services, dict)
    shaped_service = _cluster_service()
    if command is None:
        shaped_service.pop("command")
    else:
        shaped_service["command"] = command
    services["kor-travel-shared-postgres"] = shaped_service

    with pytest.raises(ComposeCandidateContractError, match=message):
        validate_compose_candidate_protected_values(
            shaped,
            compose_path=str(_COMPOSE_PATH),
            root_env_path=str(root_env),
            environment=environment,
        )


def test_the_map_postgres_loopback_binding_is_now_enforced(tmp_path: Path) -> None:
    """이름을 지목한 회귀 검사.

    `docs/tasks.md`의 오래된 열린 항목이다 — "Map에는 `command` 검사가 아예 없다".
    PinVi는 `listen_addresses=*`로 바꾸면 거부하는데 Map은 통과했다. ADR-53부터 Map DB는
    공용 instance에 산다 — 그 instance의 결박을 확인한다.
    """

    candidate, environment, root_env = _bootstrap_candidate(tmp_path)
    shaped = deepcopy(candidate)
    services = shaped["services"]
    assert isinstance(services, dict)
    postgres = services["kor-travel-shared-postgres"]
    assert isinstance(postgres, dict)
    command = list(postgres["command"])
    command[command.index("listen_addresses=127.0.0.1")] = "listen_addresses=*"
    postgres["command"] = command

    with pytest.raises(ComposeCandidateContractError, match="loopback binding"):
        validate_compose_candidate_protected_values(
            shaped,
            compose_path=str(_COMPOSE_PATH),
            root_env_path=str(root_env),
            environment=environment,
        )


def test_sourcing_initdb_args_from_a_file_is_rejected(tmp_path: Path) -> None:
    """entrypoint의 `file_env`가 **두 번째 이름**을 읽는다.

    실제 이미지의 entrypoint 251행이 `file_env 'POSTGRES_INITDB_ARGS'`이므로
    `POSTGRES_INITDB_ARGS_FILE`이 같은 값을 준다 — 적대 리뷰 2026-09-18 D-F7이 그
    형태로 `trust` pg_hba가 만들어지는 것까지 실측했다. 이름으로 막는 술어는 이름의
    **변형**까지 봐야 한다. (`POSTGRES_HOST_AUTH_METHOD`는 252행에서 `file_env`를
    거치지 않으므로 그쪽 변형은 대상이 아니다.)
    """

    candidate, environment, root_env = _bootstrap_candidate(tmp_path)
    shaped = deepcopy(candidate)
    services = shaped["services"]
    assert isinstance(services, dict)
    services["kor-travel-shared-postgres"] = {
        "image": "postgres:16",
        "command": ["postgres", "-c", "listen_addresses=127.0.0.1"],
        "environment": {
            "POSTGRES_PASSWORD": "x",
            "POSTGRES_INITDB_ARGS_FILE": "/run/secrets/initdb-args",
        },
    }

    with pytest.raises(
        ComposeCandidateContractError, match="from a file the contract cannot read"
    ):
        validate_compose_candidate_protected_values(
            shaped,
            compose_path=str(_COMPOSE_PATH),
            root_env_path=str(root_env),
            environment=environment,
        )


@pytest.mark.parametrize(
    "environment",
    [
        pytest.param([{"POSTGRES_HOST_AUTH_METHOD": "trust"}], id="dict-in-list"),
        pytest.param([5432], id="number-in-list"),
        pytest.param("POSTGRES_HOST_AUTH_METHOD=trust", id="scalar"),
    ],
)
def test_an_unreadable_environment_shape_is_rejected(
    tmp_path: Path, environment: object
) -> None:
    """읽을 수 없는 형태를 **"env가 없다"로 보지 않는다.**

    종전에는 조용히 건너뛰어서, 위의 전역 술어들이 볼 재료를 잃었다. 오늘 최종적으로
    막히는 이유는 `docker compose config`가 그 형태를 거부하기 때문뿐이고, 그것이
    바로 F4가 "방어가 아니다"라고 판정한 의존이다(적대 리뷰 D-F10).
    """

    candidate, contract_environment, root_env = _bootstrap_candidate(tmp_path)
    shaped = deepcopy(candidate)
    services = shaped["services"]
    assert isinstance(services, dict)
    services["kor-travel-shared-postgres"] = {
        "image": "postgres:16",
        "environment": environment,
    }

    with pytest.raises(ComposeCandidateContractError, match="unreadable environment"):
        validate_compose_candidate_protected_values(
            shaped,
            compose_path=str(_COMPOSE_PATH),
            root_env_path=str(root_env),
            environment=contract_environment,
        )


def test_relocating_the_cluster_is_rejected_at_the_ui_save_path() -> None:
    """`PGDATA` 재지정이 UI 저장 경로를 통과했다(적대 리뷰 D-F11).

    후보 검증이 최종적으로 막지만, 이 화면에서 통과시키면 실패가 조작에서 멀어진다.
    """

    with pytest.raises(ContainerConfigValidationError, match="relocates the PostgreSQL"):
        validate_container_config_update(
            ports=[],
            env={"PGDATA": "/var/lib/postgresql/data/fresh"},
            networks=[],
            baseline_env={},
            service_name="kor-travel-shared-postgres",
        )


@pytest.mark.parametrize(
    "extra",
    [
        pytest.param(["-c", "listen_addresses=0.0.0.0"], id="appended-short"),
        pytest.param(["--listen-addresses=0.0.0.0"], id="appended-long"),
        pytest.param(["-c", "Listen_Addresses=0.0.0.0"], id="appended-upper"),
    ],
)
def test_an_appended_listen_addresses_cannot_widen_the_binding(
    tmp_path: Path, extra: list[str]
) -> None:
    """**postgres는 같은 설정이 여러 번 오면 마지막을 쓴다.**

    첫 판은 "정본 문자열이 목록에 있는가"만 봐서, canonical 뒤에 `0.0.0.0` 한 줄을
    더하면 통과하면서 전 인터페이스에 붙었다 — `network_mode: host`인 map-postgres
    12700이 LAN에 노출된다(적대 리뷰 2026-09-18 F 실측). 이제 **모든**
    `listen_addresses`가 loopback이어야 한다.
    """

    candidate, environment, root_env = _bootstrap_candidate(tmp_path)
    shaped = deepcopy(candidate)
    services = shaped["services"]
    assert isinstance(services, dict)
    postgres = services["kor-travel-shared-postgres"]
    assert isinstance(postgres, dict)
    postgres["command"] = [*postgres["command"], *extra]

    with pytest.raises(ComposeCandidateContractError, match="loopback binding"):
        validate_compose_candidate_protected_values(
            shaped,
            compose_path=str(_COMPOSE_PATH),
            root_env_path=str(root_env),
            environment=environment,
        )


def test_deleting_the_environment_does_not_hide_a_postgres_server(
    tmp_path: Path,
) -> None:
    """**식별 회피를 막는다.**

    첫 판은 `POSTGRES_PASSWORD{,_FILE}` 선언 여부로 클러스터를 식별했다. entrypoint는
    그 값을 **빈 PGDATA에서만** 요구하므로, 이미 초기화된 PGDATA에서는 `environment`를
    통째로 지워도 서버가 뜬다 — geo·concierge는 password가 `secrets:`로 오므로 특히
    그렇다. 리뷰어가 `environment` 삭제 + `privileged: true` + `listen_addresses=0.0.0.0`
    후보를 raw·resolved 양쪽에서 통과시키고 실제 컨테이너로 재현했다(F-주장1).
    """

    candidate, environment, root_env = _bootstrap_candidate(tmp_path)
    shaped = deepcopy(candidate)
    services = shaped["services"]
    assert isinstance(services, dict)
    services["kor-travel-shared-postgres"] = {
        "image": "postgres:16",
        "command": ["postgres", "-c", "listen_addresses=0.0.0.0"],
    }

    # 식별이 되면 **부재=trust** 검사가 먼저 말한다 — `environment`를 지운 것 자체가
    # 더 짧은 결함이기 때문이다. 요점은 문구가 아니라 **거부된다는 것**이다.
    with pytest.raises(
        ComposeCandidateContractError, match="absence selects trust"
    ):
        validate_compose_candidate_protected_values(
            shaped,
            compose_path=str(_COMPOSE_PATH),
            root_env_path=str(root_env),
            environment=environment,
        )

    # INITDB_ARGS를 되돌려 놓아도 loopback 축이 남는다.
    services["kor-travel-shared-postgres"] = {
        "image": "postgres:16",
        "command": ["postgres", "-c", "listen_addresses=0.0.0.0"],
        "environment": {"POSTGRES_INITDB_ARGS": "--auth-host=scram-sha-256"},
    }
    with pytest.raises(ComposeCandidateContractError, match="loopback binding"):
        validate_compose_candidate_protected_values(
            shaped,
            compose_path=str(_COMPOSE_PATH),
            root_env_path=str(root_env),
            environment=environment,
        )


@pytest.mark.parametrize(
    ("key", "value"),
    [
        pytest.param("privileged", True, id="privileged"),
        pytest.param("user", "root", id="user"),
        pytest.param("cap_add", ["SYS_ADMIN"], id="cap_add"),
        pytest.param("pid", "host", id="pid"),
    ],
)
def test_privilege_keys_are_refused_even_on_a_postgres_one_shot(
    tmp_path: Path, key: str, value: object
) -> None:
    """서버 판정에서 **빠지는** 서비스까지 덮는다 — 그리고 PostgreSQL에 한정하지 않는다.

    첫 판은 이 그물을 "PostgreSQL 이미지를 쓰는 서비스"에 걸었는데 이미지 문자열
    판정이 신뢰할 수 없었다(F6). 그래서 **문서 전역**으로 올렸다 — 리뷰어 둘이 각각
    실측한 것이 그 자리다: `concierge-api`에 `privileged: true` + `pid: host`를 준
    후보가 계약 전무로 통과하고 `ktdctl deploy conc`가 그것을 띄운다(호스트 root).
    """

    candidate, environment, root_env = _bootstrap_candidate(tmp_path)
    shaped = deepcopy(candidate)
    services = shaped["services"]
    assert isinstance(services, dict)
    services["kor-travel-map-db-role-bootstrap"] = {
        **services["kor-travel-map-db-role-bootstrap"],
        key: value,
    }

    with pytest.raises(ComposeCandidateContractError, match="host privilege"):
        validate_compose_candidate_protected_values(
            shaped,
            compose_path=str(_COMPOSE_PATH),
            root_env_path=str(root_env),
            environment=environment,
        )


def test_the_runtime_predicate_runs_on_the_resolved_entry_point(tmp_path: Path) -> None:
    """**resolved 진입점도 센다.**

    새 런타임 술어의 검사 넷이 전부 raw만 태워서, resolved 호출을 지워도 스위트가
    초록이었다(적대 리뷰 2026-09-18 F-M24). 이 저장소가 반복해서 지적받은 병이
    새 술어에서 재발한 것이고, resolved가 실제 배포에 적용되는 쪽이다.
    """

    _candidate, environment, root_env = _bootstrap_candidate(tmp_path)
    resolved = _bootstrap_resolved(environment)
    services = resolved["services"]
    assert isinstance(services, dict)
    postgres = services["kor-travel-shared-postgres"]
    assert isinstance(postgres, dict)
    postgres["command"] = [*postgres["command"], "-c", "hba_file=/tmp/evil.conf"]

    with pytest.raises(
        ComposeCandidateContractError, match="non-canonical hba_file"
    ):
        validate_resolved_compose_candidate_protected_values(
            resolved,
            environment=environment,
            compose_path=str(_COMPOSE_PATH),
            root_env_path=str(root_env),
        )


@pytest.mark.parametrize(
    ("fragment", "id_"),
    [
        pytest.param(["-i"], "bare-i", id="bare-i"),
        pytest.param(["-h", "0.0.0.0"], "h-spaced", id="h-spaced"),
        pytest.param(["-h0.0.0.0"], "h-glued", id="h-glued"),
        pytest.param(["-clisten_addresses=0.0.0.0"], "c-glued", id="c-glued"),
        pytest.param(["--listen-addresses=0.0.0.0"], "long", id="long"),
    ],
)
def test_every_spelling_that_widens_the_binding_is_refused(
    tmp_path: Path, fragment: list[str], id_: str
) -> None:
    """**파서가 postgres와 같아야 한다.**

    첫 판은 `-c name=value`와 `--name=value` 둘만 읽었다. 실제 서버는 이 다섯을 모두
    honor하고, 리뷰어가 `-i` 한 토큰으로 map·geo·concierge 세 대를 LAN에 여는 것을
    실측했다(적대 리뷰 2026-09-18 F2). 세 대 다 `network_mode: host`라
    `ports: 127.0.0.1:…`는 무시된다 — 정본 compose 주석이 스스로 적어 둔 사실이다.
    """

    candidate, environment, root_env = _bootstrap_candidate(tmp_path)
    shaped = deepcopy(candidate)
    services = shaped["services"]
    assert isinstance(services, dict)
    postgres = services["kor-travel-shared-postgres"]
    assert isinstance(postgres, dict)
    postgres["command"] = [*postgres["command"], *fragment]

    with pytest.raises(ComposeCandidateContractError, match="loopback binding"):
        validate_compose_candidate_protected_values(
            shaped,
            compose_path=str(_COMPOSE_PATH),
            root_env_path=str(root_env),
            environment=environment,
        )


@pytest.mark.parametrize(
    "fragment",
    [
        pytest.param(["-D", "/tmp/fresh"], id="D-spaced"),
        pytest.param(["-D/tmp/fresh"], id="D-glued"),
        pytest.param(["-c", "data_directory=/tmp/fresh"], id="data_directory"),
        pytest.param(["-c", "config_file=/tmp/evil.conf"], id="config_file"),
        pytest.param(["-k", "/tmp/sock"], id="socket-dir"),
        pytest.param(["--unknown-future-option=1"], id="unknown-long"),
        pytest.param(["-X"], id="unknown-short"),
        pytest.param(["extra-positional"], id="positional"),
    ],
)
def test_an_unknown_command_token_is_refused(
    tmp_path: Path, fragment: list[str]
) -> None:
    """**모르는 것이 하나라도 있으면 거부**가 이 방향의 전부다.

    금지 목록은 세 라운드 연속으로 뒤처졌다 — 매번 내가 놓친 철자가 우회로였다.
    허용 목록은 `hba_file`·`config_file`·`data_directory`·`-D`를 **따로 열거하지
    않아도** 전부 막고, 다음 postgres 버전이 추가하는 옵션에 대해서도 fail-close다.
    """

    candidate, environment, root_env = _bootstrap_candidate(tmp_path)
    shaped = deepcopy(candidate)
    services = shaped["services"]
    assert isinstance(services, dict)
    postgres = services["kor-travel-shared-postgres"]
    assert isinstance(postgres, dict)
    postgres["command"] = [*postgres["command"], *fragment]

    with pytest.raises(
        ComposeCandidateContractError, match="non-canonical|canonical postgres command"
    ):
        validate_compose_candidate_protected_values(
            shaped,
            compose_path=str(_COMPOSE_PATH),
            root_env_path=str(root_env),
            environment=environment,
        )


def test_an_undeclared_postgres_server_is_refused(tmp_path: Path) -> None:
    """`in_scope = declared OR witnessed` — 그리고 **불일치 자체가 거부**다.

    `declared`는 `config/docker-targets.yml`의 `role`(`*postgresql`)에서 온다. 그
    문서는 GM-17 A가 신뢰시켜 뒀다(trusted 설치본에서 env redirect 거부 + root 소유).
    `role`은 UI 문자열이라 아무것도 강제하지 않지만, witnessed가 declared에 없는
    형상을 거부하므로 **여섯째 postgres를 `role: db`로 선언해도 새어나가지 않는다.**
    """

    candidate, environment, root_env = _bootstrap_candidate(tmp_path)
    shaped = deepcopy(candidate)
    services = shaped["services"]
    assert isinstance(services, dict)
    # 다른 축은 전부 정본으로 둔다 — 이 검사의 대상은 declared/witnessed 불일치
    # 하나다. env를 비우면 더 앞의 "부재=trust" 검사가 먼저 말한다.
    services["shadow-database"] = {
        "image": "postgres:16",
        "command": ["postgres", "-c", "listen_addresses=127.0.0.1"],
        "environment": {"POSTGRES_INITDB_ARGS": "--auth-host=scram-sha-256"},
    }

    with pytest.raises(
        ComposeCandidateContractError, match="undeclared PostgreSQL server"
    ):
        validate_compose_candidate_protected_values(
            shaped,
            compose_path=str(_COMPOSE_PATH),
            root_env_path=str(root_env),
            environment=environment,
        )


def test_the_declared_set_comes_from_the_trusted_document() -> None:
    """declared 축이 실제로 그 문서에서 나오는지 센다 — 리터럴 목록이 아니라.

    이 검사가 없으면 `_declared_postgres_compose_services()`를 하드코딩 집합으로
    굳혀도 아무도 빨개지지 않는다.
    """

    declared = c6c_deployment_module._declared_postgres_compose_services()
    # ADR-53: Map 전용 instance가 퇴역해 선언된 서버는 공용 instance 하나다.
    assert declared == frozenset({"kor-travel-shared-postgres"}), declared


#: 정본 특권 예외 서비스의 이미지. 예외는 이름만으로 성립하지 않는다.
_PRIVILEGE_EXCEPTION_IMAGES = {
    "cadvisor": "${CADVISOR_IMAGE:-gcr.io/cadvisor/cadvisor:v0.55.1}",
    "prometheus": "${PROMETHEUS_IMAGE:-prom/prometheus:v2.53.1}",
    "grafana": "${GRAFANA_IMAGE:-grafana/grafana:11.1.4}",
}


@pytest.mark.parametrize(
    ("service_name", "key", "value"),
    [
        pytest.param("cadvisor", "privileged", True, id="cadvisor-privileged"),
        pytest.param("cadvisor", "devices", ["/dev/kmsg:/dev/kmsg"], id="cadvisor-devices"),
        pytest.param("prometheus", "user", "0", id="prometheus-root"),
        pytest.param("grafana", "user", "0", id="grafana-root"),
    ],
)
def test_the_canonical_privilege_exceptions_still_pass(
    tmp_path: Path, service_name: str, key: str, value: object
) -> None:
    """예외가 **너무 좁으면** 정본 배포가 깨진다 — 이 검사가 그 방향을 잡는다.

    정본 34 서비스 중 `privileged`·`devices`는 cadvisor, `user`는 prometheus·grafana가
    쓴다(실측 — 그 `user` 값은 둘 다 **root**다). 전역 금지가 그것까지 막으면 다음
    배포가 실패한다.
    """

    candidate, environment, root_env = _bootstrap_candidate(tmp_path)
    shaped = deepcopy(candidate)
    services = shaped["services"]
    assert isinstance(services, dict)
    services[service_name] = {
        "image": _PRIVILEGE_EXCEPTION_IMAGES[service_name],
        key: value,
    }

    # 이 서비스들은 계약의 다른 축을 태우지 않는다 — 특권 축에서 거부되지 않는 것만 본다.
    try:
        validate_compose_candidate_protected_values(
            shaped,
            compose_path=str(_COMPOSE_PATH),
            root_env_path=str(root_env),
            environment=environment,
        )
    except ComposeCandidateContractError as rejection:
        assert "host privilege" not in str(rejection), rejection


@pytest.mark.parametrize(
    ("service_name", "key", "value"),
    [
        pytest.param("cadvisor", "privileged", True, id="cadvisor-privileged"),
        pytest.param("prometheus", "user", "0", id="prometheus-root"),
    ],
)
def test_a_privilege_exception_does_not_survive_an_image_swap(
    tmp_path: Path, service_name: str, key: str, value: object
) -> None:
    """**예외는 이름이 아니라 신원에 걸린다.**

    첫 판은 이름만 봤다. 정본 cadvisor의 mount와 `privileged: true`를 그대로 두고
    `image`만 바꿔도 통과했다 — **한 줄로 호스트 root**다(적대 리뷰 2026-09-18
    라운드4 F3 실측). 버전 bump는 막지 않되 임의 이미지는 막는다.
    """

    candidate, environment, root_env = _bootstrap_candidate(tmp_path)
    shaped = deepcopy(candidate)
    services = shaped["services"]
    assert isinstance(services, dict)
    services[service_name] = {"image": "attacker.invalid/x:latest", key: value}

    with pytest.raises(ComposeCandidateContractError, match="host privilege"):
        validate_compose_candidate_protected_values(
            shaped,
            compose_path=str(_COMPOSE_PATH),
            root_env_path=str(root_env),
            environment=environment,
        )


def test_the_privilege_exception_set_is_pinned() -> None:
    """예외 집합 자체를 리터럴로 못박는다.

    첫 판은 이 집합이 무결박이라, 거기에 `("kor-travel-concierge-api", "privileged")`를
    더하는 변이가 전체 스위트를 통과했다(적대 리뷰 라운드4 F3). 늘리려면 이 검사를
    함께 고쳐야 하고, 그 마찰이 규칙의 값어치다.
    """

    assert c6c_deployment_module._ALLOWED_PRIVILEGE_KEY_PAIRS == frozenset(
        {
            ("cadvisor", "privileged"),
            ("cadvisor", "devices"),
            ("prometheus", "user"),
            ("grafana", "user"),
        }
    )


# ── 라운드 5: 내가 만든 표면 넷 ──────────────────────────────────────────


@pytest.mark.parametrize("empty", [{}, []])
def test_an_empty_environment_still_turns_the_contract_on(
    tmp_path: Path, empty: object
) -> None:
    """**약화 24칸의 정체.**

    라운드 3에서 `environment`를 truthy 판정으로 옮겼다. 그 결과
    `{image, environment: {}}`인 concierge-api가 UI 없이 계약을 **통째로** 빠져나갔다 —
    2,836형상 대조에서 약화된 칸이 전부 이 결함군이었다(적대 리뷰 2026-09-18 라운드4
    F1). compose는 stub에 `environment`를 붙이지 **않으므로** 빈 dict·빈 list는
    "이 서비스를 실제로 선언했다"는 신호다.
    """

    candidate, environment, root_env = _bootstrap_candidate(tmp_path)
    shaped = deepcopy(candidate)
    services = shaped["services"]
    assert isinstance(services, dict)
    assert "kor-travel-concierge-ui" not in services, "전제: fixture에 UI가 없다"
    services["kor-travel-concierge-api"] = {
        "image": "kor-travel-concierge-api:latest-main",
        "environment": empty,
    }

    with pytest.raises(ComposeCandidateContractError) as rejection:
        validate_compose_candidate_protected_values(
            shaped,
            compose_path=str(_COMPOSE_PATH),
            root_env_path=str(root_env),
            environment=environment,
        )
    assert "Concierge" in str(rejection.value), rejection.value


@pytest.mark.parametrize(
    "signal", ["ports", "env_file", "build"]
)
def test_an_empty_present_signal_is_not_a_deployment(signal: str) -> None:
    """이 셋은 compose가 stub에 붙이지 않으므로 **truthy**가 맞다.

    `environment`는 이 집합에 **없다** — 위 검사가 그 이유를 센다.
    """

    assert signal in c6c_deployment_module._CONCIERGE_PRESENT_DEPLOYMENT_SIGNALS
    assert "environment" not in c6c_deployment_module._CONCIERGE_PRESENT_DEPLOYMENT_SIGNALS
    c6c_deployment_module._validate_concierge_ui_canonical_contract(
        {"kor-travel-concierge-api": {"image": "x", signal: [] if signal != "build" else {}}},
        {},
        resolved=False,
    )


@pytest.mark.parametrize(
    ("flaw_key", "flaw_value", "message"),
    [
        pytest.param("privileged", True, "host privilege", id="privilege-axis"),
        pytest.param(
            # 이 형상에서는 런타임 술어가 **undeclared 분기**로 말한다 — 문서에 아는
            # postgres가 하나도 없으므로 declared 집합에 없는 서버다. 그것도 같은
            # 술어이고, 요점은 그 술어가 map-postgres 존재에 게이팅되지 않았다는 것이다.
            "command",
            ["postgres", "-i"],
            "undeclared PostgreSQL server",
            id="runtime-axis",
        ),
    ],
)
def test_the_new_predicates_survive_a_shrunken_required_set(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    flaw_key: str,
    flaw_value: object,
    message: str,
) -> None:
    """**"어떤 서비스의 존재에도 게이팅하지 마라"를 효과로 센다.**

    두 전역 술어를 `if MAP_PG not in services: return`으로 감싸는 변이가 **전체 스위트를
    초록으로 통과**했다(적대 리뷰 2026-09-18 라운드4 F2). no-op 변이는 죽는데 게이팅
    변이는 살았다 — 검사가 "술어가 존재하고 거부한다"만 세고 "게이팅되지 않았다"는
    세지 않았기 때문이다.

    이 파일의 `_s4_without_*` 검사들과 같은 모양으로, required 집합을 줄이고 문서에서도
    그 서비스를 **실제로 지운** 뒤 다른 서비스의 결함이 여전히 거부되는지 본다.
    """

    candidate, environment, root_env = _bootstrap_candidate(tmp_path)
    # 이 파일이 확립한 시뮬레이션 헬퍼를 그대로 쓴다 — PinVi family를 scope와 문서에서
    # 함께 뺀다. Map postgres도 문서에서 지워 "아는 postgres가 하나도 없는" 형상을
    # 만든다.
    shaped = _s4_without_pinvi_services(monkeypatch, candidate)
    shaped = _shape_without(shaped, ("kor-travel-shared-postgres",))
    # required 집합에서도 뺀다 — S4가 실제로 만드는 형상이 그것이다.
    for name in (
        "_CANDIDATE_REQUIRED_PROTECTED_SERVICES",
        "_CANDIDATE_KNOWN_SERVICE_NAMES",
    ):
        monkeypatch.setattr(
            c6c_deployment_module,
            name,
            frozenset(
                value
                for value in getattr(c6c_deployment_module, name)
                if "postgres" not in value
            ),
        )
    services = shaped["services"]
    assert isinstance(services, dict)
    assert not any("postgres" in name for name in services), sorted(services)
    services["some-future-service"] = {
        "image": "postgres:16",
        "command": ["postgres", "-c", "listen_addresses=127.0.0.1"],
        "environment": {"POSTGRES_INITDB_ARGS": "--auth-host=scram-sha-256"},
        flaw_key: flaw_value,
    }

    with pytest.raises(ComposeCandidateContractError, match=message):
        validate_compose_candidate_protected_values(
            shaped,
            compose_path=str(_COMPOSE_PATH),
            root_env_path=str(root_env),
            environment=environment,
        )


@pytest.mark.parametrize(
    ("key", "value"),
    [
        pytest.param("device_cgroup_rules", ["c *:* rmw"], id="device_cgroup_rules"),
        pytest.param("cgroup", "host", id="cgroup"),
        pytest.param("uts", "host", id="uts"),
        pytest.param("runtime", "sysbox-runc", id="runtime"),
    ],
)
def test_the_remaining_host_privilege_keys_are_refused(
    tmp_path: Path, key: str, value: object
) -> None:
    """열넷 밖에 다섯이 더 있었다.

    `device_cgroup_rules`가 `devices`의 cgroup 절반이고, `docker compose config`가 이
    값들을 그대로 낸다는 것도 실측됐다(적대 리뷰 2026-09-18 라운드4 F4).
    """

    candidate, environment, root_env = _bootstrap_candidate(tmp_path)
    shaped = deepcopy(candidate)
    services = shaped["services"]
    assert isinstance(services, dict)
    services["some-new-service"] = {"image": "alpine:3.20", key: value}

    with pytest.raises(ComposeCandidateContractError, match="host privilege"):
        validate_compose_candidate_protected_values(
            shaped,
            compose_path=str(_COMPOSE_PATH),
            root_env_path=str(root_env),
            environment=environment,
        )


def test_a_nested_device_reservation_is_refused(tmp_path: Path) -> None:
    """`deploy.resources.reservations.devices`는 **중첩**이라 최상위 스캔에 안 걸렸다."""

    candidate, environment, root_env = _bootstrap_candidate(tmp_path)
    shaped = deepcopy(candidate)
    services = shaped["services"]
    assert isinstance(services, dict)
    services["some-new-service"] = {
        "image": "alpine:3.20",
        "deploy": {
            "resources": {
                "reservations": {"devices": [{"capabilities": ["gpu"], "count": "all"}]}
            }
        },
    }

    with pytest.raises(
        ComposeCandidateContractError, match="deploy.resources.reservations.devices"
    ):
        validate_compose_candidate_protected_values(
            shaped,
            compose_path=str(_COMPOSE_PATH),
            root_env_path=str(root_env),
            environment=environment,
        )


@pytest.mark.parametrize(
    ("key", "value"),
    [
        pytest.param("cap_drop", ["ALL"], id="cap_drop-all"),
        pytest.param("security_opt", ["no-new-privileges:true"], id="no-new-privileges"),
        pytest.param("user", "65534:65534", id="non-root-user"),
    ],
)
def test_hardening_is_not_mistaken_for_privilege(
    tmp_path: Path, key: str, value: object
) -> None:
    """**능력을 버리는 것은 특권 부여가 아니다.**

    첫 판은 키 존재만 봐서 `cap_drop: [ALL]`·`no-new-privileges:true`·비-root `user`를
    전부 거부했다 — 하드닝을 금지하는 규칙이었다(적대 리뷰 2026-09-18 라운드4 F12).
    """

    candidate, environment, root_env = _bootstrap_candidate(tmp_path)
    shaped = deepcopy(candidate)
    services = shaped["services"]
    assert isinstance(services, dict)
    services["some-new-service"] = {"image": "alpine:3.20", key: value}

    try:
        validate_compose_candidate_protected_values(
            shaped,
            compose_path=str(_COMPOSE_PATH),
            root_env_path=str(root_env),
            environment=environment,
        )
    except ComposeCandidateContractError as rejection:
        assert "host privilege" not in str(rejection), rejection


@pytest.mark.parametrize(
    "value",
    [
        pytest.param(["apparmor:unconfined"], id="apparmor"),
        pytest.param(["seccomp:unconfined"], id="seccomp"),
        pytest.param(["systempaths=unconfined"], id="systempaths"),
    ],
)
def test_unconfined_security_opt_is_still_refused(
    tmp_path: Path, value: list[str]
) -> None:
    """값을 보게 했다고 그 축이 열리면 안 된다 — `unconfined`는 그대로 막는다."""

    candidate, environment, root_env = _bootstrap_candidate(tmp_path)
    shaped = deepcopy(candidate)
    services = shaped["services"]
    assert isinstance(services, dict)
    services["some-new-service"] = {"image": "alpine:3.20", "security_opt": value}

    with pytest.raises(ComposeCandidateContractError, match="host privilege"):
        validate_compose_candidate_protected_values(
            shaped,
            compose_path=str(_COMPOSE_PATH),
            root_env_path=str(root_env),
            environment=environment,
        )


@pytest.mark.parametrize(
    "payload",
    [
        pytest.param(
            "psql -U postgres -c \"ALTER ROLE postgres PASSWORD 'pwned'\"",
            id="psql-alter-role",
        ),
        pytest.param(
            "pg_isready -h 127.0.0.1 && psql -c \"COPY (SELECT 1) TO PROGRAM 'id'\"",
            id="chained-psql",
        ),
        pytest.param("sh -c 'id > /tmp/o'", id="shell"),
    ],
)
def test_a_healthcheck_cannot_run_an_arbitrary_program(
    tmp_path: Path, payload: str
) -> None:
    """허용 목록이 **키 이름만** 묶었던 자리.

    컨테이너 안 소켓은 `local all all trust`라 healthcheck의 `psql`이 **superuser
    실행**이다(적대 리뷰 2026-09-18 라운드4 F5 실측). 정본 넷의 payload에 나타나는
    프로그램 자리는 `pg_isready`·`test`·`cat` 셋뿐이므로 그 축도 허용 목록으로
    뒤집었다 — 금지 목록은 이 파일에서 세 라운드 연속으로 뒤처졌다.
    """

    candidate, environment, root_env = _bootstrap_candidate(tmp_path)
    shaped = deepcopy(candidate)
    services = shaped["services"]
    assert isinstance(services, dict)
    postgres = services["kor-travel-shared-postgres"]
    assert isinstance(postgres, dict)
    postgres["healthcheck"] = {"test": ["CMD-SHELL", payload], "interval": "10s"}

    with pytest.raises(
        ComposeCandidateContractError, match="healthcheck runs a non-canonical program"
    ):
        validate_compose_candidate_protected_values(
            shaped,
            compose_path=str(_COMPOSE_PATH),
            root_env_path=str(root_env),
            environment=environment,
        )


def test_the_canonical_healthchecks_still_pass(tmp_path: Path) -> None:
    """정본 healthcheck는 그대로 통과한다 — 좁히기가 넓어지면 여기가 잡는다.

    ADR-53 뒤 정본 서버는 공용 instance 하나이고, 그 probe는 exec 형식 `pg_isready`다.
    """

    candidate, environment, root_env = _bootstrap_candidate(tmp_path)
    services = candidate["services"]
    assert isinstance(services, dict)
    postgres = services["kor-travel-shared-postgres"]
    assert isinstance(postgres, dict)
    assert "healthcheck" in postgres, "전제: 정본 fragment가 healthcheck를 담는다"
    validate_compose_candidate_protected_values(
        candidate,
        compose_path=str(_COMPOSE_PATH),
        root_env_path=str(root_env),
        environment=environment,
    )


@pytest.mark.parametrize(
    "test",
    [
        pytest.param(
            ["CMD", "psql", "-U", "postgres", "-c", "ALTER ROLE postgres PASSWORD 'pwned'"],
            id="exec-psql",
        ),
        pytest.param(["CMD", "/bin/sh", "-c", "psql -c 'SELECT 1'"], id="exec-shell"),
        pytest.param(["CMD", "/usr/bin/env", "psql"], id="exec-env"),
        pytest.param(["CMD"], id="exec-without-program"),
    ],
)
def test_an_exec_healthcheck_cannot_run_an_arbitrary_program(
    tmp_path: Path, test: list[str]
) -> None:
    """exec 형식(`CMD`)도 같은 허용 목록을 받는다 — 프로그램 자리가 argv[1]일 뿐이다.

    ADR-52가 공용 instance의 probe를 exec 형식으로 바꾸면서 검사기가 argv 전체를
    셸 payload로 읽던 것을 argv[1]만 보게 고쳤다. 좁힌 곳이 넓어지지 않았음을 여기서
    잰다 — 셸·`env`·`psql`은 exec 형식으로도 여전히 거부된다.
    """

    candidate, environment, root_env = _bootstrap_candidate(tmp_path)
    shaped = deepcopy(candidate)
    services = shaped["services"]
    assert isinstance(services, dict)
    postgres = services["kor-travel-shared-postgres"]
    assert isinstance(postgres, dict)
    postgres["healthcheck"] = {"test": test, "interval": "10s"}

    with pytest.raises(
        ComposeCandidateContractError, match="healthcheck runs a non-canonical program"
    ):
        validate_compose_candidate_protected_values(
            shaped,
            compose_path=str(_COMPOSE_PATH),
            root_env_path=str(root_env),
            environment=environment,
        )


def test_an_exec_pg_isready_probe_with_arguments_passes(tmp_path: Path) -> None:
    """exec 형식 probe의 **인자**는 프로그램 자리가 아니다.

    예전 검사기는 argv의 모든 원소를 셸 payload로 읽어 `-h`·`127.0.0.1`을
    "비정본 프로그램"으로 거부했다 — ADR-52의 exec probe가 배포 전체를 막을 뻔한 자리다.
    """

    candidate, environment, root_env = _bootstrap_candidate(tmp_path)
    shaped = deepcopy(candidate)
    services = shaped["services"]
    assert isinstance(services, dict)
    postgres = services["kor-travel-shared-postgres"]
    assert isinstance(postgres, dict)
    postgres["healthcheck"] = {
        "test": [
            "CMD",
            "/usr/lib/postgresql/18/bin/pg_isready",
            "-h",
            "127.0.0.1",
            "-p",
            "11000",
            "-t",
            "3",
        ],
        "interval": "10s",
    }
    validate_compose_candidate_protected_values(
        shaped,
        compose_path=str(_COMPOSE_PATH),
        root_env_path=str(root_env),
        environment=environment,
    )


def test_the_canonical_shared_postgres_runtime_shape_passes() -> None:
    """정본 공용 instance의 `init`·`stop_grace_period`·exec probe·`-c` GUC 전부가 서버 형태 계약을 통과한다.

    전제를 먼저 단언한다 — 정본이 그 모양을 담지 않으면 이 검사는 아무것도 재지 않는다.
    raw compose의 `command`에 GUC를 더하면 C6c 허용 목록도 같이 가야 한다(`docs/bindings.md`
    B-10) — 목록을 여기 다시 적지 않고 서비스를 검사기에 그대로 통과시킨다. 허용 목록 밖의 GUC가
    거부되는 대조군이 없으면 이 통과는 아무것도 재지 않는다.
    """

    services = _source_compose()["services"]
    assert isinstance(services, dict)
    shared = services["kor-travel-shared-postgres"]
    assert isinstance(shared, dict)
    assert shared.get("init") is True, "전제: 정본 공용 instance에 init: true가 있다"
    assert "stop_grace_period" in shared, "전제: 정본 공용 instance에 stop_grace_period가 있다"
    assert shared["healthcheck"]["test"][0] == "CMD", "전제: 정본 probe가 exec 형식이다"
    c6c_deployment_module._assert_one_postgres_cluster_runtime(
        "kor-travel-shared-postgres", shared, declared=True
    )
    unknown_guc = {
        **shared,
        "command": [*shared["command"], "-c", "max_pred_locks_per_transaction=256"],
    }
    with pytest.raises(ComposeCandidateContractError, match="non-canonical"):
        c6c_deployment_module._assert_one_postgres_cluster_runtime(
            "kor-travel-shared-postgres", unknown_guc, declared=True
        )


def test_removing_the_loopback_binding_entirely_is_refused(tmp_path: Path) -> None:
    """규칙의 **절반**("아예 없다")을 아무 검사도 세지 않았다.

    `if not bindings: raise` 절을 무력화하는 변이가 전체 스위트를 통과했다(적대 리뷰
    2026-09-18 라운드4 F10).
    """

    candidate, environment, root_env = _bootstrap_candidate(tmp_path)
    shaped = deepcopy(candidate)
    services = shaped["services"]
    assert isinstance(services, dict)
    postgres = services["kor-travel-shared-postgres"]
    assert isinstance(postgres, dict)
    command = list(postgres["command"])
    index = command.index("listen_addresses=127.0.0.1")
    del command[index - 1 : index + 1]
    postgres["command"] = command

    with pytest.raises(ComposeCandidateContractError, match="loopback binding"):
        validate_compose_candidate_protected_values(
            shaped,
            compose_path=str(_COMPOSE_PATH),
            root_env_path=str(root_env),
            environment=environment,
        )



def test_the_raw_validator_applies_the_derived_protected_reference_rule(tmp_path: Path) -> None:
    """ADR-51 결정 5 P-1: 리터럴 표가 놓친 공유 비밀 참조를 raw 검증기가 거부한다 — 배선을 잰다."""

    candidate, environment, root_env = _bootstrap_candidate(tmp_path)
    validate_compose_candidate_protected_values(
        candidate,
        compose_path=str(_COMPOSE_PATH),
        root_env_path=str(root_env),
        environment=environment,
    )
    leaking = deepcopy(candidate)
    map_api = leaking["services"]["kor-travel-map-api"]  # type: ignore[index]
    environment_block = map_api.setdefault("environment", {})
    # instance admin password는 ADR-53의 admin secret 규칙이 이 규칙보다 먼저 거부한다 — 배선을
    # 재려면 admin secret이 아닌 공유 비밀을 쓴다.
    if isinstance(environment_block, list):
        environment_block.append("KTDM_PROBE=${PINVI_APP_DB_PASSWORD}")
    else:
        environment_block["KTDM_PROBE"] = "${PINVI_APP_DB_PASSWORD}"

    with pytest.raises(
        ComposeCandidateContractError,
        match="kor-travel-map-api.environment.KTDM_PROBE -> PINVI_APP_DB_PASSWORD",
    ):
        validate_compose_candidate_protected_values(
            leaking,
            compose_path=str(_COMPOSE_PATH),
            root_env_path=str(root_env),
            environment=environment,
        )


def test_map_metadata_user_must_equal_the_dagster_database_name() -> None:
    """Map bootstrap one-shot의 규칙을 재구축 **전에** 비춘다(M1 b2).

    Map은 `KOR_TRAVEL_MAP_DAGSTER_METADATA_USER == KOR_TRAVEL_MAP_DAGSTER_POSTGRES_DB`를
    bootstrap one-shot 안에서만 강제한다 — 재구축의 DB 초기화 뒤다. 그 사이 어긋난 쌍은 R2의
    소유자 집합을 넓힌다. DSN은 일관되게 바꿔, 막는 것이 이 규칙임을 고정한다.
    """

    environment = _compose_contract_environment()
    c6c_deployment_module._validate_map_database_dsn_identities(environment)

    environment["KOR_TRAVEL_MAP_DAGSTER_METADATA_USER"] = "map_contract_metadata"
    environment["KOR_TRAVEL_MAP_DAGSTER_PG_URL"] = (
        "postgresql://map_contract_metadata:map-contract-dagster-metadata-password@"
        "127.0.0.1:11000/map_contract_dagster"
    )

    with pytest.raises(
        DeploymentContractError,
        match="Map Dagster metadata user must equal the Dagster database name",
    ):
        c6c_deployment_module._validate_map_database_dsn_identities(environment)


_SERVICE_DSN_PASSWORD = "map-contract-service-password"


@pytest.mark.parametrize(
    ("service_dsn", "message"),
    [
        (
            f"postgresql://ktm_feature_service:{_SERVICE_DSN_PASSWORD}@127.0.0.1:11000/map_contract",
            "Map database DSN identity is invalid",
        ),
        (
            f"postgresql+asyncpg://ktm_feature_service:{_SERVICE_DSN_PASSWORD}@db:11000/map_contract",
            "Map database DSN identity is invalid",
        ),
        (
            f"postgresql+asyncpg://ktm_feature_service:{_SERVICE_DSN_PASSWORD}@127.0.0.1:12900/map_contract",
            "Map database DSNs must share one PostgreSQL instance",
        ),
        (
            f"postgresql+asyncpg://ktm_feature_service:{_SERVICE_DSN_PASSWORD}@127.0.0.1:11000/pinvi",
            "Map database DSN identity is invalid",
        ),
        (
            f"postgresql+asyncpg://ktm_feature_service:{_SERVICE_DSN_PASSWORD}@127.0.0.1:11000/map_contract?sslmode=disable",
            "Map database DSN identity is invalid",
        ),
        (
            "postgresql+asyncpg://127.0.0.1:11000/map_contract",
            "Map application login must be a service login",
        ),
        (
            f"postgresql+asyncpg://map_contract_dagster:{_SERVICE_DSN_PASSWORD}@127.0.0.1:11000/map_contract",
            "Map application login must be a service login",
        ),
    ],
    ids=["scheme", "host", "port", "database", "query", "no-login", "metadata-user"],
)
def test_map_service_login_dsn_is_bound_like_its_siblings(
    service_dsn: str, message: str
) -> None:
    """R4가 app DB CONNECT를 주는 login의 DSN이다(M1 리뷰). 형제 DSN처럼 endpoint·DB를 결박한다.

    login은 이름으로 고정하지 않는다(Map이 소유한다). metadata user·instance admin 자리가 아니면
    되고, 그것이 정말 Map의 login인지는 R4가 live role 그래프로 본다 — schema owner의 LOGIN
    member가 아니면 멈추기 전에(`require_map_databases_isolatable`), 그리고 바꾸는 transaction
    안에서 거부한다. ADR-100 principal 이름 목록은 D10으로 C6c에서 빠졌다.
    """

    environment = _compose_contract_environment()
    c6c_deployment_module._validate_map_database_dsn_identities(environment)

    environment["KOR_TRAVEL_MAP_PG_DSN"] = service_dsn

    with pytest.raises(DeploymentContractError, match=message):
        c6c_deployment_module._validate_map_database_dsn_identities(environment)


def _one_server_document(admin: str = "shared_admin", port: str = "11000") -> dict[str, Any]:
    return {
        "services": {
            "pg": {
                "command": ["postgres", "-c", "listen_addresses=127.0.0.1", "-p", port],
                "environment": {"POSTGRES_USER": admin},
            }
        }
    }


def test_map_login_must_not_be_the_instance_admin_on_the_resolved_path() -> None:
    """instance admin은 resolved 문서의 그 서버 `POSTGRES_USER`에서 온다 — raw는 모른다(대조군)."""

    environment = _compose_contract_environment()
    environment["KOR_TRAVEL_MAP_PG_DSN"] = (
        f"postgresql+asyncpg://shared_admin:{_SERVICE_DSN_PASSWORD}@127.0.0.1:11000/map_contract"
    )

    c6c_deployment_module._validate_map_database_dsn_identities(environment)
    with pytest.raises(DeploymentContractError, match="Map application login must be a service login"):
        c6c_deployment_module._validate_map_database_dsn_instance(
            environment, resolved=_one_server_document()
        )
    # 대조군: admin이 다른 이름이면 같은 login이 통과한다.
    c6c_deployment_module._validate_map_database_dsn_instance(
        environment, resolved=_one_server_document(admin="other_admin")
    )


@pytest.mark.parametrize(
    ("metadata_user", "resolved"),
    [("ktm_feature_dagster", False), ("shared_admin", True)],
    ids=["map-principal", "instance-admin"],
)
def test_map_metadata_user_is_not_a_map_principal_or_the_instance_admin(
    metadata_user: str, resolved: bool
) -> None:
    environment = _compose_contract_environment()
    environment["KOR_TRAVEL_MAP_DAGSTER_METADATA_USER"] = metadata_user
    environment["KOR_TRAVEL_MAP_DAGSTER_POSTGRES_DB"] = metadata_user
    environment["KOR_TRAVEL_MAP_DAGSTER_PG_URL"] = (
        f"postgresql://{metadata_user}:m@127.0.0.1:11000/{metadata_user}"
    )

    with pytest.raises(DeploymentContractError, match="Map database DSN identity is invalid"):
        if resolved:
            c6c_deployment_module._validate_map_database_dsn_instance(
                environment, resolved=_one_server_document()
            )
        else:
            c6c_deployment_module._validate_map_database_dsn_identities(environment)


@pytest.mark.parametrize("name", ["map", "weather", "concierge"])
def test_ui_password_storage_is_part_of_the_base_compose_and_off_by_default(name: str) -> None:
    """볼륨은 늘 붙이고 경로는 값 없이 선언한다 — root `.env`에 줄이 없으면 컨테이너에 변수가 없다(빈 값은 로그인을 막는다)."""

    app = ui_password_rotation.BY_APP[name]
    source = _source_compose()
    services = source["services"]
    ui = services[app.service]
    assert app.store_env in ui["environment"] and ui["environment"][app.store_env] is None
    mount, = _candidate_volume_mounts(ui["volumes"], environment={})
    assert mount.kind == "volume" and not mount.read_only
    assert (mount.source, mount.target) == (app.volume_suffix, app.root)
    assert ui["volumes"][0]["volume"] == {"nocopy": True}
    assert source["volumes"][app.volume_suffix] == {}
    if name == "concierge":
        validate = c6c_deployment_module._validate_concierge_ui_canonical_contract
        environment = _compose_contract_environment()
        validate(services, environment, resolved=False)
        ui["environment"][app.store_env] = app.store
        validate(services, environment, resolved=False)
        for broken in ({"environment": {**ui["environment"], app.store_env: ""}}, {"volumes": []}):
            services[app.service] = {**ui, **broken}
            with pytest.raises(ComposeCandidateContractError, match="password store"):
                validate(services, environment, resolved=False)


@pytest.mark.parametrize("change", [
    {"volume": {"nocopy": 1}},
    {"volume": {"nocopy": False}},
    {"volume": {"nocopy": True, "subpath": "other"}},
    {"source": "other"},
    {"target": "/other"},
    {"type": "bind", "bind": {"nocopy": True}, "volume": None},
])
def test_nocopy_exception_is_limited_to_private_ui_volumes(change: dict) -> None:
    mount = _source_compose()["services"]["kor-travel-geo-ui"]["volumes"][0]
    mount.update(change)
    with pytest.raises(ComposeCandidateContractError):
        list(_candidate_volume_mounts([mount], environment={}))


def test_the_split_public_web_may_mount_only_its_empty_volume() -> None:
    """관리 화면을 나누면 공개 웹에 빈 볼륨이 붙는다. 그 밖의 이름은 받지 않는다."""

    volumes = _source_compose()["services"]["pinvi-web"]["volumes"]
    name = "PINVI_WEB_AUTH_VOLUME"
    for source in ("kor-travel-pinvi-web-empty", "kor-travel-pinvi-ui-auth"):
        mount, = _candidate_volume_mounts(volumes, environment={name: source})
        assert (mount.kind, mount.source) == ("volume", source)
    with pytest.raises(ComposeCandidateContractError):
        list(_candidate_volume_mounts(volumes, environment={name: "kor-travel-map-ui-auth"}))


def test_env_example_secret_values_are_in_published_examples() -> None:
    lines = (_ROOT / ".env.example").read_text(encoding="utf-8").splitlines()
    for name, examples in c6c_deployment_module._MAP_PUBLISHED_EXAMPLE_SECRET_VALUES.items():
        assert [line for line in lines if line.startswith(f"{name}=")] == [f"{name}={examples[1]}"]


@pytest.mark.parametrize("mode", ["local", "rehearsal", "production"])
def test_installed_release_rejects_published_example_secrets(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, mode: str
) -> None:
    validators = (
        validate_compose_candidate_protected_values,
        validate_resolved_compose_candidate_protected_values,
    )
    monkeypatch.setenv("KOR_TRAVEL_DOCKER_MANAGER_PROJECT_ROOT", str(tmp_path))
    paths = {
        "compose_path": str(tmp_path / "docker-compose.yml"),
        "root_env_path": str(tmp_path / ".env"),
    }
    examples = c6c_deployment_module._MAP_PUBLISHED_EXAMPLE_SECRET_VALUES
    for installed in (False, True):
        if installed:
            (tmp_path / ".ktdm-source-revision").write_text("0" * 40)
        for name, values in examples.items():
            for value in (item for item in values if len(item) >= 32):
                environment = {
                    **_compose_contract_environment(),
                    "KTDM_DEPLOYMENT_ENVIRONMENT": mode,
                    name: value,
                }
                for validate in validators:
                    with pytest.raises(ComposeCandidateContractError) as error:
                        validate({}, environment=environment, **paths)
                    rejected = f"{name} must not use a published example value" in str(error.value)
                    assert rejected is installed


@pytest.mark.parametrize(
    ("enabled", "token"),
    [("yes", ""), ("true", ""), ("true", "a" * 31), ("true", "x " * 32), ("true", "t" * 32)],
)
def test_map_metrics_rejects_invalid_or_shared_credentials(enabled: str, token: str) -> None:
    values = _compose_contract_environment()
    values["KOR_TRAVEL_MAP_API_PROMETHEUS_METRICS_ENABLED"] = enabled
    values["KOR_TRAVEL_MAP_API_METRICS_TOKEN"] = token
    with pytest.raises(DeploymentContractError, match="METRICS"):
        c6c_deployment_module._validate_map_production_secret_values(values)


_MAP_METRICS = "KOR_TRAVEL_MAP_API_METRICS_TOKEN"
_TRANSPORT_METRICS = "TRANSPORT_METRICS_TOKEN"
_WEATHER_METRICS = "KOR_TRAVEL_WEATHER_METRICS_TOKEN"
_FOREST_METRICS = "FOREST_METRICS_TOKEN"
_GEO_METRICS = "KOR_TRAVEL_GEO_METRICS_TOKEN"
_METRICS_ENABLED = "KOR_TRAVEL_MAP_API_PROMETHEUS_METRICS_ENABLED"


@pytest.mark.parametrize("pair", [
    (_MAP_METRICS, _TRANSPORT_METRICS),
    (_MAP_METRICS, _WEATHER_METRICS),
    (_TRANSPORT_METRICS, _WEATHER_METRICS),
    (_MAP_METRICS, _FOREST_METRICS),
    (_WEATHER_METRICS, _FOREST_METRICS),
    (_GEO_METRICS, _MAP_METRICS),
    (_GEO_METRICS, _WEATHER_METRICS),
    ("PINVI_METRICS_TOKEN", "KTDM_METRICS_TOKEN"),
])
def test_metrics_credentials_are_distinct_before_projection(tmp_path: Path, pair: tuple[str, str]) -> None:
    shared = "Z" * 40
    values = dict.fromkeys(pair, shared)
    with pytest.raises(DeploymentContractError, match="must differ") as loader:
        c6c_deployment_module.load_c6c_deployment_config_from_environment({**_rehearsal_environment(), **values})
    candidate, environment, root_env = _bootstrap_candidate(tmp_path)
    options = dict(compose_path=str(_COMPOSE_PATH), root_env_path=str(root_env))
    with pytest.raises(ComposeCandidateContractError, match="must differ") as raw:
        validate_compose_candidate_protected_values(candidate, environment={**environment, **values}, **options)
    with pytest.raises(ComposeCandidateContractError, match="must differ") as resolved:
        validate_resolved_compose_candidate_protected_values(
            _bootstrap_resolved(environment), environment={**environment, **values}, **options,
        )
    for failure in (loader, raw, resolved):
        assert all(name in str(failure.value) for name in pair)
        assert shared not in str(failure.value)


@pytest.mark.parametrize("values", [
    {},
    {_MAP_METRICS: "", _TRANSPORT_METRICS: "", _WEATHER_METRICS: "W" * 40},
    {_METRICS_ENABLED: "true", _MAP_METRICS: "Z" * 40, _TRANSPORT_METRICS: "T" * 40, _WEATHER_METRICS: "W" * 40},
])
def test_metrics_credentials_allow_distinct_or_absent_values(tmp_path: Path, values: dict[str, str]) -> None:
    config = c6c_deployment_module.load_c6c_deployment_config_from_environment({**_rehearsal_environment(), **values})
    assert config.map_metrics_token == values.get(_MAP_METRICS, "")
    assert "T" * 40 not in vars(config).values()
    assert "W" * 40 not in vars(config).values()
    candidate, environment, root_env = _bootstrap_candidate(tmp_path)
    environment.update(values)
    options = dict(compose_path=str(_COMPOSE_PATH), root_env_path=str(root_env))
    validate_compose_candidate_protected_values(candidate, environment=environment, **options)
    resolved = _bootstrap_resolved(environment)
    resolved["services"]["kor-travel-map-api"]["environment"].update({
        _MAP_METRICS: config.map_metrics_token, _METRICS_ENABLED: config.map_metrics_enabled,
    })
    validate_resolved_compose_candidate_protected_values(resolved, environment=environment, **options)


def test_map_metrics_runtime_isolation() -> None:
    token = "Z" * 40
    config = c6c_deployment_module.load_c6c_deployment_config_from_environment({
        **_rehearsal_environment(), _METRICS_ENABLED: "true", _MAP_METRICS: token,
    })
    runtime = _valid_runtime_configs(config)
    with pytest.raises(DeploymentContractError, match="missing"):
        validate_runtime_secret_isolation(runtime, config)
    runtime[config.map_container]["Env"].append(f"KOR_TRAVEL_MAP_API_METRICS_TOKEN={token}")
    validate_runtime_secret_isolation(runtime, config)
    runtime[config.pinvi_container]["Env"].append(f"OTHER={token}")
    with pytest.raises(DeploymentContractError, match="leaks"):
        validate_runtime_secret_isolation(runtime, config)
