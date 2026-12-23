"""앱의 Dagster가 공용 host보다 높으면 바꾸기 전에 멈춘다 — 버전 읽기, compose 경계, 앱을 올리는 명령의 목록.

host를 바꾸는 쪽(`dagster-plane converge`, pinned 재구축)의 앞선 확인은 `test_dagster_plane_converge.py`가 본다.
"""

from __future__ import annotations

import ast
import re
import subprocess
from pathlib import Path
from typing import Any

import pytest
from test_geo_core_candidate import apply_geo, geo_case  # noqa: F401
from test_pinvi_core_candidate import apply_pinvi, pinvi_case  # noqa: F401
from test_transport_core_candidate import apply_core, core_case, forest_case, scenario  # noqa: F401
from test_weather_core_candidate import apply_weather, weather_case  # noqa: F401

from kor_travel_docker_manager.services import dagster_app_versions as app_versions
from kor_travel_docker_manager.services import h1_preflight as h1
from kor_travel_docker_manager.services import runtime_topology as topology
from kor_travel_docker_manager.services import service_release as release
from kor_travel_docker_manager.services import ui_password_store
from kor_travel_docker_manager.services.errors import DeploymentContractError
from kor_travel_docker_manager.services.registry import load_targets_config
from kor_travel_docker_manager.services.service_release import ServiceReleaseError

_SRC = Path(h1.__file__).resolve().parents[1]
_REPO = Path(__file__).resolve().parents[2]
_HOST = "sha256:" + "f" * 64


class FakeDocker:
    """이미지 → Dagster 버전, 컨테이너 → 이미지. ``None``이면 읽지 못한다."""

    def __init__(self, versions: dict[str, str | None], containers: dict[str, str] | None = None) -> None:
        self.versions = versions
        self.containers = containers or {}
        self.calls: list[list[str]] = []

    def __call__(self, command: Any, *, env: Any = None) -> subprocess.CompletedProcess[str]:
        words = list(command)
        self.calls.append(words)
        rest = words[words.index("docker") + 1:]
        if rest[0] == "--host":
            rest = rest[2:]
        if rest[0] == "run":
            version = self.versions.get(rest[rest.index("python") + 1])
            return subprocess.CompletedProcess(words, 0 if version else 125, f"{version}\n" if version else "", "")
        if rest[:2] == ["image", "inspect"]:
            return subprocess.CompletedProcess(words, 0 if rest[-1] in self.versions else 1, "", "No such image")
        assert rest[:2] == ["container", "inspect"], rest
        image = self.containers.get(rest[-1])
        return subprocess.CompletedProcess(words, 0 if image else 1, image or "", "" if image else "No such container")


def _webserver_container() -> str:
    return topology.installed_container_name(topology.installed_shared_dagster_plane().webserver)


#: 앱 → (fixture, 적용 함수, receipt에서 새 코드 서버 이미지의 이름). `core_candidate`가 있는 앱이 빠지면 아래 첫 시험이 실패한다.
_APPS = {
    "transport": ("core_case", apply_core, "dagster-code-server"),
    "forest": ("forest_case", apply_core, "dagster-code-server"),
    "weather": ("weather_case", apply_weather, "code-server"),
    "geo": ("geo_case", apply_geo, "code-server"),
    "pinvi": ("pinvi_case", apply_pinvi, "code-server"),
}


def test_every_app_with_a_core_candidate_is_covered() -> None:
    targets = load_targets_config()["targets"]
    assert set(_APPS) == {name for name, spec in targets.items() if "core_candidate" in spec}


@pytest.mark.real_h1_preflight
@pytest.mark.parametrize("execute", [False, True])
@pytest.mark.parametrize(("host", "app", "refusal"), [
    ("1.13.35", "1.13.36", r"host의 Dagster 1\.13\.35보다 높은 앱이 있습니다"),
    ("1.13.9", "1.13.10", "보다 높은 앱이 있습니다"),
    ("1.13.35", "1.13.35", None),
    ("1.13.35", "1.13.24", None),
    ("1.13.35", None, "버전을 확인할 수 없는 앱"),
    (None, "1.13.24", "버전을 확인할 수 없습니다"),
])
@pytest.mark.parametrize("service", _APPS)
def test_a_core_candidate_above_the_host_is_refused_before_any_change(
    request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch, service, host, app, refusal, execute,
) -> None:
    fixture, apply, role = _APPS[service]
    s = request.getfixturevalue(fixture)
    monkeypatch.setattr(h1.Preflight, "missing", lambda *_a, **_k: [])
    monkeypatch.setattr(ui_password_store, "problems", lambda *_a, **_k: [])
    image = s.normal["images"][role]
    docker = FakeDocker({image: app, _HOST: host}, {_webserver_container(): _HOST})
    monkeypatch.setattr(app_versions, "_run", docker)
    if refusal is None:
        assert apply(s, execute=execute)["success"] is True
    else:
        with pytest.raises(ServiceReleaseError, match=refusal):
            apply(s, execute=execute)
        assert not getattr(s, "mutations", []) and not s.calls
        assert release.read_current_release(service, root=s.root) == s.current
    assert docker.calls, "the candidate's code server was not compared with the host"


def _render(**images: str) -> dict[str, Any]:
    """실제 compose의 code-server·plane 모양에 이미지만 바꾼 렌더."""

    compose = topology._installed_documents()[0]["services"]
    return {"services": {name: {**compose[name], "image": image, "build": None} for name, image in images.items()}}


def _up(*names: str, flags: tuple[str, ...] = ("--no-build",)) -> list[str]:
    return ["docker", "compose", "-f", "-", "up", "-d", "--no-deps", *flags, *names]


@pytest.fixture
def boundary(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(h1.Preflight, "missing", lambda *_a, **_k: [])
    monkeypatch.setattr(ui_password_store, "problems", lambda *_a, **_k: [])


_FAMILIES = {family.target: family for family in topology.installed_location_owners().values()}
_MANAGED = sorted(name for name, family in _FAMILIES.items() if family.external_project is None and family.shared)


@pytest.mark.real_h1_preflight
@pytest.mark.usefixtures("boundary")
@pytest.mark.parametrize("target", _MANAGED)
def test_creating_any_app_compares_it_with_the_running_host(target: str) -> None:
    name = _FAMILIES[target].code_server
    # render의 host(아직 맞추지 않은 설치본)가 아니라 떠 있는 host와 비교한다.
    plane = topology.installed_shared_dagster_plane()
    render = _render(**{name: "app:1", plane.webserver: "host:new"})
    docker = FakeDocker({"app:1": "1.13.35", _HOST: "1.13.24", "host:new": "1.13.35"}, {_webserver_container(): _HOST})
    with pytest.raises(h1.H1PreflightError, match=f"host를 먼저 올려야 하는 앱: {target} "):
        h1.assert_render_capabilities(_up(name), render, runner=docker)
    app_versions._CACHE.clear()
    docker.versions[_HOST] = "1.13.35"
    assert h1.assert_render_capabilities(_up(name), render, runner=docker) == [name]
    # host 컨테이너가 없으면(새 서버) 나중에 plane을 만드는 명령이 비교한다.
    assert h1.assert_render_capabilities(_up(name), render, runner=FakeDocker({})) == [name]


@pytest.mark.real_h1_preflight
@pytest.mark.usefixtures("boundary")
def test_creating_the_plane_compares_every_attached_app() -> None:
    plane = topology.installed_shared_dagster_plane()
    containers = {
        family.container_name(family.code_server): f"app:{target}"
        for target, family in _FAMILIES.items() if family.shared
    }
    assert {"transport", "forest"} <= {image.removeprefix("app:") for image in containers.values()}
    docker = FakeDocker({"host:1": "1.13.24", **dict.fromkeys(containers.values(), "1.13.24")}, containers)
    render = _render(**{name: "host:1" for name in plane.services})
    for names in (plane.services, (plane.daemon,), (plane.webserver,)):
        assert h1.assert_render_capabilities(_up(*names), render, runner=docker) == sorted(names)
        for target in ("forest", "geo"):
            docker.versions[f"app:{target}"] = "1.13.35"
            with pytest.raises(h1.H1PreflightError, match=rf"먼저 내려야 할 앱: {target} 1\.13\.35$"):
                h1.assert_render_capabilities(_up(*names), render, runner=docker)
            docker.versions[f"app:{target}"] = "1.13.24"


@pytest.mark.real_h1_preflight
@pytest.mark.usefixtures("boundary")
def test_only_an_image_this_command_builds_is_skipped() -> None:
    name = _FAMILIES["geo"].code_server
    render = _render(**{name: "app:1"})
    docker = FakeDocker({_HOST: "1.13.24"}, {_webserver_container(): _HOST})
    with pytest.raises(h1.H1PreflightError, match="확인할 수 없는 앱: geo"):
        h1.assert_render_capabilities(_up(name, flags=()), render, runner=docker)
    render["services"][name]["build"] = {"context": "."}
    assert h1.assert_render_capabilities(_up(name, flags=()), render, runner=docker)
    with pytest.raises(h1.H1PreflightError, match="확인할 수 없는 앱: geo"):
        h1.assert_render_capabilities(_up(name), render, runner=docker)
    docker.versions["app:1"] = "1.13.35"
    with pytest.raises(h1.H1PreflightError, match="host를 먼저 올려야 하는 앱: geo"):
        h1.assert_render_capabilities(_up(name, flags=()), render, runner=docker)


@pytest.mark.real_h1_preflight
@pytest.mark.usefixtures("boundary")
def test_a_code_server_whose_location_is_unreadable_is_refused() -> None:
    render = _render(**{_FAMILIES["geo"].code_server: "app:1"})
    render["services"][_FAMILIES["geo"].code_server].pop("command")
    with pytest.raises(h1.H1PreflightError, match="location을 확인할 수 없는 서비스: "):
        h1.assert_render_capabilities(_up(_FAMILIES["geo"].code_server), render, runner=FakeDocker({}))


@pytest.mark.real_h1_preflight
@pytest.mark.usefixtures("boundary")
def test_a_rebuild_compares_its_apps_with_the_host_it_will_start(monkeypatch: pytest.MonkeyPatch) -> None:
    """재구축은 앱을 먼저 올리고 plane을 뒤에 맞춘다. 둘을 함께 올리거나 내리는 정상 재구축과 되돌리기를 막지 않는다."""

    from types import SimpleNamespace

    from kor_travel_docker_manager.services import compose_service as module

    plane = topology.installed_shared_dagster_plane()
    name = _FAMILIES["map"].code_server
    render = _render(**{name: "app:1", **{service: "host:new" for service in plane.services}})
    docker = FakeDocker({}, {_webserver_container(): _HOST})
    service = module.ComposeService()
    monkeypatch.setattr(service, "_require_rebuild_compose_spares_foreign_postgres", lambda *_a, **_k: None)

    def frozen(args, **_kwargs):
        h1.assert_render_capabilities(["docker", "compose", "-f", "-", *args], render, runner=docker)
        return {"success": True}

    monkeypatch.setattr(service, "_run_frozen_recovery", frozen)

    def rebuild() -> None:
        app_versions._CACHE.clear()
        service._run_pinned_runtime_rebuild_compose(
            ["up", "-d", "--no-deps", "--no-build", name], transaction=SimpleNamespace(resolved=render))

    docker.versions = {"app:1": "1.13.35", _HOST: "1.13.24", "host:new": "1.13.35"}
    rebuild()  # 함께 올린다
    docker.versions = {"app:1": "1.13.24", _HOST: "1.13.35", "host:new": "1.13.24"}
    rebuild()  # 함께 내린다
    docker.versions = {"app:1": "1.13.24", _HOST: "1.13.35", "host:new": "1.13.35"}
    rebuild()  # 앱만 내린다
    docker.versions = {"app:1": "1.13.35", _HOST: "1.13.35", "host:new": "1.13.24"}
    with pytest.raises(h1.H1PreflightError, match="host를 먼저 올려야 하는 앱: map"):
        rebuild()  # host만 내려 앱보다 낮아진다
    assert app_versions._PLANNED_HOST.get() is None


# --- 앱을 올리는 명령의 목록 ------------------------------------------------------------------------------------

#: compose로 컨테이너를 만드는 argv를 짓는 함수가 지나야 하는 호출. 모두 `h1_preflight.assert_render_capabilities`에 닿는다.
_BOUNDARIES = (
    "assert_render_capabilities(", "_run_mutation(", "preflight_capabilities(", "self.run(", "self._run_frozen_recovery(",
    "_run_pinned_runtime_rebuild_compose(", "self._ensure_target_unlocked(",
)
#: argv만 돌려주는 함수 → 그것을 쓰는 곳이 지나는 호출.
_ARGV_ONLY = {("docker_service", "_single_service_recreate_args"): "compose_service.run("}


def _creators() -> dict[tuple[str, str], str]:
    """`up`이 든 리스트를 짓는 (모듈, 가장 바깥 함수 또는 메서드) → 소스."""

    found = {}
    for path in sorted(_SRC.rglob("*.py")):
        text = path.read_text(encoding="utf-8")
        tree = ast.parse(text)
        tops = [node for node in tree.body if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef)]
        for owner in (node for node in tree.body if isinstance(node, ast.ClassDef)):
            tops += [node for node in owner.body if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef)]
        for function in tops:
            for node in ast.walk(function):
                if isinstance(node, ast.List | ast.Tuple) and any(
                    isinstance(item, ast.Constant) and item.value == "up" for item in node.elts
                ):
                    found[path.stem, function.name] = ast.get_source_segment(text, function) or ""
    return found


def test_every_manager_command_that_creates_containers_passes_the_version_boundary() -> None:
    creators = _creators()
    # 훑기 자체가 살아 있는지: 알려진 명령이 모두 잡힌다.
    assert {module for module, _name in creators} >= {
        "compose_service", "concierge_activation", "docker_service", "service_release_candidate",
        "service_release_compose", "service_release_core_candidate", "service_release_geo_candidate",
        "service_release_pinvi_candidate", "service_release_weather_candidate", "transport_runtime",
    }
    missing = [
        f"{module}.{name}" for (module, name), source in creators.items()
        if (module, name) not in _ARGV_ONLY and not any(call in source for call in _BOUNDARIES)
    ]
    assert not missing, f"Dagster 버전 비교를 지나지 않는 compose 명령: {missing}"
    for (module, name), call in _ARGV_ONLY.items():
        [path] = _SRC.rglob(f"{module}.py")
        text = path.read_text(encoding="utf-8")
        uses = [line for line in text.splitlines() if f"{name}(" in line and "def " not in line]
        assert uses and call in text


def test_every_script_that_creates_containers_compares_versions_itself() -> None:
    """스크립트는 Manager의 경계를 지나지 않는다. compose로 컨테이너를 만드는 스크립트는 스스로 비교한다."""

    creators = {
        path.name for path in (_REPO / "scripts").iterdir()
        if path.is_file() and any(
            re.search(r"\bcompose\b.*\bup -", line) for line in path.read_text(encoding="utf-8").splitlines()
            if not line.lstrip().startswith("#")
        )
    }
    assert creators == {"dagster-shared-cutover.sh"}
    assert "dagster_versions_match" in (_REPO / "scripts/dagster-shared-cutover.sh").read_text(encoding="utf-8")


# --- 버전 읽기 --------------------------------------------------------------------------------------------------


def _answers(stdout: str, returncode: int = 0):
    return lambda command, env=None: subprocess.CompletedProcess(command, returncode, stdout, "")


@pytest.mark.parametrize("prefix", [["docker"], ["docker", "--host", "unix:///var/run/docker.sock"]])
def test_the_version_is_read_from_the_image_without_network_or_pull(prefix) -> None:
    seen = []

    def run(command, *, env):
        seen.append((command, env))
        return subprocess.CompletedProcess(command, 0, "1.13.35\n", "")

    reader = app_versions.Reader(prefix, env={"A": "b"}, runner=run)
    assert reader.version("app:1") == reader.version("app:1") == (1, 13, 35)
    assert len(seen) == 2  # tag는 다른 이미지로 옮겨 갈 수 있어 기억하지 않는다.
    assert reader.version(_HOST) == reader.version(_HOST) and len(seen) == 3
    command, env = seen[0]
    assert env == {"A": "b"} and command[: len(prefix) + 2] == [*prefix, "run", "--rm"]
    assert command[command.index("--pull") + 1] == "never"
    assert command[command.index("--network") + 1] == "none"


@pytest.mark.parametrize("runner", [
    _answers("", 125), _answers("1.13.35\n", 1), _answers(""), _answers("1.13.36rc1"), _answers("1.13"),
    _answers("1.13.35.post1"), _answers("1.13.35\n1.13.36"), _answers("1.13.٣"),
])
def test_an_unreadable_version_is_refused(runner) -> None:
    with pytest.raises(DeploymentContractError, match="확인할 수 없습니다"):
        app_versions.Reader(runner=runner).version("app:1")


@pytest.mark.parametrize("error", [OSError("no docker"), subprocess.TimeoutExpired("docker", 180)])
def test_a_docker_failure_is_refused(error) -> None:
    def runner(command, *, env):
        raise error

    reader = app_versions.Reader(runner=runner)
    with pytest.raises(DeploymentContractError, match="확인할 수 없습니다"):
        reader.version("app:1")
    # 볼 수 없는 것을 "컨테이너 없음"으로 읽지 않는다.
    with pytest.raises(DeploymentContractError, match="확인할 수 없습니다"):
        reader.container_image("app")
