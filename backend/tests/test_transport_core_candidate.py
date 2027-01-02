"""Transport 전용 core 후보 CLI의 before/after 계약."""

import argparse

from kor_travel_docker_manager import service_release_cli as entry


def test_core_cli_requires_separate_build_and_runtime_receipts():
    parser = argparse.ArgumentParser()
    entry.add_service_release_parser(parser.add_subparsers())
    args = parser.parse_args(
        [
            "service-release",
            "apply-core-candidate",
            "transport",
            "--source-clone",
            "/approved/source",
            "--source-sha",
            "a" * 40,
            "--build-receipt",
            "/approved/build.json",
            "--build-sha256",
            "b" * 64,
            "--receipt",
            "/approved/runtime.json",
            "--sha256",
            "c" * 64,
            "--dry-run",
        ]
    )
    assert args.release_action == "apply-core-candidate"
    assert args.dry_run and not args.confirm


import copy
import fcntl
import hashlib
import io
import json
import os
import shutil
import stat
import subprocess
import tarfile
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

import docker
import pytest
import test_service_release_candidate as paired

from kor_travel_docker_manager.services import core_candidate_profile as profiles
from kor_travel_docker_manager.services import persistent_dagster_state as persistent
from kor_travel_docker_manager.services import service_release as release
from kor_travel_docker_manager.services import service_release_candidate as candidate
from kor_travel_docker_manager.services import service_release_core_candidate as core
from kor_travel_docker_manager.services import transport_core_state as state
from kor_travel_docker_manager.services.registry import (
    TargetsConfigError,
    load_targets_config,
    transport_core_candidate_for_target,
    with_registrations,
)
from kor_travel_docker_manager.services.service_release import ServiceReleaseError

scenario = paired.scenario
URL = "https://github.com/digitie/kor-travel-transport.git"
BACKEND = "sha256:" + "e" * 64
NEW_FRONTEND = "sha256:" + "f" * 64
VOLUME_POLICY = persistent.policy_for("transport", "dagster-code-server")


def archive_bytes(path):
    stream = io.BytesIO()
    with tarfile.open(fileobj=stream, mode="w") as t:
        t.add(path, arcname="state")
    return stream.getvalue()


def code_server_command(location):
    """실제 compose의 code-server 모양 — 버전 비교가 여기서 어느 앱인지 읽는다."""
    return ["dagster", "code-server", "start", "-m", "fixture.definitions", "--location-name", location]


def _core_case(scenario, monkeypatch, service):
    """`service`의 배포 프로필과 registry 선언으로 만든 운영 모양. transport와 forest가 같은 코드를 지난다."""
    s = scenario
    s.profile = deploy = profiles.PROFILES[service]
    s.policy = persistent.policy_for(service, "dagster-code-server")
    url = s.url = f"https://github.com/digitie/kor-travel-{service}.git"
    cfg = load_targets_config()
    if service not in cfg["targets"]:
        cfg = with_registrations(cfg, service)  # 꺼 둔 등록을 켠 모양
    target = copy.deepcopy(cfg["targets"][service])
    target["external_project"]["working_dir"] = str(s.source.parent)
    lease = s.source.parent / "project.lock"
    lease.write_text("")
    lease.chmod(0o600)
    target["core_candidate"]["project_lease"] = str(lease)
    s.config = {
        "targets": {service: target},
        "containers": cfg["containers"],
        "service_releases": {service: copy.deepcopy(cfg["service_releases"][service])},
    }
    for group in s.config["service_releases"][service]["groups"].values():
        group["env_file"] = str(s.source.parent / ".env.prod")
    (s.source.parent / ".env.prod").write_text("PASSWORD=fixture$secret\n")
    rootenv = s.source.parent / "manager.env"
    rootenv.write_text("ROOT_KEY=private-root-fixture\n")
    monkeypatch.setattr(core, "get_env_path", lambda: str(rootenv))
    for name in [
        "docker-compose.yml",
        "docker-compose.shared.yml",
        f"docker-compose.{service}-admin.yml",
    ]:
        (s.source.parent / name).write_text("services: {}\n")
    override = s.source.parent / f"{service}.override.yml"
    override.write_text("services: {}\n")
    s.config["service_releases"][service]["groups"]["core"]["config_files"][-1] = str(override)
    for old, new in [
        (paired.UI, "frontend"),
        ("api", "backend"),
        ("dagster", "dagster-code-server"),
    ]:
        s.records[new] = s.records.pop(old)
    if deploy.public_web is None:
        del s.records["frontend"]
    for name in [f"{service}-admin-web", f"{service}-api-gateway", "migrate"]:
        s.records[name] = copy.deepcopy(s.records["backend"])
    for i, (name, record) in enumerate(s.records.items(), 1):
        record["Id"] = f"{i:064x}"
        record["Config"]["Labels"] = {
            "com.docker.compose.project": deploy.project,
            "com.docker.compose.service": name,
        }
        record["Config"]["Env"] = [
            "PASSWORD=fixture$secret",
            "RELEASE_SHA=" + "0" * 40,
            "RUN_DB_MIGRATIONS=false",
            "COLLECTOR_MODE=preserve",
        ]
        record["Mounts"] = []
        record["HostConfig"] = {"Binds": ["ordered-first", "ordered-second"]}
        record["State"]["Status"] = "running"
    s.records["migrate"]["State"]["Running"] = False
    s.records["migrate"]["State"]["Status"] = "exited"
    paired.git(s.source, "remote", "set-url", "origin", url)
    versions = s.source / "backend/alembic/versions"
    versions.mkdir(parents=True)
    (versions / "0042.py").write_text(
        "revision = '0042_reference_export_artifacts'\ndown_revision = None\n"
    )
    scripts = s.source / "scripts"
    scripts.mkdir()
    (scripts / "deploy-prod-remote.sh").write_text('release_lock_path="' + str(lease) + '"\n')
    paired.git(s.source, "add", "scripts")
    paired.git(s.source, "add", "backend")
    paired.git(s.source, "commit", "-qm", "approved core migration head only")
    s.sha = paired.git(s.source, "rev-parse", "HEAD")
    paired.git(s.source, "update-ref", "refs/remotes/origin/main", s.sha)
    s.tree = paired.git(s.source, "rev-parse", "HEAD^{tree}")
    for metadata in s.metadata.values():
        metadata["Config"]["Labels"]["org.opencontainers.image.source"] = url
    s.metadata[BACKEND] = {
        "Id": BACKEND,
        "Architecture": deploy.architecture,
        "Os": "linux",
        "Created": "2026-11-12T00:00:00Z",
        "Config": {"Env": ["RELEASE_SHA=" + s.sha], "Labels": {}},
    }
    s.metadata[NEW_FRONTEND] = copy.deepcopy(s.metadata[BACKEND])
    s.metadata[NEW_FRONTEND]["Id"] = NEW_FRONTEND
    s.metadata[NEW_FRONTEND]["Config"]["User"] = "node"
    s.old_state = s.source.parent / "old/dagster/state"
    (s.old_state / "artifacts").mkdir(parents=True)
    (s.old_state / "compute_logs").mkdir()
    (s.old_state / "artifacts/value.bin").write_bytes(b"actual-fixture-state\x00\xff")
    (s.old_state / "compute_logs/run.out").write_text("retained old compute output")
    (s.old_state / "artifacts/value.bin").chmod(0o640)
    s.new_state = s.source.parent / "new/dagster/state"
    s.fingerprint = state.scan_state(s.old_state)
    built = {"backend": BACKEND, "frontend": NEW_FRONTEND, "dagster-code-server": BACKEND}
    images = {role: built[role] for role in deploy.runtime}
    s.runtime = {
        "version": 1,
        "release_sha": s.sha,
        "images": images,
        "schema_revisions": ["0042_reference_export_artifacts"],
        "state": {
            "source_container": s.records["dagster-code-server"]["Id"],
            "fingerprint": s.fingerprint,
            "manifest": state.state_manifest(s.fingerprint),
        },
        "instigators": [
            {
                "location": deploy.location,
                "repository": "transport-repo",
                "kind": "schedule",
                "name": "collect",
                "status": "RUNNING",
            },
            {
                "location": "other-project",
                "repository": "other-repo",
                "kind": "sensor",
                "name": "keep",
                "status": "RUNNING",
            },
        ],
    }
    s.normal = {
        "version": 1,
        "kind": f"{service}-normal-build",
        "normalDockerBuild": True,
        "mode": "NORMAL_BUILD_ONLY",
        "actualApplyAllowed": False,
        "deployReady": False,
        "release_sha": s.sha,
        "tree": s.tree,
        "source": url,
        "architecture": deploy.architecture,
        "output": "docker",
        "images": {**images, "migrate": BACKEND},
        "artifacts": {},
    }
    for role, image_id in [("backend", BACKEND), ("frontend", NEW_FRONTEND)]:
        if role not in images:
            continue
        digest = hashlib.sha256(role.encode()).hexdigest()
        s.normal["artifacts"][role] = {
            "imageID": image_id,
            "loaded": True,
            "normalDockerBuild": True,
            "architecture": deploy.architecture,
            "COPY": {"sha256": digest},
        }
        s.metadata[image_id]["Config"]["Labels"] = {
            "org.opencontainers.image.revision": s.sha,
            "org.opencontainers.image.source": url,
            f"io.kor-travel-{service}.source-tree": s.tree,
            f"io.kor-travel-{service}.build-role": role,
            f"io.kor-travel-{service}.copy-sha256": digest,
        }
    if deploy.public_web:
        # 실제 normal producer처럼 public 두 입력의 명시 hash와 runner 기본값을 둔다.
        public = {"NEXT_PUBLIC_API_BASE_URL": "https://old-api.invalid", "NEXT_PUBLIC_API_PORT": "8000"}
        hashes = {key: hashlib.sha256(value.encode()).hexdigest() for key, value in public.items()}
        public_label = hashlib.sha256(
            json.dumps(hashes, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
        old_frontend = s.records["frontend"]["Image"]
        s.metadata[old_frontend]["Config"]["Env"] = [key + "=" + value for key, value in public.items()]
        s.metadata[NEW_FRONTEND]["Config"]["Env"].extend(
            key + "=" + value for key, value in public.items()
        )
        s.records["frontend"]["Config"]["Env"].extend(
            key + "=" + value for key, value in public.items()
        )
        s.normal["artifacts"]["frontend"]["publicInputHashes"] = hashes
        s.metadata[NEW_FRONTEND]["Config"]["Labels"]["io.kor-travel-transport.public-input-sha256"] = (
            public_label
        )
    profile = entry._profile(
        service, entry._declaration(service, s.config), ["migrate=" + paired.OTHER]
    )
    (s.root / "current/map").unlink()
    s.current = release.adopt_release(profile, root=s.root, client=s.client)
    s.resolved = {
        "services": {
            name: {"image": r["Image"], "environment": {}, "volumes": []}
            for name, r in s.records.items()
        }
    }
    s.resolved["services"]["dagster-code-server"]["command"] = code_server_command(deploy.location)
    monkeypatch.setattr(core.os, "geteuid", lambda: 0)

    @contextmanager
    def lock():
        s.locked.append(True)
        try:
            yield
        finally:
            s.locked.pop()

    monkeypatch.setattr(core, "manager_mutation_lock", lock)
    # Private 0700 /dev/shm fixture; production ancestor validation stays strict.
    monkeypatch.setattr(state, "_lease_ancestors", lambda p: release._directory(p.parent))
    monkeypatch.setattr(
        candidate,
        "current_pinned_runtime_release",
        lambda: SimpleNamespace(to_payload=lambda: {"pins": "unchanged"}),
    )
    monkeypatch.setattr(
        core.frozen,
        "_secrets",
        lambda manifests: [("PASSWORD", "fixture$secret"), ("ROOT_KEY", "private-root-fixture")],
    )
    s.steps, s.hooks = [], {}
    s.fingerprint_reads, s.fs_probes = [], []
    s.schema = list(s.runtime["schema_revisions"])
    s.live_instigators = copy.deepcopy(s.runtime["instigators"])
    s.live_instigators[0]["status"] = "STOPPED"
    s.runs, s.workers = [], []

    def graphql(query, records, config):
        if query == "{version}":
            return {"version": "1.13.35"}
        if "repositoriesOrError" in query:
            repos = []
            for row in s.live_instigators:
                repos.append(
                    {
                        "name": row["repository"],
                        "location": {"name": row["location"]},
                        "schedules": [
                            {"name": row["name"], "scheduleState": {"status": row["status"]}}
                        ]
                        if row["kind"] == "schedule"
                        else [],
                        "sensors": [{"name": row["name"], "sensorState": {"status": row["status"]}}]
                        if row["kind"] == "sensor"
                        else [],
                    }
                )
            return {"repositoriesOrError": {"__typename": "RepositoryConnection", "nodes": repos}}
        return {"runsOrError": {"__typename": "Runs", "results": copy.deepcopy(s.runs)}}

    monkeypatch.setattr(core, "_graphql", graphql)

    def fingerprint(cid, lease_fd, *, docker_host=None):
        assert docker_host == (persistent.LOCAL_DOCKER_HOST if s.runtime["version"] == 2 else None)
        s.fingerprint_reads.append(cid)
        if cid == s.runtime["state"]["source_container"]:
            return state.scan_state(s.old_state)
        return state.scan_state(s.new_state)

    monkeypatch.setattr(core, "_fingerprint", fingerprint)

    def probe(cid, script, lease_fd, *, docker_host=None):
        assert docker_host == (persistent.LOCAL_DOCKER_HOST if s.runtime["version"] == 2 else None)
        state.check_lease(lease_fd, lease)
        if script == s.policy.filesystem_probe():
            s.fs_probes.append(cid)
            info = s.volume_root.stat()
            return [info.st_dev, info.st_ino + getattr(s, "probe_inode_delta", 0)]
        return list(s.schema) if script == core._SCHEMA_PROBE else list(s.workers)

    monkeypatch.setattr(core, "_probe", probe)

    def get_archive(cid, path):
        source = s.old_state if cid == s.runtime["state"]["source_container"] else s.new_state
        if path == "/opt":
            return iter([]), {"mode": 0x800001ED, "linkTarget": ""}
        if path == "/opt/dagster":
            raise docker.errors.NotFound("fixture parent absent")
        assert path == state.STATE_PATH
        if not source.exists():
            raise docker.errors.NotFound("fixture state absent")
        return iter([archive_bytes(source)]), {"name": "state", "mode": 0x800001ED}

    def put_archive(cid, path, stream):
        assert path == "/opt" and cid == s.records["dagster-code-server"]["Id"]
        assert not s.records["dagster-code-server"]["State"]["Running"]
        s.new_state.parent.parent.mkdir(parents=True, exist_ok=True)
        with tarfile.open(fileobj=stream, mode="r:") as t:
            t.extractall(s.new_state.parent.parent, filter="data")
        return True

    s.client.api = SimpleNamespace(
        get_archive=get_archive,
        put_archive=put_archive,
        inspect_container=lambda cid: copy.deepcopy(
            next(r for r in s.records.values() if r["Id"] == cid)
        ),
    )

    def state_child(operation, cid, image_id, stage, fingerprint, lease_fd):
        assert s.locked
        state.check_lease(lease_fd, lease)
        s.steps.append(operation)
        if hook := s.hooks.get(operation):
            hook()
        snapshot = stage / "state.tar"
        if operation == "snapshot":
            state.save_archive(s.client, cid, snapshot)
            assert state.archive_semantic(snapshot) == state.semantic(fingerprint)
        else:
            state.restore_state(s.client, cid, image_id, snapshot, state.semantic(fingerprint))

    monkeypatch.setattr(core, "_state_child", state_child)
    monkeypatch.setattr(
        core.candidate,
        "_render",
        lambda *a, **kw: subprocess.CompletedProcess(a, 0, json.dumps(s.resolved), ""),
    )

    def mutation(argv, *, additional_fds, **kwargs):
        assert s.locked and len(additional_fds) == 1
        state.check_lease(additional_fds[0], lease)
        s.calls.append((argv, kwargs))
        if s.runtime["version"] == 2:
            assert argv[:4] == ["docker", "--host", persistent.LOCAL_DOCKER_HOST, "compose"]
        phase = "create" if "--no-start" in argv else "start"
        s.steps.append(phase)
        frozen = json.loads(kwargs["input"])
        assert argv[-len(deploy.runtime):] == sorted(deploy.runtime)
        assert "migrate" not in argv
        assert set(frozen["services"]) == deploy.runtime
        assert all("depends_on" not in v for v in frozen["services"].values())
        if phase == "create":
            assert "--no-deps" in argv and "--no-build" in argv and "never" in argv
            for i, role in enumerate(sorted(deploy.runtime), 100):
                record = s.records[role]
                record["Id"], record["Image"] = f"{i + len(s.calls):064x}", frozen["services"][role]["image"]
                record["State"].update(Status="created", Running=False)
                record["Config"]["Env"] = [
                    k + "=" + v.replace("$$", "$")
                    for k, v in frozen["services"][role]["environment"].items()
                ]
            if hasattr(s, "mount_state_volume"):
                s.mount_state_volume()
        else:
            if not hasattr(s, "mount_state_volume"):
                assert state.semantic(state.scan_state(s.new_state)) == state.semantic(s.fingerprint)
            for role in deploy.runtime:
                s.records[role]["State"].update(Status="running", Running=True)
        if hook := s.hooks.get(phase):
            hook()
        return subprocess.CompletedProcess(
            argv, getattr(s, "exit_" + phase, 0), "", "fixture$secret failed"
        ), getattr(s, "signals_" + phase, [])

    monkeypatch.setattr(core.frozen, "_run_mutation", mutation)

    def factory():
        assert s.locked
        s.steps.append("factory")
        return s.client

    s.factory = factory
    s.receipt_path = s.source.parent / "runtime.json"
    s.build_path = s.source.parent / "normal.json"
    return s


@pytest.fixture
def core_case(scenario, monkeypatch):
    return _core_case(scenario, monkeypatch, "transport")


def apply_core(s, *, execute=True, service=None):
    s.receipt_path.write_text(json.dumps(s.runtime))
    s.build_path.write_text(json.dumps(s.normal))
    return core.apply_transport_core_candidate(
        service or s.profile.service,
        source_clone=s.source,
        source_sha=s.sha,
        root=s.root,
        config=s.config,
        receipt_path=s.receipt_path,
        receipt_sha256=hashlib.sha256(s.receipt_path.read_bytes()).hexdigest(),
        build_receipt_path=s.build_path,
        build_receipt_sha256=hashlib.sha256(s.build_path.read_bytes()).hexdigest(),
        execute=execute,
        client_factory=s.factory,
    )


def _volume_case(s, monkeypatch):
    s.original_state_proof = copy.deepcopy(s.runtime["state"])
    s.volume_root = s.source.parent / "volumes" / s.policy.name / "_data"
    shutil.copytree(s.old_state, s.volume_root)
    marker = s.volume_root / persistent.GENERATION_FILE
    generation = "a1" * 16
    marker.write_text(generation + "\n")
    marker.chmod(0o444)
    s.volume_info = {
        "Name": s.policy.name,
        "Driver": "local",
        "Scope": "local",
        "Mountpoint": str(s.volume_root),
        "CreatedAt": "2026-11-24T08:00:00+09:00",
        "Options": None,
    }
    s.client.api.base_url = "http+docker://localhost"
    s.client.api.inspect_volume = lambda name: copy.deepcopy(s.volume_info)
    mount = {
        "type": "volume",
        "source": "dagster-state",
        "target": state.STATE_PATH,
        "volume": {"nocopy": True},
    }
    config = s.source.parent / "dagster.yaml"
    config.write_text("storage: {}\n")
    config_target = "/opt/dagster/dagster_home/dagster.yaml"
    collector_target = "/app/collector-state"
    collector_name = "fixture-opinet-collector"
    existing_mounts = [
        {"Type": "bind", "Source": str(config), "Destination": config_target,
         "RW": False, "Propagation": "rprivate"},
        {"Type": "volume", "Name": collector_name, "Source": str(s.source.parent / collector_name),
         "Destination": collector_target, "RW": True, "Propagation": ""},
    ]
    s.records["dagster-code-server"]["Mounts"] = copy.deepcopy(existing_mounts)
    s.resolved["volumes"] = {
        "dagster-state": {"name": s.policy.name, "external": True},
        "collectors": {"name": collector_name},
    }
    s.resolved["services"]["dagster-code-server"]["volumes"] = [
        {"type": "bind", "source": str(config), "target": config_target, "read_only": True},
        {"type": "volume", "source": "collectors", "target": collector_target},
        mount,
    ]
    s.runtime["version"] = 2
    s.runtime["state"] = {
        "source_container": s.original_state_proof["source_container"],
        "volume": {
            "name": s.policy.name,
            "driver": "local",
            "scope": "local",
            "mountpoint": str(s.volume_root),
            "createdAt": s.volume_info["CreatedAt"],
            "generation": generation,
        },
    }

    def mount_state_volume():
        cs = s.records["dagster-code-server"]
        cs["Mounts"] = [*copy.deepcopy(existing_mounts), {
            "Type": "volume",
            "Name": s.policy.name,
            "Source": str(s.volume_root),
            "Destination": state.STATE_PATH,
            "Driver": "local",
            "RW": True,
            "Mode": "z",
            "Propagation": "",
        }]
        cs["HostConfig"]["Mounts"] = [{
            "Type": "volume",
            "Source": s.policy.name,
            "Target": state.STATE_PATH,
            "VolumeOptions": {"NoCopy": True, "DriverConfig": {}},
        }]

    def unexpected_archive(*args, **kwargs):
        pytest.fail("persistent state attempted the legacy archive path")

    s.mount_state_volume = mount_state_volume
    monkeypatch.setattr(core, "_state_child", unexpected_archive)
    return s


@pytest.fixture
def volume_case(core_case, monkeypatch):
    return _volume_case(core_case, monkeypatch)


@pytest.fixture
def forest_case(scenario, monkeypatch):
    s = _volume_case(_core_case(scenario, monkeypatch, "forest"), monkeypatch)
    s.mount_state_volume()  # 새 앱은 처음부터 volume으로 돈다 — writable layer 인계가 없다.
    return s


@pytest.mark.parametrize("execute", [False, True])
def test_forest_deploys_its_two_roles_on_its_own_volume(forest_case, execute):
    s = forest_case
    original = copy.deepcopy(s.records)
    result = apply_core(s, execute=execute)
    assert result["success"] is True, result
    for role in set(original) - {"backend", "dagster-code-server"}:
        assert s.records[role] == original[role]
    current = release.read_current_release("forest", root=s.root)
    if not execute:
        assert current == s.current and s.calls == []
        return
    assert s.steps == ["factory", "create", "start"]
    assert {role: current["images"][role]["id"] for role in ("backend", "dagster-code-server", "migrate")} == {
        "backend": BACKEND, "dagster-code-server": BACKEND, "migrate": BACKEND}
    assert current["groups"]["admin"] == s.current["groups"]["admin"]


_FOREST_DOC = Path(__file__).resolve().parents[2] / "docs" / "forest-onboarding.md"


def _filled(example, real):
    """문서 예시의 `<…>` 자리만 실제 값으로 채운다. 키가 하나라도 다르면 KeyError나 비교 실패로 드러난다."""
    if isinstance(example, dict):
        assert set(example) == set(real)
        return {key: _filled(value, real[key]) for key, value in example.items()}
    return real if isinstance(example, str) and example.startswith("<") else example


def test_forest_documented_volume_and_receipt_pass_the_real_checks(forest_case, tmp_path):
    """첫 기동 문서의 명령으로 만든 볼륨과 receipt 예시를 그대로 꺼내 배포 코드에 넣는다."""

    s = forest_case
    text = _FOREST_DOC.read_text(encoding="utf-8")
    shutil.rmtree(s.volume_root)
    s.volume_root.mkdir(mode=0o755)
    commands = text[text.index("STATE="):]
    commands = commands[:commands.index("```")]
    shims, log = tmp_path / "bin", tmp_path / "install.log"
    shims.mkdir()
    for name, body in {
        "docker": f"echo '{s.volume_root}'",
        "sudo": 'exec "$@"',
        # 소유자는 root만 바꿀 수 있다. 요청한 값은 기록하고 나머지만 실행한다.
        "install": f'echo "$*" >> \'{log}\'; [ "$1 $2 $3 $4 $6" = "-d -m 755 -o -g" ]; shift 7; exec mkdir -p -m 755 "$@"',
    }.items():
        (shims / name).write_text(f"#!/bin/bash\n{body}\n")
        (shims / name).chmod(0o755)
    env = {**os.environ, "PATH": f"{shims}:{os.environ['PATH']}"}
    for _ in range(2):  # 다시 돌려도 표식을 바꾸지 않는다
        subprocess.run(["bash", "-euc", commands], check=True, env=env)
        marker = (s.volume_root / persistent.GENERATION_FILE).read_text()
    calls = log.read_text().splitlines()
    assert any(f"-o 0 -g 0 {s.volume_root}" in call for call in calls)
    assert any(f"-o 10001 -g 10001 {s.volume_root}/artifacts {s.volume_root}/compute_logs" in call for call in calls)
    proof = persistent.observe_volume_proof(s.policy, s.client)
    assert proof["generation"] + "\n" == marker
    s.runtime["state"]["volume"] = proof

    example = json.loads(text[text.index("```json") + 7:].split("```")[0])
    documented, rows = example.pop("instigators"), s.runtime["instigators"]
    assert {row["kind"] for row in documented} == {"schedule", "sensor"}
    assert all(set(row) == set(real) and row["status"] == "STOPPED" for row in documented for real in rows)
    revisions = example.pop("schema_revisions")
    assert revisions == ["0001_initial"] and isinstance(s.runtime["schema_revisions"], list)
    rest = {key: s.runtime.pop(key) for key in ("instigators", "schema_revisions")}
    s.runtime = _filled(example, s.runtime) | rest

    with pytest.raises(ServiceReleaseError, match="artifact 또는 compute log"):
        apply_core(s, execute=False)  # 실행 기록이 하나도 없는 볼륨
    (s.volume_root / "compute_logs" / "run").mkdir()
    result = apply_core(s)
    assert result["success"] is True, result


def _forest_block(start):
    """문서에서 `start`가 든 bash 블록을 그 줄부터 끝까지 꺼낸다."""
    text = _FOREST_DOC.read_text(encoding="utf-8")
    assert text.count(start) == 1, start
    commands = text[text.index(start):]
    return commands[:commands.index("```")]


def _run_forest_commands(tmp_path, commands, **env):
    """문서대로 사람이 붙여 넣는 셸(대화형)에서 돌린다. 한 명령이 멈춰도 다음 줄은 계속 읽는다."""
    shims, log = tmp_path / "bin", tmp_path / "calls.log"
    shims.mkdir()
    log.touch()
    for name in ("docker", "sudo", "install", "k"):
        failing = name == "docker" and env.pop("DOCKER_FAILS", False)
        (shims / name).write_text(f"#!/bin/bash\necho \"{name} $*\" >> '{log}'\nexit {int(bool(failing))}\n")
        (shims / name).chmod(0o755)
    clean = {key: value for key, value in os.environ.items() if not key.startswith(("KOR_TRAVEL_", "STATE", "APP"))}
    done = subprocess.run(
        ["bash", "--norc", "--noprofile", "-i"], input=commands + "\necho END\n", text=True, capture_output=True,
        env={**clean, "PATH": f"{shims}:{os.environ['PATH']}", **env}, check=False, timeout=60,
        start_new_session=True)
    assert "END" in done.stdout, done.stderr
    return log.read_text().splitlines(), done


def test_forest_document_touches_nothing_when_the_volume_lookup_fails(tmp_path):
    calls, _ = _run_forest_commands(tmp_path, _forest_block("STATE="), DOCKER_FAILS="1")
    assert len(calls) == 1 and calls[0].startswith("docker volume inspect"), calls


@pytest.mark.parametrize("start, name", [
    ('install -d -m 755 "${APP:?}"', "APP"),
    ('sudo sh -c "cd ${KTDM:?}', "KTDM"),
])
def test_forest_document_stops_when_a_folder_variable_is_empty(tmp_path, start, name):
    first = [line for line in _forest_block(start).splitlines() if f"${{{name}:?}}" in line]
    assert first
    commands = "\n".join(line.rstrip("|").rstrip() + ('"' if line.count('"') % 2 else "") for line in first)
    calls, done = _run_forest_commands(tmp_path, commands)
    assert calls == [] and f"{name}: " in done.stderr


@pytest.mark.parametrize("key", ["", "forest-test-key"])
def test_forest_document_needs_the_encryption_key_and_drops_it_after_the_restart(tmp_path, key):
    core = _forest_block("core() {").splitlines()[0]
    restart = _forest_block("core up -d --no-build --pull never --no-deps --force-recreate").splitlines()[0]
    commands = f'{core}\n{restart}\necho "KEY=[${{KOR_TRAVEL_FOREST_CREDENTIAL_ENCRYPTION_KEY-unset}}]"'
    calls, done = _run_forest_commands(tmp_path, commands, KOR_TRAVEL_FOREST_CREDENTIAL_ENCRYPTION_KEY=key)
    if key:
        assert len(calls) == 1 and "--force-recreate" in calls[0] and "KEY=[unset]" in done.stdout
    else:
        assert calls == [] and "암호화 키가 비어 있다" in done.stderr


@pytest.mark.parametrize("change", ["layer-state", "arm64", "transport-kind", "transport-label", "frontend"])
def test_forest_refuses_a_transport_shaped_candidate(forest_case, change):
    s = forest_case
    if change == "layer-state":
        s.runtime["version"], s.runtime["state"] = 1, s.original_state_proof
    elif change == "arm64":
        s.metadata[BACKEND]["Architecture"] = "arm64"
    elif change == "transport-kind":
        s.normal["kind"] = "transport-normal-build"
    elif change == "transport-label":
        labels = s.metadata[BACKEND]["Config"]["Labels"]
        labels["io.kor-travel-transport.source-tree"] = labels.pop("io.kor-travel-forest.source-tree")
    else:
        s.runtime["images"]["frontend"] = NEW_FRONTEND
        s.normal["images"]["frontend"] = NEW_FRONTEND
    with pytest.raises(ServiceReleaseError):
        apply_core(s)
    assert s.calls == [] and release.read_current_release("forest", root=s.root) == s.current


@pytest.mark.parametrize("target, role", [
    ("transport", "backend"),
    ("weather", "kor-travel-weather-dagster-code-server"),
    ("geo", "dagster-code-server"),
])
def test_persistent_volume_requires_explicit_target_and_role(target, role):
    with pytest.raises(ServiceReleaseError, match="target/role"):
        persistent.policy_for(target, role)


def seed_volume(s):
    s.runtime["state"]["seed"] = {
        key: s.original_state_proof[key] for key in ("fingerprint", "manifest")
    }


def test_first_volume_cutover_and_repeated_replacement_preserve_current_writes(volume_case):
    s = volume_case
    seed_volume(s)
    original = copy.deepcopy(s.records)
    planned = apply_core(s, execute=False)
    assert planned["result"] == "planned" and planned["state_handoff"] == "verified_seed"
    assert not s.calls and s.records == original
    assert release.read_current_release("transport", root=s.root) == s.current
    s.steps.clear()
    s.fingerprint_reads.clear()
    result = apply_core(s)
    assert result["success"] and result["state_handoff"] == "verified_seed", result
    assert s.fingerprint_reads == [s.original_state_proof["source_container"]]
    assert s.steps == ["factory", "create", "start"]
    assert not list(s.root.glob("transport-core-state-*"))
    del s.runtime["state"]["seed"]
    s.fingerprint_reads.clear()

    def unexpected_scan(*args, **kwargs):
        pytest.fail("steady-state replacement scanned the state tree")

    s.monkeypatch.setattr(state, "scan_state", unexpected_scan)
    current = release.read_current_release("transport", root=s.root)
    assert current["previous"] == s.current["release_directory"]
    for repeat in range(2):
        cs = s.records["dagster-code-server"]
        s.runtime["state"]["source_container"] = cs["Id"]
        for role, image in current["images"].items():
            s.resolved["services"][role]["image"] = image["id"]
        # Dagster may add or modify data after the full seed. The current volume wins.
        (s.volume_root / "compute_logs/run.out").write_text(f"run {repeat}")
        (s.volume_root / f"artifacts/foreign-key-{repeat}").write_bytes(bytes([repeat]))
        s.fs_probes.clear()
        result = apply_core(s)
        assert result["success"] and result["state_handoff"] == "persistent_volume", result
        next_current = release.read_current_release("transport", root=s.root)
        assert next_current["previous"] == current["release_directory"]
        assert s.fs_probes[0] == s.runtime["state"]["source_container"]
        assert all(cid == s.records["dagster-code-server"]["Id"] for cid in s.fs_probes[1:])
        assert s.fs_probes[0] != s.fs_probes[-1]
        assert not s.fingerprint_reads
        assert (s.volume_root / "compute_logs/run.out").read_text() == f"run {repeat}"
        assert (s.volume_root / f"artifacts/foreign-key-{repeat}").read_bytes() == bytes([repeat])
        current = next_current
    assert (s.volume_root / "artifacts/foreign-key-0").is_file()
    assert s.records["dagster-code-server"]["Mounts"][:-1] == original["dagster-code-server"]["Mounts"]
    assert not list(s.root.glob("transport-core-state-*"))
    assert [row["status"] for row in s.live_instigators] == ["STOPPED", "RUNNING"]
    assert {k: v for k, v in s.records.items() if k not in core.RUNTIME} == {
        k: v for k, v in original.items() if k not in core.RUNTIME
    }


@pytest.mark.parametrize("problem", [
    "no_seed", "legacy_transition", "legacy_mounted", "reseed_mounted", "bad_seed", "stale_source", "missing_volume", "unknown_name",
    "old_generation", "changed_createdAt", "local_driver_options", "no_marker",
    "marker_only", "named_alias", "bind_alias", "compose_alias", "no_nocopy",
    "subpath", "ancestor", "descendant", "tmpfs", "non_external",
])
def test_volume_admission_fails_before_replacement(volume_case, problem):
    s = volume_case
    seed_volume(s)
    cs = s.resolved["services"]["dagster-code-server"]
    mount = cs["volumes"][-1]
    if problem == "no_seed":
        del s.runtime["state"]["seed"]
    elif problem in {"legacy_transition", "legacy_mounted"}:
        s.runtime.update(version=1, state=s.original_state_proof)
        if problem == "legacy_mounted":
            s.mount_state_volume()
    elif problem == "reseed_mounted":
        s.mount_state_volume()
    elif problem == "bad_seed":
        (s.volume_root / "artifacts/value.bin").unlink()
    elif problem == "stale_source":
        (s.old_state / "artifacts/value.bin").write_text("changed after seed")
    elif problem == "missing_volume":
        def absent(_):
            raise docker.errors.NotFound("fixture volume absent")

        s.client.api.inspect_volume = absent
    elif problem == "unknown_name":
        s.runtime["state"]["volume"]["name"] = "unknown-dagster-state"
    elif problem == "old_generation":
        s.runtime["state"]["volume"]["generation"] = "b2" * 16
    elif problem == "changed_createdAt":
        s.volume_info["CreatedAt"] = "2026-11-24T08:01:00+09:00"
    elif problem == "local_driver_options":
        s.volume_info["Options"] = {"device": "/different/path", "type": "none", "o": "bind"}
    elif problem == "no_marker":
        (s.volume_root / persistent.GENERATION_FILE).unlink()
    elif problem == "marker_only":
        (s.volume_root / "artifacts/value.bin").unlink()
        (s.volume_root / "compute_logs/run.out").unlink()
    elif problem in {"named_alias", "bind_alias"}:
        s.mount_state_volume()
        aliased = s.records["dagster-code-server"]["Mounts"].pop()
        if problem == "bind_alias":
            aliased.pop("Name")
            aliased.update(Type="bind", Source=str(s.volume_root.parent))
        s.records["migrate"]["Mounts"] = [aliased]
    elif problem == "compose_alias":
        s.resolved["services"]["migrate"]["volumes"].append({**mount, "target": "/alias"})
    elif problem == "no_nocopy":
        mount["volume"] = {}
    elif problem == "subpath":
        mount["volume"]["subpath"] = "artifacts"
    elif problem in {"ancestor", "descendant"}:
        target = "/opt/dagster" if problem == "ancestor" else state.STATE_PATH + "/compute_logs"
        cs["volumes"].append({"type": "bind", "source": "/fixture", "target": target})
    elif problem == "tmpfs":
        cs["tmpfs"] = [state.STATE_PATH + "/artifacts"]
    elif problem == "non_external":
        s.resolved["volumes"]["dagster-state"]["external"] = False
    with pytest.raises(ServiceReleaseError):
        apply_core(s)
    assert not s.calls
    assert release.read_current_release("transport", root=s.root) == s.current


def test_first_volume_cutover_rechecks_exclusive_attachment_after_full_seed_proof(volume_case):
    s = volume_case
    seed_volume(s)
    verify_seed = persistent.verify_seed

    def attach_after_seed(proof, seed):
        verify_seed(proof, seed)
        s.records["migrate"]["Mounts"] = [{"Name": VOLUME_POLICY.name}]

    s.monkeypatch.setattr(persistent, "verify_seed", attach_after_seed)
    with pytest.raises(ServiceReleaseError, match="다른 컨테이너"):
        apply_core(s)
    assert not s.calls
    assert release.read_current_release("transport", root=s.root) == s.current


@pytest.mark.parametrize("phase", ["prior", "created", "running", "publication"])
def test_volume_boundary_failure_keeps_current_and_seeded_data(volume_case, phase):
    s = volume_case
    s.mount_state_volume()
    if phase == "prior":
        s.records["dagster-code-server"]["HostConfig"]["Mounts"][0]["VolumeOptions"] = {}
        with pytest.raises(ServiceReleaseError):
            apply_core(s)
        assert not s.calls
    else:
        if phase == "created":
            def swap_mount():
                s.records["dagster-code-server"]["HostConfig"]["Mounts"][0]["VolumeOptions"] = {}

            s.hooks["create"] = swap_mount
        elif phase == "running":
            s.hooks["start"] = lambda: setattr(s, "probe_inode_delta", 1)
        elif phase == "publication":
            publish = core.candidate._publish

            def change_before_publish(manifest, manifests, root, verify):
                info = s.volume_info
                info["CreatedAt"] = "2026-11-24T08:02:00+09:00"
                return publish(manifest, manifests, root, verify)

            s.monkeypatch.setattr(core.candidate, "_publish", change_before_publish)
        result = apply_core(s)
        assert not result["success"], result
        assert s.steps == (["factory", "create"] if phase == "created" else ["factory", "create", "start"])
    assert (s.volume_root / "artifacts/value.bin").read_bytes() == b"actual-fixture-state\x00\xff"
    assert release.read_current_release("transport", root=s.root) == s.current


@pytest.mark.parametrize("execute", [False, True])
def test_full_core_transaction_preserves_state_and_all_nonselected(core_case, execute):
    s = core_case
    original = copy.deepcopy(s.records)
    normal = copy.deepcopy(s.normal)
    result = apply_core(s, execute=execute)
    assert result["success"] is True, result
    assert s.normal == normal and not normal["actualApplyAllowed"] and not normal["deployReady"]
    assert "fixture$secret" not in json.dumps(result) and "private-root-fixture" not in json.dumps(
        result
    )
    current = release.read_current_release("transport", root=s.root)
    for role in set(original) - core.RUNTIME:
        assert s.records[role] == original[role]
    if not execute:
        assert current == s.current and s.steps == ["factory"] and not s.new_state.exists()
        assert not list(s.root.glob("transport-core-state-*"))
        return
    assert s.steps == ["factory", "snapshot", "create", "restore", "start"]
    assert state.semantic(state.scan_state(s.new_state)) == state.semantic(s.fingerprint)
    for role in core.RUNTIME | {"migrate"}:
        assert current["images"][role]["id"] == s.runtime["images"].get(role, BACKEND)
    assert current["groups"]["core"]["oneshot_images"]["migrate"] == BACKEND
    assert current["groups"]["admin"] == s.current["groups"]["admin"]
    assert (
        stat.S_IMODE((Path(result["private_state_directory"]) / "state.tar").stat().st_mode)
        == 0o600
    )
    assert s.client.close.call_count == 1
    assert len(s.calls) == 2


def test_plain_replacement_negative_control_loses_old_writable_state(core_case):
    s = core_case
    assert state.scan_state(s.old_state)["entries"]
    with pytest.raises(ValueError, match="state root absent"):
        state.scan_state(s.new_state)
    assert apply_core(s)["state_preserved"] is True


@pytest.mark.parametrize(
    "change",
    [
        "wrong_alias",
        "wrong_roles",
        "schema",
        "runtime_sha",
        "build_sha",
        "tree",
        "false_flags",
        "no_normal",
        "arch",
        "not_loaded",
        "image_oci",
        "default_sha",
        "source_url",
        "state_manifest",
        "state_timestamp",
    ],
)
def test_bad_tuple_admission_changes_nothing(core_case, change):
    s = core_case
    if change == "wrong_alias":
        s.runtime["images"]["dagster-code-server"] = NEW_FRONTEND
    elif change == "wrong_roles":
        s.runtime["images"]["admin"] = BACKEND
    elif change == "schema":
        s.runtime["schema_revisions"] = ["0036"]
    elif change == "runtime_sha":
        s.runtime["release_sha"] = "0" * 40
    elif change == "build_sha":
        s.normal["release_sha"] = "0" * 40
    elif change == "tree":
        s.normal["tree"] = "0" * 40
    elif change == "false_flags":
        s.normal["actualApplyAllowed"] = True
    elif change == "no_normal":
        s.normal["normalDockerBuild"] = False
    elif change == "arch":
        s.metadata[BACKEND]["Architecture"] = "amd64"
    elif change == "not_loaded":
        s.normal["artifacts"]["backend"]["loaded"] = False
    elif change == "image_oci":
        s.metadata[BACKEND]["Config"]["Labels"]["org.opencontainers.image.revision"] = "0" * 40
    elif change == "default_sha":
        s.metadata[BACKEND]["Config"]["Env"] = ["RELEASE_SHA=" + "0" * 40]
    elif change == "source_url":
        s.normal["source"] = "https://example.invalid/repo.git"
    elif change == "state_manifest":
        s.runtime["state"]["manifest"] = {}
    elif change == "state_timestamp":
        del s.runtime["state"]["fingerprint"]["root"]["ctime_ns"]
    before = copy.deepcopy(s.records)
    with pytest.raises((ServiceReleaseError, KeyError)):
        apply_core(s)
    assert s.records == before and not s.calls
    assert release.read_current_release("transport", root=s.root) == s.current


@pytest.mark.parametrize(
    "change",
    [
        "source_cid",
        "live_schema",
        "active_run",
        "unknown_run",
        "worker",
        "schedule",
        "other_sensor",
        "migrations",
        "mount",
        "new_anonymous",
        "stale_state",
        "dirty_source",
    ],
)
def test_live_admission_refuses_without_snapshot_or_mutation(core_case, change):
    s = core_case
    if change == "source_cid":
        s.runtime["state"]["source_container"] = "a" * 64
    elif change == "live_schema":
        s.schema = ["0036"]
    elif change == "active_run":
        s.runs = [{"runId": "active", "repositoryOrigin": {"repositoryLocationName": core.LOCATION}, "tags": []}]
    elif change == "unknown_run":
        s.runs = [{"runId": "unknown", "tags": []}]
    elif change == "worker":
        s.workers = [1]
    elif change == "schedule":
        s.live_instigators[0]["status"] = "RUNNING"
    elif change == "other_sensor":
        s.live_instigators[1]["status"] = "STOPPED"
    elif change == "migrations":
        s.records["backend"]["Config"]["Env"][2] = "RUN_DB_MIGRATIONS=true"
    elif change == "mount":
        s.resolved["services"]["dagster-code-server"]["volumes"] = [
            {"type": "bind", "source": "/wrong", "target": state.STATE_PATH}
        ]
    elif change == "new_anonymous":
        s.metadata[BACKEND]["Config"]["Volumes"] = {state.STATE_PATH: {}}
    elif change == "stale_state":
        (s.old_state / "compute_logs/run.out").write_text("changed")
    elif change == "dirty_source":
        (s.source / "file").write_text("dirty")
    with pytest.raises(ServiceReleaseError):
        apply_core(s)
    assert "snapshot" not in s.steps and not s.calls
    assert release.read_current_release("transport", root=s.root) == s.current


@pytest.mark.parametrize("phase", ["snapshot", "create", "restore", "start"])
def test_phase_failure_keeps_old_current_and_private_snapshot(core_case, phase):
    s = core_case
    if phase in {"snapshot", "restore"}:
        s.hooks[phase] = lambda: (_ for _ in ()).throw(ServiceReleaseError("fixture$secret"))
    else:
        setattr(s, "exit_" + phase, 17)
    result = apply_core(s)
    assert result["success"] is False
    assert "fixture$secret" not in json.dumps(result)
    assert release.read_current_release("transport", root=s.root) == s.current
    assert stat.S_IMODE(Path(result["private_state_directory"]).stat().st_mode) == 0o700
    if phase != "snapshot":
        assert (Path(result["private_state_directory"]) / "state.tar").exists()


@pytest.mark.parametrize(
    "change",
    [
        "foreign_restart",
        "foreign_env",
        "foreign_bind_order",
        "foreign_mount_dup",
        "health",
        "schema",
        "state",
        "env",
        "mount",
        "rootenv",
        "late_input",
    ],
)
def test_postconditions_refuse_current_publication(core_case, change):
    s = core_case
    if change == "health":
        # Drive the production readiness deadline without a 900-second real wait.
        clock = iter((0, 3600))
        s.monkeypatch.setattr(core, "time", SimpleNamespace(monotonic=clock.__next__))

    def mutate():
        if change == "foreign_restart":
            s.records["db"]["RestartCount"] = 1
        elif change == "foreign_env":
            s.records["db"]["Config"]["Env"].append("NEW=value")
        elif change == "foreign_bind_order":
            s.records["db"]["HostConfig"]["Binds"].reverse()
        elif change == "foreign_mount_dup":
            s.records["db"]["Mounts"].append({"Destination": "/new"})
        elif change == "health":
            s.records["backend"]["State"]["Health"]["Status"] = "unhealthy"
        elif change == "schema":
            s.schema = ["9999"]
        elif change == "state":
            (s.new_state / "compute_logs/run.out").write_text("lost")
        elif change == "env":
            s.records["backend"]["Config"]["Env"].append("SECRET=new")
        elif change == "mount":
            s.records["backend"]["Mounts"].append({"Destination": "/new"})
        elif change == "rootenv":
            Path(core.get_env_path()).write_text("changed")
        elif change == "late_input":
            s.build_path.write_text("{}")

    s.hooks["start"] = mutate
    result = apply_core(s)
    assert result["success"] is False, result
    assert release.read_current_release("transport", root=s.root) == s.current


@pytest.mark.parametrize("phase", ["create", "start"])
def test_interruption_no_automatic_retry_or_publish(core_case, phase):
    s = core_case
    setattr(s, "signals_" + phase, ["SIGTERM"])
    result = apply_core(s)
    assert not result["success"] and result["interrupted_signals"] == ["SIGTERM"]
    assert len(s.calls) == (1 if phase == "create" else 2)
    assert release.read_current_release("transport", root=s.root) == s.current


def test_global_lock_contention_precedes_client(core_case, monkeypatch):
    s = core_case

    @contextmanager
    def busy():
        raise ServiceReleaseError("busy G")
        yield

    monkeypatch.setattr(core, "manager_mutation_lock", busy)
    with pytest.raises(ServiceReleaseError, match="busy G"):
        apply_core(s)
    assert s.steps == []


def test_same_project_lease_contention_precedes_client(core_case):
    s = core_case
    p = Path(s.config["targets"]["transport"]["core_candidate"]["project_lease"])
    with p.open("r+") as held:
        fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with pytest.raises(ServiceReleaseError):
            apply_core(s)
    assert s.steps == []


def test_unrelated_services_rejected_before_client(core_case):
    for name in ["map", "pinvi", "geo", "weather", "transport-admin"]:
        with pytest.raises(ServiceReleaseError):
            apply_core(core_case, service=name)
    assert core_case.steps == []


def test_explicit_catalog_registration_only(core_case):
    s = core_case
    group, path = transport_core_candidate_for_target("transport", s.config)
    assert group == "core" and path.name == "project.lock"
    for field, value in [
        ("group", "admin"),
        ("project_lease", "../bad"),
        ("release_env", "PASSWORD"),
    ]:
        cfg = copy.deepcopy(s.config)
        cfg["targets"]["transport"]["core_candidate"][field] = value
        with pytest.raises(TargetsConfigError):
            transport_core_candidate_for_target("transport", cfg)


def test_source_project_lease_mismatch_is_rejected_before_client(core_case):
    s = core_case
    other = s.source.parent / "wrong-project.lock"
    other.write_text("")
    other.chmod(0o600)
    s.config["targets"]["transport"]["core_candidate"]["project_lease"] = str(other)
    with pytest.raises(ServiceReleaseError, match="project lease"):
        apply_core(s)
    assert not s.steps


def test_identical_bytes_rewrite_after_snapshot_refuses_create(core_case):
    s = core_case
    path = s.old_state / "artifacts/value.bin"
    before = path.read_bytes()
    s.hooks["snapshot"] = lambda: path.write_bytes(before)
    result = apply_core(s)
    assert not result["success"] and not s.calls
    assert s.steps == ["factory", "snapshot"]
    assert (Path(result["private_state_directory"]) / "state.tar").exists()
    assert release.read_current_release("transport", root=s.root) == s.current


def test_existing_named_mount_and_config_bind_are_preserved(core_case):
    s = core_case
    config = s.source.parent / "dagster.yaml"
    config.write_text("local_artifact_storage: preserved")
    s.resolved["volumes"] = {"checkpoints": {"name": "existing-checkpoint-volume"}}
    for role in ["backend", "dagster-code-server"]:
        s.records[role]["Mounts"] = [
            {
                "Type": "volume",
                "Name": "existing-checkpoint-volume",
                "Source": "/existing/volume",
                "Destination": "/app/collector-state",
                "RW": True,
                "Propagation": "",
                "Driver": "local",
            },
            {
                "Type": "bind",
                "Source": str(config),
                "Destination": "/app/dagster_home/dagster.yaml",
                "RW": False,
                "Propagation": "rprivate",
                "Mode": "ro",
            },
        ]
        s.resolved["services"][role]["volumes"] = [
            {"type": "volume", "source": "checkpoints", "target": "/app/collector-state"},
            {
                "type": "bind",
                "source": str(config),
                "target": "/app/dagster_home/dagster.yaml",
                "read_only": True,
            },
        ]
    s.hooks["start"] = lambda: s.records["backend"]["Mounts"].reverse()
    assert apply_core(s)["success"] is True


def test_nonselected_mount_order_only_is_equivalent(core_case):
    s = core_case
    s.records["db"]["Mounts"] = [
        {"Destination": "/a", "RW": False},
        {"Destination": "/b", "RW": True},
    ]
    s.hooks["start"] = lambda: s.records["db"]["Mounts"].reverse()
    assert apply_core(s)["success"] is True


def test_late_publication_guard_keeps_original_current(core_case, monkeypatch):
    s = core_case
    original = candidate._publish

    def publish(*args):
        s.records["db"]["RestartCount"] += 1
        return original(*args)

    monkeypatch.setattr(candidate, "_publish", publish)
    result = apply_core(s)
    assert not result["success"]
    assert release.read_current_release("transport", root=s.root) == s.current


def test_missing_lease_is_not_created(core_case):
    s = core_case
    path = Path(s.config["targets"]["transport"]["core_candidate"]["project_lease"])
    path.unlink()
    with pytest.raises(ServiceReleaseError):
        apply_core(s)
    assert not path.exists() and not s.steps


def test_malformed_receipt_is_redacted_at_public_sdk_boundary(core_case, monkeypatch):
    s = core_case

    def malformed(*args):
        raise ValueError("fixture$secret")

    monkeypatch.setattr(core, "_receipt", malformed)
    with pytest.raises(ServiceReleaseError) as result:
        apply_core(s)
    assert "fixture$secret" not in str(result.value)
    assert not s.steps


def test_cli_dispatches_both_approved_receipts_without_other_selector(
    core_case, monkeypatch, capsys
):
    s = core_case
    monkeypatch.setattr(entry, "load_targets_config", lambda: s.config)
    calls = []

    def run(*args, **kwargs):
        calls.append((args, kwargs))
        return {"success": True, "result": "planned"}

    monkeypatch.setattr(core, "apply_transport_core_candidate", run)
    parser = argparse.ArgumentParser()
    entry.add_service_release_parser(parser.add_subparsers())
    args = parser.parse_args(
        [
            "service-release",
            "apply-core-candidate",
            "transport",
            "--source-clone",
            str(s.source),
            "--source-sha",
            s.sha,
            "--build-receipt",
            str(s.build_path),
            "--build-sha256",
            "b" * 64,
            "--receipt",
            str(s.receipt_path),
            "--sha256",
            "c" * 64,
            "--dry-run",
        ]
    )
    assert entry._run(args) == 0
    assert calls[0][0] == ("transport",)
    assert calls[0][1]["build_receipt_sha256"] == "b" * 64
    assert calls[0][1]["receipt_sha256"] == "c" * 64
    assert calls[0][1]["execute"] is False
    assert "fixture$secret" not in capsys.readouterr().out


def test_pax_long_names_cannot_override_fixed_restore_prefix(core_case):
    s = core_case
    directory = s.old_state / ("a" * 90) / ("b" * 90)
    directory.mkdir(parents=True)
    (directory / "retained").write_bytes(b"PAX long-path content")
    s.fingerprint = state.scan_state(s.old_state)
    s.runtime["state"].update(
        fingerprint=s.fingerprint, manifest=state.state_manifest(s.fingerprint)
    )
    put = s.client.api.put_archive

    def checked(cid, path, stream):
        content = stream.read()
        with tarfile.open(fileobj=io.BytesIO(content), mode="r:") as archive:
            assert all(m.name == "dagster" or m.name.startswith("dagster/state") for m in archive)
        return put(cid, path, io.BytesIO(content))

    s.client.api.put_archive = checked
    assert apply_core(s)["success"] is True
    assert (
        s.new_state / directory.relative_to(s.old_state) / "retained"
    ).read_bytes() == b"PAX long-path content"


@pytest.mark.parametrize("execute", [False, True])
def test_core_h1_capability_gap_refused_at_admission_before_snapshot(core_case, monkeypatch, execute):
    """재리뷰 P1-2: state snapshot·재생성 전(plan 포함)에 이미지 능력을 본다."""
    s = core_case
    seen = []

    def refuse(prefix, render, names, *, env=None):
        seen.append(sorted(names))
        raise release.ServiceReleaseError("H1 이미지 능력 사전 점검 실패")

    monkeypatch.setattr(core.frozen, "preflight_capabilities", refuse)
    with pytest.raises(release.ServiceReleaseError, match="H1"):
        apply_core(s, execute=execute)
    assert seen and seen[0] == sorted(core.RUNTIME)
    assert not s.calls and "snapshot" not in s.steps
    assert release.read_current_release("transport", root=s.root) == s.current


@pytest.mark.parametrize(
    "module_name",
    [
        "auth", "context", "cron_period", "dagster_deploy_runs", "dagster_tick_watch", "health",
        "origins", "public_api_keys", "request_id", "secure_state_file", "yaml_strict",
    ],
)
def test_deploy_runs_copy(tmp_path, module_name):
    import sys

    # 별도 Python에서도 모듈 실행 전에 패키지 상대 경로의 고정 사본만 허용한다.
    source = Path(core.__file__).parent / "_common"
    package = tmp_path / "_common"
    shutil.copytree(source, package, ignore=shutil.ignore_patterns("__pycache__"))
    module = package / f"{module_name}.py"

    def load():
        return subprocess.run(
            [sys.executable, "-IB", "-c",
             "import importlib, sys; sys.path.insert(0, sys.argv[1]); "
             "importlib.import_module('_common.' + sys.argv[2])",
             str(tmp_path), module_name], capture_output=True,
        )

    def refused():
        result = load()
        assert result.returncode != 0
        assert f"ImportError: Common 승인본과 다른 파일입니다: {module.name}".encode() in result.stderr

    assert load().returncode == 0
    module.write_bytes(module.read_bytes() + b"\n")
    refused()
    module.unlink()
    refused()
    module.symlink_to(source / module.name)
    refused()


@pytest.mark.parametrize("kind", [
    "empty", "other", "target", "tag", "conflict", "reverse", "duplicate", "unknown",
    "missing", "invalid", "truncated", "worker", "lease",
])
def test_deploy_runs_gate(monkeypatch, kind):
    location = "tenant"
    row = {"runId": "r", "repositoryOrigin": {"repositoryLocationName": "other"}, "tags": []}
    rows = [row]
    if kind == "empty":
        rows = []
    elif kind in {"target", "conflict"}:
        row["repositoryOrigin"]["repositoryLocationName"] = location
    elif kind in {"unknown", "tag"}:
        row["repositoryOrigin"] = None
    elif kind == "invalid":
        del row["runId"]
    elif kind == "truncated":
        rows = [dict(row, runId=str(i)) for i in range(1000)]
    if kind in {"tag", "reverse", "conflict", "duplicate"}:
        tag = location if kind in {"tag", "reverse"} else "other"
        row["tags"] = [{"key": "dagster/code_location", "value": tag}] * (2 if kind == "duplicate" else 1)

    def graphql(query, records, config):
        if query == "{version}":
            return {"version": "1.13.35"}
        if query.startswith("{repositoriesOrError"):
            repo = {"name": "repo", "location": {"name": location}, "sensors": [],
                    "schedules": [{"name": "s", "scheduleState": {"status": "STOPPED"}}]}
            return {"repositoriesOrError": {"__typename": "RepositoryConnection", "nodes": [repo]}}
        assert "statuses:[NOT_STARTED,QUEUED,STARTING,STARTED,CANCELING,SUSPENDED]},limit:1000" in query
        assert "runId repositoryOrigin{repositoryLocationName} tags{key value}" in query
        return {} if kind == "missing" else {"runsOrError": {"__typename": "Runs", "results": rows}}

    probes = []

    def probe(cid, script, fd, *, docker_host):
        assert (cid, script, fd, docker_host) == ("cs", core._WORKER_PROBE, 42, "local")
        probes.append(cid)
        if kind == "lease":
            raise ServiceReleaseError("lease")
        return [123] if kind == "worker" else []

    monkeypatch.setattr(core, "_graphql", graphql)
    monkeypatch.setattr(core, "_probe", probe)
    runtime = {"instigators": [{"location": location, "repository": "repo", "kind": "schedule",
                                 "name": "s", "status": "RUNNING"}]}
    if kind in {"empty", "other"}:
        core._quiet(runtime, "cs", [], {}, 42, location=location, docker_host="local")
    else:
        with pytest.raises(ServiceReleaseError):
            core._quiet(runtime, "cs", [], {}, 42, location=location, docker_host="local")
    assert probes == (["cs"] if kind in {"empty", "other", "worker", "lease"} else [])


@pytest.mark.parametrize(("version", "suspended"), [
    ("1.13.24", False), ("1.13.34", False), ("1.13.35", True), ("1.13.36", True), ("1.14.0", True),
])
def test_suspended_is_queried_only_when_the_host_knows_it(monkeypatch, version, suspended):
    queries = []
    run = {"runId": "r", "repositoryOrigin": {"repositoryLocationName": "tenant"}, "tags": []}

    def graphql(query, records, config):
        queries.append(query)
        if query == "{version}":
            return {"version": version}
        return {"runsOrError": {"__typename": "Runs", "results": [run] if "SUSPENDED" in query else []}}

    monkeypatch.setattr(core, "_graphql", graphql)
    if suspended:
        with pytest.raises(core._ActiveWork):
            core._no_active_run([], {}, "tenant")
    else:
        core._no_active_run([], {}, "tenant")
    extra = ",SUSPENDED" if suspended else ""
    assert len(queries) == 2
    assert f"statuses:[NOT_STARTED,QUEUED,STARTING,STARTED,CANCELING{extra}]" in queries[1]


@pytest.mark.parametrize("payload", [{}, {"version": None}, {"version": ""}, {"version": "1.13"}, {"version": "1.13.35rc1"}])
def test_an_unreadable_host_version_blocks_replacement(monkeypatch, payload):
    monkeypatch.setattr(core, "_graphql", lambda *args: payload)
    with pytest.raises(ServiceReleaseError, match="Dagster 버전") as caught:
        core._no_active_run([], {}, "tenant")
    assert not isinstance(caught.value, core._ActiveWork)


def test_deploy_runs_partial_graphql_error(monkeypatch):
    body = {"errors": [{"message": "error"}], "data": {"runsOrError": {"__typename": "Runs", "results": []}}}
    monkeypatch.setattr(core.urllib.request, "urlopen", lambda *a, **kw: io.BytesIO(json.dumps(body).encode()))
    monkeypatch.setattr(core, "listen_address", lambda _: ("127.0.0.1", 11002))
    records = [{"Config": {"Labels": {"com.docker.compose.service": "web"}, "Cmd": []}}]
    config = {"containers": {"web": {"role": "dagster-shared-webserver", "compose_service": "web"}}}
    with pytest.raises(ServiceReleaseError, match="GraphQL"):
        core._graphql("{runsOrError}", records, config)


def test_last_admission_run_blocks_replacement_and_publication(core_case, monkeypatch):
    s = core_case
    original = core._graphql
    reads = []

    def graphql(query, records, config):
        if query.startswith("{runsOrError"):
            reads.append(query)
            if len(reads) == 2:
                s.runs = [{"runId": "late", "repositoryOrigin": None,
                           "tags": [{"key": "dagster/code_location", "value": core.LOCATION}]}]
        return original(query, records, config)

    monkeypatch.setattr(core, "_graphql", graphql)
    with pytest.raises(ServiceReleaseError, match="active run"):
        apply_core(s)
    assert len(reads) == 2 and "snapshot" not in s.steps and not s.calls
    assert release.read_current_release("transport", root=s.root) == s.current


def approval_fd(raw, *, seals=15):
    import ctypes
    import os

    fd = ctypes.CDLL(None).memfd_create(b"fixture", 3)
    assert fd >= 3
    os.fchmod(fd, 0o600)
    os.write(fd, raw)
    fcntl.fcntl(fd, 1033, seals)
    return fd


@pytest.fixture
def metrics_case(volume_case, monkeypatch):
    import os

    s = volume_case
    s.mount_state_volume()
    m = core.metrics
    addr = "192.168.50.13"
    s.config["hosts"] = {"odroid": {"addr": addr}}
    monkeypatch.setattr(m, "current_host", lambda _: "odroid")
    s.token = "Z" * 40
    changes = {m.FLAG: "true", m.TOKEN: s.token, m.HOSTS: "localhost,backend," + addr}
    s.records["backend"]["Config"]["Env"].append(m.HOSTS + "=localhost,backend")
    s.resolved["services"]["backend"]["environment"] = {**changes, "RUN_DB_MIGRATIONS": "false"}
    s.env = s.source.parent / ".env.prod"
    s.env.write_text(s.env.read_text() + "".join(f"{k}={v}\n" for k, v in changes.items()))
    s.env.chmod(0o600)
    s.receipt_path.write_text(json.dumps(s.runtime))
    s.build_path.write_text(json.dumps(s.normal))
    plan, manifests = entry._compose_plan("transport", "core", root=s.root, config=s.config)
    group = manifests["transport"]["groups"]["core"]
    paths = {s.env, *map(Path, group["config_files"]), *map(Path, plan["overlays"])}
    runtime = hashlib.sha256(s.receipt_path.read_bytes()).hexdigest()
    build = hashlib.sha256(s.build_path.read_bytes()).hexdigest()
    s.digest = m.approval_digest(
        sha=s.sha, root=s.root, receipt_path=s.receipt_path, receipt_hash=runtime,
        build_path=s.build_path, build_hash=build, backend=s.records["backend"],
        addr=addr, inputs=core._protected(paths),
    )
    old = core._probe
    s.probes = []

    def probe(cid, script, lease_fd, **kw):
        if "/v1/ops/metrics" in script:
            assert s.token not in script and s.locked
            assert kw["docker_host"] == persistent.LOCAL_DOCKER_HOST
            s.probes.append(cid)
            return getattr(s, "auth_ok", True)
        return old(cid, script, lease_fd, **kw)

    monkeypatch.setattr(core, "_probe", probe)
    fd = approval_fd(s.digest)
    try:
        def run(execute=False, approval=fd):
            return core.apply_transport_core_candidate(
                "transport", root=s.root, config=s.config, source_sha=s.sha,
                source_clone=s.source, receipt_path=s.receipt_path, receipt_sha256=runtime,
                build_receipt_path=s.build_path, build_receipt_sha256=build,
                metrics_approval_fd=approval, client_factory=s.factory, execute=execute,
            )

        s.run_metrics = run
        yield s
    finally:
        os.close(fd)


def test_metrics_plan_and_confirm(metrics_case):
    s = metrics_case
    plan = s.run_metrics()
    assert plan["success"] and plan["result"] == "planned"
    assert plan["metrics_policy"] == "transport-metrics-v1"
    assert plan["state_handoff"] == "persistent_volume" and not s.calls and not s.probes
    result = s.run_metrics(True)
    assert result["success"] and result["metrics_verified"]
    assert s.probes and set(s.probes) == {s.records["backend"]["Id"]}
    assert s.token not in json.dumps([plan, result])
    assert s.calls[0][1]["input"] == s.calls[1][1]["input"]
    assert s.calls[0][1]["input"].count(s.token) == 1
    assert "PASSWORD=fixture$secret" in s.records["backend"]["Config"]["Env"]


@pytest.mark.parametrize("target_host", ["elsewhere", "all", ["odroid"]])
def test_metrics_rejects_nonexclusive_or_remote_host(metrics_case, target_host):
    s = metrics_case
    s.config["targets"]["transport"]["host"] = target_host
    with pytest.raises(ServiceReleaseError):
        s.run_metrics()
    assert not s.calls


@pytest.mark.parametrize("drift", ["file", "mode", "overlay", "attempt", "address", "cid", "render"])
def test_metrics_confirm_rejects_drift(metrics_case, drift):
    s = metrics_case
    assert s.run_metrics()["success"]
    if drift == "file":
        s.env.write_text(s.env.read_text() + "OTHER=changed\n")
    elif drift == "mode":
        s.env.chmod(0o644)
    elif drift == "overlay":
        plan, _ = entry._compose_plan("transport", "core", root=s.root, config=s.config)
        p = Path(plan["overlays"][0])
        p.write_bytes(p.read_bytes() + b"\n")
    elif drift == "attempt":
        s.receipt_path = s.receipt_path.with_name("retry.json")
        s.receipt_path.write_text(json.dumps(s.runtime))
    elif drift == "address":
        s.config["hosts"]["odroid"]["addr"] = "192.168.50.14"
    elif drift == "cid":
        s.records["backend"]["Id"] = "7" * 64
    else:
        s.resolved["services"]["backend"]["environment"][core.metrics.TOKEN] = "Y" * 40
    with pytest.raises(ServiceReleaseError, match="계측 승인") as err:
        s.run_metrics(True)
    assert s.token not in str(err.value) and not s.calls


@pytest.mark.parametrize("stage", ["create", "start", "probe", "publish", "error"])
def test_metrics_uncertain_failure_never_publishes(metrics_case, stage, monkeypatch):
    s = metrics_case

    def inject():
        s.records["backend"]["Config"]["Env"].append("EXTRA=unsafe")

    if stage in ("create", "start"):
        s.hooks[stage] = inject
    elif stage == "probe":
        s.auth_ok = False
    elif stage == "error":
        s.exit_create = 1
    else:
        original = core.candidate._publish

        def drift(*args):
            inject()
            return original(*args)

        monkeypatch.setattr(core.candidate, "_publish", drift)
    result = s.run_metrics(True)
    assert not result["success"] and "metrics_verified" not in result
    assert s.token not in json.dumps(result) and "fixture$secret" not in json.dumps(result)
    assert len(s.calls) == (1 if stage in ("create", "error") else 2)
    assert release.read_current_release("transport", root=s.root) == s.current


@pytest.mark.parametrize("raw,seals", [(b"x"*32, 0), (b"x"*32, 7), (b"x", 15), (b"x"*32, 15)])
def test_metrics_rejects_unsealed_short_or_wrong_digest(metrics_case, raw, seals):
    import os

    fd = approval_fd(raw, seals=seals)
    try:
        with pytest.raises(ServiceReleaseError, match="계측 승인"):
            metrics_case.run_metrics(True, fd)
        assert not metrics_case.calls
    finally:
        os.close(fd)


def test_metrics_cli_scope(monkeypatch, capsys):
    parser = argparse.ArgumentParser()
    entry.add_service_release_parser(parser.add_subparsers())
    args = [
        "service-release", "apply-core-candidate", "transport", "--source-clone", "/fixture",
        "--source-sha", "a"*40, "--build-receipt", "/build", "--build-sha256", "b"*64,
        "--receipt", "/runtime", "--sha256", "c"*64, "--dry-run",
    ]
    opt = ["--enable-transport-metrics", "7"]
    for invalid in [opt+opt, ["--enable-trans", "7"], [opt[0], "2"], [opt[0], "bad"]]:
        with pytest.raises(SystemExit):
            parser.parse_args(args+invalid)
    assert parser.parse_args(args).enable_transport_metrics is None
    parsed = parser.parse_args(args+opt)
    assert parsed.enable_transport_metrics == 7
    captured = {}
    monkeypatch.setattr(core, "apply_transport_core_candidate",
                        lambda service, **kw: captured.update(kw) or {"success": True})
    monkeypatch.setattr(entry, "_declaration", lambda *args: {})
    assert entry._run(parsed) == 0 and captured["metrics_approval_fd"] == 7
    parsed.service = "weather"
    assert entry._run(parsed) == 2
    assert "transport core 전용" in capsys.readouterr().out


def test_metrics_legacy_refused_before_docker(core_case):
    import os

    s = core_case
    fd = approval_fd(b"x" * 32)
    try:
        s.receipt_path.write_text(json.dumps(s.runtime))
        s.build_path.write_text(json.dumps(s.normal))
        with pytest.raises(ServiceReleaseError, match="계측 승인"):
            core.apply_transport_core_candidate(
                "transport", root=s.root, config=s.config, source_sha=s.sha,
                source_clone=s.source, receipt_path=s.receipt_path,
                receipt_sha256=hashlib.sha256(s.receipt_path.read_bytes()).hexdigest(),
                build_receipt_path=s.build_path,
                build_receipt_sha256=hashlib.sha256(s.build_path.read_bytes()).hexdigest(),
                metrics_approval_fd=fd, client_factory=s.factory, execute=True,
            )
        assert not s.steps
    finally:
        os.close(fd)


@pytest.mark.parametrize("fault", ["none", "missing", "generation", "alias", "nocopy", "inode"])
def test_current_transport_state_guard(volume_case, fault):
    from kor_travel_docker_manager.services import transport_runtime as tr

    s = volume_case
    s.mount_state_volume()
    s.monkeypatch.setattr(tr, "_check_state_inode", lambda *_: None)
    records = list(s.records.values())
    s.monkeypatch.setattr(candidate, "_inventory", lambda _: records)
    check = tr.preserve_current(s.client, s.current, "core", s.resolved)
    cs = s.records["dagster-code-server"]
    if fault == "none":
        cs["Id"] = "c" * 64
        check()
        return
    if fault == "missing":
        cs["Mounts"].pop()
    elif fault == "generation":
        marker = s.volume_root / persistent.GENERATION_FILE
        marker.chmod(0o600)
        marker.write_text("f" * 32 + "\n")
        marker.chmod(0o444)
    elif fault == "alias":
        s.records["backend"]["Mounts"].append(copy.deepcopy(cs["Mounts"][-1]))
    elif fault == "nocopy":
        cs["HostConfig"]["Mounts"][0]["VolumeOptions"]["NoCopy"] = False
    else:
        prior = s.volume_root.with_name("old")
        s.volume_root.rename(prior)
        shutil.copytree(prior, s.volume_root)
    with pytest.raises(ServiceReleaseError):
        check()


def test_a_receipt_over_32_mib_is_accepted_through_to_publish(core_case):
    """로그가 쌓인 앱의 상태 목록은 32 MiB를 넘는다. 보호 입력을 다시 읽는 단계까지 모두 지나야 한다."""
    s = core_case
    s.runtime["pad"] = "x" * (33 * 1024 * 1024)
    assert apply_core(s, execute=True)["result"] == "healthy"
