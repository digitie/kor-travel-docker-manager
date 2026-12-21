"""Transport CURRENT의 단일 역할 설정. 이미지·포인터·스케줄을 변경하지 않는다."""

import hashlib
import json
import os
import re
import time
from contextlib import closing
from copy import deepcopy
from pathlib import Path

import docker

from kor_travel_docker_manager import service_release_cli as entry
from kor_travel_docker_manager.services import service_release as release
from kor_travel_docker_manager.services import service_release_candidate as candidate
from kor_travel_docker_manager.services import service_release_component_candidate as component
from kor_travel_docker_manager.services import service_release_compose as frozen
from kor_travel_docker_manager.services import service_release_core_candidate as core
from kor_travel_docker_manager.services import transport_listener as guard_net
from kor_travel_docker_manager.services.compose_service import _duration_seconds
from kor_travel_docker_manager.services.memswap_policy import parse_memory_bytes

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


def local_client():
    client = docker.DockerClient(base_url=core.persistent.LOCAL_DOCKER_HOST, timeout=10)
    client.api.trust_env = False
    return client


def local_runtime(client, project, runtime):
    try:
        api = client.api
        require(
            not api.trust_env
            and api.get_adapter(api.base_url).socket_path == "/var/run/docker.sock"
        )
        records = candidate._inventory(client)
        ids = {name: _selected(records, project, name)["Id"] for name in runtime}
        require(all(re.fullmatch("[0-9a-f]{64}", cid) for cid in ids.values()))
        return ids
    except Exception:
        raise release.ServiceReleaseError(
            "로컬 Transport 데몬과 역할 신원을 확인할 수 없습니다"
        ) from None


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
    _cache_peer(records, password)
    return password


def _cache_peer(records, password):
    vk = _selected(records, "kor-travel-transport-valkey", "transport-valkey")
    require(vk["Name"] == "/kor-travel-transport-valkey")
    require(vk["HostConfig"]["NetworkMode"] == "host" and vk["State"]["Running"])
    require(vk["State"]["Health"]["Status"] == "healthy")
    require(_env(vk)["VALKEYCLI_AUTH"] == password)
    require(
        vk["Config"]["Image"]
        == "valkey/valkey:9.0-alpine@sha256:187679e3bd4036959631e3f03983ab2ba503ab21e6fd0454d508e909db2ee989"
    )
    guard_net.listener_owned(vk["Id"], 12304)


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
                _cache_peer(records, active[PASSWORD])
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


def _gateway_files(source, current, previous, restore):
    require(re.fullmatch("[0-9a-f]{40}", previous or ""))
    require(core._git(source, "merge-base", current, previous).strip() == previous)
    old, new = [
        {
            dest: core._git(source, "show", sha + ":deploy/transport-admin/" + name).encode()
            for dest, name in FILES.items()
        }
        for sha in (previous, current)
    ]
    require(old[ALLOW] == new[ALLOW] and old[TEMPLATE] != new[TEMPLATE])
    require(b"location ^~ /v1/service/transport/" in new[TEMPLATE])
    return (new, old) if restore else (old, new)


def _mounted(row, files):
    # 교체된 원본 경로가 아니라 현재 nginx가 보고 있는 읽기 전용 bind를 확인한다.
    _bindings(row)
    pid = row["State"]["Pid"]
    require(type(pid) is int and pid > 1)
    for dest, raw in files.items():
        with (Path("/proc") / str(pid) / "root" / dest.lstrip("/")).open("rb") as f:
            require(f.read(len(raw) + 1) == raw)


def _check_gateway(root, row, files):
    paths = _bindings(row)
    if not row["State"]["Running"]:
        require(paths == _material(root, files))
        _existing(root, paths)
    else:
        _mounted(row, files)


def _runtime_contract(spec, old, image):
    """기존 CID를 내리기 전에 두 역할에서 허용하는 실행 옵션만 대조한다."""
    host = old["HostConfig"]
    cfg = old["Config"]
    defaults = image["Config"]
    for key, field in (("mem_limit", "Memory"), ("memswap_limit", "MemorySwap")):
        require(parse_memory_bytes(spec[key]) == host[field] > 0)
    require(spec["restart"] == host["RestartPolicy"]["Name"] == "unless-stopped")
    require(not host["RestartPolicy"].get("MaximumRetryCount"))
    require(
        not any(
            host.get(k)
            for k in (
                "Privileged",
                "CapAdd",
                "CapDrop",
                "SecurityOpt",
                "ReadonlyRootfs",
                "Devices",
                "PidsLimit",
                "NanoCpus",
                "Init",
                "CpuQuota",
                "CpuShares",
                "MemoryReservation",
            )
        )
    )
    require(
        not any(
            spec.get(k)
            for k in (
                "security_opt",
                "cap_drop",
                "read_only",
                "pids_limit",
                "cpus",
                "init",
                "cpu_quota",
                "cpu_shares",
                "mem_reservation",
                "deploy",
                "logging",
                "stop_grace_period",
                "shm_size",
            )
        )
    )
    for field, key in (
        ("User", "user"),
        ("WorkingDir", "working_dir"),
        ("Cmd", "command"),
        ("Entrypoint", "entrypoint"),
    ):
        require(spec.get(key, defaults.get(field)) == cfg.get(field))
    probe = spec["healthcheck"]
    actual = cfg["Healthcheck"]
    require(not probe.get("disable") and probe["test"] == actual["Test"])
    require(probe["retries"] == actual["Retries"])
    for key, field in (
        ("interval", "Interval"),
        ("timeout", "Timeout"),
        ("start_period", "StartPeriod"),
        ("start_interval", "StartInterval"),
    ):
        require(_duration_seconds(probe.get(key, 0), default=-1) * 10**9 == actual.get(field, 0))
    # 데몬 기본 로그 드라이버가 바뀌어도 기존 로그 설정을 유지한다.
    log = host["LogConfig"]
    require(log["Type"] and isinstance(log["Config"], dict))
    spec["logging"] = {"driver": log["Type"], "options": log["Config"]}


def _project(resolved, role, old, values, paths, image):
    spec = resolved["services"][role]
    require(spec["network_mode"] == "host" and old["HostConfig"]["NetworkMode"] == "host")
    _runtime_contract(spec, old, image)
    require(
        not any(
            spec.get(k)
            for k in (
                "privileged",
                "cap_add",
                "devices",
                "volumes_from",
                "links",
                "post_start",
                "pre_stop",
                "configs",
                "secrets",
                "env_file",
                "entrypoint",
                "ports",
                "pid",
                "ipc",
                "userns_mode",
            )
        )
    )
    if role == GATEWAY:
        _bind(spec, paths)
    # 승인한 단일 역할의 실제 환경과 고정 이미지로만 stdin 문서를 만든다.
    spec = {
        k: v
        for k, v in spec.items()
        if k
        in {
            "network_mode",
            "command",
            "healthcheck",
            "restart",
            "mem_limit",
            "memswap_limit",
            "volumes",
            "logging",
            "user",
            "working_dir",
        }
    }
    spec.update(
        image=old["Image"], environment={k: v.replace("$", "$$") for k, v in values.items()}
    )
    projected = {"name": resolved["name"], "services": {role: spec}}
    used = {v["source"] for v in spec.get("volumes", []) if v["type"] == "volume"}
    if used:
        projected["volumes"] = {
            k: dict(external=True, name=resolved["volumes"][k]["name"]) for k in used
        }
    return projected


def _same(old, new, expected, paths):
    require(old["Id"] != new["Id"] and new["Image"] == old["Image"] and _env(new) == expected)
    for section, keys in (
        ("Config", ("Cmd", "Entrypoint", "User", "WorkingDir", "Healthcheck")),
        (
            "HostConfig",
            (
                "NetworkMode",
                "Memory",
                "MemorySwap",
                "RestartPolicy",
                "Privileged",
                "CapAdd",
                "CapDrop",
                "SecurityOpt",
                "ReadonlyRootfs",
                "Devices",
                "PidsLimit",
                "NanoCpus",
                "LogConfig",
            ),
        ),
    ):
        require(all(old[section].get(k) == new[section].get(k) for k in keys))
    if paths:
        require(_bindings(new) == paths)
    else:
        require(core._mounts(old) == core._mounts(new))


def configure(args, config):
    """root CLI 전용. 실패 시 stdout/stderr·원문 환경·예외 세부를 숨긴다."""
    try:
        require(
            args.service == "transport"
            and os.geteuid() == 0
            and entry.target_hosts(args.service, config) == {entry.current_host(config)}
        )
        require(
            re.fullmatch("[0-9a-f]{40}", args.source_sha) and re.fullmatch("[0-9a-f]{64}", args.cid)
        )
        require((args.mode == "enable-valkey") == bool(args.valkey_file))
        require((args.mode in ("gateway", "rollback-gateway")) == bool(args.previous_sha))
        require(args.dry_run or re.fullmatch("[0-9a-f]{64}", args.confirm))
        root = release._root(Path(args.root))
        source = Path(args.source_clone)
        _, lease = core.transport_core_candidate_for_target("transport", config)
        with core.manager_mutation_lock(), core.state.project_lease(lease) as fd:

            def guard():
                core.state.check_lease(fd, lease)
                core._source(
                    source,
                    args.source_sha,
                    config["targets"]["transport"]["ui_candidate"]["source_url"],
                )
                core._lease_contract(source, args.source_sha, lease)

            guard()
            with closing(local_client()) as client:
                return _apply(client, root, source, args, config, fd, guard)
    except Exception:
        raise release.ServiceReleaseError(
            "Transport 설정 전환 중단. 실제 CID·설정·상태를 재확인하세요."
        ) from None


def _apply(client, root, source, args, config, fd, guard):
    gateway = args.mode in ("gateway", "rollback-gateway")
    role, group = (GATEWAY, "admin") if gateway else (API, "core")
    plan, manifests = entry._compose_plan("transport", group, root=root, config=config)
    own = manifests["transport"]
    project = plan["project"]
    selected = own["groups"][group]
    require(role in selected["runtime_services"])
    require(own["images"]["transport-admin-web"]["source_sha"] == args.source_sha)
    require(all(own["images"][k]["source_sha"] == args.source_sha for k in core.RUNTIME))
    records = candidate._inventory(client)
    old = _selected(records, project, role)
    require(old["Id"] == args.cid and old["Image"] == own["images"][role]["id"])
    recovery = args.mode in ("disable-valkey", "rollback-gateway")
    if recovery:
        # 역전환은 직전 대상 하나만 불건강할 수 있다. 동일 이미지와 정확한 CID는 위에서 대조한다.
        require(old["State"].get("Status") in ("created", "running", "exited"))
        remaining = deepcopy(manifests)
        remaining["transport"]["images"].pop(role)
        remaining["transport"]["groups"][group]["runtime_services"].remove(role)
    else:
        remaining = manifests
    require(all(x["result"] == "healthy" for x in frozen._verify(remaining, client).values()))
    others = candidate._nonselected(records, project, role)
    pins = core._paired_pin_baseline(config, records)
    inputs = {Path(p) for p in [selected["env_file"], *selected["config_files"], *plan["overlays"]]}
    values = _env(old)
    paths = {}
    if gateway:
        guard_net.listener_access(values)
        before, after = _gateway_files(
            source, args.source_sha, args.previous_sha, args.mode == "rollback-gateway"
        )
        _check_gateway(root, old, before)
        require(not _cache(values) and values["TRANSPORT_EXPORT_CONSUMER_CIDR"])
        paths = _material(root, after)
    else:
        require(values["RUN_DB_MIGRATIONS"] == "false" and values["RELEASE_SHA"] == args.source_sha)
        require(bool(_cache(values)) == (args.mode == "disable-valkey"))
        if args.mode == "enable-valkey":
            core._git(
                source,
                "cat-file",
                "-e",
                args.source_sha + ":backend/app/services/transport_valkey.py",
            )
            inputs.add(Path(args.valkey_file))
            values.update({URL: LOCAL, PASSWORD: _credential(Path(args.valkey_file), records)})
            require(_cache(values))
        else:
            values.pop(URL)
            values.pop(PASSWORD)
    protected = core._protected(inputs)
    prefix = guard_net.local_prefix()
    cwd = selected["working_dir"]
    env = guard_net.local_environment()
    result = candidate._render(
        [*prefix, *plan["argv"][1:], "config", "--format", "json"],
        cwd=cwd,
        env=env,
        text=True,
        capture_output=True,
        check=False,
        timeout=30,
    )
    require(result.returncode == 0)
    resolved = json.loads(result.stdout)
    require(resolved["name"] == project)
    definition = resolved["services"][role]
    image = client.images.get(definition["image"]).attrs
    require(image["Id"] == old["Image"])
    if not gateway:
        require(
            not any(
                k.startswith((URL + "=", PASSWORD + "=")) for k in image["Config"].get("Env", [])
            )
        )
        core._mount_admission(definition, resolved, old, image, project)
    document = _project(resolved, role, old, values, paths, image)
    payload = json.dumps(document, sort_keys=True)
    cmd = [
        *prefix,
        "compose",
        "--project-name",
        project,
        "--project-directory",
        cwd,
        "--env-file",
        "/dev/null",
        "-f",
        "-",
    ]
    frozen.preflight_capabilities(cmd, payload, [role], env=env)
    approval = hashlib.sha256(
        json.dumps(
            [
                args.mode,
                args.cid,
                old["State"]["StartedAt"],
                old["RestartCount"],
                args.source_sha,
                args.previous_sha,
                own["release_directory"],
                protected,
                payload,
            ],
            sort_keys=True,
        ).encode()
    ).hexdigest()

    def check():
        guard()
        candidate._unchanged_pointers(manifests, root)
        latest = candidate._inventory(client)
        require(
            core._protected(inputs) == protected
            and core._paired_pin_baseline(config, latest) == pins
        )
        require(candidate._nonselected(latest, project, role) == others)
        if gateway:
            backend = _selected(latest, project, API)
            require(backend["Image"] == own["images"][API]["id"])
            guard_net.listener_owned(backend["Id"], 12302)
        if args.valkey_file:
            require(_credential(Path(args.valkey_file), latest) == values[PASSWORD])
        return _selected(latest, project, role)

    def original():
        current = check()
        require(current["Id"] == args.cid and current["Image"] == old["Image"])
        require(current["Config"] == old["Config"] and current["HostConfig"] == old["HostConfig"])
        require(core._mounts(current) == core._mounts(old))
        require(current["State"]["StartedAt"] == old["State"]["StartedAt"])
        require(current["State"].get("Status") == old["State"].get("Status"))
        if not recovery:
            require(current["State"]["Health"]["Status"] == "healthy")
        require(current["RestartCount"] == old["RestartCount"])
        if gateway:
            _check_gateway(root, current, before)

    original()
    report = dict(service="transport", role=role, mode=args.mode, approval=approval)
    if args.dry_run:
        return dict(report, result="planned", success=True)
    require(args.confirm == approval)
    if gateway:
        _store(root, before)
        _store(root, after)
    original()

    def mutate(argv, data=None):
        proc, signals = frozen._run_mutation(
            argv,
            additional_fds=(fd,),
            cwd=cwd,
            env=env,
            text=True,
            capture_output=True,
            check=False,
            input=data,
        )
        require(not proc.returncode and not signals)

    mutate(
        [
            *cmd,
            "up",
            "--no-start",
            "--no-deps",
            "--no-build",
            "--pull",
            "never",
            "--force-recreate",
            role,
        ],
        payload,
    )
    created = check()
    _same(old, created, values, paths)
    require(created["State"]["Status"] == "created" and not created["State"]["Running"])
    if gateway:
        _existing(root, paths)
    mutate([*prefix, "start", created["Id"]])
    deadline = time.monotonic() + 180
    while not all(x["result"] == "healthy" for x in frozen._verify(manifests, client).values()):
        require(time.monotonic() < deadline)
        time.sleep(1)
    final = check()
    require(final["Id"] == created["Id"] and not final["RestartCount"])
    require(final["State"]["Running"] and final["State"]["Health"]["Status"] == "healthy")
    _same(old, final, values, paths)
    if gateway:
        _mounted(final, after)
        guard_net.listener_gateway(final["Id"], after[TEMPLATE], values)
        require(check()["Id"] == final["Id"])
    else:
        guard_net.listener_owned(final["Id"], 12302)
        if not recovery:
            require(
                guard_net.listener_command(final["Id"], "exec", "python", "-I", "-c", _PING).strip()
                == b"true"
            )
        require(check()["Id"] == final["Id"])
    return dict(report, result="healthy", success=True, cid=final["Id"], current_unchanged=True)


# Transport의 기존 redis 의존성만 쓴다. 값은 프로세스 내부에서만 읽는다.
_PING = """
import os, redis
opts=dict(socket_connect_timeout=2,socket_timeout=2,protocol=2)
url=os.environ["TRANSPORT_VALKEY_URL"]
with redis.Redis.from_url(url,**opts) as anon:
    try:
        anon.ping()
    except redis.exceptions.AuthenticationError:
        pass
    else:
        raise ValueError()
with redis.Redis.from_url(url,password=os.environ["TRANSPORT_VALKEY_PASSWORD"],**opts) as auth:
    print("true" if auth.ping() else "false")
"""
