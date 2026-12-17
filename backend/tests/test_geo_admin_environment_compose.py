"""geo API가 운영 환경 표지(KTG_ENVIRONMENT)를 받는다(geo #704, common AC-15).

geo는 `KTG_ENVIRONMENT=production`일 때만 `KTG_ADMIN_PROXY_SECRET` 없는 관리 프록시 요청을 거부한다.
Manager compose가 값을 넘기지 않으면 geo 기본값(`development`)으로 떨어져 fail-closed가 꺼진다.
"""

from pathlib import Path

import pytest
import yaml
from test_dagster_shared_workspace_is_derived import _resolve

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
