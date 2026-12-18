import hashlib
import re
from collections.abc import Callable
from contextlib import nullcontext
from copy import deepcopy
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock

import pytest
import yaml
from docker.errors import NotFound

from kor_travel_docker_manager.services import docker_service as docker_service_module
from kor_travel_docker_manager.services._common.yaml_strict import (
    load_yaml_rejecting_duplicate_keys,
)
from kor_travel_docker_manager.services.c6c_deployment import (
    _FORBIDDEN_MAP_API_PROVIDER_ENV_NAMES as _CODE_FORBIDDEN_MAP_API_PROVIDER_ENV_NAMES,
)
from kor_travel_docker_manager.services.c6c_deployment import (
    ComposeCandidateContractError,
    ComposePostMutationContractError,
    DeploymentContractError,
    compose_volume_graph_hash,
    map_db_role_bootstrap_script_lines,
)
from kor_travel_docker_manager.services.compose_service import (
    ComposeEnvFileIdentity,
    ComposeEnvironmentSnapshot,
    ComposeExternalInputSnapshot,
    ComposeTransactionSnapshot,
    ValidatedComposeCandidate,
    _resolved_compose_document_hash,
)
from kor_travel_docker_manager.services.compose_service import (
    compose_service as compose_service_runtime,
)
from kor_travel_docker_manager.services.docker_service import (
    ContainerConfigValidationError,
    DockerService,
    validate_container_config_update,
    validate_env_entry,
    validate_network_name,
    validate_port_mapping,
)
from kor_travel_docker_manager.services.registry import (
    MANAGED_CONTAINERS,
    external_project_for_container,
)
from kor_travel_docker_manager.services.secret_scrub import is_sensitive_key

_ROOT = Path(__file__).resolve().parents[2]
_CONCIERGE_BASE_URL_ENV = "${KOR_TRAVEL_MAP_KOR_TRAVEL_CONCIERGE_BASE_URL:-http://127.0.0.1:12601}"
_CONCIERGE_API_KEY_ENV = "${KOR_TRAVEL_MAP_KOR_TRAVEL_CONCIERGE_API_KEY:-}"
_CONCIERGE_UI_BACKEND_ORIGIN = "http://127.0.0.1:12601"
_CONCIERGE_UI_BACKEND_API_KEY = (
    "${KOR_TRAVEL_CONCIERGE_BACKEND_API_KEY:?"
    "KOR_TRAVEL_CONCIERGE_BACKEND_API_KEY must be explicitly set}"
)
_CONCIERGE_UI_VWORLD_KEY = (
    "${KOR_TRAVEL_CONCIERGE_UI_VWORLD_SERVICE_KEY:?"
    "KOR_TRAVEL_CONCIERGE_UI_VWORLD_SERVICE_KEY must be explicitly set}"
)
# 이 파일의 C6c candidate fixture는 Map·PinVi Dagster가 `own`인 모양(옛 webserver·daemon)으로 짜여 있다. 설치 모델의 C6c
# 필수 보호 서비스 집합은 스위치에서 파생되므로(ADR-54), 같은 기준선(`own_pinned_pair` — 스위치와 compose를 함께 전환 전
# 모양으로)을 쓴다. 공용 plane 모양의 계약은 test_f1d_compose_contract.py가 실제 compose로 본다.
pytestmark = pytest.mark.usefixtures("own_pinned_pair")

_MAP_FETCH_SERVICES = (
    "kor-travel-map-dagster",
    "kor-travel-map-dagster-code-server",
    "kor-travel-map-dagster-daemon",
)
#: transport export token은 run worker를 낳는 code-server에만 간다(webserver·daemon은 fetcher를 돌리지 않는다).
_MAP_RUN_WORKER_SERVICES = ("kor-travel-map-dagster-code-server",)
_MAP_API_SERVICE = "kor-travel-map-api"
_MAP_UI_SERVICE = "kor-travel-map-ui"
_CONCIERGE_UI_SERVICE = "kor-travel-concierge-ui"
#: ADR-53: Map DB는 공용 instance에 산다 — 그 instance가 이 fixture의 PostgreSQL 서버다.
_SHARED_POSTGRES_SERVICE = "kor-travel-shared-postgres"
_MAP_DAGSTER_SERVICE = "kor-travel-map-dagster"
_MAP_DAGSTER_DAEMON_SERVICE = "kor-travel-map-dagster-daemon"
_MAP_DAGSTER_STORAGE_MIGRATE_SERVICE = "kor-travel-map-dagster-storage-migrate"
_MAP_DB_ROLE_BOOTSTRAP_SERVICE = "kor-travel-map-db-role-bootstrap"
_MAP_APPLICATION_SCHEMA_SERVICE = "kor-travel-map-application-schema"
_PINVI_API_SERVICE = "pinvi-api"
_PINVI_ADMIN_BOOTSTRAP_SERVICE = "pinvi-admin-bootstrap"
_OPS_READ_SOURCE = "${KOR_TRAVEL_MAP_API_OPS_READ_TOKEN:-}"
_OPS_CANCEL_SOURCE = "${KOR_TRAVEL_MAP_API_OPS_CANCEL_TOKEN:-}"
_OPS_FIXTURE_SOURCE = "${KOR_TRAVEL_MAP_API_OPS_FIXTURE_TOKEN:-}"
_CURATION_SNAPSHOT_DIGEST_SOURCE = (
    "${KOR_TRAVEL_MAP_API_PINVI_CURATION_SNAPSHOT_TOKEN_SHA256:-}"
)
_CURATION_CUTOVER_MAPPING_DIGEST_SOURCE = (
    "${KOR_TRAVEL_MAP_API_PINVI_CURATION_CUTOVER_MAPPING_TOKEN_SHA256:-}"
)
_FEATURE_CREATE_TOKEN_SOURCE = (
    "${KOR_TRAVEL_MAP_ADMIN_FEATURE_CREATE_TOKEN:?"
    "KOR_TRAVEL_MAP_ADMIN_FEATURE_CREATE_TOKEN must be explicitly set}"
)
_FEATURE_CREATE_TOKEN_DIGEST_SOURCE = (
    "${KOR_TRAVEL_MAP_API_ADMIN_FEATURE_CREATE_TOKEN_SHA256:?"
    "KOR_TRAVEL_MAP_API_ADMIN_FEATURE_CREATE_TOKEN_SHA256 must be explicitly set}"
)
_PINVI_CURATION_SNAPSHOT_SOURCE = "${PINVI_KOR_TRAVEL_MAP_CURATION_SNAPSHOT_TOKEN:-}"
_PINVI_CUTOVER_MAPPING_SOURCE = (
    "${PINVI_KOR_TRAVEL_MAP_CURATION_CUTOVER_MAPPING_TOKEN:-}"
)
_PINVI_MAP_BASE_URL_SOURCE = (
    "${PINVI_KOR_TRAVEL_MAP_ADMIN_BASE_URL:-http://127.0.0.1:"
    "${KOR_TRAVEL_MAP_API_CONTAINER_PORT:-12701}}"
)
_TRANSPORT_BASE_URL_ENV = (
    "${KOR_TRAVEL_MAP_KOR_TRAVEL_TRANSPORT_BASE_URL:-http://192.168.1.13:12301}"
)
_TRANSPORT_SERVICE_TOKEN_ENV = "${KOR_TRAVEL_MAP_KOR_TRAVEL_TRANSPORT_SERVICE_TOKEN:-}"
#: transport 주소·token을 받는 곳 — run worker(적재 fetcher)와 Map API(가격 추이 T4 프록시, Map ADR-114 결정 4).
_MAP_TRANSPORT_CONSUMER_SERVICES = (*_MAP_RUN_WORKER_SERVICES, _MAP_API_SERVICE)
_TRANSPORT_PRICE_HISTORY_FLAG = "KOR_TRAVEL_MAP_TRANSPORT_PRICE_HISTORY_ENABLED"
#: `:-` — Map만 렌더하는 경로(bootstrap·fragment)가 weather 비밀 없이 렌더돼야 한다. 비면 Map이 미설정으로 본다.
_WEATHER_SERVICE_TOKEN_ENV = "${KOR_TRAVEL_WEATHER_ADMIN_TOKEN:-}"
#: Map이 직접 부르던 시절의 수집 provider 설정 접두. 이 접두의 이름은 어느 서비스의 environment
#: 키로도, 그 값의 `${...}` 보간 원천으로도, `.env.example`에도 없어야 한다(이름을 하나씩 베끼지
#: 않고 접두로 센다).
#: - OpiNet·KREX: 휴게소·주유소·유가는 이제 kor-travel-transport 내부 export에서 읽는다.
#: - KMA·AirKorea: Map이 날씨를 떼어 kor-travel-weather에 넘겼다(Map ADR-104/105). Manager에서는
#:   #452가 Map Dagster의 `KOR_TRAVEL_MAP_KMA_WEATHER_*`(원천 `KOR_TRAVEL_MAP_DOCKER_KMA_*`)를 지웠다.
#:   weather 자신의 `KOR_TRAVEL_WEATHER_*`는 이 접두에 걸리지 않는다.
_RETIRED_MAP_PROVIDER_ENV_PREFIXES = (
    "KOR_TRAVEL_MAP_OPINET_",
    "KOR_TRAVEL_MAP_KREX_",
    "KOR_TRAVEL_MAP_KMA_",
    "KOR_TRAVEL_MAP_DOCKER_KMA_",
    "KOR_TRAVEL_MAP_AIRKOREA_",
)
_COMPOSE_INTERPOLATION_SOURCE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)")
_FORBIDDEN_MAP_API_PROVIDER_ENV_NAMES = {
    "KOR_TRAVEL_MAP_DATA_GO_KR_SERVICE_KEY",
    "KOR_TRAVEL_MAP_API_KMA_SERVICE_KEY",
    "KOR_TRAVEL_MAP_API_KMA_APIHUB_KEY",
    "KOR_TRAVEL_MAP_API_OPINET_SERVICE_KEY",
    "KOR_TRAVEL_MAP_API_DATAGOKR_SERVICE_KEY",
    "KOR_TRAVEL_MAP_API_VISITKOREA_SERVICE_KEY",
    "KOR_TRAVEL_MAP_API_KREX_SERVICE_KEY",
    "KOR_TRAVEL_MAP_API_KNPS_SERVICE_KEY",
    "KOR_TRAVEL_MAP_API_AIRKOREA_SERVICE_KEY",
    "KOR_TRAVEL_MAP_API_KRFOREST_SERVICE_KEY",
    "KOR_TRAVEL_MAP_API_ETL_LIVE_PREVIEW_ENABLED",
}
_MAP_UI_USERNAME = "map-ui-admin-placeholder"
_MAP_UI_PASSWORD_HASH = "pbkdf2_sha256$100000$test-salt$test-digest"
_MAP_UI_SESSION_SECRET = "map-ui-session-secret-placeholder-value"
_MAP_ADMIN_PROXY_SECRET = "map-admin-proxy-secret-placeholder-value"
_MAP_SERVICE_TOKEN = "map-service-token-placeholder-value"
_MAP_CURSOR_SIGNING_SECRET = "map-cursor-signing-secret-placeholder-value"
_MAP_GEO_API_KEY_SOURCE = "${KOR_TRAVEL_MAP_KOR_TRAVEL_GEO_API_KEY}"
_MAP_UI_GEO_API_KEY_SOURCE = (
    "${KOR_TRAVEL_MAP_KOR_TRAVEL_GEO_API_KEY:?"
    "KOR_TRAVEL_MAP_KOR_TRAVEL_GEO_API_KEY must be explicitly set}"
)
_POSTGRES_INITDB_ARGS = "--auth-host=scram-sha-256"


def _compose_success(command: list[str] | None = None) -> dict[str, object]:
    return {
        "success": True,
        "returncode": 0,
        "command": command or ["docker", "compose"],
        "stdout": "",
        "stderr": "",
    }


def _config_transaction(
    compose_path: Path,
    config: dict[str, object],
) -> tuple[ComposeTransactionSnapshot, ValidatedComposeCandidate]:
    source_bytes = yaml.safe_dump(
        config,
        default_flow_style=False,
        sort_keys=False,
        allow_unicode=True,
    ).encode("utf-8")
    resolved = deepcopy(config)
    environment = ComposeEnvironmentSnapshot(
        effective={
            "KTDM_DEPLOYMENT_ENVIRONMENT": "local",
            "PINVI_ENVIRONMENT": "development",
            "PINVI_POSTGRES_DB": "pinvi",
            "PINVI_DAGSTER_DB": "pinvi_dagster",
            "PINVI_APP_DB_USER": "pinvi_runtime",
            "PINVI_APP_DB_PASSWORD": "pinvi-runtime-password",
            "KOR_TRAVEL_MAP_API_OPS_PRINCIPAL_REQUIRED": "false",
        },
        env_path=str(compose_path.parent / ".env"),
        compose_path=str(compose_path),
        override_path=str(compose_path.parent / "missing.override.yml"),
        env_file_identity=ComposeEnvFileIdentity(exists=False),
        env_file_bytes=b"",
    )
    external = ComposeExternalInputSnapshot(references=(), files=())
    transaction = ComposeTransactionSnapshot(
        environment=environment,
        external_inputs=external,
        compose_source_bytes=source_bytes,
        compose_source_mode=0o640,
        system_bind_snapshots=(),
        raw_volume_graph_hash=compose_volume_graph_hash(config),
        resolved_volume_graph_hash=compose_volume_graph_hash(resolved),
        resolved=resolved,
        resolved_document_hash=_resolved_compose_document_hash(resolved),
    )
    return transaction, ValidatedComposeCandidate(
        resolved=resolved,
        system_bind_snapshots=(),
        raw_volume_graph_hash=transaction.raw_volume_graph_hash,
        resolved_volume_graph_hash=transaction.resolved_volume_graph_hash,
        environment_snapshot=environment,
        external_input_snapshot=external,
        transaction_snapshot=transaction,
    )


def _candidate_capture_for(compose_path: Path):  # type: ignore[no-untyped-def]
    def capture(candidate, **_kwargs):  # type: ignore[no-untyped-def]
        return _config_transaction(compose_path, candidate)[1]

    return capture


def _compose_with_canonical_c6c_services(
    services: dict[str, object],
) -> dict[str, object]:
    #: ADR-100 이후 런타임이 실제로 접속하는 DSN. 세 per-role 이름이 하나로 합쳐졌다.
    service_dsn = (
        "${KOR_TRAVEL_MAP_PG_DSN:?KOR_TRAVEL_MAP_PG_DSN must be explicitly set}"
    )
    dagster_pg_url = (
        "${KOR_TRAVEL_MAP_DAGSTER_PG_URL:?KOR_TRAVEL_MAP_DAGSTER_PG_URL must be explicitly set}"
    )
    metadata_password = (
        "${KOR_TRAVEL_MAP_DAGSTER_METADATA_PASSWORD:?"
        "KOR_TRAVEL_MAP_DAGSTER_METADATA_PASSWORD must be explicitly set}"
    )
    protected_services: dict[str, object] = {
        _SHARED_POSTGRES_SERVICE: {
            "image": "fixture.invalid/postgis:test",
            "container_name": "kor-travel-shared-postgres",
            "network_mode": "host",
            # 정본과 같은 loopback 결박과 `-p`. ADR-53부터 Map DB의 instance는 DSN 포트를 `-p`로
            # 듣는 서버에서 유도된다 — fixture도 정본처럼 포트를 말해야 한다.
            "command": [
                "postgres",
                "-c",
                "listen_addresses=127.0.0.1",
                "-p",
                "${KOR_TRAVEL_SHARED_DB_PORT:-11000}",
            ],
            "environment": {
                "POSTGRES_USER": "${KOR_TRAVEL_SHARED_POSTGRES_USER:-shared_admin}",
                "POSTGRES_PASSWORD_FILE": "/run/secrets/kor-travel-shared-postgres-password",
                "POSTGRES_DB": "${KOR_TRAVEL_SHARED_POSTGRES_BOOTSTRAP_DB:-postgres}",
                # 정본 compose와 같은 값(전역 initdb 술어가 모든 서버에 요구한다).
                "POSTGRES_INITDB_ARGS": "--auth-host=scram-sha-256",
            },
            "secrets": ["kor-travel-shared-postgres-password"],
        },
        _MAP_DB_ROLE_BOOTSTRAP_SERVICE: {
            # 정본과 같은 S1 모양(ADR-53): instance admin secret을 파일로 받아 DSN을 셸 안에서 만든다.
            # C6c가 entrypoint·네 줄·secret·두 mount·profile·restart를 고정한다.
            "profiles": ["bootstrap"],
            # admin secret을 받는 이미지는 digest로 고정한다(C6c가 요구한다).
            "image": "fixture.invalid/postgres:test@sha256:" + "0" * 64,
            "restart": "no",
            "network_mode": "host",
            "environment": {
                "KOR_TRAVEL_MAP_DB_ROLE_BOOTSTRAP_CONFIRM_DATABASE": (
                    "${KOR_TRAVEL_MAP_POSTGRES_DB:?"
                    "KOR_TRAVEL_MAP_POSTGRES_DB must be explicitly set}"
                ),
                "KOR_TRAVEL_MAP_POSTGRES_DB": (
                    "${KOR_TRAVEL_MAP_POSTGRES_DB:?"
                    "KOR_TRAVEL_MAP_POSTGRES_DB must be explicitly set}"
                ),
                # mirrors docker-compose.yml exactly; the raw layer compares these literals
                # with hmac.compare_digest.
                "KOR_TRAVEL_MAP_SERVICE_PASSWORD": (
                    "${KOR_TRAVEL_MAP_SERVICE_PASSWORD:?"
                    "KOR_TRAVEL_MAP_SERVICE_PASSWORD must be explicitly set}"
                ),
                "KOR_TRAVEL_MAP_PG_DSN": (
                    "${KOR_TRAVEL_MAP_PG_DSN:?"
                    "KOR_TRAVEL_MAP_PG_DSN must be explicitly set}"
                ),
                "KOR_TRAVEL_MAP_DAGSTER_POSTGRES_DB": (
                    "${KOR_TRAVEL_MAP_DAGSTER_POSTGRES_DB:?"
                    "KOR_TRAVEL_MAP_DAGSTER_POSTGRES_DB must be explicitly set}"
                ),
                "KOR_TRAVEL_MAP_DAGSTER_METADATA_USER": (
                    "${KOR_TRAVEL_MAP_DAGSTER_METADATA_USER:?"
                    "KOR_TRAVEL_MAP_DAGSTER_METADATA_USER must be explicitly set}"
                ),
                "KOR_TRAVEL_MAP_DAGSTER_METADATA_PASSWORD": metadata_password,
                "KOR_TRAVEL_MAP_DAGSTER_PG_URL": dagster_pg_url,
            },
            "secrets": [
                {
                    "source": "kor-travel-shared-postgres-password",
                    "target": "/run/secrets/kor-travel-shared-postgres-password",
                }
            ],
            "volumes": [
                "${KOR_TRAVEL_MAP_REPO_DIR:-../kor-travel-map}/docker/postgres-role-bootstrap.sh"
                ":/usr/local/bin/postgres-role-bootstrap:ro",
                "${KOR_TRAVEL_MAP_REPO_DIR:-../kor-travel-map}/scripts/database-credential-preflight.sh"
                ":/usr/local/lib/kor-travel-map/database-credential-preflight.sh:ro",
            ],
            "entrypoint": ["/bin/sh", "-ec"],
            "command": [
                "\n".join(
                    map_db_role_bootstrap_script_lines(
                        "/run/secrets/kor-travel-shared-postgres-password"
                    )
                )
                + "\n"
            ],
        },
        # ADR-101: root migration과 finalize 두 one-shot이 하나로 접혔다. 이 fixture는
        # compose 문서의 사본이므로 같은 형상을 든다 — 고정 실행기(`sh -c`)와 검사
        # 가능한 인자(스크립트 한 덩어리), 그리고 migration 전용 schema-owner 스위치.
        _MAP_APPLICATION_SCHEMA_SERVICE: {
            "profiles": ["bootstrap"],
            "image": "fixture.invalid/kor-travel-map-api:test",
            "restart": "no",
            "network_mode": "host",
            "environment": {
                "KOR_TRAVEL_MAP_APPLICATION_SCHEMA_PROFILE": "production",
                "KOR_TRAVEL_MAP_APPLICATION_SCHEMA_IMAGE_ID": (
                    "${KOR_TRAVEL_MAP_API_IMAGE:?KOR_TRAVEL_MAP_API_IMAGE must be explicitly set}"
                ),
                "KOR_TRAVEL_MAP_PG_DSN": service_dsn,
                "KOR_TRAVEL_MAP_ALEMBIC_USE_SCHEMA_OWNER_ROLE": "true",
            },
            "entrypoint": ["/bin/sh", "-c"],
            "command": [
                "set -eu\n"
                "/usr/local/bin/python -I -m alembic upgrade head\n"
                "/usr/local/bin/python -I -m kortravelmap.infra.runtime_privileges\n"
            ],
        },
        _MAP_API_SERVICE: {
            "image": "fixture.invalid/kor-travel-map-api:test",
            "container_name": "kor-travel-map-api-latest",
            "network_mode": "host",
            "environment": {
                "KOR_TRAVEL_MAP_API_OPS_READ_TOKEN": _OPS_READ_SOURCE,
                "KOR_TRAVEL_MAP_API_OPS_CANCEL_TOKEN": _OPS_CANCEL_SOURCE,
                "KOR_TRAVEL_MAP_API_OPS_FIXTURE_TOKEN": _OPS_FIXTURE_SOURCE,
                "KOR_TRAVEL_MAP_API_OPS_PRINCIPAL_REQUIRED": (
                    "${KOR_TRAVEL_MAP_API_OPS_PRINCIPAL_REQUIRED:?"
                    "KOR_TRAVEL_MAP_API_OPS_PRINCIPAL_REQUIRED must be explicitly set}"
                ),
                "KOR_TRAVEL_MAP_ADMIN_PROXY_SECRET": (
                    "${KOR_TRAVEL_MAP_ADMIN_PROXY_SECRET:?"
                    "KOR_TRAVEL_MAP_ADMIN_PROXY_SECRET must be explicitly set}"
                ),
                "KOR_TRAVEL_MAP_API_SERVICE_TOKEN": (
                    "${KOR_TRAVEL_MAP_API_SERVICE_TOKEN:?"
                    "KOR_TRAVEL_MAP_API_SERVICE_TOKEN must be explicitly set}"
                ),
                "KOR_TRAVEL_MAP_API_CURSOR_SIGNING_SECRET": (
                    "${KOR_TRAVEL_MAP_API_CURSOR_SIGNING_SECRET:?"
                    "KOR_TRAVEL_MAP_API_CURSOR_SIGNING_SECRET must be explicitly set}"
                ),
                "KOR_TRAVEL_MAP_KOR_TRAVEL_GEO_API_KEY": _MAP_GEO_API_KEY_SOURCE,
                "KOR_TRAVEL_MAP_API_PINVI_AI_RESEARCH_TOKEN_SHA256": "${KOR_TRAVEL_MAP_API_PINVI_AI_RESEARCH_TOKEN_SHA256:-}",
                "KOR_TRAVEL_MAP_PLACE_RESEARCH_API_KEY": "${KOR_TRAVEL_MAP_PLACE_RESEARCH_API_KEY:-}",
                "KOR_TRAVEL_MAP_API_AI_RESEARCH_WORKER_ENABLED": "${KOR_TRAVEL_MAP_API_AI_RESEARCH_WORKER_ENABLED:-false}",
                "KOR_TRAVEL_MAP_API_PINVI_ADMIN_FEATURES_READ_TOKEN_SHA256": (
                    "${KOR_TRAVEL_MAP_API_PINVI_ADMIN_FEATURES_READ_TOKEN_SHA256:-}"
                ),
                "KOR_TRAVEL_MAP_API_PINVI_CURATION_SNAPSHOT_TOKEN_SHA256": (
                    _CURATION_SNAPSHOT_DIGEST_SOURCE
                ),
                "KOR_TRAVEL_MAP_API_PINVI_CURATION_CUTOVER_MAPPING_TOKEN_SHA256": (
                    _CURATION_CUTOVER_MAPPING_DIGEST_SOURCE
                ),
                "KOR_TRAVEL_MAP_API_ADMIN_FEATURE_CREATE_TOKEN_SHA256": (
                    _FEATURE_CREATE_TOKEN_DIGEST_SOURCE
                ),
                "KOR_TRAVEL_MAP_API_ADMIN_MANUAL_FEATURE_CREATE_ENABLED": (
                    "${KOR_TRAVEL_MAP_API_ADMIN_MANUAL_FEATURE_CREATE_ENABLED:-false}"
                ),
                # ADR-100: 런타임도 migration도 같은 단일 LOGIN이므로 DSN 이름이
                # 하나다. 이 fixture는 compose 배선의 사본이고, 계약과 함께 움직인다.
                "KOR_TRAVEL_MAP_PG_DSN": (
                    "${KOR_TRAVEL_MAP_PG_DSN:?"
                    "KOR_TRAVEL_MAP_PG_DSN must be explicitly set}"
                ),
                "KOR_TRAVEL_MAP_API_PROFILE": "production",
                "KOR_TRAVEL_MAP_API_PUBLIC_API_KEY_REQUIRED": "true",
                "KOR_TRAVEL_MAP_API_FEATURES_ROUTES_ENABLED": "true",
                "KOR_TRAVEL_MAP_API_DESTRUCTIVE_ENABLED": "true",
                "KOR_TRAVEL_MAP_API_DEBUG_ROUTES_ENABLED": "false",
                "KOR_TRAVEL_MAP_API_PROMETHEUS_METRICS_ENABLED": "false",
                "KOR_TRAVEL_MAP_API_ADMIN_TRUSTED_PROXY_CIDRS": ('["127.0.0.1/32","::1/128"]'),
            },
        },
        **{
            service_name: {
                "image": "fixture.invalid/kor-travel-map-dagster:test",
                "network_mode": "host",
                "environment": {
                    "KOR_TRAVEL_MAP_DAGSTER_PG_URL": dagster_pg_url,
                    **(
                        {
                            # ADR-100: Dagster runtime도 단일 LOGIN의 DSN을 쓴다.
                            "KOR_TRAVEL_MAP_PG_DSN": service_dsn,
                            "KOR_TRAVEL_MAP_KOR_TRAVEL_GEO_API_KEY": (_MAP_GEO_API_KEY_SOURCE),
                        }
                        if service_name in (_MAP_DAGSTER_SERVICE, _MAP_DAGSTER_DAEMON_SERVICE)
                        else {}
                    ),
                },
            }
            for service_name in (
                _MAP_DAGSTER_SERVICE,
                _MAP_DAGSTER_DAEMON_SERVICE,
                _MAP_DAGSTER_STORAGE_MIGRATE_SERVICE,
            )
        },
        _MAP_UI_SERVICE: {
            "image": "fixture.invalid/kor-travel-map-ui:test",
            "container_name": "kor-travel-map-ui-latest",
            "network_mode": "host",
            "environment": {
                "KOR_TRAVEL_MAP_UI_ADMIN_USERNAME": (
                    "${KOR_TRAVEL_MAP_UI_ADMIN_USERNAME:?"
                    "KOR_TRAVEL_MAP_UI_ADMIN_USERNAME must be explicitly set}"
                ),
                "KOR_TRAVEL_MAP_UI_ADMIN_PASSWORD_HASH": (
                    "${KOR_TRAVEL_MAP_UI_ADMIN_PASSWORD_HASH:?"
                    "KOR_TRAVEL_MAP_UI_ADMIN_PASSWORD_HASH must be explicitly set}"
                ),
                "KOR_TRAVEL_MAP_UI_SESSION_SECRET": (
                    "${KOR_TRAVEL_MAP_UI_SESSION_SECRET:?"
                    "KOR_TRAVEL_MAP_UI_SESSION_SECRET must be explicitly set}"
                ),
                "KOR_TRAVEL_MAP_ADMIN_PROXY_SECRET": (
                    "${KOR_TRAVEL_MAP_ADMIN_PROXY_SECRET:?"
                    "KOR_TRAVEL_MAP_ADMIN_PROXY_SECRET must be explicitly set}"
                ),
                "KOR_TRAVEL_MAP_ADMIN_FEATURE_CREATE_TOKEN": (_FEATURE_CREATE_TOKEN_SOURCE),
                "KOR_TRAVEL_GEO_API_KEY": _MAP_UI_GEO_API_KEY_SOURCE,
            },
        },
        _PINVI_API_SERVICE: {
            "image": "fixture.invalid/pinvi-api:test",
            "container_name": "pinvi-api-latest",
            "network_mode": "host",
            "environment": {
                "PINVI_KOR_TRAVEL_MAP_OPS_READ_TOKEN": _OPS_READ_SOURCE,
                "PINVI_KOR_TRAVEL_MAP_OPS_CANCEL_TOKEN": _OPS_CANCEL_SOURCE,
                "PINVI_KOR_TRAVEL_MAP_SERVICE_TOKEN": (
                    "${KOR_TRAVEL_MAP_API_SERVICE_TOKEN:?"
                    "KOR_TRAVEL_MAP_API_SERVICE_TOKEN must be explicitly set}"
                ),
                "PINVI_KOR_TRAVEL_MAP_AI_RESEARCH_TOKEN": "${PINVI_KOR_TRAVEL_MAP_AI_RESEARCH_TOKEN:-}",
                "PINVI_KOR_TRAVEL_MAP_ADMIN_FEATURES_READ_TOKEN": (
                    "${PINVI_KOR_TRAVEL_MAP_ADMIN_FEATURES_READ_TOKEN:-}"
                ),
                "PINVI_KOR_TRAVEL_MAP_CURATION_SNAPSHOT_TOKEN": (_PINVI_CURATION_SNAPSHOT_SOURCE),
                "PINVI_KOR_TRAVEL_MAP_CURATION_CUTOVER_MAPPING_TOKEN": (
                    _PINVI_CUTOVER_MAPPING_SOURCE
                ),
                "PINVI_DATABASE_URL": (
                    "postgresql+asyncpg://${PINVI_APP_DB_USER:?PINVI_APP_DB_USER must be explicitly set}:"
                    "${PINVI_APP_DB_PASSWORD:?PINVI_APP_DB_PASSWORD must be explicitly set}"
                    "@127.0.0.1:${KOR_TRAVEL_SHARED_DB_PORT:-11000}/${PINVI_POSTGRES_DB:-pinvi}"
                ),
                "PINVI_KOR_TRAVEL_MAP_API_BASE_URL": (
                    "${PINVI_KOR_TRAVEL_MAP_API_BASE_URL:-http://127.0.0.1:"
                    "${KOR_TRAVEL_MAP_API_CONTAINER_PORT:-12701}}"
                ),
            },
        },
        _PINVI_ADMIN_BOOTSTRAP_SERVICE: {
            "image": "fixture.invalid/pinvi-api:test",
            "network_mode": "host",
            "environment": {
                "PINVI_KOR_TRAVEL_MAP_OPS_READ_TOKEN": _OPS_READ_SOURCE,
                "PINVI_KOR_TRAVEL_MAP_OPS_CANCEL_TOKEN": _OPS_CANCEL_SOURCE,
                "PINVI_DATABASE_URL": (
                    "postgresql+asyncpg://${PINVI_APP_DB_USER:?PINVI_APP_DB_USER must be explicitly set}:"
                    "${PINVI_APP_DB_PASSWORD:?PINVI_APP_DB_PASSWORD must be explicitly set}"
                    "@127.0.0.1:${KOR_TRAVEL_SHARED_DB_PORT:-11000}/${PINVI_POSTGRES_DB:-pinvi}"
                ),
            },
        },
    }
    assert not protected_services.keys() & services.keys()
    protected_services.update(deepcopy(services))
    return {
        "services": protected_services,
        "secrets": {
            "kor-travel-shared-postgres-password": {
                "environment": "KOR_TRAVEL_SHARED_POSTGRES_PASSWORD"
            },
        },
    }


def test_nontrivial_config_change_runs_candidate_transaction(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    compose_path = tmp_path / "docker-compose.yml"
    original_config: dict[str, object] = {
        "services": {
                "kor-travel-shared-postgres": {
                    "image": "postgres:16",
                    "environment": {"POSTGRES_DB": "before"},
                    "volumes": [],
                }
        }
    }
    baseline, baseline_validation = _config_transaction(
        compose_path, original_config
    )
    compose_path.write_bytes(baseline.compose_source_bytes)
    compose_path.chmod(baseline.compose_source_mode)
    candidate_transactions: list[ComposeTransactionSnapshot] = []

    monkeypatch.setattr(
        compose_service_runtime,
        "capture_transaction_unlocked",
        Mock(return_value=(baseline, baseline_validation)),
    )

    def capture_candidate(candidate, **_kwargs):  # type: ignore[no-untyped-def]
        transaction, validation = _config_transaction(compose_path, candidate)
        candidate_transactions.append(transaction)
        return validation

    monkeypatch.setattr(
        compose_service_runtime,
        "capture_candidate_transaction_unlocked",
        capture_candidate,
    )
    forward = Mock(return_value=_compose_success())
    monkeypatch.setattr(compose_service_runtime, "run", forward)

    result = DockerService()._update_container_config_unlocked(
        "kor-travel-shared-postgresql",
        ["5432:5432"],
        {"POSTGRES_DB": "after"},
        [],
        [],
        environment_snapshot=baseline.environment,
    )

    assert result["success"] is True
    candidate = candidate_transactions[0]
    assert candidate is not baseline
    assert compose_path.read_bytes() == candidate.compose_source_bytes
    assert forward.call_args.kwargs["transaction"] is candidate


def test_locked_config_transaction_revalidates_secret_semantics(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    compose_path = tmp_path / "docker-compose.yml"
    current_config: dict[str, object] = {
        "services": {
            "kor-travel-shared-postgres": {
                "image": "postgres:16",
                "environment": {
                    "DATABASE_PASSWORD": "${DATABASE_PASSWORD}",
                },
                "volumes": [],
            }
        }
    }
    baseline, baseline_validation = _config_transaction(
        compose_path,
        current_config,
    )
    compose_path.write_bytes(baseline.compose_source_bytes)
    compose_path.chmod(baseline.compose_source_mode)
    monkeypatch.setattr(
        compose_service_runtime,
        "capture_transaction_unlocked",
        Mock(return_value=(baseline, baseline_validation)),
    )
    capture_candidate = Mock(
        side_effect=AssertionError("invalid locked candidate must not be captured")
    )
    monkeypatch.setattr(
        compose_service_runtime,
        "capture_candidate_transaction_unlocked",
        capture_candidate,
    )

    result = DockerService()._update_container_config_unlocked(
        "kor-travel-shared-postgresql",
        [],
        {"DATABASE_PASSWORD": "new-literal-secret"},
        [],
        [],
        environment_snapshot=baseline.environment,
    )

    assert result["success"] is False
    assert "리터럴로 바꾸면" in result["error"]
    assert compose_path.read_bytes() == baseline.compose_source_bytes
    capture_candidate.assert_not_called()


def test_candidate_failure_restores_exact_baseline_transaction(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    compose_path = tmp_path / "docker-compose.yml"
    original_config: dict[str, object] = {
        "services": {
                "kor-travel-shared-postgres": {
                    "image": "postgres:16",
                    "environment": {"POSTGRES_DB": "before"},
                    "volumes": [],
                }
        }
    }
    baseline, baseline_validation = _config_transaction(
        compose_path, original_config
    )
    compose_path.write_bytes(baseline.compose_source_bytes)
    compose_path.chmod(baseline.compose_source_mode)
    monkeypatch.setattr(
        compose_service_runtime,
        "capture_transaction_unlocked",
        Mock(return_value=(baseline, baseline_validation)),
    )

    def capture_candidate(candidate, **_kwargs):  # type: ignore[no-untyped-def]
        return _config_transaction(compose_path, candidate)[1]

    monkeypatch.setattr(
        compose_service_runtime,
        "capture_candidate_transaction_unlocked",
        capture_candidate,
    )
    forward = Mock(
        return_value={
            **_compose_success(),
            "success": False,
            "returncode": 1,
            "stderr": "candidate failed",
        }
    )
    recovery = Mock(return_value=_compose_success())
    monkeypatch.setattr(compose_service_runtime, "run", forward)
    monkeypatch.setattr(
        compose_service_runtime,
        "_run_frozen_recovery",
        recovery,
    )

    result = DockerService()._update_container_config_unlocked(
        "kor-travel-shared-postgresql",
        ["5432:5432"],
        {"POSTGRES_DB": "after"},
        [],
        [],
        environment_snapshot=baseline.environment,
    )

    assert result["success"] is False
    assert compose_path.read_bytes() == baseline.compose_source_bytes
    assert compose_path.stat().st_mode & 0o777 == baseline.compose_source_mode
    assert recovery.call_args.kwargs["transaction"] is baseline


def test_map_services_share_single_concierge_read_key_source() -> None:
    compose = yaml.safe_load((_ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
    services_with_key = {
        service_name
        for service_name, service in compose["services"].items()
        if "KOR_TRAVEL_MAP_KOR_TRAVEL_CONCIERGE_API_KEY"
        in service.get("environment", {})
    }
    assert services_with_key == set(_MAP_FETCH_SERVICES)

    for service_name in _MAP_FETCH_SERVICES:
        environment = compose["services"][service_name]["environment"]
        assert environment["KOR_TRAVEL_MAP_KOR_TRAVEL_CONCIERGE_BASE_URL"] == (
            _CONCIERGE_BASE_URL_ENV
        )
        assert (
            environment["KOR_TRAVEL_MAP_KOR_TRAVEL_CONCIERGE_API_KEY"]
            == _CONCIERGE_API_KEY_ENV
        )

    key_lines = [
        line
        for line in (_ROOT / ".env.example").read_text(encoding="utf-8").splitlines()
        if line.startswith("KOR_TRAVEL_MAP_KOR_TRAVEL_CONCIERGE_API_KEY=")
    ]
    assert key_lines == ["KOR_TRAVEL_MAP_KOR_TRAVEL_CONCIERGE_API_KEY="]


def test_map_services_share_single_transport_service_token_source() -> None:
    """transport 내부 export token은 루트 `.env` 한 이름이 원천이고, run worker를 낳는 Map
    code-server와 가격 추이를 프록시하는 Map API에만 들어간다(webserver·daemon·UI에는 없다 — 노출 면 최소화)."""

    compose = yaml.safe_load((_ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
    services_with_token = {
        service_name
        for service_name, service in compose["services"].items()
        if "KOR_TRAVEL_MAP_KOR_TRAVEL_TRANSPORT_SERVICE_TOKEN"
        in service.get("environment", {})
    }
    assert services_with_token == set(_MAP_TRANSPORT_CONSUMER_SERVICES)
    services_with_url = {
        service_name
        for service_name, service in compose["services"].items()
        if "KOR_TRAVEL_MAP_KOR_TRAVEL_TRANSPORT_BASE_URL" in service.get("environment", {})
    }
    assert services_with_url == set(_MAP_TRANSPORT_CONSUMER_SERVICES)

    for service_name in _MAP_TRANSPORT_CONSUMER_SERVICES:
        environment = compose["services"][service_name]["environment"]
        assert environment["KOR_TRAVEL_MAP_KOR_TRAVEL_TRANSPORT_BASE_URL"] == (
            _TRANSPORT_BASE_URL_ENV
        )
        assert (
            environment["KOR_TRAVEL_MAP_KOR_TRAVEL_TRANSPORT_SERVICE_TOKEN"]
            == _TRANSPORT_SERVICE_TOKEN_ENV
        )

    token_lines = [
        line
        for line in (_ROOT / ".env.example").read_text(encoding="utf-8").splitlines()
        if line.startswith("KOR_TRAVEL_MAP_KOR_TRAVEL_TRANSPORT_SERVICE_TOKEN=")
    ]
    assert token_lines == ["KOR_TRAVEL_MAP_KOR_TRAVEL_TRANSPORT_SERVICE_TOKEN="]


def test_pinvi_api_reads_transport_exports_from_the_map_sources() -> None:
    """주유소 상세 transport 직결(2026-12-02) — pinvi-api는 Map과 **같은 원천 변수·기본값**을 자기 이름으로 받는다(새 비밀
    없음, 빈 token 허용 = PinVi 기능 꺼짐). 원천 token 값은 Map transport 소비자와 pinvi-api 밖으로 가지 않는다."""

    compose = yaml.safe_load((_ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
    services = compose["services"]
    environment = services[_PINVI_API_SERVICE]["environment"]
    assert environment["PINVI_KOR_TRAVEL_TRANSPORT_BASE_URL"] == _TRANSPORT_BASE_URL_ENV
    assert environment["PINVI_KOR_TRAVEL_TRANSPORT_SERVICE_TOKEN"] == _TRANSPORT_SERVICE_TOKEN_ENV
    for name in ("PINVI_KOR_TRAVEL_TRANSPORT_BASE_URL", "PINVI_KOR_TRAVEL_TRANSPORT_SERVICE_TOKEN"):
        assert {
            service_name
            for service_name, service in services.items()
            if name in (service.get("environment") or {})
        } == {_PINVI_API_SERVICE}, name
    assert {
        service_name
        for service_name, service in services.items()
        if any(
            "KOR_TRAVEL_MAP_KOR_TRAVEL_TRANSPORT_SERVICE_TOKEN" in str(value)
            for value in (service.get("environment") or {}).values()
        )
    } == {*_MAP_TRANSPORT_CONSUMER_SERVICES, _PINVI_API_SERVICE}
    env_example = (_ROOT / ".env.example").read_text(encoding="utf-8").splitlines()
    assert [line for line in env_example if line.startswith("PINVI_KOR_TRAVEL_TRANSPORT_")] == []


def test_pinvi_api_alone_reads_the_weather_detail_read_token() -> None:
    """장소 상세 날씨 직결(Map ADR-135·PinVi ADR-086, weather ADR-107) — 읽기 전용 token 원천
    `KOR_TRAVEL_WEATHER_SERVICE_READ_TOKEN`은 pinvi-api 하나에만, 빈 값 허용(= PinVi가 Map 경로로 읽음)으로 간다.
    관리자 token과 섞지 않는다(weather는 admin token을 이 표면에서 401로 거부한다)."""

    compose = yaml.safe_load((_ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
    services = compose["services"]
    environment = services[_PINVI_API_SERVICE]["environment"]
    assert environment["PINVI_KOR_TRAVEL_WEATHER_SERVICE_TOKEN"] == "${KOR_TRAVEL_WEATHER_SERVICE_READ_TOKEN:-}"
    assert {
        service_name
        for service_name, service in services.items()
        if any(
            "KOR_TRAVEL_WEATHER_SERVICE_READ_TOKEN" in str(value)
            for value in (service.get("environment") or {}).values()
        )
        or "PINVI_KOR_TRAVEL_WEATHER_SERVICE_TOKEN" in (service.get("environment") or {})
    } == {_PINVI_API_SERVICE}
    env_example = (_ROOT / ".env.example").read_text(encoding="utf-8").splitlines()
    assert "KOR_TRAVEL_WEATHER_SERVICE_READ_TOKEN=" in env_example
    assert [line for line in env_example if line.startswith("PINVI_KOR_TRAVEL_WEATHER_SERVICE_TOKEN")] == []


def test_transport_price_history_flag_is_map_api_only_and_off_by_default() -> None:
    """가격 추이 플래그(Map ADR-114 결정 4)는 Map API만 읽는다. 기본 false — transport T4가 배포된 뒤 켠다."""

    compose = yaml.safe_load((_ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
    holders = {
        name
        for name, service in compose["services"].items()
        if _TRANSPORT_PRICE_HISTORY_FLAG in service.get("environment", {})
    }
    assert holders == {_MAP_API_SERVICE}
    assert compose["services"][_MAP_API_SERVICE]["environment"][_TRANSPORT_PRICE_HISTORY_FLAG] == (
        f"${{{_TRANSPORT_PRICE_HISTORY_FLAG}:-false}}"
    )
    lines = (_ROOT / ".env.example").read_text(encoding="utf-8").splitlines()
    assert [line for line in lines if line.startswith(f"{_TRANSPORT_PRICE_HISTORY_FLAG}=")] == [
        f"{_TRANSPORT_PRICE_HISTORY_FLAG}=false"
    ]


def test_unverified_heritage_image_switches_default_on_and_reach_only_their_readers() -> None:
    """공공누리 유형 미확인 국가유산 이미지 스위치(Map ADR-126 개정·PinVi ADR-081, 내부 테스트 단계 한정).

    Map 쪽은 API(공개 상세에서 즉시 비움)와 code-server(run worker 적재)가 **같은 원천 변수**를 읽어야 한다 — 갈라지면
    적재와 표시가 어긋난다. legacy-dagster profile의 옛 webserver·daemon은 fetcher를 돌리지 않으므로 받지 않는다.
    PinVi 쪽은 pinvi-api만 받는다. 셋 다 기본 true(앱 기본값과 같다)이고 root `.env`의 false가 정식 공개 전 off다.
    """

    services = yaml.safe_load((_ROOT / "docker-compose.yml").read_text(encoding="utf-8"))["services"]
    env_example_lines = (_ROOT / ".env.example").read_text(encoding="utf-8").splitlines()
    for name, readers in (
        ("KOR_TRAVEL_MAP_ALLOW_UNVERIFIED_HERITAGE_IMAGES", {_MAP_API_SERVICE, *_MAP_RUN_WORKER_SERVICES}),
        ("PINVI_UNVERIFIED_HERITAGE_IMAGES_ENABLED", {_PINVI_API_SERVICE}),
    ):
        holders = {
            service_name
            for service_name, service in services.items()
            if name in (service.get("environment") or {})
        }
        assert holders == readers, name
        for service_name in readers:
            assert services[service_name]["environment"][name] == "${" + name + ":-true}", (name, service_name)
        assert [line for line in env_example_lines if line.startswith(f"{name}=")] == [f"{name}=true"], name


def test_map_tourapi_extra_service_switches_reach_only_the_run_worker() -> None:
    """TourAPI 부가 서비스 kill switch·하루 상한(Map ADR-130 — 관광사진·고캠핑·두루누비).

    적재 asset만 읽으므로 run worker를 낳는 code-server에만 간다(Map API·UI·legacy webserver·daemon은 받지 않는다).
    스위치는 Map 설정 기본값과 같은 ``true``가 compose 기본이다 — 빈 문자열은 pydantic bool 검증을 깨므로 ``:-true``여야
    한다. 상한은 빈 기본(``:-``)이 Map 코드 기본값(900)이다.
    """

    services = yaml.safe_load((_ROOT / "docker-compose.yml").read_text(encoding="utf-8"))["services"]
    env_example_lines = (_ROOT / ".env.example").read_text(encoding="utf-8").splitlines()
    for service in ("PHOTO_GALLERY", "GOCAMPING", "DURUNUBI"):
        for name, default, example in (
            (f"KOR_TRAVEL_MAP_TOURAPI_{service}_ENABLED", "true", "true"),
            (f"KOR_TRAVEL_MAP_TOURAPI_{service}_DAILY_BUDGET", "", ""),
        ):
            holders = {
                service_name
                for service_name, definition in services.items()
                if name in (definition.get("environment") or {})
            }
            assert holders == set(_MAP_RUN_WORKER_SERVICES), name
            for service_name in _MAP_RUN_WORKER_SERVICES:
                assert services[service_name]["environment"][name] == "${" + name + ":-" + default + "}", name
            assert [line for line in env_example_lines if line.startswith(f"{name}=")] == [f"{name}={example}"], name


def test_phase2_content_switches_reach_only_their_readers() -> None:
    """2차 배포 운영 스위치(Map ADR-130·131·132, PinVi ADR-082)는 읽는 서비스에만 간다.

    - 위키백과 kill switch는 Map API(공개 상세 즉시 비움)와 code-server(run worker — job이 판정 행을 지운다)가 **같은 원천
      변수**로 받는다. 갈라지면 적재와 표시가 어긋난다. run 예산은 job만 읽는다.
    - 관광사진 공개 노출 kill switch는 읽기 경로라 Map API에만, 표준데이터 kill switch·은퇴 가드 상한은 적재 asset이라
      code-server에만 간다. PinVi 쪽 위키백과 스위치는 pinvi-api만 받는다.
    - 스위치는 앱 기본값과 같은 ``:-true``(빈 값은 bool 검증을 깬다), 숫자는 빈 기본 ``:-``다 — Map 설정이
      ``env_ignore_empty``라 비면 Map 코드 기본값을 쓴다(숫자를 여기 적으면 Map 기본값과 두 정본이 된다).
    - legacy-dagster의 옛 webserver·daemon과 UI는 어느 것도 받지 않는다. 어느 이름도 비밀 가림 규칙에 걸리지 않는다.
    """

    services = yaml.safe_load((_ROOT / "docker-compose.yml").read_text(encoding="utf-8"))["services"]
    env_example_lines = (_ROOT / ".env.example").read_text(encoding="utf-8").splitlines()
    map_api_and_worker = {_MAP_API_SERVICE, *_MAP_RUN_WORKER_SERVICES}
    worker_only = set(_MAP_RUN_WORKER_SERVICES)
    for name, readers, default in (
        ("KOR_TRAVEL_MAP_WIKIPEDIA_ENABLED", map_api_and_worker, "true"),
        ("KOR_TRAVEL_MAP_WIKIPEDIA_RUN_PLACE_BUDGET", worker_only, ""),
        ("KOR_TRAVEL_MAP_TOURAPI_PHOTO_GALLERY_PUBLIC_ENABLED", {_MAP_API_SERVICE}, "true"),
        ("KOR_TRAVEL_MAP_STANDARD_CITY_PARKS_ENABLED", worker_only, "true"),
        ("KOR_TRAVEL_MAP_STANDARD_RURAL_EXPERIENCE_VILLAGES_ENABLED", worker_only, "true"),
        ("KOR_TRAVEL_MAP_STANDARD_RETIRE_MAX_ABSENT_RATIO", worker_only, ""),
        ("PINVI_WIKIPEDIA_ENABLED", {_PINVI_API_SERVICE}, "true"),
    ):
        holders = {
            service_name
            for service_name, service in services.items()
            if name in (service.get("environment") or {})
        }
        assert holders == readers, name
        for service_name in readers:
            assert services[service_name]["environment"][name] == "${" + name + ":-" + default + "}", (
                name,
                service_name,
            )
        assert [line for line in env_example_lines if line.startswith(f"{name}=")] == [f"{name}={default}"], name
        assert not is_sensitive_key(name), name


def test_unwired_wikipedia_knobs_and_the_retired_pet_budget_reach_no_service() -> None:
    """Map 코드 기본값이 운영값인 위키백과 조정값 넷과, Map이 쓰지 않는 반려동물 예산은 어느 서비스에도 가지 않는다.

    호출 간격(Wikimedia Robot policy 하한 0.2초, Map이 느린 응답 뒤 5초·Retry-After를 스스로 지킨다)·미매칭 재판정 주기·개정판
    안정 시간(정책값)·User-Agent(판·공개 저장소 URL, 이메일 금지)는 운영에서 바꿀 이유가 없다 — 바꿀 때는 Map ADR-131을 먼저
    개정한다. 반려동물(`detailPetTour2`)은 Map ADR-126 개정(2026-11-30)으로 서비스째 빠졌다.
    """

    services = yaml.safe_load((_ROOT / "docker-compose.yml").read_text(encoding="utf-8"))["services"]
    env_example = (_ROOT / ".env.example").read_text(encoding="utf-8")
    for name in (
        "KOR_TRAVEL_MAP_WIKIPEDIA_UNMATCHED_RECHECK_DAYS",
        "KOR_TRAVEL_MAP_WIKIPEDIA_REQUEST_INTERVAL_SECONDS",
        "KOR_TRAVEL_MAP_WIKIPEDIA_REVISION_SETTLE_HOURS",
        "KOR_TRAVEL_MAP_WIKIPEDIA_USER_AGENT",
        "KOR_TRAVEL_MAP_VISITKOREA_DETAIL_PET_DAILY_BUDGET",
    ):
        assert not [
            service_name
            for service_name, service in services.items()
            if name in (service.get("environment") or {})
        ], name
        assert f"{name}=" not in env_example, name


def test_pinvi_retention_switches_default_off_and_reach_only_their_readers() -> None:
    """개인정보 보존기한 파기 스위치(PinVi ADR-083, #826). 되돌릴 수 없는 삭제라 둘 다 기본 false(앱 기본값과 같다).

    두 값 모두 pinvi-api(worker)와 pinvi-dagster-code-server(예약 영수증 실패·멈춤 판정 — 두 값이 모두 켜지고 승인이 유효할
    때만 판정한다, run worker가 그 자식)가 같은 원천 변수로 받는다.
    """

    services = yaml.safe_load((_ROOT / "docker-compose.yml").read_text(encoding="utf-8"))["services"]
    env_example_lines = (_ROOT / ".env.example").read_text(encoding="utf-8").splitlines()
    for name, readers in (
        ("PINVI_RETENTION_EXECUTE_ENABLED", {_PINVI_API_SERVICE, "pinvi-dagster-code-server"}),
        ("PINVI_RETENTION_AUTO_EXECUTE_ENABLED", {_PINVI_API_SERVICE, "pinvi-dagster-code-server"}),
    ):
        holders = {
            service_name
            for service_name, service in services.items()
            if name in (service.get("environment") or {})
        }
        assert holders == readers, name
        for service_name in readers:
            assert services[service_name]["environment"][name] == "${" + name + ":-false}", (
                name,
                service_name,
            )
        assert [line for line in env_example_lines if line.startswith(f"{name}=")] == [f"{name}=false"], name


def test_map_weather_export_token_is_the_weather_admin_token_by_reference() -> None:
    """Map weather 상태 적재(Map ADR-114 2단계)의 token은 weather 자신의 `KOR_TRAVEL_WEATHER_ADMIN_TOKEN`을
    **참조로만** 받는다(새 비밀·리터럴 없음). run worker를 낳는 code-server에만 있고 Map API·UI·webserver·daemon에는
    없다. 인증 header는 Map 기본값(`X-Admin-Token`)을 쓰므로 Manager가 두지 않는다."""

    compose = yaml.safe_load((_ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
    for key in ("KOR_TRAVEL_MAP_KOR_TRAVEL_WEATHER_SERVICE_TOKEN", "KOR_TRAVEL_MAP_KOR_TRAVEL_WEATHER_BASE_URL"):
        holders = {name for name, service in compose["services"].items() if key in service.get("environment", {})}
        assert holders == set(_MAP_RUN_WORKER_SERVICES), key
    for service_name in _MAP_RUN_WORKER_SERVICES:
        environment = compose["services"][service_name]["environment"]
        assert environment["KOR_TRAVEL_MAP_KOR_TRAVEL_WEATHER_SERVICE_TOKEN"] == _WEATHER_SERVICE_TOKEN_ENV
    # weather 자신이 받는 원천 변수와 같은 이름이다 — 이름이 갈라지면 두 값이 어긋난다.
    assert "${KOR_TRAVEL_WEATHER_ADMIN_TOKEN:" in (
        compose["services"]["kor-travel-weather-api"]["environment"]["KOR_TRAVEL_WEATHER_ADMIN_TOKEN"]
    )
    assert not any(
        "KOR_TRAVEL_MAP_KOR_TRAVEL_WEATHER_AUTH_HEADER" in service.get("environment", {})
        for service in compose["services"].values()
    )
    example = (_ROOT / ".env.example").read_text(encoding="utf-8").splitlines()
    assert not [line for line in example if line.startswith("KOR_TRAVEL_MAP_KOR_TRAVEL_WEATHER_SERVICE_TOKEN=")]


def test_map_weather_export_timeout_reaches_only_the_run_worker_and_defaults_in_map() -> None:
    """weather export read timeout은 run worker를 낳는 code-server에만 있고, 비면 Map이 기본값을 정한다.

    Map 설정은 `env_ignore_empty`라 빈 값을 무시한다 — Manager가 숫자 기본값을 두면 Map 기본값과 두 정본이 된다.
    `.env.example`에는 주석으로만 둔다(운영값은 root `.env`)."""

    key = "KOR_TRAVEL_MAP_KOR_TRAVEL_WEATHER_TIMEOUT_SECONDS"
    compose = yaml.safe_load((_ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
    holders = {name for name, service in compose["services"].items() if key in service.get("environment", {})}
    assert holders == set(_MAP_RUN_WORKER_SERVICES)
    for service_name in _MAP_RUN_WORKER_SERVICES:
        assert compose["services"][service_name]["environment"][key] == f"${{{key}:-}}"
    lines = (_ROOT / ".env.example").read_text(encoding="utf-8").splitlines()
    assert not [line for line in lines if line.startswith(f"{key}=")]
    assert [line for line in lines if line.strip().startswith(f"#   {key}=")] == [f"#   {key}="]


def test_concierge_ui_uses_canonical_production_command_and_auth_allowlist() -> None:
    compose = yaml.safe_load((_ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
    service = compose["services"][_CONCIERGE_UI_SERVICE]
    environment = service["environment"]
    api_environment = compose["services"]["kor-travel-concierge-api"]["environment"]

    assert "env_file" not in service
    assert service["command"] == [
        "sh",
        "-ec",
        (
            '[ -n "$$KTC_ADMIN_PASSWORD_HASH" ] && [ -n "$$KTC_UI_SESSION_SECRET" ] && '
            '[ "$${#KTC_UI_SESSION_SECRET}" -ge 32 ] && [ -n "$$KTC_ADMIN_PROXY_SECRET" ] && '
            '[ "$${#KTC_ADMIN_PROXY_SECRET}" -ge 32 ] || { echo "FATAL concierge-ui auth env invalid" >&2; exit 1; }; '
            "npm run build && exec npm run start -- -H 0.0.0.0 -p "
            "${KOR_TRAVEL_CONCIERGE_UI_PORT:-12605}"
        ),
    ]
    assert environment == {
        "BACKEND_ORIGIN": _CONCIERGE_UI_BACKEND_ORIGIN,
        "BACKEND_API_KEY": _CONCIERGE_UI_BACKEND_API_KEY,
        "KTC_VWORLD_BROWSER_KEY": _CONCIERGE_UI_VWORLD_KEY,
        "KTC_ADMIN_USERNAME": (
            "${KOR_TRAVEL_CONCIERGE_UI_ADMIN_USERNAME:?"
            "KOR_TRAVEL_CONCIERGE_UI_ADMIN_USERNAME must be explicitly set}"
        ),
        "KTC_ADMIN_PASSWORD_HASH": (
            "${KOR_TRAVEL_CONCIERGE_UI_ADMIN_PASSWORD_HASH:?"
            "KOR_TRAVEL_CONCIERGE_UI_ADMIN_PASSWORD_HASH must be explicitly set}"
        ),
        "KTC_UI_SESSION_SECRET": (
            "${KOR_TRAVEL_CONCIERGE_UI_SESSION_SECRET:?"
            "KOR_TRAVEL_CONCIERGE_UI_SESSION_SECRET must be explicitly set}"
        ),
        "KTC_ADMIN_PROXY_SECRET": (
            "${KOR_TRAVEL_CONCIERGE_UI_ADMIN_PROXY_SECRET:?"
            "KOR_TRAVEL_CONCIERGE_UI_ADMIN_PROXY_SECRET must be explicitly set}"
        ),
        "KTC_UI_TRUST_FORWARDED_IPS": (
            "${KOR_TRAVEL_CONCIERGE_UI_TRUST_FORWARDED_IPS:-false}"
        ),
        "KTC_UI_PUBLIC_ORIGINS": "${KOR_TRAVEL_CONCIERGE_UI_PUBLIC_ORIGINS:-}",
        "NEXT_PUBLIC_API_BASE_URL": "${KOR_TRAVEL_CONCIERGE_UI_PUBLIC_API_BASE_URL:-}",
        # 운영 콘솔 실시간 채널(concierge T-221): BFF ticket 발급 — API와 같은 비밀·같은 허용 origin.
        "KT_OPS_LIVE_TICKET_SECRET": "${KT_OPS_LIVE_TICKET_SECRET_CONCIERGE:-}",
        # 이행 별칭(concierge가 정본 이름을 읽기 전까지) — 같은 root 값.
        "KT_OPS_LIVE_ALLOWED_ORIGINS": "${KTDM_PROD_URL_CONCIERGE:-}",
        "KTC_OPS_LIVE_URL": "${KOR_TRAVEL_CONCIERGE_UI_OPS_LIVE_URL:-}",
    }
    assert api_environment["KT_OPS_LIVE_TICKET_SECRET"] == environment["KT_OPS_LIVE_TICKET_SECRET"]
    assert api_environment["KT_OPS_LIVE_ALLOWED_ORIGINS"] == environment["KT_OPS_LIVE_ALLOWED_ORIGINS"]
    assert api_environment["KTC_ADMIN_PROXY_SECRET"] == environment[
        "KTC_ADMIN_PROXY_SECRET"
    ]
    assert api_environment["APP_ENV"] == "${KOR_TRAVEL_CONCIERGE_APP_ENV:-local}"
    assert api_environment["API_AUTH_ENABLED"] == (
        "${KOR_TRAVEL_CONCIERGE_API_AUTH_ENABLED:-false}"
    )
    assert api_environment["API_KEYS"] == "${KOR_TRAVEL_CONCIERGE_API_KEYS:-}"
    for name in (
        "GEMINI_API_KEY",
        "DEEPSEEK_API_KEY",
        "GOOGLE_PLACES_API_KEY",
        "KAKAO_REST_API_KEY",
        "NAVER_CLIENT_SECRET",
        "YOUTUBE_API_KEY",
    ):
        assert name not in environment

    env_example = (_ROOT / ".env.example").read_text(encoding="utf-8").splitlines()
    assert {
        line
        for line in env_example
        if line.startswith(
            (
                "KOR_TRAVEL_CONCIERGE_BACKEND_API_KEY=",
                "KOR_TRAVEL_CONCIERGE_API_KEYS=",
                "KOR_TRAVEL_CONCIERGE_APP_ENV=",
                "KOR_TRAVEL_CONCIERGE_API_AUTH_ENABLED=",
                "KOR_TRAVEL_CONCIERGE_UI_ADMIN_USERNAME=",
                "KOR_TRAVEL_CONCIERGE_UI_ADMIN_PASSWORD_HASH=",
                "KOR_TRAVEL_CONCIERGE_UI_SESSION_SECRET=",
                "KOR_TRAVEL_CONCIERGE_UI_ADMIN_PROXY_SECRET=",
                "KOR_TRAVEL_CONCIERGE_UI_TRUST_FORWARDED_IPS=",
                "KOR_TRAVEL_CONCIERGE_UI_PUBLIC_ORIGINS=",
                "KOR_TRAVEL_CONCIERGE_UI_PUBLIC_API_BASE_URL=",
                "KOR_TRAVEL_CONCIERGE_UI_VWORLD_SERVICE_KEY=",
            )
        )
    } == {
        "KOR_TRAVEL_CONCIERGE_BACKEND_API_KEY=",
        "KOR_TRAVEL_CONCIERGE_API_KEYS=",
        "KOR_TRAVEL_CONCIERGE_APP_ENV=production",
        "KOR_TRAVEL_CONCIERGE_API_AUTH_ENABLED=true",
        "KOR_TRAVEL_CONCIERGE_UI_ADMIN_USERNAME=admin",
        "KOR_TRAVEL_CONCIERGE_UI_ADMIN_PASSWORD_HASH=",
        "KOR_TRAVEL_CONCIERGE_UI_SESSION_SECRET=",
        "KOR_TRAVEL_CONCIERGE_UI_ADMIN_PROXY_SECRET=",
        "KOR_TRAVEL_CONCIERGE_UI_TRUST_FORWARDED_IPS=false",
        "KOR_TRAVEL_CONCIERGE_UI_PUBLIC_ORIGINS=",
        "KOR_TRAVEL_CONCIERGE_UI_PUBLIC_API_BASE_URL=",
        "KOR_TRAVEL_CONCIERGE_UI_VWORLD_SERVICE_KEY=",
    }


def test_retired_map_provider_settings_are_gone() -> None:
    compose = yaml.safe_load((_ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
    seen_environments = 0
    seen_sources = 0
    for service_name, service in compose["services"].items():
        environment = service.get("environment") or {}
        if not isinstance(environment, dict):
            continue
        seen_environments += 1
        sources = {
            source
            for value in environment.values()
            if isinstance(value, str)
            for source in _COMPOSE_INTERPOLATION_SOURCE.findall(value)
        }
        seen_sources += len(sources)
        leftover = sorted(
            name
            for name in set(environment) | sources
            if name.startswith(_RETIRED_MAP_PROVIDER_ENV_PREFIXES)
        )
        assert not leftover, f"{service_name}에 퇴역한 Map provider 설정이 남았다: {leftover}"
    assert seen_environments, "environment를 가진 서비스를 하나도 보지 못했다"
    # 보간 원천을 하나도 못 봤다면 정규식이 값 모양과 어긋난 것이다 — 원천 검사가 공허하게 초록이 된다.
    assert seen_sources, "environment 값에서 `${...}` 보간 원천을 하나도 보지 못했다"

    env_example_lines = (_ROOT / ".env.example").read_text(encoding="utf-8").splitlines()
    assert not [
        line for line in env_example_lines if line.startswith(_RETIRED_MAP_PROVIDER_ENV_PREFIXES)
    ]


def test_map_api_excludes_removed_provider_runtime_credentials() -> None:
    compose = yaml.safe_load((_ROOT / "docker-compose.yml").read_text(encoding="utf-8"))

    api_environment = compose["services"][_MAP_API_SERVICE]["environment"]
    assert _FORBIDDEN_MAP_API_PROVIDER_ENV_NAMES.isdisjoint(api_environment)


def test_map_api_provider_denylist_covers_current_provider_names() -> None:
    assert {
        "KOR_TRAVEL_MAP_KAKAO_LOCAL_REST_API_KEY",
        "KOR_TRAVEL_MAP_NAVER_SEARCH_CLIENT_ID",
        "KOR_TRAVEL_MAP_NAVER_SEARCH_CLIENT_SECRET",
        "KOR_TRAVEL_MAP_GOOGLE_PLACES_API_KEY",
    } <= _CODE_FORBIDDEN_MAP_API_PROVIDER_ENV_NAMES


def test_map_features_routes_are_explicitly_enabled_only_for_map_api() -> None:
    compose = yaml.safe_load((_ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
    services = compose["services"]
    env_name = "KOR_TRAVEL_MAP_API_FEATURES_ROUTES_ENABLED"

    assert services[_MAP_API_SERVICE]["environment"][env_name] == "true"
    assert {
        service_name
        for service_name, service in services.items()
        if env_name in service.get("environment", {})
    } == {_MAP_API_SERVICE}


def _map_collector_credentials_sourced_from_their_own_name() -> set[str]:
    """Map 수집 서비스가 **자기 이름에서** 값을 길어 오는 credential 이름.

    목록을 손으로 적지 않는 이유는 2026-09-19에 그 목록이 낡았기 때문이다 —
    compose에 `KOR_TRAVEL_MAP_SEOUL_OPEN_DATA_API_KEY`를 배선하고 그것을 강제하는
    검사까지 넣었는데, **운영자가 값을 채우는 자리**인 `.env.example`과 이 검사의
    고정 목록은 그대로였다. 다음 키에서 같은 자리를 또 빠뜨리지 않으려면 선언에서
    유도해야 한다.

    "자기 이름에서 길어 온다"가 판정 기준인 이유: `KOR_TRAVEL_MAP_DATA_GO_KR_
    SERVICE_KEY`처럼 **다른 이름**(`KRTOUR_MAP_*`)을 원천으로 쓰는 키는 이 파일의
    placeholder 대상이 아니다. 그 키들은 오히려
    `_FORBIDDEN_MAP_API_PROVIDER_ENV_NAMES`가 **없어야 한다**고 센다.
    """

    compose = yaml.safe_load((_ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
    services = compose["services"]
    names: set[str] = set()
    # code-server가 run worker의 부모다(공용 plane). transport token처럼 code-server에만 가는
    # credential도 운영자가 채울 자리이므로 함께 센다.
    for service_name in (*_MAP_RUN_WORKER_SERVICES, _MAP_DAGSTER_SERVICE, _MAP_DAGSTER_DAEMON_SERVICE):
        environment = services[service_name].get("environment") or {}
        for key, value in environment.items():
            if not key.endswith(("_API_KEY", "_SERVICE_KEY", "_TOKEN")):
                continue
            if str(value).startswith("${" + key + ":-"):
                names.add(key)
    return names


def test_map_provider_credentials_have_empty_env_example_placeholders() -> None:
    env_example_lines = (_ROOT / ".env.example").read_text(encoding="utf-8").splitlines()
    declared = _map_collector_credentials_sourced_from_their_own_name()
    # 검사가 공허하지 않은지 — 유도가 0건이면 아래 루프가 아무것도 세지 않는다.
    assert len(declared) >= 3, f"유도된 credential이 너무 적다: {sorted(declared)}"
    missing = sorted(
        key
        for key in declared
        if [line for line in env_example_lines if line.startswith(f"{key}=")]
        != [f"{key}="]
    )
    assert not missing, (
        "compose가 수집 서비스에 넘기는 credential인데 `.env.example`에 빈 "
        f"placeholder가 없다(운영자가 채울 자리를 모른다): {missing}"
    )
    for key in _FORBIDDEN_MAP_API_PROVIDER_ENV_NAMES:
        assert not any(line.startswith(f"{key}=") for line in env_example_lines)


def test_map_pinvi_ops_principal_is_api_only_and_uses_single_secret_source() -> None:
    compose = yaml.safe_load((_ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
    services = compose["services"]
    map_environment = services[_MAP_API_SERVICE]["environment"]
    pinvi_environment = services[_PINVI_API_SERVICE]["environment"]

    assert map_environment["KOR_TRAVEL_MAP_API_OPS_READ_TOKEN"] == _OPS_READ_SOURCE
    assert map_environment["KOR_TRAVEL_MAP_API_OPS_CANCEL_TOKEN"] == _OPS_CANCEL_SOURCE
    assert map_environment["KOR_TRAVEL_MAP_API_OPS_FIXTURE_TOKEN"] == _OPS_FIXTURE_SOURCE
    assert map_environment["KOR_TRAVEL_MAP_API_OPS_PRINCIPAL_REQUIRED"] == (
        "${KOR_TRAVEL_MAP_API_OPS_PRINCIPAL_REQUIRED:?"
        "KOR_TRAVEL_MAP_API_OPS_PRINCIPAL_REQUIRED must be explicitly set}"
    )
    assert pinvi_environment["PINVI_KOR_TRAVEL_MAP_OPS_READ_TOKEN"] == _OPS_READ_SOURCE
    assert pinvi_environment["PINVI_KOR_TRAVEL_MAP_OPS_CANCEL_TOKEN"] == _OPS_CANCEL_SOURCE
    assert (
        map_environment["KOR_TRAVEL_MAP_API_PINVI_CURATION_SNAPSHOT_TOKEN_SHA256"]
        == _CURATION_SNAPSHOT_DIGEST_SOURCE
    )
    assert (
        map_environment[
            "KOR_TRAVEL_MAP_API_PINVI_CURATION_CUTOVER_MAPPING_TOKEN_SHA256"
        ]
        == _CURATION_CUTOVER_MAPPING_DIGEST_SOURCE
    )
    assert (
        pinvi_environment["PINVI_KOR_TRAVEL_MAP_CURATION_SNAPSHOT_TOKEN"]
        == _PINVI_CURATION_SNAPSHOT_SOURCE
    )
    assert (
        pinvi_environment["PINVI_KOR_TRAVEL_MAP_CURATION_CUTOVER_MAPPING_TOKEN"]
        == _PINVI_CUTOVER_MAPPING_SOURCE
    )
    assert (
        pinvi_environment["PINVI_KOR_TRAVEL_MAP_ADMIN_BASE_URL"]
        == _PINVI_MAP_BASE_URL_SOURCE
    )
    assert pinvi_environment["PINVI_ENVIRONMENT"] == (
        "${PINVI_ENVIRONMENT:?PINVI_ENVIRONMENT must be explicitly set}"
    )


def test_manual_feature_create_credential_is_split_between_map_api_and_ui() -> None:
    compose = yaml.safe_load((_ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
    services = compose["services"]
    map_api = services[_MAP_API_SERVICE]["environment"]
    map_ui = services[_MAP_UI_SERVICE]["environment"]

    assert map_api["KOR_TRAVEL_MAP_API_ADMIN_FEATURE_CREATE_TOKEN_SHA256"] == (
        _FEATURE_CREATE_TOKEN_DIGEST_SOURCE
    )
    assert map_ui["KOR_TRAVEL_MAP_ADMIN_FEATURE_CREATE_TOKEN"] == (
        _FEATURE_CREATE_TOKEN_SOURCE
    )
    assert "KOR_TRAVEL_MAP_ADMIN_FEATURE_CREATE_TOKEN" not in map_api
    assert "KOR_TRAVEL_MAP_API_ADMIN_FEATURE_CREATE_TOKEN_SHA256" not in map_ui
    assert {
        service_name
        for service_name, service in services.items()
        if "KOR_TRAVEL_MAP_API_ADMIN_FEATURE_CREATE_TOKEN_SHA256"
        in service.get("environment", {})
    } == {_MAP_API_SERVICE}
    assert {
        service_name
        for service_name, service in services.items()
        if "KOR_TRAVEL_MAP_ADMIN_FEATURE_CREATE_TOKEN"
        in service.get("environment", {})
    } == {_MAP_UI_SERVICE}

    assert {
        service_name
        for service_name, service in services.items()
        if "KOR_TRAVEL_MAP_API_OPS_READ_TOKEN" in service.get("environment", {})
        or "KOR_TRAVEL_MAP_API_OPS_CANCEL_TOKEN" in service.get("environment", {})
        or "KOR_TRAVEL_MAP_API_OPS_FIXTURE_TOKEN" in service.get("environment", {})
        or "KOR_TRAVEL_MAP_API_OPS_PRINCIPAL_REQUIRED" in service.get("environment", {})
    } == {_MAP_API_SERVICE}
    assert {
        service_name
        for service_name, service in services.items()
        if "PINVI_KOR_TRAVEL_MAP_OPS_READ_TOKEN" in service.get("environment", {})
        or "PINVI_KOR_TRAVEL_MAP_OPS_CANCEL_TOKEN" in service.get("environment", {})
    } == {_PINVI_API_SERVICE, _PINVI_ADMIN_BOOTSTRAP_SERVICE}
    assert {
        service_name
        for service_name, service in services.items()
        if "KOR_TRAVEL_MAP_API_PINVI_CURATION_SNAPSHOT_TOKEN_SHA256"
        in service.get("environment", {})
        or "KOR_TRAVEL_MAP_API_PINVI_CURATION_CUTOVER_MAPPING_TOKEN_SHA256"
        in service.get("environment", {})
    } == {_MAP_API_SERVICE}
    assert {
        service_name
        for service_name, service in services.items()
        if "PINVI_KOR_TRAVEL_MAP_CURATION_SNAPSHOT_TOKEN"
        in service.get("environment", {})
        or "PINVI_KOR_TRAVEL_MAP_CURATION_CUTOVER_MAPPING_TOKEN"
        in service.get("environment", {})
    } == {_PINVI_API_SERVICE}


def test_pinvi_api_receives_the_telegram_admin_chat_id() -> None:
    """PinVi 운영(Admin/CPO) 알림 chat id는 pinvi-api만 받고, 빈 값이 기본이다.

    PinVi `deliver_admin_notification`은 시스템 봇 token이나 이 chat id가 비면 `skipped`로 끝낸다 — 빈 기본값(`:-`)은
    배선 전(이름 없음 → 앱 기본 "")과 같은 꺼짐이고 기동을 막지 않는다. 값은 root `.env`가 정본이다.
    """

    services = yaml.safe_load((_ROOT / "docker-compose.yml").read_text(encoding="utf-8"))["services"]
    name = "PINVI_TELEGRAM_ADMIN_CHAT_ID"
    assert services[_PINVI_API_SERVICE]["environment"][name] == "${" + name + ":-}"
    assert services[_PINVI_API_SERVICE]["environment"]["PINVI_TELEGRAM_BOT_TOKEN_DEFAULT"] == (
        "${PINVI_TELEGRAM_BOT_TOKEN_DEFAULT:-}"
    )
    assert {
        service_name
        for service_name, service in services.items()
        if name in (service.get("environment") or {})
    } == {_PINVI_API_SERVICE}
    env_example_lines = (_ROOT / ".env.example").read_text(encoding="utf-8").splitlines()
    assert [line for line in env_example_lines if line.startswith(f"{name}=")] == [f"{name}="]


def test_pinvi_api_reuses_the_map_service_token_for_transport() -> None:
    """PinVi ADR-076 / Map ADR-114 — pinvi-api는 Map API와 **같은** service token 변수를 필수로 받는다.

    두 번째 비밀을 만들지 않고, 빈 값으로 기동하지 않는다(`:?`). 이 사본을 받는 서비스는 Map API와
    pinvi-api 둘뿐이다. transport 플래그는 기본 켜짐이고 빈 값도 켜짐으로 읽힌다(`:-`).
    """

    compose = yaml.safe_load((_ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
    services = compose["services"]
    map_source = services[_MAP_API_SERVICE]["environment"]["KOR_TRAVEL_MAP_API_SERVICE_TOKEN"]
    pinvi_environment = services[_PINVI_API_SERVICE]["environment"]

    assert pinvi_environment["PINVI_KOR_TRAVEL_MAP_SERVICE_TOKEN"] == map_source
    assert map_source.startswith("${KOR_TRAVEL_MAP_API_SERVICE_TOKEN:?")
    assert pinvi_environment["PINVI_KOR_TRAVEL_MAP_TRANSPORT_ENABLED"] == (
        "${PINVI_KOR_TRAVEL_MAP_TRANSPORT_ENABLED:-true}"
    )
    # 지도 날씨 레이어(PinVi #600)는 기본 꺼짐이다 — Map weather 상태 적재가 채워진 뒤 켠다.
    assert pinvi_environment["PINVI_KOR_TRAVEL_MAP_WEATHER_ENABLED"] == (
        "${PINVI_KOR_TRAVEL_MAP_WEATHER_ENABLED:-false}"
    )
    assert {
        service_name
        for service_name, service in services.items()
        if "PINVI_KOR_TRAVEL_MAP_WEATHER_ENABLED" in (service.get("environment") or {})
    } == {_PINVI_API_SERVICE}
    # 장소 상세 카드 containing-areas(Map 국립공원·보호지역). PinVi 앱 기본값은 false지만 운영은 켠다(소유자 2026-11-28) —
    # 빈 값도 켜짐으로 읽히고(`:-`), root `.env`의 false가 kill switch다. pinvi-api만 받는다.
    assert pinvi_environment["PINVI_MAP_CONTAINING_AREAS_ENABLED"] == "${PINVI_MAP_CONTAINING_AREAS_ENABLED:-true}"
    assert {
        service_name
        for service_name, service in services.items()
        if "PINVI_MAP_CONTAINING_AREAS_ENABLED" in (service.get("environment") or {})
    } == {_PINVI_API_SERVICE}
    # 공공누리 제2·4유형 이미지 표시(PinVi ADR-080, #818). 비상업 서비스인 동안 켠다(소유자 2026-11-29) — 앱 기본값과
    # 같은 true이고 상용화 시 root `.env`의 false로 숨긴다. pinvi-api만 받는다.
    assert pinvi_environment["PINVI_KOGL_NONCOMMERCIAL_IMAGES_ENABLED"] == (
        "${PINVI_KOGL_NONCOMMERCIAL_IMAGES_ENABLED:-true}"
    )
    assert {
        service_name
        for service_name, service in services.items()
        if "PINVI_KOGL_NONCOMMERCIAL_IMAGES_ENABLED" in (service.get("environment") or {})
    } == {_PINVI_API_SERVICE}
    # 선택 재정의 timeout 셋 — 기본값은 PinVi 앱 기본값(3·1·5초)과 같고 빈 값이 되지 않는다(`:-`).
    for name, default in (
        ("PINVI_KOR_TRAVEL_MAP_WEATHER_TIMEOUT_SECONDS", "3"),
        ("PINVI_KOR_TRAVEL_MAP_WEATHER_CONNECT_TIMEOUT_SECONDS", "1"),
        ("PINVI_KOR_TRAVEL_MAP_WEATHER_REQUEST_BUDGET_SECONDS", "5"),
        # 동시 호출 상한 둘(T-READ-MGR-07) — 앱 기본값(2)이 아니라 배포값 16을 compose가 늘 준다.
        ("PINVI_KOR_TRAVEL_MAP_TRANSPORT_MAX_CONCURRENCY", "16"),
        ("PINVI_KOR_TRAVEL_MAP_WEATHER_MAX_CONCURRENCY", "16"),
    ):
        assert pinvi_environment[name] == f"${{{name}:-{default}}}", name
    assert {
        service_name
        for service_name, service in services.items()
        if any(
            "KOR_TRAVEL_MAP_API_SERVICE_TOKEN" in str(value)
            for value in (service.get("environment") or {}).values()
        )
    } == {_MAP_API_SERVICE, _PINVI_API_SERVICE}
    env_example_lines = (_ROOT / ".env.example").read_text(encoding="utf-8").splitlines()
    assert "PINVI_KOR_TRAVEL_MAP_TRANSPORT_ENABLED=true" in env_example_lines
    assert [line for line in env_example_lines if line.startswith("PINVI_MAP_CONTAINING_AREAS_ENABLED=")] == [
        "PINVI_MAP_CONTAINING_AREAS_ENABLED=true"
    ]
    assert [line for line in env_example_lines if line.startswith("PINVI_KOGL_NONCOMMERCIAL_IMAGES_ENABLED=")] == [
        "PINVI_KOGL_NONCOMMERCIAL_IMAGES_ENABLED=true"
    ]
    assert [line for line in env_example_lines if line.startswith("PINVI_KOR_TRAVEL_MAP_WEATHER_ENABLED=")] == [
        "PINVI_KOR_TRAVEL_MAP_WEATHER_ENABLED=false"
    ]
    # timeout·동시 호출 상한 재정의는 주석으로만 보인다 — 값을 두면 그것을 베낀 `.env`가 compose 기본값을 가린다.
    for name, default in (
        ("PINVI_KOR_TRAVEL_MAP_WEATHER_TIMEOUT_SECONDS", "3"),
        ("PINVI_KOR_TRAVEL_MAP_WEATHER_CONNECT_TIMEOUT_SECONDS", "1"),
        ("PINVI_KOR_TRAVEL_MAP_WEATHER_REQUEST_BUDGET_SECONDS", "5"),
        # 동시 호출 상한 둘(T-READ-MGR-07) — 앱 기본값(2)이 아니라 배포값 16을 compose가 늘 준다.
        ("PINVI_KOR_TRAVEL_MAP_TRANSPORT_MAX_CONCURRENCY", "16"),
        ("PINVI_KOR_TRAVEL_MAP_WEATHER_MAX_CONCURRENCY", "16"),
    ):
        assert f"#   {name}={default}" in env_example_lines, name
        assert not any(line.startswith(f"{name}=") for line in env_example_lines), name
    assert not any(
        line.startswith("PINVI_KOR_TRAVEL_MAP_SERVICE_TOKEN=") for line in env_example_lines
    )


def test_c6c_env_example_separates_runtime_and_manager_only_credentials() -> None:
    env_example_lines = (_ROOT / ".env.example").read_text(encoding="utf-8").splitlines()
    assert "KTDM_DEPLOYMENT_ENVIRONMENT=local" in env_example_lines
    assert "COMPOSE_PROJECT_NAME=kor-travel-local" in env_example_lines
    assert "PINVI_ENVIRONMENT=development" in env_example_lines
    assert "KTDM_C6C_CONTRACT_GENERATION=c6c-ops-v1" in env_example_lines
    for key in (
        "KOR_TRAVEL_MAP_API_OPS_READ_TOKEN",
        "KOR_TRAVEL_MAP_API_OPS_CANCEL_TOKEN",
        "KOR_TRAVEL_MAP_API_OPS_FIXTURE_TOKEN",
        "PINVI_KOR_TRAVEL_MAP_CURATION_SNAPSHOT_TOKEN",
        "PINVI_KOR_TRAVEL_MAP_CURATION_CUTOVER_MAPPING_TOKEN",
    ):
        assert [line for line in env_example_lines if line.startswith(f"{key}=")] == [
            f"{key}="
        ]
    assert "KOR_TRAVEL_MAP_API_OPS_PRINCIPAL_REQUIRED=false" in env_example_lines
    assert not any(
        line.startswith("PINVI_KOR_TRAVEL_MAP_OPS_") for line in env_example_lines
    )
    assert "KOR_TRAVEL_MAP_UI_ADMIN_USERNAME=admin" in env_example_lines
    for key in (
        "KOR_TRAVEL_MAP_UI_ADMIN_PASSWORD_HASH",
        "KOR_TRAVEL_MAP_UI_SESSION_SECRET",
    ):
        assert [line for line in env_example_lines if line.startswith(f"{key}=")] == [
            f"{key}="
        ]
    manager_only_names = {
        "KTDM_C6C_MAP_UI_ADMIN_PASSWORD",
        "KTDM_C6C_PINVI_ADMIN_EMAIL",
        "KTDM_C6C_PINVI_ADMIN_PASSWORD",
    }
    for name in manager_only_names:
        assert any(line.startswith(f"{name}=") for line in env_example_lines)

    compose = yaml.safe_load((_ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
    map_ui_environment = compose["services"][_MAP_UI_SERVICE]["environment"]
    for key in (
        "KOR_TRAVEL_MAP_UI_ADMIN_USERNAME",
        "KOR_TRAVEL_MAP_UI_ADMIN_PASSWORD_HASH",
        "KOR_TRAVEL_MAP_UI_SESSION_SECRET",
    ):
        assert map_ui_environment[key] == f"${{{key}:?{key} must be explicitly set}}"
        assert {
            service_name
            for service_name, service in compose["services"].items()
            if key in service.get("environment", {})
        } == {_MAP_UI_SERVICE}
    assert all(
        name not in service.get("environment", {})
        for service in compose["services"].values()
        for name in manager_only_names
    )


def test_map_ui_trust_proxy_headers_is_forwarded_with_a_fail_closed_default() -> None:
    """root `.env`의 `KOR_TRAVEL_MAP_UI_TRUST_PROXY_HEADERS`가 Map UI 컨테이너까지 간다.

    빠지면 Map UI 로그인 실패 제한이 모든 요청을 버킷 `local` 하나로 묶는다(누가 틀려도 관리자가 잠긴다).
    root `.env`에 없을 때는 `0`(XFF 불신)으로 떨어져야 한다 — 기본값이 신뢰가 되면 12705에 직접 닿는
    클라이언트가 X-Forwarded-For로 제한을 우회한다. `:?`로 막으면 키가 없는 기존 `.env`의 compose가 깨진다.
    """

    key = "KOR_TRAVEL_MAP_UI_TRUST_PROXY_HEADERS"
    compose = yaml.safe_load((_ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
    assert compose["services"][_MAP_UI_SERVICE]["environment"][key] == f"${{{key}:-0}}"
    # Map UI 전용 설정이다 — 다른 서비스로 새지 않는다.
    assert {
        service_name
        for service_name, service in compose["services"].items()
        if key in service.get("environment", {})
    } == {_MAP_UI_SERVICE}
    # 빌드 인자로 굽지 않는다(런타임 설정, 이미지 재빌드 없이 바꾼다).
    assert key not in compose["services"][_MAP_UI_SERVICE]["build"]["args"]
    env_example_lines = (_ROOT / ".env.example").read_text(encoding="utf-8").splitlines()
    assert [line for line in env_example_lines if line.startswith(f"{key}=")] == [f"{key}=0"]


def test_update_container_config_recreates_with_compose_and_preserves_host_network(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    compose_config: dict[str, object] = {
        "services": {
            "rustfs": {
                "image": "rustfs/rustfs:latest",
                "network_mode": "${KTDM_DOCKER_NETWORK_MODE:-host}",
                "environment": {"RUSTFS_ACCESS_KEY": "${RUSTFS_ACCESS_KEY:-rustfsadmin}"},
                "volumes": ["${RUSTFS_DATA_DIR:-/tmp/rustfs}:/data"],
            }
        }
    }
    service, compose_path, compose_run = _prepare_candidate_transaction(
        tmp_path, monkeypatch, compose_config
    )
    baseline, baseline_validation = _config_transaction(compose_path, compose_config)
    monkeypatch.setattr(
        compose_service_runtime,
        "capture_transaction_unlocked",
        Mock(return_value=(baseline, baseline_validation)),
    )

    def capture_candidate(candidate, **_kwargs):  # type: ignore[no-untyped-def]
        return _config_transaction(compose_path, candidate)[1]

    monkeypatch.setattr(
        compose_service_runtime,
        "capture_candidate_transaction_unlocked",
        capture_candidate,
    )
    compose_run.return_value = _compose_success()

    result = service.update_container_config(
        "rustfs",
        ["${RUSTFS_API_PORT:-12101}:${RUSTFS_API_CONTAINER_PORT:-12101}"],
        {"RUSTFS_ACCESS_KEY": "${RUSTFS_ACCESS_KEY:-rustfsadmin}"},
        ["${RUSTFS_DATA_DIR:-/tmp/rustfs}:/data"],
        [],
    )

    assert result["success"] is True
    saved_service = yaml.safe_load(compose_path.read_text(encoding="utf-8"))["services"][
        "rustfs"
    ]
    assert saved_service["network_mode"] == "${KTDM_DOCKER_NETWORK_MODE:-host}"
    assert "networks" not in saved_service
    assert compose_run.call_args_list[0].args == (
        ["up", "-d", "--force-recreate", "--no-deps", "rustfs"],
    )
    assert compose_run.call_args_list[0].kwargs["capture_output"] is True
    assert compose_run.call_args_list[0].kwargs["mutation_capability"] is not None
    assert compose_run.call_args_list[1].args == (["run", "--rm", "rustfs-init"],)
    assert compose_run.call_args_list[1].kwargs["mutation_capability"] is not None


def test_update_container_config_switches_to_compose_networks_when_requested(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    compose_config: dict[str, object] = {
        "services": {
            "kor-travel-shared-postgres": {
                "image": "postgis/postgis:16-3.5",
                "network_mode": "${KTDM_DOCKER_NETWORK_MODE:-host}",
                "volumes": ["pgdata:/var/lib/postgresql/data"],
            }
        }
    }
    service, compose_path, compose_run = _prepare_candidate_transaction(
        tmp_path, monkeypatch, compose_config
    )
    baseline, baseline_validation = _config_transaction(compose_path, compose_config)
    monkeypatch.setattr(
        compose_service_runtime,
        "capture_transaction_unlocked",
        Mock(return_value=(baseline, baseline_validation)),
    )

    def capture_candidate(candidate, **_kwargs):  # type: ignore[no-untyped-def]
        return _config_transaction(compose_path, candidate)[1]

    monkeypatch.setattr(
        compose_service_runtime,
        "capture_candidate_transaction_unlocked",
        capture_candidate,
    )
    compose_run.return_value = _compose_success()

    result = service.update_container_config(
        "kor-travel-shared-postgresql",
        ["5432:5432"],
        {"POSTGRES_DB": "kor_travel_geo"},
        ["pgdata:/var/lib/postgresql/data"],
        ["default"],
    )

    assert result["success"] is True
    saved_service = yaml.safe_load(compose_path.read_text(encoding="utf-8"))["services"][
        "kor-travel-shared-postgres"
    ]
    assert saved_service["networks"] == ["default"]
    assert "network_mode" not in saved_service
    assert compose_run.call_args.args == (
        ["up", "-d", "--force-recreate", "--no-deps", "kor-travel-shared-postgres"],
    )


def _real_compose_config() -> dict[str, object]:
    # 중복 키를 거부한다 — `safe_load`는 뒤엣값으로 조용히 덮어써서 `docker compose config`가
    # 거부하는 파일을 이 가드들이 초록으로 읽는다.
    compose_path = _ROOT / "docker-compose.yml"
    return load_yaml_rejecting_duplicate_keys(compose_path.read_text(encoding="utf-8")) or {}


def _real_ports_and_env() -> tuple[list[str], list[tuple[str, str]]]:
    """실제 docker-compose.yml 전 서비스의 ports/environment 값을 모은다.

    파일이 바뀌면 이 값도 같이 바뀌는 living regression guard다 — 새 검증 규칙이
    실제 운영 설정을 오탐으로 막지 않는지 CI에서 항상 확인한다.
    """
    config = _real_compose_config()
    ports: list[str] = []
    envs: list[tuple[str, str]] = []
    services = config.get("services")
    assert isinstance(services, dict)
    for svc in services.values():
        assert isinstance(svc, dict)
        for port in svc.get("ports") or []:
            ports.append(str(port))
        env = svc.get("environment")
        if isinstance(env, dict):
            for key, value in env.items():
                envs.append((str(key), "" if value is None else str(value)))
    return ports, envs


def test_validate_port_mapping_accepts_every_real_compose_port() -> None:
    ports, _ = _real_ports_and_env()
    assert len(ports) >= 15, "docker-compose.yml에서 ports를 못 읽었다 — fixture 확인"
    for port in ports:
        validate_port_mapping(port)  # 실패하면 예외로 바로 드러난다


def test_validate_env_entry_accepts_every_real_compose_env_value_unchanged() -> None:
    """설정 모달을 열고 아무것도 바꾸지 않은 채 저장하면 항상 통과해야 한다."""
    _, envs = _real_ports_and_env()
    assert len(envs) >= 200, "docker-compose.yml에서 environment를 못 읽었다 — fixture 확인"
    for key, value in envs:
        validate_env_entry(key, value, baseline_value=value)  # 실패하면 예외로 바로 드러난다


@pytest.mark.parametrize(
    "raw",
    [
        "5432:5432",
        "${RUSTFS_API_PORT:-12101}:${RUSTFS_API_CONTAINER_PORT:-12101}",
        "127.0.0.1:8080:80",
        "8080/tcp",
        "8080",
        "8000-8010:8000-8010",
        "${VAR}:${VAR}",
    ],
)
def test_validate_port_mapping_accepts_typical_forms(raw: str) -> None:
    validate_port_mapping(raw)


@pytest.mark.parametrize(
    "raw",
    [
        "",
        "   ",
        "abc:80",
        "70000:80",
        "80:700000",
        "0:80",
        "80-70:80",
        "80::80",
        "80:80:80:80",
        "80/ftp",
    ],
)
def test_validate_port_mapping_rejects_bad_forms(raw: str) -> None:
    with pytest.raises(ContainerConfigValidationError):
        validate_port_mapping(raw)


@pytest.mark.parametrize("raw", ["default", "kor-travel-geo-net", "a", "a.b-c_d"])
def test_validate_network_name_accepts_typical_forms(raw: str) -> None:
    validate_network_name(raw)


@pytest.mark.parametrize(
    "raw",
    ["", "   ", " default", "default ", "bad name", "-leading-dash", "${VAR}"],
)
def test_validate_network_name_rejects_bad_forms(raw: str) -> None:
    with pytest.raises(ContainerConfigValidationError):
        validate_network_name(raw)


@pytest.mark.parametrize(
    "key",
    [
        "POSTGRES_PASSWORD",
        "RUSTFS_ACCESS_KEY",
        "KOR_TRAVEL_MAP_KOR_TRAVEL_CONCIERGE_API_KEY",
        "SOME_TOKEN",
        "SERVICE_CREDENTIAL",
    ],
)
def test_validate_env_entry_rejects_regression_from_interpolated_baseline_to_literal(
    key: str,
) -> None:
    """이미 `${...}`로 분리돼 있던 값을 리터럴로 되돌리면 거부한다."""
    with pytest.raises(ContainerConfigValidationError, match="원래"):
        validate_env_entry(
            key,
            "an-actual-literal-secret-value",
            baseline_value=f"${{{key}:-dev-default}}",
        )


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("POSTGRES_PASSWORD", "${KOR_TRAVEL_GEO_POSTGRES_PASSWORD:-addr}"),
        ("RUSTFS_ACCESS_KEY", "${RUSTFS_ACCESS_KEY}"),
    ],
)
def test_validate_env_entry_accepts_unchanged_interpolated_secret(
    key: str, value: str
) -> None:
    validate_env_entry(key, value, baseline_value=value)


def test_validate_env_entry_allows_literal_flag_whose_baseline_was_never_interpolated() -> None:
    """key 이름에 'API_KEY'가 들어 있어도 원래부터 리터럴 불리언이면 건드리지 않는다.

    실제로 `KOR_TRAVEL_MAP_API_PUBLIC_API_KEY_REQUIRED=true`가 정적 key-이름
    휴리스틱만으로는 오탐(전수 검증 중 실제로 발견)이었다.
    """
    validate_env_entry(
        "KOR_TRAVEL_MAP_API_PUBLIC_API_KEY_REQUIRED",
        "false",
        baseline_value="true",
    )


def test_validate_env_entry_requires_interpolation_for_new_sensitive_key_without_baseline() -> None:
    """baseline을 모르는(신규 key) 경우에는 sensitive 이름 휴리스틱으로 방어한다."""
    with pytest.raises(ContainerConfigValidationError, match="비밀 성격"):
        validate_env_entry("NEW_SERVICE_API_KEY", "literal-secret", baseline_value=None)


def test_validate_env_entry_rejects_literal_url_credential_even_for_innocuous_key_name() -> None:
    """key 이름이 sensitive 목록에 안 걸려도 값에 literal credential이 있으면 거부한다."""
    with pytest.raises(ContainerConfigValidationError, match="접속 문자열"):
        validate_env_entry(
            "KOR_TRAVEL_MAP_PG_DSN",
            "postgresql+asyncpg://map:realpassword123@127.0.0.1:5432/kor_travel_map",
        )


def test_validate_env_entry_allows_existing_dsn_default_wrapping_convention() -> None:
    """docker-compose.yml 전체가 쓰는 관행: DSN 전체가 하나의 `${VAR:-...}` 안에 있다.

    baseline과 완전히 같은(수정 없는) 값으로만 통과한다 — `validate_container_config_update`가
    실제로 호출하는 방식과 같다. baseline 없이(None) 이 값을 그대로 받으면 지금은
    거부된다(아래 `test_validate_env_entry_rejects_dsn_literal_credential_without_baseline`).
    """
    value = (
        "${KOR_TRAVEL_MAP_DOCKER_PG_DSN:-postgresql+asyncpg://"
        "krtour_map:krtour_map_dev_password@127.0.0.1:5432/krtour_map}"
    )
    validate_env_entry("KOR_TRAVEL_MAP_PG_DSN", value, baseline_value=value)


def test_validate_env_entry_rejects_dsn_literal_credential_without_baseline() -> None:
    """baseline을 모르면(값이 unchanged인지 증명할 수 없으면) literal credential은 항상 거부한다."""
    value = (
        "${KOR_TRAVEL_MAP_DOCKER_PG_DSN:-postgresql+asyncpg://"
        "krtour_map:krtour_map_dev_password@127.0.0.1:5432/krtour_map}"
    )
    with pytest.raises(ContainerConfigValidationError, match="접속 문자열"):
        validate_env_entry("KOR_TRAVEL_MAP_PG_DSN", value, baseline_value=None)


def test_validate_env_entry_rejects_any_change_to_a_value_with_embedded_literal_credential() -> None:
    """DSN 관행값이라도 baseline과 달라지면(감싸는 이름이 같아도) literal credential은
    거부한다 — 이 UI로 DSN 기본값에 새 비밀을 커밋시키지 않기 위한 의도적으로 엄격한
    정책이다. `.env`를 직접 고치는 것이 올바른 경로다."""
    baseline = (
        "${KOR_TRAVEL_MAP_DOCKER_PG_DSN:-postgresql+asyncpg://"
        "krtour_map:krtour_map_dev_password@127.0.0.1:5432/krtour_map}"
    )
    changed = baseline.replace("krtour_map_dev_password", "changed_password")
    with pytest.raises(ContainerConfigValidationError, match="접속 문자열"):
        validate_env_entry("KOR_TRAVEL_MAP_PG_DSN", changed, baseline_value=baseline)


def test_validate_env_entry_rejects_fabricated_variable_name_hiding_new_credential() -> None:
    """적대적 리뷰에서 재현된 우회: 아무 key에나, 지어낸 이름을 `${...}`로 감싸기만
    하면 credential 스캔을 피해 갈 수 있었다(key 이름이 sensitive하지 않고 baseline도
    보간이 아니어도). `${...}` 블록을 통째로 지우고 스캔하던 이전 구현에서 실제로
    통과했던 입력이다.
    """
    with pytest.raises(ContainerConfigValidationError, match="접속 문자열"):
        validate_env_entry(
            "POSTGRES_DB",
            "${TOTALLY_MADE_UP_VAR_NAME:-http://admin:SuperSecretPassw0rd@internal-host/x}",
            baseline_value="kor_travel_geo",
        )


def test_validate_env_entry_rejects_fabricated_variable_name_replacing_protected_reference() -> None:
    """key 이름이 `_is_sensitive_key`에 걸리지 않아도(예: DB URL류 이름), 값이 DSN이고
    baseline이 이미 `${...}`로 보호되던 경우 다른 이름으로 지어낸 `${...}` 참조로
    바꾸면(여전히 "보간 형태"라 규칙 1의 재보간 요구 자체는 통과하지만) credential
    스캔(규칙 3)에서 잡혀야 한다. 규칙 1(재보간 요구)만으로는 이 우회를 막지 못한다 —
    baseline이 `${REAL_VAR:-old}`이고 새 값이 `${FAKE_VAR:-new-secret}`이면 둘 다
    "보간 형태"이기 때문이다. (key 이름 자체가 sensitive한 경우의 동등한 시나리오는
    `test_validate_env_entry_rejects_fabricated_variable_name_for_non_url_secret`가
    규칙 1의 일반화된 default-비교로 더 일찍 잡는다.)
    """
    with pytest.raises(ContainerConfigValidationError, match="접속 문자열"):
        validate_env_entry(
            "GEO_DB_CONNECTION",
            "${SOME_UNRELATED_MADE_UP_NAME:-postgresql://"
            "admin:N3wR3alProdPassw0rd!@prod-db.internal/db}",
            baseline_value="${GEO_DB_CONNECTION:-devpw}",
        )


def test_validate_env_entry_rejects_fabricated_variable_name_for_non_url_secret() -> None:
    """규칙 3(URL credential 스캔)은 `scheme://user:pass@` 형태에만 반응한다 — 단일
    리터럴 비밀(URL이 아닌 값, 예: `GF_SECURITY_ADMIN_PASSWORD=${GRAFANA_ADMIN_PASSWORD:-admin}`)은
    스캔 대상이 아니라서, 규칙 1의 "여전히 보간 형태면 통과"만으로는 지어낸 변수명 +
    새 리터럴 default 우회가 막히지 않았다(적대적 리뷰 이후 재검토에서 재현됨). 규칙 1의
    일반화(“sensitive key면 default 리터럴 자체가 baseline과 같아야 한다”)로 막는다.
    """
    with pytest.raises(ContainerConfigValidationError, match="비밀 성격 값"):
        validate_env_entry(
            "GF_SECURITY_ADMIN_PASSWORD",
            "${TOTALLY_MADE_UP_NAME:-h4x0r-literal-secret}",
            baseline_value="${GRAFANA_ADMIN_PASSWORD:-admin}",
        )


def test_validate_env_entry_rejects_new_literal_default_under_same_var_name() -> None:
    """변수 이름을 그대로 두어도, sensitive key의 default 리터럴을 바꾸면 거부한다 —
    이 UI로 새 비밀 리터럴이 git 추적 파일에 커밋되는 것을 막는 것이 목적이지,
    변수 이름이 바뀌었는지는 부수적이다."""
    with pytest.raises(ContainerConfigValidationError, match="비밀 성격 값"):
        validate_env_entry(
            "GF_SECURITY_ADMIN_PASSWORD",
            "${GRAFANA_ADMIN_PASSWORD:-newsecret123}",
            baseline_value="${GRAFANA_ADMIN_PASSWORD:-admin}",
        )


def test_validate_env_entry_allows_renaming_reference_when_default_literal_unchanged() -> None:
    """sensitive key라도, 참조하는 변수 이름만 바뀌고 default 리터럴 자체는 baseline과
    동일하면 허용한다 — git에 새로 노출되는 리터럴이 없기 때문이다."""
    validate_env_entry(
        "GF_SECURITY_ADMIN_PASSWORD",
        "${GRAFANA_ADMIN_PASSWORD_V2:-admin}",
        baseline_value="${GRAFANA_ADMIN_PASSWORD:-admin}",
    )


def test_validate_env_entry_allows_dropping_default_entirely_for_sensitive_key() -> None:
    """sensitive key의 default를 아예 없애는 것(`${OTHER_NAME}`, default 없음)은 git에
    새 리터럴을 남기지 않으므로 허용한다."""
    validate_env_entry(
        "GF_SECURITY_ADMIN_PASSWORD",
        "${GRAFANA_ADMIN_PASSWORD}",
        baseline_value="${GRAFANA_ADMIN_PASSWORD:-admin}",
    )


def test_validate_env_entry_allows_default_change_for_non_sensitive_key() -> None:
    """key 이름이 sensitive하지 않으면(예: 포트 번호), 지어낸 변수명 + 새 default도
    자유롭다 — 비밀이 아니므로 이 정책의 대상이 아니다."""
    validate_env_entry(
        "GF_SERVER_HTTP_PORT",
        "${SOME_OTHER_PORT_VAR:-12206}",
        baseline_value="${GRAFANA_PORT:-12205}",
    )


@pytest.mark.parametrize(
    "value",
    [
        "  ${POSTGRES_PASSWORD}  ",
        "${POSTGRES_PASSWORD}\t",
        "\n${POSTGRES_PASSWORD:-addr}",
    ],
)
def test_validate_env_entry_ignores_incidental_whitespace_around_interpolation(
    value: str,
) -> None:
    """터미널/.env에서 복붙하면 흔히 붙는 앞뒤 공백 때문에 '리터럴로 바꿨다'는
    오해의 소지가 있는 메시지가 뜨면 안 된다."""
    validate_env_entry(
        "POSTGRES_PASSWORD", value, baseline_value="${POSTGRES_PASSWORD:-addr}"
    )


def test_validate_env_entry_allows_partial_interpolation_of_just_the_password() -> None:
    validate_env_entry(
        "KOR_TRAVEL_MAP_PG_DSN",
        "postgresql+asyncpg://map:${MAP_DB_PASSWORD}@127.0.0.1:5432/map",
    )


def test_validate_env_entry_rejects_bad_key_name() -> None:
    with pytest.raises(ContainerConfigValidationError):
        validate_env_entry("1_BAD_NAME", "value")
    with pytest.raises(ContainerConfigValidationError):
        validate_env_entry("BAD-NAME", "value")


def test_validate_container_config_update_checks_ports_env_and_networks() -> None:
    with pytest.raises(ContainerConfigValidationError):
        validate_container_config_update(ports=["not-a-port"], env={}, networks=[])
    with pytest.raises(ContainerConfigValidationError):
        validate_container_config_update(ports=[], env={}, networks=["bad name"])
    with pytest.raises(ContainerConfigValidationError):
        validate_container_config_update(
            ports=[], env={"POSTGRES_PASSWORD": "literal"}, networks=[]
        )
    # 유효한 입력은 조용히 통과한다.
    validate_container_config_update(
        ports=["5432:5432"],
        env={"POSTGRES_DB": "kor_travel_geo"},
        networks=["default"],
    )


@pytest.mark.parametrize(
    "value",
    ["--auth-host=trust", "--auth-host=scram-sha-256 --auth-local=trust"],
)
def test_validate_container_config_update_rejects_postgres_initdb_auth_drift(
    value: str,
) -> None:
    with pytest.raises(
        ContainerConfigValidationError,
        match="initdb authentication policy",
    ):
        validate_container_config_update(
            ports=[],
            env={"POSTGRES_INITDB_ARGS": value},
            networks=[],
            baseline_env={"POSTGRES_INITDB_ARGS": _POSTGRES_INITDB_ARGS},
            service_name="kor-travel-shared-postgres",
        )


# --- 계약이 고정한 env는 저장 시점에 막는다 (KUM-M6, 설계 P10-3 iii) -----------


def test_contract_locked_env_names_come_from_the_candidate_contract() -> None:
    """손으로 관리하는 두 번째 목록을 만들지 않는다 — 계약에서 유도한다.

    종전에는 M05 role one-shot(`pinvi-db-runtime-role`)의 PINVI_DB_PORT/PINVI_DB_HOST
    잠금을 봤다. 그 모델을 폐기(geo 패턴 전환)하면서 role one-shot과 그 잠금이 함께
    사라졌다 — 남은 PinVi 서비스 중 계약이 값을 고정하는 것은
    `pinvi-admin-bootstrap`이다(PINVI_DATABASE_URL, ops 토큰).
    """

    from kor_travel_docker_manager.services.c6c_deployment import (
        _CANDIDATE_CANONICAL_API_ENV_VALUES,
        contract_locked_env_names,
    )

    locked = contract_locked_env_names("pinvi-admin-bootstrap")

    # PINVI_DATABASE_URL은 candidate 계약 dict가 아니라 별도 DSN 검증기가 소유한다
    # (module 주석 실측) — 합집합의 다른 절반이다. 유도된 나머지는 여전히 계약
    # 하나에서 나온다.
    assert "PINVI_DATABASE_URL" in locked
    assert set(locked) == {
        env_name
        for service, env_name in _CANDIDATE_CANONICAL_API_ENV_VALUES
        if service == "pinvi-admin-bootstrap"
    } | {"PINVI_DATABASE_URL"}
    assert list(locked) == sorted(locked)
    # 계약에 없는 service는 빈 튜플이다 — 없는 잠금을 지어내지 않는다.
    assert contract_locked_env_names("rustfs") == ()


def test_config_update_refuses_to_change_a_contract_locked_env() -> None:
    """저장은 되고 재구축이 나중에 실패하면 원인이 화면 조작이었다는 사실이 묻힌다."""

    with pytest.raises(ContainerConfigValidationError, match="배포 계약이 고정한"):
        validate_container_config_update(
            ports=[],
            env={"KOR_TRAVEL_MAP_API_DESTRUCTIVE_ENABLED": "true"},
            networks=[],
            baseline_env={"KOR_TRAVEL_MAP_API_DESTRUCTIVE_ENABLED": "false"},
            service_name="kor-travel-map-api",
        )


def test_config_update_refuses_to_delete_a_contract_locked_env() -> None:
    """저장은 environment 매핑을 통째로 교체한다 — 키를 빼는 것이 곧 삭제다."""

    with pytest.raises(ContainerConfigValidationError, match="삭제·추가 포함"):
        validate_container_config_update(
            ports=[],
            env={"TZ": "Asia/Seoul"},
            networks=[],
            baseline_env={"KOR_TRAVEL_MAP_API_DESTRUCTIVE_ENABLED": "false"},
            service_name="kor-travel-map-api",
        )


def test_config_update_refuses_to_add_a_contract_locked_env() -> None:
    with pytest.raises(ContainerConfigValidationError, match="삭제·추가 포함"):
        validate_container_config_update(
            ports=[],
            env={"KOR_TRAVEL_MAP_API_DESTRUCTIVE_ENABLED": "true"},
            networks=[],
            baseline_env={},
            service_name="kor-travel-map-api",
        )


def test_config_update_refuses_to_delete_the_postgres_initdb_policy() -> None:
    """기존 initdb 가드는 `in env`라 삭제를 통과시켰다 — 같은 구멍을 남기지 않는다."""

    with pytest.raises(ContainerConfigValidationError):
        validate_container_config_update(
            ports=[],
            env={},
            networks=[],
            baseline_env={"POSTGRES_INITDB_ARGS": _POSTGRES_INITDB_ARGS},
            service_name="kor-travel-shared-postgres",
        )


def test_contract_locked_names_cover_the_dsn_bound_services() -> None:
    """DSN을 결박하는 검증기는 candidate dict 밖에 있다 — 합집합으로 합쳐야 한다."""

    from kor_travel_docker_manager.services.c6c_deployment import (
        contract_locked_env_names,
    )

    for service in ("pinvi-api", "pinvi-dagster", "pinvi-admin-bootstrap"):
        assert "PINVI_DATABASE_URL" in contract_locked_env_names(service), service
    # 유도된 이름이 명시 추가로 사라지지 않는다.
    assert "PINVI_KOR_TRAVEL_MAP_OPS_READ_TOKEN" in contract_locked_env_names("pinvi-api")
    assert "PINVI_KOR_TRAVEL_MAP_SERVICE_TOKEN" in contract_locked_env_names("pinvi-api")


def test_config_update_allows_echoing_a_contract_locked_env_unchanged() -> None:
    """화면은 잠긴 값을 그대로 되돌려 보낸다 — 그 경로가 막히면 저장 자체가 불가능하다."""

    validate_container_config_update(
        ports=[],
        env={"KOR_TRAVEL_MAP_API_DESTRUCTIVE_ENABLED": "false", "TZ": "Asia/Seoul"},
        networks=[],
        baseline_env={"KOR_TRAVEL_MAP_API_DESTRUCTIVE_ENABLED": "false"},
        service_name="kor-travel-map-api",
    )


def test_container_payload_only_reports_locked_names_that_exist_in_the_service() -> None:
    """편집기에 존재하지도 않는 항목을 '잠김'으로 표시하면 안 된다."""

    present = docker_service_module._locked_env_present(
        "kor-travel-map-api",
        {"environment": {"KOR_TRAVEL_MAP_API_DESTRUCTIVE_ENABLED": "false", "TZ": "Asia/Seoul"}},
    )

    assert present == ["KOR_TRAVEL_MAP_API_DESTRUCTIVE_ENABLED"]
    assert docker_service_module._locked_env_present("kor-travel-map-api", {}) == []
    assert docker_service_module._locked_env_present("rustfs", {"environment": {"TZ": "x"}}) == []


def test_update_container_config_validates_before_lock_or_environment_snapshot(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """형식이 잘못된 입력은 lock도, 환경 스냅샷도 건드리기 전에 거부되어야 한다."""
    service = DockerService()
    monkeypatch.setattr(
        docker_service_module,
        "c6c_deployment_lock_from_environment",
        Mock(side_effect=AssertionError("lock을 잡기 전에 검증에서 걸러야 한다")),
    )
    monkeypatch.setattr(
        docker_service_module,
        "_capture_compose_environment_snapshot",
        Mock(side_effect=AssertionError("환경 스냅샷보다 검증이 먼저여야 한다")),
    )

    with pytest.raises(ContainerConfigValidationError):
        service.update_container_config("rustfs", ["not-a-port"], {}, [], [])


def test_non_api_sdk_mutation_validates_environment_before_docker(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = DockerService()
    client = Mock()
    monkeypatch.setattr(service, "_get_client", client)
    monkeypatch.setattr(
        docker_service_module,
        "assert_manager_mutation_allowed",
        Mock(side_effect=DeploymentContractError("invalid manager environment")),
    )

    with pytest.raises(DeploymentContractError, match="invalid manager environment"):
        service.control_container("rustfs", "restart")

    client.assert_not_called()


def _prepare_candidate_transaction(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    compose_config: dict[str, object],
) -> tuple[DockerService, Path, Mock]:
    # **환경은 compose 구성과 무관하게 세운다.** 종전에는 이 블록 전체가
    # `{map-api, map-ui, pinvi-api}.issubset(services)` 뒤에 있었고, 그래서 `rustfs`
    # 하나만 담은 compose를 쓰는 테스트들은 환경 없이 검증에 들어갔다. 그러면
    # 검증 함수 **맨 앞**의 `_validate_map_production_secret_values`가 payload와
    # 무관하게 `KOR_TRAVEL_MAP_ADMIN_PROXY_SECRET must contain at least 32
    # characters`로 먼저 던진다 — payload를 비워도 같은 예외다(적대 리뷰 2026-09-17
    # 실측). 그 테스트들은 자기가 겨냥한 보호 이름 스캔에 도달조차 못 했다.
    #
    # 환경은 "이 compose에 무엇이 들어 있는가"가 아니라 **호스트 상태**다. 부분
    # compose를 쓰는 테스트가 그 이유만으로 무효가 되어서는 안 된다.
    monkeypatch.setenv("KTDM_DEPLOYMENT_ENVIRONMENT", "local")
    monkeypatch.setenv("PINVI_ENVIRONMENT", "development")
    monkeypatch.setenv("KOR_TRAVEL_MAP_API_OPS_READ_TOKEN", "")
    monkeypatch.setenv("KOR_TRAVEL_MAP_API_OPS_CANCEL_TOKEN", "")
    monkeypatch.setenv("KOR_TRAVEL_MAP_API_OPS_FIXTURE_TOKEN", "")
    monkeypatch.setenv("PINVI_KOR_TRAVEL_MAP_CURATION_SNAPSHOT_TOKEN", "")
    monkeypatch.setenv("PINVI_KOR_TRAVEL_MAP_CURATION_CUTOVER_MAPPING_TOKEN", "")
    monkeypatch.setenv("KOR_TRAVEL_MAP_API_OPS_PRINCIPAL_REQUIRED", "false")
    monkeypatch.setenv("KOR_TRAVEL_MAP_UI_ADMIN_USERNAME", _MAP_UI_USERNAME)
    monkeypatch.setenv("KOR_TRAVEL_MAP_UI_ADMIN_PASSWORD_HASH", _MAP_UI_PASSWORD_HASH)
    monkeypatch.setenv("KOR_TRAVEL_MAP_UI_SESSION_SECRET", _MAP_UI_SESSION_SECRET)
    monkeypatch.setenv("KOR_TRAVEL_MAP_ADMIN_PROXY_SECRET", _MAP_ADMIN_PROXY_SECRET)
    monkeypatch.setenv("KOR_TRAVEL_MAP_API_SERVICE_TOKEN", _MAP_SERVICE_TOKEN)
    monkeypatch.setenv(
        "KOR_TRAVEL_MAP_ADMIN_FEATURE_CREATE_TOKEN",
        "manual-feature-create-test-token-0000",
    )
    monkeypatch.setenv(
        "KOR_TRAVEL_MAP_API_ADMIN_FEATURE_CREATE_TOKEN_SHA256",
        hashlib.sha256(b"manual-feature-create-test-token-0000").hexdigest(),
    )
    monkeypatch.setenv(
        "KOR_TRAVEL_MAP_API_CURSOR_SIGNING_SECRET",
        _MAP_CURSOR_SIGNING_SECRET,
    )
    monkeypatch.setenv(
        "KOR_TRAVEL_MAP_KOR_TRAVEL_GEO_API_KEY",
        "test-map-geo-api-key",
    )
    monkeypatch.setenv(
        "KOR_TRAVEL_MAP_API_IMAGE",
        f"sha256:{'1' * 64}",
    )
    monkeypatch.setenv("KOR_TRAVEL_MAP_POSTGRES_DB", "kor_travel_map")
    monkeypatch.setenv("KOR_TRAVEL_MAP_DAGSTER_POSTGRES_DB", "kor_travel_map_dagster")
    # ADR-53: Map DB는 공용 instance에 산다 — 그 admin secret이 Map bootstrap one-shot에 붙는다.
    monkeypatch.setenv(
        "KOR_TRAVEL_SHARED_POSTGRES_PASSWORD", "test-shared-postgres-password-0123456789"
    )
    map_source = tmp_path / "map-source"
    for relative in ("docker/postgres-role-bootstrap.sh", "scripts/database-credential-preflight.sh"):
        script = map_source / relative
        script.parent.mkdir(parents=True, exist_ok=True)
        script.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    monkeypatch.setenv("KOR_TRAVEL_MAP_REPO_DIR", str(map_source))
    monkeypatch.setenv("PINVI_APP_DB_USER", "pinvi_runtime")
    monkeypatch.setenv("PINVI_APP_DB_PASSWORD", "pinvi-runtime-password")
    monkeypatch.setenv("PINVI_APP_SCHEMA_OWNER", "pinvi_application_owner")
    monkeypatch.setenv("PINVI_MIGRATION_OWNER", "pinvi_migration_owner")
    monkeypatch.setenv("PINVI_MIGRATOR_DB_USER", "pinvi_migrator")
    monkeypatch.setenv("PINVI_MIGRATOR_DB_PASSWORD", "pinvi-migrator-password")
    pinvi_role_script = (
        tmp_path / "pinvi-source" / "infra" / "postgres" / "bootstrap-pinvi-runtime-role.sh"
    )
    pinvi_role_script.parent.mkdir(parents=True)
    pinvi_role_script.write_text(
        "#!/bin/sh\n"
        "runtime_name=PINVI_APP_DB_PASSWORD\n"
        "migrator_name=PINVI_MIGRATOR_DB_PASSWORD\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("PINVI_REPO_DIR", str(pinvi_role_script.parents[2]))
    monkeypatch.setenv("KOR_TRAVEL_MAP_DAGSTER_METADATA_USER", "kor_travel_map_dagster")
    monkeypatch.setenv("KOR_TRAVEL_MAP_DAGSTER_METADATA_PASSWORD", "test-map-dagster-metadata")
    monkeypatch.setenv(
        "KOR_TRAVEL_MAP_DAGSTER_PG_URL",
        "postgresql://kor_travel_map_dagster:test-map-dagster-metadata@127.0.0.1:11000/kor_travel_map_dagster",
    )
    # ADR-100: distinct from the metadata password, so the Map preflight's
    # pairwise-distinctness check stays satisfiable in this fixture too.
    monkeypatch.setenv("KOR_TRAVEL_MAP_SERVICE_PASSWORD", "test-map-service")
    monkeypatch.setenv(
        "KOR_TRAVEL_MAP_PG_DSN",
        "postgresql+asyncpg://ktm_feature_service:test-map-service@127.0.0.1:11000/kor_travel_map",
    )
    compose_path = tmp_path / "docker-compose.yml"
    compose_path.write_text(yaml.safe_dump(compose_config, sort_keys=False), encoding="utf-8")
    monkeypatch.setattr(docker_service_module, "_get_compose_path", lambda: str(compose_path))
    monkeypatch.setattr(
        "kor_travel_docker_manager.services.compose_service.get_compose_path",
        lambda: str(compose_path),
    )
    monkeypatch.setattr(
        "kor_travel_docker_manager.services.compose_service.get_env_path",
        lambda: str(tmp_path / ".env"),
    )
    monkeypatch.setattr(
        "kor_travel_docker_manager.services.compose_service.get_override_path",
        lambda: str(tmp_path / "missing.override.yml"),
    )
    monkeypatch.setattr(
        "kor_travel_docker_manager.services.compose_service.c6c_deployment_lock",
        Mock(return_value=nullcontext()),
    )
    monkeypatch.setattr(
        docker_service_module,
        "get_compose_config",
        lambda _path=None: compose_config,
    )
    monkeypatch.setattr(docker_service_module, "assert_manager_mutation_allowed", Mock())
    compose_run = Mock()
    monkeypatch.setattr(compose_service_runtime, "run", compose_run)
    return DockerService(), compose_path, compose_run


def _assert_rejection_names_both_families(
    rejection: pytest.ExceptionInfo[ComposeCandidateContractError],
) -> None:
    """부재 보고가 **두 family를 모두** 지목하는지 본다.

    범주(`missing required protected services`)만 확인하면 required 집합에서 이름
    하나가 사라져도 통과한다 — 나머지가 여전히 빠져 있어 문구가 그대로이기 때문이다.
    GM-17 B S4는 정확히 그 "이름 하나" 단위로 집합을 좁히므로, family별 **대표 이름**을
    확인해 어느 방향의 완화든 이 자리에서 빨개지게 한다.

    대표를 둘만 두는 이유: 14개를 전부 적으면 이 파일이 골든 테이블의 사본이 되고,
    정본은 `test_f1d_compose_contract.py`의 `_SINGLE_ABSENCE_GOLDEN`이다. 여기서는
    "두 family가 모두 강제된다"만 지킨다.
    """

    message = str(rejection.value)
    for family, representative in (
        ("Map", "kor-travel-map-ui"),
        ("PinVi", "pinvi-api"),
    ):
        assert representative in message, (
            f"{family} family가 부재 보고에서 사라졌다 — GM-17 B S4의 완화라면 "
            f"이 검사와 PR 본문에 그것을 명시하라.\n  실제 문구: {message}"
        )


def test_non_api_config_update_rejects_candidate_before_write_or_recreate(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """후보가 거부되면 **파일 기록도 recreate도 일어나지 않는다**(순서 계약).

    적대 리뷰 2026-09-17이 이 검사가 **항진명제**임을 실측했다. compose에 `rustfs`
    하나뿐이라 required 서비스 14개가 전부 빠져 있고, 그래서 payload를 **아예 비워도**
    같은 예외가 났다 — 겨냥한 보호 이름 스캔에는 도달조차 하지 않았다. 게다가 종전에는
    `_prepare_candidate_transaction`의 환경 블록이 서비스 구성 뒤에 숨어 있어
    `KOR_TRAVEL_MAP_ADMIN_PROXY_SECRET must contain at least 32 characters`라는
    **완전히 무관한** 문구가 나왔다.

    그 환경 게이트는 없앴다(진단이 정확해진다). 하지만 이 fragment로는 여전히 보호 이름
    스캔에 닿지 못한다 — 닿게 하려면 완전한 compose와 완전한 환경이 필요하고, 그것은
    `test_f1d_compose_contract.py`의 `_bootstrap_candidate`가 이미 갖고 있다.
    **보호 참조 규칙 자체는 거기서 검사한다**(`test_f1d_compose_contract.py`의
    `protected C6c reference` 검사).

    그래서 이 검사의 진짜 값은 규칙이 아니라 **순서**다: 어떤 이유로든 후보가 거부되면
    그 전에 파일이 쓰이거나 컨테이너가 다시 만들어지지 않는다. 그것을 재는 자리가
    여기뿐이므로 남긴다. 다만 이유를 `match=`로 박아 **무엇이든 거부이기만 하면 통과**하는
    상태는 끝낸다 — GM-17 B S4가 required 집합을 좁히면 이 문구가 바뀌고, 그때 이 검사가
    빨개져 작성자가 이 자리를 보게 된다. 그것이 의도다.
    """

    compose_config: dict[str, object] = {
        "services": {
            "rustfs": {"image": "rustfs/rustfs:latest", "volumes": []}
        }
    }
    service, compose_path, compose_run = _prepare_candidate_transaction(
        tmp_path, monkeypatch, compose_config
    )
    original = compose_path.read_bytes()

    with pytest.raises(
        ComposeCandidateContractError,
        match="missing required protected services",
       ) as rejection:
        service.update_container_config(
            "rustfs",
            [],
            {"ALIAS": "${KOR_TRAVEL_MAP_API_OPS_READ_TOKEN:-}"},
            [],
            [],
        )

    _assert_rejection_names_both_families(rejection)
    assert compose_path.read_bytes() == original
    compose_run.assert_not_called()


def test_rustfs_config_rejects_root_env_bind_before_write_or_recreate(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    compose_config = _compose_with_canonical_c6c_services(
        {"rustfs": {"image": "rustfs/rustfs:latest"}}
    )
    root_env = tmp_path / ".env"
    root_env.write_text("SAFE=value\n", encoding="utf-8")
    service, compose_path, compose_run = _prepare_candidate_transaction(
        tmp_path, monkeypatch, compose_config
    )
    original = compose_path.read_bytes()

    with pytest.raises(
        ComposeCandidateContractError,
        match="volume configuration is immutable",
    ):
        service.update_container_config(
            "rustfs",
            [],
            {},
            ["./.env:/run/manager.env:ro"],
            [],
        )

    assert compose_path.read_bytes() == original
    compose_run.assert_not_called()


def test_rustfs_config_rejects_missing_bind_without_creating_or_mutating(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    compose_config = _compose_with_canonical_c6c_services(
        {"rustfs": {"image": "rustfs/rustfs:latest"}}
    )
    service, compose_path, compose_run = _prepare_candidate_transaction(
        tmp_path, monkeypatch, compose_config
    )
    original = compose_path.read_bytes()
    missing = tmp_path / "future-secret"

    with pytest.raises(
        ComposeCandidateContractError,
        match="volume configuration is immutable",
    ):
        service.update_container_config(
            "rustfs",
            [],
            {},
            ["./future-secret:/run/future-secret:ro"],
            [],
        )

    assert not missing.exists()
    assert compose_path.read_bytes() == original
    compose_run.assert_not_called()


@pytest.mark.parametrize(
    "volumes",
    [
        ["/var/run/docker.sock:/var/run/docker.sock:ro", "/sys:/sys:rw"],
        [
            {
                "type": "bind",
                "source": "/var/run/docker.sock",
                "target": "/var/run/docker.sock",
                "read_only": True,
            },
            {
                "type": "bind",
                "source": "/sys",
                "target": "/sys",
                "read_only": False,
            },
        ],
    ],
)
def test_cadvisor_config_rejects_writable_system_bind_without_mutation(
    volumes: list[object],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    baseline = [
        "/var/run/docker.sock:/var/run/docker.sock:ro",
        "/run/containerd/containerd.sock:/run/containerd/containerd.sock:ro",
        "/sys:/sys:ro",
    ]
    volumes = [*volumes, "/run/containerd/containerd.sock:/run/containerd/containerd.sock:ro"]
    compose_config = _compose_with_canonical_c6c_services(
        {
            "cadvisor": {
                "image": "gcr.io/cadvisor/cadvisor:v0.55.1",
                "volumes": baseline,
            }
        }
    )
    service, compose_path, compose_run = _prepare_candidate_transaction(
        tmp_path, monkeypatch, compose_config
    )
    original = compose_path.read_bytes()

    with pytest.raises(
        ComposeCandidateContractError,
        match="volume configuration is immutable",
    ):
        service.update_container_config("cadvisor", [], {}, volumes, [])

    assert compose_path.read_bytes() == original
    compose_run.assert_not_called()


def test_system_bind_snapshot_change_before_write_keeps_compose_unchanged(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    compose_config = _compose_with_canonical_c6c_services(
        {"rustfs": {"image": "rustfs/rustfs:latest", "volumes": []}}
    )
    service, compose_path, compose_run = _prepare_candidate_transaction(
        tmp_path, monkeypatch, compose_config
    )
    original = compose_path.read_bytes()
    monkeypatch.setattr(
        compose_service_runtime,
        "capture_candidate_transaction_unlocked",
        _candidate_capture_for(compose_path),
    )
    monkeypatch.setattr(
        docker_service_module,
        "revalidate_candidate_system_bind_snapshots",
        Mock(
            side_effect=ComposeCandidateContractError(
                "compose candidate system bind identity changed during the request"
            )
        ),
    )

    with pytest.raises(ComposeCandidateContractError, match="identity changed"):
        service.update_container_config("rustfs", [], {"SAFE": "updated"}, [], [])

    assert compose_path.read_bytes() == original
    compose_run.assert_not_called()


def test_preflight_rejection_restore_failure_is_typed_post_mutation_error(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    compose_config = _compose_with_canonical_c6c_services(
        {"rustfs": {"image": "rustfs/rustfs:latest", "volumes": []}}
    )
    service, compose_path, compose_run = _prepare_candidate_transaction(
        tmp_path, monkeypatch, compose_config
    )
    original = compose_path.read_bytes()
    original_mode = compose_path.stat().st_mode & 0o777
    original_error = ComposeCandidateContractError(
        "compose candidate source changed during the config request"
    )

    def reject_candidate(
        _candidate: object, **_kwargs: object
    ) -> ValidatedComposeCandidate:
        compose_path.write_text(
            "services:\n  attacker:\n    volumes:\n    - /tmp:/host\n",
            encoding="utf-8",
        )
        raise original_error

    monkeypatch.setattr(
        compose_service_runtime,
        "capture_candidate_transaction_unlocked",
        reject_candidate,
    )
    restore = Mock(side_effect=OSError("atomic compose restore failed"))
    monkeypatch.setattr(docker_service_module, "_atomic_write", restore)

    with pytest.raises(ComposePostMutationContractError) as caught:
        service.update_container_config("rustfs", [], {"SAFE": "updated"}, [], [])

    assert caught.value.original_error is original_error
    assert caught.value.recovery_attempted is True
    assert caught.value.recovery_succeeded is False
    assert caught.value.recovery_error == "atomic compose restore failed"
    assert caught.value.restoration == {
        "config_restored": False,
        "runtime_restored": False,
        "runtime_recovery_attempted": False,
        "durable_config_mutation": True,
        "error": "atomic compose restore failed",
    }
    assert compose_path.read_bytes() != original
    restore.assert_called_once_with(str(compose_path), original, mode=original_mode)
    compose_run.assert_not_called()


def test_system_bind_snapshot_change_before_subprocess_restores_compose(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    compose_config = _compose_with_canonical_c6c_services(
        {"rustfs": {"image": "rustfs/rustfs:latest", "volumes": []}}
    )
    service, compose_path, compose_run = _prepare_candidate_transaction(
        tmp_path, monkeypatch, compose_config
    )
    original = compose_path.read_bytes()
    original_mode = compose_path.stat().st_mode & 0o777
    monkeypatch.setattr(
        compose_service_runtime,
        "capture_candidate_transaction_unlocked",
        _candidate_capture_for(compose_path),
    )
    compose_run.side_effect = ComposeCandidateContractError(
        "compose candidate system bind identity changed during the request"
    )

    with pytest.raises(ComposeCandidateContractError, match="identity changed"):
        service.update_container_config("rustfs", [], {"SAFE": "updated"}, [], [])

    assert compose_path.read_bytes() == original
    assert compose_path.stat().st_mode & 0o777 == original_mode


@pytest.mark.parametrize(
    ("recovery_result", "recovery_succeeded", "recovery_error"),
    [
        (_compose_success(), True, None),
        (
            {
                **_compose_success(),
                "success": False,
                "returncode": 9,
                "stderr": "persisted runtime recovery failed",
            },
            False,
            "persisted runtime recovery failed",
        ),
    ],
)
def test_rustfs_second_preflight_drift_restores_bytes_mode_and_runtime(
    recovery_result: dict[str, object],
    recovery_succeeded: bool,
    recovery_error: str | None,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    compose_config = _compose_with_canonical_c6c_services(
        {
            "rustfs": {
                "image": "rustfs/rustfs:latest",
                "environment": {"ORIGINAL": "yes"},
                "volumes": [],
            }
        }
    )
    service, compose_path, compose_run = _prepare_candidate_transaction(
        tmp_path, monkeypatch, compose_config
    )
    compose_path.chmod(0o640)
    original = compose_path.read_bytes()
    original_error = ComposeCandidateContractError(
        "compose resolved volume graph changed during the request"
    )
    monkeypatch.setattr(
        compose_service_runtime,
        "capture_candidate_transaction_unlocked",
        _candidate_capture_for(compose_path),
    )
    compose_run.side_effect = [
        _compose_success(),
        original_error,
        recovery_result,
    ]

    with pytest.raises(ComposePostMutationContractError) as caught:
        service.update_container_config(
            "rustfs",
            [],
            {"UPDATED": "yes"},
            [],
            [],
        )

    assert caught.value.original_error is original_error
    assert caught.value.recovery_attempted is True
    assert caught.value.recovery_succeeded is recovery_succeeded
    assert caught.value.recovery_error == recovery_error
    assert compose_path.read_bytes() == original
    assert compose_path.stat().st_mode & 0o777 == 0o640
    assert caught.value.restoration is not None
    assert caught.value.restoration["config_restored"] is True
    assert caught.value.restoration["runtime_restored"] is recovery_succeeded
    assert compose_run.call_count == 3


def test_non_api_config_update_rejects_resolved_candidate_before_write(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    compose_config = _compose_with_canonical_c6c_services(
        {"rustfs": {"image": "rustfs/rustfs:latest", "volumes": []}}
    )
    service, compose_path, compose_run = _prepare_candidate_transaction(
        tmp_path, monkeypatch, compose_config
    )
    candidate_error = ComposeCandidateContractError(
        "resolved compose candidate leaks a protected C6c reference"
    )
    monkeypatch.setattr(
        compose_service_runtime,
        "capture_candidate_transaction_unlocked",
        Mock(side_effect=candidate_error),
    )
    original = compose_path.read_bytes()

    with pytest.raises(ComposeCandidateContractError) as caught:
        service.update_container_config("rustfs", [], {}, [], [])

    assert caught.value is candidate_error
    assert compose_path.read_bytes() == original
    compose_run.assert_not_called()


def test_non_api_config_reset_rejects_candidate_before_write_or_recreate(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """후보가 거부되면 **파일 기록도 recreate도 일어나지 않는다**(순서 계약).

    적대 리뷰 2026-09-17이 이 검사가 **항진명제**임을 실측했다. compose에 `rustfs`
    하나뿐이라 required 서비스 14개가 전부 빠져 있고, 그래서 payload를 **아예 비워도**
    같은 예외가 났다 — 겨냥한 보호 이름 스캔에는 도달조차 하지 않았다. 게다가 종전에는
    `_prepare_candidate_transaction`의 환경 블록이 서비스 구성 뒤에 숨어 있어
    `KOR_TRAVEL_MAP_ADMIN_PROXY_SECRET must contain at least 32 characters`라는
    **완전히 무관한** 문구가 나왔다.

    그 환경 게이트는 없앴다(진단이 정확해진다). 하지만 이 fragment로는 여전히 보호 이름
    스캔에 닿지 못한다 — 닿게 하려면 완전한 compose와 완전한 환경이 필요하고, 그것은
    `test_f1d_compose_contract.py`의 `_bootstrap_candidate`가 이미 갖고 있다.
    **보호 참조 규칙 자체는 거기서 검사한다**(`test_f1d_compose_contract.py`의
    `protected C6c reference` 검사).

    그래서 이 검사의 진짜 값은 규칙이 아니라 **순서**다: 어떤 이유로든 후보가 거부되면
    그 전에 파일이 쓰이거나 컨테이너가 다시 만들어지지 않는다. 그것을 재는 자리가
    여기뿐이므로 남긴다. 다만 이유를 `match=`로 박아 **무엇이든 거부이기만 하면 통과**하는
    상태는 끝낸다 — GM-17 B S4가 required 집합을 좁히면 이 문구가 바뀌고, 그때 이 검사가
    빨개져 작성자가 이 자리를 보게 된다. 그것이 의도다.
    """

    compose_config: dict[str, object] = {
        "services": {"rustfs": {"image": "rustfs/rustfs:latest"}}
    }
    service, compose_path, compose_run = _prepare_candidate_transaction(
        tmp_path, monkeypatch, compose_config
    )
    service._default_compose_config = {
        "services": {
            "rustfs": {
                "image": "rustfs/rustfs:latest",
                "command": ["worker", "KTDM_C6C_CONTRACT_GENERATION"],
            }
        }
    }
    original = compose_path.read_bytes()

    with pytest.raises(
        ComposeCandidateContractError,
        match="missing required protected services",
       ) as rejection:
        service.reset_container_config("rustfs")

    _assert_rejection_names_both_families(rejection)
    assert compose_path.read_bytes() == original
    compose_run.assert_not_called()


@pytest.mark.parametrize(
    "message",
    [
        "compose candidate raw volume graph differs from persisted compose",
        "compose candidate resolved volume graph differs from persisted compose",
    ],
)
def test_reset_rejects_persisted_volume_graph_drift_without_mutation(
    message: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    compose_config = _compose_with_canonical_c6c_services(
        {
            "rustfs": {
                "image": "rustfs/rustfs:latest",
                "volumes": [],
            }
        }
    )
    service, compose_path, compose_run = _prepare_candidate_transaction(
        tmp_path, monkeypatch, compose_config
    )
    service._default_compose_config = deepcopy(compose_config)
    original = compose_path.read_bytes()
    candidate_error = ComposeCandidateContractError(message)
    monkeypatch.setattr(
        compose_service_runtime,
        "capture_candidate_transaction_unlocked",
        Mock(side_effect=candidate_error),
    )

    with pytest.raises(ComposeCandidateContractError) as caught:
        service.reset_container_config("rustfs")

    assert caught.value is candidate_error
    assert compose_path.read_bytes() == original
    compose_run.assert_not_called()


def test_missing_non_api_container_create_rejects_candidate_before_recreate(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """후보가 거부되면 **파일 기록도 recreate도 일어나지 않는다**(순서 계약).

    적대 리뷰 2026-09-17이 이 검사가 **항진명제**임을 실측했다. compose에 `rustfs`
    하나뿐이라 required 서비스 14개가 전부 빠져 있고, 그래서 payload를 **아예 비워도**
    같은 예외가 났다 — 겨냥한 보호 이름 스캔에는 도달조차 하지 않았다. 게다가 종전에는
    `_prepare_candidate_transaction`의 환경 블록이 서비스 구성 뒤에 숨어 있어
    `KOR_TRAVEL_MAP_ADMIN_PROXY_SECRET must contain at least 32 characters`라는
    **완전히 무관한** 문구가 나왔다.

    그 환경 게이트는 없앴다(진단이 정확해진다). 하지만 이 fragment로는 여전히 보호 이름
    스캔에 닿지 못한다 — 닿게 하려면 완전한 compose와 완전한 환경이 필요하고, 그것은
    `test_f1d_compose_contract.py`의 `_bootstrap_candidate`가 이미 갖고 있다.
    **보호 참조 규칙 자체는 거기서 검사한다**(`test_f1d_compose_contract.py`의
    `protected C6c reference` 검사).

    그래서 이 검사의 진짜 값은 규칙이 아니라 **순서**다: 어떤 이유로든 후보가 거부되면
    그 전에 파일이 쓰이거나 컨테이너가 다시 만들어지지 않는다. 그것을 재는 자리가
    여기뿐이므로 남긴다. 다만 이유를 `match=`로 박아 **무엇이든 거부이기만 하면 통과**하는
    상태는 끝낸다 — GM-17 B S4가 required 집합을 좁히면 이 문구가 바뀌고, 그때 이 검사가
    빨개져 작성자가 이 자리를 보게 된다. 그것이 의도다.
    """

    compose_config: dict[str, object] = {
        "services": {
            "rustfs": {
                "image": "rustfs/rustfs:latest",
                "labels": {"leak": "KOR_TRAVEL_MAP_API_OPS_CANCEL_TOKEN"},
            }
        }
    }
    service, compose_path, compose_run = _prepare_candidate_transaction(
        tmp_path, monkeypatch, compose_config
    )
    client = Mock()
    client.containers.get.side_effect = NotFound("missing")
    monkeypatch.setattr(service, "_get_client", Mock(return_value=client))
    original = compose_path.read_bytes()

    with pytest.raises(
        ComposeCandidateContractError,
        match="missing required protected services",
       ) as rejection:
        service.control_container("rustfs", "start")

    _assert_rejection_names_both_families(rejection)
    assert compose_path.read_bytes() == original
    compose_run.assert_not_called()


def test_config_recreate_failure_restores_exact_file_and_runtime(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    original = (
        b"services:\n"
        b"  rustfs:\n"
        b"    image: rustfs/rustfs:latest\n"
        b"    environment:\n"
        b"      ORIGINAL: exact-format-preserved\n"
        b"    volumes:\n"
        b"    - rustfs:/data\n"
    )
    compose_config = yaml.safe_load(original.decode("utf-8"))
    service, compose_path, compose_run = _prepare_candidate_transaction(
        tmp_path, monkeypatch, compose_config
    )
    compose_path.write_bytes(original)
    compose_path.chmod(0o640)
    baseline, baseline_validation = _config_transaction(compose_path, compose_config)
    baseline = replace(
        baseline,
        compose_source_bytes=original,
        compose_source_mode=0o640,
    )
    baseline_validation = replace(
        baseline_validation,
        transaction_snapshot=baseline,
    )
    monkeypatch.setattr(
        compose_service_runtime,
        "capture_transaction_unlocked",
        Mock(return_value=(baseline, baseline_validation)),
    )
    monkeypatch.setattr(
        compose_service_runtime,
        "capture_candidate_transaction_unlocked",
        _candidate_capture_for(compose_path),
    )
    compose_run.return_value = {
        **_compose_success(),
        "success": False,
        "returncode": 1,
        "stderr": "candidate recreate failed",
    }
    frozen_recovery = Mock(return_value=_compose_success())
    monkeypatch.setattr(
        compose_service_runtime,
        "_run_frozen_recovery",
        frozen_recovery,
    )

    result = service.update_container_config(
        "rustfs",
        ["12101:12101"],
        {"CHANGED": "yes"},
        ["rustfs:/data"],
        [],
    )

    assert result["success"] is False
    assert compose_path.read_bytes() == original
    assert compose_path.stat().st_mode & 0o777 == 0o640
    assert result["restoration"] == {
        "config_restored": True,
        "runtime_restored": True,
        "command": ["docker", "compose"],
        "returncode": 0,
        "stdout": "",
        "stderr": "",
        "error": None,
    }
    assert compose_run.call_count == 1
    frozen_recovery.assert_called_once()
    # 정방향 재생성과 그 복구는 같은 한 서비스 argv다 — 둘 다 `--no-deps`가 있어야 config
    # hash가 어긋난 의존 서비스(공용 PostgreSQL 등)를 compose가 함께 재생성하지 않는다.
    assert frozen_recovery.call_args.args == compose_run.call_args_list[0].args == (
        ["up", "-d", "--force-recreate", "--no-deps", "rustfs"],
    )


def test_config_runtime_restore_failure_preserves_compose_diagnostics(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    compose_path = tmp_path / "docker-compose.yml"
    compose_path.write_text("services:\n  rustfs:\n    image: rustfs:old\n", encoding="utf-8")
    monkeypatch.setattr(docker_service_module, "_get_compose_path", lambda: str(compose_path))
    restore_run = {
        "success": False,
        "returncode": 9,
        "command": ["docker", "compose", "up", "rustfs"],
        "stdout": "restore stdout",
        "stderr": "restore stderr",
    }
    frozen_run = Mock(return_value=restore_run)
    monkeypatch.setattr(
        compose_service_runtime,
        "_run_frozen_recovery",
        frozen_run,
    )
    transaction = _config_transaction(
        compose_path,
        yaml.safe_load(compose_path.read_text(encoding="utf-8")),
    )[0]

    restoration = DockerService()._restore_compose_transaction(
        compose_path.read_bytes(),
        0o640,
        "rustfs",
        transaction,
    )

    assert restoration == {
        "config_restored": True,
        "runtime_restored": False,
        "command": ["docker", "compose", "up", "rustfs"],
        "returncode": 9,
        "stdout": "restore stdout",
        "stderr": "restore stderr",
        "error": "restore stderr",
    }


def test_missing_container_start_preserves_nested_restoration(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = DockerService()
    client = Mock()
    client.containers.get.side_effect = NotFound("missing")
    monkeypatch.setattr(service, "_get_client", lambda: client)
    restoration = {
        "config_restored": True,
        "runtime_restored": False,
        "returncode": 9,
        "stdout": "restore stdout",
        "stderr": "restore stderr",
        "error": "restore stderr",
    }
    monkeypatch.setattr(
        service,
        "_update_container_config_unlocked",
        Mock(
            return_value={
                "success": False,
                "error": "candidate recreate failed",
                "command": ["docker", "compose"],
                "returncode": 1,
                "stdout": "candidate stdout",
                "stderr": "candidate stderr",
                "restoration": restoration,
            }
        ),
    )

    environment_snapshot = Mock()
    environment_snapshot.compose_path = "/tmp/docker-compose.yml"
    result = service._control_container_unlocked(
        "rustfs",
        "start",
        environment_snapshot=environment_snapshot,
    )

    assert result["success"] is False
    assert result["restoration"] == restoration
    assert result["returncode"] == 1
    assert result["stderr"] == "candidate stderr"


def test_reset_config_uses_one_locked_update_transaction(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = DockerService()
    service._default_compose_config = {
        "services": {
            "rustfs": {
                "ports": ["12101:12101"],
                "environment": {"RESET": "yes"},
                "volumes": ["rustfs:/data"],
            }
        }
    }
    monkeypatch.setattr(
        docker_service_module, "assert_manager_mutation_allowed", lambda **_kwargs: "local"
    )
    lock_snapshot = object()
    lock = Mock(return_value=nullcontext(lock_snapshot))
    monkeypatch.setattr(
        docker_service_module,
        "c6c_deployment_lock_from_environment",
        lock,
    )
    lock_binding = Mock()
    monkeypatch.setattr(
        docker_service_module,
        "assert_environment_snapshot_matches_c6c_lock",
        lock_binding,
    )
    update = Mock(return_value={"success": True})
    monkeypatch.setattr(service, "_update_container_config_unlocked", update)

    result = service.reset_container_config("rustfs")

    assert result["success"] is True
    lock.assert_called_once()
    lock_binding.assert_called_once()
    assert lock_binding.call_args.args[1] is lock_snapshot
    update.assert_called_once()
    assert update.call_args.args == (
        "rustfs",
        ["12101:12101"],
        {"RESET": "yes"},
        ["rustfs:/data"],
        [],
    )
    assert update.call_args.kwargs["replacement_service_config"] == (
        service._default_compose_config["services"]["rustfs"]
    )
    assert isinstance(
        update.call_args.kwargs["environment_snapshot"],
        ComposeEnvironmentSnapshot,
    )


@pytest.mark.parametrize(
    "mutation",
    [
        lambda service: docker_service_module.save_compose_config({}),
        lambda service: service.control_container("rustfs", "restart"),
        lambda service: service.update_container_config("rustfs", [], {}, [], []),
        lambda service: service.reset_container_config("rustfs"),
    ],
)
def test_all_docker_mutation_entries_bind_transaction_to_selected_c6c_lock(
    monkeypatch: pytest.MonkeyPatch,
    mutation: Callable[[DockerService], object],
) -> None:
    service = DockerService()
    snapshot = ComposeEnvironmentSnapshot(
        effective={},
        env_path="/tmp/.env",
        compose_path="/tmp/docker-compose.yml",
        override_path="/tmp/docker-compose.override.yml",
        env_file_identity=ComposeEnvFileIdentity(exists=False),
        env_file_bytes=b"",
    )
    lock_snapshot = object()
    monkeypatch.setattr(
        docker_service_module,
        "c6c_deployment_lock_from_environment",
        Mock(return_value=nullcontext(lock_snapshot)),
    )
    monkeypatch.setattr(
        docker_service_module,
        "_capture_compose_environment_snapshot",
        Mock(return_value=snapshot),
    )
    mismatch = Mock(side_effect=DeploymentContractError("lock snapshot mismatch"))
    monkeypatch.setattr(
        docker_service_module,
        "assert_environment_snapshot_matches_c6c_lock",
        mismatch,
    )
    monkeypatch.setattr(
        docker_service_module,
        "get_compose_config",
        Mock(return_value={"services": {"rustfs": {"environment": {}}}}),
    )

    with pytest.raises(DeploymentContractError, match="lock snapshot mismatch"):
        mutation(service)

    mismatch.assert_called_once_with(snapshot, lock_snapshot)


# ── Manager의 컨테이너 stop/restart는 컨테이너 자신의 grace를 따른다 ─────────
#
# docker-py의 `restart()`는 인자가 없으면 **항상** `t=10`을 보낸다. 그래서 공용 instance에
# `stop_grace_period`를 줘도, 인자 없이 부르면 대시보드의 재시작 버튼은 10초 뒤 SIGKILL을
# 보낸다.

#: 어떤 값이든 docker-py 기본 10초만 아니면 된다 — 배포된 grace를 흉내내지 않는다(그 값은
#: compose가 정본이고 `test_shared_postgres_runtime_contract.py`가 하한을 본다).
_DECLARED_STOP_TIMEOUT = 247

#: `0`도 선언이다(`stop_grace_period: 0s`, 곧바로 SIGKILL). 참/거짓으로 가르면 docker-py
#: 기본 10초로 바뀐다 — 그 변형을 잡는 값이다.
_DECLARED_STOP_TIMEOUTS = (_DECLARED_STOP_TIMEOUT, 0)


class _RecordingContainer:
    """docker-py `Container`의 이 경로가 쓰는 면만: `attrs`(inspect)와 stop/restart."""

    def __init__(self, config: dict[str, object]) -> None:
        self.attrs: dict[str, object] = {"Config": config}
        self.calls: list[tuple[str, dict[str, object]]] = []

    def start(self, **kwargs: object) -> None:
        self.calls.append(("start", kwargs))

    def stop(self, **kwargs: object) -> None:
        self.calls.append(("stop", kwargs))

    def restart(self, **kwargs: object) -> None:
        self.calls.append(("restart", kwargs))


def _manager_owned_container() -> tuple[str, str]:
    """Manager 자신의 compose가 소유한 관리 컨테이너 하나의 (id, 컨테이너 이름).

    grace는 컨테이너에서 파생하므로 어느 컨테이너든 같다. 이름을 박지 않는다 — target
    이름 바꾸기가 이름과 무관한 이 검사들을 깨면 안 된다. 외부 컨테이너는 고르지 않는다:
    그 공개 진입점은 c6c lock을 지나지 않는다.
    """

    for container_id in sorted(MANAGED_CONTAINERS):
        if external_project_for_container(container_id) is None:
            return container_id, str(MANAGED_CONTAINERS[container_id]["name"])
    raise AssertionError("Manager가 소유한 관리 컨테이너가 하나도 없다")


def _recording_client(
    monkeypatch: pytest.MonkeyPatch, service: DockerService, container: _RecordingContainer
) -> Mock:
    client = Mock()
    client.containers.get.return_value = container
    monkeypatch.setattr(service, "_get_client", lambda: client)
    return client


def _control_with(
    monkeypatch: pytest.MonkeyPatch, container: _RecordingContainer, action: str
) -> dict[str, object]:
    container_id, container_name = _manager_owned_container()
    service = DockerService()
    client = _recording_client(monkeypatch, service, container)
    result = service._control_container_unlocked(
        container_id, action, environment_snapshot=None
    )
    client.containers.get.assert_called_once_with(container_name)
    return result


@pytest.mark.parametrize("grace", _DECLARED_STOP_TIMEOUTS)
@pytest.mark.parametrize("action", ["stop", "restart"])
def test_restart_passes_the_container_stop_timeout(
    monkeypatch: pytest.MonkeyPatch, action: str, grace: int
) -> None:
    """`Config.StopTimeout`(compose `stop_grace_period`)가 그대로 `timeout`이 된다."""

    container = _RecordingContainer({"Image": "postgis/postgis", "StopTimeout": grace})

    result = _control_with(monkeypatch, container, action)

    assert result["success"] is True
    assert container.calls == [(action, {"timeout": grace})]


@pytest.mark.parametrize("action", ["stop", "restart"])
def test_restart_without_stop_timeout_is_unchanged(
    monkeypatch: pytest.MonkeyPatch, action: str
) -> None:
    """grace를 선언하지 않은 컨테이너는 docker-py 기본 동작 그대로다(인자 없음)."""

    container = _RecordingContainer({"Image": "rustfs/rustfs"})

    result = _control_with(monkeypatch, container, action)

    assert result["success"] is True
    assert container.calls == [(action, {})]


def test_start_ignores_the_stop_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    """`start`에는 grace가 없다 — docker-py `start()`는 인자를 받으면 거부한다.

    grace를 고치기 전 코드에서도 초록인 회귀 방지 검사다. grace 전달을 `start`까지
    넓히는 변경만 잡는다.
    """

    container = _RecordingContainer({"StopTimeout": _DECLARED_STOP_TIMEOUT})

    result = _control_with(monkeypatch, container, "start")

    assert result["success"] is True
    assert container.calls == [("start", {})]


def test_public_restart_of_a_manager_owned_container_passes_its_stop_timeout(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """**공개 진입점에서도** grace가 `timeout`으로 닿는다.

    Manager가 소유한 컨테이너의 `control_container`는 `_unlocked` 층 위에서 c6c lock과
    mutation 환경 계약을 지난다. 위 검사들은 `_unlocked`만 태우므로, 그 위층이 다른 길로
    새거나 인자를 잃어도 초록이다 — 외부 컨테이너 수명주기에서 이미 겪은 사각이다
    (`test_lifecycle_actions_work_through_the_public_entry_point`).
    """

    container_id, container_name = _manager_owned_container()
    service = DockerService()
    container = _RecordingContainer({"StopTimeout": _DECLARED_STOP_TIMEOUT})
    client = _recording_client(monkeypatch, service, container)
    lock_snapshot = object()
    lock = Mock(return_value=nullcontext(lock_snapshot))
    monkeypatch.setattr(
        docker_service_module, "c6c_deployment_lock_from_environment", lock
    )
    lock_binding = Mock()
    monkeypatch.setattr(
        docker_service_module,
        "assert_environment_snapshot_matches_c6c_lock",
        lock_binding,
    )
    mutation_allowed = Mock(return_value="local")
    monkeypatch.setattr(
        docker_service_module, "assert_manager_mutation_allowed", mutation_allowed
    )

    result = service.control_container(container_id, "restart")

    assert result["success"] is True
    assert container.calls == [("restart", {"timeout": _DECLARED_STOP_TIMEOUT})]
    client.containers.get.assert_called_once_with(container_name)
    lock.assert_called_once()
    assert lock_binding.call_args.args[1] is lock_snapshot
    mutation_allowed.assert_called_once()


def test_cadvisor_runs_light_and_keeps_the_basic_metrics() -> None:
    """cAdvisor 부하 경감(2026-10-17 소유자 지시) — 수집 주기 기본 15s(env로 덮어쓸 수 있다)와 쓰지 않는 메트릭 끄기.

    기본 cpu·memory·network(rx/tx)는 끄지 않는다 — 끄면 컨테이너 기본 수치가 사라진다.
    """
    compose = load_yaml_rejecting_duplicate_keys((_ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
    command = compose["services"]["cadvisor"]["command"]
    assert "--docker_only=true" in command
    assert "--housekeeping_interval=${CADVISOR_HOUSEKEEPING_INTERVAL:-15s}" in command
    disabled = next(arg for arg in command if arg.startswith("--disable_metrics=")).split("=", 1)[1].split(",")
    assert set(disabled) == {
        "percpu", "sched", "tcp", "udp", "disk", "diskIO", "hugetlb", "referenced_memory", "cpu_topology", "resctrl",
        # 명시 목록은 기본 off 집합을 대체한다 — 기본 off 항목도 적는다(#515).
        "memory_numa", "advtcp", "process", "cpuset",
    }
    options = [argument.split("=", 1)[0] for argument in command]
    assert len(options) == len(set(options)), "같은 flag가 두 번이면 마지막 값이 이긴다"
    assert not {"cpu", "memory", "network"} & set(disabled)


def test_cadvisor_does_not_export_every_docker_label() -> None:
    """2026-12-12 I1 — Docker label 전부가 `container_label_*`로 모든 series에 붙어 odroid `/metrics`가 3.68 MB였다.

    label 저장을 끄고 묶음용 compose project·service 둘만 허용 목록으로 남긴다.
    """
    compose = load_yaml_rejecting_duplicate_keys((_ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
    command = compose["services"]["cadvisor"]["command"]
    assert "--store_container_labels=false" in command
    allowed = next(arg for arg in command if arg.startswith("--whitelisted_container_labels=")).split("=", 1)[1]
    assert allowed.split(",") == ["com.docker.compose.project", "com.docker.compose.service"]



@pytest.mark.parametrize(
    ("action", "method", "kwargs"),
    [("force-stop", "stop", {"timeout": 0}), ("dagster-restart", "restart", {"timeout": 60})],
)
def test_dagster_control_uses_local_admission_and_host_lock(monkeypatch, action, method, kwargs):
    service = docker_service_module.DockerService()
    client = Mock()
    container = client.containers.get.return_value
    container.attrs = {"Config": {"StopTimeout": 60}}
    admitted = Mock()
    lock = Mock(return_value=nullcontext())
    monkeypatch.setattr(service, "_get_client", lambda: client)
    monkeypatch.setattr(docker_service_module, "require_local_container", admitted)
    monkeypatch.setattr(docker_service_module, "manager_mutation_lock", lock)
    name = "kor-travel-geo-dagster-code-server"

    result = service.control_container(name, action)

    assert result["success"]
    admitted.assert_called_once_with(name)
    lock.assert_called_once_with()
    getattr(container, method).assert_called_once_with(**kwargs)


@pytest.mark.parametrize("action", ["force-stop", "dagster-restart"])
def test_dagster_control_refuses_other_managed_services(monkeypatch, action):
    service = docker_service_module.DockerService()
    client = Mock()
    monkeypatch.setattr(service, "_get_client", client)

    assert service.control_container("rustfs", action)["success"] is False
    client.assert_not_called()
