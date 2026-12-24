"""host(webserver·daemon·storage migrate)와 앱 코드 서버의 Dagster나 Python 버전을 섞어 일회용 컨테이너로 실제로 돌린다.

사용(개발 PC의 WSL, 저장소 밖 임시 폴더를 WORK로):
    WORK=<임시 폴더> python3 mix_live.py <옛 host 이미지> <새 host 이미지> <앱 이미지> <저장소 경로>

앱 역할은 `defs.py`를 올린 `<앱 이미지>`의 코드 서버다. 새 버전 앱은 새 host 이미지로 띄운다. 상태 점검은 compose의 원문을 쓴다.
순서: 기준(옛 host + 옛 앱) → host만 올림 → 앱도 올림 → 앱, host 순서로 되돌림 → 옛 host + 새 앱.
마지막 조합은 새 앱의 Dagster가 host보다 높으면 상태 점검이 막아야 하고, 두 이미지의 Dagster가 같으면(Python만 바꿀 때) 그대로 돌아야 한다.
손으로 끄거나 켠 일정과 센서, 센서 커서가 단계마다 그대로인지도 본다.
`WORK`는 아직 없는 경로여야 한다. arm64를 에뮬레이션으로 돌리면 `SLOW=4`로 기다리는 시간을 늘린다. 둘을 함께 돌리면 `PREFIX`를 다르게 준다.
`CPUSET=0-3`처럼 주면 그 CPU에서만 돈다.
"""

import hashlib
import json
import os
import pathlib
import re
import shutil
import subprocess as sp
import sys
import time
from concurrent.futures import ThreadPoolExecutor

import yaml

OLD, NEW, APP, REPO = sys.argv[1:5]
REPO = pathlib.Path(REPO)
HERE = pathlib.Path(__file__).parent
W = pathlib.Path(os.environ["WORK"])
W.mkdir(parents=True)  # 이미 있으면 멈춘다 — 남의 폴더를 지우지 않는다
P = os.environ.get("PREFIX", "mgr-dag35-")
PG = P + "pg"
URL = "postgresql+psycopg2://kor_travel_dagster_shared_app:x@127.0.0.1:5432/dagster_shared"
LOC = "kortravelgeo_dagster.definitions"
results = []


def sh(*a, check=True, **k):
    r = sp.run(
        [str(x) for x in a],
        check=False,
        capture_output=True,
        text=True,
        timeout=k.pop("timeout", 300),
        **k,
    )
    if check and r.returncode:
        raise SystemExit(f"실패 {a[:6]}: {r.stdout[-1500:]} {r.stderr[-2500:]}")
    return r


def ok(name, cond, note=""):
    results.append((name, bool(cond)))
    print(("PASS " if cond else "FAIL ") + name + (f" — {note}" if note else ""), flush=True)


SLOW = float(os.environ.get("SLOW", "1"))


def until(fn, seconds, every=2):
    end = time.time() + seconds * SLOW
    last = err = None
    while time.time() < end:
        try:
            last = fn()
        except Exception as e:  # noqa: BLE001 - 아직 안 뜬 상태의 모든 실패를 다시 물어본다
            last, err = None, e
        if last:
            return last
        time.sleep(every)
    if err:
        print("  마지막 오류:", str(err)[-300:], flush=True)
    return last


compose = yaml.safe_load((REPO / "docker-compose.yml").read_text())
S = compose["services"]
(W / "dagster.yaml").write_bytes((REPO / "config/dagster-shared/dagster.yaml").read_bytes())
(W / "workspace.yaml").write_text(
    yaml.safe_dump(
        {"load_from": [{"grpc_server": {"host": "127.0.0.1", "port": 4000, "location_name": LOC}}]}
    )
)
(W / "app").mkdir()
(W / "app/rev").write_text("1")
shutil.copy(HERE / "defs.py", W / "app/defs.py")
sh("chmod", "-R", "a+rX", W)


def dg(name):
    return hashlib.sha256((W / name).read_bytes()).hexdigest()[:16]


def run(name, image, cmd, env=None, detach=True, vols=()):
    e = {
        "KOR_TRAVEL_DAGSTER_SHARED_PG_URL": URL,
        "DAGSTER_HOME": "/opt/dagster/dagster_home",
        **(env or {}),
    }
    a = [
        "docker",
        "run",
        *(["--cpuset-cpus", os.environ["CPUSET"]] if os.environ.get("CPUSET") else []),
        "--name",
        P + name,
        "--network",
        "container:" + PG,
        "--init",
        "-v",
        f"{W}/dagster.yaml:/opt/dagster/dagster_home/dagster.yaml:ro",
    ]
    for v in vols:
        a += ["-v", v]
    for k, v in e.items():
        a += ["-e", f"{k}={v}"]
    return sh(*a, *(["-d"] if detach else ["--rm"]), image, *cmd, timeout=600)


def rm(*n):
    sh("docker", "rm", "-f", *[P + x for x in n], check=False)


def psql(q):
    return sh(
        "docker",
        "exec",
        PG,
        "psql",
        "-h",
        "127.0.0.1",
        "-U",
        "kor_travel_dagster_shared_app",
        "-d",
        "dagster_shared",
        "-Atc",
        q,
    ).stdout.strip()


def migrate(image):
    return run(
        "migrate", image, ["/usr/local/bin/kor-travel-dagster-storage-migrate"], detach=False
    ).stdout


def migrate_beside(image, tag):
    """converge처럼 plane이 떠 있는 채로 migrate를 돌리고, 도는 동안 두 컨테이너의 상태 점검을 되풀이한다."""
    seen = []
    with ThreadPoolExecutor(1) as pool:
        job = pool.submit(migrate, image)
        while not job.done():
            codes = probe("web")[0], probe("daemon")[0]
            if not job.done():
                seen.append(codes)
        job.result()
    ok(tag, bool(seen) and all(x == (0, 0) for x in seen), f"도는 동안 {len(seen)}번 확인 {sorted(set(seen))}")


WS = [f"{W}/workspace.yaml:/opt/dagster/dagster_home/workspace.yaml:ro"]


def plane(image):
    d = {
        "KOR_TRAVEL_DAGSTER_INSTANCE_DIGEST": dg("dagster.yaml"),
        "KOR_TRAVEL_DAGSTER_WORKSPACE_DIGEST": dg("workspace.yaml"),
    }
    keep = (
        "KOR_TRAVEL_DAGSTER_DAEMON_POOL_SIZE",
        "KOR_TRAVEL_DAGSTER_DAEMON_POOL_MAX_OVERFLOW",
        "KOR_TRAVEL_DAGSTER_DAEMON_POOL_TIMEOUT_SECONDS",
    )
    run(
        "daemon",
        image,
        ["kor-travel-dagster-daemon", "run", "-w", "/opt/dagster/dagster_home/workspace.yaml"],
        {
            **d,
            "KOR_TRAVEL_DAGSTER_DAEMON_POSTGRES_URL": URL,
            "KOR_TRAVEL_DAGSTER_WORKSPACE_RELOAD_SECONDS": 60,
            **dict(zip(keep, ("4", "4", "10"), strict=True)),
            "DAGSTER_GRPC_TIMEOUT_SECONDS": 360,
            "DAGSTER_DAEMON_HEARTBEAT_TOLERANCE": 300,
        },
        vols=WS,
    )
    run(
        "web",
        image,
        [
            "kor-travel-dagster-webserver",
            "-h",
            "127.0.0.1",
            "-p",
            "11002",
            "-w",
            "/opt/dagster/dagster_home/workspace.yaml",
        ],
        {**d, "KOR_TRAVEL_DAGSTER_WEBSERVER_POOL_PRE_PING": "1"},
        vols=WS,
    )


def app(image):
    run(
        "app",
        image,
        [
            "dagster",
            "code-server",
            "start",
            "-h",
            "127.0.0.1",
            "-p",
            "4000",
            "-f",
            "/app/defs.py",
            "--location-name",
            LOC,
        ],
        {"DAGSTER_GRPC_TIMEOUT_SECONDS": 300, "PYTHONDONTWRITEBYTECODE": "1"},
        vols=[f"{W}/app:/app:ro"],
    )


def probe(which):
    """compose의 healthcheck 원문을 그대로 컨테이너 안에서 돌린다."""
    t = S["kor-travel-dagster-daemon" if which == "daemon" else "kor-travel-dagster-webserver"][
        "healthcheck"
    ]["test"][1:]
    t = [
        x.replace("$$", "$").replace("${KOR_TRAVEL_DAGSTER_WEBSERVER_PORT:-11002}", "11002")
        for x in t
    ]
    r = sh("docker", "exec", P + which, *t, check=False)
    return r.returncode, (r.stdout + r.stderr)[-300:]


def gql(q, v=None):
    code = "import json,sys,urllib.request as u;b=sys.stdin.buffer.read();print(u.urlopen(u.Request('http://127.0.0.1:11002/graphql',data=b,headers={'Content-Type':'application/json'}),timeout=60).read().decode())"
    r = sp.run(
        ["docker", "exec", "-i", P + "web", "python", "-I", "-c", code],
        check=False,
        input=json.dumps({"query": q, "variables": v or {}}),
        capture_output=True,
        text=True,
        timeout=90,
    )
    if r.returncode:
        raise RuntimeError(r.stderr[-400:])
    j = json.loads(r.stdout)
    if j.get("errors"):
        raise RuntimeError(str(j["errors"])[:600])
    return j["data"]


def launch(job, cfg=None):
    d = gql(
        "mutation($p:ExecutionParams!){launchRun(executionParams:$p){__typename ... on LaunchRunSuccess{run{runId}} ... on PythonError{message}}}",
        {
            "p": {
                "selector": {
                    "repositoryLocationName": LOC,
                    "repositoryName": "__repository__",
                    "jobName": job,
                },
                "runConfigData": cfg or {},
                "mode": "default",
            }
        },
    )["launchRun"]
    if d["__typename"] != "LaunchRunSuccess":
        raise RuntimeError(str(d))
    return d["run"]["runId"]


def status(r):
    return gql("query($r:ID!){runOrError(runId:$r){... on Run{status}}}", {"r": r})[
        "runOrError"
    ].get("status")


def finish(r, sec=180):
    return until(lambda: (s := status(r)) in ("SUCCESS", "FAILURE", "CANCELED") and s, sec)


def ticks(kind, after):
    f = (
        "scheduleOrError(scheduleSelector:$s){... on Schedule{scheduleState"
        if kind == "schedule"
        else "sensorOrError(sensorSelector:$s){... on Sensor{sensorState"
    )
    t = "ScheduleSelector" if kind == "schedule" else "SensorSelector"
    n = {"scheduleName": "every_minute"} if kind == "schedule" else {"sensorName": "ticker"}
    d = gql(
        f"query($s:{t}!){{{f}{{ticks(limit:20){{timestamp status runIds}}}}}}}}}}",
        {"s": {"repositoryLocationName": LOC, "repositoryName": "__repository__", **n}},
    )
    st = next(iter(d.values()))
    return [x for x in next(iter(st.values()))["ticks"] if x["timestamp"] > after]


def healthy(tag):
    w = until(lambda: probe("web")[0] == 0, 150, 5)
    ok(f"{tag}: webserver 상태 점검(버전 비교 포함)", w, "" if w else probe("web")[1])
    d = until(lambda: probe("daemon")[0] == 0, 200, 5)
    ok(f"{tag}: daemon 상태 점검", d, "" if d else probe("daemon")[1])


def exercise(tag):
    t0 = time.time()
    v = gql(
        "{version workspaceOrError{... on Workspace{locationEntries{name locationOrLoadError{... on RepositoryLocation{dagsterLibraryVersions{name version} repositories{jobs{name}}}}}}}}"
    )
    e = v["workspaceOrError"]["locationEntries"][0]["locationOrLoadError"]
    av = {x["name"]: x["version"] for x in e["dagsterLibraryVersions"]}["dagster"]
    print(f"  host {v['version']} / 앱 {av}", flush=True)
    r = launch("quick")
    ok(f"{tag}: run 하나", finish(r) == "SUCCESS")
    ev = gql(
        "query($r:ID!){logsForRun(runId:$r){... on EventConnection{events{__typename ... on LogMessageEvent{message}}}}}",
        {"r": r},
    )["logsForRun"]["events"]
    ok(
        f"{tag}: run의 이벤트와 로그 읽기",
        any(x["__typename"] == "RunSuccessEvent" for x in ev)
        and any("got 1" in x.get("message", "") for x in ev),
    )
    rs = {j: launch(j) for j in ("retried", "failing", "pooled", "things")}
    got = {j: finish(x) for j, x in rs.items()}
    ok(
        f"{tag}: 재시도, 실패, pool, asset",
        got
        == {"retried": "SUCCESS", "failing": "FAILURE", "pooled": "SUCCESS", "things": "SUCCESS"},
        str(got),
    )
    s = launch("slow", {"ops": {"nap": {"config": {"seconds": 300}}}})
    until(lambda: status(s) == "STARTED", 90)
    t = gql("mutation($r:String!){terminateRun(runId:$r){__typename}}", {"r": s})["terminateRun"][
        "__typename"
    ]
    ok(f"{tag}: run 멈추기", t == "TerminateRunSuccess" and finish(s, 120) == "CANCELED", t)
    sc = until(
        lambda: [x for x in ticks("schedule", t0) if x["status"] == "SUCCESS" and x["runIds"]],
        200,
        5,
    )
    ok(f"{tag}: schedule tick이 run을 만든다", sc and finish(sc[0]["runIds"][0]) == "SUCCESS")
    se = until(
        lambda: [x for x in ticks("sensor", t0) if x["status"] == "SUCCESS" and x["runIds"]], 200, 5
    )
    ok(f"{tag}: sensor tick이 run을 만든다", se and finish(se[0]["runIds"][0]) == "SUCCESS")
    ok(
        f"{tag}: sensor tick이 건너뛴다",
        until(lambda: [x for x in ticks("sensor", t0) if x["status"] == "SKIPPED"], 120, 5),
    )
    bad = [x for k in ("schedule", "sensor") for x in ticks(k, t0) if x["status"] == "FAILURE"]
    ok(f"{tag}: 실패한 tick 없음", not bad, str(bad)[:200])


def switch(kind, name, on):
    """화면에서 하듯 일정이나 센서를 켜고 끈다. 끄는 mutation은 지금 상태의 ID를 받는다."""
    field = f"{kind}Name"
    selector = {"repositoryLocationName": LOC, "repositoryName": "__repository__", field: name}
    K = kind.capitalize()
    if on:
        q = f"mutation($s:{K}Selector!){{r:start{K}({kind}Selector:$s){{__typename}}}}"
        got = gql(q, {"s": selector})["r"]["__typename"]
    else:
        state = gql(
            f"query($s:{K}Selector!){{r:{kind}OrError({kind}Selector:$s){{... on {K}{{{kind}State{{id}}}}}}}}",
            {"s": selector},
        )["r"][f"{kind}State"]["id"]
        verb = "stopRunningSchedule" if kind == "schedule" else "stopSensor"
        got = gql(f"mutation($i:String!){{r:{verb}(id:$i){{__typename}}}}", {"i": state})["r"][
            "__typename"
        ]
    if "Error" in got:
        raise RuntimeError(f"{kind} {name}: {got}")


def switches():
    """일정과 센서마다 (켜짐, 코드 기본값에서 바뀐 것인지)와 센서 커서."""
    d = gql(
        "query($r:RepositorySelector!){repositoryOrError(repositorySelector:$r){... on Repository{"
        "schedules{name scheduleState{status hasStartPermission}}"
        " sensors{name sensorState{status typeSpecificData{... on SensorData{lastCursor}}}}}}}",
        {"r": {"repositoryLocationName": LOC, "repositoryName": "__repository__"}},
    )["repositoryOrError"]
    state = {x["name"]: x["scheduleState"]["status"] for x in d["schedules"]}
    state |= {x["name"]: x["sensorState"]["status"] for x in d["sensors"]}
    cursors = {
        x["name"]: (x["sensorState"]["typeSpecificData"] or {}).get("lastCursor")
        for x in d["sensors"]
    }
    return state, int(cursors["ticker"] or 0)


CHOSEN = {
    "every_minute": "RUNNING",
    "stopped_by_hand": "STOPPED",
    "started_by_hand": "RUNNING",
    "ticker": "RUNNING",
    "sensor_stopped_by_hand": "STOPPED",
    "sensor_started_by_hand": "RUNNING",
}
seen_cursor = 0


def kept(tag):
    """켜고 끈 상태가 그대로이고 센서 커서가 처음으로 돌아가지 않았는지 본다."""
    global seen_cursor
    state, cursor = switches()
    ok(
        f"{tag}: 켜고 끈 일정과 센서, 센서 커서가 그대로",
        state == CHOSEN and cursor >= seen_cursor and (cursor or not seen_cursor),
        f"커서 {seen_cursor} → {cursor}" + ("" if state == CHOSEN else f" {state}"),
    )
    seen_cursor = cursor


def versions(image):
    code = "import importlib.metadata as m,platform;print(m.version('dagster'),platform.python_version())"
    return sh("docker", "run", "--rm", "--network", "none", "--entrypoint", "python", image, "-I", "-c", code).stdout.split()


def jobs():
    return {
        j["name"]
        for j in gql(
            "{workspaceOrError{... on Workspace{locationEntries{locationOrLoadError{... on RepositoryLocation{repositories{jobs{name}}}}}}}}"
        )["workspaceOrError"]["locationEntries"][0]["locationOrLoadError"]["repositories"][0][
            "jobs"
        ]
    }


def reload(tag, rev):
    (W / "app/rev").write_text(str(rev))
    m = gql(
        "mutation($n:String!){reloadRepositoryLocation(repositoryLocationName:$n){__typename ... on WorkspaceLocationEntry{loadStatus}}}",
        {"n": LOC},
    )["reloadRepositoryLocation"]
    ok(
        f"{tag}: 코드 서버 재적재로 새 job이 보인다",
        until(lambda: f"added_in_rev_{rev}" in jobs(), 90),
        str(m),
    )
    r = launch(f"added_in_rev_{rev}")
    ok(f"{tag}: 재적재 뒤 새 job 실행", finish(r) == "SUCCESS")


def restart_app(tag, rev, image):
    (W / "app/rev").write_text(str(rev))
    rm("app")
    # 코드 서버 안에서 돌던 run은 함께 죽지만 STARTED로 남아 동시 실행 자리를 차지한다. 치우지 않으면 느린 PC에서 다음 단계의 run이 밀린다.
    lost = psql("select run_id from runs where status in ('STARTING','STARTED')").split()
    app(image)
    for run_id in lost:
        gql(
            "mutation($r:String!){terminateRun(runId:$r,terminatePolicy:MARK_AS_CANCELED_IMMEDIATELY){__typename}}",
            {"r": run_id},
        )
    if lost:
        print(f"  코드 서버와 함께 끊긴 run {len(lost)}개를 취소로 표시")
    ok(
        f"{tag}: 코드 서버를 다시 만든 뒤 자동으로 다시 붙는다",
        until(lambda: f"added_in_rev_{rev}" in jobs(), 200, 5),
    )
    r = launch("quick")
    ok(f"{tag}: 그 뒤 run", finish(r) == "SUCCESS")


def schema():
    return psql("select version_num from alembic_version"), psql(
        "select md5(string_agg(x,E'\\n' order by x)) from (select table_name||'.'||column_name||':'||data_type x from information_schema.columns where table_schema='public' union all select indexdef from pg_indexes where schemaname='public') q"
    )


def errors(c):
    o = sh("docker", "logs", P + c, check=False)
    t = o.stdout + o.stderr
    return [
        line[:220]
        for line in t.splitlines()
        if re.search(r"Traceback|Error:|ERROR|not found in|unexpected keyword|deserializ", line)
    ]


rm("web", "daemon", "app", "migrate", "pg")
VERSIONS = {name: versions(image) for name, image in (("옛 host", OLD), ("새 host", NEW), ("옛 앱", APP))}
print("Dagster와 Python:", VERSIONS, flush=True)
try:
    sh(
        "docker",
        "run",
        "-d",
        "--name",
        PG,
        "-e",
        "POSTGRES_USER=kor_travel_dagster_shared_app",
        "-e",
        "POSTGRES_PASSWORD=x",
        "-e",
        "POSTGRES_DB=dagster_shared",
        "postgres:18",
        "-c",
        "fsync=off",
    )
    until(
        lambda: (
            sh(
                "docker",
                "exec",
                PG,
                "psql",
                "-h",
                "127.0.0.1",
                "-U",
                "kor_travel_dagster_shared_app",
                "-d",
                "dagster_shared",
                "-Atc",
                "select 1",
                check=False,
            ).returncode
            == 0
        ),
        90,
    )
    print("== 1. 옛 host + 옛 앱(기준)")
    migrate(OLD)
    base = schema()
    app(APP)
    plane(OLD)
    healthy("기준")
    for kind, name, on in (
        ("schedule", "stopped_by_hand", False),
        ("schedule", "started_by_hand", True),
        ("sensor", "sensor_stopped_by_hand", False),
        ("sensor", "sensor_started_by_hand", True),
    ):
        switch(kind, name, on)
    exercise("기준")
    kept("기준")
    held = launch("slow", {"ops": {"nap": {"config": {"seconds": 100}}}})
    until(lambda: status(held) == "STARTED", 90)
    old_run = launch("quick")
    finish(old_run)
    n_old = int(psql("select count(*) from runs"))
    print("== 2. 새 host로 전환(앱은 그대로, 도는 run 하나를 둔 채)")
    # converge와 같은 순서: 옛 daemon·webserver가 떠 있는 채로 새 이미지의 migrate를 먼저 돌린다.
    migrate_beside(NEW, "새 migrate가 도는 동안 옛 host가 정상")
    mid = schema()
    migrate(NEW)
    rm("web", "daemon")
    ok("storage revision·열·색인이 그대로", base == mid == schema(), f"{base[0]} → {mid[0]}")
    plane(NEW)
    healthy("새 host")
    ok("전환 전부터 돌던 run이 끝난다", finish(held, 200) == "SUCCESS")
    ok(
        "옛 run을 읽는다",
        status(old_run) == "SUCCESS" and int(psql("select count(*) from runs")) >= n_old,
    )
    kept("새 host + 옛 앱")
    exercise("새 host + 옛 앱")
    reload("새 host + 옛 앱", 2)
    restart_app("새 host + 옛 앱", 3, APP)
    print(
        "  daemon 오류 줄:",
        errors("daemon")[:6],
        "\n  webserver 오류 줄:",
        errors("web")[:6],
        "\n  앱 오류 줄:",
        [x for x in errors("app") if "on purpose" not in x][:6],
    )
    print("== 3. 앱도 새 버전으로")
    restart_app("새 host + 새 앱", 4, NEW)
    kept("새 host + 새 앱")
    exercise("새 host + 새 앱")
    reload("새 host + 새 앱", 5)
    new_run = launch("quick")
    finish(new_run)
    print("== 4. 되돌리기: 앱을 먼저 옛것으로, 그다음 host")
    restart_app("새 host + 되돌린 앱", 6, APP)
    migrate_beside(OLD, "옛 migrate가 도는 동안 새 host가 정상")
    rm("web", "daemon")
    plane(OLD)
    healthy("되돌린 host")
    ok("되돌린 뒤 storage가 그대로", schema() == base)
    ok("새 host가 남긴 run을 옛 host가 읽는다", status(new_run) == "SUCCESS")
    kept("되돌린 host")
    exercise("되돌린 host")
    print("  daemon 오류 줄:", errors("daemon")[:6])
    print("== 5. 옛 host + 새 앱")
    if VERSIONS["옛 host"][0] == VERSIONS["새 host"][0]:
        restart_app("옛 host + 새 앱", 7, NEW)
        healthy("옛 host + 새 앱")
        kept("옛 host + 새 앱")
        exercise("옛 host + 새 앱")
    else:
        rm("app")
        app(NEW)
        time.sleep(5)
        gql(
            "mutation($n:String!){reloadRepositoryLocation(repositoryLocationName:$n){__typename}}",
            {"n": LOC},
        )
        r = until(lambda: (p := probe("web")) and p[0] != 0 and "ceiling" in p[1] and p, 180, 5)
        ok("옛 host에 새 앱을 붙이면 상태 점검이 막는다", r, str(r)[:300])
finally:
    for c in ("daemon", "web", "app"):
        o = sh("docker", "logs", P + c, check=False)
        (W / f"{c}.log").write_text(o.stdout + o.stderr)
    if not os.environ.get("KEEP"):
        rm("web", "daemon", "app", "migrate", "pg")
    bad = [n for n, k in results if not k]
    print(f"== 합계 {len(results)}개, 실패 {len(bad)}개", bad)
sys.exit(bool([1 for _, k in results if not k]))
