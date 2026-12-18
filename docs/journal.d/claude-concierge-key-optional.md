## 2026-12-19 — concierge 암호화 key를 compose 선택값으로, activate-concierge가 필수 검사

- odroid(concierge 없음)에서 Manager 740309961 설치가 compose `${KOR_TRAVEL_CONCIERGE_CREDENTIAL_ENCRYPTION_KEY:?…}`
  때문에 멈췄다. compose는 파일 전체를 해석하므로 concierge가 없는 호스트의 모든 재생성·converge가 막혔다.
- compose 3곳을 `:-`로 바꾸고, `validate_concierge_ui_canonical_compose_boundary`(activate-concierge 경로)가 빈/없는 key를 거부한다.
  n150에서 key 없이 concierge를 띄우는 일은 여전히 막힌다.
- 시험: test_f1d_compose_contract(빈·공백 key 거부), test_concierge_activation 고정 env에 key 추가.
