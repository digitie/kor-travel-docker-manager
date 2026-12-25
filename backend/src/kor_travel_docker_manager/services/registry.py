import os
import posixpath
import re
import stat
from collections.abc import Callable, ItemsView, Iterator, Mapping, ValuesView
from copy import deepcopy
from dataclasses import dataclass
from functools import lru_cache
from ipaddress import IPv4Address
from pathlib import Path
from types import MappingProxyType
from typing import Any, Final
from urllib.parse import urlsplit

import yaml

from kor_travel_docker_manager.services._common.yaml_strict import (
    load_yaml_rejecting_duplicate_keys,
)
from kor_travel_docker_manager.services.core_candidate_profile import (
    PROFILES as CORE_CANDIDATE_PROFILES,
)
from kor_travel_docker_manager.services.errors import DeploymentContractError

#: 이 둘이 targets 파일의 **자리**를 바꾼다. 개발 checkout에서는 정당한 편의이고,
#: trusted 설치본에서는 그렇지 않다 — 아래 `get_targets_config_path`가 가른다.
TARGETS_FILE_ENV: Final = "KOR_TRAVEL_DOCKER_MANAGER_TARGETS_FILE"
PROJECT_ROOT_ENV: Final = "KOR_TRAVEL_DOCKER_MANAGER_PROJECT_ROOT"
HOST_ENV: Final = "KTDM_HOST"
#: R1 URL connection의 모양 `scheme://{host}:<port>` — 포트를 잡는다(Prometheus 타깃 파생 등이 같은 것을 쓴다).
HOST_URL: Final = re.compile(r"https?://\{host\}:([0-9]{1,5})")
#: `metrics_job`(Prometheus job 이름)·`metrics_bearer_secret`(compose secret 이름)의 형태.
_METRICS_NAME: Final = re.compile(r"[a-z0-9][a-z0-9-]*")
#: `metrics_interval`(Prometheus `scrape_interval`) — 초·분 하나. scrape_timeout(10초)보다 짧게는 받지 않는다.
_METRICS_INTERVAL: Final = re.compile(r"(?:[1-9][0-9]{1,3}s|[1-9][0-9]?m)")

#: targets 문서의 상한. 이 파일은 손으로 편집하는 수백 줄짜리 선언이고, 그보다
#: 크다면 다른 것을 읽고 있다는 뜻이다 — 읽기 전에 멈춘다.
_MAX_TARGETS_BYTES: Final = 1 << 20

_REQUIRED_CONTAINER_FIELDS = (
    "compose_service",
    "name",
    "display_name",
    "role",
    "connection",
    "expected_ports",
)


#: 외부 compose 프로젝트를 가리키는 target의 선언 필드.
_EXTERNAL_PROJECT_FIELDS: Final = ("project", "working_dir", "config_files")


@dataclass(frozen=True)
class ExternalProject:
    """Manager 자신의 compose가 아닌 **형제 프로젝트**의 좌표.

    `docker compose -p <project> --project-directory <working_dir> -f <f1> -f <f2>`를
    그대로 재구성할 수 있는 최소 집합이다. 실행 중인 컨테이너의
    `com.docker.compose.*` 라벨에서 읽은 값과 같은 모양이라, 살아 있는 프로젝트를
    그대로 선언에 옮길 수 있다.
    """

    project: str
    working_dir: str
    config_files: tuple[str, ...]

    def compose_file_arguments(self) -> list[str]:
        """`-f` 인자열. 경로는 `working_dir` 기준 상대 경로다."""

        arguments: list[str] = []
        for name in self.config_files:
            arguments.extend(["-f", name])
        return arguments


@dataclass(frozen=True)
class ServiceGroup:
    """한 번의 `docker compose` 호출로 다룰 수 있는 서비스 묶음.

    `external`이 `None`이면 Manager 자신의 프로젝트다. target이 여러 프로젝트에
    걸치면(예: 외부 앱 target이 같은 디렉터리의 다른 compose 프로젝트인 DB target에
    의존 — 2026-09-28 전의 `airport` → `airport-db`) 묶음이 여럿 나오고, 호출하는 쪽이
    **묶음마다 한 번씩** 명령을 돌려야 한다 — 그것이 단일 프로젝트 전제를 깨는
    지점이고, 평평한 이름 목록으로는 표현할 수 없다.
    """

    external: ExternalProject | None
    services: tuple[str, ...]

    @property
    def project_label(self) -> str:
        return self.external.project if self.external is not None else "kor-travel-docker-manager"


class TargetsConfigError(ValueError):
    """`config/docker-targets.yml` 스키마·참조 무결성 검증 실패 전용 타입.

    적대적 리뷰 2건(item2-targets-validate 재검토) 반영: `cli.py`의 `main()`은
    이 타입만 잡아 "config가 깨졌으니 깔끔한 한 줄 메시지로 안내"하는 fail-open
    경로를 태운다. 예전에는 `main()`이 bare `ValueError`를 통째로 잡았는데,
    `compose_service.py`/`c6c_deployment.py`의 내부 불변식 위반(스테이지 값 오류,
    재시도 횟수 음수 등, 버그이지 config 오타가 아님)까지 같이 삼켜 "config
    오류처럼 보이는 exit 1"로 둔갑시킬 위험이 있었다 — 오늘은 그 두 사이트가 이미
    자기 자신의 좁은 `except`로 먼저 잡혀 실제로 새지는 않지만, 새 명령이 추가될
    때마다 반복 확인할 근거가 없었다. `ValueError`를 상속하므로 기존
    `except ValueError:` 호출부(레지스트리 자신의 `resolve_target_name`/
    `container_id_to_compose_service` 같은 "잘못된 사용자 입력" 오류를 잡던
    `_cmd_status`/`_cmd_ensure`/`_cmd_action` 등)는 전혀 바뀌지 않는다 — 이
    서브클래스는 오직 `main()`/`_cmd_targets_validate`/
    `MetricsCollector.__init__`이 정확히 무엇을 fail-open으로 삼키는지 좁히기
    위한 것이다.
    """


class RootEnvUnreadableError(TargetsConfigError):
    """운영 모드 자기 식별이 root `.env`를 읽지 못했다.

    문구는 상수와 파일 경로만으로 만든다 — 파일 내용은 담지 않는다. CLI의 비밀 가리기
    (`scrub_failure_text`)는 같은 `.env`를 읽어야 동작하므로 이 실패에서는 원리상 항상
    원문을 숨긴다. 그러면 운영자는 고칠 자리(프로세스 env)를 듣지 못한다. 그래서 CLI는
    이 타입만 가리지 않고 그대로 낸다.
    """


def get_project_root() -> str:
    configured = os.environ.get("KOR_TRAVEL_DOCKER_MANAGER_PROJECT_ROOT", "").strip()
    if configured:
        return os.path.abspath(configured)
    current_dir = os.path.dirname(os.path.abspath(__file__))
    return os.path.abspath(os.path.join(current_dir, "../../../../"))


def get_targets_config_path() -> str:
    """targets 문서의 자리. **trusted 설치본에서는 env로 옮길 수 없다.**

    이 파일은 컨테이너 이름·compose 서비스·기대 포트를 정하고, GM-17이 bind
    allowlist까지 여기로 옮기려 한다 — 그 순간 이 파일은 **"어떤 host 경로가
    production 컨테이너에 마운트돼도 되는가"를 결정하는 보안 경계**가 된다.
    종전에는 `KOR_TRAVEL_DOCKER_MANAGER_TARGETS_FILE` 하나로 그 자리를 아무 데로나
    돌릴 수 있었고 소유권·권한 검증은 하나도 없었다(GM-17 검증 노트 (b)).

    그래서 trusted 설치본에서는 자리를 **핀으로 고정**한다. 자리를 옮기려는 시도를
    조용히 무시하지 않고 거절하는 이유: 무시하면 "왜 내 설정이 안 먹지"가 되고,
    그 물음이 운영자를 다시 env로 데려간다. 거절은 그 자리에서 이유를 말한다.

    개발 checkout에서는 종전과 같다 — 거기서 이 override는 정당한 편의다.
    """

    from kor_travel_docker_manager.services.trusted_install import (
        TRUSTED_INSTALL_ROOT,
        running_from_trusted_install_root,
    )

    if not running_from_trusted_install_root():
        return os.environ.get(
            TARGETS_FILE_ENV,
            os.path.join(get_project_root(), "config", "docker-targets.yml"),
        )

    pinned = TRUSTED_INSTALL_ROOT / "config" / "docker-targets.yml"
    # 같은 자리를 가리키는 override는 무해하므로 막지 않는다 — installer나 launcher가
    # 명시적으로 넘기는 경우가 있고, 그것까지 거절하면 정당한 호출을 깨뜨린다.
    for name, expected in ((TARGETS_FILE_ENV, pinned), (PROJECT_ROOT_ENV, TRUSTED_INSTALL_ROOT)):
        raw = os.environ.get(name, "").strip()
        if not raw:
            continue
        try:
            redirects = Path(raw).resolve() != expected.resolve()
        except OSError:
            redirects = True
        if redirects:
            raise TargetsConfigError(
                f"{name}은 trusted 설치본에서 docker target config의 자리를 바꿀 수 없다 "
                f"(요청: {raw}, 고정: {expected}). 이 문서는 컨테이너 정체와 "
                "bind 허용 범위를 정하므로 설치본 밖에서 주입될 수 없다"
            )
    return str(pinned)


def _assert_trusted_parents(path: Path) -> None:
    """설치본에서 targets 문서의 **조상 디렉터리**가 root 소유·비쓰기·비심링크인가.

    `O_NOFOLLOW`는 마지막 조각만 막는다. `config/`가 심링크이거나 다른 사용자가 쓸 수
    있으면, 파일 자체를 아무리 검증해도 통째로 갈아끼울 수 있다 — 검증이 자기완결적이지
    않고 검증하지 않는 불변식에 전부를 거는 상태가 된다. 이 파일이 "운영자가 고치는
    설정"이 된 이상 누군가 `config/`의 소유권을 backend 계정으로 옮기는 것이 개연성
    있는 동작이 됐고, 그 순간 아무 오류 없이 보호가 사라진다.
    """

    from kor_travel_docker_manager.services.trusted_install import TRUSTED_INSTALL_ROOT

    root = TRUSTED_INSTALL_ROOT.resolve()
    for parent in path.resolve().parents:
        try:
            metadata = parent.lstat()
        except OSError as exc:
            raise TargetsConfigError(
                f"docker target config의 상위 디렉터리를 확인할 수 없다: {parent} ({exc})"
            ) from exc
        if stat.S_ISLNK(metadata.st_mode):
            raise TargetsConfigError(
                f"docker target config의 상위가 심링크다: {parent}"
            )
        if metadata.st_uid != 0:
            raise TargetsConfigError(
                f"docker target config의 상위가 root 소유가 아니다: {parent} "
                f"(uid {metadata.st_uid})"
            )
        if stat.S_IMODE(metadata.st_mode) & 0o022:
            raise TargetsConfigError(
                f"docker target config의 상위가 group/other 쓰기 가능이다: {parent} "
                f"(mode {stat.S_IMODE(metadata.st_mode):04o})"
            )
        if parent == root:
            # 설치 루트까지만 본다. 그 위(`/opt`, `/`)는 이 프로그램이 소유하지 않는
            # 호스트의 몫이고, 거기까지 요구하면 정당한 호스트 구성을 거부하게 된다.
            return


def _read_targets_bytes(path: str) -> bytes:
    """targets 문서를 **검증된 descriptor**로 읽는다.

    옛 legacy override 이관의 `_read_legacy_import_bytes`(2026-11-02 제거)에서 **열기 방식만** 가져왔다:
    `O_NOFOLLOW`로 열고 경로가 아니라 **열린 fd를** `fstat`한다. 경로를 두 번
    보면(검사 한 번, 열기 한 번) 그 사이에 바꿔치기할 수 있다.

    **그쪽과 같은 모양은 아니다**(GM-17 A 적대 리뷰 M-1 정정). 그 함수는 `nlink != 1`과
    `S_IMODE == 0o600`을 **무조건** 강제한다. 여기서는 trusted 설치본에서만 건다 —
    개발 checkout의 파일은 사용자 소유가 정상이고 거기서 root를 요구하면 이 로더를
    부르는 모든 명령이 죽기 때문이다. 즉 보호 강도가 실행 형태에 따라 다르다.

    **부모 디렉터리도 함께 본다.** `O_NOFOLLOW`는 경로의 **마지막 조각**에만 걸리므로,
    파일만 검증하면 `/opt/kor-travel-docker-manager/config`가 통째로 바꿔치기된 경우를
    놓친다. 저장소의 선례 셋(`runtime_execution_registry._assert_registry_parent`,
    `trusted_manager_source_revision`, `map_application_candidate._validate_parent_metadata`)
    과 `docs/decisions.md`의 typed path 기준이 전부 부모를 본다.
    """

    from kor_travel_docker_manager.services.trusted_install import (
        running_from_trusted_install_root,
    )

    trusted = running_from_trusted_install_root()
    if trusted:
        _assert_trusted_parents(Path(path))
    flags = os.O_RDONLY | os.O_CLOEXEC | getattr(os, "O_NOFOLLOW", 0)
    try:
        descriptor = os.open(path, flags)
    except OSError as exc:
        raise TargetsConfigError(
            f"docker target config를 안전하게 열 수 없다: {path} ({exc})"
        ) from exc
    try:
        metadata = os.fstat(descriptor)
        if not stat.S_ISREG(metadata.st_mode):
            raise TargetsConfigError(
                f"docker target config가 평범한 파일이 아니다: {path}"
            )
        if metadata.st_size > _MAX_TARGETS_BYTES:
            raise TargetsConfigError(
                f"docker target config가 지원 크기를 넘는다: {path} "
                f"({metadata.st_size} > {_MAX_TARGETS_BYTES})"
            )
        if trusted:
            if metadata.st_uid != 0:
                raise TargetsConfigError(
                    f"docker target config가 root 소유가 아니다: {path} "
                    f"(uid {metadata.st_uid}). 설치본의 데이터만 신뢰한다"
                )
            if metadata.st_nlink != 1:
                # 하드링크가 있으면 다른 이름으로 같은 내용을 바꿔 쓸 수 있다.
                raise TargetsConfigError(
                    f"docker target config에 하드링크가 있다: {path} "
                    f"(nlink {metadata.st_nlink})"
                )
            if stat.S_IMODE(metadata.st_mode) & 0o022:
                raise TargetsConfigError(
                    f"docker target config가 group/other 쓰기 가능이다: {path} "
                    f"(mode {stat.S_IMODE(metadata.st_mode):04o})"
                )
        payload = bytearray()
        while len(payload) <= _MAX_TARGETS_BYTES:
            chunk = os.read(descriptor, min(65_536, _MAX_TARGETS_BYTES + 1 - len(payload)))
            if not chunk:
                break
            payload.extend(chunk)
        if len(payload) > _MAX_TARGETS_BYTES:
            raise TargetsConfigError(f"docker target config가 지원 크기를 넘는다: {path}")
        return bytes(payload)
    except OSError as exc:
        raise TargetsConfigError(
            f"docker target config를 안전하게 읽을 수 없다: {path} ({exc})"
        ) from exc
    finally:
        os.close(descriptor)


@lru_cache(maxsize=1)
def _load_targets_config_cached() -> dict[str, Any]:
    # 캐시는 프로세스당 한 번이다 — 첫 로드 이후 파일이 바뀌어도 다시 읽지 않는다.
    #
    # 종전에는 이 캐시에 컨테이너 정체만 있었지만 지금은 bind allowlist가 들어 있다
    # (GM-17 A 적대 리뷰 M-2). 설정은 release 설치로만 바뀌고 installer는 설치할 때마다
    # backend를 재기동하므로(ADR-51 D) 새 목록은 설치와 함께 반영된다. 설치본의 config를
    # 제자리에서 고치는 것은 지원 경로가 아니다 — 다음 설치가 되돌린다. 파생 캐시는
    # 없애 "두 캐시가 어긋나 더 낡은 값을 본다"는 층은 제거했다.
    path = get_targets_config_path()
    try:
        text = _read_targets_bytes(path).decode("utf-8")
    except UnicodeDecodeError as exc:
        raise TargetsConfigError(f"docker target config가 UTF-8이 아니다: {path}") from exc
    config = load_yaml_rejecting_duplicate_keys(text) or {}

    if not isinstance(config.get("containers"), dict):
        raise TargetsConfigError("docker target config must define containers")
    if not isinstance(config.get("targets"), dict):
        raise TargetsConfigError("docker target config must define targets")
    if not isinstance(config.get("dependency_order"), list):
        raise TargetsConfigError("docker target config must define dependency_order")
    _validate_targets_config(config, label=os.path.basename(path))
    return config


def load_targets_config() -> dict[str, Any]:
    """캐시하는 것은 release의 정적 설정뿐이다. 자기 호스트 검증은 매 조회에 수행한다."""
    config = _load_targets_config_cached()
    current_host(config)
    return config


load_targets_config.cache_clear = _load_targets_config_cached.cache_clear


def _dagster_host_overrides(spec: Mapping[str, Any]) -> tuple[list[dict[str, Any]], str | None]:
    """호스트 정본의 태그 한도·로그 수준만 허용한다. 임의 YAML patch는 받지 않는다."""
    tags = spec.get("dagster_tag_concurrency_limits", [])
    if not isinstance(tags, list):
        raise TargetsConfigError("host Dagster tag limits must be a list")
    seen: set[tuple[str, str]] = set()
    for entry in tags:
        if not isinstance(entry, dict) or set(entry) != {"key", "value", "limit"}:
            raise TargetsConfigError("host Dagster tag limits require key, value and limit only")
        key, value, limit = entry["key"], entry["value"], entry["limit"]
        if (not isinstance(key, str) or not key or key != key.strip()
                or not isinstance(value, str) or not value or value != value.strip()
                or type(limit) is not int or limit <= 0):
            raise TargetsConfigError("host Dagster tag identity and positive integer limit are invalid")
        identity = key, value
        if identity in seen:
            raise TargetsConfigError("host Dagster tag limits contain duplicate identities")
        seen.add(identity)
    level = spec.get("dagster_python_log_level")
    if "dagster_python_log_level" in spec and (
        not isinstance(level, str) or level not in {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}
    ):
        raise TargetsConfigError("host Dagster Python log level is invalid")
    return tags, level


def _host_specs(config: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    """옛 단일 호스트 개발 fixture만 loopback으로 읽는다. v2에는 hosts가 필수다."""
    version = config.get("version", 1)
    if not isinstance(version, int) or isinstance(version, bool) or version not in {1, 2}:
        raise TargetsConfigError("targets config version must be 1 or 2")
    if version == 1:
        if "hosts" in config or any(
            isinstance(spec, dict) and "host" in spec
            for spec in config.get("targets", {}).values()
        ):
            raise TargetsConfigError("hosts and target host require config version 2")
        return {"local": {"addr": "127.0.0.1", "default": True}}
    hosts = config.get("hosts")
    if not isinstance(hosts, dict) or not hosts:
        raise TargetsConfigError("hosts must be a non-empty mapping")
    defaults = 0
    for name, spec in hosts.items():
        if not isinstance(name, str) or re.fullmatch(r"[a-z][a-z0-9_-]*", name) is None or name == "all":
            raise TargetsConfigError("hosts key must be a host name, not all")
        if not isinstance(spec, dict) or set(spec) - {
            "addr", "default", "dagster_max_concurrent_runs",
            "dagster_tag_concurrency_limits", "dagster_python_log_level",
        }:
            raise TargetsConfigError(f"hosts.{name}: unknown fields or invalid mapping")
        if not isinstance(spec.get("addr"), str):
            raise TargetsConfigError(f"hosts.{name}.addr must be a literal IPv4 address")
        try:
            IPv4Address(spec["addr"])
        except ValueError as exc:
            raise TargetsConfigError(f"hosts.{name}.addr must be a literal IPv4 address") from exc
        if "default" in spec and not isinstance(spec["default"], bool):
            raise TargetsConfigError(f"hosts.{name}.default must be a boolean")
        if "dagster_max_concurrent_runs" in spec:
            maximum = spec["dagster_max_concurrent_runs"]
            if type(maximum) is not int or maximum <= 0:
                raise TargetsConfigError(f"hosts.{name}.dagster_max_concurrent_runs must be a positive integer")
        _dagster_host_overrides(spec)
        defaults += spec.get("default", False)
    if defaults != 1:
        raise TargetsConfigError("hosts must have exactly one default: true")
    return hosts


def default_host(config: Mapping[str, Any] | None = None) -> str:
    config = load_targets_config() if config is None else config
    return next(name for name, spec in _host_specs(config).items() if spec.get("default", False))


def _root_env_file_value(name: str, *, root: Path, trusted: bool, operating: bool) -> str:
    """Manager 루트 `.env`에 선언된 `name`의 값. 파일이 없거나 키가 없으면 빈 문자열.

    backend는 `main.py`의 `load_dotenv(get_env_path())`로 이 값을 프로세스 환경에 올리지만
    `ktdctl`·설치 래퍼·launcher는 `.env`를 로드하지 않는다. 그래서 `.env`에만 `KTDM_HOST`를
    둔 운영 호스트에서 모든 ktdctl 명령이 "requires hosts and KTDM_HOST"로 죽었다
    (2026-10-15 n150, #477 리뷰 차단 2번). 여기서 같은 파일을 직접 읽어 진입점마다 같은
    값을 보게 한다 — import 시점 부작용(`load_dotenv`)에 기대지 않는다.

    trusted 설치본은 설치 root의 `.env`(installer가 release로 복사하는 바로 그 파일)를
    읽는다. 개발 checkout은 backend와 같은 `get_env_path()`를 쓴다. 값만 돌려주고 파일의
    다른 줄은 어디에도 싣지 않는다(비밀이 섞여 있다).

    운영 모드에서 파일이 있는데 읽을 수 없으면(`root:root 0600`을 비-root cron 계정이 부를 때)
    빈 값으로 넘기지 않고 그 사유로 거부한다 — "KTDM_HOST가 없다"는 문구는 `.env`에 값이
    있는 운영자를 엉뚱한 곳으로 보낸다. 오류에는 경로만 싣고 내용은 싣지 않는다.
    """

    if trusted:
        path = root / ".env"
    else:
        from kor_travel_docker_manager.services.compose_service import get_env_path

        path = Path(get_env_path())
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return ""
    except OSError as exc:
        # 여기 온 것은 "없음"이 아니다. 상위 폴더 권한 때문에 존재를 확인하지 못해도 알린다.
        if operating and not isinstance(exc, NotADirectoryError):
            raise RootEnvUnreadableError(
                f"Manager root .env is unreadable by this user ({path}); "
                f"set {name} in the process environment"
            ) from exc
        return ""
    except UnicodeError:
        return ""
    from io import StringIO

    from dotenv import dotenv_values

    try:
        value = dotenv_values(stream=StringIO(text), interpolate=False).get(name)
    except ValueError:
        return ""
    return (value or "").strip()


def root_env_value(name: str) -> str:
    """Manager 루트 `.env`의 `name` 값(없거나 비었으면 ""). `current_host`와 같은 자리·같은 오류 규칙으로 읽는다."""
    from kor_travel_docker_manager.services.trusted_install import (
        TRUSTED_INSTALL_ROOT,
        running_from_trusted_install_root,
    )

    trusted = running_from_trusted_install_root()
    root = TRUSTED_INSTALL_ROOT if trusted else Path(get_project_root())
    operating = trusted or os.path.lexists(root / ".ktdm-source-revision")
    return _root_env_file_value(name, root=root, trusted=trusted, operating=operating)


def root_env_operating() -> bool:
    """운영 모드(trusted 설치본 또는 release 표식이 있는 project root)인가 — `root_env_value`와 같은 판정."""
    from kor_travel_docker_manager.services.trusted_install import (
        running_from_trusted_install_root,
    )

    if running_from_trusted_install_root():
        return True
    return os.path.lexists(Path(get_project_root()) / ".ktdm-source-revision") or False


def current_host(config: Mapping[str, Any] | None = None) -> str:
    """자기 호스트 이름. release(운영 모드)에서는 선언 필수, 캐시하지 않는다.

    우선순위: 비어 있지 않은 프로세스 env `KTDM_HOST` → Manager 루트 `.env`의 `KTDM_HOST`
    (compose·backend와 같은 순서). 둘 다 비면 운영 모드는 거부하고 개발은 default 호스트다.
    어느 쪽에서 왔든 아래 검증(선언된 호스트·로컬 주소)은 똑같이 적용된다.
    """
    config = load_targets_config() if config is None else config
    hosts = _host_specs(config)
    from kor_travel_docker_manager.services.trusted_install import (
        TRUSTED_INSTALL_ROOT,
        running_from_trusted_install_root,
    )

    trusted = running_from_trusted_install_root()
    if trusted:
        # load_targets_config의 캐시가 따뜻해도 env의 설치 경로 우회는 다시 거부한다.
        get_targets_config_path()
    root = TRUSTED_INSTALL_ROOT if trusted else Path(get_project_root())
    operating = trusted or os.path.lexists(root / ".ktdm-source-revision")
    selected = os.environ.get(HOST_ENV, "").strip() or _root_env_file_value(
        HOST_ENV, root=root, trusted=trusted, operating=operating
    )
    if operating and (not selected or "hosts" not in config):
        raise TargetsConfigError(
            "operating release requires hosts and KTDM_HOST (process env or Manager root .env)"
        )
    if not selected:
        selected = default_host(config)
    if selected not in hosts:
        raise TargetsConfigError("KTDM_HOST must be a declared hosts key")
    if operating:
        # 자기 식별은 "주소가 이 장비에 있는 선언 호스트가 정확히 하나 ∧ 그것 == KTDM_HOST"다(#477 리뷰 7번) — 보조
        # IPv4·VIP로 선언 주소 둘이 로컬이면 어느 이름이든 통과하던 스푸핑을 막는다. 주소 집합은 프로세스 캐시라,
        # 맞지 않으면 캐시를 비우고 **한 번만** 다시 본다: 부팅 직후 Wi-Fi 주소가 아직 없던 첫 probe가 프로세스
        # 수명 동안 남지 않게(#483 리뷰 A — 캐시 전 backend는 매 호출 probe였다).
        claimed = _claimed_hosts(hosts)
        if claimed != [selected]:
            _ADDRESS_PROBE_CACHE.cache_clear()
            claimed = _claimed_hosts(hosts)
        if claimed != [selected]:
            if selected not in claimed:
                where = ", ".join(claimed) if claimed else "none"
                raise TargetsConfigError(
                    f"KTDM_HOST address is not assigned to this host (declared hosts assigned here: {where})"
                )
            raise TargetsConfigError(
                "more than one declared host address is assigned to this host "
                f"({', '.join(claimed)}); self-identification is ambiguous"
            )
    return selected


def _claimed_hosts(hosts: Mapping[str, Mapping[str, Any]]) -> list[str]:
    local = _local_ipv4_addresses()
    return sorted(name for name, spec in hosts.items() if spec["addr"] in local)


@lru_cache(maxsize=1)
def _local_ipv4_addresses() -> frozenset[str]:
    """Linux 인터페이스의 실제 IPv4를 읽는다. DNS나 외부 HTTP를 자기 식별에 쓰지 않는다.

    **프로세스당 한 번**이다(#477 리뷰 5번) — 단건 조회마다 `current_host`가 돌므로 캐시가 없으면 status 한 번에
    `ip` subprocess가 수백 번 뜬다. 대가: 실행 중 주소가 바뀌면 다음 프로세스부터 보인다. 호스트 주소는 고정 LAN
    주소이고 `ktdctl`은 단명 프로세스이며 backend는 설치마다 재기동된다(ADR-51 D). 실패(예외)는 캐시되지 않고,
    자기 식별이 맞지 않으면 `current_host`가 캐시를 비우고 한 번 다시 본다.
    """
    import json
    import subprocess

    try:
        result = subprocess.run(
            ["/usr/sbin/ip", "-j", "-4", "address", "show"],
            capture_output=True, timeout=5, check=True,
        )
        if len(result.stdout) > _MAX_TARGETS_BYTES:
            raise TargetsConfigError("local IPv4 probe exceeded its size bound")
        data = json.loads(result.stdout)
        return frozenset(
            str(IPv4Address(address["local"]))
            for interface in data
            for address in interface.get("addr_info", [])
            if address.get("family") == "inet"
        )
    except (OSError, subprocess.SubprocessError, ValueError, TypeError, KeyError, AttributeError) as exc:
        raise TargetsConfigError("could not verify assigned local IPv4 addresses") from exc


#: 진짜 캐시의 손잡이. `current_host`의 재검사가 이것으로 비운다(대역으로 바뀐 함수에는 `cache_clear`가 없다).
_ADDRESS_PROBE_CACHE: Final = _local_ipv4_addresses


def target_hosts(target: str, config: Mapping[str, Any] | None = None) -> frozenset[str]:
    """target 직접 소유 호스트. depends_on은 소유권을 다른 호스트로 넓히지 않는다.

    `host:`는 선언된 호스트 이름 하나, 그 목록(`[n150, odroid]`), 또는 `all`이다. 목록은 어느 target에나 허용된다 —
    소비자 origin(R2)을 가진 target이면, **그 목록 밖 호스트의 소비자**에게 origin이 하나로 풀리지 않아
    `consumer_origins`가 "several hosts"로 거부한다(목록 안 호스트의 소비자는 loopback). v2에서는 **생략할 수 없다**(T-MGR-NH NH-1) — 암묵 default는 호스트를 더할 때 조용히
    한 호스트에 묶인다. v1 개발 fixture는 호스트 차원이 없어 단일 `local`이다.
    """
    config = load_targets_config() if config is None else config
    hosts = _host_specs(config)
    spec = config["targets"][target]
    if "host" not in spec:
        if config.get("version", 1) == 1:
            return frozenset(hosts)
        raise TargetsConfigError(f"targets.{target}.host is required (a declared host name, a list of them, or all)")
    name = spec["host"]
    if name == "all":
        return frozenset(hosts)
    names = name if isinstance(name, list) else [name]
    if not names or any(not isinstance(item, str) for item in names) or len(set(names)) != len(names):
        raise TargetsConfigError(
            f"targets.{target}.host must be a declared host name, a non-empty list of distinct names, or all"
        )
    unknown = sorted(set(names) - set(hosts))
    if unknown:
        raise TargetsConfigError(f"targets.{target}.host: unknown host {', '.join(unknown)}")
    return frozenset(names)


def container_hosts(container_id: str, config: Mapping[str, Any] | None = None) -> frozenset[str]:
    """같은 컨테이너를 직접 소유하는 target의 합집합으로 host-local 존재를 파생한다."""
    config = load_targets_config() if config is None else config
    container = config["containers"][container_id]
    owners: set[str] = set()
    for target, spec in config["targets"].items():
        # all 같은 조회 집계 target의 containers는 직접 소유 선언이 아니다.
        if spec.get("include"):
            continue
        # containers에는 의존 target을 관찰하기 위한 항목도 들어 있다.
        # 실제 실행 services만 소유권이다(Map의 Geo 관찰은 Geo를 복제하지 않는다).
        if (
            container["compose_service"] in (spec.get("services") or [])
            and container.get("external_project") == (spec.get("external_project") or {}).get("project")
        ):
            owners.update(target_hosts(target, config))
    return frozenset(owners)


def _require_targets_on_host(
    names: list[str], config: Mapping[str, Any], selected: str
) -> None:
    for name in names:
        if selected not in target_hosts(name, config):
            raise DeploymentContractError(
                f"target {name} is not owned by the current host; mutation refused"
            )


def require_local_targets(
    *targets: str, config: Mapping[str, Any] | None = None
) -> None:
    """쓰기 전에 각 target의 직접 소유권을 확인한다. 의존·관찰 집합은 권한이 아니다."""
    config = load_targets_config() if config is None else config
    selected = current_host(config)
    names = [_target_name_from_config(target, config) for target in targets]
    _require_targets_on_host(names, config, selected)


def require_local_container(
    container_id: str, *, config: Mapping[str, Any] | None = None
) -> None:
    """실행 services의 소유권으로만 container 시작·재생성 범위를 판정한다."""
    config = load_targets_config() if config is None else config
    if current_host(config) not in container_hosts(container_id, config):
        raise DeploymentContractError(
            f"container {container_id} is not owned by the current host; mutation refused"
        )


def local_mutation_target(
    target: str, *, config: Mapping[str, Any] | None = None
) -> dict[str, Any]:
    """ensure의 services와 init을 같은 host-local 의존 폐포에서 유도한다."""
    config = load_targets_config() if config is None else config
    selected = current_host(config)
    name = _target_name_from_config(target, config)
    if not config["targets"][name].get("include"):
        _require_targets_on_host([name], config, selected)
    sequence = [
        owner for owner in _target_sequence_from_config(name, config, selected)
        if selected in target_hosts(owner, config)
    ]
    return _target_details(name, config, selected, sequence=sequence)


def r1_address(hosts: frozenset[str], selected: str, config: Mapping[str, Any]) -> str | None:
    """R1: `selected` 호스트에서 본 `hosts`의 주소 — 그 집합에 있으면(또는 집합이 비면) loopback, 아니면 집합의
    **단일** addr, 원격 호스트가 둘 이상이면 None(주소가 하나가 아니다)."""
    if selected in hosts or not hosts:
        return "127.0.0.1"
    if len(hosts) == 1:
        return _host_specs(config)[next(iter(hosts))]["addr"]
    return None


def _managed_containers(
    *, config: Mapping[str, Any] | None = None, selected: str | None = None,
) -> dict[str, dict[str, Any]]:
    config = load_targets_config() if config is None else config
    selected = current_host(config) if selected is None else selected
    result = {}
    for name, spec in config["containers"].items():
        connection = spec["connection"]
        # 원격 소유 호스트가 둘 이상이면 주소가 하나가 아니다 — 이름순 첫 호스트로 조용히 풀지 않는다
        # (#477 리뷰 6번). 설정 전체를 거부하지도 않는다: 그 connection만 `{host}` 그대로(미해석) 남긴다.
        host = r1_address(container_hosts(name, config), selected, config)
        rendered = connection.replace("{host}", host) if isinstance(connection, str) and host is not None else connection
        result[name] = {**spec, "connection": rendered}
    return result


def _require_list_field(
    spec: dict[str, Any], field: str, *, target_id: str, label: str
) -> list[Any]:
    """`field`가 리스트가 아니라 스칼라(예: 대괄호를 빼먹은 `depends_on: geo`)면
    글자 단위로 순회돼 `unknown target 'g'`처럼 원인을 짐작할 수 없는 메시지가
    나간다 — 리스트 여부를 먼저 검사해 그 자리에서 바로 지목한다."""

    value = spec.get(field)
    if value is None:
        return []
    if not isinstance(value, list):
        raise TargetsConfigError(
            f"{label} targets.{target_id}.{field}: must be a list, got "
            f"{type(value).__name__}"
        )
    return value


#: `(compose service, container_path, read_only) -> compose 문서에 적힌 host source`
ComposeBindAllowlist = Mapping[tuple[str, str, bool], str]

_BIND_FIELDS: Final = ("container_path", "read_only", "source")


def _validate_compose_binds(config: dict[str, Any], *, label: str) -> None:
    """`compose_binds` 절의 **구조**를 검증한다 (GM-17 본작업 A).

    이 절은 보안 경계다 — 여기 없는 bind는 candidate 검증이 거부한다. 그래서
    형태가 어긋난 항목을 조용히 건너뛰면 **경계에 구멍이 뚫리는 게 아니라 그 반대로,
    있어야 할 항목이 사라져 정상 배포가 거부된다.** 어느 쪽이든 조용하면 안 되므로
    fail-close한다.

    **여기서 값의 정책은 보지 않는다.** 이관은 자리만 옮기는 일이고, 새 규칙을
    더하면 지금 유효한 항목이 거부될 수 있다(예: `rustfs-init`은 manager 설치 경로를
    container target으로 쓴다 — "manager 경로 금지" 같은 규칙을 순진하게 넣으면
    그것이 깨진다). 정책 강화는 별도 작업으로 남긴다.
    """

    # **절이 통째로 없는 것을 통과시키지 않는다**(GM-17 A 적대 리뷰 H-2).
    # 종전에는 `if raw is None: return`이었는데, 그러면 `compose_bind:`(단수) 같은
    # 오타 하나로 `ktdctl targets validate`는 OK를 찍고 그 뒤 **모든 배포가**
    # `bind is not in the canonical baseline`으로 죽는다 — 이 함수 자신의 docstring이
    # 금지한 바로 그 모양이고, 절 전체가 사라지는 가장 큰 경우에만 규칙이 빠져 있었다.
    if "compose_binds" not in config:
        raise TargetsConfigError(
            f"{label}: compose_binds 절이 없다 — 이 절이 없으면 모든 operator bind가 "
            "baseline 밖이 되어 배포가 전부 거부된다. 절 이름 오타를 의심하라"
        )
    raw = config.get("compose_binds")
    if not isinstance(raw, dict) or not raw:
        raise TargetsConfigError(
            f"{label} compose_binds: must be a non-empty mapping"
        )
    seen: set[tuple[str, str, bool]] = set()
    for service, entries in raw.items():
        if not isinstance(service, str) or not service.strip():
            raise TargetsConfigError(f"{label} compose_binds: service name must be a string")
        if service != service.strip():
            # `"rustfs "`는 validate를 통과하고 배포에서 baseline 밖으로 죽는다 —
            # 그때 나오는 메시지는 bind를 가리키는데 실제 원인은 공백이다.
            raise TargetsConfigError(
                f"{label} compose_binds: service name has surrounding whitespace: {service!r}"
            )
        if not isinstance(entries, list) or not entries:
            raise TargetsConfigError(
                f"{label} compose_binds.{service}: must be a non-empty list"
            )
        for index, entry in enumerate(entries):
            where = f"{label} compose_binds.{service}[{index}]"
            if not isinstance(entry, dict):
                raise TargetsConfigError(f"{where}: must be a mapping")
            unknown = sorted(set(entry) - set(_BIND_FIELDS))
            if unknown:
                # 오타 난 키를 조용히 무시하면 그 항목이 의도와 다른 bind가 된다.
                raise TargetsConfigError(f"{where}: unknown fields {unknown}")
            missing = [field for field in _BIND_FIELDS if field not in entry]
            if missing:
                raise TargetsConfigError(f"{where}: missing fields {missing}")
            container_path = entry["container_path"]
            if not isinstance(container_path, str) or not container_path.startswith("/"):
                raise TargetsConfigError(
                    f"{where}.container_path: must be an absolute path"
                )
            if container_path != posixpath.normpath(container_path):
                # `/a/../b`·`/a//b`·후행 슬래시는 서로 다른 allowlist 키가 되는데
                # 조회는 `mount.target`과 문자열 그대로 비교한다. 방향은 fail-close라
                # 사고는 아니지만, 경계 파일에 "읽을 때와 인가할 때가 다른 경로"가
                # 남는다.
                raise TargetsConfigError(
                    f"{where}.container_path: must be normalized "
                    f"({container_path!r} -> {posixpath.normpath(container_path)!r})"
                )
            read_only = entry["read_only"]
            if not isinstance(read_only, bool):
                # YAML의 `read_only: "false"`는 참인 문자열이다 — 읽기 전용이어야 할
                # bind가 쓰기 가능으로 등재되는 조용한 경로다.
                raise TargetsConfigError(f"{where}.read_only: must be a boolean")
            source = entry["source"]
            if not isinstance(source, str) or not source.strip():
                raise TargetsConfigError(f"{where}.source: must be a non-empty string")
            key = (service, container_path, read_only)
            if key in seen:
                raise TargetsConfigError(
                    f"{where}: duplicate bind key {key!r} — 뒤엣것이 조용히 이긴다"
                )
            seen.add(key)


def load_compose_bind_allowlist() -> ComposeBindAllowlist:
    """production compose candidate가 허용하는 host bind의 정본.

    종전에는 `c6c_deployment._CANDIDATE_ALLOWED_OPERATOR_BINDS` 상수였다 —
    새 bind 하나에 backend 수정 + trusted release 재설치가 필요했고, 그것이 GM-17이
    지목한 범용성의 실질 병목이었다. 자리를 설정으로 옮기고 코드에는 검증 규칙만
    남긴다. 이 문서의 신뢰는 `get_targets_config_path`/`_read_targets_bytes`가
    받친다(trusted 설치본에서 env redirect 거부 + root 소유·비쓰기 강제).
    """

    config = load_targets_config()
    raw = config.get("compose_binds") or {}
    allowlist: dict[tuple[str, str, bool], str] = {}
    for service, entries in raw.items():
        for entry in entries:
            allowlist[(service, entry["container_path"], entry["read_only"])] = entry[
                "source"
            ]
    # 캐시하지 않지만 호출자끼리 같은 객체를 공유하는 실수를 애초에 막는다 —
    # 보안 경계를 한 줄로 오염시킬 수 있는 가변 dict를 돌려줄 이유가 없다.
    return MappingProxyType(allowlist)


def _validate_targets_config(config: dict[str, Any], *, label: str) -> None:
    """GM-11: 오타 하나가 raw KeyError로 죽거나 조용히 무시되지 않게 fail-close한다.

    `containers`가 depends_on 폐포에서 기계적으로 유도 가능하다는 원래 개선안의
    전제는 틀렸다 — 모니터링 target(gra/cadv/prom)이 앱 target의 `depends_on`
    폐포에 들어가지만 실제 `containers` 목록에는 없다(기동 순서 선형화일 뿐
    논리적 의존이 아니기 때문). 그래서 여기서는 유도를 시도하지 않고, 이미 적힌
    `containers`/`depends_on`/`include`/`aliases`가 서로 참조 무결성을 지키는지만
    검증한다.
    """

    containers = config["containers"]
    targets = config["targets"]
    _host_specs(config)
    public_envs = config.get("observed_public_url_envs", {})
    if not isinstance(public_envs, dict):
        raise TargetsConfigError(f"{label} observed_public_url_envs: must be a mapping")
    for name, env_key in public_envs.items():
        if (not isinstance(name, str) or not name
                or not isinstance(env_key, str) or not env_key.startswith("KTDM_PROD_URL_")
                or not _ENV_NAME.fullmatch(env_key)):
            raise TargetsConfigError(f"{label} observed_public_url_envs: invalid container or public URL env")

    for container_id, spec in containers.items():
        if not isinstance(spec, dict):
            raise TargetsConfigError(f"{label} containers.{container_id}: must be a mapping")
        for field in _REQUIRED_CONTAINER_FIELDS:
            if field not in spec:
                raise TargetsConfigError(
                    f"{label} containers.{container_id}: missing required field '{field}'"
                )
        public_path = spec.get("prod_url_path")
        if public_path is not None and (
            not isinstance(public_path, str) or not public_path.startswith("/") or public_path.startswith("//")
        ):
            raise TargetsConfigError(f"{label} containers.{container_id}.prod_url_path: must be an absolute path")
        metrics_path = spec.get("metrics_path")
        if "metrics_enabled" in spec and (type(spec["metrics_enabled"]) is not bool or metrics_path is None):
            raise TargetsConfigError(
                f"{label} containers.{container_id}.metrics_enabled: must be a boolean next to metrics_path"
            )
        metrics_port = spec.get("metrics_port")
        if metrics_port is not None and (
            type(metrics_port) is not int or not 0 < metrics_port < 65536 or metrics_path is None
        ):
            raise TargetsConfigError(
                f"{label} containers.{container_id}.metrics_port: must be a port number next to metrics_path"
            )
        if metrics_path is not None and (
            not isinstance(metrics_path, str)
            or not metrics_path.startswith("/")
            or (metrics_port is None and HOST_URL.fullmatch(str(spec.get("connection"))) is None)
        ):
            # 수집 대상은 `scheme://{host}:<port>` connection의 그 포트다(Prometheus 타깃 파생, T-MGR-04). metrics가
            # 다른 포트에서 나오면(gRPC code-server의 prometheus_client 서버 등) `metrics_port`로 준다(T-MGR-04r).
            raise TargetsConfigError(
                f"{label} containers.{container_id}.metrics_path: must start with / on a "
                "scheme://{host}:<port> connection (or give metrics_port)"
            )
        # 중앙 Prometheus가 외부 소유 rule 파일을 평가할 때(`config/prometheus/rules/`) 그 rule이 고른 job 이름과
        # bearer 인증(weather API `/metrics`) — `services/prometheus_targets.py`가 job으로 옮긴다.
        for extra in ("metrics_job", "metrics_bearer_secret"):
            value = spec.get(extra)
            if value is not None and (
                not isinstance(value, str) or _METRICS_NAME.fullmatch(value) is None or metrics_path is None
            ):
                raise TargetsConfigError(
                    f"{label} containers.{container_id}.{extra}: must be a lowercase name next to metrics_path"
                )
        # 수집 주기(전역 15초와 다를 때만). 수집마다 DB를 읽는 `/metrics`(weather API)는 그 서비스 자신의 주기를 따른다.
        interval = spec.get("metrics_interval")
        if interval is not None and (
            not isinstance(interval, str) or _METRICS_INTERVAL.fullmatch(interval) is None or metrics_path is None
        ):
            raise TargetsConfigError(
                f"{label} containers.{container_id}.metrics_interval: must be like 30s or 1m next to metrics_path"
            )
        for field in ("health_path", "ready_path"):
            path = spec.get(field)
            if path is not None and (
                not isinstance(path, str) or not re.fullmatch(r"/[A-Za-z0-9._~/-]*", path)
                or path.startswith("//") or not re.match(r"https?://", str(spec["connection"]))
            ):
                raise TargetsConfigError(
                    f"{label} containers.{container_id}.{field}: must be an absolute path next to an http connection"
                )
        # 준비 상태는 connection의 포트를 loopback으로 부른다. 포트가 없으면 수집 전체가 실패한다.
        ready_port = re.match(r"https?://[^/\s,;]+:([0-9]{1,5})(?:[/\s,;]|$)", str(spec.get("connection")))
        if spec.get("ready_path") and not (ready_port and 0 < int(ready_port[1]) < 65536):
            raise TargetsConfigError(f"{label} containers.{container_id}.ready_path: connection must name a port")
        health_port = spec.get("health_port")
        if health_port is not None and (
            type(health_port) is not int or not 0 < health_port < 65536 or spec.get("health_path") is None
        ):
            raise TargetsConfigError(
                f"{label} containers.{container_id}.health_port: must be a port number next to health_path"
            )

    seen_aliases: dict[str, str] = {}
    for target_id, spec in targets.items():
        if not isinstance(spec, dict):
            raise TargetsConfigError(f"{label} targets.{target_id}: must be a mapping")
        target_hosts(target_id, config)

        for dep in _require_list_field(spec, "depends_on", target_id=target_id, label=label):
            if dep not in targets:
                raise TargetsConfigError(
                    f"{label} targets.{target_id}.depends_on: unknown target '{dep}'"
                )
        for included in _require_list_field(spec, "include", target_id=target_id, label=label):
            if included not in targets:
                raise TargetsConfigError(
                    f"{label} targets.{target_id}.include: unknown target '{included}'"
                )
        for container_id in _require_list_field(
            spec, "containers", target_id=target_id, label=label
        ):
            if container_id not in containers:
                raise TargetsConfigError(
                    f"{label} targets.{target_id}.containers: unknown container '{container_id}'"
                )

        _validate_external_project(spec, target_id=target_id, label=label)
        _validate_dagster_field(spec, target_id=target_id, label=label)
        _validate_consumer_origin_field(spec, target_id=target_id, label=label)
        # 공용 운영 콘솔 블록(ADR-73). 모듈이 registry를 import하므로 여기서 늦게 부른다.
        from kor_travel_docker_manager.services.ops_console import validate_ops_console_field

        validate_ops_console_field(config, target_id, label=label)

        aliases = _require_list_field(spec, "aliases", target_id=target_id, label=label)
        for alias in [target_id, *aliases]:
            normalized = str(alias).strip().lower()
            owner = seen_aliases.get(normalized)
            if owner is not None and owner != target_id:
                raise TargetsConfigError(
                    f"{label} targets.{target_id}.aliases: alias '{alias}' already used "
                    f"by target '{owner}'"
                )
            seen_aliases[normalized] = target_id

    for name in config["dependency_order"]:
        if name not in targets:
            raise TargetsConfigError(f"{label} dependency_order: unknown target '{name}'")

    # 다른 target의 `consumer_origin` 포트까지 읽으므로 모든 target의 형태를 확인한 뒤에 본다.
    from kor_travel_docker_manager.services.admin_access import validate_admin_access_field

    for target_id in targets:
        validate_admin_access_field(config, target_id, label=label)

    _validate_external_wiring(config, label=label)

    # `ktdctl targets validate`가 bind 절도 함께 본다 — 배포 도중이 아니라 그 전에
    # 형태 오류를 잡는 것이 이 명령의 존재 이유다.
    _validate_compose_binds(config, label=label)


#: 준비했지만 꺼 둔 등록(`config/docker-targets.yml`의 이 절 주석). 로더는 이 절을 합치지도 검증하지도 않는다 — 꺼 둔
#: 앱의 오타 하나가 운영 중인 다른 앱의 모든 명령을 멈추면 안 된다. 검증은 CI(`test_disabled_registrations.py`)가 한다.
DISABLED_REGISTRATIONS: Final = "disabled_registrations"
_REGISTRATION_MAPPINGS: Final = (
    "observed_public_url_envs", "containers", "targets", "service_releases", "dagster_compute_log_retention",
)
_REGISTRATION_LISTS: Final = ("dependency_order",)
#: targets 문서가 아니라 `config/dagster-shared/dagster.yaml`로 가는 키.
REGISTRATION_DAGSTER_LIMITS: Final = "dagster_tag_concurrency_limits"


def with_registrations(config: Mapping[str, Any], *names: str) -> dict[str, Any]:
    """꺼 둔 등록을 켠 문서를 만들어 검증한다(원본은 바꾸지 않는다). 켜기 전에 결과를 미리 보는 용도다.

    반환 문서의 `disabled_registrations`에는 고르지 않은 등록만 남는다.
    """
    merged = deepcopy(dict(config))
    disabled = merged.get(DISABLED_REGISTRATIONS) or {}
    for name in names:
        block = disabled.pop(name, None)
        if not isinstance(block, dict):
            raise TargetsConfigError(f"{DISABLED_REGISTRATIONS}.{name}: no such disabled registration")
        unknown = sorted(set(block) - {*_REGISTRATION_MAPPINGS, *_REGISTRATION_LISTS, REGISTRATION_DAGSTER_LIMITS})
        if unknown:
            raise TargetsConfigError(f"{DISABLED_REGISTRATIONS}.{name}: unknown keys {unknown}")
        _dagster_host_overrides(block)
        for key in _REGISTRATION_MAPPINGS:
            entries = block.get(key, {})
            section = merged.setdefault(key, {})
            if not isinstance(entries, dict) or set(entries) & set(section):
                raise TargetsConfigError(f"{DISABLED_REGISTRATIONS}.{name}.{key}: must be a mapping of new names")
            section.update(entries)
        for key in _REGISTRATION_LISTS:
            entries = block.get(key, [])
            if not isinstance(entries, list) or set(entries) & set(merged[key]):
                raise TargetsConfigError(f"{DISABLED_REGISTRATIONS}.{name}.{key}: must be a list of new names")
            merged[key].extend(entries)
    _validate_targets_config(merged, label=" + ".join(("targets", *names)))
    return merged


def _targets() -> dict[str, dict[str, Any]]:
    return load_targets_config()["targets"]


def _dependency_order() -> list[str]:
    return list(load_targets_config()["dependency_order"])


def _dedupe(items: list[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for item in items:
        if item not in seen:
            seen.add(item)
            result.append(item)
    return result


def _build_aliases() -> dict[str, str]:
    aliases: dict[str, str] = {}
    for target, spec in _targets().items():
        for alias in [target, *spec.get("aliases", [])]:
            aliases[str(alias).strip().lower()] = target
    return aliases


class _LazyMapping(Mapping[str, Any]):
    """`loader`를 최초 실제 접근(구독/순회/`in`/`.items()` 등) 시점에만 호출하는
    지연 dict-like 객체.

    module import 시점에는 loader를 실행하지 않으므로, 이 객체를 그저 import만
    하고 실제로 사용하지 않는 경로(예: `ktdctl --help`가 registry.py를 참조하는
    다른 모듈을 거쳐 import될 때)는 설정 파일이 깨져 있어도 import 자체는 깨지지
    않는다. `loader`가 내부적으로 참조하는 `load_targets_config()`가 이미
    `@lru_cache`이므로 최초 접근 이후 재계산 비용은 없다.
    """

    def __init__(self, loader: Callable[[], dict[str, Any]]) -> None:
        self._loader = loader

    def _resolve(self) -> dict[str, Any]:
        return self._loader()

    def __getitem__(self, key: str) -> Any:
        return self._resolve()[key]

    def __iter__(self) -> Iterator[str]:
        return iter(self._resolve())

    def __len__(self) -> int:
        return len(self._resolve())

    def items(self) -> ItemsView[str, Any]:
        # 집합 순회당 한 snapshot만 만든다. host/env를 장기 캐시하지 않는다.
        return self._resolve().items()

    def values(self) -> ValuesView[Any]:
        return self._resolve().values()

    def __repr__(self) -> str:
        return repr(self._resolve())


# `docker-targets.yml`을 읽다 날 수 있는 오류 전체. `TargetsConfigError`만 잡으면
# **손편집 시 가장 흔한 실수**가 전부 raw traceback으로 샌다 — 중복 키는
# `yaml.constructor.ConstructorError`(→`yaml.YAMLError`), 들여쓰기 오류는
# `yaml.scanner.ScannerError`, 파일 부재·권한은 `OSError`이고 셋 다 `ValueError`가
# 아니다(적대 리뷰 2인 실측: 각각 52·61·26줄 traceback).
TARGETS_CONFIG_ERRORS: Final = (TargetsConfigError, OSError, yaml.YAMLError)


MANAGED_CONTAINERS: Mapping[str, dict[str, Any]] = _LazyMapping(_managed_containers)
MANAGED_TARGETS: Mapping[str, dict[str, Any]] = _LazyMapping(_targets)
TARGET_ALIASES: Mapping[str, str] = _LazyMapping(_build_aliases)


def resolve_target_name(target: str | None) -> str:
    normalized = (target or "all").strip().lower()
    if normalized in TARGET_ALIASES:
        return TARGET_ALIASES[normalized]
    raise ValueError(f"unknown target: {target}")


def _target_name_from_config(target: str | None, config: Mapping[str, Any]) -> str:
    normalized = (target or "all").strip().lower()
    for name, spec in config["targets"].items():
        if normalized == str(name).strip().lower() or any(normalized == str(alias).strip().lower() for alias in spec.get("aliases", [])):
            return name
    raise ValueError(f"unknown target: {target}")


def _target_sequence_from_config(
    target_name: str, config: Mapping[str, Any], selected: str | None
) -> list[str]:
    """한 조회의 설정·자기 호스트를 재사용한다. 재귀/항목마다 ip subprocess를 만들지 않는다."""
    targets = config["targets"]
    spec = targets[target_name]
    if spec.get("include"):
        included = _dedupe([
            name
            for child in spec["include"]
            for name in _target_sequence_from_config(child, config, selected)
        ])
        return [name for name in included if selected in target_hosts(name, config)]
    closure: set[str] = set()
    stack = [target_name]
    while stack:
        name = stack.pop()
        if name in closure:
            continue
        closure.add(name)
        stack.extend(targets[name].get("depends_on", []))
    order = config["dependency_order"]
    return sorted(closure, key=lambda name: order.index(name) if name in order else len(order))


def _config_and_sequence(target: str | None) -> tuple[dict[str, Any], list[str]]:
    config = load_targets_config()
    name = _target_name_from_config(target, config)
    selected = current_host(config) if config["targets"][name].get("include") else None
    return config, _target_sequence_from_config(name, config, selected)


def target_sequence_for_target(target: str | None) -> list[str]:
    return _config_and_sequence(target)[1]


def _target_details(
    name: str, config: Mapping[str, Any], selected: str | None,
    *, sequence: list[str] | None = None,
) -> dict[str, Any]:
    targets = config["targets"]
    spec = targets[name]
    if sequence is None:
        sequence = _target_sequence_from_config(name, config, selected)
    return {
        "id": name,
        **spec,
        "host": spec.get("host", default_host(config)),  # v1 fixture만 생략한다(호스트 차원 없음)
        "resolved_sequence": sequence,
        "resolved_services": _dedupe([
            service for owner in sequence for service in targets[owner].get("services", [])
        ]),
        "resolved_runtime_services": _dedupe([
            service for owner in sequence for service in targets[owner].get("runtime_services", [])
        ]),
        "resolved_init_steps": [
            {"target": owner, **step}
            for owner in sequence for step in targets[owner].get("init_steps", [])
        ],
    }


def get_target(target: str | None) -> dict[str, Any]:
    config = load_targets_config()
    name = _target_name_from_config(target, config)
    selected = current_host(config) if config["targets"][name].get("include") else None
    return _target_details(name, config, selected)


def list_targets() -> list[dict[str, Any]]:
    config = load_targets_config()
    selected = current_host(config)
    targets = config["targets"]
    ordered_ids = _dedupe([*config["dependency_order"], *targets])
    return [_target_details(name, config, selected) for name in ordered_ids if name in targets]


def services_for_target(target: str | None) -> list[str]:
    config, sequence = _config_and_sequence(target)
    return _dedupe([
        service for owner in sequence for service in config["targets"][owner].get("services", [])
    ])


#: 컨테이너 절이 쓸 수 있는 필드. target 절과 **같은 등급으로** 닫는다 — 오타 한
#: 글자가 조용히 무시되면 그 컨테이너는 Manager 소유로 취급된다.
#: target 절이 쓸 수 있는 필드. 첫 판은 이 집합이 **없는데도** 주석이 "target 절에는
#: unknown-field 검사가 있다"고 적었다 — 비대칭이 없어진 것이 아니라 방향이 뒤집혔고,
#: `dependz_on` 오타 한 글자가 조용히 의존을 지웠다(적대 리뷰 2026-09-18 E-F8).
_ALLOWED_TARGET_FIELDS: Final = frozenset(
    {
        # 관리 화면 포트의 접속 제한 — `services/admin_access.py`가 내용을 검사한다.
        "admin_access",
        "aliases",
        "consumer_origin",
        "retired_consumer_ports",
        "containers",
        "dagster",
        "depends_on",
        "description",
        "display_name",
        "excluded_from_all",
        "external_project",
        "host",
        "include",
        "init_steps",
        # 공용 운영 콘솔(ADR-73) — `services/ops_console.py`가 내용을 검사한다.
        "ops_console",
        "port_band",
        "runtime_services",
        "services",
        "ui_candidate",
        "core_candidate",
    }
)

_ALLOWED_CONTAINER_FIELDS: Final = frozenset(
    {
        "name",
        "compose_service",
        "role",
        "display_name",
        "connection",
        "prod_url_env",
        "prod_url_path",
        "expected_ports",
        "external_project",
        # 다른 서버의 Manager가 HTTP로 볼 상태 주소(`services/remote_status.py`). 없으면 `connection`을 그대로 부른다.
        "health_path",
        # 요청을 받을 준비가 됐는지(DB 연결 등) 답하는 주소. 앱이 도는 서버의 Manager가 수집할 때마다 부르고, 다른 서버의
        # Manager는 `health_path` 대신 이것을 본다. 결과는 화면과 지표에만 쓴다. 컨테이너를 멈추거나 다시 띄우지 않는다.
        "ready_path",
        # 그 주소를 `connection`과 다른 포트(앱의 gateway)로 열 때만 적는다.
        "health_port",
        "metrics_enabled",
        "metrics_path",
        "metrics_port",
        "metrics_job",
        "metrics_bearer_secret",
        "metrics_interval",
    }
)



def transport_core_candidate_for_target(target: str, config: Mapping[str, Any]) -> tuple[str, Path]:
    """Transport 골격 앱(transport·forest)의 기존 core와 기존 project flock만 허용한다."""
    spec = config.get("targets", {}).get(target, {})
    choice = spec.get("core_candidate")
    if (target not in CORE_CANDIDATE_PROFILES or not isinstance(choice, Mapping)
            or set(choice) != {"group", "project_lease", "release_env"} or choice["group"] != "core"
            or choice["release_env"] != "RELEASE_SHA"):
        raise TargetsConfigError("Transport 골격 앱의 명시한 core 후보만 지원합니다")
    path = choice["project_lease"]
    if (not isinstance(path, str) or not path.startswith("/")
            or posixpath.normpath(path) != path or path.endswith("/")):
        raise TargetsConfigError("기존 project lease 절대 경로가 필요합니다")
    return choice["group"], Path(path)


def weather_core_candidate_for_target(target: str, config: Mapping[str, Any]) -> tuple[str, Path]:
    """Weather 기존 main의 API/CS/UI/migrate와 단일 lease만 허용한다."""
    choice = config.get("targets", {}).get(target, {}).get("core_candidate")
    if (target != "weather" or not isinstance(choice, Mapping)
            or set(choice) != {"group", "project_lease", "release_env"}
            or choice["group"] != "main"
            or choice["release_env"] != "KOR_TRAVEL_WEATHER_GIT_COMMIT"
            or choice["project_lease"] != "/var/lib/kor-travel-docker-manager/weather-core-deploy.lock"):
        raise TargetsConfigError("Weather main의 명시한 core 후보만 지원합니다")
    group = config.get("service_releases", {}).get("weather", {}).get("groups", {}).get("main", {})
    if (set(group.get("runtime_services", [])) != {
            "kor-travel-weather-api", "kor-travel-weather-dagster-code-server", "kor-travel-weather-web"}
            or group.get("oneshot_services") != ["kor-travel-weather-migrate"]):
        raise TargetsConfigError("Weather API/CS/UI와 migrate 역할이 다릅니다")
    return "main", Path(choice["project_lease"])


def geo_core_candidate_for_target(target: str, config: Mapping[str, Any]) -> tuple[str, Path]:
    """Geo의 기존 main 중 API/CS만 선택하며 UI는 보존한다."""
    choice = config.get("targets", {}).get(target, {}).get("core_candidate")
    if (target != "geo" or choice != {
            "group": "main",
            "project_lease": "/var/lib/kor-travel-docker-manager/geo-core-deploy.lock"}):
        raise TargetsConfigError("Geo API/CS의 명시한 core 후보만 지원합니다")
    group = config.get("service_releases", {}).get("geo", {}).get("groups", {}).get("main", {})
    if (set(group.get("runtime_services", [])) != {
            "kor-travel-geo-api", "geo-dagster-code-server", "kor-travel-geo-ui"}
            or group.get("oneshot_services")):
        raise TargetsConfigError("Geo main의 기존 API/CS/UI 역할이 다릅니다")
    return "main", Path(choice["project_lease"])


def pinvi_core_candidate_for_target(target: str, config: Mapping[str, Any]) -> tuple[str, Path]:
    """Pinvi API/CS만 선택하고 기존 ui와 같은 Compose 좌표를 사용한다."""
    choice = config.get("targets", {}).get(target, {}).get("core_candidate")
    if (target != "pinvi" or choice != {
            "group": "core",
            "project_lease": "/var/lib/kor-travel-docker-manager/pinvi-core-deploy.lock"}):
        raise TargetsConfigError("Pinvi API/CS의 명시한 core 후보만 지원합니다")
    groups = config.get("service_releases", {}).get("pinvi", {}).get("groups", {})
    ui, group = groups.get("ui", {}), groups.get("core", {})
    if (set(groups) != {"ui", "core"}
            or set(group.get("runtime_services", [])) != {"pinvi-api", "pinvi-dagster-code-server"}
            or group.get("oneshot_services") or ui.get("runtime_services") != ["pinvi-web"]
            or ui.get("oneshot_services")
            or any(group.get(k) != ui.get(k) for k in
                   ("project", "working_dir", "config_files", "env_file"))):
        raise TargetsConfigError("Pinvi core와 ui의 역할·Compose 좌표가 다릅니다")
    return "core", Path(choice["project_lease"])


def _component_ui_selections(target: str, config: Mapping[str, Any]) -> dict[str, dict[str, str | None]]:
    """기본 UI는 target 역할에서, 추가 UI는 기존 release 소유 runtime에서 유도한다.

    `role`이 없으면(forest — core 묶음에 웹이 없다) 기본 UI가 없고 `components`가 필수다. 이때 component를
    고르지 않은 선택은 거부한다.
    """
    spec = config.get("targets", {}).get(target, {})
    choice = spec.get("ui_candidate")
    where = f"targets.{target}.ui_candidate"
    if (not isinstance(choice, Mapping) or "source_url" not in choice
            or not {"role", "components"} & set(choice)
            or set(choice) - {"role", "source_url", "components"}):
        raise TargetsConfigError(f"{where}: role/source_url 선언이 필요합니다")
    has_default = "role" in choice
    role, source_url = choice.get("role"), choice["source_url"]
    ui_name = r"(?:^|-)(?:ui|web|frontend)$"
    if has_default and (not isinstance(role, str) or not re.search(ui_name, role)):
        raise TargetsConfigError(f"{where}: UI 역할만 선택할 수 있습니다")
    if not isinstance(source_url, str):
        raise TargetsConfigError(f"{where}: canonical source URL이 필요합니다")
    try:
        parsed = urlsplit(source_url)
    except ValueError as exc:
        raise TargetsConfigError(f"{where}: canonical source URL이 올바르지 않습니다") from exc
    if (parsed.scheme != "https" or parsed.netloc != "github.com" or parsed.query or parsed.fragment
            or not re.fullmatch(r"/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+[.]git", parsed.path)):
        raise TargetsConfigError(f"{where}: canonical source URL이 올바르지 않습니다")
    selections: dict[str, dict[str, str | None]] = {}
    if has_default:
        registered = spec.get("containers", [])
        if not isinstance(registered, list):
            raise TargetsConfigError(f"{where}: target 컨테이너 등록이 올바르지 않습니다")
        matches = [config.get("containers", {}).get(name, {}) for name in registered]
        matches = [item.get("compose_service") for item in matches if item.get("role") == role]
        if len(matches) != 1 or not isinstance(matches[0], str) or not matches[0]:
            raise TargetsConfigError(f"{where}: 소유 target의 단일 UI Compose 서비스가 필요합니다")
        selections[""] = {"runtime": matches[0], "source_url": source_url, "release_env": None}
    if "components" in choice:
        extras = choice["components"]
        groups = config.get("service_releases", {}).get(target, {}).get("groups", {})
        if not isinstance(extras, Mapping) or not extras or not isinstance(groups, Mapping):
            raise TargetsConfigError(f"{where}: 추가 UI component 선언이 올바르지 않습니다")
        if any(not isinstance(group, Mapping)
               or not isinstance(group.get("runtime_services"), list)
               or not isinstance(group.get("oneshot_services"), list) for group in groups.values()):
            raise TargetsConfigError(f"{where}: release runtime/one-shot 선언이 올바르지 않습니다")
        selected = {item["runtime"] for item in selections.values()}
        for name, extra in extras.items():
            if (not isinstance(name, str) or not re.fullmatch(r"[a-z][a-z0-9-]*", name)
                    or not isinstance(extra, Mapping) or "runtime" not in extra
                    or set(extra) - {"runtime", "release_env"}):
                raise TargetsConfigError(f"{where}: 추가 UI component 이름/필드가 올바르지 않습니다")
            runtime = extra["runtime"]
            if (not isinstance(runtime, str) or not re.search(ui_name, runtime)
                    or runtime in selected):
                raise TargetsConfigError(f"{where}: 중복 없는 UI runtime만 선택할 수 있습니다")
            owners = [group for group in groups.values()
                      if isinstance(group, Mapping)
                      and isinstance(group.get("runtime_services"), list)
                      and runtime in group["runtime_services"]]
            if (len(owners) != 1 or any(runtime in group.get("oneshot_services", [])
                                      for group in groups.values() if isinstance(group, Mapping))):
                raise TargetsConfigError(f"{where}: 추가 UI는 이 release의 단일 runtime이어야 합니다")
            release_env = extra.get("release_env")
            if release_env is not None and (
                    not isinstance(release_env, str)
                    or not re.fullmatch(r"(?:[A-Z][A-Z0-9_]*_)?RELEASE_SHA", release_env)):
                raise TargetsConfigError(f"{where}: release_env는 source revision 표식만 허용합니다")
            selections[name] = {"runtime": runtime, "source_url": source_url,
                                "release_env": release_env}
            selected.add(runtime)
    return selections


def _component_ui_choice(target: str, config: Mapping[str, Any],
                         component: str | None = None) -> dict[str, str | None]:
    selections = _component_ui_selections(target, config)
    where = f"targets.{target}.ui_candidate"
    if component is None and "" not in selections:
        raise TargetsConfigError(f"{where}: 기본 UI가 없습니다. component를 고르세요: {sorted(selections)}")
    if component is not None and (not isinstance(component, str) or component not in selections
                                  or not component):
        raise TargetsConfigError(f"{where}: 등록되지 않은 UI component입니다")
    return selections["" if component is None else component]


def component_ui_candidate_for_target(target: str, config: Mapping[str, Any], *,
                                      component: str | None = None) -> tuple[str, str]:
    """등록 UI와 canonical source를 반환한다. CLI가 임의 runtime을 지정하지 못한다."""
    selected = _component_ui_choice(target, config, component)
    return selected["runtime"], selected["source_url"]


def component_ui_release_environment_for_target(target: str, config: Mapping[str, Any], *,
                                                component: str | None = None) -> str | None:
    """명시한 source revision 환경 키만 반환하며 실제 환경값은 저장하지 않는다."""
    return _component_ui_choice(target, config, component)["release_env"]


def _validate_external_wiring(config: dict[str, Any], *, label: str) -> None:
    """선언들 **사이의** 무결성. 개별 절의 형태는 `_validate_external_project`가 본다.

    이 검사들은 한때 `test_registry_targets_config.py`의 assert였다. 그 자리에서는
    저장소의 `config/docker-targets.yml`만 봤으므로 설치본이나 env로 지정된 설정에는
    아무 효력이 없었고 `ktdctl targets validate`도 잡지 못했다(적대 리뷰 2026-09-18
    H-1). 검증기 안이 원래 자리다.
    """

    containers = config["containers"]
    targets = config["targets"]

    # H-3: project 이름 하나에 좌표 하나. `service_groups_for_target`의 묶음 키는
    # 좌표 전체지만 `external_project_for_container`는 이름으로 첫 매치를 고른다 —
    # 둘이 갈리면 컨테이너가 어느 좌표에 속하는지가 **파일 순서**로 정해진다.
    coordinates: dict[str, tuple[str, str, tuple[str, ...]]] = {}
    owning_target: dict[str, str] = {}
    for target_id, spec in targets.items():
        external = spec.get("external_project")
        if not external:
            continue
        coordinate = (
            str(external["project"]),
            str(external["working_dir"]),
            tuple(str(name) for name in external["config_files"]),
        )
        project = coordinate[0]
        previous = coordinates.get(project)
        if previous is not None and previous != coordinate:
            raise TargetsConfigError(
                f"{label} targets.{target_id}.external_project: project "
                f"'{project}' is already declared by target "
                f"'{owning_target[project]}' with different coordinates "
                "(working_dir/config_files must match for the same project)"
            )
        coordinates[project] = coordinate
        owning_target.setdefault(project, target_id)

    # H-1: 컨테이너 절도 같은 등급으로 본다.
    for container_id, spec in containers.items():
        unknown = sorted(set(spec) - _ALLOWED_CONTAINER_FIELDS)
        if unknown:
            # 오타가 조용히 무시되면 그 컨테이너는 **Manager 소유**로 취급되고, C-3의
            # 세 증상이 그대로 복원된다(적대 리뷰 2026-09-18 B-F2).
            #
            # 정정: 첫 판 주석은 "target 절에는 이 검사가 있는데 컨테이너 절에는
            # 없었다"고 적었는데 **거짓이었다** — 둘 다 없었다(리뷰 E-F8). 지금은
            # 위쪽에 `_ALLOWED_TARGET_FIELDS`로 둘 다 있다.
            raise TargetsConfigError(
                f"{label} containers.{container_id}: unknown fields {unknown}"
            )
        if "external_project" not in spec:
            continue
        where = f"{label} containers.{container_id}.external_project"
        project = spec["external_project"]
        if not isinstance(project, str) or not project.strip() or project != project.strip():
            raise TargetsConfigError(
                f"{where}: must be a non-empty string without surrounding whitespace"
            )
        if project not in coordinates:
            # 오타는 `external_project_for_container`에서 조용히 `None`이 되고,
            # 그러면 그 컨테이너는 Manager 소속으로 취급된다 — 남의 컨테이너
            # 자리에 Manager 설정이 뜨고, 편집이 Manager compose로 간다.
            raise TargetsConfigError(
                f"{where}: no target declares project '{project}' "
                f"(declared projects: {sorted(coordinates)})"
            )

    # H-1(계속) + H-2: target이 자기 것이라 적은 컨테이너와 소속이 맞는가, 그리고
    # 그 컨테이너의 `compose_service`가 target의 `services`에 실재하는가.
    for target_id, spec in targets.items():
        unknown = sorted(set(spec) - _ALLOWED_TARGET_FIELDS)
        if unknown:
            raise TargetsConfigError(
                f"{label} targets.{target_id}: unknown fields {unknown}"
            )
        if "core_candidate" in spec:
            if target_id == "weather":
                weather_core_candidate_for_target(target_id, config)
            elif target_id == "geo":
                geo_core_candidate_for_target(target_id, config)
            elif target_id == "pinvi":
                pinvi_core_candidate_for_target(target_id, config)
            else:
                transport_core_candidate_for_target(target_id, config)
        if "ui_candidate" in spec:
            _component_ui_selections(target_id, config)
        excluded = spec.get("excluded_from_all")
        if excluded is not None and not isinstance(excluded, bool):
            # `"no"`처럼 **의미가 정반대인** YAML 값이 진리값으로는 참이다. 이 탈출구의
            # 존재 이유가 "빠뜨림"을 잡는 것인데, 그런 값을 통과시키면 그 실패를 그대로
            # 재도입한다(적대 리뷰 2026-09-18 E-F9).
            raise TargetsConfigError(
                f"{label} targets.{target_id}.excluded_from_all: must be a boolean"
            )
        external = spec.get("external_project")
        target_project = str(external["project"]) if external else None
        declared_services = set(spec.get("services") or [])
        for container_id in spec.get("containers") or []:
            container_spec = containers.get(container_id)
            if not isinstance(container_spec, dict):
                continue  # 참조 무결성은 호출자가 이미 본다
            container_project = container_spec.get("external_project") or None
            if container_project != target_project:  # noqa: SIM102 - 양방향
                raise TargetsConfigError(
                    f"{label} targets.{target_id}.containers: container "
                    f"'{container_id}' belongs to project "
                    f"{container_project!r} but the target declares "
                    f"{target_project!r}"
                )
            if target_project is None:
                continue
            # H-2: 외부 target의 `services`는 저장소 밖 compose를 열지 않고는 실재를
            # 확인할 수 없다. 대신 **선언끼리** 묶는다. 반대 방향은 강제하지 않는다 —
            # one-shot(migrate 등)은 `services`에만 있고 `containers:`에는 없는 것이
            # 이 저장소의 규칙이다.
            compose_service_name = str(container_spec["compose_service"])
            if compose_service_name not in declared_services:
                raise TargetsConfigError(
                    f"{label} targets.{target_id}.services: container "
                    f"'{container_id}' declares compose_service "
                    f"'{compose_service_name}' which the target does not list"
                )

    # M-4: Manager target이 외부 target에 의존하면 **Manager target의** 배포가
    # 막힌다(`ensure`가 의존 폐포를 보고 거부하고, 메시지는 Manager target을
    # 탓한다). 선언 시점에 막는 편이 훨씬 싸다.
    external_targets = {
        target_id for target_id, spec in targets.items() if spec.get("external_project")
    }
    for target_id, spec in targets.items():
        if target_id in external_targets:
            continue
        for field in ("depends_on", "include"):
            for referenced in spec.get(field) or []:
                if referenced in external_targets:
                    raise TargetsConfigError(
                        f"{label} targets.{target_id}.{field}: '{referenced}' is an "
                        "external compose project; a Manager target that reaches it "
                        "can no longer be deployed by `ensure`"
                    )

    # `all`이 무엇을 담는지 못박는다. 새 Manager target을 `dependency_order`에만
    # 넣고 `all.include`에서 빠뜨리면 `ensure all`이 조용히 그것을 건너뛴다 —
    # 지금 `dependency_order` 12개 대 `all.include` 9개의 차이가 정확히 외부 셋인
    # 것이 **우연이 아니라 규칙**임을 여기서 말한다.
    all_spec = targets.get("all")
    if isinstance(all_spec, dict):
        # 외부 target이 `all`에 들어가는 쪽은 위의 M-4 검사가 이미 막는다(`all`은
        # Manager target이므로 그 `include`가 외부를 가리키면 거기서 걸린다).
        # 여기서는 **빠뜨림**만 본다 — 같은 규칙을 두 번 쓰면 한쪽을 지워도 아무
        # 검사가 빨개지지 않는다.
        included = set(all_spec.get("include") or [])
        for name in config["dependency_order"]:
            if name in external_targets or name == "all":
                continue
            if targets[name].get("excluded_from_all") is True:
                # **의도를 말할 자리를 둔다.** 이 검사는 안전 규칙이 아니라 관례
                # 검사인데 `load_targets_config()` 안에서 도므로, 탈출구가 없으면
                # 의도적 제외 하나가 모든 CLI 명령과 라우트를 함께 죽인다(적대 리뷰
                # 2026-09-18 B-F9). 빠뜨림은 계속 잡고, 의도는 한 줄로 적게 한다.
                continue
            if name not in included:
                raise TargetsConfigError(
                    f"{label} targets.all.include: missing Manager target "
                    f"'{name}' declared in dependency_order "
                    "(set `excluded_from_all: true` if that is deliberate)"
                )


#: target의 `dagster` 절(ADR-54). 공용 Dagster 제어 평면에 합류했는가와, 그 target의 Dagster를 부르는
#: env. 형태만 여기서 본다 — compose가 그 선언의 모양인지는
#: `backend/tests/test_dagster_shared_workspace_is_derived.py`가 파생해 대조한다.
DAGSTER_CONTROL_PLANES: Final = ("own", "shared")
_DAGSTER_FIELDS: Final = frozenset({"control_plane", "consumers", "external"})
#: 형제 프로젝트(`external_project`)의 Dagster 모양. compose가 이 저장소 밖이라 모양에서 파생할 수 없어 적는다 —
#: 전환 스크립트가 그 프로젝트의 렌더된 compose에서 같은 모양을 파생해 대조한다(어긋나면 멈춘다).
_DAGSTER_EXTERNAL_FIELDS: Final = (
    "code_server",
    "webserver",
    "daemon",
    "gateways",
    "location_name",
    "port",
)
_COMPOSE_SERVICE_NAME: Final = re.compile(r"[a-z0-9][a-z0-9_.-]*")
_LOCATION_NAME: Final = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]*")
#: 소비자 env의 종류 — 공용 webserver(`internal`)나 공개 host(`public`), 뒤에 경로를 붙일 수 있다.
_DAGSTER_CONSUMER_KIND: Final = re.compile(r"(internal|public)(/[A-Za-z0-9._~/-]*)?")
_ENV_NAME: Final = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


_CONSUMER_ORIGIN = re.compile(r"https?://\{host\}:[0-9]{1,5}")


def _validate_consumer_origin_field(spec: dict[str, Any], *, target_id: str, label: str) -> None:
    value = spec.get("consumer_origin")
    retired = spec.get("retired_consumer_ports")
    if value is None:
        if retired is not None:
            raise TargetsConfigError(f"{label} targets.{target_id}.retired_consumer_ports: needs consumer_origin")
        return
    if not isinstance(value, str) or _CONSUMER_ORIGIN.fullmatch(value) is None:
        raise TargetsConfigError(
            f"{label} targets.{target_id}.consumer_origin: must be scheme://{{host}}:<port>"
        )
    if retired is not None and (
        not isinstance(retired, list)
        or not all(type(port) is int and 0 < port < 65536 for port in retired)
        or int(value.rsplit(":", 1)[1]) in retired
    ):
        raise TargetsConfigError(
            f"{label} targets.{target_id}.retired_consumer_ports: must be a list of ports other than the consumer_origin port"
        )


def consumer_origin(target: str, consumer_host: str, config: Mapping[str, Any] | None = None) -> str | None:
    """R2: 다른 target(소비자)이 이 target을 부르는 origin — `consumer_origin`의 `{host}`를 R1으로 렌더한다.

    소비자가 도는 호스트가 이 target의 호스트 집합에 있으면 `127.0.0.1`, 아니면 그 집합의 단일 주소. 주소가 하나로
    정해지지 않거나 선언이 없으면 None. 포트는 호스트별로 다를 수 있는 사실이라(2026-10-14 odroid 통일 포트) registry가
    가진다 — 테스트의 포트 표가 아니다(T-MGR-01c).
    """
    config = load_targets_config() if config is None else config
    template = config["targets"][target].get("consumer_origin")
    if template is None:
        return None
    address = r1_address(target_hosts(target, config), consumer_host, config)
    return None if address is None else template.replace("{host}", address)


def _validate_dagster_field(spec: dict[str, Any], *, target_id: str, label: str) -> None:
    """`dagster` 절의 형태 — 없으면 아무것도 하지 않는다.

    `control_plane`의 오타가 조용히 무시되면 전환 PR의 스위치가 아무것도 켜지 않는다(fail-close).
    """

    if "dagster" not in spec:
        return
    where = f"{label} targets.{target_id}.dagster"
    block = spec["dagster"]
    if not isinstance(block, dict):
        raise TargetsConfigError(f"{where}: must be a mapping")
    unknown = sorted(set(block) - _DAGSTER_FIELDS)
    if unknown:
        raise TargetsConfigError(f"{where}: unknown fields {unknown}")
    if block.get("control_plane") not in DAGSTER_CONTROL_PLANES:
        raise TargetsConfigError(
            f"{where}.control_plane: must be one of {list(DAGSTER_CONTROL_PLANES)}"
        )
    consumers = block.get("consumers", {})
    if not isinstance(consumers, dict):
        raise TargetsConfigError(f"{where}.consumers: must be a mapping of service to env")
    for service, variables in consumers.items():
        if not isinstance(variables, dict) or not variables:
            raise TargetsConfigError(
                f"{where}.consumers.{service}: must be a non-empty mapping of env name to kind"
            )
        for name, kind in variables.items():
            if not isinstance(name, str) or not _ENV_NAME.fullmatch(name):
                raise TargetsConfigError(f"{where}.consumers.{service}: bad env name {name!r}")
            if not isinstance(kind, str) or not _DAGSTER_CONSUMER_KIND.fullmatch(kind):
                raise TargetsConfigError(
                    f"{where}.consumers.{service}.{name}: kind must be internal or public, "
                    f"optionally followed by a path (got {kind!r})"
                )
    _validate_dagster_external(spec, block, where=where)


def _validate_dagster_external(spec: dict[str, Any], block: dict[str, Any], *, where: str) -> None:
    """형제 프로젝트의 `dagster.external` — 형제 프로젝트에는 필수, Manager 자신의 target에는 금지.

    형제 프로젝트의 소비자 env는 그 저장소가 소유한다(그 compose를 여기서 볼 수 없다) — `consumers`를 받지 않는다.
    """

    is_external = "external_project" in spec
    external = block.get("external")
    if not is_external:
        if external is not None:
            raise TargetsConfigError(
                f"{where}.external: only a sibling project (external_project) declares its Dagster shape"
            )
        return
    if block.get("consumers"):
        raise TargetsConfigError(
            f"{where}.consumers: a sibling project's consumers live in its own repository"
        )
    if not isinstance(external, dict):
        raise TargetsConfigError(
            f"{where}.external: a sibling project must declare its Dagster shape "
            f"({', '.join(_DAGSTER_EXTERNAL_FIELDS)})"
        )
    unknown = sorted(set(external) - set(_DAGSTER_EXTERNAL_FIELDS))
    missing = [field for field in _DAGSTER_EXTERNAL_FIELDS if field not in external]
    if unknown or missing:
        raise TargetsConfigError(f"{where}.external: unknown {unknown}, missing {missing}")
    for field in ("code_server", "webserver", "daemon"):
        if not isinstance(external[field], str) or not _COMPOSE_SERVICE_NAME.fullmatch(external[field]):
            raise TargetsConfigError(f"{where}.external.{field}: must be a compose service name")
    gateways = external["gateways"]
    if not isinstance(gateways, list) or not all(
        isinstance(name, str) and _COMPOSE_SERVICE_NAME.fullmatch(name) for name in gateways
    ):
        raise TargetsConfigError(f"{where}.external.gateways: must be a list of compose service names")
    names = [external["code_server"], external["webserver"], external["daemon"], *gateways]
    if len(set(names)) != len(names):
        raise TargetsConfigError(f"{where}.external: service names must be distinct")
    location = external["location_name"]
    if not isinstance(location, str) or not _LOCATION_NAME.fullmatch(location):
        raise TargetsConfigError(f"{where}.external.location_name: must be a code location name")
    port = external["port"]
    if isinstance(port, bool) or not isinstance(port, int) or not 1 <= port <= 65535:
        raise TargetsConfigError(f"{where}.external.port: must be a literal TCP port")


def _validate_external_project(spec: dict[str, Any], *, target_id: str, label: str) -> None:
    """`external_project` 절의 형태를 검증한다 — 없으면 아무것도 하지 않는다.

    오타 하나가 "Manager 자신의 프로젝트"로 조용히 해석되면 다른 프로젝트를
    대상으로 명령이 돌아간다. fail-close한다.
    """

    if "external_project" not in spec:
        return
    where = f"{label} targets.{target_id}.external_project"
    external = spec["external_project"]
    if not isinstance(external, dict):
        raise TargetsConfigError(f"{where}: must be a mapping")
    unknown = sorted(set(external) - set(_EXTERNAL_PROJECT_FIELDS))
    if unknown:
        raise TargetsConfigError(f"{where}: unknown fields {unknown}")
    missing = [field for field in _EXTERNAL_PROJECT_FIELDS if field not in external]
    if missing:
        raise TargetsConfigError(f"{where}: missing fields {missing}")

    project = external["project"]
    if not isinstance(project, str) or not project.strip() or project != project.strip():
        raise TargetsConfigError(
            f"{where}.project: must be a non-empty string without surrounding whitespace"
        )
    working_dir = external["working_dir"]
    if not isinstance(working_dir, str) or not working_dir.startswith("/"):
        raise TargetsConfigError(f"{where}.working_dir: must be an absolute path")
    if working_dir != posixpath.normpath(working_dir):
        raise TargetsConfigError(
            f"{where}.working_dir: must be normalized (got {working_dir!r})"
        )

    config_files = external["config_files"]
    if not isinstance(config_files, list) or not config_files:
        raise TargetsConfigError(f"{where}.config_files: must be a non-empty list")
    seen_config_files: set[str] = set()
    for index, name in enumerate(config_files):
        if not isinstance(name, str) or not name.strip():
            raise TargetsConfigError(
                f"{where}.config_files[{index}]: must be a non-empty string"
            )
        if name.startswith("/"):
            # 절대 경로를 허용하면 `working_dir`이 뜻을 잃고, 선언을 읽는 사람이
            # 어느 디렉터리가 기준인지 알 수 없게 된다.
            raise TargetsConfigError(
                f"{where}.config_files[{index}]: must be relative to working_dir"
            )
        if name != posixpath.normpath(name) or ".." in name.split("/"):
            # 경로 **구성요소**로 본다. `startswith("..")`는 `..hidden/compose.yml`
            # 처럼 탈출이 아닌 이름을 거부하는 오탐이었다.
            raise TargetsConfigError(
                f"{where}.config_files[{index}]: must be normalized and stay inside "
                f"working_dir (got {name!r})"
            )
        if name in seen_config_files:
            # compose는 `-f`를 순서대로 병합한다. 같은 파일을 두 번 적으면 뒤엣것이
            # 조용히 이겨서, 선언을 읽는 사람이 예상하지 못한 병합이 된다.
            raise TargetsConfigError(
                f"{where}.config_files: duplicate entry {name!r}"
            )
        seen_config_files.add(name)

    if spec.get("init_steps"):
        # init_steps는 Manager compose의 `exec`로 돈다. 외부 프로젝트에 그대로
        # 적용하면 엉뚱한 컨테이너를 잡으므로, 지원 전에는 선언 자체를 막는다.
        raise TargetsConfigError(
            f"{where}: external targets cannot declare init_steps yet "
            "(they would run against the Manager project)"
        )


def external_project_for_target(
    target: str | None, *, config: Mapping[str, Any] | None = None
) -> ExternalProject | None:
    """target이 선언한 외부 프로젝트. 선언이 없으면 `None`(= Manager 자신)."""

    config = load_targets_config() if config is None else config
    target_name = _target_name_from_config(target, config)
    spec = config["targets"][target_name]
    external = spec.get("external_project")
    if not external:
        return None
    return ExternalProject(
        project=str(external["project"]),
        working_dir=str(external["working_dir"]),
        config_files=tuple(str(name) for name in external["config_files"]),
    )


def service_groups_for_target(
    target: str | None, *, runtime_only: bool = False
) -> list[ServiceGroup]:
    """target의 서비스를 **프로젝트별로 묶어** 의존성 순서대로 돌려준다.

    `services_for_target`의 평평한 목록은 프로젝트가 하나일 때만 성립한다. 여러
    프로젝트에 걸친 target은 묶음마다 별도 `docker compose` 호출이 필요하므로,
    호출하는 쪽이 그 사실을 볼 수 있어야 한다.

    같은 프로젝트의 서비스는 한 묶음으로 합친다 — 의존성 순서상 떨어져 있어도
    호출은 한 번으로 족하고, 그것이 compose가 기대하는 사용법이다.
    """

    config, sequence = _config_and_sequence(target)
    field = "runtime_services" if runtime_only else "services"
    grouped: dict[tuple[str, str, tuple[str, ...]] | None, list[str]] = {}
    order: list[tuple[str, str, tuple[str, ...]] | None] = []
    for target_name in sequence:
        spec = config["targets"][target_name]
        external = external_project_for_target(target_name, config=config)
        key = (
            (external.project, external.working_dir, external.config_files)
            if external is not None
            else None
        )
        if key not in grouped:
            grouped[key] = []
            order.append(key)
        for service in spec.get(field, []):
            if service not in grouped[key]:
                grouped[key].append(service)

    groups: list[ServiceGroup] = []
    for key in order:
        services = tuple(grouped[key])
        if not services:
            continue
        external = (
            ExternalProject(project=key[0], working_dir=key[1], config_files=key[2])
            if key is not None
            else None
        )
        groups.append(ServiceGroup(external=external, services=services))
    return groups


def target_is_external(target: str | None) -> bool:
    """이 target(또는 그 의존 폐포)이 Manager 밖의 프로젝트를 건드리는가."""

    return any(group.external is not None for group in service_groups_for_target(target))


def runtime_services_for_target(target: str | None) -> list[str]:
    config, sequence = _config_and_sequence(target)
    return _dedupe([
        service for owner in sequence for service in config["targets"][owner].get("runtime_services", [])
    ])


def init_steps_for_target(target: str | None) -> list[dict[str, Any]]:
    config, sequence = _config_and_sequence(target)
    return [
        {"target": owner, **step}
        for owner in sequence for step in config["targets"][owner].get("init_steps", [])
    ]


def external_project_for_container(container_id: str) -> ExternalProject | None:
    """이 컨테이너가 속한 외부 프로젝트. Manager 자신의 것이면 `None`.

    컨테이너 선언의 `external_project`는 **프로젝트 이름**만 담는다(좌표 전체를
    컨테이너마다 반복하면 target 선언과 갈라진다). 그래서 이름으로 target을 찾아
    그 target의 좌표를 쓴다 — 정본이 한 곳이다.
    """

    spec = MANAGED_CONTAINERS.get(container_id)
    if spec is None:
        return None
    project = spec.get("external_project")
    if not project:
        return None
    for target_name in _targets():
        external = external_project_for_target(target_name)
        if external is not None and external.project == project:
            return external
    # 스키마 검증이 이 경우를 막는다(선언되지 않은 프로젝트). 방어로만 남긴다.
    return None


def container_id_to_compose_service(container_id: str) -> str:
    if container_id not in MANAGED_CONTAINERS:
        raise ValueError(f"unknown container: {container_id}")
    return str(MANAGED_CONTAINERS[container_id]["compose_service"])


def is_known_target(name: str) -> bool:
    return name.strip().lower() in TARGET_ALIASES
