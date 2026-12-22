"""앱 관리 화면 비밀번호 저장소의 준비·켜기·끄기·백업과, 배포 전 관문(docs/ui-password.md).

첫 변경 뒤에는 저장소가 유일한 비밀번호다. 저장소 경로나 볼륨이 빠진 채 다시 배포하면 앱은 env의 **처음 해시**로 로그인을
받으므로 폐기한 비밀번호가 되살아난다. 그래서

- 켠 앱은 이 호스트에 기록한다(`ui_password_rotation.enabled_record`, 비밀 없음). `problems`가 Manager의 모든 compose 변경 앞에서
  (`h1_preflight.assert_render_capabilities`) 렌더에 경로와 볼륨이 있고, 볼륨 안의 저장소를 **새로 띄울 이미지가** 읽을 수 있는지 본다.
- 사라진 저장소를 다시 만들지 않는다. 켠 기록이 있는데 저장소가 없으면 `prepare`도 멈춘다. 백업에서 복구한다.

비밀번호와 해시는 표준 입력으로만 넘긴다. 명령 인자, 출력, 예외 문구, 기록에 넣지 않는다.
"""

from __future__ import annotations

import base64
import getpass
import hashlib
import json
import os
import re
import secrets
import stat
import subprocess
import sys
import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from pathlib import Path, PurePosixPath
from typing import Any, Final

from dotenv import dotenv_values

from kor_travel_docker_manager.services import registry
from kor_travel_docker_manager.services import ui_password_rotation as rotation
from kor_travel_docker_manager.services._common.secure_state_file import (
    atomic_write_bytes,
    atomic_write_json,
    fsync_directory,
)
from kor_travel_docker_manager.services.ui_password_rotation import RotationApp

Runner = Callable[..., "subprocess.CompletedProcess[Any]"]

#: 앱의 로그인 상한은 2,000,000이고 common 모듈은 새 해시에 600,000 이상을 쓴다.
_ITERATIONS: Final = 600_000
_HASH = re.compile(r"pbkdf2_sha256\$[1-9][0-9]{0,6}\$[A-Za-z0-9_-]{16,}\$[A-Za-z0-9_-]{43}\Z")
_TIMEOUT_SECONDS: Final = 120

# 새로 띄울 이미지로 저장소를 읽는다. 이 이미지가 기능을 갖고 있는지, 이 형식의 DB를 읽을 수 있는지가 함께 확인된다.
_CHECK: Final = r"""
const fs=require("node:fs"),{dirname}=require("node:path");
const [route,path,actor]=process.argv.slice(1);
const out=(value)=>{console.log(JSON.stringify(value));process.exit(0)};
if(!fs.existsSync(route)) out({error:"route"});
let file,dir;
try{file=fs.lstatSync(path);dir=fs.lstatSync(dirname(path))}catch{out({error:"missing"})}
if(!file.isFile()||!file.size) out({error:"missing"});
if(file.mode&0o077) out({error:"mode"});
const uid=process.getuid();
if(file.uid!==uid||dir.uid!==uid||!(file.mode&0o200)||!(dir.mode&0o200)) out({error:"owner"});
try{
  const {DatabaseSync}=require("node:sqlite");
  const db=new DatabaseSync(path,{readOnly:true,timeout:5000});
  if(Object.values(db.prepare("PRAGMA integrity_check").get())[0]!=="ok") out({error:"unreadable"});
  const row=db.prepare("SELECT version,hash IS NOT NULL AS changed FROM credential WHERE actor=?").get(actor);
  if(!row) out({error:"actor"});
  if((row.version===0)===!!row.changed) out({error:"unreadable"});
  out({version:row.version});
}catch{out({error:"unreadable"})}
"""
_PROBLEM: Final[Mapping[str, str]] = {
    "route": "이미지에 비밀번호 변경 기능이 없다. 이 이미지로 바꾸면 처음 비밀번호가 다시 통한다",
    "missing": "저장소 파일이 없다. 새로 만들지 말고 백업에서 복구한다",
    "mode": "저장소 파일을 다른 사용자가 읽을 수 있다. 0600으로 고친다",
    "owner": "저장소 파일이나 디렉터리에 앱이 쓸 수 없다. 소유자(node)와 권한을 고친다",
    "actor": "저장소에 이 앱의 관리자 계정이 없다. 계정 이름을 바꿨다면 되돌린다",
    "unreadable": "저장소를 읽지 못했다. 손상됐거나 앱이 비정상 종료했다",
}
_INITIALIZE: Final = """
process.umask(0o077);
const {initializePasswordStore}=await import("@kor-travel/ui/admin-password-rotation");
initializePasswordStore(...process.argv.slice(1));
"""
_VERIFY_HASH: Final = """
let text="";for await(const part of process.stdin) text+=part;
const {password,hash}=JSON.parse(text);
const {verifyAdminPassword}=await import("@kor-travel/ui/admin-password");
process.exit(await verifyAdminPassword(password,hash)?0:3);
"""
_BACKUP: Final = """
const fs=require("node:fs"),{DatabaseSync}=require("node:sqlite");
const db=new DatabaseSync(process.argv[1],{readOnly:true,timeout:5000});
db.exec("VACUUM INTO '/tmp/backup.sqlite'");
const {version}=new DatabaseSync("/tmp/backup.sqlite",{readOnly:true}).prepare("SELECT version FROM credential").get();
console.log(JSON.stringify({version,data:fs.readFileSync("/tmp/backup.sqlite").toString("base64")}));
"""


class UiPasswordError(RuntimeError):
    """준비되지 않았거나 안전하지 않은 상태. 문구에 비밀을 넣지 않는다."""


def _runner(argv: Sequence[str], *, env: Mapping[str, str] | None = None,
            input: bytes | None = None) -> subprocess.CompletedProcess[Any]:
    return subprocess.run(list(argv), capture_output=True, input=input, check=False, timeout=_TIMEOUT_SECONDS,
                          env=dict(env) if env is not None else None)


class Docker:
    """대상 daemon 하나에 대한 읽기·일회용 컨테이너 호출."""

    def __init__(self, prefix: Sequence[str] = ("docker",), *, env: Mapping[str, str] | None = None,
                 runner: Runner = _runner) -> None:
        self._prefix, self._env, self._run = list(prefix), env, runner

    def call(self, *argv: str, input: bytes | None = None) -> subprocess.CompletedProcess[Any]:
        try:
            return self._run([*self._prefix, *argv], env=self._env, input=input)
        except (OSError, subprocess.SubprocessError) as exc:
            raise UiPasswordError(f"docker {argv[0]} 호출이 실패했다({type(exc).__name__})") from None

    def volume_exists(self, name: str) -> bool:
        return self.call("volume", "inspect", name).returncode == 0

    def node(self, image: str, script: str, *arguments: str, volume: tuple[str, str] | None = None,
             readonly: bool = True, module: bool = False, user: str | None = None,
             input: bytes | None = None) -> subprocess.CompletedProcess[Any]:
        """`image`의 node로 script를 한 번 돌린다. 네트워크가 없고 이미지를 받지 않는다."""

        argv = ["run", "--rm", "--network", "none", "--pull", "never", "--workdir", "/app"]
        if input is not None:
            argv.append("--interactive")
        if user is not None:
            argv += ["--user", user]
        if volume is not None:
            name, target = volume
            argv += ["--mount", f"type=volume,src={name},dst={target},volume-nocopy" + (",readonly" if readonly else "")]
        argv += ["--entrypoint", "node", image, *(["--input-type=module"] if module else []), "-e", script, *arguments]
        return self.call(*argv, input=input)

    def store(self, app: RotationApp, image: str, volume: str, actor: str) -> dict[str, Any]:
        """`{"version": n}` 또는 `{"error": <_PROBLEM 이름>}`. 볼륨이 있는 것을 확인한 뒤에만 부른다(run이 만들지 않게)."""

        result = self.node(image, _CHECK, app.route, app.store, actor, volume=(volume, app.root))
        try:
            value = json.loads(result.stdout) if result.returncode == 0 else {"error": "unreadable"}
        except ValueError:
            value = {"error": "unreadable"}
        return value if isinstance(value, dict) else {"error": "unreadable"}


def _environment(service: Mapping[str, Any]) -> dict[str, str | None]:
    value = service.get("environment") or {}
    if isinstance(value, Mapping):
        return {str(key): None if item is None else str(item) for key, item in value.items()}
    return {str(item).partition("=")[0]: str(item).partition("=")[2] if "=" in str(item) else None for item in value}


def _mounted_volume(app: RotationApp, service: Mapping[str, Any], document: Mapping[str, Any],
                    project: str | None) -> str | None:
    for mount in service.get("volumes") or ():
        if (isinstance(mount, Mapping) and mount.get("type") == "volume" and mount.get("target") == app.root
                and not mount.get("read_only")):
            source = str(mount.get("source"))
            declared = (document.get("volumes") or {}).get(source) or {}
            return declared.get("name") or (f"{project}_{source}" if project else None)
    return None


def _service_problem(app: RotationApp, service: Mapping[str, Any], document: Mapping[str, Any], docker: Docker,
                     project: str | None) -> str | None:
    env = _environment(service)
    path = env.get(app.store_env)
    try:
        record = rotation.enabled_record(app)
    except (OSError, ValueError) as exc:
        return f"켠 기록을 읽지 못했다({type(exc).__name__})"
    if path is None:
        if record is None and not app.required:
            return None
        return f"켠 앱인데 배포 구성에 {app.store_env}가 없다. 이대로 띄우면 처음 비밀번호가 다시 통한다"
    if path != app.store:
        return f"{app.store_env}는 {app.store}여야 한다. 끄려면 비우지 말고 줄을 지운다"
    volume = _mounted_volume(app, service, document, project)
    if volume is None:
        return f"{app.root}에 쓰기 가능한 전용 볼륨이 없다"
    if record is not None and record["volume"] != volume:
        return f"볼륨이 켤 때와 다르다({record['volume']} → {volume})"
    if not docker.volume_exists(volume):
        return f"볼륨 {volume}이 없다. 새로 만들지 말고 백업에서 복구한다"
    image = service.get("image")
    if not isinstance(image, str) or not image:
        return "이미지가 지정되지 않았다"
    actor = (env.get(app.user_env) or "admin").strip()
    observed = docker.store(app, image, volume, actor)
    if "error" in observed:
        return _PROBLEM.get(str(observed["error"]), _PROBLEM["unreadable"])
    # compose config는 `$`를 `$$`로 싣는다.
    login = next((value for key in app.login_envs if (value := (env.get(key) or "").strip())), "").replace("$$", "$")
    if observed.get("version") == 0 and not _HASH.fullmatch(login):
        return f"아직 비밀번호를 바꾸지 않았는데 {app.login_envs[0]}에 해시가 없어 아무도 로그인할 수 없다"
    return None


def problems(document: Mapping[str, Any], services: Iterable[str], *, docker: Docker | None = None,
             project: str | None = None) -> list[str]:
    """만들 서비스 가운데 비밀번호 저장소가 준비되지 않은 앱. 켜지 않은 앱은 docker를 부르지 않고 지나간다."""

    docker = docker or Docker()
    rendered = document.get("services") or {}
    found: list[str] = []
    for name in services:
        app = rotation.BY_SERVICE.get(name)
        service = rendered.get(name)
        if app is None or not isinstance(service, Mapping):
            continue
        try:
            problem = _service_problem(app, service, document, docker, project)
        except UiPasswordError as exc:
            problem = str(exc)
        if problem is not None:
            found.append(f"{app.title}: {problem}")
    return found


# ── 준비·켜기·끄기 ────────────────────────────────────────────────────────────


class Host:
    """이 호스트의 앱 하나: 실행 컨테이너, 배포 env 파일, 볼륨 이름."""

    def __init__(self, name: str, *, config: Mapping[str, Any] | None = None, docker: Docker | None = None,
                 absent_ok: bool = False) -> None:
        try:
            self.app = app = rotation.BY_APP[name]
        except KeyError:
            raise UiPasswordError(f"모르는 앱이다: {name}") from None
        config = registry.load_targets_config() if config is None else config
        if app.target not in config["targets"]:
            # 첫 배포를 등록보다 먼저 한다(docs/forest-onboarding.md §4). 좌표는 꺼 둔 등록에서 읽는다.
            config = registry.with_registrations(dict(config), app.target)
        if registry.current_host(config) not in registry.target_hosts(app.target, config):
            raise UiPasswordError(f"{app.title}은 이 호스트의 앱이 아니다")
        self.docker = docker or Docker()
        self.container = rotation.container_name(app, config)
        self.env_file, project = _deployment(app, config)
        self.raw = app.raw_env_file is not None
        self.volume = f"{project}_{app.volume_suffix}"
        self.project = project
        inspected = self.docker.call("container", "inspect", self.container)
        self.live: Mapping[str, Any] | None = None
        if inspected.returncode == 0:
            self.live = json.loads(inspected.stdout)[0]
        elif not app.required and not absent_ok:
            raise UiPasswordError(f"컨테이너 {self.container}를 읽지 못했다")

    def image(self, chosen: str | None) -> str:
        if chosen:
            return chosen
        if self.live is None:
            raise UiPasswordError("아직 띄운 적이 없는 앱이다. --image로 배포할 이미지 ID를 준다")
        return str(self.live["Image"])

    def live_env(self) -> dict[str, str]:
        if self.live is None:
            return {}
        return dict(item.split("=", 1) for item in self.live["Config"].get("Env") or () if "=" in item)

    def values(self) -> dict[str, str]:
        text = self.env_file.read_text(encoding="utf-8")
        if self.raw:
            return dict(line.split("=", 1) for line in text.splitlines() if "=" in line and not line.startswith("#"))
        from io import StringIO

        return {key: value or "" for key, value in dotenv_values(stream=StringIO(text), interpolate=False).items()}

    @property
    def actor(self) -> str:
        return (self.live_env().get(self.app.user_env) or self.values().get(self.app.user_env) or "admin").strip()

    def write(self, changes: Mapping[str, str | None]) -> None:
        """env 파일의 키를 바꾼다(None이면 지운다). 소유자와 권한, 다른 줄은 그대로 둔다."""

        path = self.env_file.resolve(strict=True)
        before = path.lstat()
        if not stat.S_ISREG(before.st_mode) or before.st_mode & 0o077:
            raise UiPasswordError(f"{path}는 소유자만 읽는 일반 파일이어야 한다")
        lines = path.read_text(encoding="utf-8").splitlines()
        for key, value in changes.items():
            pattern = re.compile(rf"\s*(?:export\s+)?{re.escape(key)}\s*=")
            places = [index for index, line in enumerate(lines) if pattern.match(line)]
            if len(places) > 1:
                raise UiPasswordError(f"{path}에 {key}가 두 번 있다. 하나만 남긴다")
            if value is None:
                for index in places:
                    del lines[index]
                continue
            # 해시의 `$`를 compose가 보간하지 않게 작은따옴표로 감싼다. raw 형식은 따옴표를 값으로 읽는다.
            line = f"{key}={value}" if self.raw or not value or "$" not in value else f"{key}='{value}'"
            if places:
                lines[places[0]] = line
            else:
                lines.append(line)
        temporary = path.with_name(f".{path.name}.ui-password.tmp")
        descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        try:
            with os.fdopen(descriptor, "wb") as handle:
                os.fchown(handle.fileno(), before.st_uid, before.st_gid)
                os.fchmod(handle.fileno(), stat.S_IMODE(before.st_mode))
                handle.write(("\n".join(lines) + "\n").encode("utf-8"))
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, path)
        except BaseException:
            temporary.unlink(missing_ok=True)
            raise
        fsync_directory(path.parent)

    def store(self, image: str) -> dict[str, Any]:
        if not self.docker.volume_exists(self.volume):
            return {"error": "missing"}
        return self.docker.store(self.app, image, self.volume, self.actor)

    def version(self, image: str) -> int:
        observed = self.store(image)
        if "error" in observed:
            raise UiPasswordError(_PROBLEM.get(str(observed["error"]), _PROBLEM["unreadable"]))
        return int(observed["version"])


def _deployment(app: RotationApp, config: Mapping[str, Any]) -> tuple[Path, str]:
    """(배포 env 파일, compose project)."""

    from kor_travel_docker_manager import service_release_cli
    from kor_travel_docker_manager.services.compose_service import get_env_path

    if app.group is None:
        return Path(get_env_path()), "kor-travel-docker-manager"
    group = service_release_cli._declaration(app.target, dict(config))["groups"][app.group]
    return Path(group["working_dir"]) / (app.raw_env_file or group["env_file"] or ".env"), str(group["project"])


def _require_root() -> None:
    if os.geteuid() != 0:
        raise UiPasswordError("root로 실행한다")


def _hash(password: str) -> str:
    def encode(value: bytes) -> str:
        return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")

    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, _ITERATIONS)
    return f"pbkdf2_sha256${_ITERATIONS}${encode(salt)}${encode(digest)}"


def _ask_password() -> str:
    if not sys.stdin.isatty():
        return sys.stdin.readline().rstrip("\n")
    first = getpass.getpass("관리자 비밀번호(화면에 보이지 않는다): ")
    if first != getpass.getpass("다시: "):
        raise UiPasswordError("두 입력이 다르다")
    return first


def _ensure_hash(host: Host, module_image: str, ask: Callable[[], str]) -> str:
    """env 파일의 버전 0 값을 해시로 만든다. 지금 통하는 비밀번호는 바뀌지 않는다."""

    app = host.app
    values = host.values()
    current = values.get(app.hash_key, "").strip()
    changes: dict[str, str | None] = {}
    if app.blank_key is not None and values.get(app.blank_key) != "":
        changes[app.blank_key] = ""
    if _HASH.fullmatch(current.replace("$$", "$")):
        message = "해시 로그인 값이 이미 있다"
    else:
        password = next((values[key] for key in app.login_envs if values.get(key)), "")
        if host.live is None:
            password = password or ask()
        else:
            # 지금 통하는 값은 컨테이너의 것이다. 파일이 다르면 어느 쪽이 맞는지 여기서 정하지 않는다.
            live = host.live_env()
            if password != next((live[key] for key in app.login_envs if live.get(key)), ""):
                raise UiPasswordError(f"{host.env_file}의 비밀번호가 실행 중인 컨테이너와 다르다. 먼저 맞춘다")
        if not password or password.startswith("pbkdf2_sha256$"):
            raise UiPasswordError(f"{app.hash_key}로 바꿀 평문이 없다")
        hashed = _hash(password)
        checked = host.docker.node(module_image, _VERIFY_HASH, module=True,
                                   input=json.dumps({"password": password, "hash": hashed}).encode("utf-8"))
        if checked.returncode != 0:
            raise UiPasswordError("만든 해시를 앱의 검증 모듈이 받지 않았다")
        changes[app.hash_key] = hashed
        message = "현재 비밀번호의 해시를 넣었다"
    if changes:
        host.write(changes)
    return f"{message}({', '.join(sorted(changes)) or '바꾼 것 없음'})"


def prepare(name: str, *, image: str | None = None, module_image: str | None = None,
            host: Host | None = None, ask: Callable[[], str] = _ask_password) -> list[str]:
    """해시·볼륨·저장소를 준비하고 확인한다. 다시 돌려도 안전하고, 있는 저장소는 바꾸지 않는다. 기능을 켜지는 않는다."""

    _require_root()
    host = host or Host(name)
    app, docker = host.app, host.docker
    image = host.image(image)
    module_image = module_image or image
    if docker.node(image, "process.exit(require('node:fs').existsSync(process.argv[1])?0:3)", app.route).returncode:
        raise UiPasswordError(_PROBLEM["route"])
    if docker.node(module_image, 'await import("@kor-travel/ui/admin-password-rotation")', module=True).returncode:
        raise UiPasswordError("이미지에 저장소를 만드는 공용 모듈이 없다. --module-image로 모듈이 있는 관리 화면 이미지를 준다")
    record = rotation.enabled_record(app)
    observed = host.store(image)
    if record is not None and observed.get("error") == "missing":
        raise UiPasswordError(f"켰던 앱인데 {_PROBLEM['missing']}")
    report = [_ensure_hash(host, module_image, ask)]
    if observed.get("error") == "missing":
        _create_store(host, image, module_image)
        report.append(f"볼륨 {host.volume}에 저장소를 만들었다")
    elif "error" in observed:
        raise UiPasswordError(_PROBLEM.get(str(observed["error"]), _PROBLEM["unreadable"]))
    else:
        report.append(f"볼륨 {host.volume}에 저장소가 이미 있어 그대로 뒀다")
    report.append(f"확인했다: 버전 {host.version(image)}")
    return report


def _create_store(host: Host, image: str, module_image: str) -> None:
    owner = _open_directory(host, image, empty=True)
    made = host.docker.node(module_image, _INITIALIZE, host.app.store, host.actor, volume=(host.volume, host.app.root),
                            readonly=False, module=True, user=owner)
    if made.returncode:
        raise UiPasswordError("저장소를 만들지 못했다")


def _open_directory(host: Host, image: str, *, empty: bool) -> str:
    """볼륨과 앱 사용자 소유 0700 디렉터리를 만들고 `uid:gid`를 돌려준다. `empty`면 안에 무엇이든 있을 때 멈춘다."""

    app, docker = host.app, host.docker
    if not docker.volume_exists(host.volume):
        # compose가 자기 볼륨으로 알아보도록 같은 label을 단다. config-hash는 달지 않는다 — 다르면 compose가 다시 만들자고 묻는다.
        if docker.call("volume", "create", "--label", f"com.docker.compose.project={host.project}",
                       "--label", f"com.docker.compose.volume={app.volume_suffix}", host.volume).returncode:
            raise UiPasswordError(f"볼륨 {host.volume}을 만들지 못했다")
    who = docker.node(image, "console.log(process.getuid()+':'+process.getgid())")
    owner = who.stdout.decode("ascii", "replace").strip() if who.returncode == 0 else ""
    if not re.fullmatch(r"[1-9][0-9]*:[0-9]+", owner):
        raise UiPasswordError("앱 이미지의 실행 사용자를 확인하지 못했거나 root다")
    script = """
const fs=require("node:fs"),[root,dir,owner,empty]=process.argv.slice(1),[uid,gid]=owner.split(":").map(Number);
const extra=fs.readdirSync(root).filter((name)=>root+"/"+name!==dir);
if(empty==="1"&&(extra.length||(fs.existsSync(dir)&&fs.readdirSync(dir).length))) process.exit(4);
fs.mkdirSync(dir,{recursive:true,mode:0o700});fs.chmodSync(dir,0o700);fs.chownSync(dir,uid,gid);
"""
    made = docker.node(image, script, app.root, str(PurePosixPath(app.store).parent), owner, "1" if empty else "0",
                       volume=(host.volume, app.root), readonly=False, user="0")
    if made.returncode == 4:
        raise UiPasswordError(f"볼륨 {host.volume}이 비어 있지 않다. 무엇이 들어 있는지 확인하고 지우지 않는다")
    if made.returncode:
        raise UiPasswordError("저장소 디렉터리를 만들지 못했다")
    return owner


def enable(name: str, *, image: str | None = None, host: Host | None = None) -> list[str]:
    """저장소를 확인하고 배포 env 파일에 경로를 넣는다. 다음 재생성부터 켜진다. 실행 중인 컨테이너는 바꾸지 않는다."""

    _require_root()
    host = host or Host(name)
    app = host.app
    image = host.image(image)
    version = host.version(image)
    if version == 0 and not _HASH.fullmatch(host.values().get(app.hash_key, "").strip().replace("$$", "$")):
        raise UiPasswordError(f"{app.hash_key}에 해시가 없다. 먼저 prepare를 한다")
    host.write({app.store_env: app.store})
    path = rotation.RECORD_ROOT / f"{app.app}.json"
    atomic_write_json(path, {"app": app.app, "volume": host.volume, "store": app.store, "image": image,
                             "enabled_at": int(time.time())}, mode=0o644, directory_mode=0o755)
    return [f"{host.env_file}에 {app.store_env}를 넣고 켠 것으로 기록했다(버전 {version})",
            f"이제 {app.title} 관리 화면을 다시 만든다. 명령은 docs/ui-password.md에 있다"]


def disable(name: str, *, host: Host | None = None) -> list[str]:
    """한 번도 바꾸지 않았을 때(버전 0)만 끈다. 그 뒤에는 끄면 폐기한 비밀번호가 살아난다."""

    _require_root()
    host = host or Host(name)
    app = host.app
    if app.required:
        raise UiPasswordError(f"{app.title}은 저장소 없이 배포하지 않는 앱이라 끌 수 없다")
    record = rotation.enabled_record(app)
    version = host.version(host.image(None) if host.live else str((record or {}).get("image")))
    if version != 0:
        raise UiPasswordError(f"이미 비밀번호를 바꿨다(버전 {version}). 끄면 처음 비밀번호가 다시 통하므로 끄지 않는다")
    host.write({app.store_env: None})
    (rotation.RECORD_ROOT / f"{app.app}.json").unlink(missing_ok=True)
    return [f"{host.env_file}에서 {app.store_env}를 지웠다. 저장소와 볼륨은 남겨 둔다",
            f"이제 {app.title} 관리 화면을 다시 만든다"]


def retire_initial(name: str, *, host: Host | None = None) -> list[str]:
    """첫 변경 뒤 env의 처음 해시를 아무도 모르는 값의 해시로 바꾼다. 관문을 지나지 않는 배포에서도 옛 비밀번호가 통하지 않는다."""

    _require_root()
    host = host or Host(name)
    version = host.version(host.image(None))
    if version < 1:
        raise UiPasswordError("아직 비밀번호를 바꾸지 않았다(버전 0). 처음 해시가 유일한 로그인 값이다")
    host.write({host.app.hash_key: _hash(secrets.token_urlsafe(48))})
    return [f"{host.env_file}의 {host.app.hash_key}를 폐기했다(저장소 버전 {version})",
            f"{host.app.title} 관리 화면을 한 번 다시 만들어 반영한다"]


# ── 백업 ─────────────────────────────────────────────────────────────────────

BACKUP_ROLE: Final = "ui_password"


def backup_root() -> Path:
    base = os.environ.get("KTDM_BACKUP_ROOT", "").strip()
    return (Path(base) if base else Path.home() / "backups") / BACKUP_ROLE


def backup(*, keep: int, docker: Docker | None = None) -> list[str]:
    """이 호스트에서 켠 앱의 저장소를 모두 일관된 사본으로 뜬다. 한 앱이 실패해도 나머지는 뜨고, 끝에 실패로 알린다."""

    if keep < 1:
        raise UiPasswordError("--keep은 1 이상이어야 한다")
    docker = docker or Docker()
    root = backup_root()
    report, failed = [], []
    for app in rotation.APPS:
        try:
            record = rotation.enabled_record(app)
            if record is None:
                continue
            report.append(_backup_one(app, record, docker, root, keep))
        except (UiPasswordError, OSError, ValueError, KeyError) as exc:
            failed.append(f"{app.title}: {exc if isinstance(exc, UiPasswordError) else type(exc).__name__}")
    if failed:
        raise UiPasswordError("; ".join([*report, *(f"백업 실패 — {item}" for item in failed)]))
    return report or ["켠 앱이 없다"]


def _backup_one(app: RotationApp, record: Mapping[str, Any], docker: Docker, root: Path, keep: int) -> str:
    volume = str(record["volume"])
    if not docker.volume_exists(volume):
        raise UiPasswordError(f"볼륨 {volume}이 없다")
    found = docker.call("container", "ls", "--all", "--no-trunc", "--filter", f"volume={volume}", "--format", "{{.Image}}")
    # 켤 때의 이미지는 정리됐을 수 있다. 지금 볼륨을 쓰는 컨테이너의 이미지가 먼저다.
    images = found.stdout.decode("utf-8", "replace").split() if found.returncode == 0 else []
    result = docker.node(images[0] if images else str(record["image"]), _BACKUP, app.store, volume=(volume, app.root))
    if result.returncode:
        raise UiPasswordError("저장소를 읽지 못했다")
    value = json.loads(result.stdout)
    data = base64.b64decode(value["data"], validate=True)
    stamp = int(time.time())
    base = root / f"{app.app}-{stamp}"
    # 백업에는 비밀번호 해시가 있다. 다른 백업과 달리 공유 그룹에도 열지 않는다.
    atomic_write_bytes(base.with_suffix(".sqlite"), data, mode=0o600, directory_mode=0o700)
    atomic_write_json(base.with_suffix(".json"), {
        "app": app.app, "version": int(value["version"]), "created_at": stamp, "bytes": len(data),
        "sha256": hashlib.sha256(data).hexdigest()}, mode=0o600)
    kept = sorted(root.glob(f"{app.app}-*.sqlite"), key=lambda path: int(path.stem.rpartition("-")[2]), reverse=True)
    for old in kept[keep:]:
        old.with_suffix(".json").unlink(missing_ok=True)
        old.unlink()
    return f"{app.title}: {base.name}.sqlite(버전 {value['version']}, {min(len(kept), keep)}개 보관)"


def restore(name: str, source: Path, *, image: str | None = None, host: Host | None = None) -> list[str]:
    """백업 하나를 저장소로 되돌린다. **그때의 비밀번호가 다시 통한다.** 관리 화면이 멈춰 있을 때만 한다."""

    _require_root()
    host = host or Host(name, absent_ok=image is not None)
    if host.live is not None and host.live.get("State", {}).get("Running") is not False:
        raise UiPasswordError(f"{host.container}가 실행 중이다. 먼저 멈춘다")
    data = source.read_bytes()
    try:
        manifest = json.loads(source.with_suffix(".json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise UiPasswordError(f"{source.with_suffix('.json')}을 읽지 못했다") from None
    if manifest.get("app") != host.app.app or manifest.get("sha256") != hashlib.sha256(data).hexdigest():
        raise UiPasswordError("다른 앱의 백업이거나 내용이 목록과 다르다")
    image = host.image(image)
    owner = _open_directory(host, image, empty=False)
    script = """
const fs=require("node:fs"),path=process.argv[1],temporary=path+".restore";
process.umask(0o077);fs.rmSync(temporary,{force:true});
const file=fs.openSync(temporary,"wx",0o600);fs.writeFileSync(file,fs.readFileSync(0));fs.fsyncSync(file);fs.closeSync(file);
for(const suffix of ["-wal","-shm","-journal"]) fs.rmSync(path+suffix,{force:true});
fs.renameSync(temporary,path);
"""
    if host.docker.node(image, script, host.app.store, volume=(host.volume, host.app.root), readonly=False, user=owner,
                        input=data).returncode:
        raise UiPasswordError("백업을 저장소에 쓰지 못했다")
    return [f"볼륨 {host.volume}을 백업 {source.name}(버전 {host.version(image)})으로 되돌렸다",
            "이 백업을 뜬 때의 비밀번호가 다시 통한다. 그 비밀번호를 폐기했다면 화면을 띄우고 바로 바꾼다"]
