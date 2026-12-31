"""운영 접속 없이 Transport 전용 설정과 다른 역할의 불변성을 검사한다."""

import argparse
import json
import os
from copy import deepcopy
from types import SimpleNamespace as NS

import pytest

from kor_travel_docker_manager.services import transport_runtime as tr
from kor_travel_docker_manager.services.service_release import ServiceReleaseError

PW = "ab" * 32


IMAGE = "valkey/valkey:9.0-alpine@sha256:187679e3bd4036959631e3f03983ab2ba503ab21e6fd0454d508e909db2ee989"


def row(name, project="example", **env):
    return dict(
        Config=dict(
            Env=[k + "=" + v for k, v in env.items()],
            Labels={
                "com.docker.compose.project": project,
                "com.docker.compose.service": name,
            },
        )
    )


@pytest.fixture
def root(tmp_path, monkeypatch):
    monkeypatch.setattr(tr.release, "_OWNER_UID", os.getuid())
    monkeypatch.setattr(tr.release, "_trusted_ancestors", tr.release._directory)
    monkeypatch.setattr(tr.guard_net, "listener_owned", lambda *_: None)
    monkeypatch.setattr(tr.guard_net, "listener_gateway", lambda *_: None)
    return tmp_path


def test_credential(root):
    vk = row("transport-valkey", "kor-travel-transport-valkey", VALKEYCLI_AUTH=PW)
    vk["Config"]["Image"] = IMAGE
    vk.update(
        Id="d" * 64,
        Name="/kor-travel-transport-valkey",
        HostConfig=dict(NetworkMode="host"),
        State=dict(Running=True, Health=dict(Status="healthy")),
    )
    path = root / "fixture"
    path.write_text(tr.PASSWORD + "=" + PW + "\n")
    path.chmod(0o600)
    assert tr._credential(path, [vk]) == PW
    for bad in ([], [vk, vk], [dict(vk, State=dict(Running=False))]):
        with pytest.raises(ServiceReleaseError):
            tr._credential(path, bad)
    path.chmod(0o640)
    with pytest.raises(ServiceReleaseError):
        tr._credential(path, [vk])
    path.chmod(0o600)
    path.write_text(path.read_text() * 2)
    with pytest.raises(ServiceReleaseError):
        tr._credential(path, [vk])


@pytest.mark.parametrize("active", [False, True])
def test_recreate_only_api(monkeypatch, active):
    manifest = dict(groups=dict(core=dict(project="example")))
    change = {tr.URL: tr.LOCAL, tr.PASSWORD: PW} if active else {}
    live = row(tr.API, **change)
    services = {
        k: dict(environment={}) for k in (tr.API, "dagster-code-server", "frontend", "migrate")
    }
    monkeypatch.setattr(tr.candidate, "_inventory", lambda _: [live])
    monkeypatch.setattr(tr, "_cache_peer", lambda *_: None)
    tr.preserve_current(None, manifest, "core", dict(services=services))
    assert services[tr.API]["environment"] == change
    assert all(not v["environment"] for k, v in services.items() if k != tr.API)
    services["frontend"]["environment"][tr.PASSWORD] = PW
    with pytest.raises(ServiceReleaseError) as fail:
        tr.preserve_current(None, manifest, "core", dict(services=services))
    assert PW not in str(fail.value)


def test_gateway_recreate_and_tamper(root, monkeypatch):
    files = {tr.ALLOW: b"allow", tr.TEMPLATE: b"template"}
    tr._store(root, files)
    paths = tr._material(root, files)
    live = row(tr.GATEWAY, SETTING="x$y")
    live["State"] = {"Running": False}
    live["Mounts"] = [
        dict(Type="bind", Source=str(v), Destination=k, RW=False) for k, v in paths.items()
    ]
    monkeypatch.setattr(tr.candidate, "_inventory", lambda _: [live])
    manifest = dict(
        groups=dict(admin=dict(project="example")), release_directory=str(root / "current-id")
    )
    spec = dict(volumes=[dict(type="bind", target=k, read_only=True) for k in paths])
    resolved = dict(services={tr.GATEWAY: spec})
    tr.preserve_current(None, manifest, "admin", resolved)
    assert spec["environment"] == {"SETTING": "x$$y"}
    assert all(
        v["source"] == str(paths[v["target"]]) and not v["bind"]["create_host_path"]
        for v in spec["volumes"]
    )
    paths[tr.TEMPLATE].chmod(0o600)
    paths[tr.TEMPLATE].write_bytes(b"broken")
    with pytest.raises(ServiceReleaseError):
        tr._store(root, files)
    with pytest.raises(ServiceReleaseError):
        tr.preserve_current(None, manifest, "admin", resolved)


def test_cli_requires_separate_approval():
    parser = argparse.ArgumentParser()
    tr.entry.add_service_release_parser(parser.add_subparsers())
    args = [
        "service-release",
        "configure-transport",
        "transport",
        "--mode",
        "gateway",
        "--cid",
        "a" * 64,
        "--source-clone",
        "/fixture",
        "--source-sha",
        "b" * 40,
        "--previous-sha",
        "c" * 40,
    ]
    for extra in ([], ["--confirm"], ["--dry-run", "--confirm", "d" * 64], ["--dry"]):
        with pytest.raises(SystemExit):
            parser.parse_args(args + extra)
    assert parser.parse_args(args + ["--dry-run"]).dry_run


@pytest.fixture
def target(root, monkeypatch, request):
    gateway = request.param == "gateway"
    role = tr.GATEWAY if gateway else tr.API
    group = "admin" if gateway else "core"
    sha = "a" * 40
    args = NS(
        mode="gateway" if gateway else "enable-valkey",
        source_sha=sha,
        cid="b" * 64,
        previous_sha="d" * 40 if gateway else None,
        dry_run=True,
        confirm=None,
        valkey_file=None if gateway else root / "private",
    )
    (root / "private").write_text(tr.PASSWORD + "=" + PW + "\n")
    (root / "private").chmod(0o600)
    config = root / "config"
    config.write_text("fixture")
    images = {
        n: dict(id="sha256:" + "a" * 64, source_sha=sha)
        for n in (*tr.core.RUNTIME, tr.GATEWAY, "transport-admin-web")
    }
    selected = dict(
        runtime_services=[role], config_files=[config], env_file=config, working_dir=str(root)
    )
    own = dict(groups={group: selected}, images=images, release_directory=str(root / "release"))
    plan = dict(project="example", argv=["docker", "compose"], overlays=[])
    base = row(
        role,
        RELEASE_SHA=sha,
        RUN_DB_MIGRATIONS="false",
        FIXTURE="$x$$y",
        TRANSPORT_PUBLIC_API_PORT="12301",
        TRANSPORT_EXPORT_CONSUMER_CIDR="192.0.2.1/32",
    )
    base["Config"].update(
        Cmd=["run"],
        Healthcheck={
            "Test": ["CMD", "curl"],
            "Interval": 30 * 10**9,
            "Timeout": 5 * 10**9,
            "Retries": 10,
        },
    )
    base.update(
        Id=args.cid,
        Image=images[role]["id"],
        RestartCount=0,
        State=dict(
            Status="running", Pid=11, StartedAt="now", Running=True, Health=dict(Status="healthy")
        ),
        Mounts=[],
        HostConfig=dict(
            NetworkMode="host",
            Memory=512 * 1024**2,
            MemorySwap=513 * 1024**2,
            RestartPolicy=dict(Name="unless-stopped", MaximumRetryCount=0),
            LogConfig=dict(Type="json-file", Config={}),
        ),
    )
    volumes = []
    if gateway:
        for dest in tr.FILES:
            base["Mounts"].append(dict(Type="bind", Source="/deleted", Destination=dest, RW=False))
            volumes.append(dict(type="bind", source="/old", target=dest, read_only=True))
    other = row("transport-valkey", "kor-travel-transport-valkey", VALKEYCLI_AUTH=PW)
    other["Config"]["Image"] = IMAGE
    other.update(
        Id="e" * 64,
        Image="v",
        Name="/kor-travel-transport-valkey",
        HostConfig=dict(NetworkMode="host"),
        State=dict(StartedAt="now", Running=True, Health=dict(Status="healthy")),
    )
    resolved = dict(
        name="example",
        services={
            role: dict(
                image="image",
                network_mode="host",
                volumes=volumes,
                command=["run"],
                mem_limit="512m",
                memswap_limit=str(513 * 1024**2),
                restart="unless-stopped",
                healthcheck=dict(
                    test=["CMD", "curl"], interval="30s", timeout=5 * 10**9, retries=10
                ),
                depends_on={"migrate": {}},
                build="ignored",
            ),
            "migrate": {},
        },
    )
    rt = NS(
        defaults={"Env": None},
        spec=resolved["services"][role],
        rows=[base, other]
        + (
            [
                dict(
                    row(tr.API),
                    Id="9" * 64,
                    Image=images[tr.API]["id"],
                    State=deepcopy(base["State"]),
                )
            ]
            if gateway
            else []
        ),
        calls=[],
        args=args,
        fault="",
        files={tr.ALLOW: b"script", tr.TEMPLATE: b"old"},
    )
    client = NS(images=NS(get=lambda _: NS(attrs=dict(Id=images[role]["id"], Config=rt.defaults))))
    monkeypatch.setattr(tr.entry, "_compose_plan", lambda *a, **kw: (plan, {"transport": own}))
    monkeypatch.setattr(tr.candidate, "_inventory", lambda _: deepcopy(rt.rows))
    monkeypatch.setattr(
        tr.candidate, "_render", lambda *a, **kw: NS(returncode=0, stdout=json.dumps(resolved))
    )
    monkeypatch.setattr(tr.candidate, "_unchanged_pointers", lambda *a: None)
    monkeypatch.setattr(tr.core, "_paired_pin_baseline", lambda *a: {})
    monkeypatch.setattr(tr.frozen, "_verify", lambda *a, watch=None: {"transport": dict(result="healthy")})
    monkeypatch.setattr(tr.frozen, "preflight_capabilities", lambda *a, **kw: None)

    def git(source, action, *parts):
        if action == "ls-tree":
            return ""
        if action == "merge-base":
            return parts[-1]
        if parts[-1].endswith(".sh"):
            return "script"
        return "location ^~ /v1/service/transport/" if parts[-1].startswith(sha) else "old"

    monkeypatch.setattr(tr.core, "_git", git)
    monkeypatch.setattr(tr.guard_net, "listener_command", lambda *_: b"true")
    monkeypatch.setattr(tr, "_mounted", lambda r, files: tr.require(rt.files == files))

    def mutate(cmd, **kw):
        assert kw["additional_fds"] == (9,)
        assert PW not in str(cmd)
        rt.calls.append(cmd)
        current = rt.rows[0]
        if "up" in cmd:
            data = json.loads(kw["input"])
            assert list(data["services"]) == [role]
            spec = data["services"][role]
            assert "--no-start" in cmd and "--no-deps" in cmd and "--no-build" in cmd
            assert "build" not in spec and "depends_on" not in spec
            env = dict(pair.split("=", 1) for pair in rt.defaults.get("Env") or [])
            env.update({k: v.replace("$$", "$") for k, v in spec["environment"].items()})
            current["Config"]["Env"] = [k + "=" + v for k, v in env.items()]
            for field, key in (("User", "user"), ("WorkingDir", "working_dir")):
                current["Config"][field] = spec.get(key) or rt.defaults.get(field) or ""
            current["Config"]["Cmd"] = spec.get("command", rt.defaults.get("Cmd"))
            current["Config"]["Entrypoint"] = rt.defaults.get("Entrypoint")
            current.update(
                Id=("c" if current["Id"] == args.cid and args.cid == "b" * 64 else "f") * 64,
                State=dict(Status="created", StartedAt="pending", Running=False),
            )
            for mount in spec["volumes"]:
                next(m for m in current["Mounts"] if m["Destination"] == mount["target"])[
                    "Source"
                ] = mount["source"]
            if rt.fault == "group":
                current["HostConfig"]["GroupAdd"] = ["2000"]
            if rt.fault == "env":
                current["Config"]["Env"].append("EXTRA=changed")
            if rt.fault == "other":
                other["Image"] = "changed"
        else:
            assert cmd[-2:] == ["start", current["Id"]]
            if rt.fault == "start":
                return NS(returncode=1), []
            current["State"] = dict(
                Status="running",
                Pid=12,
                StartedAt="later",
                Running=True,
                Health=dict(Status="healthy"),
            )
            if gateway:
                rt.files = {k: p.read_bytes() for k, p in tr._bindings(current).items()}
        return NS(returncode=0), []

    monkeypatch.setattr(tr.frozen, "_run_mutation", mutate)
    rt.apply = lambda: tr._apply(client, root, root, args, {}, 9, lambda: None)
    return rt


@pytest.mark.parametrize("target", ["gateway", "cache"], indirect=True)
def test_a_restart_while_waiting_for_health_stops_at_once(target, monkeypatch):
    target.args.confirm = target.apply()["approval"]
    target.args.dry_run = False

    def verify(*_, watch=None):
        if watch is None:
            return {"transport": {"result": "healthy"}}
        watch.changed.append("다시 시작했다")
        return {"transport": {"result": "drift"}}

    monkeypatch.setattr(tr.frozen, "_verify", verify)
    monkeypatch.setattr(tr, "time", NS(monotonic=lambda: 0, sleep=lambda _: pytest.fail("다시 시작한 뒤에도 기다렸다")))
    with pytest.raises(ValueError):
        target.apply()


@pytest.mark.parametrize("target", ["gateway", "cache"], indirect=True)
def test_a_restart_after_health_is_not_a_success(target, monkeypatch):
    target.args.confirm = target.apply()["approval"]
    target.args.dry_run = False

    def restart(*_):
        # 시작한 뒤의 마지막 확인이 도는 동안 다시 시작한다.
        if any("start" in call for call in target.calls):
            target.rows[0]["RestartCount"] = 1
        return b"true"

    monkeypatch.setattr(
        tr.guard_net, "listener_gateway" if target.args.mode == "gateway" else "listener_command", restart)
    with pytest.raises(ValueError):
        target.apply()
    assert target.rows[0]["RestartCount"] == 1


@pytest.mark.parametrize("target", ["gateway", "cache"], indirect=True)
def test_change_then_rollback(target):
    rt = target
    old = tr._env(rt.rows[0])
    for mode in (
        rt.args.mode,
        "rollback-gateway" if rt.args.mode == "gateway" else "disable-valkey",
    ):
        rt.args.mode = mode
        rt.args.dry_run = True
        rt.args.cid = rt.rows[0]["Id"]
        plan = rt.apply()
        assert plan["result"] == "planned" and PW not in str(plan)
        assert not rt.calls
        rt.args.dry_run = False
        rt.args.confirm = plan["approval"]
        done = rt.apply()
        assert done["current_unchanged"] and len(rt.calls) == 2 and PW not in str(done)
        rt.calls.clear()
        if mode == "enable-valkey":
            assert tr._cache(tr._env(rt.rows[0]))[tr.PASSWORD] == PW
            rt.args.valkey_file = None
    assert tr._env(rt.rows[0]) == old and rt.files[tr.TEMPLATE] == b"old"


@pytest.mark.parametrize("target", ["gateway", "cache"], indirect=True)
@pytest.mark.parametrize(
    ("fault", "calls"), [("approval", 0), ("env", 1), ("other", 1), ("start", 2)]
)
def test_change_stops_on_drift(target, fault, calls):
    target.args.confirm = target.apply()["approval"]
    if fault == "approval":
        target.args.confirm = "0" * 64
    target.fault = fault
    target.args.dry_run = False
    with pytest.raises(ServiceReleaseError):
        target.apply()
    assert len(target.calls) == calls


@pytest.mark.parametrize("target", ["gateway", "cache"], indirect=True)
def test_reverse_after_start_failure(target):
    args = target.args
    args.confirm = target.apply()["approval"]
    args.dry_run = False
    target.fault = "start"
    with pytest.raises(ServiceReleaseError):
        target.apply()
    assert not target.rows[0]["State"]["Running"]
    target.fault = ""
    args.cid = target.rows[0]["Id"]
    args.mode = "disable-valkey" if args.valkey_file else "rollback-gateway"
    args.valkey_file = None
    args.dry_run = True
    args.confirm = target.apply()["approval"]
    args.dry_run = False
    assert target.apply()["result"] == "healthy"
    assert not tr._cache(tr._env(target.rows[0])) and target.files[tr.TEMPLATE] == b"old"


@pytest.mark.parametrize("target", ["gateway", "cache"], indirect=True)
def test_foreign_listener_prevents_mutation(target, monkeypatch):
    target.args.confirm = target.apply()["approval"]
    target.args.dry_run = False

    def foreign(cid, port):
        assert port == (12302 if target.args.mode == "gateway" else 12304)
        raise ValueError

    monkeypatch.setattr(tr.guard_net, "listener_owned", foreign)
    with pytest.raises(ValueError):
        target.apply()
    assert not target.calls


def test_listener_boundary(monkeypatch):
    guard = tr.guard_net
    row = "0: 0100007F:3010 x 0A x x x x x 123\n"

    def check(data, fd):
        monkeypatch.setattr(
            guard.Path, "read_text", lambda p: "header\n" + (data if p.name == "tcp" else "")
        )
        monkeypatch.setattr(guard.Path, "iterdir", lambda p: ["fd"])
        monkeypatch.setattr(guard.os, "readlink", lambda p: fd)
        monkeypatch.setattr(guard, "listener_command", lambda *_: b"PID\n1234\n")
        guard.listener_owned("a" * 64, 12304)

    sock = "socket:[123]"
    check(row, sock)
    for data, fd in [
        (row, "socket:[124]"),
        (row + row, sock),
        (row.replace("0100007F", "00000000"), sock),
        ("", sock),
    ]:
        with pytest.raises(ValueError):
            check(data, fd)


def test_gateway_rendered_rules(monkeypatch):
    guard = tr.guard_net
    env = dict(TRANSPORT_PUBLIC_API_PORT="12301", TRANSPORT_EXPORT_CONSUMER_CIDR="192.0.2.1/32")
    tpl = b"listen $" + b"{TRANSPORT_PUBLIC_API_PORT};"
    dump = b"# configuration file /etc/nginx/conf.d/default.conf:\nlisten 12301;\n# configuration file /etc/nginx/transport-export-allow.conf:\nallow 192.0.2.1/32;\ndeny all;\n# configuration file /etc/nginx/transport-mcp-allow.conf:\ndeny all;\n"
    monkeypatch.setattr(guard, "listener_owned", lambda *_: None)
    monkeypatch.setattr(guard, "listener_command", lambda *_: dump)
    guard.listener_gateway("cid", tpl, env)
    for bad, values in [
        (b"old", env),
        (tpl, dict(env, TRANSPORT_MCP_CONSUMER_CIDR="192.0.2.2")),
        (tpl, dict(env, TRANSPORT_EXPORT_CONSUMER_CIDR="192.0.2.2")),
    ]:
        with pytest.raises(ValueError):
            guard.listener_gateway("cid", bad, values)


@pytest.mark.parametrize("target", ["gateway", "cache"], indirect=True)
@pytest.mark.parametrize(
    "field,value",
    [
        ("mem_limit", "268435456"),
        ("memswap_limit", "268435456"),
        ("restart", "always"),
        ("security_opt", ["no-new-privileges:true"]),
        ("interval", "15s"),
        ("user", "0"),
    ],
)
def test_override_drift_before_recreate(target, field, value):
    spec = target.spec["healthcheck"] if field == "interval" else target.spec
    spec[field] = value
    with pytest.raises(ServiceReleaseError):
        target.apply()
    assert not target.calls


@pytest.mark.parametrize("target", ["cache"], indirect=True)
def test_disable_requires_new_api_owner(target, monkeypatch):
    args = target.args
    args.confirm = target.apply()["approval"]
    args.dry_run = False
    target.apply()
    args.mode = "disable-valkey"
    args.cid = target.rows[0]["Id"]
    args.valkey_file = None
    args.dry_run = True
    args.confirm = target.apply()["approval"]
    args.dry_run = False

    def wrong(cid, port):
        assert port == 12302 and cid != args.cid
        raise ValueError("foreign")

    monkeypatch.setattr(tr.guard_net, "listener_owned", wrong)
    monkeypatch.setattr(tr.guard_net, "listener_command", lambda *_: pytest.fail("인증 시도"))
    with pytest.raises(ValueError, match="foreign"):
        target.apply()


@pytest.mark.parametrize("outcome", ["remote", "same", "new", "login-drift", "stderr"])
def test_recreate_local_daemon(monkeypatch, outcome):
    for key in ("HOME", "DOCKER_CONTEXT", "DOCKER_HOST", "DOCKER_CONFIG", "DOCKER_TLS_VERIFY"):
        monkeypatch.setenv(key, "foreign")
    role = tr.API
    group = dict(runtime_services=[role], working_dir="/fixture", project="example")
    plan = dict(service="transport", group="core", argv=["docker", "compose"], **group)
    own = dict(groups=dict(core=group), images={role: dict(id="image")})
    login = _login_fixture()
    live = dict(row(role, **{tr.URL: tr.LOCAL, tr.PASSWORD: PW}, **login), Id="a" * 64)
    live["Config"]["Cmd"] = ["uvicorn", "--no-access-log"]
    monkeypatch.setattr(tr.candidate, "_inventory", lambda _: [live])
    monkeypatch.setattr(tr, "_cache_peer", lambda *_: None)
    monkeypatch.setattr(tr.frozen, "_verify", lambda *_, stopped=None, watch=None: {"transport": {"result": "healthy"}})
    monkeypatch.setattr(tr.frozen, "_secrets", lambda *_: [])

    def factory(**kw):
        assert kw == dict(base_url="unix:///var/run/docker.sock", timeout=10)
        api = NS(
            base_url="local",
            get_adapter=lambda _: NS(
                socket_path="/wrong" if outcome == "remote" else "/var/run/docker.sock"
            ),
        )
        return NS(api=api, images=NS(get=lambda _: NS(attrs=dict(Id="image"))))

    monkeypatch.setattr(tr.docker, "DockerClient", factory)
    calls = []

    def run(cmd, **kw):
        assert cmd[:4] == ["/usr/bin/docker", "--host", "unix:///var/run/docker.sock", "compose"]
        assert kw["env"] == tr.guard_net.local_environment() and "foreign" not in str(kw["env"])
        calls.append(cmd)
        if "config" in cmd:
            spec = dict(image="image", command=live["Config"]["Cmd"], environment=dict.fromkeys(login, ""))
            return NS(returncode=0, stdout=json.dumps(dict(services={role: spec})))
        assert "up" in cmd and PW in kw["input"] and PW not in str(cmd)
        actual = json.loads(kw["input"])["services"][role]["environment"]
        assert login.items() <= actual.items()
        if outcome == "stderr":
            return NS(returncode=1, stderr=login[tr.PREFIX+"PKCE_SECRET"]), []
        if outcome == "login-drift":
            live["Config"]["Env"].pop()
        if outcome in ("new","login-drift"):
            live["Id"] = "b" * 64
        return NS(returncode=0), []

    monkeypatch.setattr(tr.frozen.subprocess, "run", run)
    monkeypatch.setattr(tr.frozen, "_run_mutation", run)

    def recreate():
        return tr.frozen.recreate_current(
            plan, {"transport": own}, client=tr.local_client(), execute=True
        )

    if outcome == "remote":
        with pytest.raises(ServiceReleaseError):
            recreate()
        assert not calls
    elif outcome == "login-drift":
        with pytest.raises(ServiceReleaseError):
            recreate()
    else:
        result = recreate()
        assert "fixture-TRANSPORT" not in str(result)
        assert result["success"] is (outcome == "new") and PW not in str(result)
        assert len(calls) == 2


@pytest.mark.parametrize("target", ["gateway", "cache"], indirect=True)
@pytest.mark.parametrize(
    "defaults", [["DEFAULT_ONLY=1"], ["FIXTURE=a", "FIXTURE=b"], ["INVALID"], [tr.URL + "="]]
)
def test_image_environment_before_replacement(target, defaults):
    target.defaults["Env"] = defaults
    with pytest.raises(ServiceReleaseError):
        target.apply()
    assert target.calls == []


@pytest.mark.parametrize("target", ["gateway", "cache"], indirect=True)
def test_inherited_defaults_and_explicit_values(target):
    target.defaults.update(
        Env=["EMPTY=original", "FIXTURE=old", "OVERRIDE=old"], Cmd=["run"], Entrypoint=["/entry"]
    )
    target.spec.pop("command")
    target.spec.update(ports=[], extra_hosts=[], networks={}, group_add=[], ulimits={})
    cfg = target.rows[0]["Config"]
    cfg.update(User="", WorkingDir="", Entrypoint=["/entry"])
    cfg["Env"].extend(["EMPTY=", "OVERRIDE=changed"])
    target.args.confirm = target.apply()["approval"]
    target.args.dry_run = False
    assert target.apply()["success"]
    env = tr._env(target.rows[0])
    assert env["EMPTY"] == "" and env["FIXTURE"] == "$x$$y" and env["OVERRIDE"] == "changed"


@pytest.mark.parametrize("target", ["gateway", "cache"], indirect=True)
@pytest.mark.parametrize(
    "key,value",
    [
        ("command", ""),
        ("command", []),
        ("entrypoint", []),
        ("entrypoint", ""),
        ("unknown_option", True),
        ("working_dir", "/changed"),
    ],
)
def test_unprojectable_options(target, key, value):
    target.defaults["Cmd"] = ["run"]
    target.spec[key] = value
    with pytest.raises(ServiceReleaseError):
        target.apply()
    assert not target.calls


@pytest.mark.parametrize("target", ["gateway", "cache"], indirect=True)
@pytest.mark.parametrize("origin", ["live", "render", "both"])
@pytest.mark.parametrize(
    "field,key,value",
    [
        ("GroupAdd", "group_add", ["2000"]),
        ("Ulimits", "ulimits", {"nofile": 128}),
        ("ExtraHosts", "extra_hosts", ["example.invalid:127.0.0.1"]),
    ],
)
def test_unsupported_permissions_before_replacement(target, origin, field, key, value):
    if origin != "render":
        target.rows[0]["HostConfig"][field] = value
    if origin != "live":
        target.spec[key] = value
    with pytest.raises(ServiceReleaseError):
        target.apply()
    assert not target.calls


@pytest.mark.parametrize("target", ["gateway", "cache"], indirect=True)
def test_new_supplemental_group_stops_start(target):
    target.args.confirm = target.apply()["approval"]
    target.args.dry_run = False
    target.fault = "group"
    with pytest.raises(ServiceReleaseError):
        target.apply()
    assert len(target.calls) == 1


@pytest.mark.parametrize("target", ["gateway"], indirect=True)
def test_gateway_inherits_nginx_command(target):
    argv = ["nginx", "-g", "daemon off;"]
    target.defaults.update(Entrypoint=["/docker-entrypoint.sh"], Cmd=argv)
    target.rows[0]["Config"].update(
        User="", WorkingDir="", Entrypoint=["/docker-entrypoint.sh"], Cmd=argv
    )
    target.spec.pop("command")
    target.args.confirm = target.apply()["approval"]
    target.args.dry_run = False
    assert target.apply()["success"]
    assert target.rows[0]["Config"]["Cmd"] == argv


@pytest.mark.parametrize("target", ["cache"], indirect=True)
def test_image_user_cannot_reappear(target):
    target.defaults["User"] = "10001:10001"
    target.rows[0]["Config"]["User"] = ""
    with pytest.raises(ServiceReleaseError):
        target.apply()
    assert not target.calls


def _login_fixture():
    return {key: ("true" if key == tr.LOOP else "fixture-" + key) for key in tr.LOGIN}


def test_login_recreate_preserves_only_backend(monkeypatch):
    login = _login_fixture()
    live = row(tr.API, **login)
    live["Config"]["Cmd"] = ["uvicorn", "--no-access-log"]
    services = {name: {"environment": {}} for name in (tr.API, tr.CS, "frontend", "migrate")}
    services[tr.API].update(
        command=live["Config"]["Cmd"],
        env_file=["unused"],
        environment={**dict.fromkeys(login, ""), "OTHER": "untouched"},
    )
    manifest = dict(groups=dict(core=dict(project="example")))
    monkeypatch.setattr(tr.candidate, "_inventory", lambda _: [live])
    check = tr.preserve_current(None, manifest, "core", {"services": services})
    assert services[tr.API]["environment"] == {**login, "OTHER": "untouched"}
    assert "env_file" not in services[tr.API]
    assert all(not spec["environment"] for name, spec in services.items() if name != tr.API)
    check()
    live["Config"]["Env"].pop()
    with pytest.raises(ServiceReleaseError) as error:
        check()
    assert "fixture-" not in str(error.value)


@pytest.mark.parametrize(
    "fault", ["foreign", "renamed", "partial", "loop", "alias", "extra", "override", "access"]
)
def test_login_rejects_drift(fault):
    login = _login_fixture()
    key = tr.PREFIX + "PKCE_SECRET"
    services = {tr.API: {"command": ["--no-access-log"], "environment": {}}}
    if fault == "foreign":
        services["migrate"] = {"environment": {key: login[key]}}
    elif fault == "renamed":
        services[tr.CS] = {"environment": {"UNRELATED": login[key]}}
    elif fault == "partial":
        del login[key]
    elif fault == "loop":
        login[tr.LOOP] = "false"
    elif fault == "alias":
        login[key.lower()] = login.pop(key)
    elif fault == "extra":
        login[tr.PREFIX + "EXTRA"] = "fixture"
    elif fault == "override":
        services[tr.API]["environment"][key] = "other"
    else:
        services[tr.API]["command"] = ["uvicorn"]
    live = row(tr.API, **login)
    live["Config"]["Cmd"] = ["--no-access-log"]
    with pytest.raises(ServiceReleaseError):
        tr.preserve_login(services, live)


@pytest.mark.parametrize(
    "fault", ["none", "missing", "extra", "rw", "duplicate", "tamper", "model"]
)
def test_parking_gateway_binding_set(root, monkeypatch, fault):
    files = {key: name.encode() for key, name in tr.EDGE_FILES.items()}
    tr._store(root, files)
    paths = tr._material(root, files)
    live = row(tr.GATEWAY)
    mounts = [dict(Type="bind", Source=str(v), Destination=k, RW=False) for k, v in paths.items()]
    live.update(Mounts=mounts, State=dict(Running=True), Id="cid")
    spec = dict(volumes=[dict(type="bind", target=k, read_only=True) for k in paths])
    manifest = dict(
        groups=dict(admin=dict(project="example")), release_directory=str(root / "current")
    )
    monkeypatch.setattr(tr.candidate, "_inventory", lambda _: [live])
    monkeypatch.setattr(tr, "_mounted", lambda _, actual: tr.require(actual == files))
    calls = []
    monkeypatch.setattr(tr.guard_net, "listener_owned", lambda cid, port: calls.append((cid, port)))
    if fault == "missing":
        mounts.pop()
    elif fault == "extra":
        mounts.append(dict(mounts[0], Destination="/extra"))
    elif fault == "duplicate":
        mounts.append(mounts[-1])
    elif fault == "rw":
        mounts[-1]["RW"] = True
    elif fault == "model":
        spec["volumes"].pop()
    elif fault == "tamper":
        paths[tr.CALLBACK].chmod(0o600)
        paths[tr.CALLBACK].write_bytes(b"changed")

    def prepare():
        return tr.preserve_current(None, manifest, "admin", {"services": {tr.GATEWAY: spec}})

    if fault != "none":
        with pytest.raises(ServiceReleaseError):
            prepare()
        return
    check = prepare()
    assert calls == [("cid", 12311)]
    assert {v["target"]: v["source"] for v in spec["volumes"]} == {
        k: str(v) for k, v in paths.items()
    }
    assert all(v["read_only"] and not v["bind"]["create_host_path"] for v in spec["volumes"])
    mounts[-1]["Source"] = "/other"
    with pytest.raises(ServiceReleaseError):
        check()


def test_callback_only_change_is_reversible(monkeypatch):
    previous, current = "b" * 40, "a" * 40

    def git(_, action, *args):
        if action == "merge-base":
            return previous
        if action == "ls-tree":
            return args[-1]
        if args[-1].endswith("parking-callback.conf"):
            return args[-1].split(":")[0]
        return "location ^~ /v1/service/transport/"

    monkeypatch.setattr(tr.core, "_git", git)
    before, after = tr._gateway_files(None, current, previous, False)
    assert before[tr.CALLBACK] == previous.encode() and after[tr.CALLBACK] == current.encode()
    assert tr._gateway_files(None, current, previous, True) == (after, before)


def test_state_inode_matches_container_view(tmp_path):
    info = tmp_path.stat()
    cs = {"State": {"Running": True, "Pid": os.getpid()}}
    tr._check_state_inode(cs, str(tmp_path), [info.st_dev, info.st_ino])
    with pytest.raises(ServiceReleaseError):
        tr._check_state_inode(cs, str(tmp_path), [info.st_dev, info.st_ino + 1])
