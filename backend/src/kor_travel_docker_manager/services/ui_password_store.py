"""앱 관리 화면 비밀번호 저장소의 준비·켜기·끄기·백업과, 배포 전 관문(docs/ui-password.md).

첫 변경 뒤에는 저장소가 유일한 비밀번호다. 저장소 경로나 볼륨이 빠진 채 다시 배포하면 앱은 env의 **처음 해시**로 로그인을
받으므로 폐기한 비밀번호가 되살아난다. 그래서

- 켠 앱은 이 호스트에 기록한다(`ui_password_rotation.enabled_record`, 비밀 없음). `problems`가 Manager의 모든 compose 변경 앞에서
  (`h1_preflight.assert_render_capabilities`) 렌더에 경로와 볼륨이 있고, 볼륨 안의 저장소를 **새로 띄울 이미지가** 읽을 수 있는지 본다.
- 켠 기록이 없어도 경로 변수나 저장소에 켰던 흔적이 있으면 켠 앱으로 본다. 기록은 경로보다 먼저 쓴다.
- 사라진 저장소를 `prepare`가 다시 만들지 않는다. 백업에서 복구하거나 비밀번호를 새로 정한다(`reset`).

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
import unicodedata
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
#: 폐기한 처음 해시의 salt. 형식은 맞지만 원문이 없는 해시라 어떤 비밀번호도 통하지 않는다. 표시가 값 안에 있어 따로 기록하지 않아도 잃지 않는다.
_RETIRED_SALT: Final = "retired-initial-hash-000"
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
  const many=db.prepare("SELECT 1 FROM sqlite_master WHERE type='table' AND name='account'").get();
  const others=many?db.prepare("SELECT count(*) AS n FROM account WHERE first=0").get().n:0;
  out(others?{version:row.version,others}:{version:row.version});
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
# 볼륨에 바로 만들면 중간에 끊겼을 때 반쯤 만든 파일이 남는다. 컨테이너 안에서 완성해 내보내고 `_INSTALL`로 한 번에 넣는다.
_INITIALIZE: Final = """
process.umask(0o077);
const {readFileSync}=await import("node:fs");
const {initializePasswordStore}=await import("@kor-travel/ui/admin-password-rotation");
initializePasswordStore("/tmp/new.sqlite",process.argv[1]);
console.log(readFileSync("/tmp/new.sqlite").toString("base64"));
"""
# 볼륨에 넣기 전에 표준 입력의 저장소를 컨테이너 안의 임시 파일로 두고 `_CHECK`를 그대로 돌린다.
_CANDIDATE: Final = "/tmp/candidate/password.sqlite"
_CHECK_CANDIDATE: Final = f"""
{{const fs=require("node:fs");fs.mkdirSync("/tmp/candidate",{{mode:0o700}});
fs.writeFileSync("{_CANDIDATE}",fs.readFileSync(0),{{mode:0o600}});}}
{_CHECK}"""
_INCOMING: Final = ".incoming"
_INSTALL: Final = f"""
const fs=require("node:fs"),path=process.argv[1],temporary=path+"{_INCOMING}";
process.umask(0o077);fs.rmSync(temporary,{{force:true}});
const file=fs.openSync(temporary,"wx",0o600);fs.writeFileSync(file,fs.readFileSync(0));fs.fsyncSync(file);fs.closeSync(file);
for(const suffix of ["-wal","-shm","-journal"]) fs.rmSync(path+suffix,{{force:true}});
fs.renameSync(temporary,path);
"""
# 깨진 저장소와 저널을 이름만 바꾼 0600 사본으로 남긴다. 있던 파일은 덮지 않는다.
_KEEP: Final = """
const fs=require("node:fs"),{dirname}=require("node:path"),[path,name]=process.argv.slice(1),dir=dirname(path);
process.umask(0o077);const {uid,gid}=fs.statSync(dir);
for(const suffix of ["","-journal","-wal","-shm"]) if(fs.existsSync(path+suffix)){
  const copy=dir+"/"+name+suffix;fs.writeFileSync(copy,fs.readFileSync(path+suffix),{flag:"wx",mode:0o600});fs.chownSync(copy,uid,gid);
}
"""
# 저장소의 사본을 고쳐 내보낸다. 볼륨에는 쓰지 않는다. 앱이 비정상 종료해 남긴 저널도 함께 옮겨야 SQLite가 되살린다.
# `hash`가 있으면 첫 계정을 그 비밀번호로 되살리고, 없으면 모든 로그인을 끝낸다. 표는 `@kor-travel/ui`의 admin-accounts와
# admin-password-rotation이 만든다. 모양이 다르면 오류로 끝나고 아무것도 바뀌지 않는다.
# 서버 시계가 앞섰다가 돌아와 미래로 남은 시각은 지금으로 되돌린다. 남아 있으면 새 로그인이 거절된다.
_EDIT: Final = r"""
const fs=require("node:fs"),{DatabaseSync}=require("node:sqlite");
const [path,actor]=process.argv.slice(1),copy="/tmp/store.sqlite";
const {hash,data}=JSON.parse(fs.readFileSync(0,"utf8"));
const out=(value)=>{console.log(JSON.stringify(value));process.exit(0)};
process.umask(0o077);
if(data) fs.writeFileSync(copy,Buffer.from(data,"base64"));
else{
  if(!fs.existsSync(path)||!fs.statSync(path).size) out({error:"missing"});
  // copyFile은 소유자까지 옮겨 SQLite가 쓰기를 거절한다. 내용만 옮긴다.
  for(const suffix of ["","-journal","-wal","-shm"]) if(fs.existsSync(path+suffix)) fs.writeFileSync(copy+suffix,fs.readFileSync(path+suffix));
}
let db,row;
try{
  db=new DatabaseSync(copy);
  if(Object.values(db.prepare("PRAGMA integrity_check").get())[0]!=="ok") throw 0;
  row=db.prepare("SELECT actor,version FROM credential").get();
  if(!row) throw 0;
}catch{out({error:"unreadable"})}
if(row.actor!==actor) out({error:"actor"});
const at=Math.floor(Date.now()/1000);
const many=db.prepare("SELECT 1 FROM sqlite_master WHERE type='table' AND name='account'").get()!==undefined;
db.exec("BEGIN IMMEDIATE");
db.prepare("UPDATE audit SET at=?1 WHERE at>?1").run(at);
if(many) db.prepare("UPDATE account SET valid_from=?1 WHERE valid_from>?1").run(at+1);
if(hash){
  db.prepare("UPDATE credential SET hash=?,version=version+1").run(hash);
  if(many){
    const first=db.prepare("SELECT username,roles FROM account WHERE first=1").get();
    const roles=[...new Set(["admin",...JSON.parse(first.roles)])];
    db.prepare("UPDATE account SET active=1,temporary_version=NULL,temporary_until=NULL,roles=?,valid_from=? WHERE first=1")
      .run(JSON.stringify(roles),at+1);
    db.prepare("INSERT INTO account_event(at,actor,target,action) VALUES(?,'Manager',?,'reset')").run(at,first.username);
  }
}else if(many) db.prepare("UPDATE account SET valid_from=?").run(at+1);
// 계정 표가 없는 저장소의 로그인은 마지막으로 바꾼 시각이 끝낸다. 버전 0에는 그 시각이 없다.
if(hash||(!many&&row.version>0))
  db.prepare("INSERT INTO audit(actor,version,at,outcome) VALUES(?,?,?,'changed')").run(actor,row.version,at);
db.exec("COMMIT");
const others=many?db.prepare("SELECT count(*) AS n FROM account WHERE first=0").get().n:0;
db.close();
out({others,ended:many||row.version>0,data:fs.readFileSync(copy).toString("base64")});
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


#: 멈춘 컨테이너는 만들 때의 환경을 그대로 갖고 있다. 그대로 띄우면 env 파일에서 바꾼 값이 들어가지 않는다.
_RECREATE: Final = "docker start로 띄우지 않는다. 옛 처음 비밀번호가 다시 통할 수 있다(docs/ui-password.md §5)"


class UiPasswordError(RuntimeError):
    """준비되지 않았거나 안전하지 않은 상태. 문구에 비밀을 넣지 않는다."""


def _runner(argv: Sequence[str], *, env: Mapping[str, str] | None = None,
            input: bytes | None = None) -> subprocess.CompletedProcess[Any]:
    return subprocess.run(list(argv), capture_output=True, input=input, check=False, timeout=_TIMEOUT_SECONDS,
                          env=dict(env) if env is not None else None)


class Docker:
    """대상 daemon 하나에 대한 읽기·일회용 컨테이너 호출."""

    def __init__(self, prefix: Sequence[str] = ("docker",), *, env: Mapping[str, str] | None = None,
                 runner: Runner | None = None) -> None:
        self._prefix, self._env, self._run = list(prefix), env, runner or _runner

    def call(self, *argv: str, input: bytes | None = None) -> subprocess.CompletedProcess[Any]:
        try:
            return self._run([*self._prefix, *argv], env=self._env, input=input)
        except (OSError, subprocess.SubprocessError) as exc:
            raise UiPasswordError(f"docker {argv[0]} 호출이 실패했다({type(exc).__name__})") from None

    def image_id(self, image: str) -> str | None:
        found = self.call("image", "inspect", "--format", "{{.Id}}", image)
        return found.stdout.decode("ascii", "replace").strip() if found.returncode == 0 else None

    def has_route(self, app: RotationApp, image: str) -> bool | None:
        """이미지에 비밀번호 변경 기능이 있는가. 이미지를 돌려 보지 못하면 None이다."""

        script = "process.exit(require('node:fs').existsSync(process.argv[1])?0:3)"
        return {0: True, 3: False}.get(self.node(image, script, app.route).returncode)

    def volume_exists(self, name: str) -> bool:
        return self.call("volume", "inspect", name).returncode == 0

    def node(self, image: str, script: str, *arguments: str, volume: tuple[str, str] | None = None,
             readonly: bool = True, module: bool = False, user: str | None = None,
             input: bytes | None = None) -> subprocess.CompletedProcess[Any]:
        """`image`의 node로 script를 한 번 돌린다. 네트워크가 없고 이미지를 받지 않는다."""

        # 표준 출력에 해시나 저장소가 실릴 수 있다. daemon 로그에 남기지 않는다.
        argv = ["run", "--rm", "--network", "none", "--log-driver", "none", "--pull", "never", "--workdir", "/app"]
        if input is not None:
            argv.append("--interactive")
        if user is not None:
            argv += ["--user", user]
        if volume is not None:
            name, target = volume
            argv += ["--mount", f"type=volume,src={name},dst={target},volume-nocopy" + (",readonly" if readonly else "")]
        argv += ["--entrypoint", "node", image, *(["--input-type=module"] if module else []), "-e", script, *arguments]
        return self.call(*argv, input=input)

    def store(self, app: RotationApp, image: str, volume: str, actor: str, *, any_image: bool = False) -> dict[str, Any]:
        """`{"version": n}` 또는 `{"error": <_PROBLEM 이름>}`. 볼륨이 있는 것을 확인한 뒤에만 부른다(run이 만들지 않게).

        `any_image`면 이미지에 변경 기능이 있는지는 보지 않는다(저장소의 버전만 알면 될 때).
        """

        route = "/" if any_image else app.route
        return _checked(self.node(image, _CHECK, route, app.store, actor, volume=(volume, app.root)))

    def candidate(self, app: RotationApp, image: str, data: bytes, actor: str) -> dict[str, Any]:
        """볼륨에 넣을 저장소 파일을 `store`와 같은 기준으로 본다."""

        return _checked(self.node(image, _CHECK_CANDIDATE, app.route, _CANDIDATE, actor, input=data))

    def edit(self, app: RotationApp, image: str, actor: str, *, volume: str | None = None, data: bytes | None = None,
             hashed: str | None = None) -> dict[str, Any]:
        """`volume`의 저장소나 `data`를 `_EDIT`로 고친 사본. 못 쓰는 저장소면 `{"error": …}`, 고치지 못하면 예외다."""

        payload = {"hash": hashed, "data": None if data is None else base64.b64encode(data).decode("ascii")}
        # 권한이 틀어진 저장소도 읽어야 되살릴 수 있어 root로 연다. 볼륨은 읽기 전용이다.
        result = self.node(image, _EDIT, app.store, actor, volume=(volume, app.root) if volume else None, user="0",
                           input=json.dumps(payload).encode("utf-8"))
        try:
            value = json.loads(result.stdout) if result.returncode == 0 else None
        except ValueError:
            value = None
        if not isinstance(value, dict):
            raise UiPasswordError("저장소를 고치지 못했다. 지금 저장소는 그대로다")
        return value

    def volume_images(self, volume: str) -> list[str]:
        """지금 볼륨을 쓰는 컨테이너의 이미지. 이 호스트에 있고 저장소를 읽을 수 있다."""

        found = self.call("container", "ls", "--all", "--no-trunc", "--filter", f"volume={volume}", "--format", "{{.Image}}")
        return found.stdout.decode("utf-8", "replace").split() if found.returncode == 0 else []


def _checked(result: subprocess.CompletedProcess[Any]) -> dict[str, Any]:
    try:
        value = json.loads(result.stdout) if result.returncode == 0 else None
    except ValueError:
        value = None
    return value if isinstance(value, dict) else {"error": "unreadable"}


def _problem(observed: Mapping[str, Any]) -> str:
    return _PROBLEM.get(str(observed["error"]), _PROBLEM["unreadable"])


def _retired(value: str) -> bool:
    return _HASH.fullmatch(value) is not None and value.split("$")[2] == _RETIRED_SALT


def _usable(value: str) -> bool:
    """버전 0에서 로그인할 수 있는 처음 해시인가."""

    return _HASH.fullmatch(value) is not None and not _retired(value)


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
    volume = _mounted_volume(app, service, document, project)
    if path is None:
        needed: bool | None = app.required
        if record is None and app.switched:
            needed = docker.has_route(app, str(service.get("image") or ""))
            if needed is None:
                return "이미지에 비밀번호 변경 기능이 있는지 확인하지 못했다. 그 이미지가 이 서버에 있는지 본다"
        if record is None and not needed:
            return _left_store_problem(app, env, docker, volume or (f"{project}_{app.volume_suffix}" if project else None), service)
        if record is None and app.switched:
            return f"이 이미지는 관리자 비밀번호 저장소가 있어야 한다. ktdctl ui-password prepare {app.app}부터 한다"
        return f"켠 앱인데 배포 구성에 {app.store_env}가 없다. 이대로 띄우면 처음 비밀번호가 다시 통한다"
    if path != app.store:
        return f"{app.store_env}는 {app.store}여야 한다. 끄려면 비우지 말고 줄을 지운다"
    if record is None:
        return f"{app.store_env}가 있는데 켠 기록이 없다. ktdctl ui-password enable {app.app} 명령을 다시 한다"
    if volume is None:
        return f"{app.root}에 쓰기 가능한 전용 볼륨이 없다"
    if record["volume"] != volume:
        return f"볼륨이 켤 때와 다르다({record['volume']} → {volume})"
    if not docker.volume_exists(volume):
        return f"볼륨 {volume}이 없다. 새로 만들지 말고 백업에서 복구한다"
    image = service.get("image")
    if not isinstance(image, str) or not image:
        return "이미지가 지정되지 않았다"
    # 켤 때 돌던 이미지는 변경 기능이 없어도 된다. 저장소와 볼륨은 똑같이 본다.
    previous = record.get("previous_image")
    going_back = previous is not None and docker.image_id(image) == previous
    observed = docker.store(app, image, volume, _actor(app, env), any_image=going_back)
    if "error" in observed:
        return _problem(observed)
    empty = [name for name in app.secrets if not going_back and not (env.get(name) or "").strip()]
    if empty:
        return f"{', '.join(empty)}가 비어 있어 관리 화면을 쓸 수 없다"
    # compose config는 `$`를 `$$`로 싣는다.
    login = next((value for key in app.login_envs if (value := (env.get(key) or "").strip())), "").replace("$$", "$")
    if observed.get("version") == 0 and not _usable(login):
        return f"아직 비밀번호를 바꾸지 않았는데 {app.login_envs[0]}에 쓸 수 있는 해시가 없어 아무도 로그인할 수 없다"
    return None


def _actor(app: RotationApp, env: Mapping[str, str | None]) -> str:
    return (env.get(app.user_env) or "admin").strip()


def _left_store_problem(app: RotationApp, env: Mapping[str, str | None], docker: Docker, volume: str | None,
                        service: Mapping[str, Any]) -> str | None:
    """켜지 않은 앱이라도 저장소의 비밀번호가 이미 바뀌었으면(끈 뒤 재생성 전에 바꾼 경우) 경로 없이 띄우지 않는다."""

    if volume is None or not docker.volume_exists(volume):
        return None
    observed: Mapping[str, Any] = {"error": "unreadable"}
    for image in dict.fromkeys([*docker.volume_images(volume), str(service.get("image") or "")]):
        if image:
            observed = docker.store(app, image, volume, _actor(app, env), any_image=True)
        if observed.get("error") != "unreadable":
            break
    if observed.get("version") == 0 or observed.get("error") == "missing":
        return None  # 볼륨만 있고 저장소가 없는 것이 켜기 전의 보통 모양이다.
    if "error" in observed:
        return f"배포 구성에 {app.store_env}가 없는데 볼륨 {volume}의 저장소 버전을 확인하지 못했다. {_problem(observed)}"
    return (f"배포 구성에 {app.store_env}가 없는데 저장소의 비밀번호는 이미 바뀌었다(버전 {observed['version']}). 이대로 띄우면 처음 "
            f"비밀번호가 다시 통한다. ktdctl ui-password enable {app.app} 명령을 다시 한다")


def problems(document: Mapping[str, Any], services: Iterable[str], *, docker: Docker | None = None,
             project: str | None = None) -> list[str]:
    """만들 서비스 가운데 비밀번호 저장소가 준비되지 않은 앱. 켜지 않은 앱은 남은 저장소의 버전만 본다."""

    docker = docker or Docker()
    rendered = document.get("services") or {}
    found: list[str] = []
    for name in services:
        app = rotation.BY_SERVICE.get(name)
        service = rendered.get(name)
        if app is None or not isinstance(service, Mapping):
            continue
        if rotation.in_use(app, _environment(service)) is not app:
            continue  # 관리 화면을 뺀 공개 웹. 저장소는 관리 웹이 쓰고, 빠져야 할 값은 `pinvi_admin_login`이 본다.
        try:
            problem = _service_problem(app, service, document, docker, project)
        except UiPasswordError as exc:
            problem = str(exc)
        if problem is not None:
            found.append(f"{app.title}: {problem}" + (f". {app.note}" if app.note else ""))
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
        self.env_file, project = _deployment(app, config)
        self.raw = app.raw_env_file is not None
        if app is rotation.BY_APP["pinvi"]:
            self.app = app = rotation.in_use(app, self.values())
        self.container = rotation.container_name(app, config)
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
        return _env_values(self.env_file, raw=self.raw)

    @property
    def actor(self) -> str:
        """저장소의 첫 계정. 켠 앱은 컨테이너가, 아직 켜지 않은 앱은 다음 배포가 쓸 env 파일이 맞다."""

        file, live = self._usernames()
        return (live or file if self.was_enabled() else file or live) or "admin"

    def _usernames(self) -> tuple[str, str]:
        file, live = ((source.get(self.app.user_env) or "").strip() for source in (self.values(), self.live_env()))
        return file, live

    def require_one_username(self) -> None:
        """아직 켜지 않은 앱의 아이디가 env 파일과 컨테이너에서 다르면, 무엇이든 만들기 전에 멈춘다."""

        file, live = self._usernames()
        if file and live and file != live and not self.was_enabled():
            raise UiPasswordError(f"{self.env_file}와 실행 중인 컨테이너의 {self.app.user_env}가 다르다. "
                                  "맞는 값을 env 파일에 두고 관리 화면을 다시 만든 뒤 한다. 바꾼 것은 없다")

    @property
    def initial(self) -> str:
        """env 파일의 처음 로그인 값."""

        return self.values().get(self.app.hash_key, "").strip().replace("$$", "$")

    def was_enabled(self) -> bool:
        """켠 적이 있는가. 켜는 중에 끊기거나 기록을 잃어도 경로와 폐기한 해시가 남는다."""

        return (rotation.enabled_record(self.app) is not None or self.app.store_env in self.values()
                or self.app.store_env in self.live_env() or _retired(self.initial))

    def require_stopped(self) -> None:
        if self.live is not None and self.live.get("State", {}).get("Running") is not False:
            raise UiPasswordError(f"{self.container}가 실행 중이다. 먼저 멈춘다"
                                  + (f". 멈춰 있는 동안 {self.app.shares}도 열리지 않는다" if self.app.shares else ""))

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
        # 이름이 `.env.*`이어야 저장소의 무시 규칙에 걸린다. 앞서 끊긴 명령이 남긴 것은 버린다(호출자가 Manager 변경 잠금을 쥔다).
        temporary = path.with_name(f"{path.name}.ui-password.tmp")
        temporary.unlink(missing_ok=True)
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
            raise UiPasswordError(_problem(observed))
        return int(observed["version"])


def _env_values(path: Path, *, raw: bool) -> dict[str, str]:
    text = path.read_text(encoding="utf-8")
    if raw:
        return dict(line.split("=", 1) for line in text.splitlines() if "=" in line and not line.startswith("#"))
    from io import StringIO

    return {key: value or "" for key, value in dotenv_values(stream=StringIO(text), interpolate=False).items()}


def path_declared(app: RotationApp, config: Mapping[str, Any]) -> bool:
    """배포 env 파일에 저장소 경로가 있는가. 켠 기록이 사라진 앱을 알아본다."""

    path = _deployment(app, config)[0]
    try:
        return app.store_env in _env_values(path, raw=app.raw_env_file is not None)
    except FileNotFoundError:
        return False


def _deployment(app: RotationApp, config: Mapping[str, Any]) -> tuple[Path, str]:
    """(배포 env 파일, compose project)."""

    from kor_travel_docker_manager import service_release_cli
    from kor_travel_docker_manager.services.compose_service import get_env_path

    if app.group is None:
        return Path(get_env_path()), "kor-travel-docker-manager"
    group = service_release_cli._declaration(app.target, dict(config))["groups"][app.group]
    return Path(group["working_dir"]) / (app.raw_env_file or group["env_file"] or ".env"), str(group["project"])


def _assert_recreatable(host: Host) -> None:
    """이 앱을 지금 다시 만들 수 있는지 바꾸기 전에 본다. 못 만드는 상태에서 env와 기록만 바뀌면 켜다 만 앱이 남는다."""

    from kor_travel_docker_manager import service_release_cli

    if host.live is not None:
        service_release_cli.assert_recreatable(host.app.target, host.app.service)


def _require_root() -> None:
    if os.geteuid() != 0:
        raise UiPasswordError("root로 실행한다")


def _encode(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")


def _hash(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, _ITERATIONS)
    return f"pbkdf2_sha256${_ITERATIONS}${_encode(salt)}${_encode(digest)}"


def _verified_hash(host: Host, module_image: str, password: str) -> str:
    hashed = _hash(password)
    checked = host.docker.node(module_image, _VERIFY_HASH, module=True,
                               input=json.dumps({"password": password, "hash": hashed}).encode("utf-8"))
    if checked.returncode != 0:
        raise UiPasswordError("만든 해시를 앱의 검증 모듈이 받지 않았다")
    return hashed


def _ask_password() -> str:
    if not sys.stdin.isatty():
        return sys.stdin.readline().rstrip("\n")
    first = getpass.getpass("관리자 비밀번호(화면에 보이지 않는다): ")
    if first != getpass.getpass("다시: "):
        raise UiPasswordError("두 입력이 다르다")
    return first


def _new_password(ask: Callable[[], str]) -> str:
    """새로 정하는 비밀번호. 화면의 변경 기능과 같은 기준을 쓰고, 눈에 보이지 않는 제어 문자는 모두 막는다."""

    password = ask()
    # 읽을 수 없는 바이트는 surrogate로 들어온다. UTF-8 길이를 재기 전에 거른다.
    if any(unicodedata.category(character) in {"Cc", "Cs"} for character in password):
        raise UiPasswordError("새 비밀번호에 제어 문자나 읽을 수 없는 문자가 있다")
    if not password.strip() or len(password) < 12 or len(password.encode("utf-8")) > 1024:
        raise UiPasswordError("새 비밀번호는 12자 이상, UTF-8로 1024바이트 이하여야 한다")
    if password.startswith("pbkdf2_sha256$"):
        raise UiPasswordError("새 비밀번호를 평문으로 준다")
    return password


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
            password = password or _new_password(ask)
        else:
            # 지금 통하는 값은 컨테이너의 것이다. 파일이 다르면 어느 쪽이 맞는지 여기서 정하지 않는다.
            live = host.live_env()
            if password != next((live[key] for key in app.login_envs if live.get(key)), ""):
                raise UiPasswordError(f"{host.env_file}의 비밀번호가 실행 중인 컨테이너와 다르다. 먼저 맞춘다")
        if not password or password.startswith("pbkdf2_sha256$"):
            raise UiPasswordError(f"{app.hash_key}로 바꿀 평문이 없다")
        changes[app.hash_key] = _verified_hash(host, module_image, password)
        message = "현재 비밀번호의 해시를 넣었다"
    if changes:
        host.write(changes)
    return f"{message}({', '.join(sorted(changes)) or '바꾼 것 없음'})"


def prepare(name: str, *, image: str | None = None, module_image: str | None = None,
            host: Host | None = None, ask: Callable[[], str] = _ask_password) -> list[str]:
    """해시·볼륨·저장소를 준비하고 확인한다. 다시 돌려도 안전하고, 있는 저장소는 바꾸지 않는다. 기능을 켜지는 않는다."""

    _require_root()
    host = host or Host(name)
    host.require_one_username()
    image = host.image(image)
    module_image = _require_modules(host, image, module_image)
    enabled = host.was_enabled()
    observed = host.store(image)
    if enabled and observed.get("error") == "missing":
        raise UiPasswordError(f"켰던 앱인데 {_PROBLEM['missing']}. 백업이 없으면 비밀번호를 새로 정한다(reset)")
    if "error" in observed and observed["error"] != "missing":
        raise UiPasswordError(_problem(observed))
    if not enabled:
        _assert_recreatable(host)
    report = [_ensure_hash(host, module_image, ask)]
    if observed.get("error") == "missing":
        _install(host, image, _new_store(host, module_image), empty=True)
        report.append(f"볼륨 {host.volume}에 저장소를 만들었다")
    else:
        report.append(f"볼륨 {host.volume}에 저장소가 이미 있어 그대로 뒀다")
    report.append(f"확인했다: 버전 {host.version(image)}")
    return report


def _require_modules(host: Host, image: str, module_image: str | None) -> str:
    """배포할 이미지에 변경 기능이 있고, 해시와 저장소를 만들 모듈을 쓸 수 있는지 본다. 모듈이 있는 이미지를 돌려준다."""

    docker, module_image = host.docker, module_image or image
    if not docker.has_route(host.app, image):
        raise UiPasswordError(_PROBLEM["route"])
    if docker.node(module_image, 'await import("@kor-travel/ui/admin-password-rotation")', module=True).returncode:
        raise UiPasswordError("이미지에 저장소를 만드는 공용 모듈이 없다. --module-image로 모듈이 있는 관리 화면 이미지를 준다")
    return module_image


def _new_store(host: Host, module_image: str) -> bytes:
    made = host.docker.node(module_image, _INITIALIZE, host.actor, module=True)
    if made.returncode:
        raise UiPasswordError("저장소를 만들지 못했다")
    return base64.b64decode(made.stdout, validate=False)


def _install(host: Host, image: str, data: bytes, *, empty: bool) -> None:
    """확인한 저장소를 볼륨에 한 번에 넣는다. 끊기면 있던 저장소가 그대로 남는다."""

    observed = host.docker.candidate(host.app, image, data, host.actor)
    if "error" in observed:
        raise UiPasswordError(f"넣을 저장소가 올바르지 않다. 지금 저장소는 그대로다: {_problem(observed)}")
    owner = _open_directory(host, image, empty=empty)
    if host.docker.node(image, _INSTALL, host.app.store, volume=(host.volume, host.app.root), readonly=False, user=owner,
                        input=data).returncode:
        raise UiPasswordError("저장소를 볼륨에 쓰지 못했다")


def _keep_broken(host: Host, image: str) -> str:
    """읽지 못한 저장소를 덮기 전에 같은 볼륨에 0600 사본으로 남기고 그 이름을 돌려준다. 남기지 못하면 멈춘다."""

    kept = f"{PurePosixPath(host.app.store).name}.broken-{int(time.time())}"
    if host.docker.node(image, _KEEP, host.app.store, kept, volume=(host.volume, host.app.root), readonly=False,
                        user="0").returncode:
        raise UiPasswordError("읽지 못한 저장소의 사본을 남기지 못했다. 지금 저장소는 그대로다")
    return kept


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
    # 앞서 끊긴 `_INSTALL`이 남긴 임시 파일은 내용으로 치지 않는다.
    script = """
const fs=require("node:fs"),[root,dir,owner,empty,ours]=process.argv.slice(1),[uid,gid]=owner.split(":").map(Number);
const extra=fs.readdirSync(root).filter((name)=>root+"/"+name!==dir);
if(empty==="1"&&(extra.length||(fs.existsSync(dir)&&fs.readdirSync(dir).some((name)=>name!==ours)))) process.exit(4);
fs.mkdirSync(dir,{recursive:true,mode:0o700});fs.chmodSync(dir,0o700);fs.chownSync(dir,uid,gid);
"""
    made = docker.node(image, script, app.root, str(PurePosixPath(app.store).parent), owner, "1" if empty else "0",
                       PurePosixPath(app.store).name + _INCOMING,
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
    host.require_one_username()
    app = host.app
    image = host.image(image)
    version = host.version(image)
    if version == 0 and not _usable(host.initial):
        raise UiPasswordError(f"{app.hash_key}에 쓸 수 있는 해시가 없다. 먼저 prepare를 한다")
    if not host.was_enabled():
        _assert_recreatable(host)
    # 기록이 먼저다. 여기서 끊기면 관문이 배포를 막고, 이 명령을 다시 하면 이어진다. 반대 순서면 켠 앱인 줄 아무도 모른다.
    record = {"app": app.app, "volume": host.volume, "store": app.store, "image": image, "enabled_at": int(time.time())}
    known = rotation.enabled_record(app)
    previous = known.get("previous_image") if known is not None else None
    if app.switched and known is None and host.live is not None and host.docker.has_route(app, str(host.live["Image"])) is False:
        previous = str(host.live["Image"])
    if previous is not None:
        record["previous_image"] = previous
    _write_record(app, record)
    if app is rotation.PINVI_SPLIT:
        written = "켠 것으로 기록했다"  # 경로는 관리 웹의 compose에 있다. env 파일에 넣으면 공개 웹이 받아 뜨지 않는다.
    else:
        host.write({app.store_env: app.store})
        written = f"{host.env_file}에 {app.store_env}를 넣고 켠 것으로 기록했다"
    return [f"{written}(버전 {version})",
            *([f"되돌릴 수 있는 이전 이미지: {previous}. 되돌릴 일이 없어지면 ktdctl ui-password forget-previous {app.app}을 한다"]
              if previous else []),
            f"이제 {app.title} 관리 화면을 다시 만든다. 명령은 docs/ui-password.md에 있다"]


def _write_record(app: RotationApp, record: Mapping[str, Any]) -> None:
    atomic_write_json(rotation.RECORD_ROOT / f"{app.app}.json", dict(record), mode=0o644, directory_mode=0o755)


def forget_previous(name: str, *, host: Host | None = None) -> list[str]:
    """켤 때 돌던 이전 이미지로 되돌리는 것을 막는다. 그 이미지로는 더 로그인할 수 없게 되기 전에 한다."""

    _require_root()
    host = host or Host(name)
    app = host.app
    record = rotation.enabled_record(app)
    if record is None:
        raise UiPasswordError("켠 기록이 없다")
    if record.get("previous_image") is None:
        return [f"{app.title}에 허용한 이전 이미지가 없다. 바꾼 것이 없다"]
    if not host.docker.has_route(app, host.image(None)):
        raise UiPasswordError("지금 이전 이미지로 돌고 있다. 새 이미지를 배포한 뒤에 한다")
    _write_record(app, {key: value for key, value in record.items() if key != "previous_image"})
    return [f"{app.title}은 이제 비밀번호 변경 기능이 있는 이미지로만 배포할 수 있다"]


def disable(name: str, *, host: Host | None = None) -> list[str]:
    """한 번도 바꾸지 않았을 때(버전 0)만 끈다. 그 뒤에는 끄면 폐기한 비밀번호가 살아난다."""

    _require_root()
    host = host or Host(name)
    app = host.app
    if app.required:
        raise UiPasswordError(f"{app.title}은 저장소 없이 배포하지 않는 앱이라 끌 수 없다")
    record = rotation.enabled_record(app)
    observed = host.store(host.image(None) if host.live else str((record or {}).get("image")))
    if "error" in observed:
        raise UiPasswordError(_problem(observed))
    version = int(observed["version"])
    if observed.get("others"):
        raise UiPasswordError(f"더한 계정이 {observed['others']}개 있다. 끄면 그 계정들이 로그인할 수 없으므로 끄지 않는다")
    if version != 0:
        raise UiPasswordError(f"이미 비밀번호를 바꿨다(버전 {version}). 끄면 처음 비밀번호가 다시 통하므로 끄지 않는다")
    host.write({app.store_env: None})
    (rotation.RECORD_ROOT / f"{app.app}.json").unlink(missing_ok=True)
    return [f"{host.env_file}에서 {app.store_env}를 지웠다. 저장소와 볼륨은 남겨 둔다",
            f"이제 {app.title} 관리 화면을 다시 만든다"]


def retire_initial(name: str, *, host: Host | None = None) -> list[str]:
    """첫 변경 뒤 env의 처음 해시를 원문이 없는 해시로 바꾼다. 관문을 지나지 않는 배포에서도 옛 비밀번호가 통하지 않는다."""

    _require_root()
    host = host or Host(name)
    version = host.version(host.image(None))
    if version < 1:
        raise UiPasswordError("아직 비밀번호를 바꾸지 않았다(버전 0). 처음 해시가 유일한 로그인 값이다")
    host.write({host.app.hash_key: f"pbkdf2_sha256${_ITERATIONS}${_RETIRED_SALT}${_encode(secrets.token_bytes(32))}"})
    return [f"{host.env_file}의 {host.app.hash_key}를 폐기했다(저장소 버전 {version})",
            f"{host.app.title} 관리 화면을 한 번 다시 만들어 반영한다"]


def reset(name: str, *, image: str | None = None, module_image: str | None = None, host: Host | None = None,
          ask: Callable[[], str] = _ask_password) -> list[str]:
    """첫 계정의 비밀번호를 새로 정한다. 잊었거나, 계정이 꺼졌거나, 임시 비밀번호가 만료됐을 때 쓴다.

    저장소를 남기고 첫 계정만 고친다. 더한 계정과 계정 ID, 기록은 그대로다. 저장소가 없거나 깨졌을 때만 새 비밀번호의
    해시를 env에 넣고 저장소를 버전 0으로 새로 만든다.
    """

    _require_root()
    host = host or Host(name, absent_ok=image is not None)
    host.require_stopped()
    host.require_one_username()
    image = host.image(image)
    module_image = _require_modules(host, image, module_image)
    hashed = _verified_hash(host, module_image, _new_password(ask))
    edited = (host.docker.edit(host.app, image, host.actor, volume=host.volume, hashed=hashed)
              if host.docker.volume_exists(host.volume) else {"error": "missing"})
    if edited.get("error") in {"missing", "unreadable"}:
        fresh = _new_store(host, module_image)
        kept = _keep_broken(host, image) if edited["error"] == "unreadable" else ""
        host.write({host.app.hash_key: hashed})
        _install(host, image, fresh, empty=False)
        done = (f"쓸 수 있는 저장소가 없어 {host.env_file}의 {host.app.hash_key}와 볼륨 {host.volume}의 저장소를 새로 만들었다"
                f"(버전 {host.version(image)}). 더한 계정이 있었다면 없어졌다. 그 아이디를 다른 사람에게 주지 않는다"
                + (f". 읽지 못한 저장소는 볼륨의 {kept}에 남겼다" if kept else ""))
    elif "error" in edited:
        raise UiPasswordError(_problem(edited))
    else:
        _install(host, image, base64.b64decode(edited["data"], validate=True), empty=False)
        done = (f"볼륨 {host.volume}의 첫 계정에 새 비밀번호를 넣고 그 계정의 로그인을 끝냈다(버전 {host.version(image)}). "
                f"더한 계정 {edited['others']}개는 그대로다")
    return [done, f"{host.app.title} 관리 화면을 다시 만들고 새 비밀번호로 로그인한다. {_RECREATE}", *_still_closed(host.app)]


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
    config = registry.load_targets_config()
    listed = docker.call("container", "ls", "--all", "--format", "{{.Names}}")
    if listed.returncode:
        raise UiPasswordError("컨테이너 목록을 읽지 못했다")
    containers = set(listed.stdout.decode("utf-8", "replace").split())
    report, failed = [], []
    for app in rotation.APPS:
        try:
            record = rotation.enabled_record(app)
            if record is None:
                container = rotation.container_name(app, config)
                if container in containers and rotation.store_path_set(app, docker.call("container", "inspect", container).stdout):
                    raise UiPasswordError(f"{app.store_env}가 있는데 켠 기록이 없다. ktdctl ui-password enable {app.app} 명령을 다시 한다")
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
    # 켤 때의 이미지는 정리됐을 수 있다. 지금 볼륨을 쓰는 컨테이너의 이미지가 먼저다.
    images = docker.volume_images(volume)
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
    """백업 하나를 저장소로 되돌리고 모든 로그인을 끝낸다. **그때의 비밀번호가 다시 통한다.** 관리 화면이 멈춰 있을 때만 한다."""

    _require_root()
    host = host or Host(name, absent_ok=image is not None)
    host.require_stopped()
    data = source.read_bytes()
    try:
        manifest = json.loads(source.with_suffix(".json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise UiPasswordError(f"{source.with_suffix('.json')}을 읽지 못했다") from None
    if manifest.get("app") != host.app.app or manifest.get("sha256") != hashlib.sha256(data).hexdigest():
        raise UiPasswordError("다른 앱의 백업이거나 내용이 목록과 다르다")
    image = host.image(image)
    observed = host.docker.candidate(host.app, image, data, host.actor)
    if observed.get("version") == 0 and not _usable(host.initial):
        raise UiPasswordError(f"버전 0 백업은 {host.app.hash_key}의 처음 비밀번호로 로그인하는데 그 값을 폐기했거나 해시가 아니다. "
                              "복원하면 아무도 로그인할 수 없다. 버전 1 이상의 백업을 쓰거나 비밀번호를 새로 정한다(reset)")
    if "error" not in observed:
        observed = host.docker.edit(host.app, image, host.actor, data=data)
    if "error" in observed:
        raise UiPasswordError(f"넣을 저장소가 올바르지 않다. 지금 저장소는 그대로다: {_problem(observed)}")
    kept = _keep_broken(host, image) if host.store(image).get("error") == "unreadable" else ""
    _install(host, image, base64.b64decode(observed["data"], validate=True), empty=False)
    version = host.version(image)
    ended = ("모든 로그인을 끝냈다" if observed["ended"] else
             "이 백업은 로그인을 끝낼 기록이 없다. 열려 있던 로그인은 만료될 때까지 남는다")
    accounts = ([f"더한 계정 {observed['others']}개도 그때로 돌아갔다. 로그인한 뒤 계정 목록을 보고, 껐던 계정이 켜졌으면 다시 끈다"]
                if observed["others"] else [])
    return [f"볼륨 {host.volume}을 백업 {source.name}(버전 {version})으로 되돌렸다. {ended}", *accounts,
            *([f"읽지 못한 저장소는 볼륨의 {kept}에 남겼다"] if kept else []),
            f"{host.env_file}의 처음 비밀번호로 로그인한다" if version == 0 else
            "이 백업을 뜬 때의 비밀번호가 다시 통한다. 그 비밀번호를 폐기했다면 화면을 띄우고 바로 바꾼다",
            f"이제 {host.app.title} 관리 화면을 다시 만든다. {_RECREATE}", *_still_closed(host.app)]


def _still_closed(app: RotationApp) -> list[str]:
    return [f"다시 만들 때까지 {app.shares}도 열리지 않는다. 바로 한다"] if app.shares else []
