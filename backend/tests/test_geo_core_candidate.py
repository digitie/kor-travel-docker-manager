"""Geo API/CS 후보의 source/native·quiet·rollback 경계만 검증한다."""
# ruff: noqa: F811
import argparse
import copy
import hashlib
import json
import subprocess
import urllib.error

import pytest
import test_service_release_candidate as paired
from test_transport_core_candidate import code_server_command, core_case, scenario  # noqa: F401

from kor_travel_docker_manager import service_release_cli as entry
from kor_travel_docker_manager.services import service_release as release
from kor_travel_docker_manager.services import service_release_core_candidate as core
from kor_travel_docker_manager.services import service_release_geo_candidate as geo
from kor_travel_docker_manager.services import transport_core_state as state
from kor_travel_docker_manager.services.errors import ManagerMutationActiveError
from kor_travel_docker_manager.services.registry import (
    TargetsConfigError,
    geo_core_candidate_for_target,
    load_targets_config,
)
from kor_travel_docker_manager.services.service_release import ServiceReleaseError


def _workers(s):
    if isinstance(s.workers, Exception):
        raise s.workers
    return list(s.workers)


@pytest.fixture
def geo_case(core_case, monkeypatch):
    s = core_case
    cfg = copy.deepcopy(load_targets_config())
    s.config = {"targets": {"geo": copy.deepcopy(cfg["targets"]["geo"])},
                "containers": cfg["containers"],
                "service_releases": {"geo": copy.deepcopy(cfg["service_releases"]["geo"])}}
    group = s.config["service_releases"]["geo"]["groups"]["main"]
    group.update(working_dir=str(s.source.parent), config_files=[str(s.source.parent / "compose.yml")],
                 env_file=str(s.source.parent / ".env.prod"))
    (s.source.parent / "compose.yml").write_text("services: {}\n")
    s.project = group["project"]
    s.lease = s.source.parent / "project.lock"
    for i, name in enumerate([*geo.RUNTIME, geo.UI], 1000):
        record = copy.deepcopy(s.records["backend"])
        record["Id"] = f"{i:064x}"
        record["Config"]["Labels"] = {"com.docker.compose.project": s.project,
                                     "com.docker.compose.service": name}
        record["Config"]["Env"] = ["KTG_PG_DSN=postgresql+psycopg://fixture@localhost/test",
                                   "PASSWORD=fixture$secret", "LITERAL=a$$b"]
        s.records[name] = record
    paired.git(s.source, "remote", "set-url", "origin", geo.URL)
    versions = s.source / "alembic/versions"
    versions.mkdir(parents=True)
    (versions / "0029.py").write_text("revision='0029_geo'\ndown_revision=None\n")
    (s.source / "pyproject.toml").write_text(
        "[project]\nname='kor-travel-geo'\ndependencies=['psycopg[binary,pool]==3.3.9']\n")
    paired.git(s.source, "add", "alembic", "pyproject.toml")
    paired.git(s.source, "commit", "-qm", "approved Geo driver fixture")
    s.sha = paired.git(s.source, "rev-parse", "HEAD")
    paired.git(s.source, "update-ref", "refs/remotes/origin/main", s.sha)
    s.tree = paired.git(s.source, "rev-parse", "HEAD^{tree}")
    images = {"api": "sha256:" + "8" * 64, "code-server": "sha256:" + "9" * 64}
    s.normal = {"version": 1, "kind": "geo-normal-build", "normalDockerBuild": True,
                "mode": "NORMAL_BUILD_ONLY", "actualApplyAllowed": False, "deployReady": False,
                "source": geo.URL, "release_sha": s.sha, "tree": s.tree, "output": "docker",
                "architecture": "arm64", "images": images, "artifacts": {}}
    for role, image in images.items():
        digest = hashlib.sha256(role.encode()).hexdigest()
        s.normal["artifacts"][role] = {"imageID": image, "loaded": True, "normalDockerBuild": True,
                                      "architecture": "arm64", "COPY": {"sha256": digest}}
        s.metadata[image] = {"Id": image, "Architecture": "arm64", "Os": "linux",
                            "Created": "2026-11-19T00:00:00Z", "Config": {"Env": [], "Labels": {
                                "org.opencontainers.image.revision": s.sha,
                                "org.opencontainers.image.source": geo.URL,
                                "io.kor-travel-geo.source-tree": s.tree,
                                "io.kor-travel-geo.build-role": role,
                                "io.kor-travel-geo.copy-sha256": digest}}}
    s.runtime = {"version": 1, "release_sha": s.sha, "images": images.copy(),
                 "schema_revisions": ["0029_geo"],
                 "source_container": s.records[geo.ROLES["code-server"]]["Id"],
                 "instigators": [
                     {"location": geo.LOCATION, "repository": "geo-repo", "kind": "schedule",
                      "name": "collect", "status": "RUNNING"},
                     {"location": "unselected", "repository": "other", "kind": "sensor",
                      "name": "keep", "status": "RUNNING"}],
                 "native": {"status": "PASS", "release_sha": s.sha, "tree": s.tree,
                            "images": images.copy(), "drivers": {
                                role: {"psycopg": "3.3.9", "psycopg-binary": "3.3.9",
                                       "implementation": "binary"} for role in geo.ROLES}}}
    s.live_instigators = copy.deepcopy(s.runtime["instigators"])
    s.live_instigators[0]["status"] = "STOPPED"
    s.schema = ["0029_geo"]
    s.resolved = {"services": {n: {"image": r["Image"], "environment": {}, "volumes": []}
                              for n, r in s.records.items()}}
    s.resolved["services"][geo.ROLES["code-server"]]["command"] = code_server_command(geo.LOCATION)
    profile = entry._profile("geo", entry._declaration("geo", s.config), [])
    s.current = release.adopt_release(profile, root=s.root, client=s.client)
    monkeypatch.setattr(geo, "manager_mutation_lock", core.manager_mutation_lock)
    monkeypatch.setattr(geo, "get_env_path", core.get_env_path)
    monkeypatch.setattr(geo, "geo_core_candidate_for_target", lambda *a: ("main", s.lease))

    def probe(cid, script, fd):
        state.check_lease(fd, s.lease)
        return list(s.schema) if script == geo._SCHEMA_PROBE else _workers(s)
    monkeypatch.setattr(core, "_probe", probe)
    s.before = copy.deepcopy(s.records)
    s.mutations = []
    s.fail_at = None

    def mutate(argv, *, additional_fds, **kwargs):
        assert s.locked and len(additional_fds) == 1
        state.check_lease(additional_fds[0], s.lease)
        assert "--no-build" in argv and "--no-deps" in argv and "never" in argv
        names = argv[argv.index("--wait-timeout") + 2:]
        assert set(names) <= geo.RUNTIME and geo.UI not in names
        document = json.loads(kwargs["input"])
        s.mutations.append(names)
        for n in names:
            record = s.records[n]
            record["Id"] = f"{2000 + len(s.mutations) + len(n):064x}"
            record["Image"] = document["services"][n]["image"]
            record["State"].update(Running=True, Status="running", Restarting=False, StartedAt="new",
                                   Health={"Status": "healthy"})
            record["RestartCount"] = 0
            record["Config"]["Env"] = [k + "=" + v.replace("$$", "$")
                                       for k, v in document["services"][n]["environment"].items()]
        if hook := s.hooks.get("after_mutation"):
            hook()
        code = 1 if len(s.mutations) == s.fail_at else 0
        return subprocess.CompletedProcess(argv, code, "", "fixture$secret"), []
    monkeypatch.setattr(geo.frozen, "_run_mutation", mutate)
    return s


def apply_geo(s, **kwargs):
    s.receipt_path.write_text(json.dumps(s.runtime))
    s.build_path.write_text(json.dumps(s.normal))
    return geo.apply_geo_core_candidate(
        kwargs.pop("service", "geo"), source_clone=s.source, source_sha=s.sha, root=s.root,
        config=s.config, receipt_path=s.receipt_path,
        receipt_sha256=hashlib.sha256(s.receipt_path.read_bytes()).hexdigest(),
        build_receipt_path=s.build_path,
        build_receipt_sha256=hashlib.sha256(s.build_path.read_bytes()).hexdigest(),
        client_factory=s.factory, **kwargs)


def test_registry_geo_exact_existing_roles_and_lease():
    cfg = copy.deepcopy(load_targets_config())
    group, lease = geo_core_candidate_for_target("geo", cfg)
    assert group == "main" and str(lease).endswith("/geo-core-deploy.lock")
    cfg["service_releases"]["geo"]["groups"]["main"]["runtime_services"].append("extra")
    with pytest.raises(TargetsConfigError):
        geo_core_candidate_for_target("geo", cfg)


def test_geo_success_preserves_ui_other_environment_and_instigators(geo_case):
    s = geo_case
    original_states = copy.deepcopy(s.live_instigators)
    result = apply_geo(s, execute=True)
    assert result["success"] and result["schemaUnchanged"] and result["nonselectedUnchanged"]
    assert s.mutations == [[geo.ROLES["api"]], [geo.ROLES["code-server"]]]
    current = release.read_current_release("geo", root=s.root)
    for role, name in geo.ROLES.items():
        assert current["images"][name]["id"] == s.normal["images"][role]
        assert s.records[name]["Config"]["Env"] == s.before[name]["Config"]["Env"]
    for name in s.before.keys() - geo.RUNTIME:
        assert s.records[name] == s.before[name]
    assert s.live_instigators == original_states
    assert "fixture$secret" not in json.dumps(result)


def test_geo_dry_does_not_select_or_publish_new_images(geo_case):
    s = geo_case
    previous = release.read_current_release("geo", root=s.root)
    result = apply_geo(s, execute=False)
    assert result["success"] and result["result"] == "planned"
    assert s.records == s.before and not s.mutations
    assert release.read_current_release("geo", root=s.root) == previous


@pytest.mark.parametrize("field", ["wrong_source", "native_image", "native_driver", "native_impl",
                                  "extra_role", "schema", "copy_hash", "normal_mode"])
def test_geo_bad_tuple_fails_before_client_and_mutation(geo_case, field):
    s = geo_case
    if field == "wrong_source":
        s.runtime["release_sha"] = "0" * 40
    elif field == "native_image":
        s.runtime["native"]["images"]["api"] = "sha256:" + "1" * 64
    elif field == "native_driver":
        s.runtime["native"]["drivers"]["api"]["psycopg-binary"] = "3.3.6"
    elif field == "native_impl":
        s.runtime["native"]["drivers"]["api"]["implementation"] = "python"
    elif field == "extra_role":
        s.normal["images"]["ui"] = "sha256:" + "1" * 64
    elif field == "schema":
        s.runtime["schema_revisions"] = ["0000_old"]
    elif field == "copy_hash":
        s.normal["artifacts"]["api"]["COPY"]["sha256"] = "bad"
    else:
        s.normal["normalDockerBuild"] = False
    with pytest.raises(ServiceReleaseError):
        apply_geo(s, execute=True)
    assert not s.steps and not s.mutations and s.records == s.before


@pytest.mark.parametrize("service", ["map", "weather", "transport", "conc"])
def test_other_targets_cannot_reach_docker(geo_case, service):
    s = geo_case
    with pytest.raises(ServiceReleaseError):
        apply_geo(s, service=service)
    assert not s.steps and not s.mutations


def test_unmerged_geo_source_rejected(geo_case):
    s = geo_case
    paired.git(s.source, "update-ref", "refs/remotes/origin/main", "HEAD~1")
    with pytest.raises(ServiceReleaseError):
        apply_geo(s, execute=True)
    assert not s.steps and not s.mutations


def test_g_busy_retains_typed_code_before_client(geo_case, monkeypatch):
    s = geo_case
    error = ManagerMutationActiveError("busy")
    def busy(): raise error
    monkeypatch.setattr(geo, "manager_mutation_lock", busy)
    with pytest.raises(ManagerMutationActiveError) as caught:
        apply_geo(s, execute=True)
    assert caught.value is error and caught.value.code == "MANAGER_MUTATION_ACTIVE"
    assert not s.steps and not s.mutations


@pytest.mark.parametrize("kind", ["active", "running_instigator", "ambiguous", "duplicate-run", "worker"])
def test_geo_not_quiet_cannot_select_images_or_mutate(geo_case, monkeypatch, kind):
    s = geo_case
    if kind == "active":
        s.runs = [{"runId": "active", "repositoryOrigin": {"repositoryLocationName": geo.LOCATION}, "tags": []}]
    elif kind == "running_instigator":
        s.live_instigators[0]["status"] = "RUNNING"
    elif kind == "duplicate-run":
        s.runs = [{"runId": "duplicate", "repositoryOrigin": None,
                   "tags": [{"key": "dagster/code_location", "value": "other"}] * 2}]
    elif kind == "worker":
        s.workers = [123]
    else:
        s.runs = [{"runId": "active", "repositoryOrigin": None, "tags": []}]
    def forbidden(*a, **k): raise AssertionError("selection before quiet")
    monkeypatch.setattr(geo, "_images", forbidden)
    with pytest.raises(ServiceReleaseError):
        apply_geo(s, execute=True)
    assert not s.mutations


@pytest.mark.parametrize("failure_at", [1, 2])
def test_geo_failed_switch_rolls_back_captured_images_only(geo_case, failure_at):
    s = geo_case
    previous = release.read_current_release("geo", root=s.root)
    s.fail_at = failure_at
    original_states = copy.deepcopy(s.live_instigators)
    result = apply_geo(s, execute=True)
    assert not result["success"] and result["rollbackImagesRestored"]
    assert set(s.mutations[-1]) == ({geo.ROLES["api"]} if failure_at == 1 else geo.RUNTIME)
    for n in geo.RUNTIME:
        assert s.records[n]["Image"] == s.before[n]["Image"]
        assert s.records[n]["Config"]["Env"] == s.before[n]["Config"]["Env"]
    for n in s.before.keys() - geo.RUNTIME:
        assert s.records[n] == s.before[n]
    assert release.read_current_release("geo", root=s.root)["images"] == previous["images"]
    assert s.live_instigators == original_states


def test_geo_live_schema_mismatch_refuses_mutation(geo_case):
    s = geo_case
    s.schema = ["different"]
    with pytest.raises(ServiceReleaseError):
        apply_geo(s, execute=True)
    assert not s.mutations


def test_late_geo_run_never_recreates_unchanged_cs_during_api_rollback(geo_case):
    s = geo_case
    def started():
        s.runs = [{"runId": "active", "repositoryOrigin": {"repositoryLocationName": geo.LOCATION}, "tags": []}]
    s.hooks["after_mutation"] = started
    result = apply_geo(s, execute=True)
    assert not result["success"] and result["rollbackImagesRestored"]
    assert s.mutations == [[geo.ROLES["api"]], [geo.ROLES["api"]]]
    assert s.records[geo.ROLES["code-server"]] == s.before[geo.ROLES["code-server"]]


def test_post_health_failure_restores_old_pair(geo_case):
    s = geo_case
    def unhealthy():
        if len(s.mutations) == 2:
            s.records[geo.ROLES["code-server"]]["State"]["Health"] = {"Status": "unhealthy"}
    s.hooks["after_mutation"] = unhealthy
    result = apply_geo(s, execute=True)
    assert not result["success"] and result["rollbackImagesRestored"]
    assert all(s.records[n]["Image"] == s.before[n]["Image"] for n in geo.RUNTIME)


def test_restart_between_health_and_registration_restores_old_pair(geo_case, monkeypatch):
    s = geo_case
    adopt, calls = release.adopt_release, []

    def restarted(*args, **kwargs):
        if not calls:
            s.records[geo.ROLES["api"]]["RestartCount"] = 1
        calls.append(True)
        return adopt(*args, **kwargs)

    monkeypatch.setattr(release, "adopt_release", restarted)
    result = apply_geo(s, execute=True)
    assert not result["success"] and result["rollbackImagesRestored"] and len(calls) == 2
    assert all(s.records[n]["Image"] == s.before[n]["Image"] for n in geo.RUNTIME)


def test_native_image_label_tamper_never_mutates(geo_case):
    s = geo_case
    s.metadata[s.normal["images"]["api"]]["Config"]["Labels"]["org.opencontainers.image.revision"] = "0" * 40
    with pytest.raises(ServiceReleaseError):
        apply_geo(s, execute=True)
    assert not s.mutations


def test_receipt_checksum_tamper_rejected_before_client(geo_case):
    s = geo_case
    s.receipt_path.write_text(json.dumps(s.runtime))
    checksum = hashlib.sha256(s.receipt_path.read_bytes()).hexdigest()
    s.receipt_path.write_text(json.dumps({**s.runtime, "source_container": "0" * 64}))
    s.build_path.write_text(json.dumps(s.normal))
    with pytest.raises(ServiceReleaseError):
        geo.apply_geo_core_candidate(
            "geo", source_clone=s.source, source_sha=s.sha, root=s.root, config=s.config,
            receipt_path=s.receipt_path, receipt_sha256=checksum, build_receipt_path=s.build_path,
            build_receipt_sha256=hashlib.sha256(s.build_path.read_bytes()).hexdigest(),
            execute=True, client_factory=s.factory)
    assert not s.steps and not s.mutations


def test_cli_dispatches_explicit_geo_adapter(monkeypatch, capsys):
    parser = argparse.ArgumentParser()
    entry.add_service_release_parser(parser.add_subparsers())
    args = parser.parse_args(["service-release", "apply-core-candidate", "geo",
        "--source-clone", "/approved/source", "--source-sha", "a" * 40,
        "--build-receipt", "/approved/normal.json", "--build-sha256", "b" * 64,
        "--receipt", "/approved/runtime.json", "--sha256", "c" * 64, "--dry-run"])
    monkeypatch.setattr(entry, "current_host", lambda config: "odroid")
    monkeypatch.setattr(entry, "target_hosts", lambda service, config: frozenset({"odroid"}))
    called = []
    monkeypatch.setattr(geo, "apply_geo_core_candidate",
                        lambda service, **kwargs: called.append(service) or {"success": True})
    assert entry._run(args) == 0
    assert called == ["geo"] and "true" in capsys.readouterr().out


def test_new_cs_worker_defers_cs_rollback_without_termination(geo_case):
    s = geo_case
    def started():
        if len(s.mutations) == 2:
            s.runs = [{"runId": "active", "repositoryOrigin": {"repositoryLocationName": geo.LOCATION}, "tags": []}]
    s.hooks["after_mutation"] = started
    result = apply_geo(s, execute=True)
    assert not result["success"] and not result["rollbackImagesRestored"]
    assert result["rollbackDeferredForQuiet"] and result["rollbackErrorType"] == "ServiceReleaseError"
    assert s.mutations == [[geo.ROLES["api"]], [geo.ROLES["code-server"]], [geo.ROLES["api"]]]
    assert s.records[geo.ROLES["api"]]["Image"] == s.before[geo.ROLES["api"]]["Image"]
    assert s.records[geo.ROLES["code-server"]]["Image"] == s.normal["images"]["code-server"]
    assert s.runs


_REPLACED = [
    "restarting", "restarting-with-stale-run", "between-crashes", "died-while-asked", "broken-definitions",
]
_KEPT = {
    "with-active-run": "work", "with-worker": "work",
    "broken-definitions-with-run": "work", "broken-definitions-with-worker": "work",
    "never-restarted": "unverified", "unclear-run": "unverified", "records-unreadable": "unverified",
    "probe-timeout": "unverified", "schedule-running": "unverified",
}


@pytest.mark.parametrize("seen", [*_REPLACED, *_KEPT])
def test_new_cs_that_is_broken_is_rolled_back_unless_it_has_work(geo_case, monkeypatch, seen):
    """답하지 못하거나 정의를 읽지 못하는 것만으로 고장 난 이미지에 남기지 않는다."""
    s = geo_case

    def broken():
        if len(s.mutations) != 2:
            return
        record = s.records[geo.ROLES["code-server"]]
        # 정의를 읽지 못하는 코드 서버는 죽지 않고 상태 점검에도 답한다.
        alive = seen.startswith("broken-definitions") or seen in {"never-restarted", "died-while-asked", "schedule-running"}
        record["RestartCount"] = 0 if alive else 3
        record["State"]["Health"] = {"Status": "unhealthy"}
        if seen.startswith("restarting"):
            record["State"].update(Status="restarting", Restarting=True)
        if seen.startswith("broken-definitions"):
            s.live_instigators = [row for row in s.live_instigators if row["location"] != geo.LOCATION]
        s.workers = {
            "with-worker": [123], "broken-definitions-with-worker": [123], "broken-definitions": [],
            "schedule-running": [], "probe-timeout": subprocess.TimeoutExpired("docker exec", 60),
        }.get(seen, ServiceReleaseError("컨테이너가 답하지 못한다"))
        if seen in {"restarting-with-stale-run", "with-active-run", "broken-definitions-with-run"}:
            s.runs = [{"runId": "active", "repositoryOrigin": {"repositoryLocationName": geo.LOCATION}, "tags": []}]
        elif seen == "unclear-run":
            s.runs = [{"runId": "active", "repositoryOrigin": None, "tags": []}]
        elif seen == "schedule-running":
            s.live_instigators[0]["status"] = "RUNNING"
        elif seen == "records-unreadable":
            def unreachable(*args):
                raise urllib.error.URLError("refused")
            monkeypatch.setattr(core, "_graphql", unreachable)
        elif seen == "died-while-asked":
            def dies(cid, script, fd, _probe=core._probe):
                if script == core._WORKER_PROBE and cid == record["Id"]:
                    record["RestartCount"] = 1
                return _probe(cid, script, fd)
            monkeypatch.setattr(core, "_probe", dies)

    s.hooks["after_mutation"] = broken
    result = apply_geo(s, execute=True)
    api, cs = geo.ROLES["api"], geo.ROLES["code-server"]
    assert not result["success"] and s.records[api]["Image"] == s.before[api]["Image"]
    assert result["message"]
    if seen in _KEPT:
        assert s.mutations == [[api], [cs], [api]] and s.records[cs]["Image"] == s.normal["images"]["code-server"]
        assert result["rollbackDeferredForQuiet"] and result["rollbackDeferredReason"]
        assert result["rollbackDeferredCause"] == _KEPT[seen]
        assert ("자연 종료" in result["rollbackMessage"]) is (_KEPT[seen] == "work")
        assert result["rollbackImagesRestored"] is False
    else:
        assert set(s.mutations[-1]) == geo.RUNTIME and s.records[cs]["Image"] == s.before[cs]["Image"]
        assert "rollbackDeferredForQuiet" not in result and result["rollbackImagesRestored"] is True


@pytest.mark.parametrize("back", ["running-with-work", "running-idle", "still-restarting", "gone"])
def test_restarting_cs_is_looked_at_again_before_it_is_replaced(monkeypatch, back):
    """목록을 읽는 사이에 다시 떠서 대기 중이던 실행을 시작했을 수 있다."""
    seen = {"Id": "cs", "RestartCount": 3, "State": {"Running": True, "Restarting": True}}
    now = {"Id": "cs", "RestartCount": 3, "State": {"Running": True, "Restarting": back == "still-restarting"}}
    asked = []

    def active(records, config, location):
        asked.append(records)
        if back == "running-with-work":
            raise core._ActiveWork("active run")

    monkeypatch.setattr(core, "_no_running_instigator", lambda *args: None)
    monkeypatch.setattr(core, "_no_active_run", active)
    monkeypatch.setattr(core, "_probe", lambda *args: [])
    fresh = [] if back == "gone" else [now]
    hold = core.code_server_hold(seen, [seen], lambda: fresh, {}, 42, location=geo.LOCATION)
    assert hold == (("work", "active run") if back == "running-with-work" else None)
    assert asked == ([fresh] if back.startswith("running") else [])


@pytest.mark.parametrize("now", ["same", "restarted", "restarting", "gone"])
def test_cs_that_did_not_answer_is_inspected_again(monkeypatch, now):
    """묻는 사이에 처음 죽은 컨테이너는 앞서 읽은 재시작 수로는 알 수 없다."""
    seen = {"Id": "cs", "RestartCount": 0, "State": {"Running": True}}
    fresh = {"Id": "cs", "RestartCount": int(now == "restarted"),
             "State": {"Running": True, "Restarting": now == "restarting"}}

    def silent(*args):
        raise ServiceReleaseError("답이 없다")

    monkeypatch.setattr(core, "_no_running_instigator", lambda *args: None)
    monkeypatch.setattr(core, "_no_active_run", lambda *args: None)
    monkeypatch.setattr(core, "_probe", silent)
    hold = core.code_server_hold(seen, [seen], lambda: [] if now == "gone" else [fresh], {}, 42, location=geo.LOCATION)
    assert hold == (("unverified", "답이 없다") if now == "same" else None)


@pytest.mark.parametrize(("returncode", "interrupted", "kept"), [(1, [], False), (0, [15], True), (1, [15], True)])
def test_only_a_code_server_that_cannot_answer_is_replaced(monkeypatch, returncode, interrupted, kept):
    """Manager가 신호를 받아 답을 읽지 못한 것은 코드 서버가 답하지 못한 것이 아니다."""
    record = {"Id": "cs", "RestartCount": 3, "State": {"Running": True}}
    monkeypatch.setattr(core, "_no_running_instigator", lambda *args: None)
    monkeypatch.setattr(core, "_no_active_run", lambda *args: None)
    monkeypatch.setattr(core.frozen, "_run_mutation", lambda argv, **kwargs: (
        subprocess.CompletedProcess(argv, returncode, "[123]", ""), interrupted))
    hold = core.code_server_hold(record, [record], list, {}, 42, location=geo.LOCATION)
    assert (hold is not None) is kept


@pytest.mark.parametrize("unreadable", [False, True])
def test_failure_details_hide_secrets_and_never_block_the_rollback(geo_case, monkeypatch, unreadable):
    """설명 세 곳 모두 비밀값을 가린다. 가릴 값이 UTF-8이 아니어서 설명을 만들지 못해도 되돌리기는 끝낸다."""
    s = geo_case
    value = "sup3r-secret-value"
    secrets = [("GEO_API_KEY", value), *([("GEO_TOKEN", "bad\udcff-secret-value")] if unreadable else [])]
    monkeypatch.setattr(geo.frozen, "_secrets", lambda manifests: list(secrets))
    api, cs = geo.ROLES["api"], geo.ROLES["code-server"]

    def leak():
        if len(s.mutations) == 2:
            # 작업이 있는지 답하지 못하고, 그 오류에도 비밀값이 있다.
            s.workers = ServiceReleaseError(f"확인 실패: {value}")
            raise ServiceReleaseError(f"배포 실패: {value}")
        if len(s.mutations) == 3:
            raise ServiceReleaseError(f"복구 실패: {value}")

    s.hooks["after_mutation"] = leak
    result = apply_geo(s, execute=True)
    assert s.mutations == [[api], [cs], [api]] and s.records[api]["Image"] == s.before[api]["Image"]
    assert value not in json.dumps(result, ensure_ascii=False)
    for key, text in (("message", "배포 실패"), ("rollbackMessage", "복구 실패"), ("rollbackDeferredReason", "확인 실패")):
        assert ("UnicodeEncodeError" if unreadable else text) in result[key]


def test_original_cs_waiting_for_a_restart_is_recreated(geo_case):
    s = geo_case
    s.fail_at = 1

    def crash():
        if len(s.mutations) == 1:
            s.records[geo.ROLES["code-server"]]["State"].update(Status="restarting", Restarting=True)

    s.hooks["after_mutation"] = crash
    result = apply_geo(s, execute=True)
    assert set(s.mutations[-1]) == geo.RUNTIME and result["rollbackImagesRestored"] is True


def test_cancel_after_partial_api_switch_restores_and_propagates(geo_case):
    s = geo_case
    def cancel():
        if len(s.mutations) == 1:
            raise KeyboardInterrupt
    s.hooks["after_mutation"] = cancel
    with pytest.raises(KeyboardInterrupt):
        apply_geo(s, execute=True)
    assert s.mutations == [[geo.ROLES["api"]], [geo.ROLES["api"]]]
    assert all(s.records[n]["Image"] == s.before[n]["Image"] for n in geo.RUNTIME)


def _refuse_h1(seen):
    def refuse(prefix, render, names, *, env=None):
        seen.append((list(prefix), sorted(names)))
        raise ServiceReleaseError("H1 이미지 능력 사전 점검 실패 — 이미지에 curl이 없다")
    return refuse


@pytest.mark.parametrize("execute", [False, True])
def test_geo_h1_capability_gap_refused_before_any_recreate(geo_case, monkeypatch, execute):
    """재리뷰 P1-2: 역할별 순차 재생성 중간에 능력 점검으로 멈추면 한쪽만 바뀐다 — 첫 재생성 전(plan 포함)에 본다."""
    s = geo_case
    seen = []
    monkeypatch.setattr(geo.frozen, "preflight_capabilities", _refuse_h1(seen))
    with pytest.raises(ServiceReleaseError, match="H1"):
        apply_geo(s, execute=execute)
    assert seen and seen[0][1] == sorted(geo.RUNTIME)
    assert not s.mutations
    assert release.read_current_release("geo", root=s.root) == s.current


def test_failure_message_hides_secrets_and_unexpected_details():
    secrets = [("GEO_API_KEY", "sup3r-secret-value")]
    shown = core.failure_message(ServiceReleaseError("compose 실패: sup3r-secret-value"), secrets)
    assert "compose 실패" in shown and "sup3r-secret-value" not in shown
    assert core.failure_message(ValueError("sup3r-secret-value"), secrets) == "예상하지 못한 오류로 멈췄습니다(ValueError)"
