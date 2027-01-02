"""실패 출력과 조회 응답에서 비밀을 가리는 스크러버 하나(ADR-51 잃는 보장 G).

실패는 원인 원문을 싣고 다니고, 비밀은 출력 경계(CLI stderr, API 오류 본문, M05 driver)에서 한 번
가린다. 값 기반 가림 자체는 Common `secret_scrub`(`services/_common/secret_scrub.py` 사본 —
이 모듈이 원천이었다)이 한다. 규칙:

1. 민감한 key 이름(Common 기본 조각 + Manager 고유 `PLANNER_KEY`·`BROWSER_KEY`)으로 선언된 값 — 길이
   4 이상. 흔한 변형(SQL 리터럴 `'`→`''`, JSON 문자열 escape, percent-encoding)도 함께 가린다.
2. 값 안의 URL userinfo 비밀번호(`scheme://user:password@`). 지도 인증 DB는 URL 전체를 1번에서 가린다.
3. 호출자가 넘기는 추가 값(M05가 실행마다 만드는 비밀처럼 `.env`에 없는 것)과 Manager가 실행 직전에
   파생하는 값(조사·공개보강 토큰의 SHA-256 검증값).

원천은 프로세스 환경과 `.env`다(이 모듈이 읽는다 — Common은 읽지 않는다). 한 key가 여러 값을 가질
수 있어 모두 가린다 — compose는 프로세스 환경을 `.env`보다 앞세우고, 재구축은 `.env`를 보간하지 않은
원문으로 읽는다. `.env`를 읽지 못하면 원문을 내지 않는다. 이 규칙에 걸리지 않는 비밀 — `.env`·환경에
없거나, 이름이 목록에 걸리지 않거나, 다른 변형(base64, compose `$$`)이거나, 잘린 조각(psql이 긴 문장을
줄여 되풀이하는 `LINE 1: ...`, tail 경계에서 잘린 여러 줄 값)이거나, 4자 미만인 값 — 은 빠져나갈 수
있다. 그것이 잃는 보장 G의 남은 모양이다.
"""

from __future__ import annotations

import hashlib
import os
import re
from collections.abc import Iterable, Mapping
from pathlib import Path

from dotenv import dotenv_values

from kor_travel_docker_manager.services._common.secret_scrub import (
    DEFAULT_SENSITIVE_KEY_PARTS,
    REDACTED,
    SecretEnvironment,
    SecretScrubber,
    is_sensitive_env_name,
    redact_url_password,
)

__all__ = [
    "REDACTED",
    "SENSITIVE_KEY_PARTS",
    "SecretEnvironment",
    "is_sensitive_key",
    "load_secret_environment",
    "redact_secret_text",
    "redact_structure",
    "redact_value_credentials",
    "scrub_failure_structure",
    "scrub_failure_text",
]

# Common 기본 조각(`PASSWORD`·`SECRET`·`TOKEN`·`API_KEY`·`SERVICE_KEY`·`CREDENTIAL` …)에 Manager가 띄우는
# 앱의 고유 이름 조각을 더한다. 과다 가림은 안전한 방향이므로 의심스러우면 포함한다.
_AUTH_DB_KEY_PART = "_AUTH_DATABASE_URL"
SENSITIVE_KEY_PARTS: tuple[str, ...] = (
    *DEFAULT_SENSITIVE_KEY_PARTS,
    _AUTH_DB_KEY_PART,
    # PinVi 예약 알림 planner 공유 키(`PINVI_TELEGRAM_PLANNER_KEY`) — 위 어느 조각에도 걸리지 않아 inspect env·실패
    # 출력에 원문이 나갈 뻔했다(2026-11-24). `_KEY` 전체로 넓히지 않는 이유: 이름이 `_KEY`로 끝나는 플래그의
    # 값(`true`)이 실패 출력 전체에서 치환된다. compose의 `*_KEY` 이름이 이 규칙에 걸리는지는
    # `test_every_compose_key_name_is_sensitive_unless_declared_public`이 본다.
    "PLANNER_KEY",
    "ENCRYPTION_KEY",
    # Concierge UI 브라우저 지도 키(`KTC_VWORLD_BROWSER_KEY`, Concierge T-212) — 옛 이름 `NEXT_PUBLIC_VWORLD_SERVICE_KEY`는
    # `SERVICE_KEY`에 걸렸지만 새 이름은 어느 조각에도 걸리지 않는다(2026-11-26). 브라우저로 가는 공개 값이어도
    # Manager 화면·로그에는 원문을 싣지 않는다.
    "BROWSER_KEY",
    # 내 차를 쓸 수 있는 계정의 이메일(`PINVI_BLUELINK_ALLOWED_EMAILS`). 비밀은 아니지만 개인정보다.
    "ALLOWED_EMAILS",
)

#: Compose 실행 직전에 SHA-256 검증값을 파생하는 조사·공개보강 토큰. 파생값은 원본 환경에 없다.
_DERIVED_DIGEST_KEYS = frozenset(
    {"PINVI_KOR_TRAVEL_MAP_AI_RESEARCH_TOKEN", "PINVI_KOR_TRAVEL_MAP_ENRICHMENT_TOKEN"}
)


# Common 1.9.0도 붙여 쓴 인자와 긴 scheme의 비밀번호를 가린다. Manager는 기존 규칙을 한 번 더 적용한다.
_LEGACY_URL_USERINFO = re.compile(
    r"(?P<scheme>[a-zA-Z][a-zA-Z0-9+.\-]*://)(?P<user>[^:/?#@\s]+):(?P<password>[^@/?#\s]+)@"
)


def _redact_legacy_url_password(value: str) -> str:
    if "://" not in value:
        return value
    return _LEGACY_URL_USERINFO.sub(
        lambda m: f"{m.group('scheme')}{m.group('user')}:{REDACTED}@", value
    )


class _ManagerScrubber(SecretScrubber):
    """Common 가림 뒤에 예전 URL userinfo 규칙을 더한다(`structure`도 이 `text`를 쓴다)."""

    def text(self, text: str) -> str:
        return _redact_legacy_url_password(super().text(text))


def is_sensitive_key(key: str) -> bool:
    return is_sensitive_env_name(key, SENSITIVE_KEY_PARTS)


def redact_value_credentials(value: str) -> str:
    """값 안의 `scheme://user:password@` 비밀번호 구간을 가린다."""

    return _redact_legacy_url_password(redact_url_password(value, REDACTED))


def _pairs(environment: SecretEnvironment) -> list[tuple[str, str | None]]:
    return list(environment.items() if isinstance(environment, Mapping) else environment)


def _scrubber(environment: SecretEnvironment, extra_values: Iterable[str]) -> SecretScrubber:
    pairs = _pairs(environment)
    derived = [
        # 프로세스와 파일에 서로 다른 원문이 있으면 두 검증값을 모두 가린다.
        hashlib.sha256(value.encode()).hexdigest()
        for key, value in pairs
        if key in _DERIVED_DIGEST_KEYS and isinstance(value, str) and value and value.isascii()
    ]
    # 환경 파일은 원문, Compose 렌더는 달러를 두 번 쓴다. 어느 쪽을 읽어도 양쪽 DSN 전체를 가린다.
    for key, value in pairs:
        if isinstance(value, str) and "$" in value and _AUTH_DB_KEY_PART in key.upper():
            derived.extend((value.replace("$", "$$"), value.replace("$$", "$")))
    return _ManagerScrubber(
        pairs,
        extra_values=(*extra_values, *derived),
        key_parts=SENSITIVE_KEY_PARTS,
        replacement=REDACTED,
    )


def redact_secret_text(
    text: str,
    environment: SecretEnvironment,
    extra_values: Iterable[str] = (),
) -> str:
    """임의 텍스트에서 비밀 값과 URL userinfo 비밀번호를 가린다(규칙은 모듈 docstring)."""

    return _scrubber(environment, extra_values).text(text)


def load_secret_environment(env_path: str | Path) -> list[tuple[str, str | None]]:
    """프로세스 환경과 `.env`의 key·값 쌍을 **합치지 않고** 모은다.

    합치면 한쪽 값이 사라진다. compose는 프로세스 환경을 앞세우고 스크러버가 `.env`를 앞세우면, 둘이
    다를 때 compose가 실제로 쓴 값이 가려지지 않는다. `.env`는 보간한 값(`A_PASSWORD=${B}`)과 원문을
    둘 다 본다 — 재구축은 보간하지 않은 원문을 psql·컨테이너에 넘긴다(적대 리뷰 G-2 F2·F3).

    `.env`가 없으면 가릴 것도 없다(개발 checkout). 있는데 읽지 못하면(권한, 인코딩) 예외를 그대로
    올린다 — 호출자는 원문을 내지 않는다.
    """

    return [
        *os.environ.items(),
        *dotenv_values(env_path).items(),
        *dotenv_values(env_path, interpolate=False).items(),
    ]


_WITHHELD = (
    "failure detail withheld: .env could not be read for redaction "
    "(run as a user who can read it, usually root, to see the cause)"
)


def redact_structure(
    value: object,
    environment: SecretEnvironment,
    extra_values: Iterable[str] = (),
) -> object:
    """dict·list·tuple·set 안의 문자열·bytes 잎과 문자열 키를 가린다. 중첩 모양은 그대로 둔다(tuple은 list).

    키도 가리므로 가린 키 둘이 같은 `<redacted>`가 되면 한쪽 항목이 사라진다 — 출력용 구조에만 쓴다."""

    return _scrubber(environment, extra_values).structure(value)


def scrub_failure_structure(
    value: object,
    env_path: str | Path,
    extra_values: Iterable[str] = (),
) -> object:
    """오류 본문·명령 결과 같은 구조 전체를 한 번 읽은 환경으로 가린다.

    `.env`를 읽지 못하면 문자열 잎마다 원문 대신 그 사실을 둔다(모양은 유지).
    """

    try:
        environment = load_secret_environment(env_path)
    except (OSError, UnicodeError):
        return _withhold_structure(value)
    return redact_structure(value, environment, extra_values)


def _withhold_structure(value: object) -> object:
    # 정상 경로(`SecretScrubber.structure`)가 가리는 잎(문자열·bytes·set 원소)은 여기서도 모두 숨긴다.
    if isinstance(value, str):
        return _WITHHELD
    if isinstance(value, bytes):
        return _WITHHELD.encode()
    if isinstance(value, Mapping):
        return {key: _withhold_structure(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_withhold_structure(item) for item in value]
    if isinstance(value, (set, frozenset)):
        return type(value)(_hashable(_withhold_structure(item)) for item in value)
    return value


def _hashable(value: object) -> object:
    # set 원소는 hash 가능해야 한다 — 숨긴 tuple(list로 돌아온다)은 tuple로 되돌린다.
    if isinstance(value, list):
        return tuple(_hashable(item) for item in value)
    return value


def scrub_failure_text(
    text: str,
    env_path: str | Path,
    extra_values: Iterable[str] = (),
) -> str:
    """실패 원문에서 비밀을 가린다. `.env`를 읽지 못하면 원문 대신 그 사실만 돌려준다."""

    try:
        environment = load_secret_environment(env_path)
    except (OSError, UnicodeError):
        return _WITHHELD
    return redact_secret_text(text, environment, extra_values)
