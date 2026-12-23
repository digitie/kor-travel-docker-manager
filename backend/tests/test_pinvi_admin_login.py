"""PinVi 관리자 로그인의 설정 배선과, 그 로그인으로 도는 재구축 확인(smoke). 재구축 순서는 `test_pinned_runtime_rebuild.py`가 본다."""

from __future__ import annotations

import json
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import yaml
from test_c6c_cancel_probe_resume import _fixture, _rehearsal_environment

from kor_travel_docker_manager.services import c6c_deployment as c6c
from kor_travel_docker_manager.services import h1_preflight, pinvi_admin_login, ui_password_store
from kor_travel_docker_manager.services.errors import DeploymentContractError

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
        assert holders == dict.fromkeys(_BOTH if name == _PROXY else ("pinvi-web",), f"${{{name}:-}}")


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


# ── smoke ────────────────────────────────────────────────────────────────────


@pytest.fixture
def web() -> Iterator[SimpleNamespace]:
    """새 PinVi 웹의 대역. 쿠키는 https 공개 주소처럼 Secure다."""

    seen: list[tuple[str, str]] = []
    state = SimpleNamespace(seen=seen, password="right", signed_in=False, url="")

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args: Any) -> None:
            pass

        def _reply(self, status: int, body: dict[str, Any], cookie: str | None = None) -> None:
            data = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            if cookie is not None:
                self.send_header("Set-Cookie", f"pinvi_admin_session={cookie}; Path=/; HttpOnly; SameSite=Strict; Secure")
            self.end_headers()
            self.wfile.write(data)

        def _handle(self) -> None:
            seen.append((self.command, self.path))
            body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            if self.command == "POST" and self.headers.get("Origin") != state.url:
                return self._reply(403, {"error": "INVALID_ORIGIN"})
            if self.path == "/api/auth/login":
                asked = json.loads(body)
                if asked != {"username": "owner", "password": state.password}:
                    return self._reply(401, {"error": "INVALID_CREDENTIALS"})
                state.signed_in = True
                return self._reply(200, {"ok": True, "next": "/admin"}, "token")
            if not state.signed_in or self.headers.get("Cookie") != "pinvi_admin_session=token":
                return self._reply(401, {"code": "AUTH_REQUIRED"})
            if self.path == "/api/auth/logout":
                state.signed_in = False
                return self._reply(200, {"ok": True}, "; Max-Age=0")
            if self.path.endswith("/cancel"):
                return self._reply(409, {"error": {"code": "PIPELINE_CANCELLATION_UNSAFE", "details": {}}})
            return self._reply(200, {})

        do_GET = do_POST = _handle

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    state.url = f"http://127.0.0.1:{server.server_port}"
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield state
    server.shutdown()
    server.server_close()


def _run_smoke(monkeypatch: pytest.MonkeyPatch, url: str, password: str) -> list[dict[str, int | str]]:
    consumed = _fixture(state="consumed", cancellation_id="33333333-3333-3333-3333-333333333333")
    finalized = _fixture(state="finalized", cancellation_id="33333333-3333-3333-3333-333333333333")
    state = c6c.PinviCancelProbeState(transaction_id=consumed.transaction_id, fixture=_fixture(state="armed"))
    monkeypatch.setattr(c6c, "_ensure_c6c_cancel_probe_fixture", lambda *_a: state.fixture)
    monkeypatch.setattr(c6c, "_read_c6c_cancel_probe_fixture", lambda *_a: consumed)
    monkeypatch.setattr(c6c, "_finalize_c6c_cancel_probe_fixture", lambda _c, kept: setattr(kept, "fixture", finalized))
    monkeypatch.setattr(c6c, "_validate_owned_cancel_error_details", lambda *_a, **_k: consumed.cancellation_id)
    monkeypatch.setattr(c6c, "_validate_pinvi_etl_summary", lambda _p: True)
    monkeypatch.setattr(c6c, "_validate_pinvi_provider_sync", lambda _p: True)
    smoke = SimpleNamespace(pinvi_api_base_url="http://unused.invalid", pinvi_web_base_url=url,
                            pinvi_admin_ui_username="owner", pinvi_admin_ui_password=password)
    config: Any = SimpleNamespace(smoke=smoke)
    return c6c.run_pinvi_canonical_smoke(config, cancel_probe_state=state, admin_ui=True)


def test_the_smoke_signs_in_through_the_web_and_calls_the_admin_api_behind_it(
    monkeypatch: pytest.MonkeyPatch, web: SimpleNamespace
) -> None:
    results = _run_smoke(monkeypatch, web.url, "right")
    proxied = "/api/admin-proxy/admin"
    assert web.seen == [
        ("POST", "/api/auth/login"),
        ("GET", f"{proxied}/ops/pinvi/etl-summary"),
        ("GET", f"{proxied}/provider-sync"),
        ("POST", f"{proxied}/provider-sync/import-jobs/22222222-2222-2222-2222-222222222222/cancel"),
        ("POST", "/api/auth/logout"),
        ("GET", f"{proxied}/provider-sync"),
    ]
    assert [row["name"] for row in results][-2:] == ["pinvi_logout", "pinvi_post_logout_protected"]


def test_the_smoke_stops_at_a_refused_login(monkeypatch: pytest.MonkeyPatch, web: SimpleNamespace) -> None:
    with pytest.raises(DeploymentContractError, match="login smoke failed"):
        _run_smoke(monkeypatch, web.url, "wrong")
    assert web.seen == [("POST", "/api/auth/login")]


@pytest.mark.parametrize(("extra", "username"), [
    ({}, "admin"), ({"PINVI_ADMIN_UI_USERNAME": "owner"}, "owner"),
    ({"PINVI_ADMIN_UI_USERNAME": "owner", "KTDM_C6C_PINVI_ADMIN_UI_USERNAME": "deploy"}, "deploy"),
])
def test_the_smoke_account_is_read_from_the_root_env(extra: dict[str, str], username: str) -> None:
    values = _rehearsal_environment() | extra | {"KTDM_C6C_PINVI_ADMIN_UI_PASSWORD": "secret-value"}
    smoke = c6c.load_c6c_deployment_config_from_environment(values).smoke
    assert (smoke.pinvi_admin_ui_username, smoke.pinvi_admin_ui_password) == (username, "secret-value")
    assert "secret-value" not in repr(smoke)
