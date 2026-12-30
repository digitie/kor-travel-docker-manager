"""PinVi 지도 인증 DB는 API에만 전달하고 Manager 출력에는 남기지 않는다."""

import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import quote

import pytest
import test_pinvi_admin_web_split as pinned
import yaml

from kor_travel_docker_manager import cli
from kor_travel_docker_manager.services import docker_service, service_release_compose
from kor_travel_docker_manager.services.compose_references import (
    assert_protected_references_are_derived,
    assert_resolved_secret_values_stay_at_reference_sites,
    compose_references,
)
from kor_travel_docker_manager.services.compose_service import (
    _escape_materialized_compose_environment_values,
)
from kor_travel_docker_manager.services.errors import ComposeCandidateContractError
from kor_travel_docker_manager.services.secret_scrub import REDACTED

_ROOT = Path(__file__).resolve().parents[2]
_COMPOSE = _ROOT / "docker-compose.yml"
_FUEL = "PINVI_FUEL_EV_AUTH_DATABASE_URL"
_FOREST = "PINVI_FOREST_AUTH_DATABASE_URL"
_DSNS = {
    key: f"postgresql+asyncpg://{role}:fixture%40$literal%23@{role}.invalid:5432/{role}?ssl=require"
    for key, role in ((_FUEL, "fuel_ev_auth"), (_FOREST, "forest_auth"))
}


@pytest.mark.parametrize("key", _DSNS)
def test_only_api_can_reference_dsn(key):
    document = yaml.safe_load(_COMPOSE.read_text())
    sites = {site for site, names in compose_references(document).items() if key in names}
    assert sites == {("services", "pinvi-api", "environment", key)}
    example = (_ROOT / ".env.example").read_text().splitlines()
    assert [line for line in example if line.startswith(key + "=")] == [key + "="]
    document["services"]["pinvi-web"]["environment"]["OTHER"] = "$" + key
    with pytest.raises(ComposeCandidateContractError, match=key):
        assert_protected_references_are_derived(document, compose_path=_COMPOSE, environment={})


@pytest.mark.parametrize("configured", [(), (_FUEL,), (_FOREST,), (_FUEL, _FOREST)])
def test_full_compose_render_and_frozen_replay(tmp_path, configured):
    if not shutil.which("docker"):
        pytest.skip("Docker Compose가 필요합니다")
    project = tmp_path / "isolated"
    project.mkdir()
    env_file = project / ".env"
    env_file.write_text("".join(f"{k}='{_DSNS[k]}'\n" for k in configured))
    source = _COMPOSE.read_text()
    services = set(yaml.safe_load(source)["services"])
    required = re.findall(r"\$\{([A-Za-z_][A-Za-z0-9_]*):?\?", source)
    env = {"PATH": os.environ["PATH"], **dict.fromkeys(required, "1")}
    if configured == (_FUEL,):
        env[_FOREST] = ""
    command = ["docker", "compose", "--profile", "*", "--project-directory", str(project)]
    for replay in (False, True):
        completed = subprocess.run(
            [
                *command,
                "--env-file",
                "/dev/null" if replay else str(env_file),
                "-f",
                "-",
                "config",
                "--format",
                "json",
            ],
            cwd=project,
            env=env,
            input=source,
            text=True,
            capture_output=True,
            check=False,
        )
        assert completed.returncode == 0
        rendered = json.loads(completed.stdout)
        assert set(rendered["services"]) == services
        if not replay:
            source = json.dumps(_escape_materialized_compose_environment_values(rendered))
        api = rendered["services"]["pinvi-api"]["environment"]
        for key, dsn in _DSNS.items():
            expected = dsn if key in configured else ""
            assert api.pop(key).replace("$$", "$") == expected
        assert "PINVI_DATABASE_URL" in api
        remaining = json.dumps(rendered)
        assert all(key not in remaining for key in _DSNS)
        assert "fixture%40" not in remaining


@pytest.mark.parametrize("split", [False, True])
def test_pinned_rebuild_and_resolved_guard(tmp_path, monkeypatch, split):
    # 기존 관리자 웹 분리 시험의 고정 재구축 환경에만 추가한다.
    original = pinned._split_environment
    monkeypatch.setattr(pinned, "_split_environment", lambda split: {**original(split), **_DSNS})
    transaction = pinned._pinned_transaction(tmp_path, monkeypatch, split)
    assert "fixture%40" not in repr(transaction) and ".invalid" not in repr(transaction)
    resolved = transaction.resolved
    for key, dsn in _DSNS.items():
        assert {
            name: service["environment"][key].replace("$$", "$")
            for name, service in resolved["services"].items()
            if key in service.get("environment", {})
        } == {"pinvi-api": dsn}
    # 위 도우미가 생략한 원문 값 유출 검사를 실제 렌더에 따로 적용한다.
    assert_resolved_secret_values_stay_at_reference_sites(
        resolved, compose_path=_COMPOSE, environment=_DSNS
    )
    resolved["services"]["pinvi-web"]["environment"]["OTHER"] = _DSNS[_FOREST]
    with pytest.raises(ComposeCandidateContractError, match="pinvi-web") as error:
        assert_resolved_secret_values_stay_at_reference_sites(
            resolved, compose_path=_COMPOSE, environment=_DSNS
        )
    assert ".invalid" not in str(error.value)


@pytest.mark.parametrize("json_output", [False, True])
def test_cli_and_release_dumps_hide_full_dsn(tmp_path, monkeypatch, capsys, json_output):
    path = tmp_path / ".env"
    path.write_text(f"{_FUEL}='{_DSNS[_FUEL]}'\n")
    monkeypatch.setattr(cli, "get_env_path", lambda: str(path))
    monkeypatch.setenv(_FOREST, _DSNS[_FOREST])
    rendered = {k: v.replace("$", "$$") for k, v in _DSNS.items()}
    dump = json.dumps({"services": {"pinvi-api": {"environment": rendered}}})
    result = {
        "returncode": 1,
        "stdout": dump,
        "stderr": " ".join(_DSNS.values()),
        "detail": [quote(v, safe="") for v in _DSNS.values()],
    }
    assert cli._emit_process_result(result, json_output=json_output) == 1
    out, err = capsys.readouterr()
    assert (out + err).count(REDACTED) >= 4
    assert "fixture" not in out + err and ".invalid" not in out + err
    assert "postgresql" not in out + err
    pairs = service_release_compose._resolved_secrets(json.loads(dump))
    assert ".invalid" not in service_release_compose._detail(dump, pairs)
    assert service_release_compose._detail(result["stderr"], pairs) == f"{REDACTED} {REDACTED}"


def test_inspect_hides_even_malformed_dsn(monkeypatch):
    rows = [f"{k}={v}" for k, v in _DSNS.items()] + [f"{_FUEL}=malformed"]
    container = SimpleNamespace(attrs={"Config": {"Env": rows}}, status="running")
    client = SimpleNamespace(containers=SimpleNamespace(get=lambda _: container))
    monkeypatch.setattr(docker_service.DockerService, "_get_client", lambda _: client)
    monkeypatch.setattr(
        docker_service.metrics_collector, "get_latest_metric", lambda *a, **kw: None
    )
    service = object.__new__(docker_service.DockerService)
    result = service.inspect_container("pinvi-api")
    assert result["success"]
    assert result["container"]["config"]["env"] == [f"{key}={REDACTED}" for key in (*_DSNS, _FUEL)]
