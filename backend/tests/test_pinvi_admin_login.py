"""PinVi 관리자 로그인의 설정 배선. 재구축의 확인은 `test_pinvi_deploy_check.py`가 본다."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml

from kor_travel_docker_manager.services import h1_preflight, pinvi_admin_login, ui_password_store

_ROOT = Path(__file__).resolve().parents[2]
_PROXY, _SESSION = pinvi_admin_login.PROXY_SECRET_ENV, pinvi_admin_login.SESSION_SECRET_ENV
_HOPS, _ORIGINS = pinvi_admin_login.HOPS_ENV, pinvi_admin_login.ORIGINS_ENV
_BOTH = ("pinvi-api", "pinvi-web")


def _document(web: dict[str, str] | None = None, api: dict[str, str] | None = None) -> dict[str, Any]:
    return {"services": {"pinvi-api": {"image": "api:1", "environment": api or {}},
                         "pinvi-web": {"image": "web:1", "environment": web or {}}, "other": {"image": "o:1"}}}


def test_the_api_and_the_web_receive_the_same_secret_and_compose_does_not_require_it() -> None:
    services = yaml.safe_load((_ROOT / "docker-compose.yml").read_text(encoding="utf-8"))["services"]
    for name in (_PROXY, _SESSION, _HOPS, _ORIGINS):
        holders = {service: spec["environment"][name] for service, spec in services.items() if name in str(spec)}
        expected = dict.fromkeys((*(_BOTH if name == _PROXY else ("pinvi-web",)), "pinvi-admin-web"), f"${{{name}:-}}")
        if name in (_PROXY, _SESSION):  # 관리 화면을 나누면 공개 웹에서 비운다(`test_pinvi_admin_web_split.py`)
            expected["pinvi-web"] = f"${{PINVI_WEB_ADMIN_VALUES-{expected['pinvi-web']}}}"
        assert holders == expected


@pytest.mark.parametrize(("web", "message"), [
    ({}, None),
    ({_PROXY: "p" * 32, _SESSION: "s" * 32, _HOPS: "1", _ORIGINS: "https://a.example,http://127.0.0.1:12805"}, None),
    ({_PROXY: "p" * 31}, f"{_PROXY} must be 32-512"),
    ({_PROXY: "p" * 31 + "$$"}, None),  # 렌더의 `$$`는 컨테이너가 받을 `$` 하나다.
    ({_PROXY: "p" * 30 + "$$"}, f"{_PROXY} must be 32-512"),
    ({_PROXY: "p" * 16 + " " + "p" * 16}, f"{_PROXY} must be 32-512"),
    ({_SESSION: "s"}, f"{_SESSION} must be 32-512"),
    ({_PROXY: "p" * 32, _SESSION: "p" * 32}, "must differ"),
    ({_HOPS: "17"}, _HOPS), ({_HOPS: "true"}, _HOPS), ({_HOPS: "-1"}, _HOPS),
    ({_ORIGINS: "a.example"}, _ORIGINS), ({_ORIGINS: "https://a.example/"}, _ORIGINS), ({_ORIGINS: "https://a.example,"}, _ORIGINS),
    ({_ORIGINS: "https://*.example"}, _ORIGINS), ({_ORIGINS: "https://a.example:x"}, _ORIGINS),
])
def test_only_wrong_values_are_refused(web: dict[str, str], message: str | None) -> None:
    found = pinvi_admin_login.problems(_document(web), _BOTH)
    assert found == [] if message is None else len(found) == 1 and message in found[0]
    assert not any(value in str(found) for value in web.values() if len(value) > 4)
    # 웹만의 설정은 API를 만드는 명령을 막지 않는다. 비밀은 API에서도 본다.
    assert pinvi_admin_login.problems(_document(web), ["pinvi-api", "other"]) == []
    assert bool(pinvi_admin_login.problems(_document(api={_PROXY: "short"}), ["pinvi-api"]))


@pytest.mark.real_h1_preflight
@pytest.mark.parametrize(("service", "refused"), [("pinvi-api", True), ("pinvi-web", True), ("other", False)])
def test_a_short_secret_stops_every_command_that_creates_pinvi(
    monkeypatch: pytest.MonkeyPatch, service: str, refused: bool
) -> None:
    monkeypatch.setattr(h1_preflight.Preflight, "missing", lambda *_a, **_k: [])
    monkeypatch.setattr(ui_password_store, "problems", lambda *_a, **_k: [])
    command = ["docker", "compose", "-f", "-", "up", "-d", "--no-deps", service]
    document = _document({_PROXY: "short"}, {_PROXY: "short", "PINVI_MCP_JWT_SECRET": "m" * 32})
    if refused:
        with pytest.raises(h1_preflight.H1PreflightError, match=_PROXY):
            h1_preflight.assert_render_capabilities(command, document)
    else:
        h1_preflight.assert_render_capabilities(command, document)
