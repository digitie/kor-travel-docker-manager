"""N150 전용. 기본은 조회, 운영 변경은 Manager 잠금 안에서만 수행한다."""

import argparse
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

HOST = Path("/etc/kor-travel-docker-manager/n150-cache-host")
VOLUMES = Path("/var/lib/docker/volumes")
RUNNER = re.compile(r"pinvi-pw-[a-z0-9][a-z0-9-]{0,39}-(npm-cache|node-modules)")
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
    query = """{runsOrError(filter:{statuses:[QUEUED,NOT_STARTED,STARTING,STARTED,CANCELING]}){
        ... on Runs { count }}}"""
    request = Request(
        "http://127.0.0.1:11002/graphql",
        json.dumps({"query": query}).encode(),
        {"Content-Type": "application/json"},
    )
    with build_opener(ProxyHandler({})).open(request, timeout=10) as response:
        result = json.load(response)
    count = result["data"]["runsOrError"]["count"]
    if result.get("errors") or not isinstance(count, int) or isinstance(count, bool) or count != 0:
        print("skip: dagster")
        return False
    return True


def build_ids(*filters: str) -> list[str]:
    rows = docker("buildx", "du", *FILTERS, *filters, "--format", "{{json .}}")
    ids = []
    for line in rows.splitlines():
        record = json.loads(line)
        if (
            record["Type"] == "regular"
            and record["Reclaimable"] is True
            and record["Shared"] is False
            and record["Mutable"] is False
            and re.fullmatch("[a-z0-9]{25}", record["ID"])
        ):
            ids.append(record["ID"])
    return ids


def referenced(path: Path) -> bool:
    ids = docker("ps", "-aq", "--no-trunc").split()
    if not ids:
        return True
    mounts = docker("container", "inspect", "--format", "{{json .Mounts}}", *ids)
    if len(mounts.splitlines()) != len(ids):
        return True
    for line in mounts.splitlines():
        for mount in json.loads(line):
            if not mount.get("Source"):
                continue
            src = Path(mount["Source"]).resolve()
            if src == Path("/") and not mount["RW"] and mount["Destination"] == "/host":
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


def cold_tree(path: Path, cutoff: float, npm: bool) -> bool:
    def fail(exc: OSError):
        raise exc

    def old(st: os.stat_result) -> bool:
        return st.st_dev == dev and max(st.st_ctime, st.st_mtime) < cutoff

    dev = Path("/").stat().st_dev
    if not old(path.stat()) or path.stat().st_uid != 0:
        return False
    if npm:
        allowed = {"_cacache", "_logs", "_pinvi-node", "_update-notifier-last-checked"}
        if any(p.name not in allowed for p in path.iterdir()):
            return False
        if not (path / "_cacache/CACHEDIR.TAG").is_file():
            return False
    else:
        stamp = path / ".pinvi-install-key"
        if not (path / ".package-lock.json").is_file() or not (path / ".bin").is_dir():
            return False
        if not stat.S_ISREG(stamp.lstat().st_mode) or stamp.stat().st_size != 64:
            return False
        if not re.fullmatch(b"[0-9a-f]{64}", stamp.read_bytes()):
            return False
    for _, dirs, files, fd in os.fwalk(path, onerror=fail, follow_symlinks=False):
        for name in dirs + files:
            item = os.stat(name, dir_fd=fd, follow_symlinks=False)
            if not old(item):
                return False
            if stat.S_ISDIR(item.st_mode):
                continue
            if not npm and stat.S_ISLNK(item.st_mode):
                continue
            if not stat.S_ISREG(item.st_mode) or item.st_nlink != 1:
                return False
    return True


def candidate(name: str, cutoff: float) -> bool:
    match = RUNNER.fullmatch(name)
    if not match:
        return False
    path = VOLUMES / name / "_data"
    (info,) = json.loads(docker("volume", "inspect", name))
    if (
        info["Name"] != name
        or info["Scope"] != "local"
        or info["Driver"] != "local"
        or info["Options"]
        or info["Labels"]
        or info["Mountpoint"] != str(path)
        or datetime.fromisoformat(info["CreatedAt"]).timestamp() >= cutoff
        or path.resolve(strict=True) != path
    ):
        return False
    try:
        return cold_tree(path, cutoff, match[1] == "npm-cache") and not referenced(path)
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
        if candidate(name, cutoff):
            docker("volume", "rm", name)
            removed += 1
    print(
        f"build_requests={builds} runner_removed={removed} available_delta={available()-before}"
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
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
        docker(
            "context", "inspect", "default", "--format", "{{.Endpoints.docker.Host}}"
        )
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
