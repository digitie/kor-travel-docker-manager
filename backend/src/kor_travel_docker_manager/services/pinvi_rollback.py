"""재구축한 PinVi를 바로 앞에 떠 있던 이미지로, DB는 그대로 둔 채 되돌리기 위한 기록.

새 PinVi가 DB를 바꾸면 기존 명령은 이전 이미지를 거절한다. 이전 코드가 새 DB에서 돌 수 있는지는 PinVi만 알기 때문이다. PinVi는
그것을 시험한 뒤 새 API 이미지의 라벨에 **이전 소스 커밋 하나**를 적는다. 재구축은 떠 있는 세 이미지가 모두 그 커밋일 때만 이
기록을 남기고, 되돌리기는 기록한 이미지로만 한다. 라벨이 있는데 떠 있는 것과 맞지 않으면 재구축은 무엇도 바꾸기 전에 멈춘다.
라벨이 없으면 배포는 하되 기록하지 않는다.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
from collections.abc import Callable, Mapping
from dataclasses import asdict, dataclass, fields, replace
from pathlib import Path
from typing import Any, Final, cast

from kor_travel_docker_manager.services._common.secure_state_file import atomic_write_json
from kor_travel_docker_manager.services.errors import DeploymentContractError
from kor_travel_docker_manager.services.pinned_runtime_generation import PinnedRuntimeGeneration
from kor_travel_docker_manager.services.runtime_topology import RUNTIME_SLOTS, RuntimeSlot

FILENAME: Final = "pinvi-rollback.json"
#: 되돌릴 길 없이 배포하기로 한 결정. 한 줄에 하나씩 쌓이고 지우지 않는다.
ACCEPTED_FILENAME: Final = "pinvi-no-rollback.jsonl"
#: 새 API 이미지의 라벨. 값은 "새 migration을 모두 적용한 DB에서 API와 ETL이 그대로 도는" 이전 소스 커밋이다.
DECLARATION_LABEL: Final = "io.kor-travel-pinvi.rollback-revision"
REVISION_LABEL: Final = "org.opencontainers.image.revision"
PINVI_SLOTS: Final[tuple[RuntimeSlot, ...]] = ("pinvi_api", "pinvi_web", "pinvi_dagster")

_REVISION: Final = re.compile(r"[0-9a-f]{40}")
_IMAGE_ID: Final = re.compile(r"sha256:[0-9a-f]{64}")
_HEAD: Final = re.compile(r"[0-9a-z][0-9a-z_.-]{0,127}")


@dataclass(frozen=True)
class PinviRollback:
    """배포 하나를 되돌리는 데 필요한 것. 비밀은 없다."""

    previous_revision: str
    previous_head: str
    previous_images: Mapping[RuntimeSlot, str]
    deployed_revision: str
    deployed_head: str
    deployed_images: Mapping[RuntimeSlot, str]
    #: 배포가 Compose에 준 override. 되돌릴 때 이미지 셋만 바꿔 그대로 쓴다.
    environment: Mapping[str, str]

    def __post_init__(self) -> None:
        if (
            not all(_matches(_REVISION, value) for value in (self.previous_revision, self.deployed_revision))
            or not all(_matches(_HEAD, value) for value in (self.previous_head, self.deployed_head))
            or not _images(self.previous_images, PINVI_SLOTS)
            or not _images(self.deployed_images, RUNTIME_SLOTS)
            or not isinstance(self.environment, Mapping)
            or not all(isinstance(item, str) for pair in self.environment.items() for item in pair)
        ):
            raise DeploymentContractError("PinVi rollback record is invalid")

    @property
    def image_ids(self) -> Mapping[RuntimeSlot, str]:
        """되돌린 뒤의 slot 이미지. PinVi 셋만 이전 것이다."""

        return {**self.deployed_images, **self.previous_images}


def _matches(pattern: re.Pattern[str], value: object) -> bool:
    return isinstance(value, str) and pattern.fullmatch(value) is not None


def _images(value: object, slots: tuple[RuntimeSlot, ...]) -> bool:
    return isinstance(value, Mapping) and set(value) == set(slots) and all(
        _matches(_IMAGE_ID, image) for image in value.values())


def read(state_root: Path) -> PinviRollback | None:
    """없으면 None. 있는데 읽을 수 없으면 거부한다."""

    try:
        payload = json.loads((state_root / FILENAME).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as exc:
        raise DeploymentContractError("PinVi rollback record cannot be read") from exc
    if not isinstance(payload, dict) or set(payload) != {field.name for field in fields(PinviRollback)}:
        raise DeploymentContractError("PinVi rollback record is invalid")
    return PinviRollback(**payload)


def store(state_root: Path, record: PinviRollback | None) -> None:
    """기록을 바꾼다. None이면 지운다. 지난 배포의 기록이 남아 엉뚱한 이미지로 되돌리지 않게 한다."""

    path = state_root / FILENAME
    try:
        if record is None:
            path.unlink(missing_ok=True)
        else:
            atomic_write_json(path, {**asdict(replace(record, **{
                name: dict(getattr(record, name)) for name in ("previous_images", "deployed_images", "environment")}))}, mode=0o600)
    except OSError as exc:
        raise DeploymentContractError("PinVi rollback record cannot be written") from exc


def record_accepted(state_root: Path, entry: Mapping[str, str]) -> None:
    """되돌릴 길 없이 배포하기로 한 결정을 남긴다. 남기지 못하면 배포하지 않는다."""

    line = json.dumps(dict(entry), ensure_ascii=False, sort_keys=True) + "\n"
    try:
        descriptor = os.open(state_root / ACCEPTED_FILENAME,
                             os.O_RDWR | os.O_APPEND | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0), 0o600)
        with os.fdopen(descriptor, "a+b") as handle:
            size = handle.seek(0, os.SEEK_END)
            handle.seek(max(size - 1, 0))
            cut = handle.read(1) not in (b"", b"\n")  # 앞선 쓰기가 끊겼으면 그 줄 뒤에 붙이지 않는다
            handle.write((b"\n" if cut else b"") + line.encode("utf-8"))
            handle.flush()
            os.fsync(handle.fileno())
    except OSError as exc:
        raise DeploymentContractError("the decision to deploy without a way back cannot be recorded") from exc


def image_labels(image: str) -> Mapping[str, str]:
    try:
        done = subprocess.run(["docker", "image", "inspect", "--format={{json .Config.Labels}}", "--", image],
                              text=True, capture_output=True, check=False, timeout=60)
        labels = json.loads(done.stdout) if done.returncode == 0 else None
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        raise DeploymentContractError(
            f"PinVi image labels cannot be read: {image[:19]}: {type(exc).__name__}") from exc
    if done.returncode != 0:
        said = " ".join(done.stderr.split())[-200:] or f"docker exited with {done.returncode}"
        raise DeploymentContractError(f"PinVi image labels cannot be read: {image[:19]}: {said}")
    return cast(Mapping[str, str], labels or {})


def declared_revision(candidate: PinnedRuntimeGeneration) -> str | None:
    """새 PinVi가 되돌아갈 수 있다고 선언한 소스 커밋. 없으면 되돌리기를 약속하지 않은 이미지다."""

    declared = image_labels(candidate.image_ids["pinvi_api"]).get(DECLARATION_LABEL)
    if declared is not None and not _matches(_REVISION, declared):
        raise DeploymentContractError(f"the {DECLARATION_LABEL} label of the new PinVi image is not a full commit: {declared[:60]!r}")
    return declared


def another_running(
    existing: PinviRollback | None,
    *,
    candidate: PinnedRuntimeGeneration,
    running: Callable[[], Mapping[str, RuntimeSlot]],
    image_of: Callable[[str], str | None],
) -> str | None:
    """앞서 끝난 배포를 다시 돌릴 때, 그 배포도 바로 앞 버전도 아닌 PinVi가 떠 있으면 그 까닭.

    배포한 뒤 `apply-core-candidate`로 다른 버전을 올렸으면 배포 기록만 보고 덮어쓰게 된다. 없는 컨테이너는 막지 않는다.
    """

    declared = declared_revision(candidate)
    if declared is None:
        return None
    known = set(candidate.image_ids.values())
    if existing is not None and existing.deployed_revision == candidate.pinvi_source_revision:
        known |= {*existing.previous_images.values(), *existing.deployed_images.values()}
    others = {}
    for service in running():
        image = image_of(service)
        if image is None or image in known:
            continue
        revision = image_labels(image).get(REVISION_LABEL)
        if revision not in {declared, candidate.pinvi_source_revision}:
            others[service] = (revision or "unknown")[:12]
    if not others:
        return None
    found = ", ".join(f"{service} is on {revision}" for service, revision in sorted(others.items()))
    return f"{found}, which is neither {candidate.pinvi_source_revision[:12]} nor the version before it ({declared[:12]})"


def plan(
    existing: PinviRollback | None,
    *,
    candidate: PinnedRuntimeGeneration,
    environment: Mapping[str, str],
    running: Callable[[], Mapping[str, RuntimeSlot]],
    image_of: Callable[[str], str | None],
    head: Callable[[], str | None],
    unfinished: bool = False,
) -> tuple[PinviRollback | None, str | None]:
    """이번 배포를 되돌릴 기록과, 선언은 있는데 기록하지 못한 까닭. 까닭이 있으면 재구축은 멈춘다.

    `running`은 떠 있는 PinVi 서비스와 그 slot, `image_of`는 그 서비스의 이미지다(컨테이너가 없으면 None). 같은 버전의 배포를 다시 돌릴 때는 떠 있는
    것이 이미 새 이미지일 수 있으므로 앞서 남긴 이전 이미지를 그대로 둔다. 앞선 배포가 끝나지 않았고(`unfinished`) 다른 버전으로
    다시 배포할 때도, 새 이미지가 같은 이전 커밋을 선언했으면 그대로 둔다.
    """

    declared = declared_revision(candidate)
    if declared is None:
        return None, None
    fresh: dict[str, Any] = {
        "deployed_revision": candidate.pinvi_source_revision,
        "deployed_head": candidate.pinvi_head,
        "deployed_images": dict(candidate.image_ids),
        "environment": dict(environment),
    }
    if existing is not None and existing.deployed_revision == candidate.pinvi_source_revision:
        if existing.previous_revision != declared:
            return None, "the declared previous revision changed"
        if not unfinished and (other := another_running(existing, candidate=candidate, running=running, image_of=image_of)):
            return None, other
        return replace(existing, **fresh), None
    if existing is not None and unfinished and existing.previous_revision == declared:
        return replace(existing, **fresh), None
    images: dict[RuntimeSlot, str] = {}
    for service, slot in running().items():
        image = image_of(service)
        if image is None:
            return None, f"{service} has no container"
        if images.setdefault(slot, image) != image:
            return None, "the running PinVi containers do not share one image per role"
    revisions = {image_labels(image).get(REVISION_LABEL) for image in images.values()}
    if revisions == {candidate.pinvi_source_revision}:
        return None, None
    if revisions != {declared}:
        found = ", ".join(sorted((revision or "unknown")[:12] for revision in revisions))
        return None, f"the new image declares {declared[:12]} as the version to go back to, but {found} is running"
    observed = head()
    if observed is None:
        return None, "the PinVi schema revision could not be read"
    return PinviRollback(previous_revision=declared, previous_head=observed, previous_images=images, **fresh), None
