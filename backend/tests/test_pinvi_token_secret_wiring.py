"""PinVi MCP 토큰 서명 키가 pinvi-api에 닿고, 잘못된 값은 배포 전에 멈추는지 본다."""

from __future__ import annotations

import os
import shutil
import subprocess
from copy import deepcopy
from pathlib import Path
from typing import Any

import pytest
import yaml

from kor_travel_docker_manager.services import c6c_deployment as c6c
from kor_travel_docker_manager.services import compose_service
from kor_travel_docker_manager.services.errors import DeploymentContractError
from kor_travel_docker_manager.services.secret_scrub import is_sensitive_key, redact_secret_text

_ROOT = Path(__file__).resolve().parents[2]
_PINVI_API = "pinvi-api"
_ACCESS = "PINVI_JWT_SECRET_KEY"
_MCP = "PINVI_MCP_JWT_SECRET"
_ACCESS_VALUE = "a" * 40
_MCP_VALUE = "m" * 32


def _services() -> dict[str, Any]:
    services = yaml.safe_load((_ROOT / "docker-compose.yml").read_text(encoding="utf-8"))["services"]
    assert isinstance(services, dict)
    return services


def test_only_the_api_receives_the_required_mcp_secret() -> None:
    services = _services()
    assert services[_PINVI_API]["environment"][_MCP] == f"${{{_MCP}:?{_MCP} must be explicitly set}}"
    for name, service in services.items():
        if name != _PINVI_API:
            assert _MCP not in str(service), name


@pytest.mark.parametrize(("value", "starts"), [(_MCP_VALUE, True), ("", False), (None, False)])
def test_compose_stops_without_the_mcp_secret(value: str | None, starts: bool) -> None:
    if shutil.which("docker") is None:
        pytest.skip("Docker Compose가 없어 resolved compose를 렌더할 수 없음")
    secret = deepcopy(_services()[_PINVI_API]["environment"][_MCP])
    text = yaml.safe_dump({"services": {_PINVI_API: {"image": "pinvi-api", "environment": {_MCP: secret}}}})
    environment = {key: item for key, item in os.environ.items() if key != _MCP and not key.startswith("COMPOSE_")}
    environment["COMPOSE_PROJECT_NAME"] = "ktdm-pinvi-token-secret-contract"
    if value is not None:
        environment[_MCP] = value
    completed = subprocess.run(
        ["docker", "compose", "--env-file", "/dev/null", "--file", "-", "config", "--quiet"],
        cwd=_ROOT, env=environment, input=text, text=True, capture_output=True, check=False,
    )
    assert (completed.returncode == 0) is starts, completed.stderr
    if not starts:
        assert f"{_MCP} must be explicitly set" in completed.stderr


@pytest.mark.parametrize(
    ("value", "message"),
    [
        ("m" * 31, "at least 32 characters"),
        ("m" * 20 + " " + "m" * 20, "must not contain whitespace"),
        (_ACCESS_VALUE, f"must differ from {_ACCESS}"),
    ],
)
def test_an_invalid_mcp_secret_stops_the_deployment_environment(
    tmp_path: Path, value: str, message: str
) -> None:
    """배포 명령은 모두 이 환경 snapshot에서 시작한다. 오류에는 이름만 남고 값은 없다."""

    environment = {_ACCESS: _ACCESS_VALUE, _MCP: value}
    with pytest.raises(DeploymentContractError, match=message) as direct:
        c6c.derive_curation_service_principal_environment(environment)
    assert value not in str(direct.value)

    (tmp_path / ".env").write_text(f'{_ACCESS}="{_ACCESS_VALUE}"\n{_MCP}="{value}"\n', encoding="utf-8")
    compose = tmp_path / "docker-compose.yml"
    compose.write_text("services: {}\n", encoding="utf-8")
    with pytest.raises(DeploymentContractError, match=message):
        compose_service._capture_compose_environment_snapshot(
            environment_override=None, env_path=tmp_path / ".env", compose_path=compose,
            override_path=tmp_path / "missing.yml", include_process_environment=False,
        )


def test_a_valid_mcp_secret_is_kept() -> None:
    result = c6c.derive_curation_service_principal_environment({_ACCESS: _ACCESS_VALUE, _MCP: _MCP_VALUE})
    assert result[_MCP] == _MCP_VALUE


def test_the_mcp_secret_is_scrubbed() -> None:
    assert is_sensitive_key(_MCP)
    assert _MCP_VALUE not in redact_secret_text(f"error {_MCP_VALUE}", {_MCP: _MCP_VALUE})


def test_env_example_has_only_the_name() -> None:
    lines = (_ROOT / ".env.example").read_text(encoding="utf-8").splitlines()
    assert [line for line in lines if line.startswith(f"{_MCP}=")] == [f"{_MCP}="]
