"""PinVi `/admin/ops/pinvi/etl-summary` smoke 검증 모양(PinVi #915 계약).

PinVi #915가 `data.pinvi`(PinVi Dagster 등록부 절)를 걷어 내고 공용 `{ops}` 카탈로그로 옮겼다.
옛 validator가 그 절을 요구해 2026-12-18 n150 pinned rebuild가 smoke에서 멈췄다.
"""

from __future__ import annotations

from typing import Any

import pytest

from kor_travel_docker_manager.services import c6c_deployment as c6c


def _map_section() -> dict[str, Any]:
    return {
        "status": "ok",
        "dagster_status": "ok",
        "checked_at": "2026-12-18T14:41:00+00:00",
        "run_counts": {"SUCCESS": 3},
        "operations_by_status": {"done": 2, "failed": 0},
        "dagster_errors": [],
        "recent_runs": [],
        "recent_import_jobs": [],
        "errors": [],
    }


def _payload(**data: Any) -> dict[str, Any]:
    return {"data": {"generated_at": "2026-12-18T14:41:00+00:00", **data}}


def test_current_pinvi_shape_without_pinvi_section_passes() -> None:
    assert c6c._validate_pinvi_etl_summary(_payload(kor_travel_map=_map_section()))


@pytest.mark.parametrize("leftover", [{"status": "ok"}, None, "garbage"])
def test_leftover_pinvi_section_is_ignored(leftover: Any) -> None:
    # 옛 PinVi로 되돌리는 회전(rollback)도 같은 smoke를 지나야 한다 — 남은 절은 무시한다.
    payload = _payload(kor_travel_map=_map_section(), pinvi=leftover)
    assert c6c._validate_pinvi_etl_summary(payload)


@pytest.mark.parametrize(
    "mutate",
    [
        lambda d: d.pop("kor_travel_map"),
        lambda d: d.pop("generated_at"),
        lambda d: d["kor_travel_map"].update(status="broken"),
        lambda d: d["kor_travel_map"].update(operations_by_status={"weird": 1}),
        lambda d: d["kor_travel_map"].update(errors=[1]),
    ],
)
def test_map_section_is_still_validated(mutate: Any) -> None:
    payload = _payload(kor_travel_map=_map_section())
    mutate(payload["data"])
    assert not c6c._validate_pinvi_etl_summary(payload)


def test_non_envelope_is_rejected() -> None:
    assert not c6c._validate_pinvi_etl_summary({"error": {"code": "x", "message": "y"}})
    assert not c6c._validate_pinvi_etl_summary(None)
    assert not c6c._validate_pinvi_etl_summary({"data": []})
