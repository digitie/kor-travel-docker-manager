"""문체부 목록 붙임 모드는 Map code-server에만 가고, 비면 꺼지고, 모르는 값이면 컨테이너를 만들기 전에 멈춘다."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest
import yaml

from kor_travel_docker_manager.services import h1_preflight, map_theme_attach

_ROOT = Path(__file__).resolve().parents[2]
_NAME = map_theme_attach.MODE_ENV
_SERVER = map_theme_attach.CODE_SERVER


def _document(environment: Any) -> dict[str, Any]:
    return {"services": {_SERVER: {"image": "map:1", "environment": environment}, "other-app": {"image": "other:1"}}}


def _rendered(root_env: dict[str, str]) -> str:
    """compose의 `${이름:-기본}`은 이름이 없거나 비면 기본값이다."""

    services = yaml.safe_load((_ROOT / "docker-compose.yml").read_text(encoding="utf-8"))["services"]
    match = re.fullmatch(r"\$\{(\w+):-(\w*)\}", services[_SERVER]["environment"][_NAME])
    assert match and match[1] == _NAME
    return root_env.get(_NAME) or match[2]


def test_only_the_code_server_receives_the_mode_and_the_example_is_off() -> None:
    services = yaml.safe_load((_ROOT / "docker-compose.yml").read_text(encoding="utf-8"))["services"]
    assert [name for name, service in services.items() if _NAME in str(service)] == [_SERVER]
    lines = (_ROOT / ".env.example").read_text(encoding="utf-8").splitlines()
    assert [line for line in lines if line.startswith(f"{_NAME}=")] == [f"{_NAME}=off"]


@pytest.mark.parametrize(("root_env", "expected"), [
    ({}, "off"), ({_NAME: ""}, "off"), ({_NAME: "off"}, "off"), ({_NAME: "dry_run"}, "dry_run"), ({_NAME: "apply"}, "apply"),
])
def test_a_missing_or_empty_mode_is_off(root_env: dict[str, str], expected: str) -> None:
    assert _rendered(root_env) == expected
    assert map_theme_attach.problems(_document({_NAME: expected}), [_SERVER]) == []


@pytest.mark.parametrize("value", ["aply", "APPLY", "true", "1", " ", "apply ", False])
def test_an_unknown_mode_is_refused_instead_of_becoming_off(value: Any) -> None:
    (problem,) = map_theme_attach.problems(_document({_NAME: value}), [_SERVER])
    assert problem == f"{_NAME} must be one of off, dry_run, apply"
    assert map_theme_attach.problems(_document({_NAME: value}), ["other-app"]) == []
    if isinstance(value, str):
        assert map_theme_attach.problems(_document([f"{_NAME}={value}"]), [_SERVER]) == [problem]


@pytest.mark.parametrize("environment", [None, {}, {"OTHER": "1"}, {_NAME: ""}, ["OTHER=1"], [f"{_NAME}=apply"]])
def test_containers_without_the_name_are_accepted(environment: Any) -> None:
    assert map_theme_attach.problems(_document(environment), [_SERVER]) == []


@pytest.mark.real_h1_preflight
def test_compose_up_stops_before_creating_the_code_server() -> None:
    with pytest.raises(h1_preflight.H1PreflightError, match=_NAME):
        h1_preflight.assert_render_capabilities(
            ["docker", "compose", "up", "-d", "--no-deps", _SERVER], _document({_NAME: "aply"}))
    # Map과 관계없는 서비스를 만드는 명령은 지나간다.
    h1_preflight.assert_render_capabilities(
        ["docker", "compose", "up", "-d", "--no-deps", "other-app"], _document({_NAME: "aply"}))
