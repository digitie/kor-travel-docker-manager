"""관리자 로그인 없이 새 PinVi를 확인하는 `pinvi_deploy_check`. 재구축 순서는 `test_pinned_runtime_rebuild.py`가 본다."""

from __future__ import annotations

import json
import subprocess
import threading
from collections.abc import Iterator, Sequence
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace
from typing import Any

import pytest
from test_c6c_cancel_probe_resume import _fixture

from kor_travel_docker_manager.services import c6c_deployment as c6c
from kor_travel_docker_manager.services import pinvi_deploy_check as subject
from kor_travel_docker_manager.services.errors import DeploymentContractError
from kor_travel_docker_manager.services.ui_password_store import Docker

_SENTINEL = "must-not-be-shown"


class _Docker:
    """`docker` 대역. 차례대로 답하고 마지막 답을 되풀이한다."""

    def __init__(self, *answers: tuple[int, Any]) -> None:
        self.calls: list[list[str]] = []
        self._answers = list(answers)

    def __call__(self, argv: Sequence[str], **_: Any) -> subprocess.CompletedProcess[bytes]:
        self.calls.append(list(argv))
        code, body = self._answers.pop(0) if len(self._answers) > 1 else self._answers[0]
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        return subprocess.CompletedProcess(argv, code, data, _SENTINEL.encode())


def _check(docker: _Docker, waits: list[float] | None = None) -> subject.PinviDeployCheck:
    return subject.PinviDeployCheck(
        api_container="api", web_container="web", docker=Docker(runner=docker),
        sleep=(waits if waits is not None else []).append,
    )


_READS = {"etl_summary": {"e": 1}, "provider_sync": {"p": 1}, "admin_login": None}


# ── 이미지와 읽기 명령 ────────────────────────────────────────────────────────


@pytest.mark.parametrize(("code", "expected"), [(0, True), (3, False), (1, None), (125, None)])
def test_only_a_clear_answer_says_whether_the_image_has_the_command(code: int, expected: bool | None) -> None:
    docker = _Docker((code, b""))
    if expected is None:
        with pytest.raises(DeploymentContractError, match="could not be inspected"):
            subject.has_command("api:1", Docker(runner=docker))
    else:
        assert subject.has_command("api:1", Docker(runner=docker)) is expected
    assert docker.calls[0][-1] == "/app/app/commands/deploy_check.py" and "none" in docker.calls[0]


def test_the_command_runs_in_the_api_container_without_arguments() -> None:
    docker = _Docker((0, _READS))
    assert _check(docker).read_map() == _READS
    assert docker.calls == [["docker", "exec", "api", "pinvi-deploy-check"]]


@pytest.mark.parametrize(("code", "body", "message"), [
    (3, {"fault": "map_denied", "admin_login": None}, "토큰을 거절"),
    (3, {"fault": "map_contract", "admin_login": None}, "아는 모양이 아니다"),
    (3, {"fault": _SENTINEL, "admin_login": None}, "Map을 읽지 못했다"),
    (1, b"", "could not run"), (127, _SENTINEL.encode(), "could not run"), (0, b"[]", "could not run"),
    (1, _READS, "could not run"),
])
def test_a_failed_command_fails_once_and_says_which_kind(code: int, body: Any, message: str) -> None:
    docker, waits = _Docker((code, body)), list[float]()
    with pytest.raises(DeploymentContractError, match=message) as raised:
        _check(docker, waits).read_map()
    assert len(docker.calls) == 1 and waits == [] and _SENTINEL not in str(raised.value)


def test_only_an_unreachable_map_is_asked_again_and_not_forever() -> None:
    down = (3, {"fault": "map_unreachable", "admin_login": None})
    waits: list[float] = []
    assert _check(_Docker(down, down, (0, _READS)), waits).read_map() == _READS and waits == [5.0, 10.0]
    docker = _Docker(down)
    with pytest.raises(DeploymentContractError, match="연결하지 못했다"):
        _check(docker).read_map()
    assert len(docker.calls) == 5


def test_the_map_retry_has_a_wall_clock_budget(monkeypatch: pytest.MonkeyPatch) -> None:
    clock = iter([0.0, 100.0, 175.0])
    monkeypatch.setattr(subject.time, "monotonic", lambda: next(clock))
    docker = _Docker((3, {"fault": "map_unreachable"}))
    with pytest.raises(DeploymentContractError, match="연결하지 못했다"):
        _check(docker).read_map()
    assert len(docker.calls) == 2


# ── smoke와의 이음 ────────────────────────────────────────────────────────────


def _smoke(monkeypatch: pytest.MonkeyPatch, reads: dict[str, Any], cancel: c6c.HttpProbeResponse) -> tuple[Any, list[Any]]:
    armed = _fixture(state="armed")
    consumed, finalized = (_fixture(state=state, cancellation_id="33333333-3333-3333-3333-333333333333")
                           for state in ("consumed", "finalized"))
    state = c6c.PinviCancelProbeState(transaction_id=armed.transaction_id, fixture=armed)
    asked: list[Any] = []

    def request(_opener: Any, url: str, **kwargs: Any) -> c6c.HttpProbeResponse:
        asked.append((kwargs["method"], url, kwargs["headers"]))
        return cancel

    monkeypatch.setattr(c6c, "_session_request", request)
    monkeypatch.setattr(c6c, "_ensure_c6c_cancel_probe_fixture", lambda *_a: state.fixture)
    monkeypatch.setattr(c6c, "_read_c6c_cancel_probe_fixture", lambda *_a: consumed)
    monkeypatch.setattr(c6c, "_finalize_c6c_cancel_probe_fixture", lambda _c, kept: setattr(kept, "fixture", finalized))
    monkeypatch.setattr(c6c, "_validate_owned_cancel_error_details", lambda details, **_k: details["id"])
    monkeypatch.setattr(c6c, "_validate_pinvi_etl_summary", lambda value: value == {"e": 1})
    monkeypatch.setattr(c6c, "_validate_pinvi_provider_sync", lambda value: value == {"p": 1})
    config: Any = SimpleNamespace(smoke=SimpleNamespace(), base_url="http://map.test/", cancel_token="cancel")
    return lambda: c6c.run_pinvi_canonical_smoke(config, cancel_probe_state=state, read_map=lambda: reads), asked


def _refused(status: int = 409) -> c6c.HttpProbeResponse:
    # Map의 problem 본문 그대로다. PinVi처럼 `error` 안에 있지 않다.
    return c6c.HttpProbeResponse(status=status, retry_after=None, payload={
        "code": "PIPELINE_CANCELLATION_UNSAFE", "details": {"id": "33333333-3333-3333-3333-333333333333"}})


def test_the_smoke_uses_the_reads_and_asks_only_the_map_for_the_cancellation(monkeypatch: pytest.MonkeyPatch) -> None:
    run, asked = _smoke(monkeypatch, _READS, _refused())
    assert [row["name"] for row in run()] == ["pinvi_etl_summary", "pinvi_provider_sync", "pinvi_cancel_error"]
    assert asked == [("POST", "http://map.test/v1/ops/pipeline/executions/import_job/22222222-2222-2222-2222-222222222222/cancel", {
        "Content-Type": "application/json", "X-Kor-Travel-Map-Ops-Token": "cancel", "X-Kor-Travel-Map-Ops-Scope": "ops:cancel"})]


@pytest.mark.parametrize(("reads", "status", "message"), [
    ({**_READS, "etl_summary": {}}, 409, "etl_summary"), ({"etl_summary": {"e": 1}}, 409, "provider_sync"),
    (_READS, 200, "PIPELINE_CANCELLATION_UNSAFE"),
])
def test_the_smoke_keeps_its_criteria_for_the_reads_and_the_cancellation(
    monkeypatch: pytest.MonkeyPatch, reads: dict[str, Any], status: int, message: str
) -> None:
    run, _asked = _smoke(monkeypatch, reads, _refused(status))
    with pytest.raises(DeploymentContractError, match=message):
        run()


# ── 관리자 로그인 ─────────────────────────────────────────────────────────────


@pytest.fixture
def site() -> Iterator[SimpleNamespace]:
    """PinVi API와 웹의 대역. 주소마다 (상태, 본문)을 바꿀 수 있다."""

    state = SimpleNamespace(url="", seen=[], answers={
        "/health/admin-login": (200, {"ready": True}), "/admin/login": (200, {}),
        "/api/auth/login": (401, {"error": "INVALID_CREDENTIALS"}),
        "/login": (200, {}), "/auth/login": (401, {"error": {"code": "INVALID_CREDENTIALS"}}),
    })

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args: Any) -> None:
            pass

        def _handle(self) -> None:
            body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            state.seen.append((self.command, self.path, self.headers.get("Origin"), body))
            status, answer = state.answers[self.path]
            data = json.dumps(answer).encode()
            self.send_response(status)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        do_GET = do_POST = _handle

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    state.url = f"http://127.0.0.1:{server.server_port}"
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield state
    server.shutdown()
    server.server_close()


def _report(
    site: SimpleNamespace, *, fault: str | None = None, secret: tuple[int, bytes] = (0, b"422\n")
) -> subject.LoginReport:
    docker = _Docker((0, {**_READS, "admin_login": fault}), secret)
    check = _check(docker)
    check.read_map()
    found = check.logins(api_url=site.url, web_url=site.url, admin_url=site.url)
    assert docker.calls[1][:5] == ["docker", "exec", "web", "node", "-e"] and len(docker.calls) == 2
    return found


def _problems(site: SimpleNamespace, **options: Any) -> list[str]:
    found = _report(site, **options)
    assert found.open == found.user == ()
    return list(found.admin)


def test_working_logins_have_no_problem_and_each_is_tried_wrongly_once(site: SimpleNamespace) -> None:
    assert _report(site) == subject.LoginReport() and _report(site).warnings() == []
    site.seen.clear()
    _report(site)
    [user] = [json.loads(entry[3]) for entry in site.seen if entry[1] == "/auth/login"]
    assert user["email"] == "deploy-check@example.com" and len(user["password"]) >= 24
    logins = [entry for entry in site.seen if entry[1] == "/api/auth/login"]
    assert len(logins) == 1 and logins[0][2] == site.url
    assert json.loads(logins[0][3])["username"] == "deploy-check"


@pytest.mark.parametrize(("path", "answer", "message"), [
    ("/api/auth/login", (503, {"error": "AUTH_UNAVAILABLE"}), "저장소를 읽지 못한다"),
    ("/api/auth/login", (503, {"error": "AUTH_MISCONFIGURED"}), "세션 비밀이나 처음 비밀번호"),
    ("/api/auth/login", (429, {"error": "RATE_LIMITED"}), "확인하지 못했다(HTTP 429)"),
    ("/admin/login", (500, {}), "로그인 화면이 열리지 않는다"),
    ("/health/admin-login", (404, {}), "확인하지 못했다(HTTP 404)"),
    ("/health/admin-login", (503, {"ready": False}), "설정이 틀렸다"),
])
def test_each_answer_names_its_own_problem_and_is_not_repeated(
    site: SimpleNamespace, path: str, answer: tuple[int, Any], message: str
) -> None:
    site.answers[path] = answer
    found = _problems(site)
    assert len(found) == 1 and message in found[0]
    assert len([entry for entry in site.seen if entry[1] == path]) == 1


@pytest.mark.parametrize(("secret", "message"), [
    ((0, b"404\n"), "PINVI_ADMIN_PROXY_SECRET이 다르다"), ((0, b"0\n"), "확인하지 못했다"), ((0, b"503\n"), "확인하지 못했다"),
    ((1, b""), "확인하지 못했다(HTTP 없음)"),
])
def test_a_secret_that_differs_is_told_from_one_that_could_not_be_checked(
    site: SimpleNamespace, secret: tuple[int, bytes], message: str
) -> None:
    found = _problems(site, secret=secret)
    assert len(found) == 1 and message in found[0]


@pytest.mark.parametrize(("fault", "message"), [("missing", "비어 있다"), ("invalid", "형식"), ("reused", "값이 같다"),
                                                (_SENTINEL, "설정이 틀렸다")])
def test_a_wrong_api_setting_is_named_once_and_unknown_kinds_are_not_shown(
    site: SimpleNamespace, fault: str, message: str
) -> None:
    site.answers["/health/admin-login"] = (503, {"ready": False})
    found = _problems(site, fault=fault, secret=(0, b"503\n"))
    assert len(found) == 1 and message in found[0] and _SENTINEL not in found[0]


@pytest.mark.parametrize(("path", "answer", "message"), [
    ("/auth/login", (500, {}), "확인하지 못했다(HTTP 500)"), ("/auth/login", (429, {}), "확인하지 못했다(HTTP 429)"),
    ("/login", (502, {}), "로그인 화면이 열리지 않는다"),
])
def test_the_user_login_is_reported_apart_from_the_admin(
    site: SimpleNamespace, path: str, answer: tuple[int, Any], message: str
) -> None:
    site.answers[path] = answer
    found = _report(site)
    assert found.open == found.admin == () and len(found.user) == 1 and message in found.user[0]
    assert ["일반 사용자" in line for line in found.warnings()] == [True]


@pytest.mark.parametrize(("path", "name"), [("/api/auth/login", "관리자 로그인"), ("/auth/login", "일반 사용자 로그인")])
def test_a_wrong_login_that_works_comes_before_everything_else(site: SimpleNamespace, path: str, name: str) -> None:
    site.answers |= {path: (200, {"ok": True}), "/admin/login": (500, {}), "/login": (500, {})}
    found = _report(site)
    assert found.open == (name,) and found.warnings()[0].startswith("바로 확인: ") and name in found.warnings()[0]
    assert len(found.warnings()) == 3 and len([entry for entry in site.seen if entry[1] == path]) == 1


def test_no_answer_is_a_problem_for_each_check_and_never_an_exception() -> None:
    check = _check(_Docker((1, b"")))
    found = check.logins(api_url="http://127.0.0.1:9", web_url="http://127.0.0.1:9", admin_url="http://127.0.0.1:9")
    assert [text.partition(":")[0] for text in found.admin] == [
        "API의 관리자 설정", "API와 웹의 비밀이 같은지 확인하지 못했다(HTTP 없음)", "로그인 화면", "관리자 로그인"]
    assert [text.partition(":")[0] for text in found.user] == ["로그인 화면", "일반 사용자 로그인"]


def test_a_fault_in_the_check_itself_is_reported_as_not_checked(site: SimpleNamespace, monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(*_args: Any) -> None:
        raise RuntimeError(_SENTINEL)

    monkeypatch.setattr(subject.PinviDeployCheck, "_login", broken)
    found = _report(site)
    assert found.admin == ("관리자 로그인: 확인하지 못했다(RuntimeError)",) and found.open == found.user == ()
