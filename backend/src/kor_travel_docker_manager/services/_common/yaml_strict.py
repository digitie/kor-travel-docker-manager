# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Youn-sok Choi (digitie)
# ruff: noqa: E501
# Origin: kor-travel-docker-manager@917126a backend/src/kor_travel_docker_manager/services/yaml_strict.py
# Derived-From: UniqueKeySafeLoader, load_yaml_rejecting_duplicate_keys
# Modified: 2026-12-17 — 앱 설명을 걷어내고 bytes 입력과 공개 이름(`load_strict`)을 더했다.
#           2026-12-18 — 파일 객체 입력을 먼저 읽어 TAB 검사가 스트림을 소비하지 않게 했다.
"""중복 키를 거부하는 YAML 로더(extra `yaml`).

PyYAML의 `safe_load`는 매핑에 같은 키가 두 번 있으면 조용히 뒤엣것으로 덮어쓴다. 사람이 손으로
고치는 설정 파일(배포 대상 목록·원천 manifest)에서 중복 키는 실수의 신호이고, 조용한 덮어쓰기는
diff를 읽기 전에는 보이지 않는다. 이 로더는 중복 키와 hash할 수 없는 키를 `ConstructorError`로
거부한다(fail-closed). 병합 키(`<<`)는 `flatten_mapping`이 먼저 펼치므로 병합으로 들어온 키와
직접 쓴 키가 겹쳐도 중복이다. 서로 다른 매핑을 병합해 키가 겹쳐도 같다. 같은 매핑을 거듭 병합하는
것(`<<: [*a, *a]`)은 PyYAML 6.0.4부터 한 번만 펼치므로 통과한다. 한 매핑에 `<<`를 두 번 쓰는 것도 거부한다(PyYAML 6.0.4부터 앞엣것을
조용히 버린다).

가능하면 C 파서(`CSafeLoader`)를 쓴다. 다만 literal TAB이 든 문서는 두 파서의 허용 범위가 달라
순수 Python 파서로 읽는다. 파싱 오류를 다른 로더로 다시 시도하지 않는다. bytes 입력도 같은
규칙이다(Manager 원본은 bytes를 항상 Python 파서로 읽었다 — 오류 문구·위치 표기가 다를 수 있다).

신뢰할 수 없는 입력: 병합 키(`<<`)는 alias를 겹쳐 쓰면 펼친 쌍 수가 단계마다 두 배로 는다
(470바이트 문서가 5초 이상). 문서 하나에서 병합으로 펼친 쌍이 `max_merged_pairs`(기본 10,000)를
넘으면 `ConstructorError`로 멈춘다. PyYAML 6.0.4부터는 같은 쌍을 한 번만 펼쳐 이 폭증이 없지만
서로 다른 쌍은 여전히 쌓이므로 상한을 유지한다. 일반 alias 폭탄("billion laughs")은 PyYAML이 같은 객체를
공유하므로 메모리는 늘지 않지만, 결과를 직렬화하는 쪽은 그만큼 커진다 — 신뢰할 수 없는 입력은
크기 상한을 호출자가 먼저 건다.
"""

from __future__ import annotations

from typing import IO, Any

import yaml

__all__ = [
    "DEFAULT_MAX_MERGED_PAIRS",
    "UniqueKeySafeLoader",
    "load_strict",
    "load_yaml_rejecting_duplicate_keys",
]

#: 문서 하나에서 병합 키(`<<`)로 펼칠 수 있는 매핑 쌍의 상한.
DEFAULT_MAX_MERGED_PAIRS = 10_000


class _MergeBudget:
    """병합으로 펼친 쌍을 세고 상한을 넘으면 멈춘다. loader 인스턴스마다 하나."""

    max_merged_pairs = DEFAULT_MAX_MERGED_PAIRS
    _merged_pairs = 0

    def flatten_mapping(self, node: yaml.MappingNode) -> None:
        merge_keys = sum(1 for key, _ in node.value if key.tag == "tag:yaml.org,2002:merge")
        if merge_keys > 1:
            raise yaml.constructor.ConstructorError(
                "while constructing a mapping",
                node.start_mark,
                "found duplicate key '<<'",
                node.start_mark,
            )
        own_pairs = len(node.value) - merge_keys
        super().flatten_mapping(node)  # type: ignore[misc]
        self._merged_pairs += max(0, len(node.value) - own_pairs)
        if self._merged_pairs > self.max_merged_pairs:
            raise yaml.constructor.ConstructorError(
                "while constructing a mapping",
                node.start_mark,
                f"merge keys expanded more than {self.max_merged_pairs} pairs",
                node.start_mark,
            )


class UniqueKeySafeLoader(_MergeBudget, yaml.SafeLoader):
    """`yaml.SafeLoader` + 중복 매핑 키 거부. `yaml.load(text, Loader=...)`에 직접 줄 수 있다."""


class _UniqueKeyFastSafeLoader(_MergeBudget, getattr(yaml, "CSafeLoader", yaml.SafeLoader)):  # type: ignore[misc]
    pass


def _construct_unique_mapping(
    loader: yaml.SafeLoader, node: yaml.MappingNode, deep: bool = False
) -> dict[Any, Any]:
    loader.flatten_mapping(node)
    mapping: dict[Any, Any] = {}
    for key_node, value_node in node.value:
        key = loader.construct_object(key_node, deep=deep)
        try:
            duplicate = key in mapping
        except TypeError as exc:
            raise yaml.constructor.ConstructorError(
                "while constructing a mapping",
                node.start_mark,
                "found an unhashable mapping key",
                key_node.start_mark,
            ) from exc
        if duplicate:
            raise yaml.constructor.ConstructorError(
                "while constructing a mapping",
                node.start_mark,
                f"found duplicate key {key!r}",
                key_node.start_mark,
            )
        mapping[key] = loader.construct_object(value_node, deep=deep)
    return mapping


for _loader in (UniqueKeySafeLoader, _UniqueKeyFastSafeLoader):
    _loader.add_constructor(
        yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _construct_unique_mapping
    )


def load_strict(
    source: str | bytes | IO[str] | IO[bytes],
    *,
    max_merged_pairs: int = DEFAULT_MAX_MERGED_PAIRS,
) -> Any:
    """YAML 문서 하나를 읽되 중복 매핑 키를 거부한다. 문서가 둘 이상이면 `ComposerError`다.

    `source`는 `str`·`bytes` 또는 `read()`가 있는 파일 객체(text·binary)다. 파일 객체는 한 번
    끝까지 읽어 문자열·bytes로 바꾼 뒤 같은 규칙으로 파싱한다 — TAB 검사가 스트림을 소비해
    빈 문서(`None`)를 돌려주던 문제(1.8.0 전)를 막는다. 스트림을 되감지 않으므로 호출 뒤
    위치는 끝이다.

    `max_merged_pairs=0`이면 병합 키 자체를 쓰지 못한다(펼친 쌍이 하나라도 생기면 거부).
    """
    if type(max_merged_pairs) is not int or max_merged_pairs < 0:
        raise ValueError("max_merged_pairs는 0 이상의 정수여야 합니다.")
    if not isinstance(source, (str, bytes)):
        read = getattr(source, "read", None)
        if not callable(read):
            raise TypeError("source는 str·bytes 또는 read()가 있는 파일 객체여야 합니다.")
        source = read()
        if not isinstance(source, (str, bytes)):
            raise TypeError("파일 객체의 read()는 str 또는 bytes를 돌려줘야 합니다.")
    text_has_tab = b"\t" in source if isinstance(source, bytes) else "\t" in source
    loader_class = UniqueKeySafeLoader if text_has_tab else _UniqueKeyFastSafeLoader
    loader = loader_class(source)
    loader.max_merged_pairs = max_merged_pairs
    try:
        return loader.get_single_data()
    finally:
        loader.dispose()


#: Manager 원천의 이름. 이관하는 호출부가 이름을 바꾸지 않아도 되게 남긴다.
load_yaml_rejecting_duplicate_keys = load_strict
