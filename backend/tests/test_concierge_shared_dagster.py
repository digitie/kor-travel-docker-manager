"""신규 공용 Dagster location에는 가상의 옛 webserver·daemon을 요구하지 않는다."""

from pathlib import Path

import pytest
import yaml

from kor_travel_docker_manager.services.errors import DeploymentContractError
from kor_travel_docker_manager.services.runtime_topology import derive_dagster_family

ROOT = Path(__file__).resolve().parents[2]


def documents():
    return yaml.safe_load((ROOT / "docker-compose.yml").read_text()), yaml.safe_load((ROOT / "config/docker-targets.yml").read_text())


def test_shared_only_family_has_no_legacy_scheduler():
    compose, targets = documents()
    family = derive_dagster_family(compose, targets, "conc")
    assert family.shared and family.webserver is None and family.daemon is None
    assert family.legacy == () and family.retired == ()
    assert family.names == family.processes == (family.code_server,)
    assert family.carrier == family.code_server and family.active_daemon is None
    # 옛 APScheduler 롤백 서비스(`ktc.cli scheduler`, `legacy-scheduler` profile)는 2026-11-02에 지웠다 —
    # 스케줄은 공용 Dagster code location 하나가 갖는다. 이름이 아니라 효과(명령·profile)로 본다.
    for name, service in compose["services"].items():
        command = service.get("command")
        assert not (isinstance(command, list) and command[:4] == ["python", "-m", "ktc.cli", "scheduler"]), name
        assert "legacy-scheduler" not in service.get("profiles", []), name
    code = compose["services"][family.code_server]
    assert code["build"]["target"] == "dagster"
    assert code["mem_limit"] == "2g" and code["init"] is True
    # H1: heartbeat 래퍼가 같은 프로세스에서 code-server를 실행하고(포트는 `--` 뒤 `-p`), healthcheck은 파일 신선도만 본다.
    command = [str(word) for word in code["command"]]
    assert command[:9] == [
        "python", "-m", "kortravelcommon.heartbeat", "run", "--file", "/tmp/kt-heartbeat",
        "--probe", "kortravelcommon.dagster_heartbeat:code_server_probe", "--",
    ]
    assert command[command.index("-p") + 1] == "12603"
    assert code["healthcheck"]["test"] == [
        "CMD", "find", "/tmp/kt-heartbeat", "-mmin", "+2", "-exec", "python", "-I", "-m", "kortravelcommon.heartbeat", "check", "--max-age", "120",
    "--escalate-after", "600", "--escalate-never-healthy-after", "1800", "--hold-while-run-workers",
    "--escalate-ceiling", "7200", "--file", "{}", "+",
    ]


def test_missing_own_or_partial_legacy_family_still_fails():
    compose, targets = documents()
    targets["targets"]["conc"]["dagster"]["control_plane"] = "own"
    with pytest.raises(DeploymentContractError, match="webserver"):
        derive_dagster_family(compose, targets, "conc")
    targets["targets"]["conc"]["dagster"]["control_plane"] = "shared"
    family = derive_dagster_family(compose, targets, "conc")
    compose["services"]["legacy-web"] = {"command": ["dagster-webserver"], "depends_on": [family.code_server]}
    with pytest.raises(DeploymentContractError, match="daemon"):
        derive_dagster_family(compose, targets, "conc")


def test_existing_locations_keep_their_limits_and_concierge_has_bounded_lanes():
    config = yaml.safe_load((ROOT / "config/dagster-shared/dagster.yaml").read_text())
    limits = config["concurrency"]["runs"]["tag_concurrency_limits"]
    by_location = {entry["value"]: entry["limit"] for entry in limits if entry["key"] == "dagster/code_location"}
    assert by_location["ktc.dagster.definitions"] == 2
    assert by_location["kor-travel-transport"] == 3
    # n150 공정성 상한(ADR-65): Map 4·PinVi 2. geo·weather는 n150에 없는 location이고 odroid 값은 호스트 override다.
    assert (by_location["kortravelmap.dagster.definitions"], by_location["pinvi.etl.definitions"]) == (4, 2)
    assert all(by_location[name] == 10 for name in ("kortravelgeo_dagster.definitions", "kortravelweather_dagster.definitions"))
    lanes = {entry["value"]: entry["limit"] for entry in limits if entry["key"] == "kortravelcommon/job"}
    assert lanes == {"concierge/" + name: 1 for name in ("concierge_interactive", "concierge_batch", "concierge_source_scan", "concierge_feature_exports", "concierge_admin_region_refresh")}



def test_canonical_activation_matches_default_concierge_runtime():
    from kor_travel_docker_manager.services.concierge_activation import (
        _CONCIERGE_RECREATE_SERVICES,
        _concierge_compose_projection_document,
    )

    compose, targets = documents()
    runtime = set(targets["targets"]["conc"]["runtime_services"])
    assert set(_CONCIERGE_RECREATE_SERVICES) == runtime
    projection = _concierge_compose_projection_document(compose)
    selected = projection["services"]
    assert runtime <= set(selected)
    assert selected["kor-travel-concierge-dagster-code-server"]["build"]["target"] == "dagster"
