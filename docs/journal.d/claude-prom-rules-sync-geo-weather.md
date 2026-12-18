## 2026-12-18 — 형제 경보 규칙 사본 동기화(geo 신규·weather 갱신, ADR-70)

- `config/prometheus/rules/kor-travel-geo.yml` 신규 — geo@dc034937(#708) `deploy/prometheus/alerts.yml` 통째 사본
  (`GeoUiAdminRolesIssue`, `GeoUiScrapeDown`; job `kor-travel-geo-ui`는 registry 파생).
- `kor-travel-weather.yml` — weather@fe1e0dcf(#391)로 교체. 실질 변경은 schema drift 둘째 갈래
  `cause=~"schema_drift|.*SchemaDriftError.*"`(cause 닫힌 어휘 이행 창), 나머지는 주석.
- source 머리 검사를 디렉터리 모든 사본으로 넓혔다(repo == 파일 이름, 경로 자유 — 이후 `pinvi.yml`도 목록 수정 없이 검사).
- 배포 순서: weather 사본은 odroid weather fe1e0dcf 배포 직후 n150에 올린다. geo 사본 sha는 geo main 기준 —
  odroid geo가 dc034937 이전이면 `GeoUiAdminRolesIssue`는 아무것도 고르지 않을 뿐(거짓 경보 없음). n150 적용 전
  `up{job="kor-travel-geo-ui"}`가 1인지 한 번 본다(0이면 `GeoUiScrapeDown`이 매일 요약에 뜬다).
