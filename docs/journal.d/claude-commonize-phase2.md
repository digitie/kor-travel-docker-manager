## 2026-12-18 — Common 2단계 재고정(Python 1.8.1·UI 1.6.1 릴리스)

- backend 사본·조각·사본 검사 workflow를 Common Python 1.8.1 릴리스(태그 `py-v1.8.1`, #263 머지 `ca529b50`)로 다시 고정했다
  (1.8.0 → 1.8.1 사이 Manager 사본 파일은 바뀌지 않았다). 바뀐 것: `yaml_strict`(파일 객체를 먼저 읽어 TAB 검사가 스트림을
  소비하지 않음 — 파일 객체 시험 제외를 풀었다), `ops/context`(`action_id_var` 추가). 새 사본 `secret_scrub`: Manager
  `services/secret_scrub.py`가 원천이었던 값 기반 가림을 Common `SecretScrubber`로 하고, Manager 파일은 `.env` 읽기·앱 key 조각
  (`PLANNER_KEY`·`BROWSER_KEY`)·조사 토큰 파생값·`.env` 못 읽으면 원문 숨김만 남겼다. 바뀐 동작: JSON escape·percent-encoding 변형도
  가리고, 겹친 두 비밀의 꼬리가 남지 않으며, 구조의 문자열 키도 가린다. compose 값 검증용 URL userinfo 정규식은 `docker_service`로 옮겨
  예전 모양을 유지한다. 적대 리뷰가 찾은 회귀: Common `redact_url_password`는 scheme 앞에 글자가 붙거나(`${DB_URL:-postgres://…}`,
  `-dpostgresql://…`) scheme이 32자를 넘으면 건너뛴다 — Manager 층이 예전 URL 규칙을 한 번 더 적용해 이전 범위를 지킨다(Common 후속
  gap). `.env`를 못 읽을 때도 bytes·set 원소를 숨긴다.
- dagster-host 이미지는 Common 1.6.0 wheel 그대로다(공유 daemon·webserver 이미지 재제작·배포가 따로 필요해 별도 PR). wheel과 다른 사본
  집합 이름을 `_HOST_WHEEL_LAGS`로 바꾸고 `context.py`·`secret_scrub.py`를 더했다 — 시험은 그 사본이 wheel과 **다를** 것을 요구해,
  wheel을 올리면 목록을 비우도록 강제한다.
- frontend: UI·tokens·toast 1.6.1(제작 `ca529b50`, 카탈로그 `16147592`) — `update_frontend_artifacts.py`로 vendor·lock·원장·정책
  guard·backend 정책 checkout을 함께 바꿨다. `/auth/me` 역할을 공용 `useAdminRoles`·`hasAdminRole`로 읽는다(AC-17 — 역할이 없거나
  형식이 틀리면 최소 권한, rail은 "권한 확인 불가", 셸 위 `AdminRolesNotice`가 다시 시도를 안내). 백업 이력 목록을 공용
  `BackupHistoryTable`(Common consumers §13 Manager 대응: 열 순서·`기록됨` 상태·전체 목록 기준 신선도 `freshnessDisplay="all"`)로
  바꿨다 — 읽지 못한 manifest는 행 전체 경고 대신 상태 칸 배지·이유와 표 위 개수 한 줄로, sha256은 앞 12자 대신 화면 낭독기용 전체 값으로 보인다. 확인창을 Common `usePanelConfirm`(패널에 묶임·동시 요청 거부·`enabled=false`면
  대기 취소)으로 바꾸고 자체 `useConfirm`을 지웠다. 확인 버튼은 행동 이름(`재시작`·`중지`·`재생성`·`백업 시작`·`기본값으로 원복`)이다.
  바이트 표시를 Common `formatBytes({ base: 1024 })`로 바꿨다 — 단위 이름이 `KiB`·`MiB`·`GiB`가 되고(차트 I/O 단위 포함), 천 단위
  쉼표가 붙고, 값이 없으면 `0 B` 대신 `—`다. 수집 경보 심각도·실시간 동기화 표시를 Common `Badge` 상태 변형(`destructive-tint`·
  `warning`·`success`, `size="md"`)으로 바꿨다.
- compose·`.env.example`·`docs/prod-deployment.md` §7: concierge provider 키 암호화 key의 **정본을 루트 `.env`
  `KOR_TRAVEL_CONCIERGE_CREDENTIAL_ENCRYPTION_KEY` 하나로** 했다. compose가 저장 키를 읽거나 쓰는 세 loader(API·MCP·Dagster
  code-server — MCP `correct_place`의 행정구역 보강이 저장한 geo 키를 읽는다)의 `KTC_CREDENTIAL_ENCRYPTION_KEY`
  (`credential_key_env_name("KTC_")`)로 넘기고, alembic one-shot은 API 서비스로 `docker compose run`하므로 같은 값이다. concierge
  저장소 `.env`의 같은 이름은 덮인다. `${…:?}` 필수 값이라 비었거나 없으면 compose 해석이 멈춘다 — 예전 `:-` 기본값은 루트가 비면
  빈 값으로 concierge `.env` 값을 조용히 덮어 설정 쓰기 503이 됐다. **배포 전 n150 루트 `.env`에 key 필요.** weather의 기존
  `KOR_TRAVEL_WEATHER_CREDENTIAL_ENCRYPTION_KEY`(이미 compose 네 서비스에 전달)를 `.env.example`에 문서화했다. transport의
  `TRANSPORT_CREDENTIAL_ENCRYPTION_KEY`는 transport compose가 Manager 밖이라 두지 않았다.
- URL 비밀번호 가림: Common 1.8.1 `redact_url_password`·`SecretScrubber`만으로는 Manager 회귀 시험 다섯 입력 중 넷이 샌다 —
  `${DB_URL:-postgres://u:pw@h}`, `psql -dpostgresql://u:pw@h/db`, `1postgres://u:pw@h`,
  `connection-string-for-primary-db-postgres://u:pw@h`(scheme 앞에 영숫자·`+.-`가 붙거나 32자 초과면 건너뜀). `redis://:pw@h`만
  가려진다. #259(경계 재설계)는 되돌려져 1.8.1에 없으므로 Manager 보완 규칙(`_redact_legacy_url_password`)을 그대로 둔다.
- 미룬 것: Manager용 `alert_delivery`(DB 없는 Telegram 경로 — Common 사본 보류 결정), 백업 이력·복원 UI(Common 엔진 directory
  format·manifest v2 보류 — 목록 표만 옮겼다), dagster-host wheel 1.8.x, Python `failure_cause`·`StallPolicy`(Manager는 Common
  패키지에 의존하지 않아 사본이 더 필요 — 판정 값은 같다).

## 2026-12-17 — Common 2단계 이관(임시 통합 커밋 고정, draft)

- 기준: Common 임시 통합 브랜치 `claude/commonize-integration` 커밋 `8b0797fe`(main `f3342f8` + #228 #229 #231 #232 #235 #236 #239 #243 #249). 릴리스 전이므로 이 PR은 draft로 두고, 릴리스 커밋으로 다시 고정할 때 ready로 바꾼다.
- backend: Common #228이 Manager에서 승격한 `yaml_strict`·`secure_state_file`·`cron_period`를 `services/_common/`에 원문 그대로 옮겨 SHA-256으로 고정하고 Manager 원본 세 파일을 지웠다. 기존 일곱 사본은 `04c7ea36`과 바이트가 같아 같은 통합 커밋으로 다시 고정했다. 앱 정책 이름인 `insecure_mode_allowed`는 `services/env_flags.py`에 남겼다. 바뀐 동작: YAML 병합 키로 펼친 쌍이 10,000을 넘으면 거부, cron 식 2,000자·목록 16개를 넘으면 감시에서 빠진다.
- backend: Common #235 `dagster_tick_watch`(Manager `plane_watchdog` 원천의 순수 판정)를 사본으로 두고 `active_instigators`·`evaluate_location_stalls`·`schedules_needing_backfill`의 판정을 위임했다. 경보 문구·심각도·진단은 Manager에 남는다. Common이 유한한 양수만 받으므로 `location_tick_stall` 세 값·`schedule_no_success.cycles`·`grace_minutes`를 설정 검사에서 먼저 거부한다.
- 새 사본 네 개는 Common 1.6.0 wheel에 없어 dagster-host wheel 증명과 결박하지 않는다(`_common._NOT_IN_HOST_WHEEL`). 루트 `kor-travel-common.vendored.json`과 Common 재사용 workflow `vendored-copies-check.yml`을 더했다. 고정 커밋이 Common main에 없으므로 이 검사는 릴리스 재고정 전까지 실패한다(의도).
- 작업 기록 조각 도구를 Common `tools/fragments.py` + `fragments-check.yml`(`docs/fragments.toml` = Common 템플릿 `docker-manager.toml`)로 바꾸고 `scripts/assemble_fragments.py`·`check_fragment_policy.py`·`verify_journal.py`를 지웠다. 현재 조각 17개의 접기 결과가 옛 도구와 같았다.
- frontend: 통합 커밋에서 만든 `@kor-travel/ui`·`tokens`·`toast` 1.4.0 tgz를 vendor했다(버전 문자열은 같고 integrity가 다르다). `lib/errors.ts`를 Common `createErrorHumanizer` + Manager 코드·상태 사전으로, `ApiError` 본문 해석을 `errorFactsFromBody`로, `InlineError`를 Common `inline-error`로, 패널 새로고침 버튼 세 개를 `refresh-button`으로 바꿨다. 서버 메시지가 있는 401·403의 안내는 상태 문구 대신 "아래 원문을 확인하세요"가 된다.
- 옮기지 않은 것: `formatBytes`(Common은 SI 1000 단위, Manager는 Docker 메모리 한도와 같은 1024 단위), `useConfirm`(패널에 묶이고 동시 요청을 거부하는 모드가 Common에 없다), 백업 이력·복원 UI(Common 표는 1000 단위 크기·주어진 목록 기준 신선도·엔진 v1 manifest를 전제한다 — 백업 엔진 사본 채택과 함께 옮긴다), 상단 막대 새로고침(반응형 라벨 숨김 클래스).
- 다음: Common 릴리스가 나오면 Python 사본·vendored 매니페스트·workflow ref·tgz를 릴리스 커밋으로 다시 고정하고 dagster-host wheel을 올려 `_NOT_IN_HOST_WHEEL`을 비운 뒤 ready로 바꾼다.
