"""앱 관리 화면의 **비밀번호 변경 기능**이 켜져 있는지 본다(읽기 전용).

변경 기능은 앱마다 따로 켠다(`services/ui_password_store.py`, docs/ui-password.md). 저장소 경로 변수가
없으면 앱은 로그인을 그대로 받으면서 변경 준비 상태 조회에만 503을 돌려준다. 그래서 **로그인 방식과 변경 기능을 따로
판정한다.** 둘을 한 값으로 묶으면 정상인 앱이 고장으로 보이거나, 꺼진 기능이 정상으로 보인다.

보는 것은 컨테이너 설정(환경 변수가 있는지, 해시 형태인지, 볼륨이 붙었는지)과, 컨테이너 안에서 이미지에 기능이 있는지·저장소
파일이 있고 쓸 수 있는지다. 환경 변수 값은 읽는 자리에서 참·거짓으로 바꾸고 버린다. 켠 앱의 저장소 파일은 열지 않는다 — 버전은
로그인한 관리자가 앱 화면에서 본다. 꺼진 앱에 저장소가 남아 있을 때만 비밀번호가 이미 바뀌었는지를 읽는다.

미지원과 꺼짐은 고장이 아니라 경고하지 않는다. 경고는 켜다 만 상태와, 켰던 저장소가 재생성으로 떨어져 나간 상태(이전 비밀번호가 되살아날
수 있다)만 낸다. 아무것도 막지 않는다.
"""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Collection, Mapping
from dataclasses import asdict, dataclass, replace
from pathlib import Path, PurePosixPath
from typing import Any, Final, Literal

from kor_travel_docker_manager.services import pinvi_admin_login, registry
from kor_travel_docker_manager.services.postgres_hba_posture import (
    _env_map,
    _read_only_text,
    docker_daemon_reachable,
)
from kor_travel_docker_manager.services.trusted_install import TRUSTED_PUBLIC_ROOT

_DOCKER_TIMEOUT_SECONDS: Final = 5.0
RECORD_ROOT: Path = TRUSTED_PUBLIC_ROOT / "ui-password"
_GUIDE: Final = "docs/ui-password.md"

RotationState = Literal["configured", "off", "needs_hash", "unsupported", "misconfigured", "unknown", "other_host"]
LoginState = Literal["rotation_store", "hash", "plain", "none", "unknown"]

_NEXT_ROUTE: Final = ".next/server/app/api/auth/password/route.js"
#: `docker exec <컨테이너> sh -c … probe <route> <저장소 변수의 값> <앱의 저장소 자리>`. 이름표만 출력하고 파일을 열지 않는다. `-w`는 읽기 전용 mount면 거짓이다.
#: SQLite 저널을 만들어야 하므로 디렉터리도 쓸 수 있어야 하고, 앱은 group·other 권한이 있는 파일을 거부한다.
_PROBE: Final = """
[ -f "$1" ] && echo route
if [ -z "$2" ]; then
  [ -s "$3" ] || exit 0
  node -e 'const {DatabaseSync}=require("node:sqlite");
    const row=new DatabaseSync(process.argv[1],{readOnly:true,timeout:3000}).prepare("SELECT version FROM credential").get();
    if(row.version>0) console.log("store-left-changed")' "$3" 2>/dev/null || echo store-left-unread
  exit 0
fi
[ -f "$2" ] && [ -s "$2" ] || { echo store-missing; exit 0; }
[ -w "$2" ] && [ -w "$(dirname "$2")" ] || { echo store-readonly; exit 0; }
[ -z "$(find "$2" -maxdepth 0 -perm /077)" ] || { echo store-mode; exit 0; }
echo store-ok
"""


@dataclass(frozen=True)
class RotationApp:
    app: str
    title: str
    target: str
    #: compose 서비스 이름.
    service: str
    #: registry container id. 형제 프로젝트의 관리 웹처럼 registry에 없으면 실제 컨테이너 이름을 `name`에 적는다.
    container_id: str | None
    store_env: str
    #: 저장소 파일. 그 위 두 단계 디렉터리가 볼륨을 붙이는 자리다(`…/<볼륨>/<전용 디렉터리 0700>/password.sqlite`).
    store: str
    user_env: str
    #: 버전 0 로그인 값이 들어오는 컨테이너 변수. 앞의 것이 우선이다.
    login_envs: tuple[str, ...]
    #: 배포 env 파일에서 버전 0 해시를 담는 키.
    hash_key: str
    #: 이 앱의 배포 env 파일이 있는 release 묶음(`service_releases`). None이면 Manager root `.env`다.
    group: str | None = None
    #: 묶음의 env 파일 대신 쓰는 raw 형식 파일(따옴표를 값으로 읽는다).
    raw_env_file: str | None = None
    #: 웹 컨테이너에서만 비워야 하는 평문의 키.
    blank_key: str | None = None
    #: 처음부터 켜서 배포하는 앱. 저장소 없이는 배포하지 않는다.
    required: bool = False
    #: 이 저장소를 쓰지 않고 다른 방법으로 로그인하던 이미지에서 넘어오는 앱. 그 이미지는 저장소 없이도 띄우고, 켠 뒤에는 켤 때 돌던
    #: 이미지 하나로만 되돌릴 수 있다(켠 기록의 `previous_image`).
    switched: bool = False
    #: 로그인하는 데 저장소 말고 꼭 있어야 하는 값의 변수 이름.
    secrets: tuple[str, ...] = ()
    #: 관문이 거절할 때 덧붙이는 말.
    note: str = ""
    #: 같은 컨테이너가 함께 여는 화면. `reset`과 `restore`가 컨테이너를 멈추므로 확인과 결과에 적는다.
    shares: str = ""
    name: str | None = None
    route: str = f"/app/{_NEXT_ROUTE}"

    @property
    def volume_suffix(self) -> str:
        return f"kor-travel-{self.app}-ui-auth"

    @property
    def root(self) -> str:
        return str(PurePosixPath(self.store).parent.parent)


def _store(app: str) -> str:
    return f"/var/lib/kor-travel/{app}-ui/auth/password.sqlite"


APPS: Final = (
    RotationApp("map", "Map", "map", "kor-travel-map-ui", "kor-travel-map-ui", "KOR_TRAVEL_MAP_UI_PASSWORD_DB",
                _store("map"), "KOR_TRAVEL_MAP_UI_ADMIN_USERNAME", ("KOR_TRAVEL_MAP_UI_ADMIN_PASSWORD_HASH",),
                "KOR_TRAVEL_MAP_UI_ADMIN_PASSWORD_HASH",
                route=f"/app/packages/kor-travel-map-admin/frontend/{_NEXT_ROUTE}"),
    RotationApp("concierge", "Concierge", "conc", "kor-travel-concierge-ui", "kor-travel-concierge-ui",
                "KTC_UI_PASSWORD_DB", _store("concierge"), "KTC_ADMIN_USERNAME", ("KTC_ADMIN_PASSWORD_HASH",),
                "KOR_TRAVEL_CONCIERGE_UI_ADMIN_PASSWORD_HASH"),
    RotationApp("geo", "Geo", "geo", "kor-travel-geo-ui", "kor-travel-geo-ui", "KTG_UI_PASSWORD_DB",
                "/var/lib/ktg-ui-auth/private/password.sqlite", "KTG_UI_ADMIN_USERNAME",
                ("KTG_UI_ADMIN_PASSWORD_HASH",), "KTG_UI_ADMIN_PASSWORD_HASH", group="main",
                raw_env_file="geo-ui.env"),
    RotationApp("weather", "Weather", "weather", "kor-travel-weather-web", "kor-travel-weather-web",
                "WEATHER_UI_PASSWORD_DB", _store("weather"), "WEATHER_UI_USER",
                ("WEATHER_UI_PASSWORD_HASH", "WEATHER_UI_PASSWORD"), "WEATHER_UI_PASSWORD_HASH", group="main",
                blank_key="WEATHER_WEB_UI_PASSWORD"),
    RotationApp("transport", "Transport", "transport", "transport-admin-web", None, "TRANSPORT_UI_PASSWORD_DB",
                _store("transport"), "TRANSPORT_UI_USER", ("TRANSPORT_UI_PASSWORD",), "TRANSPORT_UI_PASSWORD",
                group="admin", name="kor-travel-transport-transport-admin-web-1"),
    RotationApp("forest", "Forest", "forest", "forest-admin-web", None, "FOREST_UI_PASSWORD_DB",
                _store("forest"), "FOREST_UI_USER", ("FOREST_UI_PASSWORD",), "FOREST_UI_PASSWORD",
                group="admin", required=True, name="kor-travel-forest-forest-admin-web-1"),
    RotationApp("pinvi", "PinVi", "pinvi", "pinvi-web", "pinvi-web", "PINVI_ADMIN_UI_PASSWORD_DB", _store("pinvi"),
                "PINVI_ADMIN_UI_USERNAME", ("PINVI_ADMIN_UI_PASSWORD_HASH",), "PINVI_ADMIN_UI_PASSWORD_HASH",
                required=True, switched=True, route=f"/app/apps/web/{_NEXT_ROUTE}",
                secrets=("PINVI_ADMIN_UI_SESSION_SECRET", "PINVI_ADMIN_PROXY_SECRET"),
                note="사용자 화면도 같은 컨테이너라 PinVi 웹 전체의 배포가 멈춘다", shares="PinVi 사용자 화면"),
)
BY_APP: Final = {app.app: app for app in APPS}
#: 관리 화면을 나눈 PinVi(docs/ui-password.md 3.9). 저장소와 켠 기록은 그대로이고 컨테이너만 다르다.
PINVI_SPLIT: Final = replace(
    BY_APP["pinvi"], service=pinvi_admin_login.PINVI_ADMIN_WEB, container_id=pinvi_admin_login.PINVI_ADMIN_WEB, note="", shares="")
BY_SERVICE: Final = {app.service: app for app in (*APPS, PINVI_SPLIT)}
#: compose가 값 없이 선언하는 변수. 켜지 않은 앱의 `docker inspect` Env에는 `=` 없이 이름만 남고, 프로세스에는 없다.
UNSET_NAMES: Final = frozenset(app.store_env for app in APPS)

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
    "needs_hash": "꺼짐(해시 전환 필요)",
    "unsupported": "미지원",
    "misconfigured": "저장소 미구성",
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


def in_use(app: RotationApp, values: Mapping[str, Any]) -> RotationApp:
    """`values`(배포 env 파일이나 공개 웹의 환경)대로 관리 화면을 여는 쪽."""

    return PINVI_SPLIT if app is BY_APP["pinvi"] and pinvi_admin_login.is_split(values) else app


def _login(app: RotationApp, env: Mapping[str, str]) -> LoginState:
    for name in app.login_envs:
        value = env.get(name, "").strip()
        if value:
            return "hash" if value.startswith("pbkdf2_sha256$") else "plain"
    return "none"


def decide(app: RotationApp, observed: Mapping[str, Any], volumes: Collection[str],
           probed: Collection[str] | None, *, enabled: bool = False) -> RotationStatus:
    """**순수 함수.** `observed`는 docker inspect의 `Env`·`Mounts`, `probed`는 `_PROBE`의 이름표다(못 봤으면 None).
    `enabled`는 이 호스트에 켠 기록이 있는지다.

    반환값에 환경 변수 값은 들어가지 않는다.
    """

    env = _env_map(observed)
    mounts = [item for item in observed.get("Mounts") or [] if isinstance(item, Mapping)]
    login = _login(app, env)

    def status(rotation: RotationState, action: str, *, by: LoginState = login) -> RotationStatus:
        return RotationStatus(app.app, app.title, by, rotation, action)

    if probed is not None and "route" not in probed:
        return status("unsupported", "이 이미지에는 비밀번호 변경 기능이 없다. 기능이 있는 릴리스를 먼저 배포한다.")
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
        if probed is None:
            return status("unknown", "컨테이너 안의 저장소 파일을 확인하지 못했다. 실행 여부를 본다.", by="rotation_store")
        broken = {
            "store-missing": "저장소 파일이 없거나 비었다. 앱은 로그인을 거부한다. 처음 켜는 것이면 저장소를 만들고, 쓰던 것이면 백업에서 복구한다.",
            "store-readonly": "저장소 파일이나 디렉터리에 쓸 수 없다. 소유자(node)와 권한을 고친다.",
            "store-mode": "저장소 파일을 다른 사용자가 읽을 수 있어 앱이 로그인을 거부한다. 권한을 0600으로 고친다.",
        }
        for tag, text in broken.items():
            if tag in probed:
                return status("misconfigured", text, by="rotation_store")
        if not enabled:
            return status("misconfigured", f"저장소 경로는 있는데 켠 기록이 없다. 끄는 중이면 다시 만들고, 아니면 ktdctl ui-password enable "
                          f"{app.app} 명령을 다시 한다.", by="rotation_store")
        action = "저장소 상태와 버전은 로그인한 뒤 앱의 비밀번호 화면에서 확인한다."
        if login != "hash":
            # 첫 변경 뒤에는 해시를 지우는 것이 절차다. 변경 전이라면 앱이 비교할 해시가 없어 로그인이 막힌다.
            action += f" {app.login_envs[0]}에 해시가 없으므로 아직 한 번도 바꾸지 않았다면 로그인할 수 없다."
        return status("configured", action, by="rotation_store")
    if enabled:
        return status("misconfigured", f"켠 앱인데 컨테이너에 {app.store_env}가 없다. 이전 비밀번호가 다시 통할 수 있다. 저장소 "
                      f"설정을 넣어 다시 배포한다({_GUIDE}).")
    if probed is not None and "store-left-changed" in probed:
        return status("misconfigured", "저장소의 비밀번호는 이미 바뀌었는데 컨테이너는 처음 비밀번호를 받는다. ktdctl ui-password enable "
                      f"{app.app} 명령을 다시 하고 바로 다시 만든다({_GUIDE}).")
    if probed is not None and "store-left-unread" in probed:
        return status("unknown", "남아 있는 저장소의 버전을 읽지 못했다. 이미 바꾼 비밀번호가 있는지 확인하기 전에는 다시 만들지 않는다.")
    left = [name for name in volumes if name == app.volume_suffix or name.endswith(f"_{app.volume_suffix}")]
    if left and not any(item.get("Name") in left for item in mounts):
        return status("misconfigured", f"저장소 볼륨({', '.join(sorted(left))})이 있는데 컨테이너에 붙어 있지 않다. 켜는 "
                      "중이면 배포를 마친다. 이미 비밀번호를 바꿨다면 이전 비밀번호가 다시 통하므로 저장소 설정을 넣어 다시 배포한다.")
    if probed is None:
        return status("unknown", "이미지에 변경 기능이 있는지 확인하지 못했다. 컨테이너 실행 여부를 본다.")
    if login == "hash":
        return status("off", f"켜려면 ktdctl ui-password prepare {app.app}부터 한다({_GUIDE}).")
    return status("needs_hash", f"켜려면 ktdctl ui-password prepare {app.app}부터 한다. 평문이 같은 비밀번호의 해시로 바뀐다({_GUIDE}).")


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


def _probe(app: RotationApp, container: str, observed: Mapping[str, Any]) -> tuple[str, ...] | None:
    store = _env_map(observed).get(app.store_env, "")
    text = _read_only_text(["docker", "exec", container, "sh", "-c", _PROBE, "probe", app.route, store, app.store],
                           timeout=_DOCKER_TIMEOUT_SECONDS)
    return None if text is None else tuple(text.split())


def enabled_record(app: RotationApp) -> Mapping[str, Any] | None:
    """켠 앱의 기록(비밀 없음). 비-root backend도 읽도록 공개 상태 디렉터리에 둔다. 깨졌으면 예외 — 없는 것으로 보지 않는다."""

    path = RECORD_ROOT / f"{app.app}.json"
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    if not isinstance(value, Mapping) or value.get("app") != app.app or not isinstance(value.get("volume"), str):
        raise ValueError(f"켠 기록이 올바르지 않다: {path}")
    return value


def store_path_set(app: RotationApp, inspected: bytes | str) -> bool:
    """`docker container inspect` 출력의 컨테이너에 저장소 경로가 있는가(값 없는 이름만 있는 것은 꺼짐이다)."""

    try:
        return any(app.store_env in _env_map(item.get("Config") or {}) for item in json.loads(inspected))
    except (ValueError, AttributeError, TypeError):
        raise ValueError("컨테이너 설정을 읽지 못했다") from None


def container_name(app: RotationApp, config: Mapping[str, Any]) -> str:
    return app.name or str(config["containers"][app.container_id]["name"])


def read_statuses(config: Mapping[str, Any] | None = None) -> tuple[RotationStatus, ...]:
    """이 호스트의 앱을 관측한다. 다른 호스트의 앱은 어디서 볼지만 말한다."""

    config = registry.load_targets_config() if config is None else config
    host = registry.current_host(config)
    reachable = docker_daemon_reachable() is True
    volumes = (_read_only_text(["docker", "volume", "ls", "--format", "{{.Name}}"], timeout=_DOCKER_TIMEOUT_SECONDS)
               if reachable else None)
    rows: list[RotationStatus] = []
    for app in APPS:
        if app.target not in config["targets"]:
            continue  # 등록을 켜기 전인 앱(forest). 배포한 적이 없으므로 볼 것이 없다.
        owners = registry.target_hosts(app.target, config)
        if host not in owners:
            rows.append(RotationStatus(app.app, app.title, "unknown", "other_host",
                                       f"{', '.join(sorted(owners))}에서 ktdctl ui-password status로 확인한다."))
            continue
        name = container_name(app, config)
        observed = _inspect(name) if volumes is not None else None
        if observed is not None and (used := in_use(app, _env_map(observed))) is not app:
            app, name = used, container_name(used, config)
            observed = _inspect(name)
        if observed is None or volumes is None:
            rows.append(RotationStatus(app.app, app.title, "unknown", "unknown",
                                       f"컨테이너 {name}의 설정을 읽지 못했다. 실행 여부와 Docker 접근 권한을 본다."))
            continue
        try:
            enabled = enabled_record(app) is not None
        except (OSError, ValueError) as exc:
            rows.append(RotationStatus(app.app, app.title, "unknown", "unknown", f"켠 기록을 읽지 못했다({type(exc).__name__})."))
            continue
        rows.append(decide(app, observed, volumes.split(), _probe(app, name, observed), enabled=enabled))
    return tuple(rows)


def overall(rows: Collection[RotationStatus]) -> Literal["ok", "warn", "unknown"]:
    states = {row.rotation for row in rows}
    if "misconfigured" in states:
        return "warn"
    return "unknown" if "unknown" in states else "ok"


def summary(rows: Collection[RotationStatus]) -> str:
    counts = Counter(row.rotation for row in rows)
    return "앱 " + ", ".join(f"{text} {counts[state]}" for state, text in _STATE_TEXT.items() if counts[state])


def payload(rows: Collection[RotationStatus]) -> list[dict[str, str]]:
    """화면과 `--json`이 쓰는 모양. 문구도 함께 실어 화면이 상태 이름을 다시 번역하지 않는다."""
    return [{**asdict(row), "rotation_text": _STATE_TEXT[row.rotation], "login_text": _LOGIN_TEXT[row.login]}
            for row in rows]
