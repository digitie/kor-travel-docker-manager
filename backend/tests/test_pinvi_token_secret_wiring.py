"""PinVi MCP 토큰 서명 키가 pinvi-api에 닿고, 잘못된 값은 **PinVi를 만드는 명령만** 멈추는지 본다."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import yaml
from test_f1d_compose_contract import _resolved_compose

from kor_travel_docker_manager.services import compose_service as compose_module
from kor_travel_docker_manager.services import (
    docker_service,
    h1_preflight,
    pinvi_token_secrets,
    ui_password_store,
)
from kor_travel_docker_manager.services import service_release_compose as frozen
from kor_travel_docker_manager.services.errors import DeploymentContractError
from kor_travel_docker_manager.services.secret_scrub import is_sensitive_key, redact_secret_text
from kor_travel_docker_manager.services.service_release import ServiceReleaseError

_ROOT = Path(__file__).resolve().parents[2]
_PINVI_API = "pinvi-api"
_ACCESS = "PINVI_JWT_SECRET_KEY"
_MCP = "PINVI_MCP_JWT_SECRET"
_ACCESS_VALUE = "a" * 40
_MCP_VALUE = "m" * 32
_BAD: list[tuple[str | None, str]] = [
    (None, "must be set"),
    ("", "must be set"),
    ("m" * 31, "at least 32 characters"),
    ("m" * 20 + " " + "m" * 20, "must not contain whitespace"),
    (_ACCESS_VALUE, f"must differ from {_ACCESS}"),
    ("pinvi-local-mcp-secret-change-me", "must not be a published example value"),
]


def _document(value: str | None) -> dict[str, Any]:
    environment = {_ACCESS: _ACCESS_VALUE}
    if value is not None:
        environment[_MCP] = value
    return {"services": {
        _PINVI_API: {"image": "api:1", "environment": environment},
        "pinvi-web": {"image": "web:1", "depends_on": {_PINVI_API: {"condition": "service_healthy"}}},
        "other-app": {"image": "other:1"},
    }}


@pytest.fixture
def images_are_fine(monkeypatch: pytest.MonkeyPatch) -> None:
    """이미지 능력과 비밀번호 저장소는 이 시험의 대상이 아니다. docker를 부르지 않게 둔다."""

    monkeypatch.setattr(h1_preflight.Preflight, "missing", lambda *_a, **_k: [])
    monkeypatch.setattr(ui_password_store, "problems", lambda *_a, **_k: [])


def test_only_the_api_receives_the_mcp_secret_and_compose_does_not_require_it() -> None:
    services = yaml.safe_load((_ROOT / "docker-compose.yml").read_text(encoding="utf-8"))["services"]
    assert services[_PINVI_API]["environment"][_MCP] == f"${{{_MCP}:-}}"
    for name, service in services.items():
        if name != _PINVI_API:
            assert _MCP not in str(service), name


@pytest.mark.parametrize("value", [None, ""])
def test_the_whole_compose_file_renders_without_the_mcp_secret(
    monkeypatch: pytest.MonkeyPatch, value: str | None
) -> None:
    """값이 없어도 렌더가 되고, 그 렌더로 PinVi는 막히고 다른 앱은 지나간다."""

    if shutil.which("docker") is None:
        pytest.skip("Docker Compose가 없어 resolved compose를 렌더할 수 없음")
    import test_f1d_compose_contract as contract

    environment = contract._compose_contract_environment()
    environment.pop(_MCP, None)
    if value is not None:
        environment[_MCP] = value
    monkeypatch.setattr(contract, "_compose_contract_environment", lambda: dict(environment))
    document = _resolved_compose(_PINVI_API)
    assert document["services"][_PINVI_API]["environment"][_MCP] == ""
    assert pinvi_token_secrets.problems(document, [_PINVI_API]) == [f"{_MCP} must be set"]
    assert pinvi_token_secrets.problems(document, set(document["services"]) - {_PINVI_API}) == []


@pytest.mark.real_h1_preflight
@pytest.mark.parametrize(("value", "message"), _BAD)
@pytest.mark.parametrize("args", [
    docker_service._single_service_recreate_args(_PINVI_API),
    ["up", "-d", "--no-deps", "--no-build", _PINVI_API],
    ["up", "-d", "pinvi-web"],  # 의존으로 pinvi-api까지 만든다.
    ["up", "-d"],
    ["create", _PINVI_API],
    ["run", "--rm", "--no-deps", _PINVI_API, "true"],
])
def test_every_command_that_creates_the_api_is_refused(
    monkeypatch: pytest.MonkeyPatch, images_are_fine: None, args: list[str], value: str | None, message: str
) -> None:
    monkeypatch.setattr(frozen.subprocess, "run", lambda *a, **k: pytest.fail("compose child started"))
    render = json.dumps(_document(value))
    command = ["docker", "compose", "-f", "-", *args]
    with pytest.raises(h1_preflight.H1PreflightError, match=message) as direct:
        h1_preflight.assert_render_capabilities(command, render)
    if value:
        assert value not in str(direct.value)
    with pytest.raises(ServiceReleaseError, match=message):
        frozen._run_mutation(command, input=render, text=True)


@pytest.mark.real_h1_preflight
@pytest.mark.parametrize("value", [value for value, _ in _BAD])
@pytest.mark.parametrize("args", [
    ["up", "-d", "--force-recreate", "other-app"],
    ["up", "-d", "--no-deps", "pinvi-web"],
    ["stop", _PINVI_API],
    ["ps"],
])
def test_other_commands_do_not_need_the_secret(images_are_fine: None, args: list[str], value: str | None) -> None:
    h1_preflight.assert_render_capabilities(["docker", "compose", "-f", "-", *args], _document(value))


@pytest.mark.real_h1_preflight
@pytest.mark.parametrize(("service", "refused"), [(_PINVI_API, True), ("other-app", False)])
def test_the_manager_compose_boundary_refuses_only_the_api(
    monkeypatch: pytest.MonkeyPatch, images_are_fine: None, service: str, refused: bool
) -> None:
    """ensure·recreate·재구축이 함께 지나는 `ComposeService._run_unlocked`."""

    from kor_travel_docker_manager.services import shared_dagster_instance

    class Reached(Exception):
        pass

    def reached(*_a: Any, **_k: Any) -> None:
        raise Reached

    compose = compose_module.ComposeService()
    document = _document("")
    monkeypatch.setattr(compose, "_assert_host_mutation_scope", lambda *a, **k: None)
    monkeypatch.setattr(shared_dagster_instance, "validate_instance_consumers", lambda *_a: None)
    monkeypatch.setattr(compose_module, "installed_shared_dagster_plane", lambda: SimpleNamespace(services=frozenset()))
    monkeypatch.setattr(compose, "_parse_compose_mutation", lambda args: ([service], frozenset({"--no-deps"})))
    monkeypatch.setattr(compose, "_compose_document_for_docker", lambda *a, **k: document)
    monkeypatch.setattr(compose, "build_command", lambda args, **k: ["docker", "compose", "-f", "-", *args])
    monkeypatch.setattr(compose_module.subprocess, "run", reached)
    with pytest.raises(DeploymentContractError if refused else Reached, match=f"{_MCP} must be set" if refused else None):
        compose._run_unlocked(
            docker_service._single_service_recreate_args(service), capture_output=True,
            environment=None, expected_system_bind_snapshots=None, expected_compose_source_bytes=None,
            environment_snapshot=None, external_input_snapshot=None, materialized_compose=document,
        )


def test_the_list_form_of_environment_is_read() -> None:
    document = _document(None)
    environment = document["services"][_PINVI_API]["environment"]
    listed = [f"{name}={value}" for name, value in environment.items()]
    document["services"][_PINVI_API]["environment"] = [*listed, f"{_MCP}={_MCP_VALUE}"]
    assert pinvi_token_secrets.problems(document, [_PINVI_API]) == []
    document["services"][_PINVI_API]["environment"] = listed
    assert pinvi_token_secrets.problems(document, [_PINVI_API]) == [f"{_MCP} must be set"]


def test_the_value_is_counted_as_the_container_receives_it() -> None:
    assert pinvi_token_secrets.problems(_document(_MCP_VALUE), [_PINVI_API]) == []
    # 렌더의 `$$`는 컨테이너가 받을 `$` 하나다.
    assert pinvi_token_secrets.problems(_document("m" * 30 + "$$"), [_PINVI_API]) == [
        f"{_MCP} must contain at least 32 characters"
    ]


_URL, _TOKEN = pinvi_token_secrets.FOREST_URL_ENV, pinvi_token_secrets.FOREST_TOKEN_ENV
_FOREST = {_URL: "http://forest.test:1", _TOKEN: "f" * 32}


@pytest.mark.parametrize("forest", [{}, {_URL: "", _TOKEN: ""}, {_URL: " ", _TOKEN: ""}, _FOREST, {**_FOREST, _TOKEN: " " + "f" * 32}])
def test_forest_may_be_off_or_fully_set(forest: dict[str, str]) -> None:
    document = _document(_MCP_VALUE)
    document["services"][_PINVI_API]["environment"].update(forest)
    assert pinvi_token_secrets.problems(document, [_PINVI_API]) == []


@pytest.mark.real_h1_preflight
@pytest.mark.parametrize(("forest", "message"), [
    ({_URL: _FOREST[_URL], _TOKEN: ""}, "must be set together"),
    ({_TOKEN: _FOREST[_TOKEN]}, "must be set together"),
    ({**_FOREST, _URL: "forest.test:1"}, f"{_URL} must start with"),
    ({**_FOREST, _TOKEN: "f" * 31}, f"{_TOKEN} must be 32-512"),
    ({**_FOREST, _TOKEN: "f" * 20 + " " + "f" * 20}, f"{_TOKEN} must be 32-512"),
    ({**_FOREST, _TOKEN: "숲" * 40}, f"{_TOKEN} must be 32-512"),
    *(({**_FOREST, name: _FOREST[_TOKEN]}, f"{_TOKEN} must differ from {name}")
      for name in pinvi_token_secrets._FOREST_TOKEN_MUST_DIFFER_FROM),
])
def test_a_forest_setting_pinvi_would_ignore_or_reject_is_refused(
    monkeypatch: pytest.MonkeyPatch, images_are_fine: None, forest: dict[str, str], message: str
) -> None:
    """하나만 있으면 PinVi는 오류 없이 꺼진 채 뜬다. 다른 앱의 명령은 막지 않는다."""

    monkeypatch.setattr(frozen.subprocess, "run", lambda *a, **k: pytest.fail("compose child started"))
    document = _document(_MCP_VALUE)
    document["services"][_PINVI_API]["environment"].update(forest)
    command = ["docker", "compose", "-f", "-", "up", "-d", "--no-deps", "--no-build"]
    with pytest.raises(ServiceReleaseError, match=message) as refused:
        frozen._run_mutation([*command, _PINVI_API], input=json.dumps(document), text=True)
    assert not [value for value in forest.values() if value and value in str(refused.value)]
    h1_preflight.assert_render_capabilities([*command, "other-app"], document)


def test_the_forest_names_match_the_compose_environment() -> None:
    services = yaml.safe_load((_ROOT / "docker-compose.yml").read_text(encoding="utf-8"))["services"]
    assert {_URL, _TOKEN, *pinvi_token_secrets._FOREST_TOKEN_MUST_DIFFER_FROM} <= set(services[_PINVI_API]["environment"])


@pytest.mark.parametrize("value", [
    "change-me-32-bytes-minimum-secret",
    "Prefix-CHANGE-ME-" + "x" * 32,
    "pinvi-smoke-jwt-secret-32-bytes-minimum",
    "PINVI-CI-JWT-Secret-32-bytes-minimum-aaaa",
    *sorted(pinvi_token_secrets._PUBLISHED_VALUES),
])
def test_published_example_values_are_refused_by_name_only(value: str) -> None:
    assert pinvi_token_secrets.problems(_document(value), [_PINVI_API]) == [
        f"{_MCP} must not be a published example value"
    ]


def test_the_mcp_secret_is_scrubbed() -> None:
    assert is_sensitive_key(_MCP)
    assert _MCP_VALUE not in redact_secret_text(f"error {_MCP_VALUE}", {_MCP: _MCP_VALUE})


def test_env_example_has_only_the_name() -> None:
    lines = (_ROOT / ".env.example").read_text(encoding="utf-8").splitlines()
    assert [line for line in lines if line.startswith(f"{_MCP}=")] == [f"{_MCP}="]


@pytest.mark.parametrize(("token", "message"), [
    (None, None),
    ("", None),
    ("x" * 32, None),
    ("x" * 31, "PINVI_METRICS_TOKEN must be at least 32"),
    ("x" * 20 + " " + "x" * 20, "PINVI_METRICS_TOKEN must be at least 32"),
    (_ACCESS_VALUE, f"PINVI_METRICS_TOKEN must differ from {_ACCESS}"),
    (_MCP_VALUE, f"PINVI_METRICS_TOKEN must differ from {_MCP}"),
])
def test_a_metrics_token_may_be_absent_but_not_unusable(token: str | None, message: str | None) -> None:
    """이름 없이 뜬 앞 컨테이너로 되돌리는 길은 막지 않는다. 문제에는 값을 싣지 않는다."""
    document = _document(_MCP_VALUE)
    if token is not None:
        document["services"][_PINVI_API]["environment"]["PINVI_METRICS_TOKEN"] = token
    found = pinvi_token_secrets.problems(document, [_PINVI_API])
    if message is None:
        assert found == []
    else:
        assert len(found) == 1 and found[0].startswith(message) and str(token) not in found[0]


def test_only_the_api_receives_the_metrics_token() -> None:
    services = yaml.safe_load((_ROOT / "docker-compose.yml").read_text(encoding="utf-8"))["services"]
    readers = {name for name, spec in services.items() if "PINVI_METRICS_TOKEN" in str(spec.get("environment"))}
    assert readers == {_PINVI_API}
