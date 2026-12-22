"""앱 관리 화면의 **비밀번호 변경 기능**이 켜져 있는지 본다(읽기 전용).

변경 기능은 앱마다 따로 켠다(`deploy/ui-password/*.yml`, docs/prod-deployment.md "UI 비밀번호 교체"). 저장소 경로 변수가
없으면 앱은 로그인을 그대로 받으면서 변경 준비 상태 조회에만 503을 돌려준다. 그래서 **로그인 방식과 변경 기능을 따로
판정한다.** 둘을 한 값으로 묶으면 정상인 앱이 고장으로 보이거나, 꺼진 기능이 정상으로 보인다.

보는 것은 컨테이너 설정뿐이다: 환경 변수가 있는지, 해시 형태인지, 볼륨이 붙었는지. 값은 읽는 자리에서 참·거짓으로 바꾸고
버린다. 저장소 파일의 내용·버전은 보지 않는다 — 그것은 로그인한 관리자가 앱 화면에서 본다.

꺼짐은 기본값이라 경고가 아니다. 경고는 켜다 만 상태와, 켰던 저장소가 재생성으로 떨어져 나간 상태(이전 비밀번호가 되살아날
수 있다)만 낸다. 아무것도 막지 않는다.
"""

from __future__ import annotations

import json
from collections.abc import Collection, Mapping
from dataclasses import asdict, dataclass
from pathlib import PurePosixPath
from typing import Any, Final, Literal

from kor_travel_docker_manager.services import registry
from kor_travel_docker_manager.services.postgres_hba_posture import (
    _env_map,
    _read_only_text,
    docker_daemon_reachable,
)

_DOCKER_TIMEOUT_SECONDS: Final = 5.0
_GUIDE: Final = "docs/prod-deployment.md의 'UI 비밀번호 교체'"

RotationState = Literal["configured", "off", "needs_hash", "misconfigured", "unknown", "other_host"]
LoginState = Literal["rotation_store", "hash", "plain", "none", "unknown"]


@dataclass(frozen=True)
class RotationApp:
    app: str
    title: str
    target: str
    #: registry container id. 형제 프로젝트의 관리 웹처럼 registry에 없으면 실제 컨테이너 이름을 `name`에 적는다.
    container_id: str | None
    store_env: str
    #: 버전 0 로그인 값이 들어오는 변수. 앞의 것이 우선이다.
    login_envs: tuple[str, ...]
    name: str | None = None

    @property
    def volume_suffix(self) -> str:
        return f"kor-travel-{self.app}-ui-auth"


APPS: Final = (
    RotationApp("map", "Map", "map", "kor-travel-map-ui", "KOR_TRAVEL_MAP_UI_PASSWORD_DB",
                ("KOR_TRAVEL_MAP_UI_ADMIN_PASSWORD_HASH",)),
    RotationApp("concierge", "Concierge", "conc", "kor-travel-concierge-ui", "KTC_UI_PASSWORD_DB",
                ("KTC_ADMIN_PASSWORD_HASH",)),
    RotationApp("geo", "Geo", "geo", "kor-travel-geo-ui", "KTG_UI_PASSWORD_DB", ("KTG_UI_ADMIN_PASSWORD_HASH",)),
    RotationApp("weather", "Weather", "weather", "kor-travel-weather-web", "WEATHER_UI_PASSWORD_DB",
                ("WEATHER_UI_PASSWORD_HASH", "WEATHER_UI_PASSWORD")),
    RotationApp("transport", "Transport", "transport", None, "TRANSPORT_UI_PASSWORD_DB", ("TRANSPORT_UI_PASSWORD",),
                name="kor-travel-transport-transport-admin-web-1"),
)

_LOGIN_TEXT: Final[Mapping[LoginState, str]] = {
    "rotation_store": "변경 저장소로 확인",
    "hash": "해시로 확인",
    "plain": "평문 설정값으로 확인",
    "none": "로그인 값 없음",
    "unknown": "확인 불가",
}
_STATE_TEXT: Final[Mapping[RotationState, str]] = {
    "configured": "켜짐",
    "off": "꺼짐(기본값)",
    "needs_hash": "꺼짐(해시 전환이 먼저 필요)",
    "misconfigured": "설정 확인 필요",
    "unknown": "확인 불가",
    "other_host": "다른 서버",
}


@dataclass(frozen=True)
class RotationStatus:
    app: str
    title: str
    login: LoginState
    rotation: RotationState
    action: str

    @property
    def text(self) -> str:
        head = f"{self.title}: 비밀번호 변경 {_STATE_TEXT[self.rotation]}"
        if self.rotation != "other_host":
            head += f" · 로그인 {_LOGIN_TEXT[self.login]}"
        return f"{head}. {self.action}"


def _login(app: RotationApp, env: Mapping[str, str]) -> LoginState:
    for name in app.login_envs:
        value = env.get(name, "").strip()
        if value:
            return "hash" if value.startswith("pbkdf2_sha256$") else "plain"
    return "none"


def decide(app: RotationApp, observed: Mapping[str, Any], volumes: Collection[str]) -> RotationStatus:
    """**순수 함수.** `observed`는 docker inspect의 `Env`·`Mounts`다. 반환값에 환경 변수 값은 들어가지 않는다."""

    env = _env_map(observed)
    mounts = [item for item in observed.get("Mounts") or [] if isinstance(item, Mapping)]
    login = _login(app, env)

    def status(rotation: RotationState, action: str, *, by: LoginState = login) -> RotationStatus:
        return RotationStatus(app.app, app.title, by, rotation, action)

    if app.store_env in env:
        # 빈 문자열도 앱에는 "설정함"이다 — 앱은 로그인까지 막는다.
        path = PurePosixPath(env[app.store_env])
        if not path.is_absolute():
            return status("misconfigured", f"{app.store_env}가 절대 경로가 아니다. 끄려면 비우지 말고 변수를 지운다.",
                          by="none")
        holders = [item for item in mounts if path.is_relative_to(str(item.get("Destination") or "/dev/null"))]
        if not holders:
            return status("misconfigured", "저장소 경로에 볼륨이 없다. 컨테이너를 다시 만들면 바꾼 비밀번호를 잃는다. "
                          f"{_GUIDE}대로 볼륨을 붙인다.", by="rotation_store")
        if not all(item.get("RW") is True for item in holders):
            return status("misconfigured", "저장소 볼륨이 읽기 전용이라 변경을 저장하지 못한다. 쓰기 가능으로 붙인다.",
                          by="rotation_store")
        action = "저장소 상태와 버전은 로그인한 뒤 앱의 비밀번호 화면에서 확인한다."
        if login != "hash":
            # 첫 변경 뒤에는 해시를 지우는 것이 절차다. 변경 전이라면 앱이 비교할 해시가 없어 로그인이 막힌다.
            action += f" {app.login_envs[0]}에 해시가 없으므로 아직 한 번도 바꾸지 않았다면 로그인할 수 없다."
        return status("configured", action, by="rotation_store")
    left = [name for name in volumes if name == app.volume_suffix or name.endswith(f"_{app.volume_suffix}")]
    if left and not any(item.get("Name") in left for item in mounts):
        return status("misconfigured", f"저장소 볼륨({', '.join(sorted(left))})이 있는데 컨테이너에 붙어 있지 않다. 이미 "
                      "비밀번호를 바꿨다면 이전 비밀번호가 다시 통한다. override를 포함해 다시 배포한다.")
    if login == "hash":
        return status("off", f"켜려면 {_GUIDE}대로 전용 볼륨과 저장소를 만들고 {app.store_env}를 넣는다.")
    return status("needs_hash", f"먼저 {app.login_envs[0]}에 현재 비밀번호의 PBKDF2 해시를 넣고 로그인을 확인한 뒤, "
                  f"{_GUIDE}대로 저장소를 만든다.")


def _inspect(container: str) -> Mapping[str, Any] | None:
    text = _read_only_text(
        ["docker", "inspect", "--type", "container", "--format",
         '{"Env":{{json .Config.Env}},"Mounts":{{json .Mounts}}}', container],
        timeout=_DOCKER_TIMEOUT_SECONDS,
    )
    try:
        parsed = json.loads(text) if text else None
    except ValueError:
        return None
    return parsed if isinstance(parsed, Mapping) else None


def read_statuses(config: Mapping[str, Any] | None = None) -> tuple[RotationStatus, ...]:
    """이 호스트의 앱을 관측한다. 다른 호스트의 앱은 어디서 볼지만 말한다."""

    config = registry.load_targets_config() if config is None else config
    host = registry.current_host(config)
    reachable = docker_daemon_reachable() is True
    volumes = (_read_only_text(["docker", "volume", "ls", "--format", "{{.Name}}"], timeout=_DOCKER_TIMEOUT_SECONDS)
               if reachable else None)
    rows: list[RotationStatus] = []
    for app in APPS:
        owners = registry.target_hosts(app.target, config)
        if host not in owners:
            rows.append(RotationStatus(app.app, app.title, "unknown", "other_host",
                                       f"{', '.join(sorted(owners))}에서 `ktdctl ui-password status`로 확인한다."))
            continue
        name = app.name or str(config["containers"][app.container_id]["name"])
        observed = _inspect(name) if volumes is not None else None
        if observed is None or volumes is None:
            rows.append(RotationStatus(app.app, app.title, "unknown", "unknown",
                                       f"컨테이너 {name}의 설정을 읽지 못했다. 실행 여부와 Docker 접근 권한을 본다."))
            continue
        rows.append(decide(app, observed, volumes.split()))
    return tuple(rows)


def overall(rows: Collection[RotationStatus]) -> Literal["ok", "warn", "unknown"]:
    states = {row.rotation for row in rows}
    if "misconfigured" in states:
        return "warn"
    return "unknown" if "unknown" in states else "ok"


def payload(rows: Collection[RotationStatus]) -> list[dict[str, str]]:
    return [asdict(row) for row in rows]
