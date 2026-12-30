"""관리 화면 포트에 들어오는 접속을 정해진 곳으로만 제한하는 nftables 규칙(docs/admin-access.md).

앱은 host 네트워크로 돌아 INPUT hook 하나로 막을 수 있다. 전용 표 하나만 다루고 다른 표(Docker, ufw 등)는 읽지도 바꾸지도
않는다. 그 표도 등록된 관리 화면 포트로 온 TCP만 검사하고 나머지는 그대로 통과시킨다.

- 포트와 상대 서버는 registry(`targets.*.admin_access`, `hosts`)에서, 앞단 프록시 주소는 root `.env`에서 온다.
- `apply`는 되돌릴 타이머를 **먼저** 건 다음 규칙을 넣는다. `confirm`하지 않으면 확정된 규칙으로 돌아간다.
- 확정본은 그대로 `nft -f`에 넣을 수 있는 파일 하나다. 부팅과 자동 해제는 Python 없이 그 파일만 쓴다. 그래서 `confirm`은
  그 파일을 바꾸는 한 순간에 끝난다. 그 전에 끊기면 타이머가 풀고, 그 뒤에 끊기면 타이머가 새 규칙을 다시 넣는다.
"""

from __future__ import annotations

import ipaddress
import json
import os
import re
import subprocess
import tempfile
import time
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Final

from kor_travel_docker_manager.services import registry
from kor_travel_docker_manager.services.errors import DeploymentContractError
from kor_travel_docker_manager.services.pinvi_admin_login import PINVI_ADMIN_WEB
from kor_travel_docker_manager.services.registry import TargetsConfigError

TABLE: Final = "ktdm_admin_access"
PROXY_ENV: Final = "KTDM_ADMIN_ACCESS_PROXY_ADDRS"
STATE_DIR: Final = Path("/var/lib/kor-travel-docker-manager/admin-access")
#: 부팅 때 확정본을 넣는 unit(deploy/systemd). 설치기가 enable한다.
BOOT_UNIT: Final = "ktdm-admin-access.service"
ROLLBACK_UNIT: Final = "ktdm-admin-access-rollback"
HOLD_SECONDS: Final = 180
_LOCK_WAIT_SECONDS: Final = 30
_STATE_PREFIX: Final = "# ktdm-admin-access "
_NFT: Final = "/usr/sbin/nft"
_SYSTEMCTL: Final = "/usr/bin/systemctl"
#: Manager 자신의 화면과 API. 모든 서버에 있고 컨테이너가 아니라 registry의 target이 없다.
MANAGER_UI: Final = "manager-ui"
MANAGER_API: Final = "manager-api"

Runner = Callable[[Sequence[str]], "subprocess.CompletedProcess[str]"]


class AdminAccessError(DeploymentContractError):
    """접속 규칙을 만들거나 바꾸거나 확인할 수 없다."""


@dataclass(frozen=True)
class Guard:
    """관리 화면 하나. `peers`는 서버 자신과 프록시 말고 더 들어와야 하는 주소다."""

    target: str
    port: int
    peers: tuple[str, ...] = ()


@dataclass(frozen=True)
class Ruleset:
    guards: tuple[Guard, ...]
    proxies: tuple[str, ...]
    #: 확인을 기다리는 규칙에만 있다(epoch 초, 화면에 남은 시간을 보이는 용도).
    deadline: int = 0


# --- registry -----------------------------------------------------------------


def _manager_ports() -> dict[str, int]:
    """Manager의 두 포트. 화면은 `npm run start`가, API는 systemd unit이 정한 값을 읽는다."""

    from kor_travel_docker_manager.services.prometheus_targets import manager_backend_port

    # 설치본의 코드는 site-packages에 있으므로 소스 트리가 아니라 설치 root에서 읽는다.
    root = registry.get_project_root()
    start = json.loads((Path(root) / "frontend/package.json").read_text(encoding="utf-8"))["scripts"]["start"]
    found = re.findall(r"(?:^|\s)(?:-p|--port)[ =](\d+)(?=\s|$)", start)
    if len(found) != 1:
        raise AdminAccessError("frontend/package.json의 start에서 포트를 하나로 정할 수 없습니다")
    return {MANAGER_UI: int(found[0]), MANAGER_API: manager_backend_port(root)}


def _admin_port(spec: Mapping[str, Any], config: Mapping[str, Any]) -> int:
    block = spec["admin_access"]
    if "port" in block:
        return int(block["port"])
    match = registry.HOST_URL.fullmatch(str(config["containers"][block["container"]]["connection"]))
    assert match is not None  # validate_admin_access_field가 이미 봤다
    return int(match.group(1))


def _other_ports(config: Mapping[str, Any], *, own_container: str | None, own_port: int | None = None) -> set[int]:
    """관리 화면이 아닌 등록 포트. 여기에 규칙이 걸리면 API·모니터링이 끊긴다."""

    ports = {22}
    for name, spec in config["containers"].items():
        if name == own_container:
            if own_port is None:
                continue
            # 화면과 API를 함께 가진 컨테이너는 적은 화면 포트만 뺀다. 지표나 상태를 묻는 포트면 그대로 걸린다.
            spec = {**spec, "expected_ports": [p for p in spec["expected_ports"] if str(p).split(":", 1)[0] != str(own_port)]}
        heads = (str(item).split(":", 1)[0] for item in spec.get("expected_ports") or ())
        ports |= {int(head) for head in heads if head.isdigit()}
        if type(spec.get("metrics_port")) is int:
            ports.add(spec["metrics_port"])
        if match := registry.HOST_URL.fullmatch(str(spec.get("connection"))):
            ports.add(int(match.group(1)))
    for spec in config["targets"].values():
        if origin := spec.get("consumer_origin"):
            ports.add(int(str(origin).rsplit(":", 1)[1]))
    return ports


def validate_admin_access_field(config: Mapping[str, Any], target: str, *, label: str) -> None:
    """`admin_access`는 `container`(등록된 관리 화면 컨테이너), `port`(외부 compose), 또는 둘 다(API와 화면의 포트가 다르거나
    `connection`이 URL 하나가 아닌 컨테이너의 화면 포트)를 가진다."""

    spec = config["targets"][target]
    if "admin_access" not in spec:
        return
    block, where = spec["admin_access"], f"{label} targets.{target}.admin_access"
    if not isinstance(block, dict) or set(block) not in ({"container"}, {"port"}, {"container", "port"}):
        raise TargetsConfigError(f"{where}: must have only container, port, or both")
    container, port = block.get("container"), block.get("port")
    if "port" in block and (type(port) is not int or not 1023 < port < 65536):
        raise TargetsConfigError(f"{where}.port: must be a port number above 1023")
    if set(block) == {"container", "port"}:
        known = (config["containers"].get(container) or {}).get("expected_ports") or ()
        if container not in (spec.get("containers") or ()) or str(port) not in {str(item).split(":", 1)[0] for item in known}:
            raise TargetsConfigError(f"{where}: must be this target's container and one of its expected_ports")
    elif "container" in block:
        if container not in (spec.get("containers") or ()) or registry.HOST_URL.fullmatch(
            str((config["containers"].get(container) or {}).get("connection"))
        ) is None:
            raise TargetsConfigError(f"{where}.container: must be this target's container with a http://{{host}}:<port> connection")
    port = _admin_port(spec, config)
    if port in _other_ports(config, own_container=container, own_port=block.get("port") if container else None):
        raise TargetsConfigError(f"{where}: port {port} is also used by something other than the admin screen")


def targets_on_host(host: str, config: Mapping[str, Any]) -> tuple[str, ...]:
    return (*(
        name for name, spec in config["targets"].items()
        if "admin_access" in spec and host in registry.target_hosts(name, config)
    ), MANAGER_UI, MANAGER_API)


def _pinvi_admin_guard(host: str, config: Mapping[str, Any]) -> Guard:
    """분리 전에도 전용 포트를 먼저 잠글 수 있다. 공개 웹과 배포 대상은 바꾸지 않는다."""
    if "pinvi" not in config["targets"] or host not in registry.target_hosts("pinvi", config):
        raise AdminAccessError("PinVi를 배포하는 서버에서만 전용 관리 포트를 제한할 수 있습니다")
    item = config["containers"].get(PINVI_ADMIN_WEB) or {}
    port = 12806
    if (
        item.get("compose_service") != PINVI_ADMIN_WEB
        or item.get("role") != PINVI_ADMIN_WEB
        or item.get("connection") != f"http://{{host}}:{port}"
        or item.get("expected_ports") != [f"{port}:{port}"]
        or registry.root_env_value("KTDM_DOCKER_NETWORK_MODE") not in ("", "host")
        or registry.root_env_value("PINVI_ADMIN_WEB_PORT") not in ("", str(port))
    ):
        raise AdminAccessError("PinVi 전용 관리 웹의 기본 등록 포트와 host 네트워크만 지원합니다")
    if (
        item.get("metrics_port") == port
        or port in _other_ports(config, own_container=PINVI_ADMIN_WEB)
        or port in _manager_ports().values()
        or any(registry.root_env_value(key).lstrip("0") == str(port) for key in ("PINVI_WEB_PORT", "PINVI_API_PORT"))
    ):
        raise AdminAccessError("PinVi 전용 관리 포트가 다른 서비스와 겹칩니다")
    return Guard(PINVI_ADMIN_WEB, port, ())


def guard_for(target: str, host: str, config: Mapping[str, Any]) -> Guard:
    if target == PINVI_ADMIN_WEB:
        return _pinvi_admin_guard(host, config)
    others = sorted(str(item["addr"]) for name, item in config["hosts"].items() if name != host)
    if target in (MANAGER_UI, MANAGER_API):
        # 다른 서버의 Prometheus가 API 포트에서 지표를 받는다. 화면 포트는 다른 서버가 부르지 않는다.
        return Guard(target, _manager_ports()[target], tuple(others) if target == MANAGER_API else ())
    spec = config["targets"].get(target) or {}
    if "admin_access" not in spec:
        registered = [name for name, item in config["targets"].items() if "admin_access" in item]
        known = ", ".join([*registered, MANAGER_UI, MANAGER_API, PINVI_ADMIN_WEB])
        raise AdminAccessError(f"{target}에는 관리 화면 등록이 없습니다. 쓸 수 있는 이름: {known}")
    if host not in (hosts := registry.target_hosts(target, config)):
        raise AdminAccessError(f"{target}은 이 서버({host})가 아니라 {', '.join(sorted(hosts))}에 있습니다")
    # 등록된 컨테이너는 다른 서버의 Manager가 상태를 묻고(remote_status) 중앙 Prometheus가 수집할 수 있다.
    # 포트를 따로 적은 화면은 상태를 묻는 주소가 아니다.
    peers = others if set(spec["admin_access"]) == {"container"} else []
    return Guard(target, _admin_port(spec, config), tuple(peers))


def proxies_from_env(value: str) -> tuple[str, ...]:
    try:
        found = {ipaddress.ip_address(item.strip()) for item in value.split(",") if item.strip()}
    except ValueError as exc:
        raise AdminAccessError(f"{PROXY_ENV}: 쉼표로 구분한 IP 주소만 받습니다(대역은 안 됩니다)") from exc
    # IPv4를 IPv6로 감싼 주소(::ffff:…)는 규칙에 넣어도 IPv4로 온 접속과 맞지 않아 프록시가 막힌다.
    if any(
        item.is_unspecified or item.is_loopback or item.is_multicast or item.is_link_local or item.is_reserved
        or getattr(item, "ipv4_mapped", None) or getattr(item, "scope_id", None)
        for item in found
    ):
        raise AdminAccessError(f"{PROXY_ENV}: 프록시 한 대를 가리키는 주소가 아닙니다")
    if not found:
        raise AdminAccessError(f"root .env의 {PROXY_ENV}가 비어 있습니다. 비면 도메인 접속도 막히므로 멈춥니다")
    return tuple(str(item) for item in sorted(found, key=lambda item: (item.version, int(item))))


# --- 규칙 파일 ------------------------------------------------------------------


#: 없는 표를 지우면 오류이므로 먼저 만든다. 한 번에 넣는 명령은 한 transaction이라 중간 상태가 보이지 않는다.
_DELETE_TABLE: Final = f"table inet {TABLE}; delete table inet {TABLE}"


def render(rules: Ruleset) -> str:
    """`nft -f`에 그대로 넣는 문서."""

    allowed = [f"    {'ip6' if ':' in proxy else 'ip'} saddr {proxy} accept" for proxy in rules.proxies]
    allowed += [
        f"    ip saddr {peer} tcp dport {guard.port} accept" for guard in rules.guards for peer in guard.peers
    ]
    ports = ", ".join(str(port) for port in sorted({guard.port for guard in rules.guards}))
    return "\n".join([
        _STATE_PREFIX + json.dumps(asdict(rules), separators=(",", ":")),
        *_DELETE_TABLE.split("; "),
        f"table inet {TABLE} {{",
        "  counter blocked { }",
        "  chain input {",
        "    type filter hook input priority filter - 10; policy accept;",
        f"    tcp dport {{ {ports} }} jump guard",
        "  }",
        "  chain guard {",
        '    iif "lo" accept',
        *allowed,
        "    counter name blocked reject with tcp reset",
        "  }",
        "}",
        "",
    ])


def parse_state(text: str) -> Ruleset:
    first = text.split("\n", 1)[0]
    try:
        raw = json.loads(first.removeprefix(_STATE_PREFIX))
        return Ruleset(
            tuple(Guard(str(g["target"]), int(g["port"]), tuple(g["peers"])) for g in raw["guards"]),
            tuple(raw["proxies"]), int(raw["deadline"]),
        )
    except (ValueError, KeyError, TypeError) as exc:
        raise AdminAccessError("저장된 접속 규칙 파일을 읽을 수 없습니다") from exc


def _normalized(listing: str) -> Any:
    """`nft -j list table`에서 넣을 때마다 달라지는 것(번호, 센 값)을 뺀다."""

    def clean(value: Any) -> Any:
        if isinstance(value, dict):
            return {key: clean(item) for key, item in value.items() if key not in {"handle", "packets", "bytes"}}
        return [clean(item) for item in value] if isinstance(value, list) else value

    try:
        return [clean(item) for item in json.loads(listing)["nftables"] if "metainfo" not in item]
    except (ValueError, KeyError, TypeError) as exc:
        raise AdminAccessError("nft 출력을 읽을 수 없습니다") from exc


def _run(argv: Sequence[str]) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(
            list(argv), capture_output=True, text=True, timeout=20, check=False, stdin=subprocess.DEVNULL,
            env={"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LC_ALL": "C"},
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise AdminAccessError(f"{Path(argv[0]).name} 실행 실패: {type(exc).__name__}") from exc


# --- 서버의 상태 -----------------------------------------------------------------


class AdminAccess:
    """이 서버의 접속 규칙. 부작용은 모두 `runner`와 `state_dir`를 거친다."""

    def __init__(self, *, state_dir: Path = STATE_DIR, runner: Runner = _run) -> None:
        self._dir = state_dir
        self._confirmed = state_dir / "confirmed.nft"
        self._pending = state_dir / "pending.nft"
        self._runner = runner

    def has_confirmed(self) -> bool:
        return self._confirmed.exists()

    def _checked(self, *argv: str) -> str:
        done = self._runner(argv)
        if done.returncode != 0:
            detail = (done.stderr or done.stdout or "").strip().splitlines()
            raise AdminAccessError(f"{Path(argv[0]).name} {argv[1]} 실패: {detail[0] if detail else done.returncode}")
        return done.stdout

    @contextmanager
    def _lock(self) -> Iterator[None]:
        import fcntl  # registry가 이 모듈을 읽으므로 Linux가 아닌 개발 PC에서도 import되어야 한다

        self._dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        descriptor = os.open(self._dir / "lock", os.O_RDWR | os.O_CREAT | os.O_CLOEXEC | os.O_NOFOLLOW, 0o600)
        try:
            limit = time.monotonic() + _LOCK_WAIT_SECONDS
            while True:
                try:
                    fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError as exc:
                    if time.monotonic() > limit:
                        raise AdminAccessError("다른 admin-access 명령이 끝나지 않았습니다") from exc
                    time.sleep(0.2)
            yield
        finally:
            os.close(descriptor)

    def _write(self, path: Path, text: str) -> None:
        descriptor, temporary = tempfile.mkstemp(dir=self._dir, prefix=f".{path.name}.")
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
                handle.write(text)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, path)
        except BaseException:
            Path(temporary).unlink(missing_ok=True)
            raise
        self._sync_directory()

    def _sync_directory(self) -> None:
        directory = os.open(self._dir, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)

    def _load(self, path: Path) -> Ruleset | None:
        try:
            return parse_state(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return None

    def _expected(self, path: Path) -> Any:
        """그 파일을 빈 네트워크 namespace에 넣었을 때의 목록. 문법·커널 지원 검사도 겸한다."""

        return _normalized(self._checked(
            "/usr/bin/unshare", "--net", "/bin/sh", "-ec", f'{_NFT} -f "$1"; {_NFT} -j list table inet {TABLE}', "sh", str(path),
        ))

    def _live(self) -> Any | None:
        done = self._runner([_NFT, "-j", "list", "table", "inet", TABLE])
        if done.returncode == 0:
            return _normalized(done.stdout)
        if "No such file or directory" in (done.stderr or ""):
            return None
        raise AdminAccessError("지금 걸린 접속 규칙을 읽을 수 없습니다")

    def _timer_active(self) -> bool:
        return self._runner([_SYSTEMCTL, "is-active", "--quiet", f"{ROLLBACK_UNIT}.timer"]).returncode == 0

    def _stop_timer(self) -> None:
        # 이미 끝나 사라진 unit이면 실패해도 된다. 멈췄는지는 is-active로 본다.
        self._runner([_SYSTEMCTL, "stop", f"{ROLLBACK_UNIT}.timer", f"{ROLLBACK_UNIT}.service"])
        self._runner([_SYSTEMCTL, "reset-failed", f"{ROLLBACK_UNIT}.timer", f"{ROLLBACK_UNIT}.service"])
        if self._timer_active():
            raise AdminAccessError("자동 해제 타이머를 멈추지 못했습니다")

    def _arm_timer(self) -> None:
        # 확정본이 없거나 못 넣으면 표를 지운다. 막힌 채로 남기지 않는 쪽을 고른다.
        self._checked(
            "/usr/bin/systemd-run", "--quiet", "--collect", f"--unit={ROLLBACK_UNIT}", f"--on-active={HOLD_SECONDS}",
            "--timer-property=AccuracySec=1s", "/bin/sh", "-c",
            f'[ -e "$1" ] && {_NFT} -f "$1" || {_NFT} "{_DELETE_TABLE}"', "sh", str(self._confirmed),
        )
        if not self._timer_active():
            raise AdminAccessError("자동 해제 타이머가 걸리지 않았습니다")

    def _restore(self) -> None:
        """확정본을 넣는다. 확정본이 없으면 표를 지운다."""

        self._checked(_NFT, *(("-f", str(self._confirmed)) if self.has_confirmed() else (_DELETE_TABLE,)))

    def _revert(self) -> None:
        """확정된 규칙으로 되돌린다. 되돌리지 못하면 타이머를 남겨 둔 채 알린다."""

        self._restore()
        self._stop_timer()
        self._pending.unlink(missing_ok=True)

    def _boot_unit_enabled(self) -> bool:
        return self._runner([_SYSTEMCTL, "is-enabled", "--quiet", BOOT_UNIT]).returncode == 0

    # --- 명령 ---

    def proposed(self, target: str, *, host: str, config: Mapping[str, Any], proxies: tuple[str, ...]) -> Ruleset:
        """확정된 앱에 `target`을 더한 규칙. 이미 확정된 앱도 지금 등록과 `.env`로 다시 만든다."""

        confirmed = self._load(self._confirmed)
        names = {guard.target for guard in confirmed.guards} if confirmed else set()
        return Ruleset(tuple(guard_for(name, host, config) for name in sorted({*names, target})), proxies)

    def apply(self, target: str, *, host: str, config: Mapping[str, Any], proxies: tuple[str, ...]) -> Ruleset:
        with self._lock():
            if not self._boot_unit_enabled():
                raise AdminAccessError(f"{BOOT_UNIT}이 켜져 있지 않아 재부팅하면 규칙이 사라집니다. Manager 설치를 확인하세요")
            if self._timer_active():
                waiting = self._load(self._pending)
                names = ", ".join(g.target for g in waiting.guards) if waiting else "?"
                raise AdminAccessError(f"확인을 기다리는 규칙이 있습니다({names}). confirm하거나 풀릴 때까지 기다리세요")
            rules = self.proposed(target, host=host, config=config, proxies=proxies)
            rules = Ruleset(rules.guards, rules.proxies, int(time.time()) + HOLD_SECONDS)
            self._write(self._pending, render(rules))
            expected = self._expected(self._pending)
            self._stop_timer()
            try:
                self._arm_timer()
                self._checked(_NFT, "-f", str(self._pending))
                if self._live() != expected:
                    raise AdminAccessError("넣은 규칙이 예상과 다릅니다")
            except BaseException:
                self._revert()
                raise
            return rules

    def confirm(self) -> Ruleset:
        with self._lock():
            rules = self._load(self._pending)
            if rules is None or not self._timer_active():
                raise AdminAccessError("확인을 기다리는 규칙이 없습니다. 시간이 지나 이미 풀렸으면 apply부터 다시 하세요")
            expected, kept = self._expected(self._pending), Ruleset(rules.guards, rules.proxies)
            try:
                # 지금 걸린 것이 확인한 그 규칙일 때만 확정한다.
                if self._live() != expected:
                    raise AdminAccessError("확인하기 전에 규칙이 풀렸거나 바뀌었습니다. apply부터 다시 하세요")
                self._write(self._confirmed, render(kept))
            except BaseException:
                self._revert()
                raise
            # 여기서부터 확정됐다. 타이머도 이 파일을 넣으므로 끊겨도 같은 규칙이다.
            self._stop_timer()
            if self._live() != expected:  # 파일을 바꾸는 사이에 타이머가 옛 규칙을 넣었다.
                self._restore()
            self._pending.unlink(missing_ok=True)
            return kept

    def off(self, target: str | None = None) -> Ruleset | None:
        """`target`(없으면 전부)의 제한을 바로 풀고 재부팅 뒤에도 푼 채로 둔다. registry와 `.env`를 읽지 않는다."""

        with self._lock():
            left: Ruleset | None = None
            if target is not None:
                confirmed = self._load(self._confirmed)
                waiting = self._load(self._pending) if self._timer_active() else None
                known = {guard.target for rules in (confirmed, waiting) if rules for guard in rules.guards}
                if target not in known:
                    raise AdminAccessError(f"{target}에는 걸린 규칙이 없습니다")
                rest = tuple(guard for guard in confirmed.guards if guard.target != target) if confirmed else ()
                left = Ruleset(rest, confirmed.proxies) if confirmed and rest else None
            # 파일부터 바꾼다. 여기서 끊겨도 타이머와 다음 부팅이 모두 푼 쪽으로 간다.
            if left is None:
                self._confirmed.unlink(missing_ok=True)
                self._sync_directory()
            else:
                self._write(self._confirmed, render(left))
            self._revert()
            return left

    def status(self, *, host: str, config: Mapping[str, Any], proxies: tuple[str, ...] | None) -> dict[str, Any]:
        """`state`: off, on, pending(확인 대기), drift(걸린 것이 확정본과 다름), outdated(등록이나 주소가 바뀜)."""

        confirmed, live = self._load(self._confirmed), self._live()
        pending = self._load(self._pending) if self._timer_active() else None
        current = pending or confirmed
        problems: list[str] = []
        if current is None:
            state = "off" if live is None else "drift"
            if live is not None:
                problems.append("확정본이 없는데 규칙이 걸려 있습니다")
        else:
            state = "pending" if pending else "on"
            if live != self._expected(self._pending if pending else self._confirmed):
                state = "drift"
                problems.append("걸린 규칙이 저장된 것과 다릅니다" if live else "저장된 규칙이 걸려 있지 않습니다")
            elif not pending:
                try:
                    wanted = tuple(guard_for(guard.target, host, config) for guard in current.guards)
                    if wanted != current.guards or (proxies is not None and proxies != current.proxies):
                        raise AdminAccessError("등록 정보나 프록시 주소가 바뀌었습니다")
                except AdminAccessError as exc:
                    state = "outdated"
                    problems.append(str(exc))
            if not self._boot_unit_enabled():
                problems.append(f"{BOOT_UNIT}이 켜져 있지 않아 재부팅하면 규칙이 사라집니다")
        guarded = {guard.target: guard for guard in current.guards} if current else {}
        settled = {guard.target for guard in confirmed.guards} if confirmed else set()
        return {
            "host": host,
            "state": state,
            "problems": problems,
            "seconds_left": max(0, pending.deadline - int(time.time())) if pending else None,
            "blocked_packets": _blocked(self._runner),
            "targets": [
                {
                    "target": name,
                    "port": guarded[name].port if name in guarded else guard_for(name, host, config).port,
                    "limited": name in guarded,
                    "confirmed": name in settled,
                }
                for name in _ordered([*targets_on_host(host, config), *guarded])
            ],
        }


def current_status(manager: AdminAccess) -> dict[str, Any]:
    """이 서버의 등록과 root `.env`로 본 `status`. 명령과 수집 경보(plane_watchdog)가 함께 쓴다."""

    config = registry.load_targets_config()
    try:
        proxies, note = proxies_from_env(registry.root_env_value(PROXY_ENV)), None
    except AdminAccessError as exc:
        proxies, note = None, str(exc)
    result = manager.status(host=registry.current_host(config), config=config, proxies=proxies)
    if note and any(item["limited"] for item in result["targets"]):
        result["problems"].append(note)
    return result


def _ordered(names: Iterable[str]) -> list[str]:
    return list(dict.fromkeys(names))


def _blocked(runner: Runner) -> int | None:
    done = runner([_NFT, "-j", "list", "counter", "inet", TABLE, "blocked"])
    if done.returncode != 0:
        return None
    try:
        return next(int(item["counter"]["packets"]) for item in json.loads(done.stdout)["nftables"] if "counter" in item)
    except (ValueError, KeyError, TypeError, StopIteration):
        return None
