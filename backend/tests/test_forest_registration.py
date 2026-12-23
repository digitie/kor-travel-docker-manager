"""forest 등록(docs/forest-onboarding.md)이 배포 프로필·포트·DB·공용 Dagster와 맞물리는지 본다."""

from __future__ import annotations

import subprocess
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import yaml
from docker.errors import NotFound

from kor_travel_docker_manager import service_release_cli as release_cli
from kor_travel_docker_manager.services import (
    compose_service,
    core_candidate_profile,
    docker_service,
    offbox_backup_sync,
    ops_console,
    ops_monitor,
    plane_watchdog,
    registry,
    runtime_topology,
    standalone_backup,
)
from kor_travel_docker_manager.services import persistent_dagster_state as dagster_state
from kor_travel_docker_manager.services.plane_watchdog_probe import Instigator
from kor_travel_docker_manager.services.service_release import ServiceReleaseError, _profile

_REPO = Path(__file__).resolve().parents[2]
_BAND = range(12400, 12500)


def _ports(config: dict[str, Any], target: str) -> set[int]:
    return {int(port.split(":")[0]) for container in config["targets"][target]["containers"]
            for port in config["containers"][container]["expected_ports"]}


def test_forest_uses_its_own_port_band() -> None:
    config = registry.load_targets_config()
    bands = {name: spec.get("port_band") for name, spec in config["targets"].items()}
    assert bands["prom"] == "12100-12199"
    assert {name for name, band in bands.items() if band == "12400-12499"} == {"forest", "forest-public"}
    external = config["targets"]["forest"]["dagster"]["external"]
    ports = [*_ports(config, "forest"), external["port"]]
    assert sorted(ports) == [12402, 12406]
    assert _ports(config, "forest-public") == {12407, 12408}
    others = {port for name in config["targets"] if not name.startswith("forest")
              and not config["targets"][name].get("include") for port in _ports(config, name)}
    assert not others & set(_BAND)


def test_forest_matches_the_deploy_profile_and_state_volume() -> None:
    config = registry.load_targets_config()
    profile = core_candidate_profile.FOREST
    target = config["targets"]["forest"]
    assert registry.target_hosts("forest", config) == {"n150"}
    assert target["external_project"]["project"] == profile.project
    assert target["dagster"]["external"]["location_name"] == profile.location
    groups = config["service_releases"]["forest"]["groups"]
    assert set(groups["core"]["runtime_services"]) == set(profile.runtime)
    admin = target["ui_candidate"]["components"]["admin"]["runtime"]
    assert admin in groups["admin"]["runtime_services"]
    assert dagster_state.policy_for("forest", "dagster-code-server") is not None
    assert "frontend" not in {name for group in groups.values() for name in group["runtime_services"]}


def test_forest_runs_one_at_a_time_on_the_shared_plane() -> None:
    instance = yaml.safe_load((_REPO / "config/dagster-shared/dagster.yaml").read_text(encoding="utf-8"))
    limits = instance["concurrency"]["runs"]["tag_concurrency_limits"]
    assert [item["limit"] for item in limits if item.get("value") == "kor-travel-forest"] == [1]
    # 위치 상한이 1이라 실행 묶음 상한은 없다. 위치 상한을 올리면 `reference` 묶음의 1을 함께 넣는다.
    assert not [item for item in limits if item["key"].startswith("kortravelforest/")]


def test_forest_console_and_backup_name_the_same_database() -> None:
    config = registry.load_targets_config()
    (console,) = [item for item in ops_console.apps(config) if item.app == "forest"]
    compose = yaml.safe_load((_REPO / "docker-compose.yml").read_text(encoding="utf-8"))
    init = compose["services"]["kor-travel-shared-db-init-forest"]
    assert standalone_backup._ROLE_CONFIG["forest"][2] == console.database == init["environment"]["APP_DB"]
    assert list(console.runtime_roles) == [init["environment"]["OWNER_ROLE"]]


def test_the_db_one_shot_needs_no_secret_from_other_commands() -> None:
    """등록 전 root `.env`에는 forest 값이 없다. compose가 요구하면 모든 명령이 멈춘다."""

    text = (_REPO / "docker-compose.yml").read_text(encoding="utf-8")
    init = yaml.safe_load(text)["services"]["kor-travel-shared-db-init-forest"]
    assert init["profiles"] == ["forest-init"]
    assert "${KOR_TRAVEL_FOREST_" not in text


# ── 등록이 켜졌는데 forest가 없거나 멈춰 있을 때 ────────────────────────────────


def _without_forest(config: dict[str, Any]) -> dict[str, Any]:
    """등록 전의 문서. 다른 앱의 결과가 등록 전과 같은지 견줄 때 쓴다."""

    before = deepcopy(config)
    del before["targets"]["forest"], before["containers"]["kor-travel-forest-backend"]
    before["dependency_order"].remove("forest")
    return before


@pytest.mark.parametrize("state", [None, "exited"])
def test_only_the_forest_row_changes_when_forest_is_absent_or_stopped(
    monkeypatch: pytest.MonkeyPatch, state: str | None
) -> None:
    config = registry.load_targets_config()
    monkeypatch.setenv("KTDM_HOST", "n150")
    monkeypatch.setattr(docker_service, "get_compose_config", dict)
    monkeypatch.setattr(docker_service, "probe_remote_connections", lambda _: {})
    monkeypatch.setattr(docker_service.DockerService, "_backup_default_config", lambda self: None)
    forest = config["containers"]["kor-travel-forest-backend"]["name"]

    def get(name: str) -> Any:
        if name == forest and state is None:
            raise NotFound("missing")
        status = state if name == forest else "running"
        return SimpleNamespace(name=name, status=status, attrs={
            "Id": name, "State": {"Status": status}, "Config": {"Image": "example:v1", "Labels": {}}})

    client = SimpleNamespace(containers=SimpleNamespace(list=lambda **kwargs: [], get=get))

    def rows(document: dict[str, Any]) -> dict[str, dict[str, Any]]:
        monkeypatch.setattr(registry, "load_targets_config", lambda: document)
        service = docker_service.DockerService()
        monkeypatch.setattr(service, "_get_client", lambda: client)
        return {row["id"]: row for row in service._collect_containers_status()}

    before, after = rows(_without_forest(config)), rows(config)
    row = after.pop("kor-travel-forest-backend")
    assert row["status"] == (state or "not_created")
    assert after == before


def test_stopped_forest_containers_without_a_registered_row_disappear(monkeypatch: pytest.MonkeyPatch) -> None:
    """앱에서 등록된 줄은 백엔드뿐이다. 나머지 셋은 도는 동안에만 보이고, 멈추면 "멈춤"이 아니라 줄이 사라진다."""

    config = registry.load_targets_config()
    monkeypatch.setenv("KTDM_HOST", "n150")
    monkeypatch.setattr(docker_service, "get_compose_config", dict)
    monkeypatch.setattr(docker_service, "probe_remote_connections", lambda _: {})
    monkeypatch.setattr(docker_service.DockerService, "_backup_default_config", lambda self: None)
    rest = {f"kor-travel-forest-{name}-1" for name in ("dagster-code-server", "forest-api-gateway", "forest-admin-web")}
    backend = config["containers"]["kor-travel-forest-backend"]["name"]

    def container(name: str, status: str) -> Any:
        labels = {"com.docker.compose.project": "kor-travel-forest",
                  "com.docker.compose.service": name.removeprefix("kor-travel-forest-").removesuffix("-1")}
        return SimpleNamespace(name=name, status=status, labels=labels, attrs={
            "Id": name, "State": {"Status": status}, "Config": {"Image": "example:v1", "Labels": labels}})

    def names(rest_status: str) -> set[str]:
        items = {backend: container(backend, "running"), **{name: container(name, rest_status) for name in rest}}

        def get(name: str) -> Any:
            if name not in items:
                raise NotFound("missing")
            return items[name]

        def listed(all: bool = False, **kwargs: Any) -> list[Any]:  # noqa: A002 - docker SDK의 이름
            return [item for item in items.values() if all or item.status == "running"]

        service = docker_service.DockerService()
        client = SimpleNamespace(containers=SimpleNamespace(list=listed, get=get))
        monkeypatch.setattr(service, "_get_client", lambda: client)
        return {row["name"] for row in service._collect_containers_status()
                if row["name"].startswith("kor-travel-forest-")}

    # 공개 지도는 따로 등록해, 띄우기 전이나 내린 뒤에도 줄이 남는다.
    public = config["containers"]["kor-travel-forest-public"]["name"]
    assert names("running") == {backend, public, *rest}
    assert names("exited") == {backend, public}


@pytest.mark.parametrize(("target", "services"), [
    ("forest", ["backend"]),
    ("transport", ["backend", "frontend"]),
    ("fuel", ["fuel-api-gateway", "fuel-web"]),
    ("forest-public", ["forest-public"]),
    ("node", ["node-exporter"]),
])
def test_status_asks_only_for_services_in_the_registered_compose_files(
    monkeypatch: pytest.MonkeyPatch, target: str, services: list[str]
) -> None:
    """등록한 파일에 없는 이름을 주면 compose가 `no such service`로 끝나 정상이어도 실패로 보인다."""

    calls: list[list[str]] = []

    def run(command: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        calls.append(list(command))
        return subprocess.CompletedProcess(command, 0, stdout="", stderr="")

    monkeypatch.setattr(compose_service.subprocess, "run", run)
    result = compose_service.ComposeService().status_target(target)
    assert result["returncode"] == 0
    assert [group["services"] for group in result["groups"]] == [services]
    (command,) = calls
    assert command[command.index("ps"):] == ["ps", *services]


def test_all_still_starts_nothing_of_forest() -> None:
    config = registry.load_targets_config()
    assert not {"forest", "forest-public"} & set(registry.target_sequence_for_target("all"))
    for name in config["targets"]:
        if name != "forest":
            assert "forest" not in registry.target_sequence_for_target(name)


def test_the_public_map_is_one_container_apart_from_the_app(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """공개 지도를 내리거나 바꿔도 수집과 관리 화면의 표식은 그대로다."""

    config = registry.load_targets_config()
    monkeypatch.setenv(registry.PROJECT_ROOT_ENV, str(tmp_path))
    monkeypatch.setenv("KTDM_HOST", "n150")
    assert registry.target_hosts("forest-public", config) == {"n150"}
    group, = registry.service_groups_for_target("forest-public", runtime_only=True)
    assert group.external.project == "kor-travel-forest-public" != registry.external_project_for_target("forest").project
    assert group.external.working_dir != registry.external_project_for_target("forest").working_dir
    assert "dagster" not in config["targets"]["forest-public"] and "ops_console" not in config["targets"]["forest-public"]
    declaration = release_cli._declaration("forest-public", config)
    profile = _profile(release_cli._profile("forest-public", declaration, []))
    folder = "/home/digitie/apps/kor-travel-forest-public"
    assert profile["groups"] == {"public": {
        "project": "kor-travel-forest-public", "working_dir": folder,
        "config_files": [f"{folder}/docker-compose.forest-public.yml"], "env_file": f"{folder}/.env",
        "runtime_services": ["forest-public"], "oneshot_images": {}}}
    release_cli._check_roles(profile, declaration)
    monkeypatch.setenv("KTDM_HOST", "odroid")
    with pytest.raises(ServiceReleaseError, match="호스트"):
        release_cli._declaration("forest-public", config)


def _instigator(location: str, last_tick: float | None, status: str = "RUNNING") -> Instigator:
    return Instigator(selector=location, type="SENSOR", status=status, name="s", location=location,
                      cron=None, min_interval=60.0, last_tick=last_tick)


def test_the_watchdog_speaks_only_about_forest_and_only_after_it_has_run() -> None:
    rule = plane_watchdog.load_config(_REPO / "config" / "plane-watchdog.yml").rule("location_tick_stall")
    now = 1_000_000.0
    others = [_instigator("pinvi.etl.definitions", now - 60), _instigator("kortravelmap.dagster.definitions", now - 60)]

    def stalled(*forest: Instigator) -> list[str]:
        return [item.subject for item in plane_watchdog.evaluate_location_stalls([*others, *forest], now, rule)[0]]

    assert stalled() == []  # 한 번도 연결되지 않았다. 공용 Dagster에 기록이 없다.
    assert stalled(_instigator("kor-travel-forest", None)) == []
    assert stalled(_instigator("kor-travel-forest", now - 60)) == []
    assert stalled(_instigator("kor-travel-forest", now - 3600)) == ["kor-travel-forest"]  # 돌다가 멈췄다


def test_the_plane_waits_for_forest_but_keeps_every_other_location() -> None:
    """workspace에는 forest 한 줄만 더해진다. 그 줄 때문에 forest가 없으면 공용 Dagster의 health가 나빠진다."""

    config = registry.load_targets_config()
    compose = yaml.safe_load((_REPO / "docker-compose.yml").read_text(encoding="utf-8"))
    after = runtime_topology.derive_host_workspace(compose, config, "n150")["load_from"]
    before = runtime_topology.derive_host_workspace(compose, _without_forest(config), "n150")["load_from"]
    assert after == [*before, {"grpc_server": {
        "host": "127.0.0.1", "port": 12406, "location_name": "kor-travel-forest"}}]
    odroid = [runtime_topology.derive_host_workspace(compose, item, "odroid") for item in (config, _without_forest(config))]
    assert odroid[0] == odroid[1]
    for name in ("kor-travel-dagster-daemon", "kor-travel-dagster-webserver"):
        assert "workspace.yaml" in " ".join(compose["services"][name]["healthcheck"]["test"])


def test_a_missing_forest_database_does_not_stop_the_other_consoles(monkeypatch: pytest.MonkeyPatch) -> None:
    apps = list(ops_console.apps_on_host("n150", registry.load_targets_config()))
    names = [item.app for item in apps]
    assert "forest" in names and len(names) > 1
    apps.sort(key=lambda item: item.app != "forest")  # 없는 DB를 맨 앞에 둔다
    done: list[str] = []

    def psql(instance: Any, database: str, sql: str, **kwargs: Any) -> tuple[int, str, str]:
        done.append(database)
        return 0, "", ""

    monkeypatch.setattr(ops_monitor, "run_psql", psql)
    monkeypatch.setattr(ops_monitor, "_database_exists", lambda instance, name: name != "kor_travel_forest")
    ok, results = ops_monitor.provision(
        apps, ops_monitor.Instance(container="pg", admin_role="admin", port="11000", bootstrap_db="postgres"))
    assert not ok  # 종료 코드는 실패다. 어느 앱 때문인지는 결과에 나온다.
    assert {item.app for item in results if item.state == "absent"} == {"forest"}
    assert {item.database for item in apps if item.app != "forest"} <= set(done)


def test_a_missing_forest_backup_fails_only_its_own_row(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(offbox_backup_sync, "_offbox_destination", lambda: SimpleNamespace(host="backup.example"))
    monkeypatch.setattr(offbox_backup_sync, "_sync_directory", lambda local, destination, *, label, **kwargs:
                        offbox_backup_sync.OffboxSyncTargetResult(label, True, True, ""))
    for role in standalone_backup.BACKUP_ROLES:
        if role != "forest":
            (tmp_path / role).mkdir()
    outcome = offbox_backup_sync.sync_backups_offbox(backup_root=tmp_path, include_pin_registry=False)
    failed = [item for item in outcome.targets if not item.verified]
    assert len(failed) == 1 and "local directory missing" in failed[0].detail
    assert len(outcome.targets) == len(standalone_backup.BACKUP_ROLES)
