## 2026-12-18 — C6c PinVi ETL 요약 smoke를 PinVi #915 계약에 맞춤

- n150 Map b3368302 + PinVi 80718c94 pinned rebuild(`--prebuilt-only`)가 forward deploy 뒤
  `C6c pinvi_etl_summary canonical envelope smoke failed`로 멈췄다. 응답은 200이고 envelope도 정상이었지만,
  PinVi #915(d4865ba0)가 `data.pinvi` 절(PinVi Dagster 등록부)을 걷어 내고 공용 `{ops}/dagster/catalog`·`{ops}/panels`로
  옮겼는데 `_validate_pinvi_etl_summary`는 아직 그 절을 요구했다.
- validator는 이제 `generated_at`과 `kor_travel_map` 절만 검사한다. `data.pinvi`는 요구하지도 거부하지도 않는다
  (옛 PinVi로 되돌리는 회전도 같은 smoke를 지나야 한다). 그 절만 쓰던 등록부·asset·job·schedule·sensor 검사 함수 7개를 지웠다.
- 시험: `backend/tests/test_c6c_pinvi_etl_summary_shape.py`(새 모양 통과, 옛 모양 통과, Map 절 결함 거부, 비 envelope 거부).
- 다음: n150 Manager 재설치 → `run-pinned-rebuild-once <새 SHA> <새 경로> --prebuilt-only` 재실행.
