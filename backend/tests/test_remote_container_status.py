"""원격 HTTP 관측은 로컬 Docker 상태나 변경 권한이 아니다."""

import asyncio
import re
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from docker.errors import NotFound

from kor_travel_docker_manager.services import registry


@pytest.fixture
def remote_registry(monkeypatch, tmp_path):
    import yaml

    root = Path(__file__).resolve().parents[2]
    config = yaml.safe_load((root / "config/docker-targets.yml").read_text())
    monkeypatch.setattr(registry, "load_targets_config", lambda: config)
    monkeypatch.setenv(registry.PROJECT_ROOT_ENV, str(tmp_path))
    monkeypatch.setenv("KTDM_HOST", registry.default_host(config))
    return config


@pytest.mark.parametrize("docker_available", [True, False])
def test_missing_remote_container_is_observed_not_reported_as_local_absent(remote_registry, monkeypatch, docker_available):
    from kor_travel_docker_manager.services import docker_service as module

    monkeypatch.setattr(module.DockerService, "_backup_default_config", lambda self: None)
    service = module.DockerService()
    def missing(_name):
        raise NotFound("missing")
    def unavailable():
        raise RuntimeError("offline")
    monkeypatch.setattr(service, "_get_client", (lambda: SimpleNamespace(containers=SimpleNamespace(get=missing, list=lambda **kwargs: []))) if docker_available else unavailable)
    monkeypatch.setattr(module, "get_compose_config", lambda: {})
    observed = {}
    def probe(connections):
        observed.update(connections)
        return {name: "up" for name in connections}
    monkeypatch.setattr(module, "probe_remote_connections", probe, raising=False)
    entries = {entry["id"]: entry for entry in service.get_containers_status()}
    remote = entries["kor-travel-geo-api"]
    assert remote["status"] == "up"
    assert remote["remote"] is True
    assert "metrics" not in remote and "config" not in remote
    assert observed["kor-travel-geo-api"].endswith(":12501/v1/readyz")
    assert observed["kor-travel-weather-web"].endswith(":12205/login")
    assert entries["kor-travel-shared-postgresql"]["status"] == ("not_created" if docker_available else "offline")


def test_existing_local_orphan_keeps_docker_status_and_stop_path(remote_registry, monkeypatch):
    from kor_travel_docker_manager.services import docker_service as module

    monkeypatch.setattr(module.DockerService, "_backup_default_config", lambda self: None)
    service = module.DockerService()
    local = SimpleNamespace(status="running", attrs={"Id": "owned-test", "State": {"Status": "running"}},
                            image=SimpleNamespace(tags=["test-image"], short_id="test-image"))
    def get(name):
        if name == remote_registry["containers"]["kor-travel-geo-api"]["name"]:
            return local
        raise NotFound("missing")
    monkeypatch.setattr(service, "_get_client", lambda: SimpleNamespace(containers=SimpleNamespace(get=get, list=lambda **kwargs: [])))
    monkeypatch.setattr(module, "get_compose_config", lambda: {})
    monkeypatch.setattr(module.metrics_collector, "get_latest_metric", lambda *_a, **_k: {})
    observed = []
    monkeypatch.setattr(module, "probe_remote_connections", lambda values: observed.extend(values) or {name: "remote" for name in values}, raising=False)
    entries = {entry["id"]: entry for entry in service.get_containers_status()}
    assert entries["kor-travel-geo-api"]["status"] == "running"
    assert not entries["kor-travel-geo-api"].get("remote")
    assert "kor-travel-geo-api" not in observed


def test_remote_http_observation_reads_no_body_redirect_auth_or_environment_proxy():
    import asyncio

    import httpx

    from kor_travel_docker_manager.services.remote_status import _probe_connections

    requests = []
    closed = []
    class Body(httpx.AsyncByteStream):
        async def __aiter__(self):
            pytest.fail("observation consumed response body")
            yield b"unreachable"
        async def aclose(self):
            closed.append(1)
    async def handle(request):
        requests.append(request)
        code = {"/ok": 200, "/redirect": 302, "/unauthorized": 401}[request.url.path]
        return httpx.Response(code, headers={"location": "https://example.invalid/forbidden"}, stream=Body())
    result = asyncio.run(_probe_connections({
        "ok": "https://example.invalid/ok", "redirect": "https://example.invalid/redirect",
        "bad": "https://example.invalid/unauthorized", "grpc": "gRPC service",
    }, transport=httpx.MockTransport(handle)))
    assert result == {"ok": "up", "redirect": "up", "bad": "auth", "grpc": "remote"}
    assert len(requests) == len(closed) == 3
    assert all(request.method == "GET" and "authorization" not in request.headers for request in requests)


def test_remote_probe_checks_all_connections_and_bounds_concurrency_and_total_time():
    import asyncio
    from unittest.mock import patch

    import httpx

    from kor_travel_docker_manager.services.remote_status import _probe_connections

    active = maximum = completed = 0
    cancelled = []
    clock_ms = 0
    async def handle(request):
        nonlocal active, maximum, completed
        active += 1
        maximum = max(maximum, active)
        try:
            if request.url.path == "/slow":
                started = clock_ms
                try:
                    await asyncio.sleep(10)
                except asyncio.CancelledError:
                    cancelled.append(clock_ms - started)
                    raise
            elif request.url.path == "/refused":
                raise httpx.ConnectError("private raw cause", request=request)
            else:
                await asyncio.sleep(0.005)
            return httpx.Response(200)
        finally:
            active -= 1
            completed += 1

    connections = {
        "all": "http://example.invalid/slow http://example.invalid/refused http://example.invalid/fast",
        **{str(index): f"http://example.invalid/{index}" for index in range(8)},
        "credential": "https://user:never-send@example.invalid/auth",
    }

    async def run_probes():
        nonlocal clock_ms
        # CI 부하와 무관하게 이 테스트의 전용 루프만 한 차례에 1ms씩 진행한다.
        # 실제 asyncio.timeout과 세마포어, 5ms 응답과 50ms 예산은 그대로 검증한다.
        loop = asyncio.get_running_loop()
        with patch.object(loop, "time", lambda: clock_ms / 1000):
            task = asyncio.create_task(_probe_connections(
                connections, timeout_seconds=0.05, transport=httpx.MockTransport(handle),
            ))
            while not task.done():
                await asyncio.sleep(0)
                clock_ms += 1
            return await task

    result = asyncio.run(run_probes())
    assert len(cancelled) == 1 and 50 <= cancelled[0] <= 52
    assert result["all"] == "unreachable" and result["credential"] == "unreachable"
    assert all(result[str(index)] == "up" for index in range(8))
    assert completed == 11 and active == 0 and maximum == 4


def test_remote_status_uses_one_registry_snapshot(remote_registry, monkeypatch):
    from kor_travel_docker_manager.services import docker_service as module

    original = registry.current_host
    calls = []
    monkeypatch.setattr(registry, "current_host", lambda config: calls.append(1) or original(config))
    monkeypatch.setattr(module, "get_compose_config", lambda: {})
    monkeypatch.setattr(module.DockerService, "_backup_default_config", lambda self: None)
    service = module.DockerService()
    def unavailable():
        raise RuntimeError("offline")
    monkeypatch.setattr(service, "_get_client", unavailable)
    monkeypatch.setattr(module, "probe_remote_connections", lambda values: {name: "remote" for name in values})
    assert service.get_containers_status()
    assert len(calls) == 1


@pytest.mark.parametrize(("code", "state"), [
    (200, "up"), (204, "up"), (302, "up"), (401, "auth"), (403, "denied"),
    (400, "down"), (404, "down"), (429, "down"), (500, "down"), (502, "down"), (503, "down"),
])
def test_error_answers_tell_login_and_denial_apart(code: int, state: str) -> None:
    import asyncio

    import httpx

    from kor_travel_docker_manager.services.remote_status import _probe_connections

    transport = httpx.MockTransport(lambda _request: httpx.Response(code))
    assert asyncio.run(_probe_connections({"app": "http://example.invalid"}, transport=transport)) == {"app": state}
    # 주소가 여럿이면 하나가 정상이어도 나쁜 쪽을 따른다.
    mixed = httpx.MockTransport(lambda request: httpx.Response(code if request.url.path == "/b" else 200))
    connection = "http://example.invalid/a http://example.invalid/b"
    assert asyncio.run(_probe_connections({"app": connection}, transport=mixed)) == {"app": state}


def test_a_refused_port_is_told_apart_from_a_server_that_does_not_answer() -> None:
    import asyncio
    import socket

    import httpx

    from kor_travel_docker_manager.services.remote_status import (
        _probe_connections,
        probe_remote_connections,
    )

    with socket.socket() as reserved:  # 열지 않은 포트: 진짜 소켓의 거절이 끝까지 전달되는지 본다.
        reserved.bind(("127.0.0.1", 0))
        address = f"http://127.0.0.1:{reserved.getsockname()[1]}/health"
        assert probe_remote_connections({"app": address}) == {"app": "refused"}

    def fail(error: Exception) -> dict[str, str]:
        def handle(_request: httpx.Request) -> httpx.Response:
            raise error
        return asyncio.run(_probe_connections({"app": "http://example.invalid"}, transport=httpx.MockTransport(handle)))

    for error in (httpx.ConnectTimeout("t"), httpx.ReadTimeout("t"), httpx.ConnectError("no route"), httpx.ReadError("r")):
        assert fail(error) == {"app": "unreachable"}


@pytest.mark.parametrize(("code", "health_path", "state"), [
    (401, None, "auth"), (401, "/health", "denied"), (403, None, "denied"), (403, "/health", "denied"),
    (200, "/health", "up"), (503, "/health", "down"),
])
def test_a_registered_health_address_must_open_without_login(
    monkeypatch: pytest.MonkeyPatch, code: int, health_path: str | None, state: str
) -> None:
    from kor_travel_docker_manager.services import docker_service as module
    from kor_travel_docker_manager.services.remote_status import _response_state

    asked: dict[str, str] = {}
    monkeypatch.setattr(module, "probe_remote_connections",
                        lambda values: asked.update(values) or {name: _response_state(code) for name in values})
    entry = {"id": "app", "connection": "http://192.0.2.1:20001", "status": "not_created"}
    rows = module._observe_remote_containers([entry], {"app": {"health_path": health_path} if health_path else {}})
    assert rows[0]["status"] == state and asked == {"app": "http://192.0.2.1:20001" + (health_path or "")}


def test_a_health_path_keeps_only_the_first_origin() -> None:
    from kor_travel_docker_manager.services.remote_status import health_url

    assert health_url("http://192.0.2.1:11001 (Basic Auth, /health만 무인증)", "/health") == "http://192.0.2.1:11001/health"
    assert health_url("http://192.0.2.1:12602/mcp", None) == "http://192.0.2.1:12602/mcp"
    assert health_url("gRPC service", None) == "gRPC service"


@pytest.mark.parametrize(("connection", "port", "url"), [
    ("http://192.0.2.1:12402", 12401, "http://192.0.2.1:12401/health"),
    ("http://192.0.2.1:12402", None, "http://192.0.2.1:12402/health"),
    ("https://app.example", 12401, "https://app.example:12401/health"),
    ("http://[2001:db8::1]:12402", 12401, "http://[2001:db8::1]:12401/health"),
])
def test_a_health_port_replaces_the_port_of_the_connection(
    monkeypatch: pytest.MonkeyPatch, connection: str, port: int | None, url: str
) -> None:
    from kor_travel_docker_manager.services import docker_service as module

    asked: dict[str, str] = {}
    monkeypatch.setattr(module, "probe_remote_connections", lambda values: asked.update(values) or dict.fromkeys(values, "up"))
    spec = {"health_path": "/health"} | ({"health_port": port} if port else {})
    module._observe_remote_containers([{"id": "app", "connection": connection, "status": "not_created"}], {"app": spec})
    assert asked == {"app": url}


def test_the_forest_backend_is_seen_through_its_gateway() -> None:
    forest = registry.load_targets_config()["containers"]["kor-travel-forest-backend"]
    assert (forest["health_port"], forest["ready_path"]) == (12401, "/readyz") and forest["connection"].endswith(":12402")


def test_apps_that_answer_readiness_are_judged_by_it() -> None:
    """앱의 준비 상태 주소. compose의 상태 점검은 이 주소를 부르지 않는다. DB가 끊겼다고 앱이 비정상으로 바뀌면 안 된다."""

    from kor_travel_docker_manager.services.remote_status import readiness_urls

    config = registry.load_targets_config()
    assert readiness_urls(config["containers"]) == {
        "kor-travel-geo-api": "http://127.0.0.1:12501/v1/readyz",
        "kor-travel-concierge-api": "http://127.0.0.1:12601/readyz",
        "kor-travel-map-api": "http://127.0.0.1:12701/readyz",
        "pinvi-api": "http://127.0.0.1:12801/readyz",
        "kor-travel-weather-api": "http://127.0.0.1:12201/readyz",
        "kor-travel-transport-backend": "http://127.0.0.1:12302/readyz",
        "kor-travel-transport-fuel-api-gateway": "http://127.0.0.1:12307/readyz",
        "kor-travel-forest-backend": "http://127.0.0.1:12402/readyz",
    }
    compose = (Path(__file__).resolve().parents[2] / "docker-compose.yml").read_text(encoding="utf-8")
    assert "readyz" not in compose


def test_a_remote_app_is_seen_through_its_readiness_address(monkeypatch: pytest.MonkeyPatch) -> None:
    from kor_travel_docker_manager.services import docker_service as module

    asked: dict[str, str] = {}
    monkeypatch.setattr(module, "probe_remote_connections", lambda values: asked.update(values) or dict.fromkeys(values, "auth"))
    spec = {"health_path": "/health", "ready_path": "/readyz", "health_port": 12401}
    rows = module._observe_remote_containers(
        [{"id": "app", "connection": "http://192.0.2.1:12402", "status": "not_created"}], {"app": spec})
    assert asked == {"app": "http://192.0.2.1:12401/readyz"} and rows[0]["status"] == "denied"


@pytest.mark.parametrize(("state", "code", "ready", "sample"), [
    ("running", 200, True, 1), ("running", 503, False, 0), ("running", 404, False, 0), ("exited", 503, None, None),
])
def test_the_collector_reports_readiness_and_changes_nothing(
    monkeypatch: pytest.MonkeyPatch, state: str, code: int, ready: bool | None, sample: int | None
) -> None:
    """준비 상태는 지표와 화면에만 쓴다. 실패해도 컨테이너에는 읽는 호출만 간다."""

    from types import SimpleNamespace

    from kor_travel_docker_manager.services import metrics_collector as module
    from kor_travel_docker_manager.services import remote_status

    probe = remote_status._probe_connections
    asked: list[str] = []

    def answer(request: httpx.Request) -> httpx.Response:
        asked.append(str(request.url))
        return httpx.Response(code)

    monkeypatch.setattr(remote_status, "_probe_connections",
                        lambda values: probe(values, transport=httpx.MockTransport(answer)))
    base = {"display_name": "앱", "role": "app", "compose_service": "app", "expected_ports": []}
    monkeypatch.setattr(module, "MANAGED_CONTAINERS", {
        "app": {**base, "name": "app", "connection": "http://192.0.2.1:12801", "ready_path": "/readyz"},
        "web": {**base, "name": "web", "connection": "http://192.0.2.1:12805"},
    })
    monkeypatch.setattr(module, "observed_container_specs", lambda *_a: {})
    monkeypatch.setattr(module.metrics_service, "save_metric", lambda **_k: None)

    # `get`과 `stats` 말고는 없는 대역이다. 다시 띄우려 하면 AttributeError로 드러난다.
    def get(name: str) -> SimpleNamespace:
        return SimpleNamespace(name=name, status=state, attrs={"Id": name, "State": {"Status": state}}, stats=lambda **_k: {})

    collector = module.MetricsCollector()
    collector.set_docker_client_provider(lambda: SimpleNamespace(containers=SimpleNamespace(get=get)))  # type: ignore[arg-type,return-value]
    asyncio.run(collector.collect_metrics())
    assert asked == ["http://127.0.0.1:12801/readyz"]
    assert collector.get_ready("app", "app") is ready
    assert collector.get_ready("app", "older") is None and collector.get_ready("web", "web") is None
    lines = [line for line in collector.render_prometheus_metrics().splitlines() if line.startswith("ktdm_container_ready{")]
    assert [line.rpartition(" ")[2] for line in lines] == ([] if sample is None else [str(sample)])
    observation = collector.get_container_observation("app")
    assert observation is not None and observation["collection_errors_total"] == 0


def test_registered_health_paths_match_what_compose_checks() -> None:
    """compose의 상태 점검과 같은 경로여야 한다. 한쪽만 바뀌면 정상인 앱이 `down`으로 보인다."""

    import yaml

    compose = yaml.safe_load((Path(__file__).resolve().parents[2] / "docker-compose.yml").read_text(encoding="utf-8"))
    config = registry.load_targets_config()
    compared = {}
    for name, spec in config["containers"].items():
        service = compose["services"].get(spec["compose_service"], {})
        test = " ".join(map(str, (service.get("healthcheck") or {}).get("test") or []))
        urls = re.findall(r"http://(?:127\.0\.0\.1|localhost):(?:\$\{[^}]+\}|\d+)(/[A-Za-z0-9._/-]*)", test)
        if "health_path" in spec and not spec.get("external_project") and urls:
            compared[name] = (spec["health_path"], urls[0])
    assert all(registered == checked for registered, checked in compared.values()), compared
    assert {"kor-travel-geo-api", "kor-travel-weather-api", "kor-travel-weather-web", "kor-travel-map-api", "kor-travel-concierge-mcp"} <= set(compared)


@pytest.mark.parametrize(("scheme", "loads"), [("http", 0), ("https", 1)])
def test_certificates_are_read_only_for_https_addresses(monkeypatch: pytest.MonkeyPatch, scheme: str, loads: int) -> None:
    """수집할 때마다 인증서 묶음을 읽으면 그동안 event loop가 멈춘다. https 주소의 인증서 확인은 그대로다."""

    import ssl

    from kor_travel_docker_manager.services import remote_status

    contexts: list[ssl.SSLContext] = []
    original = ssl.create_default_context

    def create(*args: Any, **kwargs: Any) -> ssl.SSLContext:
        contexts.append(original(*args, **kwargs))
        return contexts[-1]

    monkeypatch.setattr(ssl, "create_default_context", create)
    asyncio.run(remote_status._probe_connections({"app": f"{scheme}://127.0.0.1:9/readyz"}))
    assert len(contexts) == loads
    assert all(context.verify_mode == ssl.CERT_REQUIRED and context.check_hostname for context in contexts)
