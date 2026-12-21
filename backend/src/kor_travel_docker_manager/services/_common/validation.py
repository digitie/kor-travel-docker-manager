# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Youn-sok Choi (digitie)
"""요청 검증 오류에서 공개할 위치·종류·표준 안내만 새로 구성한다."""

from __future__ import annotations

import re
from collections.abc import Mapping
from types import UnionType
from typing import TYPE_CHECKING, Annotated, Any, Union, cast, get_args, get_origin

from pydantic_core import PydanticKnownError
from pydantic_core.core_schema import ErrorType

if TYPE_CHECKING:
    from starlette.requests import Request

_NAME = re.compile(r"[a-zA-Z_][a-zA-Z0-9_.-]{0,127}")
_LIMITS = ("gt", "ge", "lt", "le", "multiple_of", "min_length", "max_length")


def _message(kind: str, context: object) -> str:
    # msg에도 사용자 정의 검증기의 예외 원문이나 잘못된 태그 값이 들어갈 수 있다.
    limits = {}
    if isinstance(context, Mapping):
        for key in _LIMITS:
            value = context.get(key)
            if type(value) in (int, float):
                limits[key] = value
    try:
        return PydanticKnownError(cast(ErrorType, kind), limits).message()
    except (KeyError, TypeError, ValueError, OverflowError):
        return "요청 값이 올바르지 않습니다."


def _public_path(request: Request, parts: list[Any]) -> list[Any]:
    # 사전 값 검증이 실패하면 loc에 요청자가 붙인 키가 들어간다. 원본 본문을
    # 다시 읽지 않고 라우트의 모델 선언에서 사전이 시작되는 지점까지만 쓴다.
    route = request.scope.get("route")
    field = getattr(route, "body_field", None)
    annotation = getattr(getattr(field, "field_info", None), "annotation", None)
    for index, part in enumerate(parts[1:], 1):
        origin = get_origin(annotation)
        if origin is Annotated:
            annotation = get_args(annotation)[0]
            origin = get_origin(annotation)
        if origin in (UnionType, Union):
            choices = [item for item in get_args(annotation) if item is not type(None)]
            if any(get_origin(item) in (dict, Mapping) for item in choices):
                return parts[:index]
            if len(choices) != 1:
                break
            annotation = choices[0]
            origin = get_origin(annotation)
        if origin in (dict, Mapping) or annotation is dict:
            return parts[:index]
        if isinstance(part, int) and origin in (list, tuple, set):
            args = get_args(annotation)
            annotation = args[0] if args else None
        elif isinstance(part, str):
            fields = getattr(annotation, "model_fields", {})
            member = fields.get(part) or next((f for f in fields.values() if f.alias == part), None)
            annotation = getattr(member, "annotation", None)
        else:
            break
    return parts


def safe_validation_errors(
    errors: object,
    *,
    request: Request | None = None,
    stringify_indices: bool = False,
    public_extra_fields: frozenset[str] = frozenset(),
    public_value_errors: Mapping[str, str] | None = None,
) -> list[dict[str, Any]]:
    """원본·예외·URL을 제외한다. 미등록 키는 명시한 공개 필드명만 허용한다.

    public_value_errors에는 앱에서 정의한 사용자 검증 코드와 고정 안내만 등록한다.
    요청 본문이나 예외에서 가져온 문구를 넘기지 않는다.
    """
    if not isinstance(errors, (list, tuple)):
        return []
    result = []
    for error in errors:
        if not isinstance(error, Mapping):
            continue
        kind = error.get("type")
        public = (
            public_value_errors.get(kind)
            if public_value_errors and isinstance(kind, str) and _NAME.fullmatch(kind)
            else None
        )
        if not isinstance(kind, str) or not _NAME.fullmatch(kind):
            kind = "value_error"
        location = error.get("loc")
        parts = list(location) if isinstance(location, (list, tuple)) else []
        if kind == "extra_forbidden" and parts:
            if not isinstance(parts[-1], str) or parts[-1] not in public_extra_fields:
                parts.pop()
        if parts and parts[-1] == "[key]":
            del parts[-2:]
        if request is not None and parts and parts[0] == "body":
            parts = _public_path(request, parts)
        loc: list[str | int] = []
        for part in parts:
            if type(part) is int and 0 <= part <= 2**63 - 1:
                loc.append(str(part) if stringify_indices else part)
            elif isinstance(part, str) and _NAME.fullmatch(part):
                loc.append(part)
            else:
                break
        if public:
            result.append({"loc": loc, "type": "value_error", "msg": f"Value error, {public}"})
        else:
            result.append({"loc": loc, "type": kind, "msg": _message(kind, error.get("ctx"))})
    return result
