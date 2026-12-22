"""Transport 골격 앱의 core 후보 배포가 앱마다 다르게 쓰는 값.

forest는 transport를 복사해 시작한 앱이라 compose 역할·receipt·이미지 라벨의 모양이 같고 앱 이름만
다르다. 배포 코드(`service_release_core_candidate`)를 복사하지 않도록 이름은 `service`에서 유도하고,
유도할 수 없는 차이만 필드로 둔다. 여기 없는 앱은 이 경로로 배포할 수 없다.

Valkey 전환(`transport_runtime`)·계측 최초 전환(`transport_metrics_admission`)·listener 대조
(`transport_listener`)는 이미 운영하던 transport를 옮기려고 만든 한 번짜리 절차라 넓히지 않는다.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import TYPE_CHECKING, Final

if TYPE_CHECKING:
    from kor_travel_docker_manager.services.persistent_dagster_state import VolumePolicy

CODE_SERVER: Final = "dagster-code-server"


@dataclass(frozen=True)
class CoreCandidateProfile:
    service: str
    title: str
    #: 배포 호스트의 이미지 architecture(OCI 이름). odroid는 arm64, n150은 amd64다.
    architecture: str
    #: core 묶음 안의 공개 웹 역할. 없으면 baked public client 증명을 요구하지 않는다.
    public_web: str | None = None
    #: 영속 volume 이전의 writable layer state를 인계할 수 있는가. 새 앱은 처음부터 volume만 쓴다.
    layer_state: bool = False
    #: `--enable-transport-metrics`(기존 env에 계측 토큰을 처음 넣는 전환)를 받는가.
    metrics_admission: bool = False

    @property
    def project(self) -> str:
        """Compose project 이름이자 공용 workspace의 location 이름이다(registry 선언과 시험이 대조한다)."""
        return f"kor-travel-{self.service}"

    @property
    def location(self) -> str:
        return self.project

    @property
    def runtime(self) -> frozenset[str]:
        return frozenset({"backend", CODE_SERVER, *([self.public_web] if self.public_web else [])})

    @property
    def build_kind(self) -> str:
        return f"{self.service}-normal-build"

    def label(self, name: str) -> str:
        return f"io.{self.project}.{name}"

    @property
    def state_volume(self) -> VolumePolicy:
        # registry가 이 모듈을 읽는다 — registry를 읽는 volume 모듈은 쓸 때 부른다(import 순환).
        from kor_travel_docker_manager.services.persistent_dagster_state import policy_for

        return policy_for(self.service, CODE_SERVER)


TRANSPORT: Final = CoreCandidateProfile(
    service="transport", title="Transport", architecture="arm64",
    public_web="frontend", layer_state=True, metrics_admission=True,
)
FOREST: Final = CoreCandidateProfile(service="forest", title="Forest", architecture="amd64")

PROFILES: Final[Mapping[str, CoreCandidateProfile]] = MappingProxyType(
    {profile.service: profile for profile in (TRANSPORT, FOREST)}
)
