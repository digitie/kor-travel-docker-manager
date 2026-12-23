"""H1 이미지 능력 사전 점검(`services/h1_preflight.py`)과 그것을 강제하는 두 compose mutation 경계 — Docker 없이."""

from __future__ import annotations

import importlib.util
import json
import subprocess
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import yaml

from kor_travel_docker_manager.services import h1_preflight as h1
from kor_travel_docker_manager.services.errors import DeploymentContractError

pytestmark = pytest.mark.real_h1_preflight

_ROOT = Path(__file__).resolve().parents[2]
_CURL = ["CMD", "curl", "-q", "--silent", "--fail", "http://127.0.0.1:1/"]
_ESCALATING = ["CMD", "find", "/tmp/kt-heartbeat", "-mmin", "+2", "-exec", "python", "-I", "-m",
               "kortravelcommon.heartbeat", "check", "--max-age", "120", "--escalate-after", "600",
               "--file", "{}", "+"]
_WRAPPER = ["python", "-m", "kortravelcommon.heartbeat", "run", "--file", "/tmp/kt-heartbeat", "--probe",
            "kortravelcommon.dagster_heartbeat:code_server_probe", "--", "dagster", "code-server", "start"]


def _caps(service: dict[str, Any]) -> set[str]:
    return {need.capability for need in h1.service_needs(service)}


def _pinvi_web() -> dict[str, Any]:
    services = yaml.safe_load((_ROOT / "docker-compose.yml").read_text(encoding="utf-8"))["services"]
    return services["pinvi-web"]


def test_needs_cover_exec_shell_and_heartbeat_forms() -> None:
    assert _caps({"healthcheck": {"test": _CURL}}) == {h1.CURL}
    assert _caps({"healthcheck": {"test": ["CMD", "/usr/bin/curl", "-q", "http://x/"]}}) == {h1.CURL}
    assert _caps({"healthcheck": {"test": ["CMD-SHELL", "curl -fsS http://x/ || exit 1"]}}) == {
        h1.CURL, h1.SHELL}
    assert _caps({"healthcheck": {"test": "curl -fsS http://x/"}}) == {h1.CURL, h1.SHELL}
    assert _caps({"healthcheck": {"test": _ESCALATING}}) == {h1.HEARTBEAT_ESCALATION}
    assert _caps({"healthcheck": {"test": ["CMD", "find", "f", "-mmin", "+2", "-exec", "false", "{}", "+"]}}) == set()
    assert _caps({"healthcheck": {"test": ["CMD", "pg_isready"]}}) == set()
    assert _caps({"healthcheck": {"test": _CURL, "disable": True}}) == set()
    assert _caps({"image": "x"}) == set()


@pytest.mark.parametrize("interpreter", ["python", "/usr/local/bin/python", "python3.13"])
@pytest.mark.parametrize("flags", [[], ["-I"], ["-I", "-u"]])
def test_heartbeat_command_with_any_interpreter_and_flags(interpreter: str, flags: list[str]) -> None:
    command = [interpreter, *flags, *_WRAPPER[1:]]
    needs = h1.service_needs({"command": command})
    assert {n.capability for n in needs} == {h1.HEARTBEAT, h1.HEARTBEAT_ENTRYPOINT}
    heartbeat = next(n for n in needs if n.capability == h1.HEARTBEAT)
    assert heartbeat.interpreter == interpreter
    assert heartbeat.probe == "kortravelcommon.dagster_heartbeat:code_server_probe"
    # 문자열 command(셸 형식)도 같은 판정이다.
    assert h1.service_needs({"command": " ".join(command)}) == needs


def test_pinvi_web_transitional_probe_needs_curl_or_node() -> None:
    assert _caps(_pinvi_web()) == {h1.CURL_OR_NODE, h1.SHELL}


def test_every_h1_probe_in_the_compose_is_covered() -> None:
    """compose의 curl·heartbeat healthcheck·command는 모두 점검 대상이다(빠지면 옛 이미지에 붙을 수 있다)."""
    services = yaml.safe_load((_ROOT / "docker-compose.yml").read_text(encoding="utf-8"))["services"]
    for name, service in services.items():
        test = (service.get("healthcheck") or {}).get("test") or []
        text = " ".join(str(word) for word in (test if isinstance(test, list) else [test]))
        caps = _caps(service)
        if "curl" in text.replace("/", " ").split():
            assert caps & {h1.CURL, h1.CURL_OR_NODE}, name
        if "kortravelcommon.heartbeat" in text:
            assert caps & {h1.HEARTBEAT, h1.HEARTBEAT_ESCALATION}, name
        if "kortravelcommon.heartbeat" in " ".join(str(w) for w in service.get("command") or []):
            assert h1.HEARTBEAT_ENTRYPOINT in caps, name


def test_creating_services_follows_compose_semantics() -> None:
    doc = {"services": {"a": {"depends_on": {"b": {}}}, "b": {"depends_on": ["c"]}, "c": {}, "d": {}}}
    assert h1.creating_services(["up", "-d", "a"], doc) == ["a", "b", "c"]
    assert h1.creating_services(["up", "-d", "--no-deps", "--wait-timeout", "120", "a"], doc) == ["a"]
    assert h1.creating_services(["--project-name", "p", "-f", "-", "up", "--pull", "never", "a", "d"], doc) == [
        "a", "b", "c", "d"]
    assert h1.creating_services(["up", "-d"], doc) == ["a", "b", "c", "d"]
    assert h1.creating_services(["create", "--no-deps", "d"], doc) == ["d"]
    assert h1.creating_services(["run", "--rm", "--no-deps", "-e", "X=1", "d", "up", "a"], doc) == ["d"]
    assert h1.creating_services(["ps"], doc) is None
    assert h1.creating_services(["restart", "a"], doc) is None
    assert h1.creating_services(["config", "--format", "json"], doc) is None


class FakeDocker:
    """`docker image inspect`·`docker run --entrypoint X image …`의 대역. 능력은 이미지별 집합."""

    def __init__(self, images: dict[str, dict[str, Any]]) -> None:
        self.images = images
        self.calls: list[list[str]] = []

    def __call__(self, argv, *, env=None):  # type: ignore[no-untyped-def]
        argv = list(argv)
        self.calls.append(argv)
        rest = argv[argv.index("docker") + 1:]
        while rest and rest[0] in {"--host", "-H"}:
            rest = rest[2:]
        if rest[:2] == ["image", "inspect"]:
            image = rest[-1]
            if image not in self.images:
                return subprocess.CompletedProcess(argv, 1, "", f"Error: No such image: {image}")
            info = {"Id": "sha256:" + image.replace(":", "-"),
                    "Config": {"Entrypoint": self.images[image].get("entrypoint")}}
            return subprocess.CompletedProcess(argv, 0, json.dumps(info), "")
        assert rest[0] == "run" and "--network" in rest and rest[rest.index("--network") + 1] == "none"
        entrypoint = rest[rest.index("--entrypoint") + 1]
        image_id = rest[rest.index("--entrypoint") + 2]
        image = next(name for name in self.images if "sha256:" + name.replace(":", "-") == image_id)
        caps = self.images[image]["caps"]
        if entrypoint == "sh" and h1.HEARTBEAT_MODULE in rest:
            script = rest[-1]  # 봉인 스크립트(sealed:<path>)는 모듈 이름이 있어야 통과
            ok = script in caps or f"sealed:{script}" not in caps
        elif entrypoint.endswith("python") or "python" in entrypoint:
            code = rest[-1]
            ok = "heartbeat" in caps and ("pid1_started" not in code or "dev7" in caps)
        else:
            ok = entrypoint in caps
        return subprocess.CompletedProcess(argv, 0 if ok else 1, "", "")


def _missing(images: dict[str, dict[str, Any]], services: dict[str, Any]) -> list[str]:
    return h1.Preflight(runner=FakeDocker(images), cache={}).missing({"services": services})


def test_missing_image_says_not_found_not_lacks_curl() -> None:
    problems = _missing({}, {"api": {"image": "ghost:latest", "healthcheck": {"test": _CURL}}})
    assert len(problems) == 1 and "찾을 수 없다" in problems[0] and "curl" not in problems[0]


def test_curl_shell_and_transitional_forms() -> None:
    images = {"py:1": {"caps": {"sh"}}, "curl:1": {"caps": {"sh", "curl"}},
              "node:1": {"caps": {"sh", "node"}}, "bare:1": {"caps": set()}}
    assert _missing(images, {"a": {"image": "curl:1", "healthcheck": {"test": _CURL}}}) == []
    assert "curl이 없다" in _missing(images, {"a": {"image": "py:1", "healthcheck": {"test": _CURL}}})[0]
    shell = {"test": ["CMD-SHELL", "curl -fsS http://x/"]}
    assert "sh가 없다" in " ".join(_missing(images, {"a": {"image": "bare:1", "healthcheck": shell}}))
    web = _pinvi_web()
    assert _missing(images, {"pinvi-web": {**web, "image": "node:1"}}) == []  # 지금 n150 이미지(curl 없음)
    assert _missing(images, {"pinvi-web": {**web, "image": "curl:1"}}) == []  # pinvi H1 A 이미지
    assert "curl도 node도 없다" in _missing(images, {"pinvi-web": {**web, "image": "py:1"}})[0]


def test_heartbeat_needs_module_dev7_for_escalation_and_a_willing_entrypoint() -> None:
    images = {
        "old:1": {"caps": set()},
        "dev6:1": {"caps": {"heartbeat"}},
        "dev7:1": {"caps": {"heartbeat", "dev7"}},
        "map-old:1": {"caps": {"heartbeat", "dev7", "sealed:/usr/local/bin/dagster-entrypoint.sh"},
                      "entrypoint": ["/usr/local/bin/dagster-entrypoint.sh"]},
        "map-new:1": {"caps": {"heartbeat", "dev7", "/usr/local/bin/dagster-entrypoint.sh",
                               "sealed:/usr/local/bin/dagster-entrypoint.sh"},
                      "entrypoint": ["/usr/local/bin/dagster-entrypoint.sh"]},
        # Geo dagster 이미지: 저장소 URL 검사 뒤 `exec "$@"` — 봉인이 없으니 통과해야 한다.
        "geo:1": {"caps": {"heartbeat", "dev7"}, "entrypoint": ["/usr/local/bin/ktg-dagster-entrypoint"]},
        "tini:1": {"caps": {"heartbeat", "dev7"}, "entrypoint": ["/usr/bin/tini", "--"]},
    }
    code_server = {"command": _WRAPPER, "healthcheck": {"test": _ESCALATING}}
    assert "import할 수 없다" in _missing(images, {"cs": {**code_server, "image": "old:1"}})[0]
    dev6 = _missing(images, {"cs": {**code_server, "image": "dev6:1"}})
    assert len(dev6) == 1 and "0.1.0.dev7" in dev6[0]
    assert _missing(images, {"cs": {**code_server, "image": "dev7:1"}}) == []
    assert _missing(images, {"cs": {**code_server, "image": "tini:1"}}) == []
    assert _missing(images, {"cs": {**code_server, "image": "geo:1"}}) == []
    map_command = {**code_server, "command": ["/usr/local/bin/python", *_WRAPPER[1:]]}
    old = _missing(images, {"map": {**map_command, "image": "map-old:1"}})
    assert len(old) == 1 and "dagster-entrypoint.sh" in old[0]
    assert _missing(images, {"map": {**map_command, "image": "map-new:1"}}) == []
    # compose의 entrypoint 덮어쓰기가 이미지 ENTRYPOINT보다 우선한다.
    assert _missing(images, {"map": {**map_command, "image": "map-old:1", "entrypoint": []}}) == []


def test_checks_are_cached_per_image_id_and_need() -> None:
    fake = FakeDocker({"curl:1": {"caps": {"curl"}}})
    preflight = h1.Preflight(runner=fake, cache={})
    services = {name: {"image": "curl:1", "healthcheck": {"test": _CURL}} for name in ("a", "b", "c")}
    assert preflight.missing({"services": services}) == []
    assert sum(1 for call in fake.calls if "run" in call) == 1


def test_assert_render_capabilities_uses_the_callers_docker_daemon_and_blocks(monkeypatch) -> None:
    fake = FakeDocker({"curl:1": {"caps": {"curl"}}, "py:1": {"caps": set()}})
    monkeypatch.setattr(h1, "_CACHE", {})
    render = {"services": {"ok": {"image": "curl:1", "healthcheck": {"test": _CURL}},
                           "bad": {"image": "py:1", "healthcheck": {"test": _CURL}}}}
    command = ["docker", "--host", "ssh://odroid", "compose", "-f", "-", "up", "-d", "--no-deps", "ok"]
    assert h1.assert_render_capabilities(command, json.dumps(render), runner=fake) == ["ok"]
    assert all(call[:3] == ["docker", "--host", "ssh://odroid"] for call in fake.calls)
    with pytest.raises(h1.H1PreflightError, match="bad: 이미지 py:1에 curl이 없다"):
        h1.assert_render_capabilities([*command[:-1], "bad"], render, runner=fake)
    # 컨테이너를 만들지 않는 명령·compose가 아닌 명령은 보지 않는다.
    assert h1.assert_render_capabilities(["docker", "compose", "-f", "-", "ps"], render, runner=fake) == []
    assert h1.assert_render_capabilities(["docker", "exec", "c", "compose", "up"], render, runner=fake) == []
    assert h1.assert_render_capabilities([__import__("sys").executable, "-m", "x"], "{}", runner=fake) == []


def test_buildable_up_skips_only_images_it_will_build(monkeypatch) -> None:
    monkeypatch.setattr(h1, "_CACHE", {})
    fake = FakeDocker({})
    render = {"services": {"w": {"image": "w:dev", "build": {"context": "."}, "healthcheck": {"test": _CURL}}}}
    assert h1.assert_render_capabilities(["docker", "compose", "up", "-d", "w"], render, runner=fake) == ["w"]
    with pytest.raises(h1.H1PreflightError, match="찾을 수 없다"):
        h1.assert_render_capabilities(["docker", "compose", "up", "--no-build", "w"], render, runner=fake)


def test_release_mutation_boundary_runs_the_preflight_before_the_child(monkeypatch) -> None:
    from kor_travel_docker_manager.services import service_release_compose as frozen
    from kor_travel_docker_manager.services.service_release import ServiceReleaseError

    seen: list[Any] = []

    def refuse(command, render, **kwargs):  # type: ignore[no-untyped-def]
        seen.append((list(command), render, kwargs.get("env")))
        raise h1.H1PreflightError("H1 이미지 능력 사전 점검 실패 — x")

    monkeypatch.setattr(h1, "assert_render_capabilities", refuse)
    monkeypatch.setattr(frozen.subprocess, "run", lambda *a, **k: pytest.fail("compose child started"))
    monkeypatch.setattr(frozen, "_mutation_lock_fd", lambda: pytest.fail("lock fd read before preflight"))
    command = ["docker", "compose", "-f", "-", "up", "-d", "--no-deps", "svc"]
    with pytest.raises(ServiceReleaseError, match="H1 이미지 능력"):
        frozen._run_mutation(command, input='{"services":{}}', env={"DOCKER_HOST": "x"}, text=True)
    assert seen == [(command, '{"services":{}}', {"DOCKER_HOST": "x"})]


def test_compose_service_boundary_blocks_frozen_up_before_docker(monkeypatch) -> None:
    from kor_travel_docker_manager.services import compose_service as module
    from kor_travel_docker_manager.services import shared_dagster_instance

    monkeypatch.setattr(h1, "_CACHE", {})
    monkeypatch.setattr(h1, "_default_runner", FakeDocker({}))
    service = module.ComposeService()
    render = {"services": {"svc": {"image": "ghost:1", "healthcheck": {"test": _CURL}}}}
    monkeypatch.setattr(service, "_assert_host_mutation_scope", lambda *a, **k: None)
    monkeypatch.setattr(shared_dagster_instance, "validate_instance_consumers", lambda *_a: None)
    monkeypatch.setattr(module, "installed_shared_dagster_plane",
                        lambda: SimpleNamespace(services=frozenset()))
    monkeypatch.setattr(service, "_parse_compose_mutation", lambda args: (["svc"], frozenset({"--no-deps"})))
    monkeypatch.setattr(service, "_compose_document_for_docker", lambda *a, **k: render)
    monkeypatch.setattr(service, "build_command",
                        lambda args, **k: ["docker", "compose", "-f", "-", *args])
    monkeypatch.setattr(module.subprocess, "run", lambda *a, **k: pytest.fail("docker compose reached"))
    with pytest.raises(DeploymentContractError, match="ghost:1를 찾을 수 없다"):
        service._run_unlocked(
            ["up", "-d", "--no-deps", "--no-build", "svc"], capture_output=True,
            environment=None, expected_system_bind_snapshots=None, expected_compose_source_bytes=None,
            environment_snapshot=None, external_input_snapshot=None, materialized_compose=render,
        )


def test_cli_wrapper_shares_the_backend_judgement(monkeypatch, capsys) -> None:
    spec = importlib.util.spec_from_file_location(
        "h1_cli", _ROOT / "scripts" / "h1-image-capability-preflight.py"
    )
    assert spec and spec.loader
    cli = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cli)
    monkeypatch.setattr(cli.h1_preflight, "_default_runner", FakeDocker({}))
    monkeypatch.setattr("sys.stdin", __import__("io").StringIO(json.dumps(
        {"services": {"a": {"image": "ghost:1", "healthcheck": {"test": _CURL}}, "b": {"image": "x"}}})))
    assert cli.main([]) == 1
    captured = capsys.readouterr()
    assert "H1 preflight FAIL a: 이미지 ghost:1를 찾을 수 없다" in captured.err
    monkeypatch.setattr("sys.stdin", __import__("io").StringIO('{"services": {}}'))
    assert cli.main(["nope"]) == 2


def test_up_build_skips_services_the_same_call_rebuilds() -> None:
    """재리뷰 P2-a: `--build`는 같은 tag를 새로 만든다 — 옛 로컬 이미지(curl 없음)로 판정하지 않는다."""
    images = {"concierge-api:latest-main": {"caps": {"sh"}}}  # 옛 이미지
    render = {"services": {"api": {"image": "concierge-api:latest-main", "build": {"context": "/x"},
                                   "healthcheck": {"test": _CURL}}}}
    fake = FakeDocker(images)
    assert h1.assert_render_capabilities(
        ["docker", "compose", "-f", "-", "up", "-d", "--build", "api"], render, runner=fake) == ["api"]
    assert fake.calls == []
    # 같은 렌더라도 `--no-build`면 그 옛 이미지가 실제로 뜨므로 막는다.
    with pytest.raises(h1.H1PreflightError, match="curl이 없다"):
        h1.assert_render_capabilities(
            ["docker", "compose", "-f", "-", "up", "-d", "--no-build", "api"], render, runner=fake)


class _Flaky(FakeDocker):
    def __init__(self, images, failures):  # type: ignore[no-untyped-def]
        super().__init__(images)
        self.failures = failures

    def __call__(self, argv, *, env=None):  # type: ignore[no-untyped-def]
        if self.failures and "run" in argv:
            exc = self.failures.pop(0)
            self.calls.append(list(argv))
            raise exc
        return super().__call__(argv, env=env)


@pytest.mark.parametrize("failure", [subprocess.TimeoutExpired(["docker"], 180), OSError("docker gone")])
def test_transient_docker_failures_are_reported_as_such_and_not_cached(monkeypatch, failure) -> None:
    """재리뷰 P2-b: 시간 초과·실행 불가는 "curl이 없다"가 아니고, 다음 시도(같은 프로세스)가 다시 본다."""
    cache: dict = {}
    monkeypatch.setattr(h1, "_CACHE", cache)
    render = {"services": {"a": {"image": "curl:1", "healthcheck": {"test": _CURL}}}}
    command = ["docker", "compose", "-f", "-", "up", "-d", "--no-build", "a"]
    flaky = _Flaky({"curl:1": {"caps": {"curl"}}}, [failure])
    with pytest.raises(h1.H1PreflightError) as caught:
        h1.assert_render_capabilities(command, render, runner=flaky)
    assert "docker 오류" in str(caught.value) and "curl이 없다" not in str(caught.value)
    assert cache == {}
    assert h1.assert_render_capabilities(command, render, runner=flaky) == ["a"]  # 회복 뒤 통과


def test_transient_inspect_failure_is_not_image_not_found() -> None:
    class Down(FakeDocker):
        def __call__(self, argv, *, env=None):  # type: ignore[no-untyped-def]
            raise subprocess.TimeoutExpired(list(argv), 180)

    render = {"services": {"a": {"image": "curl:1", "healthcheck": {"test": _CURL}}}}
    problems = h1.Preflight(runner=Down({}), cache={}).missing(render)
    assert len(problems) == 1 and "docker 오류" in problems[0] and "찾을 수 없다" not in problems[0]


@pytest.mark.parametrize(("stderr", "missing"), [
    ("Error response from daemon: No such image: curl:1", True),
    ("dial unix /var/run/docker.sock: connect: no such file or directory", False),
    ("failed to connect to the docker API", False),
])
def test_an_unreachable_docker_is_not_a_missing_image(stderr: str, missing: bool) -> None:
    def runner(argv, *, env=None):  # type: ignore[no-untyped-def]
        return subprocess.CompletedProcess(list(argv), 1, "", stderr)

    render = {"services": {"a": {"image": "curl:1", "healthcheck": {"test": _CURL}}}}
    [problem] = h1.Preflight(runner=runner, cache={}).missing(render)
    assert ("찾을 수 없다" in problem) is missing and ("docker 오류" in problem) is not missing
    assert stderr not in problem


def test_cli_may_build_skips_missing_images_with_a_build_section(monkeypatch, capsys) -> None:
    spec = importlib.util.spec_from_file_location(
        "h1_cli_build", _ROOT / "scripts" / "h1-image-capability-preflight.py"
    )
    assert spec and spec.loader
    cli = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cli)
    monkeypatch.setattr(cli.h1_preflight, "_default_runner", FakeDocker({}))
    render = json.dumps({"services": {"a": {"image": "new:1", "build": {"context": "."},
                                            "healthcheck": {"test": _CURL}}}})
    monkeypatch.setattr("sys.stdin", __import__("io").StringIO(render))
    assert cli.main(["--may-build", "a"]) == 0
    monkeypatch.setattr("sys.stdin", __import__("io").StringIO(render))
    assert cli.main(["a"]) == 1

