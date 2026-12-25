"""재구축한 PinVi를 바로 앞 이미지로 되돌리기. 재구축과 되돌리기를 실제 오케스트레이션 그대로 돌리고 docker와 DB는 대역이다."""

from __future__ import annotations

import dataclasses
import json
import subprocess
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import Mock, patch

import pytest
from test_c6c_image_retention import FakeDocker, _generation
from test_pinned_runtime_rebuild import (  # noqa: F401 - autouse fixture를 함께 쓴다
    _FORWARD_COMPANIONS,
    _bypass_root_host_lease_in_nonroot_unit_process,
    _forward_harness,
    _isolate_map_application_300_base_image_preflight,
    _isolate_runtime_pin_registry,
)

from kor_travel_docker_manager.cli import main
from kor_travel_docker_manager.services import c6c_image_retention as retention
from kor_travel_docker_manager.services import compose_service as compose_module
from kor_travel_docker_manager.services import pinvi_rollback as subject
from kor_travel_docker_manager.services.deploy_status import read_deploy_status
from kor_travel_docker_manager.services.errors import DeploymentContractError
from kor_travel_docker_manager.services.runtime_topology import installed_container_name

pytestmark = pytest.mark.usefixtures("own_pinned_pair")

_BEFORE = "b" * 40
_OLD = {"pinvi_api": "sha256:" + "a1" * 32, "pinvi_web": "sha256:" + "a2" * 32, "pinvi_dagster": "sha256:" + "a3" * 32}


class _Site:
    """떠 있는 컨테이너와 이미지 라벨. `up`이 render의 이미지로 컨테이너를 바꾼다."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, *, declared: str | None = _BEFORE,
                 shared: bool = True) -> None:
        # 운영은 두 앱의 Dagster가 모두 공용 plane에 합류한 모양이다.
        companions: dict[str, Any] = {} if shared else dict(_FORWARD_COMPANIONS)
        self.harness = harness = _forward_harness(
            monkeypatch, tmp_path, flipped=("map", "pinvi") if shared else (), companions=companions)
        harness.live["plane_current"] = True  # 공용 plane은 이미 맞다
        self.root = harness.status_path.parent
        self.monkeypatch = monkeypatch
        self.candidate = harness.candidate
        slots = {harness.topology.require_service(slot): slot for slot in subject.PINVI_SLOTS}
        slots |= {name: slot for name, slot in companions.items() if slot in subject.PINVI_SLOTS}
        self.pinvi = slots
        self.images = {service: _OLD[slots[service]] if service in slots else image
                       for service, image in harness.expected_images.items()}
        self.labels: dict[str, dict[str, str]] = {image: {subject.REVISION_LABEL: _BEFORE} for image in _OLD.values()}
        for slot in subject.PINVI_SLOTS:
            self.labels[self.candidate.image_ids[slot]] = {subject.REVISION_LABEL: self.candidate.pinvi_source_revision}
        if declared is not None:
            self.labels[self.candidate.image_ids["pinvi_api"]][subject.DECLARATION_LABEL] = declared
        self.stopped: set[str] = set()
        self.missing: set[str] = set()
        self.fail_up: str | None = None
        self.overrides: list[dict[str, str]] = []
        self.kept: list[Any] = []
        containers = {installed_container_name(service): service for service in self.images}
        compose = harness.service._run_pinned_runtime_rebuild_compose

        def run(arguments: list[str], *, transaction: Any) -> dict[str, object]:
            if arguments[0] == "stop":
                self.stopped |= set(arguments[1:]) & set(self.images)
            if arguments[0] == "up":
                named = [name for name in arguments if name in self.images]
                if self.fail_up in named:
                    compose(arguments, transaction=transaction)
                    raise DeploymentContractError("up failed")
                for name in named:
                    self.images[name] = transaction.resolved["services"][name]["image"]
                self.stopped -= set(named)
            return compose(arguments, transaction=transaction)

        def capture(**options: Any) -> tuple[Any, None]:
            override = dict(options.get("environment_override") or {})
            self.overrides.append(override)
            services = {name: dict(value) for name, value in harness.transaction.resolved["services"].items()}
            for service, slot in self.pinvi.items():
                key = {"pinvi_api": "PINVI_API_IMAGE", "pinvi_web": "PINVI_WEB_IMAGE", "pinvi_dagster": "PINVI_DAGSTER_IMAGE"}[slot]
                if str(override.get(key, "")).startswith("sha256:"):
                    services[service]["image"] = override[key]
            return SimpleNamespace(**{**vars(harness.transaction), "resolved": {"services": services}}), None

        inspect = harness.service._inspect_container_running
        for name, replacement in {
            "_run_pinned_runtime_rebuild_compose": run,
            "capture_transaction_unlocked": capture,
            "_inspect_container_image_id": lambda container, *, label: self.images[containers.get(container, label)],
            "_inspect_container_running": lambda container, *, label: (
                inspect(container, label=label) if container not in containers else
                None if containers[container] in self.missing else containers[container] not in self.stopped),
        }.items():
            monkeypatch.setattr(harness.service, name, replacement)
        monkeypatch.setattr(subject, "image_labels", lambda image: self.labels.get(image, {}))
        monkeypatch.setattr(compose_module, "ensure_generation_references", lambda *_a, keep=None, **_k: self.kept.append(keep))
        monkeypatch.setattr(compose_module, "_local_image_present", lambda _image: True)
        monkeypatch.setattr(compose_module.ui_password_store, "problems", Mock(return_value=[]))
        from kor_travel_docker_manager.services import runtime_pair_rotation

        monkeypatch.setattr(runtime_pair_rotation, "require_no_pending_runtime_pair_rotation", lambda: None)

    def deploy(self, **options: Any) -> dict[str, Any]:
        return self.harness.service.rebuild_pinned_runtime(**options)

    def back(self, *, dry_run: bool = False) -> dict[str, Any]:
        self.harness.operations.clear()
        return self.harness.service.rollback_pinvi(dry_run=dry_run)

    def changed(self) -> bool:
        return any(operation[0] in {"up", "stop", "run"} for operation in self.harness.operations)


@pytest.fixture
def site(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> _Site:
    return _Site(monkeypatch, tmp_path)


@pytest.mark.parametrize("shared", [True, False])
def test_a_declared_rebuild_goes_back_to_the_images_that_were_running(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, shared: bool
) -> None:
    site = _Site(monkeypatch, tmp_path, shared=shared)
    site.harness.live["heads"]["pinvi"] = "older-pinvi-head"
    site.harness.mocks.pinvi_bootstrap.side_effect = lambda **_: site.harness.live["heads"].update(pinvi=site.candidate.pinvi_head)
    result = site.deploy()
    assert result["outcome"] == "deployed" and not [line for line in result["warnings"] if "rollback" in line]
    record = subject.read(site.root)
    assert record is not None and (record.previous_revision, record.previous_head) == (_BEFORE, "older-pinvi-head")
    assert dict(record.previous_images) == _OLD and (site.root / subject.FILENAME).stat().st_mode & 0o777 == 0o600
    # 멈추기 전에 태그로 붙들고, 정리할 때도 남긴다.
    assert site.kept[-1] == _OLD and site.harness.mocks.retention_generation.call_args.kwargs["keep"] == _OLD

    status = site.harness.status_path.read_bytes()
    seen = site.back(dry_run=True)
    assert seen["outcome"] == "would_roll_back" and set(seen["services"]) == set(site.pinvi) and not site.changed()
    done = site.back()
    assert (done["outcome"], done["from_revision"], done["to_revision"]) == (
        "rolled_back", site.candidate.pinvi_source_revision, _BEFORE)
    assert {service: site.images[service] for service in site.pinvi} == {
        service: _OLD[slot] for service, slot in site.pinvi.items()}
    # API, 웹, ETL을 한 번에 바꾸고 Map과 DB, 배포 기록은 그대로 둔다.
    [up] = [operation for operation in site.harness.operations if operation[0] == "up" and set(operation) & set(site.images)]
    assert set(site.pinvi) <= set(up) and "--no-deps" in up and "kor-travel-map-api" not in up
    assert not [operation for operation in site.harness.operations if operation[0] in {"stop", "run"}]
    assert site.harness.status_path.read_bytes() == status
    assert site.overrides[-1] == {**record.environment, **{
        "PINVI_API_IMAGE": _OLD["pinvi_api"], "PINVI_WEB_IMAGE": _OLD["pinvi_web"], "PINVI_DAGSTER_IMAGE": _OLD["pinvi_dagster"]}}
    # 다시 해도 같다.
    assert site.back()["outcome"] == "rolled_back"


def test_an_image_that_promises_no_way_back_is_deployed_as_before(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    site = _Site(monkeypatch, tmp_path, declared=None)
    site.labels[_OLD["pinvi_web"]][subject.REVISION_LABEL] = "c" * 40
    (site.root / subject.FILENAME).write_text("{}", encoding="utf-8")  # 읽을 수 없는 지난 기록도 막지 않는다
    result = site.deploy()
    assert result["outcome"] == "deployed" and any("cannot be undone" in line for line in result["warnings"])
    assert subject.read(site.root) is None and not (site.root / subject.ACCEPTED_FILENAME).exists()
    with pytest.raises(DeploymentContractError, match="left no PinVi image"):
        site.back()
    assert not site.changed()


@pytest.mark.parametrize("doubt", [
    lambda site: site.labels[site.candidate.image_ids["pinvi_api"]].update({subject.DECLARATION_LABEL: "c" * 40}),
    lambda site: site.labels[_OLD["pinvi_web"]].update({subject.REVISION_LABEL: "c" * 40}),
    lambda site: site.labels[_OLD["pinvi_web"]].clear(),
    lambda site: (site.root / subject.FILENAME).write_text("{", encoding="utf-8"),
])
def test_another_running_version_stops_the_deploy_until_someone_accepts_it(site: _Site, doubt: Any) -> None:
    doubt(site)
    kept = (site.root / subject.FILENAME).read_bytes() if (site.root / subject.FILENAME).exists() else None
    before = dict(site.images)
    with pytest.raises(DeploymentContractError, match="--accept-no-rollback") as stopped:
        site.deploy()
    # 멈춘 컨테이너도, 바뀐 이미지와 기록도 없다.
    assert compose_module.rebuild_failure_stage(stopped.value) == "pinvi_rollback_check"
    assert not site.changed() and site.images == before and not site.harness.status_path.exists()
    assert (site.root / subject.FILENAME).exists() is (kept is not None)
    assert not (site.root / subject.ACCEPTED_FILENAME).exists()

    result = site.deploy(accept_no_rollback="로그인이 막혀 급하다")
    assert result["outcome"] == "deployed" and any("cannot be undone" in line for line in result["warnings"])
    [entry] = [json.loads(line) for line in (site.root / subject.ACCEPTED_FILENAME).read_text(encoding="utf-8").splitlines()]
    assert entry["reason"] == "로그인이 막혀 급하다" and entry["pinvi_revision"] == site.candidate.pinvi_source_revision
    assert entry["problem"] and entry["at"] and (site.root / subject.ACCEPTED_FILENAME).stat().st_mode & 0o777 == 0o600
    assert subject.read(site.root) is None


@pytest.mark.parametrize("unreadable", ["new", "running"])
def test_labels_that_cannot_be_read_stop_the_deploy_until_someone_accepts_it(site: _Site, unreadable: str) -> None:
    broken = site.candidate.image_ids["pinvi_api"] if unreadable == "new" else _OLD["pinvi_dagster"]

    def labels(image: str) -> dict[str, str]:
        if image == broken:
            raise DeploymentContractError("PinVi image labels cannot be read")
        return site.labels.get(image, {})

    site.monkeypatch.setattr(subject, "image_labels", labels)
    with pytest.raises(DeploymentContractError, match="labels cannot be read.*--accept-no-rollback"):
        site.deploy()
    assert not site.changed() and not site.harness.status_path.exists()
    assert site.deploy(accept_no_rollback="급하다")["outcome"] == "deployed"
    [entry] = (site.root / subject.ACCEPTED_FILENAME).read_text(encoding="utf-8").splitlines()
    assert "labels cannot be read" in json.loads(entry)["problem"]


def test_after_going_back_the_same_version_deploys_again_and_a_wrong_one_stops(site: _Site) -> None:
    site.deploy()
    record = subject.read(site.root)
    site.back()
    # 되돌아온 버전 위에 같은 배포를 다시 올린다. 물을 것이 없고 돌아갈 길도 그대로다.
    assert site.deploy()["outcome"] in {"deployed", "converged"}
    assert subject.read(site.root) == record and not (site.root / subject.ACCEPTED_FILENAME).exists()

    # 되돌아온 상태에서 다른 버전을 선언한 이미지는 멈추고, 앞선 되돌리기는 그대로 할 수 있다.
    site.back()
    site.labels[site.candidate.image_ids["pinvi_api"]][subject.DECLARATION_LABEL] = "c" * 40
    site.images["kor-travel-map-ui"] = "sha256:" + "9" * 64  # 수렴으로 끝나지 않게 한다
    site.harness.status_path.unlink()
    site.harness.operations.clear()
    with pytest.raises(DeploymentContractError, match="--accept-no-rollback"):
        site.deploy()
    assert not site.changed() and subject.read(site.root) == record


def _put_another_on(site: _Site, services: tuple[str, ...] = ("pinvi-api",)) -> None:
    """배포가 끝난 뒤 `apply-core-candidate`로 다른 버전을 올린 상태. 배포 기록은 그대로다."""

    other = "sha256:" + "7" * 64
    site.labels[other] = {subject.REVISION_LABEL: "7" * 40}
    site.images.update(dict.fromkeys(services, other))
    site.harness.operations.clear()


@pytest.mark.parametrize("map_changed", [True, False])
def test_a_finished_deploy_does_not_silently_replace_another_version(site: _Site, map_changed: bool) -> None:
    site.deploy()
    record = subject.read(site.root)
    if map_changed:  # Map만 바뀐 pair는 수렴이 아니라 전체 경로로 간다
        status = json.loads(site.harness.status_path.read_text())
        site.harness.status_path.write_text(json.dumps({**status, "map_revision": "d" * 40}))
    _put_another_on(site)
    before, status_before = dict(site.images), site.harness.status_path.read_bytes()
    with pytest.raises(DeploymentContractError, match="pinvi-api is on 777777777777.*--accept-no-rollback") as stopped:
        site.deploy()
    assert compose_module.rebuild_failure_stage(stopped.value) == "pinvi_rollback_check"
    assert not site.changed() and site.images == before and site.harness.status_path.read_bytes() == status_before
    assert subject.read(site.root) == record

    result = site.deploy(accept_no_rollback="고정한 버전으로 되돌린다")
    assert result["outcome"] == ("deployed" if map_changed else "converged")
    assert any("777777777777" in line for line in result["warnings"])
    assert site.images["pinvi-api"] == site.candidate.image_ids["pinvi_api"]
    assert len((site.root / subject.ACCEPTED_FILENAME).read_text(encoding="utf-8").splitlines()) == 1
    # 다시 맞추기만 했으면 앞선 버전으로 돌아갈 길은 그대로다.
    assert subject.read(site.root) == (None if map_changed else record)


@pytest.mark.parametrize("map_changed", [True, False])
@pytest.mark.parametrize("change", [
    lambda site: None,
    lambda site: site.missing.add("pinvi-web"),  # 되돌리기가 이때 재구축하라고 안내한다
    lambda site: site.back(),
    lambda site: site.images.update({"pinvi-api": _OLD["pinvi_api"]}),
])
def test_a_finished_deploy_can_still_be_run_again(site: _Site, map_changed: bool, change: Any) -> None:
    site.deploy()
    record = subject.read(site.root)
    if map_changed:
        status = json.loads(site.harness.status_path.read_text())
        site.harness.status_path.write_text(json.dumps({**status, "map_revision": "d" * 40}))
    change(site)
    up = site.harness.service._run_pinned_runtime_rebuild_compose

    def created(arguments: list[str], *, transaction: Any) -> Any:
        if arguments[0] == "up":
            site.missing -= set(arguments)
        return up(arguments, transaction=transaction)

    site.monkeypatch.setattr(site.harness.service, "_run_pinned_runtime_rebuild_compose", created)
    assert site.deploy()["outcome"] == ("deployed" if map_changed else "converged")
    assert subject.read(site.root) == record and not (site.root / subject.ACCEPTED_FILENAME).exists()


def test_an_unlabelled_finished_deploy_converges_as_before(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    site = _Site(monkeypatch, tmp_path, declared=None)
    site.deploy()
    _put_another_on(site)
    assert site.deploy()["outcome"] == "converged" and not (site.root / subject.ACCEPTED_FILENAME).exists()


def test_converging_says_when_it_cannot_tell_what_is_running(site: _Site) -> None:
    site.deploy()
    site.harness.operations.clear()

    def unread(image: str) -> dict[str, str]:
        raise DeploymentContractError("PinVi image labels cannot be read")

    site.monkeypatch.setattr(subject, "image_labels", unread)
    with pytest.raises(DeploymentContractError, match="^cannot tell which PinVi this run would replace: PinVi image labels"):
        site.deploy()
    assert not site.changed()


@pytest.mark.parametrize("declared", ["", _BEFORE[:12], _BEFORE + " ", _BEFORE.upper()])
def test_a_malformed_declaration_says_so(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, declared: str) -> None:
    site = _Site(monkeypatch, tmp_path, declared=declared)
    with pytest.raises(DeploymentContractError, match="label of the new PinVi image is not a full commit"):
        site.deploy()
    assert not site.changed()


@pytest.mark.parametrize(("done", "said"), [
    (subprocess.CompletedProcess([], 1, "", "Error response from daemon:\n No such image: x\n"), "from daemon: No such image: x$"),
    (subprocess.CompletedProcess([], 1, "", ""), "docker exited with 1$"),
    (subprocess.TimeoutExpired("docker", 60), "TimeoutExpired$"),
    (FileNotFoundError("docker"), "FileNotFoundError$"),
])
def test_unread_labels_name_the_image_and_what_docker_said(done: Any, said: str) -> None:
    with patch.object(subject.subprocess, "run", side_effect=[done]), \
            pytest.raises(DeploymentContractError, match="cannot be read: sha256:a1a1a1a1a1a1: .*" + said):
        subject.image_labels(_OLD["pinvi_api"])


def test_a_missing_container_is_named(site: _Site) -> None:
    site.missing.add("pinvi-web")
    with pytest.raises(DeploymentContractError, match="pinvi-web has no container"):
        site.deploy()
    assert not site.changed()


def test_a_decision_after_a_cut_line_stays_readable(tmp_path: Path) -> None:
    (tmp_path / subject.ACCEPTED_FILENAME).write_text('{"at": "끊', encoding="utf-8")
    subject.record_accepted(tmp_path, {"reason": "하나"})
    subject.record_accepted(tmp_path, {"reason": "둘"})
    lines = (tmp_path / subject.ACCEPTED_FILENAME).read_text(encoding="utf-8").splitlines()
    assert [json.loads(line)["reason"] for line in lines[1:]] == ["하나", "둘"] and len(lines) == 3


def test_an_interrupted_way_back_does_not_block_finishing_it(site: _Site) -> None:
    """되돌리기가 `up` 중간에 끊겨 두 버전이 섞여도 되돌리기와 같은 배포는 라벨 확인에 막히지 않는다."""

    site.deploy()
    site.images["pinvi-api"] = _OLD["pinvi_api"]  # API만 이전 이미지로 돌아갔다
    assert site.back(dry_run=True)["outcome"] == "would_roll_back"
    site.harness.status_path.write_text(json.dumps(
        {**json.loads(site.harness.status_path.read_text()), "state": "in_progress", "committed_at": None}))
    assert site.deploy()["outcome"] == "deployed" and not (site.root / subject.ACCEPTED_FILENAME).exists()
    assert site.back()["outcome"] == "rolled_back"


def test_the_acceptance_is_only_recorded_when_it_was_needed(site: _Site) -> None:
    assert site.deploy(accept_no_rollback="혹시 몰라서")["outcome"] == "deployed"
    assert subject.read(site.root) is not None and not (site.root / subject.ACCEPTED_FILENAME).exists()


def test_a_decision_that_cannot_be_recorded_stops_the_deploy(site: _Site) -> None:
    site.labels[_OLD["pinvi_web"]][subject.REVISION_LABEL] = "c" * 40
    (site.root / subject.ACCEPTED_FILENAME).mkdir()
    with pytest.raises(DeploymentContractError, match="cannot be recorded"):
        site.deploy(accept_no_rollback="급하다")
    assert not site.changed()


@pytest.mark.parametrize("reason", ["", " ", "두\n줄", "가" * 201])
def test_the_acceptance_needs_a_one_line_reason(site: _Site, reason: str) -> None:
    with pytest.raises(DeploymentContractError, match="one line"):
        site.deploy(accept_no_rollback=reason)
    assert not site.harness.operations


def test_a_host_without_pinvi_has_nothing_to_compare(site: _Site) -> None:
    def gone(_container: str, *, label: str) -> str:
        raise DeploymentContractError(f"{label} runtime image ID is not immutable")

    site.monkeypatch.setattr(site.harness.service, "_inspect_container_image_id", gone)
    site.missing |= set(site.pinvi)
    with site.monkeypatch.context() as patch_:
        patch_.setattr(site.harness.service, "_deploy_forward", Mock(side_effect=DeploymentContractError("reached")))
        with pytest.raises(DeploymentContractError, match="reached"):
            site.deploy()


def test_running_the_same_deploy_again_keeps_the_first_previous_images(site: _Site) -> None:
    site.fail_up = "pinvi-web"
    with pytest.raises(DeploymentContractError):
        site.deploy()
    first = subject.read(site.root)
    assert first is not None and site.images["pinvi-api"] == site.candidate.image_ids["pinvi_api"]
    site.fail_up = None
    assert site.deploy()["outcome"] == "deployed" and subject.read(site.root) == first


def test_a_failed_deploy_goes_back_and_starts_the_map_it_stopped(site: _Site) -> None:
    site.fail_up = "pinvi-web"
    with pytest.raises(DeploymentContractError):
        site.deploy()
    site.fail_up = None
    status = read_deploy_status(site.harness.status_path)
    assert status is not None and status.state == "in_progress" and "kor-travel-map-api" in site.stopped
    done = site.back()
    assert "kor-travel-map-api" in done["services"] and site.stopped == set()
    ups = [set(operation) & set(site.images) for operation in site.harness.operations if operation[0] == "up"]
    assert ups[-1] == set(site.pinvi) and "kor-travel-map-api" in ups[0]


@pytest.mark.parametrize(("change", "message"), [
    (lambda site: site.harness.live["heads"].update(pinvi="somewhere-between"), "at neither end"),
    (lambda site: site.missing.add("pinvi-web"), "컨테이너가 없습니다. 재구축하세요"),
    (lambda site: site.missing.add("kor-travel-map-api"), "컨테이너가 없습니다. 재구축하세요"),
    (lambda site: site.images.update({"pinvi-web": "sha256:" + "9" * 64}), "neither the last rebuild"),
    (lambda site: (site.images.update({"kor-travel-map-api": "sha256:" + "9" * 64}), site.stopped.add("kor-travel-map-api")),
     "run rebuild-pinned"),
    (lambda site: site.monkeypatch.setattr(compose_module, "_local_image_present", lambda _image: False), "are gone"),
    (lambda site: site.monkeypatch.setattr(compose_module.ui_password_store, "problems", lambda *_a: ["저장소"]), "password store"),
    (lambda site: site.monkeypatch.setattr(compose_module, "runtime_secret_overlaps", lambda *_a: ["A repeats B"]), "A repeats B"),
    (lambda site: site.monkeypatch.setattr(compose_module.pinvi_admin_login, "problems", lambda *_a: ["bad"]), "admin login settings"),
    (lambda site: (site.root / subject.FILENAME).write_text(json.dumps({
        **json.loads((site.root / subject.FILENAME).read_text()), "deployed_revision": "d" * 40})), "another deploy"),
    (lambda site: (site.root / subject.FILENAME).write_text("{"), "cannot be read"),
])
@pytest.mark.parametrize("dry_run", [True, False])
def test_every_doubt_stops_the_rollback_before_anything_changes(site: _Site, change: Any, message: str, dry_run: bool) -> None:
    site.deploy()
    change(site)
    with pytest.raises(DeploymentContractError, match=message):
        site.back(dry_run=dry_run)
    assert not site.changed()


@pytest.mark.parametrize("map_stopped", [True, False])
def test_an_unknown_map_mode_stops_the_rollback_only_when_it_starts_map(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, map_stopped: bool
) -> None:
    site = _Site(monkeypatch, tmp_path, shared=False)
    site.deploy()
    server = compose_module.map_theme_attach.CODE_SERVER
    site.harness.transaction.resolved["services"][server]["environment"] = {compose_module.map_theme_attach.MODE_ENV: "aply"}
    if not map_stopped:
        assert site.back()["outcome"] == "rolled_back"
        return
    site.stopped.add(server)
    with pytest.raises(DeploymentContractError, match="must be one of off, dry_run, apply"):
        site.back()
    assert not site.changed() and site.stopped == {server}


def test_a_schema_changed_by_a_dying_job_stops_the_rollback(site: _Site) -> None:
    site.deploy()
    retire = site.harness.service._retire_pinned_runtime_oneshot_writers

    def retired(**options: Any) -> None:
        retire(**options)
        site.harness.live["heads"].update(pinvi="somewhere-between")

    site.monkeypatch.setattr(site.harness.service, "_retire_pinned_runtime_oneshot_writers", retired)
    with pytest.raises(DeploymentContractError, match="at neither end"):
        site.back()
    assert not [operation for operation in site.harness.operations if operation[0] == "up"]


@pytest.mark.parametrize(("declared", "finished"), [(_BEFORE, False), (None, False), ("c" * 40, False), (_BEFORE, True)])
def test_another_version_after_a_failed_deploy_keeps_or_names_the_way_back(
    site: _Site, caplog: pytest.LogCaptureFixture, declared: str | None, finished: bool
) -> None:
    """실패한 배포 다음에 고친 버전을 배포한다. 같은 이전 커밋을 선언했으면 길이 이어지고, 아니면 무엇을 잃는지 알린다."""

    failed = "e" * 40
    site.deploy()
    record = subject.read(site.root)
    assert record is not None
    subject.store(site.root, dataclasses.replace(record, deployed_revision=failed))
    status = json.loads(site.harness.status_path.read_text())
    unfinished = {} if finished else {"state": "in_progress", "committed_at": None}
    site.harness.status_path.write_text(json.dumps({**status, "pinvi_revision": failed, **unfinished}))
    site.images["pinvi-api"] = "sha256:" + "e1" * 32
    site.labels["sha256:" + "e1" * 32] = {subject.REVISION_LABEL: failed}
    labels = site.labels[site.candidate.image_ids["pinvi_api"]]
    labels.pop(subject.DECLARATION_LABEL)
    if declared is not None:
        labels[subject.DECLARATION_LABEL] = declared
    if declared is not None and (declared != _BEFORE or finished):
        with pytest.raises(DeploymentContractError, match="--accept-no-rollback"):
            site.deploy()
        assert subject.read(site.root) is not None  # 멈춘 배포는 돌아갈 길을 지우지 않는다
    result = site.deploy(accept_no_rollback="고친 버전을 올린다")
    assert result["outcome"] == "deployed"
    lost = [line for line in result["warnings"] if "is gone" in line]
    if declared == _BEFORE and not finished:
        assert subject.read(site.root) == record and not lost
        assert site.back()["outcome"] == "rolled_back"
    else:
        assert subject.read(site.root) is None
        assert bool(lost) is not finished and (lost == [] or (_BEFORE[:12] in lost[0] and lost[0] in caplog.text))


def test_a_map_updated_on_its_own_is_left_alone(site: _Site) -> None:
    site.deploy()
    site.images["kor-travel-map-ui"] = other = "sha256:" + "9" * 64
    assert site.back()["outcome"] == "rolled_back" and site.images["kor-travel-map-ui"] == other


def test_a_restart_leaves_nothing_to_go_back_to(site: _Site) -> None:
    site.deploy()
    assert subject.read(site.root) is not None
    site.deploy(restart_reason="again")
    assert subject.read(site.root) is None


def test_the_images_to_go_back_to_survive_the_cleanup(monkeypatch: pytest.MonkeyPatch) -> None:
    before, after = _generation("abcdef1", "6"), _generation("2345678", "7")
    docker = FakeDocker(before, after)
    monkeypatch.setattr(subprocess, "run", docker.run)
    retention.reconcile_generation_references((after,), cwd="/tmp")
    alone = dict(docker.references)
    retention.reconcile_generation_references((before,), cwd="/tmp")
    keep = {slot: before.image_ids[slot] for slot in subject.PINVI_SLOTS}
    retention.reconcile_generation_references((after,), cwd="/tmp", keep=keep)
    assert alone.items() <= docker.references.items()
    assert sorted(set(docker.references.values()) - set(alone.values())) == sorted(keep.values())
    # 기록이 없어지면 함께 정리된다.
    retention.reconcile_generation_references((after,), cwd="/tmp")
    assert docker.references == alone


@patch("kor_travel_docker_manager.cli.compose_service")
def test_the_command_needs_one_of_dry_run_and_confirm(service: Any, capsys: pytest.CaptureFixture[str]) -> None:
    command = ["pinvi-pair", "rollback-pinvi"]
    assert main(command) == main([*command, "--dry-run", "--confirm"]) == 2
    service.rollback_pinvi.assert_not_called()
    service.rollback_pinvi.return_value = {"success": True, "returncode": 0, "outcome": "rolled_back", "from_revision": "a" * 40,
                                           "to_revision": "b" * 40, "services": ["pinvi-api"]}
    assert main([*command, "--confirm"]) == 0 and "aaaaaaaa -> bbbbbbbb (pinvi-api)" in capsys.readouterr().out
    service.rollback_pinvi.assert_called_once_with(dry_run=False)
    service.rollback_pinvi.side_effect = DeploymentContractError("the previous PinVi images are gone")
    assert main([*command, "--dry-run", "--json"]) == 2 and json.loads(capsys.readouterr().out) == {"status": "failed"}
