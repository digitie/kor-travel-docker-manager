"""Transport CURRENT의 단일 역할 설정. 이미지·포인터·스케줄을 변경하지 않는다."""

import hashlib
import os
import re
from pathlib import Path

from kor_travel_docker_manager.services import service_release as release
from kor_travel_docker_manager.services import service_release_candidate as candidate
from kor_travel_docker_manager.services import service_release_component_candidate as component

API = "backend"
GATEWAY = "transport-api-gateway"
URL = "TRANSPORT_VALKEY_URL"
PASSWORD = "TRANSPORT_VALKEY_PASSWORD"
LOCAL = "redis://127.0.0.1:12304/0"
TEMPLATE = "/etc/nginx/templates/default.conf.template"
ALLOW = "/docker-entrypoint.d/19-export-allowlist.sh"
FILES = {TEMPLATE: "api-gateway.conf.template", ALLOW: "19-export-allowlist.sh"}


def require(ok):
    if not ok:
        raise release.ServiceReleaseError("Transport 설정 또는 실행 신원이 승인 범위와 다릅니다")


def _env(row):
    values = component._environment_values(row["Config"]["Env"])
    require(len({k.upper() for k in values}) == len(values))
    require(
        all(k in (URL, PASSWORD) or not k.upper().startswith("TRANSPORT_VALKEY_") for k in values)
    )
    return values


def _selected(records, project, name):
    matches = [r for r in records if candidate._selected(r, project, name)]
    require(len(matches) == 1)
    return matches[0]


def _cache(values):
    address, password = values.get(URL, ""), values.get(PASSWORD, "")
    if not address and not password:
        return {}
    require(address == LOCAL and re.fullmatch("[0-9a-f]{64}", password))
    require(all(password not in v for k, v in values.items() if k != PASSWORD))
    return {URL: address, PASSWORD: password}


def _credential(path, records):
    release._root(path.parent)
    raw = release._read_file(path)
    require(not path.lstat().st_mode & 0o077)
    require(re.fullmatch(rb"TRANSPORT_VALKEY_PASSWORD=[a-f0-9]{64}\n?", raw))
    password = raw.strip().split(b"=")[1].decode()
    vk = _selected(records, "kor-travel-transport-valkey", "transport-valkey")
    require(vk["Name"] == "/kor-travel-transport-valkey")
    require(vk["HostConfig"]["NetworkMode"] == "host" and vk["State"]["Running"])
    require(vk["State"]["Health"]["Status"] == "healthy")
    require(_env(vk)["VALKEYCLI_AUTH"] == password)
    return password


def _bindings(row):
    mounts = row["Mounts"]
    require(len(mounts) == 2 and {m["Destination"] for m in mounts} == set(FILES))
    require(all(m["Type"] == "bind" and m["RW"] is False for m in mounts))
    return {m["Destination"]: Path(m["Source"]) for m in mounts}


def _bind(definition, paths):
    volumes = definition["volumes"]
    require(len(volumes) == 2 and {v["target"] for v in volumes} == set(FILES))
    for v in volumes:
        require(v["type"] == "bind" and v["read_only"] is True)
        v["source"] = str(paths[v["target"]])
        v["bind"] = {"create_host_path": False}


def _material(root, files):
    return {
        target: root / "transport-edge" / hashlib.sha256(raw).hexdigest() / FILES[target]
        for target, raw in files.items()
    }


def _existing(root, paths):
    for path in paths.values():
        release._root(path.parent)
    files = {k: release._read_file(path) for k, path in paths.items()}
    require(_material(root, files) == paths)
    require(paths[ALLOW].stat().st_mode & 0o100)


def _store(root, files):
    paths = _material(root, files)
    for target, path in paths.items():
        for parent in (path.parent.parent, path.parent):
            parent.mkdir(mode=0o700, exist_ok=True)
            release._directory(parent)
        if not os.path.lexists(path):
            with path.open("xb") as f:
                os.fchmod(f.fileno(), 0o500 if target == ALLOW else 0o400)
                f.write(files[target])
                f.flush()
                os.fsync(f.fileno())
        for directory in (path.parent, path.parent.parent, root):
            fd = os.open(directory, os.O_DIRECTORY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
    _existing(root, paths)


def preserve_current(client, manifest, group, resolved):
    """일반 recreate도 전용 경로에서 이미 적용한 설정만 계승한다."""
    try:
        records = candidate._inventory(client)
        project = manifest["groups"][group]["project"]
        services = resolved["services"]
        if group == "core":
            active = _cache(_env(_selected(records, project, API)))
            for name, definition in services.items():
                env = definition.get("environment", {})
                for key, value in env.items():
                    if key.upper().startswith("TRANSPORT_VALKEY_"):
                        require(not value or (name == API and value == active.get(key)))
            if active:
                services[API].setdefault("environment", {}).update(active)
        elif group == "admin":
            row = _selected(records, project, GATEWAY)
            paths = _bindings(row)
            root = Path(manifest["release_directory"]).parent
            if any(p.is_relative_to(root / "transport-edge") for p in paths.values()):
                _existing(root, paths)
                _bind(services[GATEWAY], paths)
                services[GATEWAY]["environment"] = {
                    k: v.replace("$", "$$") for k, v in _env(row).items()
                }
                services[GATEWAY].pop("env_file", None)
    except Exception:
        raise release.ServiceReleaseError("Transport 설정 보존 검사에 실패했습니다") from None
