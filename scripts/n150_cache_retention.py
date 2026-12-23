"""N150 전용. 기본은 조회, 운영 변경은 Manager 잠금 안에서만 수행한다."""

import argparse
import hashlib
import json
import os
import re
import stat
import subprocess
import time
from datetime import datetime
from pathlib import Path
from urllib.request import ProxyHandler, Request, build_opener

from kor_travel_docker_manager.services.c6c_deployment import (
    ManagerMutationActiveError,
    manager_mutation_lock,
)

HOST = Path("/etc/kor-travel-docker-manager/cache-retention.machine-id")
VOLUMES = Path("/var/lib/docker/volumes")
RUNNER = re.compile(r"pinvi-pw-[a-z0-9][a-z0-9-]{0,39}-(npm-cache|node-modules)")
EXPORTER = "prom/node-exporter:v1.9.1@sha256:d00a542e409ee618a4edc67da14dd48c5da66726bbd5537ab2af9c1dfc442c8a"
FILTERS = ("--builder", "default", "--filter", "type=regular", "--filter", "until=240h")


def docker(*args: str) -> str:
    return subprocess.run(
        ["/usr/bin/docker", "--context", "default", *args],
        check=True,
        capture_output=True,
        timeout=60,
        text=True,
        env={"PATH": "/usr/bin:/bin", "HOME": "/root", "LANG": "C.UTF-8"},
    ).stdout.strip()


def available() -> int:
    fs = os.statvfs("/")
    return fs.f_bavail * fs.f_frsize


def graphql(query: str) -> dict:
    request = Request(
        "http://127.0.0.1:11002/graphql",
        json.dumps({"query": query}).encode(),
        {"Content-Type": "application/json"},
    )
    with build_opener(ProxyHandler({})).open(request, timeout=10) as response:
        return json.load(response)


def ready() -> bool:
    fs = os.statvfs("/")
    used = fs.f_blocks - fs.f_bfree
    if used < 4 * fs.f_bavail:
        print("skip: disk below 80%")
        return False
    io = Path("/proc/pressure/io").read_text()
    match = re.search(r"^full .*?avg60=([0-9.]+) ", io, re.MULTILINE)
    if not match or not 0 <= float(match[1]) < 15:
        print("skip: io")
        return False
    # 1.13.35보다 낮은 host는 SUSPENDED가 든 조회를 통째로 거절한다. 버전을 읽지 못하면 지우지 않는다.
    version = re.fullmatch(r"([0-9]+)\.([0-9]+)\.([0-9]+)", str((graphql("{version}").get("data") or {}).get("version")))
    if version is None:
        print("skip: dagster")
        return False
    suspended = ",SUSPENDED" if tuple(map(int, version.groups())) >= (1, 13, 35) else ""
    result = graphql(f"""{{runsOrError(filter:{{statuses:[QUEUED,NOT_STARTED,STARTING,STARTED,CANCELING{suspended}]}}){{
        ... on Runs {{ count }}}}}}""")
    count = result["data"]["runsOrError"]["count"]
    if result.get("errors") or not isinstance(count, int) or isinstance(count, bool) or count != 0:
        print("skip: dagster")
        return False
    return True


def build_ids(*filters: str) -> list[str]:
    rows = docker("buildx", "du", *FILTERS, *filters, "--format", "{{json .}}")
    ids = []
    parents = set()
    for line in rows.splitlines():
        record = json.loads(line)
        parents.update(record["Parents"] or [])
        if (
            record["Type"] == "regular"
            and record["Reclaimable"] is True
            and record["Shared"] is False
            and record["Mutable"] is False
            and re.fullmatch("[a-z0-9]{25}", record["ID"])
        ):
            ids.append(record["ID"])
    # 다른 레이어가 참조하는 부모는 다음 회차에 다시 평가한다.
    return [key for key in ids if key not in parents]


def referenced(path: Path) -> bool:
    ids = docker("ps", "-aq", "--no-trunc").split()
    if not ids:
        return True
    mounts = docker(
        "container", "inspect", "--format", "{{json .Config.Image}} {{json .Mounts}}", *ids
    )
    if len(mounts.splitlines()) != len(ids):
        return True
    for line in mounts.splitlines():
        image, entries = line.split(" ", 1)
        for mount in json.loads(entries):
            if not mount.get("Source"):
                continue
            src = Path(mount["Source"]).resolve()
            if (
                json.loads(image) == EXPORTER
                and src == Path("/")
                and not mount["RW"]
                and mount["Destination"] == "/host"
            ):
                continue  # node-exporter의 호스트 읽기 전용 관측
            if src.is_relative_to(path) or path.is_relative_to(src):
                return True
    for proc in Path("/proc").glob("[0-9]*"):
        try:
            for link in (proc / "cwd", *(proc / "fd").iterdir()):
                try:
                    if Path(os.readlink(link)).is_relative_to(path):
                        return True
                except FileNotFoundError:
                    continue
        except (FileNotFoundError, ProcessLookupError):
            continue
    return False


NPM_DIR = re.compile(
    r"_logs|_pinvi-node|_cacache(?:/tmp|/(?:content-v2(?:/sha512)?|index-v5)(?:/[0-9a-f]{2}){0,2})?"
)
NPM_FILE = re.compile(
    r"_cacache/(?:CACHEDIR\.TAG|content-v2/sha512/[a-f0-9]{2}/[a-f0-9]{2}/[a-f0-9]{124}"
    r"|index-v5/[a-f0-9]{2}/[a-f0-9]{2}/[a-f0-9]{60})|_pinvi-node/node-v[0-9.]+-linux-x64\.tar\.gz"
    r"|_logs/[0-9TZ_.-]+-debug-[0-9]+\.log|_update-notifier-last-checked|\.pinvi-runner\.lock"
)


def fail(exc: OSError):
    raise exc


def cold_tree(path: Path, cutoff: float, npm: bool) -> bool:
    def old(st: os.stat_result) -> bool:
        return st.st_dev == dev and max(st.st_ctime, st.st_mtime) < cutoff

    dev = Path("/").stat().st_dev
    if not old(path.lstat()) or path.lstat().st_uid != 0:
        return False
    marker = "_cacache/CACHEDIR.TAG" if npm else ".pinvi-install-key"
    found = False
    for root, dirs, files, fd in os.fwalk(path, onerror=fail, follow_symlinks=False):
        for name in dirs + files:
            item = os.stat(name, dir_fd=fd, follow_symlinks=False)
            if not old(item):
                return False
            rel = os.path.relpath(os.path.join(root, name), path)
            folder = stat.S_ISDIR(item.st_mode)
            if npm:
                if not (NPM_DIR if folder else NPM_FILE).fullmatch(rel):
                    return False
                if rel == ".pinvi-runner.lock" and item.st_size:
                    return False
            elif root == str(path):
                if name in {".package-lock.json", marker}:
                    if not stat.S_ISREG(item.st_mode):
                        return False
                elif name == ".bin":
                    if not folder:
                        return False
                elif name.startswith(".") or not (folder or stat.S_ISLNK(item.st_mode)):
                    return False
            if folder or (not npm and stat.S_ISLNK(item.st_mode)):
                continue
            if not stat.S_ISREG(item.st_mode) or item.st_nlink != 1:
                return False
            if rel == marker:
                with os.fdopen(
                    os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd), "rb"
                ) as f:
                    data = f.read(256)
                found = (
                    data.startswith(b"Signature: 8a477f597d28d172789f06886806bc55")
                    if npm
                    else bool(re.fullmatch(b"[a-f0-9]{64}\n", data))
                )
    return found and (npm or ((path / ".package-lock.json").is_file() and (path / ".bin").is_dir()))


def digest(path: Path, *, metadata_only: bool = False) -> tuple[bytes, bytes]:
    result = hashlib.sha256()
    metadata = hashlib.sha256()
    for root, dirs, files, fd in os.fwalk(path, onerror=fail, follow_symlinks=False):
        directory = os.fstat(fd)
        metadata.update(f"{directory.st_ino}:{directory.st_ctime_ns}\n".encode())
        dirs.sort()
        for name in sorted(dirs + files):
            st = os.stat(name, dir_fd=fd, follow_symlinks=False)
            metadata.update(
                json.dumps([name, st.st_ino, st.st_ctime_ns, st.st_size]).encode() + b"\n"
            )
            if metadata_only:
                continue
            value = None
            if stat.S_ISLNK(st.st_mode):
                value = os.readlink(name, dir_fd=fd)
            elif stat.S_ISREG(st.st_mode):
                with os.fdopen(
                    os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd), "rb"
                ) as stream:
                    value = hashlib.file_digest(stream, "sha256").hexdigest()
            elif not stat.S_ISDIR(st.st_mode):
                raise ValueError("unexpected file type")
            result.update(
                json.dumps(
                    [os.path.relpath(root, path), name, st.st_mode, st.st_uid, st.st_gid, value]
                ).encode()
                + b"\n"
            )
    return result.digest(), metadata.digest()


def duplicate(path: Path, cutoff: float) -> bool:
    # 사전순으로 앞선 보존본만 비교한다. 같은 회차에 두 복사본 모두 지울 수 없다.
    name = path.parent.name
    others = sorted(
        n
        for n in docker("volume", "ls", "-qf", "dangling=true").splitlines()
        if n < name and RUNNER.fullmatch(n) and n.endswith("-node-modules")
    )
    for other in others:
        twin = VOLUMES / other / "_data"
        if not local_volume(other, twin, cutoff) or not cold_tree(twin, cutoff, False):
            continue
        if referenced(twin):
            continue
        content, identity = digest(path)
        retained, reference = digest(twin)
        if content != retained:
            continue
        return (
            not referenced(twin)
            and identity == digest(path, metadata_only=True)[1]
            and reference == digest(twin, metadata_only=True)[1]
        )
    return False


def local_volume(name: str, path: Path, cutoff: float) -> bool:
    (info,) = json.loads(docker("volume", "inspect", name))
    return (
        info["Name"] == name
        and info["Scope"] == "local"
        and info["Driver"] == "local"
        and not info["Options"]
        and not info["Labels"]
        and info["Mountpoint"] == str(path)
        and datetime.fromisoformat(info["CreatedAt"]).timestamp() < cutoff
        and path.resolve(strict=True) == path
    )


def candidate(name: str, cutoff: float) -> bool:
    match = RUNNER.fullmatch(name)
    if not match:
        return False
    path = VOLUMES / name / "_data"
    npm = match[1] == "npm-cache"
    try:
        return (
            local_volume(name, path, cutoff)
            and cold_tree(path, cutoff, npm)
            and (npm or duplicate(path, cutoff))
            and not referenced(path)
        )
    except FileNotFoundError:
        return False


def clean(apply: bool) -> None:
    if not ready():
        return
    before = available()
    ids = build_ids()[::-1][:16]
    cutoff = time.time() - 14 * 86400
    names = docker("volume", "ls", "-qf", "dangling=true").splitlines()
    volumes = []
    for name in sorted(names):
        if candidate(name, cutoff):
            volumes.append(name)
            if len(volumes) == 2:
                break
    print(
        f"apply={apply} build_candidates={len(ids)} runner_candidates={len(volumes)}",
        flush=True,
    )
    if not apply:
        return
    builds = removed = 0
    for key in ids:
        if not ready():
            break
        selected = ("--filter", f"id={key}")
        if build_ids(*selected) == [key]:
            docker("buildx", "prune", *FILTERS, *selected, "--force")
            builds += 1
    for name in volumes:
        if not ready():
            break
        if candidate(name, cutoff) and ready():
            docker("volume", "rm", name)
            removed += 1
    print(
        f"build_requests={builds} runner_removed={removed} available_delta={available() - before}"
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    st = HOST.lstat()
    if (
        os.geteuid() != 0
        or not stat.S_ISREG(st.st_mode)
        or st.st_uid != 0
        or st.st_mode & 0o022
        or HOST.read_text().strip() != Path("/etc/machine-id").read_text().strip()
        or not HOST.read_text().strip()
        or os.uname().machine != "x86_64"
    ):
        raise SystemExit("N150 host check failed")
    if (
        docker("context", "inspect", "default", "--format", "{{.Endpoints.docker.Host}}")
        != "unix:///var/run/docker.sock"
    ):
        raise SystemExit("local Docker required")
    try:
        with manager_mutation_lock():
            clean(args.apply)
    except ManagerMutationActiveError:
        print("skip: manager")


if __name__ == "__main__":
    main()
