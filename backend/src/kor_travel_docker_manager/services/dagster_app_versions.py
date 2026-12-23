"""앱의 Dagster는 공용 host보다 높을 수 없다 — 바꾸기 전에 두 버전을 읽어 비교한다.

webserver 상태 점검은 앱이 host보다 높으면 실패한다. 앱의 code-server나 공용 plane을 만드는 compose 명령은 모두
`h1_preflight.assert_render_capabilities`를 지나므로 그 자리에서 `problems`로 본다(ensure·recreate·release candidate·
concierge activation·pinned 재구축·plane converge). 그 자리를 지나지 않는 새 명령은 시험이 흔한 형태만 찾아낸다
(`test_dagster_app_versions.py`, 한 함수에 명령이 여럿이면 하나만 본다). 다른 것을 먼저 바꾸는 명령(storage migrate 뒤의 plane, slot을 멈춘 뒤의 재구축)은 그 전에 한 번 더 먼저 본다
(`ComposeService._require_apps_run_on_host`).

- 앱을 만들면 그 이미지를 **떠 있는 host**와, plane을 만들면 새 host를 **붙은 앱 전부**와 비교한다.
- 버전은 이미지에서 읽는다. 코드 서버가 꺼져 있거나 재시작만 반복해도 읽을 수 있어, host를 고쳐야 앱이 살아나는 때에
  이 검사가 막지 않는다. 읽지 못하면 거부한다.
- 한쪽 컨테이너가 아예 없으면 비교하지 않는다. 나중에 만드는 쪽이 비교한다. 이 명령이 새로 빌드할 이미지도 비교하지 않는다.
"""

from __future__ import annotations

import re
import subprocess
import uuid
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager, suppress
from contextvars import ContextVar
from typing import Any, Final

from kor_travel_docker_manager.services import runtime_topology as topology
from kor_travel_docker_manager.services.errors import DeploymentContractError

_RELEASE: Final = re.compile(r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)", re.ASCII)
_IMAGE_ID: Final = re.compile(r"sha256:[0-9a-f]{64}")
_READ_VERSION: Final = 'import importlib.metadata as m; print(m.version("dagster"))'

Version = tuple[int, int, int]
Runner = Callable[..., "subprocess.CompletedProcess[str]"]


class _DockerFailed(Exception):
    """docker 명령 자체가 끝나지 못했다. 이미지나 컨테이너가 없는 것과 다르다."""


class VersionUnreadable(DeploymentContractError):
    """버전을 읽지 못했다. ``reason``은 다시 하면 되는 일과 이미지를 고칠 일을 나눠 적는다."""

    def __init__(self, image: str, reason: str) -> None:
        super().__init__(f"이미지 {image}의 Dagster 버전을 확인할 수 없습니다: {reason}")
        self.reason = reason


#: 이미지 ID → 버전. 같은 ID의 내용은 바뀌지 않는다(tag는 담지 않는다).
_CACHE: dict[str, Version] = {}
#: 이 명령이 끝나면 떠 있을 host 이미지 — pinned 재구축은 앱을 먼저 올리고 plane을 뒤에 맞춘다.
_PLANNED_HOST: ContextVar[str | None] = ContextVar("dagster_planned_host", default=None)


def _run(command: Sequence[str], *, env: Mapping[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        list(command), cwd="/", capture_output=True, text=True, check=False, timeout=180,
        env=None if env is None else dict(env),
    )


def parse_version(value: object) -> Version | None:
    """정식 릴리스 `X.Y.Z`만 받는다. 시험판이나 다른 모양은 순서를 정할 수 없어 ``None``이다."""

    match = _RELEASE.fullmatch(value) if isinstance(value, str) else None
    return None if match is None else (int(match[1]), int(match[2]), int(match[3]))


def show(version: Version) -> str:
    return ".".join(map(str, version))


@contextmanager
def planned_host(image: str | None) -> Iterator[None]:
    """이 안에서 만드는 앱은 떠 있는 host가 아니라 ``image``와 비교한다. ``None``이면 떠 있는 host 그대로다."""

    token = _PLANNED_HOST.set(image)
    try:
        yield
    finally:
        _PLANNED_HOST.reset(token)


class Reader:
    """대상 Docker daemon에서 버전과 컨테이너의 이미지를 읽는다(읽기 전용, pull하지 않는다)."""

    def __init__(
        self, docker: Sequence[str] = ("docker",), *, env: Mapping[str, str] | None = None,
        runner: Runner | None = None,
    ) -> None:
        self._docker = list(docker)
        self._env = env
        self._runner = runner

    def _call(self, *argv: str) -> subprocess.CompletedProcess[str]:
        try:
            return (self._runner or _run)([*self._docker, *argv], env=self._env)
        except subprocess.TimeoutExpired as exc:
            raise _DockerFailed("Docker 응답 시간 초과, 다시 시도한다") from exc
        except (OSError, subprocess.SubprocessError) as exc:
            raise _DockerFailed("Docker를 실행하지 못함, 다시 시도한다") from exc

    def image_id(self, image: str) -> str | None:
        """이미지 ID. 이 서버에 없으면 ``None``, Docker가 답하지 못하면 거부한다. stderr 원문은 싣지 않는다."""

        try:
            completed = self._call("image", "inspect", "--format", "{{.Id}}", image)
        except _DockerFailed as exc:
            raise VersionUnreadable(image, str(exc)) from exc
        found = completed.stdout.strip()
        if completed.returncode == 0 and _IMAGE_ID.fullmatch(found):
            return found
        if completed.returncode != 0 and "no such image" in str(completed.stderr or "").lower():
            return None
        raise VersionUnreadable(image, "Docker 오류, 다시 시도한다")

    def version(self, image: str) -> Version:
        """`image`에 설치된 Dagster 버전. 이미지가 없거나 답이 정식 버전이 아니면 거부한다.

        tag는 먼저 이미지 ID로 바꾸고 버전은 ID로 기억한다. 같은 명령이 서비스를 멈춘 뒤 다시 물어도 컨테이너를 또 띄우지 않는다.
        """

        if image in _CACHE:  # 이미지 ID로 물었고 이미 읽었다.
            return _CACHE[image]
        found = self.image_id(image)
        if found is None:
            raise VersionUnreadable(image, "이 서버에 이미지가 없음")
        if found in _CACHE:
            return _CACHE[found]
        name = f"ktdm-dagster-version-{uuid.uuid4().hex}"
        try:
            completed = self._call(
                "run", "--rm", "--name", name, "--pull", "never", "--network", "none", "--entrypoint", "python",
                found, "-I", "-c", _READ_VERSION,
            )
        except _DockerFailed as exc:
            # 시간 초과로 docker 명령만 끊기면 컨테이너가 남을 수 있다. 방금 이름을 붙인 것만 지운다. 이것도 실패하면 남는다.
            with suppress(_DockerFailed):
                self._call("rm", "--force", name)
            raise VersionUnreadable(image, str(exc)) from exc
        if completed.returncode == 125:  # docker 자신의 실패. 컨테이너 안의 실패와 코드가 다르다.
            raise VersionUnreadable(image, "Docker 오류, 다시 시도한다")
        if completed.returncode != 0:
            raise VersionUnreadable(image, f"이미지에서 Dagster 버전을 읽지 못함(종료 코드 {completed.returncode})")
        version = parse_version(completed.stdout.strip())
        if version is None:
            raise VersionUnreadable(image, "정식 버전 형식(X.Y.Z)이 아님")
        _CACHE[found] = version
        return version

    def container_image(self, name: str) -> str | None:
        """컨테이너(꺼져 있어도 된다)가 쓰는 이미지 ID. 컨테이너가 없으면 ``None``, 볼 수 없으면 거부한다."""

        try:
            completed = self._call("container", "inspect", "--format", "{{.Image}}", name)
        except _DockerFailed as exc:
            raise DeploymentContractError(f"컨테이너 {name}의 이미지를 확인할 수 없습니다: {exc}") from exc
        if completed.returncode == 0 and completed.stdout.strip():
            return completed.stdout.strip()
        if "no such container" in str(completed.stderr or "").lower():
            return None
        raise DeploymentContractError(f"컨테이너 {name}의 이미지를 확인할 수 없습니다: Docker 오류, 다시 시도한다")

    def compare(
        self, host_image: str, apps: Mapping[str, str], *, raising_apps: bool = False, known: Iterable[str] = (),
    ) -> list[str]:
        """host보다 높은 앱과 버전을 읽지 못한 앱을 사람이 읽을 문장으로. 비면 통과.

        ``raising_apps``: host는 그대로이고 앱을 올리는 명령이다. 할 일이 "앱을 먼저 내린다"가 아니라 "host를 먼저 올린다"다.
        ``known``: 이 명령이 새로 만드는 앱. 남은 컨테이너가 아니므로 지우라고 하지 않는다.
        """

        if not apps:
            return []
        host = self.version(host_image)
        higher: list[str] = []
        unreadable: list[str] = []
        for app, image in sorted(apps.items()):
            try:
                version = self.version(image)
            except VersionUnreadable as exc:
                unreadable.append(f"{app}({image}: {exc.reason})")
                continue
            if version > host:
                higher.append(f"{app} {show(version)}")
        found = []
        if higher:
            advice = "host를 먼저 올려야 하는 앱" if raising_apps else "먼저 내려야 할 앱"
            found.append(f"공용 host의 Dagster {show(host)}보다 높은 앱이 있습니다. {advice}: {', '.join(higher)}")
        if unreadable:
            found.append(f"Dagster 버전을 확인할 수 없는 앱: {', '.join(unreadable)}")
        leftover = {entry.split(" ")[0] for entry in higher} - set(known)
        if leftover and not raising_apps:
            # 옮겨 갔거나 그만 쓰는 앱의 꺼진 코드 서버도 막는다. 무엇을 지우면 되는지 함께 알린다.
            names = sorted(
                family.container_name(family.code_server)
                for family in topology.installed_location_owners().values()
                if family.target in leftover
            )
            found.append(f"이 서버에서 더 쓰지 않는 앱이면 남은 코드 서버 컨테이너를 지운다: {', '.join(names)}")
        return found


def attached_apps(reader: Reader, owners: Mapping[str, Any], *, known: Mapping[str, str]) -> dict[str, str]:
    """공용 plane에 붙은 앱(target) → 이미지. ``known``에 있으면 그 이미지, 없으면 code-server 컨테이너의 이미지다."""

    apps = dict(known)
    for family in owners.values():
        if family.shared and family.target not in apps:
            image = reader.container_image(family.container_name(family.code_server))
            if image is not None:
                apps[family.target] = image
    return apps


def problems(
    document: Mapping[str, Any],
    services: Iterable[str],
    *,
    reader: Reader,
    may_build: bool = False,
    rebuilding: bool = False,
) -> list[str]:
    """`services`에 앱의 code-server나 공용 plane이 있을 때, 만들 이미지와 상대의 버전 문제. 비면 통과.

    ``may_build``·``rebuilding``은 `Preflight.missing`과 같은 뜻이다. 이 명령이 새로 빌드할 이미지는 아직 읽을 수 없어
    건너뛴다. 운영 서버의 렌더에는 ``build:``가 없으므로 이 예외가 닿지 않는다.
    """

    rendered = document.get("services") or {}
    created = {name: rendered[name] for name in services if isinstance(rendered.get(name), Mapping)}
    plane = [service for service in created.values() if topology.is_shared_plane_service(service)]
    owners = topology.installed_location_owners()
    names = {family.code_server for family in owners.values() if family.shared}
    code_servers = {name: service for name, service in created.items() if topology.is_code_server(service)}
    # 이름은 앱의 code-server인데 명령에서 location을 읽을 수 없으면 어느 앱인지 몰라 비교하지 못한다.
    unknown = sorted((names & set(created)) - set(code_servers))
    if unknown:
        return [f"code-server 명령에서 location을 확인할 수 없는 서비스: {', '.join(unknown)}"]

    def image_of(service: Mapping[str, Any]) -> str | None:
        image = str(service.get("image") or "")
        builds = bool(service.get("build")) and (rebuilding or (may_build and reader.image_id(image) is None))
        return None if builds else image

    apps: dict[str, str] = {}
    for service in code_servers.values():
        family = owners.get(topology.code_server_location_name(service))
        # 공용 plane이 싣지 않는 code-server(자기 plane으로 도는 target, 격리 시험)는 이 규칙의 대상이 아니다.
        if family is not None and family.shared and (image := image_of(service)) is not None:
            apps[family.target] = image
    if plane:
        known = tuple(apps)
        apps = attached_apps(reader, owners, known=apps)
        hosts = {image for service in plane if (image := image_of(service)) is not None}
        return [problem for host in sorted(hosts) for problem in reader.compare(host, apps, known=known)]
    if not apps:
        return []
    running = _PLANNED_HOST.get() or reader.container_image(
        topology.installed_container_name(topology.installed_shared_dagster_plane().webserver)
    )
    return [] if running is None else reader.compare(running, apps, raising_apps=True)
