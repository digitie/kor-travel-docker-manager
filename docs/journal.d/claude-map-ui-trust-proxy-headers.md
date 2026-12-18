## 2026-12-18 — Map UI 신뢰 프록시 단 수 전달(향후)

- n150 root `.env`의 `KOR_TRAVEL_MAP_UI_TRUST_PROXY_HEADERS`가 compose `kor-travel-map-ui` env에 없어 컨테이너에 가지 않았다. Map UI 로그인 실패
  제한이 모든 요청을 버킷 `local` 하나로 묶어, 아무나 5번 틀리면 관리자가 최대 10분 잠기고 동시 로그인은 1초 429를 받을 수 있었다.
- 전달 줄을 `${KOR_TRAVEL_MAP_UI_TRUST_PROXY_HEADERS:-0}`으로 더했다 — 키가 없는 `.env`는 0(XFF 불신)으로 떨어진다. 값 해석은 공용
  `@kor-travel/ui/admin-request` `parseTrustedProxyHops`(0~16, `true`·`on`·`yes`는 1, 그 밖 0)이고 XFF 오른쪽 N번째 값을 쓴다.
- 소유자 결정(2026-12-18)으로 현재 n150 배포(98327187) 뒤로 미룬 draft다.
- 다음: 머지 전 12705 경로 확인(HAProxy만 닿는지) → 머지 → root `.env` 단 수 확정 → Map UI만 다시 만들기.
