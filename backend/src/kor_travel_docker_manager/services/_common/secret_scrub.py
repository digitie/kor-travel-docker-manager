# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Youn-sok Choi (digitie)
# ruff: noqa: E501
# Origin: kor-travel-docker-manager@ee715065 backend/src/kor_travel_docker_manager/services/secret_scrub.py
# Derived-From: SENSITIVE_KEY_PARTS, URL_USERINFO_RE, is_sensitive_key, redact_value_credentials,
#   redact_secret_text, redact_structure
# Modified: 2026-12-18 — `.env` 읽기(python-dotenv)·Manager 고유 key 조각·파생 토큰을 걷어내고 key 조각·
#   치환 문자열·최소 길이를 인자로 받는다. 값 변형(SQL `''`·JSON escape·percent-encoding)을 더하고
#   여러 번 쓰는 호출자를 위해 미리 계산한 `SecretScrubber`를 둔다. URL 비밀번호 규칙은 `://`에서
#   시작해 scheme 앞에 글자가 붙은 꼴도 가린다(Manager 예전 규칙의 가림 범위).
"""알려진 비밀 **값**으로 가리는 스크러버(표준 라이브러리만).

`ops.redaction`이 모양(이름=값·헤더·토큰 형식)으로 가린다면, 이 모듈은 프로세스 환경·`.env`에 실제로
있는 비밀 값을 그대로 찾아 지운다. 실패 출력(명령 stderr·psql 에코·예외 문장)처럼 모양이 정해지지
않은 텍스트에서 이름 없이 나타나는 비밀을 잡는다. 두 방식은 보완 관계다 — 함께 쓴다.

규칙:

1. 이름이 민감한 key 조각(`DEFAULT_SENSITIVE_KEY_PARTS`, 대소문자 무시 부분 문자열)에 걸리는 환경
   값 — 길이 `min_length`(기본 4) 이상. 한 key가 여러 값을 가질 수 있어(프로세스 환경과 `.env`가
   다름) 쌍의 목록도 받는다.
2. 그 값의 흔한 변형: SQL 리터럴 `'`→`''`, JSON 문자열 escape, percent-encoding(`quote`·`quote_plus`).
3. 호출자가 넘기는 추가 값(실행마다 만드는 비밀처럼 환경에 없는 것).
4. URL userinfo의 비밀번호 구간(scheme 뒤 `사용자:비밀번호@`) — 이름과 무관하게.

빠져나가는 것: 환경에 없거나 이름이 조각에 걸리지 않는 비밀, base64 등 다른 변형, 잘린 조각,
`min_length` 미만 값. `.env` 읽기는 호출자가 한다(예: python-dotenv `dotenv_values`) — 읽지 못하면
원문을 내지 않는 쪽(fail closed)을 호출자가 고른다.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Mapping
from typing import TypeAlias
from urllib.parse import quote, quote_plus

__all__ = [
    "DEFAULT_SENSITIVE_KEY_PARTS",
    "MINIMUM_SECRET_LENGTH",
    "REDACTED",
    "SecretEnvironment",
    "SecretScrubber",
    "is_sensitive_env_name",
    "redact_url_password",
    "scrub_structure",
    "scrub_text",
]

REDACTED = "<redacted>"
MINIMUM_SECRET_LENGTH = 4
#: 환경 변수 이름의 민감 조각(대문자 비교). 과다 가림은 안전한 방향이다 — 숫자 설정
#: (`..._API_KEY_CACHE_TTL_S`)·공개용 `NEXT_PUBLIC_*_API_KEY` 값도 함께 가려진다. `_KEY` 전체는
#: 넣지 않는다(`*_REQUIRE_KEY=true` 같은 플래그 값이 출력 전체에서 치환된다). 앱 고유 이름은
#: `key_parts`에 더한다.
DEFAULT_SENSITIVE_KEY_PARTS: tuple[str, ...] = (
    "PASSWORD",
    "PASSWD",
    "SECRET",
    "TOKEN",
    "ACCESS_KEY",
    "PRIVATE_KEY",
    "API_KEY",
    "APIKEY",
    "SERVICE_KEY",
    "CREDENTIAL",
)

# 일치는 scheme 머리가 아니라 `://`에서 시작한다 — 바로 앞 한 글자가 scheme 글자(`[A-Za-z0-9+.-]`)면
# 된다. scheme 앞에 글자가 붙은 꼴(compose 기본값 `${DB_URL:-postgres://…}`, 붙여 쓴 인자
# `-dpostgresql://…`, `1postgres://…`)과 32자를 넘는 scheme 꼴 글자 줄도 가린다. scheme 글자는 바꾸지
# 않으므로 일치에 넣지 않는다. `://`는 `/`를 품고 사용자·비밀번호 구간은 `/`에서 끝나므로 시작점마다
# 읽는 구간이 겹치지 않는다(선형, 64 KiB 시험). 사용자 이름은 비어도 되고(`redis://:pw@`), 비밀번호는
# authority 안 마지막 `@`까지다(`#`·`@` 포함).
_URL_USERINFO = re.compile(r"(?P<head>(?<=[A-Za-z0-9+.\-])://[^:/?#@\s]*:)(?P<password>[^/?\s]*)@")
_PERCENT = re.compile(r"%[0-9A-F]{2}")

#: 가릴 원천. key 하나가 여러 값을 가질 수 있어 쌍의 목록도 받는다.
SecretEnvironment: TypeAlias = Mapping[str, str | None] | Iterable[tuple[str, str | None]]


def is_sensitive_env_name(key: str, parts: Iterable[str] = DEFAULT_SENSITIVE_KEY_PARTS) -> bool:
    """환경 변수 이름이 비밀을 담는 이름인가(대문자로 바꿔 조각을 부분 문자열로 찾는다)."""
    upper = key.upper()
    return any(part.upper() in upper for part in parts)


def redact_url_password(value: str, replacement: str = REDACTED) -> str:
    """값 안 URL userinfo의 비밀번호 구간만 가린다(`..._BASE_URL`은 읽을 수 있게 둔다).

    한계: 인코딩하지 않은 `/`·`?`가 든 비밀번호는 그 앞까지만 비밀번호로 본다."""
    if "://" not in value:
        return value
    return _URL_USERINFO.sub(lambda m: f"{m.group('head')}{replacement}@", value)


def _variants(value: str) -> set[str]:
    out = {value}
    if "'" in value:
        out.add(value.replace("'", "''"))
    escaped = json.dumps(value, ensure_ascii=False)[1:-1]
    out.add(escaped)
    out.add(json.dumps(value)[1:-1])
    for encoded in (quote(value, safe=""), quote(value), quote_plus(value, safe="")):
        out.add(encoded)
        out.add(_PERCENT.sub(lambda m: m.group(0).lower(), encoded))
    return out


class SecretScrubber:
    """비밀 값 목록을 한 번 계산해 두고 여러 텍스트·구조에 쓴다. `repr`에 값이 나오지 않는다."""

    def __init__(
        self,
        environment: SecretEnvironment = (),
        *,
        extra_values: Iterable[str] = (),
        key_parts: Iterable[str] = DEFAULT_SENSITIVE_KEY_PARTS,
        replacement: str = REDACTED,
        min_length: int = MINIMUM_SECRET_LENGTH,
    ) -> None:
        if type(min_length) is not int or min_length < 1:
            raise ValueError("min_length는 1 이상의 정수여야 합니다.")
        if not isinstance(replacement, str):
            raise TypeError("replacement는 문자열이어야 합니다.")
        parts = tuple(key_parts)
        pairs = environment.items() if isinstance(environment, Mapping) else environment
        values: set[str] = set()
        for key, value in pairs:
            if (
                isinstance(key, str)
                and isinstance(value, str)
                and len(value) >= min_length
                and is_sensitive_env_name(key, parts)
            ):
                values.add(value)
        values.update(
            value for value in extra_values if isinstance(value, str) and len(value) >= min_length
        )
        variants = {variant for value in values for variant in _variants(value)}
        variants = {v for v in variants if len(v) >= min_length and v != replacement}
        self._replacement = replacement
        self._count = len(values)
        self._variants = tuple(sorted(variants, key=len, reverse=True))

    def __repr__(self) -> str:
        return f"SecretScrubber(values={self._count})"

    def text(self, text: str) -> str:
        """텍스트에서 알려진 비밀 값(변형 포함)과 URL userinfo 비밀번호를 가린다."""
        if self._variants:
            text = self._mask(text)
        return redact_url_password(text, self._replacement)

    def _mask(self, text: str) -> str:
        # 모든 출현(겹침 포함)의 구간을 모아 합친 뒤 한 번에 바꾼다 — 겹친 두 비밀
        # (`abcd1234`·`1234wxyz`)의 꼬리가 남지 않는다.
        spans: list[tuple[int, int]] = []
        for variant in self._variants:
            start = text.find(variant)
            while start >= 0:
                spans.append((start, start + len(variant)))
                start = text.find(variant, start + 1)
        if not spans:
            return text
        spans.sort()
        out: list[str] = []
        last = 0
        cur_start, cur_end = spans[0]
        for start, end in spans[1:]:
            if start <= cur_end:
                cur_end = max(cur_end, end)
                continue
            out.append(text[last:cur_start])
            out.append(self._replacement)
            last = cur_end
            cur_start, cur_end = start, end
        out.append(text[last:cur_start])
        out.append(self._replacement)
        out.append(text[cur_end:])
        return "".join(out)

    def structure(self, value: object) -> object:
        """dict·list·tuple·set 안의 문자열·bytes 잎과 문자열 키를 가린다.

        중첩 모양은 그대로 둔다(tuple은 list, set·frozenset은 같은 종류). bytes는 UTF-8
        (`surrogateescape`)로 읽어 가린 뒤 다시 bytes로 만든다."""
        if isinstance(value, str):
            return self.text(value)
        if isinstance(value, bytes):
            return self.text(value.decode("utf-8", "surrogateescape")).encode(
                "utf-8", "surrogateescape"
            )
        if isinstance(value, Mapping):
            return {
                (self.text(key) if isinstance(key, str) else key): self.structure(item)
                for key, item in value.items()
            }
        if isinstance(value, (list, tuple)):
            return [self.structure(item) for item in value]
        if isinstance(value, (set, frozenset)):
            # set 원소는 hash 가능해야 한다 — tuple은 tuple로 되돌린다.
            return type(value)(_hashable(self.structure(item)) for item in value)
        return value


def _hashable(value: object) -> object:
    if isinstance(value, list):
        return tuple(_hashable(item) for item in value)
    return value


def scrub_text(
    text: str,
    environment: SecretEnvironment,
    *,
    extra_values: Iterable[str] = (),
    key_parts: Iterable[str] = DEFAULT_SENSITIVE_KEY_PARTS,
    replacement: str = REDACTED,
) -> str:
    """한 번 쓰는 편의 함수. 여러 번 쓰면 `SecretScrubber`를 만들어 둔다."""
    return SecretScrubber(
        environment, extra_values=extra_values, key_parts=key_parts, replacement=replacement
    ).text(text)


def scrub_structure(
    value: object,
    environment: SecretEnvironment,
    *,
    extra_values: Iterable[str] = (),
    key_parts: Iterable[str] = DEFAULT_SENSITIVE_KEY_PARTS,
    replacement: str = REDACTED,
) -> object:
    """구조 전체를 한 번 계산한 값 목록으로 가린다."""
    return SecretScrubber(
        environment, extra_values=extra_values, key_parts=key_parts, replacement=replacement
    ).structure(value)
