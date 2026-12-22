"""PinVi 앞단 주소가 pinvi-api에 닿고, 그 주소에서 온 `X-Forwarded-For`만 쓰이는지 본다."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest
import yaml
from uvicorn.config import Config
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

from kor_travel_docker_manager.services import (
    h1_preflight,
    pinvi_front_address,
    pinvi_token_secrets,
    ui_password_store,
)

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
    _FRONT,
    f"127.0.0.1,{_FRONT}",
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


@pytest.mark.parametrize("value", [None, _DEFAULT, _WITH_FRONT, f"::1, 127.0.0.1 , {_FRONT}", f"{_DEFAULT},2001:db8::1"])
def test_single_addresses_are_accepted(value: str | None) -> None:
    assert pinvi_front_address.problems(_document(value), [_API]) == []


@pytest.mark.parametrize("value", _BAD)
def test_wildcards_ranges_and_typos_are_refused_by_name_only(value: str) -> None:
    (problem,) = pinvi_front_address.problems(_document(value), [_API])
    assert problem.startswith(_ROOT_ENV)
    assert _FRONT not in problem
    assert pinvi_front_address.problems(_document(value), ["other-app"]) == []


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


@pytest.mark.parametrize(("trusted", "peer", "forwarded", "expected"), [
    # 앞단 주소를 넣지 않으면 지금과 같다.
    (_DEFAULT, _FRONT, [_VISITOR], _FRONT),
    # 앞단이 헤더를 보내지 않으면 지금과 같다.
    (_WITH_FRONT, _FRONT, [], _FRONT),
    (_WITH_FRONT, _FRONT, [_VISITOR], _VISITOR),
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
