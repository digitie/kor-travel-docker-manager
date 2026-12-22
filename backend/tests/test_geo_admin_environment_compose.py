"""geo API가 운영 환경 표지(KTG_ENVIRONMENT)를 받는다(geo #704, common AC-15).

geo는 `KTG_ENVIRONMENT=production`일 때만 `KTG_ADMIN_PROXY_SECRET` 없는 관리 프록시 요청을 거부한다.
Manager compose가 값을 넘기지 않으면 geo 기본값(`development`)으로 떨어져 fail-closed가 꺼진다.
"""

from pathlib import Path

import pytest
import yaml
from test_dagster_shared_workspace_is_derived import _resolve

from kor_travel_docker_manager.services import ui_password_rotation

ROOT = Path(__file__).resolve().parents[2]


def geo_api_environment() -> dict[str, str]:
    compose = yaml.safe_load((ROOT / "docker-compose.yml").read_text())
    return compose["services"]["kor-travel-geo-api"]["environment"]


@pytest.mark.parametrize(
    ("env", "expected"),
    [({}, "production"), ({"KOR_TRAVEL_GEO_ENVIRONMENT": "development"}, "development")],
)
def test_geo_api_runs_as_production_unless_explicitly_overridden(env, expected):
    environment = geo_api_environment()
    assert _resolve(environment["KTG_ENVIRONMENT"], env) == expected
    # fail-closed가 의미를 가지려면 같은 서비스가 공유 비밀도 받아야 한다.
    assert "KTG_ADMIN_PROXY_SECRET" in environment


def test_env_example_keeps_the_production_default():
    lines = (ROOT / ".env.example").read_text().splitlines()
    assert "KOR_TRAVEL_GEO_ENVIRONMENT=production" in lines


@pytest.mark.parametrize(
    ("env", "limit"),
    [({}, "5000"), ({"KOR_TRAVEL_GEO_VWORLD_AUTO_DAILY_LIMIT": "0"}, "0")],
)
def test_geo_former_sido_lookup_can_be_turned_off_alone(env, limit):
    """geo #726: 0이 기본값으로 바뀌지 않고 그대로 전달되어야 이 조회만 끌 수 있다."""
    environment = geo_api_environment()
    assert _resolve(environment["KTG_VWORLD_AUTO_DAILY_LIMIT"], env) == limit
    assert _resolve(environment["KTG_VWORLD_AUTO_TIMEOUT_SECONDS"], env) == "2"


@pytest.mark.parametrize(
    ("env", "limit"),
    [({}, "8"), ({"KOR_TRAVEL_GEO_API_GEOCODE_MAX_CONCURRENCY": "4"}, "4")],
)
def test_geo_geocode_concurrency_is_bounded_by_default(env, limit):
    """geo는 값이 없으면 제한하지 않으므로 compose가 기본값을 넘겨야 한다."""
    environment = geo_api_environment()
    assert _resolve(environment["KTG_API_GEOCODE_MAX_CONCURRENCY"], env) == limit


def test_geo_password_store_is_private_persistent_and_absent_from_default_environment():
    compose = yaml.safe_load((ROOT / "docker-compose.yml").read_text())
    services = compose["services"]
    ui = services["kor-travel-geo-ui"]
    assert "KTG_UI_PASSWORD_DB" not in ui["environment"]
    assert ui["env_file"] == [{
        "path": "${KOR_TRAVEL_GEO_UI_ENV_FILE:-.env.kor-travel-geo-ui.local}",
        "format": "raw", "required": False,
    }]
    mount, = ui["volumes"]
    assert mount["type"] == "volume" and mount["volume"]["nocopy"]
    assert mount["source"] in compose["volumes"]
    assert mount["target"] == "/var/lib/ktg-ui-auth"
    # `ui-password enable geo`가 raw env 파일에 넣는 경로가 이 mount 안에 있다.
    geo = ui_password_rotation.BY_APP["geo"]
    assert (geo.store_env, geo.store) == ("KTG_UI_PASSWORD_DB", f"{mount['target']}/private/password.sqlite")
    for service in services.values():
        if service is not ui:
            assert mount["source"] not in str(service.get("volumes", []))
            assert "KTG_UI_PASSWORD_DB" not in service.get("environment", {})
