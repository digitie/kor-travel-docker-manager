"""앱의 Dagster가 공용 host보다 높으면 바꾸기 전에 멈춘다 — 버전 읽기, compose 경계, 앱을 올리는 명령의 목록.

host를 바꾸는 쪽(`dagster-plane converge`, pinned 재구축)의 앞선 확인은 `test_dagster_plane_converge.py`가 본다.
"""

from __future__ import annotations

import ast
import hashlib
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
        self.ids: dict[str, str | None] = {}

    def __call__(self, command: Any, *, env: Any = None) -> subprocess.CompletedProcess[str]:
        words = list(command)
        self.calls.append(words)
        rest = words[words.index("docker") + 1:]
        if rest[0] == "--host":
            rest = rest[2:]
        if rest[0] == "run":
            version = self.ids[rest[rest.index("python") + 1]]
            return subprocess.CompletedProcess(words, 0 if version else 1, f"{version}\n" if version else "", "secret")
        if rest[:2] == ["image", "inspect"]:
            if rest[-1] not in self.versions:
                return subprocess.CompletedProcess(words, 1, "", f"Error: No such image: {rest[-1]}")
            # 내용(버전)이 바뀌면 이미지 ID도 바뀐다.
            version = self.versions[rest[-1]]
            image_id = "sha256:" + hashlib.sha256(f"{rest[-1]}={version}".encode()).hexdigest()
            self.ids[image_id] = version
            return subprocess.CompletedProcess(words, 0, f"{image_id}\n", "")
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
    """실제 compose의 code-server·plane 모양에 이미지만 바꾼 렌더. 환경은 원문이 `${…}`라 렌더가 아니므로 비운다."""

    compose = topology._installed_documents()[0]["services"]
    return {"services": {name: {**compose[name], "image": image, "build": None, "environment": {}} for name, image in images.items()}}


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
            with pytest.raises(h1.H1PreflightError, match=rf"앱: {target} 1\.13\.35; .*지운다: \S*{target}\S*$"):
                h1.assert_render_capabilities(_up(*names), render, runner=docker)
            docker.versions[f"app:{target}"] = "1.13.24"


@pytest.mark.real_h1_preflight
@pytest.mark.usefixtures("boundary")
def test_only_an_image_this_command_builds_is_skipped() -> None:
    name = _FAMILIES["geo"].code_server
    render = _render(**{name: "app:1"})
    docker = FakeDocker({_HOST: "1.13.24"}, {_webserver_container(): _HOST})
    with pytest.raises(h1.H1PreflightError, match=r"확인할 수 없는 앱: geo\(app:1: 이 서버에 이미지가 없음\)$"):
        h1.assert_render_capabilities(_up(name, flags=()), render, runner=docker)
    render["services"][name]["build"] = {"context": "."}
    assert h1.assert_render_capabilities(_up(name, flags=()), render, runner=docker)
    with pytest.raises(h1.H1PreflightError, match=r"확인할 수 없는 앱: geo\(app:1: 이 서버에 이미지가 없음\)$"):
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
#
# 흔한 형태만 찾는다: argv 리스트·튜플(모듈 상수 포함), `append` 같은 호출의 인자, `"docker compose …".split()`, Docker SDK.
# 한 함수에 명령이 여럿이면 하나라도 경계를 부르는지만 본다. 동적으로 만든 단어는 찾지 못하고, `scripts/`의 Python 파일은 보지 않는다.

_ACTIONS = {"up", "create", "run"}
_SDK = ("containers.run", "containers.create", ".create_container")
#: compose로 컨테이너를 만드는 함수가 실제로 불러야 하는 호출. 아래 시험이 각각 `assert_render_capabilities`에 닿는지 본다.
_BOUNDARIES = {
    "h1_preflight.assert_render_capabilities", "self.run", "compose_service.run",
    "_run_mutation", "frozen._run_mutation", "preflight_capabilities", "frozen.preflight_capabilities",
    "self._run_frozen_recovery", "self._run_pinned_runtime_rebuild_compose", "self._ensure_target_unlocked",
}
#: argv만 돌려주는 함수 → 그것을 쓰는 곳이 부르는 경계.
_ARGV_ONLY = {("services/docker_service.py", "_single_service_recreate_args"): {"compose_service.run", "compose_service._run_frozen_recovery"}}
#: 앱이나 plane의 컨테이너를 만들지 않는 곳. 새로 더할 때는 compose 명령이 아닌지 확인한다.
_NOT_COMPOSE = {
    ("cli.py", "build_parser"): "CLI 하위 명령의 이름",
    ("cli_db_restore.py", "register"): "CLI 하위 명령의 이름",
    ("cli_db_restore.py", "<module>"): "CLI 하위 명령의 이름",
    ("services/c6c_deployment.py", "<module>"): "이미지의 npm run 명령",
    ("services/compose_service.py", "_run_pinned_runtime_static_command"): "이미지 점검용 docker run",
    ("services/dagster_app_versions.py", "Reader"): "버전 읽기용 docker run",
    ("services/h1_preflight.py", "Preflight"): "이미지 점검용 docker run",
    ("services/map_application_candidate.py", "<module>"): "컨테이너 안의 dagster-daemon 인자",
    ("services/ui_password_store.py", "Docker"): "볼륨 점검용 docker run",
    ("services/ui_password_store.py", "_open_directory"): "docker volume create",
    ("services/pinvi_deploy_check.py", "has_command"): "이미지 안의 파일 확인용 docker run",
    ("services/remote_status.py", "<module>"): "HTTP로 본 상태의 이름(`up`)",
}


def _name(call: ast.Call) -> str:
    return ast.unparse(call.func) if isinstance(call.func, ast.Name | ast.Attribute) else ""


def _units(tree: ast.Module) -> list[tuple[str, ast.AST]]:
    """(이름, 노드): 함수, 메서드, 그 밖의 모듈·클래스 본문 문장."""

    units: list[tuple[str, ast.AST]] = []
    for node in tree.body:
        if isinstance(node, ast.ClassDef):
            units += [(f"{node.name}.{getattr(item, 'name', '<body>')}", item) for item in node.body]
        else:
            units.append((getattr(node, "name", "<module>"), node))
    return units


def _makes_containers(unit: ast.AST) -> bool:
    for node in ast.walk(unit):
        words: list[ast.expr] = []
        if isinstance(node, ast.List | ast.Tuple):
            words = node.elts
        elif isinstance(node, ast.Call):
            words = [*node.args]
            if _name(node).endswith(_SDK):
                return True
            text = node.func.value if isinstance(node.func, ast.Attribute) and node.func.attr == "split" else None
            for item in (text, *node.args):  # "docker compose up".split() 또는 shlex.split("docker compose up")
                if (isinstance(item, ast.Constant) and isinstance(item.value, str)
                        and _name(node).rsplit(".", 1)[-1] in {"split", ""}
                        and "compose" in item.value.split() and _ACTIONS & set(item.value.split())):
                    return True
        if any(isinstance(word, ast.Constant) and word.value in _ACTIONS for word in words):
            return True
    return False


def _calls(unit: ast.AST) -> set[str]:
    return {_name(node) for node in ast.walk(unit) if isinstance(node, ast.Call)}


def _unchecked(module: str, source: str) -> list[str]:
    """경계를 부르지 않고 컨테이너를 만드는 곳."""

    return [
        f"{module}.{name}" for name, unit in _units(ast.parse(source))
        if _makes_containers(unit) and not _calls(unit) & _BOUNDARIES
        and (module, name) not in _ARGV_ONLY
        and not {(module, name), (module, name.split(".")[0])} & set(_NOT_COMPOSE)
    ]


def _sources() -> dict[str, str]:
    """패키지 안의 상대 경로 → 소스. 파일 이름만 쓰면 이름이 같은 파일 하나가 가려진다."""

    return {path.relative_to(_SRC).as_posix(): path.read_text(encoding="utf-8") for path in sorted(_SRC.rglob("*.py"))}


def test_every_manager_command_that_creates_containers_passes_the_version_boundary() -> None:
    sources = _sources()
    makers = {
        module for module, text in sources.items() if any(_makes_containers(unit) for _name, unit in _units(ast.parse(text)))
    }
    # 훑기 자체가 살아 있는지: 알려진 명령이 모두 잡힌다.
    assert makers >= {f"services/{name}.py" for name in (
        "compose_service", "concierge_activation", "docker_service", "service_release_candidate",
        "service_release_compose", "service_release_core_candidate", "service_release_geo_candidate",
        "service_release_pinvi_candidate", "service_release_weather_candidate", "transport_runtime",
    )}
    missing = [name for module, text in sources.items() for name in _unchecked(module, text)]
    assert not missing, f"Dagster 버전 비교를 지나지 않는 compose 명령: {missing}"
    for (module, name), boundaries in _ARGV_ONLY.items():
        short = name.split(".")[-1]
        users = [
            _calls(unit) for _name, unit in _units(ast.parse(sources[module]))
            if any(call.endswith(short) for call in _calls(unit))
        ]
        assert users and all(boundaries & calls for calls in users)


def test_every_boundary_reaches_the_version_check() -> None:
    bodies: dict[str, set[str]] = {}
    for module in ("services/compose_service.py", "services/service_release_compose.py"):
        for name, unit in _units(ast.parse(_sources()[module])):
            bodies.setdefault(name.split(".")[-1], set()).update(call.split(".")[-1] for call in _calls(unit))
    reaches = {"assert_render_capabilities"}
    while grown := {name for name, calls in bodies.items() if name not in reaches and calls & reaches}:
        reaches |= grown
    assert {name.split(".")[-1] for name in _BOUNDARIES} <= reaches


@pytest.mark.parametrize("body", [
    'def new():\n    subprocess.run(["docker", "compose", "up", "-d", name])',
    'def new():\n    subprocess.run(["docker", "compose", "create", name])',
    'def new():\n    subprocess.run(["docker", "compose", "run", "-d", name])',
    'def new():\n    argv = [*prefix]\n    argv.append("up")\n    subprocess.run(argv)',
    'def new():\n    subprocess.run("docker compose up -d".split())',
    'def new():\n    subprocess.run(shlex.split("docker compose up -d"))',
    'ARGV = ("docker", "compose", "up", "-d")',
    'class New:\n    ARGV = ["up", "-d"]',
    'def new():\n    docker.from_env().containers.run(image)',
    'def new():\n    client.api.create_container(image)',
    'def new():\n    # assert_render_capabilities(\n    subprocess.run(["docker", "compose", "up"])',
    'def new():\n    """_run_mutation( 을 지난다."""\n    subprocess.run(["docker", "compose", "up"])',
])
def test_the_scan_finds_the_usual_ways_to_create_a_container(body: str) -> None:
    assert _unchecked("new_module", body)


def test_the_scan_accepts_a_real_boundary_call_and_ignores_plain_words() -> None:
    assert not _unchecked("new_module", 'def new():\n    _run_mutation(["up", "-d", name])')
    assert not _unchecked("new_module", 'def new():\n    """compose up"""\n    return action in {"up", "run"}')


def _creating_lines(text: str) -> list[str]:
    """compose로 컨테이너를 만드는 셸 줄. 이어 쓴 줄은 합치고 주석은 뺀다."""

    joined = re.sub(r"\\\n\s*", " ", text)
    code = [re.sub(r"(^|\s)#.*", "", line) for line in joined.splitlines()]
    return [line for line in code if re.search(r"compose\b[^|;&]*\s(up|create|run)(\s|$)", line)]


@pytest.mark.parametrize("line", [
    "docker compose up -d", 'compose up "$1" -d', "docker compose create x", "tcompose run -d x", "docker compose \\\n  up -d",
])
def test_the_script_scan_finds_the_usual_ways_to_create_a_container(line: str) -> None:
    assert _creating_lines(line) and not _creating_lines(f"# {line}".replace("\\\n", ""))


def test_every_script_that_creates_containers_compares_versions_itself() -> None:
    """스크립트는 Manager의 경계를 지나지 않는다. compose로 컨테이너를 만드는 스크립트는 스스로 비교한다."""

    texts = {
        path.name: path.read_text(encoding="utf-8").replace("\r\n", "\n") for path in (_REPO / "scripts").iterdir()
        if path.is_file() and path.suffix != ".py"
    }
    assert {name for name, text in texts.items() if _creating_lines(text)} == {"dagster-shared-cutover.sh"}
    code = [line for line in texts["dagster-shared-cutover.sh"].splitlines() if not line.lstrip().startswith("#")]
    assert any("dagster_versions_match" in line and "dagster_versions_match()" not in line for line in code)


# --- 버전 읽기 --------------------------------------------------------------------------------------------------


def _answers(stdout: str = "", returncode: int = 0, stderr: str = ""):
    """이미지는 있고 버전을 묻는 `docker run`이 이렇게 답한다."""

    def run(command, *, env=None):
        if "inspect" in command:
            return subprocess.CompletedProcess(command, 0, f"{_HOST}\n", "")
        return subprocess.CompletedProcess(command, returncode, stdout, stderr)

    return run


@pytest.mark.parametrize("prefix", [["docker"], ["docker", "--host", "unix:///var/run/docker.sock"]])
def test_the_version_is_read_from_the_image_without_network_or_pull(prefix) -> None:
    docker = FakeDocker({"app:1": "1.13.35"})
    seen = []

    def run(command, *, env):
        seen.append((command, env))
        return docker(command, env=env)

    reader = app_versions.Reader(prefix, env={"A": "b"}, runner=run)
    assert reader.version("app:1") == reader.version("app:1") == (1, 13, 35)
    runs = [command for command, _env in seen if "run" in command]
    assert len(seen) == 3 and len(runs) == 1  # 같은 이미지는 컨테이너를 한 번만 띄운다.
    docker.versions["app:1"] = "1.13.36"  # tag가 다른 이미지로 옮겨 가면 다시 읽는다.
    assert reader.version("app:1") == (1, 13, 36)
    command = runs[0]
    assert {tuple(env.items()) for _command, env in seen} == {(("A", "b"),)}
    assert command[: len(prefix) + 2] == [*prefix, "run", "--rm"]
    assert command[command.index("--pull") + 1] == "never"
    assert command[command.index("--network") + 1] == "none"
    assert command[command.index("--name") + 1].startswith("ktdm-dagster-version-")


@pytest.mark.parametrize(("runner", "reason"), [
    (_answers("", 125, "TOKEN=x"), "Docker 오류, 다시 시도한다"),
    (_answers("1.13.35\n", 1, "TOKEN=x"), r"이미지에서 Dagster 버전을 읽지 못함\(종료 코드 1\)"),
    *((_answers(text), r"정식 버전 형식\(X\.Y\.Z\)이 아님") for text in (
        "", "1.13.36rc1", "1.13", "1.13.35.post1", "1.13.35\n1.13.36", "1.13.٣")),
    (lambda command, env=None: subprocess.CompletedProcess(command, 1, "", "Error: No such image: app:1"),
     "이 서버에 이미지가 없음"),
    (lambda command, env=None: subprocess.CompletedProcess(command, 1, "", "failed to connect, TOKEN=x"),
     "Docker 오류, 다시 시도한다"),
])
def test_an_unreadable_version_is_refused_with_its_cause(runner, reason) -> None:
    with pytest.raises(DeploymentContractError, match=f"app:1의 Dagster 버전을 확인할 수 없습니다: {reason}$"):
        app_versions.Reader(runner=runner).version("app:1")


@pytest.mark.parametrize(("error", "reason"), [
    (OSError("TOKEN=x"), "Docker를 실행하지 못함"), (subprocess.TimeoutExpired("docker", 180), "Docker 응답 시간 초과"),
])
def test_a_docker_failure_is_refused(error, reason) -> None:
    def runner(command, *, env):
        raise error

    reader = app_versions.Reader(runner=runner)
    with pytest.raises(DeploymentContractError, match=f"확인할 수 없습니다: {reason}, 다시 시도한다$"):
        reader.version("app:1")
    # 볼 수 없는 것을 "컨테이너 없음"으로 읽지 않는다.
    with pytest.raises(DeploymentContractError, match=f"확인할 수 없습니다: {reason}, 다시 시도한다$"):
        reader.container_image("app")


@pytest.mark.parametrize("cleanup_fails", [False, True])
def test_a_timed_out_read_removes_only_its_own_container(cleanup_fails: bool) -> None:
    seen = []

    def runner(command, *, env):
        seen.append(list(command))
        if "run" in command or (cleanup_fails and "rm" in command):
            raise subprocess.TimeoutExpired("docker", 180)
        return subprocess.CompletedProcess(command, 0, f"{_HOST}\n", "")

    with pytest.raises(DeploymentContractError, match="시간 초과"):
        app_versions.Reader(runner=runner).version("app:1")
    [run] = [command for command in seen if "run" in command]
    assert seen[-1] == ["docker", "rm", "--force", run[run.index("--name") + 1]]


def test_a_second_check_after_stopping_a_service_starts_no_container() -> None:
    """서비스를 멈춘 뒤 `up`이 같은 비교를 다시 한다. 그때 버전 읽기가 실패해 멈춘 채 남지 않는다."""

    docker = FakeDocker({"host:1": "1.13.35", "app:1": "1.13.24"})
    assert app_versions.Reader(runner=docker).compare("host:1", {"geo": "app:1"}) == []
    docker.calls.clear()
    assert app_versions.Reader(runner=docker).compare("host:1", {"geo": "app:1"}) == []
    assert docker.calls and all("run" not in command for command in docker.calls)
    # 이미지 ID로 물으면 Docker를 부르지 않는다.
    [image_id] = [key for key, version in docker.ids.items() if version == "1.13.24"]
    docker.calls.clear()
    assert app_versions.Reader(runner=docker).version(image_id) == (1, 13, 24)
    assert not docker.calls


def test_only_a_leftover_container_is_named_for_removal() -> None:
    """이 명령이 새로 만드는 앱의 컨테이너는 지우라고 하지 않는다."""

    docker = FakeDocker({"host:1": "1.13.24", "geo:1": "1.13.35", "map:1": "1.13.35"})
    reader = app_versions.Reader(runner=docker)
    apps = {"geo": "geo:1", "map": "map:1"}
    _higher, removal = reader.compare("host:1", apps, known=("map",))
    assert "geo" in removal and "map" not in removal
    [higher] = reader.compare("host:1", apps, known=apps)
    assert "geo 1.13.35, map 1.13.35" in higher and "지운다" not in higher
