#!/usr/bin/env python3
"""소유자가 개발 PC에서 한 번 실행한다. Forest 관리 화면의 첫 비밀번호를 Transport 관리 화면과 같게 한다.

odroid에서 지금 통하는 Transport 비밀번호를 해시로 바꾸고(평문은 odroid를 떠나지 않는다) n150의 Forest env 파일(0600)에만 쓴다.
해시는 두 ssh 사이의 파이프로만 지나간다. 화면, 명령 인자, 로그, 셸 기록에 값이나 해시가 남지 않는다. Forest에 값이 이미 있으면
덮어쓰지 않고 멈춘다. 순서는 docs/forest-onboarding.md §4에 있다.

두 서버에서는 이 파일을 그대로 `python3 -c`로 돌리므로 표준 라이브러리만 쓴다.
"""

import argparse
import base64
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
KEY = "FOREST_UI_PASSWORD"
# 변경 기능을 켠 뒤에는 저장소의 해시가 지금 비밀번호다. 버전 0이면 비어 있고 환경의 해시가 통한다.
STORED = """
const {DatabaseSync}=require("node:sqlite");
const row=new DatabaseSync(process.env.TRANSPORT_UI_PASSWORD_DB,{readOnly:true,timeout:5000})
  .prepare("SELECT hash FROM credential WHERE actor=?").get((process.env.TRANSPORT_UI_USER||"admin").trim());
if(!row) process.exit(3);
process.stdout.write(row.hash??"");
"""


class Stop(Exception):
    """멈춘 이유. 값이나 해시를 넣지 않는다."""


def _docker(*argv):
    done = subprocess.run(["docker", *argv], capture_output=True, check=False)
    if done.returncode:
        raise Stop(f"Transport 관리 화면 컨테이너를 읽지 못했다(docker {argv[0]})")
    return done.stdout.decode()


def _hash(password):
    def encode(value):
        return base64.urlsafe_b64encode(value).rstrip(b"=").decode()

    salt = secrets.token_bytes(16)
    return f"pbkdf2_sha256$600000${encode(salt)}${encode(hashlib.pbkdf2_hmac('sha256', password.encode(), salt, 600_000))}"


def read(container):
    """odroid: 지금 통하는 비밀번호의 해시를 표준 출력(파이프)에 쓴다."""

    if sys.stdout.isatty():
        raise Stop("해시를 화면에 출력하지 않는다. copy로 실행한다")
    environment = json.loads(_docker("container", "inspect", container))[0]["Config"]["Env"]
    env = dict(item.split("=", 1) for item in environment if "=" in item)
    value = _docker("exec", container, "node", "-e", STORED) if "TRANSPORT_UI_PASSWORD_DB" in env else ""
    value = value or env.get("TRANSPORT_UI_PASSWORD", "")
    if not value:
        raise Stop("Transport 관리 화면에 비밀번호가 없다")
    sys.stdout.write((value if HASH.fullmatch(value) else _hash(value)) + "\n")


def write(path):
    """n150: 표준 입력의 해시를 env 파일에 넣는다. 다른 줄, 소유자, 권한은 그대로다."""

    # 앞쪽 ssh가 실패하면 빈 입력이 온다. 그때는 파일을 건드리지 않는다.
    value = sys.stdin.readline().rstrip("\n")
    if not HASH.fullmatch(value):
        raise Stop("Transport 서버에서 해시를 받지 못했다. 파일을 바꾸지 않았다")
    try:
        before = os.lstat(path)
    except OSError:
        raise Stop(f"{path}가 없다. 배포 사본과 env 파일을 먼저 둔다") from None
    if not stat.S_ISREG(before.st_mode) or stat.S_IMODE(before.st_mode) != 0o600 or before.st_uid != os.geteuid():
        raise Stop(f"{path}는 실행 계정이 소유한 권한 600의 일반 파일이어야 한다")
    with open(path, encoding="utf-8", newline="") as handle:
        lines = handle.read().splitlines(keepends=True)
    places = [index for index, line in enumerate(lines) if re.match(rf"\s*(?:export\s+)?{KEY}\s*[=:]", line)]
    if len(places) > 1:
        raise Stop(f"{path}에 {KEY}가 두 번 있다. 하나만 남긴다")
    if places and re.split("[=:]", lines[places[0]], maxsplit=1)[1].strip() not in ("", "''", '""'):
        raise Stop(f"{path}에 {KEY}가 이미 있다. 덮어쓰지 않았다")
    line = f"{KEY}='{value}'\n"  # 작은따옴표가 없으면 compose가 `$` 뒤를 변수로 읽는다.
    if places:
        lines[places[0]] = line
    else:
        if lines and not lines[-1].endswith("\n"):
            lines[-1] += "\n"
        lines.append(line)
    temporary = f"{path}.password.tmp"
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="") as handle:
            handle.write("".join(lines))
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    except BaseException:
        os.unlink(temporary)
        raise
    sys.stderr.write(f"{path}에 {KEY}를 넣었다\n")


def copy(options):
    """개발 PC: 두 서버를 파이프로 잇는다. 이 프로세스는 해시를 읽지 않는다."""

    with open(__file__, encoding="utf-8") as handle:
        source = handle.read()

    def remote(host, *argv, **pipes):
        return subprocess.Popen(["ssh", "-T", host, shlex.join(["python3", "-I", "-c", source, *argv])], **pipes)

    reader = remote(options.transport_host, "read", options.container, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE)
    writer = remote(options.forest_host, "write", options.env_file, stdin=reader.stdout)
    reader.stdout.close()
    return 1 if writer.wait() | reader.wait() else 0


def main():
    if sys.argv[1:2] == ["read"]:
        read(sys.argv[2])
        return 0
    if sys.argv[1:2] == ["write"]:
        write(sys.argv[2])
        return 0
    parser = argparse.ArgumentParser(description="Forest 관리 화면의 첫 비밀번호를 Transport와 같게 한다(소유자가 한 번).")
    parser.add_argument("transport_host", help="Transport가 도는 서버의 ssh 이름")
    parser.add_argument("forest_host", help="Forest를 띄울 서버의 ssh 이름")
    parser.add_argument("--container", default="kor-travel-transport-transport-admin-web-1")
    parser.add_argument("--env-file", default="/home/digitie/apps/kor-travel-forest/.env.prod")
    return copy(parser.parse_args())


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Stop as reason:
        sys.exit(f"멈췄다: {reason}")
    except Exception as error:  # noqa: BLE001 - 예외 문구에 값이 섞이지 않게 종류만 적는다.
        sys.exit(f"멈췄다: {type(error).__name__}")
