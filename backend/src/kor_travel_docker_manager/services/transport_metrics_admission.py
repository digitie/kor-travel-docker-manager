"""Transport core 최초 계측 전환 전용. G와 project lease 아래 호출한다."""

import fcntl
import hashlib
import hmac
import json
import os
import re
import stat
from io import StringIO
from ipaddress import IPv4Address, IPv4Network
from pathlib import Path

from dotenv.parser import parse_stream

from kor_travel_docker_manager.services import service_release as release
from kor_travel_docker_manager.services import (
    service_release_component_candidate as component,
)
from kor_travel_docker_manager.services.registry import current_host

POLICY = "transport-metrics-v1"
PROJECT = "kor-travel-transport"
FLAG = "PROMETHEUS_METRICS_ENABLED"
TOKEN = "TRANSPORT_METRICS_TOKEN"
HOSTS = "TRUSTED_HOSTS_CSV"
KEYS = (FLAG, TOKEN, HOSTS)
RUNTIME = {"backend", "frontend", "dagster-code-server"}
FAIL = component.ServiceReleaseError


def require(ok):
    if not ok:
        raise FAIL("Transport 계측 최초 활성화 조건이 맞지 않습니다")


def distinct(values):
    require(
        all(isinstance(k, str) and k.isascii() and isinstance(v, str) for k, v in values.items())
    )
    require(len({k.upper() for k in values}) == len(values))
    require(all(k.upper() not in KEYS or k in KEYS for k in values))


def approved(snapshot):
    # 세 키의 중복·보간·비표준 표기를 거부한다.
    values = {}
    for entry in parse_stream(StringIO(snapshot.env_file_bytes.decode("utf-8"))):
        require(not entry.error)
        if entry.key is None or entry.key.upper() not in KEYS:
            continue
        key = entry.key
        require(key in KEYS and key not in values and entry.value is not None)
        require(entry.original.string.strip() == key + "=" + entry.value)
        require(snapshot.effective.get(key) == entry.value)
        values[key] = entry.value
    require(set(values) == set(KEYS) and values[FLAG] == "true")
    require(re.fullmatch(r"[A-Za-z0-9_-]{32,128}", values[TOKEN]))
    require(all(values[TOKEN] not in v for k, v in snapshot.effective.items() if k != TOKEN))
    return values


def read_approval(fd: int) -> bytes:
    """부모가 검토 후 봉인한 동일 memfd를 각 호출에 상속한다. offset은 공유하지 않는다."""
    require(type(fd) is int and fd >= 3)
    os.set_inheritable(fd, False)
    # 일부 Linux CPython 빌드에는 linux/fcntl.h의 상수가 노출되지 않는다.
    require(os.uname().sysname == "Linux")
    seals = 0x000F  # F_SEAL_SEAL | F_SEAL_SHRINK | F_SEAL_GROW | F_SEAL_WRITE
    require(fcntl.fcntl(fd, getattr(fcntl, "F_GET_SEALS", 1034)) & seals == seals)
    info = os.fstat(fd)
    require(
        stat.S_ISREG(info.st_mode)
        and info.st_uid == release._OWNER_UID
        and info.st_nlink == 0
        and stat.S_IMODE(info.st_mode) == 0o600
        and info.st_size == 32
    )
    return os.pread(fd, 32, 0)


def approval_digest(
    *, sha, root, receipt_path, receipt_hash, build_path, build_hash, backend, addr, inputs
):
    """승인 시 한 번만 외부 감독자가 고정한다. 출력·영수증에 포함하지 않는다."""
    scope = [
        POLICY,
        PROJECT,
        str(root),
        sha,
        str(receipt_path),
        receipt_hash,
        str(build_path),
        build_hash,
        backend["Id"],
        backend["Image"],
        addr,
        inputs,
    ]
    return hashlib.sha256(
        json.dumps(scope, sort_keys=True, separators=(",", ":")).encode()
    ).digest()


def authority(config, group, overlays, protected, approval, **scope):
    target = config["targets"]["transport"]
    host = target["host"]
    require(group["project"] == PROJECT and isinstance(host, str) and host != "all")
    require(current_host(config) == host)
    addr = config["hosts"][host]["addr"]
    path = Path(group["env_file"])
    require(path == Path(group["working_dir"]) / ".env.prod")
    check_file(path)
    paths = {path, *map(Path, group["config_files"]), *map(Path, overlays)}
    files = protected(paths)
    require(hmac.compare_digest(approval, approval_digest(addr=addr, inputs=files, **scope)))

    def unchanged(snapshot):
        require(hashlib.sha256(snapshot.env_file_bytes).hexdigest() == files[str(path)][-1])
        check_file(path)
        require(protected(paths) == files)

    return addr, unchanged


def check_file(path):
    info = path.lstat()
    require(
        path.resolve(strict=True) == path
        and stat.S_ISREG(info.st_mode)
        and info.st_nlink == 1
        and not info.st_mode & 0o077
    )


def selected(records):
    ids = [r.get("Id") for r in records]
    require(all(isinstance(i, str) and i for i in ids) and len(set(ids)) == len(ids))
    rows = [r for r in records if component.candidate._selected(r, PROJECT, "backend")]
    require(len(rows) == 1)
    return rows[0]


def env(record):
    result = component._environment_values(record["Config"]["Env"])
    distinct(result)
    return result


class Admission:
    """기존 보존 계약을 통과한 backend의 세 항목에만 한 번 적용한다."""

    def __init__(self, *, project, volume, seed, initial, image, sha, normal, snapshot, addr):
        require(project == PROJECT and volume is not None and seed is None)
        require(
            selected([initial]) is initial
            and initial["Image"]
            and image
            and initial["Image"] != image
        )
        self.old = (initial["Id"], initial["Image"])
        self.before = env(initial)
        self.image = image
        self.created = None
        self.bound = False
        self.bind_normal, self.check_normal, items = normal
        base = dict(items)
        distinct(base)
        require(
            re.fullmatch("[0-9a-f]{40}", sha)
            and self.before.get("RELEASE_SHA") != sha
            and base == {**self.before, "RELEASE_SHA": sha}
        )
        require(base.get("RUN_DB_MIGRATIONS") == "false" and base.get(FLAG, "false") == "false")
        self.change = approved(snapshot)
        token = self.change[TOKEN]
        require(self.before.get(TOKEN, "") in ("", token))
        require(all(token not in value for k, value in base.items() if k != TOKEN))
        require(isinstance(addr, str) and re.fullmatch(r"[0-9.]+", addr))
        try:
            ip = IPv4Address(addr)
        except ValueError:
            raise FAIL("등록된 Transport 호스트 주소가 잘못됐습니다") from None
        require(
            any(ip in IPv4Network(net) for net in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))
        )
        hosts = base.get(HOSTS, "").split(",")
        require(
            all(re.fullmatch("[A-Za-z0-9.-]+", h) for h in hosts)
            and len(set(h.lower() for h in hosts)) == len(hosts)
        )
        require(self.change[HOSTS] == ",".join(hosts + ([] if addr in hosts else [addr])))
        self.expected = {**base, **self.change}
        self.addr = addr

    def bind(self, doc):
        require(not self.bound)
        service = doc["services"]["backend"]
        rendered = service["environment"]
        distinct(rendered)
        require(
            service["image"] == self.image
            and all(rendered.get(k) == v for k, v in self.change.items())
        )
        require(rendered.get("RUN_DB_MIGRATIONS") == "false")
        require(json.dumps(doc).count(self.change[TOKEN]) == 1)
        self.bind_normal(doc)
        service["environment"].update(self.change)
        self.bound = True

    def verify_projection(self, doc):
        require(self.bound and set(doc["services"]) == RUNTIME)
        be = doc["services"]["backend"]
        require(
            be["image"] == self.image
            and be["environment"] == {k: v.replace("$", "$$") for k, v in self.expected.items()}
        )
        require(all("env_file" not in service for service in doc["services"].values()))
        require(json.dumps(doc).count(self.change[TOKEN]) == 1)

    def check(self, records, *, after_create=False):
        require(self.bound)
        record = selected(records)
        require(
            all(
                self.change[TOKEN] not in json.dumps(row.get("Config", {}))
                for row in records
                if row is not record
                and (row.get("Config", {}).get("Labels") or {}).get("com.docker.compose.project")
                == PROJECT
            )
        )
        identity = (record["Id"], record["Image"])
        if after_create:
            require(
                self.created is None and identity[0] != self.old[0] and identity[1] == self.image
            )
            require(record["State"]["Status"] == "created" and record["State"]["Running"] is False)
            require(env(record) == self.expected)
            self.created = identity
        elif self.created is None:
            require(identity == self.old and env(record) == self.before)
            self.check_normal(records)
        else:
            require(identity == self.created and env(record) == self.expected)


def probe_script(addr, port):
    # 승인된 backend 자체에 이미 들어간 키만 사용한다. redirect와 proxy를 사용하지 않는다.
    return f"""
import http.client, os
def fetch(token, expected):
    conn = http.client.HTTPConnection("127.0.0.1", {int(port)}, timeout=8)
    try:
        conn.request("GET", "/v1/ops/metrics", headers={{
            "Host": {addr!r}, "Authorization": "Bearer " + token,
        }})
        response = conn.getresponse()
        if response.status != expected:
            return False
        if expected == 401:
            return True
        body = response.read(1048577)
        return (len(body) <= 1048576 and response.getheader("Content-Type","").startswith("text/plain")
                and b"# TYPE transport_http_requests_total counter" in body
                and b"# TYPE transport_metrics_errors_total counter" in body
                and b"# TYPE transport_fuel_state_pairs gauge" in body
                and b"# TYPE transport_secret_unreadable gauge" in body)
    finally:
        conn.close()
try:
    ok = fetch("invalid",401) and fetch(os.environ["TRANSPORT_METRICS_TOKEN"],200)
except Exception:
    ok = False
print("true" if ok else "false")
"""
