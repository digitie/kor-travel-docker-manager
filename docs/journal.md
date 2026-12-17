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

## 2026-12-13 — 공용 Dagster 호스트 Common Python dev12 적용

digitie/kor-travel-common#140 및 digitie/kor-travel-common#144 병합본을 반영한다. n150과 odroid의 공용 웹서버·데몬 및 스토리지 마이그레이션 이미지에 같은 버전을 적용한다. 프론트엔드 버전은 유지한다. 릴리스 검증은 digitie/kor-travel-common#145를 따른다.

## 2026-12-13 — #696 인계 후 Common UI 0.2.14와 Dagster 호스트 dev11 적용

- 최신 main과 합치고 양쪽 작업 기록을 보존했다. 아래 0.2.10·dev8은 초안 단계 기록이다.
- Common #142의 UI 0.2.14와 tokens 0.1.15를 채택했다. 관리자 메뉴를 닫는 즉시 화면 폭을 바꿔도 본문이 다시 활성화되는 수정이 포함된다.
- 공용 Dagster 호스트는 정식 py-v0.1.0.dev11을 사용한다. 호스트 태그는 `e0806a11b5ea29bd`다.
  WSL에서 두 아키텍처의 이미지를 제작해 운반한 뒤 n150과 odroid의 Manager와 Dagster를 함께 검증한다.

## 2026-12-12 — Common ui 0.2.10·tokens 0.1.11 채택, 공용 Dagster 호스트 이미지 Common dev7 → dev8

- frontend consumer guard·`common-ref`를 dev6 릴리스 기록(`e6f3d50f`)에서 Common #119 릴리스 기록 병합 커밋(`02d08af8`)으로, Python policy
  checkout ref도 dev7 기록(`d564519c`)에서 같은 `02d08af8`로 옮겼다. Common T-320a(ui 0.2.10 미발행)가 #119로 풀렸다.
- `frontend/`: vendored ui 0.2.9 → 0.2.10, tokens 0.1.10 → 0.1.11(main pack artifact 16603492602 — ZIP digest·SHA256SUMS·SRI 확인).
  `common-artifacts.json`은 `02d08af8`의 `frontend-artifacts.json`과 같다. 두 tgz의 package.json 차이는 version·peer tokens·ui `./ops`·
  `./ops-ticket` export뿐이라 lock은 두 항목만 바뀌고 화면 코드는 바꾸지 않았다(toast는 쓰지 않는다).
- dagster-host vendored wheel을 `py-v0.1.0.dev8`(060ee84, PR116) 자산으로(SHA256 `50b77b84…e376`, 194632B, python:3.13·uv 0.11.21 두 번
  재빌드 byte 동일). dev7 대비 바뀐 것은 `ops/` 패키지뿐(`calllog.py`·`live.py` 변경, 6개 추가 — 이 이미지는 import하지 않는다)이고
  daemon·webserver·plugin·heartbeat 모듈은 byte 같다. core 의존성(없음)·entrypoint 같음. 잠금 해시·Dockerfile·`common-source.json`(package 48·
  RECORD 53, heartbeat 제작 커밋은 dev7 그대로)·README·시험 갱신.
- host 이미지 tag `88b34d8f0cdcc43c` → `d2f470c5a010ccd9`(내용 해시). 운영 반영은 ADR-67대로 개발 장비에서 빌드해 운반한 뒤다 — 이미지가
  없는 호스트에 이 compose를 수렴시키지 않는다.

## 2026-12-13 — Map·PinVi 운영 콘솔 배포 환경 전달

- Map API에 Dagster 브리지 활성화 값을 전달하고, Map 로그 및 요청 타임라인 전용 자격을 Map·PinVi API에 전달한다. 다른 서비스에는 전달하지 않는다.

## 2026-12-13 — WSL 빌드 backend wheel을 Manager 신뢰 설치기에 전달

- 운영 호스트에서 Manager backend를 빌드하지 않는 설치 경로를 추가했다. 오프라인 의존성 wheelhouse와 함께 WSL에서 만든 backend wheel을 받으며, root 소유 경로·SHA-256·release archive 대비 설치 소스를 검사한다. 기존 설치 경로도 검증했다.

## 2026-12-12 — 앱 runtime DB 역할 분리: geo·concierge runtime LOGIN one-shot(ADR-74)

- 읽기 전용 실측(두 호스트 공용 PG — 역할·소유자·컨테이너 DSN 사용자 이름만): geo·concierge·weather·transport는 앱 프로세스가 DB 소유 역할 그대로,
  pinvi는 `pinvi_application_runtime`이 DB·스키마·표 전부 소유, Map은 소유 역할이 따로지만 `ktm_feature_service`가 `SET ROLE`(SET true·INHERIT false)로
  소유자가 된다. common §5.7 "원장 우회는 권한으로 막는다"가 어느 앱에서도 집행되지 않는다(concierge 원장 함수 ACL은 자기 자신뿐).
- 결정(ADR-74, 정본 [runtime-db-roles.md](runtime-db-roles.md)): `kor_travel_<app>_runtime` LOGIN 하나 — 구성원 0·소유 0·앱 DB CONNECT(+geo
  `x_extension` USAGE)만. one-shot `kor-travel-shared-db-init-{geo,concierge}-runtime`(본문 `x-runtime-role-command`, profile `runtime-role`, target 밖 —
  `ensure`가 돌리지 않는다), 비밀번호는 root `.env` `KOR_TRAVEL_<APP>_SHARED_RUNTIME_PASSWORD`를 stdin으로 파이프 → psql `\set`(명령줄·compose secret 미노출 — 최상위 secret은 Manager compose 변경 검사가 모든 호스트에 키를 요구하게 만든다, 리뷰 #700). `ALTER ROLE … PASSWORD` transaction에서 pg_stat_statements·로그를 끈다. 앱 객체 권한은
  앱 migration. registry `ops_console.runtime_roles`에 둘째로 추가. ADR-50 긴장은 ADR 근거 절(유일한 집행 수단·프로세스당 주체 하나·최소형).
- 시험: `test_runtime_db_roles.py` 정적 + PG18 실컨테이너 7(비밀번호가 통계·로그에 없음, 다른 DB CONNECT 경고 포함), pinned 지문에 새 서비스 둘(의도한 변경)(TCP scram — 이미지 기본 hba의 127.0.0.1 trust로는 비밀번호 회전 시험이 거짓 초록이었다).
- 곁가지: n150 `pinvi` DB `datacl` NULL(PUBLIC CONNECT 미회수) — ADR-74 후속에 적었다.

## 2026-12-12 — 운영 콘솔 실시간 채널 ticket 서명 비밀(ADR-73 보강)

- common ADR-022의 `kt1.` ticket은 발급자(관리자 세션 쪽 BFF/API)와 검증자(WS API)가 같은 32바이트+ 비밀을 가져야 하는데 Manager가 주입하지
  않았다(Map compose 1848~1909 근처 API·UI 모두 없음). registry `ops_console`에 `ticket_issuers`·`ticket_verifiers`(map UI→API, pinvi API→API,
  concierge UI→API, geo UI→API, weather web→API, transport 형제 compose frontend→backend)를 더하고 root `.env` `KT_OPS_LIVE_TICKET_SECRET_<APP>`를
  `KT_OPS_LIVE_TICKET_SECRET`으로 그 서비스들에만 싣는다(시험이 다른 서비스로 새는 것을 막는다).
- concierge(#693)의 `KTC_OPS_LIVE_TICKET_SECRET`/`KOR_TRAVEL_CONCIERGE_OPS_LIVE_TICKET_SECRET`은 별칭 없이 정본 이름으로 옮겼다(activate-concierge
  상수 포함). 옛 root 키만 있으면 `targets validate` 경고. concierge 앱 PR 필요.
- `targets validate`: 이 호스트 앱만, 비면 경고, 짧음·자리표시자·이웃 비밀(발급자·검증자 compose env가 참조하는 SECRET/TOKEN/PASSWORD/KEY류)과
  같음·앱 간 공유는 오류. `ktdctl ops-console env`는 `set/EMPTY`와 발급자·검증자 이름만. 생성(값 비출력)·교체(겹치는 교체 `new,old`) 절차는
  `ops-console-prerequisites.md` §4.3. 호스트는 건드리지 않았다.
- 로컬 검증: WSL 불가로 Windows venv(+fcntl/grp/pwd stub, `--noconftest`)에서 `test_ops_console_env_is_derived.py` 53개 통과, ruff 깨끗. 전체는 CI.

## 2026-12-12 — n150 Prometheus loopback 전용·lifecycle API 제거(ADR-73 후속, 보안 우선)

- 읽기 전용 실측: `12102`는 `*:12102`로 LAN에 열려 있었고 수립된 연결은 loopback(Grafana 등)뿐이었다. 공개 host
  `prometheus.digitie.mywire.org`(OPNsense HAProxy → n150 `12102`)는 **인증 없이 인터넷에서** `/api/v1/status/buildinfo` 200이었고,
  command에 `--web.enable-lifecycle`이 있었다(POST `/-/quit` 한 번이면 Prometheus가 내려간다; GET 405는 lifecycle 여부와 무관한 응답이라 증거가 아니다).
- compose `prometheus`: `--web.listen-address=127.0.0.1:${PROMETHEUS_PORT}`, `--web.enable-lifecycle` 제거, `ports:`도 `127.0.0.1:`(host
  network라 문서일 뿐). Grafana·수집 경보·자기 수집·질의 gateway(`12107`)는 원래 loopback이다. 설정·규칙 변경은 원래 정본인
  `up -d --no-deps --force-recreate prometheus`(reload는 release symlink 때문에 옛 경로를 다시 읽었다 — `weather-alerting.md` §3).
- registry `prometheus`: HTTP connection·`prod_url_env`를 버리고(`expected_ports: []`) `metrics_port: 12102`(Map Valkey처럼 내부 전용 문구).
  `prometheus_targets.prometheus_port()`는 `metrics_port`를 먼저 본다(자기 수집 job과 같은 규칙). 잃는 것: 대시보드의 공개 Prometheus 링크,
  odroid Manager의 n150 Prometheus 원격 HTTP 관측(이제 `remote`).
- 시험: `test_prometheus_rules.py` — loopback listen·lifecycle/admin API 없음·registry에 LAN/공개 URL 없음·`metrics_port` 우선과 connection 폴백.

## 2026-12-12 — 옛 Telegram chat 키 퇴역(경고 기간)·설치 정본 경로 하나로

- 읽기 전용 실측(값 길이만): 두 호스트 root `.env`에 `KT_OPS_TELEGRAM_BOT_TOKEN`·`KT_OPS_TELEGRAM_CHAT_ID`가 들어 있다(ADR-73 정본, 살아 있음).
  n150에는 옛 `KTDM_ALERT_TELEGRAM_CHAT_ID`가 아직 남아 있고 odroid에는 없다. 코드에서 그 키를 읽는 곳은 이전 경고 목록뿐이었다.
- `ops_console.TELEGRAM_MIGRATION`에서 chat 키를 빼고 `RETIRED_TELEGRAM_KEYS`로 옮겼다 — `ktdctl targets validate`는 그 키에 값이 남아
  있으면 `warning: root .env still has retired KTDM_ALERT_TELEGRAM_CHAT_ID …`(정본이 비었으면 그 사실도 같은 줄)을 stderr에 낸다. 종료
  코드는 0(경고 기간 — 거부로 올리는 것은 후속). PinVi token 이전 경고는 남는다(`PINVI_TELEGRAM_BOT_TOKEN_DEFAULT`는 PinVi 사용자 알림이
  계속 쓰는 살아 있는 키). 회귀 시험은 퇴역 키를 읽는 코드·설정이 다시 생기면 빨갛다. frontend 고정값도 정본 키 이름으로.
- 설치: n150 `~/install-mgr.sh`의 기본 `WH=…/wheelhouse-9cb7e972b9db`에 `pip==26.3`이 없다. 래퍼를 고치지 않고(호스트 파일) 문서가
  가리키는 설치 경로를 `prod-deployment.md` §3 블록 하나로 했다 — 그 래퍼를 가리키던 runbook 다섯 곳과 installer 롤백 안내 줄을 고쳤다.

## 2026-12-12 — 공용 PostgreSQL 접속 예산(문서)

- 운영 콘솔이 앱 API 프로세스마다 연결을 더 열기 전에 두 호스트 공용 instance를 읽기 전용으로 쟀다: PostgreSQL 18.6, `max_connections` 100(`postgresql.conf`),
  자리 97, 지금 client 27(n150)·28(odroid), Manager 지표 15일 최고 59·56. 유한 한도는 공용 Dagster role(n150 60·odroid 45 — odroid는 host compose 리터럴)과
  Map DB 55뿐.
- 형제 저장소 `origin/main` 코드 기본값과 운영 컨테이너 env로 앱별 pool 상한을 셌다 — 상한 합 n150 140·odroid 206으로 이미 과다 약정. geo `main`의 운영
  엔진 넷(프로세스당 15)을 다섯 앱이 따르면 odroid가 56 + 45 = 101 > 97이 된다 → 권장 프로세스당 5(2+2 + leader 1). 정리는 `docs/pg-connection-budget.md`.
- `targets validate` 합계 검사는 넣지 않았다(ADR-50): pool 크기는 앱 저장소에 있어 registry 숫자는 실제를 결박하지 못하고, 오늘 구성으로 이미 빨강이라 거짓
  숫자를 강요한다. 대신 instance 전체 연결 경보를 후속으로 남겼다.

## 2026-12-12 — 공용 Dagster 호스트 이미지 Common dev6 → dev7(H1 B PR 재핀)

- vendored wheel을 `py-v0.1.0.dev7`(088fa94, PR115 — PR114 포함) 자산으로(SHA256 `bc1b156b…0171`, 176313B). dev6 package 파일 중 바뀐 것은
  `heartbeat.py`(앞 컨테이너 실행·앞 부팅 파일로 escalation하지 않는 수정)·`http.py`(호출 로그 인자)뿐, 추가는 `ops` 패키지 14개(이 이미지는
  import하지 않는다). daemon·webserver·plugin 모듈은 byte 같다. 잠금 해시·Dockerfile·`common-source.json`(package 42·RECORD 47)·README·시험 갱신.
- host 이미지 tag `7062ebd51c8b4ec4` → `88b34d8f0cdcc43c`(내용 해시, Linux coreutils 재현). Manager #685 H1 사전 점검은 escalation healthcheck에
  dev7(`check_heartbeat(pid1_started=…)`)을 요구하므로 code-server 이미지도 dev7 핀이어야 한다.
- Python policy checkout ref는 dev7 릴리스 기록 병합 커밋(`d564519c`), frontend consumer guard ref는 dev6 릴리스 기록(`e6f3d50f`) — Common main의 ui 0.2.10 권장값은 미발행(Common T-320a).

## 2026-12-12 — 공용 Dagster 호스트 이미지 Common dev3 → dev6(H1 B PR)

- vendored wheel을 `py-v0.1.0.dev6`(cda3c1a, PR111) 자산으로(SHA256 `b85e56d6…7f22`, 117231B). 잠금 해시·Dockerfile·`common-source.json`·
  `vendor/README.md`·시험을 갱신. 이 이미지가 쓰는 dev3 package 파일 20개는 byte 같다(바뀐 dev3 파일은 미사용 `build_bytecode.py`·`reverse_address.py`).
- host 이미지 tag `059c2c24e91e78ce` → `7062ebd51c8b4ec4`(내용 해시, Linux coreutils 재현). **daemon·webserver·storage-migrate가 재생성된다** —
  `scripts/dagster_host_image.py build` → `load --ssh <host>` 뒤 plane 수렴.

## 2026-12-12 — 공용 운영 콘솔: concierge `ops_console` 블록(여섯 번째 채택 앱)

- 소유자 결정으로 concierge가 common 운영 콘솔 P1에 들어왔다(common PR #121 §13.2, concierge T-221). registry `conc`에 `ops_console`(app `concierge`, API `kor-travel-concierge-api`, origin `KTDM_PROD_URL_CONCIERGE`, DB `kor_travel_concierge`, runtime `kor_travel_concierge_app` — 역할 하나), API compose env는 그 파생물(KT_OPS_* 다섯).
- concierge는 세션이 Next BFF에 있어 ticket을 BFF가 발급한다 — UI도 `KT_OPS_LIVE_ALLOWED_ORIGINS`, ticket 비밀(root `KOR_TRAVEL_CONCIERGE_OPS_LIVE_TICKET_SECRET`, API와 같은 값), 브라우저 WS URL(`KOR_TRAVEL_CONCIERGE_UI_OPS_LIVE_URL`)을 받는다. 비면 실시간 채널은 꺼진 채다.
- 시험: `test_ops_console_env_is_derived`(앱 집합·DB/역할 = concierge db-init), `test_compose_references`(ticket 비밀은 API·UI만 — MCP·code server 미수신). 로컬 대상 357 통과(`test_validate_accepts_unset_empty_or_equal_overrides` 3건은 로컬 Dagster host 설정 파일이 없어 실패 — CI 판정).
## 2026-12-12 — ops_console PinVi runtime 역할 정정·installer wheelhouse 필수화

- bc569771(#691) 배포 뒤 `ktdctl ops-monitor provision`이 pinvi에서 `runtime role(s) pinvi_app do not exist on this instance`로 멈췄다.
  registry `ops_console.runtime_roles`를 compose db-init 기본값(`pinvi_app`, 개발 placeholder)에 결박한 탓이다. 운영 API 컨테이너의
  DSN 사용자를 읽기 전용으로 실측했다(사용자 이름만): n150 map `ktm_feature_service`·pinvi `pinvi_application_runtime`, odroid geo
  `kor_travel_geo_app`·weather `kor_travel_weather_app`·transport `kor_travel_transport_app`. 틀린 것은 pinvi 하나 — registry·
  `docs/ops-console-prerequisites.md` §3.1을 고치고, 시험은 PinVi 줄을 운영값에 결박(개발 기본값과 다름도 고정)하고 §3.1 줄 전체를 registry와 대조한다.
- installer 기본 wheelhouse(`/var/lib/kor-travel-docker-manager/wheelhouse`, n150 2026-07-31 사본, odroid 없음)는 constraints의 `pip==26.3`이
  없어 기본값 설치가 venv bootstrap에서 멈춘다. 기본값을 없애 `--wheelhouse`(또는 `KTDM_TRUSTED_RELEASE_WHEELHOUSE`)를 필수로 하고, 새 release를
  만들기 전에 그 commit의 pip 고정 wheel이 있는지 본다. 호스트 래퍼 `~/install-mgr.sh`(n150)의 `WH` 기본값도 pip 없는 옛 사본이다 —
  호스트 작업(래퍼 기본값을 release별 `manager627-offline-…/wheelhouse`로)으로 남긴다.

## 2026-12-12 — H1 사전 점검 재리뷰 반영(#685)

- P1-1: Concierge 활성화(`concierge_activation._activate_canonical_concierge_locked`)의 재생성이 사전 점검을 거치지 않았다 — 해석한 같은 문서로
  `assert_render_capabilities`, 모자라면 `ConciergeActivationError`(재생성 전). 컷오버 `tup`은 `h1_guard`(같은 compose 렌더 → 설치본 CLI,
  Manager target은 `--may-build`)를 거치고, 펜스 전·되돌리기 재생성 전에도 한 번 본다.
- P1-2: release 후보의 점검이 너무 늦었다(Weather는 정지·backup·migration 뒤 `up --no-start`). `service_release_compose.preflight_capabilities`를
  Weather·Transport core·Geo·PinVi·UI의 admission(plan 모드 포함, 멈춤·snapshot·첫 재생성 전)에서 부른다.
- P2: `--build`는 `build:` 서비스를 건너뛴다(옛 로컬 tag 판정 방지), docker 시간 초과·실행 불가는 "docker 오류"로 보고하고 캐시하지 않는다,
  entrypoint 휴리스틱의 한계를 `docs/health-cadence.md`에 적었다. CLI `--may-build`.
- 시험: 새 시험(Concierge 2·컷오버 1·후보 5경로×plan/execute·`--build`·일시 오류 3·CLI 1)과 관련 묶음 514개 통과, ruff 깨끗.

## 2026-12-12 — 공용 운영 콘솔 Manager 외부 선행 구현(ADR-73, PR #691)

- kor-travel-common ops-console §7.1·§8·§12·§13의 Manager 몫 다섯을 구현했다(호스트는 건드리지 않음 — 적용은 Codex,
  `docs/ops-console-prerequisites.md` §5).
- registry target `ops_console` 블록(map·pinvi·geo·weather·transport)이 단일 사실이고, 앱 API compose env `KT_OPS_APP`·`KT_OPS_LIVE_ALLOWED_ORIGINS`
  (관리자 화면 `KTDM_PROD_URL_*`)·`KT_OPS_PROMETHEUS_URL`(R2)·`KT_OPS_TELEGRAM_BOT_TOKEN`·`KT_OPS_TELEGRAM_CHAT_ID`가 그 파생물이다. compose 밖
  앱은 `ktdctl ops-console env <target>`(token 비출력).
- 질의 경로: 호스트별 Prometheus 대신 n150 중앙 하나 + 읽기 전용 nginx gateway `12107`(query·query_range만, 출발지 허용 목록 = registry 파생,
  16 KiB·20 r/s·30초). node_exporter: 정본 `deploy/host-monitoring/compose-mon.yml`, `node` `host: all`, `prometheus.yml`에 n150 static_config.
- `ktdctl ops-monitor provision|verify`: `kt_ops_monitor`(NOLOGIN·`pg_read_all_stats`·구성원 0) 소유 `ops_monitor` 함수 넷(`SECURITY DEFINER`·
  `search_path = pg_catalog, pg_temp`), runtime 역할 EXECUTE만, `pg_stat_statements`는 superuser 소유 스키마일 때만. PG18 일회용 컨테이너 시험
  18건 통과(다른 DB 차단자 제거는 공유 catalog lock으로 재현, 어긋남 넷 탐지·복구, 앱 선점 스키마 거부). WSL Docker bridge가 깨져 있어
  시험 컨테이너는 `--network none`.
- 수집 경보 Telegram도 `KT_OPS_TELEGRAM_*`를 읽는다(옛 `PINVI_TELEGRAM_BOT_TOKEN_DEFAULT`·`KTDM_ALERT_TELEGRAM_CHAT_ID` 재사용 대체) — 설치 전에
  두 호스트 `.env`에 넣어야 한다.
- `decisions.md`가 256 KB라 분리 규칙대로 ADR-51~57을 `decisions-archive-03.md`로 byte 그대로 옮겼다(제목 집합 대조).
- 적대 리뷰(APPROVE) 반영: gateway `proxy_pass` 명시 URI + 인코딩·`..` 경로 시험, gateway 컨테이너 read-only·tmpfs·cap_drop ALL·no-new-privileges, verify smoke가 `db_statements(1)`도 호출, 쿼리 텍스트 가림 낱말 확대(secret·token·api key·bearer·pgcrypto 등), Telegram 이전 스크립트가 빈 원천 값이면 멈추고 값 유무로 판단 + `targets validate` 이전 누락 경고, 문서(node_exporter LAN 노출 절충·token 교체 시 다섯 앱 재생성·앱의 `pg_stat_statements` 금지 규칙·rate bucket 공유·query 상한), `12102` 노출·lifecycle 정리를 우선 후속으로.


## 2026-12-12 — memswap = 상한 + 1m(ADR-58 8ⅳ 정정, T-MGR-MEMSWAP-SYSTEMD) + odroid 13개 무재생성 적용

- 원인: systemd cgroup driver에서 runc가 swap 0(`memswap == mem`)을 "설정 안 함"으로 보고 scope `MemorySwapMax`를 `infinity`로 남긴다 —
  cgroup에 직접 쓴 0이 systemd 재적용(`daemon-reload`)에 `max`로 돌아간다. 일회용 재현 10개: `mem + 1m`만 재적용에도 1 MiB로 남고,
  `docker update --memory-swap <m+1m>`도 cgroup·scope 속성을 함께 바꾼다. `docs/memswap-systemd.md`.
- 저장소: compose 호스트별 상한 다섯에 `KTDM_*_MEMSWAP_LIMIT` 쌍(기본 `0`/`0`·`4g`/`4097m`·`1g`/`1025m`), concierge cs `2049m`·map valkey
  `1537m`, 렌더 문서 검사(`memswap_policy.py` — 어긋나면 해석 단계 거부), 시험·`.env.example`·ADR-58 8ⅳ 정정. n150·odroid Manager `.env`는
  해당 변수를 주지 않는다(기본값).
- odroid(03:44 UTC, 재생성 없음): 호스트 `compose.yml`·`compose-mon.yml` 백업 뒤 여덟 서비스 memswap `+1m`, 실행 중 13개(공용 PG·rustfs·geo API/UI·
  weather valkey/cs·cAdvisor·node-exporter·transport 다섯) `docker update` → 모두 `memory.swap.max`·`MemorySwapMax` = 1 MiB, 재시작 0.
  이미 나간 swap(13개 합 약 341 MiB, 호스트 1,239 MiB)은 남는다. transport 저장소 compose·시험은 transport PR 몫. n150은 swap 장치가 없어
  live 변경 없음(설치 때 새 compose로 같은 규칙).

## 2026-12-12 — odroid cAdvisor label 제거·scrape 30초, memswap·buildx 재실측(I1)

- odroid `kor-travel-cadvisor` 62.6%는 `docker stats` 순간값이었다. 평균은 한 코어의 6.98%(cgroup 5초×60)·Prometheus 30분·6시간 0.070코어.
  원인은 scrape 하나의 무게: cAdvisor 기본값이 Docker label 전부를 `container_label_*`로 붙여 `/metrics` 3.68 MB(1,445 sample, series당
  label 44개), 직렬화 1.01초·중앙 scrape 1.26~1.73초. housekeeping(30초·`docker_only`·끄는 목록 14개)은 원인이 아니었다.
- `--store_container_labels=false` + compose project·service 허용 목록(Manager compose, 시험 추가)과 registry `metrics_interval: 30s`(파생
  `prometheus.yml` cadvisor job). label·cAdvisor 메트릭을 읽는 rule·대시보드·watchdog 질의는 없다.
- odroid 호스트 파일 `compose-mon.yml`에 같은 flag를 넣고 cadvisor만 재생성(02:24 UTC, 백업·`--dry-run`·`--no-deps`): `/metrics` −84.6%
  (0.57 MB), 응답 0.19초, 중앙 scrape 평균 1.36→0.42초(−69%, p50 1.28→0.36초; 적용 직후 단일 표본 0.23초로 −82%라 적은 첫 판은 리뷰로
  정정), CPU 평균 6.98→1.64%(−76.5%, p90 20.2→4.07%, 같은 창 load 12.4→15.1). 30초 scrape는 n150 Prometheus 재생성 뒤에 붙는다(Codex).
  `docs/cadvisor-observer-budget.md` 2026-12-12.
- 메모리(정정 — 첫 판의 "여섯 모두 `memory.swap.max=0`, 조치 없음"은 틀렸다, 적대 리뷰 P1): **이 호스트에서 `memswap_limit == mem_limit`는
  swap을 끄지 못한다.** 2배 swap으로 만든 옛 컨테이너(node-exporter·rustfs·geo API·geo UI·weather cs)는 HostConfig가 `== mem`으로 바뀌었어도
  `swap.max = mem`(geo API swap 117 MiB), 처음부터 `== mem`으로 만든 것(I1의 cAdvisor·공용 PG·weather valkey·transport 다섯)은 `swap.max=max`.
  원인을 일회용 컨테이너로 재현: runc systemd driver가 swap 0을 "설정 안 함"으로 보고 scope `MemorySwapMax`를 `infinity`로 남겨,
  cgroup에 직접 쓴 0이 systemd 재적용(02:54 UTC `manager-maintenance-686`의 `daemon-reload` 두 번)에 `max`로 돌아간다. `docker update`도 같다.
  `--memory-swap = mem + 1m`은 속성으로 실려 재적용에도 1 MiB로 남는다(`docker update`로도 재생성 없이 고정). n150(runc 1.3.6)도 같다.
  처방은 T-MGR-MEMSWAP-SYSTEMD(규칙 `mem + 1m`, ADR-58 8ⅳ 정정) — 실행 컨테이너는 바꾸지 않았다. 상한 크기는 유지 권고(상한 ≠ 예약),
  압박원은 상한 없는 geo code-server(peak 2.09 GiB·swap 최대 424 MiB). buildx 컨테이너는 이미 없었고, 남은 builder 메타데이터 셋·고아 state
  volume 둘(334 MB)을 지웠다(백업 `/home/digitie/buildx-backup-i1-20261212T022508Z/`). `docs/reports/2026-12-11-odroid-memory-probe-audit.md` 후속.
- n150 cAdvisor는 `/var/lib/docker` mount가 없어 컨테이너 series를 못 내고(sample 360) read-write layer 오류를 10분에 230~257건 남긴다 —
  C6c system bind 경계라 별도 task.

## 2026-12-12 — 공용 운영 콘솔(kor-travel-common ops console) Manager 외부 선행 기록(문서만)

- kor-travel-common이 운영 콘솔 설계를 accepted로 머지했다(common PR #112 — `docs/architecture/ops-console.md`, ADR-022 WS 실시간 채널·
  이벤트 원장·fan-out, ADR-023 운영 telemetry 공통화). 다섯 앱이 각자 콘솔을 두고, 앱 API WS `{ops}/live`·앱 DB 이벤트 원장·앱별 Dagster
  브리지 leader로 돈다.
- `platform-topology.md` §11에 Manager가 소유하는 외부 선행을 적었다: n150 node-exporter, odroid 앱 → n150 Prometheus 질의 경로, 앱 DB마다
  `ops_monitor` 스키마·`SECURITY DEFINER` 함수(앱 역할은 모니터 역할 구성원 아님, `pg_stat_statements` `dbid` 거름, 다른 DB pid 제거, 앱
  `ops_monitor` CREATE 없음), 공용 Telegram 운영 bot·그룹 비밀 주입, registry 파생 origin·proxy 설정. `tasks.md`에 같은 체크리스트를 열었다.
- 다음: common P0·Map P1 진행에 맞춰 n150 node-exporter와 map·pinvi DB `ops_monitor`부터.

## 2026-12-12 — n150 공용 Dagster storage 보존·tick 정리·공용 PG 튜닝·rustfs/cAdvisor 좀비(M2, #686)

- n150 읽기 전용 실측(2026-12-11): `dagster_shared` runs 99,889행(09-30부터, 90일 창이라 run 삭제 0건 — 보존 timer는 설치·활성, tick만
  지움), event_logs 2.2 GB. Dagster 태그·커서 조회(`runs JOIN run_tags … runs.id > 커서`) 7만 회·평균 116 ms — Map code_location run
  1.8만을 매번 nested loop(운영 EXPLAIN 94~96 ms·83.7천 블록). 커서가 좁히지 못하는 원인은 계획기 오추정(1,435 vs 18,214행).
- **소유자 결정(2026-12-12): run 보존 SUCCESS 30일·FAILURE/CANCELED 90일, n150·odroid 둘 다**(ADR-66 정정). 30일 정상 상태 Map 약 1.05만
  run → 블록 약 −42%(비례 환산; 처음 적은 −57%는 Map 비율을 낮게 잡은 표라 정정), 90일이면 약 +74%. 첫 실행: n150 SUCCESS 약 5~6만,
  odroid 14,321 run. `docs/dagster-storage-retention.md` §6.
- 적대 리뷰 P1(재현): 30일 창이 월 1회 job 주기보다 짧아 plane watchdog `schedule_no_success`(창 3×31일)가 **한 번의 실패로 critical**.
  정리 SQL에 **job별(repository별) 최신 SUCCESS 보호**를 더했다 — 리뷰 재현 스크립트로 수정 전 critical → 수정 뒤 경보 없음, 실제 Dagster
  storage 통합 시험에 월 1회 job 사례를 더해 통과(보호를 빼면 `eligible 10 == 9`로 실패). Map MOIS 연속 degraded 판정은 대개 덮이고(전체가
  아닌 SUCCESS가 끼면 예외), feature operation sensor anchor는 sensor가 30일 넘게 멈출 때만 문제 — 둘 다 Map 후속으로 적었다.
- tick DELETE 누적 1위(35,857초)는 대부분 11-23 인덱스 이전 — 지금은 호출당 0.09~0.13 ms·하루 약 16~23초(처음 적은 0.91 ms·160초는
  13분 몰림 표본, 정정). sensor FAILURE tick 보존 30→14일로 tick마다 DELETE 3→2(재현 호출 −33%·시간 −15%·블록 −2%) — 이득은 작다.
  Dagster `idx_job_tick_timestamp`(123 MB, 미사용)는 Dagster 소유 schema라 두었다. `docs/dagster-tick-index.md` 2026-12-12.
- 큐 확인 15초(#684)는 n150에 override 없이 그대로 간다. n150은 아직 수렴 전(digest `1a081f8b`, 30초) — 24시간 enqueue→starting p50 11~19초.
  **#686을 설치한 뒤 수렴**해야 재생성이 한 번이다(odroid 예상 diff에 `failure: 14` 추가). `docs/dagster-queue-budget.md`.
- 공용 PG(ADR-72, n150 compose 기본값): `effective_cache_size` 1536MB→4GB, `wal_buffers` 64MB, `jit` off(JIT 12종 컴파일 73초 — 재현 문턱
  질의 626→532 ms). `wal_buffers_full`은 27일 18.5만 번이지만 대량 적재 때만 몰려 오른다(2.4시간 +111) — 적용 효과는 같은 길이 창끼리
  비교한다. `pg_stat_statements.max`는 그대로(dealloc 원인은 Dagster `NOTIFY`). 설치와 PG 재생성 사이 `--no-deps` 없는 손 명령이 PG를
  계획 밖에서 재생성하는 drift 위험을 onboarding §16에 적었다.
- 좀비 242개: rustfs 아래 `curl` 222·cAdvisor 아래 `wget` 6 — `init: true` + exec 형식 probe. 재생성은 다른 drift도 가져온다: rustfs는
  지금 `/root/rfskey/rustfs-projection.yml`에서 만든 컨테이너라 Manager compose로 재생성하면 project 설정 출처·label이 바뀌고, 둘 다 compose
  기본 로그 상한이 새로 붙는다. `rustfs:latest`는 움직이는 tag지만 n150 로컬 이미지 = 실행 중 이미지(`fa19210a…`)라 pull하지 않으면 같다.
  `--dry-run`으로 대상 둘만인지 확인한다. 프로젝트 컨테이너 좀비는 H1 몫.
## 2026-12-12 — code-server healthcheck을 Common heartbeat 파일로(H1 2단계, `claude/h1-code-server-heartbeat`)

- 다섯 공용 plane code-server(Map·PinVi·Concierge·Geo·Weather)의 healthcheck이 점검마다 `python -I -c <inline probe>`·`python -I -m
  kortravelcommon.grpc_health`를 띄워 grpc를 import했다(로컬 x86 import만 81.5 ms CPU, n150 Map probe 1회 0.49초).
- command 앞에 Common 래퍼를 둔다: `python -m kortravelcommon.heartbeat run --file /tmp/kt-heartbeat <probe> -- dagster code-server start ...`
  — 같은 프로세스에서 proxy를 실행하고, 래퍼 스레드가 30초마다 판정해 성공할 때만 파일을 갱신한다. Map·PinVi·Concierge는
  `--probe kortravelcommon.dagster_heartbeat:code_server_probe`(옛 `x-dagster-code-server-probe`와 같은 판정·PID 1 종료·고아 run 정리),
  Geo·Weather는 `--grpc-port`(옛 `grpc_health --check live`). healthcheck은 `find /tmp/kt-heartbeat -mmin +2 -exec false {} +`.
  주기·timeout·retries·start_period는 그대로. anchor를 지웠고 `dagster-shared-cutover.sh`의 형제 대조를 래퍼 + find argv로 바꿨다.
- 이미지에 Common py 0.1.0.dev6(#111) 이상이 있어야 한다 — 각 프로젝트 재핀 PR 배포 뒤 적용(transport #373, weather·geo·map·pinvi·concierge H1 B).

## 2026-12-12 — HTTP healthcheck curl exec·앱 컨테이너 init(H1 1단계, `claude/h1-http-probes`)

- 적대 리뷰 P1 반영: 이미지 능력 사전 점검을 문서에서 **강제**로 옮겼다 — `services/h1_preflight.py`를 compose mutation의 두 낮은 경계
  (`ComposeService._run_unlocked`, `service_release_compose._run_mutation`)가 compose에 넘길 바로 그 stdin 렌더로 부르고, 모자라면
  mutation 전에 멈춘다. CMD-SHELL curl, 인터프리터 플래그가 붙은 `python -I -m kortravelcommon.heartbeat`(healthcheck·command, 절대 경로
  포함), escalation은 py 0.1.0.dev7, heartbeat command는 entrypoint 스크립트가 래퍼를 아는지(Map 봉인), 없는 이미지는 "찾을 수 없다".
  `scripts/h1-image-capability-preflight.py`는 같은 판정의 얇은 CLI(호스트 compose 손 편집용).
- pinvi-web healthcheck 전환형(curl 있으면 curl, 없으면 Node) — 배포 순서 교착 해소. odroid 호스트 compose(geo-api·geo-ui·weather-api)
  손 편집 절차와 원자 배포 순서를 `docs/health-cadence.md`에 적었다. curl 7.88의 `--max-filesize`는 Content-Length가 있을 때만이라 주석을 고쳤다.

- odroid 읽기 전용 `docker inspect`(23개): 점검마다 Python 분당 약 7.5회·Node 약 6.7회 spawn, 부하 때 probe timeout이 건강한 서비스를
  unhealthy로 만든다. n150: map-api·concierge-api Python, map-ui Node, 좀비 map-api 3·map-ui 6·pinvi-web 4·pinvi-api 1.
- HTTP 전용 7개(geo-api·geo-ui·concierge-api·map-api·map-ui·pinvi-api·weather-api)를 같은 curl exec argv로, 그 서비스와 pinvi-web에
  `init: true`. 판정·주기는 그대로(strict 2xx·redirect 비추종·1MiB(Content-Length 있을 때)·시간 상한). 상세·배포 순서는 `docs/health-cadence.md` 끝 절.
- 2단계(code-server → Common heartbeat 파일)는 별도 PR(Common #111 의존).

## 2026-12-11 — 공용 Dagster 큐 확인 15초·launch thread 2 + odroid 메모리·상태 점검 감사

- odroid 48시간 실측(run 1,698): 큐 대기 p50 133초·p90 2,091초, launch p50 56초, StartRun p50 25초·p90 39초·최대 598초. 연속 launch
  간격은 한 번도 10초 밑이 아니었다 — 기본(`dequeue_use_threads` false)은 StartRun을 하나씩 보낸다. 전역 5가 찬 시간 34%.
- `config/dagster-shared/dagster.yaml` `run_queue`: `dequeue_interval_seconds` 30 → 15, `dequeue_use_threads: true`,
  `dequeue_num_workers: 2`. 전역·tag 상한과 StartRun 예산은 그대로(ADR-69 교훈 — 자리는 늘리지 않는다). Dagster 1.13.24 schema 통과 확인.
  instance digest anchor·`test_host_workspaces.py` 원문 sha256 갱신 — 두 호스트 daemon·webserver 재생성(code-server 불필요). 정본 `docs/dagster-queue-budget.md`.
- **적용 게이트(리뷰)**: 수렴은 main에 이미 있는 `run_group=highway` 상한 제거·watchdog `realtime_collection_job`(#682)도 함께 가져온다 —
  odroid는 transport #366·#367 배포 뒤에만 수렴한다(지금 `b027d4aa`는 highway job 둘이 그 상한을 쓴다). odroid 호스트 파일
  `/opt/kor-travel-odroid/config/dagster-shared/dagster.yaml`(호스트 compose가 마운트, 지금 30초·retries 3·highway)도 같은 내용으로.
  #683(PG 재생성)과 다른 창.
- 공용 PG 메모리(`shared_buffers` 768MB 등)는 실측 뒤 **바꾸지 않았다** — swap이 상시 오가는 호스트에서 shmem을 늘리면 손해이고,
  문장당 temp 넘침은 0.4 MB 수준이다. weather code-server·geo API의 memswap ≠ mem_limit(ADR-58 결정 8 ⅳ 위반)는 호스트 쪽 확인 거리.
- Python 상태 점검은 분당 약 7.5회, 그중 Manager 렌더(daemon 360초·webserver 90초)는 0.8회이고 이미지에 wget·curl이 없어 두었다.
  geo API·transport backend(30초, 이미지에 curl 있음)는 각 저장소 몫으로 넘긴다. `docs/reports/2026-12-11-odroid-memory-probe-audit.md`.
- 관측 당시 odroid load average 356~368(4코어)·sy 54~62% — 원인은 이 작업 범위 밖, 운영 확인 필요.

## 2026-12-11 — odroid 공용 PG WAL: `max_wal_size` 8GB·`wal_compression` lz4(ADR-71)

- 실측(읽기 전용, odroid, 통계 초기화 11-17 뒤 약 24일): WAL 2,296 GiB(하루 약 95 GiB), checkpoint 2,688번 중 1,070번(40%)이
  requested(누적 — PG 로그로 최근 3일은 약 20%, 11월 말~12월 초는 날마다 40~55%; 기준선은 적용 직전 며칠), FPI 4.03억 건, `pg_wal` 624 MB, `/mnt/media` 186 GB 여유. `wal_compression`은 `default`(off) — ADR-58 결정 8 ⅰ의
  `zstd`는 호스트 compose에 들어간 적이 없다. 이미지 PG 18.6(PGDG)은 `--with-lz4`·`liblz4` 링크 확인.
- 결정: `max_wal_size=8GB`(강제 문턱 약 1.05 → 4.2 GiB), `wal_compression=lz4`(FPI만, zstd보다 CPU가 싸다). `checkpoint_completion_target`
  (0.9 기본)·`min_wal_size`(80MB)·`checkpoint_timeout`(900)은 그대로 — 과튜닝 회피. 정본 기록 ADR-71, 절차 onboarding §15.
- 저장소 변경은 기록·`.env.example` odroid 예시·백업 예약분 8GB 경우의 테스트(예약분 9 GiB)뿐이다. odroid PG는 저장소 밖 호스트
  compose(`/opt/kor-travel-odroid/compose.yml`)라 Manager compose 기본값(n150)은 바꾸지 않았다. 운영에는 아무것도 바꾸지 않았다.
- 적용은 Codex(소유자 승인 창): 호스트 compose 두 자리 → `CHECKPOINT` → `up -d --no-deps kor-travel-shared-postgres`(전 tenant 약 30초
  순단). 같은 창에 §13·§14의 odroid 몫을 함께 넣으면 재생성이 한 번이다.

## 2026-12-04 — 공용 Dagster에 Map 운영 경고 logger 셋 추가(T-DAGSTER-CLIENT-LOGGERS)

- `python_logs.managed_python_loggers`에 `kortravelmap.client`·`kortravelmap.infra.lock_wait`·`kortravelmap.infra.valkey_state`
  추가. 그동안 이 경고(feature update 후처리 실패, 잠금 대기 55P03 실패, 공용 자리 상실 등)는 code-server stderr로만 가서
  run 로그에서 보이지 않았다.
- Map 저장소 `getLogger(__name__)` 전수 확인 뒤 최소 집합만 골랐다. 후보로 남긴 것: `kortravelmap.dagster.weather_state`·
  `transport_state`·`mois_source_sync`·`geo_reuse`, `kortravelmap.infra.feature_update_executor`(run 밖 API 경로가 대부분).
- `config/dagster-shared/dagster.yaml` 내용이 바뀌어 instance digest anchor(`docker-compose.yml`)와
  `test_host_workspaces.py`의 원문 sha256을 갱신했다. `config/docker-targets.yml`에는 이 목록을 재정의하는 호스트 항목이 없다.
- n150 적용은 소유자가 한다(기존 공용 plane 적용 절차, `docs/dagster-progress-logging.md` §적용과 되돌림). `dagster-instance-config
  prepare` 뒤 공용 daemon·webserver와 **모든 code-server**를 다시 만들어야 한다 — run의 `InstanceRef`는 daemon에서 온다.
  odroid 렌더의 digest·마운트 경로도 바뀌지만 다음 공용 plane 적용 때 해도 된다(Map은 n150에서만 돈다).
- 덤: `config/plane-watchdog.yml` Map Valkey 주석 정정 — 메모리 위험(≥ critical_ratio)은 연속을 기다리지 않는다(#679 결정).

## 2026-12-04 — plane watchdog 규칙 `map_valkey_state`: Map Valkey 메모리·orphan 상태 키

- 계기: prod n150 Map Valkey(`kor-travel-map-valkey`, maxmemory 1gb·noeviction)에 `transport.fuel_stations` orphan 세대 키 16개(약 7 MB)가
  쌓였는데 아무도 몰랐다. 원인 수정과 적재마다 orphan sweep은 Map PR #1618. Manager 쪽은 그 불변식(Map
  `docs/architecture/weather-transport-valkey-state.md` D3 6·7)이 계속 지켜지는지와 메모리 비율만 본다.
- registry가 role `map-valkey` 컨테이너를 그 호스트에 둘 때만 평가한다(아니면 "해당 없음"). 평가마다 `docker exec … valkey-cli -e`로
  `INFO memory`와 읽기 전용 Lua `EVAL_RO`(dataset별 키·orphan 수 — Map 감사 스크립트 `scripts/n150/valkey-state-audit.sh`와 같은 Lua)를 읽는다.
  비밀번호는 컨테이너 env `VALKEYCLI_AUTH`를 valkey-cli가 읽는다. 메모리 0.5 주의·0.8 위험, maxmemory 0이면 주의, orphan > 0 주의 — 둘 다
  3회 연속일 때만(기존 `AlertBook` 연속 장치). 측정 실패(exec 오류·`timeout_seconds` 10초·응답 모양)는 "확인 불가"·기존 경보 유지.
- 실측(로컬 valkey 9.0-alpine, 같은 argv): Lua가 current·previous·TTL 걸린 옛 세대를 빼고 TTL 없는 옛 세대만 센다, 빈 결과는 빈 줄 하나,
  `-e` 없이는 NOAUTH·스크립트 오류에도 종료 0(`-e`면 1, 오류 문구는 stderr) — 출력 두 개를 fixture로 남겼다.
- Prometheus·exporter는 쓰지 않았다(Valkey exporter 없음, 이 감시가 이미 호스트 로컬 점검을 Telegram으로 보낸다). 화면·Telegram은 규칙 목록을
  그대로 그리므로 바뀐 것이 없다. 시험 `test_plane_watchdog_map_valkey.py`. 정본 `docs/plane-watchdog.md` §3.5.

## 2026-12-03 — CPU 비중: 공용 daemon·webserver 2048, weather code-server 기본 비중, 5분 특보 슬롯 예약

- 실측(읽기 전용, odroid): CPU 96.5%·load 15. 5분 특보 지연은 daemon tick이 아니라 큐 대기였다(tick 약 1초, 생성→시작
  p50 145초·p90 422초, 218회 중 106회는 weather location 상한 3을 batch가 다 쥔 때).
- `kor-travel-dagster-daemon`·`-webserver` `cpu_shares: 2048`(cgroup v2에서 기본 대비 약 1.74배). weather code-server의 4096을
  지우고(기본) **상한은 두지 않는다** — I/O 위주 batch라 상한은 슬롯 점유·worker 기동만 늘린다(운영 리뷰). weather API 4096 유지.
- `hosts.odroid`에 `kortravelweather/capacity=batch` 2 — weather 슬롯 하나를 특보·export 사전 구성에 예약(weather PR이 tag를 단다).
  평균 batch 수요 약 2.24라 신선도 저하를 본다, 대안 location 4·batch 3.
- 운영 리뷰(2차): batch 2는 평균 수요(약 2.21)보다 작아 매시 tick을 건너뛴다 → weather location 4·batch 3(전역 5 유지, ADR-69와 달리
  batch는 늘지 않음). 매시 특보도 예약(weather #334). odroid는 daemon 설정이 Manager 렌더 파일과 호스트 파일
  `/opt/kor-travel-odroid/config/dagster-shared/dagster.yaml` 두 곳 — 둘 다 넣는다. weather 교체는 `--no-deps`. 남는 위험: transport 3 +
  weather batch가 전역 5를 채움.
- 정본 `docs/cpu-weights.md`. odroid는 이 compose를 쓰지 않는다 — daemon·webserver도 `/opt/kor-travel-odroid/compose.yml`이라
  호스트 단계(§4)가 필요하다.

## 2026-12-03 — plane watchdog storage 질의를 psql 세션 하나로, n150 상주 probe 30초

- 범위 정정(운영 리뷰): plane watchdog은 n150 Manager backend(`ktdm-backend`)에서만 돌고 n150 plane만 본다. 이 변경은 n150
  호스트의 exec·fork를 줄이며 odroid 포화(fork 41/s)와는 무관하다. odroid에서 2분간 본 `psql --username shared_admin` exec
  4회의 출처는 이 감시가 아니다(후속 확인). odroid의 큰 몫은 호스트 compose의 10초 probe(공용 PG·RustFS·Valkey)다.
- `PsqlSession`: `docker exec -i … psql` 하나를 띄워 두고 질의를 stdin으로 보낸다(marker `SELECT '<nonce>';`). 변수는 `\set`
  (메타 명령 따옴표 escape). SQL 오류(종료 3)는 실패·세션 폐기, 쉬던 세션 끊김(쓰기 실패·종료 2)은 새 세션으로 한 번 재시도.
  비밀번호를 읽지 않는 원칙 때문에 TCP(asyncpg·`pg_isready`)는 쓰지 않았다. 로컬 postgres:18로 framing·escape 왕복·오류 종료 확인,
  질의 50개 0.05초(새 exec는 질의당 약 0.22초).
- n150 상주 probe 10초 → 30초: concierge-api·map-valkey·map-api·map-ui·cadvisor(판정 창 유지, `docs/health-cadence.md`).
- 테스트: `test_plane_watchdog_psql_session.py`(진짜 하위 프로세스로 framing·오류·시간 초과, 가짜 세션으로 재사용·재시도), 기존
  storage 테스트는 `psql_session_fake.runner_client`로 옮김.


## 2026-12-03 — ADR-70 후속: 경보 옮기기 정확성 셋 + weather 자체 Prometheus 잔재 정리(T-MGR-06p)

- for-grace-period를 Prometheus `model.Duration`으로 읽는다(`d`·`w`·`y`, `1d2h` 같은 조합). 전에는 h·m·s·ms만 읽어 운영자가
  `--rules.alert.for-grace-period=1d`로 두면 평가마다 ProbeError → 거짓 `prometheus_unreachable` + 경보 옮기기 정지였다.
- Manager·Prometheus 동시 재시작: 메모리 장부가 비어 `for`가 긴(30분·1시간) 규칙이 유예 창 뒤에도 pending이면 해소로 읽혀
  거짓 "[해소]" + 6시간 억제가 나갔다. 유예 창을 max(규칙 `for`)로 늘리는 안은 재시작마다 해소 판정을 최대 1시간 늦추고, outage
  tolerance를 넘긴 경우를 규칙별로 정확히 가리지 못해 버렸다. 대신 울리는 `prometheus_alerts` 경보를 `plane-watchdog/held-alerts.json`
  (0600, 바뀔 때만)으로 넘겨 기동 때 장부를 다시 채운다 — 기존 "울리던 경보의 pending은 유지" 규칙이 그대로 이어지고, `since`가
  유지되며, 정말 사라진 경보는 첫 정상 관측에서 해소된다. 규칙이 꺼져 있으면 되살리지 않는다.
- 유예 창 동안 점검 상태가 "정상"으로 보이던 것 → `grace`("유예 중", 상세에 남은 시간·발화·유지 수). API `checks[].state`와 패널.
- T-MGR-06p: `kor-travel-weather-prometheus`(registry container·weather target services/runtime_services/containers·`compose_binds`,
  reload init step, compose 서비스, `config/kor-travel-weather/prometheus.yml` — 멈춘 n150 `127.0.0.1:14101`을 긁던 사본, C6c 특권 예외,
  own 지문 두 줄)를 지웠다. 중앙 Prometheus가 쓰는 `kor-travel-weather-metrics-token` secret은 그대로다. weather-web의
  `WEATHER_API_INTERNAL_URL: http://127.0.0.1:14101`은 경보와 무관한 n150 시절 값이라 이 범위 밖이다(odroid는 이 compose를 쓰지 않는다).

## 2026-12-03 — weather 규칙 사본을 weather #329·#330(`a114e057`, 수집 정지·credential 없음 경보)으로 갱신

- `config/prometheus/rules/kor-travel-weather.yml`을 weather `a114e0576d322fc2334bc13f15b4d4ff1950a152`의
  `deploy/prometheus/alerts.yml`로 통째 교체(본문 바이트 동일, source 줄만 갱신). 새 규칙 `KorTravelWeatherCollectionStalled`(warning,
  `ktw_sync_last_success_age_seconds > ktw_sync_stall_threshold_seconds`) 포함, #330의 `KorTravelWeatherCredentialMissing`(warning)까지 15 rules — promtool v2.53.1 `check rules` SUCCESS.
- 적용 순서 게이트(`docs/weather-alerting.md` §5-0): weather `a114e057`이 odroid에서 돌고 `/metrics`의 정지 gauge가 켜진 pair 수만큼
  나오며 모두 임계 아래일 때만 n150에 설치한다. `CollectionStalled`는 `critical_alertnames`에 넣지 않는다.

## 2026-12-03 — weather 경보 평가·발송 공백 닫기(ADR-70)

- 실측(읽기 전용): n150 중앙 Prometheus `/api/v1/rules`는 빈 목록, weather 수집은 code-server(12203)뿐, n150에서 odroid weather API
  `/metrics`(12201)는 401(닿고 token을 요구), n150에는 weather 체크아웃이 없다. weather 자체 Prometheus(14104)는 odroid에 없다(T-MGR-04r).
  Alertmanager는 없고 외부 발송은 수집 경보 Telegram뿐이다 — 그래서 weather 경보는 평가도 발송도 되지 않았다.
- 결정(ADR-70): odroid에 weather Prometheus를 되살리지 않고(ADR-58 결정 11 "odroid에는 exporter만", odroid 포화, 저장소 밖 compose) n150
  중앙 Prometheus가 weather API를 bearer secret으로 직접 수집·weather 규칙 사본을 평가한다. 발송은 Alertmanager 대신 수집 경보 규칙
  `prometheus_alerts`(같은 Telegram 경로·요약·억제·해소). ADR-58 결정 11의 weather-federate 계획을 대체한다.
- 변경: registry `metrics_job`(weather 규칙의 `kor-travel-weather-dagster`)·`metrics_bearer_secret` → 파생 job·`authorization.credentials_file`;
  `prometheus` 서비스에 compose secret·`config/prometheus/rules` 디렉터리 bind, `rule_files`; weather 규칙 사본(weather `c4af8706` — #328 상태 기반 sync 실패 경보 포함);
  수집 경보 규칙 둘(`prometheus_alerts`·`prometheus_unreachable`); CI에 promtool 검사; `.env.example`에 `KOR_TRAVEL_WEATHER_METRICS_TOKEN`
  (compose가 이미 `:?`로 요구하던 값); `docs/weather-alerting.md`(구성·사본 갱신·n150 적용 체크리스트).
- weather 쪽 변경은 없다(`/metrics` 인증·포트 그대로). 사본은 weather #328 머지본 `c4af8706`(`ktw_sync_failing` 상태 기반
  SyncFailed·`keep_firing_for: 15m`, SchemaDrift 둘째 갈래, SyncStateUnknown `absent()`)이고 promtool v2.53.1로 13 rules 통과. 그래서
  **Manager 적용은 weather `c4af8706`이 odroid에서 돈 뒤**다 — 먼저면 `KorTravelWeatherSyncStateUnknown`이 30분 뒤 거짓으로 울린다.
- 리뷰 반영(정확성·운영): Prometheus 재시작 직후 pending·빈 목록을 해소로 읽던 것(위험 경보면 거짓 "[해소]" + 6시간 억제) —
  이미 울리는 경보의 pending은 유지, 기동 시각 + for-grace-period + 1분 동안 해소 판정 보류. Manager 재시작 직후 한도 밑 실패가
  `prometheus_unreachable`을 거짓 해소하던 것, 같은 대상 심각도 둘이면 높은 쪽, 모양 어긋난 항목·예상 밖 예외를 이 규칙에 가둠,
  HostProbes 시험. weather API 수집 30초(`metrics_interval`). `critical_alertnames`(ScrapeDown·SyncStateUnknown 즉시). 문서: symlink
  release라 `--force-recreate` 필수, 0단계 하드 스톱(`ktw_sync_state_pairs` ≥ 1 — 2026-12-03 실측 0), token은 HTTP 200, 규칙 13개,
  code-server job 이름 변경의 series 끊김.
- 남은 것: n150 적용(Codex), `KTDM_ALERT_TELEGRAM_CHAT_ID`(소유자), T-MGR-06p(weather Prometheus 잔재 정리).

## 2026-12-02 — PinVi 장소 상세 날씨 weather 직결 token 배선

- 출처: Map ADR-135·PinVi ADR-086 — 장소 상세 날씨(예보 팝업·"+N"·지난 날의 아침/점심/저녁·관리 weather-values)는 pinvi-api가
  weather 상세 표면(`/v1/service/weather/*`, weather ADR-107, weather #324 배포 2026-12-02)에서 직접 읽는다.
- 변경: root `.env`의 새 원천 `KOR_TRAVEL_WEATHER_SERVICE_READ_TOKEN`(odroid weather API와 같은 값, 관리자 token과 다름)을
  pinvi-api에만 `PINVI_KOR_TRAVEL_WEATHER_SERVICE_TOKEN: ${KOR_TRAVEL_WEATHER_SERVICE_READ_TOKEN:-}`으로 넘긴다. 주소는 기존
  `PINVI_KOR_TRAVEL_WEATHER_BASE_URL`. 빈 값은 PinVi가 Map 경로로 읽는다.
- 시험: `test_pinvi_api_alone_reads_the_weather_detail_read_token`(값·받는 서비스·`.env.example`), 가림 규칙 매개변수에 두 이름 추가.
- 적용: n150 root `.env`에 값을 넣고(odroid에서 옮김, 화면 출력 없이) pinned 재구축으로 pinvi-api 재생성. 이 이름을 읽는 PinVi
  이미지보다 먼저 배포돼도 무해하다.

## 2026-12-02 — PinVi 주유소 상세 transport 직결 env 배선

- 출처: 소유자 결정 — pinvi-api가 주유소 상세(가격 분포·등급, 30일 가격 추이)를 Opinet uni_id로 transport의 token 보호
  내부 export에서 직접 읽는다. 지금까지 transport 주소·token은 Map API·Map code-server만 받았다.
- 변경: pinvi-api에 `PINVI_KOR_TRAVEL_TRANSPORT_BASE_URL: ${KOR_TRAVEL_MAP_KOR_TRAVEL_TRANSPORT_BASE_URL:-<registry 파생 기본값>}`과
  `PINVI_KOR_TRAVEL_TRANSPORT_SERVICE_TOKEN: ${KOR_TRAVEL_MAP_KOR_TRAVEL_TRANSPORT_SERVICE_TOKEN:-}` — Map과 같은 원천 변수라
  새 비밀·두 번째 사본이 없다(AGENTS DO NOT 15 "유도"). 주소는 ADR-58 R2 스캔이 자동으로 대조하고(`_KNOWN_CONSUMERS` 하한에 추가)
  root `.env` 재정의는 `targets validate`가 거부한다. 빈 token은 PinVi가 기능 꺼짐으로 본다. 같은 PinVi API 이미지의 두 번째
  정의 `pinvi-admin-bootstrap`(bootstrap profile one-shot migration)과 PinVi Dagster code-server는 transport를 부르지 않아 넣지 않았다.
- 시험: `test_pinvi_api_reads_transport_exports_from_the_map_sources`(값·받는 서비스·원천 token의 도달 범위·`.env.example`),
  가림 규칙 매개변수에 PinVi token 이름 추가.
- 적용: pinned 재구축으로 pinvi-api 재생성. 이 이름을 읽는 PinVi 이미지보다 먼저 배포돼도 무해하다(모르는 env는 무시).

## 2026-12-01 — 2차 배포 운영 스위치 배선(위키백과·관광사진 공개 노출·표준데이터, Map ADR-130·131·132·PinVi ADR-082)

- 출처: Map #1587(위키백과 보조 안내, ADR-131, 머지됨)·#1584(`feat/tourapi-extra-services`, 관광사진 읽기 kill switch, ADR-130
  결정 8)·#1588(`feat/standard-data-files`, 도시공원·체험마을, ADR-132)과 PinVi #823(ADR-082, 머지됨). 서비스는 env_file 없이
  environment 키만 받아 배선이 없으면 운영에서 끌 수 없었다.
- 변경: Map API·code-server `KOR_TRAVEL_MAP_WIKIPEDIA_ENABLED`(같은 원천 변수, `:-true`), code-server
  `KOR_TRAVEL_MAP_WIKIPEDIA_RUN_PLACE_BUDGET`(`:-` = Map 기본 1,000; 첫 run은 root `.env`에서 100~300), Map API
  `KOR_TRAVEL_MAP_TOURAPI_PHOTO_GALLERY_PUBLIC_ENABLED`(`:-true`), code-server `KOR_TRAVEL_MAP_STANDARD_{CITY_PARKS,RURAL_EXPERIENCE_VILLAGES}_ENABLED`
  (`:-true`)·`KOR_TRAVEL_MAP_STANDARD_RETIRE_MAX_ABSENT_RATIO`(`:-` = Map 기본 0.10), pinvi-api `PINVI_WIKIPEDIA_ENABLED`(`:-true`).
  위키백과 조정값 넷(재판정 주기·호출 간격·안정 시간·User-Agent)은 Map 기본값이 운영값이라 배선하지 않았다(근거는
  docker-management 7.4a). Map이 쓰지 않게 된 `KOR_TRAVEL_MAP_VISITKOREA_DETAIL_PET_DAILY_BUDGET` 삭제, TourAPI 부가 서비스 주석의
  "Map ADR-129"를 "Map ADR-130"으로 정정. 시험 `test_phase2_content_switches_reach_only_their_readers`(받는 서비스·기본값·
  `.env.example`·가림 규칙 비해당)와 `test_unwired_wikipedia_knobs_and_the_retired_pet_budget_reach_no_service`, docker-management 7.4a(표·절차).
- 숫자 기본값: 빈 기본 `:-`로 두었다(Map `env_ignore_empty` — 숫자를 compose에 적으면 Map 기본값과 두 정본, 7.3d와 같은 규칙).
- 표준데이터 세 이름·기본값은 Map #1588 head `ffa7cf3c`에서 확정됐다. Dagster 적재 asset만 읽고 Map API는 읽지 않아
  code-server에만 배선했다.
- 적용: 해당 Map·PinVi 이미지와 함께 `run-pinned-rebuild-once`(apply-core-candidate는 실행 중 env를 보존해 새 값이 안 들어간다).
  모르는 env는 Map·PinVi가 무시하므로 기능이 든 이미지보다 먼저 배포돼도 무해하다.

## 2026-11-30 — PinVi 개인정보 보존기한 파기 스위치 배선(PinVi ADR-083, #826)

- 출처: PinVi #826(적대 리뷰 — 되돌릴 수 없는 삭제의 kill switch가 운영 compose에 배선되지 않으면 env로 끌 수 없다).
- 변경: pinvi-api·pinvi-dagster-code-server에 `PINVI_RETENTION_EXECUTE_ENABLED`·`PINVI_RETENTION_AUTO_EXECUTE_ENABLED`(모두
  `:-false` = 앱 기본값 — code-server는 두 값이 모두 켜지고 승인이 유효할 때만 예약 영수증을 판정한다). 운영 렌즈 재리뷰 반영:
  code-server에도 kill switch, 멈춤 절차는 두 값 모두 false, 복원 전 kill switch 끄기, 켤 때 `run-pinned-rebuild-once`. `.env.example` 2줄, 시험
  `test_pinvi_retention_switches_default_off_and_reach_only_their_readers`, docker-management 7.4.
- 적용: PinVi #826 이미지와 함께 pinned 재구축. 기본 false라 이 배선만으로는 아무것도 지우지 않는다. 켜는 순서는
  docker-management 7.4(승인 24시간 뒤부터 파기).

## 2026-11-29 — Map TourAPI 부가 서비스 스위치 배선(관광사진·고캠핑·두루누비, Map ADR-129)

- 출처: Map ADR-129(관광사진 장소 이미지·고캠핑 캠핑장 place·두루누비 코스 route). Map code-server는 env_file 없이 environment
  키만 받아 배선이 없으면 운영에서 서비스별로 끌 수 없었다(코드 기본값 — 켜짐·하루 900 — 으로만 돈다).
- 변경: Map code-server(run worker)에 `KOR_TRAVEL_MAP_TOURAPI_{PHOTO_GALLERY,GOCAMPING,DURUNUBI}_ENABLED`(`:-true`, 빈 값은 bool
  검증 실패)와 `…_DAILY_BUDGET`(`:-`, Map 기본 900) 6개. `.env.example` 6줄, 시험
  `test_map_tourapi_extra_service_switches_reach_only_the_run_worker`, docker-management 7.4.
- 적용: Manager 설치 → pinned 재구축으로 code-server 재생성. Map 쪽 PR이 배포되기 전에는 이 env를 읽는 코드가 없어 무해하다.

## 2026-11-29 — 이미지 라이선스 스위치 배선(공공누리 제2·4유형·미확인 국가유산 이미지)

- 출처: PinVi #818(ADR-080, `PINVI_KOGL_NONCOMMERCIAL_IMAGES_ENABLED` — 제2·4유형 표시, 비상업 동안 true·상용화 시 false)과
  PinVi #822(ADR-081, `PINVI_UNVERIFIED_HERITAGE_IMAGES_ENABLED`)·Map `feat/heritage-images-unverified`(ADR-126 개정,
  `KOR_TRAVEL_MAP_ALLOW_UNVERIFIED_HERITAGE_IMAGES`) — 미확인 국가유산 이미지, 내부 테스트 단계 한정(소유자 결정 2026-11-29).
  pinvi-api·Map 서비스는 env_file 없이 environment 키만 받아 배선이 없으면 운영에서 끌 수 없었다.
- 변경: pinvi-api에 PinVi 두 이름, Map API·code-server(run worker)에 Map 한 이름(같은 원천 변수) — 모두 `${…:-true}`(앱 기본값과
  같다). `.env.example` 세 줄, 시험 `test_unverified_heritage_image_switches_default_on_and_reach_only_their_readers`와 pinvi 표면
  시험의 제2·4유형 단언, docker-management 7.4.
- 끄기: 상용화 시 `PINVI_KOGL_NONCOMMERCIAL_IMAGES_ENABLED=false`; 정식 공개 전(국가유산청 회신 전) PinVi·Map 미확인 이미지
  스위치 둘을 함께 false. 적용은 pinned 재구축으로 해당 컨테이너 재생성(7.5c와 같다).

## 2026-11-29 — PinVi 운영 알림 chat id 배선(`PINVI_TELEGRAM_ADMIN_CHAT_ID`)

- 출처: pinvi-api에 시스템 봇 token·planner 키만 있고 운영(Admin/CPO) 알림 chat id가 없어 PinVi `deliver_admin_notification`
  (`apps/api/app/services/telegram_notify.py`, 설정 `pinvi_telegram_admin_chat_id` 기본 "")이 늘 `skipped`였다 — 운영 알림이 꺼져 있었다.
- 변경: pinvi-api environment에 `PINVI_TELEGRAM_ADMIN_CHAT_ID: ${PINVI_TELEGRAM_ADMIN_CHAT_ID:-}`, `.env.example` 빈 자리,
  `test_pinvi_api_receives_the_telegram_admin_chat_id`(pinvi-api만·빈 기본·예시 줄), docker-management 7.5a.
- 빈 값: 앱 기본과 같은 ""라 `skipped`(배선 전과 같다), 기동을 막지 않는다. PinVi에서 이 이름을 읽는 곳은 apps/api뿐이다.
- 적용: Manager 설치 → pinned 재구축으로 pinvi-api 재생성(apply-core-candidate는 실행 중 env를 보존해 새 이름이 안 들어간다, 7.5c와 같다).

## 2026-11-29 — Common py 0.1.0.dev3 채택(공용 Dagster host 이미지)

- vendor wheel dev2(`f1faf56`) → dev3(`aefdc86`, prerelease `py-v0.1.0.dev3`, SHA256 `4b282edf…eb80`, SHA256SUMS·asset digest 일치).
  변화는 새 모듈 `kortravelcommon.dagster_ops` 하나(기존 21개 package 파일·entrypoint·plugin·의존성 불변) — Map·PinVi code-server가
  이미 잠근 Common과 host 이미지를 맞춘다.
- 독립 재빌드: release sdist(내용이 Git archive와 byte 동일) → uv 0.11.21 wheel이 byte 동일. Git archive 직접 빌드는 zip 파일
  mode(0664/0644)만 다르다. RECORD 27행·package 22개 Git bytes 대조.
- 잠금 Common 한 줄, host 이미지 tag `fc52552976c61b10` → `059c2c24e91e78ce`. WSL amd64 빌드·설치본 버전·`dagster_ops` import·
  `pip check` 확인. 적용(운반·converge)은 [daemon-pool-adoption.md](daemon-pool-adoption.md) "Common py 0.1.0.dev3 채택".

## 2026-11-28 — Dagster 서비스 상세 제어

등록된 Dagster 코드 서버와 공용 데몬 상세 화면에 Common UI를 사용해 로그, 강제 종료, 재시작을 제공한다. 새 조작은 로컬 등록 서비스에만 허용하며 Manager의 운영 변경 잠금을 사용한다.

## 2026-11-28 — PinVi containing-areas 플래그 기본 켜짐

- 출처: Map 국립공원 경계가 운영에 적재돼 소유자가 PinVi 장소 상세 카드의 containing-areas(Map `GET /v1/features/{id}/containing-areas`)를
  켜기로 했다. PinVi `pinvi_map_containing_areas_enabled`(앱 기본 false)는 `apps/api`만 읽는다(PinVi main grep — web·ETL 없음).
- 변경: pinvi-api environment에 `PINVI_MAP_CONTAINING_AREAS_ENABLED: ${PINVI_MAP_CONTAINING_AREAS_ENABLED:-true}`(root `.env`의 false가
  kill switch), `.env.example`에 `=true`, `test_pinvi_api_reuses_the_map_service_token_for_transport`에 값·pinvi-api 외 비수신·예시 줄 고정.
- 적용: Manager 설치 → pinned 재구축으로 pinvi-api 재생성(실행 중 env를 보존하는 apply-core-candidate로는 새 이름이 안 들어간다, 7.5c와 같다).

## 2026-11-28 — odroid `dagster-plane converge`가 n150 전용 pinned 폐포에 막힌다(#632 회귀)

- 증상: #657(`4f7ede8`) 설치 뒤 odroid에서 `sudo -n …/ktdctl dagster-plane converge --dry-run`이 `capture_transaction_unlocked`에서
  `ComposeCandidateContractError: scoped compose dependency has no local owner`로 거부됐다. plane은 그대로 10-26 instance 파일
  (`a7d907c4…`, max 5)을 붙이고 있다.
- 원인: #632(`a8af439`, 2026-11-23)가 converge를 재구축과 같은 pinned 폐포(`_pinned_runtime_compose_scope`)로 잡게 했다. 그 뿌리
  (Map·PinVi slot·one-shot writer·Concierge API·Map/PinVi Dagster family)는 n150에만 소유자가 있다 — odroid에서는 plane 둘만
  지역 소유라 converge가 dry-run까지 늘 거부된다. #632 전(10-15 T-MGR-06j부터)은 전체 문서 capture였다.
- 수정: converge는 Map·PinVi가 이 호스트에 있을 때만(`_pinned_runtime_hosted_here`, registry `host:`) pinned 폐포를 쓰고, 없으면
  #632 전처럼 전체 문서로 잡는다. n150은 그대로다. 재구축은 odroid에서 종전대로 거부한다. plane `run`/`up`은 어느 쪽이든 호스트
  소유 검사를 지난다.
- 검토한 다른 길: plane 폐포만(plane·storage migrate·db-init·공용 PG — 전부 odroid 소유)으로 좁히면 C6c 보호값 검사(Map·PinVi 필수
  서비스 집합, Map 이미지 provenance)가 범위 밖 서비스를 요구해 거부된다. 그 검사를 호스트별로 푸는 것은 보장을 덜어 내는 변경이라
  하지 않았다.
- 운영 읽기 전용 확인(설치본 `4f7ede8` 위에 in-process로 같은 분기를 흉내 낸 dry-run, 아무것도 바꾸지 않음): `outcome: would_recreate`,
  health 둘 다 healthy, drift는 instance digest `a7d907c4…` → `019a64eb…`·bind·daemon/webserver pool env·로그 상한, 그리고
  `images`가 셋 다 `kor-travel-dagster-host:fc52552976c61b10 is not on this host` — `--confirm` 전에 arm64 host 이미지 운반(§8.2)이 먼저다.
- 문서: prod-deployment §8.2 render 폐포(호스트별), "호스트별 공용 instance 상한 보존"의 낡은 odroid WARNING 문장(#634에서 INFO).

## 2026-11-28 — odroid 공용 Dagster 용량: 전역 5→6, weather location 3→4(ADR-69)

- 출처: weather `W-EXPORT-PREBUILT-CAPACITY-20261126`. 소유자 승인 — A3 export 사전 구성(`weather_export_prebuild_job`)이 우선순위 10
  뒤에도 queue에서 기다렸다(p75 189초·최대 579초). 시뮬레이션 예상 적중 19% → weather 4 22% → weather 4·전역 6 29%.
- 운영 읽기 전용 확인(2026-11-28 22:00 KST): odroid daemon·webserver는 2026-10-26 instance 파일(`a7d907c4…`)을 붙이고 있다 —
  `max_concurrent_runs` 5, weather 3·transport 3·geo 1, `dequeue_interval_seconds` 30. 설치된 Manager(`299c984`)의 `show`는 다른 파일
  (`eea24b35…`, max 5)을 가리킨다 — plane은 그 뒤 수렴되지 않았다. 그래서 이 변경을 적용하는 수렴은 main에 쌓인 다른 instance 변경
  (#634 queue 재시도·INFO 로그, #643 공정성 등)도 함께 싣는다.
- 변경: `config/docker-targets.yml` `hosts.odroid` 두 값과 근거 주석. 기본 `dagster.yaml`·n150은 불변. 시험
  `test_every_location_cap_is_below_its_host_global_budget`·`test_committed_odroid_tunings_are_explicit_and_n150_inherits`의 기대값,
  [dagster-tenant-fairness.md](dagster-tenant-fairness.md) §2 값·위험·배포 뒤 관측과 §3 weather 예외(`weather_export_prebuild_job` 10)
  기록, ADR-69, daemon-pool-adoption 연결 예산(odroid run worker 약 10→12).
- 렌더 비교(Manager `_host_configuration`): odroid digest `e8b5e65b2ae1f068` → `019a64ebd9093205`(전역 6·weather 4만 바뀜),
  n150 `1e05358ad1da0763` 그대로.
- 시험: ruff, `test_dagster_shared_config.py`·`test_shared_dagster_host_instance.py`·`test_dagster_runtime_limits.py`·
  `test_concierge_shared_dagster.py`·`test_dagster_shared_workspace_is_derived.py` 173 passed(WSL).
- 위험(소유자 수용): odroid load 21~27·메모리(weather code-server 2.5 GB 상한을 최대 4 run이 나눔)·provider 동시 호출.
  배포 뒤 볼 것은 fairness 문서 §2.

## 2026-11-27 — Map TourAPI 상세 호출 예산 env 배선(Map ADR-125)

- 출처: Map ADR-125(kor-travel-map PR #1564·#1565) — TourAPI `detailCommon2`·`detailIntro2`·`detailImage2`·`detailPetTour2`·
  무장애 `detailWithTour2`의 하루 상한·run 예산을 Map settings env로 덮을 수 있게 했다. 운영계정 트래픽 증설이 승인되면
  루트 `.env`만 바꾸면 된다.
- 변경: `kor-travel-map-dagster-code-server` environment에 `KOR_TRAVEL_MAP_VISITKOREA_DETAIL_{COMMON_DAILY,COMMON_ATTRACTION,
  COMMON_FESTIVAL,INTRO_DAILY,IMAGE_DAILY,PET_DAILY,ACCESSIBILITY_DAILY}_BUDGET` 일곱(`${VAR:-}` — 비우면 Map 코드 기본값:
  detailCommon2 하루 900·관광지 850·축제 50, 나머지 op 하루 각 900). run worker가 이 컨테이너의 자식이라 여기만 둔다.
  `.env.example`에 빈 값으로 기재.
- 순서: Map 쪽(빈 값 = 기본값 validator)이 들어간 이미지 전에 이 compose를 설치해도 Map 구판은 모르는 env를 무시한다(문제 없음).
- 시험: compose·env 관련 backend 시험은 main과 같은 결과(컨테이너 root 실행 환경 탓 기존 실패 18건 동일, 새 실패 없음).

## 2026-11-27 — PinVi Google 회원가입·로그인 OAuth env 배선

- 출처: 소유자 — PinVi Google 회원가입·로그인이 사라졌다. 읽기 전용 확인(env 이름·길이만, 값 미출력): root `.env`에
  `PINVI_GOOGLE_OAUTH_CLIENT_ID`·`PINVI_GOOGLE_OAUTH_CLIENT_SECRET`·`PINVI_OAUTH_CALLBACK_BASE_URL` 세 값이 있는데 `pinvi-api-latest`
  env에는 이름이 없었다. 공개 API의 `/auth/oauth/providers`가 google `enabled: false`라 web 로그인 화면이 버튼을 숨겼다.
- 원인: PinVi 자체 compose(`infra/docker-compose.app.yml`, PinVi #467)는 세 이름을 넘겼지만, 배포가 Manager compose로 옮겨 올 때
  빠졌다(Manager 이력에 그 이름이 한 번도 없다).
- PinVi 원문 확인: provider는 client id·secret 둘 다 있어야 켜진다. redirect_uri는 `<callback base>/auth/oauth/<provider>/callback`
  이고 API 라우터에 `/api/v1` prefix가 없다(공개 API origin에서 `/auth/oauth/providers` 200, `/api/v1/...` 404 실측). callback은 API
  host에 세션 쿠키를 심고 `PINVI_WEB_BASE_URL`로 303한다 — web이 같은 API host를 직접 부르므로 이메일 로그인과 같은 쿠키다.
- 배선: 세 이름을 pinvi-api에만 `${…:-}`(callback 기본값은 `PINVI_PUBLIC_API_URL` → web과 같은 fallback). 가림: secret은 기존 `SECRET` 조각,
  client id·callback은 공개 값이라 가리지 않는다. C6c는 pinvi-api env를 정확 목록으로 묶지 않아 바꿀 것이 없다. Naver·Kakao는
  root `.env`에 키가 없어 배선하지 않았다(Kakao REST key는 Kakao Local도 켜므로 키를 받을 때 따로).
- 시험: `backend/tests/test_pinvi_google_oauth_env_wiring.py`(6건). 문서: docker-management.md 7.5c.
- n150 적용(2026-11-27): 설치 전 읽기 전용 점검 — 설치본 compose 렌더와 실행 중 env 비교에서 pinvi-api 차이는 OAuth 세 이름 추가뿐(나머지 서비스는 설치 전 기준선과 같음), callback 재정의 값과 `PINVI_PUBLIC_API_URL`·web 번들의 API origin이 같은 https origin.
  `311853a` 설치·`pin rebind-execution`·`pin verify`=0 → 같은 pair pinned 재구축(chain17 회전 건너뜀, rebuild committed, D1 40/40·D2 11 passed). 확인: providers google `enabled: true`, start의 `redirect_uri` 일치·PKCE S256, Google authorize가 로그인 화면까지 진행, web 로그인 화면 버튼 표시. 실제 Google 로그인 1회는 소유자 몫. 롤백: `0fc669c` 재설치·rebind 뒤 같은 pair pinned 재구축.
- 적대 리뷰 2인(보안·OAuth 흐름/운영) 반영: callback 쿠키는 callback host에만 붙어 web이 부르는 API origin(`NEXT_PUBLIC_PINVI_API_URL`
  = `PINVI_PUBLIC_API_URL`)과 같아야 한다 — 기본값을 앱 기본값(`localhost`, web fallback `127.0.0.1`과 다른 host)에서
  `PINVI_PUBLIC_API_URL` 유도로 바꾸고 web과 같은 원천·fallback을 시험으로 묶었다. 끝 `/` 금지, start 호출의 부작용(state 행·rate
  limit)과 body, 동의 화면 게시 상태를 문서에 넣었다. 시험 sentinel이 Google secret 접두사를 쓰지 않게 했다. 후속: callback base
  형식 검증(https·localhost 아님·끝 `/` 없음)은 PinVi validator가 자연스러운 자리, `PINVI_RATE_LIMIT_CLIENT_IP_HEADER` 미배선(앞단
  proxy 뒤에서 OAuth rate limit이 IP 하나로 묶일 수 있음) 확인.

## 2026-11-26 — Concierge UI 지도 키를 실행 env 이름으로 (Concierge T-212)

- 출처: Concierge가 브라우저 지도 VWorld 키를 build arg 대신 UI 서버 실행 env `KTC_VWORLD_BROWSER_KEY`에서 읽게 바뀌었다
  (Concierge PR #290). 옛 이름 `NEXT_PUBLIC_VWORLD_SERVICE_KEY`는 `next build`가 번들에 박는 이름이라, Manager가 실행 env로
  넘겨도 운영 `prebuilt` 이미지에는 효과가 없었다(2026-11-18~25 지도 "키 없음").
- 변경: `docker-compose.yml` UI environment와 C6c `_CONCIERGE_UI_VWORLD_KEY_ENV`의 대상 이름만 바꿨다. 원천 root 이름
  `KOR_TRAVEL_CONCIERGE_UI_VWORLD_SERVICE_KEY`와 그 형식 검사(비어 있지 않음·CR/LF 없음)는 그대로라 root `.env`는 바꾸지 않는다.
  C6c 정확 allowlist가 옛 이름을 거부한다. `build` 시작 모드도 같은 environment 블록이라 키는 build 입력이 아니고 start 뒤 서버가 읽는다.
- 시험: 실제 `docker compose config` 렌더에서 UI env `KTC_VWORLD_BROWSER_KEY` = root 값·다른 VWORLD 이름 없음·옛 이름 Compose 거부
  (`test_f1d_compose_contract.py`), 두 시작 모드 projection의 UI env(`test_concierge_activation.py`), raw allowlist(`test_docker_service_config.py`).
- 적대 리뷰 반영: (1) 새 이름이 가림 조각 어디에도 걸리지 않아 inspect env 화면에 원문이 나갈 뻔했다(옛 이름은 `SERVICE_KEY`로
  가려졌다) — `SENSITIVE_KEY_PARTS`(+frontend 거울)에 `BROWSER_KEY`. (2) root 값 형식을 Concierge 판정과 맞췄다 — 영숫자·`-`·`_`만,
  `your_..._here` 자리표시자 거부(UI가 "키 없음"으로 볼 값을 재생성 전에 막는다). (3) 문서: 키 교체는 `activate-concierge`로 네 runtime
  재생성, Manager와 UI 이미지는 짝으로 되돌린다(새 Manager + 옛 이미지 `build` 모드 = 키 없음).
- 배포 순서: 이 Manager를 먼저 설치한다(운영 `prebuilt`의 기존 키 포함 이미지는 그대로 동작) → 키 없이 빌드한 Concierge UI 이미지로 `activate-concierge`.
- n150 적용(2026-11-26): 설치 전 읽기 전용 점검 — root 키 값이 새 형식 검사를 통과하고, 같은 값이 Map·PinVi의 `NEXT_PUBLIC_VWORLD_API_KEY`로 공개돼 C6c env_file 검사(ADR-56 3항)에 걸리지 않는다. `0fc669c` 설치·`pin rebind-execution`·`pin verify`=0(직전 `ac0e28c`, 롤백은 그 리비전 재설치 + Concierge UI도 T-212 이전 이미지로 짝 롤백). 이어 Concierge UI만 교체해 live UI e2e 91/91.

## 2026-11-25 — Transport core 적용 성공 뒤 post-deploy warm 자동 호출

- 출처: Transport `scripts/post-deploy-warm.sh`(ADR-016 본문 준비·loopback export smoke)를 운영자가 배포 뒤 손으로 불렀다. Transport
  런북이 "Manager 자동 호출은 후속"으로 남긴 항목이다.
- 변경: `service-release apply-core-candidate transport --confirm`이 current를 발행(`success: true`)하면 CLI가 G·project lease를
  푼 뒤 승인 SHA의 스크립트 blob을 600초 상한으로 한 번 실행하고 `post_deploy_warm`에 상태·exit code·WARN 줄·가린 출력을 남긴다.
  warm 결과는 exit code·current를 바꾸지 않는다. `--skip-post-deploy-warm`으로 끌 수 있다. 상세는
  `docs/service-current-release.md` "Transport 배포 직후 best-effort warm".
- 시험: `backend/tests/test_transport_post_deploy_warm.py`(승인 blob 실행·작업 트리 변조 무시, 로컬 Docker 고정·부모 env 비상속,
  exit 2/기타, 프로세스 그룹 timeout, 스크립트 부재, env 미독 시 본문 보류, 실제 config의 project·port 유도, CLI의 성공 confirm만
  호출·dry-run/실패 미호출·skip). 운영 호스트 실행은 하지 않았다.
- 적대적 리뷰(James 운영·Popper 실패 모드) 반영: warm 중 SIGTERM·SIGHUP·Ctrl-C와 warm 안 예외가 배포 JSON·exit code를 잃게 하던
  경로를 막고, GNU `timeout`의 별도 process group까지 session 단위로 죽이며, 가림 전 잘린 줄 버림·env 파일 부재 fail-closed·
  `IP:HOST:CONTAINER` 포트·시작/요약 stderr 줄·skip 플래그 transport 한정을 더했다. instigator STOPPED 중 실행(Transport 런북과의
  시점 차이)은 요청대로 기본 자동을 유지하고 문서·skip으로 남겼다 — Transport 런북 갱신은 후속.

## 2026-11-25 — frontend 배포 문서를 WSL 빌드·디렉터리 교체 절차로 고침(운영 박스 빌드 금지)

- 출처: 소유자 결정(2026-11-24) — 이미지·frontend 빌드는 Windows 개발 장비 WSL에서만, n150·odroid는 받기만 한다(ADR-67과 같은
  원칙). 그런데 `prod-deployment.md` §4·`common-ui-deployment.md`가 여전히 "운영 호스트에서 `npm ci`·`npm run build`"를 안내했다.
- 고침: `prod-deployment.md` §4를 2026-11-25 n150 실제 배포 절차로 다시 썼다 — `git archive`로 frontend만 풀기 → Docker
  `node:26.13.1`·npm 12.0.1에서 `npm ci`·`check:dependencies`·`next build`(운영 `.env.production`을 출력 없이 0600 사본으로, 빌드
  직후 삭제) → tar 운반·양쪽 sha256 manifest 대조 → 기존 디렉터리를 `.previous-<SHA>-<시각>`으로 보존하고 교체 → io-guard 0일 때
  `systemctl restart ktdm-frontend` → 무인증 200·`BUILD_ID` 확인. 되돌리기는 디렉터리 원복 + restart. §2의 frontend 소스 rsync 예,
  §2 odroid "앱 이미지 현지 빌드", `common-ui-deployment.md` 3~5·7단계, `dev-environment.md`·`frontend-toolchain.md`의 운영 호스트 빌드
  문구도 같이 고쳤다. ADR-58 결정 9에 "현지 빌드는 ADR-67로 대체" 표시, ADR-67 후속에 frontend 항목(done)을 넣었다.
- 남은 것(문서 밖): `scripts/verify-frontend-toolchain.sh` 머리 주석이 "배포 호스트에서 실행"을 전제한다. concierge UI의 compose 기본
  `KOR_TRAVEL_CONCIERGE_UI_START_MODE=build`는 컨테이너 시작 때 운영 박스에서 `next build`한다(§7 — `prebuilt`가 원칙에 맞는 길).
  둘 다 코드 변경이라 이 문서 PR에서 다루지 않았다.

## 2026-11-25 — 운영 대시보드 live e2e를 n150에서 root 자격 파일로 실행

- 출처: 소유자 결정(2026-11-25) — 로그인이 필요한 화면도 운영 배포 뒤 n150 live e2e로 자동 확인한다. PinVi admin live e2e의
  Docker runner 방식을 따르되 자격은 root 소유 0600 파일(기본 `/root/.ktdm-e2e.env`)에 둔다.
- 인증 구조 확인: 단일 관리자(`KTDM_ADMIN_USERNAME` + `KTDM_ADMIN_PASSWORD_HASH`, 세션 `sub` 일치)라 e2e 전용 계정을 만드는 정식
  경로가 없다. 운영 변경 방지는 live fixture가 맡는다(로그인·로그아웃 밖 GET·HEAD 아닌 요청을 끊고 시험 실패). e2e 전용 읽기
  비밀번호는 보안 영향만 검토해 제안으로 남겼다(`docs/live-e2e.md` §1).
- 추가: `scripts/n150-live-e2e.sh`(자격 파일 `sudo -n` 검사·읽기, 허용 키 3개, 값은 env 이름으로만 전달, `bash -x` 거부, 설정 고정·
  인자 제한, 컨테이너에는 `frontend/`만·`npm ci --ignore-scripts`, Node 26.13.1 SHA-256 검증, 출력 가림, `~/gate-slot.sh` 경유,
  `live_e2e_summary` 요약), `frontend/playwright.live.config.ts`(trace off, 쓰기 스펙은 `KTDM_LIVE_E2E_WRITE=1`만),
  `frontend/e2e-live/` 읽기 전용 3건 × desktop·mobile — 로그인→원장·상태 WS(재연결 반복 없음)→로그아웃, 수집 경보 패널을 운영
  응답과 대조(감시 생존·host·점검 항목 전부·role 연결 `N/60`·n150 공항 통계 "해당 없음"·외부 발송 꺼짐과 Telegram 사유),
  무인증 차단.
- 시험: `backend/tests/test_n150_live_e2e_runner.py`(22건 — xtrace·금지 인자·권한/소유자/디렉터리/심볼릭 링크/상대 경로 거부,
  허용 외 키·형식·중복·필수 키·URL 모양, 값이 argv에 없음·frontend만 mount·쓰기 opt-in·host 검증, gate 없음, 모든 경우 출력에
  비밀번호 없음). WSL Docker에서 root 0600 더미 자격으로 실제 러너를 돌려 `--list` 6건, 운영 공개 대시보드에 무인증 시험 2건
  통과(로그인 없음), 로컬 가짜 backend + 실제 production 빌드 frontend에 6건 통과·Telegram 켜짐 분기 통과·host 불일치 시 실패
  요약과 종료 코드 1, 로그에 비밀번호 없음을 확인했다. frontend type-check·lint·build 통과.
- 적대 리뷰 2인(보안·정확성) 반영: 로그인 실패 시 Playwright `error-context.md` 접근성 스냅샷에 비밀번호가 평문으로 남는 결함(blocker) → `PLAYWRIGHT_NO_COPY_PROMPT=1`·제출 뒤 비밀번호 칸 비움·결과 글 파일 비밀값 제거. WebSocket 점검이 4401로 닫힌 소켓도 통과시키던 것 → 프레임 2개 이상·열린 상태 단언. `TOKEN` 금지 단언이 Telegram 사유(토큰 변수 이름)와 모순 → 토큰 값 모양 검사. 배포 직후 첫 평가 전 실패 → 최대 5분 대기. 60초 재조회 경합 → 마지막 응답 기준 재시도. 틀린 자격의 로그인 잠금 → globalSetup 사전 로그인 1회. 그 밖에 context 단위 변경 차단·service worker 차단, `IFS= read`·`--grep '수집 경보'` 문서 수정, 비-loopback http 거부, 경로 심볼릭 링크 거부, `/usr/bin/docker`, `--shm-size=1g`, 설치·브라우저 env에서 자격 제외, flock 직렬화, EXIT trap chown, 이전 보고서 비움. 로컬 가짜 backend에서 6건·틀린 자격 사전 중단(로그인 1회)·결과 파일 비밀값 제거 확인, 계약 시험 24건.
- 재검토(2인 조건부 승인) 후속: 결과 파일 비밀값 제거를 EXIT trap에도 넣음(중단 시), 공백 정규화된 비밀번호도 가림. Playwright 1.65 실측 — 비밀번호 칸에 값이 남은 채 단언이 실패하면 `PLAYWRIGHT_NO_COPY_PROMPT=1`이어도 `error-context.md`에 값이 남는다(제거 끔: 1파일), 제거 켬: 0파일. 제거가 최종 방어다.
- 남은 것: 소유자가 자격 파일을 만든 뒤 n150에서 실제 6건 실행. 첫 실행 전 Manager frontend가 `disabled_reason` 표시가 들어간
  리비전(#641 이후)으로 배포돼 있어야 Telegram 사유 단언이 맞는다.

## 2026-11-25 — PinVi 메일(Resend) env 배선(`PINVI_RESEND_FROM_EMAIL`·`PINVI_RESEND_WEBHOOK_SECRET`·`PINVI_WEB_BASE_URL`)

- 출처: PinVi #720. n150 `trip_invite` 7통이 Resend 403으로 5회씩 실패. compose가 `PINVI_RESEND_API_KEY`만 넘겨 PinVi가 개발용 기본 발신
  주소(`send.pinvi.local`)를 썼다. 읽기 전용 확인(env 이름만, 값 미출력): `pinvi-api-latest` env에 `PINVI_RESEND_*`는 API key 하나,
  `PINVI_WEB_BASE_URL` 없음 → 앱이 읽은 web origin은 `http://localhost:12805`(메일 링크가 수신자에게 열리지 않는다).
- PinVi 원문(#720 PR) 확인: 메일은 pinvi-api outbox worker만 보낸다(ETL은 집계만). 빈 `PINVI_RESEND_FROM_EMAIL`은 기본값으로 읽고(새
  validator), 빈 webhook secret은 webhook만 503, 빈 API key는 콘솔 모드 — `${…:-}`는 기동을 막지 않는다. `PINVI_WEB_BASE_URL`은 빈 값
  validator가 없어 compose 기본값을 앱 기본값과 같은 `http://localhost:12805`로 둔다(배선만, 동작 불변).
- 배선: 세 이름을 pinvi-api에만. `.env.example`에 `PINVI_RESEND_API_KEY`(종전 누락)를 포함한 네 빈 자리. 가림: API key·webhook
  secret은 기존 `API_KEY`·`SECRET` 조각에 걸린다. C6c는 pinvi-api env를 정확 목록으로 묶지 않아 바꿀 것이 없다.
- 적용 경로 주의: `apply-core-candidate pinvi`는 env 보존이라 이 경로로는 새 이름이 들어가지 않는다(docker-management.md 7.5b).
- 시험: `backend/tests/test_pinvi_resend_env_wiring.py`(5건). 관련 compose·가림 시험 385건 통과(WSL).
- 적대 리뷰 반영(문서): `PINVI_WEB_BASE_URL`이 PinVi `/admin/system` `pinvi_web` 점검 대상이라는 영향, env·이미지 한 번의 재생성,
  재생성 전 실행 중 env와 렌더 결과의 이름 집합·값 sha256 비교(candidate 경로가 보존한 차이 전부가 함께 적용된다).

## 2026-11-25 — 공용 Dagster role 연결 한도 45 → 60(설정 키)·연결 수 경보(ADR-68)

- 소유자 결정: pool은 dev2 기본(24) 그대로, role `kor_travel_dagster_shared_app` 한도를 60으로. db-init의 리터럴 45 두 문장을
  root `.env` `KTDM_DAGSTER_SHARED_ROLE_CONNECTION_LIMIT`(기본 60, 두 plane 공통)으로 바꾸고, 양의 정수가 아니면 기다리기 전에,
  instance 비-superuser 자리 이상이면 role을 바꾸기 전에 멈춘다. 창 스크립트는 그 env 렌더 값을 읽는다.
- 두 호스트 읽기 전용 실측(PG 18.6, `max_connections` 100, superuser_reserved 3 → 자리 97): n150 client 36(이 role 13, Map
  `ktm_feature_service` 17, PinVi 3, Concierge 2), 유한 한도는 이 role과 Map DB `datconnlimit` 55 — 합 115 > 97(옛 45로도 100)이라
  칸막이이지 예약이 아니라는 경고를 문서화. odroid client 30(이 role 9, weather 8·geo 7·transport 4), 유한 한도는 이 role 하나.
  odroid host compose(`/opt/kor-travel-odroid/compose.yml`)의 db-init에도 리터럴 45가 있다 — Codex 몫.
- 수집 경보 규칙 `dagster_role_connections`: storage DB owner role의 client 연결 수 / `rolconnlimit`(-1이면 자리)이 최근 3회 평가 연속
  80%·95% 이상이면 주의·위험(심각도는 최근 관측의 최저 비율), 해소도 3회 연속 80% 밑, 측정 실패면 확인 불가·경보 유지·연속 재시작
  (다시 모으는 동안·재시작 직후 해소 없음), storage 실패 평가에서는 묻지 않음, 한도 0은 즉시 위험. `/metrics` 5종. 질의 실측 n150
  345 ms·odroid 136 ms.
- 적대 리뷰 2인(둘 다 조건부 승인) 반영: 측정 실패 뒤 첫 관측이 거짓 해소를 내고 재발화한 위험이 Telegram 360분 억제에 묶이던 것(재현)
  → 해소에도 연속 조건, 판정 전에는 관측으로 넘기지 않음; owner superuser 거부·OID 매칭·지표는 마지막 관측 한 필드; 적용 절차에
  비밀번호 일치 사전 확인(db-init이 비밀번호를 `.env` 값으로 다시 건다)·`flock -E 75`·lock 파일 모드 확인, 문서 수치·odroid 무효 문구 정정.
- n150 적용 경로: `ensure dagster`는 production 거부, plane 수렴은 db-init을 돌리지 않는다 → 설치 뒤 db-init one-shot을 lock G 아래서
  직접(무중단 — `ALTER ROLE`은 새 접속에만 걸린다). 명령·확인 질의는 [daemon-pool-adoption.md](daemon-pool-adoption.md).
- 시험: `test_plane_watchdog.py`(규칙·연속·상승·해소·측정 실패·지표·질의), `test_dagster_shared_config.py`·`test_dagster_shared_cutover_script.py`
  (env 렌더·거부), `test_dagster_shared_storage_integration.py`(격리 PG: 기본 60, 손으로 한 45를 되돌림, 50 적용, 잘못된 값·자리 이상 거부),
  `frontend/e2e/plane-alerts.spec.ts`(경보·점검 항목 화면).

## 2026-11-24 — PinVi 예약 알림 planner env 배선(`PINVI_TELEGRAM_PLANNER_KEY`·`PINVI_NOTIFICATION_PLANNER_API_URL`)

- 소유자 결정: PinVi 예약 알림 planner를 켠다. Manager compose가 `PINVI_TELEGRAM_BOT_TOKEN_DEFAULT`만 넘기고 planner 두 이름을 넘기지
  않아, root `.env`에 키를 넣어도 두 컨테이너에 닿지 않았다.
- PinVi 원문(origin/main) 확인: API는 키만 읽는다(`config.py` `pinvi_telegram_planner_key: str = ""`, 비면 내부 경로 404). code-server의
  `PinviNotificationPlannerResource`는 키와 URL을 읽는다 — 키가 비면 schedule 점검이 run을 띄우지 않고 asset은 no-op, URL이 비면
  PinVi 기본값 `http://app-api:8000`(PinVi 자체 compose의 bridge 이름 — host network인 Manager에서는 닿지 않는다). 빈 값은 어디서도
  기동을 막지 않는다 → `${PINVI_TELEGRAM_PLANNER_KEY:-}`는 안전하다.
- 배선: 키는 pinvi-api·code-server 둘에만, URL은 code-server에만 `http://127.0.0.1:${PINVI_API_PORT:-12801}`(같은 target·호스트 →
  loopback, pinvi-api `--port`와 같은 변수). root `.env` 재정의는 두지 않았다(선례 `PINVI_DAGSTER_BASE_URL`·`KTG_API_INTERNAL_URL`).
- 비밀 가림 틈: `PINVI_TELEGRAM_PLANNER_KEY`는 `secret_scrub.SENSITIVE_KEY_PARTS` 어디에도 걸리지 않아 컨테이너 상세 화면의 inspect env와
  실패 출력에 원문이 나갈 수 있었다. `PLANNER_KEY` 조각을 더하고(프런트 사본 `configValidation.ts` 동기), compose·`.env.example`의
  `*KEY` 이름 전부가 규칙에 걸리는지 보는 선언 시점 검사를 더했다(`_KEY` 전체로 넓히면 `KTDM_METRICS_REQUIRE_KEY=true`의 값이 치환된다).
- 적용 경로 주의: `apply-core-candidate pinvi`는 실행 중 env를 보존하므로 이 경로로는 새 env가 들어가지 않는다(docker-management.md 7.5a).
- 시험: `backend/tests/test_pinvi_etl_env_wiring.py`(두 서비스 수신·빈 값·URL == `--port`·registry `connection`·`.env` URL 무시·다른 서비스
  비수신·렌더 결과 가림), `backend/tests/test_secret_scrub.py`(심은 planner 키가 CLI 실패 출력·inspect env에서 가려짐, `*KEY` 이름 검사).
  [자세히](docker-management.md#75a-pinvi-예약-알림-planner-키와-내부-url-2026-11-24)

## 2026-11-24 — Common py 0.1.0.dev2 채택·운영 박스 빌드 금지(ADR-67)

- vendor wheel dev0(`b4f7f3d`) → dev2(`f1faf56`, prerelease `py-v0.1.0.dev2`, SHA256 `aa65a95e…b5c0`). 독립 재빌드(uv 0.11.21,
  `SOURCE_DATE_EPOCH=1795475640`) byte 동일, package 21개 Git bytes 일치. 잠금은 Common 한 줄만, host 이미지 tag `0a02ea5b…` →
  `fc52552976c61b10`. daemon에 pool env 셋(기본 4·4·10), webserver에 `KOR_TRAVEL_DAGSTER_WEBSERVER_POOL_PRE_PING` 기본 1을 렌더.
- 접속 예산(role 한도 45): daemon primary 상한 12 → 24, 상주 6 → 12. 상주 합 약 15(n150 실측 지금 8), 바쁜 시간 동시 최악 ≈45 —
  관측 뒤 pool 3+3 또는 한도 60(소유자). [daemon-pool-adoption.md](daemon-pool-adoption.md).
- ADR-67: `dagster-plane converge`·재구축 plane 수렴이 없는 이미지에 `--build`를 붙여 n150에서 빌드하던 것을 없앴다. WSL에서
  `scripts/dagster_host_image.py build --platform linux/{amd64,arm64}`(내용 label·receipt) → `load --ssh`(tar sha256·platform·label·
  layer digest 대조) → converge는 이미지가 있고 label·arch가 맞을 때만 `run`·`up --no-build`. dry-run `images`에 준비 상태.
  image ID는 저장소 종류(n150 containerd, odroid overlay2)마다 뜻이 달라 대조하지 않는다.
- 적대 리뷰 2인(둘 다 차단) 반영: 재구축은 slot을 멈추고 올린 뒤에 plane을 수렴하므로 이미지 검사를 무엇도 바꾸기 전으로 앞당김
  (`_require_shared_plane_images_ready`), 빈·범위 밖 Common env를 다시 만들기 전에 거부하고 새 env는 `:-` 보간, `load`가 받는 쪽 arch를
  load 전에 확인, 없음과 판독 실패 구분, compose·prod-deployment(odroid 단계·체크리스트·⓪ 운반 순서)의 빌드 진술 정정, 접속 예산에
  빠진 소비자(code-server의 instance 사용·step 하위 프로세스)와 한도 60 경로의 함정(n150은 `ensure dagster` 거부) 명시.
- WSL 빌드: amd64·arm64(qemu) 둘 다 빌드, 실제 SDK 격리 PG 스모크(migrate·daemon pool 줄·webserver pre-ping·PG 재시작 뒤 첫 요청)
  통과. 시험 `test_dagster_host_image.py`(신규), converge·adoption·shared config 시험 갱신.

## 2026-11-24 — 공용 Dagster storage 보존 정리(ADR-66)

- 소유자 결정: run SUCCESS 90일·FAILURE·CANCELED 180일, 멈춘 instigator의 14일 넘은 tick. 정리 job은 Manager 소유, 주 1회(일요일
  06:10 KST systemd timer — 공용 Dagster 밖), 배치 트랜잭션·statement/lock timeout·진행 JSON 로그·dry-run 기본, 두 plane 공통 설정.
- Dagster 1.13.24 원문 검토: `delete_run` = runs 삭제(run_tags FK cascade) + `delete_events`(event_logs·asset_event_tags·concurrency
  slot). 같은 표를 같은 순서로 SQL 한 트랜잭션에 옮기고 자산 최신 event·asset check 최신 실행·재실행 계보·backfill·slot을 쥔 run은
  남겼다. `delete_run`이 남기는 asset_check_executions도 지운다. schema가 alembic `29b539ebc72a`가 아니면 지우지 않는다.
- 실측(읽기 전용, 두 호스트): run은 공용 storage 시작(n150 09-30·odroid 10-14) 이후라 첫 실행에 지울 run 0. 멈춘 instigator tick은
  n150 70,576행(41 selector — 행 없음 35·DECLARED_IN_CODE 5·STOPPED 1), odroid 326행. 14일 안에 tick이 없는 RUNNING schedule
  14개(월 1회)는 Dagster가 다음 tick에 지우므로 제외했다 — 처음 안(창 안 tick 없음만)은 이것까지 지웠다.
- 시험: 단위 `test_dagster_storage_retention.py`, 실제 PG·Dagster storage `test_dagster_storage_retention_integration.py`.
- 적대 리뷰 2인(데이터 안전·운영/시험, 둘 다 차단) 반영: 계보 보호가 전이되지 않던 것(남는 재실행의 조상 삭제 → FROM_FAILURE 재실행·
  run group 깨짐)을 root tag 묶음 단위 삭제로, 설치본(wheel)에서 설정 경로가 venv 안을 가리키던 것을 trusted root로, lock을 tmpfiles
  디렉터리로·root 강제·already_running은 실패로, asset check 보호에 partition, 쓰기 배치마다 schema 재확인, 살아 있는 DECLARED_IN_CODE
  제외, 실패 summary에 커밋된 양, psql 원인 줄. 통합 시험은 보호마다 그 보호 하나로만 남는 run을 두어(최신 observation·partition·
  last_run_id·check·backfill·slot·대기 step·계보 ①②③) 보호를 빼면 실패하게 했다 — 이 과정에서 instigator 행 없는 selector가 NULL
  비교로 빠지던 회귀를 잡았다.

## 2026-11-24 — 공용 Dagster 테넌트 공정성: location 상한·`dagster/priority` 규칙(ADR-65)

- 소유자 결정: n150 location 상한 Map 10→4·PinVi 10→2·Concierge 2(전역 6 유지). odroid transport 3·weather 3·geo 1은 이미 전역 5보다
  작아 그대로 두고 `hosts.odroid`에 값별 근거를 주석으로 달았다(geo는 odroid 30일 실측 `full_load_batch`가 실행 상한 48시간에 닿음 등).
- `dagster/priority` 공통 규칙(실시간 10·매시 5·배치 0, 음수·10 초과 금지)의 정본을 [dagster-tenant-fairness.md](dagster-tenant-fairness.md)에
  두었다. transport는 하나(`reference_export_prepare_job` 5)를 빼고 이 값이다. Map·weather 적용은 각 저장소 PR.
- 렌더 비교(Manager `_host_configuration`, 두 호스트): n150 digest `f2e05ba624b60652` → `1e05358ad1da0763`(location 상한 map 4·pinvi 2와 Map 관리자 요청
  worker 4→2만 바뀜), odroid `3cecfb0d7790a7b0` → `e8b5e65b2ae1f068`(odroid 실효 location 상한 transport 3·weather 3·geo 1은 그대로, 직렬화에 든
  n150 location 항목만 바뀜). 다른 항목 무변화.
- 시험: `test_every_location_cap_is_below_its_host_global_budget`(두 호스트 렌더 + workspace의 location 대조), 상한 값 시험 갱신.
- 적대 리뷰(큐 의미) 반영: Map 관리자 요청 worker 상한 4가 location 4와 같아 정기·상태 적재 몫이 0이 되던 것을 2로
  줄이고 "location 안 업무 상한 < location 상한" 시험(`test_in_location_caps_leave_room_inside_their_location`)을 더했다. pool에 막힌
  run도 location 카운터를 쓰는 Dagster 동작(도는 run + pool 대기 ≥ 상한이면 막힘 — 합 10→4)을 문서에 적고 n150 수렴을 Map priority 배포 뒤로 묶었다. 14일 실측: 동시 run 최대
  Map 6·PinVi 4·Concierge 2, 새 상한을 넘던 시간 Map 0.7시간·PinVi 0.4시간.
- 적대 리뷰(시험·문서) 반영: 우선순위 분류를 "자료의 성격 + 주기"로 보강해 transport 실제 값(매시 KRIC 시간표 0 등)과 맞췄다 —
  다른 하나(`reference_export_prepare_job` 5)는 transport 확인 후속. 경계(1시간 정확, 상속되는 수동 실행, `__ASSET_JOB` 0, 요청형 sensor)를
  명시. 이 PR과 무관하던 dagster.yaml 보존 정리 주석은 되돌렸다(#645 소관). odroid 주석 근거를 고쳤다.

## 2026-11-24 — 수집 경보 code-server 자동 재시작(소유자 승인, 제한적)

- 계기: code-server grpc 프로세스 fd ≥90% 또는 location launch 연속 실패. 조건: 그 location 실행 중 run 0(읽기 전용 질의), 컨테이너당
  6시간 1회(시도 시각을 먼저 파일에 남김 — 실패도 셈, Manager 재시작에도 유지), 허용 호스트(기본 n150).
- C6c 경계: 새 경로를 만들지 않고 화면 재시작 단추와 같은 `docker_service.control_container(…, "restart")`를 쓴다 — Manager compose
  컨테이너는 C6c host lock(비대기, 배포 중이면 아무것도 바꾸지 않고 거부)과 mutation 환경 계약을 그대로 지난다. registry 밖·code-server가
  아닌 컨테이너는 거부.
- 재시작 전후 fd 진단, Telegram 결과 알림, 화면 "자동 재시작" 줄·기록·보류 사유. ADR-64 결과의 "자동 재시작 없음"을 갱신했다.
- 적대 리뷰(자동 운영 변경 안전성) 반영: 진단 뒤 재시작 바로 앞 실행 중 run·컨테이너 안 run worker 재확인(P1 TOCTOU), launch 계기는 마지막
  시도 뒤 새 실패만, 설정은 소유자 한도보다 엄격하게만, 아무것도 바꾸지 않은 거부는 30분 뒤 재시도, 깨진 기록 파일은 fail-closed, 진단 디렉터리
  충돌, Telegram이 꺼져 있으면 재시작 안 함, 모호한 location 대응 거부, 형제 프로젝트 컨테이너 거부.
- 시험: `backend/tests/test_plane_watchdog_restart.py`, `frontend/e2e/plane-alerts.spec.ts`. [자세히](plane-watchdog.md#9-code-server-자동-재시작소유자-승인-2026-11-24--제한적)

## 2026-11-24 — 수집 경보 Telegram 발송(위험 즉시·주의 하루 1회 요약)

- 소유자 결정: 외부 발송 채널은 Telegram 봇, 토큰은 PinVi 시스템 봇(`PINVI_TELEGRAM_BOT_TOKEN_DEFAULT`, Manager root `.env`) 재사용.
  받는 chat은 새 키 `KTDM_ALERT_TELEGRAM_CHAT_ID`(소유자가 넣는다; PinVi 운영 chat `PINVI_TELEGRAM_ADMIN_CHAT_ID`와 같은 값 또는 개인 chat),
  비면 발송 비활성.
- 규칙: 위험은 firing·escalated 때 바로, 같은 경보 6시간 안 반복 억제, 바로 알린 경보는 해소 1회. 주의는 매일 09시 KST 뒤 요약 한 통.
  상태는 Manager 상태 root의 JSON(0600)이라 재시작에도 중복 발송하지 않는다.
- 발송은 전이가 아니라 매 평가의 활성 경보와 "받는 사람이 아는 것"을 맞추는 방식(reconcile) — 적대 리뷰 P1 두 건(억제 창 안 재발화가
  계속되면 영영 안 알림, 발송 실패 한 번에 경보·해소가 사라짐)을 고쳤다. 해소는 그 규칙이 관측됐을 때만, 실패는 backoff 뒤 재시도,
  한 평가 5통 상한, 긴 요약도 링크 유지, 시험 env에서 실제 봇 변수 제거.
- 비밀: httpx가 INFO로 남기는 요청 URL에 토큰이 실린다(`/bot<토큰>/sendMessage`, 시험에서 실측) — `httpx` logger에 가리는 filter를 달았다.
  예외 문구 대신 종류만, 상태 API에는 변수 이름만.
- 화면: 수집 경보 패널의 발송 줄이 Telegram 발송 규칙·최근 실패·chat 미설정을 보인다.
- 시험: `backend/tests/test_plane_watchdog_telegram.py`, `PlaneAlertsPanel.test.tsx`, `frontend/e2e/plane-alerts.spec.ts`. [자세히](plane-watchdog.md#7-발송--telegram소유자-결정-2026-11-24)

## 2026-11-24 — 수집 경보: transport 공항 통계 사전집계 갱신 지연(`analytics_refresh_lag`)

- 소유자 결정: transport #283(`8041dfd`)이 남기는 공항 사전집계 갱신 지연 신호를 Manager 수집 경보(ADR-64)의 규칙으로 울린다.
  delayed=주의, stale·missing=위험, 연속 N회로 오탐 억제, 임계는 `config/plane-watchdog.yml`.
- 자료로 run 태그 `kortravel/analytics-refresh`를 골랐다(providers API `airport_analytics_cache.alerting`이 아니라). 이미 쓰는 읽기 전용
  storage 경로(`docker exec … psql`, `BEGIN READ ONLY`, 비밀번호·DSN 없음) 안에 있고, 형제 서비스 HTTP 경로·포트에 새로 기대지 않으며,
  판정은 transport가 run 시점에 한 그대로다. job이 멈추면 태그도 멈추지만 그건 tick 정지·주기 내 성공 없음이 울린다.
- 연속: 최신 run부터 경보 태그를 세고, 태그 없는 SUCCESS·`ok_values`가 끊고, 재시도 run(부모 태그를 물려받는다)·태그 없는 실패·모르는 값은
  건너뛴다. 창 안이 건너뛴 run뿐이면 판정 보류(기존 경보 유지). 심각도는 최근 N회(기본 2) 중 가장 낮은 것, 주의→위험은 `escalated` 전이
  (AlertBook 공통 — fd 경보도 같다). 공항 job 실측 간격 약 9분(odroid 11-24)이라 2회는 첫 경보 태그 뒤 약 10분이다.
- 적대 리뷰 2인(경보 의미·운영) 반영: 재시도 run 태그 상속 오탐, 실패만 이어질 때의 거짓 해소, location 활성인데 run 없음의 "해당 없음"
  은폐, 주의→위험 무통지, job이 멈췄을 때 질의 범위(창 하한 추가), transport 기준값 중복 기재(코드·설정에서 제거).
- 실측(읽기 전용, 2026-11-24): odroid 질의 51 ms, 태그 0건(#283 미배포), location 태그 값 `kor-travel-transport`. n150 storage에는 공항
  job의 10-14 이전 run만 3,268건 — 창(2시간) 안 run이 없어 "해당 없음"이고 경보가 나지 않는다(질의 0.7 ms).
- 시험: `backend/tests/test_plane_watchdog.py`(odroid 공항 run 40개 fixture 위 시나리오 재생·설정 검증·질의 실패 격리·질의 모양),
  `frontend/src/components/PlaneAlertsPanel.test.tsx`, `frontend/e2e/plane-alerts.spec.ts`(주의 경보·n150 해당 없음). [자세히](plane-watchdog.md#32-공항-통계-사전집계-갱신analytics_refresh_lag)

## 2026-11-24 — 공용 Dagster 런타임: nofile·launch 재시도·StartRun 예산·SKIPPED 보존·odroid 로그 수준(수집 실패 감사 §4 3·4·7·8·16)

근거는 Map 저장소 `docs/reports/2026-11-23-collection-failure-audit.md`. 사실은 n150·odroid 읽기 전용 조회와 Dagster 1.13.24·
dagster-postgres 0.29.24·dagster-webserver 1.13.24 원문으로 다시 확인했다.

- **nofile(완화, 근본 해결 아님)**: 두 호스트의 Dagster 컨테이너가 전부 soft 1024/hard 524288이었다(`ulimit -Sn/-Hn`,
  `HostConfig.Ulimits` 비어 있음). n150 fd 고갈은 평소 부족이 아니라 PinVi·Concierge code-server의 일회성 누수 두 건(각 55·100시간
  지속, 평소 fd 13~21개)이다. `x-dagster-nofile`(soft 8192·hard 65536 — 누수를 오래 숨기지 않게 보수적으로)을 daemon·webserver·
  공용 plane code-server 다섯(concierge·map·pinvi·geo·weather)에 붙였다. gateway(nginx)와 storage migrate one-shot은 뺐다. 누수
  원인은 PinVi·Concierge 쪽이, 프로세스별 fd 비율 경보는 경보 작업이 맡는다.
- **launch 재시도**: `run_queue.max_user_code_failure_retries` 3 → 10(간격 60초 그대로, 창 약 10분 ≥ code-server `start_period`
  600초). 재제출은 code-server가 정말 닿지 않을 때만 안전하다(아래 중복 기동) — 횟수는 그 위험을 늘리지 않는다(첫 재제출에서 갈린다). Dagster는 `DagsterUserCodeUnreachableError`·`DagsterCodeLocationLoadError`만 이 경로로 되넣고, 그새 run이 STARTED로
  넘어갔으면 되넣지 않는다(`queued_run_coordinator_daemon._dequeue_run`). 재시도 대기 동안 그 location의 dequeue 전체가 쉰다.
- **StartRun 예산**: daemon `DAGSTER_GRPC_TIMEOUT_SECONDS` 60 → 360, code-server proxy 300. 함정 — `code-server start`의 proxy는
  StartRun을 자식에 **자기** `DAGSTER_GRPC_TIMEOUT_SECONDS`(없으면 60)로 넘긴다(`proxy_server.StartRun`). daemon만 올리면 proxy가
  60초에 먼저 끊고 daemon은 gRPC `UNKNOWN`을 받는다 — odroid가 정확히 그 모양이다(daemon 360·geo 300인데 weather·transport proxy는
  기본 60). 자식의 StartRun은 run 프로세스 spawn 뒤 그 안의 dagster import·instance·run 조회가 끝나야 답한다
  (`_grpc/impl._run_in_subprocess`; definitions 적재는 그 뒤). 시작 감시(600)는 `STARTING`부터 세므로 StartRun(≤300)과
  definitions 적재가 함께 그 안에 들어야 한다. root `.env.example`의 옛 `=60` 두 줄을 비웠다(복사되면 daemon < proxy가 된다).
- **중복 기동(부모 검증, odroid 14일 "밖에서 실패" 52건 + transport `CollectionLeaseLost` 38건)**: run `30c6e83e` — StartRun이 끊기자
  queue가 재제출(남은 3→2→1)했는데 자식은 이미 run 프로세스를 띄웠다. 재제출마다 프로세스가 더 뜨고, 중복이 "Ignoring a duplicate
  run"으로 exit 0 하자 code server의 `_check_for_orphaned_runs`(run_id당 **마지막** 프로세스만 추적)가 "unexpectedly exited with
  code 0"으로 run을 FAILURE 처리했다. 원래 프로세스는 step을 성공한 뒤 lease를 잃었다. Dagster 1.13.24 `run_queue` 설정
  (`dequeue_interval_seconds`·`dequeue_use_threads`·`dequeue_num_workers`·`max_user_code_failure_retries`·
  `user_code_failure_retry_delay`·`block_op_concurrency_limited_runs`)에는 재제출 전 떠 있는 프로세스를 확인하는 것이 없다. 그래서
  방어는 예산이다 — proxy 300 < daemon 360 < 시작 감시 600(odroid host compose가 이미 쓰던 daemon 360·geo 300과 같다). 일반 예산을
  따라 오르는 schedule·sensor(60)·repository(180)·shutdown 유예(60)는 오늘 값으로 못박았다. 대가: 느린 StartRun 하나가 dequeue 루프
  (`dequeue_use_threads` 기본 false — 2026-12-11부터 true·worker 2, `docs/dagster-queue-budget.md`)를 최대 360초 붙잡는다.
- **tick 보존**: `retention`은 이미 있었다(14/7/14/14/30일). n150 `job_ticks` 46.9만 행 중 35.6만이 **보존 기간 안의** sensor
  SKIPPED(하루 약 5만)라 1.09 GB는 보존 누락이 아니라 SKIPPED 양이다 — SKIPPED 7 → 2일. 기간을 넘긴 약 7.4만 행은 Dagster가
  안 지운다: purge는 RUNNING instigator가 **자기** tick만 다음 tick에서 지운다(`_scheduler/scheduler.py`·`_daemon/sensor.py`) —
  STOPPED·DECLARED_IN_CODE(workspace 밖)·instigator 행 없는 selector의 tick이다. event_logs(2.0 GB)·runs는 Dagster 설정으로 줄지
  않는다(run 삭제가 필요 — 소유자 결정, `docs/tasks.md`).
- **odroid 로그 수준**: registry odroid의 `dagster_python_log_level: WARNING`(2026-10-26 보존)을 지웠다 — 기본 INFO(#550)를 따른다.
- **location 상한**: map·pinvi 10 > 전역 6은 무는 일이 없다는 주석만 달았다. 숫자는 테넌트 정책이라 그대로다(기존 테스트가 결박).
  공정성 상한·`dagster/priority`는 제안으로 남긴다.
- **storage 연결 풀(감사 §4 8)은 이 저장소 설정으로 못 고친다.** dagster-postgres 0.29.24의 `pg_config()`에는 pool 키가 없다
  (`postgres_url`·`postgres_db`·`auth_provider`·`should_autocreate_tables`뿐). daemon의 QueuePool 2+2·대기 1초·recycle 3600·pre-ping은
  Common `kortravelcommon/_daemon_pool_plugin.py`의 상수다. webserver는 `optimize_for_webserver`(pool_size 1 고정, CLI
  `--db-pool-recycle`·`--db-pool-max-overflow`·`--db-statement-timeout`만, pre-ping 없음). 고치려면 Common 변경 → wheel vendor →
  host 이미지 tag가 필요하다.
- **docker 로그 회전**: Manager compose는 이미 상시 서비스 전부에 50 MB×5다(ADR-61). n150 gateway(10-27 생성)와 odroid 전부가 상한이
  없는 것은 재생성·host compose 문제다 — 배포 메모.
- 렌더 차이(n150·odroid 같은 모양): Dagster 7개 서비스에 `ulimits`, daemon gRPC 60 → 360, code-server 다섯에 gRPC 5개 env(proxy 300),
  instance digest `efadc7be23984107` → `f2e05ba624b60652`. 나머지 서비스 무변화. odroid 파생 instance는 `eea24b35…` → `3cecfb0d…`(queue 10·
  SKIPPED 2·INFO 세 줄).

## 2026-11-24 — @kor-travel/ui 0.2.6·tokens 0.1.7 채택(선택 칸 터치·아코디언 outline·Dialog 긴 제목)

- common #83(05d7f91: md 미만 VirtualTable 선택 칸 44×44, AccordionContent `overflow-clip`+clip-margin 4px, 닫기 버튼이 있는 Dialog 제목 `pr-7`)과 #84(309b881: catalog 동결) release pack(artifact 14803131043, run 45141922011, SHA256SUMS·SRI 일치)을 vendor·원장·lock·정책 `uses/common-ref`·출처 문서에 반영했다. toast 0.1.6은 쓰지 않는다. tgz package.json 차이는 version과 ui peer(tokens 0.1.7)뿐이라 lock은 두 항목만 바뀐다.
- Manager 화면 영향 없음: VirtualTable 네 곳(원장·마운트·백업·고정 버전)에 행 선택이 없고, Accordion을 쓰지 않으며, `OpsDialog`는 `showCloseButton={false}`에 제목이 `sr-only`다. 기존 e2e(데스크톱·모바일)로 회귀만 확인한다.

## 2026-11-24 — 공용 Dagster plane 수집 감시(감사 §4 #1·#3·#19, ADR-64)

- Manager backend 백그라운드 루프가 Dagster 밖에서 자기 호스트 plane을 판정한다: location tick 정지, schedule 주기 내 성공 없음,
  schedule·sensor tick 연속 실패, job 연속 실패, location launch 연속 실패, launch 실패율, 디스크, IO PSI, Dagster 프로세스별 fd.
  storage는 `docker exec … psql` 읽기 전용 트랜잭션, 결과는 대시보드 "수집 경보" 패널·`GET /api/v1/plane-alerts`·로그·`/metrics`.
  외부 발송은 webhook 하나를 기본 꺼짐으로(채널은 소유자 결정). location 정지 때 진단 파일(py-spy 있으면 스택, 없으면 /proc 스레드
  상태·로그). [자세히](plane-watchdog.md).
- 두 호스트 읽기 전용 실측: 질의는 모두 Dagster 인덱스를 탄다(instigator·최근 tick n150 7.7 ms). odroid(load 23)에서 긴 창 schedule
  질의가 EXISTS semi-join으로 22.6초 → 바깥 거르기로 바꿨다. DB instigator status는 믿을 수 없다(odroid transport는 STOPPED로 기록된 채
  tick). schedule tag run만 보면 수동 성공을 놓쳐 오탐(Map MCST·등산로 월간) — job의 모든 run으로 성공을 센다. 실측 첫 평가에서 n150
  `pinvi_weather_retention_horizon_job` "3주기(3일) 성공 없음"(감사 P1과 일치)만 울렸다.
- py-spy는 두 호스트에 없다. 대상 Dagster 이미지에는 faulthandler·SIGUSR 처리기가 없어 signal 방식은 쓰지 않는다.
- fd 경보(주의·위험 각각 한 번) 때 `dagster api grpc` 프로세스의 fd 내역(종류·소켓 원격 주소/상태·파일), 스레드 수, grpcio 등 패키지
  버전을 파일로 남긴다 — PinVi·concierge fd 고갈 원인(미확정)을 다음 발생 때 가르기 위해서다.
- 감사 당시 실물(fixture): odroid weather location 11-19 17:15 정지 → 17:50 발화·20:22 해소, 특보 이벤트 11-18 07:52 발화,
  n150 PinVi launch 11-13 19:57 발화(첫 시간 plane 전체 launch 실패율은 19%로 묽어 location 연속 규칙이 따로 필요), PinVi sensor tick
  11-14 연속 실패(오류는 EMFILE 문구 없이 code-server 단절만 남음 → 재시작 제안 대상에 포함).

## 2026-11-24 — 공용 PG `idle_in_transaction_session_timeout` 10분(수집 실패 감사 §4 16)

- 감사 §2.6 9: 공용 PG(n150·odroid)에 `idle_in_transaction_session_timeout`이 없다(n150 `SHOW` → `0`, 역할·DB 단위 설정도 없음).
  compose `command:`에 `${KTDM_PG_IDLE_IN_TRANSACTION_SESSION_TIMEOUT:-10min}`을 더하고 C6c PG GUC 허용 목록·`.env.example`·
  contract/host-tuning 테스트·onboarding §14를 고쳤다. 실행 중인 문장은 끊지 않는다 — 문장 사이가 10분 넘게 빈 트랜잭션만.
- 2026-11-24 n150 `pg_stat_activity` 표본: `idle in transaction` 0개, 1분 넘게 열린 트랜잭션 0개.
- 적용은 공용 PG 재생성 창(§13과 같은 절차)에서만. 이 PR은 소스뿐이다. odroid는 host compose에 같은 줄(odroid 담당).

## 2026-11-23 — 후속 ① 운영 적용: job_ticks 정리 인덱스(n150)

- Manager `1ec54139`(#631) 설치(unit `mgr-tickidx-t1123e`: preflight PASS·io-guard 0·전역 lock 비어 있음·회전 unit 없음 확인 뒤) →
  `pin rebind-execution` → `pin verify` 0. 이어 부른 `dagster-plane converge --dry-run`은 Concierge prebuilt 설정 때문에 거부됐다(→ #632).
- 인덱스는 같은 설치본으로 돈 다음 pinned 재구축(다른 세션의 회전 rot29 `t1123e`, committed)의 plane 수렴이 만들었다 —
  host 이미지 `0a02ea5b1d52d1f9` 빌드 → `run --rm --no-deps --build kor-travel-dagster-storage-migrate` → plane 재생성. 공용 PG 재생성 없음.
  `ktdm_job_ticks_selector_status_timestamp` valid·ready 39 MB, webserver·daemon healthy, `pin verify` 0.
- 운영 계획(가장 tick이 많은 sensor, 7일 SKIPPED): Bitmap Index Scan이 새 인덱스로 바뀌어 3,905 블록·9.5 ms → 19 블록·0.105 ms.
- `pg_stat_statements` 15분 창(05:55~06:10Z) 차분: status 하나인 DELETE 986회 평균 **0.398 ms·29.5 블록**(전 11-15~23 누적 28.0 ms·약 2,840),
  status 여럿 511회 **0.103 ms·8.3 블록**(전 24.7 ms·약 386). 하루로 환산하면 약 3,600초 → 약 45초.
- 같은 창에서 새 freeze 헬퍼(`kor-travel-ops/dagster-freeze.py`)가 rot28·rot29의 stop/start를 `FREEZE_*_OK`로 끝냈다.
- 남은 것: #632(plane converge pinned scope)는 머지만 됐고 설치는 다음 정상 설치 때. MGR-04 재판단.

## 2026-11-23 — `dagster-plane converge`가 Concierge prebuilt 설정에 막힌다 → 재구축과 같은 pinned scope

- #631 설치(`1ec54139`, rebind·`pin verify` 0) 뒤 `ktdctl dagster-plane converge --dry-run`이 `capture_transaction_unlocked`에서
  `Concierge UI must keep the canonical production command`로 거부됐다. root `.env`의 `KOR_TRAVEL_CONCIERGE_UI_START_MODE=prebuilt`
  (02:58, activate-concierge 전용 시작 명령)이면 전체 문서의 raw UI command가 기대(prebuilt 명령)와 다를 수밖에 없다.
  같은 env에서 pinned 재구축(rot28, 04:23)은 scope를 좁혀 이 검사를 지났다.
- plane converge는 재구축의 plane 조각이므로 같은 pinned scope(plane·storage one-shot·공용 instance가 드는 폐포)로 render를
  잡는다. plane이 닿지 않는 Concierge 계약은 이 명령의 판정에서 빠진다. 전체 문서 검사는 `ensure`·activate-concierge가 계속 한다.

## 2026-11-23 — 후속 ①·④·⑤: job_ticks 정리 인덱스, unfreeze HTTP 500, Valkey 로그

- **① Dagster `job_ticks` 정리 비용**: daemon은 tick마다 보존 일수별 DELETE를 부르고(sensor 7·14·30일 셋), Dagster의
  `(selector_id, timestamp)` 인덱스로는 더 긴 보존이 남긴 다른 status 행까지 매번 읽는다. `storage-migrate.py`의 Manager 소유
  인덱스를 `TICK_INDEXES` 표로 일반화하고 `(selector_id, status, "timestamp")`를 더했다. 재현(운영 행 47.4만의 열 복사본,
  비내구 PG18) 정상 상태 DELETE 평균 5.34 ms·199 블록 → 0.019 ms·6 블록. 보존 일수 하나로 줄이는 대안도 같은 효과지만
  보존 의미가 바뀌고 `dagster.yaml` digest가 모든 테넌트 code-server에 실려 테넌트별 재생성을 부른다 — 인덱스로 했다.
  [자세히](dagster-tick-index.md#보존-정리-인덱스2026-11-23).
- **plane 수렴이 storage one-shot을 건너뛰던 틈**: plane 재생성은 `up -d --no-deps`라 render가 plane 앞에 둔
  `service_completed_successfully` 의존(storage migrate)이 돌지 않았다 — host 이미지(Dagster 버전·storage 준비)가 바뀌어도
  `dagster-plane converge`만으로는 새 이미지의 migrate가 돌지 않는다. 그 의존을 render에서 파생해 `up` 전에
  `run --rm --no-deps`하고 실패하면 plane을 다시 만들지 않는다. host 이미지 tag `11a71574b8114c5b` → `0a02ea5b1d52d1f9`.
- **④ unfreeze `startSchedule` HTTP 500(11-23 01:04:47Z, readperf-t1123a)**: 공용 PG 재생성(01:02:00) 뒤 webserver가 들고 있던
  storage 연결(`optimize_for_webserver`: pool_size 1, pre-ping 없음)이 죽어 있었고, 그 뒤 첫 schedule storage 호출이 실패했다.
  Dagster는 resolver 예외를 `PythonError`로 돌려주면서 HTTP 500을 낸다(`ErrorCapture`) — webserver 로그에는 남지 않는다.
  01:03 수렴은 code-server를 다시 만들지 않았고(location 이벤트 0), 1.13.24의 `start_schedule`은 이미 RUNNING이면 무연산이라
  "이미 실행 중"도 원인이 아니다. 수동 재실행은 풀이 다시 연결된 뒤라 통과했다. freeze 스크립트(n150 home 헬퍼, 정본
  `kor-travel-ops/dagster-freeze.py`)를 상태 확인 뒤 건너뛰기·5xx/연결 오류 backoff 재시도·최종 상태 검증(불일치 exit 1)으로 바꿨다.
- **⑤ Valkey docker 로그 "멈춤"**: 로그는 계속 쓰인다(`--tail`은 오늘 줄을 보인다). 11-15 디스크 가득참 때 json-file 기록 2줄이
  잘려(7238·7601행, 다음 레코드가 같은 줄에 붙음) Docker의 앞에서부터 읽기(`docker logs`, `--since`)가 첫 깨진 줄에서 멈춘다.
  Valkey 자체는 정상(`rdb_last_bgsave_status:ok`, 약 900초 주기, 깨진 줄은 Valkey 컨테이너에만). 컨테이너가 다음에 다시
  만들어지면(또는 50 MB 회전) 사라진다 — 그때까지 `docker logs --tail N`으로 본다. 재생성은 하지 않았다.

## 2026-11-23 — @kor-travel/ui 0.2.5·tokens 0.1.6 채택(입력 포커스 outline 하나·모바일 체크박스 44px)

- common #81(fe14114: 입력·선택·여러 줄 포커스를 Button과 같은 2px outline 하나로, 모바일 체크박스 after 터치 영역 44px)과 #82(ade7b3e: catalog 파일명·integrity) release pack(artifact 14784066261, SHA256SUMS·SRI 일치)을 vendor·원장·lock·정책 `uses/common-ref`에 반영했다. toast 0.1.5는 쓰지 않는다. 의존 그래프가 같아 lock은 두 항목만 바뀐다.
- FS-7.8: 입력 포커스 base 규칙(`--color-brand`)을 버튼 규칙과 합쳐 `@layer base`의 `:focus-visible` 하나(`--kt-focus`)로 두고, `.ops-input:focus-visible`(테두리 색+3px 그림자)와 설정 대화상자 입력 세 곳의 `focus:border-*`·`focus-visible:outline-*`·`focus:ring-0` 덧대기를 지웠다.
- e2e `field-focus.spec.ts`(1440·390): 배포 버전 고정 select·input·textarea와 포트 input의 Tab 포커스가 outline 하나(solid 2px/offset 2px, 버튼과 같은 색)이고 테두리·그림자가 변하지 않음, 390에서 "중지 항목 포함" 체크박스 after 영역 44px 이상과 네 모서리 hit-test.

## 2026-11-23 — T-READ-MGR-02~06 운영 적용과 결정(n150)

- **실측 창**: 2026-11-22 22:59Z~11-23 02:37Z, 2분 간격(cgroup v2 메모리·swap, PSI, `pg_stat_*`, `pg_stat_statements`, Valkey INFO). 다른 세션의 test gate·e2e가 돌던 창이라 PSI io `some` avg60 중앙값이 적용 전 57%였다. 적용 뒤 창은 약 1.2시간이라 WAL·checkpoint 수치는 경향으로만 본다.
- **적용(unit `readperf-t1123a`, 01:02Z)**: Manager `d690e82d`(#628) 설치 → `pin rebind-execution` → `pin verify` 0 → Map writer freeze·Dagster run 0 → `postgresql.auto.conf` 빈 것 확인 → `CHECKPOINT` → 전역 lock 아래 공용 PG `up -d --no-deps`(32초 뒤 healthy) → Prometheus `--force-recreate`(설정 bind mount가 옛 release를 가리킨다) → 같은 pair 수렴(`run-pinned-rebuild-once`, committed) → 공개 엔드포인트 3개 200·`pin verify` 0 → unfreeze. n150 root `.env`에 `KTDM_PG_CHECKPOINT_TIMEOUT=15min`, `KTDM_PG_WAL_COMPRESSION=lz4`(compose 기본값은 그대로 — 호스트별 값). 비밀·DB 자격증명·Valkey 비밀번호는 바꾸지 않았다.
- **MGR-03 ①(적용)**: Map API·PinVi API `mem_limit == memswap_limit` 1 GiB. 전: memory.peak 223·254 MB, 기동 2시간 만에 swap 92·58 MB, Map `/health` 표본 81개 중 1개가 20초 timeout. 후: peak 196·218 MB, swap 0(`memory.swap.max=0`), OOM 0.
- **MGR-02(PinVi 적용)**: Prometheus `pinvi-api` target `up=1`.
- **MGR-06(적용)**: `pg_waldump --stats`에서 WAL 바이트의 75%가 FPI, checkpoint는 11-15 이후 시간 주기 2219회·요청 4회(`max_wal_size`는 제약 아님), CPU 압력 약 5%. 그래서 `checkpoint_timeout` 5분 → 15분과 `wal_compression` off → lz4를 한 창에 넣었다 — 계획의 "창마다 값 하나"와 다르지만, FPI 건수(주기 효과)와 FPI 크기(압축 효과)를 따로 셀 수 있고 전 테넌트 순단을 한 번으로 줄인다. 시간당 전 2.0 h → 후 1.2 h: checkpoint 11.9 → 4.3회, checkpoint fsync 100 → 0.1초, WAL 214 → 133 MB, FPI당 WAL 약 6.9 → 2.9 KB, client backend 평균 읽기 5.4 → 1.0 ms(부하 차이 포함). checkpointer 쓰기 157 → 166 MB/h는 부하 차이로 판단 보류 — 하루 단위로 다시 잰다.
- **MGR-06 ② Valkey**: 지금 저장 주기는 `save 900 1`대로 약 910초(하루 96회). 계획의 "약 300초마다 fork"는 n150 디스크 가득참(11-13 10:49, 11-15 02:17~03:47 `No space left on device`) 동안 bgsave가 5초마다 재시도한 것이었다(11-15 하루 906회). 설정은 바꾸지 않는다. 그 뒤 Valkey 컨테이너의 docker 로그가 11-15 03:47에서 멈춰 있다.
- **MGR-04(미룸)**: 공용 PG 읽기 적중률 99.4%, 평균 읽기 0.4~1 ms라 대부분 페이지 캐시에서 나온다. 읽기 비용 1위는 Dagster `DELETE FROM job_ticks`(69.6만 회, 실행 19,297초, 읽기 78.8 GB, 11-15 이후)이고 `dagster_shared` 전체 실행 시간 57,189초가 Map DB 37,074초보다 크다. `shared_buffers`로 줄지 않는 비용이고 MGR-06 효과 측정과 겹치지 않게 미룬다.
- **미룸**: Map `/metrics`(MGR-03 ②·02 Map 몫) — C6c가 운영 Map API의 `PROMETHEUS_METRICS_ENABLED=false`를 literal로 잠그고 실행 env도 대조해 보안 계약 변경이 필요하다. UI 두 개의 상한 — peak 223·149 MB, swap 7·31 MB이나 Node가 cgroup 상한으로 heap 한도를 줄여 JS heap OOM 위험. MGR-05 — odroid(Codex 영역).
- **되돌림**: Manager는 `install-mgr.sh db78d1a869c6abd8b5218bb91a2b9bb98be5223b`(WH `/var/lib/kor-travel-docker-manager/manager627-offline-db78d1a869c6-n150/wheelhouse`) → rebind → verify → 같은 pair 수렴 → Prometheus 재생성. API 상한만은 `KTDM_{MAP,PINVI}_API_MEM_LIMIT=0` + 수렴. PG 두 값은 `.env.bak-readperf-t1123a-20261123T005934Z` 기준으로 키 원복 + 같은 절차로 PG 재생성.

## 2026-11-23 — T-READ-MGR-03 ①: API swap 차단, T-READ-MGR-02 일부: PinVi 지표 수집

- 소유자 결정(2026-11-23 "속도개선건은 제안한 대로 진행")으로 보류했던 `03`·`02`를 재개했다. 정본은 Map 읽기 성능 계획 §8.
- 실측(n150 읽기 전용, 2026-11-22 22:59Z부터 2분 간격 cgroup v2 `memory.{current,peak,swap.current}`): 22:08Z 회전으로 뜬 뒤 D1/D2 e2e를 거친 Map API의 `memory.peak` 223 MB, PinVi API 254 MB, 평시 각 163~190·146~170 MB. **기동 90분 만에 둘 다 swap에 21·20 MB가 나가 있었다**(F-02 재확인 — 호스트 swap 2.1 GB 사용, `swappiness` 10). 두 UI는 peak 227·149 MB에 swap 7·14 MB.
- `03` ①: Map API·PinVi API에 `mem_limit`·`memswap_limit`를 같은 변수 `${KTDM_{MAP,PINVI}_API_MEM_LIMIT:-1g}`로 둔다 — 목적은 상한이 아니라 swap 차단(같은 값이면 cgroup `memory.swap.max` 0)이라 OOM 경계를 실측 최고치의 4배 이상으로 넉넉히 잡았다(계획의 제안 512 MB보다 크다). `0`이면 둘 다 빠진다. 두 UI는 넣지 않았다 — Node가 cgroup 상한으로 heap 한도를 줄이므로 같은 규칙이 다른 실패(JS heap OOM)를 만들 수 있어 따로 정한다.
- `02`: PinVi `/metrics`(인증 없음)는 registry `metrics_path`만으로 파생 job이 생긴다 — 더했다.
- **Map 지표(`03` ②·`02`의 Map 몫)는 미뤘다.** C6c가 `KOR_TRAVEL_MAP_API_PROMETHEUS_METRICS_ENABLED=false`를 운영 Map API의 **고정 literal**로 잠그고(`c6c_deployment._MAP_PRODUCTION_API_LITERAL_VALUES`) 실행 중 컨테이너의 env도 그 값과 대조한다(`validate_runtime_secret_isolation`). 켜려면 metrics token을 C6c 보호 비밀로 새로 들이고(config·runtime 대조·격리 실행 harness의 env) Prometheus에 넘기는 경로를 정해야 한다 — compose 한 줄이 아니라 보안 계약 변경이라 별도 PR·소유자 확인으로 둔다. 그동안 Map은 `T-READ-02`의 느린 요청 로그로 본다.
- n150 cAdvisor는 컨테이너 시계열을 내지 않는다(`id="/"`만, odroid는 정상) — 이번 실측을 Prometheus 기록 대신 cgroup 표본으로 한 이유다. 따로 본다.

## 2026-11-20 — 실제 사용 전체 Python 의존성과 오프라인 설치 버전 고정

- backend의 실제 runtime/dev 교집합40종을 `backend/constraints.txt`로 고정한다. 직접/개발 선언16종과 CI pytest9.2.0·Ruff0.17.6도 맞춘다. 사용하지 않는 패키지는 설치 대상으로 추가하지 않는다. 기존 frontend/Common 정본·SDK 동작과 Map 구동부는 유지한다.
- 정상 installer는 같은 constraints로 오프라인 pip26.3 bootstrap과 backend를 설치한다. 기존 `pip check` 뒤 실제 설치 교집합과 직접 source exact 버전을 검사하여 fresh/cached 모두 activation 전에 오래된 전이 버전이나 source/constraint 모순을 거절한다. websockets12는17.4로 정렬한다. installer의 기존 root/G/설치·복구 계약과 offline wheelhouse 절차는 유지한다.
- 이전625 runtime block은 유효하지만 오래된 anyio와 source/constraint 모순2건을 통과시켜 신규 회귀에서 RED였다. 수정 후 실제 pip/metadata를 쓰는 installer·wheelhouse·Pinvi core163건(28.56초), 기존 API/WebSocket154건(10.26초), Ruff·설치41종 pip check와 중앙 source/설치 교집합 검사76판정0실패가 통과했다. 실제 양 호스트 정상 설치·public 로그인/조회/로그아웃 검증과 일반 CI는 별도 수용 항목이며 로컬 테스트만으로 운영 반영을 주장하지 않는다.

## 2026-11-20 — Pinvi core의 기존 이미지 바인딩 순서 수정

- ui-only CURRENT의 API/CS Compose tag가 로컬에 없어 dry-run에서 ImageNotFound가 난 실제 경로를 재현했다. 기존 pair/current 검증으로 확정한 ID를 baseline 조회 전에 바인딩한다.
- 태그 부재 dry-run/confirm 2건 RED 후 Pinvi 전체53건 PASS와 pair/live drift 거절을 검증했다. 원래 source/native/quiet/schema/Map·UI·pin 보존 및 rollback 검사는 유지한다. 설치·운영 결과는 source 수정과 구분한다.

## 2026-11-20 — Pinvi API·CS core 후보 adapter

- 기존 apply-core-candidate에 Pinvi 두 역할을 추가하고, ui-only CURRENT를 dry-run에서 보존한 뒤 실제 health 뒤만 ui+core를 발행한다. Map·UI·공유 daemon과 과거 pair/pin 기록은 유지한다.
- 새 집중50건, 기존 Geo/UI/CLI 회귀와 Transport/Weather/registry/state 회귀를 검증했다. 실제 root/SDK 적용은 새 merged wheel의 정상 설치와 기존622 작업 종료 뒤다.
- 계약·최초 lease 준비·실패 복구는 docs/service-current-release.md의 Pinvi 절을 따른다. Backend 의존성·frontend 산출물·워크플로 순서는 바꾸지 않는다.

## 2026-11-20 — Manager backend 선택 애플리케이션 스택 정렬

- 기존 backend 직접 사용 축과 Pydantic core 짝을 정확 선언으로 맞춘다. 별도 lock·미사용 driver/Common 패키지나 호스트 daemon-pool 변경은 추가하지 않는다. 독립 source branch만 변경하며 실행622 root/SDK 스코프와 frontend7f07은 보존한다.
- 기존 trusted installer의 fresh/cached venv 모두 표준 pip check와 source TOML exact 선언의 설치 버전 읽기를 수행한다. dependency graph가 정상인 옛 환경도 완료 표식/root 전환 전에 거부한다. 새 target wheelhouse는 기존 trusted atomic provision 경로를 재사용한다.
- 새 독립 CPython3.13 환경의 실제 resolver/pip check, installer64·인증24·WS45·Geo/Weather/Transport/CLI213 합계346건을 검증했다. Transport unhealthy polling의 실제 sleep만 로컬 가상 시계이며 원 assertion은 보존했다. 운영 root 업데이트·Geo 빌드·CI 순서 감사는 실행하지 않는다. 새 required 공통 app profile job은 frozen 후보와 consumer/backend만 사용한다. 생산자 main 편입·정확 CI·검토·병합은 후속이다.

## 2026-11-20 — Geo API/CS 정상 후보 진입점

- 기존 public core CLI에 Geo만 명시 dispatch하고 기존 G·project lease·source/receipt·frozen Compose·health·public adopter를 재사용한다. API/CS 두 역할만 선택하고 UI·Map·schema·타 앱·원래 환경을 보존한다.
- Geo instigator capture/pause/자연 배수/정확 복원은 외부 operator가 계속 소유한다. SDK는 quiet를 먼저 검증하며 역할 교체 실패/취소 시 캡처한 이미지로 복구한다. 새 CS에 실행이 생기면 종료시키지 않고 실패와 복구 대기를 명시한다.
- 새 Geo31건과 영향받는 기존 Transport·Weather core/CLI 계약을 합쳐213건 통과했다. 기존 Transport unhealthy timeout 사례의 실제 sleep만 로컬 가상 시계로 진행했으며 기존 assertions는 변경하지 않았다. 운영 Docker/DB·SDK621·이미지 빌드는 실행하지 않았다. 정확 CI·부모/독립 각1검토·병합·설치는 후속이다.

## 2026-11-19 — Weather core G 경합 예외 분류 보존

- Weather public wrapper가 ValueError 하위인 ManagerMutationActiveError를 generic 입력 오류로 바꾸던 경로를 좁은 passthrough로 고쳤다. 기존 G·project lease·source/receipt·generic privacy·CLI exit2 handler는 유지한다.
- 기존 fake Engine의 공개 wrapper/CLI 시험7건으로 dry/confirm 경합의 같은 예외 객체·code, client/lease/source 호출 없음·현재 표식/비선택 불변, 일반 입력 오류의 비밀 비노출과 기존 ServiceReleaseError 전달을 확인했다. 수정 전3FAIL/4PASS, 수정 뒤 기존 Weather suite 전체98PASS다.
- 실제 SDK620·설치본·운영 적용은 변경하지 않았다. 과거 incident의 실제 cause는 미확정이다. 좁은 검토1건·정확 CI·부모 merge 뒤 설치/운영은 별도 후속이다.

## 2026-11-19 — Transport 공통 경계의 반복 전체 관측 제거

- 기존 SDK618 환경 callback을 사용해 Transport `common()`의 paired pin·비선택·세 ENV 비교에 같은 새 전체 관측을 공유한다. public 입력·lease·pointer·Compose 환경 검사와 다음 경계의 새 관측은 보존한다.
- 대역 Engine과 실제 Docker SDK collection으로 54개 경계의 수정 전5 list/270 inspect를 재현하고 한 번의 전체 관측 예산·다음 경계 변경 거부 회귀를 추가했다. 실제 운영 지연 단축은 미측정이며 기존 SDK618 스코프·root·진행 중 앱 적용을 변경하지 않는다.


## 2026-11-19 — @kor-travel/ui 0.2.3 관리자 셸 채택과 버튼 상태 정리(FS-7.8)

- common PR #71(`d644632ea9eaf2f6b6baa49305d65fae5bbc0bd4`) catalog의 ui 0.2.3·tokens 0.1.4 pack(artifact 14500111373, SRI 일치)을 vendor·원장·lock·정책 `uses/common-ref`에 반영했다. toast는 계속 쓰지 않는다. lock은 Node 26.13.1/npm 12.0.1 컨테이너에서 재생성했다.
- `components/layout/AppShell.tsx`를 공통 `AdminShell`+`AppMenu`로 교체했다. 1024px 이상은 좌측 rail(접힘 4rem), 미만은 상단 바 메뉴 버튼 → 좌측 drawer다. 상단 바는 한 줄 "Docker Manager - 대시보드"(문서 제목 동일)이고 앱 부제·eyebrow는 없앴다. 페이지 설명은 PC에선 제목 옆, 좁은 폭에선 제목 아래에 작게 둔다. 모바일 상단 동작은 아이콘 버튼 두 개다. 접힘 키의 기존 "1"/"0" 형식을 이어 쓴다. 옛 `.app-shell[data-sidebar-collapsed]`·rail·page-head CSS와 전역 `[data-slot="app-menu"]` 재배치 규칙을 지웠다.
- 버튼 테두리 문제 원인: 모든 `.ops-button`이 공통 `Button variant="ghost"` 위에 테두리·hover·active 규칙을 덧대 두 상태 규칙이 겹쳤다. 누름 때 `.ops-button:active`의 `transform: translateY(1px)`와 Button의 `translate-y-px`가 합쳐 2px 이동했고, ghost의 `border-transparent`·`hover:bg-muted`가 `.ops-button` 테두리·primary 배경을 덮어 hover 때 primary가 회색이 됐다. 변형을 outline·default·destructive로 옮기고 `.ops-*` CSS는 최소 높이만 남겼다. base 층은 `font: inherit`·`touch-action`과 키보드 포커스 outline 하나(`--kt-focus`, 2px/offset 2px)만 둔다. 입력 포커스 규칙은 유지했다.
- drawer 메뉴 항목에서 연 대화상자를 닫으면 호출 요소가 사라져 포커스가 body로 떨어지던 것을 본문 랜드마크로 돌린다(`OpsDialog`).
- e2e `admin-shell.spec.ts`(셸 제목·설명·rail 접힘 저장·drawer 이동/동작·포커스 복귀, 변형별 rest/hover/active/Tab 포커스/disabled 계산값 단언과 1280·390px 스크린샷)를 추가하고 공통 합성 백엔드를 `e2e/mock-backend.ts`로 뺐다. 상세 모달 Tabs의 포커스 링(ring 3px+outline 1px)은 공통 `TabsTrigger` 소관이라 common에 보고한다. 설치·rebind는 하지 않았다.
## 2026-11-19 — Weather 후보 공통 경계의 반복 관측 제거

- `common()` 한 번 안의 migration·pin·비선택·세 환경 검사를 같은 새 전체 관측으로 수행한다. 경계 사이 재사용 없이 환경 callback의 인자 없는 새 관측과 identity·source·보호 비교를 유지한다.
- 기존 Docker SDK collection과 대역 Engine으로 전체 54개 관측의 반복 호출 예산, 다음 경계 변경 거부, 인자 없는 환경 재관측과 전달 관측 거부 회귀를 추가했다. 운영 SDK·root·이미지와 진행 중 적용은 바꾸지 않는다. 정확 CI와 실제 배포 시간 검증은 별도다.

## 2026-11-19 — 서비스 원장 스크롤 영역의 최소폭 수정

- 펼친 rail을 쓰는 1024px 화면에서 VirtualTable 스크롤 컨테이너에 적용되던 62rem 최소폭을 실제 table로 옮겼다. 스크롤 영역은 가용폭으로 줄어들고 마지막 열까지 내부 스크롤로 접근한다. 기존 모바일 최소폭 해제와 overflow 규칙은 유지한다.
- 기존 공통 UI 브라우저 회귀에 1024px 스크롤 영역 경계·중첩 가로 넘침·마지막 열 접근 단언을 추가했다. 기존 Chromium 격리 CSS 재현에서 수정 전 1024px 실패와 수정 후 375·390·768·1024·1440px 통과를 확인했다. 정확 PR CI와 실제 호스트 정상 빌드·공개 화면 검증은 별도다.

## 2026-11-19 — 호환 전이 의존성 정렬

## 2026-11-19 — Concierge 정상 UI 빌드 재사용 선택

- `KOR_TRAVEL_CONCIERGE_UI_START_MODE=prebuilt`를 공식 네 runtime 재생성 projection과 C6c에 연결했다. 기본 시작 동작은 보존하고 잘못된 모드와 정상 이미지 metadata 불일치는 재생성 전에 거부한다. backend 회귀와 [운영 문서](prod-deployment.md)를 추가했다. 프론트엔드 입력과 운영 설치·설정·서비스는 변경하지 않았다.

- PostCSS override를 8.5.32로 고정해 Next 중첩 8.5.23을 제거했다. 직접 라이브러리 버전·Common 산출물·RN exact style-spec은 유지한다.
- Node26.13.1/npm12.0.1 lock-only와 고정 Common canonical/toolchain guard를 확인했다. 전체 설치·빌드·운영 적용은 하지 않았고 정확 PR CI는 별도다.

## 2026-11-18 — 공통 표 수정 산출물과 고정 catalog C 채택 준비

- 실제 main pack R(`706aaa7821588dfca72f660c9161f56be2d0445f`)의 UI0.2.2·tokens0.1.3를 소비한다. VirtualTable의 좁은 grid 가로 접근 수정은 공통 라이브러리에서 받는다.
- 원장·vendor·lock·출처와 정책 `uses/common-ref`를 실제 고정 catalog C(`5c1b3857e9af060d30ec776157760fb9e9c13ded`)에 맞춘다. C의 main 포함 관계와 실제 R/P pack bytes 동일성이 확인됐다. 이 변경은 소스·CI 준비이며 운영 적용은 별도다.
- 현재 미사용 toast는 도입하지 않는다. Node26.13.1/npm12.0.1 lock-only·정본 dependency/artifact guard 결과와 미실행 build/runtime 범위는 이 PR에 기록한다.

## 2026-11-18 — Node 26.13.1 이전(Common T-029 채택)

소유자 결정(2026-11-17): 모든 저장소가 Node 26.13.1(최신 LTS)로 옮기고 npm은 12.0.1을 유지한다. kor-travel-common #65(채택 커밋 `0dec9543`)가 공통 Node 축을 26.13.1로 올렸고, guard는 정책과 Node/npm 축을 호출자의 `common-ref`에서 읽는다. 그래서 `.nvmrc`, `frontend/package.json` `engines.node`, lock(npm 12.0.1·Node 26.13.1 lock-only 재생성 — 루트 `engines` 블록만 바뀜), guard 호출 SHA·`common-ref`(`0dec9543`)를 같은 PR에서 함께 올렸다. CI는 `node-version-file: .nvmrc`라 따로 고칠 것이 없다. Manager UI는 systemd로 돌아 Node Dockerfile이 없고(`docker/dagster-host`는 Python 이미지), 다른 서비스 이미지를 만드는 렌더러·템플릿은 바꾸지 않았다. 현재 툴체인을 적은 문서(`CLAUDE.md`·`README.md`·`SKILL.md`·`docs/frontend-toolchain.md`)만 고쳤고 과거 기록은 그대로 뒀다. 운영 UI runtime 교체는 하지 않았다(배포 없음).

## 2026-11-18 — 읽기 성능 계획 Manager 몫 중 01·07 소스 반영

소유자 결정(2026-11-18): 코드·설정만 보고도 이득이 분명한 것만 지금 하고, 새 측정에 값이 달린 것은 따로 잡는 조용한 창 뒤로 미룬다. 공용 PG 재생성(전 tenant 약 30초 순단)은 승인됐다 — 실행은 이 PR이 아니라 운영 창이다. PinVi·Map 저장소는 다른 작업자가 병행 중이라 건드리지 않았다.

- `T-READ-MGR-01`: 공용 PG `command:`에 질의 관측 다섯 키를 `${KTDM_PG_<KEY>:-…}`로 더했다 — `log_min_duration_statement 1s`(계획의 시험 문장 `pg_sleep(1.1)`과 "넘치면 3초로"에서 나온 값), `track_io_timing on`, `log_lock_waits on`, `log_temp_files 0`, 그리고 계획에 없던 `log_parameter_max_length 0`. 마지막은 느린 질의 줄에 bind 값(좌표·이메일 등)이 실리지 않게 하려는 것이다 — 시간과 문장 틀이면 계획의 목적에 충분하다. 기본값은 `pg_settings.current_setting` 모양(`1s`)으로 적었다 — 격리 실행 테스트가 그 문자열로 대조한다. `pg_stat_statements`는 이미 preload돼 있었다(계획 실측도 같다) — 남은 것은 보는 창(확장)이고, tenant DB 대신 관리 역할만 들어가는 bootstrap DB에 한 번 만든다(새 one-shot을 두지 않는다). C6c 허용 목록(B-10)에 다섯 이름을 더했다.
- `T-READ-MGR-07`: pinvi-api에 Map transport·weather 동시 호출 상한을 compose 기본값 16으로 늘 준다. PinVi 쪽이 앱 기본값을 바꾸더라도 배포값이 결정적이게 하려는 것이다.
- 보류: `02`·`03`(03의 한도는 한 시점 RSS 표본이고 계획이 OOM 위험을 "중간"으로 적었다. Map 지표를 켜려면 n150 token secret이 먼저다), `04`·`06`(측정 뒤), `05`(운영).

## 2026-11-17 — 공용 Dagster instance에 `run_retries`만 더함(T-486b 안 (가), ADR-63)

소유자가 Common T-486b의 안 (가)를 골랐다. `config/dagster-shared/dagster.yaml`에 `run_retries: {enabled: true, max_retries: 0, retry_on_asset_or_op_failure: false}`만 더했다(pinvi·weather·transport standalone 사본과 같은 값). concierge `kortravelcommon/job` 리터럴 다섯은 그대로이고 값별 한도 일반 규칙은 더하지 않았다 — 30일 실측에서 map worker가 같은 job tag 값으로 의도적으로 동시 4까지 돌아 일반 규칙이 그것을 1로 줄이기 때문이다. 효과는 `dagster/max_retries≥1` tag를 단 run(오늘은 pinvi 멱등 job 다섯)만 재시도되는 것이다. 렌더러는 바꾸지 않았고, 호스트 파생(정수 한 자리·override 재직렬화) 모두 블록과 override 밖 tag 한도를 보존하는지 시험을 더했다. instance digest가 바뀌어 compose 기본 digest(`efadc7be23984107`)와 원문 snapshot 시험을 함께 갱신했다. 운영 적용은 하지 않았다(Manager 설치 뒤 `dagster-plane converge`, 소유자 일정). 결정과 공통 가이드와의 차이는 ADR-63.

## 2026-11-17 — 공통화 재조사 계획 포인터(문서 전용)

kor-travel-common이 다섯 저장소를 다시 조사해 계획을 냈다(Common `docs/plan/commonization-plan-2026-11-17.md`, 적대 리뷰 2회 반영, Manager 조사 기준 `31d56e4e`). Manager 몫은 Common `T-486a`(map-api·pinvi-api healthcheck의 exec 형식 공통 probe 전환), `T-486b`(공용 Dagster instance의 job별 한도·`run_retries`, 소유자 결정 뒤 구현), `T-474`(guard 호출 SHA 갱신)다. `docs/tasks.md`에 포인터 세 항목만 뒀다. 계획은 compose 오케스트레이션·pin registry·백업·배포 스크립트를 공유 대상에서 제외했고 Manager 코드에 서비스별 로직을 더하는 제안은 없다. 소스·운영 변경은 0이다.

## 2026-11-17 — 읽기 성능 계획(Map 정본) 포인터

Map 저장소가 Map·weather·transport의 읽기 경로 검토와 작업 목록을 한 문서로 정리했고, Manager 쪽 작업 일곱(`T-READ-MGR-01`~`07`)을 `docs/tasks.md`에서 가리킨다. 문서만 바꿨고 compose·코드·운영 변경은 없다. 읽기 전용 실측(2026-11-17 03:31~04:32Z, n150은 배포·e2e 중): 공용 PG `shared_buffers` 1 GB·`effective_cache_size` 1.5 GB·`effective_io_concurrency` 1, `log_min_duration_statement` -1, `pg_stat_statements`는 preload만 되고 Map DB에 확장이 없다. Map API 컨테이너는 메모리 한도가 없고 프로세스의 VmSwap이 154 MB(RSS 14 MB)였다. Map API 지표는 `docker-compose.yml`에서 꺼져 있다. 공용 PG는 약 46시간 동안 checkpoint 552회가 모두 5분 주기였고 checkpointer write 시간이 버퍼당 약 48 ms였다. Map Valkey는 `save 900 1`인데 약 304초마다 fork했다(원인 미확인). odroid는 PG 데이터가 있는 `/mnt/media`의 남은 공간이 1.9 GB였다. 한 시점의 표본이다. 계획의 Manager 작업은 이 저장소의 규칙(compose `command:`가 PG 설정 정본, `prometheus.yml`은 파생 파일)을 따르도록 적었다. [계획](https://github.com/digitie/kor-travel-map/blob/main/docs/reports/2026-11-17-read-performance-plan.md).

## 2026-11-17 — 프런트 공통 후보12 채택(ui 0.2.1·tokens 0.1.2)

kor-travel-common #57·#58(동결 `97f8ed98`)이 정책 정본을 올렸다(vworld-map-web 1.0.4·rn 1.0.2와 ui/tokens 내장 정책). 공통 guard는 고정 ref와 무관하게 common main의 정책·정본을 읽으므로 옛 ui 0.2.0·tokens 0.1.1로는 실패한다. `frontend/vendor` 두 tgz, `common-artifacts.json`(중앙 원장 값), `frontend/package.json`, lock(npm 12.0.1 lock-only, 해당 9줄)과 guard·common-ref(`97f8ed98`)만 바꿨다. ui·tokens는 내장 정책만 달라 화면·CSS·Python·배포 변화가 없다. Manager는 vworld를 쓰지 않는다. 원장의 vworld 항목은 중앙 값과 맞춘 정보용이다.

## 2026-11-13 — Weather source2 사전 DB 대상·canonical ENV·oneshot 사후 회귀

원 B의 P1 DSN query override, 부모의 P2 config dollar 및 저자가 재현한 migration 사후 identity 경합을 source1 원문과 구분해 수정한다. 표준 parser·명시 selector 거부, config decode1/actual 비교/encode1, migration 단계 밖 singleton fingerprint 보존을 적용했다. 저자 회귀 성공은 원 리뷰어의 finding closure를 대신하지 않으며 source2 exact 원2인/CI/실제 운영은 별도다.

## 2026-11-13 — Weather 전용 공식 core 후보 소스

Transport 기존 경로를 보존하고 Weather의 기존 shared main에 한정한 API/CS/UI·migrate 경로를 추가한다. 미시작 CS state 인계와 Weather tenant backup은 기존 primitive를 재사용한다. Weather 사전 pause/drain을 요구하며 임의 global ensure/GraphQL mutation·자동 rollback/retry는 없다. 생산 build receipt와 live runtime 승인 입력을 분리하고, public ENV 기본값 부재에는 승인한 기존 compiled byte 구간을 독립 비교한다. 동일 원2인/정확 CI/실제 병합 및 운영 수용은 미완이다.

## 2026-11-13 — 초기 Map의 source 라벨 부재와 기존 provenance

- frozen798의 실제 읽기 전용 관측은22조건 중21통과였고 Map source OCI 라벨 부재만 거절됐다. revision/image/PID/health·원 pair 및 Pinvi/API/CS/후보 공개 입력은 일치했다. 최초 caller의 project-root selector 누락과 수정 문맥의 관측을 따로 보존하며 운영 변경/로그인0이다.
- 원 committed 기록의 생성 Manager 소스와 canonical source fetch/build context·OCI revision/실제 ID 검증→commit 경로를 확인했다. source 라벨 자체는 그 writer가 요구하지 않았다는 한계를 명시했다.
- source 키가 정확히 absent인 legacy Map에만 기존 root 소유 committed record와 canonical pin을 다시 대조한다. present null/empty/wrong URL·잘못되거나 바뀐 기록/핀은 거절하고 선택 새 Pinvi의 source OCI 필수 조건을 유지한다. Map metadata/pointer·runtime·RootENV·pair/pin은 쓰지 않는다.
- 동일 실제 부재 모양의 public dry-run은 frozen798에서RED, source2에서GREEN이다. 새28개와 기존498개 합동526개 및 Ruff가 통과했다. 독립 원 A/B·새 CI·병합·정식 설치 전에는 실제 후보 실행을 하지 않는다.

## 2026-11-13 — 실제 초기 root와 legacy Map CURRENT 부재

- 기존 SDK 기본 root가 없고 before/after current 관측이 빈 상태라 운영 preflight를 쓰기 전에 중단했다. custom root도 제한된 metadata/과거 route 증거에서 찾지 못했으며 전 파일시스템 부재라고 주장하지 않는다.
- M746 제품 bytes에서 pair 일치 Map 부재 public dry-run과 기본 root의 old Pinvi adopt→web 적용 두 case가 RED다. 최초 수집 파일명 오류와 별도 adopt control의 외부 fake G 누락도 원문으로 보존했고, G를 맞춘 control 하나는 통과했다.
- 기존 후보/current/FD/G 본문을 유지하고 정확히 absent인 Map의 pair/OCI/PID/설정된 health·비선택 ENV 보존 조건을 연결한다. Pinvi ui-only 최초 등록만 trusted 기본 root를 준비하며 Map current·receipt는 만들지 않는다. 다른 서비스/custom absent root/invalid current는 기존처럼 거절한다.
- 최종 focused498개와 Ruff가 통과했다. 첫492PASS/5FAIL은 child Python이 옛 editable source를 선택한 import 실패였고, 설치 없는 stdlib venv의 현재 source/dependency 경로 결박 후 해당5개와 최종 전체 focused를 확인했다. 첫 실패를 한 번에 통과한 결과로 지우지 않는다. CodeGraph init90초 timeout 뒤 sync를 완료했다. 전체 backend는 정확 CI에서 별도 수용한다.
- 최초 root 준비 전 own runtime 관측을 발행 직전 관측과 비교해 root 생성 중의 이미지 교체도 current로 채택하지 않는다. SDK 설치·공식 운영 적용은 별도 원2검토/CI/병합 이후이며 새 이미지 빌드·Map runtime 작업·계정 변경은 수행하지 않는다.

## 2026-11-13 — Pinvi/Map 후보 current 양방향 보존

- 원 B의 정상 Map dry-run → Pinvi web 적용 → 동일 Map dry-run 거절 반례를 수정한다. 원 A source1 PASS와 원 B BLOCK, source791 CI4130P/40S는 원문으로 남기고 source2 검증으로 대체하지 않는다.
- 실제 current overlay를 읽는 fixture와791 제품 bytes에서 상호운용·초기 bootstrap·PID 대조3RED를 보존했다. 수정한 공유 경로의 새45개와 기존341개, 합동386개가 통과했다. stale/missing/dangling/unregistered current·late 변경·원 companion 관계를 거절하며 선택 UI의 최초 receipt 검사를 유지한다.
- 초기 Pinvi current 부재 시 Map 후보만 원 pair 기준선과 호환시키고 일반 compose-plan의 준비 조건은 숨기지 않는다. 공식 G 안의 기존 adopt로 현 web을 등록하는 별도 운영 계획을 준비한다. 실제 current 생성은 하지 않았다.
- source1의 로컬 offline37FAIL은 동일791 ext4 bytes/mode의29PASS와 별도 -I binding 교정8PASS로 정산했다. 원37FAIL·첫 Engine fixture 실행/중단·정리 이력은 보존하며 로컬 전체 단일 PASS를 주장하지 않는다. 첫 실행의 격리 fixture 이미지 생성1과 실제 Pinvi 이미지 재빌드0도 구분한다.
- source2 정확CI·동일 원 A/B 재검토·병합·trusted SDK 설치·공식 적용은 다음 gate다. 새 Engine/SDK 설치/운영 실행·Pinvi/API/Map 이미지 재빌드0이다.

## 2026-11-13 — Pinvi web 단독 후보 경로

- 기존 pair 재구축이 Map lifecycle까지 선택하고 component UI 경로가 paired Pinvi를 거절하는 공백을 별도 fake Engine 회귀로 재현했다. 최초 fixture metadata ID 오류 1건과 수정한 before 2FAIL 원문은 비공개 검증 기록에 보존했다.
- catalog의 실제 web 역할과 기존 apply-candidate를 연결하고 기존 G/frozen/FD/health/current 본문을 재사용한다. Map UI는 검증된 component current ID를 유지하고 다른 pair runtime·companion·pin/receipt 및 비선택 identity를 보존한다.
- 후보 baked 공개 입력과 현재 baked/effective 값의 동등성을 검증하고 등록된 source 표식만 전진시킨다. producer flag/normal-build receipt를 새로 만들지 않는다.
- 새28개와 기존341개(앞선 합동 실행364개)·정본 Ruff를 통과했다. 전체 기본 실행은689통과/6실패 뒤 중단했다. 로컬 Docker 통합 fixture의 네트워크 주소 풀 실패와 /dev/shm fixture 경로 거절이 섞여 실제 Engine에 연결할 수 없는 별도 전체 검증을 진행한다. 원 실패·중단은 보존한다. SDK 설치·운영 적용·이미지 재빌드0이며 실제 Engine 통합 수용으로 주장하지 않는다. [계약](pinvi-web-candidate.md).

## 2026-11-13 — Transport core의 baked public API 보존 보완

원 A의 A-SDK-CORE-P2-01을 별도 반례22개로 재현했다(수정 전15FAIL/7PASS).
기존 frontend image 기본값과 live ENV가 다른 경우를 구분하며, 기존 baked API base
URL/port·후보 기본값·producer 두 hash·image label의 일치를 snapshot 이전부터 발행
직전까지 확인한다. live override를 승인으로 사용하지 않고 nonrevision ENV는 보존한다.
producer·runtime schema·설정 파일·Engine helper는 바꾸지 않았다. 기존101개와 신규22개,
focused123개가 통과했다. 전체 검사·동일 원 A/B 후속·정확 CI·운영 인계는 별도 gate다.
최초 fixture 연결 오류도 실패 원문으로 보존한다. Engine fixture는 계획 단계로 유지한다.

## 2026-11-13 — Transport core 후보의 state 인계 구현

기존 UI-only 후보와 recreate/adopt를 유지하면서 별도 Transport core 후보 CLI/SDK를
추가했다. 정상 producer는 수정하지 않고 build-only receipt와 runtime-v1을 별도로
검산한다. backend/frontend/CS만 no-start로 만들고, 이전 CS의 고정 local state를
0600으로 보관·복원·readback한 다음 시작/health/보호 조건을 확인해 current를 마지막에
발행한다. migrate는 image metadata만 갱신한다. 원문 실패 로그를 보존하며 실제
Docker/DB/운영 배포는 실행하지 않았다. 검증 결과와 소스 동결의 정본은 별도 불변
검증 packet이며, 두 원본 리뷰와 정확 CI/병합/실제 인계는 후속 gate다.

## 2026-11-13 — 프론트엔드 선택 도구와 공통 입력 부품 정리(검증·운영 대기)

- SDK508 main에서 새 build-rules branch를 만들고 Node22.23.1/npm12.0.1 private metadata·selector·engine-strict를 연결했다. lock은 root engines만 바꾸고 graph/vendor/C11 원장은 보존한다.
- CI 기존 step 상대순서를 유지하며 선택 npm 설치와 strict ci, 로컬 lint warning0을 맞췄다. 세 모듈은 기존 shared Input/NativeSelect/Textarea/Field를 사용하고 RHF·도메인 검증·payload/상태를 보존한다.
- [도구·검증 계약](frontend-toolchain.md)에 현재 C11 수용 포인터와 새 runtime 배포 경계를 기록했다. 새 Common guard ref 연결·정확 runtime의 lint/type/unit/Doctor/build/browser 및 운영 적용은 아직 대기다. 새 설치·전체 빌드·global Node 변경·운영 API/DB 작업은 하지 않았다.

## 2026-11-12 — Transport 두 UI의 공식 단독 승격

- 기본 public 선택과 등록된 --component admin을 기존 component SDK에 연결했다. 추가 UI는 기존 release 소유 runtime에서 유도하며 target lifecycle·core/admin 그룹·기존 current layout은 보존한다.
- 후보 source를 운영 checkout에 동기화하지 않는다. frontend 또는 admin-web 하나만 기존 G·frozen stdin·nonselected·health·current 발행 본문으로 교체하고 backend499·DB0042·code-server·migrate·gateway는 유지한다.
- 관리자 release_env는 승인 source·OCI revision/source·이미지 기본 Env가 같을 때만 재결박한다. TRANSPORT_ADMIN_RELEASE_SHA의 실제 소비가 인증된 버전 조회뿐임을 확인했으며, public runtime에는 revision 환경 키가 없다. 인증·세션·지도 키와 다른 설정은 보존한다.
- 관련 기존 회귀455개와 신규 public8·admin40개, 합계503개 및 CI 버전 Ruff0.16.4 전체 검사가 통과했다. 기존 public478 checkpoint의 metadata-only 증거와 구분한다. 추가 전 parser가 관리자 선택을 거절하고 옛 표시값을 유지하던 대조와 추가 후 올바른 후보 표시값·인증 값 보존의 원문도 따로 보존했다.
- 한 로컬 실행의 /tmp 용량 부족은 성공으로 세지 않고 보존했다. 종료된 본인 fixture만 정리한 뒤 같은 최종 소스를 재검증했다. 실제 ARM 빌드·정확 CI·원 A/B 두 리뷰·병합·trusted 설치·운영 수용은 별도다.

## 2026-11-12 — 비선택 Mounts 열거 순서 오탐 수정

- 공식 Weather dry-run이 비선택 불변 검사로 거부됐다. 보존된 외부 즉시 전후 inspect55개 중 비선택54개의5개는 Mounts 항목 순서만 달랐다. 이 자료는 SDK 내부 snapshot이라고 주장하지 않으며 원시값을 제품·fixture·커밋에 넣지 않았다.
- `_nonselected`에서 Mounts 목록의 전체 항목만 정렬한다. JSON 객체 키 순서에 영향받지 않고 전체 중첩 필드·중복·키 부재/null/빈 목록을 보존한다. Config.Env·HostConfig.Binds·mount 내부 배열과 나머지 보호 필드는 그대로 비교한다. 새 pinset·schema·env hash·guard 예외는 없다.
- 별도 SDK 회귀85개를 수정 전18 FAIL/67 PASS에서 수정 후85 PASS로 확인했다. 순서만 바뀐 Map/Geo/Weather의 dry-run·render·적용 후·발행 경계12건과 부재/null 구분6건을 복구했다. 실제 mount 필드/추가 필드/중복 및 다른 ordered 배열 변경은 계속 거부된다. 첫 순서 fixture가 회문이라 차이가 없던 실행과 잘못 지정한 수집 경로의 로그도 별도 보존했다.
- 기존 paired5모듈169개 bytes를 바꾸지 않았고, 기존432+신규85=517 focused PASS·전체 backend Ruff PASS다. 기존 QA venv를 읽기 전용 재사용했으며 새 설치·WSL 전체 backend 실행은 하지 않았다. CodeGraph270파일/영향4개 symbol을 확인했다.
- 동일 실제 자료에 두 원본 함수를 오프라인 AST로 실행해 이전 projection 차이5→새 projection 차이0과 실제 필드·중복 추가8개 반례 거부를 확인했다. 원시 파일 digest/bytes는 그대로이며 라이브 모듈·guard·Docker runtime은 수정하지 않았다.
- 정확 CI·원 A/B 두 독립 검토·새 PR 병합·trusted SDK 설치와 공식 dry-run/실제 UI 수용은 후속이다. 기존 설치 receipt와 실패 로그는 덮어쓰지 않는다.

## 2026-11-12 — raw UI 환경의 Compose 달러 표현 경계

- 독립 재검토에서 raw Docker 환경의 연속 달러가 이미 정규화된 Compose 환경용 공통 escaper를 지나며 줄어드는 반례를 확인했다. 715 CI 성공과 별개인 소스 결함으로 보존하고 운영 적용·설치는 하지 않았다.
- component bind에서 raw 달러를 정확히 한 번 Compose 표현으로 인코딩한다. 승인·사후 비교값은 raw 그대로 유지하고 기존 Map 공통 escaper·paired callback·테스트는 바꾸지 않는다.
- 수정 전 live/후보 기본값32개 control 중12 FAIL/20 PASS와 실제 Compose가 자기 fake Engine에 보낸 Env의4개 불일치를 재현했다. 수정 후 기존400+32=432 PASS·Ruff PASS, 실제 Compose create Env11개도 모두 승인 raw와 같았다. fake Engine은 create body 기록 뒤 의도적으로 거절하므로 CLI exit1을 배포 실패나 실제 컨테이너 생성으로 세지 않는다.
- 이전 원문·실패·source2 입력은 불변 보존한다. 새 불변 입력의 원 A/B 자기 지적 재확인·정확 CI·머지·trusted 설치·실제 앱 배포는 후속이며 완료로 표시하지 않는다.

## 2026-11-12 — component UI의 현재 환경 보존

- 소비자 배포 전 읽기에서 현재 UI 지도 키와 frozen Compose 선언이 다른 사례를 확인했다. df376의 코드 리뷰 PASS는 보존하되 이 운영 전제를 포함한 후속 delta를 다시 검토한다. 실제 key·운영 설정은 변경하지 않았다.
- 기존 G 안에서 선택 UI의 effective 환경을 읽어 현재 값을 우선하고 새 후보 이미지의 추가 기본값만 합친다. 한 번 해석한 Compose에 이 값을 고정하고 선택 UI env_file 재읽기를 제거한다. render 이전부터 값 가림을 적용한다. 환경과 승인 이미지의 관계를 실행 전·사후·current 발행 직전에 재확인하며 실패는 terminal이다.
- 최종 환경 반례28개를 exact df376 원본에 적용해28 FAIL을 확인했다. 보완 후 기존372+28=400 PASS·전체 backend Ruff PASS다. 기존 paired5모듈169의 파일 bytes와 Map callback·조건은 그대로다. 공유 본문에는 추가 가림값 전달만 넣었다. 가상의 세 번째 publish callback을 가정한 최초 driver2FAIL은 보존하고 실제 두 callback 및 사후 경계를 검사하도록 바로잡았다.
- 새 env 해시·설정 파일·영구 gate를 만들지 않는다. 새 입력의 원 A/B 후속 독립 검토·정확 CI·머지·trusted 설치와 실제 UI 수용은 아직 별도 단계다.

## 2026-11-12 — 기존 component main의 UI 단독 후보 적용

- Geo/Weather 기존 main과 current layout을 유지하며 등록 UI 하나만 선택하는 apply-component-ui를 추가한다. UI 역할과 canonical URL은 targets 정본 한 곳, runtime/group은 기존 등록에서 유도한다.
- Map의 기존 source/G/paired receipt·companion 조건을 보존하고 단일 UI 실행·관측·발행 본문을 공유했다. Geo/Weather는 기존 component current를 기준선으로 쓰며 paired 경로 우회는 거부한다.
- 수정 전 기존5모듈169 PASS, 본문 추출 후 같은169 PASS. 신규60·registry 등을 포함한 focused372 PASS, 전체 backend Ruff PASS다. API/DB/manifest schema·새 그룹·영구 gate·공용 인프라 수명주기를 추가하지 않았다.
- 정확 CI·원 A/B 독립 리뷰·PR·SDK 설치와 실제 Geo/Weather 적용은 후속이다. 기존 실패·당시 조건부 판정·운영 기록을 덮어쓰지 않는다.

# 2026-11-12 — 발행 직전 실패의 진단 보존

## 2026-11-12: 공통 C11과 FocusScope2 최종 후보 고정

- C11 UI/tokens/7종 원장과 FocusScope `1.3.1+kortravel.fix.2`를 채택했다. 엔진은 직접 file 의존성과 루트 override로 고정하고 앱은 공통 UI만 import한다. 미사용 Scope1 vendor는 제거했다. 공통 workflow 코드는 55a921b를 유지한다.
- frontend node_modules symlink를 보존하고 물리 임시 스테이지에서 세 패키지만 설치했다. 설치153파일 원본 일치, Radix 소비6곳 동일 Scope2 해석, 앱 guard와 exact55 중앙 guard/최종 원장 검증을 통과했다.
- 외부 Scope 런타임이 바뀌므로 n150 fresh build와 브라우저2검증은 별도 gate다. 공유 두 슬롯 점유로 대기하며 과거 .next를 최종 증거로 재사용하지 않는다.

- 1e32524의 최종 A/B 재검토에서 이전 수용/발행 안전성 P2는 모두 닫혔으나, 늦은 guard 예외가 CLI의 일반 오류 응답으로 축약되는 항목이 남았다. baseline/current/nonselected 세 guard의3·4·5번째 경계9개가 수정 전 FAIL임을 보존했다.
- mutation 이후 healthy·metadata 발행 전체를 같은 구조화 실패 경계로 묶었다. 늦은 guard/발행 I/O 예외도 child 종료값·UI 검증·각 불변식 플래그와 오류형을 보존하고 비밀을 가린다. 재관측은 실패를 성공으로 승격하지 않으며 current 변경 여부를 정직하게 반환한다.

# 2026-11-12 — 후보 경로 재검토의 companion·terminal 실패 보완

- b86e6aa 재검토에서 canonical companion 관계를 live 값으로 덮는 누락과 사후 실패를 다음 성공으로 승격하는 문제를 재현했다. 두 항목과 늦은 guard 진단 플래그의 수정 전 FAIL을 보존했다.
- companion 기대 집합은 frozen reference/immutable image와 기존 paired owner 관계로만 유도하고 기록/owner ID 일치를 요구한다. 단일 UI만 실행하되 stdin의 paired 이미지는 기존 기록의 ID로 고정한다. 비선택 live 값은 기대 역할을 줄이는 데 쓰지 않는다.
- 보완 후 기존 release/CLI/compose/process 회귀를 포함한160건과 전체 backend Ruff가 통과했다. 사후 관측 실패는 terminal이며 current를 발행하지 않는다. 이후 guard에서도 실패 플래그를 되돌리지 않고 오류를 보존한다. 이전 recreate/adopt/pair pin 구현은 계속 변경하지 않는다.

# 2026-11-12 — UI 후보 delta 독립 리뷰 보완

- e2dd510의 독립 A/B가 HostConfig 전체 비교·paired 역할 완전성·실패 후 관측, canonical env 선택과 Git commondir 경계 누락을 재현했다. B 반례4개와 A 실패/중단/launch3개가 수정 전 FAIL인 로그를 보존했다.
- 새 admission만 보완해 catalog env/process 환경 분리·project 일치, 기존 topology/companion 파생 재사용, Git commondir 거부, HostConfig 전체 보존과 실패 후 사후 관측을 추가했다. recreate/adopt/pair pin은 계속 변경하지 않는다.
- 보완 후 기존 자식 process/G 회귀를 포함한152건과 전체 backend Ruff가 통과했다. 이전 편집 중 전체 pytest는 최종 gate로 사용하지 않고 본인 PID만 SIGINT로 정리했다. 코드 동결 후 전체 회귀와 독립 재검토를 수행한다. C10은 offline npm 캐시 단계에서 종료돼 n150 build/E2E는 미실행이며 fix.2/C11 전까지 보류한다.

# 2026-11-12 — Map UI 후보의 별도 Manager 적용 경로

- immutable 기준4f1876b 뒤 별도 backend delta로 Map UI-only catalog와 apply-candidate CLI/SDK를 추가했다. 기존 recreate/adopt/pair pin 의미는 바꾸지 않았다.
- Mendel의 실제 호스트 감사로 canonical paired receipt가 존재함을 확인했다. 이전 legacy 경로의 receipt 부재 판정은 정정했으며, 기존 기록을 복구하거나 UI source로 pair pin을 거짓 회전하지 않는다.
- 승인 merged source의 root 소유 canonical clone·main 포함 관계·OCI image ID/revision/source를 검증한다. 기존 G/frozen stdin/자식 lock 수명을 재사용하고 비선택 API·DB·Dagster identity/config를 보존한다. health와 발행 직전 race 검사 뒤 기존 component current만 발행한다.
- 새 기능 전20FAIL을 기록했고 이후 기존 release 회귀를 포함한141PASS·전체 backend Ruff PASS를 확인했다. 전체 backend 회귀는 최종 검증 후 결과를 추가한다. 운영 설치·배포는 실행하지 않았으며 코드 CI·독립 delta 리뷰2건·머지·부모 go가 남는다.
- 계약·명령·실패 경계와 실제 trusted CLI 업그레이드 선행 조건은 [기능 정본](service-current-release.md)에 기록했다.

# 2026-11-12 — 공통 후보9 최종 브라우저 검증

- UI/tokens 후보9·원장·lock과 중앙 workflow pin을 동기화했다. 실행·CSS·제품 소스 동일성을 확인해 n150의 C8 production build를 재사용했다. C9 build를 새로 수행했다고 보고하지 않는다.
- n150의 별도 소스·임시 포트에서 guard·타입·ESLint와 데스크톱/모바일 E2E2개가 통과했다. 로컬 Doctor 전체 스캔도 오류0·경고0이다. C8 단위54개 근거는 실행 bytes 동일성으로 유지한다.
- stdout 준비 대기를 HTTP 준비 검사로 바꾸고 CORS를 실제 baseURL에 맞췄다. 느린 첫 원장 로딩의5초 단언 실패를 보존한 뒤90초/15초 예산으로 두 화면 통과를 확인했다. 단언을 줄이거나 제품 코드를 변경하지 않았다. 브라우저 외부 HTTP 차단과 서버 재사용 금지로 운영 서버 연결을 막았다.
- 배포 런북과 실제 frontend systemd/trusted-release 컨텍스트는 읽기 전용으로 확인했다. 운영 서비스는 변경하지 않았다. 부모의 두 독립 리뷰·CI·머지·go 및 운영 수용이 남는다. [최종 검증 기록](common-ui-c9-validation.md)에 범위와 실패 이력을 남겼다.

# 2026-11-12 — 공통 후보8 단일 산출물 채택

integration-8-review의 UI0.2.0/tokens0.1.1·Lightning CSS1.33.0+nativecss.fix.4를 같은 정본 파일로 설치했다. 지도 사용 앱은 기존 core1.0.1/web1.0.3의 같은 bytes를 유지한다. 설치된 모든 pack 파일의 원문 일치, 로컬·최신 외부 정책 검사, 단위·lint·타입·Doctor0을 확인했다. 중앙 CI 실행 코드는 common670a753으로 고정했다. 최종 브라우저·원격 CI·독립2리뷰·PR머지·운영 배포는 별도 gate다.

## 2026-11-11 — Doctor 전체 경고 차단과 운영 패널 분리

- 사용자 추가 기준에 따라 Doctor를 `--scope full --blocking warning`으로 바꾸고 source guard도 `--source src`를 명시했다. 앞 기록의16경고를 후속 부채로 두지 않고 해결했다. suppression·baseline이나 스캔 범위 축소는 사용하지 않았다.
- 인증·버전·배포 상태·백업·대시보드의 조회/상태와 화면 구역, 상세6탭과 설정 입력/변경 미리보기를 분리했다. 상태 authority와 기존 query/mutation API는 유지한다. 불필요한 view별 상태 사본은 만들지 않는다.
- 백업 생성은 서버의202 작업을 작업 전용 캐시에 연결하며 실제 manifest는 기존 완료 관측 뒤 갱신한다. 진행 응답을 완료로 표시하지 않는 회귀를 추가했다. 순차 재시작은 동일 순서의 Promise 체인을 사용해 병렬 실행으로 바꾸지 않았다. 세션 확인 취소는 활성 세션 cleanup으로 옮겼고 Toast 순수 생성 함수는 UI 모듈과 분리했다.
- hook에서 반환된 준비도 ref를 view에서 쓰던 부분은 lint의 immutability 진단에 따라 소유 hook의 refreshAll 콜백으로 이동했다. 두 재조회가 완료된 뒤 강제 관측 표식을 내리는 순서는 그대로다.
- 부모 integration candidate4 UI/tokens 두 tgz·원장·lock을 같은 bytes로 동기화하고 common font.css/radix.css를 로컬 테마 앞에 적용했다. 이전 vendor 파일은 없으며 필요한 두 tgz만 보유한다. Linux source guard·타입·ESLint0경고·Doctor 전체 검사56파일(생략 없음)0오류/0경고·단위54개(16파일)·production build·데스크톱/모바일 E2E2개가 모두 PASS다. 브라우저는 원장·마운트·백업·고정 버전 네 표를 모두 확인한다. 부모 최종pack freeze/독립2리뷰/CI/운영 수용은 별도다.

## 2026-11-11 — 공통 관리자 UI 소비와 후보3 검증

- 원본 dirty checkout을 보존한 ext4 shared clone의 `agent/codex-common-unification-20261111`에서 소비자만 변경했다. Transport는 사용자 지시에 따라 새 전담에 인계하고 이후 수정하지 않았다.
- LoginForm·AppMenu·Radix Button/Checkbox/Dialog/AlertDialog/Tabs·VirtualTable을 common에서 사용한다. 원장·마운트·백업·고정 버전의 모든 표를 이전했으며 지도 의존성은 추가하지 않았다. 인증·세션·운영 API·Docker 수명주기 정책은 유지한다.
- 비밀번호 변경은 RHF/Zod, 설정 배열 편집은 RHF의 안정 행 식별자, 메뉴 접힘은 인스턴스별 Zustand, 폰트는 로컬 Pretendard를 사용한다. 확인 창은 승인 전 실행 차단·취소/세션 소실 시 해제·호출 버튼 초점 복귀를 유지한다.
- 첫 브라우저 회귀의 확인 취소 후 초점 소실을 재현했다. 표 인라인 cell renderer가 호출 버튼 DOM을 교체한 원인이어서 열 정의를 상수로 옮겼다. 모바일 공통 메뉴의 가로 탐색과 모달 여백도 화면을 확인해 보완했다.
- 부모의 동일 UI/tokens 후보3 tgz·원장을 복사하고 명시적 file 재설치 및 clean `npm ci`를 확인했다. 첫 동기화 중 원장/파일 불일치는 guard가 실제로 거부했으며 부모의 원장 갱신 뒤 다시 일치시켰다. 이 파일은 정식 릴리스나 운영 배포의 증거가 아니다.
- ESLint10.14.0과 이를 지원하는 Next/React/TypeScript/접근성 플러그인으로 교체했고 legacy-peer/force는 사용하지 않았다. Doctor0.9.22 CLI 옵션을 직접 확인해 전체 스캔과 CI 실행을 연결했다. 소켓의 생성/해제를 명시적 자원으로 묶고 시각·행 식별자·탐색 비용 진단을 수정했다.
- Linux 검증: `npm ci`, guard, type-check, ESLint `--max-warnings=0`, 단위53개(15파일), production build, 데스크톱·모바일 Chromium 회귀2개 PASS. 기존 로그아웃9개가 포함된다. Playwright는 미실행 포트의 HTTP 준비 확인이 대기해 최신 CLI의 서버 stdout Ready 대기 방식으로 전환했으며 자기 서버만 자동 종료했다.
- Doctor는 오류0·경고16개이며 오류 차단 모드 PASS다. 복잡도6·대형 컴포넌트5·컴포넌트 외 export2·순차 await1·작업 완료 시 갱신하는 백업 mutation1·세션 중단 시 확인 취소 effect1을 숨기지 않았다. warning 차단 통과나 0경고로 보고하지 않는다. 설명은 [채택 기록](common-ui-adoption.md)을 따른다.
- backend 무변경이므로 backend pytest/Ruff와 Docker 검증은 실행하지 않았다. WSL 브라우저는 mock API 계약이며 n150 실세션/운영 수용을 대신하지 않는다. 두 독립 적대 리뷰·원격 CI·PR/머지·운영 배포는 부모 최종 통합 단계로 남긴다.
- 배포 정본 확인 결과 Manager 자체는 systemd Next.js 산출물이며 UI 전용 Docker 이미지 태그는 없다. 운영 설정을 보존한 exact merged SHA의 UI 빌드/`ktdm-frontend` 재시작과 로그인→대표화면→로그아웃/health 검증을 [배포 계획](common-ui-deployment.md)에 적었다. 부모 go 전 배포와 DB/RustFS 조작은 하지 않았다.

## 2026-11-09 — 상태 점검 배포와 첫 조회 개선의 최종 정산

- PR #486·#488의 두 리뷰·정확 CI·병합과 기존 API Common 점검·동일 소비 이미지의 Geo/Weather 격리 live 적용을 수용했다. code-server 점검 창에서 두 대상만 재생성했고 다른 53개와 전체 55개 이미지 ID를 보존했다. 수집 두 실행은 자연 SUCCESS였으며 run 취소·SQL 수정 없이 예약만 공식 SDK로 일시 중지·복원했다. 실측 snapshot의 publisher는 RUNNING, native incarnation recovery는 STOPPED였다.
- 원래 Odroid pin 미설정 후속 판정 실패와 Geo 배열 순서·진단 label 판정 실패를 보존하고 별도 읽기 전용 증거로 실제 설치·semantic 설정·healthy·workspace를 확인했다. 후속 #585 n150 래퍼의 Docker 불변성 실패도 보존한다. 현재 소유 19개가 설치 전부터 실행된 것은 확인했으나 원 전체 snapshot 부재로 정확한 변화는 UNKNOWN이다.
- #584 설치와 별도 프로세스의 파싱 비용 감소 뒤에도 첫 UI 503 두 건은 남았다. 보호 lookup의 첫 strict reference 파싱을 #585에서 보강했으며 공개 Python loader·같은 중복 키 생성자·TAB/비문자열의 파싱 전 선택·오류 재시도 금지를 유지했다. 정확 CI 3,661 PASS·40 SKIP와 frontend 47/type/lint/build, 두 독립 리뷰 뒤 정상 병합했다.
- `49cd6c` 두 호스트 실제 설치와 10:27:03의 새 backend 첫 공개 UI 각각 8 PASS(16/16)를 확인했다. 목록 사전 조회·해당 smoke 재시도 없이 검사했고 양쪽 JS 오류·HTTP 5xx·잔여 쿠키·로그아웃 후 WS 재연결 0, 브라우저 종료를 확인했다. n150 pin 검증 0, Odroid 기존 미설정의 실제 exit 2와 `NOT_CONFIGURED_UNCHANGED`를 보존했다.
- 최종 독립 읽기 전용 확인에서도 양쪽 `49cd6c`·활성·health 200·strict C 선택과 정확한 Weather API/Weather·Geo code-server·예약 상태를 확인했다. 같은 부하의 CPU/RSS·장기 성능·모든 YAML 문법 동등성은 수용하지 않았다. 설치별 불변성·과거 FAIL·단일 실측·P3 Unicode 경계와 최종 첫 UI는 [운영 기록](reports/2026-11-09-manager-healthcheck-rollout.md)을 따른다. 이번 변경은 문서 정산이다.

## 2026-11-09 — 첫 상태 조회의 엄격한 YAML 파싱 비용 보강

- PR #584의 실제 파싱 비용 감소는 수용하지만 새 backend 첫 공개 UI의 Odroid 목록 503 두 건은 미해결로 보존한다. CPU quota·상위 throttling은 없었으며 lookup 필드의 첫 파생에서 reference Compose를 엄격한 Python YAML 로더로 다시 파싱하는 비용을 확인했다.
- 같은 실제 reference 233,819바이트에서 Python 중복 키 로더 1.4154초·동일 생성자의 C 안전 로더 0.1223초와 모델 동등·거부 사례를 확인했다. 공개 Python loader는 유지하고 같은 중복 키 생성자를 쓰는 private C 안전 loader를 wrapper에서 선택한다. 중복 키·merge·해시 검사·dispose는 바꾸지 않는다.
- 기존 엄격한 파서 회귀를 유지하며 C 우선·Python fallback·값/alias 동등·중복과 의미상 같은 키·객체 태그·문법 오류·성공/실패 dispose를 검증한다. 최초 후보 검사는 1개 실패·24개 통과로 원래 Python 기반 선택을 확인했다. C 단독 전환의 1개 실패·525개 통과에서 literal TAB 문법 차이를 발견해 숨기지 않고 원래 경로를 파싱 전에 선택하도록 보강했다. 유효한 따옴표/block TAB과 비문자열 입력도 기존 Python 의미를 유지한다. 실제 reference TAB은 0개다. 최종 관련 집중 229개가 6.96초에 통과했고 전체 Ruff 0.16.4도 통과했다. 두 독립 리뷰·최신 CI·첫 운영 UI 수용은 별도로 정산한다.

## 2026-11-09 — 상태 조회의 안전한 Compose 파싱 비용 저감

- 최신 병합 main `b199264`에서 별도 작업을 시작했다. Odroid 공개 UI의 컨테이너 목록 503과 공유 수집 JOIN 5초 timeout을 재현했으며, 단순 설치로 해소되지 않은 원 실패를 보존한다.
- 설치본의 별도 읽기 전용 수집 1회는 전체 4.1061초·42행, Compose 파싱 1.3280초·실행 목록 0.0737초·원격 HTTP 0.6813초였다. 메트릭 캐시가 빈 별도 프로세스 표본이며 개별 Docker 비용과 실제 backend 경합은 계측하지 않았다.
- 실제 Compose 원문을 두 안전한 파서로 각각 한 번 읽어 Python 1.4346초·C 0.1318초와 모델 동등성을 확인했다. `get_compose_config`만 `CSafeLoader` 우선·미설치 시 `SafeLoader`로 바꾸고 매 호출 파일 읽기를 유지한다. 새 캐시·스레드·재시도·대기 예산 변경·음성 결과 완화는 없다.
- 최초 선택 회귀는 기존 소스에서 2개 실패·9개 통과였다. 수정 후 파서·snapshot·inventory·원격 상태·설정 집중 175개가 14.56초에 통과했고 전체 Ruff 0.16.4도 통과했다. 관련 규약에 단일 표본과 운영 효과의 경계를 기록했다. 독립 두 리뷰·최신 CI·설치 후 수집 및 공개 UI 수용은 후보 검증과 구분하여 정산한다.

## 2026-11-09 — PR486 최신 main 통합과 점검 격리 모드 보존

Weather·Geo code-server의 순수 조회 healthcheck 후보에 최신 main `37bb360`을 병합했다.
기존 Python 격리 모드(`-I`)를 Common CLI에도 유지하고 cutover의 정확한 argv 허용 계약과 회귀를 맞췄다.
로그 상한·Geo 공용 제어 평면 주소·기존 점검 주기와 기동 유예·수집 튜닝은 보존한다.
PR #488의 `07b65475`도 정상 병합해 API HTTP 점검과 code-server live 점검의 통합 후보를 검증한다.
PR #488 제품 대비 모델 차이는 여전히 두 code-server의 healthcheck.test뿐이다.
두 PR 통합 뒤 7개 집중 모듈 260개(52.73초)와 전체 백엔드 Ruff를 다시 통과했다.
live 성공은 proxy 응답만 뜻하며 정의 로딩·DB·worker 복구 성공을 뜻하지 않는다.
관련 5개 모듈 230개(55.09초)·전체 백엔드 Ruff와 전체 YAML 모델 대조가 통과했다. 모델 차이는 두 healthcheck.test뿐이다.
비격리 argv 거부 사례 추가 뒤 cutover 모듈 38개(11.21초)를 다시 통과했다. 새 CI·독립 두 리뷰·운영 이미지/CLI/실제 readiness는 아래 과거 검증과 구분하여 정산한다.

## 2026-11-09 — PR #488의 최신 main 통합과 점검 설정 보존

- 최신 main `37bb360`을 정상 merge로 통합했다. 충돌한 journal·tasks는 양쪽 이력을 보존했으며 공용 Dagster 로그 상한·호스트 구성·Valkey 등 상류 변경을 유지했다.
- 전체 YAML 모델을 대조해 Weather API의 `command`와 `healthcheck` 외 차이가 없음을 확인했다. listen·publish·probe 포트의 공통 유도와 `python -I`, HTTP 3초·Docker 12초·90초 주기·4회 계약을 유지한다. Common CLI를 설치하는 기능은 추가하지 않는다.
- 최신 통합의 집중 회귀 457개가 234.08초에 통과했고, 전체 Ruff 0.16.4와 PR 범위 민감 파일·일반 비밀 패턴·사설 endpoint 검사에도 통과했다. 실제 후보 source import를 확인했으며 과거 후보 결과를 합산하지 않는다. 최신 CI와 두 독립 리뷰는 해당 HEAD에서 별도로 확인한다.
- 같은 날 배포 담당자의 읽기 전용 관측에서 Weather API는 이미 Common HTTP·격리 모드·90초·12초·4회 설정으로 실행 중이었다. 이번 소스 통합을 신규 API 배포로 기록하지 않는다. 최종 이미지·native health·공개 UI 검증과 code-server PR #486의 운영 반영은 배포 담당자가 별도로 정산한다.

## 2026-11-07 — Map Valkey RDB만 + 적재 쓰기 timeout 10초(ADR-59 3 개정)

- n150 sda flush 포화(PSI io full avg60 30%대)의 한 원인이 Map Valkey였다: AOF `everysec` + `save 60 10000`(weather 세대
  교체가 매번 1만 키를 넘겨 1분마다 스냅샷)이 사흘에 53 GB를 썼다(docker stats BlockIO, rdb_saves 788·aof_rewrites 79).
  Map 적재가 `세대 쓰기 실패: TimeoutError`(2초)로 죽었다.
- `appendonly no`, `save 900 1`(하루 최대 96회). Map ADR-114가 RDB만으로 충분하다고 했고 데이터는 원천에서 다시 받는다. code-server에만
  socket timeout 10초, API는 기본 2초. 테스트를 먼저 빨갛게 두었다(main compose로 2건 실패).

## 2026-11-05 — Pinvi #653 사용자별 요청 상한 설정 전달

- Manager 소유 pinvi-api 환경에 JSON 설정을 전달한다. 미설정·빈 값 기본은 {}이며 인증·상한 검증은 Pinvi 책임이다. 실제 UUID·운영 값은 저장하지 않는다.
- 회귀 3건이 바인딩 누락으로 실패한 것을 먼저 확인했다. WSL Compose config 렌더와 독립 두 리뷰·CI 뒤 병합하며, 운영 설치·재시작·기존 override 수정은 수행하지 않는다.

## 2026-11-03 — 공용 Dagster plane drift 판정이 로그 설정을 본다(ADR-61 후속)

- 소유자 결정: #580 뒤 공용 webserver·daemon이 재구축·`dagster-plane converge`로는 상한을 받지 못했다(n150 daemon 로그 903 MB,
  읽기 전용 실측). `_shared_plane_drift`가 render의 `logging`과 컨테이너 `HostConfig.LogConfig`를 대조하게 했다
  (`_plane_log_config_drift`) — render가 `logging`을 말할 때만, driver를 말하면 driver도, options는 키·값 전부. 이유에는 driver
  이름과 다른 option 이름만 싣는다(option 값에는 주소·토큰이 올 수 있다). 서비스 이름 없음.
- 테스트를 먼저 빨갛게 두었다(n150 5건 실패): dry-run 보고·converge 1회 재생성 뒤 무연산·driver 차이·render에 logging이 없을 때
  무시·재구축 경로·inspect 파싱. 컨테이너를 흉내 내는 두 대역(converge·rebuild 하네스)은 render의 `logging`으로 만든 LogConfig를
  싣도록 고쳤다 — 안 고치면 대역이 계약 변경을 가린다.
- 효과·중단 시간·preflight·odroid 주의는 `docs/prod-deployment.md` §11. gateway는 이 경로 밖이라 그대로다(4 KB).
- 적대 리뷰(HIGH 없음, MED 1·LOW 3·NIT 2) 반영: option 대조를 render 쪽 한 방향으로 바꿨다(Docker가 daemon `log-opts`·log
  cache 기본값을 합쳐 넣으면 양방향 대조는 다시 만들어도 drift가 남아 재구축마다 plane을 다시 만든다). 로그 설정을 읽을 수
  없거나 모양이 틀리면 재생성 대신 거부한다. 멈춘 daemon + 로그만 옛것 사례, 문서의 "함께"(동시 재생성)·converge 기다림 약 7.5분.

## 2026-11-03 — 상시 서비스 json-file 로그 상한(ADR-61)

- 읽기 전용 감사: n150·odroid의 운영 컨테이너가 모두 `json-file` driver를 상한 없이 쓰고 두 호스트 `daemon.json`에 기본값이
  없다(n150 공용 Dagster daemon 로그 887 MB). 소유자 선택대로 상한은 `daemon.json`(Docker 재시작 필요)이 아니라 compose에 둔다.
- `docker-compose.yml`에 `x-logging: &default-logging`(`json-file`, `max-size` 50m, `max-file` 5) 한 자리를 두고, restart 정책이
  `unless-stopped`인 서비스 35개(꺼진 profile 포함)가 `logging: *default-logging`을 받는다. one-shot 12개는 그대로다. 값은 env로
  열지 않았다(쓰는 곳이 없다 — ADR-50, Simplicity First). 편집 전후 문서를 중복 키 거부 로더로 키 단위 대조해 `logging` 외 변경이
  없음을 확인했다(추가 50줄, 삭제 0).
- 테스트를 먼저 빨갛게 두었다: `test_compose_log_limits.py`는 restart 정책으로 상시 서비스를 파생해 원문 파싱과 실제
  `docker compose config`(모든 profile) 두 층에서 상한과 단일 정책을 단언한다(서비스 이름 없음). 수정 전 n150에서 3건 실패.
- 공용 PostgreSQL 허용 목록에 `logging`을 더했고(없으면 C6c가 정본 compose를 거부한다), driver는 `json-file`만 받는다 — 원격
  driver가 서버 출력을 호스트 밖으로 보내지 못하게 한다(새 실패 모드: 다른 driver가 필요하면 그 검사를 넓혀야 한다).
- ADR-54 `own` 지문 픽스처는 바뀌지 않았다. 지문은 서비스 이름·env·명령 argv·C6c 표로 만들고 서비스 본문을 보지 않는다.
- 효과(설치는 compose `up`을 하지 않는다): 같은 pair 수렴도 한 번은 Valkey·Map/PinVi runtime을 다시 만든다. production에서
  `ensure`는 거부되므로 공용 PostgreSQL을 다시 만드는 Manager 경로는 없다 — 계획 창의 손 명령(UI 설정 변경/reset은
  `--force-recreate`라 닿지만 CHECKPOINT가 없어 쓰지 않는다). 공용 Dagster plane의 drift 판정은 logging을 보지 않아
  재구축·converge가 plane을 다시 만들지 않는다(바꾸지 않고 소유자 결정으로 남김; cutover 스크립트는 부수 효과로 다시 만든다).
  rustfs·모니터링 셋·Concierge는 별도 창. odroid 컨테이너는 이 compose를 쓰지 않는다 — 저장소 밖 `/opt/kor-travel-odroid`
  compose와 transport 저장소에 같은 정의가 필요하다. 자세히는 `docs/prod-deployment.md` §11.
- 적대 리뷰(HIGH 없음, MED 2·LOW 4·NIT 2)를 반영했다: production `ensure` 거부를 문서에 바로잡고 cutover 스크립트·UI 재생성
  경로와 경로 없는 컨테이너 목록을 §11에 더했다. 테스트의 상시 판정을 `on-failure`·`deploy.restart_policy`까지 넓히고(빨간
  대조군 포함), PostgreSQL `logging` 모양(빈 매핑·driver 생략·문자열·`local`) 거부 사례를 더했다. odroid 모니터링 좌표는 실측
  (`kor-travel-odroid-monitoring`)과 registry(`kor-travel-host-monitoring`, T-OPS-01b 뒤)가 달라 둘 다 적었다.

## 2026-11-02 — 1회성 legacy override 이관 명령(stage/retire) 제거

- 소유자 지시로 `ktdctl compose-boundary stage-legacy-override`·`retire-legacy-override`와 그 코드(override·Concierge
  source `.env` snapshot, root `.env` 이관, archive, Geo backup 값 이관, `_GEO_SERVICES`, 호출자가 없어진
  `c6c_deployment.ensure_c6c_state_directory`와 그 private helper)를 지웠다. 이관은 2026-08-26
  n150에서 한 번 끝났고(C6c state의 `legacy-compose-override/`에 archive 하나, pending 없음 — 읽기 전용 확인) 그 뒤로
  쓴 적이 없다.
- 남은 `compose-boundary activate-concierge`는 배포 뒤 재생성과 Concierge 운영 rollback(`.env` 이미지 변수를 직전
  이미지로 바꾼 뒤 실행)이 쓰는 경로라 그대로 둔다. 모듈은 `services/concierge_activation.py`(오류
  `ConciergeActivationError`)로 옮겼고 동작은 같다 — root·고정 project root·G lock·projection·raw/resolved C6c
  검증·네 서비스 `--no-deps --force-recreate --no-build`. 바뀐 것: (1) 없어진 pending stage 검사를 뺐다, (2) lock 안에서
  root `.env` 모드를 다시 확인한다, (3) lock 획득 실패만 "cannot acquire the Manager mutation lock"으로 부르고 안쪽
  계약 위반은 따로 부른다(종전에는 안쪽 `DeploymentContractError`도 lock 경합으로 보고됐다).
- 테스트는 activation만 남기고(재생성 서비스 집합·projection·C6c drift·API auth 하향·재생성 실패·`.env` 모드와 lock 안
  재검사·안쪽 계약 오류의 별도 보고·lock 경합·root 경계) CLI가 두 명령을 더 이상 받지 않음을 단언한다. 적대 리뷰(HIGH/MED 없음)의
  LOW 다섯(죽은 helper, 변경 (2)·(3) 테스트 공백, 낡은 문서 네 곳, docstring 목록)을 반영했다. ADR-54 `own` 지문에서는 `geo_override_services`
  항목만 빠졌다(의도한 변경).

## 2026-11-02 — 옛 Concierge APScheduler(`legacy-scheduler` profile) 제거

- 소유자 지시("concierge 레거시는 모두 삭제")로 compose의 `kor-travel-concierge-scheduler`(profile `legacy-scheduler`, `ktc.cli scheduler`)와 그 registry container 항목·`unowned_services` 예외·`.env.example`의 `KOR_TRAVEL_CONCIERGE_SCHEDULER_{IMAGE,CONTAINER}`를 지웠다. ADR-55 이후 Concierge 스케줄은 공용 Dagster code location(`ktc.dagster.definitions`) 하나가 갖고, 그 서비스는 기본 runtime·어느 target에도 없는 rollback 전용이었다. n150 컨테이너는 2026-10-06부터 멈춰 있었고 root `.env`에는 그 키가 없다.
- 테스트는 서비스 이름 대신 효과(`ktc.cli scheduler` 명령·`legacy-scheduler` profile)가 compose 어디에도 없음을 단언한다. ADR-54 `own` 지문 픽스처에서는 그 서비스의 `c6c_describe` 한 줄과 `mutation_parse_up` 항목만 빠졌다(의도한 변경).
- 남은 Concierge 롤백 경로는 이전 이미지로의 `compose-boundary activate-concierge`(API·MCP·Dagster code server·UI 재생성)다.
- 적대 리뷰가 찾은 같은 뜻의 낡은 문장(docker-management·dev-environment·prod-deployment·multi-host·ADR-56·`.env.example` 주석·테스트 docstring)도 고쳤다. **남은 것(Concierge 저장소)**: `docs/dagster-adoption.md`의 rollback 절은 `scheduler-backend --activate legacy` 뒤 legacy profile을 띄우라고 한다 — 그 profile이 없으니 따라 하면 스케줄 실행자가 없는 상태가 된다. Concierge PR로 "이전 이미지 재활성화"로 바꿔야 한다.
- n150 정리(같은 날): 정지 컨테이너 `kor-travel-concierge-scheduler-latest` 삭제, 실행·`.env`·T-207 롤백(`cccommon_rollback.sh`)이 쓰지 않는 Concierge 이미지 16개 태그 삭제, 10월 cutover·rehearsal 증거 디렉터리 삭제.

## 2026-11-02 — 같은 pair 재구축이 build arg 변경을 반영하지 않던 문제

- VWorld 키 교체에서 root `.env`의 `NEXT_PUBLIC_VWORLD_API_KEY`(Map UI·PinVi web의 build arg)를 바꾸고 같은 pair를 다시 돌렸지만 UI 이미지가 바뀌지 않았다. 후보 태그 `pinned-runtime-candidate-v6/<svc>:<pinset>`는 소스 revision(pinset)에만 묶여 있어 태그가 있으면 빌드를 건너뛰었다. 운영자가 UI 후보 태그를 손으로 지운 뒤에야 반영됐다.
- Manager가 명시 build로 내보내는 Compose 문서에서 빌드 대상 이미지에 그 서비스의 resolved `build` 절(context·dockerfile·target·보간이 풀린 args) digest를 label `io.kor-travel-docker-manager.compose-build-sha256`로 싣는다. 재구축은 후보 태그가 있고 그 이미지의 label이 frozen render의 build 절 digest와 같은 서비스만 재사용하고, 다른 서비스만 하나씩 다시 빌드한다. 빌드 뒤에도 label이 맞지 않으면 그 이미지로 배포하지 않고 멈춘다.
- 서비스 이름·build arg 이름을 코드에 두지 않는다. render에서 파생하므로 compose에 build arg를 더해도 따로 등록할 것이 없다. Map API·Dagster를 만드는 직접 builder는 소스와 revision build arg만 입력이라 바꾸지 않았다.
- label 이전에 빌드된 후보 이미지는 입력을 말하지 않으므로, 설치 후 첫 재구축은 compose가 빌드하는 네 slot을 한 번 다시 빌드한다. 이미지 ID가 바뀌므로 같은 pair라도 그 한 번은 수렴이 아니라 전체 경로(마이그레이션 전진)를 탄다.

## 2026-10-30 — Geo 재구축 worker의 공용 Dagster 접속 누락 복구

- 실제 Geo 원천 재구축에서 파일 준비 뒤 하위 `full_load_batch` 제출이 연결 오류로 실패했다. API에는 공용 제어 평면 주소가 있지만 코드 서버는 환경변수가 없어 퇴역한 개별 기본 주소를 사용했다. 원천 적재는 실행되지 않았으며 실패한 배치의 7개 자식은 모두 취소됐다.
- Compose의 기존 API 접속 주소를 YAML 앵커로 재사용해 코드 서버에도 명시하고, registry의 Geo 소비자 선언에도 코드 서버의 `KTG_DAGSTER_URL: internal`을 추가했다. 기본 포트와 사용자 지정 공용 포트 두 경우를 기존 파생 계약 테스트에 추가해 수정 전 실패·수정 후 통과를 확인했다. 관련 모듈 72개가 통과했다.
- 운영은 이미지·컨테이너를 유지한 채 worker가 읽는 보호된 로컬 설정에 API의 유효 주소만 보정했다. 같은 worker 사용자와 설정 경로에서 연결 실패를 재현한 뒤 공용 Dagster 버전과 하위 작업 정의 조회 성공을 확인했다. 공유 제어 평면·DB·객체 저장소와 Manager 호스트는 재시작하지 않았다. 정식 구성 적용은 다음 Manager 배포와 구분한다.
- 기존 고정 worktree에 다른 작업의 변경이 있어 전용 Linux worktree를 만들었다. 최초 테스트 미러의 NTFS 권한과 Git 메타데이터 누락으로 발생한 32개 검증 실패는 제품 코드를 바꾸지 않고 미러를 바로잡아 모두 통과했다. 전체 재검증은 3591개 통과·39개 건너뜀으로 끝났고 Ruff도 통과했다. Linux ext4의 Python 3.14에서 수행했으며 CI의 Python 3.11 검증은 별도로 확인한다.

## 2026-10-28 — 현재 release resolve·정상 재생성 제품·로컬 검증

- 기존 compose-args 출력은 유지하고 root·G 아래 현재 manifest·공유 overlay로 실제 구성을 확인하는 resolve와, 같은 현재 이미지로 선택 그룹 runtime만 재생성하는 recreate를 추가한다. Docker 생성자 전에 G를 잡고 drift·불건강은 변경 전에 거절한다.
- recreate는 --confirm과 1~600초 대기 상한(기본 120초)을 요구한다. 검증한 resolved JSON을 stdin으로 고정해 파일·환경 재해석 차이를 막고 one-shot·DB·공용 plane·다른 그룹·current 갱신·자동 rollback을 실행 범위에 넣지 않는다. 앱 구성에는 기존 최소 환경·DOCKER_*·앱 env 파일만 쓰며 원문 구성·환경 출력 없이 기존 secret_scrub로 오류를 가린다.
- 제품 `ea53818e`는 독립 리뷰의 G descriptor 수명·실패 원인 소실 두 지적을 수정해 두 리뷰를 통과했고 focused104·전체 Ruff가 통과했다. 실제 프로세스의 SIGINT·SIGTERM·SIGKILL 회귀 세 건을 운영 Docker 강제 종료 실측으로 확대하지 않는다.
- 실제 WSL Docker CLI14건이 20.489초에 통과했다. 선택 runtime의 CID·시작 시각 변경과 동일 이미지, sibling·one-shot·current/metadata 보존, 환경값 달러 literal·Manager 오염 무효, drift·G 경합 거절을 확인했다. build·pull·원격 접속0이며 소유 자원은 모두 정리하고 정상 G는 유지했다. `manager573-local-cli-summary-r1.json`과 대응 proof는 로컬 감사 참고 파일이며 운영 검증 근거가 아니다.
- CI `40674834332`는 제품 `ea53818e`에서 backend 3,550통과·40skip(412.88초), frontend 타입·린트·47테스트·build를 모두 통과했다. Transport R10 배포 작업이 G를 보유해 호스트에는 설치·실행하지 않았다. 공개 API의 production ensure 금지와 external SDK 제어 예외를 유지하며 모든 API 직렬화나 외부 배포기·wrapper 이관 완료를 주장하지 않는다. 아래 초기 adopt·이미지 ID 비교와 원 실패 이력은 보존한다.

## 2026-10-28 — 현재 release 운영 초기 등록과 소유 이미지 ID 비교 수용

- 세 서비스 초기 등록 뒤 공식 show·compose-args와 실제 Compose config로 Geo main·Weather main·Transport core/admin 네 그룹을 대조했다. 17:30:48–17:32:14 KST, 85.917초·exit 0/PASS이며 네 config의 exit는 모두 0이고 stderr는 비어 있었다.
- 소유 역할 13개(runtime 11·one-shot 2)의 resolved 로컬 이미지·manifest·실행 이미지가 해당 역할 기준으로 모두 일치했다. one-shot은 실행을 요구하지 않고 로컬 이미지 존재·ID만 대조했다. 전후 14개 컨테이너와 Manager env hash가 같았다. 검증은 소유 이미지 ID에 한정하며 전체 비이미지 구성 동등성은 확인하지 않았다.
- `manager568-resolved-config-actual-r1.json`과 앞선 `manager568-initial-adopt-actual-r2.json`은 로컬 감사 참고 파일이며 저장소의 운영 로그나 공개 증거 링크가 아니다. 초기 실행의 G 경합 실패와 마지막 admin compose-args timeout에 따른 전체 FAIL은 아래 역사에 보존한다.
- Manager 설치본·이미지·DB·schedule은 바꾸지 않았고 source artifact와 감사 참고 파일은 보존했다. OCI 미확정 source_sha null과 Transport 4d 실행을 유지하며 3f 배포 완료를 주장하지 않는다. 운영 초기 등록·소유 이미지 ID 대조만 수용하고 wrapper/배포기 이관·base 정리는 미완으로 남긴다.

## 2026-10-28 — 현재 release 세 서비스 초기 등록과 후속 검증 대기

- Geo·Weather·Transport의 각 current를 발행했고 공식 verify는 세 서비스 모두 healthy였다. root 소유 NVMe source artifact의 CLI 소스 `182cbfd`를 사용했으며 Manager 설치본은 바꾸지 않았다.
- 두 번째 실행은 마지막 `compose-args:transport:admin`에서 전체 105초 deadline에 도달해 `TimeoutExpired`로 끝났고, 113.438초·전체 FAIL로 기록했다. 세 초기 등록의 성공과 전체 실행의 실패를 구분하며, 첫 G 경합 FAIL도 아래 역사에 보존한다.
- 전후 14개 컨테이너의 CID·image·시작 시각·running과 Manager env hash가 같았다. 이미지 교체·DB·schedule 변경은 없으며, 세 manifest의 공통 source_sha는 OCI revision을 확정하지 못해 null로 기록했다. Transport의 실행은 4d 그대로이며 3f 배포 완료를 뜻하지 않는다.
- `manager568-initial-adopt-actual-r2.json`은 로컬 감사 참고 파일이며 저장소의 운영 로그나 공개 증거 링크가 아니다. 실제 resolved image 비교는 아직 수용하지 않았고 wrapper/배포기 이관·base 정리도 미완으로 남긴다.

## 2026-10-28 — 현재 release 코드 수용과 운영 초기 등록 대기

- PR #569와 Geo 운영 Compose 이름 보정 PR #570을 병합했고, 두 독립 리뷰와 각 PR의 CI 성공을 수용했다. CLI 구현·검증 수용과 운영 설치·초기 등록·후속 wrapper 이관은 각각 구분한다.
- 운영 초기 등록의 첫 실제 시도는 `acquire-existing-G`에서 `ManagerMutationActiveError`로 실패했다. Docker 생성·source/current 파일 쓰기 전에 멈췄다. 경합 중인 Transport DB 백업·복원 작업을 존중하며 잠금을 강제로 풀지 않고 대기한다.
- `manager568-initial-adopt-actual-r1.json`은 이 시도의 로컬 감사 참고 파일이며 저장소에 포함한 운영 로그나 공개 증거 링크가 아니다. 운영 adopt·resolved image 비교·wrapper/배포기 이관은 계속 미완이다. 아래 후보 검증과 과거 기록은 보존한다.

## 2026-10-28 — 현재 release Geo 운영 Compose 이름 보정

- PR #569 이후 초기 등록 전 읽기 대조에서 Geo 코드서버의 실제 Compose 이름이 geo-dagster-code-server임을 확인했다. release catalog와 역할 완전성 회귀를 운영 경계에 맞췄다. 기존 lifecycle 선언은 바꾸지 않는다.
- Geo/Weather 실제 label·호스트 base 서비스 이름 및 Transport의 core/admin·활성 migrate/legacy 구분을 재확인했다. 아직 current 파일 발행·runtime 재생성·schedule 변경은 하지 않았다.

## 2026-10-28 — 이슈 #568 현재 release 표식 설계·초기 등록

- D1–D8을 ADR-60과 기능 레퍼런스로 결정했다. 기존 G와 DB 전진 배포를 보존하고, mixed/unknown source를 표현한다.
- 현재 runtime ID를 관측하는 adopt/read/verify 및 catalog 기반 CLI·공유 project overlay 인자 생성을 추가한다. runtime 변경 명령은 실행하지 않는다.
- 제품51742949의 독립 리뷰2·focused68·전체CI backend3,514P40S/frontend47 및 build·local Docker CLI10·n150 후보 UI PC18/mobile18을 수용했다. FIFO 지적은 실제 FIFO 회귀로 닫았다.
- 첫 UI fixture의 NOT_RUN과 동시 편집 중 로컬 전체 pytest 1실패 원장은 보존했다. 운영 초기 등록·wrapper 이관은 미완이며 후보/fixture 결과를 운영 성공으로 바꾸지 않는다.

## 2026-10-28 — Odroid Manager PG18 호환 설치·공개 UI 수용

- 공식 전체 설치기로 Odroid Manager를 `aeb2d34c`에서 `f368af3e`로 갱신했다. 설치기 221.815초·exit 0, 실제 소스 436개·새 backend·상태 확인 API 200을 확인했다. n150은 `d1468213`와 제품이 같아 재설치하지 않았다.
- 설치 후 `targets validate` 25초 timeout으로 원 검사기 전체 결과가 실패한 사실을 보존한다. 공식 설치기의 전환 전 검사와 이후 Transport 정본 stage의 필수 60초 검사 성공은 별도 근거다. 40.166초는 후속 stage 전체 시간이다.
- 읽기 전용 검사에서 기존 Docker 컨테이너 60개(중지 상태 포함)·실제 plane 두 개·정본 show·소스·wheel을 보존했다. 환경파일·산출물의 설치 전 지문이 RAM에만 있었던 한계와 native 이전 환경파일 동일성·동일 frontend unit/PID 범위를 구분한다.
- 공개 TLS 자산 17개와 UI 12개가 90.696초에 통과했다. 같은 브라우저의 정본 scope 실행 행 19개가 Docker의 이름/CID/상태와 같고 수치가 유한함을 확인했다. 인증 각 한 번·서버 세션 철회·socket 종료·소유 프로세스와 프로필 정리까지 수용했다.
- PG 업그레이드·plane 재생성·다른 서비스 이미지 변경이나 수집 성능 측정은 하지 않았다. 자세한 실패 이력·원장·관측 한계는 [운영 기록](reports/2026-10-28-manager-pg18-normal-install.md)을 따른다. 아래 일지 원문은 보존한다.

## 2026-10-27 — Compose build context를 운영 source 디렉터리에서 떼어 낸다

- 원인: Concierge T-207 배포(concierge PR #263 기록)에서 owner-only(700/600) `KOR_TRAVEL_CONCIERGE_REPO_DIR`를
  그대로 context로 빌드한 code server가 비-root `USER`로 `No module named 'ktc.dagster'`에 실패했다. COPY가 mode를
  보존한다. 운영 `*_REPO_DIR`은 git checkout이 아닌 동기화 사본이라(n150 concierge·map에 `.git` 없음) Manager가
  archive할 commit을 알 수 없다 — 그래서 revision 결박 대신 context 사본의 mode를 git archive와 같게 정규화한다.
- 변경: `ComposeService._run_unlocked`가 Compose에 건네는 문서에서 명시 build 대상의 local context를 state root
  아래 정규화 사본(`.dockerignore`는 moby patternmatcher 규칙, Dockerfile·ignore 파일은 항상 남겨 Docker가 다시
  적용)으로 바꾸고, 나머지 서비스의 `build:`를 지운다(implicit build 금지, Compose config hash는 build를 보지
  않는다). `activate-concierge`는 `--no-build`. 대상은 렌더된 문서의 `build:`에서 파생하고 서비스 이름 결박은 없다.
- 적대 리뷰 2회 반영: ignore 판정은 BuildKit의 `MatchesUsingParentResults`·suffixMatch와 같게(Docker가 보내는 파일을
  빼지 않는다), 되살릴 예외가 없는 제외 디렉터리는 열지 않는다(fsutil과 같게). source는 디렉터리 fd 기준
  `O_NOFOLLOW|O_NONBLOCK`으로 열어 검사 뒤 바꿔치기된 symlink·FIFO를 따라가지 않는다. 비운영에서
  `COMPOSE_PROJECT_NAME`이 없으면 C6c lock과 같은 기본값을 쓴다.
- 회귀: `backend/tests/test_build_context_export.py`가 700/600 tree(umask 077)를 만들고 사본의 디렉터리 `0755`·파일
  world-readable·symlink 비추종·ignore 규칙을 효과로 본다.

## 2026-10-27 — Manager559 양 호스트 정상 설치와 공개 UI 수용

- 제품 M `aeb2d34c`를 공식 installer로 n150·Odroid의 웹·API·CLI에 적용했다. n150의 기존 동일 frontend는 유지하고 Odroid는 검증된 새 ARM 산출물을 기존 G 안에서 frontend 하나만 승격했다.
- 양 호스트 공개 TLS 브라우저12개씩, 로그인/로그아웃200·보호401·WS2frame·세션 철회·자원 회수를 확인했다. 공개 API의 현재 running19개씩은 실제 Docker의 이름/CID/상태와 같고 수치 메트릭도 확인했다.
- 최초 Odroid 공개503 실패는 보존한다. UI 수렴 뒤 같은 strict API 단언을 수행하는 순서만 정렬했으며 원 실패의 단일 원인이나 제품 최적화 효과를 주장하지 않는다.
- 기존 plane의 실제 bind bytes/CID, Weather 고정9개 run과4개 container를 보존했다. 새 QUEUED2개와 교체 전 retention FAILURE는 별도 관측이다. 이미지/CS/daemon·job/instigator 변경은 없었다.
- 설치·빌드/진단 실패와 실제 단계별 시간, 원 cache/release 보존 및 남은 외부 consumer 적용은 [운영 기록](reports/2026-10-27-manager559-two-host-normal-install.md)을 따른다. 과거 일지·미완 checkpoint 원문은 아래에 보존한다.

## 2026-10-26 — 호스트 태그·로그 튜닝 누락 보존

074a CI는 backend3424 PASS/40 SKIP(369.75초)·frontend PASS였다. 뒤이은 RO 대조에서 max5만 파생하면 기존 Odroid의 Geo1·Weather3·외부수집2·느린외부1/WARNING을 잃는 경계를 확인했다. hosts에 그 typed 값만 명시하고 기본 tag 전체와 새 Concierge 안전 한도는 보존한다. n150 원 bytes/path/digest, 기존 G/immutable/RO/installer 순서와 부팅 조건은 바꾸지 않는다.

positive3개의 원 FAIL과 첫 구현의 base key-only 처리3 FAIL/51 PASS를 보존한 뒤 직접54 PASS와 관련61 PASS(7.02초)·외부 호출0을 확인했다. 새 제품 두 리뷰·정확 CI·후보/운영 적용은 별도다. 실제 SSH·설치·서비스 변경은 없다.
## 2026-10-19 — Common live 점검 PR486 최신 main 정합

Weather·Geo code-server의 순수 조회 점검 후보를 main397a91에 통합했다.
승인된90초 주기·10초 timeout·기동 유예·개별 수집 튜닝을 보존하고 Weather
점검 포트를 현재 code-server12206과 맞췄다. 전체 모델 차이는 두 서비스의
healthcheck.test로 제한한다. 상태 점검에서 PID 종료·orphan DB 변경을 제거하지만,
live 성공이 정의 로딩이나 자동 복구를 보장하는 것은 아니다. daemon은 중지 상태다.
소비 이미지의 모듈 확인과 실제 적용, 독립2리뷰·정확 CI는 별도 수용이다.

최신 main 통합본의 관련 회귀는 193 PASS(35.35초), Ruff0.16.4 PASS다.
로컬 원문은 manager486-track-focused.log와 manager486-track-ruff.log에 보존했다.
아래 2026-10-16의225건/프런트엔드 검증은 과거 후보의 기록이며 현재193건과 합산하지 않는다.

## 2026-10-16 — Weather·Geo 상태 조회와 복구 부작용 분리(과거 후보)

Manager의 두 code-server healthcheck를 Common grpc live CLI로 전환한다. Transport는
외부 프로젝트 Compose 소유이므로 새 서비스 선언을 추가하지 않고 후속으로 남긴다.
기존 legacy anchor를 쓰는 다른 서비스와 external cutover 검증은 보존한다.
조회에서 PID 종료·DB reaper를 분리하고 기존 run monitoring/실패 재시도 센서의 책임과
live가 자식 정의·worker·DB 준비를 보장하지 않는 한계를 운영 문서에 명시했다.
이미지에 CLI가 없는 상태에서 선언을 먼저 적용하면 unhealthy이므로 소비 이미지 확인이 선행한다.
주기·timeout·동시성 수치는 변경하지 않았고 운영 배포나 성능 개선 실증은 수행하지 않았다.
관련 Compose/cutover/상태 확인 회귀 225건, 전체 백엔드 Ruff와 프런트엔드 35건·type/lint/build가 통과했다.
새 선언 회귀는 이전 Compose에서 2건 실패했고 수정본에서 통과했다. YAML 모델 대조로
두 서비스의 healthcheck.test 외 전체 필드 및 다른 서비스·기존 anchor가 동일함을 확인했다.
초기 구계약 회귀 41 FAIL/115 PASS와 shell 형식 진단 1 FAIL/161 PASS 원문은 로컬에 보존했다.
이전 공용-probe 단일성 검사는 Common live CLI의 정확한 argv만 제외하며 잘못된 포트·모드·shell은
계속 거절한다. CodeGraph init/sync와 diff 점검을 통과했다. 전체 backend suite는 PR CI에서 별도 확인한다.

# JOURNAL — 작업 일지

## 2026-10-26 instance canonical bind와 관측 fixture 정렬

- Compose의 새 instance path와 canonical allowlist의 옛 source가 달라 실제 변경 전 보안 검사에 막히는 지점을 확인했다. 정본8개 bind source만 같은 호스트 경로 템플릿으로 맞추며 f1d 검사기·G·frozen·다른 bind 인가는 유지한다.
- 좌표fixture1개와 real_host_render는 관측 전에만 tmp state에 정본 prepare를 수행하고 동일 경로/digest를 전달한다. 기존 workspace 오염/좌표 거부 단언을 유지하며 관측 중 inode/mtime/size 불변도 확인한다.
- 집중7PASS7.41초·외부 호출0/Ruff·compile 통과다. Docker Compose 실제 config가 필요한 원4개는 로컬에서 실행하지 않았고 새 CI 수용으로 남긴다. 원37919FAIL과 최종 배포·UI 미수용은 그대로 보존한다.


## 2026-10-26 direct prepare의 caller umask 보존

- direct caller가 umask077일 때 새 instance 디렉터리까지0700이 되어 준비가 막히는 반례를 보존했다. 이번 호출이 새로 만든 inode만 nofollow 디렉터리 FD·소유자·현재 경로 identity를 확인한 뒤0755로 고정한다. 기존 불안전 디렉터리는 수정하지 않고 거부하며 제품에서 전역 umask를 바꾸지 않는다. 정상 installer는 원래 명시umask022이며 그 경로가 실패했다고 주장하지 않는다.
- 반례1FAIL/1PASS 뒤 수정 관련64PASS·외부 호출0, Root/T의 전체 소스와 두 P2 독립 closure를 수용했다. 이전379 CI는19FAIL/3403PASS/40SKIP(470.22초)이며 원문을 보존한다. 미준비 host fixture와 옛 mount source 비교 등 남은 원인은 별도로 좁혀 확인한다. 이번 최종 커밋의 새 CI·공식 설치/공개 UI는 아직 미수용이다.


## 2026-10-26 호스트별 공용 instance 정본 구현

- hosts 정책 n1506/Odroid5에서 동일 effective 파일·full SHA를 유도하고, 기본6은 기존 bytes/path/digest를 보존한다. 비기본 파일은 기존 G 아래 명시 준비하며 show·읽기 render는 쓰지 않는다. installer와 모든8 consumer를 같은 결과로 연결했다.
- 순수 직접60 PASS/외부 호출0. 첫 wholebackend는 로컬 owned PG fixture가 실제 실행된 뒤 mount 기본값 해석 결함으로3 FAIL, 602 PASS에서 중단했다(560.72초). 원 로그를 보존하고 정확3 project의 container/network/volume0을 확인했다. fixture source 정렬의 순수 검증을 실제 통합 재수용으로 기록하지 않는다.
- 외부 Transport PR139는 별도 정본 show 소비이며 Manager 설치 선행이다. alias 전환 잔여 경합·현재 설치/UI 미완을 [기능 계약](host-dagster-instance-config.md)에 명시한다. 원558/원본 dirty 저장소와 운영 역할은 보존한다.


## 2026-10-26 호스트별 공용 Dagster 상한 보존 설계

- 새 Manager 설치 뒤 Odroid의 현5가 tracked6으로 바뀔 수 있는 실제 consumer 경계를 확인했다. n1506/Odroid5를 한 host 정본에서 파생하는 작은 설계를 별도 작업트리에 기록한다.
- [설계](host-dagster-instance-config.md)와 [재개 기록](host-dagster-config-resume.md)만 추가하며 제품/운영 변경0, 구현·CI·두 리뷰·배포는 아직 미완이다.

## 2026-10-26 상태 공유 대기의 follower 한도

- 원3a의 무제한 공유 대기 증폭을 별도 반례로 보존하고 get 진입의 고정5초 JOIN deadline을 두 관측에 합산한다. pending timeout만 일시 불가503/1013이며 실제 collector TimeoutError·완료 경합은 원결과를 보존한다.
- timeout 뒤 flight를 비우거나 새 수집/thread를 만들지 않는다. leader의 동기 수집 전체를5초로 제한했다고 주장하지 않으며 기존 I/O 한계는 유지한다. 원3a CI그린과 새 소스의 CI·후보 UI를 구분한다.

## 2026-10-26 상태 조회 Future의 수집자 원본 격리

- 독립 리뷰에서 같은 flight의 늦은 대기자가 수집자의 완료 후 원본 수정을 읽는 반례가 확인됐다. 정상/오류/불완전 응답 3 FAIL을 보존하고 완료 private 복사본 하나를 cache와 Future가 함께 보관하도록 수정했다.
- 정상 복사 횟수 두 번을 유지하며 집중37 PASS·정본 Ruff PASS를 확인했다. 원6864657 전체검사는 source 혼합을 피하기 위해 1059 PASS/30 SKIP에서 중단했으며 전체 수용으로 기록하지 않는다. 최종 exact CI·두 리뷰·실제 UI는 별도다.

## 2026-10-26 상태 조회 캐시의 최신 main 후속

- PR533의 미흡수 제품 세 파일과 관련 회귀를 main557에서 별도 Linux 작업트리로 옮겼다. 원본 dirty checkout과 네 untracked 파일은 보존했다.
- 불완전 inventory 응답을 캐시하지 않으며, 연속 변경에 따른 재관측은 두 번으로 제한한다. 원반례 2 FAIL과 수정 후 집중33 PASS를 구분해 보존했다. 일시 불가는 고정 REST503/WS1013으로 전달한다.
- 새 main의 inventory·공개 URL·compose 보안 계약, 권한 판정과 기존 호출 timeout은 보존한다. [범위·한계](container-status-snapshot.md)와 [재개 기록](status-snapshot-resume.md)을 따른다. 독립 두 리뷰·전체 CI·실제 UI·운영 효과는 아직 미수용이다.

## 2026-10-25 PinVi 관리자 Feature read 전용 배선 준비

- 기존 service token의 관리자 권한 승격 없이, 전용 원문 한 키→Map digest/PinVi raw 두 API 소비만 연결한다.
- 수정 전15실패·첫CI13실패를 보존했다. 전용23·관련391·fixture22줄 정렬 뒤 별도120회귀가 통과했다. 제품·기대 단언은 그대로이며 두 독립 리뷰·정확9f10 CI(backend3362/40skip·frontend47)가 통과했다.
- 정확9f10 새 후보 build58.33초 뒤 격리 API+Next+브라우저의 실제12판정이 최종19.613초에 통과했다. 임시 세션1 revoked/미폐기0·소유 프로세스/DB/log/profile 삭제·운영7/env/PID 보존을 확인했다.
- 첫 후보 cleanup 단언 FAIL은 보존하고 별도 후관찰/정리와 최종 새 UUID 성공을 구분한다. loopback HTTP이며 공개 TLS·운영 설치·Map/PinVi pair 수용은 별도다.
- 409→418는 기존 config를 보존하며 신규 운영 provision은 최종 pair 직전까지만 준비한다. 현재 실행0.
- [계약과 순서](pinvi-admin-feature-read-provision.md).

## 2026-10-25 복원 timeout 격리 실증

- c24d026 두 독립 리뷰·기존 CI 통과 뒤 실제 inner exit124와 client TimeoutExpired 두 경계를 검증했다.
- 현재 scratch DB/backend/pg_restore0·다른 own DB 복원 생존, 소스425/dump SHA 보존·최종 수거1.883초를 확인했다.
- host 소유권/tmpfs 두 fixture 실패는 보존했다. 큰 운영 복원 시간·I/O 상한이나 운영 설치로 확대하지 않는다.
- [정확 범위와 원장](restore-rehearsal-timeout.md#실제-격리-timeout-검증). 최종 문서 CI·설치는 후속이다.

## 2026-10-25 복원 timeout 뒤 현재 scratch 정리

- 로컬 docker exec timeout이 안쪽 pg_restore를 중단하지 않던 경계를 컨테이너 deadline으로 보강했다.
- 생성 성공한 현재 scratch만 force 삭제·DB/backend 부재를 읽고, 원예외와 정리 실패를 함께 보존한다.
- 새15+기존 백업 회귀113통과, 수정 전8실패 보존. 실제 PG 종료 lab·설치·운영 수용은 미완이다.
- [상세와 남은 경계](restore-rehearsal-timeout.md). 현재 별도 운영 리허설은 변경하지 않았다.

## 2026-10-25 — PinVi 지도 공개 키의 빌드 전달

- 공개 UI 기준에서 발견한 missing_key를 source 계약으로 추적했다. pinvi-web build arg 한 개와 엄격한 raw/resolved 계약만 맞췄다. 수정 전4실패·1통과→관련11통과/Ruff, 실제 설치·rebuild·지도 검증과 목록422는 미완이다. [근거와 범위](pinvi-vworld-build.md).

## 2026-10-25 — n150 Manager 웹·API·CLI 정상 업데이트 수용

- 최신 사용자 정책인 세 경로 모두 유지를 활성 설치·workspace 문서에 명시하고 CLI 전용은 별도 이전 완료 호스트의 선택 경로로 구분했다. 과거 일지는 보존한다.
- 공식 일반 설치·별도 frontend 갱신·실제 공개 UI 12개·정적 17개 일치·이전 실패 세션 한 행 정리를 [운영 기록](reports/2026-10-25-manager-normal-update-acceptance.md)에 정산했다.
- 원 실패·fix-forward·민감 원장은 보존한다. 전체 Docker 표시·프록시 PID 결박·Map/PinVi 실제 배포로 확대하지 않는다. 문서 전용이며 사용자 지시대로 CI를 생략한다.

## 2026-10-25 — Map 가격 추이·weather 상태 적재 env 배선(Map ADR-114)

- Map API에 transport 주소·token(code-server와 같은 원천·기본값)과 `KOR_TRAVEL_MAP_TRANSPORT_PRICE_HISTORY_ENABLED`(기본
  false)를, Map code-server에 weather 주소(odroid 12201, registry 파생)와 weather `KOR_TRAVEL_WEATHER_ADMIN_TOKEN` 참조
  token을 넣었다(Map #1365·#1367). 새 비밀·리터럴 없음, auth header는 Map 기본값.
- 계약 테스트: transport 보유 집합에 Map API 추가, 가격 추이 플래그·weather token 보유 집합/보간식, 소비자 origin 하한,
  보호 참조 site. 정본: [7.3d](docker-management.md#73d-map-가격-추이-프록시와-weather-상태-적재-map-adr-114).
- pinvi-api에 지도 날씨 레이어 플래그 `PINVI_KOR_TRAVEL_MAP_WEATHER_ENABLED: ${…:-false}`(PinVi #600)를 transport
  플래그 옆에 더했다 — Map service token은 기존 배선을 그대로 쓴다. 선택 timeout 재정의 셋(`..._TIMEOUT_SECONDS:-3`,
  `..._CONNECT_TIMEOUT_SECONDS:-1`, `..._REQUEST_BUDGET_SECONDS:-5`, PinVi 기본값과 같음)도 함께 넘긴다.
- 운영 반영(설치·rebind)은 하지 않았다. 켜는 순서는 7.3d.

## 2026-10-25 — 일반 신뢰 설치의 호스트 검증

- 일반 설치도 후보 release의 모든 정본 host-local 서비스 폐포를 검증한다. 로컬 필수값·원문/환경·선택 외부 파일 재검증은 유지하며 off-host required 검사만 제외한다.
- CLI 전용 inactive guard와 일반 모드 서비스 재시작·health·복구는 보존했다. 두 독립 리뷰·정확 CI·공식 설치/운영 수용은 아직 미완이다. [규약](host-compose-scope.md).

## 2026-10-25 — 호스트별 Compose 보간 범위

- 쌍 재구축과 CLI 전용 설치에 정본 호스트 소유 서비스 폐포를 사용한다. 일반 설치/전체 검증은 유지하며 제외된 다른 호스트 필수 환경 검사는 해당 경로에서 생략한다.
- 전체 원문·환경 identity와 선택 외부 입력/보호/frozen 재검증을 보존한다. 디스크 version·비밀·운영 설정은 변경하지 않는다. [규약·한계](host-compose-scope.md).
- 실제 Compose·설치 후보 경로 집중36건과 기존231건을 검증했다. 최종 두 리뷰·정확 CI·공식 설치/배포 수용은 PR에서 정산하며 아직 운영 완료가 아니다.

## 2026-10-24 — 여섯 프로젝트 npm 보안·버전 정합

- 이 저장소의 기존 프론트엔드/공용 테스트 47개와 타입·린트·빌드 PASS. [버전·예외·검증 범위](npm-security-alignment-2026-10-24.md).
- 직접/전이 npm 의존성과 잠금 파일을 갱신하고 여섯 프로젝트의 공통 버전을 맞췄다.
- 호환성 예외·미수정 상류 권고·검증 범위는 [정합 기록](npm-security-alignment-2026-10-24.md)을 따른다.
- 소스·잠금 파일 정합과 WSL 검증을 완료했다. 최종 CI·두 독립 확인·N150 후보 UI 게이트와 머지 상태는 [PR](https://github.com/digitie/kor-travel-docker-manager/pull/549)에서 정산하며 통과 확인 전 머지하지 않는다.

## 2026-10-24 — 공용 Dagster의 진행 로그 보존

- Transport PR123을 전체 CI1165PASS/2SKIP·James/Popper 공식 독립 최종 지적0으로 먼저 머지한 뒤 후속 개선한다.
- 공용 instance의 INFO 진행을 보존하고 기존 명시 Python logger 목록을 유지한다. 기존 내용 digest 앵커를 함께 갱신한다.
- 고정 SDK와 격리 PostgreSQL에서 기존 WARNING의 실제 INFO 소실1FAIL을 재현했다. 정상/실패·재개방·확정 진척·DEBUG/미등록 로그 제외와 WARNING 대조군을 회귀로 둔다.
- 초기 digest를 17자로 기입한 실수는 기존 배선 회귀8FAIL로 검출해 정본 sha256의 앞16자로 바로잡았다. 실패 부분 실행과 최종 전체 검증을 구분한다.
- CI2943 후보는3272PASS/40SKIP·기존 원문 snapshot1FAIL이었다. 의도한 공용 로그 변경의 검토 원문 해시를 함께 갱신하고 전체 CI를 다시 확인한다.
- 기존 작업 트리를 보존하려 별도 Codex worktree를 사용한다. CodeGraph init/sync 후 YAML·SDK 테스트는 직접 확인한다. 최종 검증·두 독립 리뷰·머지 상태는 PR에 정산한다.
- 운영 변경0이며 사용자가 일괄 배포를 대기했다. 기존 InstanceRef의 설정 잔류와 적용/되돌림은 [규약](dagster-progress-logging.md)을 따른다.

## 2026-10-24 — Next.js 16.4.3 보안 의존성 갱신

- Next.js 14에서 `16.4.3`으로 정확히 고정하고 잠금 파일을 재생성했다. 사용하는 `eslint-config-next`도 `16.4.3`으로 맞췄다.
- 제거된 next lint를 ESLint 9/16 flat config로 대체했다. React Compiler 전용 규칙 4개는 기존 Hooks 규칙을 유지하며 별도 도입으로 남겼다. 홈 링크를 next/link로 전환하고, 오류/인증 복구의 전체 문서 이동은 이유를 적어 보존했다. React 18은 지원 중단 예정 경고가 있으나 이번에는 유지했다.
- WSL Linux Node 22.22.2에서 프론트엔드 기존 테스트 47건과 lint(--max-warnings=0)·type-check·build PASS. 빌드가 생성한 타입 선언과 필요한 JSX 설정을 반영했다.
- 같은 시점 `npm audit` 전체 보고: 총 12→7건, critical 1→0건. `next` 항목은 제거됐지만 다른 패키지 취약점은 남아 있다. 강제 자동 수정이나 요청 외 major 의존성 갱신은 하지 않았다.
- James(프론트/UI)·Popper(빌드/운영) 독립 사전 리뷰에서 이 저장소의 추가 P0/P1은 없었다. 실제 서비스 UI와 CI 이후 머지 게이트를 대체하지 않는다.
- 기존 작업 트리는 보존하고 Linux 격리 작업 공간의 `codex/next-16.4.3-security`에서 변경했다. CI·운영 배포·실제 서비스 UI 수용은 아직 별도이며, 이 기록을 운영 반영 완료로 세지 않는다.

## 2026-10-24 — Common44 workspace 갱신 주기 소비

- [규약·설치/롤백](daemon-workspace-refresh-adoption.md): 정식 전체 wheel과 hashlock/내용 tag를
  갱신하고 공용 daemon만 기본60/명시180을 받는다. 원240초 유예·heartbeat·센서·CLI/신호와
  Weather547의 공유 export 파일 배선은 보존한다.
- Git19파일/RECORD24행·재빌드 바이트 동일, 기존71runtime 불변, 관련41PASS/11.70초,
  실제 Compose8조건·고정 SDK 컨텍스트/종료 원복 PASS. 실패한 선행 실행은 정본 규약에 분리했다.
- 운영 변경0. 두 독립 리뷰·CI·ARM/공식 배포·브라우저 및 자원/신선도 실측은 운영 담당 gate다.

## 2026-10-23 — Weather export의 운영 Compose 전달

- 자체 개발 Compose에만 있던 export flag/파일 저장소를 Manager의 Weather API·code-server에도 전달한다.
  flag 기본 false와 공통 경로·RW named volume을 사용하고, migrate·shared daemon은 바꾸지 않는다.
- mount parent 아래에서 Weather의0700/0600/0400 권한을 유지한다. 운영 Docker data-root와 volume Mountpoint의
  NVMe 확인, 전체 source 준비·파일 pin/GC·ARM 비용·Map 소비자 수용은 활성화 전에 별도 확인한다.
- 기존 작업 checkout은 보존하고 별도 worktree에서 구현한다. 순수 Compose 계약/기존 주소 전달12개는
  `--noconftest`로 통과했고 실제 Docker Compose 정규화도 기본 false/명시 true 두 경우를 통과했다.
  이 검증은 DB나 운영 컨테이너를 사용하지 않았다. 전체 CI·두 독립 리뷰·운영 배포는 후속이다.
  정본: [Weather 승인 export 저장소](docker-management.md#73c-weather-승인-export-파일-저장소).

## 2026-10-23 — pinvi-api에 Map service token과 transport 플래그(PinVi ADR-076, Map ADR-114)

- pinvi-api env에 `PINVI_KOR_TRAVEL_MAP_SERVICE_TOKEN: ${KOR_TRAVEL_MAP_API_SERVICE_TOKEN:?...}`(Map API와 같은 변수,
  같은 필수 조건 — 새 비밀 없음, 빈 값으로 기동 안 함)와 `PINVI_KOR_TRAVEL_MAP_TRANSPORT_ENABLED:
  ${PINVI_KOR_TRAVEL_MAP_TRANSPORT_ENABLED:-true}`(기본 켜짐, 빈 값도 켜짐)를 더했다.
- C6c: 새 이름을 Map 비밀 이름 집합·candidate 정본 env(화면 잠금)·runtime 격리의 pinvi 허용 값(= Map service token)에
  넣었다. 다른 컨테이너·다른 이름에 같은 값이 있으면 여전히 거부한다. 보호 참조 자리는 compose에서 파생되므로 따로
  등록하지 않았다.
- 부수 효과(적대 리뷰 M1·M2): PinVi `KorTravelMapClient`는 service token이 있으면 public API key 대신 그 헤더만 보내고,
  admin client도 `admin_service_token`이 비면 이 값으로 폴백한다(PinVi 설계). 그래서 이번 배포부터 PinVi의 모든 Map
  호출이 service principal로 간다 — 그동안 service 라우트(`/v1/features/batch`·`/v1/features/weather/batch`)가
  401이었다면 이제 성공하고, public key 단위 계수에서는 PinVi 트래픽이 빠진다.
- `backend/tests/fixtures/pinned_runtime_own_fingerprint.json`에 새 정본 행·잠금 하나를 더했다(의도한 변경).
- web/mobile은 PinVi API `/transport/status`만 보므로 public env가 필요 없다.

## 2026-10-23 — Map Valkey 서비스 추가(Map ADR-114 2단계, ADR-59)

- `kor-travel-map-valkey`(Valkey 9.0-alpine, multi-arch index digest)를 `map` target 서비스로 더했다. host network의
  `127.0.0.1:12704`만 듣고 `requirepass`로 잠근다. `maxmemory 1gb`+`noeviction`, RDB+AOF `everysec`, `mem_limit`·
  `memswap_limit` 1536m, `init: true`, exec 형식 `valkey-cli -e` healthcheck, project 범위 named volume.
- 비밀번호는 root `.env`의 `KOR_TRAVEL_MAP_VALKEY_PASSWORD` 하나(`:?`). 최상위 앵커 `x-map-valkey-url`이
  `KOR_TRAVEL_MAP_VALKEY_URL=redis://:<pw>@127.0.0.1:12704/0`을 만들어 Map API·code-server에 넣고, 둘은 Valkey를
  `service_healthy`로 기다린다. 서버에는 stdin 설정으로 넘겨 argv·서버 environ에 남기지 않는다(n150 실측: 호스트 `ps`
  0건). URI unreserved 밖의 값은 기동에서 exit 64.
- n150은 일반 `ensure`가 거부되므로 pinned 재구축·수렴이 Map·PinVi target의 비-slot `runtime_services`(오늘은 Valkey)를
  읽기 전용 거부 판정 뒤·`in_progress` 기록 앞(수렴은 그 직전)에서 `up --no-deps --wait`로 올린다
  (`runtime_topology.derive_pinned_infrastructure`).
- 실측(n150 throwaway compose project): 정본 정의 그대로 2.8초에 healthy, NOAUTH probe는 `-e`로 rc 1, redis-py가 렌더된
  URL로 set/get, 재생성 뒤 데이터 유지, 나쁜 비밀번호는 exit 64(로그에 값 없음), 키 부재는 compose 렌더 실패.
- 적대 리뷰 1인(읽기 전용): H1(infra `up`이 전체 경로 `try` 안이라 실패 시 Map·PinVi를 멈춤 → `try`·`in_progress` 앞,
  읽기 전용 거부 판정 뒤로 이동 — 거부는 여전히 아무것도 바꾸기 전이다),
  H2(bind source 부재가 모든 C6c 변경을 막음 → named volume), L1(서버 environ의 비밀번호 → `exec` 전 `unset`) 등을 반영했다.
- 백업 대상이 아니다(원천에서 다시 받는다). `--restart`도 Valkey는 비우지 않는다.

## 2026-10-21 — Portainer 제거와 서비스 공개 링크 재점검 완료

- 소유자 요청으로 Odroid의 독립 Portainer 컨테이너를 종료·삭제했다. 복구용 데이터 볼륨은 보존했다.
- Odroid의 관측·스토리지 링크가 다른 호스트 주소를 가리키고 Weather 링크가 비어 있음을 확인했다.
- 공개 origin과 브라우저 진입 경로를 분리하고, Transport 관측 전용 관리 UI/API gateway의 공개 링크를 추가했다. 미등록 컨테이너에 제어 권한을 부여하지 않는다.
- Odroid의 cAdvisor·공용 Dagster·RustFS는 해당 호스트의 공개 주소로 보정하고 Weather 누락 링크를 채웠다. MCP는 프로토콜 진입 경로로 연결한다. 실제 도메인은 호스트의 비공개 환경설정에만 저장했다.
- PR #540을 독립 적대 리뷰 2인과 전체 CI(backend 3,230 PASS/39 SKIP, frontend 47 PASS) 후 머지했다. 관련 집중 회귀 212개와 Ruff도 통과했다.
- 두 호스트의 Manager backend를 공식 installer로 runtime 5d8db45에 설치했다. frontend 소스가 동일해 재빌드하지 않았다.
- n150 Linux Playwright에서 Odroid 실행 18개/공개 링크 9개, n150 실행 17개/링크 12개를 API·실제 DOM href·공개 HTTP 응답에 대조했다. Portainer는 기본/중지 포함 목록 모두에서 사라졌고 로그인·로그아웃·모바일·WS 루프 없음·JavaScript 예외 0건을 확인했다.
- 공개 cAdvisor의 머신 정보는 각 로컬 인스턴스와 일치했다. Odroid 공개 Dagster도 로컬과 같은 Geo·Weather·Transport 위치를 반환했다. RustFS API의 health 응답도 두 호스트별로 확인했다.
- Odroid Grafana·Prometheus는 실행 중이 아니며 해당 공개 주소가 503을 반환한다. 이 작업에서는 다시 기동하지 않았다. Dagster의 401은 인증 요구, MCP의 406은 브라우저 GET의 프로토콜 응답으로 구분했다.


## 2026-10-21 — 호스트별 실제 실행 원장과 미사용 정보 정리 완료

- 기존 CLI 전용 n150의 Manager 웹/API를 복구했다. 고정 Codex 작업트리의 기존 대량 staged 변경을 보존하고 별도 작업트리를 사용했다.
- 등록되지 않은 실행 컨테이너도 실제 Docker 목록에서 발견해 읽기 전용으로 표시한다. 제어 registry에는 추가하지 않고, 이름의 안정된 관측 키와 실제 Docker ID로 메트릭을 연결한다.
- 기본 화면은 현재 호스트의 실행·재시작·오류 항목이다. 미생성 선언·다른 호스트 HTTP 결과·중지된 옛 릴리스를 숨기며, 중지 항목은 선택해 볼 수 있다.
- 실제 이미지·health·포트를 표시하고 메모리는 Docker CLI와 같은 Linux working set을 사용한다. 탐색·상세 조회를 이벤트 루프 밖에서 수행하고, 발견 실패·데몬 단절 시 오래된 정상 지표를 무효화하며, Docker ID 변경 시 I/O 기준값을 초기화한다.
- PR #537: 전체 CI backend 3,221개 통과·39개 제외, frontend 47개 통과. 적대 리뷰 2인 지적 반영 및 재검토 완료. n150 공개 브라우저 로그인→대시보드→로그아웃과 WS 루프 없음 확인.
- 최초 운영 E2E에서 Docker SDK sparse 목록의 Name/Names 차이를 발견했다. n150은 즉시 직전 정상본으로 복구했고, PR #538에서 실제 SDK Container 모델로 회귀를 추가했다. 양쪽 실제 Docker 발견 집합 17개·19개 일치와 관련 backend 103개 통과, 독립 리뷰 2인의 추가 지적 없음을 확인했다.
- n150 기본 wheelhouse에 새 의존성이 없어 설치가 전환 전에 중단된 사례를 기록한다. 이미 준비된 완전한 root 소유 버전별 wheelhouse를 명시해 재설치했다. Odroid의 소스·frontend 빌드·release·state는 NVMe를 사용한다.
- PR #538 최종 CI backend 3,222개 통과·39개 제외, frontend 47개 통과. 두 PR 모두 독립 적대 리뷰 2인의 재검토 후 머지했다.
- 두 호스트에 runtime 02a513a를 공식 trusted installer로 설치했다. 실제 실행 컨테이너와 API Docker ID·상태·health가 Odroid 19개/n150 17개 모두 일치했고 각 행의 CPU·메모리와 최신 지표를 확인했다.
- n150 Linux Playwright로 두 공개 UI의 로그인→대시보드→중지 항목 포함/해제→모바일→로그아웃을 확인했다. 미사용 행 숨김·미등록 행 제어 비활성화·로그아웃 뒤 WS 재연결 없음·JavaScript 예외 0건을 검증했다.
- Docker CLI와 메모리 working set도 대조했다. 샘플 시차가 있는 비교에서 메모리 차이 중앙값은 Odroid 0.95%/n150 0.02%였다. 순간 CPU 값은 서로 다른 표본 시각의 부하 변동을 포함하므로 동시 표본 일치나 CPU 사용량 감소의 근거로 삼지 않는다.
- 검증 중 Odroid 공용 PostgreSQL의 실제 paused/unhealthy 전환과 이후 unpause·healthy 복귀를 관측했다. 이 작업에서는 pause/unpause를 실행하지 않았고 작업 주체는 확인되지 않았다. 복귀 후 두 호스트 전체 UI E2E를 다시 수행해 통과했다.
- T-MGR-HOST-INVENTORY를 완료 기록으로 옮겼다.

## 2026-10-20 — ADR-58 문서 잔여(T-MGR-07) 마감 + `decisions.md` ADR-41~50 분리(doc-only)

- T-MGR-01a~05(01a·01a-F·01b·01c·02·02r·03·03r·04·04r·05)가 전부 머지·설치됐음을 `docs/tasks-done.md`로 확인하고
  `docs/decisions.md`의 ADR-58 상태를 proposed → accepted로 바꿨다. 남은 계획은 T-MGR-06(transport→weather→geo 공개
  HAProxy backend 전환 PR ×3)뿐이라고 명시했다.
- "(계획 — ADR-58 proposed, 미구현)" 마커 9곳을 코드가 실제로 구현한 부분만 해제했다: `docs/architecture.md`(호스트
  프로필 — `KTDM_HOST` 자기 식별 `registry.py` 확인), `docs/bindings.md`(B-5~B-9 콜아웃 — 각 항목의 "현재 결박" 테스트
  존재 확인), `docs/platform-topology.md`(호스트 차원·공용 PG 호스트당·plane 호스트당 3곳), `docs/prod-deployment.md`
  (odroid 설치 절·§9 게이트 — NH-6 #524로 odroid Manager 설치 확인), `docs/ports.md`(호스트 규칙 헤더 + `hosts:` 절
  인라인 마커 — `config/docker-targets.yml`에 `hosts:`·`host: odroid` 실재 확인). T-MGR-06에 매달린 "(계획)"(공개 backend
  전환표·plane별 공개 host·odroid 방화벽 집합·§10 호스트 플립 런북)은 아직 미구현이라 그대로 뒀다. `docs/journal.md`의
  과거 날짜 기록은 역사라 건드리지 않았다(B-4 범위 규칙).
- `docs/decisions.md`(247,393 B, 에이전트 read 한도 256 KB 근접)에서 ADR-41~50(49는 결번, 파일 순서상 ADR-50이 ADR-48
  앞에 있는 순서 그대로)을 `docs/decisions-archive-02.md`로 byte 그대로 옮겼다. 분리 전후 `## ADR-` 제목 집합이
  일치함을 diff로 확인했고, 인덱스 표에 9행을 추가했다. `decisions.md`는 187,452 B로 줄었다.
- 남은 것: 사용자 로컬 Claude 메모리 `odroid-standing-services`·`n150-standing-services` 갱신(저장소 파일이 아니라
  운영자 쪽이라 이 PR 범위 밖) — `docs/tasks.md`에 잔여 한 줄로 남겼다.
- 이 변경은 문서만 수정했다. 코드·compose·registry·n150/odroid 컨테이너는 건드리지 않았다.

## 2026-10-17 — T-MGR-03r n150 공용 PG 재생성 완료

- global lock 아래 root compose `up -d --no-deps kor-travel-shared-postgres`로 n150 공용 PG를 재생성했다(사전 `--dry-run`으로 대상이 PG 단독임을 확인). 약 30 s 안에 healthy로 복귀했고 `oom_score_adj`는 0→-800으로 바뀌었다.
- 수용 기준 13개 설정(shared_buffers·work_mem·maintenance_work_mem·effective_cache_size·random_page_cost·max_wal_size·max_parallel_workers·max_parallel_workers_per_gather·effective_io_concurrency·checkpoint_timeout·wal_compression·autovacuum_max_workers)은 compose 기본값과 동일했다 — `.env` override가 없고 `postgresql.auto.conf`도 빈 상태라 값 자체는 재생성 전후로 바뀌지 않았다.
- map/pinvi/concierge `/health` 200, preflight PASS, 재생성 전 활성 Dagster run 0건을 확인했다. T-MGR-03r을 `docs/tasks-done.md`로 옮겼다.

## 2026-10-19 — Manager CLI 전용 설치 경로

- 웹·API 이전 호스트의 정식 CLI 갱신에 --cli-only를 추가했다. 기존 중지 상태 확인 후 서비스 파일·enable/start를 건너뛰며 기존 소스/환경 검증과 정본 전환·CLI 검증을 유지한다. 기본 설치 경로는 유지한다.
- 설치기 집중56통과10.91초, Ruff/bash 문법 통과. inactive/active/transitional/PID 잔존 및 CLI 성공·실패 반례를 포함한다. 이는 격리 shell 검사이며 실제 root 설치·공개 UI는 미실행이다.
- n150 서비스 종료·설치는 사용자 승인 후 root 실행 담당이며 이 변경에서 원격 mutation은 하지 않았다.

- PR532443405b와 통합 후 설치기/plane/pinned 재구축294통과38.28초. CLI 복구는 새 검토 설치기를 보존해 이전 archive SHA를 지정하며 옛 설치기를 실행하지 않는다.

## 2026-10-19 — pinned 재구축의 기존 daemon 중지 상태 보존

- pinned 재구축의 공용 plane 수렴은 기존 중지된 daemon을 시작하거나 재생성하지 않는다. webserver 정합성과 필요한 RepositoryLocation 로딩 검사는 유지한다.
- 실행 중·재시작 중·미설치 daemon은 기존 경로다. 명시적 dagster-plane converge의 시작/복구 동작은 바뀌지 않는다. 의도적 중지와 비정상 종료를 구별하지 않으며 중지된 daemon의 이미지·설정 갱신은 명시적 수렴까지 미룬다.
- readiness에서 daemon 중지를 재확인한다. 기존 host mutation lock 밖의 직접 Docker 변경을 영구 차단하지 않는다.
- 수정 전 OFF 회귀 2실패·ON 2통과, 수정 후 plane/pinned rebuild 집중 238통과(26.83초, 미설치·재시작 중 반례 포함), Ruff 통과. 첫 구현의 NameError 실패는 수정 후 재검증했다.
- 운영 설치·공개 UI는 미실행이다. daemon OFF 동안 자동 스케줄·자동 복구를 보장하지 않는다. 기존 Map/PinVi runtime 재시작·DB 보존 범위는 바뀌지 않는다.

## 2026-10-19 — pinned rebuild의 원격 Geo readiness 보강

- n150에 Geo를 복구하지 않고 재구축할 수 있도록 외부 prerequisite를 실제 frozen Compose 배치와 맞춘다. RustFS·Concierge는 기존 로컬 canonical readiness를 유지하고, Geo는 active Map API·Map UI BFF·Dagster code server·PinVi API의 frozen origin을 각 consumer target의 R2 origin과 대조한다. readiness는 Manager host의 R2 origin에서 확인하며 retired `legacy-dagster` webserver·daemon은 검사 대상에서 제외한다.
- redirect·환경 proxy·압축 응답을 거부하고 전체 HTTP 요청을 4초, raw JSON 본문을 4 KiB로 제한한다. 실패는 source materialization 전에 `external_prerequisites` 단계에서 거부한다. 두 번째 독립 리뷰의 legacy profile 및 압축 본문 지적을 반영했으며, 재검증·n150 CLI 반영 및 Map/PinVi 공식 rebuild/UI E2E는 진행 중이다.
- 이번 변경은 소스 worktree와 문서만 수정했다. n150/odroid 컨테이너, DB, pins, 배포 원장, Manager 서비스 상태는 건드리지 않았다.

## 2026-10-19 — Weather API 점검 PR488 최신 main 정합

main397a91의 기능을 보존하며 기존 PR488을 통합했다. Weather API의 Common HTTP
점검과 listen/probe 포트 유도를 유지하고, 승인된 점검 간격90초와 운영 Python 격리
모드(-I)를 반영했다. timeout12초/retries4이며 명목 실패 창은360초다.
전체 Compose 모델에서 Weather API command·healthcheck 외 차이는 없다.
code-server의 기존 점검은 이 PR에서 바꾸지 않으며 PR486에서 별도로 다룬다.

기존 테스트 환경이 옛 editable source를 읽어 setup12오류가 났고, 새 전용 환경에서
실제 후보 소스를 확인했다. 그 뒤 구30초·비격리 argv 단언2실패/10통과를 현재 계약으로
갱신했다. 현재 통합 집중 회귀419 PASS(164.59초), CI 버전 Ruff0.16.4 PASS를
확인했다. 과거 환경 오류와 검증 결과는 합산하지 않는다. 현재 운영 API는
Common HTTP/격리모드/90초/12초/4회이며 이 소스 통합만으로 재배포했다고 주장하지 않는다.

37a9de6 전체 CI는3178통과·39제외·1실패였다. 실패는 Weather API의 옛12회 점검을
가정한 재구축 대기 예산 단언(1155초)이다. 현재4회 계약에서 가장 긴 code-server
기동 창에 따른1115초로 단언을 수정했고 해당 모듈26건 통과(4.22초)를 확인했다.
제품 로직은 바꾸지 않았으며 새 HEAD 전체 CI는 별도로 확인한다.


## 2026-10-18 — PR531 최신 main525 통합과 공개 UI 수용

- main3549b14를 병합했고 충돌은 journal/tasks 양쪽 기록을 보존해 해결했다. 배포 후보 e02의 frontend 전체 tree와 최신 코드의 일치를 확인한다.
- Odroid의 정식 설치와 frontend 전환을 완료했다. 배포 보조 도구의 symlink 부모 fsync 실패는 이미 적용된 환경 파일을 확인하고 실제 release 디렉터리를 동기화한 뒤 남은 전환만 수행했다. 설치를 반복하거나 강제 종료하지 않았다.
- 첫 공개 UI는 43통과·4실패·1제외였다. 컨테이너 목록의 15초 초과가 있었고, 별도 실측 3회는 모두 200/2.24~2.37초였다. 같은 기준의 새 실행은 47통과·사용자 지정 SameSite 1제외로 완료했다. 최초 지연 원인은 확정하지 않았다.
- 로그인·대시보드·로그아웃과 WS 재연결 억제를 확인했다. 두 번째 실행의 페이지 오류·HTTP5xx·네트워크 실패·미승인 쓰기는 0이다. 실패 이력은 보존하며 48개 모두 통과했다고 하지 않는다.
- 최신 통합 delta의 독립 리뷰와 CI는 별도다. 수집 CPU/RSS 개선율이나 자동 daemon 실행은 이번 결과가 아니다.


## 과거 기록 아카이브

파일이 820,205 B(에이전트 read 한도 256 KB의 3배)가 되어 2026-10-16에 옛 항목을 아래 파일들로 옮겼다(T-MGR-07). 본문은 byte 그대로, 원래 파일 순서 그대로다 — 이 파일 끝 다음이 가장 번호가 큰 아카이브의 첫 항목이고, 번호가 작을수록 오래된 구간이다. 과거 검색은 `rg <패턴> docs/journal*.md`.

**다음 분리 규칙.** 이 파일이 200 KB를 넘으면 파일 끝(가장 오래된 쪽)부터 연속 구간을 ≤ 200 KB로 묶어 다음 번호 `journal-archive-NN.md`로 같은 방식(byte 그대로, 아래 표 맨 위에 행 추가, 분리 전후 항목 제목 multiset 대조)으로 옮긴다. 기존 아카이브 파일은 다시 채우지 않는다.

| 파일 | 항목 제목 날짜(최소 ~ 최대) | 항목 수 | 크기 |
|---|---|---|---|
| [`journal-archive-04.md`](journal-archive-04.md) | 2026-08-28 ~ 2026-09-02 | 57 | 107,062 B |
| [`journal-archive-03.md`](journal-archive-03.md) | 2026-08-05 ~ 2026-08-28 | 127 | 198,530 B |
| [`journal-archive-02.md`](journal-archive-02.md) | 2026-06-15 ~ 2026-08-05 | 93 | 199,193 B |
| [`journal-archive-01.md`](journal-archive-01.md) | 2026-06-10 ~ 2026-10-04(파일 끝에 늦게 덧붙인 항목 몇 건 때문에 최대가 크다) | 55 | 199,413 B |

---

## 2026-10-18 — PR531 최신 main513 문서 정합

- main0f0b4f1을 일반 병합했고 충돌은 journal/tasks 두 문서뿐이다. 양쪽 이력을 유지하며 최신 Common/vendor/CLI/주소환경 전달은 main 그대로다.
- 기존79d7 로그아웃 제품·회귀와 frontend 전체 tree는 byte동일하며 RC e02 frontend 입력과도 같다. RC20b/e02 및 기존 build helper는 수정하지 않는다.
- 별도 소유 frontend mirror/sterile env에서 실제44PASS/11files(6.44초)와 type-check PASS, diff 검사를 확인했다. 원 config는 바꾸지 않고 mirror alias만 절대경로로 지정했다.
- 새 merge delta의 독립검토·CI와 정식 frontend 전환/live UI는 별도다. 기존46/48과 Cookie 외부예외는 성공으로 바꾸지 않는다.

## 2026-10-18 — PR525 최신 main522 정합

- PR513·514·521·522가 머지된 main12d4d81을 일반 병합했고 journal/tasks의 양쪽기록을 보존한다.
- metrics 제품·focusedtest·합성benchmark 원문은 기존3554 독립리뷰본 및 RC20b와 byte동일하다. 다른PR 기능은 main그대로이며 원worktree/RC20b/e02/helper·운영은 변경하지 않는다.
- 별도 mirror/sterile env의 실제AST집중39PASS0.45초/Ruff/diff를 확인했고 benchmark는 재실행하지 않았다. RC20b 대비 backend/src·frontend/src·config·docker·scripts·deploy·.env.example·Compose 파일차이0이다.
- 과거 UI실패·합성성능의 한계를 유지하고 sourcemerge를 운영CPU/RSS·실수집 수용으로 바꾸지 않는다. 이미설치된 같은제품 재설치와 신규collector 최적화는 하지 않는다.

## 2026-10-18 — PR522 최신 main521 정합

- PR513·514·521이 머지된 main3862623과 일반 병합했고 journal/tasks 양쪽 이력을 보존한다.
- database.py와 집중회귀는 기존8bd95·7c390·RC20b 원문과 byte동일이다. 최신 main Common/CLI/queue/NVMe임시경로·Weather환경은 보존한다. 원worktree/RC20b/e02/helper·운영은 변경하지 않는다.
- 별도 mirror/sterile env에서 AST경로·실제SQLAlchemy URL/dialect인자25PASS0.21초/Ruff/diff를 확인했다. DB모듈/engine/실DB 실행0이다.
- 기존 source 채택과 native DB 경로 설정·WAL/SHM 이전 증거를 구분한다. 새 통합delta 독립검토·CI는 별도이며 동일제품을 다시 설치하지 않는다.

## 2026-10-18 — PR521 최신 main514 정합

- PR513·514가 머지된 main3015c31을 일반 병합한다. 충돌은 journal/tasks 두 문서뿐이며 양쪽 기록을 보존한다.
- NVMe 임시경로 제품은 기존 리뷰본·RC20b와 byte동일하고 최신 Common wholewheel/두CLI/hosttag930a·큐2/30·Weather주소환경은 main 그대로다. 원worktree/RC20b/e02/helper 및 운영은 변경하지 않는다.
- 별도 mirror에서16회귀를umask022/077 각각 통과했고 원격리fixture의 관련17PASS1.93초/Ruff/diff를 확인했다. 최초 no-conftest 준비의 own_pinned_pair 누락1ERROR 원문은 보존했다.
- 소스 통합검증과 기존 native 채택을 구분하며 새 delta의 독립2리뷰·CI는 별도 정산한다. 이미 적용된 동일제품을 다시 설치하지 않는다.

## 2026-10-18 — PR514 최신 main513 정합

- 최신 main0f0b4f1을 일반 병합하며 PR 고유 제품과 기존 양쪽 기록을 보존한다. 운영 RC20b/e02 후보와 원 worktree는 수정하지 않는다.
- Common ff849ea wholewheel·공식 daemon/webserver CLI·host 입력 tag930a44266e814ab6·Weather 주소 환경 전달을 보존한다. queue/NVMe/DB/metrics 다른 PR 기능을 이 브랜치에 새로 합치지 않는다.
- 별도 mirror/sterile env 관련5모듈70PASS·실제Compose렌더11건제외/Ruff/diff PASS, 전체모델은 큐 두scalar·digest7소비자만 차이다. 최신main host5입력/vendor/공식CLI는 byte동일이다.
- 새 integration head 독립2리뷰·CI는 별도이며 이 병합을 운영 재설치·daemon 시작·성능 수용으로 바꾸지 않는다.

## 2026-10-17 — PR525 최신 main 통합 준비

- 최신 main20b의 포트·관측 파생과 완료 원장을 ordinary merge하고 기존 기능 변경은 보존한다.
- 양쪽 journal 기록을 유지했으며 이번 작업으로 운영 변경·daemon 재시작·PR 머지를 하지 않는다. 통합 delta 독립리뷰와 CI 및 공개 UI 수용은 별도다.


## 2026-10-17 — 메트릭 관측 cycle snapshot과 이미지 조회 절감(PR525)

- 호출 내 기본값 재사용, cycle의 기존 spec 전달, inspect 이미지 정보가 완전한 경우의 추가 조회 생략을 작은 커밋으로 분리했다.
- 장기 캐시·Docker 상태 캐시·DTO·주기·저장 변경 없이 실제 함수 AST 회귀39PASS/backend Ruff PASS와 6경로 old/new 출력 동등성을 확인했다.
- 합성64행×100cycle에서 resolve12900→100/CPU 정지0.119434→0.038725s·실행2.718004→2.526916s. 운영 개선율이 아니며 일부 tracemalloc peak는 증가했다.
- 앱 초기화·Docker·DB·SDK·운영 접근 없이 검사했다. 전체 pytest/frontend/운영 성능은 미실행이며 독립2리뷰·CI는 별도다. [측정 범위](metrics-observation-budget.md).

## 2026-10-17 — 메트릭 관측 기본값 중복 평가 절감 설계

- 최신 main의 별도 feature worktree에서 기본값 2회 평가를 확인했다.
- 한 호출의 local template만 재사용하며 cycle·장기 캐시를 추가하지 않는다.
- 순수 회귀·합성 측정 전 설계 초안이며 운영 CPU 인과·전체 회귀는 미확인이다.

## 2026-10-17 — PR522 최신 main 통합 준비

- 최신 main20b의 포트·관측 파생과 완료 원장을 ordinary merge하고 기존 기능 변경은 보존한다.
- 양쪽 journal 기록을 유지했으며 이번 작업으로 운영 변경·daemon 재시작·PR 머지를 하지 않는다. 통합 delta 독립리뷰와 CI 및 공개 UI 수용은 별도다.


## 2026-10-17 — PR522 SQLite URL 파일명 보존 수정

- 독립 P2에서 문자열 URL이 '?' 파일명을 query로 해석하는 경계를 확인했다.
  자체 dialect 인자 대역은 '%25' decode까지 포함해3FAIL5PASS를 재현했다.
- 선택함수/default산술을 유지하고 공식 URL.create(database=DB_PATH)만 적용했다.
  실제 SQLAlchemy dialect 인자 회귀 포함25PASS/backend Ruff/diff PASS다.
- 기존 engine 설정/timeout/WAL event/schema는 그대로이며 실제 engine/DB연결0이다.
  원739be4e와17회귀의 검증범위 한계를 보존한다.


## 2026-10-17 — 명시 SQLite 파일 경로 구현(PR522)

- KTDM_DATABASE_PATH 프로세스 환경이 없으면 기존 기본 계산을 그대로 유지한다.
  명시 절대파일경로만 사용하며 empty/relative/NUL·끝directory형식은 값 노출 없이 거절한다.
- schema/API/권한/기동checker·로그제품 변경0. .env는 초기 DB import 뒤 읽힐 수 있으므로
  systemd 단일 Environment와 CLI의 동일 프로세스 환경을 문서화했다.
- 실제 제품 AST/engine 대역 격리17PASS(0.03초), backend Ruff/diff PASS,
  원 main 경로조건2RED→새함수2GREEN. 전체 suite·실제 DB·설치·운영 실행0이다.
- [NVMe DB 가이드](nvme-database-path.md)에 경로/symlink/mount 및 WAL/SHM 보존을 별도 구분했다.


## 2026-10-17 — NVMe SQLite 경로 설계

- main520(4f708e4) 별도 feature에서 환경변수로 DB 파일 절대 경로를 명시하는 최소안을 설계했다.
- 미설정 기본 산술·schema·API·권한은 유지하고 empty/relative는 실패하도록 한다.
- .env 로드 시점과 실제 프로세스 환경을 구분한다. DB/운영 실행0,521소스변경0이다.


## 2026-10-17 — PR521 최신 main 통합 준비

- 최신 main20b의 포트·관측 파생과 완료 원장을 ordinary merge하고 기존 기능 변경은 보존한다.
- 양쪽 journal 기록을 유지했으며 이번 작업으로 운영 변경·daemon 재시작·PR 머지를 하지 않는다. 통합 delta 독립리뷰와 CI 및 공개 UI 수용은 별도다.


## 2026-10-17 — PR521 fallback label 경로 이탈 수정

- 독립 리뷰가 b631e5a의 절대/상대 label로 mkstemp가 state 밖 파일을 만들 수 있음을 재현했다.
- 현재 private helper 내부 caller0/실제 env_file memfd-only는 영향 없지만 state 한정 계약을
  지키도록 디스크 fallback prefix만 고정했다. memfd label과 나머지 제품 동작은 그대로다.
- 실제 자기 scratch 경로 회귀2FAIL→전체격리16PASS/backend Ruff 확인. 원 실패 및 원문 보존,
  전체 suite·운영/NVMe 검증 미실시는 유지한다.


## 2026-10-17 — NVMe 빌드 임시 경로 구현(PR521)

- 기존 frozen state root 아래0700 임시 디렉터리와0600/unlinked fallback 파일을 사용한다.
  Map buildx 두 호출에 같은 TMPDIR를 전달하며 기존 Docker/XDG 환경과 argv를 보존한다.
- 실제 env_file의 memfd-only 경로·source cache·DB 기본값·기동 조건은 변경하지 않는다.
- 신규 격리14회귀/backend Ruff 통과, parent 실제 함수2RED→새 함수2GREEN을 확인했다.
  기존 단일test 직접 실행의 registry 경로 오류/fixture 부재와 초기 mock6실패는 별도 이력으로 남겼다.
- 전체 suite·실제 NVMe 배포·Docker 빌드·eMMC 쓰기 측정은 미실시다.
  [검증 방법과 운영 경계](nvme-build-staging.md)에 입력/cleanup/설치 주의점을 기록했다.


## 2026-10-17 — NVMe 빌드 임시 경로 설계

- 최신 main c1c7674의 별도 feature worktree에서 설계 초안을 작성했다.
- 기존 state 경로 계약을 재사용하고 memfd fallback 및 Map buildx TMPDIR만 소유한다.
- source cache/DB 기본값/서비스 기동 조건/다른 작업 트리는 변경하지 않는다.
- 실제 운영·Docker·DB 접근 없이 로컬 회귀로 검증하며 운영 적용은 별도다.


## 2026-10-17 — PR514 최신 main 통합 준비

- 최신 main을 보존한 PR513을 먼저 ordinary merge하여 의존 기능과 queue 두 scalar를 함께 유지한다.
- 양쪽 journal 기록을 유지했으며 이번 작업으로 운영 변경·daemon 재시작·PR 머지를 하지 않는다. 통합 delta 독립리뷰와 CI 및 공개 UI 수용은 별도다.


## 2026-10-17 — PR514에 최종 PR513과 main #517 통합

- clean24e3 위에서 최종513 f72e49를 ordinary merge했다. journal/tasks 충돌만 양쪽 이력을 보존해 해결하며 제품은 별도 whole-model로 확인한다.
- 514의 source cap2/dequeue30·instance rawSHA/digest7소비자와 513 Common92d wholewheel/73c 빌드5입력·기존512 기능을 함께 보존한다.
- 최신 main #517의 cAdvisor15초/env 기본·14제외·단일flags를 유지한다. 운영 Odroid tuning/raw463c는 이 source 작업에서 읽거나 수정하지 않는다.
- PR514 base는 main/draft를 유지하고 PR513 선행을 명시한다. 513보다 먼저 merge하지 않으며 CI/독립 integration delta 리뷰는 별도다.



## 2026-10-17 — PR514 instance snapshot 회귀 정산

- 최초6f419f7 CI1FAIL/3049PASS/39SKIP의 유일 원인은 NH-4 당시 원문
  SHA7925… snapshot이었다. 승인 범위 두scalar의 변경 뒤 새 SHA3441…로
  기대값·검사명/설명을 정정하고 전체bytes 검증은 유지했다.
- 제품 config·Compose는 불변, 관련59PASS/13.04초와 Ruff·diff검사 PASS.
  원CI실패는 보존하고 새전체CI는 별도추적한다. 실제 SDK/DB/Docker/운영0.



## 2026-10-17 — 공용 Dagster dispatch 한도·큐 확인 주기 초안(PR514)

- 최신 기준 main `872c326`에서 별도 worktree를 만들어 설계 초안 후
  `max_concurrent_runs: 2`·`dequeue_interval_seconds: 30`만 구현했다.
  location·run group 상한과 업무/monitor/health 설정은 그대로다.
- 원본 파일 bytes SHA256 앞16자 anchor를 재계산했다. 모델 대조에서
  instance 두scalar/Compose7소비자 digest만 달라짐을 확인했다.
- 정책 변경 전 실패 보존 → 관련130PASS(44.71초), Ruff·diff검사 통과.
  전체 suite는 재실행하지 않았고 실제 SDK/DB/Docker·운영 실행은 없다.
- PR513의 Common 소비자 변경과 분리했다. 운영 원본은 source와 다를
  수 있으므로 두 값만 적용한 뒤 실제 digest를 계산해야 한다. 독립2리뷰,
  CI, 운영 CPU·대기 영향은 후속이며 성능 개선을 확정하지 않았다.



## 2026-10-18 — PR513 최종 소비 리뷰·제품 CI 보존

- bd8 전체 소비 리뷰와 c654 설명 정정 closure의 B/C 원문4개를 byte/SHA 그대로 보존했다. 두 Manager 독립 판정은 열린 P0–P3=0이며 Common 작성자 역할과 Manager 소비 판정의 경계를 명시한다.
- exact bd8 backend/frontend CI2SUCCESS를 별도 JSON으로 보존했다. 작성자·독립·CI 수를 합산하지 않으며 기존 준비 실패와 전체검사14setupERROR 이력을 유지한다.
- [정산 원문](reviews/2026-10-18-common-union-consumer-closure/README.md). 이번 변경은 문서뿐이며 새 CI·이미지·운영/UI·성능 검증은 하지 않는다. daemon OFF/RC 개별 기능 보존 정책은 유지한다.

## 2026-10-18 — PR513 cAdvisor 설명 시점 정산

- 독립 검토에서 찾은 주석/가이드의 30초·env 제거 표현을 source 기본15초/env와 과거 운영 관측30초로 구분했다. 기존 #515 이력은 유지한다.
- Compose 값·환경변수 예시값·Common wheel·host5입력·3image refs는 변경하지 않았다. 문서/diff 및 전체 YAML 의미 동일성만 확인하며 새 운영·이미지·UI 검증으로 합산하지 않는다.

## 2026-10-18 — Weather 주소 갱신 env 전달 보강

- root가 확인한 운영키값을 복사하지 않고 Weather main10b59dc3 settings/default만 읽어 API/code-server 두활성service에 주소5env를 연결했다. 두key는빈값/자동true/batch50/timeout5 기본값이다.
- .env.example·관련정적보간/전달대상6회귀를 추가했다. 원Compose5FAIL1PASS→관련5모듈53PASS4.47초/Ruff/diff를 확인했다. 실제DockerCompose렌더/운영provider·서비스재기동은 하지 않았다.
- 광범위순수파생검사는126PASS/53deselect/14setupERROR(차단한conftest의own_pinned_pair미로딩)로전체PASS가아니다. 초기env편집준비assert/StopIteration은쓰기전중단후정정했고모두원문보존한다.
- legacy webserver/daemon 및 다른service에는전달하지 않으며, hostwheel/5image입력/tag930a44266e814ab6도 변경하지 않았다. 이 추가scope도 PR513 전체통합소비리뷰에서 함께 검토한다.

## 2026-10-18 — PR513 Common38·41 wholewheel 채택

- 최종 ff849ea 정식 wholewheel63,151B/SHA1abf0547…를 vendor에 넣고 package17/RECORD22행·독립재빌드 byte동일·두CLI/plugin을 확인했다. 기존92d daemon 복구 계약을 보존했다.
- 기존71개 runtime version/hash를 유지해 Common hash1개만 바꾸고 공용webserver의 실행 이름만 공식 kor-travel-dagster-webserver로 전환한다. 원 guard·인자/Env/HC는 불변이다.
- pure관련4모듈47PASS3.89초/Ruff/diff PASS. 기존 loopback시험의 실행파일 탐색1FAIL/46PASS는 공식 alias 인식test-only정정 후 통과했고 기준은 유지했다. Compose전체차이는3image refs+실행파일1개, requirements의Commonhash 역치환시전체bytes동일이다.
- 기존5입력 content tag930a44266e814ab6로 host3개 image ref를 함께 정렬한다. 전체운영RC 통교체·daemon시작·이미지build/배포는 하지 않는다. sourcefocused/CI·독립소비리뷰와 실제root수용을 분리한다.

## 2026-10-18 — PR513 최신 main의 주소 CLI 정합 보존

- clean PR513 worktree에서 최신 main42d884f(#530 포함)을 ordinary merge했다. 충돌은 journal/tasks 두 문서뿐이며 양쪽 이력을 보존했다.
- 기존 Common92d wholewheel/host5빌드입력/73c image tag와 daemon CLI, main의 targets addr projection을 보존한다. 운영 RC는 수정하지 않는다.
- guard 추출기는 새 공식 webserver alias만 정확히 인식하도록 준비했다(원1FAIL/8PASS→9PASS). 비슷한 prefix/suffix는 계속 거절한다. 실제 command/이미지 입력은 바꾸지 않았다.
- 최종 Common38+41 합집합 wheel은 root 제공 후 별도 소비한다. 현 wheel에는 새 webserver alias가 없으므로 command만 먼저 교체하지 않는다. 운영/daemon/build/배포는 이번 작업에서 실행하지 않는다.

## 2026-10-17 — PR531 빠른 명령 중복 로그아웃 P2 수정

- 독립 C의 M531-C-P2-01을 수용했다. 원8ff8에서 버튼 뒤 Ctrl+K 빠른 명령으로 두 번째
  POST가 생기고 첫503/auth-true 정산이 남은 요청 중 관측을 여는 실제 반례를 재현했다.
  C의 원문과 본인7PASS/1FAIL·읽기1→3/소켓2/POST2 로그는 보존한다.
- 두 UI 진입점을 같은 동기 useRef guard로 묶었다. React pending 재렌더 전에도 중복을
  막고 POST 이후 인증 재확인까지의 처리가 끝난 finally에서만 다음 시도를 허용한다.
  재확인 오류 뒤 읽기 차단·명시 재시도와 새 로그인 회복의 기존 정책은 유지한다.
- 고정 회귀2개는 원본7PASS/2FAIL→수정9PASS이며 버튼→명령·같은프레임2회·auth대기·
  실패후의도재시도를 검증했다. frontend전체44PASS/11files,type/lint/build/backendRuff PASS.
  backend 전체pytest·실제 UI/SDK/DB/서비스 조작은0이다.
- 기존8ff8 native 후보 빌드만으로 새 source를 적용했다고 하지 않는다. 두 independent
  closure·exactCI·root 새 frontend 빌드/정식 n150 UI는 후속이며 Cookie/harness 변경0이다.

## 2026-10-17 — PR531 재로그인 관측 차단 잔존 P2 수정

- 독립 리뷰 M531-D-P2-01: logout200→auth 재확인 장애→후속 미인증→새 로그인 뒤
  차단 표식이 남아 관측이 꺼지는 반례를 수용했다. 원 c228077·최초 검증·리뷰와 실패는 보존한다.
- 실제 QueryClient/로그인 폼에서 새1FAIL4PASS를 확인한 뒤, onLogin이 auth-me를
  오류 전파 방식으로 재조회하여 authenticated=true일 때만 표식을 해제하도록 최소 수정했다.
  재조회503·미인증 응답은 해제하지 않는 음성도 포함했다.
- 제품529092a, 집중7PASS/frontend전체42PASS·type/lint/build PASS. backend와 쿠키·
  하니스·운영 변경0이며 독립 closure·새CI·root 정식n150 live UI는 후속이다.


## 2026-10-17 — PR531 로그아웃 관측 중단 구현·로컬 검증

- 제품 a300ad4는 DashboardClient의 pending부터 보호 읽기/상태·로그 WS를 끄고,
  4개 읽기 query의 실제 fetch AbortSignal 취소를 POST보다 먼저 완료한다.
  auth 재조회 후 정상 세션은 복구하고 재조회 오류에는 읽기를 막고 재시도를 허용한다.
- 실제 QueryClientProvider·제어 Promise 회귀에서 원본3FAIL→집중4PASS,
  frontend 전체39PASS·type/lint/build·backend Ruff/diff 검사 PASS.
  backend 전체 pytest·SDK/DB/Docker/원격/실제 UI 실행은 하지 않았다.
- 초기 합성 disk 응답의 summary 누락, 토스트의 실제 부가 문구와 test exact 옵션
  차이는 테스트만 정정했고 원 로그는 보존했다. 제품 판정 기준을 완화하지 않았다.
- 기존 root r9 46/48과 Strict 실패는 그대로다. 독립2리뷰·CI·root 설치/새 공개 UI는
  후속이며 525 backend 변경이나 하니스 변경을 이 PR에 섞지 않았다.


## 2026-10-17 — 로그아웃 폴링 재진입 수정 준비

- 최신 main e84f3ce의 별도 feature worktree에서 onSettled의 WS false→auth 재조회
  사이 containers 폴링 재활성화 경로를 확인했다. 실제 callback/options 제어 Promise
  모형 9조건으로 재현했으며 운영·브라우저·private 접근은 없다.
- logout pending부터 보호 읽기/WS를 잠시 끄고 요청 취소 완료 뒤 POST를 보내는 최소안을
  구현한다. 성공/실패 세션 회복 회귀, 독립2리뷰와 root 공개 UI는 후속이다.
- 기존 r9 46/48 결과와 Cookie Strict 실패를 보존하고 하니스401 예외는 늘리지 않는다.


## 2026-10-17 — PR513 최신 main 통합 준비

- main20b의 Prometheus 호스트별 파생·포트 정합과 완료 원장을 보존하여 ordinary merge했다. 양쪽 journal 이력을 유지한다.
- Common92d wholewheel·명시 이미지 입력5개·기존 daemon wrapper는 그대로다. 이번 작업은 source 통합이며 운영 적용·daemon 재시작·PR 머지는 하지 않는다.
- 최신 main 대비 독립 delta 리뷰와 CI, Manager 공개 UI 수용은 후속이다.

## 2026-10-17 — PR513의 최신 main #517 통합

- Common92d 정식 wheel과 기존 daemon pooled CLI 소비를 보존한 채 main `84e643a`를 merge했다. rebase/reset은 하지 않았다.
- 실제 충돌은 cAdvisor 회귀의 기본 off 집합 앞 주석 한 곳이었다. 해당 회귀 함수를 최신 main으로 정렬해 `CADVISOR_HOUSEKEEPING_INTERVAL` 기본15초·단일 flag·제외14집합을 유지했다.
- Compose는 자동 병합됐어도 별도로 전체 모델을 확인한다. host 빌드5입력과 content tag `73c524b1424d4aa6`는 이전 fcc2와 byte exact이며 기존 양쪽 작업 이력은 보존했다.
- 운영/설정 배포는 이 merge 작업의 범위가 아니다. focused 순수 회귀·Ruff 및 독립 delta 리뷰/CI를 별도로 정산한다.


새 항목은 아래 "과거 기록 아카이브" 블록 **다음, 첫 항목 위**에 더한다(최신이 위).

## 2026-10-17 — PR530 targets validate JSON에 선언 주소만 투영

- 제품은 CLI 성공 JSON에 검증된 registry hosts의 addr만 더하는2줄이다. 기존 status/host/targets·텍스트 OK·실패 출력은 보존하며 registry/target 선언·호스트 검증·API/프런트엔드는 바꾸지 않았다.
- 원래코드에서 새 회귀4FAIL1PASS를 확인한 뒤5PASS, registry/CLI 관련105PASS155deselect를 확인했다. 접속·주소조회·실제 subprocess를 거절하는 소유 wrapper에서 수행했다.
- backend Ruff·frontend type-check/build PASS. frontend는 package/lock가 같은 기존 readonly dependencies를 재사용했고 symlink는 검사 뒤 제거했다. 전체 backend suite·Docker·DB·운영 검증은 로컬에서 실행하지 않았다.
- 새 v2 JSON은 addr만 whitelist하며 옛 v1 hosts는 빈 mapping이다. 문서의 오래된 ok/local/errors 초안을 현재 status/host/targets와 맞췄다. 독립2리뷰·CI·머지/설치와 실제 Transport 검증은 별도다.


## 2026-10-17 — targets validate 주소 효과 JSON의 최소 확장 초안

- 최신 main e84f3ce에서 별도 feature worktree를 만들고 기존 feature/WIP를 보존했다.
- registry hosts 선언을 재구현하지 않고 성공 JSON에 addr만 whitelist 투영하는 범위다. 기존 status/host/targets 및 실패/텍스트 동작은 유지한다.
- 운영·Docker·DB·SDK·원격 주소 조회는 하지 않는다. 실제 registry 변경 효과·출력 범위/호환 회귀 및 독립 리뷰는 구현 뒤 진행한다.


## 2026-10-17 — T-MGR-02r 실측: n150 plane의 location 상한은 바꾸지 않는다

- 읽기 전용: n150 공용 webserver GraphQL(`127.0.0.1:11002`) `runsOrError`로 14일 19,845 run(SUCCESS 19,158·FAILURE 686·CANCELED 1).
  location은 `dagster/code_location` tag, duration = end − start, queue 대기 = start − creation, 동시 실행은 구간 sweep(시간 비율).
- n150 workspace는 map·pinvi·concierge만 LOADED. geo·weather·transport의 n150 마지막 run은 10-15T02:15Z·10-14T21:05Z·10-14T21:10Z.
- 남은 세 location: pinvi p95 24 s·최대 동시 4(상한 10), concierge p95 20 s·최대 2(상한 2, 의도된 상한), map 9 run·최대 1(상한 10).
  합산 최대 동시 4, 대기 p95 26.7 s·p99 81 s → 전역 12도 멀다. 결정 7도 이 셋과 12는 불변 → **변경 없음, T-MGR-02r 닫음**(doc-only).
- odroid(geo·weather·transport 상한)는 범위 밖(codex). 참고로 n150 시절 weather 매시 job p95 > 5 min(airkorea 1,128 s·초단기예보 1,199 s),
  external_weather 3이 이미 대기 최대 80 min — 결정 7 규칙(weather 1)을 그대로 적용하기 전에 odroid 실측이 필요하다. `dagster.yaml`은
  두 plane이 한 벌을 읽어 바꾸면 둘 다 재생성된다.


## 2026-10-17 — NH-6 Manager Prometheus job을 호스트마다 파생

- 전제 확인(읽기 전용): odroid에 Manager가 설치됐고(codex RC), n150에서 `http://192.168.1.13:12901/metrics`가 200
  (`text/plain; version=0.0.4`, `ktdm_up 1`)이다. 먼저 머지하면 `up=0`이던 조건이 풀렸다.
- `services/prometheus_targets.py`: 손으로 쓰던 `kor-travel-docker-manager` job을 파생에 넣었다. Manager는 선언된 모든
  호스트에서 돈다(ADR-58 결정 2) → `hosts:` 순서로 static_config 하나씩(R1 주소·`host` label). 포트는 backend를 띄우는
  `deploy/systemd/ktdm-backend.service`의 `ExecStart … --port`에서 읽는다(없거나 둘이면 거부). `NON_REGISTRY_JOBS`는 없앴다.
- `prometheus.yml`: odroid static_config 1개 추가(`192.168.1.13:12901`). compose 변화 없음.
- 테스트(n150 per-clone venv): 대상 21 PASS. 빨강 확인 4건 — odroid static_config 삭제, main의 옛 파일, unit `--port`
  변경, 손 job 추가가 모두 빨갛다.

## 2026-10-17 — PR513 공식 launch 임시 Instance 수정 wheel 갱신

- 초기17ff candidate는 실제 heartbeat/health 뒤 job launch의 임시 Instance에서 네 번째
  engine을 거절했다. 원 실패를 보존하고 Common92d의 primary3 QueuePool/임시 NullPool
  수정 wholewheel로 교체한다. 전체 process12 상한이라는 잘못된 설명도 바로잡는다.
- wheel13 Git source/RECORD18/공식 metadata와 별도 immutable archive 재빌드 whole SHA를
  대조했다. 기존71 dependency 잠금 bytes·Dockerfile/기존 build helper/storage migrate·
  cAdvisor30/14·512 기능·instance YAML·queue 정책은 보존한다.
- 현재 wheel/lazy import/원 잠금·wrapper/작은 stdlib fixture11개·Ruff·diff 검사는 통과했다.
- 아직 새 Manager native 빌드/운영 실행·CPU 결과를 주장하지 않는다. root 실제 SDK launch
  회귀와 최종 Manager 독립2리뷰·소비자 실측은 별도 인계한다.

## 2026-10-17 — PR512·515 병합의 cAdvisor 중복 인자 해소

- 최신 main 병합 뒤 15초/10개 제외 인자가 30초/14개 뒤에 중복되어 뒤의 값이 앞 설정을 덮는 것을 독립 검토에서 발견했다.
- 기존 회귀로 2FAIL/4PASS를 재현하고, 중복 두 인자와 소비되지 않는 env 예시를 제거했다. 512의 다른 관측 기능과 513의 이미지 입력은 보존한다.
- 현재 운영은 이미 30초/14개이며 이 source 정정으로 컨테이너를 다시 시작하지 않는다. 수정 뒤 관련 119개 회귀와 Ruff를 통과했다. 독립 재검토·CI는 별도 확인한다.

## 2026-10-17 — PR513 storage guard 추출 회귀 정정

- 공식 Common daemon wrapper가 원 storage guard 뒤에 있어도 기존 test의
  argv 추출기가 인식하지 못해 CI2FAIL/3049PASS/39SKIP으로 종결됐다.
- 면제목록을 늘리지 않고 정확한 실행 파일을 추출 대상에 추가했다.
  원CLI/wrapper3양성·유사이름3음성 회귀를 추가했다.
- 수정 전 local2FAIL4PASS 보존 → 관련7모듈377PASS/47.26초,
  Ruff·diff검사 PASS. Docker/Compose·명시5개 이미지입력은290f와
  byte같고 tagc019 유지라 이 수정으로 native 재빌드하지 않는다.
- 전체 새 CI는 별도 진행이며 실제 SDK/DB/Docker/운영은 실행하지 않았다.


## 2026-10-17 — 공용 daemon 연결 재사용 채택(PR513)

- PR511 위 별도 소비자 범위로 Common38 final17ff(제품e0c)의 정식 whole core wheel을 vendor/source REV/SHA로 고정했다. 원 wheel과 독립 offline 재빌드가 동일하고 RECORD18/package13/공식 metadata를 직접 대조했다.
- 기존71개 runtime 버전·해시를 유지한 잠금72개와 명시 wheel COPY/find-links를 사용한다. daemon만 원 guard 뒤 공식 wrapper 실행/원 shared와 동일한 전용DSN을 추가하고 다른 업무·URL·HC 의미는 유지했다.
- focused392PASS/Ruff/wholeCompose모델대조, 빈 core-only 정식설치와 잘못된해시 거절을 확인했다. frontend tree는511 검증본과 동일하다. 최종CI/두 리뷰·운영 native/CLI/PG·CPU/RSS 효과는 별도다. [범위·미검증](daemon-pool-adoption.md).

## 2026-10-17 — PR515 기본 off metric 범위 보존

- 초기10항목 지속화 뒤 독립검토에서 disable_metrics가기본집합에추가가아닌
  전체교체임을 확인했다. CPU최우선 사용자요구에 맞춰 기본off에서빠진
  memory_numa/advtcp/process/cpuset4를뒤에추가해합집합14로 보강했다.
- v0.52.1 공식기본집합·Set교체동작과지원상수를공개원문으로직접확인했다.
  실제binary지원과적용은root별도소유이며agent운영접근0이다.
- 기존10에서새보존회귀1FAIL2PASS→관련26PASS/291deselect5.89초,
  Ruff/diff검사·전체Compose2arg외동일확인. 이미지/HC/resources변경0.
- 최종14는실제기존10과다르므로초기단계'재시작불필요'를확대하지않는다.
  root가실제healthURL정합과한번에clone/recreate후측정할예정이며미실행이다.


## 2026-10-17 — cAdvisor 초기10항목 source 지속화(PR515, 후속14보강 전)

- 최신main872c326의 새 featureWT에서 설계초안부터 PR을 만들었다.
  기존log/docker_only/port를 보존하고 housekeeping30s 및 정확disable_metrics
  인자만 추가했다. CPU우선30초유지·docker_only를rootaggregate0으로
  단정하지 않는 범위를 주석과 문서에 남겼다.
- old2RED 보존→관련25PASS/291deselect5.83초·Ruff·diff검사 PASS.
  전체모델은 두arg이외동일, 원문도 기존줄변경0이며 개별HC·자원·이미지와
  모든다른서비스는 보존했다. 자체음성4조건은 제품test수와 구분했다.
- 실제runtime은 root가이미같은값임을 확인했으므로 source지속화로
  재시작/새이미지없이 정합을 맞춘다. agent의 SDK/DB/Docker/운영호출0.
  두독립리뷰/CI/머지·root별도CPU측정은 후속이며 개선효과미확정이다.

## 2026-10-17 — 공용 daemon 점검·빌드 cache 후속(PR511)

- 공용 daemon만 interval120→360/start_interval15→45로 늘리고 원 Test·timeout60/retries2/start90·heartbeat tolerance300을 보존했다. shared-plane 대기945초가 기존900초에 잘리지 않게 기존3600초 허용 상한을 재사용한다.
- Common37 c485 dependency-free helper 원문을 SPDX·SHA 회귀와 함께 build context에 추가했다. 고정 pip --compile + stdlib checked-hash O0 workers1 빌드 준비이며 runtime Common 의존성·queue 업무 설정은 변경하지 않는다.
- 초기2RED 및 focused387PASS/최종 bytecode-context25PASS/Ruff/frontend type·lint·35tests·build를 확인했다. backend 전체 pytest는 로컬 Docker 통합 fixture 진입 후 own pytest SIGINT/EXIT1로 중단해 전체 PASS가 아니다. 제품 source5fd205e 고정 후 독립2리뷰·CI·native 운영 검증은 별도다. [범위·위험](daemon-health-cadence.md).

## 2026-10-17 — 활성 원장 정리(T-MGR·T-MGR-NH 완료분)

- `docs/tasks.md`에 남아 있던 완료 항목 35건을 `docs/tasks-done.md`로 문구 그대로 옮겼다(새 절 "2026-10-17 — 활성 원장 정리"). 내역은
  다음과 같다.
  - T-MGR-01c·02·03·04·05·06k·06i·NH: 첫 줄 `[x]`와 머지 PR을 덧붙였다.
  - 옛 GM-17 등 `[x]` 27건.
- 남은 일은 활성 원장에 잔여 한 줄로 남겼다: T-MGR-02r(`dagster.yaml` 상한), T-MGR-04r(Prometheus 잔여 job), T-MGR-NH 잔여(NH-6·NH-7).

## 2026-10-17 — 상태 점검 간격 정본 정합(T-MGR-HC-CADENCE, PR505)

- 기존8개 서비스의 healthcheck.interval만 승인값으로 조정했다. Geo30/90/30초, Weather90/90초, 공용 webserver90초, PG/RustFS30초다. 이미90초인 운영 Weather를270초로 늘리지 않는다.
- 신규9회귀는 기존 source에서8FAIL/1PASS, 수정 후 기존 health·공용 PG·서비스 참조와 함께134PASS였다. Compose 전체 구조 대조는8개 interval 외 모든 필드 동일/서비스추가0이다. 전체 Ruff와 frontend35/type-check/lint/build도 통과했다.
- 첫 CI의2986PASS/38SKIP/5FAIL은 보존했다. CS1100초 기동 창과 wait900초 충돌은 frozen health에서 outer wait를 파생해 해결하고 원 guard를 유지했다. 현재 최대1155초/기존 floor900·상한3600이며 stop 이전 검증과 호출 연결을 포함한249회귀/Ruff가 통과했다. plane의3개465초 고정 기대도 실제 render635초로 정산했다.
- 실제 Docker/SSH/PG 호출과 운영 변경은0이다. 별도 전개·실행Config 확인 및 CPU 전후 측정 전에는 적용/개선 완료로 표시하지 않는다. 상세는 [간격 정합](health-cadence.md)을 따른다.

## 2026-10-16 — N-호스트 일반화 설계(T-MGR-NH)

- `docs/multi-host.md` — 리뷰 3회를 거친 최종안이다. 1차 리뷰에서는 범위를 덜고(deferred로 이동) 빠진 가정을 채웠다.
- 2차 blocker B1 — PG 간선은 소유 합집합이라 실패할 수 없다. PG 소유를 하나로 모으지 않고, "소비 target이 PG를 소유하므로 구성상
  같은 호스트"로 정직하게 적었다. 그래서 R7 red 주장에서 PG를 뺐다. code-server↔plane은 validate 규칙 하나로 보장한다(공유
  location 호스트 ⊆ `dagster` 호스트).
- 2차 blocker B2 — 소유자 없는 서비스: 소유자에 init step의 `run` 서비스를 넣는다. 나머지는 명시 allowlist가 아니면 validate가 거부한다.
- C1 — Map UI geo URL은 server-side BFF가 읽는다. "버그 아님"을 정정하고 NH-8(`KOR_TRAVEL_GEO_INTERNAL_URL`, R2 geo origin)을
  더했다. `host:` 생략은 임계값 없이 지금 금지한다(NH-1에서 5개 target에 명시).

## 2026-10-16 — 재구축의 plane location 기다림 상한 파생(T-MGR-06k)

- `_wait_shared_plane_locations`의 고정 300초를 `dagster-plane converge`와 같은 render healthcheck 파생 상한
  (`_shared_plane_health_wait_seconds`)으로 바꿨다. 오늘 render에서 daemon은 465초다. healthcheck를 늘리면 기다림도 따라 늘어난다.

## 2026-10-16 — journal 분리(T-MGR-07)

- `docs/journal.md`(820,205 B)의 옛 항목 332건을 `journal-archive-01~04.md`(각 ≤ 200 KB)로 byte 그대로 옮겼다. 본문에는 최근 54건이 남는다.
  분리 전후로 검증했다: 이어 붙이면 원본과 byte가 같고, 항목 제목 multiset(386건)도 같다. 상단에 인덱스와 다음 분리 규칙을 두었다.

## 2026-10-16 — 공용 PG 수치·이미지 env, OOM/memswap 규칙, db-init-geo 확장(T-MGR-03)

- 공용 PG 서버 이미지·db-init 6개 이미지·튜닝 6키를 `${KTDM_*:-<오늘 값>}`으로, n150 compose에 없던 6키는 PG 16 서버 기본값으로
  추가했다(효과 0). `max_locks_per_transaction`·`pg_stat_statements.*`·preload는 리터럴로 둔다.
- `oom_score_adj` PG -800·plane -600. `mem_limit`가 호스트별 env인 서비스(PG·geo cs·weather cs)는 `memswap_limit`에 같은 식을 둔다.
  PG·geo cs의 기본값은 `0`(상한 없음 — 렌더에서 빠진다)이다. concierge scheduler·cs(고정 2g)는 이 규칙에서 뺐다 — n150에
  swap 0 효과가 새로 생기기 때문이다. weather cs는 ADR-58 결정 8 ⅳ대로 렌더 기준 "4g + swap(Docker 기본 2배) → swap 0"이
  된다. n150에서 이 컨테이너는 이미 odroid로 옮겨 돌지 않으므로 실제 영향은 없다. 기본값은 그대로 둔다.
- 리뷰 반영: 서버 이미지 가드를 넣었다 — 렌더된 이미지가 digest 핀이고 `:16-`인지 본다. `targets validate`와 `ensure`
  프리플라이트가 같은 규칙 하나를 쓰고, 대상은 registry가 PostgreSQL로 선언한 서비스다. `.env`에 다른 major나 floating
  tag를 넣으면 재생성된 PG가 PGDATA를 거부하기 때문이다. 통합 fixture는 `${`가 남은 이미지 참조면 skip하지 않고 fail한다.
  `oom_score_adj`의 하한은 -999다.
- db-init-geo가 `x_extension`에 확장 4종과 app role `USAGE`를 만든다(odroid fresh 경로). 격리 instance에서 fresh 실행과
  재실행(no-op)을 통합 테스트로 돌렸다.
- n150 설치 `.env`로 렌더를 비교했다. 차이는 ADR-58 결정 1의 ⑥·⑦·⑧뿐이다. 배포·n150 변경은 하지 않았다.

## 2026-10-16 — workspace digest 효과 검사·instance digest anchor(T-MGR-02 잔여)

- `ktdctl targets validate`가 공용 plane 서비스(digest env + workspace bind)의 설치된 workspace 파일 sha256[:16]을 보간된
  `KOR_TRAVEL_DAGSTER_WORKSPACE_DIGEST`와 대조한다 — 어긋나면 plane healthcheck가 unhealthy가 될 것을 설치 전에 멈춘다.
- instance digest 리터럴 7곳을 첫 서비스 안 YAML anchor 한 자리로. 최상위 `x-` 키는 `compose config`가 그대로 내보내 렌더가
  한 줄 늘어서 쓰지 않았다. n150 `compose config` sha256 불변, 운영 모드 `targets validate --json` 설치본과 byte 동일(실측).
- `dagster.yaml` location 상한 조정은 실측이 필요해 제외. 배포·n150 변경은 하지 않았다.

## 2026-10-16 — `ensure` 프리플라이트 효과 검사(T-MGR-05)

- `ensure`가 `up` 전에 렌더된 문서에서 올릴 서비스의 로컬 이미지 arch(== `docker info`)와, `KTDM_DATA_SOURCE_DEVICE`가 있을 때만
  쓰기 bind 장치(`findmnt -T`)를 본다. compose 렌더 성공은 기존 transaction이 이미 강제하므로 새로 만들지 않고 순서만 테스트했다.
- n150: 설치본 렌더 43 서비스로 실측 통과(장치 env 없음 → `findmnt` 호출 없음). 배포·n150 변경은 하지 않았다.

## 2026-10-16 — Prometheus 타깃을 registry에서 파생(T-MGR-04)

- `config/prometheus/prometheus.yml`을 커밋된 파생물로: registry 컨테이너의 `metrics_path`마다 job, 그 컨테이너가 있는
  호스트마다 static_config(R1 주소, `host` label). geo job이 odroid 주소로 바뀌어 n150에 남은 옛 geo 수집이 끝난다.
  `cadvisor-odroid`·`node-odroid` 잠정 job은 `cadvisor`(두 호스트)·`kor-travel-node-exporter` job으로 바뀐다(대시보드 영향 없음 —
  Grafana provisioning은 datasource뿐).
- node_exporter는 Manager compose에 넣지 않았다 — 디스크 여유를 보려면 호스트 `/` 읽기 전용 bind가 필요하고 그것은 C6c 후보
  계약 bind 경계의 새 예외다. odroid 호스트 측 stack을 registry `node` target(외부 프로젝트)으로 등록했다.
- `targets validate --check-coordinates`는 R5대로 자기 호스트 target의 좌표만 본다(외부 target `node`·transport는 odroid).
- 관찰(읽기 전용): odroid 임시 stack의 cAdvisor가 `unhealthy`다(node-exporter는 정상). 배포·n150·odroid 변경은 하지 않았다.

## 2026-10-16 — 소비자 origin을 registry로(T-MGR-01c)

- 형제 target(geo·transport·weather)에 `consumer_origin: "http://{host}:<port>"`를 두고, 기대 origin을 R1으로(소비자 서비스를
  실행하는 target의 호스트에서 본 값) 파생한다. 테스트의 포트 표(ADR-58 잠정 ⅳ)를 지웠다.
- `ktdctl targets validate`가 root `.env`의 원천 변수 재정의가 기대값과 다르면 거부한다(값은 싣지 않는다). 설치기의 flip 전
  검사도 같은 명령이다. n150 root `.env`는 해당 변수 4개 모두 미설정이라 설치 영향이 없다(이름·상태만 읽어 확인).
- 리뷰 2인 반영: 스캔 포트를 registry가 명시한 것(`consumer_origin` + `retired_consumer_ports`)으로 좁혔다(S3·UI·Dagster 포트
  env가 형제 소비자로 잡혀 flip을 막던 위험). 실행 target 없는 서비스는 Dagster family target의 호스트, 그 밖은 unresolved로 보고
  (default로 조용히 풀지 않음 — T-MGR-NH ⅴ는 완료가 아니다). 끝 `/` 무시, R1 주소 계산을 `registry.r1_address` 하나로 합침, 설치기
  거부 문구를 중립으로 하고 위반 줄을 전부 낸다.
- 배포·n150 변경은 하지 않았다.

## 2026-10-16 — #477 리뷰 잔여(T-MGR-01a-F), #481 위로 rebase

- #481(호스트 변경 경계·workspace 분리)이 먼저 머지돼 겹치는 것(registry 소유권·host-local 폐포·연결 주소·host 선택)은 #481을
  정본으로 두고 #483의 같은 목적 코드는 버렸다. 얹은 것: 설치기 flip 전 `host-identity` 검사(+롤백 안내), "로컬 선언 호스트 정확히
  하나" 자기 식별, `sorted(owners)[0]` 제거(미해석으로 남김), 주소 조회 프로세스당 1회(+conftest 초기화), 세 번째 가상 호스트
  fixture, 호스트 리터럴 검사·허용 목록. `decisions.md` 분리 task는 별도 문서 PR로 뺐다.
- #484(T-MGR-01b 차이분)는 닫았다 — #481의 host 필터 방식을 정본으로(코디네이터 결정, "단순하게, 과결박 없이").
- 배포·n150 변경은 하지 않았다.

## 2026-10-16 — Geo UI Dagster 공개 URL 누락 수정

Geo API에만 Dagster 공개 URL이 설정되어 UI 콘솔 버튼이 표시되지 않는 배포 누락을 수정한다.
API와 동일한 KTDM_PROD_URL_DAGSTER 표현식을 UI runtime에 전달한다. 상태 점검은
node:http 단일 요청으로 /login의 2xx를 확인하고 4초 뒤 실패한다. fetch·shell 시작
비용과 localhost IPv6 해석을 피하며 기존 healthcheck 주기·timeout·재시도·PORT 설정은 유지한다.
운영에서 별도 검증된 core HTTP 점검을 정본 Compose에도 반영하며, 이 변경으로 운영 CPU가
감소했다고 주장하지 않는다. 이미지 재빌드나 API/code-server 변경은 필요하지 않다.
로컬 Compose 참조 회귀 32건과 실제 Node HTTP 모형 8조건(2xx·3xx·401·503·4초 예산·PORT override)이 통과했다.
CodeGraph init/sync와 diff 점검도 통과했다. 제품 리뷰·현재 CI·설정 반영·외부 UI 재검증은 별도 gate다.

## 2026-10-16 — 최신 root 환경 자기 식별과 host 실행 경계 통합(Codex)

- 기존 PR #481 `c881630`에 main `5433056`(#482)을 병합했다. root `.env`의
  `KTDM_HOST` fallback, 읽기 불가의 명시적 CLI 오류와 비-root backup wrapper 안내를
  유지하며 직접 소유권에 따른 변경 거절·호스트별 workspace 파생도 보존한다.
- 문서 충돌은 upstream의 T-MGR-01a-F 잔여 과제와 PR #481 구현 기록을 모두 남겼다.
  root `.env`로 두 호스트를 각각 선택해도 공개 `ensure_target`이 다른 호스트를
  transaction 전에 거절하는 회귀 2개를 추가했다.
- 집중 회귀의 첫 274 PASS/16 FAIL은 fixture가 registry loader만 대체하고 Compose의
  loader 별칭은 실제 캐시에 의존한 문제였다. 둘이 같은 fixture를 읽도록 교정해
  292 PASS를 확인했다. CI와 같은 Ruff0.16.4 명령·diff 검사도 통과했다.
  이전 Ruff0.3.7 실행 오류 원문은 보존하고 현재 CI 결함으로 집계하지 않는다.
- frontend 입력은 c881과 바이트 동일하다. 이전 complete artifact의 source provenance는
  그대로이며, 새 운영 환경 SHA 대조 전 재사용·새 source 표식·운영 성공을 주장하지 않는다.
  두 독립 제품 delta 리뷰·새 HEAD의 CI·현재 배포 revision을 기준으로 한 설치 준비와
  실제 배포/live는 별도 후속이다. 기존 운영 설치기는 실행하지 않았다.

## 2026-10-16 — PR488의 최신 main 통합과 API 생존 점검 보존

PR488에 main384cb40의 registry 소비자 origin 파생·root 환경 재정의 거부와 기존
호스트/workspace·고아 worker 보호를 통합했다. 실제 충돌은 이 일지의 상단 기록뿐이어서
양쪽 원문을 남겼다. API Common HTTP3초/Docker12초/30초주기/4회와 같은 포트 변수,
다른 서비스·CS legacy health 계약은 유지한다. PR486은 포함하지 않았다.
실제 병합 소스에서 API health·registry origin·host/workspace·고아 정산·문서 회귀290건과
전체 backend Ruff, frontend35/type/lint/build가 통과했다. 설치기 회귀25건도
전용 환경의 실제 isolated import로 통과했다. 최초 설치기7실패는 빌린 환경의 구제품이
python -I에서 선택된 원문을 보존했고 타인 환경을 수정하지 않았다. Compose 전체 모델은
Weather API의 기존5개 의미 차이 외 main과 같다. 운영 변경0이며 새 HEAD의 CI와
독립 두 리뷰는 후속이다.

## 2026-10-16 — Weather API의 경량 HTTP 생존 점검과 시작 여유

Weather API health만 Common의 strict core HTTP CLI로 바꾼다. HTTP 예산3초는 유지하고
Docker timeout12초·interval30초·retries4로 Python 시작 여유와 명목 실패 창120초를 함께 둔다.
현재 API command의 고정 listen 포트도 포트 매핑·health와 같은 환경변수로 유도한다.
다른 서비스·이미지·설정·start period·Geo 튜닝·486의 CS health 범위는 변경하지 않았다.
원 native 표본은 빈 Python2.454초, urllib9.693초, Common7.789초였으며 통제된 개선율이 아니다.
소비 이미지에 CLI가 있어야 하고 redirect·오류·불완전 헤더는 실패한다. 운영 적용은 하지 않았다.
신규 계약3건은 기존 선언에서 모두 실패했고 새 선언/관련 회귀102건이 통과했다.
정확 Common ad988 원문의 자기 loopback CLI10조건도 통과했으며 운영 실측으로 합산하지 않는다.

## 2026-10-15 — 원격 target의 HTTP 관측과 로컬 도구 경계(Codex)
## 2026-10-15 — HTTPX 런타임·CI·오프라인 설치 계약 교정(Codex)

- 독립 B-P1-02를 수용했다. runtime으로 옮긴 `^0.27.0`은 CI `httpx==0.28.1`과
  교집합이 없어 실제 old wheel/pip에서 ResolutionImpossible이었다. 원문 실패를 보존하고
  지원 범위를 `^0.28.1`로 맞췄다. CI pin이나 resolver를 우회하는 설치 옵션은 바꾸지 않았다.
- 새 별도 venv에서 캐시 기반 의존성 해석과 실제 wheel 설치·CI editable 설치·pip check가
  통과했다. 그 환경에서 remote/multi-project52 PASS였다. 이어 자기 로컬 wheelhouse32개만
  제공한 빈 venv의 `--no-index --find-links` source build/설치도 CI 버전 조합으로 통과했다.
  cold 설치된 package/HTTPX0.28.1의 observer6 PASS·pip check PASS이며 중복 수를 합산하지 않는다.
- 이 wheelhouse는 자체 x86_64/CPython3.13 검증용이다. 운영 root-owned wheelhouse를 수정하거나
  배포하지 않았으며 대상 host/아키텍처의 준비는 기존 trusted 발행 절차를 따른다.
  전체 backend·독립 postfix 두 리뷰·최종 CI·live는 별도 후속이다.

## 2026-10-15 — 실제 Compose host 선택과 공개 plane 시작의 리뷰 결함 교정(Codex)

- 독립 리뷰 A-P2-01/B-P1-01을 수용했다. 두 plane의 workspace mount를 `KTDM_HOST`로,
  digest를 기존 `KTDM_DAGSTER_WORKSPACE_DIGEST`로 실제 보간한다. 기본 n150은 유지한다.
- 기존 frozen reader를 lower Compose activation에도 연결해 public `ensure_target("dagster")`
  및 의존성으로 plane을 시작할 때 host/source/두 digest를 명령 전달 전에 확인한다.
  converge와 같은 함수를 재사용하며 새 lock·봉인이나 runtime 튜닝을 추가하지 않았다.
- 실제 제품 전체 Compose를 plugin으로 정적 렌더한 n150/odroid/추가 host 및 공개 ensure의
  잘못된 source·각 plane digest 거절 회귀 OLD8 FAIL/3 PASS → NEW11 PASS.
  관련 host/CLI/converge/cutover 286 PASS, Ruff·diff PASS. 기존 실패 원문은 보존한다.
  실제 daemon 활성화·운영 설치·live는 미실행이며 전체 후속 검증은 별도다.

## 2026-10-15 — host writer·workspace 분리의 로컬 전체 회귀 완료(Codex)

- 고정 소스 `0a8dd96`의 ext4 독립 사본에서 backend 전체 2842 PASS/39 SKIP(318.69초).
  Docker daemon은 미존재 소켓으로 격리하고 검증 전용 shim은 정적 `compose config`만
  실제 plugin에 전달했다. 실제 Docker 통합 39건은 미실행이며 PASS로 합산하지 않는다.
- 초기 69 FAIL은 보존했다. 원본 제품 소스 `d8c2cfc` 그대로 정적 Compose 관련
  6파일 679 PASS로 환경 원인 68건을 확인했고, 나머지 외부 프로젝트 fixture 1건은
  직접 소유 host를 명시해 관련 host 경계 62 PASS로 닫았다. skip이나 기대 계약을 완화하지 않았다.
- frontend35 PASS·type/lint/build, backend 전체 Ruff·diff, offline wheel 및 CodeGraph sync도
  완료했다. HTTPX runtime 의존성은 설치 wheelhouse에서 포함 여부를 확인해야 한다.
  독립 제품 리뷰 2인·최종 CI·운영 설치·live E2E는 아직 후속이며 PR은 draft다.
  Common light health와 추가 CPU/cadence 변경은 이번 소스에 섞지 않았다.

## 2026-10-15 — 전체 회귀의 Docker 격리와 외부 프로젝트 fixture 전제 교정(Codex)

- 최초 전체 backend 검증은 69 FAIL/2773 PASS/39 SKIP이었다. 실제 Docker 접근을 막은
  검증 전용 shim이 데몬을 쓰지 않는 `compose config`도 exit127로 막아 정적 렌더와
  후속 volume 검증이 실패했다. 이 로그를 보존하고 정적 `config`만 허용하는 별도
  검증 경로로 재확인한다. daemon 명령과 image digest 원격 조회는 계속 차단한다.
- 별도 실제 fixture 결함은 external-project 거절 시험이 다른 host의 Transport를
  선택해 더 앞선 host 거절을 받던 것이다. 이 시험만 registry의 직접 소유 host를
  현재 host로 지정해 기존 외부 프로젝트 거절 경로를 확인한다. 실제 registry 배치와
  원격 mutation 거절은 바꾸지 않는다. 해당 시험과 host 경계 62 PASS, Ruff·diff PASS.
  전체 재검증과 독립 제품 리뷰·live 결과는 후속이며 완료로 기록하지 않는다.

- 로컬 컨테이너가 없는 원격 target을 로컬 미생성/offline으로 오인하지 않는다. 로컬에 남은
  컨테이너는 기존 Docker 상태와 stop/log 경로를 유지하고, 나머지는 모든 HTTP connection을
  4개 동시·각 2초 전체 예산으로 header만 관측한다. redirect·재시도·본문 읽기·원격 쓰기는 없다.
- HTTP up/down/unreachable과 미관측 remote는 Docker running이 아니다. metrics/config를 추정하지
  않으며 UI의 로컬 제어·로그·inspect·설정을 잠근다. host/registry snapshot도 항목별로 다시 읽지 않는다.
  HTTPX는 같은 기존 버전 범위의 개발 의존성을 runtime으로 옮겼다. offline wheelhouse 포함 확인이 필요하다.
- 원격 상태 OLD 2 FAIL/1 PASS, UI OLD 1 FAIL로 결함을 재현했다. 첫 NTFS UI 실행은 worker
  timeout으로 시험0건이었고 실패를 보존했다. 같은 lock의 ext4 의존성에서 전체 frontend35 PASS,
  type/lint/build PASS, remote/multi-project52 PASS, Ruff·diff·offline wheel build PASS.
- 최초 확대 backend 회귀는9 FAIL/40 PASS였다. 새 status snapshot의 import 별칭이 fixture 주입을
  우회한 결함을 고치고, 다른 host에 배치된 Transport를 사용하는 예전 같은-host Compose 경계 시험은
  임시 registry에서 해당 전제만 명시했다. 실제 registry의 이전된 host와 변경 거절 계약은 유지한다.
- 그 최초 확대 실행은 새 HTTP observer를 mock하지 않은 기존 시험 때문에 실제 원격 GET 읽기가
  나갔을 가능성을 배제할 수 없다. 이를 운영 호출0으로 기록하지 않는다. 쓰기/배포 경로는 없고,
  추가 재조회 없이 이후 모든 backend 시험의 기본 observer를 미관측 대역으로 격리했다.
  HTTP 동작 자체는 명시 MockTransport로만 검증했다. 전체 backend·독립2리뷰·live·설치는 후속이다.

## 2026-10-15 — compose 전체 저장의 host 소유권 보강(Codex)

- `save_compose_config`도 기존 registry의 직접 service 소유권을 검사한다. 원격 service 수정·삭제,
  미등록 service 추가, 원격 service에 영향을 줄 수 있는 project/network 공통 설정 변경을
  렌더·원자 저장 전에 거부한다. 로컬 service 변경과 기존 G·frozen validation·CAS 저장은 유지한다.
- 기존 Compose 실행 경계와 소유권 계산을 공유한다. config 저장은 컨테이너를 시작하지 않으므로
  가짜 argv/플래그로 의존성 면제를 주장하지 않는다. 실제 시작의 의존 폐포는 실제 파싱된 argv와
  frozen graph로 계속 판정하고, `scale`도 기존 의존성 도달 명령 집합을 재사용한다.
- 신규 전체 저장 회귀 OLD 4 FAIL/1 PASS → host/config 관련 176 PASS. scale 의존 경계를 추가한
  최종 host61 PASS, backend 전체 Ruff·diff PASS. 중복 실행 수는 합산하지 않는다.
  운영·배포·live E2E는 수행하지 않았다.

## 2026-10-15 — T-MGR-01b lower Compose 실행 범위

- 기존 Compose parser와 registry 직접 services/init·installed Dagster family·기존 pinned one-shot 이름으로 소유권을 파생한다. public run은 mutation lock 전에 직접 범위를 검사하고 실제 실행은 frozen resolved depends_on 폐포도 검사한다. 진짜 no-deps 옵션만 폐포를 생략한다.
- 모호한 전체 mutation·알 수 없는 서비스·remove-orphans는 범위를 보증할 수 없어 거절한다. 조회와 명시적 stop은 host 설정 장애에도 기존 경로를 보존한다. pinned rebuild는 pair 소유권을 root/intent 진입 전에 확인한다. 새 role·봉인·lock·registry field를 추가하지 않았다.
- OLD 7 FAIL로 진입·의존 범위 결함을 재현했고 새 host 회귀56 PASS. 관련 확대 최초734건은730 PASS/4 FAIL였으며 4개 모두 빈 resolved mock이 새 graph 검사를 충족하지 못한 CLI fixture였다. 실제 선언 graph로 고친 뒤 host+CLI 200 PASS로 해당4개를 재검증했다. 중복 수를 합산하지 않으며 최종 전체 backend 통과로 부르지 않는다.
- backend Ruff·diff PASS. compose 편집/remote 상태·전체 backend/두 독립 리뷰/live는 후속이며 운영 접근0이다. 다른 우선 운영 제어기 리뷰 동안 이 atom을 보존한다.

## 2026-10-15 — T-MGR-01b pin 쓰기의 host 경계

- pin/execution private·public pair 문서와 회전 intent는 Map/PinVi 각 target이 모두 local일 때만 쓴다. 기존 registry 직접 소유권 검사를 재사용하며, 단일 role 회전도 v6 pair 문서와 intent를 함께 쓰므로 같은 조건을 적용한다. 개별 요청 write/clear는 해당 role만 검사하고 손상 요청 discard는 pair를 검사한다.
- writer 6개·회전 진입 3개를 OLD 9 FAIL로 재현했다. off-host에서는 private 파일 바이트를 보존하고 intent 조회/생성 전 거절한다. split-host pair의 한쪽만 local인 경우 거절하며 local 단일 요청은 remote peer 때문에 막지 않는다.
- 관련 6파일 385 PASS, 전체 backend Ruff·diff PASS. 기존 v5/v6 digest·직렬화·버전·G/lock·복구 절차·read-only 경로는 변경하지 않았다. 이전 backup 381건과 겹치므로 합산하지 않는다.
- lower Compose·compose 편집·pinned workflow 상위 진입·remote 상태·전체 backend/독립 리뷰2인/live는 후속이다. 아직01b 전체 완료가 아니고 운영 접근·실제 pin 회전은 0이다.

## 2026-10-15 — T-MGR-01b 백업 role의 host 소유권 경계

- 공용 PG의 host-all 소유권과 tenant DB 쓰기 권한을 분리했다. create/gc/rehearse는 기존 registry의 직접 target 소유권을 파일·PG 접근 전에 확인하고, API는 job 제출·감사 기록 전에 같은 검사를 thread에서 수행한다. 기존 StandaloneBackupError/HTTP409 응답 계약을 보존한다.
- 원격 Geo/Transport role 6조건은 OLD 6 FAIL로 재현했다. 새 회귀는 두 host의 실제 role 배치, unknown/missing operating host, public API의 job·파일 접근 전 거절을 확인한다. 기존 백업 알고리즘 모형은 host 계약 모형과 분리한다.
- 관련 4파일 381 PASS, 전체 backend Ruff·diff 검사 PASS, CodeGraph sync 완료. 초기 378 PASS/1 FAIL은 T02 CLI srv의 이동 전 Geo 기대였고 최신 host-local 기대와 Geo 미시작 음성 조건으로 수정했다. 추가 379 PASS/2 FAIL은 pytest-asyncio 미설치 상태의 새 모형 marker 오류였으며 asyncio.run으로 수정했다. 원 로그는 보존한다.
- lower Compose·pin writer·remote 상태의 나머지01b와 전체 backend/독립 리뷰2인/live는 후속이다. 이 백업 atom만으로 01b 완료나 운영 배포 가능을 선언하지 않는다. 실제 Docker/PG/운영 접근 0, instance 튜닝 bytes 불변이다.

## 2026-10-15 — T-MGR-02 호스트 workspace 연결 구현 중

- registry의 실제 배치로 host별 shared workspace를 유도하고 default alias를 보존한다. Compose 선택 host와 기존 frozen env의 두 digest를 같은 file bytes와 대조한다. cutover membership/digest는 같은 resolved source를 사용한다.
- ensure의 services와 init을 같은 local 실행 계획으로 연결했고 cross-host Map→Geo Compose 간선만 제거했다. 기존 same-host/infra 간선과 Geo odroid 배치는 보존한다.
- 단일 host 가정의 기존 전환 fixture를 실제 target 소유 plane에 맞추고 off-host/한쪽 stale digest 음성 회귀를 추가했다. dagster.yaml fullSHA와 현재 상한은 불변이다.
- 고정 후 관련115 PASS, 전체 backend Ruff와 diff 검사 PASS다. 이전 개발 중146조건 통과는 최종 고정 검증과 분리하며 합산하지 않는다.
- 이 단계는 lower Compose/backup/pin/remote 상태의 전체01b 완료가 아니다. 운영·DB·배포0, 전체 backend/독립 리뷰2인/live는 후속이며 현 로컬 결과만으로 완주를 선언하지 않는다.

## 2026-10-15 — T-MGR-01b 변경 소유권 기초 구현 중

- PR477 머지 main6bd65cd에서 별도 브랜치로 시작했다. registry의 직접 target/container 호스트 판정을 재사용하고 alias·대소문자와 pair 각 대상 검사를 추가했다.
- 공개 Docker start/restart/config/reset의 external 빠른 경로보다 먼저 소유 호스트를 검사한다. stop·logs·status의 기존 로컬 관측 경로는 유지한다.
- ensure에 사용할 services/init 동일 local 폐포 계산을 구현했다. 첫 커밋은 이 공통 primitive와 Docker 경계만이며 lower Compose·backup·pin·workspace 전체 연결은 아직 진행 중이다. T-MGR-01b/T02 완료나 운영 설치 가능 상태로 표시하지 않는다.
- 운영·Docker·네트워크·DB 변경 0, 기존 G·pin schema·instance 설정 변경 0. 새 봉인이나 권한 체인은 추가하지 않는다. 전체 회귀·2인 독립 리뷰·live 검증은 후속이다.

# JOURNAL — 작업 일지

이 파일은 `kor-travel-docker-manager` 저장소에서 진행된 작업을 역시간순(가장 최신 항목이 맨 위)으로 기록한다.

## 2026-10-15 — ktdctl이 root `.env`의 `KTDM_HOST`를 읽게 함

- 증상(n150 prod, #477 설치 `ab52ab51` 뒤): root `.env`에 `KTDM_HOST=n150`이 있는데 `sudo ktdctl pin verify`가
  "operating release requires hosts and KTDM_HOST"로 실패. `sudo env KTDM_HOST=n150 ktdctl …`는 통과. preflight·pinned
  rebuild·dagster-plane converge·compose-boundary 등 ktdctl을 거치는 운영 작업 전부가 막혔다.
- 원인: `registry.current_host`가 `os.environ`만 봤다. backend는 `main.py`의 `load_dotenv`로 `.env`를 올리지만 `ktdctl`·설치
  래퍼(project root만 설정)·launcher는 그러지 않는다. #477 리뷰 차단 2번이 지적했으나 고치지 않고 머지됐다.
- 수정: `current_host`가 비어 있지 않은 프로세스 env → Manager 루트 `.env` 순으로 값을 정한다. trusted 설치본은 설치 root의
  `.env`만, 개발 checkout은 `get_env_path()`. 둘 다 비면 운영 모드는 여전히 거부하고, 선언 호스트·로컬 주소 검증은 그대로다.
  오류 문구에 출처(프로세스 env 또는 root `.env`)를 덧붙였다(접두는 유지).
- 조회당 `ip` subprocess 캐시는 기존 테스트가 "매 조회 재검증"을 의도로 고정하고 있어 이 PR에서 바꾸지 않았다. 나머지 리뷰
  항목은 `docs/tasks.md` T-MGR-01a-F로 옮겼다. 배포·n150 변경은 하지 않았다.
- 리뷰 반영: 운영 모드에서 root `.env`가 있는데 읽을 수 없으면(n150 `root:root 0600`, 비-root 백업 cron) 빈 값으로
  넘기지 않고 경로와 함께 "process env에 KTDM_HOST를 두라"로 거부한다. `run-standalone-backup.sh`는 같은 조건에서
  ktdctl 전에 exit 2, `docs/prod-deployment.md` §3.w에 crontab `KTDM_HOST=<host>` 환경 줄을 필수로 적었다.
  #477 이후 n150의 concierge·pinvi·transport·dagster_shared 주기 백업은 그 줄이 들어가기 전까지 실패한다.

## 2026-10-15 — PR #477 최신 main 병합과 이전 완료 상태 보존

- main `409833e`를 feature branch에 merge했다. registry v2의 단일 hosts 선언·현재 호스트 검증·집계 조회 최적화와 선택적 시작 RPC 설정을 유지한다.
- #479의 Geo `host: odroid` 및 n150 workspace 제외, #480의 C6c 보호 환경변수 식별자 경계 검사를 보존한다. 기존 instance 파일·앱 튜닝은 변경하지 않는다.
- 충돌은 registry 설명과 일지 두 곳이며 양쪽 작업 기록을 보존했다. T-MGR-01b 호스트 mutation guard와 T-MGR-02 호스트별 workspace는 별도 후속 작업이다.
- 병합 후 독립 리뷰에서 Geo 이동 전 가정이 남은 호스트 테스트 두 건의 실패를 재현했다. 이동 전→후 필터는 fixture를 명시하고 현재 배치는 Geo도 odroid로 검사하도록 고쳤다. 실제 배치를 되돌리거나 제품 로직을 완화하지 않았다.
- 로컬 회귀·정적 검사와 적대 리뷰를 거쳐 PR head를 갱신한다. 운영 설치·배포·live E2E 완료를 뜻하지 않는다.

## 2026-10-15 — 최신 main 통합과 시작 RPC 경합 보완

- #476·#478을 통합했다. registry의 중복 hosts 선언·검증기를 제거하고 Weather·Transport의 이미 이전된 배치를 보존한다.
- Geo 검증 run에서 실제 StartRun 60초 만료→재큐잉→늦은 worker 중복 종료→FAILURE를 확인했다.
  실패를 성공으로 덮지 않고 별도 새 run으로 재검증한다.
- daemon과 Geo proxy의 일반 RPC 예산을 호스트 환경으로 조정할 수 있게 했다. 기본값은 기존 60초,
  별도 schedule·sensor·repository·shutdown 제한은 명시해 파생 증가를 막는다. Geo 앱 튜닝은 변경하지 않는다.
- 운영 적용·새 run·live UI·최종 독립 리뷰 결과는 검증 후 별도 기록한다. 이 항목은 운영 완료 선언이 아니다.

## 2026-10-15 — 배포 설정 일치화의 호스트 registry 구현

- 최신 main에서 registry v2의 호스트 선언, 직접 실행 서비스 기준 소유권, host-local `all` 집합,
  `{host}` 연결 좌표와 `targets validate --json`을 구현했다. tenant 이동·운영 재생성은 수행하지 않았다.
- 두 독립 적대 리뷰의 trusted wheel/환경 경로 우회, version 혼용, 목록 순회의 반복 할당,
  secondary IPv4 누락을 반영했다. 관련 계약 116 PASS와 backend Ruff PASS를 확인했다.
  전체 backend와 수정 후 독립 재리뷰는 진행 중이다.
- Geo 튜닝값은 그대로 유지한다. 일치화 대상은 배포 경로·호스트 선택·공개 URL·Dagster 연결·버전 계약이다.
  호스트별 workspace/명령 제한 구현과 실제 이전 뒤 검증을 마쳐야 ADR-58 운영 전환을 완료할 수 있다.

## 2026-10-15 — C6c 보호 env 이름을 식별자 경계로만 맞춘다(오탐 수정)

- n150 재구축 t1015b가 배포 뒤 `validate_runtime_secret_isolation`에서 "a C6c credential leaks outside its exact environment path"로 멈췄다. 원인은 마지막 scalar 순회의 날 substring 검사(`name in text`)다 — pinvi-api의 `PINVI_KOR_TRAVEL_GEO_API_KEY`(PinVi 자신의 geo 키, #476 + PinVi ADR-075 — C6c 비밀이 아니다)가 보호 이름 `KOR_TRAVEL_GEO_API_KEY`(Map UI)를 품고 있어 누출로 오판했다.
- `contains_env_name(text, name)` 하나를 더해 이름은 `[A-Za-z0-9_]` 경계로만 맞춘다. 적용 4곳: `validate_current_map_ui_auth_runtime`·`validate_runtime_secret_isolation`의 scalar 순회, Map source 환경 계약의 `matching_names`와 추적 env_file 내용 검사. `NAME=`·`$NAME`·`${NAME:-}`·JSON 키·문장 속 단어는 그대로 잡는다. 비밀 **값** 검사와 정확 이름 비교는 바꾸지 않았다.
- 의도한 맞바꿈: 보호 이름을 **늘리기만 한** 이름(`<NAME>_FILE`, `${<NAME>_OLD}`, `PINVI_<NAME>`)은 이제 이름으로는 잡지 않는다. 그 값이 C6c 비밀이면 값 검사가 그대로 잡고, Map 설정은 `_FILE` 변형을 읽지 않는다.
- 테스트(`test_f1d_compose_contract.py`·`test_map_source_contract_files.py`): 바꾼 4곳마다 양성(늘린 이름 통과)·음성(`${NAME}`·`NAME=` 거부) 한 쌍. 양성은 그 자리를 날 substring으로 되돌린 돌연변이에서, 음성은 그 자리 검사를 끈 돌연변이에서 빨갛다. 값 누출 테스트는 값 검사를 끈 돌연변이에서 빨갛다. 배포·n150 반영은 이 PR 범위 밖이다.

## 2026-10-15 — n150 공용 workspace에서 geo 제외(소유자 결정)

- n150 geo code-server(`12503`)가 02:42Z 멈춘 뒤 공용 daemon·webserver가 geo location 미응답으로 unhealthy였다(운영자 preflight 차단).
- geo에 `host: odroid`를 두어 같은 잠정 파생으로 n150 `workspace.yaml`에서 뺐다 — 남는 것 concierge·map·pinvi, digest `4461abc13cce9c4f`. 소비자 origin 테스트의 geo 재정의는 군더더기로 빨개져 지웠다.
- geo Dagster는 2026-10-15부터 odroid의 plane에서 돈다(다른 세션이 odroid 자체 workspace에 02:52Z 합류 — Manager 밖, 호스트 측; 그 schedule·sensor는 지금 멈춤 상태). Manager의 odroid workspace 파생은 T-MGR-02. 배포·n150 반영은 이 PR 범위 밖이다.

## 2026-10-15 — `ktdctl dagster-plane converge`: 공용 plane만 설치 release render로 수렴(T-MGR-06j)

- #476 설치 뒤 n150 공용 daemon·webserver는 옛 workspace bind·옛 digest env로 남아 사라진 weather·transport code-server를 기다리며 unhealthy다. n150은 `rehearsal/rebuildable`이라 일반 `ensure`는 거부되고, plane을 고치는 재구축은 preflight가 plane unhealthy를 이유로 시작하지 않는다(소유자는 preflight 면제를 거절).
- 재구축의 plane 수렴 조각을 같은 lock(G, `_pinned_runtime_rebuild_environment_lock`)·같은 환경 계약(`assert_pinned_runtime_rebuild_allowed`)·같은 compose 호출(`up -d --no-deps <plane>`, `_recreate_shared_plane`로 재구축과 공유)로 따로 도는 명령을 더했다. 판정은 `_shared_plane_current`를 서비스별 이유로 펼친 `_shared_plane_drift`(같은 판정). ~~비밀 env 값은 싣지 않고 `_DIGEST` 16진 값만, 기다림은 300초 상한~~ — 아래 리뷰 반영 줄이 대체한다.
- 테스트 `backend/tests/test_dagster_plane_converge.py` 18건: plane 밖 서비스 미접촉·G 안에서만 compose·거부 환경 4종·lock 경합·pair 회전 대기·이중 발화·무연산·dry-run 무변경·healthy 실패 보고·CLI 플래그. 돌연변이 4종(gateway 추가, lock·환경 우회, 환경 검사 제거, 기다림 생략)이 모두 빨갛다.
- 적대 리뷰 2인(차단 없음) 반영: 기다림 상한을 render healthcheck에서 파생(daemon은 start_period 뒤 120초 간격이라 고정 300초는 정상 plane을 실패로 볼 수 있었다; 재리뷰 뒤 `start_period + (interval + timeout) × retries + 15초` → daemon 465초 — probe는 앞 probe가 끝난 뒤 interval을 쉬고 디스크 대기 중엔 timeout까지 걸린다). `--dry-run`은 늘 종료 코드 0이고 어느 결과든 health를 싣는다(JSON에 `health`·`remaining_drift` 항상), 무연산도 health를 보고 unhealthy면 종료 코드 2(`current_not_healthy`), drift 값 출력은 healthcheck가 이름으로 대조하는 파일 digest env만, healthcheck 없는 컨테이너는 즉시 실패. ADR-51에 G 위 진입점 NOTE.
- 배포·n150 실행은 이 PR 범위 밖이다(설치 뒤 `--dry-run` → `--confirm`).

## 2026-10-15 — odroid 이전 뒤 n150 소비자 origin·공용 workspace 잠정 정리(T-MGR-06i)

- 소유자가 geo·weather·transport를 odroid(`192.168.1.13`)로 옮기고 포트를 통일했다(geo `12501`·weather `12201`·transport API gateway `12301`). n150의 weather·transport 컨테이너는 멈췄다.
- n150에서 깨진 둘: (1) 소비자 env 기본값이 n150 loopback을 가리켰다 — R2 집합 8곳(geo 5 — pinvi-api geo 신설 포함·transport 1·weather 2 — pinvi-api 신설)을 odroid origin으로, weather는 n150 `all`에서 뺐다; (2) n150 공용 plane healthcheck는 모든 location SERVING을 요구하는데 workspace가 멈춘 weather `14106`·transport `14005`를 실었다 — `hosts:`+`host: odroid`와 workspace 파생의 default 호스트 필터로 둘을 뺐다(digest `fbd0eadc90829753`).
- 계획 모델(T-MGR-01a·01c·02·06)의 부분집합만 넣었다 — R1·R3·R4·`all` 필터·두 workspace 파일·Prometheus 타깃은 없다(ADR-58 "잠정 시행"). 배포·n150 반영은 이 PR 범위 밖이다.

## 2026-10-14 — Concierge 행정구역 재해결 lane 준비

- Concierge T-200의 `concierge/concierge_admin_region_refresh` job에 limit 1을 추가하고 lane 집합 계약을 갱신했다. 전체 location limit 2와 다른 테넌트 상한은 유지한다.
- instance 파일 변경의 재생성을 감지하도록 기존 7개 digest 선언을 동일 파일 SHA256으로 함께 회전했다. 기존 파일-환경 결박 테스트를 따른다.
- 독립 적대 리뷰 2인·관련 계약·live/UI 및 운영 설정 반영은 검증 중이다. 신규 job의 첫 운영 실행은 Geo 데이터 토큰/backfill과 Map 신뢰 규칙 배포 뒤에만 진행한다.

## 2026-10-14 — tick 조회 수정의 운영/live gate 완료

- 최신 main의 공용 PG lock 정책과 기록을 양쪽 모두 보존해 병합했다. 관련 계약 318 PASS, 실제 PG·Dagster 이미지 4 PASS 및 두 FULL source 리뷰 OPEN 0을 확인했다. source R3는 `25725af8`이고 핵심 함수 SHA256은 `8152a6f21038975cbe177153e04159fdd829b9e2844b424f41beb4edb6b5305c`다.
- 첫 운영 하니스는 remote 문자열의 구문 오류로 DDL 전에 실패했다. 문자열을 compile 확인 후 검토 함수만 Manager host lock 아래 적용해 50.559초에 인덱스 준비를 완료했다. 공유 3서비스 ID·health·restart 0·OOM false는 불변이며 PG/plane을 재생성하지 않았다.
- 실제 계획은 Index Scan이며 repeatable-read 최신 범위 검증에서 원래 조건의 단일 ID/tick body와 인덱스 flags를 확인했다. history 정렬을 강제한 비교 하니스의 outer timeout 25초는 실패로 보존한다.
- 적용 직후 GraphQL 표본은 timeout 2건 뒤 3건 정상, 후속 고정 표본 5건은 200/0.080~0.524초다. 후보 API summary ok, n150 native Chromium 전체 UI 90 PASS(0 skip/0 retry/0 flaky)를 확인했다. 초기 UI 71건 중 fixture 공개키 누락 1건은 own DB fixture 준비 후 단독 재검증과 전체 90건에서 통과했다.
- 이 단계는 Concierge의 실제 Geo 공개키 401이나 호스트 이전을 완료했다는 근거가 아니다. 새 Dagster host image의 정식 rollout과 장기 표본은 별도 운영 절차다. 원본 Codex worktree의 staged 변경은 보존했다.

## 2026-10-14 — tick 인덱스 R1 연결 대기 보강

독립 리뷰 B는 PostgreSQL handshake를 응답하지 않는 본인 loopback TCP fixture에서 새 연결이 SQL timeout 이전에 계속 대기하는 문제를 재현했다. 기존 R1 BLOCK을 보존하고 `connect_timeout=5`를 명시한다. 이미지 content tag와 focused 회귀 기대값을 함께 갱신한다. 수정 후보의 실제 blackhole·격리 이미지·운영/live/UI 및 재리뷰는 검증 중이다.

## 2026-10-13 — 공용 Dagster 센서 최신 tick 조회 병목 보강

- Concierge Track 1·2 live gate에서 전체 요약이 gateway timeout으로 실패했다. 저장소/활성 run 조회는 빠르지만 sensor tick과 daemon 최신 tick 조회는 metadata I/O를 오래 기다렸다. read-only 실행 계획은 `LIMIT 1`에서도 약 9,800행의 Bitmap Heap Scan·Sort를 보였다.
- 격리 PostgreSQL 16만 행의 같은 OR/최신 정렬 쿼리는 timestamp 정렬 인덱스 후 결과 ID 불변, Sort 제거, 25.058ms → 0.175ms였다. 이는 운영 p95 결과가 아니다.
- storage bootstrap에 쓰기를 막지 않는 `CREATE INDEX CONCURRENTLY`와 같은 정의의 invalid index 재진입 복구를 추가했다. 기존 이름의 다른 정의는 거부한다. 데이터 삭제·timeout 상향·tick 응답 축소는 하지 않는다. 단일 프로세스 bootstrap 뒤 기존 `exec dagster instance migrate` 흐름을 유지한다.
- 독립 적대 리뷰 2건·실제 PostgreSQL·운영 효과·live UI는 진행 중이다. 원본 Codex worktree의 다수 staged 변경은 보존하고 별도 깨끗한 worktree에서 구현했다.

## 2026-10-13 — 공용 PostgreSQL `max_locks_per_transaction` 64 → 256 (공유 lock table 넘침 stopgap)

- **증상**: 2026-10-12 09:25Z부터 `kor-travel-shared-postgres`(PG 16)가 `out of shared memory`를 냈다(26시간 3,160건 +
  새 연결 FATAL 178건). 멈춘 Map curation finalize(`feature.finalize_provider_curation_root`, root `97ac4e01…`)가 한
  트랜잭션에서 feature별 `pg_advisory_xact_lock` 약 11,820개를 잡고 30초마다 재시도되며 공유 lock table(기본 64 ×
  MaxBackends 122 = 7,808슬롯)을 넘겼다. 3,160건 중 2,789건은 finalize 자신이고 다른 테넌트에 닿은 것은 약 10건 중 1건이다 —
  간헐적이지만 cluster 전역이다. 12:59:54Z 조정자가 Map `feature_operation_reconciliation_sensor`(30초 재시도기)를 멈춰
  루프는 재기동 없이 멎었다 — 재생성은 급하지 않고, 재생성 뒤 그 sensor를 다시 켠다.
- **변경**: compose `command:`에 `-c max_locks_per_transaction=256`(31,232슬롯, 공유 메모리 약 +7.5~8 MB, lock table 전체 약
  10.6 MB; main segment는 anonymous mmap이라 `shm_size`와 무관). 다른 튜닝과 같이 compose 리터럴이 정본이고(ADR-53 D4),
  ADR-58 결정 8 ⅰ·T-MGR-03에 "env 파생하지 않고 두 호스트 같은 리터럴"로 적었다. C6c 허용 목록
  `_POSTGRES_ALLOWED_COMMAND_SETTINGS`에 이름을 더하고 그 주석을 고쳤다(정본 서버는 이제 공용 instance 하나). 256은 큰 finalize가
  한 번에 하나라는 전제다 — Map 등산로(57k)·MOIS bulk는 Map `fix/bulk-curation-locks`(#1319, 묶음 단위 lock) 뒤에 돌린다.
  ADR은 두지 않았다(D4 목록에 한 줄).
- **테스트**: D4 정확 목록에 한 줄. `test_f1d_compose_contract.py::test_the_canonical_shared_postgres_runtime_shape_passes`에
  허용 목록 밖 GUC(`max_pred_locks_per_transaction`) 대조군을 더했다 — raw compose를 C6c 검사기에 그대로 통과시키므로 허용
  목록에서 이름을 빼면 빨강(확인). 첫 판의 "슬롯 ≥ 2 × 11,820" 테스트는 한 사건의 숫자에 결박한 것이라 리뷰 반영으로 지우고
  근거는 onboarding §6.1 C10 산문으로 옮겼다. `bindings.md` B-10 등록.
- **문서 줄 번호**: compose에 8줄이 들어가 `:283` 뒤를 가리키던 ADR-58·T-MGR-*·bindings·docker-management·onboarding·ports·
  platform-topology·prod-deployment의 compose 줄 참조를 +8 했다(튜닝 블록 `:265-283` → `:265-291`).
- **반영(머지 뒤, 별개 창)**: 절차는 PR #471 코멘트. 설치는 공용 서비스의 compose config hash를 바꿔 재생성을 무장한다 —
  설치와 재생성 사이에 `--no-deps` 없는 `up`을 돌리지 않는다. 재생성은 호스트에서 수동 `CHECKPOINT` 뒤
  `up -d --no-deps --force-recreate kor-travel-shared-postgres`(production `ensure`는 거부된다).

## 2026-10-13 — Track 2: odroid 다중 호스트 설계 ADR-58(proposed)·문서 반영·`decisions.md` 아카이브 분리

- 소유자 지시("설계와 각 프로젝트 문서 수정해서 코딩을 할 수 있게 준비하고 각각 PR 머지까지 진행")에 따른 **문서만**의 변경이다.
  코드·compose·config·`.env.example`·테스트는 바뀌지 않았다. 설계 정본은 Track 2 설계 최종본(저장소 밖; 3차 적대 리뷰 6건과
  2026-10-13 odroid 실측 반영본)이고, 이 저장소에는 결정만 ADR-58로 옮겼다.
- **커밋 ① `docs/decisions.md` 아카이브 분리**: 파일이 359,272 B로 에이전트 read 한도(256 KB)를 넘어 ADR-1~40(2,524줄)을
  `docs/decisions-archive-01.md`로 **byte 그대로** 옮기고 상단에 번호·제목·상태·파일 인덱스 표를 두었다. 분리 전후 `## ADR-` 제목
  집합 57개가 같음을 스크립트로 대조했다(본 파일 17 + 아카이브 40). 저장소 안에 `decisions.md#anchor` 링크는 0건이라 링크 갱신은
  없다. 분리 뒤 `decisions.md`는 186,825 B(ADR-58·2차 리뷰 반영 포함 239,295 B — 한도 안, 상단 "다음 분리 규칙" 참조).
- **커밋 ② ADR-58(proposed)** — 두 번째 Docker 호스트 odroid(`192.168.1.13`): registry `hosts:` + target `host:`(tenant 단일/infra
  `all`, 컨테이너 host-local 합집합), 호스트마다 같은 Manager(`KTDM_HOST` 자기 식별, Manager 간 SSH 없음), 호스트당 Dagster plane·
  PG(ADR-54·47의 "하나"를 호스트 단위로 범위 명시), 파생 규칙 R1~R7(R7: tenant 간 `depends_on` 금지 — `map-api → geo-api`
  `docker-compose.yml:1527` 삭제), 파생 표면별 기제(런타임 vs 커밋 파생물 — compose는 registry를 읽지 못한다 `compose_service.py:3154-3158`),
  host 플립 = workspace 합류(`workspace.{n150,odroid}.yaml` + compose `${KTDM_HOST:-n150}` 보간; 설치 시 렌더는 ADR-51로 기각),
  `dagster.yaml` 한 벌 + location 상한 T-MGR-02 1회(instance digest 리터럴 7곳 → anchor), PG 이미지 변수(`imresamu` arm64)·튜닝 env
  파생·OOM 희생자(`oom_score_adj` PG -800)·**memswap 정책**(odroid cgroup v1 swap accounting on 실측), 내용 해시 tag에 arch 없음(레지스트리
  선결), offbox odroid→n150 push forced-command, 관측 (b) 중앙 Prometheus + federate 1단계, Manager 범용성 원칙(리터럴 결박 대신
  env·rendered 모델 파생 + 효과 검사). Dagster (b)·Manager (1)/(3)·설치 시 렌더의 기각 근거와 열린 결정(§14 번호)을 함께 적었다.
- 설계 인용과 head(`094d397`)의 차이를 고쳐 썼다: Map→transport env는 `:1732`가 아니라 **`:1736`**이고 변수명은
  `KOR_TRAVEL_MAP_KOR_TRAVEL_TRANSPORT_BASE_URL`(같은 이름의 `${…:-}` 보간); PinVi ETL weather는 `:2128`이 아니라 **`:2134`**(리터럴);
  instance digest 리터럴은 "8곳"이 아니라 **7곳**(`:820,890,1365,1705,2120,2434,2830`); weather cs 자원 제한은 `:2874-2877`,
  `mem_swappiness`는 `:2875,2980,3066`; readiness 테스트의 `compose version` 호출은 `test_compose_readiness_integration.py:78`.
  `test_f1d_compose_contract.py:724`가 "Compose v2/v5 bind 차이"를 안다는 설계 문장은 head에서 그 자리를 찾지 못해 인용하지 않았다.
  **1차 리뷰(두 리뷰어, 22건) 반영으로 더 고친 것**: ADR 결정 3의 compute log 근거는 `dagster.yaml:64-69`(run tag 주석)가 아니라
  **`:38-42`**(`LocalComputeLogManager`), 결정 7의 location 상한 근거는 `:100-117`(테넌트 안 상한)이 아니라 **`:57-94`**(`dagster/code_location`
  항목 `:73-92`) — 둘 다 설계 본문에서 옮겨온 drift; S6 geo context `:1075,2395` 보강; S9(transport 몫) 행 추가; ADR-53 설명 오기
  (튜닝 리터럴 → Map 두 DB 이전)와 결정 1의 교차 참조(결정 7 → 결정 4 R7) 정정. **설계와 다르게 둔 것**: `mem_limit`는 호스트별
  값(odroid PG 4g / n150 없음 — 설계 §5.3 표대로)이고 두 호스트 동일한 것은 `oom_score_adj`·memswap **규칙**뿐임을 결정 8·onboarding
  §11·T-MGR-03에 명시(설계 T-MGR-03과 1차 문서가 PG 4g를 n150에도 리터럴로 읽히게 적고 있었다); transport code-server의
  memswap/mem_limit은 transport 저장소 compose의 몫으로 분리(Manager compose에 그 서비스가 없다, `config/docker-targets.yml:671-`);
  concierge 두 서비스(`:1296,:1339` `mem_limit 2g`)가 memswap 규칙에 함께 걸린다는 n150 부작용을 T-MGR-03에 적었다; NTP ⑤
  `After=time-sync.target` drop-in을 §9.1 1-④에서 **11(Manager 설치 뒤)**로 옮김(설계 §11.2 2단계 순서와 같게 — `ktdm-backend.service`가
  설치 뒤에야 존재); 설계 §11.2 전체 순서표(0~11)를 §9.2 머리에 옮겨 §5·§9.4·§9.6·T-OPS가 그 번호를 쓰게 했다(종전 "transport 5"는
  저장소에 없는 번호였다); 설계 내부 절 번호(`§3.2 조건`·`§11.5`)를 ADR 결정 13·`prod-deployment.md` §9.6 포인터로 바꾸고 접두 규칙
  ("설계 §x.y")을 ADR 머리에 적었다. **열린 결정 2건 추가(§14-29·30)**: odroid 대시보드 `12905`(설계 §4.3 표대로면 `12901`이 n150만
  허용이라 대시보드가 자기 API에 닿지 못한다 — 추천 (가) backend만), 호스트 래퍼 스크립트 정본 위치(설계 §7.6·§15가 ADR 항목으로
  들었으나 빠져 있었다 — 추천 odroid 홈 사본). 그 밖에 `deploy-prod.sh`(transport T-TRN-01 예정, 아직 없음)·transport 백업 cron(§14-7
  추천값) 표시, `KTDM_DATA_SOURCE_DEVICE`를 `findmnt` 실측 placeholder로, ports.md "주소를 적지 않는다" 선언을 "예시·파생값"으로,
  platform-topology §3에 `hosts:` 스키마 단락, 인덱스 ADR-10/35/37 상태 칸 요약, 기준 리비전을 `094d397`로 통일, T-OPS-02/03 분리,
  `decisions.md` 다음 분리 규칙(200 KB 초과 시 ADR-41~50 → `decisions-archive-02.md`; archive-01은 184,575 B라 ADR-41~50 64,172 B를
  받아도 248,747 B로 한도 안이지만 "아카이브 ≤ 200 KB" 규칙과 현행 결정 인용 때문에 받지 않는다 — 1차 반영 보고의 "≈90 KB·256 KB
  초과"는 수치 오류였고 2차 리뷰가 잡았다)과 `journal.md` 분리(774 KB)를 T-MGR-07에 남김 — 이 PR에서는 하지 않는다(범위: 계획된
  ADR-1~40 분리 + ADR-58).
- **2차 리뷰(두 리뷰어, HIGH 2·MED 8·LOW 13) 반영** — 전부 반영, 기각 0(수치 정정 1건은 위). ① **R2 geo consumer 기본값은 compose에
  4곳**(`:1582` map-api·`:1727` map code-server·`:1819`/`:1926` legacy webserver/daemon)인데 `:1582` 한 곳으로 세고 있었다 — geo 플립이
  `:1582`만 바꾸면 code-server가 loopback에 남아 모든 geocode run이 connection refused가 된다. R2를 줄 번호 열거에서 **규칙**("형제 포트를
  기본값에 가진 모든 compose env, legacy profile 포함 — 테스트가 렌더를 스캔")으로 바꾸고 ADR 결정 4·5, bindings B-6, docker-management §3.2,
  platform-topology §9, T-MGR-01c·06을 같은 7곳 집합으로 맞췄다. ② **geo 확장 4종의 생성 주체 공백**: onboarding §11이 "db-init이
  만든다"고 적었으나 head db-init-geo는 확장을 만들지 않는다(`docker-compose.yml:374-383` — cutover pg_restore 전제; 유일한
  `CREATE EXTENSION`은 concierge `:363`). odroid fresh 경로에는 pg_restore가 없고 app role은 NOSUPERUSER라 T-MGR-03이 db-init-geo에
  `x_extension` 스키마 + 확장 4종 `IF NOT EXISTS`를 더하는 것으로 결정 3에 넣고 §9.2 8b에 `\dx` 게이트를 두었다(설계 §5.4의 drift).
  ③ **connlimit 15/10/10은 compose·실측 어디에도 없다**(`CONNECTION LIMIT`은 dagster 45뿐 `:718,720`; fact base "app roles unlimited") —
  설계 §5.4의 값이었고 ADR·onboarding·platform-topology에서 걷어냈다(odroid도 db-init 그대로 무제한). ④ n150 렌더 **허용 diff 목록을 ADR
  결정 1에 단일 정본(①~⑨)**으로 두고 결과·후속·§9.2-1·T-MGR-01b/01c/01d/02/03이 그것을 가리키게 했다 — 빠져 있던 pinvi-api env +1,
  workspace bind source 2줄, PG `-c` 키 6개(n150 compose에 없는 키 — 기본값 = PG 16 서버 기본값, 효과 0), db-init-geo 확장 줄을 포함.
  ⑤ odroid에서 transport role/DB one-shot을 돌릴 명령 경로가 없었다(`kor-travel-shared-db-init-transport` `:580`은 어느 target service도
  `init_steps`도 아님) → §9.2 4a′ `docker compose run --rm --no-deps …` 명시, 3단계는 `dagster_shared`만 생성으로 정정, onboarding §11에
  target별 실행 시점. ⑥ §5 "stop 상태에서 공개 host 200" 모순 → 내부 consumer run 게이트 뒤 backend 전환, 그 뒤 공개 200. ⑦ 원격
  `status` probe를 효과 기반 하나로: `http(s)://` 전부 probe, `up`/`down`/`unreachable`, registry에 방화벽 필드 없음(HAProxy 전용 포트의
  `unreachable`은 정상). ⑧ §9 머리·T-OPS-01: §9.1-0~7은 지금 가능, 8 이후는 T-MGR-01a~05 머지 뒤. LOW: S3 "7개 target" → 6개(service
  이름/containers 키 구분), S4 "로컬 존재 검사" → 절대 경로·정규화만(`registry.py:942-972`; 존재는 `--check-coordinates` 옵트인
  `cli.py:1722`)과 R5 결박, `max_connections`는 compose에 없음(추가 안 함), 14103을 ports.md weather 행에 등록·§10.1 code-server metrics로
  정정, `dagster.yaml:73-94`·`:137` 주석 geo 누락(T-MGR-02), NOPASSWD/비밀번호 SSH 반쪽 상태(§9.1-3을 0 다음 권장), fio 경로 순서,
  4b 게이트 `targets validate --json` 복원, Map fail-open 근거(`app.py:700`·설계 `settings.py:164-176`), §9.5 주소·§9.1-7 열린 결정 표기,
  tasks 의존 필드(01d/03/05 병렬·04→01a·07→01a~05), journal 수치.
- **odroid 상태는 2026-10-13 03:4xZ 소유자 처리 결과로 적었다**(설계 본문의 "sudo 비밀번호 요구·ProxyJump 필수"는 낡은 상태):
  WSL 직접 키 로그인 가능(WSL Docker 잔재 네트워크가 `.13`을 가렸던 것 — 제거), NOPASSWD sudo·docker 그룹·NTP 동기 **완료**;
  timesyncd 부팅 순서 사이클 영속화(drop-in)·compose v2/buildx·방화벽·fstab bind·swapfile **미완**. docker 그룹 추가는 설계
  §11.1-3(c)가 권하지 않던 것이지만 소유자가 했으므로 완료로 기록하고 운영 경로(root systemd)에 영향 없음을 적었다.
- 문서 반영(전부 "(계획 — ADR-58 proposed, 미구현)" 표시, 현황 서술은 그대로): `platform-topology.md` §2 호스트 차원·§4 호스트당 PG·
  §5 호스트당 plane·§7 플립 PR 절차·§8 단계 8·§9 정본 행 3개·**새 §10**(odroid 배치표·envelope 실측·완료/미완·Track 1 관계);
  `ports.md` "호스트 규칙"(포트 동일·호스트만 `.13`, 점유 포트 × 우리 집합 충돌 0 — TCP+UDP, node_exporter 후보 `12106`, plane별
  공개 host, odroid 방화벽 집합 (가)); `prod-deployment.md` §2 odroid 전제(현지 wheelhouse·현지 빌드·compose v2/buildx)·§5 backend
  전환 포인터·**새 §9**(초기화 상태와 남은 순서·플립 PR 배포 절차·재배포·HAProxy 전환표·체크리스트·n150 해체); `docker-management.md`
  **§3.2**(`KTDM_HOST`·운영 모드 판정·R4 표·`remote(not probed)`·R2·R7·프리플라이트·`--json` 초안); `shared-postgres-onboarding.md`
  **§11**(odroid instance — `ensure dagster`가 PG, imresamu, 튜닝 env, 메모리 정책·drill, 초기 적재, 백업); `architecture.md` §2.1
  호스트 프로필 단락; `bindings.md` B-5~B-9(계획 — 테스트 이름은 각 T에서 확정, 존재하는 테스트 파일만 코드 폰트)·U-2(교차 비밀 2개);
  `tasks.md` T-MGR-01a~07·T-OPS-01~03(수용 기준·수정 파일·의존·규모; `.env.example` 키는 여기에).
- 교차 저장소 번호(같은 설계): transport ADR-014, geo ADR-070, Map ADR-110, concierge ADR-50(Track 1 문서 geo ADR-069·Map ADR-109·
  concierge ADR-49·transport T-045는 이미 main). 다음 한 작업: **T-MGR-01a**(선행: 소유자 결정 §14-9 로컬 체크아웃을 origin/main으로,
  n150 선행 실측 §14-1).

## 2026-10-13 — Map 날씨 env 잔여 점검과 퇴역 접두 가드 확장(Map ADR-104/105)

- 소유자 승인 정리: Map이 날씨를 kor-travel-weather에 넘겼으므로(Map ADR-104/105) Manager가 Map 서비스에
  주던 KMA/AirKorea/weather env를 지우려 했다. 점검해 보니 **compose·`.env.example`·C6c·fixture에 지울 것이 없다.**
  Map Dagster 세 서비스의 `KOR_TRAVEL_MAP_KMA_WEATHER_MAX_GRIDS_PER_RUN`·`…_EXTRA_POINTS`(원천
  `KOR_TRAVEL_MAP_DOCKER_KMA_*`)는 #452(`b083f2a`, 2026-10-03)가 이미 지웠다. 현재 Map 서비스 블록에는
  `KMA`·`AIRKOREA`·`WEATHER`가 든 키도 보간 원천도 없다.
- Map API의 `docker/api-entrypoint.sh` `removed_provider_keys`(`KOR_TRAVEL_MAP_API_KMA_*`·`…_API_AIRKOREA_*` 등)는
  Manager compose가 건드린 적이 없다 — #452가 지운 이름은 API가 아니라 Dagster 쪽이었고 API 거부 목록에도 없다.
  C6c `_FORBIDDEN_MAP_API_PROVIDER_ENV_NAMES`는 그 거부 목록의 거울이라 그대로 둔다(2026-10-02 판단과 같다).
- 남는 키: `KOR_TRAVEL_MAP_DATA_GO_KR_SERVICE_KEY`(Map `settings.data_go_kr_service_key` — datagokr/krheritage/MOIS가
  아직 쓴다), `KOR_TRAVEL_MAP_SEOUL_OPEN_DATA_API_KEY`(날씨 아님), weather 자신의 `KOR_TRAVEL_WEATHER_*`(KMA·AirKorea 포함).
- 되살아남 방지: `test_docker_service_config.py`의 퇴역 접두 검사(옛 `test_retired_map_opinet_krex_settings_are_gone`
  → `test_retired_map_provider_settings_are_gone`)에 `KOR_TRAVEL_MAP_KMA_`·`KOR_TRAVEL_MAP_DOCKER_KMA_`·
  `KOR_TRAVEL_MAP_AIRKOREA_`를 더하고, environment **키**뿐 아니라 값의 `${...}` **보간 원천**도 센다(#452가 지운 원천
  이름은 키 검사로는 못 잡는다). 원천을 하나도 못 보면 실패하는 하한을 붙였다. RED: 키 재삽입·원천만 재삽입 두 변형이
  각각 실패, 원복 뒤 통과.
- compose·C6c 정본 행·fixture가 바뀌지 않으므로 fingerprint·pin rebind·C6c generation 변화는 없다.

## 2026-10-12 — Map MOIS 원천 SQLite를 named volume으로(Map ADR-108 짝)

- Map MOIS 재개형 적재(Map 브랜치 `feat/mois-chunked-resumable-load`, ADR-108)의 짝이다. `kor-travel-map-dagster-code-server`가
  원천 SQLite를 `/tmp/mois_source.db`(컨테이너 overlay — 재생성마다 소실, root 디스크 압박)에서 internal named volume
  `kor-travel-map-mois-source`로 옮긴다. 경로 env와 mount target은 변수 `KOR_TRAVEL_MAP_DOCKER_MOIS_SOURCE_DIR` 하나에서
  나온다(기본 `/opt/dagster/state/mois` — Map 이미지가 appuser 소유로 만드는 자리). 옛 `..._MOIS_SOURCE_DB_PATH` 변수는 버린다.
- 규칙 테스트 `test_map_mois_source_volume.py`: env를 받는 활성 서비스를 유도하고, 경로 디렉터리가 같은 서비스의 named
  volume target과 같은 표현식인지, volume 정의에 `name`·`external`·`driver_opts`가 없는지 본다.
- 이 저장소의 첫 top-level named volume이라 F1D 테스트의 `_compose_fragment`가 그것을 몰랐다(service·secret만 복사 → 정본
  service가 "named volume is undeclared"로 거부, 39건). fragment가 선택 service의 mount source에서 참조 volume을 유도해
  함께 옮기게 했다(`_carry_referenced_named_volumes`). n150 실측: 관련 세 파일 300 passed(실제 `docker compose config`
  해석 포함), 전체는 docker CLI 없는 컨테이너에서 main과 실패 집합 동일(14건, 전부 docker CLI 필요) + 새 2건 통과.
- 설치 순서: 새 디렉터리를 가진 Map pair 회전 → 이 compose 설치 → `mois_localdata_source_sync` 1회. n150 설치는 하지 않았다.

## 2026-10-08 — weather Web을 host 포트 `12205`로(ADR-57)

- 소유자 지시: OPNsense HAProxy의 weather backend(`192.168.1.14:12205`)는 그대로 두고 weather Web을 그 포트에 직접 붙인다. `12205`는 ADR-48이 Grafana를 `12104`로 옮기며 비운 자리다(n150 `ss -ltn` 실측: `12205` 미사용, Grafana `12104`, weather Web `14105`; Manager `.env`에 `KOR_TRAVEL_WEATHER_WEB_PORT` 재정의 없음).
- host 모드에서는 `ports:`가 버려지고 이미지 CMD가 `--port 14105`를 굽는다 — `kor-travel-weather-web`에 같은 모양의 `command:`를 두고 `--port ${KOR_TRAVEL_WEATHER_WEB_PORT:-12205}`로 넘긴다. `ports:`·registry `connection`/`expected_ports`·weather API CORS 기본 origin이 같은 변수/값을 따른다. `docker compose config`로 기본값과 변수 재정의(`13999`) 둘 다 command·ports·CORS에 풀리는 것을 확인했다.
- 이미지에 HEALTHCHECK가 없고(n150 실측 `null`), Manager 안에서 weather Web 포트를 probe하는 healthcheck·smoke·C6c 검사는 없다(`dagster-shared-cutover.sh`는 컨테이너 안 파일만 본다).
- 문서: `ports.md`(weather Web 대역 예외 절), `docker-management.md`, `decisions.md` ADR-57(+ADR-47의 "포트 재배정 안 함"에 Web만 superseded 표시). n150 재배포는 하지 않았다.

## 2026-10-07 — C6c `env_file` 판정을 loader 교집합에서 파생(ADR-56)

- `KOR_TRAVEL_CONCIERGE_REPO_DIR`가 다시 켜지자 모든 Map/PinVi pinned 재구축이 `prebuild_snapshot`에서 "env_file leaks C6c data for kor-travel-concierge-api"로 거부됐다. Concierge `.env`가 공유 VWorld key와 Concierge UI auth 세 값을 Manager `.env`와 같은 값으로 담기 때문이다.
- 누출 집합을 `env_file` 경로마다 원본 compose에서 파생한다: 모든 loader가 받는 값의 교집합 + 파일을 읽지 않는 가족 서비스(UI)만 받는 가족 전용 값 + `NEXT_PUBLIC_*` 공개 값. 모호한 가족(뿌리 둘, C6c 보호 서비스 포함)은 fail-closed, 내용은 percent-decoding해서도 본다.
- 적대 리뷰 MED-1(첫 판의 가족 합집합은 code server만 받는 공유 Dagster password를 MCP에게 흘린다)과 LOW 1~4를 반영했다. RED: 현재 head에서 Dagster password 3건·percent-encoded DSN 1건이 통과했다. GREEN 뒤 교집합을 합집합으로 바꾸는 mutation에서 4건 RED.
- n150 운영 파일 read-only 실측(키 이름만): 설치된 compose와 실제 Concierge `.env`는 통과, 같은 `.env`에 공유 Dagster password를 메모리에서 더하면 거부. 허용 값 6개(55개 중).

## 2026-10-07 — Concierge 운영 설치·backend 전환 검증 완료

- 두 독립 적대 리뷰·관련 53 tests/Ruff·CI를 통과한 PR #464를 머지했다. root 소유 source clone과 offline wheelhouse로 머지 커밋 `42ffc553`을 trusted installer에 적용하고 backend health를 확인했다. 기존 rehearsal/rebuildable 분류와 다른 앱의 배포 상태는 유지했다.
- Concierge·shared metadata DB 백업과 이전 소스·이미지 복구 지점 확보 후 old APScheduler 중지·drain, 앱 migration `20261006_0030`, canonical C6c의 네 서비스 재생성 및 공유 storage migrate·plane 갱신을 수행했다. Concierge CLI로 `dagster / generation 1` 전환을 완료했다.
- 실제 native/domain 성공·실패, UI 재시작 lineage와 동일 입력 재실패, 같은 batch lane 후속 성공을 확인했다. 검증 seed는 외부 provider를 호출하지 않는다. 세 sensor tick·공유 plane health, code server UID10001·2GiB 및 API/MCP SDK 부재를 확인했다.
- 공개/LAN 인증 및 N150 공개 Chromium 3 live E2E를 통과했다. Basic 인증 미주입·목록 제외 seed의 초기 하니스 실패 원문을 보존하고 조건 보정 후 다시 실행했다. 다른 다섯 앱의 기존 컨테이너 ID/health와 종료 시 domain pending/running 0을 확인했다. 테스트 실패 attention만 확인 처리하고 native/domain 이력·복구 지점은 보존했다.
- 운영 강제 종료·timeout·cancel drill과 실제 Whisper 최대 RSS·유료 provider 평가는 이번 운영 배포 검증에 포함하지 않았다. 접속·인증값·dump·상세 실행 증거는 비공개 기록에만 둔다.

## 2026-10-07 — Concierge 운영 전환 준비와 공식 재생성 경로 보강

- `compose-boundary activate-concierge`의 C6c 고정 projection/recreate allowlist를 기본 shared-only Dagster code server로 맞췄다. legacy profile의 APScheduler는 자동 재기동하지 않는다.
- 실제 registry runtime 집합과 allowlist 동등성, canonical Compose projection 및 공식 activate 명령의 exact service set을 회귀한다. 관련 Linux backend 53건과 Ruff를 통과했다.
- 독립 리뷰에서 발견한 배포 가이드의 scheduler 잔존 문구를 수정했다. 운영 전환은 DB 백업·기존 실행자 중지/drain·migration·generation CLI와 공개 UI 로그인 검증을 거친다. 이 기록 시점에는 실제 backend 전환을 아직 실행하지 않았다.

## 2026-10-06: Concierge shared-only Dagster family 추가

- `conc` 기본 runtime을 code server로 전환하고 기존 APScheduler는 명시적 legacy profile로 보존했다(ADR-55). 공유 workspace/digest·instance readonly bind·location2/job1 cap과 canonical health/reaper를 적용했다.
- own/partial legacy 누락은 계속 거부한다. Map/PinVi pinned fingerprint는 새 Compose 서비스의 관측 두 필드만 추가하며 기존 필드를 보존했다.
- backend 전체 2632 PASS/7 SKIP, frontend type-check/build, 전체 Ruff 통과. 독립 적대 리뷰에서 공유 계약을 검토했다. 앱의 lane starvation 반례는 Concierge에서 수정한다.
- Concierge 격리 native/Docker/N150 UI로 queue·cgroup·child load·incarnation reaper를 확인했다. 기존 운영 서비스와 DB는 변경하지 않았으며 실제 Concierge drain/backend 전환·운영 설치는 별도 창이다.

## 2026-10-04 — 옛 프로젝트별 Dagster 메타DB 의존 제거(4단계 사고 후속)

2026-10-03 22:51Z, 4단계가 옛 메타DB 다섯(`kor_travel_map_dagster`·`pinvi_dagster`·`kor_travel_geo_dagster`·
`kor_travel_weather_dagster`·`kor_travel_transport_dagster`)을 `ALLOW_CONNECTIONS false`로 막은 뒤 같은 pair
pinned 재구축이 Map·PinVi를 멈추고 `kor-travel-map-dagster-storage-migrate`에서
`dagster_storage_database_unavailable`로 죽었다(운영 몇 분 중단, 연결 재허용으로 복구). 같은 pair가 수렴하지
못한 것은 `deploy-status.json`의 `map_dagster` head를 막힌 DB에서 읽지 못해서다.

Manager가 옛 메타DB에 닿는 자리를 모두 지웠다. pinned 재구축은 Map application·PinVi 두 DB만 다룬다(옛 Map
storage migrate·storage head·metadata role/DB init·R4의 Dagster DB·`--restart` drop 제거). 옛 상태 파일의
`map_dagster` 항목은 읽을 때 버린다. compose는 옛 Map storage migrate 서비스와 code-server·`legacy-dagster`
정의의 옛 metadata URL env를 지웠고, db-init 넷은 옛 DB를 만들거나 확인하거나 grant하지 않는다. 백업 role
`geo_dagster`·`map_dagster`·`transport_dagster`를 지웠다. C6c 보호 집합에서 옛 Map storage migrate와 옛
metadata URL 행, PinVi Dagster storage URL 검사기를 뺐다. 남은 결합은 Map 저장소 하나다 — Map의
`postgres-role-bootstrap.sh`가 metadata env 넷을 문자열로 요구하므로 Map role bootstrap만 그 넷을 받는다(접속
없음). 되돌리기(per-project Dagster)는 지원하지 않는다(소유자 결정).

회귀 방지 `backend/tests/test_old_dagster_meta_db_retired.py`는 기본 profile·재구축 one-shot·init step 서비스,
db-init, 꺼진 profile의 `:?` 요구, 재구축 DB role, 백업 role을 본다 — 이 변경 전 트리에서 7개 모두 빨갛다. 실
PostgreSQL 통합 테스트는 막힌 모양의 옛 메타DB를 심고 리셋·격리가 그 oid·ACL·`datallowconn`을 건드리지 않는지
본다. 수렴은 상태 파일이 `committed`일 때만이다 — n150의 지금 상태(`in_progress`, 실패 뒤 손으로 `docker start`)에서
다음 재구축은 Map·PinVi를 멈추는 전체 경로이므로 디스크 대기가 낮은 창의 짧은 중단으로 잡고, 실패하면 다시 만들어진
컨테이너를 `docker start`로 올린다. 설치는 env가 바뀐 code-server 넷을 다시 만든다 — `ensure`와 재구축은 하나씩, 진행
중인 run이 없을 때만. 안전한 순서: 이 release 설치 → 같은 pair 재구축(`committed`면 `converged`, 아니면 전체 경로)으로
`committed` 상태 파일 확보 → crontab의 옛 백업 두 줄 삭제 → 옛 메타DB 차단 → 30일 뒤 DROP(platform-topology.md §7).


## 2026-10-03 — Concierge 스케줄러 종료 유예와 자원 상한

Concierge 앱의 SIGTERM 정리·작업 재투입·전사 프로세스 격리에 맞춰 운영 Compose의
스케줄러에 `init: true`, 종료 유예 180초, 메모리 상한 2GiB·예약 512MiB, CPU 상한 2개를
적용했다. 운영자가 재생성해도 자원 설정이 유지되도록 정본 서비스 정의에 넣었다.
종료 유예는 앱의 작업 완료 대기 20초와 진행 중 기본 LLM HTTP 제한 120초 뒤에 DB·자식
정리를 할 여유를 둔다. 모델 프로세스의 소프트 상한과 신규 claim 보류는 앱이 담당한다.

변경은 Concierge 스케줄러 한 서비스의 여섯 필드에 한정한다. 다른 서비스·공용 DB의
설정과 데이터는 변경하지 않는다. 신호·메모리·재투입 회귀 검증은 Concierge 저장소의
실제 Linux 프로세스 및 별도 PostgreSQL 테스트로 확인한다.


## 2026-09-04 — Concierge/Grafana 실행불가 원인 규명, kor-travel-weather를 관리 목록에 추가, 메뉴 글꼴 버그 수정

Concierge MCP·Grafana가 "실행 안 됨"으로 보고된 근본 원인은 코드 결함이 아니라
`.env` 완전성이었다 — `docker compose`는 요청한 서비스와 무관하게 파일 전체를
interpolate하므로, Map/PinVi 쪽의 `${VAR:?...}` 하나만 비어 있어도 Grafana(자체
필수 변수 0개)조차 못 띄운다. 로컬 `.env`가 Concierge/Map/PinVi 구간을 채운 적이
없었던 것으로 확인했다(`docs/docker-management.md` 3.1에 이 함정을 기록). 별개로
Grafana의 Prometheus datasource provisioning(`config/grafana/provisioning/datasources/prometheus.yml`)이
host 네트워크 전환 이전의 `http://prometheus:9090`을 그대로 쓰고 있어 `127.0.0.1:12401`로
고쳤다 — 대시보드가 없어 지금까지 드러나지 않았을 뿐 실제 버그였다.

`kor-travel-weather`(독립 sibling, KMA/AirKorea 날씨 데이터 플랫폼)를 새 `weather`
target으로 등록했다. 원본 compose.yaml은 bridge 네트워크 DNS를 쓰므로 이 저장소의
host 네트워크 규칙에 맞춰 모든 내부 참조를 `127.0.0.1:<포트>`로 옮겼고, dagster
원본 webserver는 host 모드에서 dagster-gateway의 외부 포트(14102)와 겹쳐 내부 전용
`14106`으로 재배치했다. dagster-gateway의 nginx conf와 자체 Prometheus scrape
config는 bridge DNS를 하드코딩하고 있어 `config/weather/`의 host 모드 override
파일로 컨테이너 기동 시점에 덮어쓴다(원본 sibling 저장소는 건드리지 않음, Grafana
datasource provisioning과 같은 패턴).

메뉴 글꼴 불일치는 두 개의 별개 CSS 버그였다: (1) `.nav-button { font: inherit }`가
`.nav-link`의 `font-size: 0.75rem`과 동일 specificity·더 늦은 source order라 캐스케이드에서
이겨, 버튼 기반 메뉴 항목(운영 도구 그룹, 시스템 그룹, 사이드바 하단 로그아웃)만
브라우저 기본 버튼 글꼴 크기로 커졌다 — `font-family: inherit`으로 좁혀 해결.
(2) `.nav-title`이 `--font-sans`와 같은 폰트 3개를 다른 우선순위로 나열한
`--font-display`를 썼는데 실제로 로드되는 웹폰트가 하나도 없어 OS 설치 폰트에 따라
그룹 헤더만 다른 글꼴로 보일 수 있었다 — `--font-sans`로 통일(상속 삭제).

세 가지 모두 실제 컨테이너를 기동해 live로 검증했다: weather 7개 서비스 전부
healthy(Prometheus가 api·dagster 두 scrape target 모두 `up`), Concierge 5개
컨테이너 전부 기동(API/MCP/Scheduler/UI, `db-init` 성공 종료), Grafana datasource
health API가 `"Successfully queried the Prometheus API."`, 메뉴 글꼴은 컴파일된
CSS로 실제 DOM computed style을 측정해 버튼·링크·그룹 헤더가 동일 폰트
스택(12px/560/`Noto Sans KR,...`)으로 렌더링됨을 확인했다.

## 2026-09-05 — 회전이 weather target의 미완 등록에서 막혔다, 그리고 재부팅이 docker를 끄고 갔다

D2가 드러낸 helper 계약 결함을 고치고(Map #1156, PinVi #527) 새 pinset
`af6d7061`(Map `c72456f6` + PinVi `f4401659`)으로 회전했다. 그런데 rebuild가 2초 만에
`prejournal_failure` / `stage: prebuild_snapshot`으로 죽었다.

### 먼저: 재부팅이 docker를 끄고 갔다

진단 중에 `docker ps`가 소켓 부재로 실패했다. 확인해 보니 n150이 **2026-09-05 00:12:00에
재부팅**됐고(dockerd 마지막 로그 09-04 22:18), `docker.service`·`docker.socket`이 **둘 다
disabled**라 아무도 띄우지 않았다. 상시 서비스(weather/concierge/geo/pinvi/map/prometheus)가
전부 내려가 있었다.

`systemctl start docker`로 복구했고 restart 정책이 컨테이너를 전부 되살렸다. 그리고
**`docker.socket`·`docker.service`를 enable**했다 — 어제 `ktdm-frontend`가 없어서 재부팅을
못 넘긴 것과 **정확히 같은 계열**이고, 이 호스트의 모든 서비스가 docker에 얹혀 있는데 그것이
부팅에 안 올라오는 것은 잠재 장애다.

### rebuild가 죽은 진짜 이유

러너는 `stderr.log`를 0바이트로 남긴다(CLI가 사유를 가린다). c6c lock을 정식으로 잡고
`capture_transaction_unlocked`를 직접 돌려 예외를 꺼냈다. 두 단계로 나왔다.

1. `compose candidate secrets.kor-travel-weather-metrics-token environment is unresolved`
   — Manager #318이 weather secret 둘을 compose에 선언했는데 `.env`에 대응 값이 없었다
   (`KOR_TRAVEL_WEATHER_METRICS_TOKEN`, `KOR_TRAVEL_WEATHER_POSTGRES_PASSWORD`).
   값은 `/home/digitie/kor-travel-weather/.env`에 있었다(후자는 `POSTGRES_PASSWORD` 이름으로).
   두 값을 n150 안에서 직접 옮겨 넣었다(백업 `.bak-pre-weather-keys-…`, sha256
   `f2f6c0aa` → `a5a85312`).
2. `compose candidate kor-travel-weather-db bind source does not exist`
   — **여기서 멈췄다.**

### 멈춘 이유 — 데이터 소유권 판정이다

Manager compose는 weather DB를 **bind**로 본다:

    ${KOR_TRAVEL_WEATHER_PGDATA:-/home/digitie/kor-travel-weather-data/pgdata}
      -> /var/lib/postgresql/data

그런데 **실행 중인 weather DB는 named volume**을 쓴다:

    /var/lib/docker/volumes/kor-travel-weather_weather-postgres/_data

즉 #318의 등록이 실제 배포와 다른 레이아웃을 전제한다. 빈 디렉터리를 만들면 검증은 통과하지만
Manager의 weather-db가 **실행 중인 것과 다른 빈 DB**가 되고 같은 호스트 포트(14100)에서
충돌한다. 이건 weather 스택의 데이터 소유권 문제이므로 임의로 정하지 않았다.

선택지는 셋이고 전부 소유자 판정이다.

- **(a) 모델을 현실에 맞춘다** — compose가 named volume을 쓰도록 고친다. 데이터 이동 없음.
- **(b) 현실을 모델에 맞춘다** — 실행 중 DB를 bind 경로로 이전한다. 다운타임과 데이터 이동.
- **(c) weather target을 pinned candidate에서 분리한다** — 등록을 되돌리거나 검증 범위에서 뺀다.

이것이 풀리기 전에는 `af6d7061` rebuild가 진행되지 않고, 따라서 attestation 재발행·D1·D2도
막힌다. 회전 자체는 이미 됐고 되돌릴 필요는 없다 — 같은 pinset을 새 output leaf에서 재시도할 수
있다고 러너가 명시한다.

## 2026-09-04 — 일회용 체크아웃의 첫 프로덕션 사이클이 통과했다

`e2e025`(Manager `b3217edc`, pinset `e6b52db4`)가 `status: passed`로 닫혔고, **끝난 뒤에도
봉인 트리가 그대로였다.** 이 수정이 목표한 것이 정확히 그것이다.

    m04_attestation_sha256            f08620a9…
    m05_attestation_sha256            37320bb5…
    runtime_provenance_sha256         25a80946…
    execution_identity_sha256         148f76b1…
    cleanup_failed                    false
    disposable_run_worktree_retained  false

실행 중 실측으로도 확인했다 — 일회용 체크아웃 `pinvi-run-b1049614…`가 uuid 접미로
0700·root 소유로 생성돼 pinvi bare에 세 번째 worktree로 등록됐고(핀 revision `357da18`),
그 시점에 봉인 트리 잔여물은 0건이었다. 종료 후:

    봉인 트리 잔여물          0건
    _validate_immutable_tree  pinvi ACCEPT / map ACCEPT
    일회용 worktree 등록      제거됨 (bare + 핀 worktree만 남음)
    일회용 디렉터리           제거됨
    격리 스택                 컨테이너 0개

### 새 증거가 실제로 쓸모 있었다

`disposable-run-worktree.json`:

    ignored_entries    3
    untracked_entries  0
    tracked_changes    0
    top_level_names    ["apps", "node_modules"]

적대 리뷰 #3의 지적("봉인 트리를 실행에서 빼면 gitignore 경로 쓰기를 관측하던 유일한
탐지기가 사라진다")이 옳았음을 첫 실행이 보여줬다. 이 세 건이 이전 두 사이클을 태운
잔여물과 같은 것이고, 이제는 삭제 전에 세어져 receipt에 남는다. `tracked_changes 0`은
실행이 추적 파일을 건드리지 않았다는 뜻이다.

### 우연히 확인된 것

`disposable_run_worktree_retained: false` — 적대 리뷰 #5를 받아들여 제거 실패를 실행
소각에서 분리했는데, 이번에는 제거가 성공해 그 분기를 타지 않았다. 분리 자체의 값어치는
실패했을 때 드러나므로 아직 관측되지 않았다.

## 2026-09-04 — pygit2 포팅은 하지 않는다 (조사 종결)

Manager의 git 접근(`pinned_runtime_sources.py`의 `_run_root_git` 18곳, `source_status.py`,
`scripts/m05_isolated_e2e.py`)을 subprocess에서 pygit2로 옮기는 안을 조사했다. **하지
않기로 한다.** 소유자 결정이며, 근거는 아래 실측이다. 다시 제안되지 않도록 남긴다.

### 결정적 이유 — worktree API가 libgit2에 없다

`nm -D` 실측: libgit2 1.9.6에 **`git_worktree_move`도 `git_worktree_remove`도 없다.**
그래서 `_promote_staging_worktree`와 `remove_disposable_run_worktree`/
`_cleanup_staging_worktree`의 git-owned 제거를 옮길 수 없다. `prune(force=True)`는
admin 엔트리만 지우고 **작업 디렉터리를 남긴다**(실측) — 우리가 방금 세운 계약과 정반대다.

`add_worktree`는 **로컬 브랜치만** 받는다. `--detach`가 불가능하므로 핀 worktree가
브랜치 위에 놓이고, 브랜치는 움직일 수 있다 — 핀 불변성이 약해진다. 우회하면 실행마다
유일한 브랜치를 만들어야 하고 비정상 종료 시 **stale 브랜치까지** 남는다(지금은 stale
admin 엔트리만 남는다).

그리고 libgit2는 **이미 등록된 경로에 두 번째 worktree를 만드는 것을 막지 않는다**(실측).
`rm -rf` 뒤 다른 이름으로 같은 경로에 add하면 성공하고, 원래 stale 등록이
`is_prunable=False`로 뒤집혀 판정이 영구히 오염된다. 즉 어제 우리가 넣은
`_is_registered_worktree` 우회 판정은 **사라지기는커녕 필수가 된다.**

### 기대했던 이점 둘이 무너졌다

- **오류 식별**: `GitError`에 code도 klass도 없다(실측 `attrs = ['add_note','args',
  'with_traceback']`). 구분은 여전히 문자열 비교다. 게다가 어제 우리를 괴롭힌
  `missing but already registered`는 **git CLI의 검사이지 libgit2의 검사가 아니다.**
- **성능**: 실행당 git 프로세스 오버헤드 총합 약 50 ms. 같은 harness 실행 시간은
  1시간 39분이다(0.001% 미만). `add_worktree`·`status`는 오히려 CLI가 빠르다.
  `_validate_immutable_tree`는 애초에 git이 아니라 `os.walk`다.

### 보안은 순손실

hook 미실행·credential helper 미실행은 libgit2의 구조적 우위지만 **이미 봉인돼 있어
신규 이득이 아니다.** 반면 `protocol.*.allow` 등가물 부재(`file://`·`git://` 상시 활성),
경로별 `-c safe.directory=<경로>`가 **전역 `owner_validation=False`로만** 대체,
`source_status.py`의 `timeout=5.0` 상실, `_drop_privileges`의 uid 강등이 in-process로
불가능, 그리고 설정 봉인이 프로세스 전역이라 장수하는 FastAPI 백엔드 안에서 한 줄로
되돌려질 수 있다. 배포 비용도 있다 — wheel이 자체 OpenSSL 3/libssh2를 번들해 `apt`
보안 갱신 경로 밖으로 나가고, offline wheelhouse(`--no-index`) 계약과 CPython ABI 핀에
새 제약이 생긴다.

### 조사가 찾은 것 중 실제로 고친 것

**1. `summarize_disposable_run_worktree`의 porcelain 파싱이 비-ASCII 경로를 깨뜨렸다.**
어제 넣은 코드의 진짜 버그다. 기본 출력은 `core.quotePath` 때문에 경로를 8진
이스케이프로 감싸는데 파서가 그것을 풀지 못해 한글 파일명이 증거 JSON에
`\355\225\234…`로 실렸다. rename 엔트리(`R  <new>\0<old>`)의 원본 경로도 상태 코드로
오독해 이름 집합을 오염시켰다. `-z`(NUL 구분)로 바꿔 파싱 규칙 자체를 없애고, rename의
두 번째 레코드를 건너뛰게 했다. 게이트 3건이 이 변이를 잡는다.

**2. `GIT_OPTIONAL_LOCKS=0`을 두 env에 추가했다 — 다만 주장은 축소한다.**
`source_status.py`는 처음부터 이 플래그를 걸고 있었고 이 모듈만 빠져 있었다. 조사는
"봉인 트리 검증이 admin index를 쓴다"고 보고했고 맨 셸에서는 재현됐다(mtime 갱신 뒤
plain=YES / 플래그=NO). **그러나 `_run_root_git`을 통과하는 실제 호출에서는 플래그
유무와 무관하게 index가 그대로였다**(직접 재측정). 그래서 동작 게이트를 붙이지
않았다 — 통과·실패가 갈리지 않는 게이트는 없느니만 못하다. 대신 기존
`test_pinned_runtime_sources.py`의 **env 정확일치 단언**이 이 추가를 고정한다. 남기는
이유는 방어 심층화와 두 모듈의 계약 일치이며, 관측되지 않은 효과를 주석에 적지 않았다.

서브에이전트 보고를 그대로 싣지 않고 재측정한 결과가 이 축소다.

## 2026-09-04 — 불변 트리 오염을 B안으로 고치고, 적대 리뷰 2인의 지적을 반영했다

실행을 봉인된 핀 worktree가 아니라 **일회용 체크아웃**에서 하도록 바꿨다. 그 체크아웃은
디스크 사본이 아니라 같은 bare 저장소의 object store에서 **재유도**한다 — 같은 revision,
같은 tree object이므로 파일 모드도 잔여물도 물려받지 않는다. 앞선 리뷰가 D(`cp -a`)를
기각한 사유(사본이 git admin dir을 공유한다)를 피하는 지점이 여기다.

PinVi 쪽 변경은 필요 없다. attestation과 러너가 각각 자기 `__file__`/스크립트 위치에서
repo root를 유도하고 `PINVI_PLAYWRIGHT_RUNNER_REPO_ROOT`를 무조건 덮어쓰므로, 하네스가
그 둘을 일회용 루트에서 실행하면 체인 전체가 따라온다(2026-09-04 §3의 패턴 그대로).
compose root와 build context는 봉인 트리를 계속 본다 — 읽기 전용 소비이기 때문이다.

### 적대 리뷰 2인이 바꾼 것

초판(`eea0618`)에 정확성·보안 두 각도로 리뷰어를 붙였고 각각 **BLOCK**과
**FIX-BEFORE-MERGE**를 냈다. 둘 다 실측으로 근거를 댔고, 다섯 가지를 고쳤다.

1. **중단된 실행이 남긴 등록을 하네스가 스스로 못 지웠다.** `main()`의 `finally`는
   SIGTERM/SIGHUP에서 돌지 않는데, 초판 `remove_disposable_run_worktree`는 디렉터리가
   없으면 그냥 돌아가서 admin 등록을 영구히 남겼다. 그러면 같은 경로의 다음
   `worktree add`가 `missing but already registered`로 죽는다. destination에 uuid를
   붙여 경로 충돌 자체를 없애고, 제거는 경로가 없어도 시도하며 **성공 판정을 exit code가
   아니라 등록이 사라졌는가**로 바꿨다(`worktree remove --force`는 경로가 사라진
   엔트리도 지운다 — 실측).
2. **테스트가 이 수정을 통째로 되돌려도 green이었다.** 초판 게이트는
   `_validate_immutable_tree`만 import하고 raw `git`으로 git 자체의 동작을 확인했다.
   더 나쁜 것은 full-path 스텁이 `materialize_disposable_run_worktree`를 **봉인 루트를
   그대로 돌려주도록** 대체해, 실행-루트 단언 전부가 무의미해진 것이다. 게이트를 프로덕션
   함수 직접 호출로 바꾸고 스텁이 다른 경로를 돌려주게 했다. 변이 검증: 제거 early-return
   복원과 tree 자기참조 복원에 각각 1건, 실행-루트 치환 **한 곳**만 되돌리면 20건이 red다.
3. **일회용 디렉터리 삭제 실패가 통과한 1.5시간짜리 실행을 태웠다.** 컨테이너 tmpfs 마운트
   잔존(EBUSY)이나 ENOSPC 하나로 `cleanup_failed`가 켜지고 pinset이 소각되며 attestation
   해시가 버려졌다 — 이 수정이 막으려던 바로 그 손실이다. 제거 실패는 실행을 태우지 않는
   receipt 필드(`disposable_run_worktree_retained`)로 강등하고, **봉인 파손만** 태운다.
4. **사후조건이 위험하지 않은 트리를 검사하면서 그 한계를 과대주장했다.** 봉인 트리를
   실행에서 뺀 뒤로는 gitignore 경로 쓰기를 관측하던 유일한 탐지기가 사라진다(§2). 삭제
   **전에** `--ignored=matching`까지 세어 receipt 증거로 남기게 했다. 사후조건 독스트링에는
   그것이 모드 검사이며 root의 in-place 내용 변조는 잡지 못한다는 §1의 사실을 적었다.
   검사 대상도 pinvi 한 role에서 map까지 둘로 넓혔다.
5. **기대 tree가 자기참조였다.** 같은 bare에서 다시 유도해 비교하면 git 결정성만 확인한다.
   `materialize_pinned_runtime_sources`가 이미 검증한 값을 preflight가 넘기도록 바꿔야
   비로소 핀과의 결박이다.

### 운영 선행조치 — 머지만으로는 다음 실행이 되지 않는다

**활성 pinset `e6b52db4`의 봉인 PinVi 트리는 지금 오염돼 있다**(e2e24가 다시 만들었다).
이 코드는 `materialize_pinned_runtime_sources`보다 **뒤**에서 도는데 거부는 그보다 앞에서
일어나므로, 그대로 머지하면 새 코드가 한 줄도 실행되지 않은 채 `source_materialization`
에서 끝난다. 같은 오염이 비활성 pinset 4개에도 있다.

조치는 `rm -rf`가 **아니다.** 디렉터리만 지우면 등록이 남고 다음 materialize의
`worktree move`가 죽는다(실측). 유일하게 등록까지 지우는 방법은

    git --git-dir=<bare> worktree remove --force <봉인 worktree>

다. 그 fatal을 일반 Git 실패로 접지 않고 조치까지 말하도록 `_promote_staging_worktree`에
선판정을 넣었다. 자기치유로 넣지 않은 이유는 §2 그대로다 — 상시 제거는 유일한 탐지기를
무음화한다. 1회성 운영 조치로 간다.

**실행했다(2026-09-04).** 활성 pinset `e6b52db4`의 PinVi 봉인 트리에서 잔여물 4개
(`node_modules`, `apps/web/node_modules` 864K, `apps/web/test-results`,
`apps/web/playwright-report`)를 제거했다. 봉인 worktree 자체는 지우지 않았으므로 등록
문제는 발생하지 않았고, `git worktree remove --force`도 필요 없었다. 제거 후 실측:

    pinvi   ACCEPT — immutable tree is sealed
    map     ACCEPT — immutable tree is sealed
    git status --porcelain --untracked-files=all   (빈 출력)
    HEAD                                           357da1897c2df2c86e5f3376e212451cf0f019ab

검사는 설치된 Manager의 `_validate_immutable_tree`를 그대로 돌려서 했다 — 다음
preflight가 쓸 바로 그 코드다. 다른 pinset 24개의 worktree에는 잔여물이 없다(활성
pinset만 오염돼 있었다). `rm -rf` 대신 잔여물만 지우는 쪽을 택한 이유는 그것이 최소
조치이고 봉인 worktree의 재materialize를 요구하지 않기 때문이다.

### 수용한 비용

`git worktree list` 관측이 Manager에 없다는 §4 B의 지적은 남아 있다. destination이
실행마다 유일해지면서 **경로 충돌로 죽는 경로는 없어졌지만**, 하드킬된 실행의 등록은
누적된다(prune 금지). 지금은 받아들이고, 누적 점검을 백로그에 둔다. 중단된 실행이 output
leaf에 PinVi 체크아웃 전체를 남기는 것도 같다 — n150은 74G 여유다.

## 2026-09-04 — 불변 트리 수정안 리뷰가 확립한 것

격리 하네스가 핀 소스 worktree를 오염시켜 같은 pinset 재실행이 막히는 문제에 대해
전문 리뷰어 5인(설계 3 + 적대 검증 2)을 붙였다. **합의는 나오지 않았다** — 설계
권고가 A(overlayfs)·B(일회용 git worktree)·D(일회용 복제본)로 갈렸고 검증 2인이
모두 `NEEDS-CHANGE`를 냈다. 그러나 리뷰가 확립한 사실 넷은 다음 착수의 출발점이다.

### 1. `_validate_immutable_tree`는 내용 검사가 아니라 **모드 검사**다

root는 CAP_DAC_OVERRIDE로 0444 파일을 모드 변경 없이 덮어쓸 수 있고, 0555인 ignored
디렉터리는 세 검사(`_validate_immutable_tree`, `_assert_worktree_clean`, 러너의
`assert_exact_live_checkout`)를 **모두 통과한다**(실측). 따라서 "이 검사가 유일한
tripwire이므로 보존해야 한다"는 A의 핵심 논거는 생각보다 약하다. 검증자는 판단 기준을
**"run tree를 object store에서 재유도하는가"**로 바꾸라고 했고, 그 기준에서는 B만
재유도하고 A·D는 디스크 트리를 물려받는다.

### 2. gitignore 경로 쓰기를 잡는 것은 모드 검사뿐이다

`node_modules/`·`test-results/`는 `.gitignore`에 있고 `playwright-report`는 빈
디렉터리라, 러너의 `--untracked-files=all`도 attestation의 `_assert_clean_checkout`도
넷 전부에 대해 눈이 멀어 있다. 그래서 **사후 삭제(C안)는 증거 세탁**이다 — 유일한
탐지기가 쓸 증거를 정확히 지우고 성공 경로의 fail-close를 fail-open으로 뒤집는다.

### 3. `PINVI_PLAYWRIGHT_RUNNER_REPO_ROOT`는 이미 확립된 패턴이다

`m05_activation_attestation.py`가 `os.environ.copy()` **뒤에** 자기 `__file__`에서
유도한 값으로 무조건 덮어쓰고, 그 경로에 실행 전후로 `_assert_clean_checkout`을 건다.
즉 권한 근거는 env가 아니라 **핀된 스크립트의 자기 위치 + git identity 검증**이다.
"caller 환경변수는 권한 근거가 아니다" 규칙과 충돌하지 않는다.

### 4. 각 후보안의 차단 사유

- **A(overlayfs)**: 사후 `_assert_clean_checkout`이 여전히 핀 트리를 보므로 컨테이너가
  실행한 트리와 검증한 트리가 갈라진다 — 보강 없이는 **회귀**다. merged 경로로 재검사하고
  upperdir를 write manifest로 증거화해야 비로소 현재보다 강해진다. 마운트 네임스페이스
  함정도 있다(private ns에서 마운트하면 dockerd가 조용히 lower를 bind한다).
- **B(일회용 worktree)**: 복사 비용은 실측 0.2초/20MB로 무시할 만하다. 다만 Manager에
  `git worktree list`가 없어 여분 worktree가 **보이지 않고**, `git worktree prune`이 운영
  금지라 제거 실패 시 admin 엔트리가 영구 누적된다.
- **D(cp -a 복제본)**: 사본이 핀 worktree의 git admin dir(index/HEAD)을 **공유한다**(실측
  inode 일치) — B를 기각한 바로 그 사유에 정면으로 걸린다.

### 5. 착수 전 결정이 필요한 것

현재 pinset의 worktree는 **지금 오염돼 있다**(e2e24가 다시 만들었다). pinset은
map+pinvi revision에서만 파생되므로, 어떤 수정을 넣든 그 수정의 첫 실행이 preflight에서
거부되고 leaf·receipt·ledger가 없는 자리라 또 한 사이클을 태운다. 제거를 자기치유로
넣으면 2번의 유일한 탐지기를 상시 무음화하므로 안 되고, 1회성 운영 조치로 간다면
`git worktree prune` 금지 하에 stale 엔트리를 받아들이는 결정을 명시해야 한다.

### 부수 발견

러너의 `assert_exact_live_checkout`에는 `GIT_OPTIONAL_LOCKS=0`이 없다(attestation의
`_git_env()`에는 있다). 핀 worktree의 index를 실행 중에 건드릴 수 있는 경로다.

## 2026-09-03 — 격리 M04/M05 live E2E가 통과했다

pinset `e6b52db4`(Map `8078b110` + PinVi `357da189`), Manager `5befecbb`에서
`run-m05-isolated-e2e-once`가 `status: passed`로 닫혔다.

    phase                       completed
    m04_attestation_sha256      d5f0c4d0…
    m05_attestation_sha256      69fb285e…
    runtime_provenance_sha256   bac562a0…
    cleanup_failed              false

실패 증거 파일은 하나도 없다. 상시 서비스 9개는 그대로였고 격리 스택은 완전히
정리됐다.

### 벽은 하나가 아니었다

같은 날 앞선 시도들이 각각 다른 이유로 죽었고, 그 이유들이 서로 다른 층에 있었다.

- **침묵사 3회** — 하네스와 런처가 `python -I`로 도는데 `-I`가 `-E`를 함의해
  `PYTHONUNBUFFERED`가 무효다. 로그인 세션에 매달아 두면 죽을 때 버퍼째 사라진다.
  `systemd-run`으로 옮기자 세 번의 침묵이 한 줄로 드러났다.
- **claim 소각** — 해제가 자기 프로세스의 분류기에만 걸려 있어, 프로세스 그룹이
  죽으면 소각이 기본값이 아니라 **유일한 결과**였다(#309에서 되찾기 도입).
- **다중 타깃 bake** — PinVi `docker-app.sh`가 두 타깃을 한 BuildKit 요청으로
  묶어 작은 호스트의 세션 한도를 넘겼다(PinVi #523).
- **계약이 운영 표면과 달랐다** — `/v1/debug` 라우트가 `debug_routes_enabled`
  뒤에 있었고 그 기본값은 `true`인데 배포 이미지는 production으로 돈다. 계약이
  운영이 제공하지 않는 라우트를 기술해 attestation이 구조적으로 통과 불가였다
  (Map #1140에서 라우트 제거, PinVi #526에서 재벤더).

### 이번 사이클이 새로 드러낸 것 둘

**preflight가 침묵했다.** `except (OSError, RuntimeError, ValueError): return 1`
분기가 아무것도 출력하지 않아 launcher가 `is not runnable:` 뒤에 빈칸을 찍었다.
계측 스크립트를 따로 붙여서야 사유를 알았고 한 사이클을 더 썼다(#312).

**그 사유가 불변 핀 소스 트리 오염이었다.** 하네스가 `cwd=pinvi_root`로
npm/playwright를 돌려 `node_modules`·`apps/web/node_modules`·`playwright-report`·
`test-results`를 0555 트리 안에 쓴다(root라 mode를 무시한다). Manager의 불변성
검사는 정당하게 거부한 것이다.

이것은 **pinset마다 worktree가 새로 생기기 때문에 지금까지 보이지 않았다** —
같은 pinset을 재실행하려는 순간에만 드러난다. 오늘 e2e를 여러 번 돌리면서 처음
부딪혔다. 오염 넷을 걷어내 preflight를 통과시켰고, 근본 수정은 러너의 마운트
설계에 걸리므로 `docs/tasks.md`에 올렸다.

### 실패한 명령의 stdout을 남기기 시작했다

e2e22는 `M04 live UI command exited with 1` 하나만 남기고 1시간 39분을 태웠다.
Playwright는 어느 spec의 어떤 단언이 깨졌는지를 **stdout**으로 내는데 하네스는
stderr만 잡았고, 거기엔 npm의 lifecycle 오류뿐이었다. #311에서 두 스트림을 같은
scrub·같은 상한·같은 root 0600 leaf 규칙으로 남기게 했다.

## 2026-09-03 — tasks.md에서 이관한 조사 기록

`docs/tasks.md`의 머리말은 활성 작업을 **한 줄씩** 두고 실행 근거는 이 파일이
정본이라고 규정한다. 그런데 미완 항목 셋이 각각 1천~6천 자 조사 기록을 그 자리에
쌓아 두어 활성 목록을 읽을 수 없게 만들고 있었다. 본문을 여기로 옮기고 태스크는
한 줄로 남긴다 — **내용은 한 글자도 줄이지 않았다.**

### atomic-write 프리미티브 잔여 통합

atomic-write 프리미티브 잔여 통합 (GM-10 후속, 일부 완료) — `pinvi_bootstrap_credential.py`의 `_fsync_directory_descriptor`(디렉터리 fsync 실패가 이미 성공한 credential 파일을 바깥 `except BaseException`의 zeroize+unlink로 파괴하던 버그)는 이번 세션에서 고쳤다: **여섯 호출부 전부**를 best-effort로 대칭화하고 `best_effort` 파라미터는 제거했다(모든 호출부가 같아져 죽은 분기가 됐다). 처음에는 두 자리만 낮췄는데, 적대 리뷰 2인이 독립적으로 같은 사슬을 재현했다 — 생성 쪽(`os.mkdir` 직후)이나 삭제 쪽(`unlink`/`rmdir` 직후)에서 raise하면 되돌릴 것이 없는 채로 중단되어 **빈 transaction 디렉터리**가 남고, 그러면 `_validate_exact_transaction_contents`가 이후 모든 orphan 정리를 영구 fail-close해 운영자가 손으로 rmdir하기 전까지 PinVi rebuild가 막힌다. 특히 `os.mkdir` 쪽 누수는 이 PR 이전부터 있었으므로 되돌리기만으로는 사슬이 닫히지 않는다. 네 자리를 각각 strict로 되돌리면 실패하는 회귀 테스트 2건을 붙였다(`test_transaction_directory_fsync_failure_does_not_leak_an_orphan`, `test_cleanup_directory_fsync_failure_still_removes_the_transaction`) — 종전 테스트는 credential 파일 fsync 관측 **이후**의 디렉터리 fsync만 실패시켜 네 자리를 전혀 덮지 못했다. 심각도 서술도 정정했다: `except BaseException`의 zeroize+unlink는 버그가 아니라 **계약상 올바른 fail-close 시크릿 위생**이고, 실제 피해는 파괴가 아니라 **가용성**이다(rebuild가 중단되고 그 claim이 탄다). mkstemp 자리 9곳 중 처음에는 2곳(`compose_service.py`의 `_atomic_restore_compose_source`, `standalone_backup.py`의 `_atomic_write_bytes`/`_atomic_write_json`)을 정본 `atomic_write_bytes`/`atomic_write_json`으로 옮겼으나, 적대적 리뷰(2인)에서 `compose_service.py` 쪽 이관이 회귀임이 드러나 되돌렸다 — 이 자리의 디렉터리 fsync 실패는 `_recover_persisted_target_runtime`이 `recovery_succeeded`를 판정하는 유일한 신호원인데, 옛 인라인 구현은 uncaught raise라 호출자의 `except Exception`이 그 실패를 잡아 `recovery_succeeded=False`로 정확히 보고했지만, 정본 `atomic_write_bytes`가 쓰는 `fsync_directory`는 디렉터리 fsync 실패를 무조건 삼켜(best-effort) 같은 상황에서 함수가 정상 반환하고 `recovery_succeeded=True`로 오보되는 회귀였다 — `legacy_override_retirement.py`/`pinvi_database_role_credentials.py`의 `_write_atomic`을 애초에 옮기지 않은 이유와 동일한 성격의 문제를 놓친 것이다. 원래의 strict 인라인 구현으로 되돌리고 `test_compose_service_atomic_restore.py`에 회귀 테스트를 추가했다(mutation-test로 되돌리기 전 버전이 실제로 이 테스트를 통과 못 시킴을 확인). `standalone_backup.py` 쪽은 원래 디렉터리 fsync가 전혀 없었던 자리라 이관이 durability를 오히려 추가하는 방향이라 그대로 뒀다 — 다만 정본 `atomic_write_json`이 `ensure_ascii=True`를 하드코딩해 옛 인라인의 `ensure_ascii=False`에서 조용히 바뀐 점은 리뷰에서 지적됐다: `BackupManifest.to_json()`의 필드(역할 enum·정수/실수·hex sha256·머신 생성 파일명)가 현재 전부 ASCII라 오늘은 바이트 차이가 없지만, 앞으로 비-ASCII 필드가 추가되면 이스케이프된 `\uXXXX` 표현으로 조용히 바뀔 수 있다는 점을 여기 명시적으로 기록해둔다. 문서화되지 않았던 10번째 자리 `runtime_pin_request.py`의 `_atomic_write_json`도 한 차례 이관했다가 **되돌렸다** — 이관 자체의 결함이 아니라 **대상이 죽은 코드**이기 때문이다: `replace_existing=True`를 켜는 프로덕션 호출자가 저장소에 없고(`api/routes.py`는 기본값을 쓴다), 그 플래그는 같은 함수 docstring이 명시한 계약(*기존 요청을 조용히 덮어쓰지 않는다*)과 정면으로 모순된다. 이관하고 회귀 테스트까지 얹으면 그 초록 테스트가 '지원되는 동작'으로 읽혀 감사 붕괴를 부른다는 적대 리뷰 지적을 받아 이관과 테스트를 함께 철회했다(현재 `backend/tests`에 `replace_existing` 테스트는 없다). 살아 있는 경로 `_exclusive_write_json`의 인라인 포맷은 그대로라 **이 파일에서 GM-10 목적(포맷 정의 단일화)은 미달성으로 남는다** — 후속은 이관이 아니라 `replace_existing` 플래그 자체의 제거다. 결과적으로 GM-10 태그가 붙은 9곳 중 실제로 이관된 것은 `standalone_backup.py` 1곳뿐이고, 나머지 8곳은 개별 검토 결과 정본 시그니처에 맞지 않아 남겨뒀다: (1) `admin_password_service.py` — os.replace 직전 `.env` identity 재검사(TOCTOU 방지, `_identity`가 크기·ctime까지 봄)가 있어 단순 write+replace로 축약할 수 없다. (2) `legacy_override_retirement.py`의 `_canonical_concierge_compose_projection` — 발행용이 아니라 Concierge compose projection을 만들어 `docker compose --file`에 넘겼다가 scope 종료 시 unlink하는 scratch 파일이라 os.replace 자체가 없다. (3) `legacy_override_retirement.py`의 `_write_atomic`과 (4) `pinvi_database_role_credentials.py`의 `_write_atomic` — 둘 다 replace 성공 후 디렉터리 fsync가 실패하면 각각 `LegacyRootEnvironmentDurabilityError`/"PinVi root environment durability is uncertain"으로 승격하는 의도된 strict 계약이고(전자는 `test_legacy_override_retirement.py`가 고정) 정본의 `dir_fsync`는 best-effort라 그대로 옮기면 이 계약을 무너뜨린다. 둘 다 replace 전후 identity 재검사도 있다. (5)(6) `map_application_300.py`의 `write_owner_only_artifact`/`publish_root_read_only_artifact` — os.replace가 아니라 os.link(hardlink)로 발행한다. (7) `map_application_300.py`의 `replace_root_read_only_artifact` — os.replace를 쓰지만 같은 파일의 `_fsync_directory`(uncaught raise)를 hardlink 쓰는 두 자리와 공유한다 — 이 하나만 best-effort로 낮추면 한 모듈 안에서 fsync 실패 처리 방식이 갈리므로 개별 보안 검토 없이 그렇게 하지 않았다. (8) `compose_service.py`의 `_atomic_restore_compose_source` — 위에서 서술한 대로 `recovery_succeeded` 신호를 지키기 위해 strict 인라인 구현으로 남겨뒀다.

### LoginScreen.tsx가 humanizeError

LoginScreen.tsx가 humanizeError/CODE_MESSAGES를 쓰지 않음 (admin-auth-envelope 적대적 리뷰 2인 발견) — `admin.py`/`auth.py`의 bare-string `HTTPException(detail="TOKEN")` 5곳을 `{code, message}` 구조화 봉투로 바꾼 수정(3d0a740d) 이후에도, `frontend/src/components/LoginScreen.tsx`는 `humanizeError`/`CODE_MESSAGES`를 전혀 부르지 않고 `err.status`(401/403/429/503)만 보고 하드코딩된 한국어 문구를 직접 분기한다. 그 결과 `auth.py`의 RATE_LIMITED/AUTH_MISCONFIGURED/INVALID_CREDENTIALS 세 곳(다섯 곳 중 세 곳)은 봉투를 구조화해도 로그인 화면에 관측 가능한 차이가 없다 — 실제로 이 경로를 고치는 것은 `admin.py`의 두 곳(`AdminSettingsPanel`이 `humanizeError`를 쓰는 곳)뿐이다. LoginScreen을 다른 패널처럼 `humanizeError`로 옮기는 것 자체는 이번 라운드에서 하지 않았다 — `require_frontend_origin`(`auth_service.py:95`, 403 INVALID_ORIGIN)이 여전히 bare 문자열이고 `CODE_MESSAGES`에도 없어, 그대로 옮기면 `humanizeError`가 `serverMessage`로 폴백해 지금 잘 나오는 "허용되지 않은 요청입니다..." 대신 원문 토큰 "INVALID_ORIGIN"을 노출하는 새 회귀가 생긴다. 착수 시 `require_frontend_origin`의 봉투화와 `INVALID_ORIGIN`의 `CODE_MESSAGES` 추가를 먼저 하고 나서 LoginScreen을 옮겨야 한다.

### GM-17 본작업

GM-17 본작업(required-set 완화 + bind allowlist 외부화) 미진행 — production compose candidate 검증(`c6c_deployment.py`)의 Map/PinVi 14(실질 15)개 서비스 존재 강제를 dev ensure에서 완화하고, `_CANDIDATE_ALLOWED_OPERATOR_BINDS` bind allowlist를 root-owned 설정 파일로 옮기는 작업(`docs/general-mgmt-audit.md` GM-17 검증 노트 참고)은 오너 결정으로 이번 세션에서 진행하지 않았다 — production 보안 경계를 직접 건드리고 effort L(검증 노트 자체가 "그 이하로 축소 불가"라고 명시)이라 review 없이 자동 진행하기에는 위험도가 다르다고 판단해 확인을 구했고, 오너는 가장 안전한 부분(`.env.example` 플레이스홀더 정리)만 승인했다. bind allowlist를 옮기려면 새 root-owned 파일에 대한 소유권·권한 검증 인프라(pin registry식)를 먼저 만들어야 하고(안 그러면 그 자체로 보안 회귀), required-set 완화는 다수 cross-service validator를 존재-조건부로 바꾸는 광범위 감사가 필요하다. 착수 전 오너와 범위를 재확인할 것.

## 2026-09-02 — 71분을 태운 뒤에야 문자열 두 개가 다르다고 했다

rebuild가 성공하고(pinset `4516a107`, 71분) e2e17을 돌렸더니 **몇 초 만에**
preflight가 거부했다: `M05 isolated source pair preflight is not runnable`.

### 진단에 걸린 시간이 결함이었다

launcher는 preflight stderr를 `>/dev/null`로 버리고, `preflight()`는 예외를
전부 삼켜 exit 1만 냈다. 단계를 손으로 나눠 돌려 `_pair`까지 좁히고, 거기서도
`pair_contract_invalid`를 내는 **15곳이 전부 진단 없이** 같은 문자열만 내서
traceback으로 줄번호를 역추적해야 했다.

실제 원인: PinVi의 pair 계약이 Map `4f268633`을 지목하는데 pinset은
`f58de9f4`를 핀했다. 그 사이는 **문서 3건 + 테스트 1건**이고 OpenAPI blob은
바이트 단위로 동일하다. 계약의 digest는 여전히 정확했고 어긋난 것은 라벨뿐이다.

### 세 각도로 판정했다 — 검사를 지우는 것은 오답

- **탐지력은 0이다.** `full.source_revision`은 `_pair` 밖으로 전파되지 않고,
  OCI 라벨 검사는 pinned 값끼리의 항등식이다. 주석이 주장하던 "라벨을 full
  기준으로 결박한다"는 코드상 거짓이었다.
- **그런데 지우면 유일한 계약↔릴리스 결박이 사라진다.** `_pair`의 digest 대조는
  **계약이 스스로 지목한 revision**에 앵커돼 있어 "계약은 자기무모순이다"만
  증명한다. 1690행을 지우면 Map 이력의 임의 커밋을 담은 계약이 통과한다.
- **그리고 실패가 무료에서 유료로 이동한다.** PinVi는 같은 동등성을 body 안에서
  세 번 재강제하는데(`attestation:594`, OCI 라벨 3개, `_assert_clean_checkout`의
  집합 멤버십) 전부 `body_entered=True` 이후라 **무조건 소각**이다. 이 트랙의
  원칙("소각은 양성 증거가 있을 때만")을 정면으로 위반한다.

과결박은 맞다. 다만 그 위치는 이 검사가 아니라 **계약 스키마의 `source_revision`
필드**다. 함정 감지기를 떼면 함정만 남는다.

### 그래서 검사를 앞으로 당겼다

오늘의 손실은 검사가 있어서가 아니라 **검사가 늦어서** 났다. `rotate-pair`는
계약을 보지 않고, `run-pinned-rebuild-once`도 보지 않는다. 문자열 두 개 비교로
0초에 판정 가능한 모순이 71분을 태운 뒤에 드러났다.

`scripts/rotate-pinned-pair`가 회전 **전에** 대상 PinVi revision의 계약을 shallow
fetch로 읽어 그 둘을 비교하고, 어긋나면 두 값을 찍고 회전을 거부한다. 원장은
그대로다. M05 adapter가 소유하는 검사이므로 `ktdctl` 본체가 아니라 driver에
두고 launcher가 엮는다.

### 진단도 함께

`pair_contract_invalid` 15곳에 닫힌 어휘 진단을 부여하고, `preflight()`가 그걸
**allowlist로 걸러** stdout에 내며, launcher가 그 값을 stderr 메시지에 싣는다.
이 경로는 output leaf 이전이라 forensic scrub 채널을 못 쓴다 — 그래서 노출은
닫힌 어휘로만 한다. 그 경계를 테스트가 건다(allowlist 밖 문자열은 phase만 난다).

### 남은 것

계약 스키마 v2에서 `source_revision`을 걷어내는 것(근본, PinVi 3개 검사 재설계
동반). 그때까지는 Map 문서 커밋마다 재핀이 필요하고, 이번이 **네 번째**다.

## 2026-09-02 — 소각 판정을 선언에서 관측으로, 실측이 두 번 범위를 넓혔다

앞 항목이 후속으로 남긴 `classification: unclassified` 구멍을 닫았다. 그런데
이건 이론적 경로가 아니었다 — **고치는 도중 실제 rebuild가 그 구멍을 밟았다.**

### 실측

09:35 UTC rebuild(pinset `cc3c516f`)가 29분 실행 후
`{"status":"failed","classification":"unclassified"}`로 닫혔다. `stderr.log`는
**0바이트** — `--json`이 원문을 내지 않는다. journal은 없고
`generation_public_copy`는 `pending_rebuild`. 아무것도 소비하지 않았는데
launcher는 claim을 유지했다.

비-JSON으로 한 번 더 돌려 원문을 얻었다 — `pinned runtime rebuild Compose build
command failed (exit 1)`. 후보 이미지 넷이 서 있었고 다음 순서는 `pinvi-web`.
근본 원인은 PinVi 쪽 의존성 트리 드리프트였다(digitie/pinvi#518): deps
스테이지가 workspace manifest를 손으로 나열하다 `apps/mobile/package.json`을
빠뜨렸고, `npm install`이 그 불일치에서 lockfile 트리를 조용히 버렸다.
**Manager에서 고치던 것과 같은 결함 클래스** — 한 사실이 두 곳에 독립 선언되고
둘을 묶는 기계가 없다.

### 열거를 두 번 시도하고 두 번 틀렸다

첫 수정은 봉인 밖 지점마다 stage를 붙이는 것이었다. 두 곳을 고친 직후 AST로
세어 보니 세 번째(`c6c_deployment_lock` 획득 자체)와 네 번째가 나왔다. lock
획득은 `with` 문으로는 표시조차 불가능하다 — 같은 블록이 `yield`까지 감싸
journal **이후** 실패도 지나간다.

그래서 선언을 버리고 **관측**으로 갔다. journal 경로를 알게 되면 적어 두고
실패 시 그 파일의 존재를 본다. 누가 언제 썼든 관측이 답을 주므로 앞으로
write가 늘어도 판정이 저절로 맞는다.

그런데도 AST 측정에서 `if journal_exists: … else:`를 "resume 검증"으로 읽고
넘겼다. `else`가 fresh 빌드 경로라는 것 — 이 흐름에서 가장 오래 걸리고 가장
잘 실패하는 구간이 통째로 봉인 밖이라는 것 — 은 실행이 가르쳐 줬다.

### 적대 리뷰 2인이 이 수정 자체에서 찾은 것

- **관측이 terminal block 게이트보다 늦었다.** 그 게이트는 바로 "이미 소비된
  후보"를 거절하려고 있는데, 관측 전에 두면 그 거절이 "도달한 적 없음" 통에
  담겨 **소비된 후보의 claim을 해제**한다. 정확히 반대 방향이었다.
- **봉인된 실패가 관측을 우회했다.** 봉인 단계는 전부 resume 분기보다 앞에서
  돌아, journal이 이미 있는 실행에서 봉인 단계가 실패하면 이미 DB를 리셋한
  후보의 claim이 해제됐다. `postjournal_failure`를 신설해 갈랐다.
- **테스트가 공허했다.** 초안은 본문을 통째로 stub으로 바꿔 래퍼 3줄만 걸었고,
  리뷰어의 mutation에서 `observe()` 삭제·게이트 뒤로 이동·`reached()` 대신
  `journal_path is None` 셋이 **전부 살아남았다.** 진짜 lock 경로를 타는 동작
  테스트로 대체해 셋 다 잡았다. 정적 AST 테스트는 삭제했다 —
  `min(observations) < min(writes)`는 1400줄 함수의 어휘적 줄번호 비교라
  저 mutant를 하나도 잡지 못한다.
- **중간 커밋 하나가 단독으로는 회귀**였다. 브랜치를 하나로 합쳐 bisect나
  cherry-pick으로도 그 상태를 밟을 수 없게 했다.

### 2차 리뷰가 다시 mutation으로 구멍을 증명했다

- **`postjournal_failure`가 어떤 테스트에도 걸려 있지 않았다.** CLI의 판정을
  `False`로 바꿔도 1535건이 전부 통과했다. 그 값을 지우면 resume 실행의 봉인
  실패가 다시 `prejournal_failure`가 되어, 이미 DB를 리셋한 후보의 claim이
  원장에서 빠진다 — 그 커밋이 닫으려던 바로 그 결함이다. **같은 커밋에서
  M-1은 동작 테스트를 받고 M-2는 받지 못했다**는 것이 요점이다.
- **pinset을 식별한 뒤 경로 계산이 실패하면 해제하고 있었다.** 경로 계산은
  lifecycle 4개 키 밖(cache-target 10개 · `COMPOSE_PROJECT_NAME` 정규식 ·
  state root canonical)까지 보는데 그 전에 검증되지 않는다. 규칙을 갈랐다 —
  **식별 전은 해제, 식별 후는 유지.**
- **봉인이 오늘의 진단 경로를 막았다.** `candidate_compose_build`를 봉인하면서
  어느 서비스가 죽었는지가 사라졌다. 오늘 그 정보가 없었다면 PinVi 원인을
  못 짚었을 것이다. fan-out이 이미 한 곳에 있으므로 그 자리에서 실어 보낸다.
- **내가 쓴 문서 세 곳이 틀렸다.** 코드가 구현하지 않는 규칙을 안전하지 않은
  방향으로 단정했고(§9), 파괴적 재실행을 "진단"으로 안내했으며(오늘 내가 실제로
  그렇게 했다 — 원장에 아무것도 남기지 않고), §8은 존재하지 않는 단언과 틀린
  lock 순서를 가리키고 있었다.

### 남은 것

재시도 잔여물 수거 job, 런타임 이미지 크기(PinVi 쪽 후속), `environment_admission`
이 세 지점을 한 이름으로 덮는 것(어느 블록이 닫혔는지 구분되지 않는다),
`c6c_deployment_lock`이 root `.env` 회전보다 뒤에 잡히는 것.

## 2026-09-02 — rebuild ledger: 소비하지 않은 후보를 태우던 claim을 해제한다

M05 launcher에 적용했던 감사 렌즈를 형제 `run-pinned-rebuild-once`에 처음 댔다.
이 파일을 **실제로 실행하는 테스트가 0건**이었다.

**blocker.** launcher는 `ktdctl` 실행 전에 `O_EXCL` claim을 쓰고 어떤 경우에도
해제하지 않았다. 그런데 CLI는 durable journal 이전에 fail-close하면 result에
`classification: prejournal_failure`를 명시한다 — 즉 이번 실행이 journal을 쓰지
않았음을 스스로 적어 준다. launcher는 그 파일을 dict인지만 보고 버렸다.
그 분류를 내는 stage에 `application_base_images`(`docker pull`)와
`application_builder`(빌드 중 네트워크)가 있어, **레지스트리 rate limit 한 번이
회전 사이클 1회를 태웠다.** 저장소 역사의 `53d4639f`·`6269138f`가 이 계열이고,
`docs/tasks.md`는 "rebuild가 중단되고 그 claim이 탄다"를 피해 기전으로 이미
적어 뒀다 — 원인(fsync)은 고쳤는데 증폭기(claim)가 그대로였다.

소각(claim 유지)은 기본값으로 두고 **해제만 양성 증거에 걸었다.** 해제는 삭제가
아니라 `<pinset>.prejournal-NN` 개명이라 원장이 보존된다.

**적대 리뷰 2인이 이 수정 자체에서 다시 여섯 건을 찾았다.**

- 문서가 정반대를 지시하고 있었다 — 유일한 트러블슈팅 절이 `rotate-pair
  --block-previous`(= 소각)를 안내해, 코드가 살려 둔 후보를 사람이 태우게 된다.
  §9에 해제 규약과 재시도 절차를 신설했다(이 커밋).
- 해제 판정이 `chown`/`chmod`/`mv` **뒤**에 있었다. 그 셋은 `set -e` 아래라
  ENOSPC/EIO면 스크립트가 먼저 죽는데, 디스크가 차서 빌드가 prejournal에서
  실패한 경우가 바로 그 상황이다 — **재시도가 가장 정당한 순간에 해제가
  실행되지 않는다.** 판정을 `result_tmp` 대상으로 앞으로 옮겼다.
- 해제 사실의 유일한 증거가 아무도 읽지 않는 0700 디렉터리의 파일명이었다.
  형제 launcher의 `claimed` 마커와 같은 형태로 `output_dir/claim-released`를 남긴다.
- stage allowlist를 없앴다. `PinnedRuntimePrejournalFailure.__init__`이 이미 같은
  집합으로 stage를 검증하므로, launcher 사본은 위험 방향을 막지 못하고 **좁아지는
  방향(= 재시도 가능한 후보 소각)만** 만든다. 형제 launcher에서 tenant 어휘를
  걷어낸 것과 같은 판단이다.
- 시도 상한 32 → **5**. 32는 M05(짧은 실행)에서 복사한 값인데 여기선 1회가
  1~2시간 + 이미지 4개 풀 빌드이고 잔여물 수거 job이 없다.
- `"the candidate was not consumed"` 문구를 좁혔다. `prejournal_failure`는
  "이번 실행이 journal을 쓰지 않았다"이지 "후보가 소비된 적 없다"가 아니다 —
  resume 실행도 이 분류를 낼 수 있다.

그리고 리뷰 대기 중 **내 수정 자체의 버그**를 자체 검증에서 잡았다: `os.rename`은
POSIX에서 대상을 조용히 덮어써 `FileExistsError`로 빈 슬롯을 찾는 루프가 동작하지
않고, 두 번째 실패가 첫 기록을 파괴했다. `os.link` + `unlink`로 create-only
의미론을 만들었다.

셸을 진짜 bash로 실행하는 동작 테스트 11건을 신설했다. mutation 3종 확인.

**후속으로 남긴 것**: `classification: unclassified` 구멍(admission gate와 seal 밖
pre-journal 구간 ~107줄이 전부 여기로 온다 — 근본 수정 위치는 launcher가 아니라
`rebuild_pinned_runtime`이다), OOM-kill/기동 실패의 소각, 재시도 잔여물 수거 job.

## 2026-09-02 — frontend 컴포넌트 렌더 테스트 인프라 도입 + 오류 표시 분기 회귀 테스트 (GM-12 후속)

`docs/tasks.md`에 남아 있던 GM-12 항목("컴포넌트 렌더링 테스트 인프라 자체가
없다")을 이행했다. `jsdom`, `@testing-library/react`/`jest-dom`/`user-event`/`dom`을
devDependencies로 추가하고(npm이 실제로 해석한 React 18 peer 호환 버전), `vitest.config.mts`의
`environment`를 `node`→`jsdom`으로, `include`에 `*.test.tsx`를 추가하고
`setupFiles: ['./src/vitest-setup.ts']`(`@testing-library/jest-dom/vitest` import)를
달았다. 기존 3개 순수 로직 테스트는 jsdom 아래서도 그대로 통과함을 확인했다.

예상 밖의 블로커: 이 프로젝트의 Vite(vitest가 무설치로 끌어온 8.2.2)는 SSR 모듈
변환에서 `.tsx`의 JSX를 확장자만으로 인식하지 않아 `@vitejs/plugin-react` 없이는
테스트 파일 자체가 파싱 에러로 죽었다 — Next.js는 SWC를 쓰므로 이 프로젝트에 원래
없던 의존성이었다. `@vitejs/plugin-react@6.1.1`을 추가해 해결했다.

`@tanstack/react-query`용 `frontend/src/test-utils.tsx`에 `renderWithQueryClient()`를
추가하고(테스트마다 새 `QueryClient`, `retry: false`), `SourceStatusPanel`(2건) ·
`ContainerDetailModal`(2건 + production 은닉 전용 1건) · `AdminSettingsPanel`(3건, 감사
노트가 지목했던 `loadPublicKeys` 상태 초기화 버그의 현재 수정 동작 회귀 포함) 세 컴포넌트의
오류 표시 분기에 회귀 테스트 8건을 추가했다. `postJson`/`deleteJson`이 `api.ts` 내부에서
`apiJson`을 모듈 스코프로 직접 참조해 export만 mock해서는 안 잡히는 함정, `IS_DEV`가
모듈 최초 평가 시 한 번만 고정되는 상수라 `vi.stubEnv` 검증에 파일 단위 격리 +
그 파일 안에서의 첫 동적 `import()`가 필요한 함정을 실측으로 확인하고 반영했다. 8건
전부 mutation-test로 비어있지 않음을 확인(해당 조건부 렌더를 일시적으로 깨고 그
테스트만 실패 → 정확히 원상복구, `git diff --stat` 0으로 확인). 상세 내역은
`docs/tasks.md`의 GM-12 완료 항목 참고. 전체 frontend type-check/lint/test(8
files, 31 passed)/build 통과.
