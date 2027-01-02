"""Transport 골격 앱(transport·forest) core의 정상 immutable 이미지와 기존 state를 한 G 세션에서 적용한다.

새 일반 배포 framework가 아니다. 기존 current/catalog/frozen/FD/publication을
재사용하며, 선택한 runtime 외 migrate·DB·admin·공용 plane은 실행하지 않는다. 앱마다 다른 이름·역할·
architecture는 `core_candidate_profile`이 정한다.
"""

from __future__ import annotations

import ast
import hashlib
import inspect
import json
import os
import re
import signal
import stat
import subprocess
import sys
import tempfile
import time
import urllib.request
from collections.abc import Callable
from copy import deepcopy
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from uuid import uuid4

import docker

from kor_travel_docker_manager import service_release_cli as entry
from kor_travel_docker_manager.services import core_candidate_profile as profiles
from kor_travel_docker_manager.services import dagster_app_versions as app_versions
from kor_travel_docker_manager.services import persistent_dagster_state as persistent
from kor_travel_docker_manager.services import runtime_pin_registry as pin_registry
from kor_travel_docker_manager.services import service_release as release
from kor_travel_docker_manager.services import service_release_candidate as candidate
from kor_travel_docker_manager.services import service_release_component_candidate as component
from kor_travel_docker_manager.services import service_release_compose as frozen
from kor_travel_docker_manager.services import transport_core_state as state
from kor_travel_docker_manager.services import transport_metrics_admission as metrics
from kor_travel_docker_manager.services.c6c_deployment import manager_mutation_lock
from kor_travel_docker_manager.services.compose_service import (
    _capture_compose_environment_snapshot,
    _compose_wait_timeout_seconds,
    _escape_materialized_compose_environment_values,
    _revalidate_compose_environment_snapshot,
    get_env_path,
)
from kor_travel_docker_manager.services.path_presence import path_is_file, path_may_exist
from kor_travel_docker_manager.services.pinned_runtime_sources import _root_git_environment
from kor_travel_docker_manager.services.registry import (
    current_host,
    load_targets_config,
    target_hosts,
    transport_core_candidate_for_target,
)
from kor_travel_docker_manager.services.runtime_topology import listen_address
from kor_travel_docker_manager.services.secret_scrub import redact_secret_text
from kor_travel_docker_manager.services.service_release import ServiceReleaseError

RUNTIME = set(profiles.TRANSPORT.runtime)
LOCATION = profiles.TRANSPORT.location
# Transport #430 전용. test_transport_mobility_publication에서 전체 이름을 대조한다.
_MOBILITY_SCHEDULES = frozenset(
    f"mobility_{slug}_collection_job_schedule"
    for slug in ("parking", "parking_live", "shelters", "ev", "ferry", "specs", "forecast")
)
# 교체로 추가되어도 되는 Transport 일정. 묶음마다 전부 없거나 전부 STOPPED로 생긴 경우만 받는다.
# 둘째는 Transport #455, 셋째는 #473, 넷째는 #508 전용이다.
_ADDED_SCHEDULES = (
    _MOBILITY_SCHEDULES,
    frozenset({"kric_route_collection_job_schedule"}),
    frozenset({"rail_amenity_collection_job_schedule"}),
    frozenset(
        f"mobility_{slug}_collection_job_schedule"
        for slug in ("airport_bus", "park_parking", "parking_spaces", "ferry_stops", "ferry_monthly",
                     "small_ferry", "ferry_license", "ferry_facility", "ferry_booking")
    ),
)
_ACTIVE = ("NOT_STARTED", "QUEUED", "STARTING", "STARTED", "CANCELING")
# 이 버전부터 조회 조건에 SUSPENDED를 넣는다. 이 상태가 없는 host는 조회 전체를 거절한다.
_SUSPENDED_SINCE = (1, 13, 35)
_SCHEMA_PROBE = r"""
import asyncio,json,os
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy import text
async def main():
 e=create_async_engine(os.environ['DATABASE_URL'])
 try:
  async with e.connect() as c:
   await c.execute(text('SET TRANSACTION READ ONLY'))
   await c.execute(text("SET LOCAL statement_timeout='5s'"))
   print(json.dumps(sorted((await c.execute(text('SELECT version_num FROM alembic_version'))).scalars().all())))
 finally: await e.dispose()
asyncio.run(main())
"""
_WORKER_PROBE = r"""
import os,pathlib,json
rows=[]
for p in pathlib.Path('/proc').iterdir():
 if not p.name.isdigit() or int(p.name)==os.getpid():continue
 try:
  args=(p/'cmdline').read_bytes().split(b'\0')
  if b'execute_run' in args or any(a.startswith(b'from multiprocessing.spawn import spawn_main') for a in args):rows.append(int(p.name))
 except (FileNotFoundError,ProcessLookupError):pass
print(json.dumps(rows))
"""


def _git(source: Path, *args: str) -> str:
    result = subprocess.run(
        [
            "/usr/bin/git",
            "-c",
            "core.hooksPath=/dev/null",
            "-c",
            "core.fsmonitor=false",
            "-C",
            str(source),
            *args,
        ],
        env=_root_git_environment(),
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    if result.returncode:
        raise ServiceReleaseError("승인 core Git 소스를 읽을 수 없습니다")
    return result.stdout


def _paired_pin_baseline(config: dict, records: list[dict]) -> dict:
    """비paired 호스트의 원래 부재만 보존하며 기존 registry 검사는 유지한다."""
    paths = (pin_registry.runtime_pin_registry_path(), pin_registry.runtime_pin_registry_public_path())
    try:
        payload = candidate.current_pinned_runtime_release().to_payload()
    except pin_registry.RuntimePinRegistryError as exc:
        if any(path_may_exist(p) for p in paths) or any(os.environ.get(k, "").strip() for k in (
                pin_registry.RUNTIME_PINS_FILE_ENV, pin_registry.RUNTIME_PINS_PUBLIC_FILE_ENV)):
            raise
        host = current_host(config)
        if any(host in target_hosts(t, config) for t in ("map", "pinvi") if t in config.get("targets", {})):
            raise
        paired = [v for v in config.get("containers", {}).values()
                  if (v.get("role") or "").startswith(("map-", "pinvi-"))]
        names = {v["name"] for v in paired if v.get("name")}
        services = {v["compose_service"] for v in paired if v.get("compose_service")}
        urls = {candidate.CANONICAL_RUNTIME_SOURCE_URLS[t] for t in ("map", "pinvi")}
        urls |= {u.removesuffix(".git") for u in urls}
        for record in records:
            labels = record.get("Config", {}).get("Labels") or {}
            if (record.get("Name", "").lstrip("/") in names
                    or labels.get("com.docker.compose.service") in services
                    or labels.get("org.opencontainers.image.source") in urls):
                raise ServiceReleaseError("실제 paired runtime에는 유효한 pin registry가 필요합니다") from exc
        return {"unpaired_host": host, "absent_pin_registry_paths": list(map(str, paths))}
    present = {p for p in paths if os.path.lexists(p)}
    if any(p.is_symlink() for p in present):
        raise ServiceReleaseError("pin registry symlink는 허용하지 않습니다")
    if os.path.lexists(paths[1]):
        document = pin_registry._read_registry_document(paths[1])
        document.pop("published_at", None)
        if pin_registry.RuntimePinRegistry.from_payload(document).release().to_payload() != payload:
            raise ServiceReleaseError("공개 pin registry가 현재 authority와 다릅니다")
    return {"release": payload, "registry_files": _protected(present)}


def _source(source: Path, sha: str, url: str, *, service: str = "transport",
            migration_path: str = "backend/alembic/versions") -> tuple[str, list[str]]:
    candidate._merged_source(source, sha, service, canonical_url=url)
    if (
        _git(source, "rev-parse", "HEAD").strip() != sha
        or _git(source, "status", "--porcelain", "--untracked-files=normal").strip()
    ):
        raise ServiceReleaseError("core 소스는 승인 M의 clean HEAD여야 합니다")
    tree = _git(source, "rev-parse", sha + "^{tree}").strip()
    paths = _git(
        source, "ls-tree", "-r", "--name-only", sha, migration_path
    ).splitlines()
    revisions, parents = set(), set()
    for path in paths:
        if not path.endswith(".py"):
            continue
        module = ast.parse(_git(source, "show", sha + ":" + path))
        values = {}
        for node in module.body:
            targets = (
                node.targets
                if isinstance(node, ast.Assign)
                else [node.target]
                if isinstance(node, ast.AnnAssign)
                else []
            )
            for target in targets:
                if isinstance(target, ast.Name) and target.id in {"revision", "down_revision"}:
                    if target.id in values:
                        raise ServiceReleaseError("중복 Alembic revision 선언입니다")
                    values[target.id] = ast.literal_eval(node.value)
        if not values:
            continue
        revision, down = values["revision"], values["down_revision"]
        if (
            not isinstance(revision, str)
            or not re.fullmatch(r"[a-z0-9_]+", revision)
            or revision in revisions
        ):
            raise ServiceReleaseError("Alembic revision 선언이 올바르지 않습니다")
        revisions.add(revision)
        refs = [] if down is None else list(down) if isinstance(down, tuple) else [down]
        if any(not isinstance(ref, str) for ref in refs):
            raise ServiceReleaseError("Alembic parent 선언이 올바르지 않습니다")
        parents.update(refs)
    if not revisions or parents - revisions:
        raise ServiceReleaseError("승인 소스의 Alembic head를 증명할 수 없습니다")
    return tree, sorted(revisions - parents)


def _lease_contract(source: Path, sha: str, path: Path) -> None:
    # 기존 shell 배포기와 동일 파일을 잠근다. 선언 차이는 Docker 생성 전에 거부한다.
    body = _git(source, "show", sha + ":scripts/deploy-prod-remote.sh")
    declarations = re.findall(r'^release_lock_path="([^"]+)"$', body, flags=re.MULTILINE)
    if declarations != [str(path)]:
        raise ServiceReleaseError("승인 소스와 catalog의 기존 project lease가 다릅니다")


def _receipt(path: Path, checksum: str) -> dict:
    if not isinstance(checksum, str) or not re.fullmatch(r"[0-9a-f]{64}", checksum):
        raise ServiceReleaseError("승인 receipt SHA256이 필요합니다")
    path = Path(path)
    release._trusted_ancestors(path.parent)
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    with os.fdopen(fd, "rb") as stream:
        before = os.fstat(stream.fileno())
        if (
            not stat.S_ISREG(before.st_mode)
            or before.st_uid != release._OWNER_UID
            or before.st_mode & 0o022
            or before.st_nlink != 1
            or before.st_size > state.MAX_STATE_BYTES
        ):
            raise ServiceReleaseError("receipt 파일 소유권·권한·크기가 안전하지 않습니다")
        raw = stream.read(state.MAX_STATE_BYTES + 1)
        after = os.fstat(stream.fileno())
    fields = (
        "st_dev",
        "st_ino",
        "st_uid",
        "st_gid",
        "st_mode",
        "st_nlink",
        "st_size",
        "st_mtime_ns",
        "st_ctime_ns",
    )
    current = path.lstat()
    if (
        any(getattr(before, k) != getattr(after, k) for k in fields)
        or (before.st_dev, before.st_ino) != (current.st_dev, current.st_ino)
        or hashlib.sha256(raw).hexdigest() != checksum
    ):
        raise ServiceReleaseError("receipt가 변경되었거나 승인 checksum과 다릅니다")
    value = json.loads(raw)
    if not isinstance(value, dict):
        raise ServiceReleaseError("receipt 객체가 필요합니다")
    return value


def _receipts(normal: dict, runtime: dict, sha: str, tree: str, heads: list[str],
              profile: profiles.CoreCandidateProfile = profiles.TRANSPORT) -> None:
    try:
        if (
            type(normal["version"]) is not int
            or normal["version"] != 1
            or normal["kind"] != profile.build_kind
            or normal["normalDockerBuild"] is not True
            or normal["mode"] != "NORMAL_BUILD_ONLY"
            or normal["actualApplyAllowed"] is not False
            or normal["deployReady"] is not False
            or normal["release_sha"] != sha
            or normal["tree"] != tree
            or normal["output"] != "docker"
            or normal["architecture"] != profile.architecture
        ):
            raise ValueError
        if (
            type(runtime["version"]) is not int
            or runtime["version"] not in ({1, 2} if profile.layer_state else {2})
            or runtime["release_sha"] != sha
            or set(runtime["images"]) != profile.runtime
            or runtime["schema_revisions"] != heads
            or not heads
            or {k: normal["images"][k] for k in profile.runtime} != runtime["images"]
        ):
            raise ValueError
        if runtime["images"]["backend"] != runtime["images"]["dagster-code-server"]:
            raise ValueError
        if (
            "migrate" in normal["images"]
            and normal["images"]["migrate"] != runtime["images"]["backend"]
        ):
            raise ValueError
        for image in runtime["images"].values():
            release._image_id(image)
        proof = runtime["state"]
        if not re.fullmatch(r"[0-9a-f]{64}", proof["source_container"]):
            raise ValueError
        if runtime["version"] == 1:
            _state_fingerprint_proof(proof)
        else:
            if set(proof) - {"source_container", "volume", "seed"}:
                raise ValueError
            persistent.validate_volume_proof(profile.state_volume, proof["volume"])
            if "seed" in proof:
                if not profile.layer_state:
                    raise ValueError
                seed = proof["seed"]
                if set(seed) != {"fingerprint", "manifest"}:
                    raise ValueError
                _state_fingerprint_proof(seed)
                if persistent.GENERATION_FILE in seed["manifest"]:
                    raise ValueError
        _instigators(runtime["instigators"], location=profile.location)
    except (KeyError, TypeError, ValueError) as exc:
        raise ServiceReleaseError(
            "normal build와 runtime receipt projection이 다릅니다"
        ) from exc


def _state_fingerprint_proof(proof: dict) -> None:
    fingerprint = proof["fingerprint"]
    state.validate_fingerprint(fingerprint)
    if state.state_manifest(fingerprint) != proof["manifest"]:
        raise ValueError


def _images(client: Any, normal: dict, runtime: dict, sha: str, tree: str, url: str,
            profile: profiles.CoreCandidateProfile = profiles.TRANSPORT) -> dict:
    if normal.get("source") != url:
        raise ServiceReleaseError("normal build canonical source가 다릅니다")
    metadata = {}
    for role, image_id in runtime["images"].items():
        metadata[role] = release._metadata(client, image_id)
        image = client.images.get(image_id).attrs
        cfg = image.get("Config") or {}
        labels = cfg.get("Labels") or {}
        build_role = "backend" if role == "dagster-code-server" else role
        artifact = normal["artifacts"][build_role]
        if (
            metadata[role]["source_sha"] != sha
            or image.get("Architecture") != profile.architecture
            or image.get("Os", image.get("OS")) != "linux"
            or artifact["imageID"] != image_id
            or artifact["loaded"] is not True
            or artifact["normalDockerBuild"] is not True
            or artifact["architecture"] != profile.architecture
            or labels.get("org.opencontainers.image.source") != url
            or labels.get(profile.label("source-tree")) != tree
            or labels.get(profile.label("build-role")) != build_role
            or labels.get(profile.label("copy-sha256")) != artifact["COPY"]["sha256"]
        ):
            raise ServiceReleaseError("core 후보의 정상 build/OCI/ID 증명이 다릅니다")
        if role == profile.public_web and cfg.get("User") != "node":
            raise ServiceReleaseError("정상 public web USER 계약이 다릅니다")
        if not isinstance(artifact["COPY"]["sha256"], str) or not re.fullmatch(
            r"[0-9a-f]{64}", artifact["COPY"]["sha256"]
        ):
            raise ServiceReleaseError("정상 COPY digest가 올바르지 않습니다")
        defaults = component._environment_values(cfg.get("Env") or [])
        if defaults.get("RELEASE_SHA") != sha:
            raise ServiceReleaseError("backend/CS 기본 release 환경이 승인 M과 다릅니다")
    return metadata


def _preserve_baked_public_inputs(client: Any, old_image: str, new_image: str, normal: dict):
    """기존 이미지의 client 기본값을 승인 기준으로 삼는다. live ENV는 별도 보존한다."""
    keys = {"NEXT_PUBLIC_API_BASE_URL", "NEXT_PUBLIC_API_PORT"}

    def defaults(image_id):
        image = client.images.get(image_id).attrs
        values = component._environment_values((image.get("Config") or {}).get("Env") or [])
        if image.get("Id") != image_id or not keys <= values.keys():
            raise ServiceReleaseError("public client 기본값 증명이 불완전합니다")
        return {key: values[key] for key in keys}

    approved = defaults(old_image)
    approved_hashes = {
        key: hashlib.sha256(value.encode()).hexdigest() for key, value in approved.items()
    }

    def unchanged():
        artifact = normal.get("artifacts", {}).get("frontend", {})
        hashes = artifact.get("publicInputHashes")
        labels = (client.images.get(new_image).attrs.get("Config") or {}).get("Labels") or {}
        # runtime override는 Next.js 빌드 때 고정된 client 입력의 승인이 아니다.
        if (
            defaults(old_image) != approved
            or defaults(new_image) != approved
            or not isinstance(hashes, dict)
            or hashes != approved_hashes
            or labels.get("io.kor-travel-transport.public-input-sha256")
            != hashlib.sha256(
                json.dumps(approved_hashes, sort_keys=True, separators=(",", ":")).encode()
            ).hexdigest()
        ):
            raise ServiceReleaseError("기존 baked public client와 후보 build 입력 증명이 다릅니다")

    unchanged()
    return unchanged


# Transport T-482b. test_transport_retry_publication에서 양쪽 센서 이름과 대상 작업을 대조한다.
_RETRY_NAME = "transport_infra_retry"
_RETRY_JOBS = frozenset({"realtime_collection_job", "rest_area_reference_collection_job", "rest_area_food_collection_job"})
_RETRY_SPLIT = frozenset(f"{_RETRY_NAME}_{job}" for job in _RETRY_JOBS)
_RETRY_MERGED = frozenset({_RETRY_NAME})


class _StaleRetryCatalog(ServiceReleaseError):
    """교체 전 센서가 모두 꺼진 채 그대로 보인다."""


@dataclass(frozen=True)
class _RetryMigration:
    removed: frozenset[str]
    added: frozenset[str]
    status: str


def _retry_migration(source: Path, sha: str, receipt: dict) -> _RetryMigration | None:
    """승인 소스에서 교체 방향을 정한다. 공용 웹서버의 옛 목록으로 발행하지 않는다."""
    sensors = {}
    for (location, _, kind, name), status in receipt.items():
        if location == LOCATION and name in _RETRY_SPLIT | _RETRY_MERGED:
            if kind != "sensor":
                raise ServiceReleaseError(f"{name}은 Transport 재시도 센서여야 합니다")
            sensors[name] = status
    if not sensors:
        return None
    if sensors.keys() not in (_RETRY_SPLIT, _RETRY_MERGED):
        raise ServiceReleaseError("Transport 재시도 센서 목록이 불완전하거나 두 버전이 함께 있습니다")

    module = ast.parse(_git(source, "show", sha + ":backend/app/dagster/definitions.py"))
    factories = {"infrastructure_retry_sensor": _RETRY_SPLIT, "infrastructure_retry_sensor_for_jobs": _RETRY_MERGED}
    calls = [
        (factories[node.func.id], node.keywords)
        for node in ast.walk(module)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in factories
    ]
    if len(calls) != 1:
        raise ServiceReleaseError("승인 소스의 Transport 재시도 센서 선언을 확인할 수 없습니다")
    after, keywords = calls[0]
    if sensors.keys() == after:
        return None
    if len(set(sensors.values())) != 1:
        raise ServiceReleaseError("Transport 재시도 센서의 정지 전 상태가 섞여 있어 하나로 합칠 수 없습니다")
    # 새 이름은 start 직후부터 실행될 수 있다. 되돌릴 때도 사라진 센서의 저장 상태에 의존하지 않는다.
    if not any(kw.arg == "default_status" and ast.unparse(kw.value) == "DefaultSensorStatus.STOPPED"
               for kw in keywords):
        raise ServiceReleaseError("Transport 재시도 센서 교체에는 기본 상태가 STOPPED인 후보가 필요합니다")
    return _RetryMigration(frozenset(sensors), after, next(iter(sensors.values())))


def _check_retry_targets(repo: dict, retry: _RetryMigration, post: bool) -> None:
    names = retry.added if post else retry.removed
    for item in repo["sensors"]:
        name = item["name"]
        if name not in names:
            continue
        if post and item.get("defaultStatus") != "STOPPED":
            raise ServiceReleaseError(f"{name} 재시도 센서의 기본 상태가 STOPPED가 아닙니다")
        jobs = _RETRY_JOBS if name == _RETRY_NAME else {name.removeprefix(_RETRY_NAME + "_")}
        targets = [target.get("pipelineName") for target in item.get("targets") or []]
        if len(targets) != len(jobs) or set(targets) != jobs:
            raise ServiceReleaseError(f"{name} 재시도 센서의 대상 작업이 다릅니다")


# Forest #36 전용. 작업마다 일정은 정지로, 재시도 센서는 켜진 채 생긴다. 센서는 그 작업이 실패해야만 실행을 만든다.
_FOREST_JOBS = (
    "arboretum_collection_job", "forest_welfare_collection_job", "visitor_center_collection_job", "shelter_collection_job",
    "campground_collection_job", "restroom_collection_job", "geosite_collection_job", "park_trail_collection_job",
    "protected_area_collection_job", "mountain_trail_collection_job", "dulle_trail_collection_job",
    "landslide_forecast_collection_job",
)
_FOREST_ADDED = {
    **{("schedule", f"{job}_schedule"): "STOPPED" for job in _FOREST_JOBS},
    **{("sensor", f"forest_infra_retry_{job}"): "RUNNING" for job in _FOREST_JOBS},
}
# Forest #73 전용. 이미 배포한 위 묶음에 이어 붙이면 묶음 전체를 거절하므로 따로 둔다. 재시도 센서는 생기지 않는다.
_FOREST_SUPPLEMENTS = {
    ("schedule", f"{slug}_collection_job_schedule"): "STOPPED"
    for slug in (
        "trail_control", "visit_course", "trail_section", "camp_shelter", "visitor_office", "park_overview",
        "reservation_unit", "scenic_resource", "viewpoint", "recreation_detail", "arboretum_detail",
        "healing_forest", "barrier_free_trail", "garden", "kid_forest", "renowned_forest", "ecotour_place",
        "top_mountain", "trail_grade", "mountain_info", "dulle_section", "trail_facility", "mountain_peak",
    )
}
# Weather #448 전용이다.
_WEATHER_LOCATION = "kortravelweather_dagster.definitions"
_WEATHER_WILDFIRE = {("schedule", "twice_daily_krforest_wildfire"): "STOPPED"}


def _added_groups(location: str) -> list[dict[tuple[str, str], str]]:
    """교체로 새로 생겨도 되는 일정·센서와 그 상태. 묶음은 전부 없거나 전부 적힌 상태로 생겨야 한다."""
    if location == LOCATION:
        return [{("schedule", name): "STOPPED" for name in names} for names in _ADDED_SCHEDULES]
    return {
        profiles.FOREST.location: [_FOREST_ADDED, _FOREST_SUPPLEMENTS],
        _WEATHER_LOCATION: [_WEATHER_WILDFIRE],
    }.get(location, [])


# 새 버전이 코드에서 지워 교체로 사라져도 되는 일정·센서. 앱의 위치마다 (종류, 정확한 이름)을 적는다.
# weather #426이 지운다. 되돌릴 버전도 필요 없어지면 뺀다.
# geo·PinVi 교체는 이 목록을 보지 않는다. 이름만 더해서는 받지 않고 `_quiet`에 `transport_post`도 넘겨야 한다.
_RETIRED = {
    _WEATHER_LOCATION: frozenset({("schedule", "weather_export_prebuild")}),
}


def _settle_retired(expected: dict, observed: dict, receipt: dict, location: str) -> frozenset[str]:
    """지우기로 한 일정의 차이를 ``expected``에 반영하고 그 이름을 반환한다.

    사라지는 것은 운영자가 멈추기 전부터 꺼져 있던 것만, 되돌린 이미지에서 다시 나타나는 것은 꺼진 것만 받는다.
    반영하지 않은 차이는 호출자가 거절한다.
    """
    repositories = {key[1] for key in expected if key[0] == location}
    settled = set()
    for kind, name in _RETIRED.get(location, ()):
        for repository in repositories:
            key = (location, repository, kind, name)
            if key in expected and key not in observed and receipt[key] == "STOPPED":
                del expected[key]
                settled.add(name)
            elif key not in expected and observed.get(key) == "STOPPED":
                expected[key] = "STOPPED"
                settled.add(name)
            elif key not in expected and key in observed:
                raise ServiceReleaseError(f"지우기로 한 {name}이 켜진 채 되살아났습니다. 이 일정을 멈추세요")
    return frozenset(settled)


def _instigators(rows: list[dict], *, location: str = LOCATION) -> dict:
    if not isinstance(rows, list):
        raise ServiceReleaseError("instigator catalog가 필요합니다")
    result = {}
    for row in rows:
        key = (row["location"], row["repository"], row["kind"], row["name"])
        if (
            any(not isinstance(v, str) or not v for v in key)
            or key in result
            or key[2] not in {"schedule", "sensor"}
            or row["status"] not in {"RUNNING", "STOPPED"}
        ):
            raise ServiceReleaseError("instigator catalog가 올바르지 않습니다")
        result[key] = row["status"]
    if len({k[1] for k in result if k[0] == location}) != 1:
        raise ServiceReleaseError(f"{location} repository가 없거나 모호합니다")
    return result


def _graphql(query: str, records: list[dict], config: dict) -> dict:
    names = [
        v["compose_service"]
        for v in config["containers"].values()
        if v.get("role") == "dagster-shared-webserver"
    ]
    rows = [
        r
        for r in records
        if r.get("Config", {}).get("Labels", {}).get("com.docker.compose.service") in names
    ]
    if len(names) != 1 or len(rows) != 1:
        raise ServiceReleaseError("등록 공용 webserver를 하나로 확인할 수 없습니다")
    host, port = listen_address({"command": rows[0]["Config"]["Cmd"]})
    if host not in {"127.0.0.1", "localhost"}:
        raise ServiceReleaseError("공용 GraphQL의 loopback 주소가 필요합니다")
    req = urllib.request.Request(
        f"http://127.0.0.1:{port}/graphql",
        data=json.dumps({"query": query}).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=20) as response:
        raw = response.read(4 * 1024 * 1024 + 1)
    if len(raw) > 4 * 1024 * 1024:
        raise ServiceReleaseError("공용 GraphQL 응답 상한을 넘었습니다")
    try:
        payload = json.loads(raw)
    except ValueError:
        raise ServiceReleaseError("공용 GraphQL 조회가 실패했습니다") from None
    if not isinstance(payload, dict) or payload.get("errors") or not isinstance(payload.get("data"), dict):
        raise ServiceReleaseError("공용 GraphQL 조회가 실패했습니다")
    return payload["data"]


def _docker_args(docker_host: str | None) -> list[str]:
    return ["docker", "--host", docker_host] if docker_host is not None else ["docker"]


class _ProbeInconclusive(ServiceReleaseError):
    """컨테이너가 답하지 못한 것이 아니라 Manager가 답을 끝까지 읽지 못했다."""


class _ActiveWork(ServiceReleaseError):
    """대상 위치에서 돌고 있는 작업을 실제로 보았다."""


def _probe(
    cid: str, script: str, lease_fd: int, *, timeout: int = 60, docker_host: str | None = None
) -> Any:
    completed, interrupted = frozen._run_mutation(
        [*_docker_args(docker_host), "exec", cid, "python", "-I", "-c", script],
        additional_fds=(lease_fd,),
        capture_output=True,
        text=True,
        check=False,
        timeout=timeout,
        env=frozen._environment(),
    )
    if interrupted or len(completed.stdout) > state.MAX_STATE_BYTES:
        raise _ProbeInconclusive("컨테이너 읽기 전용 probe를 끝내지 못했습니다")
    if completed.returncode:
        raise ServiceReleaseError("컨테이너 읽기 전용 probe가 실패했습니다")
    return json.loads(completed.stdout)


def _catalog(records: list[dict], config: dict, *, retry_targets: bool = False) -> tuple[list[dict], list[dict]]:
    """공용 webserver가 지금 읽는 저장소 목록과 일정·센서의 상태."""
    targets = " defaultStatus targets{pipelineName}" if retry_targets else ""
    repos = _graphql(
        "{repositoriesOrError{__typename ... on RepositoryConnection{nodes{name location{name} schedules{name scheduleState{status}} sensors{name sensorState{status}"
        + targets + "}}}}}",
        records,
        config,
    )["repositoriesOrError"]
    if repos["__typename"] != "RepositoryConnection":
        raise ServiceReleaseError("instigator catalog 조회가 실패했습니다")
    rows: list[dict] = []
    for repo in repos["nodes"]:
        for kind in ("schedule", "sensor"):
            rows.extend(
                {
                    "location": repo["location"]["name"],
                    "repository": repo["name"],
                    "kind": kind,
                    "name": item["name"],
                    "status": item[kind + "State"]["status"],
                }
                for item in repo[kind + "s"]
            )
    return repos["nodes"], rows


def _difference(expected: dict, observed: dict, location: str) -> str:
    """거절 문구에 넣을 이름. 다른 위치의 것은 위치도 함께 적는다."""
    groups = (("없어짐", expected.keys() - observed.keys()), ("생김", observed.keys() - expected.keys()),
              ("상태 다름", {key for key in expected.keys() & observed.keys() if expected[key] != observed[key]}))
    return "; ".join(
        f"{title}: " + ", ".join(sorted(key[3] if key[0] == location else f"{key[0]}/{key[3]}" for key in keys))
        for title, keys in groups if keys)


def _quiet(runtime: dict, cid: str, records: list[dict], config: dict, lease_fd: int, *,
           location: str = LOCATION, docker_host: str | None = None,
           transport_post: bool = False, retry: _RetryMigration | None = None) -> frozenset[str]:
    """모든 정지 검사를 통과한 뒤 교체로 추가되거나 사라진 일정과 센서의 이름을 반환한다."""
    repositories, rows = _catalog(records, config, retry_targets=retry is not None)
    if len([r for r in repositories if r["location"]["name"] == location]) != 1:
        raise ServiceReleaseError(f"{location} repository가 없거나 모호합니다")
    receipt = _instigators(runtime["instigators"], location=location)
    expected = {k: "STOPPED" if k[0] == location else v for k, v in receipt.items()}
    observed = _instigators(rows, location=location)
    changed: frozenset[str] = frozenset()
    stale = retry is not None and transport_post and observed == expected
    if retry is not None:
        if location != LOCATION:
            raise ServiceReleaseError("다른 위치에서는 Transport 재시도 센서를 교체할 수 없습니다")
        repo = next(r for r in repositories if r["location"]["name"] == location)
        _check_retry_targets(repo, retry, post=transport_post and not stale)
        if transport_post and not stale:
            # 이 교체와 다른 일정 추가를 한 번에 허용하지 않는다.
            repository = next(k[1] for k in expected if k[0] == location)
            for name in retry.removed:
                del expected[location, repository, "sensor", name]
            for name in retry.added:
                expected[location, repository, "sensor", name] = "STOPPED"
            changed = retry.removed | retry.added
    elif observed != expected and transport_post:
        # 원본 증빙은 보존한다. 이미 일부가 있거나, 지우기로 적지 않은 것이 사라지면 거부한다.
        repository = next(k[1] for k in expected if k[0] == location)
        for group in _added_groups(location):
            additions = {(location, repository, *key): status for key, status in group.items()}
            if additions.keys().isdisjoint(expected) and additions.keys() <= observed.keys():
                expected.update(additions)
                changed |= {name for _, name in group}
        changed |= _settle_retired(expected, observed, receipt, location)
    if observed != expected:
        raise ServiceReleaseError(f"{location}이 pause되지 않았거나 다른 instigator가 변경되었습니다"
                                  f"({_difference(expected, observed, location)})")
    _no_active_run(records, config, location)
    probe_options = {} if docker_host is None else {"docker_host": docker_host}
    _no_worker(cid, lease_fd, location, **probe_options)
    if stale:
        raise _StaleRetryCatalog("공용 Dagster에 교체 전 Transport 재시도 센서만 보입니다")
    return changed


def _no_worker(cid: str, lease_fd: int, location: str, **probe_options: Any) -> None:
    if _probe(cid, _WORKER_PROBE, lease_fd, **probe_options) != []:
        raise _ActiveWork(f"{location} worker가 실행 중입니다")


def _active_statuses(records: list[dict], config: dict) -> tuple[str, ...]:
    version = app_versions.parse_version(_graphql("{version}", records, config).get("version"))
    if version is None:
        raise ServiceReleaseError("공용 Dagster 버전을 확인할 수 없습니다")
    return (*_ACTIVE, "SUSPENDED") if version >= _SUSPENDED_SINCE else _ACTIVE


def _no_active_run(records: list[dict], config: dict, location: str) -> None:
    try:
        from ._common.dagster_deploy_runs import IncompleteActiveRuns, assess_active_runs
    except (ImportError, OSError):
        raise ServiceReleaseError("Common 활성 실행 판정 파일 검증이 실패했습니다") from None

    runs = _graphql(
        "{runsOrError(filter:{statuses:["
        + ",".join(_active_statuses(records, config))
        + "]},limit:1000){__typename ... on Runs{results{runId repositoryOrigin{repositoryLocationName} tags{key value}}}}}",
        records,
        config,
    ).get("runsOrError")
    try:
        verdicts = assess_active_runs(runs, location=location, limit=1000)
    except IncompleteActiveRuns:
        raise ServiceReleaseError("active run 관측이 불완전합니다") from None
    if "target" in verdicts:
        raise _ActiveWork("대상 위치의 active run이 있습니다")
    if any(verdict != "other" for verdict in verdicts):
        raise ServiceReleaseError("어느 위치의 것인지 불명확한 active run이 있습니다")


def _no_running_instigator(records: list[dict], config: dict, location: str) -> None:
    """켜진 일정이 없는지만 본다. 정의를 읽지 못해 목록이 빈 것은 켜진 것이 아니다."""
    if any(row["location"] == location and row["status"] != "STOPPED" for row in _catalog(records, config)[1]):
        raise ServiceReleaseError(f"{location}의 일정이나 센서가 켜져 있어 곧 작업을 시작할 수 있습니다")


def code_server_hold(record: dict, records: list[dict], observe: Callable[[], list[dict]],
                     config: dict, lease_fd: int, *, location: str) -> tuple[str, str] | None:
    """되돌릴 때 새 코드 서버를 바꾸면 안 되는 까닭과 설명. 바꿔도 되면 None이다.

    까닭은 ``work``(작업을 보았다)나 ``unverified``(작업이 없다고 볼 수 없다)다. 일정 목록이 전과 같은지는 보지 않는다.
    고장 난 이미지는 정의를 읽지 못해 목록이 비는 일이 흔하다. 켜진 일정이 보이면 바꾸는 사이에 작업을 시작할 수 있어 남긴다.
    """
    def latest(found: list[dict]) -> dict | None:
        return next((row for row in found if row["Id"] == record["Id"]), None)

    def dead(row: dict | None) -> bool:
        # 컨테이너와 함께 작업도 죽었다. 대기 중인 실행은 시작 전이므로 되돌린 이미지에서 이어진다.
        return row is None or row["State"].get("Running") is not True or release.restarting(row["State"])

    try:
        if release.restarting(record["State"]):
            # 전체 목록을 읽는 사이에 다시 떴을 수 있다. 바꾸기 직전에 한 번 더 본다.
            records = observe()
            if dead(latest(records)):
                return None
        elif dead(record):
            return None
        _no_running_instigator(records, config, location)
        _no_active_run(records, config, location)
        try:
            _no_worker(record["Id"], lease_fd, location)
        except (_ActiveWork, _ProbeInconclusive):
            raise
        except ServiceReleaseError:
            # 죽기를 되풀이하는 컨테이너는 답하지 못한다. 묻는 사이에 죽었을 수도 있어 다시 조회한다.
            row = latest(observe())
            if not dead(row) and not row.get("RestartCount"):
                raise
        return None
    except _ActiveWork as exc:
        return "work", str(exc)
    except ServiceReleaseError as exc:
        return "unverified", str(exc)
    except Exception as exc:
        # Dagster나 Docker가 답하지 않으면 작업이 없다고 볼 수 없다. API는 되돌릴 수 있게 예외로 끝내지 않는다.
        return "unverified", f"작업이 있는지 확인하지 못했습니다({type(exc).__name__})"


def redacted(text: str, secrets: list[tuple[str, str | None]]) -> str:
    """결과에 남길 설명에서 비밀값을 가린다. 설명을 만들지 못해도 되돌리기를 막지 않는다."""
    try:
        return frozen._detail(text, secrets)
    except Exception as exc:
        return f"설명을 만들지 못했습니다({type(exc).__name__})"


def failure_message(exc: BaseException, secrets: list[tuple[str, str | None]]) -> str:
    """배포 결과에 남길 실패 설명. 직접 쓴 문구만 비밀값을 가려 남긴다."""
    if isinstance(exc, ServiceReleaseError):
        return redacted(str(exc), secrets)
    return f"예상하지 못한 오류로 멈췄습니다({type(exc).__name__})"


def _fingerprint(cid: str, lease_fd: int, *, docker_host: str | None = None) -> dict:
    script = (
        "import json\nfrom pathlib import Path\n"
        + inspect.getsource(state.scan_state)
        + "\nprint(json.dumps(scan_state(Path('/opt/dagster/state')), separators=(',', ':')))"
    )
    # 첫 영속 seed는 운영의 기존 상태 트리 전체를 한 번 더 읽는다.
    # 정기 영속 교체에는 이 probe가 호출되지 않는다.
    if docker_host is not None:
        return _probe(cid, script, lease_fd, timeout=900, docker_host=docker_host)
    return _probe(cid, script, lease_fd, timeout=180)


def _selected(records: list[dict], project: str, runtime: frozenset[str] | set[str]) -> dict:
    result = {}
    for name in runtime:
        rows = [r for r in records if candidate._selected(r, project, name)]
        if len(rows) != 1:
            raise ServiceReleaseError("선택 runtime singleton이 필요합니다")
        result[name] = rows[0]
    return result


def _others(records: list[dict], project: str, runtime: frozenset[str] | set[str]) -> dict:
    return candidate._nonselected(
        [r for r in records if not any(candidate._selected(r, project, n) for n in runtime)],
        project,
        "",
    )


def _mounts(record: dict) -> list:
    mounts = record.get("Mounts")
    if not isinstance(mounts, list):
        raise ServiceReleaseError("선택 runtime Mounts를 읽을 수 없습니다")
    return sorted(mounts, key=lambda row: json.dumps(row, sort_keys=True))


def _mount_admission(
    definition: dict, resolved: dict, record: dict, image: dict, project: str,
    *, state_path: str | None = state.STATE_PATH,
) -> None:
    actual = _mounts(record)
    expected = []
    for volume in definition.get("volumes", []):
        if not isinstance(volume, dict) or volume.get("type") not in {"bind", "volume"}:
            raise ServiceReleaseError("선택 mount 선언이 올바르지 않습니다")
        source, target = volume["source"], volume["target"]
        if volume["type"] == "volume":
            declared = resolved.get("volumes", {}).get(source, {})
            source = declared.get("name", project + "_" + source)
        expected.append(
            (
                volume["type"],
                source,
                target,
                not volume.get("read_only", False),
                (volume.get("bind") or {}).get("propagation", "rprivate")
                if volume["type"] == "bind"
                else "",
            )
        )
    observed = [
        (
            v["Type"],
            v.get("Name") if v["Type"] == "volume" else v["Source"],
            v["Destination"],
            v["RW"],
            v.get("Propagation", ""),
        )
        for v in actual
    ]
    if sorted(expected) != sorted(observed):
        raise ServiceReleaseError("등록 Compose mount와 실제 mount graph가 다릅니다")
    declared_image = set((image.get("Config") or {}).get("Volumes") or {})
    if declared_image - {v["Destination"] for v in actual}:
        raise ServiceReleaseError("후보 이미지가 새 anonymous volume을 선언합니다")
    for mount in actual:
        dest = mount["Destination"]
        if (
            state_path is not None and (dest == state_path
            or state_path.startswith(dest.rstrip("/") + "/")
            or dest.startswith(state_path + "/"))
        ):
            raise ServiceReleaseError("고정 state 경로는 writable layer여야 합니다")


def _bind_files(record: dict) -> set[Path]:
    """컨테이너가 bind로 받는 파일. 확인할 수 없는 경로를 보호 목록에서 조용히 빼지 않는다."""
    try:
        return {Path(m["Source"]) for m in record["Mounts"]
                if m["Type"] == "bind" and path_is_file(m["Source"])}
    except OSError as exc:
        raise ServiceReleaseError("보호할 bind 파일을 확인할 수 없습니다") from exc


def _protected(paths: set[Path]) -> dict:
    result = {}
    for p in paths:
        if not p.exists() or not p.is_file():
            raise ServiceReleaseError("보호할 운영 입력 파일이 없습니다")
        real = p.resolve(strict=True)
        before = real.stat()
        # 상태 목록을 담은 receipt도 보호 대상이라 receipt와 같은 상한을 쓴다.
        if before.st_size > state.MAX_STATE_BYTES:
            raise ServiceReleaseError("보호 입력 파일이 너무 큽니다")
        raw = real.read_bytes()
        after = real.stat()
        if any(
            getattr(before, k) != getattr(after, k)
            for k in (
                "st_dev",
                "st_ino",
                "st_mode",
                "st_uid",
                "st_gid",
                "st_nlink",
                "st_size",
                "st_mtime_ns",
                "st_ctime_ns",
            )
        ):
            raise ServiceReleaseError("운영 입력을 읽는 동안 변경되었습니다")
        result[str(p)] = (
            str(real),
            before.st_dev,
            before.st_ino,
            before.st_mode,
            before.st_uid,
            before.st_gid,
            before.st_size,
            before.st_mtime_ns,
            before.st_ctime_ns,
            hashlib.sha256(raw).hexdigest(),
        )
    return result


def _state_child(
    operation: str, cid: str, image_id: str, stage: Path, fingerprint: dict, lease_fd: int
) -> None:
    completed, interrupted = frozen._run_mutation(
        [sys.executable, "-I", "-m", "kor_travel_docker_manager.services.transport_core_state"],
        additional_fds=(lease_fd,),
        env=frozen._environment(),
        capture_output=True,
        text=True,
        check=False,
        input=json.dumps(
            {
                "operation": operation,
                "cid": cid,
                "image_id": image_id,
                "stage": str(stage),
                "fingerprint": fingerprint,
                "lease_fd": lease_fd,
            }
        ),
    )
    if (
        completed.returncode
        or interrupted
        or json.loads(completed.stdout).get("success") is not True
    ):
        raise ServiceReleaseError("state 인계 자식이 실패하거나 중단되었습니다")


def apply_transport_core_candidate(
    service: str,
    *,
    source_clone: Path,
    source_sha: str,
    receipt_path: Path,
    receipt_sha256: str,
    build_receipt_path: Path,
    build_receipt_sha256: str,
    root: Path,
    config: dict | None = None,
    execute: bool = False,
    client_factory: Any = None,
    metrics_approval_fd: int | None = None,
) -> dict:
    """`core_candidate_profile`에 등록한 앱의 공개 SDK. 원문 입력·오류의 secret 값을 반환하지 않는다."""
    try:
        return _apply_transport_core_candidate(
            service,
            source_clone=Path(source_clone),
            source_sha=source_sha,
            receipt_path=Path(receipt_path),
            receipt_sha256=receipt_sha256,
            build_receipt_path=Path(build_receipt_path),
            build_receipt_sha256=build_receipt_sha256,
            root=Path(root),
            config=config,
            execute=execute,
            client_factory=client_factory,
            metrics_approval=metrics.read_approval(metrics_approval_fd)
            if metrics_approval_fd is not None else None,
        )
    except Exception as exc:
        if metrics_approval_fd is not None:
            raise ServiceReleaseError("Transport 계측 승인 또는 core 검증에 실패했습니다") from None
        if isinstance(exc, ServiceReleaseError):
            raise
        if isinstance(exc, (OSError, ValueError, KeyError, TypeError, SyntaxError, subprocess.TimeoutExpired)):
            raise ServiceReleaseError(
                "core source/receipt/lease 입력을 안전하게 검증할 수 없습니다"
            ) from exc
        raise


def _apply_transport_core_candidate(
    service: str,
    *,
    source_clone: Path,
    source_sha: str,
    receipt_path: Path,
    receipt_sha256: str,
    build_receipt_path: Path,
    build_receipt_sha256: str,
    root: Path,
    config: dict | None = None,
    execute: bool = False,
    client_factory: Any = None,
    metrics_approval: bytes | None = None,
) -> dict:
    """승인한 core runtime만 적용한다. dry-run은 Docker/파일을 쓰지 않는다."""
    profile = profiles.PROFILES.get(service) if isinstance(service, str) else None
    if (
        profile is None
        or type(execute) is not bool
        or not isinstance(source_sha, str)
        or not re.fullmatch(r"[0-9a-f]{40}", source_sha)
    ):
        raise ServiceReleaseError("등록한 Transport 골격 core와 승인 merged SHA가 필요합니다")
    if metrics_approval is not None and not profile.metrics_admission:
        raise ServiceReleaseError(f"{profile.title}에는 최초 계측 전환 승인을 쓰지 않습니다")
    if os.geteuid() != 0:
        raise ServiceReleaseError(f"{profile.title} core 후보는 root로 실행해야 합니다")
    release._root(root)
    config = load_targets_config() if config is None else config
    group, lease_path = transport_core_candidate_for_target(service, config)
    declaration = entry._declaration(service, config)["groups"][group]
    if set(declaration["runtime_services"]) != profile.runtime or declaration["oneshot_services"] != [
        "migrate"
    ]:
        raise ServiceReleaseError(f"{profile.title} core runtime/one-shot catalog가 다릅니다")
    url = config["targets"][service]["ui_candidate"]["source_url"]
    with manager_mutation_lock(), state.project_lease(lease_path) as lease_fd:
        state.check_lease(lease_fd, lease_path)
        tree, heads = _source(source_clone, source_sha, url, service=service)
        _lease_contract(source_clone, source_sha, lease_path)
        normal = _receipt(build_receipt_path, build_receipt_sha256)
        runtime = _receipt(receipt_path, receipt_sha256)
        _receipts(normal, runtime, source_sha, tree, heads, profile)
        if metrics_approval is not None:
            metrics.require(runtime["version"] == 2 and "seed" not in runtime["state"])
        plan, manifests = entry._compose_plan(service, group, root=root, config=config)
        if client_factory is not None:
            client = client_factory()
        elif runtime["version"] == 2:
            try:
                client = docker.DockerClient(base_url=persistent.LOCAL_DOCKER_HOST, timeout=10)
            except docker.errors.DockerException:
                raise ServiceReleaseError(f"{profile.title} state 검증에 필요한 로컬 Docker에 연결할 수 없습니다") from None
        else:
            client = docker.from_env(timeout=10)
        try:
            return _apply(
                plan,
                manifests,
                normal,
                runtime,
                source_sha,
                tree,
                url,
                source_clone,
                receipt_path,
                receipt_sha256,
                build_receipt_path,
                build_receipt_sha256,
                root,
                config,
                lease_fd,
                lease_path,
                client,
                execute,
                metrics_approval,
            )
        finally:
            client.close()


def _apply(
    plan,
    manifests,
    normal,
    runtime,
    sha,
    tree,
    url,
    source,
    receipt_path,
    receipt_hash,
    build_path,
    build_hash,
    root,
    config,
    lease_fd,
    lease_path,
    client,
    execute,
    metrics_approval=None,
):
    service = plan["service"]
    profile = profiles.PROFILES[service]
    retry = _retry_migration(source, sha, _instigators(runtime["instigators"])) if service == "transport" else None
    selection = profile.runtime
    own = manifests[service]
    group = own["groups"][plan["group"]]
    project, cwd = group["project"], group["working_dir"]
    metadata = _images(client, normal, runtime, sha, tree, url, profile)
    if any(v.get("result") != "healthy" for v in frozen._verify(manifests, client).values()):
        raise ServiceReleaseError("기존 모든 current runtime이 healthy여야 합니다")
    records = candidate._inventory(client)
    selected = _selected(records, project, selection)
    if selected["dagster-code-server"]["Id"] != runtime["state"]["source_container"]:
        raise ServiceReleaseError("receipt source CS identity가 현재와 다릅니다")
    public_inputs_unchanged = None
    if profile.public_web is not None:
        public_inputs_unchanged = _preserve_baked_public_inputs(
            client, selected[profile.public_web]["Image"], runtime["images"][profile.public_web], normal
        )
    proof = runtime["state"]
    volume = proof["volume"] if runtime["version"] == 2 else None
    seed = proof.get("seed") if volume is not None else None
    docker_host = persistent.LOCAL_DOCKER_HOST if volume is not None else None
    old_ids = {
        k: (v["Id"], v["Image"], v["State"]["StartedAt"], v.get("RestartCount"))
        for k, v in selected.items()
    }
    others = _others(records, project, selection)
    pins = _paired_pin_baseline(config, records)

    def capture():
        return _capture_compose_environment_snapshot(
            environment_override=None,
            env_path=Path(group["env_file"]),
            compose_path=Path(group["config_files"][0]),
            override_path=Path(cwd) / "docker-compose.override.yml",
            include_process_environment=False,
            interpolate_env_file=False,
        )

    metrics_gate = None
    if metrics_approval is not None:
        addr, inputs_unchanged = metrics.authority(
            config, group, plan["overlays"], _protected, metrics_approval,
            sha=sha, root=root, receipt_path=receipt_path, receipt_hash=receipt_hash,
            build_path=build_path, build_hash=build_hash, backend=selected["backend"],
        )
        env_snapshot = capture()
        inputs_unchanged(env_snapshot)
    secrets = frozen._secrets(manifests)
    environments, bindings = {}, []
    for role in sorted(selection):
        oldenv = component._environment_values(selected[role]["Config"].get("Env"))
        if role != profile.public_web and oldenv.get("RUN_DB_MIGRATIONS") != "false":
            raise ServiceReleaseError(
                "backend/CS migration은 기존 환경에서 명시적 false여야 합니다"
            )
        bind, unchanged, values = component._preserve_environment(
            client,
            project,
            role,
            runtime["images"][role],
            release_env=config["targets"][service]["core_candidate"]["release_env"],
            source_sha=sha,
        )
        secrets.extend(values)
        if role == "backend" and metrics_approval is not None:
            metrics_gate = metrics.Admission(
                project=project, volume=volume, seed=seed, initial=selected[role],
                image=runtime["images"][role], sha=sha, normal=(bind, unchanged, values),
                snapshot=env_snapshot, addr=addr,
            )
            secrets.extend(metrics_gate.change.items())
            bindings.append(metrics_gate.bind)
        else:
            bindings.append(bind)
            environments[role] = unchanged
    rendered = candidate._render(
        [*_docker_args(docker_host), *plan["argv"][1:], "config", "--format", "json"],
        cwd=cwd,
        env=frozen._environment(),
        text=True,
        capture_output=True,
        check=False,
        timeout=30,
    )
    if metrics_gate is not None:
        inputs_unchanged(env_snapshot)
        _revalidate_compose_environment_snapshot(env_snapshot)
    if rendered.returncode:
        raise ServiceReleaseError("등록 core Compose config를 읽을 수 없습니다")
    materialized = json.loads(rendered.stdout)
    secrets.extend(frozen._resolved_secrets(materialized))
    for manifest in manifests.values():
        for name, image in manifest["images"].items():
            if (
                client.images.get(materialized["services"][name]["image"]).attrs["Id"]
                != image["id"]
            ):
                raise ServiceReleaseError("rendered current image identity가 다릅니다")
            materialized["services"][name]["image"] = image["id"]
    persistent_mount = (
        persistent.volume_declaration(profile.state_volume, materialized, project, volume["mountpoint"])
        if volume is not None
        else None
    )
    for role in selection:
        definition = materialized["services"][role]
        protecting_volume = persistent_mount is not None and role == "dagster-code-server"
        if protecting_volume and seed is not None:
            definition = {
                **definition,
                "volumes": [mount for mount in definition["volumes"] if mount is not persistent_mount],
            }
        _mount_admission(
            definition, materialized, selected[role],
            client.images.get(runtime["images"][role]).attrs, project,
            state_path=None if protecting_volume and seed is None else state.STATE_PATH,
        )
        materialized["services"][role]["image"] = runtime["images"][role]
    materialized["services"]["migrate"]["image"] = runtime["images"]["backend"]
    for bind in bindings:
        bind(materialized)
    wait = _compose_wait_timeout_seconds({k: materialized["services"][k] for k in selection})
    # start에도 의존 one-shot이 들어올 수 없게 실행 문서는 선택 runtime으로 한정한다.
    materialized["services"] = {k: materialized["services"][k] for k in sorted(selection)}
    for definition in materialized["services"].values():
        definition.pop("depends_on", None)
        definition.pop("build", None)
        if any(definition.get(k) for k in ("links", "volumes_from", "extends")):
            raise ServiceReleaseError("선택 runtime 밖의 실행 참조를 허용하지 않습니다")
    for resource in ("volumes", "networks", "configs", "secrets"):
        used = set()
        for definition in materialized["services"].values():
            references = definition.get(resource, [])
            if resource == "networks":
                used.update(references)
            else:
                used.update(
                    row["source"] if isinstance(row, dict) else row
                    for row in references
                    if resource != "volumes"
                    or isinstance(row, dict)
                    and row.get("type") == "volume"
                )
        if resource in materialized:
            materialized[resource] = {
                key: value for key, value in materialized[resource].items() if key in used
            }
    protected = {Path(get_env_path()), Path(group["env_file"]), receipt_path, build_path}
    for manifest in manifests.values():
        for spec in manifest["groups"].values():
            protected.update(map(Path, spec["config_files"]))
            if spec["env_file"]:
                protected.add(Path(spec["env_file"]))
    for record in selected.values():
        protected.update(_bind_files(record))
    files = _protected(protected)
    if metrics_approval is None:
        env_snapshot = capture()
    candidate_manifest = deepcopy(own)
    candidate_manifest["images"].update(metadata)
    candidate_manifest["images"]["migrate"] = metadata["backend"]
    candidate_manifest["groups"][plan["group"]]["oneshot_images"]["migrate"] = runtime["images"]["backend"]
    old_cs = selected["dagster-code-server"]["Id"]
    result = {
        "service": service,
        "group": plan["group"],
        "source_sha": sha,
        "images": runtime["images"],
        "success": False,
        "result": "failed",
    }

    volume_inode = None

    def verify_volume(records, cs, *, running=False):
        nonlocal volume_inode
        observed = persistent.verify_volume(profile.state_volume, client, volume, records, cs)
        if volume_inode is None:
            volume_inode = observed
        if observed != volume_inode or (
            running
            and _probe(cs["Id"], profile.state_volume.filesystem_probe(), lease_fd, docker_host=docker_host)
            != observed
        ):
            raise ServiceReleaseError(f"{profile.title} state volume과 CS filesystem identity가 다릅니다")

    projection = _escape_materialized_compose_environment_values(materialized)
    if metrics_gate is not None:
        metrics_gate.verify_projection(projection)
        result["metrics_policy"] = metrics.POLICY
    frozen_input = json.dumps(projection, ensure_ascii=False)

    def common(*, after_create=False):
        if public_inputs_unchanged is not None:
            public_inputs_unchanged()
        state.check_lease(lease_fd, lease_path)
        candidate._unchanged_pointers(manifests, root)
        # 이 경계 안에서만 공유한다. 다음 호출은 전체 Docker 관측을 다시 읽는다.
        records = candidate._inventory(client)
        if (
            _protected(protected) != files
            or _paired_pin_baseline(config, records) != pins
        ):
            raise ServiceReleaseError("보호 파일 또는 pin이 변경되었습니다")
        _revalidate_compose_environment_snapshot(env_snapshot)
        if _others(records, project, selection) != others:
            raise ServiceReleaseError("비선택 runtime identity 또는 설정이 변경되었습니다")
        if metrics_gate is not None:
            inputs_unchanged(env_snapshot)
            metrics_gate.check(records, after_create=after_create)
        for check in environments.values():
            check(records)
        return records

    def admission():
        common()
        _lease_contract(source, sha, lease_path)
        if _source(source, sha, url, service=service) != (tree, runtime["schema_revisions"]):
            raise ServiceReleaseError("승인 source가 변경되었습니다")
        _receipts(
            _receipt(build_path, build_hash),
            _receipt(receipt_path, receipt_hash),
            sha,
            tree,
            runtime["schema_revisions"],
            profile,
        )
        records = candidate._inventory(client)
        current = _selected(records, project, selection)
        identities = {
            k: (v["Id"], v["Image"], v["State"]["StartedAt"], v.get("RestartCount"))
            for k, v in current.items()
        }
        if identities != old_ids:
            raise ServiceReleaseError("교체 전 선택 runtime identity가 변경되었습니다")
        _quiet(runtime, old_cs, candidate._inventory(client), config, lease_fd,
               location=profile.location, docker_host=docker_host, retry=retry)
        if _probe(current["backend"]["Id"], _SCHEMA_PROBE, lease_fd, docker_host=docker_host) != runtime["schema_revisions"]:
            raise ServiceReleaseError("live schema와 승인 source head가 다릅니다")
        if seed is not None:
            verify_volume(records, None)
        if volume is None or seed is not None:
            expected = (seed if seed is not None else proof)["fingerprint"]
            if _fingerprint(old_cs, lease_fd, docker_host=docker_host) != expected:
                raise ServiceReleaseError("이전 CS state가 snapshot 뒤 변경되었습니다")
        if seed is not None:
            persistent.verify_seed(volume, seed)
        records = candidate._inventory(client)
        _quiet(runtime, old_cs, records, config, lease_fd,
               location=profile.location, docker_host=docker_host, retry=retry)
        if volume is not None:
            prior_cs = _selected(records, project, selection)[profile.state_volume.role]
            if prior_cs["Id"] != old_cs:
                raise ServiceReleaseError(f"volume 검사 전 이전 {profile.title} CS CID가 변경되었습니다")
            verify_volume(records, prior_cs if seed is None else None, running=seed is None)
        # H1: state snapshot·재생성 **전**에(plan 모드 포함) 새 컨테이너 렌더의 이미지 능력을 본다.
        frozen.preflight_capabilities(
            [*_docker_args(docker_host), "compose", "--project-name", project, "--project-directory", cwd,
             "--env-file", "/dev/null", "-f", "-"],
            frozen_input,
            sorted(selection), env=frozen._environment())

    admission()
    if volume is not None:
        result["state_handoff"] = "verified_seed" if seed is not None else "persistent_volume"
    if not execute:
        return {
            **result,
            "success": True,
            "result": "planned",
            "state_handoff": result.get("state_handoff", "required_before_start"),
        }
    stage = None
    if volume is None:
        stage = root / ("transport-core-state-" + uuid4().hex)
        stage.mkdir(mode=0o700)
        result["private_state_directory"] = str(stage)
    command = [
        *_docker_args(docker_host),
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

    def compose(args):
        if metrics_gate is not None:
            latest = common()
            if args[0] == "start":
                stopped = _selected(latest, project, selection)
                for role, row in stopped.items():
                    metrics.require(
                        row["Id"] == created[role]["Id"]
                        and row["Image"] == runtime["images"][role]
                        and row["State"]["Status"] == "created"
                        and row["State"]["Running"] is False
                        and _mounts(row) == _mounts(created[role])
                    )
                verify_volume(latest, stopped["dagster-code-server"])
        completed, interrupted = frozen._run_mutation(
            [*command, *args],
            additional_fds=(lease_fd,),
            cwd=cwd,
            env=frozen._environment(),
            text=True,
            capture_output=True,
            check=False,
            input=frozen_input,
        )
        if completed.returncode or interrupted:
            result.update(
                returncode=completed.returncode,
                interrupted_signals=interrupted,
                stderr="Transport core 실행 실패" if metrics_gate is not None else frozen._detail(completed.stderr, secrets),
            )
            raise ServiceReleaseError("선택 core Compose 단계가 실패하거나 중단되었습니다")

    try:
        if stage is not None:
            _state_child(
                "snapshot", old_cs, selected["dagster-code-server"]["Image"],
                stage, proof["fingerprint"], lease_fd,
            )
            admission()
        result["phase"] = "create"
        compose(
            [
                "up",
                "--no-start",
                "--no-deps",
                "--no-build",
                "--pull",
                "never",
                "--force-recreate",
                *sorted(selection),
            ]
        )
        created_records = common(after_create=True)
        created = _selected(created_records, project, selection)
        for role, record in created.items():
            mounts = _mounts(record)
            if seed is not None and role == "dagster-code-server":
                mounts = [m for m in mounts if m["Destination"] != state.STATE_PATH]
            if (
                record["Id"] == selected[role]["Id"]
                or record["Image"] != runtime["images"][role]
                or record["State"].get("Status") != "created"
                or record["State"].get("Running") is not False
                or mounts != _mounts(selected[role])
            ):
                raise ServiceReleaseError(
                    "선택 runtime의 미시작/이미지/mount 보존 검사가 실패했습니다"
                )
        new_cs = created["dagster-code-server"]["Id"]
        if stage is not None:
            result["phase"] = "restore_before_start"
            _state_child(
                "restore", new_cs, runtime["images"]["dagster-code-server"],
                stage, proof["fingerprint"], lease_fd,
            )
            common()
        else:
            result["phase"] = "verify_volume_before_start"
            verify_volume(created_records, created["dagster-code-server"])
        result["phase"] = "start"
        # start는 이미 만든 컨테이너만 시작한다. up 재호출로 state를 다시 지우지 않는다.
        compose(["start", *sorted(selection)])
        deadline = time.monotonic() + wait
        watch = release.RestartWatch()
        while issues := frozen._unhealthy(frozen._verify({**manifests, service: candidate_manifest}, client, watch=watch)):
            if watch.changed:
                raise ServiceReleaseError("; ".join(watch.changed))
            common()
            if time.monotonic() >= deadline:
                raise ServiceReleaseError("선택 core 시작 뒤 health 대기 시간이 초과되었습니다: " + issues)
            time.sleep(1)

        schedules_added = None

        def healthy():
            nonlocal schedules_added
            records = common()
            actual = _selected(records, project, selection)
            if any(
                actual[k]["Id"] != created[k]["Id"] or _mounts(actual[k]) != _mounts(created[k])
                for k in selection
            ):
                raise ServiceReleaseError("시작 뒤 선택 CID 또는 mount가 변경되었습니다")
            verified = frozen._verify({**manifests, service: candidate_manifest}, client, watch=watch)
            if any(v.get("result") != "healthy" for v in verified.values()):
                raise ServiceReleaseError("선택 core가 healthy current 후보가 아닙니다")
            if (
                _probe(actual["backend"]["Id"], _SCHEMA_PROBE, lease_fd, docker_host=docker_host)
                != runtime["schema_revisions"]
            ):
                raise ServiceReleaseError("시작 뒤 schema가 변경되었습니다")
            if volume is None:
                actual_state = _fingerprint(new_cs, lease_fd)
                if state.semantic(actual_state) != state.semantic(proof["fingerprint"]):
                    raise ServiceReleaseError("시작 뒤 state 의미가 보존되지 않았습니다")
            else:
                verify_volume(records, actual["dagster-code-server"], running=True)
            added = _quiet(
                runtime, new_cs, candidate._inventory(client), config, lease_fd,
                location=profile.location, docker_host=docker_host, transport_post=True, retry=retry,
            )
            if schedules_added is not None and schedules_added != added:
                raise ServiceReleaseError(f"발행 검사 중 {profile.title} 예약 목록이 변경되었습니다")
            schedules_added = added
            _images(client, normal, runtime, sha, tree, url, profile)
            if metrics_gate is not None:
                script = metrics.probe_script(
                    metrics_gate.addr, _transport_backend_api_port(config, project, internal=True)
                )
                if _probe(actual["backend"]["Id"], script, lease_fd, docker_host=docker_host) is not True:
                    raise ServiceReleaseError("Transport 계측 인증 검증 실패")
                common()
                result["metrics_verified"] = True

        result["phase"] = "postproof"
        # 공용 웹서버의 첫 목록 갱신만 기다린다. 발행 검사 도중 옛 목록으로 돌아가면 즉시 실패한다.
        refresh_deadline = min(deadline, time.monotonic() + 30)
        while True:
            try:
                healthy()
                break
            except _StaleRetryCatalog:
                if time.monotonic() >= refresh_deadline:
                    raise
                time.sleep(1)
        current = candidate._publish(candidate_manifest, manifests, root, healthy)
        if retry is not None:
            # 정지와 복원은 배포 도구가 맡는다. 발행을 마친 뒤에만 정지 전 상태를 넘긴다.
            result.update(
                instigators_removed=sorted(retry.removed),
                instigators_added=sorted(retry.added),
                transport_retry_restore=dict.fromkeys(sorted(retry.added), retry.status),
                scheduler_resume_required=True,
            )
        result.update(
            success=True,
            result="healthy",
            phase="published",
            current=current,
            nonselected_unchanged=True,
            state_preserved=True,
        )
    except Exception as exc:
        if metrics_gate is not None:
            result.pop("metrics_verified", None)
            result.update(message="Transport 계측 전환 중단. 발행 여부와 실제 상태를 확인하세요.")
            return result
        result.update(
            error_type=type(exc).__name__,
            message=frozen._detail(str(exc), secrets)
            if isinstance(exc, ServiceReleaseError)
            else "core 후보 단계가 실패했습니다. current는 발행하지 않았습니다",
        )
    return result


# ---- 배포 직후 best-effort warm (앱 저장소의 scripts/post-deploy-warm.sh) ----
# Transport 골격 앱이 소유한 스크립트다. 인수 오류(exit 2)를 빼면 항상 exit 0이고 문제는 stderr
# `post-deploy-warm: WARN ...` 줄로만 남긴다. Manager는 그 결과를 기록만 하고 배포 성패·current를
# 바꾸지 않는다. 스크립트 내부 상한(준비 180+70초, smoke 20*8+70초, /health 5초)보다 넉넉한 바깥 안전망이다.
WARM_SCRIPT = "scripts/post-deploy-warm.sh"
WARM_TIMEOUT_SECONDS = 600
_WARN_PREFIX = "post-deploy-warm: WARN "
_WARM_OUTPUT_LIMIT = 64 * 1024
_WARM_DETAIL_LIMIT = 4000


class _WarmInterrupted(Exception):
    pass


def _transport_backend_api_port(config: dict, project: str, *, internal: bool = False) -> int:
    """backend expected_ports에서 warm용 호스트 포트 또는 내부 probe용 컨테이너 포트를 얻는다."""
    ports = [
        spec.get("expected_ports")
        for spec in config.get("containers", {}).values()
        if isinstance(spec, dict)
        and spec.get("external_project") == project
        and spec.get("compose_service") == "backend"
    ]
    if len(ports) != 1 or not isinstance(ports[0], list) or len(ports[0]) != 1:
        raise ServiceReleaseError("backend의 단일 expected_ports 선언이 필요합니다")
    parts = str(ports[0][0]).split(":")  # HOST:CONTAINER 또는 IP:HOST:CONTAINER
    host_port = parts[-1 if internal else -2] if len(parts) >= 2 else ""
    if not host_port.isdigit() or not 1 <= int(host_port) <= 65535:
        raise ServiceReleaseError("backend 호스트 포트가 올바르지 않습니다")
    return int(host_port)


def _warm_secrets(root: Path, service: str = "transport") -> list[tuple[str, str | None]] | None:
    """가릴 값. env 파일이 없거나 읽지 못하면 None — 호출자는 본문을 내지 않는다(fail-closed)."""
    try:
        manifest = release.read_current_release(service, root=root)
        for group in manifest["groups"].values():
            if group.get("env_file") and not Path(group["env_file"]).is_file():
                return None
        return frozen._secrets({service: manifest})
    except Exception:
        return None


def _kill_session(sid: int) -> None:
    """새 session의 모든 프로세스를 죽인다. GNU timeout은 자기 process group을 따로 만들어 killpg로는 남는다."""
    for _ in range(3):
        found = False
        for proc in Path("/proc").iterdir():
            if not proc.name.isdigit():
                continue
            try:
                fields = (proc / "stat").read_text().rsplit(")", 1)[1].split()
                if int(fields[3]) != sid:  # state ppid pgrp session
                    continue
                os.kill(int(proc.name), signal.SIGKILL)
                found = True
            except (OSError, IndexError, ValueError):
                continue
        if not found:
            return
        time.sleep(0.1)


def post_deploy_warm(
    *,
    source_clone: Path,
    source_sha: str,
    root: Path,
    config: dict,
    service: str = "transport",
    timeout: int = WARM_TIMEOUT_SECONDS,
) -> dict:
    """성공한 core 적용 뒤(G·project lease를 푼 다음) 승인 M의 warm 스크립트를 한 번 부른다.

    스크립트 본문은 작업 트리가 아니라 승인 SHA의 Git blob에서 읽는다(적용 뒤 clone이 바뀌어도 같은 본문).
    어떤 결과도 예외로 올리지 않는다 — 배포는 이미 발행됐고 warm은 best-effort다. warm 동안
    SIGINT·SIGTERM·SIGHUP은 `interrupted`로 바꿔 배포 결과 출력이 사라지지 않게 한다.
    """
    started = time.monotonic()
    result: dict[str, Any] = {"script": WARM_SCRIPT, "source_sha": source_sha}

    def interrupt(signum, frame):
        raise _WarmInterrupted

    previous = {}
    try:
        for signum in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
            previous[signum] = signal.signal(signum, interrupt)
    except ValueError:  # 주 스레드가 아니면 신호 처리를 바꾸지 않는다.
        for signum, handler in previous.items():
            signal.signal(signum, handler)
        previous = {}
    failed = {**result, "warning_count": 0, "warnings": [], "clean": False}
    try:
        return _post_deploy_warm(source_clone, source_sha, config, timeout, started, result, root, service)
    except _WarmInterrupted:
        return {**failed, "status": "interrupted",
                "message": "warm이 신호로 중단됐습니다(배포 결과와 무관)"}
    except Exception as exc:
        return {**failed, "status": "error", "error_type": type(exc).__name__,
                "message": "warm 단계가 예외로 끝났습니다(배포 결과와 무관)"}
    finally:
        for signum, handler in previous.items():
            signal.signal(signum, handler)


def _post_deploy_warm(source_clone, source_sha, config, timeout, started, result, root, service) -> dict:
    skipped = {**result, "warning_count": 0, "warnings": [], "clean": False}
    try:
        project = config["targets"][service]["external_project"]["project"]
        port = _transport_backend_api_port(config, project)
        result.update(project=project, api_port=port)
        if not _git(source_clone, "ls-tree", "--name-only", source_sha, WARM_SCRIPT).strip():
            return {**skipped, **result, "status": "unavailable",
                    "message": "승인 source에 warm 스크립트가 없어 건너뛰었습니다"}
        body = _git(source_clone, "show", f"{source_sha}:{WARM_SCRIPT}")
    except (ServiceReleaseError, KeyError, TypeError, ValueError, OSError, subprocess.TimeoutExpired):
        return {**skipped, **result, "status": "error",
                "message": "warm 스크립트 또는 좌표를 확인하지 못해 건너뛰었습니다"}
    # 스크립트는 127.0.0.1의 API를 부르므로 Docker도 이 호스트의 로컬 daemon이어야 한다.
    # 부모 환경(DOCKER_CONTEXT·원격 DOCKER_HOST·앱 secret)을 넘기지 않는다.
    env = {
        "PATH": "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin",
        "HOME": "/nonexistent",
        "LANG": "C.UTF-8",
        "DOCKER_HOST": persistent.LOCAL_DOCKER_HOST,
    }
    argv = ["/bin/bash", "-c", body, WARM_SCRIPT, "--project", project, "--api-port", str(port)]
    # 출력은 pipe가 아니라 임시 파일로 받는다 — 남은 손자 프로세스가 pipe를 잡아도 기다리지 않는다.
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
        process = subprocess.Popen(
            argv, cwd="/", env=env, stdin=subprocess.DEVNULL, stdout=out, stderr=err,
            start_new_session=True,
        )
        status = None
        try:
            code = process.wait(timeout=timeout)
        except (subprocess.TimeoutExpired, _WarmInterrupted) as exc:
            status = "timeout" if isinstance(exc, subprocess.TimeoutExpired) else "interrupted"
            _kill_session(process.pid)
            code = process.wait()
        outputs = []
        for handle in (out, err):
            handle.seek(0)
            raw = handle.read(_WARM_OUTPUT_LIMIT + 1)
            if len(raw) > _WARM_OUTPUT_LIMIT:  # 잘린 마지막 줄은 비밀 일부일 수 있어 버린다.
                raw = raw[:_WARM_OUTPUT_LIMIT].rsplit(b"\n", 1)[0]
            outputs.append(raw.decode("utf-8", errors="replace"))
    raw_out, raw_err = outputs
    if status is None:
        status = "completed" if code == 0 else "invalid_arguments" if code == 2 else "failed"
    warning_count = sum(line.startswith(_WARN_PREFIX) for line in raw_err.splitlines())
    payload = {
        **result,
        "status": status,
        "exit_code": code,
        "elapsed_seconds": round(time.monotonic() - started, 1),
        "warning_count": warning_count,
        "clean": status == "completed" and warning_count == 0,
    }
    secrets = _warm_secrets(root, service)
    if secrets is None:
        # 개수만 남긴다(내용 없음). 가릴 값을 모르면 본문을 내지 않는다.
        return {**payload, "warnings": [], "output_withheld": True, "stdout": None, "stderr": None}
    stdout, stderr = (redact_secret_text(text, secrets) for text in (raw_out, raw_err))
    return {
        **payload,
        "warnings": [line[:1000] for line in stderr.splitlines() if line.startswith(_WARN_PREFIX)],
        "output_withheld": False,
        "stdout": stdout[-_WARM_DETAIL_LIMIT:],
        "stderr": stderr[-_WARM_DETAIL_LIMIT:],
    }
