## 2026-12-18 — Map UI 신뢰 프록시 단 수 전달

- root `.env`의 `KOR_TRAVEL_MAP_UI_TRUST_PROXY_HEADERS`를 compose `kor-travel-map-ui` env로 넘긴다. 키가 없으면 `0`이다. 값 해석은 공용
  `@kor-travel/ui/admin-request`의 `parseTrustedProxyHops`가 한다.
- 다음: 값은 common [T-517](https://github.com/digitie/kor-travel-common/pull/304)에서 정한다.
