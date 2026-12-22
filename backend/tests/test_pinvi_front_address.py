"""PinVi 앞단 주소가 pinvi-api에 닿고, 그 주소에서 온 `X-Forwarded-For`만 쓰이는지 본다."""

from __future__ import annotations

import asyncio
import importlib
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import yaml
from uvicorn.config import Config
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

from kor_travel_docker_manager.services import (
    h1_preflight,
    pinvi_front_address,
    pinvi_token_secrets,
    service_release_component_candidate,
    ui_password_store,
)

# `uvicorn.main`은 같은 이름의 명령이 가리므로 모듈을 직접 부른다.
uvicorn_main = importlib.import_module("uvicorn.main")

_ROOT = Path(__file__).resolve().parents[2]
_API = "pinvi-api"
_ENV = "FORWARDED_ALLOW_IPS"
_ROOT_ENV = "PINVI_API_FORWARDED_ALLOW_IPS"
_DEFAULT = "127.0.0.1,::1"
# 문서용 주소(RFC 5737). 실제 앞단 주소가 아니다.
_FRONT = "192.0.2.10"
_VISITOR = "203.0.113.7"
_WITH_FRONT = f"{_DEFAULT},{_FRONT}"
_BAD = [
    "*",
    f"{_DEFAULT},*",
    f"{_DEFAULT},0.0.0.0/0",
    f"{_DEFAULT},192.0.2.0/24",
    f"{_DEFAULT},{_FRONT}/32",
    f"{_DEFAULT},front.example",
    f"{_DEFAULT},192.0.2.300",
    f"{_DEFAULT},",
    "",
    # 접속 주소로 나올 수 없는 표기. uvicorn은 알리지 않고 무시한다.
    f"::ffff:{_FRONT}",
    "0.0.0.0",
    "::",
    "224.0.0.1",
    "ff02::1",
    "fe80::1%eth0",
]


def _document(value: str | None) -> dict[str, Any]:
    environment = {} if value is None else {_ENV: value}
    return {"services": {
        _API: {"image": "api:1", "environment": environment},
        "other-app": {"image": "other:1"},
    }}


def _seen_client(trusted: str, peer: str, forwarded: list[str]) -> str:
    """실제 uvicorn 미들웨어를 지난 뒤 앱이 보는 접속 주소."""

    seen: list[str] = []

    async def app(scope: Any, receive: Any, send: Any) -> None:
        seen.append(scope["client"][0])

    scope: Any = {
        "type": "http",
        "scheme": "http",
        "client": (peer, 40000),
        "headers": [(b"x-forwarded-for", value.encode()) for value in forwarded],
    }
    asyncio.run(ProxyHeadersMiddleware(app, trusted)(scope, None, None))  # type: ignore[arg-type]
    return seen[0]


def test_only_the_api_receives_the_list_and_the_default_is_the_uvicorn_default(monkeypatch: pytest.MonkeyPatch) -> None:
    services = yaml.safe_load((_ROOT / "docker-compose.yml").read_text(encoding="utf-8"))["services"]
    assert services[_API]["environment"][_ENV] == f"${{{_ROOT_ENV}:-{_DEFAULT}}}"
    assert [name for name, service in services.items() if _ROOT_ENV in str(service)] == [_API]
    monkeypatch.delenv(_ENV, raising=False)
    assert Config("app:app").forwarded_allow_ips == _DEFAULT
    lines = (_ROOT / ".env.example").read_text(encoding="utf-8").splitlines()
    assert [line for line in lines if line.startswith(f"{_ROOT_ENV}=")] == [f"{_ROOT_ENV}={_DEFAULT}"]


@pytest.mark.parametrize("value", [
    None,
    _DEFAULT,
    _WITH_FRONT,
    f"::1, 127.0.0.1 , {_FRONT}",
    f"{_DEFAULT},2001:db8::1",
    # 앞단이 다른 기기면 그 주소만 둘 수 있다.
    _FRONT,
    "2001:db8::1",
])
def test_single_addresses_are_accepted(value: str | None) -> None:
    assert pinvi_front_address.problems(_document(value), [_API]) == []


@pytest.mark.parametrize("value", _BAD)
def test_wildcards_ranges_and_typos_are_refused_by_name_only(value: str) -> None:
    (problem,) = pinvi_front_address.problems(_document(value), [_API])
    assert problem.startswith(_ROOT_ENV)
    assert _FRONT not in problem
    assert pinvi_front_address.problems(_document(value), ["other-app"]) == []
    listed = _document(None)
    listed["services"][_API]["environment"] = ["OTHER=1", f"{_ENV}={value}"]
    assert pinvi_front_address.problems(listed, [_API]) == [problem]


def test_the_list_form_of_environment_is_accepted() -> None:
    document = _document(None)
    document["services"][_API]["environment"] = ["OTHER=1", f"{_ENV}={_WITH_FRONT}"]
    assert pinvi_front_address.problems(document, [_API]) == []


@pytest.mark.parametrize("change", [
    {"environment": {_ENV: _DEFAULT, "UVICORN_FORWARDED_ALLOW_IPS": _FRONT}},
    {"environment": [f"{_ENV}={_DEFAULT}", f"UVICORN_FORWARDED_ALLOW_IPS={_FRONT}"]},
    {"command": ["uvicorn", "app.main:app", "--forwarded-allow-ips", _FRONT]},
    {"command": ["uvicorn", "app.main:app", f"--forwarded-allow-ips={_FRONT}"]},
    {"command": f"uvicorn app.main:app --forwarded-allow-ips {_FRONT}"},
    {"entrypoint": ["sh", "-c", f"exec uvicorn app.main:app --forwarded-allow-ips={_FRONT}"]},
])
def test_other_names_that_win_over_the_list_are_refused(change: dict[str, Any]) -> None:
    document = _document(_DEFAULT)
    document["services"][_API].update(change)
    (problem,) = pinvi_front_address.problems(document, [_API])
    assert _ROOT_ENV in problem
    assert _FRONT not in problem


def test_uvicorn_prefers_its_own_name_over_the_list(monkeypatch: pytest.MonkeyPatch) -> None:
    """위 거절의 근거. uvicorn이 이 순서를 바꾸면 여기서 드러난다."""

    seen: list[Any] = []
    monkeypatch.setattr(uvicorn_main, "run", lambda *_a, **options: seen.append(options["forwarded_allow_ips"]))
    monkeypatch.setenv(_ENV, _DEFAULT)
    monkeypatch.setenv("UVICORN_FORWARDED_ALLOW_IPS", _FRONT)
    uvicorn_main.main(["app:app"], standalone_mode=False)
    assert seen == [_FRONT]
    assert Config("app:app", forwarded_allow_ips=seen[0]).forwarded_allow_ips == _FRONT


@pytest.mark.real_h1_preflight
def test_only_commands_that_create_the_api_are_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(h1_preflight.Preflight, "missing", lambda *_a, **_k: [])
    monkeypatch.setattr(ui_password_store, "problems", lambda *_a, **_k: [])
    monkeypatch.setattr(pinvi_token_secrets, "problems", lambda *_a, **_k: [])
    prefix = ["docker", "compose", "-f", "-"]
    create = [*prefix, "up", "-d", "--no-deps", _API]
    with pytest.raises(h1_preflight.H1PreflightError, match=_ROOT_ENV):
        h1_preflight.assert_render_capabilities(create, _document("*"))
    h1_preflight.assert_render_capabilities(create, _document(_WITH_FRONT))
    for other in (["up", "-d", "--no-deps", "other-app"], ["stop", _API], ["ps"]):
        h1_preflight.assert_render_capabilities([*prefix, *other], _document("*"))


@pytest.mark.parametrize("current", [None, _WITH_FRONT])
def test_replacing_only_the_image_keeps_the_running_value(current: str | None) -> None:
    """이미지만 바꾸는 경로는 도는 컨테이너의 값을 그대로 옮긴다. 없던 이름을 넣지도, 있던 이름을 빼지도 않는다."""

    environment = ["OTHER=1", *([] if current is None else [f"{_ENV}={current}"])]
    record = {"Id": "api", "Image": "sha256:" + "1" * 64, "Config": {
        "Labels": {"com.docker.compose.project": "test", "com.docker.compose.service": _API},
        "Env": environment,
    }}
    client = SimpleNamespace(
        containers=SimpleNamespace(list=lambda **_k: [SimpleNamespace(attrs=record)]),
        images=SimpleNamespace(get=lambda _id: SimpleNamespace(attrs={"Config": {"Env": []}})),
    )
    bind, _, _ = service_release_component_candidate._preserve_environment(
        client, "test", _API, "sha256:" + "2" * 64
    )
    document = _document(_DEFAULT)
    bind(document)
    assert document["services"][_API]["environment"].get(_ENV) == current


@pytest.mark.parametrize(("trusted", "peer", "forwarded", "expected"), [
    # 앞단 주소를 넣지 않으면 지금과 같다.
    (_DEFAULT, _FRONT, [_VISITOR], _FRONT),
    # 앞단이 헤더를 보내지 않으면 지금과 같다.
    (_WITH_FRONT, _FRONT, [], _FRONT),
    (_WITH_FRONT, _FRONT, [_VISITOR], _VISITOR),
    # 앞단 주소만 두면 같은 서버의 다른 프로그램이 보낸 헤더는 믿지 않는다.
    (_FRONT, _FRONT, [_VISITOR], _VISITOR),
    (_FRONT, "127.0.0.1", [_VISITOR], "127.0.0.1"),
    # 방문자가 꾸민 값은 앞단이 덧붙인 주소보다 왼쪽(또는 앞 헤더)에 있어 쓰이지 않는다.
    (_WITH_FRONT, _FRONT, [f"198.51.100.1, {_VISITOR}"], _VISITOR),
    (_WITH_FRONT, _FRONT, [f"{_FRONT}, 127.0.0.1, {_VISITOR}"], _VISITOR),
    # 앞단이 받은 헤더를 두고 새 줄을 맨 뒤에 붙이는 경우. 앞줄에 무엇이 있어도 마지막 줄의 주소를 쓴다.
    (_WITH_FRONT, _FRONT, ["198.51.100.1", _VISITOR], _VISITOR),
    (_WITH_FRONT, _FRONT, ["198.51.100.1, 198.51.100.2", _VISITOR], _VISITOR),
    (_WITH_FRONT, _FRONT, [_FRONT, _VISITOR], _VISITOR),
    (_WITH_FRONT, _FRONT, [f"{_FRONT}, 127.0.0.1, ::1", _VISITOR], _VISITOR),
    (_WITH_FRONT, _FRONT, ["198.51.100.1", _FRONT, _VISITOR], _VISITOR),
    (_WITH_FRONT, _FRONT, ["", _VISITOR], _VISITOR),
    # API에 직접 접속한 쪽의 헤더는 믿지 않는다.
    (_WITH_FRONT, _VISITOR, ["198.51.100.1"], _VISITOR),
    # 같은 서버에서 헤더 없이 부르면 loopback 그대로다.
    (_WITH_FRONT, "127.0.0.1", [], "127.0.0.1"),
])
def test_the_visitor_address_comes_only_from_the_front(
    trusted: str, peer: str, forwarded: list[str], expected: str
) -> None:
    assert _seen_client(trusted, peer, forwarded) == expected
