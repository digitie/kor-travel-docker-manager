"""기록·계약 검증용 ISO 8601 시각 읽기."""

from __future__ import annotations

import re
from datetime import datetime

# 날짜(기본·확장·주 표기) 뒤 구분자 하나, 그다음 24시. fromisoformat은 아무 글자나 구분자로 받는다.
_HOUR_24 = re.compile(r"[0-9]{4}-?(?:[0-9]{2}-?[0-9]{2}|W[0-9]{2}(?:-?[1-7])?).24", re.DOTALL)


def parse_iso_datetime(value: str) -> datetime:
    """`datetime.fromisoformat`과 같지만 24시를 ValueError로 거부한다.

    Python 3.14는 `24:00:00`을 다음 날 0시로 바꿔 받아들인다. 검증하는 쪽이 원문과 다른
    날짜를 조용히 쓰지 않도록 3.13까지의 동작을 유지한다.
    """
    if _HOUR_24.match(value):
        raise ValueError(f"hour must be in 0..23: {value!r}")
    return datetime.fromisoformat(value)
