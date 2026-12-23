"""Pinned runtime generation의 Docker image retention reference 수명주기."""

from __future__ import annotations

import re
import subprocess
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from kor_travel_docker_manager.services.c6c_deployment import DeploymentContractError
from kor_travel_docker_manager.services.pinned_runtime_generation import (
    PinnedRuntimeGeneration,
)
from kor_travel_docker_manager.services.runtime_topology import (
    CANDIDATE_TAG_SLOTS,
    RUNTIME_SLOTS,
    RuntimeSlot,
    RuntimeTopology,
    runtime_topology,
)

RETENTION_REPOSITORY_PREFIX = "kor-travel-docker-manager/pinned-runtime-v5/"
CANDIDATE_REPOSITORY_PREFIX = (
    "kor-travel-docker-manager/pinned-runtime-candidate-v6/"
)
_IMAGE_ID = re.compile(r"^sha256:([0-9a-f]{64})$")
_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_DELETED_IMAGE = re.compile(r"^Deleted: sha256:[0-9a-f]{64}$")


def _reference_names(topology: RuntimeTopology, slots: tuple[RuntimeSlot, ...]) -> list[str]:
    """이 namespace가 자기 것으로 알아보는 reference 이름.

    slot을 지금 운반하는 서비스에 더해, Map·PinVi Dagster family의 서비스 이름 전부를 **스위치와 무관하게**
    받는다(ADR-54). 전환(`own`→`shared`)이든 되돌리기(`shared`→`own`)든 다른 모양일 때 남긴 tag가 "모르는
    reference"로 namespace 전체를 멈추지 않고 stale로 지워지게 하려는 것이다. 보존·정리되는 것(desired)은
    지금의 slot 서비스뿐이다 — 이 목록은 알아보는 이름일 뿐이다.
    """

    family_names = (name for family in topology.families.values() for name in family.names)
    return list(dict.fromkeys([*topology.services_for(slots), *family_names]))


def _reference_pattern(prefix: str, names: list[str]) -> re.Pattern[str]:
    return re.compile(
        rf"^{re.escape(prefix)}"
        rf"({'|'.join(re.escape(name) for name in names)}):([0-9a-f]{{64}})$"
    )


def _retained_pattern(topology: RuntimeTopology) -> re.Pattern[str]:
    return _reference_pattern(
        RETENTION_REPOSITORY_PREFIX, _reference_names(topology, RUNTIME_SLOTS)
    )


def _candidate_pattern(topology: RuntimeTopology) -> re.Pattern[str]:
    return _reference_pattern(
        CANDIDATE_REPOSITORY_PREFIX, _reference_names(topology, CANDIDATE_TAG_SLOTS)
    )


@dataclass(frozen=True)
class RetentionReport:
    """한 번의 ensure/reconcile에서 변경된 manager-owned reference 수."""

    ensured: int
    removed: int


def _generation_images(
    generation: PinnedRuntimeGeneration,
    topology: RuntimeTopology,
) -> tuple[tuple[str, str], ...]:
    """보존할 (서비스, 이미지). 서비스가 없는 slot(공용 plane에 합류한 target의 daemon)은 없다."""

    return tuple(
        (service, image_id)
        for slot, image_id in generation.image_ids.items()
        if (service := topology.service(slot)) is not None
    )


def _reference(service: str, image_id: str, topology: RuntimeTopology) -> str:
    match = _IMAGE_ID.fullmatch(image_id)
    if service not in topology.runtime_services or match is None:
        raise DeploymentContractError("pinned runtime retention identity is invalid")
    return f"{RETENTION_REPOSITORY_PREFIX}{service}:{match.group(1)}"


def _desired_references(
    generations: Sequence[PinnedRuntimeGeneration],
    topology: RuntimeTopology,
    keep: Mapping[RuntimeSlot, str] | None = None,
) -> dict[str, str]:
    """`keep`은 generation 밖에서 함께 남길 slot 이미지다(되돌릴 PinVi)."""

    desired: dict[str, str] = {}
    kept = tuple(
        (service, image_id)
        for slot, image_id in (keep or {}).items()
        if (service := topology.service(slot)) is not None
    )
    for images in (*(_generation_images(generation, topology) for generation in generations), kept):
        for service, image_id in images:
            reference = _reference(service, image_id, topology)
            previous = desired.setdefault(reference, image_id)
            if previous != image_id:
                raise DeploymentContractError(
                    "pinned runtime retention reference collision"
                )
    return desired


def _run_docker(arguments: Sequence[str], *, cwd: str) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(
            ["docker", *arguments],
            cwd=cwd,
            text=True,
            capture_output=True,
            check=False,
            timeout=60,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise DeploymentContractError(
            "pinned runtime retention Docker command failed"
        ) from exc


def _inspect_reference(reference: str, *, cwd: str) -> str | None:
    completed = _run_docker(
        ["image", "inspect", "--format={{.Id}}", reference],
        cwd=cwd,
    )
    if completed.returncode == 0:
        image_id = completed.stdout.strip()
        if completed.stderr or _IMAGE_ID.fullmatch(image_id) is None:
            raise DeploymentContractError(
                "pinned runtime retention reference inspection is invalid"
            )
        return image_id
    missing = f"Error response from daemon: No such image: {reference}"
    if (
        completed.returncode == 1
        and completed.stdout.strip() in {"", "[]"}
        and completed.stderr.strip() == missing
    ):
        return None
    raise DeploymentContractError("pinned runtime retention reference cannot be inspected")


def ensure_generation_references(
    generations: Sequence[PinnedRuntimeGeneration],
    *,
    cwd: str,
    topology: RuntimeTopology | None = None,
    keep: Mapping[RuntimeSlot, str] | None = None,
) -> RetentionReport:
    """generation reference를 additive 생성하고 content collision을 거부한다."""

    desired = _desired_references(
        generations, runtime_topology() if topology is None else topology, keep
    )
    created = 0
    for reference, image_id in sorted(desired.items()):
        observed = _inspect_reference(reference, cwd=cwd)
        if observed is not None:
            if observed != image_id:
                raise DeploymentContractError(
                    "pinned runtime retention reference points to another image"
                )
            continue
        source = _inspect_reference(image_id, cwd=cwd)
        if source != image_id:
            raise DeploymentContractError(
                "pinned runtime retention source image is unavailable"
            )
        tagged = _run_docker(["image", "tag", image_id, reference], cwd=cwd)
        if tagged.returncode != 0 or tagged.stdout or tagged.stderr:
            raise DeploymentContractError(
                "pinned runtime retention reference cannot be created"
            )
        if _inspect_reference(reference, cwd=cwd) != image_id:
            raise DeploymentContractError(
                "pinned runtime retention reference verification failed"
            )
        created += 1
    return RetentionReport(ensured=created, removed=0)


def _owned_references(*, cwd: str, topology: RuntimeTopology) -> set[str]:
    completed = _run_docker(
        ["image", "ls", "--no-trunc", "--format={{.Repository}}:{{.Tag}}"],
        cwd=cwd,
    )
    if completed.returncode != 0 or completed.stderr:
        raise DeploymentContractError("pinned runtime retention references cannot be listed")
    owned: set[str] = set()
    pattern = _retained_pattern(topology)
    for line in completed.stdout.splitlines():
        reference = line.strip()
        if not reference.startswith(RETENTION_REPOSITORY_PREFIX):
            continue
        if pattern.fullmatch(reference) is None:
            raise DeploymentContractError(
                "pinned runtime retention namespace contains an invalid reference"
            )
        owned.add(reference)
    return owned


def _owned_candidate_references(*, cwd: str, topology: RuntimeTopology) -> dict[str, str]:
    completed = _run_docker(
        [
            "image",
            "ls",
            "--no-trunc",
            "--format={{.Repository}}:{{.Tag}}\t{{.ID}}",
        ],
        cwd=cwd,
    )
    if (
        completed.returncode != 0
        or not isinstance(completed.stdout, str)
        or not isinstance(completed.stderr, str)
        or completed.stderr
    ):
        raise DeploymentContractError(
            "pinned runtime candidate references cannot be listed"
        )
    owned: dict[str, str] = {}
    pattern = _candidate_pattern(topology)
    for line in completed.stdout.splitlines():
        if not line or line.strip() != line:
            raise DeploymentContractError(
                "pinned runtime candidate reference listing is invalid"
            )
        fields = line.split("\t")
        if len(fields) != 2:
            raise DeploymentContractError(
                "pinned runtime candidate reference listing is invalid"
            )
        reference, image_id = fields
        if not reference.startswith(CANDIDATE_REPOSITORY_PREFIX):
            continue
        if (
            pattern.fullmatch(reference) is None
            or _IMAGE_ID.fullmatch(image_id) is None
        ):
            raise DeploymentContractError(
                "pinned runtime candidate namespace contains an invalid reference"
            )
        if reference in owned:
            raise DeploymentContractError(
                "pinned runtime candidate namespace contains an ambiguous reference"
            )
        owned[reference] = image_id
    return owned


def _desired_candidate_references(
    references: Mapping[RuntimeSlot, str],
    generation: PinnedRuntimeGeneration,
    topology: RuntimeTopology,
) -> dict[str, str]:
    if set(references) != set(CANDIDATE_TAG_SLOTS):
        raise DeploymentContractError(
            "pinned runtime active candidate references are incomplete"
        )
    if _SHA256.fullmatch(generation.pinset_sha256) is None:
        raise DeploymentContractError("pinned runtime candidate pinset is invalid")
    desired: dict[str, str] = {}
    pattern = _candidate_pattern(topology)
    for slot in CANDIDATE_TAG_SLOTS:
        reference = references.get(slot)
        if not isinstance(reference, str):
            raise DeploymentContractError(
                "pinned runtime active candidate reference is invalid"
            )
        match = pattern.fullmatch(reference)
        if (
            match is None
            or match.group(1) != topology.service(slot)
            or match.group(2) != generation.pinset_sha256
        ):
            raise DeploymentContractError(
                "pinned runtime active candidate reference is invalid"
            )
        image_id = generation.image_ids[slot]
        if _IMAGE_ID.fullmatch(image_id) is None or reference in desired:
            raise DeploymentContractError(
                "pinned runtime active candidate identity is invalid"
            )
        desired[reference] = image_id
    if len(desired) != len(CANDIDATE_TAG_SLOTS):
        raise DeploymentContractError(
            "pinned runtime active candidate references are not unique"
        )
    return desired


def _remove_candidate_reference(reference: str, *, cwd: str) -> None:
    completed = _run_docker(["image", "rm", reference], cwd=cwd)
    if (
        completed.returncode != 0
        or not isinstance(completed.stdout, str)
        or not isinstance(completed.stderr, str)
        or completed.stderr
    ):
        raise DeploymentContractError(
            "pinned runtime stale candidate reference cannot be removed"
        )
    lines = completed.stdout.splitlines()
    if lines and (
        lines[0] != f"Untagged: {reference}"
        or any(_DELETED_IMAGE.fullmatch(line) is None for line in lines[1:])
        or len(lines[1:]) != len(set(lines[1:]))
    ):
        raise DeploymentContractError(
            "pinned runtime stale candidate removal response is invalid"
        )
    if _inspect_reference(reference, cwd=cwd) is not None:
        raise DeploymentContractError(
            "pinned runtime stale candidate reference remains after removal"
        )


def reconcile_candidate_build_references(
    references: Mapping[RuntimeSlot, str],
    generation: PinnedRuntimeGeneration,
    *,
    cwd: str,
    topology: RuntimeTopology | None = None,
) -> RetentionReport:
    """content-address 보존 뒤 active pinset의 candidate tag 여섯 개만 남긴다.

    호출자는 pinned rebuild 전역 lock을 보유해야 한다. 이 함수는 active image의 v5
    content-address reference가 이미 확보됐음을 먼저 검증하므로 candidate tag 정리가
    현재 runtime image의 유일한 도달 경로를 없애지 않는다.
    """

    topology = runtime_topology() if topology is None else topology
    desired = _desired_candidate_references(references, generation, topology)
    for slot in CANDIDATE_TAG_SLOTS:
        image_id = generation.image_ids[slot]
        reference = _reference(topology.require_service(slot), image_id, topology)
        if _inspect_reference(reference, cwd=cwd) != image_id:
            raise DeploymentContractError(
                "pinned runtime candidate cleanup requires retained content references"
            )

    owned = _owned_candidate_references(cwd=cwd, topology=topology)
    for reference, image_id in desired.items():
        if owned.get(reference) != image_id:
            raise DeploymentContractError(
                "pinned runtime active candidate reference changed"
            )
        if _inspect_reference(reference, cwd=cwd) != image_id:
            raise DeploymentContractError(
                "pinned runtime active candidate reference cannot be verified"
            )

    stale = sorted(set(owned) - set(desired))
    for reference in stale:
        if _inspect_reference(reference, cwd=cwd) != owned[reference]:
            raise DeploymentContractError(
                "pinned runtime stale candidate reference changed"
            )
        _remove_candidate_reference(reference, cwd=cwd)

    if _owned_candidate_references(cwd=cwd, topology=topology) != desired:
        raise DeploymentContractError(
            "pinned runtime candidate reference reconciliation failed"
        )
    for reference, image_id in desired.items():
        if _inspect_reference(reference, cwd=cwd) != image_id:
            raise DeploymentContractError(
                "pinned runtime active candidate reference changed during cleanup"
            )
    return RetentionReport(ensured=0, removed=len(stale))


def reconcile_generation_references(
    generations: Sequence[PinnedRuntimeGeneration],
    *,
    cwd: str,
    topology: RuntimeTopology | None = None,
    keep: Mapping[RuntimeSlot, str] | None = None,
) -> RetentionReport:
    """desired reference를 먼저 보존한 뒤 owned stale tag만 제거한다."""

    topology = runtime_topology() if topology is None else topology
    ensured = ensure_generation_references(generations, cwd=cwd, topology=topology, keep=keep).ensured
    desired = set(_desired_references(generations, topology, keep))
    stale = sorted(_owned_references(cwd=cwd, topology=topology) - desired)
    for reference in stale:
        removed = _run_docker(["image", "rm", reference], cwd=cwd)
        if removed.returncode != 0 or removed.stderr:
            raise DeploymentContractError(
                "pinned runtime stale retention reference cannot be removed"
            )
    if _owned_references(cwd=cwd, topology=topology) != desired:
        raise DeploymentContractError(
            "pinned runtime retention reference reconciliation failed"
        )
    for reference, image_id in _desired_references(generations, topology, keep).items():
        if _inspect_reference(reference, cwd=cwd) != image_id:
            raise DeploymentContractError(
                "pinned runtime retained image changed during reconciliation"
            )
    return RetentionReport(ensured=ensured, removed=len(stale))


def require_empty_generation_retention_namespace(
    *,
    cwd: str,
    topology: RuntimeTopology | None = None,
) -> None:
    """manifest 없는 bootstrap은 불확정 v5 retention residue를 덮지 않는다."""

    topology = runtime_topology() if topology is None else topology
    if _owned_references(cwd=cwd, topology=topology):
        raise DeploymentContractError(
            "pinned runtime bootstrap has unresolved retention references"
        )


def validate_retention_namespace_is_reserved(
    resolved: Mapping[str, Any],
) -> None:
    """Compose service image가 manager-owned reference와 충돌하지 않게 한다."""

    services = resolved.get("services")
    if not isinstance(services, Mapping):
        raise DeploymentContractError("resolved Compose services are invalid")
    for service in services.values():
        if not isinstance(service, Mapping):
            raise DeploymentContractError("resolved Compose service is invalid")
        image = service.get("image")
        if isinstance(image, str) and image.startswith(
            (RETENTION_REPOSITORY_PREFIX, CANDIDATE_REPOSITORY_PREFIX)
        ):
            raise DeploymentContractError(
                "Compose image cannot use the pinned runtime retention namespace"
            )
