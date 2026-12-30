## 2026-12-23 — 관리 화면 접속 제한과 프록시 단 수

설계, 명령, 켜는 순서는 [admin-access.md](admin-access.md)다.

## 2026-12-23 — 다음 Manager 설치 뒤 할 일

- [ ] geo 백업 경보는 규칙 사본이라 설치만으로 켜지지 않는다. [weather-alerting.md](weather-alerting.md) §5의 명령으로 `prometheus`를 한 번 다시 만들고
  `/api/v1/rules`에 새 규칙이 있는지 본다.
- [x] 도시철도 노선 순서 경보와 관리 화면 접속 제한 경보는 Manager가 시작할 때 읽는 `config/plane-watchdog.yml`에 있다. 설치하면 바로 돈다.

- [ ] forest 산사태 예보 경보 규칙도 사본이다. 설치 뒤 `prometheus`를 한 번 다시 만든다.

## 2026-12-23 — PinVi 관리자 로그인 분리의 Manager 쪽

- [/] `T-PINVI-ADMIN-LOGIN-20261223` — 저장소 등록, 첫 값 복사, 이전 이미지로 되돌리기 허용은 넣었다. 순서는 [ui-password.md](ui-password.md) §3.7이다.
  - [ ] PinVi 구현이 끝나면 실제 이미지에서 비밀번호 변경 API의 빌드 파일 경로와 변수 이름을 등록 표와 맞춰 본다.
  - [x] PinVi가 더 받을 설정(공개 주소, 프록시 단 수, API와 나누는 내부 비밀)을 compose에 더한다.
  - [x] 재구축의 PinVi 확인에서 관리자 로그인을 뺀다. 읽기 명령이 있는 이미지는 컨테이너 안에서 확인하고, 관리자 쪽만 틀리면 되돌리지 않고 경고한다.
  - [ ] 읽기 명령이 있는 실제 PinVi 이미지로 이 확인을 한 번 돌려 본다.
  - [x] M05 격리 시험이 PinVi 관리 웹에 로그인해 관리 API를 읽는다.
  - [ ] 바꾼 M05 격리 시험을 새 PinVi 이미지로 한 번 돌려 본다.
  - [ ] 이전 이미지로 바꿀 때 migration이 돌지 않는지 PinVi 후보 적용과 되돌리기를 격리 환경에서 확인한다.

## 2026-12-26 — [향후] `--enable-transport-metrics` 정리

- [ ] `T-TRANSPORT-METRICS-APPROVAL-20261226` [향후] — `apply-core-candidate transport`의 이 옵션은 승인 파일(FD)을 요구하지만 누가 어떻게 만드는지 문서도 도구도 없다.
  옵션을 없애거나, 검토자와 만드는 절차를 정한다(다음 업데이트).

## 2026-12-26 — [향후] 통합 시험이 끝난 뒤 정리가 느린 일

- [ ] `T-IT-CLEANUP-20261226` [향후] — 통합 시험이 컨테이너를 지우는 Docker 명령(`docker rm --force --volumes`, `docker compose down --volumes`)이 제한 시간 120초를 넘겨
  전체 시험이 실패로 끝난 일이 있다. 시험 내용은 통과했고 다시 돌리면 통과한다. 원인을 찾고, 정리에 실패해도 시험용 네트워크가 남지 않게 한다.

## 2026-12-23 — [향후] 한 철에만 도는 일정의 tick 경보

- [ ] `T-WATCHDOG-OFF-SEASON-20261223` [향후] — 한 철에만 도는 일정(예: `0 * * 5-10 *`)만 있는 location은 쉬는 철에 "tick 없음" 거짓 경보가 난다.
  tick 판정에서 `cron_season`이 `None`인 일정을 뺀다. 지금은 그런 일정이 없다.

## 2026-12-23 — [향후] Weather 교체가 중간에 멈추면 옛 컨테이너 다시 켜기

- [ ] `T-WEATHER-CANDIDATE-RESTORE-20261223` [향후] — Weather 후보 교체는 세 서비스를 먼저 멈춘 뒤 상태 저장, 백업, migration, 새 컨테이너 만들기를 한다.
  그 사이에 실패하면 Weather가 멈춘 채 남는다. 지금은 사람이 보고 다시 켠다.
  - schema가 그대로이고 옛 컨테이너가 남아 있으면 그 컨테이너를 다시 켠다. migration이 끝난 뒤에는 켜지 않고 지금처럼 멈춘 단계만 알린다.
  - 단계마다 실패를 넣어 어느 경우에 다시 켜지는지 시험한다.

## 2026-12-23 — [향후] Dagster의 `SUSPENDED` 상태를 스크립트 두 개에 반영

- [/] `T-DAGSTER-SUSPENDED-20261223` [향후] — `dagster.yaml`의 `suspended_runs`를 **켜기 전에** 고친다. 꺼져 있으면 이 상태가 생기지 않는다.
  - [x] `scripts/n150_cache_retention.py`: 캐시를 지우기 전에 실행 중 작업을 셀 때 host가 1.13.35 이상이면 함께 묻는다.
  - [ ] 이 스크립트는 Manager 설치로 바뀌지 않는다. [설치 문서](n150-cache-retention.md)대로 서버의 사본을 바꾼다.
  - [x] `scripts/dagster-shared-cutover.sh`: 앱을 옮길 때 남은 작업을 세는 SQL과 취소할 작업에 넣었다.
  - [x] 공용 상태 목록(`services/_common/dagster_diagnostics.py`)을 common의 [T-513](https://github.com/digitie/kor-travel-common/blob/main/docs/tasks/T-513-consumer-followups.md)에서 고친 Python 1.15.0으로 받았다. Manager는 이 목록을 아직 쓰지 않는다.
  - [ ] `plane_watchdog_restart.py`와 `plane_watchdog_probe.py`의 실행 중 목록은 자체 목록이라 Common을 받아도 바뀌지 않는다. 재시작하면 끊길 작업을 세는 곳이라, 멈춘 작업을 넣을지는 따로 정한다.

## 2026-12-23 — [향후] 재구축 전 DB 버전 확인 다듬기

- [ ] `T-REBUILD-PRECHECK-20261223` [향후] — 재구축이 앱을 멈추기 전에 DB 버전을 보는 확인([배포 문서](prod-deployment.md) §8.1)을 다듬는다.
  - [ ] Alembic 버전 표는 있는데 비어 있는 DB를 거부할 때 원인을 문구에 적는다.
  - [ ] 후보 이미지 안에서 도는 확인 코드를 대역 없이 실행하는 시험을 더한다.

## 2026-12-23 — 컨테이너가 쓰는 옛 release를 설치기가 지우던 문제

- [ ] `T-RELEASE-GC-BIND-20261223` — 설치기가 옛 release를 지울 때 그 폴더를 쓰는 컨테이너를 보지 않던 문제.
  - [x] 지우기 전 확인: 컨테이너가 쓰는 release는 남기고 이름을 알린다. 설치 root를 거쳐 폴더를 붙인 도는 컨테이너도 본다. Docker에서 확인하지 못하면 지우지 않는다([설치 절차](prod-deployment.md) §3).
  - [x] Prometheus 재생성 명령에 설치 root 경로를 적는다([경보 규칙](weather-alerting.md) §5).
  - [ ] [향후] 공용 볼륨에 bind 옵션으로 붙인 경로도 본다. 지금은 마운트 원본과 도는 컨테이너의 폴더만 본다.
  - [x] 옛 release를 지우다 실패하면 설치가 종료 코드 1로 끝나고 남은 할 일(`NEXT:`) 안내가 빠진다. 설치는 성공으로 끝내고 알리기만 한다.
  - [x] 40자리 SHA가 아닌 `ktdm-release-*` 폴더는 정리 대상에서 뺀다. symlink도 뺀다. 링크가 활성 release를 가리키면 지우기 전에 표식을 없애는 줄이 링크를 따라가 활성 release의 표식을 지운다.
  - [x] 컨테이너가 조회 중에 사라져 확인에 실패하면 한 번 더 조회한다.
  - [ ] [향후] 이 확인이 없는 옛 설치기로 되돌리면 옛 release를 바로 지운다. 되돌릴 때 새 설치기를 쓰도록 강제할지 정한다.
  - [ ] [향후] 상시 확인: 원본이 없어진 bind를 가진 컨테이너를 운영 화면 "사전 점검"에 표시한다.

## 2026-12-23 — [향후] 백업 이력 화면에 "수동" 표시

- [ ] `T-BACKUP-MANUAL-LABEL-20261223` [향후] — 자동으로 백업하지 않는 role(지금은 forest)을 관리 화면의 백업 이력에 "수동"으로 표시한다. 지금은 신선도
  표에서 빠지기만 해, 일부러 껐는지 등록을 잊었는지 화면으로는 알 수 없다.

## 2026-12-23 — Manager의 Common을 UI 1.9.0과 Python 1.11.0으로 맞추기

- [/] `T-COMMON-190-20261223` — backend 사본을 Common Python 1.17.0, 화면을 1.15.1로 올리고 Node, TypeScript, 고정 버전을 공용 기준에 맞췄다.
  공용 Dagster host 이미지는 Python 3.14와 함께 1.12.0으로 올렸다. 이미지가 쓰는 모듈은 1.16.0에서도 같아 다시 만들지 않는다.
  - [ ] Common #371 채택 때 Transport 재시도 센서 세 개를 하나로 바꾸는 경우와 되돌리는 경우에 정지 전 상태가 올바르게 전달되는지 확인한다.
  - [x] 화면 동작의 차이를 확인한다. 뒤로 가기로 닫는 창은 쓰지 않으므로 `BackDismissRoot`를 두지 않았다.
  - [ ] 설치하기 전에 두 서버의 오프라인 wheelhouse와 Node 26.15.1 런타임을 준비한다.
  - [x] host 이미지를 다음에 만들 때 wheel을 사본과 같은 Common 커밋으로 올리고 `_COPIES_AHEAD_OF_WHEEL`을 비운다. 그 뒤 사본만 1.15.0으로 올렸고, 이미지가 쓰는 모듈이 같아 이미지는 1.12.0으로 둔다.
  - [x] 백업 폴더를 읽을 수 없을 때 빈 목록이 되던 문제의 예상 실패 표시를 지운다.
  - [x] 디스크 화면이 `docker system prune`을 권하지 않게 한다.

## 2026-12-23 — n150 이미지 load 때 서버 전체가 느려지는 문제

- [ ] `T-IMAGE-LOAD-IO-20261223` — 큰 웹 이미지를 n150에 load하는 동안 디스크가 바빠져 같은 서버의 다른 앱까지 응답이 늦어졌다. 보내는 속도를
  제한한 것만으로는 막지 못했다. 푼 크기 270MB인 레이어 하나를 풀 때도 새 접속이 6.8초까지 느려졌다(실패는 없음).
  - [ ] 큰 레이어 나누기: PinVi 웹과 Map·Concierge UI 이미지의 레이어를 푼 크기 기준 150MB 이하로 만든다. 완료 기준은 load 중 새 접속이
    3초를 넘지 않는 것이다.
  - [ ] load 때 디스크 쓰기 제한: 압축을 푸는 쪽은 Docker와 containerd라 명령에 붙인 `nice`·`ionice`가 듣지 않는다. 데몬 쪽 쓰기 제한을 검토하고
    소유자 승인 뒤 적용한다.
  - [ ] load를 멈추는 기준을 이미 맺은 연결의 검색 응답에서 새로 맺는 접속의 응답으로 바꾸고 [배포 문서](prod-deployment.md)에 적는다.

## 2026-12-23 — [향후] runtime pin 기록의 시각 검증 강화

- [ ] `T-PIN-TIME-20261223` [향후] — pin 요청·pin registry·실행 registry가 시각을 자릿수로만 검사해 `99:99:99` 같은 없는 시각도 통과한다.
  `runtime_pin_request.py`, `runtime_pin_registry.py`, `runtime_execution_registry.py`의 `_TIMESTAMP`를 쓰는 검사가 실제 날짜와 시각인지도 보게 한다.
  Python 버전과 무관한 기존 문제다. 고칠 때 두 호스트의 기존 파일이 계속 읽히는지 먼저 확인한다. 선행: 24시를 거부하는 공용 함수를 넣는 #758 병합.

## 2026-12-22 — [향후] kor-travel-forest 등록과 n150 배포

- [ ] `T-FOREST-20261222` [향후] — 숲·산 데이터를 맡을 새 앱을 대상으로 등록하고 n150에 배포한다. 포트, DB, 공용 Dagster, 비밀값, 백업, 경보와
  순서는 [제안](proposals/2026-12-22-forest-onboarding.md)에 있다. 선행: forest의 교통 데이터 삭제 PR(#2) 병합.
  - [x] 등록 준비(꺼 둔 상태): 포트 대역, 대상·배포 묶음, 배포 코드 매개변수화, DB one-shot, 접속 예산, 백업 좌표, Dagster
    위치·상한. [켜는 방법](forest-onboarding.md)
  - [ ] 다른 저장소의 12400번대 정리: PinVi `PINVI_PROMETHEUS_PORT`, concierge `MCP_PORT`, Map·geo·PinVi 문서의 "Prometheus 12401"
  - [ ] 켜기 직전에 접속 최고를 다시 재기. 62를 넘으면 먼저 여유를 만든다([접속 예산](pg-connection-budget.md) §3.3)
  - [ ] 등록 켜기(같은 문서 2~4절)
  - [ ] amd64 이미지 확인, 배포, 지표·경보, 되돌리기 연습
  - [ ] 공개 지도 띄우기와 표식 등록([순서](forest-onboarding.md) 6절). 선행: 숲·산 이전(forest #36) 배포, 첫 수집, 공개 도메인용 지도 키
  - [ ] [향후] 멈춘 앱과 공용 Dagster 고장을 나눠 보이기: 지금은 등록된 코드 서버가 하나만 멈춰도 공용 daemon과 webserver가 `unhealthy`가 되고,
    `~/preflight.sh`가 관계없는 Map·PinVi 재구축까지 막는다. 재구축 코드는 자기 위치만 보므로 막는 것은 preflight뿐이다. forest 등록과는 따로 정한다.

## 2026-12-22 — 관리자 비밀번호 변경 기능의 가용 여부

- [x] 원인 확인과 표시: 준비 상태 조회의 503은 기능이 꺼진 기본 상태다. `ktdctl ui-password status`와 운영 화면 "사전 점검"이 앱마다 가용 여부,
  로그인 방식, 조치를 보인다([ui-password.md](ui-password.md)).
- [x] 여섯 앱 모두 켜기로 결정(소유자, 2026-12-22). 정식 구성, 배포 전 관문, 준비·켜기·백업·복원 명령, 격리 리허설
- [ ] **운영 담당**: [켜는 순서](ui-password.md#3-켜는-순서)대로 Weather, Transport, Map, Concierge, Geo. Forest는 첫 배포부터
- [ ] **운영 담당**: 두 호스트에 `ui_password` 백업 cron
- common: 저장소 미설정과 저장소 고장의 오류 코드를 나누는 일은 common 작업에 전달했다.

## 2026-12-18 — [향후] 컨테이너 베이스 이미지를 common T-510 권장안으로 통일

- [ ] `T-BASEIMG-20261218` [향후] — 모든 이미지를 common [컨테이너 베이스 이미지 권장안](https://github.com/digitie/kor-travel-common/blob/main/docs/standards/container-base-images.md)
  (Common `T-510`, 권장안·강제 아님)의 베이스로 통일하고, 발견 사항 최적화도 함께 진행한다. common §9 도입 순서 1번, 크기 S~M.
  - [x] [공용 빌더·GC·binfmt 절차](prod-deployment.md#2-소스설정-전달)를 기록했다.
  - [x] Dagster host는 Python 3.12 slim trixie, 두 gateway는 nginx 1.30 alpine의 다중 플랫폼 index에 고정했다.
  - [ ] ADR-67에 따라 WSL에서 호스트별로 빌드하고 운반한 뒤 각 호스트의 실제 Compose 프로젝트를 확인해 전환한다.
  - 증거(§9 측정 항목): 두 arch 빌드 성공, 전후 이미지 크기, 같은 builder cold·warm 빌드 시간. 고른 digest는 Common `T-510`
    §최근 채택 digest 표에 남긴다(첫 채택 저장소). 권장과 다르게 남기는 것은 이유 한 줄(§10).

## 2026-12-18 — Map UI 신뢰 프록시 단 수 전달(향후, n150 배포 뒤)

- [x] compose `kor-travel-map-ui` env에 `KOR_TRAVEL_MAP_UI_TRUST_PROXY_HEADERS`를 기본 `0`으로 전달한다([docker-management.md](docker-management.md)).
- [x] 모든 관리 화면이 함께 쓸 새 이름(`<앱 접두>UI_TRUSTED_PROXY_HOPS`)을 옛 이름과 같이 넘긴다.
- [ ] 여섯 앱의 배포 이미지가 새 이름을 읽으면 옛 이름을 지운다.
- [ ] `/readyz`를 여는 앱의 준비 상태를 화면과 경보에 보인다(`ready_path`). 앱들이 Common 1.16으로 배포된 뒤에 설치한다.
- [ ] Manager 로그인도 공용 로그인 제한 기준에 맞춘다. Manager 화면의 접속 규칙과 프록시 설정을 정하는 2단계에서 함께 한다.
- 값을 정하는 일은 common [T-517](https://github.com/digitie/kor-travel-common/pull/304)에서 한다.

## 2026-12-16 — 공용 1.3.0 전환

- [x] [공개 API 키 발급과 대화상자 초점 복귀](proposals/2026-12-16-common-shared-next.md)를 공용 모듈에 연결하고 격리 사본에서 회귀 시험을 마쳤다.
- [x] 독립 실행용 파이썬 사본을 동기화하고 승인된 파일만 불러오는지 검증했다.
- [ ] 정식 배포본에 맞춰 공용 원본 참조와 UI 패키지를 갱신하고 통합 검증한다.

## 2026-12-12 — 앱 runtime DB 역할 분리(ADR-74)

- [x] 저장소 구현: geo·concierge runtime LOGIN one-shot, registry `ops_console.runtime_roles` 둘째 항목, PG18 실컨테이너 시험
  ([runtime-db-roles.md](runtime-db-roles.md)).
- [ ] 적용: n150 concierge(Claude) §7.1 · odroid geo(Codex) §7.2 — `.env` 비밀번호 → one-shot → `ops-monitor provision`·`verify`.
- [ ] 앱 전환(geo·concierge 에이전트) §6 — migration 권한 → runtime smoke → DSN 전환. 전환 7일 뒤 registry에서 소유 역할 제거(Manager PR).
- [ ] 후속: weather·transport·pinvi는 원장 채택 때 one-shot 추가 · n150 `pinvi` DB PUBLIC CONNECT 미회수 확인 · `ops-monitor verify`에 소유자 구성원
  드리프트 검사 · concierge migration one-shot · 기존 db-init `ALTER ROLE … PASSWORD` 통계·로그 끄기(그 문서 §9).

## 2026-12-12 — 공용 PostgreSQL 접속 예산(운영 콘솔 연결 추가 전)

- [x] 두 호스트 공용 instance 읽기 전용 실측·앱별 pool 인벤토리·예산표 — [pg-connection-budget.md](pg-connection-budget.md). `max_connections` 100,
  비-superuser 자리 97, 15일 최고 n150 59·odroid 56. pool 상한 합은 이미 자리를 넘는다(과다 약정). `targets validate` 정적 합계 검사는 넣지 않는다(§6, ADR-50).
- [ ] 수집 경보: instance 전체 client 연결 / 자리 규칙(최근 3회 연속 80% 주의·95% 위험) — 지표 `ktdm_shared_postgres_client_connections`는 이미 있다(§5).
- [ ] 앱 후속(각 저장소, 문서 §4): 운영 콘솔 pool 프로세스당 5(2+2 + leader 1, geo 기본 4+4 → 2+2) · Concierge MCP 2+2·API 5+5 · PinVi API 5+5 ·
  weather API·run worker pool을 env로 조정 가능하게(권장 5+5·2+2) · geo code-server `KTG_PG_POOL_SIZE=2`·`KTG_PG_MAX_OVERFLOW=2`(odroid env, Codex).
- [ ] 소유자 결정: n150 `max_connections` 150(C6c 허용 목록 변경 + 공용 postgres 재기동 창). 서두르지 않는다 — §4 권장으로 실측 최고 + 새 몫이 80% 안이다.

## 2026-12-12 — 공용 운영 콘솔 외부 선행(kor-travel-common ops console)

- [ ] common 운영 콘솔(common PR #112, `docs/architecture/ops-console.md`·ADR-022·023)의 Manager 소유 외부 선행 — 요약
  [platform-topology.md](platform-topology.md) §11. 앱 단계: Map·PinVi P1(진행 중, common P0 먼저), geo·transport·weather P2(나중, 다른 에이전트).
  - [x] 저장소 구현(2026-12-12, ADR-73 — [ops-console-prerequisites.md](ops-console-prerequisites.md)): n150 node_exporter(정본
    `deploy/host-monitoring/compose-mon.yml`, `node` `host: all`, scrape 파생) · 읽기 전용 Prometheus 질의 gateway `12107`(odroid 앱 경로) ·
    `ktdctl ops-monitor provision|verify`(`kt_ops_monitor`·`ops_monitor` v1, PG18 실컨테이너 시험) · `KT_OPS_TELEGRAM_*` 정본 두 키(다섯 앱 API +
    수집 경보) · registry `ops_console` → 앱 API env `KT_OPS_*`·`ktdctl ops-console env`. 브리지 leader 세션: 공용 instance에 pooler가 없어 앱 DSN이
    곧 직접 연결이다(별도 DSN 불필요).
  - [ ] 운영 적용(Codex) — 그 문서 §5: 두 호스트 `.env`에 `KT_OPS_TELEGRAM_*` → 설치 → n150 node_exporter → n150 `prometheus`·gateway 재생성 →
    두 호스트 `ops-monitor provision`·`verify` → 확인(§5.2).
  - [ ] 소유자(OPNsense): 다섯 앱 API backend `timeout tunnel` ≥ 60초 확인(§4.2) — 앱 WS 채택 전.
  - [x] 실시간 채널 ticket 서명 비밀(2026-12-12, ADR-73 보강 — 그 문서 §4.3): registry `ticket_issuers`·`ticket_verifiers`, root `.env`
    `KT_OPS_LIVE_TICKET_SECRET_<APP>` → 컨테이너 `KT_OPS_LIVE_TICKET_SECRET`(여섯 앱), `targets validate` 판정, concierge 정본 이름 이전.
  - [ ] 운영 적용: n150(Claude) `MAP`·`PINVI`·`CONCIERGE` 키 생성, odroid(Codex) `GEO`·`WEATHER`·`TRANSPORT` 키 생성 — §4.3 스니펫. concierge 앱이
    `KT_OPS_LIVE_TICKET_SECRET`을 읽는 concierge PR(조정자). 각 앱 채택 PR이 그 이름을 읽는다.
  - [x] **우선(보안, 적대 리뷰 #691)** 저장소(2026-12-12): `12102` loopback·lifecycle 제거·registry `metrics_port`·공개 host 제거
    ([ADR-73 후속](decisions.md)). 실측: 공개 host가 인증 없이 인터넷에서 닿았고 lifecycle이 켜져 있었다.
  - [ ] 적용: n150 `prometheus` 재생성(Claude) → 소유자 OPNsense HAProxy의 `prometheus.digitie.mywire.org` backend 제거 → n150 root `.env`
    `KTDM_PROD_URL_PROMETHEUS` 삭제. 아래 원문은 기록이다.
  - 원문: n150 Prometheus `12102`의 LAN 노출과 `--web.enable-lifecycle`(인증 없는 `/-/quit`·`/-/reload`)을 닫는다 —
    `12102`를 `127.0.0.1`로 묶고 lifecycle을 뺀다. 그 전에 `12102`를 LAN으로 부르는 쪽(공개 host `KTDM_PROD_URL_PROMETHEUS`의 HAProxy backend,
    운영자 PC)을 확인해 질의 gateway(`12107`) 또는 SSH 터널로 옮긴다. Grafana·수집 경보·Prometheus 자기 수집은 이미 loopback이다.
  - [x] 옛 `KTDM_ALERT_TELEGRAM_CHAT_ID` 퇴역(2026-12-12 저장소) — `targets validate` 경고 기간. [ ] 적용: n150 root `.env`에서 그 줄 삭제(Claude,
    설치 뒤 경고 확인 → 삭제 → 경고 없음). [ ] 후속: 경고를 거부로 올리기(두 호스트에서 사라진 것 확인 뒤).
  - [x] 설치 정본 경로를 `prod-deployment.md` §3 블록 하나로(2026-12-12). [ ] 적용: n150 `~/install-mgr.sh` 퇴역(소유자/Claude — 지우거나 이름 바꾸기).
  - [ ] 후속: odroid compose-mon.yml 정본 수렴(T-OPS-01b), node_exporter `0.0.0.0:12106` 노출 축소 여부(odroid 방화벽 exporter 집합과 함께),
    앱 채택 뒤 Prometheus `--query.timeout`·`--query.max-samples` 실측 조정, geo·weather·transport 콘솔 채택 때 `ktdctl ops-console env` 줄 반영(앱 P2).

## 2026-12-12 — n150 공용 Dagster storage·공용 PG·좀비(M2, #686)

- [x] run 보존 30/90일(소유자 결정, n150·odroid — ADR-66 정정) + job별 최신 SUCCESS 보호, sensor FAILURE tick 보존 30→14일, n150 PG
  `effective_cache_size` 4GB·`wal_buffers` 64MB·`jit` off(ADR-72), rustfs·cAdvisor `init: true`+exec 형식 점검(소스·테스트·기록).
  `pg_stat_statements.max`·Dagster `idx_job_tick_timestamp`는 근거와 함께 그대로 둔다. [보존](dagster-storage-retention.md) §6·[tick](dagster-tick-index.md)·[PG](shared-postgres-onboarding.md) §16
  - [ ] Map P1 회전 때 브리지 활성화 확인. Map 공용 로그 배포 확인 뒤 Map·PinVi API에 로그 읽기 비밀 연결.

- [ ] 적용(Codex·소유자) ① 두 호스트 Manager 설치(보존은 다음 일요일 timer부터 — 첫 apply 전 각 호스트 dry-run) ② **그 뒤** n150 plane 수렴 —
  #684 큐 세 키와 sensor tick 보존이 함께 간다(daemon·webserver; odroid는 #684 게이트대로) ③ n150 공용 PG 재생성(§16, 다른 창 — 설치와
  재생성 사이 손 명령은 `--no-deps`) ④ rustfs·cAdvisor 재생성 `up -d --no-deps rustfs cadvisor`(`--dry-run` 먼저 — rustfs는 지금
  `/root/rfskey/rustfs-projection.yml` 출처라 label·설정 출처가 Manager compose로 바뀌고, 둘 다 로그 상한이 붙는다; `--pull never`로 로컬
  `rustfs:latest`(=실행 중 이미지) 유지; 1주 뒤 두 컨테이너 아래 좀비 0 확인).
- [ ] 확인: 48시간 뒤 n150 enqueue→starting p50(11~19초 → 6~10초 기대), tick DELETE 호출 수(하루 약 17.6만 → 약 2/3), `wal_buffers_full`은
  같은 길이 창끼리, JIT 0. 첫 run 삭제 뒤 `runs JOIN run_tags` 조회 평균(116 ms)과 runs·run_tags·event_logs live 행, watchdog
  `schedule_no_success` 오경보 0.
- [ ] 후속(Map 저장소): ① MOIS 연속 degraded 판정이 직전 완료 전체 run을 Dagster run에서 찾는다 — 사이에 전체가 아닌 SUCCESS가 끼면 30일 뒤
  못 찾아 "degraded 아님"으로 열린다 ② feature operation sensor가 30일 넘게 멈춘 뒤 anchor run이 지워져 있으면 복구 경로가 없다
  ③ code_location 태그·커서 조회의 계획기 오추정(1,435 vs 18,214) — 질의 형태 또는 `run_tags(key, value)` 확장 통계(Dagster 소유 표라 Manager
  storage 준비 단계에서 할지 결정).

## 2026-12-12 — H1 healthcheck 인터프리터 제거

- [ ] **배포 순서(Codex)**: 1단계(HTTP curl·init)는 geo·weather·map·concierge H1 A 이미지(curl 포함) 배포 → 이 compose. Manager 경로의
  compose mutation은 `services/h1_preflight.py`가 자동으로 막으므로 순서가 틀리면 Docker를 건드리기 전에 멈춘다. pinvi-web은 전환형이라
  pinvi #866 이미지와 순서 무관(단 #866 이미지를 이 compose 없이 먼저 올리지 않는다). 2단계(code-server heartbeat)는 Common
  `py-v0.1.0.dev7` 핀 이미지 배포 뒤(게이트가 escalation healthcheck에 dev7을 요구한다). 원자 순서는 `docs/health-cadence.md` H1 절.
- [ ] **odroid 호스트 compose(Codex, 저장소 밖)**: `/opt/kor-travel-odroid/compose.yml`의 geo-api(지금 가능)·geo-ui(geo #665 뒤)·
  weather-api(weather #349 뒤)를 같은 curl exec·`init: true`로, shared-postgres·rustfs·weather-valkey 10초 → 30초. 편집 전
  `docker compose config --format json | python3 scripts/h1-image-capability-preflight.py <서비스>`로 확인(`docs/health-cadence.md`).
- [ ] H1 사전 점검 범위 밖으로 남은 compose mutation: 운영자가 손으로 치는 `docker compose up`(Manager CLI 밖)과 odroid 호스트 compose —
  `scripts/h1-image-capability-preflight.py`로 먼저 본다(`docs/health-cadence.md` H1 절). entrypoint 판정은 휴리스틱이다(같은 절 "한계").
- [ ] **T-H1-PINVI-WEB-EXEC**: pinvi-web healthcheck은 배포 순서 교착(H1 리뷰 P1)을 피하려고 전환형(curl 있으면 curl, 없으면
  Node fetch, CMD-SHELL)이다. n150 pinvi-web이 pinvi H1 A 이미지(curl)로 바뀐 것을 `docker exec <c> command -v curl`로 확인한 뒤
  다른 서비스와 같은 curl exec 형식으로 줄인다(점검마다 sh 하나를 덜 띄운다).
- [ ] 적용 뒤 확인: `docker inspect` Health 로그가 curl/find 한 줄, unhealthy 0, 호스트 fork율(odroid 41/s 기준) 비교.
- [ ] 후속(H1 범위 밖): 공용 daemon(360초)·webserver(90초) probe는 아직 `python -I -c`다(분당 약 0.83회). digest 대조를 Manager 감시로
  옮기거나 dagster-host 이미지에 Common heartbeat를 넣는 방안.

## 2026-12-14 — 공용 Dagster 중복 시작 방지

- [x] [StartRun 시간 초과 재제출 방지](dagster-queue-budget.md)와 실제 큐 회귀 시험
- [ ] 병합 후 소유자 적용 및 48시간 중복 시작·시작 감시 실패 비교

## 2026-12-11 — 공용 Dagster 큐 확인·launch 병렬화, odroid 메모리·상태 점검 감사

- [x] `run_queue` 15초·`dequeue_use_threads`·`dequeue_num_workers: 2`(소스·테스트·digest). [자세히](dagster-queue-budget.md)
- [ ] **게이트**: transport #366·#367이 odroid(그리고 옛 transport면 n150)에 배포된 뒤에만 수렴 — 수렴이 main의 `highway` 상한 제거·
  watchdog `realtime_collection_job` 전환(#682)을 함께 가져온다. #683(PG 재생성)과 다른 창.
- [ ] 적용(소유자·Codex): `dagster-instance-config prepare` → `dagster-plane converge --dry-run`(마운트 파일 대비 diff 검토: highway 3줄·
  run_queue 3키·Map logger 3개) → `--confirm`(daemon·webserver만). odroid는 호스트 파일 `/opt/kor-travel-odroid/config/dagster-shared/dagster.yaml`도
  같은 내용으로(사본 남김). 48시간 뒤 큐 대기·launch·StartRun p50/p90, 한 확인에 2개 이상 꺼낸 횟수, 재제출 수·"unexpectedly exited with
  code 0"·`CollectionLeaseLost`, 같은 weather code-server 동시 StartRun, load·liveness 실패 비교. 나빠지면 세 키 모두(30초·threads off) 되돌림.
- [ ] 호스트 쪽(Codex·소유자): weather code-server·geo API memswap ≠ mem_limit 정리 여부 결정. geo·transport 저장소에 30초 Python 점검을
  curl 또는 90초로 바꾸도록 전달. [감사](reports/2026-12-11-odroid-memory-probe-audit.md)

## 2026-12-11 — odroid 공용 PG WAL 튜닝(ADR-71)

- [x] 값 결정·기록: `max_wal_size=8GB`, `wal_compression=lz4`(ADR-71, onboarding §15, `.env.example` odroid 예시, 백업 예약분 8GB 테스트).
- [ ] **odroid 적용(Codex, 소유자 승인 창)**: 호스트 compose(`/opt/kor-travel-odroid/compose.yml`) `kor-travel-shared-postgres` `command`의
  `max_wal_size=2GB`→`8GB`, `-c wal_compression=lz4` 추가 → `CHECKPOINT` → `up -d --no-deps kor-travel-shared-postgres`(`--dry-run` 먼저). 전
  tenant 약 30초 순단. STARTED run 0일 때(geo `full_load_batch` 등 장기 run 뒤), 공용 Dagster 큐 변경(#684)과 다른 창. 명령은 `sudo`(project
  `.env` root 0600). 적용 전 `pg_stat_checkpointer`·`pg_stat_wal` 값과 며칠치 PG 로그 checkpoint 줄을 적어 둔다(초기화하지 않는다). 절차는 onboarding §15.
- [ ] 적용 24~48시간 뒤: requested checkpoint 비율·하루 WAL 바이트·`wal_fpi` 증가분·`pg_wal` 크기를 ADR-71 "결과"와 journal에.

## 2026-12-22 — Map Valkey

- [x] `T-MGR-MAP-VALKEY` 종료: 서비스 정의(#750)와 감시 규칙·probe·설정·시험(#753) 제거
- [x] 소유자 결정(2026-12-22): Map의 주소 조회 캐시로 다시 쓴다. Map 코드가 준비될 때까지 컨테이너를 그대로 둔다([지금 상태](docker-management.md) §7.3b)
- [ ] Map 쪽 요구가 나오면 서비스 정의, 환경 변수, 감시를 다시 더한다

## 2026-12-03 — weather 경보 평가·발송 공백 닫기(ADR-70)

- [x] 중앙 Prometheus가 weather API(odroid `12201`, bearer secret `kor-travel-weather-metrics-token`)·code-server(job
  `kor-travel-weather-dagster`)를 수집하고 `config/prometheus/rules/`(weather 규칙 사본, source commit 머리말)를 읽는다 — registry
  `metrics_job`·`metrics_bearer_secret`, 파생물·compose secret·rules 디렉터리 bind·`compose_binds`.
- [x] 수집 경보 규칙 `prometheus_alerts`·`prometheus_unreachable`(firing → 위험/주의, Telegram 기존 경로), 시험
  (`test_prometheus_rules.py`·`test_plane_watchdog_prometheus.py`), CI promtool 검사, `docs/weather-alerting.md`·plane-watchdog §3.4.
- [ ] **n150 적용(Codex)**: `docs/weather-alerting.md` §5 — token 해시 일치 확인 → Manager 설치 → `targets validate` → `prometheus`
  재생성 → targets·rules·alerts·패널 확인.
- [x] **소유자**: chat id — ADR-73으로 `KT_OPS_TELEGRAM_CHAT_ID`가 정본이 됐고 두 호스트에 들어가 있다(2026-12-12 확인, 옛 키는 퇴역).
- [x] **규칙 사본**: weather #328 머지본 `c4af8706`으로 맞췄다(상태 기반 SyncFailed·SchemaDrift·SyncStateUnknown).
- [ ] **적용 순서 게이트**: weather `c4af8706`이 odroid에서 돌고 있음을 확인한 **뒤에만** n150 적용(`docs/weather-alerting.md` §5 0단계) —
  먼저면 `KorTravelWeatherSyncStateUnknown`(`absent(ktw_sync_state_pairs)`)이 거짓으로 울린다.
- [x] **T-MGR-06p — weather 자체 Prometheus 잔재 정리**: registry weather target의 `kor-travel-weather-prometheus`(services·runtime_services·
  containers·container 정의·`compose_binds`), init step `weather-prometheus-rules-reload`, compose 서비스·`config/kor-travel-weather/prometheus.yml`·
  C6c 특권 예외·own 지문 두 줄, `.env.example`·문서. 시험 `test_weather_has_no_own_prometheus`.
- [x] **#673 리뷰 후속**: for-grace-period `1d`·`1w`·`1d2h`(d·w·y) 읽기; Manager·Prometheus 동시 재시작 때 긴 `for` 규칙의 pending을
  해소로 읽던 것 — `plane-watchdog/held-alerts.json`으로 울리는 경보를 넘긴다; 유예 창 점검 상태 "유예 중"(`grace`, API·패널). 시험.
- [ ] **n150 반영**: 이 PR 머지본 Manager를 n150에 다시 설치(backend 재시작 — 새 코드·패널). compose 서비스를 지워도 이미 있는 컨테이너는
  Manager가 지우지 않는다 — 옛 n150 weather 시절 컨테이너가 남았는지 `docker ps -a --filter name=kor-travel-weather-prometheus`로
  확인하고 있으면 멈추고 지운다.

## 2026-12-02 — PinVi 주유소 상세 transport 직결 env 배선

- [x] compose pinvi-api `PINVI_KOR_TRAVEL_TRANSPORT_BASE_URL`(Map과 같은 원천 `KOR_TRAVEL_MAP_KOR_TRAVEL_TRANSPORT_BASE_URL`·registry
  파생 기본값)·`PINVI_KOR_TRAVEL_TRANSPORT_SERVICE_TOKEN`(원천 `KOR_TRAVEL_MAP_KOR_TRAVEL_TRANSPORT_SERVICE_TOKEN`, 빈 값 허용),
  `.env.example` 주석, 시험(소비자 origin 하한·받는 서비스·가림 규칙)·docker-management 7.3·bindings B-6.
- [ ] **n150 적용(소유자)**: pinned 재구축으로 pinvi-api 재생성 → env 이름 존재 확인(`printenv`, 값은 출력하지 않음).

## 2026-12-01 — 2차 배포 운영 스위치 배선(Map ADR-130·131·132, PinVi ADR-082)

- [x] compose Map API·code-server `KOR_TRAVEL_MAP_WIKIPEDIA_ENABLED`, code-server `…_WIKIPEDIA_RUN_PLACE_BUDGET`·표준데이터
  kill switch 둘·은퇴 가드 상한, Map API `KOR_TRAVEL_MAP_TOURAPI_PHOTO_GALLERY_PUBLIC_ENABLED`, pinvi-api `PINVI_WIKIPEDIA_ENABLED`,
  반려동물 예산 삭제·ADR-130 주석 정정, `.env.example`, 시험·docker-management 7.4a.
- [x] 표준데이터 env 세 이름·기본값을 Map #1588 head `ffa7cf3c`와 대조(Dagster asset만 읽음 — Map API 비수신).
- [ ] **위키백과 첫 run(소유자)**: root `.env`에 `KOR_TRAVEL_MAP_WIKIPEDIA_RUN_PLACE_BUDGET=100`~`300` → `run-pinned-rebuild-once` →
  Dagster에서 `place_wikipedia_supplements` 수동 실행(schedule은 STOPPED 유지, Map runbook §1) → 표본 감사 뒤 값을 비우고 재구축.
- [ ] **n150 적용 확인**: 재구축 뒤 Map API·code-server·pinvi-api env에 새 이름이 있는지(`printenv`, 비밀 아님), root `.env`의
  `KOR_TRAVEL_MAP_VISITKOREA_DETAIL_PET_DAILY_BUDGET` 줄 정리.

## 2026-11-30 — PinVi 개인정보 보존기한 파기 스위치 배선(PinVi ADR-083)

- [x] compose pinvi-api·pinvi-dagster-code-server `PINVI_RETENTION_EXECUTE_ENABLED`·`PINVI_RETENTION_AUTO_EXECUTE_ENABLED`(모두
  기본 false), `.env.example`, 시험·문서.
- [ ] **켤 때(소유자)**: root `.env`에 둘 다 true → `run-pinned-rebuild-once` → PinVi `/admin/retention` 예약 dry-run 승인(docker-management 7.4).
- [ ] **백업 복원·DB 복제 전(운영)**: `PINVI_RETENTION_EXECUTE_ENABLED=false` → 재구축.
- [ ] 후속: off-box 백업 rsync에 삭제가 없어 원격 PinVi 사본이 누적된다 — 30일 정리(PinVi ADR-083 백업 30일).
- [ ] 후속: n150 crontab의 `run-standalone-backup.sh pinvi 7` 실측 확인(문서 값과 같은지).

## 2026-11-29 — 이미지 라이선스 스위치 배선

- [x] compose pinvi-api `PINVI_KOGL_NONCOMMERCIAL_IMAGES_ENABLED`·`PINVI_UNVERIFIED_HERITAGE_IMAGES_ENABLED`, Map API·code-server
  `KOR_TRAVEL_MAP_ALLOW_UNVERIFIED_HERITAGE_IMAGES`(모두 기본 true), `.env.example`, 시험·문서.
- [ ] **정식 공개 전(소유자)**: 국가유산청 회신 전이면 root `.env`에 미확인 국가유산 이미지 스위치 둘(PinVi·Map)을 false → pinned 재구축.
- [ ] **상용화 시(소유자)**: `PINVI_KOGL_NONCOMMERCIAL_IMAGES_ENABLED=false` → pinned 재구축.

## 2026-11-29 — PinVi 운영 알림 chat id 배선

- [x] compose pinvi-api `PINVI_TELEGRAM_ADMIN_CHAT_ID`(빈 기본), `.env.example`, 시험·문서.
- [ ] **n150 적용(소유자)**: Manager 설치 → pinned 재구축으로 pinvi-api 재생성 → pinvi-api env에 이름이 있고 운영 알림 1건이 chat에 도착하는지 확인.

## 2026-11-29 — Common py 0.1.0.dev3 채택(공용 Dagster host 이미지)

- [x] vendor wheel·잠금 해시·Dockerfile·provenance(`vendor/README.md`·`common-source.json`)·시험·host 이미지 tag `059c2c24e91e78ce`.
- [x] **적용(소유자)**: Manager 설치 → WSL에서 host 이미지 빌드(n150 amd64·odroid arm64) → `load --ssh` 운반 →
  `ktdctl dagster-plane converge --dry-run`(`images` 전부 `ready`) → `--confirm`. 운반 전 converge·재구축은 거부된다(ADR-67).
  확인(2026-12-01, n150 Prometheus cAdvisor 관측): odroid `kor-travel-dagster-daemon`·`kor-travel-dagster-webserver`가
  `kor-travel-dagster-host:059c2c24e91e78ce`로 2026-12-01 12:51 KST 재생성·가동, geo·transport·weather code-server도 가동.
  n150도 같은 tag.

## 2026-11-28 — PinVi containing-areas 플래그 기본 켜짐

- [x] compose pinvi-api `PINVI_MAP_CONTAINING_AREAS_ENABLED` 기본 true, `.env.example`, 시험·문서.
- [ ] **n150 적용(소유자)**: Manager 설치 → pinned 재구축으로 pinvi-api 재생성 → 국립공원 안 장소 detail-card에 containing-areas가 실리는지 확인.

## 2026-11-28 — odroid 공용 Dagster 용량 되돌림 6→5·weather 4→3(ADR-69 되돌림)

- [x] `hosts.odroid` 값·주석과 공정성 시험 기대값을 5·3으로 되돌림(f60f594 revert), ADR-69 "되돌림" 실측 기록.
- [x] **odroid 적용(소유자, 2026-11-28 16:34 KST)**: 이 PR이 든 Manager 설치 → `sudo -n ktdctl dagster-instance-config show --json`이 `max_concurrent_runs: 5` →
  `ktdctl dagster-plane converge --dry-run`(`would_recreate`, `images` 전부 `ready`) → `--confirm` → daemon의
  `/opt/dagster/dagster_home/dagster.yaml`이 max 5·weather 3, daemon 로그 "Maximum is 5".
- [x] 되돌린 뒤 관측(11-30 08:16까지): 사전 구성 76번 중 75번 성공, weather 대기 p50/p75 140초/361초·transport 91초/165초로
  transport는 상향 전(95초/175초) 수준, weather p75는 상향 전 239초보다 아직 높다. 정리 run은 34번 중 6번 `retire:statement_timeout` — 상향 전에도 있던 weather 쪽 과제(ADR-69 "되돌림").

## 2026-11-28 — odroid 공용 Dagster 용량 전역 5→6·weather 3→4(ADR-69)

- [x] `hosts.odroid` 값·근거 주석, 공정성 시험 기대값, fairness 문서 §2 위험·관측과 §3 weather 우선순위 예외 기록.
- [x] odroid `dagster-plane converge`가 n150 전용 pinned 폐포(#632)에 막히던 회귀 — Map·PinVi가 없는 호스트는 전체 문서 capture.
- [x] **odroid 적용(소유자, 2026-11-28 10:38 KST Codex)**: arm64 host 이미지 `kor-travel-dagster-host:fc52552976c61b10` 운반(§8.2, 2026-11-28 odroid에 없음) →
  이 회귀 수정이 든 Manager 설치 → `sudo -n ktdctl dagster-instance-config show --json`이 `max_concurrent_runs: 6` →
  `ktdctl dagster-plane converge --dry-run`(`would_recreate`, `images` 전부 `ready`) → `--confirm` → daemon의
  `/opt/dagster/dagster_home/dagster.yaml`이 max 6·weather 4.
- [x] **배포 뒤 관측** — 2.5시간 만에 나빠져 되돌림(위 절). 원래 항목: odroid load·swap·OOM kill(weather code-server 2.5 GB), weather provider 429, transport·geo queue 대기,
  공용 role 연결 수, weather `W-EXPORT-PREBUILT-ACCEPT-20261126` 적중률. 나빠지면 두 값을 되돌리는 PR.

## 2026-11-27 — PinVi Google 회원가입·로그인 OAuth env 배선

- [x] compose: `PINVI_GOOGLE_OAUTH_CLIENT_ID`·`PINVI_GOOGLE_OAUTH_CLIENT_SECRET`·`PINVI_OAUTH_CALLBACK_BASE_URL`(pinvi-api만), `.env.example` 세 빈 자리, 렌더 시험.
- [x] **n150 적용**(2026-11-27): Manager `311853a` 설치(`pin verify`=0, 직전 `0fc669c`) → 같은 pair(Map `6beaae7d`·PinVi `1ed42639`) pinned 재구축(회전 건너뜀, D1 40/40·D2 11 passed) → pinvi-api env에 세 이름, providers google `enabled: true`, start `redirect_uri` = 공개 API origin의 `/auth/oauth/google/callback`, Google authorize가 로그인 화면까지 진행(redirect_uri 오류 없음), web 로그인 화면에 "Google로 계속하기".
- [ ] **소유자**: 실제 Google 로그인 1회, Google Cloud 콘솔 승인된 리디렉션 URI 확인(docker-management.md 7.5c).
- [ ] Naver·Kakao 로그인: 키를 받을 때 배선(Kakao REST key는 Kakao Local도 켠다).
- [ ] 후속(PinVi): callback base 형식 validator(https·localhost 아님·끝 `/` 없음). Manager: 앞단 주소
  `PINVI_API_FORWARDED_ALLOW_IPS`를 배선했다([#770](https://github.com/digitie/kor-travel-docker-manager/pull/770)). 배포 확인표에 따라 확인한다.

## 2026-11-26 — Concierge UI 지도 키를 실행 env 이름으로 (Concierge T-212)

- [x] UI 컨테이너 env `NEXT_PUBLIC_VWORLD_SERVICE_KEY` → `KTC_VWORLD_BROWSER_KEY`(원천 root `KOR_TRAVEL_CONCIERGE_UI_VWORLD_SERVICE_KEY` 그대로), C6c 정확 allowlist·projection·실제 `docker compose config` 렌더 시험.
- [x] **n150 적용**(2026-11-26): Manager `0fc669c` 설치(`pin verify`=0) → 키 없이 빌드한 Concierge UI 이미지(`e188c45`, Concierge #291 포함)로 `activate-concierge` → UI env `KTC_VWORLD_BROWSER_KEY` 있음·옛 이름 없음, Concierge live UI e2e 91/91(지도 `vworld`).

## 2026-11-25 — PinVi 메일(Resend) env 배선

- [x] compose: `PINVI_RESEND_FROM_EMAIL`·`PINVI_RESEND_WEBHOOK_SECRET`·`PINVI_WEB_BASE_URL`(pinvi-api만), `.env.example` 네 빈 자리.
- [ ] **n150 적용(부모·소유자)**: 소유자가 root `.env`에 발신 주소(Resend verified 도메인)·공개 web origin(·webhook을 쓰면 secret) →
  Manager 설치 → compose에서 다시 만드는 경로로 pinvi-api 회전(PinVi #720 PR 이미지와 함께) → env 이름 존재·기동 경고 없음 확인.

## 2026-11-24 — PinVi 예약 알림 planner env 배선

- [x] compose: `PINVI_TELEGRAM_PLANNER_KEY`(pinvi-api·code-server)·`PINVI_NOTIFICATION_PLANNER_API_URL`(code-server, API 포트 파생), 가림 규칙 `PLANNER_KEY`.
- [ ] **n150 적용(부모)**: root `.env`에 키 → Manager 설치 → compose에서 다시 만드는 경로로 pinvi-api·code-server 회전(`apply-core-candidate`는
  env 보존이라 안 된다) → 두 컨테이너 env에 이름 존재 확인(값 출력 금지) → planner schedule tick이 SKIPPED/run 성공인지.
- [ ] (리뷰 후속) planner 키 강도 강제(32자 이상) — PinVi staging/production validator가 자연스러운 자리. Manager 쪽 새 게이트는 ADR-50상 보류.

## 2026-11-24 — 공용 Dagster 런타임 보강(수집 실패 감사 §4 3·4·7·8·16)

- [x] nofile soft 8192·hard 65536(daemon·webserver·code-server 다섯 — 누수 완화, 원인은 PinVi·Concierge, fd 경보는 경보 작업), run queue launch 재시도 10회×60초, StartRun 예산 proxy 300 < daemon 360(짧으면 재제출이 run을 중복 기동),
  sensor SKIPPED 보존 2일, odroid 로그 수준 INFO(#550 수렴). 테스트 `test_dagster_runtime_limits.py`.
- [ ] ⚠️ RPC 예산은 compose에서 다시 만드는 경로로만 들어간다 — 서비스 후보 경로(`apply-core-candidate`)는 실행 중 env를
  보존한다. 그 경로로 code-server를 바꾸면 proxy가 옛 60에 남는다(daemon 360 > proxy 60이라 무해하지 않다 — 중복 기동).
- [ ] **n150 적용**: 설치 → `pin rebind-execution` → `pin verify` 0 → 다음 pinned 재구축 또는 `dagster-plane converge`(+ concierge·
  geo·weather는 각 경로). instance digest가 바뀌어 daemon·webserver·Map·PinVi·Concierge code-server가 다시 만들어진다.
- [ ] **odroid 적용(Codex)**: Manager main 설치 → `dagster-instance-config prepare/show`(새 파생 `e8b5e65b…` — ADR-65 반영 뒤, 그 전 `3cecfb0d…`) → host compose
  (`/opt/kor-travel-odroid/compose.yml`)의 daemon·webserver·storage migrate·geo·weather code-server가 **show의 path 하나**를 붙이게
  고치고(지금 geo·weather는 옛 사본 `./config/dagster-shared/dagster.yaml`, daemon·webserver·transport는 10-26 파생 `a7d907c4…` —
  셋 다 `run_retries` 없음) `logging`·`ulimits`도 같은 값으로, **weather code-server와 transport code-server(transport 저장소
  compose)에 `DAGSTER_GRPC_TIMEOUT_SECONDS=300` + schedule·sensor 60·repository 180·shutdown 유예 60**(지금 proxy 기본 60이라 daemon 360이
  무효 — 중복 기동의 원인), storage migrate 실행(#631 `job_ticks` 인덱스), transport는 자기 배포
  helper로 같은 path.
- [x] **storage 연결 풀(Common)**: daemon pool 상수(2+2·대기 1초)를 키우고 대기 ≥10초, webserver에 pre-ping — Common #90·#91
  (py 0.1.0.dev2, `f1faf56`) → vendor wheel·host 이미지 tag `fc52552976c61b10`, daemon pool env(4·4·10)·webserver pre-ping 기본 켬 렌더.
  [채택·접속 예산](daemon-pool-adoption.md).
  - [ ] **적용**: WSL에서 빌드한 이미지 운반(아래 ADR-67) → plane 수렴(n150 부모, odroid Codex). 배포 뒤 role 연결 수(상주 약 15 예상,
    한도 60)·`Retrying failed database connection` 빈도·첫 요청 실패 사라짐 관측.
  - [x] 소유자 결정(2026-11-25): pool은 그대로, role 한도 **45 → 60**. db-init의 한도를 root `.env`
    `KTDM_DAGSTER_SHARED_ROLE_CONNECTION_LIMIT`(기본 60, 두 plane 공통)으로 — 양의 정수·instance 비-superuser 자리 미만만 받는다.
    공용 instance 여유 표(n150 유한 한도 합 115 > 자리 97 경고)는 [daemon-pool-adoption.md](daemon-pool-adoption.md).
    - [ ] **n150 적용(부모)**: 설치 뒤 db-init one-shot을 lock G 아래서 한 번(무중단 — 같은 문서 "n150 적용 경로") → `rolconnlimit` 60.
    - [ ] **odroid 적용(Codex)**: host compose(`/opt/kor-travel-odroid/compose.yml`) db-init의 리터럴 45 두 문장을 고친 뒤 같은 one-shot.
  - [x] 공용 role 연결 수 지표·경보: 수집 경보 규칙 `dagster_role_connections`(80% 주의·95% 위험, 3회 연속)·`/metrics`
    `ktdm_dagster_role_connections`·`_connection_limit`·`_connection_ratio`·`ktdm_shared_postgres_client_connections`·`_connection_capacity`
    ([plane-watchdog.md](plane-watchdog.md) §3.3).
  - [ ] `deployment-readiness`(화면)에 plane 이미지 준비 행 — 지금은 `dagster-plane converge --dry-run`의 `images`뿐.
- [x] **운영 박스 빌드 금지(ADR-67, 2026-11-24 소유자 결정)**: plane 수렴이 `--build`로 n150에서 host 이미지를 빌드하던 것을 없앴다 —
  `scripts/dagster_host_image.py build`(WSL)·`load --ssh`(tar sha256·platform·내용 label·layer digest 대조), converge는 받은 이미지의
  내용 label·arch를 보고 아니면 바꾸기 전에 거부.
  - [ ] 다른 Manager 소유 이미지(compose `build:`가 있는 서비스)도 같은 운반 경로로 옮길지.
- [x] **멈춘 instigator의 옛 tick·runs·event_logs 보존**(2026-11-24 소유자 결정, ADR-66): Manager 주간 정리 job — run SUCCESS 90일·
  실패 180일, 멈춘 instigator tick 14일. [정본](dagster-storage-retention.md).
  - [ ] **설치**(각 호스트): Manager 설치 → dry-run 확인(n150 tick 약 7.06만·run 0, odroid tick 326) → `--apply` 한 번 →
    `ktdm-dagster-storage-retention.timer` 설치·활성.
- [x] **공정성 상한·`dagster/priority`**(2026-11-24 소유자 결정, ADR-65): n150 location 상한 Map 4·PinVi 2·Concierge 2(전역 6),
  odroid 그대로(근거 주석). priority 실시간 10·매시 5·배치 0 — [정본](dagster-tenant-fairness.md). Map·weather 적용 PR은 각 저장소.
  - [ ] **적용**: instance digest `f2e05ba6…` → `1e05358a…`(n150), odroid 파생 `3cecfb0d…` → `e8b5e65b…` — 각 호스트 plane 수렴.
  - [ ] PinVi·Concierge·geo `dagster/priority`(각 저장소 후속), 대화형 요청 run의 등급(소유자).
  - [ ] **n150 수렴 순서**: Map `dagster/priority` PR(state job 10) 배포 **뒤**에 수렴한다. Dagster 1.13.24 queue는 pool(`GEO_HEAVY` 등)에
    막혀 큐에 남는 run도 location tag 카운터에 먼저 더한다(`queued_run_coordinator_daemon.py` 310-322) — 도는 Map run + 앞줄 pool 대기
    run이 4(옛 10)에 닿으면 뒤의 priority 0 Map run(관리자 요청 worker 포함)이 location 상한에 막힌다. state job이 10으로 앞줄에 서면 피한다.
  - [ ] weather code-server 메모리 상한 표기가 문서끼리 다르다(감사 §2.1 실측 2.5 GB vs `docs/decisions.md`의 odroid 1.5g·`.env.example` 1536m) — 정리.
  - [ ] weather `regional_weather` run group 상한 1을 공용 plane(`hosts.odroid`)에 둘지 — weather가 정했지만 공용 instance에는 없다.
  - [ ] transport `reference_export_prepare_job`(요청 실행 export)이 5 — 규칙상 0. 의도(유가 export 경로의 일부인지)를 transport가
    확인(Codex). 시간표 job(KRIC 매시·여객선 4시간) 0은 규칙과 같다(기준 자료).

## 2026-11-24 — 공용 Dagster plane 수집 감시(ADR-64)

- [x] 경보 규칙·읽기 전용 storage 질의·진단 수집·화면 패널·상태 API·fd 지표(소스, 단위·e2e 시험). [자세히](plane-watchdog.md)
- [ ] n150 설치(부모), odroid 설치(Codex) 뒤 첫 평가 확인: 화면 "수집 경보" 점검 항목이 "확인 불가" 없이 채워지는지, `/metrics`의 fd 지표.
- [ ] 두 호스트 py-spy 설치(진단 스택용). 없으면 /proc 스레드 상태만 남는다.
- [x] 외부 발송 채널 = Telegram(PinVi 시스템 봇 토큰 재사용): 위험 즉시·주의 하루 1회 요약·반복 억제·해소 1회.
- [x] (ADR-73으로 대체 — 두 호스트 `KT_OPS_TELEGRAM_*` 살아 있음, 2026-12-12 확인) 소유자: 두 호스트 Manager root `.env`에 `KTDM_ALERT_TELEGRAM_CHAT_ID`(그리고 odroid에는 `PINVI_TELEGRAM_BOT_TOKEN_DEFAULT`도 — odroid
  root `.env`에 있는지 Codex가 이름으로만 확인). 넣은 뒤 첫 위험 경보·09시 요약 수신 확인.
- [x] code-server 자동 재시작(소유자 승인, 제한적: grpc fd ≥90%·launch 연속 실패, 실행 중 run 0, 6시간 1회, n150만, C6c 정식 경로).
- [ ] n150 설치 뒤: 화면 "자동 재시작" 줄이 "grpc fd ≥ 90% …"로 보이는지. 첫 실제 재시작 때 C6c 경로 통과·전후 진단·Telegram 수신 확인.
- [ ] odroid 자동 재시작: host compose code-server에 `control_container` 경로가 맞는지 확인 뒤 `auto_restart.hosts`에 추가(Codex).
- [x] transport 공항 통계 사전집계 갱신 지연 규칙 `analytics_refresh_lag`(run 태그 `kortravel/analytics-refresh`, 소스·단위·e2e 시험).
- [ ] odroid Manager 배포(Codex) + transport #283 배포 뒤 첫 평가: odroid 점검 항목 "공항 통계 사전집계 갱신"이 정상(태그 없음), n150은 해당 없음.
- [ ] (선택) 심각도 상승(주의→위험)도 webhook 전이로 보낼지 — 지금은 firing·resolved만 보낸다. 발송 채널 결정 때 함께.

## 2026-11-24 — 공용 PG 트랜잭션 유휴 세션 끊기

- [x] `idle_in_transaction_session_timeout` 10분(compose·C6c 허용 목록·테스트·onboarding §14).
- [ ] n150 적용: 다음 공용 PG 재생성 창(소유자 승인, onboarding §13 절차). 뒤 며칠 PG 로그의 `idle-in-transaction timeout` 집계.
- [ ] odroid: host compose(`/opt/kor-travel-odroid/compose.yml`)의 공용 PG `command`에 같은 `-c` 한 줄(Codex) + 재생성 창.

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

## 2026-11-20 — Manager backend 선택 애플리케이션 스택

- [x] 직접 사용 app 축과 Pydantic core 짝 exact 선언, 정상 설치의 pip check/source 버전 readback, 기존 offline wheelhouse 소비 계획.
- [x] 새 독립 resolver 및 집중346건 통과. graph 불일치·graph 정상/버전 구식·paired core 누락은 전환 전에 거부한다.
- [x] required 공통 app profile job에 공개 frozen 후보를 결박했다. 실제 sibling checkout CLI 양성0·옛 FastAPI/SQLAlchemy 음성1/1이다.
- [ ] 생산자 main 편입·정확 CI·집중 검토·병합. 현재622 root/활성 Weather SDK/기존 UI는 변경하지 않는다.

## 2026-11-20 — Geo API/CS 정상 후보

- [x] 기존 core CLI의 명시 Geo dispatch, API/CS만 허용·UI 비선택, G/lease/quiet·source/native·schema 불변·실패/취소 복구 계약.
- [x] 새 Geo31건과 기존 영향 Transport/Weather/CLI 합계213 PASS. 로컬 timeout 대기만 가상 시계로 실행하고 원 assertion을 보존했다.
- [ ] 정확 CI·부모1/독립1검토·병합. 기존 SDK621 terminal 뒤 정상 SDK 설치와 Geo 최종 cache source의 normal API/CS 기능 수용은 별도다.

## 2026-11-19 — Transport 공통 경계 전체 관측 재사용

## Weather core G 경합 분류 (2026-11-19)

- [x] canonical ManagerMutationActiveError 전달을 보존하고 다른 generic 입력 오류의 privacy를 유지한다. 공개 wrapper/CLI7건 포함 기존 Weather98건 통과. 잠금/receipt/배포 동작 변경 없음.
- [ ] 좁은 검토1건·정확 CI·부모 merge. SDK620 설치본과 진행 중 운영 적용은 이번 source PR에서 변경하지 않는다.


- [x] SDK618 callback 계약으로 한 경계의 관측만 공유하고 다음 경계 새 관측·기존 guard 회귀를 추가한다.
- [ ] 정확 CI·독립 검토·병합과 앱 SDK 스코프 종료 뒤 별도 정상 설치를 수용한다. 현재 SDK/앱 작업을 기다리게 하지 않는다.

## 2026-11-19 — Weather 공통 검증 경계 전체 관측 재사용

- [x] 경계 안에서만 전체 관측을 공유하고 다음 경계의 새 관측·identity/환경 거부를 회귀로 결박한다.
- [ ] 정확 CI·검토·병합 및 별도 공식 SDK 설치 뒤 실제 배포 지연을 관찰한다. 진행 중 SDK는 변경하지 않는다.

## 2026-11-17 — 공통화 재조사 계획 포인터

## 2026-11-19 — Concierge 정상 UI 빌드 재사용

- [x] 기존 시작 기본값을 보존하는 typed 선택과 projection/C6c·이미지 metadata 회귀를 추가한다.
- [ ] 정확 CI·검토·병합 뒤 다른 SDK 작업이 조용한 시점에 trusted 설치와 공식 재생성을 별도로 수행한다.

kor-travel-common의 공통화 재조사 계획(`docs/plan/commonization-plan-2026-11-17.md`) 가운데 Manager가 실행하는 task다. 범위·수용 기준·되돌리기는 Common `docs/tasks/`의 상세 파일이 정본이며 여기 복제하지 않는다.

- [ ] Common `T-486a` — map-api·pinvi-api의 `CMD-SHELL` healthcheck를 weather-api와 같은 `kortravelcommon.http_health` exec 형식으로 바꾼다. 고정 이미지에 모듈이 있는지 먼저 확인한다(없으면 재구축이 compose up에서만 죽는다). map-api의 `--port`에는 게시 포트가 아니라 컨테이너 포트 식(`KOR_TRAVEL_MAP_API_CONTAINER_PORT`)을 쓰고, `interval`·`retries`·`start_period`는 그대로 둔다. 시험은 서비스 이름을 쓰지 않는 일반 규칙으로 쓴다.
- [ ] Common `T-486b` — 공용 `dagster.yaml`의 job별 한도와 `run_retries`. 소유자가 안 (가)를 골라 `run_retries` 블록만 더하고 concierge 리터럴은 그대로 뒀다(ADR-63, 소스 구현 완료). 남은 것은 운영 적용(Manager 설치 뒤 `dagster-plane converge`, 소유자 일정)과 적용 뒤 관찰이다.
- [x] Node 26.13.1 이전(2026-11-18) — `.nvmrc`·`engines.node`·lock과 guard 호출 SHA·`common-ref`를 Common T-029 채택 커밋 `0dec9543`으로 함께 올렸다. 운영 UI runtime 교체는 별도다.
- [ ] Common `T-474` — guard workflow 호출 SHA를 Common이 지정한 채택 커밋으로 올린다(Common `T-024` 뒤). 벤더 패키지는 바꾸지 않는다. Common `T-025`(ui·tokens patch 릴리스) 전에 이 갱신이 병합되지 않으면 그날 ui·tokens를 재vendor해야 한다(Common은 `T-474` 병합을 그 릴리스의 외부 선행으로 뒀다). 관리자 부품 묶음은 선택형 패키지로 나오므로 그 묶음 때문에 재vendor할 것은 없다.

## 2026-11-17 — 읽기 성능 계획(Map 정본) 포인터

- [ ] Map 저장소의 [읽기 성능 계획](https://github.com/digitie/kor-travel-map/blob/main/docs/reports/2026-11-17-read-performance-plan.md) §8(단계 순)이 Manager 쪽 작업 `T-READ-MGR-01`~`07`의 정본이다. `01` 공용 PostgreSQL 질의 관측 — 설정은 compose `command:`의 `-c` 값으로 넣고(`ALTER SYSTEM`·reload 아님) 소유자 승인 창에서 재생성, `pg_stat_statements` 확장은 관리 권한 init 단계로. `02` Map·PinVi(·weather) 지표 scrape — `config/docker-targets.yml`과 생성기(`prometheus_targets.py`)에 일반 `metrics_auth` 필드를 더하고 파생 `prometheus.yml`은 손대지 않는다. `03` Map·PinVi API의 `mem_limit`·`memswap_limit`(기존 `${KTDM_…_MEM_LIMIT}` 규칙)과 Map 지표 flag·token. `04` n150 공용 PG 메모리·I/O 값 재산정(root `.env`의 `KTDM_PG_*`, 재생성 한 번에 값 하나, 소유자 승인). `05` odroid NVMe 남은 공간 확보(1.9 GB, 소유자에게 전달됨). `06` 디스크에 쓰는 쪽 가려내기 — checkpoint·WAL·Valkey 저장 주기. `07` pinvi-api 동시 호출 상한 env 배선. Map의 OpenAPI를 바꾸는 작업(`T-READ-04`)은 PinVi 재vendor 머지 뒤 한 pair 회전으로만 나간다. 착수할 때 항목마다 이 원장에 개별 절로 옮긴다. Map PR이 머지되기 전에는 Map 브랜치 `docs/read-performance-plan-20261117`에서 읽는다.
- [ ] **T-LIVE-E2E-01 — 운영 대시보드 live e2e(소스 완료, 자격 파일 대기)**. `scripts/n150-live-e2e.sh`·`frontend/e2e-live/`·`docs/live-e2e.md`. 남은 것: 소유자가 n150 `/root/.ktdm-e2e.env`(root 0600)를 만든 뒤 6건 실행, 결과를 journal에. e2e 전용 읽기 비밀번호는 제안만(§1).
- [ ] **T-READ-MGR-01 — 공용 PG 질의 관측(소스 완료, 운영 적용 대기)**. 2026-11-18 소유자 결정(코드·설정만으로 이득이 분명한 것만, 공용 PG 재생성 승인)에 따라 compose `command:`에 `log_min_duration_statement 1s`·`log_parameter_max_length 0`(bind 값 미기록)·`track_io_timing on`·`log_lock_waits on`·`log_temp_files 0`을 `${KTDM_PG_<KEY>:-…}`로 더하고 C6c 허용 목록(B-10)·테스트·`.env.example`을 고쳤다. `pg_stat_statements` preload는 이미 있었다 — 확장은 관리 역할이 bootstrap DB(`postgres`)에 한 번 만든다. 남은 것: n150 적용 창(설치 → `pg_test_timing` → PG 재생성 → `CREATE EXTENSION` → 확인 → 24시간 로그 양 기록). 절차·확인·되돌림은 [onboarding §13](shared-postgres-onboarding.md#13-질의-관측--느린-질의-로그io-시간pg_stat_statements-2026-11-18-t-read-mgr-01). odroid는 저장소 밖 compose라 odroid 담당 몫.
- [ ] **T-READ-MGR-07 — pinvi-api 동시 호출 상한(소스 완료, 운영 적용 대기)**. `PINVI_KOR_TRAVEL_MAP_TRANSPORT_MAX_CONCURRENCY`·`…_WEATHER_MAX_CONCURRENCY`를 compose 기본값 16으로 늘 준다(PinVi 앱 기본값 2 — PinVi 쪽이 기본값을 바꿔도 배포값은 16으로 결정적). 남은 것: Manager 설치 뒤 다음 pinvi-api 재생성(pair 수렴)에서 `docker inspect`로 두 값 확인, 여행 지도 교통 레이어·날씨 카드 `unavailable` 없음 확인(journal).
- [x] **T-READ-MGR-03 ①·02(PinVi)·06 — 운영 적용 완료(2026-11-23, Manager `d690e82d`, journal 같은 날)**. Map·PinVi API swap 0·OOM 0, PinVi scrape `up`, n150 `.env` `checkpoint_timeout=15min`·`wal_compression=lz4`. 남은 것: MGR-06 하루 단위 전후(WAL bytes·checkpointer write·PSI avg300) 재측정, 나빠지면 되돌린다.
- [ ] **T-READ-MGR-03 ②·02(Map) — Map `/metrics`(보류)**: C6c literal `PROMETHEUS_METRICS_ENABLED=false`와 실행 env 대조 → metrics token을 C6c 보호 비밀로 들이는 계약 변경 PR·소유자 확인 필요.
- [ ] **T-READ-MGR-04 — 보류**: 읽기 적중 99.4%·평균 0.4~1 ms, 읽기 비용 1위가 Dagster `job_ticks` 정리. 그 비용을 먼저 줄인 뒤 다시 판단.
- [x] **후속 ① job_ticks 정리 인덱스 — 운영 적용 완료(2026-11-23, #631·#632, journal 같은 날)**: n150 DELETE 평균 28.0 → 0.40 ms(status 하나)·24.7 → 0.10 ms(여럿). 남은 것: #632 설치(다음 정상 설치), MGR-04 재판단.
- [ ] **UI 메모리 상한(Map UI·PinVi web) — 보류**: Node heap 한도가 cgroup 상한을 따라 줄어드는 영향부터 정한다.
- [ ] 후속(2026-11-23 실측): ① Dagster `DELETE FROM job_ticks` 비용(69.6만 회·19,297초·78.8 GB 읽기) — 보존 설정·색인 검토 ② `pg_stat_statements.max` 10000 근처(9.5~9.9천 행, dealloc 685) — 상한 상향 또는 문장 정규화 ③ n150 cAdvisor가 컨테이너별 시계열을 내지 않음(`id="/"`만, odroid 정상) ④ freeze 스크립트 unfreeze의 `startSchedule` HTTP 500(수렴 직후 code location 재적재 중으로 추정 — 수동 재실행으로 RUNNING 복원, 재시도·대기 추가) ⑤ Valkey docker 로그가 11-15 디스크 가득참 이후 멈춤. (2026-12-12 ①②는 M2에서 정리 — ① 11-23 인덱스 뒤 호출당 0.09~0.13 ms·하루 약 16~23초, sensor FAILURE 보존 14일로 호출 1/3 감소 ② dealloc 원인은 Dagster `NOTIFY` — 상한 유지, `shared-postgres-onboarding.md` §16)
- 보류(2026-11-18): `02`(Map `T-READ-02` 운영 반영과 `03`의 metrics token이 먼저), `03`(한도가 한 시점 RSS 표본에서 나왔고 계획 스스로 위험 "중간(OOM)" — 지표 켜기는 n150 token secret 준비가 먼저, 켜고 token이 없으면 운영 profile Map API가 기동을 거부한다), `04`·`06`(값이 조용한 창의 새 측정에 달렸다 — 따로 잡는 창 뒤), `05`(운영 작업).

## 2026-11-13 — Weather 최신 main 전체 스택 후보

- [x] Transport-only 후보/UI-only current/Weather backup role 누락과 실제 state 경로를 확인한다.
- [x] Weather 명시 dispatch·role/normal receipt·0040 migration·고정 state/backup transaction과 fake Engine 회귀를 구현한다.
- [ ] 전체 backend/Ruff·독립 원2인·정확 CI와 실제 병합/설치를 완료한다.
- [ ] 최종 실제 merged Weather 정상3역할 이미지와 schema/backup/quiescence/runtime tuple을 승인하고 실제 배포·scheduler 원상 수용·정상 UI를 별도 검증한다. 운영 변경0이다.

## 2026-11-13 — legacy Map source 부재의 기존 authority

- [x] frozen798의 실제21/22 관측과 source-key 부재 public dry-run RED를 보존하고 기존 committed 생성/검증 보장과 한계를 확인한다.
- [x] source 부재만 허용하는 기존 record/pin 결박·present empty/null/wrong 거절·선택 새 Pinvi source 필수 및 기존 합동526개와 Ruff를 검증한다.
- [ ] 새 source2 동일 원 A/B·정확 CI·실제 병합/설치와 critical slot 반환 뒤 fresh 기준으로 공식 적용·정상 수용을 진행한다. frozen798와 기존660 이미지는 보존한다.

## 2026-11-13 — Pinvi 초기 root와 legacy Map 부재

- [x] M746 public dry-run 및 초기 default-root adopt→apply 두 반례 RED를 fake Engine에서 보존한다.
- [x] pair/live Map source·ID·PID·health 및 정확한 CURRENT 부재 보존과 기존 양방향 경로의 focused498개와 Ruff를 수용한다.
- [ ] 동일 원 A/B·정확 CI·실제 병합·trusted SDK 설치 뒤 기존 web 이미지의 공식 적용과 정상 수용을 진행한다. 현재 Map 표식/런타임·pair/pins·RootENV 변경0이다.

## 2026-11-13 — UI current 양방향 호환

- [x] 원 B reciprocal 반례·초기 Map/pair 호환·비선택 PID 대조3RED와 수정 후386개 합동 회귀를 보존한다.
- [x] source2 동일 원 A/B·정확 CI·PR594 병합 및 N150 trusted SDK 설치를 수용한다. 실제 web 적용은 아래 후속의 별도 gate다.
- [ ] 실제 기존 web/pair/Map current 검증 뒤 공식 Pinvi 최초 adopt와 승인 web-only 적용·정상 수용을 진행한다. 지금 current 발행/운영 실행0이다.

## 2026-11-13 — Pinvi web 단독 후보

- [x] 실제 web 역할 catalog와 기존 G/current 후보 본문 연결, Map current/pair 비선택 보존·공개 입력 대조 및 before 실패 회귀를 구현한다.
- [ ] 기존 경로 회귀·전체 backend/Ruff·독립 원 A/B·정확 CI를 수용한다.
- [ ] 병합·공식 설치 뒤 승인한 기존 merged web 이미지만 적용하고 실제 정상 계정·지도 bitmap·반응형을 수용한다. 이 소스 변경은 운영 lifecycle을 실행하지 않는다.

[Pinvi web 후보 계약](pinvi-web-candidate.md)을 따른다.

## 2026-11-13 — Transport core 정상 이미지와 local state 인계

- [x] 현재 CS의 state가 persistent mount 밖의 비어 있지 않은 writable layer임을 제한된 읽기로 확인했다.
- [x] 기존 G/current/frozen/FD helper를 재사용하는 Transport-only CLI/factory와 고정 state 경로 인계 회귀를 구현했다.
- [x] A-SDK-CORE-P2-01 반례15FAIL/7PASS를 보존하고 baked API 기본값·producer 두 hash·image label 검사를 추가했다. live override 보존과 발행 전 재검사를 포함한 focused123개가 통과했다.
- [ ] 전체 backend/Ruff·현재 main 통합 후 불변 source 입력을 동결하고 동일 원 A/B 소스 검토와 정확 CI를 완료한다.
- [ ] 병합·trusted SDK 설치·정상 merged image tuple 검증 후 실제 core 인계/수용을 진행한다. 지금 운영 적용은 하지 않았다.

## 2026-11-13 — 선택 Node/npm과 공통 입력 부품

- [ ] Node22.23.1/npm12.0.1 metadata·CI 선택·입력 부품 후보의 실제 lint/type/unit/Doctor/build/browser와 원2검토/정확CI를 완료한다. 새 Common guard는 부모 확정 ref 뒤 연결한다.
- [ ] 새 frontend 적용 시 private pinned runtime을 맞추고 기존 공식 경로로 별도 수용한다. global Node·공용 DB/RustFS/Dagster lifecycle은 바꾸지 않는다. [계약](frontend-toolchain.md).

## 2026-11-12 — Transport 두 UI의 단독 승격

- [x] 기존 external project/core/admin current를 유지하는 public/admin 선택과 source/schema·환경 보존 회귀를 검증한다.
- [ ] 정확 CI·원 A/B 두 리뷰·병합 후 trusted SDK를 설치하고, 새 ARM 두 UI 이미지로 실제 로그인·표·지도·모바일·health를 수용한다.

## 2026-11-12 — 비선택 Mounts 열거 순서

- [x] af413 원본의 SDK 순서 오탐 및 부재/null 반례18건을 재현하고 별도85개 회귀·기존432개·전체 Ruff·CodeGraph를 확인했다.
- [x] Mounts 최상위 목록만 정렬하고 모든 필드·중복·다른 ordered 배열 검사를 보존한다. 실제 private inspect의 외부 전후 projection 차이5→0을 오프라인 검증했다.
- [ ] 정확 CI와 동일 불변 입력의 원 A/B 검토 뒤 새 PR을 병합한다.
- [ ] Pinvi 작업과 호스트 순서를 조정해 정확 merged SDK를 공식 설치하고 Weather/Geo 공식 경로 수용을 재개한다.

## 2026-11-12 — 공통 UI 배포의 기존 component 선택

- [x] 기존 current와 그룹 layout을 유지하는 등록 UI selector·공유 실행 본문·paired 우회 거부·focused372/Ruff를 구현했다.
- [x] 현재 UI effective 환경 보존·후보 기본값 병합·render 전 가림·사후/발행 직전 변경 검사를 추가했다. exact df376 반례28FAIL 뒤 focused400/Ruff PASS. 후속 원 A/B·정확 CI·머지·설치·실제 수용은 미완이다.
- [x] raw 달러의 Compose 경계를 수정했다. 수정 전32 control 중12FAIL과 실제 fake Engine Env4불일치 → focused432/Ruff PASS·실제 Compose Env11개 일치. 원 A/B 후속 closure와 새 정확 CI는 미완이다.
- [ ] 정확 CI·원 A/B 독립 검토 후 PR을 병합하고 SDK를 설치한다.
- [ ] 승인 merged SHA 이미지로 실제 UI-only 적용·비선택 보존·current/로그인/health를 수용한다.

## 2026-11-03 — 상시 서비스 로그 상한(ADR-61)

- [x] compose `x-logging`과 렌더 모델 계약 테스트, 공용 PostgreSQL 허용 목록·driver 검사, 운영 절([prod-deployment §11](prod-deployment.md)).
- [ ] 소유자가 정한 창에서 Manager를 설치한다. 설치 자체는 컨테이너를 바꾸지 않는다.
- [ ] 공용 PostgreSQL을 계획 창에서 다시 만든다(shared-postgres-onboarding §6.1 C9, 손 명령 — production `ensure`는 거부된다). 그 전에는 UI 설정 변경/reset을 공용 PostgreSQL에 쓰지 않는다.
- [x] 공용 plane drift 판정이 로그 설정을 본다(소유자 결정) — 설치 뒤 첫 재구축·`dagster-plane converge`가 webserver·daemon을 한 번 다시 만든다.
- [ ] 공용 Dagster gateway를 다시 만든다(plane drift 경로 밖, 손 명령 또는 UI 재생성).
- [ ] rustfs·prometheus·grafana·cadvisor·Concierge 넷(`activate-concierge`)의 재생성 창을 잡는다 — Manager 경로가 없는 넷은 손 명령.
- [ ] odroid의 저장소 밖 compose(`/opt/kor-travel-odroid/compose.yml`·`compose-mon.yml` — T-OPS-01b 이관과 함께)와 transport 저장소 compose에 같은 정의를 넣는다.

## 2026-10-30 — Geo 하위 적재의 공용 제어 평면 주소

- [x] 실제 worker의 접속 누락을 재현하고 Compose·registry 소비자 선언과 기본/변경 포트 회귀를 보완했다. 관련 72개와 미러 환경 복구 뒤 기존 실패 32개, 전체 3591개·Ruff가 통과했다(39개 건너뜀).
- [ ] CI·리뷰 뒤 병합한다. 병행 운영 작업 중 Manager 호스트 설치는 수행하지 않는다. 현재 Geo의 설정 보정과 향후 재생성용 정본 반영을 구분한다.

## 2026-10-28 — 이슈 #568 현재 release 정본

- [x] D1–D8 설계 결정과 staged/current·혼합 revision·G·DB rollback 경계를 문서화한다(ADR-60).
- [x] 초기 adopt/show/verify/공유 project Compose 인자와 회귀·두 리뷰·CI를 수용했다. focused68·CI3,514P40S·local CLI10·n150 후보 UI36을 확인했다(운영 적용은 다음 항목).
- [x] 운영의 현재 image·NVMe·구성을 재관측하고 재시작 없는 adopt 및 resolved image 비교를 수용했다. 세 서비스 adopt·verify healthy와 네 그룹 소유 이미지 13개 일치, 전후 14개 컨테이너·Manager env 보존을 확인했다. 앞선 전체 FAIL은 역사에 보존하며 전체 비이미지 구성 검증·후속 배포기 이관과 구분한다.
- [x] 현재 release의 resolve/recreate 첫 제품 경로를 수용했다. 제품 `ea53818e`의 독립 두 리뷰·focused104·전체 Ruff·CI backend3,550P40S/frontend47·build와 실제 WSL Docker CLI14건(20.489초·소유 자원 정리)을 통과했다. 운영 적용은 대기하며 Transport R10 배포 중 호스트 설치·실행은 하지 않는다. 외부 배포기 이관 완료와 구분한다.
- [ ] 앱 배포기·호스트 wrapper를 이관하고 health 후 current 갱신을 수용한다.
- [ ] 조회/배포 경로 이관 뒤 base 기본값·옛 dagster-host 중복 선언 제거를 검증한다.

[정본과 적용 단계](service-current-release.md)를 따른다. Transport 운영 배포는 병행 작업의 단일 담당을 존중하며 이 기능을 이유로 중복 배포하지 않는다.

# TASKS — 활성 작업

- [ ] **T-MGR-PINVI-USER-LIMIT — Pinvi #653 환경 전달**. 실제 Compose 렌더·독립 두 리뷰·CI 뒤 병합한다. 운영 적용은 Claude Code 최종 검증으로 남긴다. [계약](pinvi-user-rate-limit-delivery.md).

- [ ] **T-MGR-HOST-INSTANCE — 외부 consumer 실제 적용 후속**. 제품559의 두 독립 리뷰·정확 CI·n150/Odroid 정상 설치·양 호스트 공개 TLS12개씩과 현재 Docker running19개씩의 공개 API 정합은 수용했다. Odroid의 PG18 호환 Manager `f368af3e` 공식 설치·공개 UI12도 수용했으며 n150은 동일 제품 `d1468213`를 유지했다([후속 운영 기록](reports/2026-10-28-manager-pg18-normal-install.md)). 남은 Transport139 등 서비스별 정본 show 소비와 별도 명시적 plane/code-server 적용은 각 운영 수용과 구분한다. 현재 plane·Weather job을 바꾸지 않은 설치와 구분한다. [운영 기록](reports/2026-10-27-manager559-two-host-normal-install.md), [계약](host-dagster-instance-config.md).


- [ ] **T-MGR-STATUS-SNAPSHOT — 같은 부하의 CPU/RSS·장기 수용**. 최신 상태 조회·안전한 파서의 회귀·독립 두 리뷰·정확 CI·양 호스트 설치·새 backend 첫 UI 16/16은 확인했다. 남은 것은 같은 부하의 CPU/RSS·장기 경합·수집 신선도 수용이며 단일 파싱 표본으로 대신하지 않는다. n150 최종 래퍼의 정확한 전체 Docker 변화는 UNKNOWN으로 보존한다. [규약](container-status-snapshot.md)·[운영 기록](reports/2026-11-09-manager-healthcheck-rollout.md).

- [ ] **T-MGR-PINVI-ADMIN-FEATURE-READ — 전용 scope 배선**. raw 한 키→digest 파생·API 두 소비·기존 secret과 분리·마스킹/override·runtime 격리를 검증한다. 두 독립 리뷰·정확9f10 CI·격리 실제 후보 UI12판정은 통과했다. 공식 설치·새 공개 UI 뒤 최종 pair 직전에만 명시 provision·pair 배포한다. [범위](pinvi-admin-feature-read-provision.md).

## 복원 리허설 timeout 후속

- [x] 컨테이너 deadline·현재 생성 확인 scratch 강제 정리·DB/backend 부재 확인·원오류 보존의 최소 수정과 회귀.
- [x] Root/T 두 독립 소스 리뷰와 c24d026 CI, 격리 PG의 inner/client timeout·다른 own DB 복원 생존·정확 수거 검증.
- [ ] 최종 문서 정산 CI 후 별도 운영 설치·실제 Manager UI 확인.
- 근거와 미확인 경계: [복원 리허설 timeout](restore-rehearsal-timeout.md).

이 문서는 완료되지 않은 작업만 순서대로 한 줄씩 나열한다. lane, 담당자 구분,
계층형 하위 작업과 완료 이력은 두지 않는다. 완료 이력은
[`docs/tasks-done.md`](tasks-done.md), 실행 근거와 현재 상태는
[일지](journal.md)와 [미정리 조각 및 인계 요약](journal-guide.md)을 함께 본다.

- [ ] **T-MGR-PINVI-VWORLD — PinVi 지도 키 빌드 연결**. 정본 공개 키를 Web build/runtime ARG 소비와 맞추고 raw/resolved 검증·회귀를 추가한다. 소스 검증 뒤 두 독립 리뷰·CI·일반 설치·공식 pair rebuild·공개 지도 확인은 별도다. [범위](pinvi-vworld-build.md).

- [ ] **T-MGR-HOST-COMPOSE-SCOPE — 선택 쌍 실제 재구축 수용**. 정본 host-local 구현·두 설치 모드 검증과 n150 웹·API·CLI 정상 갱신은 수용했다. 남은 것은 Map·PinVi 공식 pinned 재구축·배포 수용이며 Manager 공개 UI 결과와 구분한다. [규약](host-compose-scope.md)·[운영 기록](reports/2026-10-25-manager-normal-update-acceptance.md).

- [ ] **T-MGR-DAGSTER-PROGRESS-RUNTIME — 공용 진행 로그 운영 수용**. 공용 INFO·기존 명시 Python logger·파생 digest와 실제 SDK/PG 회귀를 준비한다. 최종 CI·독립2리뷰·머지는 PR 정본을 확인한다. 사용자 지시로 배포는 대기하며 기존 InstanceRef 재적용과 정상 예약 실행의 실제 진행/저장은 일괄 배포 담당자가 확인한다. [규약](dagster-progress-logging.md).

- [ ] **T-MGR-DAEMON-WORKSPACE — Common44 metadata 갱신 주기 선택**. wholewheel/hashlock/내용tag와 daemon 전용 기본60/명시180을 소비하며 원240초 실패 유예·heartbeat·sensor·CLI/신호를 보존한다. 관련41PASS/Compose8조건/실제 고정SDK 컨텍스트·종료원복 확인. 독립2리뷰·CI·ARM 공식 배포·CPU/RSS/신선도·브라우저 검증은 별도다. [규약](daemon-workspace-refresh-adoption.md).

- [ ] **T-MGR-WEATHER-EXPORT-RUNTIME — Weather 승인 export 운영 경로**. API·code-server의 동일 false-default flag와 공유 RW named volume을 구현한다. 교차 runtime 경로/권한·NVMe Mountpoint 확인, 두 리뷰·CI·운영 배포/활성화와 Map 수용은 별도 검증한다. [규약](docker-management.md#73c-weather-승인-export-파일-저장소).

- [ ] **T-MGR-PINNED-GEO-READINESS**. Map/PinVi pinned rebuild에서 Geo를 로컬 Compose prerequisite로 요구하지 않고, active frozen Map API·Map UI BFF·Dagster code server·PinVi API origin을 각 consumer target의 R2 origin과 대조한다. 서로 다른 consumer host의 정상 origin 차이는 허용하고, `/v1/readyz` probe는 Manager host의 R2 origin으로 보낸다. retired `legacy-dagster` webserver·daemon은 검사 대상에서 제외한다. 전체 요청은 4초, 압축을 거부한 raw JSON 본문은 4 KiB로 제한한다. 독립 리뷰 2인·CI·n150 공식 Manager CLI 반영·공식 pinned rebuild·새 Map/PinVi live UI E2E 및 PR #1340 merge는 미완료다. DB와 기존 runtime은 실패 시 불변이어야 한다.


- [ ] **T-MGR-LOGOUT-READ — 로그아웃 폴링 재진입 차단**. 별도 PR531에 pending 읽기·WS 경계와 AbortSignal/POST 전 취소·성공 및 실패 세션 회복을 구현했다. 초기3RED·재로그인 P2와 원검증을 보존하고, 중복 진입 신규2RED→집중9PASS/frontend전체44PASS/type·lint·build/Ruff PASS. 버튼·빠른명령의 동기 단일진입과 인증확인 완료 뒤 재시도를 보강했다. 46/48 공개 UI 원문은 보존하며 Cookie 정책·하니스 기준은 바꾸지 않는다. 기존79d7의 독립2리뷰·CI는 완료했으며 최신main 문서 통합delta 검토·CI와 root 실제 새제품 UI는 후속이다. [규약](dashboard-ui.md#9-로그아웃-중-읽기와-소켓의-경계).

- [ ] **T-MGR-METRICS-EAGER — 메트릭 관측 기본값 중복 계산 절감**. 호출 기본값/cycle spec 재사용과 inspect 추가조회 생략 구현. 순수39PASS/backend Ruff·6경로 동등/합성측정 완료, 기존3554 독립2리뷰·CI·운영RC 채택은 별도증거로 보존하고 최신main integration delta 검토·CI를 정산한다. 실제 CPU/RSS/수집지연의 인과 비교는 미완료이며 사용자 순서대로 Track1·2 전체 종료 뒤 다룬다. [범위와 한계](metrics-observation-budget.md).

- [ ] **T-MGR-NVME-DB — 명시 SQLite 파일 경로**. KTDM_DATABASE_PATH 절대 경로 선택/기존 default 보존, 프로세스 env 및 WAL/SHM 이전 경계. [설계](nvme-database-path.md). 구현·격리25회귀/backend Ruff·URL P2 3RED→GREEN 완료. 기존제품 독립2리뷰·CI·운영RC 채택 근거는 별도보존했고 최신main 통합delta 검토·새CI는 후속이다. 실제DB/WAL/SHM 보전은 소스검증과 구분한다.

- [ ] **T-MGR-NVME-TMP — 빌드 임시 경로 정합**. frozen descriptor fallback과 Map buildx TMPDIR를 기존 state root 아래로 제한한다. [설계·운영 경계](nvme-build-staging.md). 구현·독립P2 prefix이탈2RED→고정후격리16PASS/backend Ruff 완료. 기존제품 독립2리뷰·CI 및 운영RC채택 근거는 별도보존했고 최신main 통합delta 독립검토·새CI는 후속이다. 전체 eMMC 쓰기 측정까지 완료했다고 하지 않는다.

- [ ] **T-MGR-QUEUE-BUDGET — 공용 dispatch 상한·큐 주기(PR514)**. source 전역12→2/공식dequeue5기본→30, 개별tag·업무·HC 보존, 파생instance digest와130회귀/Ruff·모델 대조 완료. 독립2리뷰·CI·운영 두scalar 적용 및 실제CPU/대기 영향 측정은 후속. [범위와 적용 경계](dagster-queue-budget.md). PR513 merge 선행은 main0f0b4f1에서 충족했고 Commonff849ea wholewheel·두CLI·tag930a와 main517 cAdvisor15초/env·14제외를 보존한다. 실제 배포·측정 근거와 source 회귀는 구분한다. 최신 main513 통합은 별도 commit으로 정산하며 기존 운영 채택과 소스 머지를 구분한다.

- [ ] **T-MGR-DAEMON-POOL — 공용 daemon 연결 재사용·native webserver 채택(PR513)**. Common38+41 통합ff849ea wholewheel/두CLI/plugin을 소비하고, 기존71runtime version/hash와 daemon pooled CLI를 보존한다. 공용webserver만 공식 alias, host5입력 tag930a44266e814ab6/3image refs를 정렬했다. 이전17ff/92d 실패·검증 이력은 유지한다. 최종 독립2소비리뷰는 P0–P3 OPEN0, 제품bd8 CI2SUCCESS이며 [원문](reviews/2026-10-18-common-union-consumer-closure/README.md)을 보존했다. native 이미지/CLI/PG 정리·운영/UI·성능/신선도는 별도다. [소비 경계](daemon-pool-adoption.md). Weather 활성API/CS의 주소5env(default빈키/true/50/5) 전달을 별도보강했다. main #517 cAdvisor15초/env·제외14·단일flags와 main530을 보존하며(30초 운영 관측 이력과 source 기본값의 설명도 구분) 운영RC의 별도514/521/522/525 기능을 덮어쓰지 않는다.

- [ ] **T-MGR-TARGET-ADDR — targets validate JSON의 registry 주소 효과 투영**. 기존 성공 JSON/텍스트와 검증 경계를 보존하고 hosts.<key>.addr만 추가한다. Transport의 host 키·선언 주소 대조를 지원하며 DNS/원격 연결·비밀/SSH 옵션 출력은 추가하지 않는다. CLI2줄 projection과 실제 registry 신규5회귀/관련105PASS·Ruff·frontend type/build를 확인했다. 독립2리뷰·CI·merge/설치 및 실제 Transport 효과 확인은 후속이다.
- [ ] **T-MGR-CADV-LABELS — cAdvisor 컨테이너 label 제거·scrape 30초(I1, 2026-12-12)**. odroid `/metrics` 3.68→0.57 MB, CPU 6.98→1.64%(odroid 호스트 `compose-mon.yml` 적용 완료). 남은 것: PR 머지 뒤 n150 Manager release 설치 + `cadvisor`·`prometheus`만 재생성(Codex), 컨테이너별 CPU·메모리 수집 확인. T-OPS-01b 뒤 odroid housekeeping은 Manager 기본 15초가 된다. [실측·적용](cadvisor-observer-budget.md)
- [ ] **T-MGR-CADV-BUDGET — cAdvisor 관측 비용 설정(PR515)**. housekeeping30s/기존10+기본off4 합집합14를source에명시, 다른서비스·HC·이미지·resources보존. old1RED→관련26PASS/Ruff/전체모델2arg외동일 확인. 두독립리뷰·CI·merge·root실제binary지원확인/10→14적용·healthURL정합·CPU실측후속. 초기10항목의재시작불필요판정은최종14적용에확대하지않음. [범위·한계](cadvisor-observer-budget.md).
- [ ] **T-MGR-DAEMON-HC — 공용 daemon 점검·빌드 cache 후속(PR511)**. interval360/start_interval45, 원 liveness·digest·heartbeat300 보존, shared-plane945초 대기와 Common37 stdlib checked-hash 빌드 준비 source 구현. 필수 전체 회귀·독립2리뷰·CI·운영 적용/비교는 후속이다. [범위와 제한](daemon-health-cadence.md).
- [ ] **T-MGR-HC-CADENCE — 상태 점검 간격 정본 정합(PR505)**. 기존8개 interval의 source/회귀 구현, 기존 health·PG·참조134PASS/구조대조 및 CI실패를 정산한 frozen health 기반 rebuild wait·249회귀 완료. 독립2리뷰·CI·머지와 운영 Config 적용·동일 구성 CPU 측정은 후속이다. [범위와 적용 경계](health-cadence.md).
- [ ] **T-GEO-DASHBOARD — Geo UI의 Dagster 공개 URL과 가벼운 HTTP 상태 점검 정합화**. API와 같은 공개 URL 변수를 UI runtime에 전달한다. UI 상태 점검은 core HTTP로 /login의 2xx만 확인하며 단일 4초 예산을 둔다. 기존 주기·포트·이미지·backend·수집 튜닝은 유지한다. 실제 운영 UI 설정 반영과 외부 Dagster dashboard E2E는 후속이며, 성공 전 완료로 표시하지 않는다.
- [ ] **T-MGR-01d — geo 소스 bind 상시 추가(ADR-58)**. geo api/code-server volumes에 `${KOR_TRAVEL_GEO_SOURCE_DIR:-/home/digitie/kor-travel-geo-data/source}:/source:ro`(compose는 "변수가 비면 bind 없음"을 표현할 수 없다 — geo 런북의 별도 overlay는 R6 "compose 하나"와 충돌). 수용 기준: n150 `compose config` 차이 == ADR-58 결정 1 허용 diff ②(volume 1줄씩); 적재 프리플라이트는 소스 파일 수 > 0을 효과로 요구(geo T-GEO-02). 수정 파일: `docker-compose.yml`(geo api/cs volumes), `.env.example` 주석. 규모 S. 의존: 없음(01a와 병렬 가능).
- [ ] **T-MGR-04r 잔여 — Prometheus alert rule**. `count(up{host})`·디스크·시계 rule은 [`docs/multi-host.md`](multi-host.md) §5 deferred(그 절이 정본). 규모 S.
- [ ] **T-MGR-06 — host 플립 PR ×3(transport → weather → geo; ADR-58 결정 13)**. 각 PR = `host: odroid` + 파생물 4종(`workspace.n150.yaml`에서 빠짐·`workspace.odroid.yaml`에 들어감, R2 기본값 `.13` — 그 target의 포트를 기본값에 가진 env **전부**(geo면 `:1590`·`:1735`·`:1827`·`:1934` 4곳; 하나만 바꾸면 01c 테스트가 빨강), Prometheus 타깃); `dagster.yaml` 불변. 적용은 `docs/prod-deployment.md` §9.2(전체 순서 4a/6a/8a — n150 재설치 → 옛 cs stop → `ensure dagster` → odroid 같은 sha 재설치 → `.env` digest 갱신 → validate → `ensure <target>`). 수용 기준: 파생물 테스트 전부 초록("n150에서 빠짐 ∧ odroid에 들어감"); 교차 호스트 간선 ∅; 같은 시각 run 두 호스트 0건. geo PR은 ADR-58 결정 13의 geo 플립 조건(anon 산식 ≤ 0.95 GiB 추천·swapfile·cgroup 효과·백업/drill off·weather 정상 상태; 절차 §9.2 전체 순서 8a) 통과 뒤에만. 수정 파일: `config/docker-targets.yml`, `config/dagster-shared/workspace.*.yaml`, `docker-compose.yml`(기본값), `config/prometheus/prometheus.yml`. 규모 S×3. 의존: 01a~05 머지·n150 설치 + odroid 초기화(§9.1) + 소유자 결정 §14-3·4·12·13. **선행 조건(2026-10-16, T-MGR-05)**: geo 플립 전에 odroid root `.env`의 `KTDM_DATA_SOURCE_DEVICE`와 geo가 쓰는 쓰기 bind env(`KOR_TRAVEL_GEO_BACKUP_DIR`, 공용 PG `KOR_TRAVEL_SHARED_PGDATA` 등)를 NVMe 아래로 맞춘다 — 아니면 `ensure geo`가 프리플라이트에서 거부된다. **선행 조건(2026-10-16, T-MGR-03 리뷰)**: geo 플립 전에 ① geo cs `pids_limit`(ADR-58 결정 8 ⅱ의 1024 — n150 렌더에 새 줄이 생겨 T-MGR-03에서 뺐다; 넣을지·형태를 정한다) ② odroid cgroup v1 **swap accounting 켜짐** 실측(T-OPS-01 단계 5 — 꺼져 있으면 `KTDM_GEO_CODE_SERVER_MEM_LIMIT`·`KTDM_PG_MEM_LIMIT`의 `memswap_limit`가 효과 없이 swap으로 샌다).
- [ ] **T-MGR-07 잔여 — 메모리 갱신**. 사용자 로컬 Claude 메모리 `odroid-standing-services`(보존 목록·Plex 정의 보관 위치)·
  `n150-standing-services`를 geo·weather·transport의 odroid 이전 해체 상태에 맞춰 갱신한다(저장소 파일이 아니라
  운영자 쪽 메모리라 이 저장소 PR 범위 밖 — 별도로 처리). 규모 S. 의존: 없음.
- [ ] **T-OPS-01 — odroid 초기화 잔여(`docs/prod-deployment.md` §9.1, 저장소 밖)**. 상태는 §9.1 머리(완료/미완). 남은 순서(§9.1 0~11): n150 선행 실측(0) → 비밀번호 SSH off(3 — 시계 무관, 0 다음 바로 권장) → NTP 사이클 해소·동기 재검증(1: drop-in → 재부팅 2회 PASS) → 잔여 envelope(2: fio·sysbench·nvme·volume inspect·usershare·nmcli·`findmnt -no SOURCE /mnt/media`) → 디스크 B안(4: NVMe 트리·fstab bind·daemon.json 로그 회전·swapfile 4 GB) → compose v2·buildx 설치 + cgroup/memswap 효과·swap accounting 켜짐(5; swap 켠 뒤 — `memory.memsw.limit_in_bytes` 존재 ∧ 64m+swap64m 컨테이너에서 == `memory.limit_in_bytes`) → 폐기 parking-radar·Portainer만(6; Plex 정의 보관 선행, 볼륨 유지) → 방화벽 (가)(7) → Manager 설치·래퍼 스크립트 사본(§14-30)·`.env`·arch 실측(8~10) → **NTP ⑤ `After=time-sync.target` drop-in(11 — Manager 설치 뒤, 재부팅 2회 PASS 뒤)**. 체크리스트 §9.5. 중단선 §14-16. 규모 M. 의존: 0~7은 없음(지금 가능); **8~11은 T-MGR-01a~05 머지·n150 설치 뒤**(§9.2 전체 순서 1 뒤 — head Manager를 설치하면 `KTDM_HOST`가 무시된 채 validate가 통과한다). 소유자 결정 §14-2·5·20·22·23·25·26·27·28·29·30.
- [ ] **T-OPS-01b — odroid 임시 모니터링 스택의 cAdvisor 회수(odroid Manager 설치 전 선행)**. 2026-10-14 소유자 지시로 저장소 밖 `/opt/kor-travel-odroid/compose-mon.yml`(project `kor-travel-odroid-monitoring`: cAdvisor `12103`·node_exporter `12106`, host network)을 띄웠다. 2026-10-16(T-MGR-04) node_exporter는 Manager compose에 들어가지 않고 registry `node` target(이 stack)으로 등록됐다 — 그래서 **회수 대상은 cAdvisor만**이다(Manager `cadv`가 `host: all`이라 odroid Manager 설치 때 같은 이름·포트를 쓴다). 절차: odroid Manager 설치(T-OPS-01 단계 8) **전에** `docker compose -p kor-travel-odroid-monitoring -f /opt/kor-travel-odroid/compose-mon.yml rm -sf cadvisor` 후 compose-mon.yml에서 cadvisor 블록만 지운다(**파일은 유지** — node-exporter의 정의다; project 전체 `down`·파일 삭제는 등록된 `node` target을 죽인다). 수용 기준: 단계 8 직전 `ss -ltnp`에 12103 리스너 0이고 12106은 여전히 node-exporter, 설치 뒤 12103 리스너가 Manager cAdvisor 컨테이너. 규모 S. **2026-10-17 추가(T-MGR-NH NH-5)**: registry 좌표가 호스트 이름 없는 `kor-travel-host-monitoring`·`/opt/kor-travel-host-monitoring`으로 바뀌었다 — 같은 창에서 cadvisor 회수 뒤 **모니터링 stack 파일만** 자기 디렉터리로 옮겨 새 project 이름으로 올린다. **`/opt/kor-travel-odroid` 디렉터리 자체는 옮기지도 지우지도 않는다** — `kor-travel-odroid` project(geo·weather)의 `compose.yml`·`.env`, transport override 2개(transport 컨테이너 6개의 config_files), `transport.env`·`geo-ui.env`·`config/`·`scripts/`·`dagster-host/`, `ktm-thermal-guard.service`의 `thermal-guard.sh`, `geo-restore.sh`·`bringup.sh`·`build-*.sh`가 거기 산다(2026-10-17 리뷰어 읽기 전용 실측). 절차: `docker compose -p kor-travel-odroid-monitoring -f /opt/kor-travel-odroid/compose-mon.yml down`(이 project만) → `sudo mkdir /opt/kor-travel-host-monitoring && sudo mv /opt/kor-travel-odroid/compose-mon.yml /opt/kor-travel-host-monitoring/` → `docker compose -p kor-travel-host-monitoring -f /opt/kor-travel-host-monitoring/compose-mon.yml up -d`(node_exporter 수 초 중단 — 중앙 Prometheus `up` 한 번 0). `compose-mon.yml`은 상대경로·`env_file`·`${…}` 보간이 없다(bind는 전부 절대경로 `/`·`/sys`·`/var/run/docker.sock`·`/var/lib/docker/`·`/dev/disk/` — 2026-10-17 읽기 전용 확인) — 그래서 project 디렉터리가 바뀌어도(옛 디렉터리의 `.env`를 더는 읽지 않아도) 렌더가 같다. 수용 기준에 더한다: 12106 리스너 컨테이너의 `com.docker.compose.project` 라벨이 `kor-travel-host-monitoring`; odroid `targets validate --check-coordinates`가 `node` 좌표를 통과; **`kor-travel-odroid`·`kor-travel-transport` project 컨테이너(ID·StartedAt)와 `ktm-thermal-guard.service`는 변하지 않는다**; `/opt/kor-travel-odroid`의 나머지 파일은 그대로.
- [ ] **T-OPS-02 — 배포 순서 실행(`docs/prod-deployment.md` §9.2 전체 순서 1~10)**. 규모 L. 의존: T-MGR-06, T-OPS-01, 소유자 결정 §14-3·4·6·7·8·10·19·21.
- [ ] **T-OPS-03 — n150 해체 + HAProxy 전환 마무리(§9.2 전체 순서 11, §9.4·§9.6)**. 규모 S. 의존: T-OPS-02.

- [/] 공용 Dagster 제어 평면(platform-topology.md §7) — **Map 전환 PR**(브랜치 `feat/dagster-shared-flip-map`, 창 `scripts/dagster-shared-cutover.sh map forward <sha>` — pinned 재구축 전체 경로; 전제: Map 앱 drain(active operation 0), 창 뒤 `/root/.d2-live.env` 세 값; 그 뒤 약 24시간 함께 관측·C7 GREEN → 4단계). **Map 준비 Manager #450 설치**(`3c9661c`). **geo 전환 완료**(#449 `9211d63`). **PinVi 전환 완료**(#448 `cc5fa06`, resume으로 16:52Z). **weather 전환 완료**(#446 `c6ea8f8`, 2026-09-30 14:05Z). **PinVi 전환 PR**(브랜치 `feat/dagster-shared-flip-pinvi`, 창 스크립트 `dagster-cutover.sh pinvi forward <sha>` — pinned 재구축 전체 경로라 Map도 잠깐 멈춘다; TODO(PinVi 저장소): `max_runtime` tag가 없는 job은 공용 기본 21600초를 받는다). weather 전환은 브랜치 `feat/dagster-shared-flip-weather`, 스크립트 `weather-cutover.sh`로 창에서 적용; 전제: 소유자의 `weather-dagster.digitie.mywire.org` → 공용 host redirect. TODO(weather 저장소): weather-web 이미지 빌드에 `NEXT_PUBLIC_DAGSTER_URL` 빌드 인자를 더하고 Manager compose가 `KTDM_PROD_URL_DAGSTER`를 넘긴다 — 지금 배포된 브라우저 번들은 옛 host를 굽고 있다). **2단계 설치 완료**(#443, n150 `dagster_shared`·호스트 이미지·target `dagster`). **3단계 Manager 정의**(브랜치 `feat/dagster-shared-stage3`, ADR-54): 공용 daemon·webserver(`127.0.0.1:11002`)·Basic Auth gateway(`11001`), 파생 `workspace.yaml`(지금 빈 plane), target별 `dagster.control_plane`(넷 다 `own`)과 렌더 계약 테스트·G3-b. 남은 것: 적대 리뷰·PR·머지 → 설치(모든 target `own`이면 기존 서비스 재생성 없음, n150 hash 실측) → 창에서 `.env`에 `KOR_TRAVEL_DAGSTER_UI_PASSWORD`·`KTDM_PROD_URL_DAGSTER` → `ensure dagster`(빈 plane 검증: liveness·probe·`/health` 204·heartbeat·instigator 0) → 소유자가 에지 `dagster.digitie.mywire.org`→`:11001`(계획 3.6) → G3-a 실측 → 버전 상한 검사(계획 0.6, 아직 없음) → 소비자 준비 PR 3.1~3.4 배포 → 프로젝트별 전환 PinVi→geo→weather→Map을 잇달아(§7 runbook, D6 개정: 사이 soak 없음, 넷 뒤 약 24시간 함께 관측·C7 GREEN; Map은 host allowlist·C7 인증·C6c 보호 서비스 집합도) → 4단계, transport는 M-T 뒤 필드 하나로 합류. 별도: PinVi의 `pinvi` DB가 PUBLIC CONNECT를 가진다 — PinVi 저장소가 걷는다.
- [/] Map DB를 공용 instance로 옮긴다(소유자 결정 C) — **이전은 2026-09-29 11:33Z 완료**(#434·#435 M1·#438 MT·#439 M2, 창 V1~V9 통과). 남은 것: 72시간 관찰(~2026-10-02 11:30Z, n150 `/root/map-db-move-20260929/bin/40-monitor.sh`) 뒤 소유자 수락을 받아 §4.6 retire — `kor-travel-map-postgres` 컨테이너 제거(PGDATA 보존), retired inventory 기록. 되돌리기는 같은 디렉터리의 `30-rollback.sh move`(수락 전) / `move-after-acceptance`(수락 뒤).
- [/] Map이 OpiNet·KREX 대신 transport 내부 export를 읽는다 — Manager 배선(브랜치 `feat/map-transport-exports`: Map Dagster에 transport base URL·service token, OpiNet·KREX 설정 제거). 남은 것: Map·transport 브랜치와 함께 머지 → 운영자가 transport `.env.server14`(`TRANSPORT_SERVICE_EXPORT_TOKEN`, `REST_AREA_COLLECTION_ENABLED=true`)와 Manager `.env`(`KOR_TRAVEL_MAP_KOR_TRAVEL_TRANSPORT_SERVICE_TOKEN`)에 같은 token을 두고 두 쪽 재생성(`docker-management.md` 7.3) → 호스트 `.env`의 옛 `KOR_TRAVEL_MAP_OPINET_*`·`KREX_*` 정리.
- [/] M05 execution identity v6 — v5 Map·PinVi source pinset은 보존하고 trusted Manager revision을 포함한 v6 execution identity를 registry·`ktdctl`·one-shot ledger·terminal block에 연결하며, M05 provenance preflight와 모든 mutation을 봉인하는 durable `rotate-pair` recovery가 partial/stale binding 없이 새 pair를 만든다.
- [/] M05 sibling contract — PinVi isolated admission/activation과 Map attestation이 Map SHA·PinVi SHA·v5 pinset·Manager SHA·v6 execution identity를 exact 대조하도록 함께 이행한다.
- [/] M05 terminal forensic — every terminal one-shot의 raw E2E output·HTTP·container·환경·private receipt를 완주 전까지 gitignored local analysis에 상세 기록하고, tracked 문서·commit·push에는 넣지 않는다.
- [ ] M05 activation — 일반 host-loopback readiness 정책과 ledger 전 rendered Compose publish preflight를 적용한 새 v6 execution candidate에서 `ktdctl` atomic binding, 단발 rebuild, public execution binding, isolated M04/M05 live E2E, activation attestation을 각각 정확히 한 번 통과한다. **2026-09-03 실측**: pinset `e6b52db4`(Map `8078b110` + PinVi `357da189`), Manager `5befecbb`에서 rotate-pair → 단발 rebuild → rebind-execution → isolated M04/M05 live E2E가 `status: passed`로 닫혔다(`m04_attestation_sha256=d5f0c4d0…`, `m05_attestation_sha256=69fb285e…`, `runtime_provenance_sha256=bac562a0…`, `cleanup_failed=false`). 남은 판정은 소유자 몫이다.
- [/] Map/PinVi cross-repo live consumer acceptance — WebSocket/mutating loop·consumer reconciliation과 Manager manifest/journal을 실제 pair에서 교차 대조한다.
- [/] standalone backup 운영 보강 — off-box 사본 자동화와 보존 정책을 완료한다.
- [/] ktdctl UI migration — 남은 M5~M7 UI 이관을, root CLI authority를 유지한 채 완료한다(public generation 관측은 ADR-51 D-1에서 기록된 손실로 없어졌다).
- [ ] **cron 트리(`/home/digitie/kor-travel-docker-manager`)를 `/opt` 배포와 동기화하는 정식 메커니즘이 없다** — 2026-09-20에 concierge 백업이 옛 instance(`:12600`)를 겨냥하던 구체적 증상은 `backend/src`를 `/opt`에서 `rsync -c`로 직접 맞춰 **즉시 수동 remediation했다**(`_ROLE_CONFIG["concierge"]`가 이제 `kor-travel-shared-postgres`를 가리키는 것을 editable-install에서 직접 import해 확인함). 그런데 **근본 원인은 남아 있다** — `install-ktdm-trusted-release`는 `APP_ROOT="/opt/kor-travel-docker-manager"`가 하드코딩돼 있어 cron 트리를 갱신할 수 없고, cron 트리 자체는 git repo도 아니라(`.git` 없음) 정식 갱신 경로가 전무하다. `/opt`가 다음에 또 릴리스되면 cron 트리는 다시 조용히 낡는다. 해제 조건: cron이 아예 `/opt` 트리를 (root 권한 경계를 지키며) 직접 쓰게 하거나, home 트리를 갱신하는 정식 sync 스텝을 trusted-release 절차에 넣는다.

- [ ] non-root backend — root ownership을 유지하면서 service-group 접근 경계와 root/서비스 계정 mutation 검증을 완료한다.
- [ ] atomic-write 프리미티브 잔여 통합 (GM-10 후속) — mkstemp 9곳 중 `standalone_backup.py` 1곳만 정본으로 이관됐고 나머지 8곳은 각각 정본 시그니처와 맞지 않는 이유가 있다(TOCTOU 재검사·strict 디렉터리 fsync 계약·hardlink 발행·`recovery_succeeded` 신호원). `runtime_pin_request.py`는 대상이 죽은 코드라 후속은 이관이 아니라 `replace_existing` 플래그 제거다. 조사 기록: `docs/journal.md` 2026-09-03 「tasks.md에서 이관한 조사 기록」.
- [ ] LoginScreen.tsx를 `humanizeError`/`CODE_MESSAGES`로 옮긴다 — 다만 `require_frontend_origin`(403 `INVALID_ORIGIN`)이 bare 문자열이고 `CODE_MESSAGES`에도 없어, 먼저 그것을 봉투화하고 코드 매핑을 추가하지 않으면 원문 토큰이 화면에 노출되는 새 회귀가 생긴다. 조사 기록: `docs/journal.md` 2026-09-03 「tasks.md에서 이관한 조사 기록」.
- [ ] GM-17 후속 — 개인 경로 기본값 제거(`${VAR:-/home/digitie/...}` → `${VAR:?}`). **A에서 의도적으로 제외했다.** 감사 노트 실측: 로컬 dev와 n150 prod 둘 다 지금 그 하드코딩된 기본값에만 의존해 돌고 있어서, `.env`를 먼저 갱신하지 않고 필수화하면 다음 `compose up`/재시작이 즉시 깨진다 — "안전한 정리"가 아니라 운영 중단 변경이다. `.env` 갱신과 **조율**해서만 한다.
- [ ] 백업 후속 — **crontab이 개발 체크아웃을 실행한다**. n150의 `digitie` crontab 세 줄이 `/home/digitie/kor-travel-docker-manager/scripts/run-standalone-backup.sh`를 부른다 — trusted install(`/opt`)이 아니라 **개발 체크아웃**이다. 그래서 그 체크아웃에서 브랜치를 옮기거나 파일을 건드리는 모든 행위가 prod 백업의 실행 가능성을 좌우한다(2026-09-12 사고의 증폭 요인이다 — git 모드가 원인이었지만, 개발 체크아웃을 물고 있지 않았다면 배포 대상이 아닌 자리에서 조용히 깨지지는 않았다). 위 installer 수정으로 `/opt` 사본도 `0755`가 되므로 이제 옮길 수 있다. 옮기려면 재설치 1회 + crontab 3줄 수정이고, 둘 다 prod 쓰기라 **오너 승인 후** 한다.
- [ ] GM-17 후속 — **target-side** bind 정책. A의 적대 리뷰(2026-09-17)가 정정했다: 내가 "`rustfs-init` 때문에 값 정책을 못 넣는다"고 적은 것은 틀렸다 — 29건 전수 확인 결과 manager 경로는 `container_path` 쪽에만 있고 `source` 쪽은 **0건**이다. 그래서 **source-side 정책은 A에서 함께 넣었다**(`_assert_operator_bind_source_is_permitted`). 남은 것은 target-side뿐이고, 그것은 `rustfs-init`의 예외를 먼저 분류해야 규칙을 세울 수 있다.
- [ ] GM-17 후속 — `ktdctl targets validate`에 **semantic 검사** 이관. A가 추가한 교차 검사(서비스가 compose에 존재, 죽은 grant 없음)는 pytest 안에 있어 저장소 사본에서만 돈다. 설치본 문서에 실제로 적용되는 것은 형태 규칙뿐이라, 운영자 편집이 실제 흐름이 되면 그 격차가 사고 경로가 된다.
- [ ] GM-17 B 후속 — **개선된 진단이 운영자 화면에 도달하지 않는다**. `main.py:336`이 HTTP 409로 `{code, message}`를 내는데 `ComposeCandidateContractError.code`는 모든 인스턴스가 공유하는 단일 상수(`COMPOSE_CANDIDATE_PROTECTED_REFERENCE`)이고, `frontend/src/lib/errors.ts:172-180`의 `humanizeError`는 **코드 매핑을 서버 메시지보다 우선**한다. 그래서 실제 원인이 `missing required protected services: …`여도 헤드라인은 여전히 "변경하려는 값이 보호된 항목이라 적용하지 않았습니다"이고 새 문구는 접힌 raw 안에만 있다. 부재 전용 code + `CODE_MESSAGES` 항목이 필요하다. **API 오류 계약 변경이므로 "판정 변경 0"인 S0/S1에 넣지 않고 분리한다.**
- [ ] GM-17 B 후속 — **Map에는 `command` 검사가 아예 없다**(적대 리뷰 2026-09-17 실측). `pinvi-postgres`의 `command`는 `listen_addresses=127.0.0.1`을 강제하는데 `kor-travel-map-postgres`의 `command`는 **어느 validator도 보지 않는다** — 실측: Map은 `listen_addresses=*`로 바꿔도 PASS, PinVi는 `PinVi PostgreSQL identity is invalid`로 거부. S4가 Map family를 완화하기 전에 알아야 할 비대칭이고, GM-17 B 서사가 가정한 것보다 Map 쪽 그물이 성글다.
- [ ] GM-17 B 후속 — **required 목록이 두 곳이다**. `_CANDIDATE_REQUIRED_PROTECTED_SERVICES`(14) 외에 보호 이름 스캔 안에 **두 번째 하드코딩 15개 루프**가 따로 있다(raw·resolved 각 1곳). S4는 **둘 다** 풀어야 하고, 그때 "오늘은 도달 불가"라는 논거들도 함께 무너진다 — 최상위 `secrets` 선언 검사와 (B)의 미검증 분기들이 그때 처음 도달 가능해진다.
- [ ] GM-17 B 후속 — **잠복 fragment 2건**. `test_f1d_compose_contract.py:1917`·`:1957`은 fragment에 required 서비스 `pinvi-db-runtime-role`이 빠져 있다. 지금은 `_validate_map_database_dsn_identities`가 더 앞이라 살아남고 `match=`가 있어 조용히 죽지도 않지만, S2/S3가 순서를 또 건드리면 첫 희생자다. S1에서 한 것과 같은 처방(fragment를 완전하게)을 적용할 것.
- [ ] Concierge 잔여 — ~~공격자가 API를 **bare stub으로 깎으면** 위 검사를 피한다. 다만 그때는 environment가 없어 `KTC_ADMIN_PROXY_SECRET`도 주입되지 않고 host 네트워킹도 아니다 — Manager proxy 권위를 얻지 못하는 고장난 배포이지 인증 우회가 아니다.~~ **이 서술은 거짓이었다**(적대 리뷰 2026-09-18) — `env_file`이 주입 통로이고 `ports:`가 host 네트워킹보다 넓게 게시한다. 신호 집합을 넓혀 닫았다. 남은 것은 위 잔여 항목 (a)다 — 더 강하게 하려면 "target이 concierge를 포함하는가"를 후보가 아니라 `config/docker-targets.yml`에서 읽어야 한다. S4의 `declared(F)` 축과 같은 재료다.
- [ ] Concierge 후속 — `_concierge_ui_root_values_are_valid`와 12601/12605 포트 검사는 여전히 이 함수 **안**에 있다. 문서 전역·env 전용이라 원칙적으로는 밖이어야 하지만, 꺼내면 검사 순서가 바뀌어 이중결함 문구가 달라진다. S2에서 배운 대로 **자리와 게이팅은 다른 축**이고 지금은 게이팅이 없어졌으므로(둘 다 없을 때만 건너뛴다) 실효 위험은 닫혔다. 자리 정리는 별건으로 둔다.
- [ ] GM-17 B 후속 — db-init **resolved** environment 검사에 음성 커버리지 0 (리뷰 M-5). raw 분기는 frozen bootstrap 검사가 잡는데 resolved 분기는 no-op으로 만들어도 전부 초록이다. resolved가 실제 배포에 적용되는 쪽이고, S1 이후 "resolved 열이 없어서 프로덕션 diff의 절반이 무증거였다"와 같은 종류다.
- [ ] 적대 리뷰 2026-09-18 잔여. (a) concierge stub 판정이 `image`만 있는 서비스를 "배포 안 함"으로 보는데, compose는 그것을 **실제로 띄운다** — 임의 image·`privileged: true`·`user: root`+`cap_add`를 든 concierge-api가 계약 전무로 통과한다(리뷰어 실측 S3/S5/S6). stub 판정에 "image가 정본인가"를 더해야 한다. (b) geo·concierge postgres가 UI 잠금(`contract_locked_env_names`)에 파생되지 않아 입력칸이 잠기지 않고, 제출 후 **영문 문구**가 한국어 다이얼로그에 뜬다. ~~(c) `privileged`·`cap_add`·`user`·`pid`·`ipc`·`devices`·`security_opt`·`userns_mode`·`volumes_from`·`links`는 클러스터 서비스 **밖에서는** 여전히 무검사다~~ **4라운드에서 문서 전역으로 닫았다** — concierge-api에 `privileged: true` + `pid: host`만 준 후보가 계약 전무로 통과하고 `ktdctl deploy conc`가 그것을 띄운다(리뷰어 D-F5 실측 = 호스트 root). (d) concierge "구성됨" 판정은 compose 키가 답할 수 없는 질문이다 — 배포 경로는 `up -d <target의 서비스 이름>`이라 `image`만 있는 서비스도 **실제로 뜬다**. 리뷰어가 38개 키로 게이트를 비껴가는 것을 실측했다. 옳은 결박은 키 모양이 아니라 **target의 서비스 목록**(`services_for_target`)이고, 그것이 S4의 `declared(F)`와 같은 재료다. (e) **`entrypoint`로 서버 판정을 피하는 축은 후보 문서만으로는 닫히지 않는다.** 판정은 "무엇을 실행하는가"를 보는데(`command[0] == postgres` / 초기화 env / 이미지+command·entrypoint 부재), 공격자가 map-postgres에 자기 `entrypoint`를 넣고 `command`를 지우면 세 신호가 모두 침묵한다. 정본 compose에는 PostgreSQL 이미지로 one-shot을 돌리는 서비스가 **둘 실재**하므로(`pinvi-db-runtime-role`, `kor-travel-map-db-role-bootstrap`) "entrypoint가 있으면 서버가 아니다"를 뒤집을 수 없다 — 그 구분은 **신뢰된 문서**(`config/docker-targets.yml`)가 줘야 하고 그것이 S4의 `declared(F)` 축이다. 지금은 특권 키 금지(`privileged`·`user`·`cap_add`·`pid`)와 `PGDATA` 금지가 **PostgreSQL 이미지를 쓰는 모든 서비스**에 걸려 그 경우에도 남는다. 함께: entrypoint는 **image-level `ENV`**도 읽는데 `docker compose config`가 그것을 보여주지 않으므로, 초기화 env를 구운 임의 이미지는 계약이 볼 수 없다 — 임의 image를 허용하는 것 자체가 상위 구멍이므로 (a)와 함께 다룰 것.
- [ ] 컨테이너가 몇 분 동안 `unhealthy`이면 알린다. 지금은 화면에만 보이고 경보가 없다. `ktdm_container_health_status{status="unhealthy"}`로 규칙을 만들 수 있다. 감시 도구를 올리는 PR에서 함께 한다.
- [ ] `service-release recreate --only`가 멈춘 서비스의 이미지 차이를 받게 한다. 새 이미지 배포가 실패한 웹을 current 이미지로 되돌릴 때 `compose-args`로 손수 하는 명령(`docs/ui-password.md` §5.1)이 필요 없어진다.
- [ ] `kor-travel-concierge-ui`의 상태 점검을 curl exec 형식으로 줄인다. 운영 이미지가 curl을 담은 것(digitie/kor-travel-concierge#371)으로 바뀐 뒤에 한다.
- [ ] 살아있는 `pg_hba` 관측 **후속**: ~~(a) n150 실측 확인~~ **실측했다**(2026-09-18, 읽기 전용). `docker kill --signal=HUP`은 **실제로 reload를 일으켰다** — 여섯 대 모두 `pg_conf_load_time() >= pg_stat_file(hba_file).modification`이 참이고 적재 시각이 수정 시각과 일치한다(다섯 대 03:28:37~39, 뒤늦게 고친 `kor-travel-weather-db-1`만 04:52:54). 즉 이 검사는 prod에서 `unknown`이 아니라 **확정 판정**을 낸다 — 규칙 7행, 파싱 오류 0. TCP `trust`는 Manager 소유 넷에서 **0건**이고 외부 둘에만 `host all all 127.0.0.1|::1 trust`가 2건씩 남아 있으므로 prod 판정은 설계대로 **warn**(소유권 등급 나누기가 의도대로 동작한다)이다. 식별·포트 유도도 함께 확인됐다 — 여섯 대 모두 `Cmd[0]="postgres"` + `Entrypoint=["docker-entrypoint.sh"]`이고, `-p` 1단계가 넷을 잡고 나머지 둘은 5432로 떨어진다(`standalone_backup`의 유도를 재사용했다면 사라졌을 바로 그 둘이다). (b) prod에 이 검사를 **주기 실행할 훅이 없다** — n150 crontab은 백업 4건뿐이고 ktdm systemd timer는 0건이다. 상주 backend의 `/api/v1/deployment-readiness`가 서빙하지만 아무도 폴링하지 않으면 관측되지 않는다. cron 추가는 prod 쓰기라 오너 승인 사항이고 기존 열린 항목(crontab이 개발 체크아웃을 실행한다)과 얽힌다. (c) 파괴 직전 fail-close 게이트(`compose_service.py`의 pinvi-pair reset 앞 두 자리)에는 아직 붙이지 않았다 — 그쪽은 `unknown`도 거부해야 하고 대상이 Manager 소유 둘뿐이라 별건으로 둔다.
- [ ] GM-17 B · S4 — family scope 도입 (**유일한 실제 완화**). 축은 mode도 호출부도 아니라 `in_scope(F) = declared(F) OR witnessed(F)`다. declared는 `config/docker-targets.yml`이 주고(GM-17 A가 이미 그 문서를 신뢰시켜 뒀다), witnessed는 문서의 흔적 — **하한이지 상한이 아니다**(요구를 더할 뿐 빼지 못한다). 이 형태가 자가무장해제를 막는다: targets가 `map`을 선언하는 한 compose에서 한 줄 지워도 계속 거부된다. 되돌리기는 "모든 family 항상 in_scope" 한 줄 kill switch.

  | 집합 | n | 모듈 | S4 대상 |
  |---|---|---|---|
  | `_CANDIDATE_REQUIRED_PROTECTED_SERVICES` | 14 | `c6c_deployment` (검증) | **이것뿐** |
  | 15개 소비자 루프(= required 14 + `pinvi-db-init`) | 15 | `c6c_deployment` (검증) | 따라온다 |
  | `_MAP_RUNTIME_SERVICES` | 4 | `c6c_deployment` (검증) | 따라온다 |
  | `RUNTIME_SERVICES` (핀셋) | 7 | `pinned_runtime_generation` | **아니다 — 런타임** |
  | `COMPOSE_BUILT_RUNTIME_SERVICES` | 4 | `pinned_runtime_rebuild` | **아니다** |
  | `_PINNED_RUNTIME_ONESHOT_WRITERS` | 8 | `compose_service` | **아니다 — 여기가 터진다** |

  검증 **밖**의 경성 전제 셋을 찾았고, 전부 `docker compose`에 서비스 이름을 그대로 넘긴다:

  1. `compose_service.py:5150 _retire_pinned_runtime_oneshot_writers` — 8개 이름을 `compose rm -f -s` / `compose ps --all`에 그대로 넘긴다. **실측**(n150, 더미 compose): 정의되지 않은 서비스를 주면 `no such service: <이름>`이다. 그 8개는 전부 required(14) ∪ {`pinvi-db-init`} 안에 있으므로 **S4가 한 family를 빼는 순간 최대 8개가 사라지고 이 호출이 죽는다.**
  2. `compose_service.py:8056 _require_services_ready` — 같은 방식으로 `ps`에 넘기고, 실패하면 `cannot inspect mandatory service readiness`. `RUNTIME_SERVICES`(7)와 `("kor-travel-map-postgres", "pinvi-postgres")`에 쓰인다.
  3. `compose_service.py:6894-6912` — 위 두 개짜리 호출의 결과를 **위치로** 인덱싱한다(`postgres_records[0]`은 Map, `[1]`은 PinVi로 가정해 각각 `validate_map_postgres_runtime_secret_isolation`·`validate_pinvi_postgres_runtime_secret_isolation`에 넘긴다). 한쪽 family가 빠지면 이 대응이 **조용히 어긋난다**.

  **비대칭 하나 더**: `RUNTIME_SERVICES`에는 `pinvi-web`·`pinvi-dagster`가 있는데 required(14)에는 **없다**. 즉 핀셋은 검증이 요구하지 않는 서비스의 존재를 이미 전제한다.

  **결론 — S4의 범위가 커진다.** family scope는 validator만 통과시키면 끝나는 것이 아니라 위 런타임 집합에도 같은 scope를 먹여야 한다. 그러지 않으면 원장이 경고한 그대로 **"이른 거부"가 "핀셋 소모 후 런타임 실패"로 바뀐다** — 그것도 `rm`/`ps`가 뱉는 `no such service`라는, 원인을 말하지 않는 문구로. S1이 진단을 고친 의미가 그 지점에서 사라진다.
- [ ] GM-17 본작업 B — required-set 완화. dev ensure에서 15개 서비스 존재 강제를 존재-조건부로 바꾼다(frozenset 14 + `_PINVI_DB_INIT_SERVICE` 별도 강제 = 실질 15). 감사 노트 (d)대로 production ensure는 이미 원천 거부(`compose_service.py:4663-4676`)라 "production 모드로 한정"은 ensure에 한해 공허하고, 실제 적용 대상은 pinned-rebuild와 production save/mutation 경로다. **다수 cross-service validator를 존재-조건부로 바꾸는 광범위 감사가 필요하고 effort L, 그 이하로 축소 불가**(노트 원문). 문서 전역 보호 이름/값 스캔은 무조건 유지한다. **착수 전 오너와 범위를 재확인할 것.**
- [ ] **transport 배포 identity 개명 — Manager 쪽은 transport cutover 직후에 머지·설치한다** (2026-09-28). 브랜치 `chore/rename-airport-target-to-transport`가 외부 target `airport`를 `transport`로 바꿨다: compose 프로젝트 `kor-travel-transport`, `working_dir` `/home/digitie/apps/kor-travel-transport`, 컨테이너 `kor-travel-transport-backend`/`-frontend`(실제 이름 `…-1`). 옛 이름(`airport`와 그 compose 프로젝트 이름)은 별칭으로 남기지 않았다(소유자 결정, `test_the_old_airport_identity_resolves_nowhere`). **순서가 계약이다** — 이 릴리스를 transport 저장소의 cutover(프로젝트·디렉터리·컨테이너 개명)보다 먼저 설치하면 Manager가 아직 없는 컨테이너·디렉터리를 보고, 늦게 설치하면 옛 Manager가 사라진 것을 본다. 둘 다 상태 화면·수명주기 조작만 깨지고 transport 서비스 자체는 영향이 없다. **창이 끝나기 전에는 main에 머지하지 않는다** — 머지해 두면 다른 세션이 main sha로 돌리는 `~/install-mgr.sh`가 이 개명을 창보다 먼저 내보내고, 그것을 막는 장치는 없다. **되돌리기도 짝이다** — 72시간 관찰 안에 transport가 `rollback`하면(transport runbook `docs/runbooks/deployment.md` "되돌리기") Manager도 스냅숏의 이전 sha로 다시 설치하고 rebind한다. 그러지 않으면 되살아난 옛 컨테이너가 상태 화면·수명주기 조작에서 사라진다. 그 사이 다른 Manager PR이 main에 들어왔으면 옛 sha 재설치가 그것까지 되돌리므로, 대신 이 개명만 revert한 release를 설치한다. 설치 뒤 호스트에서 `ktdctl targets validate --check-coordinates`가 `OK`인지, cron 사본의 `config/docker-targets.yml`도 설치본과 맞췄는지 본다. 설치하면 transport 두 카드의 메트릭 이력은 새로 시작한다(journal 2026-09-28). #430의 백업 role `transport`/`transport_dagster`는 target이 아니다. 이 브랜치는 #430 위로 리베이스됐다 — 겹침은 문서만이 아니었다: `docs/journal.md` 충돌 하나와 자동 병합된 `backend/tests/test_docker_manager_cli.py`, 그리고 #430이 새로 적은 복원 runbook의 옛 배포 디렉터리(`docs/docker-management.md` "transport 복원" 3단계, 정확한 프로젝트·`stop` 명령으로 고쳤다). **이 브랜치를 다시 리베이스하거나 다른 브랜치가 이 개명 위로 올라올 때마다** journal 2026-09-28 개명 항목의 gate grep을 다시 돌린다 — 히트는 역사 기록(journal·tasks-done·archive), 부재 검사의 상수 셋, #430의 합성 "다른 instance" 문자열(`test_standalone_backup.py`)뿐이어야 한다.

## 공통 UI 통합 (2026-11-11)

- [x] 공통 Radix·VirtualTable·LoginForm·상태/폼/폰트 실사용 및 산출물 guard·ESLint10·Doctor 통합. 후보9의 guard/타입/린트/Doctor0·n150 브라우저2 통과. 제품·실행 bytes가 같은 후보8의 단위54와 production build 성공 근거를 유지한다. [최종 검증 기록](common-ui-c9-validation.md)에 재사용 범위와 앞선 실패를 기록했다.
- [ ] 부모 최종 산출물 freeze와 두 독립 적대 리뷰·원격 CI·PR 머지·부모 go 후 운영 수용. 배포 계획의 systemd 설치 형태를 따른다.


## Map UI 후보 적용 선행 기능 (2026-11-12)

- [x] 별도 apply-candidate CLI/SDK·Map UI-only catalog와 승인 source/image 검증, frozen stdin·비선택 보존·health 후 current 발행 구현.
- [x] 기존 recreate/adopt/pair pin 의미 보존 및 focused 회귀·Ruff 검증. 상세 결과는 journal을 따른다.
- [ ] source CI·두 독립 delta 리뷰·Manager 머지·공식 trusted upgrade·부모 exact merged SHA/go 후 실제 Map UI 수용.
