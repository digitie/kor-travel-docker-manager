## 2026-12-17 — 공용 관리자 메뉴·역할·설정 구역 채택(Common UI 1.5.0, T-223)

- 메뉴를 `buildAdminMenu`(홈 → 서비스 관리·운영 도구 → 시스템)로 만들고 시스템의 `인증 설정`을 표준 이름 `설정`으로 바꿨다. 표준 시스템
  항목은 링크만 받아 대화상자를 여는 `설정`은 표준 라벨을 쓴 동작 항목으로 `extra`에 둔다. Manager에는 수집 파이프라인·모니터링 ops 그룹이 없고
  `백업 이력`은 앱 DB 백업이라 운영 도구에 남겼다.
- rail은 `railTone="brand"`(어두운 브랜드 면)이고, rail·drawer 안에서만 `--kt-brand`를 Ember 주황으로 준다. `.manager-brand`는 앱 접두
  토큰 대신 `kt-` 토큰을 쓴다. rail 하단에 `AdminIdentity`(계정·역할 라벨)를 두고 그 아래 로그아웃을 둔다.
- 역할을 새로 들였다. Manager는 BFF 없이 backend가 세션을 직접 검증하므로 역할 헤더 대신 backend가 `KTDM_ADMIN_SESSION_ROLES`를 매 요청
  읽는다. 없으면 `admin`(소유자 잠금 방지), 빈 값·모르는 역할은 역할 없음(403, fail-closed). 조회 `viewer`, 컨테이너 제어·ensure·백업·고정
  버전 회전 요청 `operator`, 설정 변경·초기화·공개 API 키·비밀번호·로그인 기록 `admin`. `/auth/me`가 `roles`를 낸다.
- 설정 대화상자의 공개 API 키를 `PublicApiKeyPanel`(폐기 확인창 포함)로, 로그인 기록·비밀번호 변경을 `SettingsSection`으로 바꿨다. 관리자가
  아니면 읽기만 보이고 로그인 기록을 부르지 않는다. 비밀값 상태(SecretField)를 보여 줄 설정은 Manager에 없어 쓰지 않았다.
- vendor의 UI·tokens·toast는 정식 1.5.0(제작 `ddee232`, 카탈로그 `36d305b`)이고 공통 프론트엔드 guard·backend 정책 checkout도 같은
  카탈로그로 올렸다. 역할 사본은 `docs/bindings.md` U-5.
- geo #704 선행: compose가 `kor-travel-geo-api`에 `KTG_ENVIRONMENT=${KOR_TRAVEL_GEO_ENVIRONMENT:-production}`을 넘긴다. production이면
  geo가 `KTG_ADMIN_PROXY_SECRET` 없는 관리 프록시 요청을 거부한다(운영은 비밀이 이미 있다). 비밀 없는 로컬 개발만 `development`로 둔다.

