#!/usr/bin/env python3
"""다른 앱의 관리자 비밀번호를 새 앱의 첫 값으로 넣는다. 소유자가 한 번 실행한다(docs/forest-onboarding.md §4, docs/ui-password.md §3).

    python3 scripts/seed-admin-password.py <원본 앱>@<ssh 이름> <대상 앱>@<ssh 이름>     개발 PC에서. 두 서버를 잇는다
    sudo python3 -I scripts/seed-admin-password.py <원본 앱> <대상 앱>                   두 앱이 함께 있는 서버 안에서

PinVi는 서버 안에서만 넣는다. 해시가 그 서버를 떠나지 않고, 관리자 아이디도 함께 옮긴다. 원본이 해시가 아니면 멈춘다.

원본 서버에서 지금 통하는 비밀번호를 해시로 바꾸고(평문은 그 서버를 떠나지 않는다) 대상 앱의 env 파일(0600)에만 쓴다. 해시는 두 ssh 사이의
파이프(서버 안에서는 두 프로세스 사이의 파이프)로만 지나간다. 화면, 명령 인자, 로그, 셸 기록에 값이나 해시가 남지 않는다. 값이 이미 있으면 덮어쓰지 않고 멈춘다.

두 서버에서는 이 파일을 그대로 `python3 -c`로 돌리므로 표준 라이브러리만 쓴다.
"""

import argparse
import base64
import contextlib
import hashlib
import json
import os
import re
import secrets
import shlex
import stat
import subprocess
import sys

HASH = re.compile(r"pbkdf2_sha256\$[1-9][0-9]{0,6}\$[A-Za-z0-9_-]{16,}\$[A-Za-z0-9_-]{43}")
MARK = "pbkdf2_sha256$"
#: 앱 → (관리 화면 컨테이너, 저장소 경로 변수, 계정 변수, 로그인 값 변수). Manager의 앱 표(`ui_password_rotation.APPS`)와 같은지 시험이 본다.
SOURCES = {
    "map": ("kor-travel-map-ui-latest", "KOR_TRAVEL_MAP_UI_PASSWORD_DB", "KOR_TRAVEL_MAP_UI_ADMIN_USERNAME",
            ("KOR_TRAVEL_MAP_UI_ADMIN_PASSWORD_HASH",)),
    "concierge": ("kor-travel-concierge-ui-latest", "KTC_UI_PASSWORD_DB", "KTC_ADMIN_USERNAME", ("KTC_ADMIN_PASSWORD_HASH",)),
    "geo": ("kor-travel-geo-ui-latest", "KTG_UI_PASSWORD_DB", "KTG_UI_ADMIN_USERNAME", ("KTG_UI_ADMIN_PASSWORD_HASH",)),
    "weather": ("kor-travel-weather-web-latest", "WEATHER_UI_PASSWORD_DB", "WEATHER_UI_USER",
                ("WEATHER_UI_PASSWORD_HASH", "WEATHER_UI_PASSWORD")),
    "transport": ("kor-travel-transport-transport-admin-web-1", "TRANSPORT_UI_PASSWORD_DB", "TRANSPORT_UI_USER",
                  ("TRANSPORT_UI_PASSWORD",)),
    "forest": ("kor-travel-forest-forest-admin-web-1", "FOREST_UI_PASSWORD_DB", "FOREST_UI_USER", ("FOREST_UI_PASSWORD",)),
    "pinvi": ("pinvi-web-latest", "PINVI_ADMIN_UI_PASSWORD_DB", "PINVI_ADMIN_UI_USERNAME", ("PINVI_ADMIN_UI_PASSWORD_HASH",)),
}
#: 대상 앱 → (env 파일, 해시 키). 앞의 둘은 배포 계정이, PinVi는 root가 env 파일을 갖는다. 나머지는 Manager 명령으로 고친다.
TARGETS = {
    "transport": ("/home/digitie/apps/kor-travel-transport/.env.prod", "TRANSPORT_UI_PASSWORD"),
    "forest": ("/home/digitie/apps/kor-travel-forest/.env.prod", "FOREST_UI_PASSWORD"),
    "pinvi": ("/opt/kor-travel-docker-manager/.env", "PINVI_ADMIN_UI_PASSWORD_HASH"),
}
#: 서버 안에서만 넣는 앱 → (아이디 키, 저장소 볼륨, 볼륨 안의 저장소 파일).
LOCAL = {
    "pinvi": ("PINVI_ADMIN_UI_USERNAME", "kor-travel-docker-manager_kor-travel-pinvi-ui-auth", "auth/password.sqlite"),
}
#: Manager의 배포 잠금(`trusted_install.GLOBAL_MUTATION_LOCK_PATH`). root만 열 수 있어 root가 env 파일을 갖는 앱에서만 잡는다.
LOCK = "/run/lock/kor-travel-docker-manager/global-mutation.lock"
USERNAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._@-]{0,63}")
# 변경 기능을 켠 뒤에는 저장소의 해시가 지금 비밀번호다. 버전 0이면 비어 있고 환경의 해시가 통한다.
STORED = """
const {DatabaseSync}=require("node:sqlite"),[path,user]=process.argv.slice(1);
const row=new DatabaseSync(process.env[path],{readOnly:true,timeout:5000})
  .prepare("SELECT hash FROM credential WHERE actor=?").get((process.env[user]||"admin").trim());
if(!row) process.exit(3);
process.stdout.write(row.hash??"");
"""


class Stop(Exception):
    """멈춘 이유. 값이나 해시를 넣지 않는다."""


def _docker(*argv):
    done = subprocess.run(["docker", *argv], capture_output=True, check=False)
    if done.returncode:
        raise Stop(f"docker {argv[0]} 조회가 실패했다. 원본 앱의 관리 화면이 떠 있는지 본다")
    return done.stdout.decode()


def _hash(password):
    def encode(value):
        return base64.urlsafe_b64encode(value).rstrip(b"=").decode()

    salt = secrets.token_bytes(16)
    return f"pbkdf2_sha256$600000${encode(salt)}${encode(hashlib.pbkdf2_hmac('sha256', password.encode(), salt, 600_000))}"


def read(app, with_username=""):
    """원본 서버: 지금 통하는 비밀번호의 해시를 표준 출력(파이프)에 쓴다. `with_username`이면 해시만 받고 아이디를 덧붙인다."""

    if sys.stdout.isatty():
        raise Stop("해시를 화면에 출력하지 않는다. 개발 PC에서 두 앱을 주고 실행한다")
    container, store, user, logins = SOURCES[app]
    environment = json.loads(_docker("container", "inspect", container))[0]["Config"]["Env"]
    env = dict(item.split("=", 1) for item in environment if "=" in item)
    value = _docker("exec", container, "node", "-e", STORED, store, user) if store in env else ""
    value = value or next((env[name] for name in logins if env.get(name)), "")
    if not value:
        raise Stop("원본 앱에 비밀번호가 없다")
    if not HASH.fullmatch(value):
        # 모양이 깨진 해시를 평문으로 보고 다시 해시하면 아무도 모르는 비밀번호가 된다.
        if value.startswith(MARK):
            raise Stop("원본 앱의 해시 형식이 올바르지 않다")
        if with_username:
            raise Stop("원본 앱의 비밀번호가 해시가 아니다. 원문은 옮기지 않는다")
        value = _hash(value)
    name = (env.get(user) or "admin").strip()
    if with_username and not USERNAME.fullmatch(name):
        raise Stop("원본 앱의 관리자 아이디를 옮길 수 없는 모양이다")
    sys.stdout.write(value + "\n" + (name + "\n" if with_username else ""))


def _place_line(lines, path, key, value, *, same_ok=False):
    """`key` 줄에 값을 넣는다. 다른 값이 이미 있으면 멈춘다."""

    places = [index for index, line in enumerate(lines) if re.match(rf"\s*(?:export\s+)?{key}\s*[=:]", line)]
    if len(places) > 1:
        raise Stop(f"{path}에 {key}가 두 번 있다. 하나만 남긴다")
    if places:
        current = re.split("[=:]", lines[places[0]], maxsplit=1)[1].strip()
        if current not in ("", "''", '""') and not (same_ok and current.strip("'\"") == value):
            raise Stop(f"{path}에 {key}가 이미 있다. 덮어쓰지 않았다")
    line = f"{key}='{value}'\n"  # 작은따옴표가 없으면 compose가 `$` 뒤를 변수로 읽는다.
    if places:
        lines[places[0]] = line
    else:
        if lines and not lines[-1].endswith("\n"):
            lines[-1] += "\n"
        lines.append(line)


def _no_store(app):
    """대상 앱에 이미 저장소가 있으면 멈춘다. 볼륨만 있고 비어 있는 것은 켜기 전의 보통 모양이다."""

    _, volume, store = LOCAL[app]
    if volume not in _docker("volume", "ls", "--quiet").split():
        return
    root = _docker("volume", "inspect", "--format", "{{.Mountpoint}}", volume).strip()
    if os.path.lexists(os.path.join(root, store)):
        raise Stop("대상 앱에 관리자 계정이 이미 있다. 아무것도 바꾸지 않았다")


@contextlib.contextmanager
def _deploy_lock():
    """배포나 다른 `ui-password` 명령이 같은 env 파일을 고치는 동안에는 시작하지 않는다."""

    import fcntl  # Windows 개발 PC에서도 이 파일의 앞부분은 돈다.

    try:
        os.makedirs(os.path.dirname(LOCK), mode=0o700, exist_ok=True)
        descriptor = os.open(LOCK, os.O_RDWR | os.O_CREAT | os.O_CLOEXEC | os.O_NOFOLLOW, 0o600)
    except OSError as exc:
        raise Stop(f"배포 잠금을 열지 못했다({type(exc).__name__}). root로 한다. 파일을 바꾸지 않았다") from None
    try:
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise Stop("다른 배포나 Manager 명령이 돌고 있다. 끝난 뒤 다시 한다. 파일을 바꾸지 않았다") from None
        yield
    finally:
        os.close(descriptor)


def write(app, path):
    """대상 서버: 표준 입력의 해시를 env 파일에 넣는다. 다른 줄, 소유자, 권한은 그대로다."""

    path, key = path or TARGETS[app][0], TARGETS[app][1]
    # 앞쪽 ssh가 실패하면 빈 입력이 온다. 그때는 파일을 건드리지 않는다.
    value = sys.stdin.readline().rstrip("\n")
    name = sys.stdin.readline().rstrip("\n") if app in LOCAL else ""
    if not HASH.fullmatch(value) or (app in LOCAL and not USERNAME.fullmatch(name)):
        raise Stop("원본에서 해시를 받지 못했다. 파일을 바꾸지 않았다")
    with _deploy_lock() if app in LOCAL else contextlib.nullcontext():
        _put(app, path, key, value, name)


def _put(app, path, key, value, name):
    if app in LOCAL:
        _no_store(app)
    try:
        before = os.lstat(path)
    except OSError:
        raise Stop(f"{path}가 없다. 배포 사본과 env 파일을 먼저 둔다") from None
    if not stat.S_ISREG(before.st_mode) or stat.S_IMODE(before.st_mode) != 0o600 or before.st_uid != os.geteuid():
        raise Stop(f"{path}는 실행 계정이 소유한 권한 600의 일반 파일이어야 한다")
    with open(path, encoding="utf-8", newline="") as handle:
        lines = handle.read().splitlines(keepends=True)
    _place_line(lines, path, key, value)
    if app in LOCAL:
        _place_line(lines, path, LOCAL[app][0], name, same_ok=True)
    temporary = f"{path}.ui-password-seed.tmp"  # Manager 명령의 임시 파일과 이름이 다르다. 무시 규칙(`.env.*`)에는 함께 걸린다.
    try:
        descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    except FileExistsError:
        raise Stop(f"{temporary}가 남아 있다. 다른 명령이 돌고 있지 않으면 지우고 다시 한다") from None
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="") as handle:
            handle.write("".join(lines))
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    except BaseException:
        os.unlink(temporary)
        raise
    sys.stderr.write(f"{path}에 {key}를 넣었다" + (f". {LOCAL[app][0]}도 원본과 같게 했다" if app in LOCAL else "") + "\n")


def copy(options):
    """개발 PC: 두 서버를 파이프로 잇는다. 이 프로세스는 해시를 읽지 않는다."""

    with open(__file__, encoding="utf-8") as handle:
        source = handle.read()

    def remote(where, action, *argv, **pipes):
        app, _, host = where.partition("@")
        return subprocess.Popen(["ssh", "-T", host, shlex.join(["python3", "-I", "-c", source, action, app, *argv])], **pipes)

    reader = remote(options.source, "read", stdin=subprocess.DEVNULL, stdout=subprocess.PIPE)
    writer = remote(options.target, "write", options.env_file, stdin=reader.stdout)
    reader.stdout.close()
    return 1 if writer.wait() | reader.wait() else 0


def copy_here(source, target, env_file):
    """두 앱이 있는 서버: 두 과정을 파이프로 잇는다. 이 프로세스는 해시를 읽지 않는다."""

    def run(*argv, **pipes):
        return subprocess.Popen([sys.executable, "-I", os.path.abspath(__file__), *argv], **pipes)

    reader = run("read", source, "username" if target in LOCAL else "", stdin=subprocess.DEVNULL, stdout=subprocess.PIPE)
    writer = run("write", target, env_file, stdin=reader.stdout)
    reader.stdout.close()
    return 1 if writer.wait() | reader.wait() else 0


def _place(apps):
    def check(value):
        app, _, host = value.partition("@")
        if app in apps and "@" not in value:
            return value
        if app not in apps or not host or host.startswith("-"):
            raise argparse.ArgumentTypeError(f"<앱>@<ssh 이름>이나 <앱>이어야 한다(앱: {', '.join(sorted(apps))})")
        return value

    return check


def main():
    if sys.argv[1:2] == ["read"]:
        read(*sys.argv[2:4])
        return 0
    if sys.argv[1:2] == ["write"]:
        write(sys.argv[2], sys.argv[3])
        return 0
    parser = argparse.ArgumentParser(description="다른 앱의 관리자 비밀번호를 새 앱의 첫 값으로 넣는다(소유자가 한 번).")
    parser.add_argument("source", type=_place(SOURCES), help="<원본 앱>@<ssh 이름>")
    parser.add_argument("target", type=_place(TARGETS), help="<대상 앱>@<ssh 이름>")
    parser.add_argument("--env-file", default="", help="대상 env 파일. 기본은 앱의 배포 위치다")
    options = parser.parse_args()
    here = ["@" not in place for place in (options.source, options.target)]
    if here[0] != here[1]:
        parser.error("둘 다 <앱>@<ssh 이름>이거나 둘 다 <앱>이어야 한다")
    if here[0]:
        return copy_here(options.source, options.target, options.env_file)
    if options.target.partition("@")[0] in LOCAL:
        parser.error("이 앱은 서버 안에서만 넣는다. ssh 이름 없이 그 서버에서 실행한다")
    return copy(options)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Stop as reason:
        sys.exit(f"멈췄다: {reason}")
    except Exception as error:  # noqa: BLE001 - 예외 문구에 값이 섞이지 않게 종류만 적는다.
        sys.exit(f"멈췄다: {type(error).__name__}")
