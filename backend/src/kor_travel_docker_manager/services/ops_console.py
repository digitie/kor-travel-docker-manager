"""공용 운영 콘솔(kor-travel-common ops console)의 Manager 몫 파생(ADR-73, `docs/ops-console-prerequisites.md`).

registry target의 `ops_console` 블록 하나가 앱 하나의 사실이다 — `app`·`api_service`·`admin_origin_env`·`database`·
`runtime_roles`. 여기서 두 가지를 파생한다.

1. **앱 API env**(`derived_environment`): 다섯 앱이 같은 이름으로 읽는다(common `kortravelcommon.ops` 설정이 한 번만
   정의하도록 — 앱 접두를 붙이지 않는다).

   | env | 값 | 출처 |
   |---|---|---|
   | `KT_OPS_APP` | `map` 등 | `ops_console.app`(경보 첫 줄 `[map]`) |
   | `KT_OPS_LIVE_ALLOWED_ORIGINS` | `${KTDM_PROD_URL_MAP:-}` | `admin_origin_env`(R6 — 브라우저 origin의 정본은 root `.env`) |
   | `KT_OPS_PROMETHEUS_URL` | `${KT_OPS_PROMETHEUS_URL:-http://127.0.0.1:12107}` 등 | `prom.consumer_origin`의 R1 렌더(R2 소비자 env) |
   | `KT_OPS_TELEGRAM_BOT_TOKEN` | `${KT_OPS_TELEGRAM_BOT_TOKEN:-}` | root `.env` — 다섯 앱 공용 운영 bot(설계 Q4) |
   | `KT_OPS_TELEGRAM_CHAT_ID` | `${KT_OPS_TELEGRAM_CHAT_ID:-}` | root `.env` — 공용 운영 그룹 |

   compose의 `api_service` environment는 이것의 **커밋된 파생물**이다(`test_ops_console_env_is_derived.py`가 대조).
   `api_service`가 없는 target(형제 저장소가 compose를 가진 transport)은 `ktdctl ops-console env <target>`가 그 배포 env에
   붙일 줄을 렌더한다 — 비밀 값은 렌더하지 않고 root `.env`의 키 이름만 가리킨다.

2. **실시간 채널 ticket 서명 비밀**(`ticket_environment`, common ADR-022 결정 2): 앱마다 하나인 root `.env`
   `KT_OPS_LIVE_TICKET_SECRET_<APP>`를 `KT_OPS_LIVE_TICKET_SECRET`이라는 같은 이름으로 그 앱의 ticket 발급자(`ticket_issuers` — 관리자
   세션을 가진 쪽: BFF 또는 API)와 검증자(`ticket_verifiers` — WS `{ops}/live`를 여는 API)에게만 싣는다. 값은 쉼표로 여럿일 수 있다
   (첫째로 서명하고 모두로 검증 — 겹치는 교체). `targets validate`가 이 호스트 앱의 값을 대조한다(`ticket_secret_findings`: 없으면 경고,
   32바이트 미만·자리표시자·다른 비밀과 같은 값이면 오류 — 값은 싣지 않는다).

3. **질의 gateway 출발지 허용 목록**(`query_gateway_allowed_sources`): loopback + 운영 콘솔 앱이 도는 호스트 중
   Prometheus 호스트가 아닌 것의 addr. compose `kor-travel-prometheus-query-gateway`의 `KT_PROM_QUERY_ALLOWED_SOURCES`
   리터럴이 그 파생물이다.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Final

from kor_travel_docker_manager.services import registry

#: 질의 gateway를 소비자 origin으로 가진 target(registry `consumer_origin`).
PROMETHEUS_TARGET: Final = "prom"
#: 질의 gateway의 compose 서비스.
QUERY_GATEWAY_SERVICE: Final = "kor-travel-prometheus-query-gateway"
QUERY_GATEWAY_SOURCES_ENV: Final = "KT_PROM_QUERY_ALLOWED_SOURCES"

ENV_APP: Final = "KT_OPS_APP"
ENV_ALLOWED_ORIGINS: Final = "KT_OPS_LIVE_ALLOWED_ORIGINS"
ENV_PROMETHEUS_URL: Final = "KT_OPS_PROMETHEUS_URL"
ENV_TELEGRAM_BOT_TOKEN: Final = "KT_OPS_TELEGRAM_BOT_TOKEN"
ENV_TELEGRAM_CHAT_ID: Final = "KT_OPS_TELEGRAM_CHAT_ID"
#: 앱 API가 받는 운영 콘솔 env 전부(순서 = 렌더 순서).
ENV_KEYS: Final = (ENV_APP, ENV_ALLOWED_ORIGINS, ENV_PROMETHEUS_URL, ENV_TELEGRAM_BOT_TOKEN, ENV_TELEGRAM_CHAT_ID)
#: 실시간 채널 ticket 서명 비밀 — 앱 API 하나가 아니라 그 앱의 발급자·검증자 서비스가 받는다(`ticket_environment`).
ENV_TICKET_SECRET: Final = "KT_OPS_LIVE_TICKET_SECRET"
#: common `kortravelcommon.ops.ticket.MIN_KEY_BYTES`와 같다 — 쉼표로 나눈 키 하나하나에 적용한다.
MIN_TICKET_SECRET_BYTES: Final = 32
#: 값이 비밀인 키 — 렌더할 때 값이 아니라 root `.env`의 키 이름을 가리킨다.
SECRET_KEYS: Final = frozenset({ENV_TELEGRAM_BOT_TOKEN, ENV_TICKET_SECRET})

#: 옛 재사용 키 → 정본 키(ADR-73). 옛 키에 값이 있는데 정본이 비면 이전을 빠뜨린 것이다(`targets validate` 경고).
#: PinVi token은 PinVi 사용자 알림이 계속 쓰는 살아 있는 키라 남는다 — 그 값이 있는 호스트에서 정본 token이 비면 빠뜨린 것이다.
TELEGRAM_MIGRATION: Final = (("PINVI_TELEGRAM_BOT_TOKEN_DEFAULT", ENV_TELEGRAM_BOT_TOKEN),)
#: 퇴역한 키 → 그것을 대체한 정본 키. 읽는 코드가 없다(2026-12-12 — `KT_OPS_TELEGRAM_*`가 두 호스트에서 살아 있다). root `.env`에
#: 값이 남아 있으면 지우라고 경고한다 — 경고 기간이다(종료 코드 0). 두 값이 다르면 어느 쪽이 운영 그룹인지 사람이 헷갈린다.
RETIRED_TELEGRAM_KEYS: Final = (("KTDM_ALERT_TELEGRAM_CHAT_ID", ENV_TELEGRAM_CHAT_ID),)

_APP_NAME: Final = re.compile(r"[a-z][a-z0-9-]{0,31}")
#: PostgreSQL 식별자 중 따옴표 없이도 같은 이름인 것만 받는다 — SQL에 넣을 때 따옴표를 치지만, 대소문자·특수문자
#: 이름은 db-init(소문자 리터럴)과 어긋날 여지만 만든다.
SQL_IDENTIFIER: Final = re.compile(r"[a-z_][a-z0-9_]{0,62}")
_ENV_NAME: Final = re.compile(r"[A-Z_][A-Z0-9_]*")
_OPS_FIELDS: Final = frozenset(
    {"app", "api_service", "admin_origin_env", "admin_origin_override_env", "database", "runtime_roles", "ticket_issuers", "ticket_verifiers"}
)
#: ticket 비밀과 같은 값이면 안 되는 이웃 비밀 — 발급자·검증자 compose env가 참조하는 root `.env` 변수 중 이름이 이것과 맞는 것.
_SECRET_NAME: Final = re.compile(r"SECRET|TOKEN|PASSWORD|PASSWD|_KEYS?$|_KEYS?_|APIKEY|DSN|HASH")


@dataclass(frozen=True)
class OpsConsoleApp:
    target: str
    app: str
    api_service: str | None
    admin_origin_env: str
    database: str
    runtime_roles: tuple[str, ...]
    ticket_issuers: tuple[str, ...] = ()
    ticket_verifiers: tuple[str, ...] = ()
    #: 있고 값이 차 있으면 `admin_origin_env`보다 앞선다(관리 화면을 다른 주소로 나눈 앱).
    admin_origin_override_env: str | None = None

    @property
    def ticket_services(self) -> tuple[str, ...]:
        """ticket 비밀을 받는 서비스(발급자 먼저, 중복 없이)."""

        return tuple(dict.fromkeys((*self.ticket_issuers, *self.ticket_verifiers)))


def validate_ops_console_field(config: Mapping[str, Any], target_id: str, *, label: str) -> None:
    """registry 로더가 부른다 — 오타가 조용히 무시되지 않게 fail-close한다."""

    spec = config["targets"][target_id]
    block = spec.get("ops_console")
    if block is None:
        return
    where = f"{label} targets.{target_id}.ops_console"
    if not isinstance(block, dict):
        raise registry.TargetsConfigError(f"{where}: must be a mapping")
    unknown = sorted(set(block) - _OPS_FIELDS)
    if unknown:
        raise registry.TargetsConfigError(f"{where}: unknown field {', '.join(unknown)}")
    app = block.get("app")
    if not isinstance(app, str) or _APP_NAME.fullmatch(app) is None:
        raise registry.TargetsConfigError(f"{where}.app: must be a short lowercase name")
    api_service = block.get("api_service")
    if api_service is not None:
        services = spec.get("services") or []
        if not isinstance(api_service, str) or api_service not in services:
            raise registry.TargetsConfigError(f"{where}.api_service: must be one of the target's services")
    origin_env = block.get("admin_origin_env")
    known_public_envs = {
        str(config["containers"][c].get("prod_url_env"))
        for c in spec.get("containers") or []
        if c in config["containers"] and config["containers"][c].get("prod_url_env")
    } | set((config.get("observed_public_url_envs") or {}).values())
    if not isinstance(origin_env, str) or origin_env not in known_public_envs:
        raise registry.TargetsConfigError(
            f"{where}.admin_origin_env: must be a prod_url_env of the target's containers or an observed public URL env"
        )
    override = block.get("admin_origin_override_env")
    if override is not None and (not isinstance(override, str) or _ENV_NAME.fullmatch(override) is None):
        raise registry.TargetsConfigError(f"{where}.admin_origin_override_env: must be an environment variable name")
    database = block.get("database")
    if not isinstance(database, str) or SQL_IDENTIFIER.fullmatch(database) is None:
        raise registry.TargetsConfigError(f"{where}.database: must be a lowercase SQL identifier")
    roles = block.get("runtime_roles")
    if (
        not isinstance(roles, list)
        or not roles
        or not all(isinstance(role, str) and SQL_IDENTIFIER.fullmatch(role) for role in roles)
        or len(set(roles)) != len(roles)
    ):
        raise registry.TargetsConfigError(f"{where}.runtime_roles: must be a non-empty list of distinct lowercase roles")
    services = spec.get("services") or []
    for field in ("ticket_issuers", "ticket_verifiers"):
        listed = block.get(field)
        if (
            not isinstance(listed, list)
            or not listed
            or not all(isinstance(name, str) and name in services for name in listed)
            or len(set(listed)) != len(listed)
        ):
            raise registry.TargetsConfigError(
                f"{where}.{field}: must be a non-empty list of distinct services of the target"
            )
    # WS `{ops}/live`는 앱 API가 연다(설계 §5.1) — Manager compose가 그 API를 가지면 그것이 검증자다.
    if api_service is not None and api_service not in block["ticket_verifiers"]:
        raise registry.TargetsConfigError(f"{where}.ticket_verifiers: must include api_service {api_service}")


def apps(config: Mapping[str, Any] | None = None) -> list[OpsConsoleApp]:
    """`ops_console`이 있는 target 전부(registry 순서)."""

    config = registry.load_targets_config() if config is None else config
    found: list[OpsConsoleApp] = []
    for target, spec in config["targets"].items():
        block = spec.get("ops_console")
        if not block:
            continue
        found.append(
            OpsConsoleApp(
                target=target,
                app=str(block["app"]),
                api_service=block.get("api_service"),
                admin_origin_env=str(block["admin_origin_env"]),
                database=str(block["database"]),
                runtime_roles=tuple(block["runtime_roles"]),
                ticket_issuers=tuple(block.get("ticket_issuers") or ()),
                ticket_verifiers=tuple(block.get("ticket_verifiers") or ()),
                admin_origin_override_env=block.get("admin_origin_override_env"),
            )
        )
    names = [item.app for item in found]
    if len(names) != len(set(names)):
        raise registry.TargetsConfigError(f"ops_console.app must be unique (found {sorted(names)})")
    return found


def app_host(item: OpsConsoleApp, config: Mapping[str, Any]) -> str:
    hosts = registry.target_hosts(item.target, config)
    if len(hosts) != 1:
        raise registry.TargetsConfigError(f"targets.{item.target}: an ops console app must run on exactly one host")
    return next(iter(hosts))


def apps_on_host(host: str, config: Mapping[str, Any] | None = None) -> list[OpsConsoleApp]:
    config = registry.load_targets_config() if config is None else config
    return [item for item in apps(config) if app_host(item, config) == host]


def derived_environment(item: OpsConsoleApp, config: Mapping[str, Any]) -> dict[str, str]:
    """앱 API compose environment에 들어갈 값(compose 보간 문자열 그대로)."""

    prometheus = registry.consumer_origin(PROMETHEUS_TARGET, app_host(item, config), config)
    if prometheus is None:
        raise registry.TargetsConfigError(
            f"targets.{PROMETHEUS_TARGET}.consumer_origin must resolve to one address for ops console apps"
        )
    origin = f"${{{item.admin_origin_env}:-}}"
    if item.admin_origin_override_env:
        origin = f"${{{item.admin_origin_override_env}:-{origin}}}"
    return {
        ENV_APP: item.app,
        ENV_ALLOWED_ORIGINS: origin,
        # R2 소비자 env 꼴(`${VAR:-<R1 기본값>}`) — root `.env`로 재정의할 수 있고 `targets validate`가 그 값을 대조한다.
        ENV_PROMETHEUS_URL: f"${{{ENV_PROMETHEUS_URL}:-{prometheus}}}",
        ENV_TELEGRAM_BOT_TOKEN: f"${{{ENV_TELEGRAM_BOT_TOKEN}:-}}",
        ENV_TELEGRAM_CHAT_ID: f"${{{ENV_TELEGRAM_CHAT_ID}:-}}",
    }


def ticket_secret_source(item: OpsConsoleApp) -> str:
    """그 앱의 ticket 비밀을 담는 root `.env` 키(`KT_OPS_LIVE_TICKET_SECRET_MAP` 등) — 앱마다 하나."""

    return f"{ENV_TICKET_SECRET}_{item.app.upper().replace('-', '_')}"


def ticket_environment(item: OpsConsoleApp) -> dict[str, str]:
    """ticket 발급자·검증자 compose environment에 들어갈 값(서비스마다 같다)."""

    return {ENV_TICKET_SECRET: f"${{{ticket_secret_source(item)}:-}}"}


def split_ticket_keys(value: str) -> list[str]:
    """앱이 읽는 규칙 그대로 — 쉼표로 나누고 앞뒤 공백을 지운 빈 아닌 조각(첫째가 서명 키)."""

    return [part.strip() for part in value.split(",") if part.strip()]


def ticket_secret_findings(
    items: list[OpsConsoleApp],
    read: Any,
    neighbour_secrets: Mapping[str, list[str]] | None = None,
) -> tuple[list[str], list[str]]:
    """`(errors, warnings)` — `read(name) -> str`는 root `.env` 값이다. 값은 어디에도 싣지 않고 키 이름·바이트 수만 말한다.

    - 비었으면 경고: 앱은 실시간 채널을 열지 않고 polling으로 돈다(설정 오류가 아니라 꺼진 상태).
    - 키 하나라도 32바이트 미만이거나 자리표시자(`<…>`)면 오류: common 검증기가 거부해 채널이 조용히 꺼진다.
    - 같은 호스트의 다른 앱 ticket 비밀이나 그 앱 발급자·검증자가 받는 다른 비밀(`neighbour_secrets[app]` = root `.env` 변수 이름)과
      같은 키가 있으면 오류: ticket은 브라우저에 보이므로 서명 키를 다른 경계 비밀과 나누면 안 된다(설계 §5.2·§13.2).
    """

    errors: list[str] = []
    warnings: list[str] = []
    empty: list[str] = []
    keys_by_source: dict[str, list[str]] = {}
    for item in items:
        source = ticket_secret_source(item)
        keys = split_ticket_keys(str(read(source) or ""))
        keys_by_source[source] = keys
        if not keys:
            empty.append(source)
            continue
        for index, key in enumerate(keys, start=1):
            size = len(key.encode("utf-8"))
            if key.startswith("<"):
                errors.append(f"root .env {source} key #{index} is a placeholder — generate a real secret (§4.3)")
            elif size < MIN_TICKET_SECRET_BYTES:
                errors.append(
                    f"root .env {source} key #{index} is {size} bytes — needs at least {MIN_TICKET_SECRET_BYTES} (§4.3)"
                )
    if empty:
        warnings.append(
            f"warning: root .env {', '.join(empty)} empty — those ops live channels stay off (polling fallback) "
            "(docs/ops-console-prerequisites.md §4.3)"
        )
    sources = list(keys_by_source)
    for i, left in enumerate(sources):
        for right in sources[i + 1:]:
            if set(keys_by_source[left]) & set(keys_by_source[right]):
                errors.append(f"root .env {left} and {right} share a key — one ticket secret per app (§4.3)")
    for item in items:
        source = ticket_secret_source(item)
        keys = set(keys_by_source.get(source) or ())
        if not keys:
            continue
        for name in (neighbour_secrets or {}).get(item.app, []):
            if name == source:
                continue
            other = str(read(name) or "").strip()
            if other and keys & {other, *split_ticket_keys(other)}:
                errors.append(f"root .env {source} reuses the value of {name} — the ticket key must be its own secret (§4.3)")
    return errors, warnings


def neighbour_secret_names(compose_services: Mapping[str, Any]) -> list[str]:
    """compose 서비스 env 전체가 참조하는 비밀 같은 root `.env` 변수 이름(ticket 키 제외).

    그 앱 발급자·검증자의 비밀(관리자 proxy·세션)만이 아니라 같은 호스트 다른 앱의 비밀과도 같으면 안 된다 — 전체를 본다.
    """

    names: list[str] = []
    for service in compose_services:
        environment = (compose_services.get(service) or {}).get("environment") or {}
        values = environment.values() if isinstance(environment, dict) else environment
        for value in values:
            for name in re.findall(r"\$\{([A-Z_][A-Z0-9_]*)", str(value)):
                if name.startswith(ENV_TICKET_SECRET) or _SECRET_NAME.search(name) is None or name in names:
                    continue
                names.append(name)
    return names


def query_gateway_allowed_sources(config: Mapping[str, Any]) -> list[str]:
    """질의 gateway의 출발지 허용 목록 — loopback, 그리고 Prometheus 호스트가 아닌 앱 호스트의 addr(`hosts:` 순서)."""

    home = registry.target_hosts(PROMETHEUS_TARGET, config)
    remote = {app_host(item, config) for item in apps(config)} - set(home)
    hosts = config["hosts"]
    return ["127.0.0.1", *(str(hosts[name]["addr"]) for name in hosts if name in remote)]


_REFERENCE: Final = re.compile(r"\$\{([A-Z_][A-Z0-9_]*):-(.*)\}")


def source_variables(item: OpsConsoleApp, config: Mapping[str, Any]) -> list[str]:
    """derived env가 참조하는 root `.env` 변수 이름들(렌더할 때 읽을 것)."""

    names: list[str] = []
    for value in (*derived_environment(item, config).values(), *ticket_environment(item).values()):
        while match := _REFERENCE.fullmatch(value):
            if match.group(1) not in names:
                names.append(match.group(1))
            value = match.group(2)
    return names


def render_dotenv(item: OpsConsoleApp, config: Mapping[str, Any], root_env: Mapping[str, str]) -> list[str]:
    """외부 project(또는 Manager compose 밖의 호스트 compose)에 붙일 `KEY=value` 줄.

    compose 보간(`${VAR:-기본값}`)을 root `.env`(`root_env`)로 compose와 같은 규칙(비었으면 기본값)으로 푼다. 비밀
    (`SECRET_KEYS`)은 **값을 싣지 않고** 주석 줄로 원천 키와 설정 여부만 가리킨다 — 화면·로그·셸 기록에 토큰이 남지 않는다.
    운영자는 그 키를 root `.env`에서 직접 옮긴다.
    """

    lines: list[str] = []
    for key, value in (*derived_environment(item, config).items(), *ticket_environment(item).items()):
        match = _REFERENCE.fullmatch(value)
        source = match.group(1) if match else None
        if key in SECRET_KEYS:
            state = "set" if source and root_env.get(source, "").strip() else "EMPTY"
            lines.append(f"# {key}=<root .env {source}: {state} — 값은 출력하지 않는다>")
            continue
        while match := _REFERENCE.fullmatch(value):
            value = root_env.get(match.group(1), "") or match.group(2)
        lines.append(f"{key}={value}")
    return lines


#: 옛 앱 전용 ticket 비밀 키 → 정본 키. 옛 키에 값이 있는데 정본이 비면 실시간 채널이 꺼진다(`targets validate` 경고).
TICKET_MIGRATION: Final = (("KOR_TRAVEL_CONCIERGE_OPS_LIVE_TICKET_SECRET", "KT_OPS_LIVE_TICKET_SECRET_CONCIERGE"),)


def telegram_migration_warnings(read: Any) -> list[str]:
    """`read(name) -> str`(root `.env` 값)로 이전 누락과 남은 퇴역 키를 찾는다. 값은 싣지 않고 키 이름만 말한다."""

    warnings: list[str] = []
    for old, new in TELEGRAM_MIGRATION:
        if str(read(old) or "").strip() and not str(read(new) or "").strip():
            warnings.append(
                f"warning: root .env has {old} but {new} is empty — ops alerts (apps + plane watchdog) are off "
                "until it is set (ADR-73, docs/ops-console-prerequisites.md §5.1)"
            )
    for old, new in TICKET_MIGRATION:
        if str(read(old) or "").strip() and not str(read(new) or "").strip():
            warnings.append(
                f"warning: root .env has {old} but {new} is empty — move the value (nothing reads the old key; "
                "docs/ops-console-prerequisites.md §4.3)"
            )
    for retired, canonical in RETIRED_TELEGRAM_KEYS:
        if str(read(retired) or "").strip():
            state = "set" if str(read(canonical) or "").strip() else "EMPTY — ops alerts are off until it is set"
            warnings.append(
                f"warning: root .env still has retired {retired} — nothing reads it; {canonical} is canonical ({state}). "
                "Remove the line (ADR-73, docs/ops-console-prerequisites.md §5.1)"
            )
    return warnings
