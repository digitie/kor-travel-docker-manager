"""버전 접두가 없는 운영 경로 `/health`, `/readyz`, `/version`(Common openapi M5). 로그인 없이 부른다."""

import asyncio
from typing import Literal

from fastapi import APIRouter, Response
from pydantic import BaseModel
from sqlalchemy import text

from kor_travel_docker_manager import database
from kor_travel_docker_manager.services._common.health import (
    ProbeFailure,
    bounded_probe,
    liveness,
    readiness_status_code,
)
from kor_travel_docker_manager.services.metrics_collector import metrics_collector
from kor_travel_docker_manager.services.source_status import read_installer_provenance

SERVICE = "kor-travel-docker-manager-backend"
VERSION = "0.1.0"
#: 설치 경로의 symlink는 다시 시작하기 전에 바뀐다. 지금 도는 코드의 커밋은 시작할 때 한 번만 읽는다.
_COMMIT: str | None = read_installer_provenance()["revision"]

router = APIRouter(tags=["system"])


class ReadinessComponent(BaseModel):
    name: Literal["db", "docker"]
    status: Literal["ok", "failed", "timeout"]


class Readiness(BaseModel):
    status: Literal["ok", "degraded"]
    ready: bool
    components: list[ReadinessComponent]


class ServiceVersion(BaseModel):
    service: str
    version: str
    #: 설치 기록이 없는 개발 실행에서는 null이다.
    commit: str | None


def _read_database() -> None:
    with database.engine.connect() as connection:
        connection.execute(text("SELECT 1"))


@router.get("/health")
def health_check():
    return liveness(service=SERVICE)


@router.get("/readyz", responses={503: {"model": Readiness, "description": "필요한 것 하나 이상을 쓸 수 없음"}})
async def readiness(response: Response) -> Readiness:
    # Docker는 새로 부르지 않고 수집기의 마지막 결과를 본다. 이 경로를 자주 불러도 Docker에 짐이 되지 않는다.
    probe = await bounded_probe(lambda: asyncio.to_thread(_read_database))
    db: Literal["ok", "failed", "timeout"] = "ok"
    if isinstance(probe, ProbeFailure):
        db = "timeout" if probe.error_type == "TimeoutError" else "failed"
    docker: Literal["ok", "failed"] = "ok" if metrics_collector.docker_is_reachable() else "failed"
    ready = db == docker == "ok"
    response.status_code = readiness_status_code(ready)
    response.headers["Cache-Control"] = "no-store"
    return Readiness(
        status="ok" if ready else "degraded", ready=ready,
        components=[ReadinessComponent(name="db", status=db), ReadinessComponent(name="docker", status=docker)],
    )


@router.get("/version")
def version() -> ServiceVersion:
    return ServiceVersion(service=SERVICE, version=VERSION, commit=_COMMIT)
