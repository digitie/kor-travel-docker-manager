# 공용 Dagster storage 보존 정리

2026-11-24 소유자 결정(ADR-66), 2026-12-12 소유자 결정으로 창 단축(SUCCESS 90→30일, FAILURE·CANCELED 180→90일, 두 plane — §6). 두 plane(n150·odroid)의 공용 Dagster storage(`dagster_shared`)에서 오래된 run·event_log와
멈춘 instigator의 tick을 Manager가 주 1회 지운다. 설정은 두 plane 공통이다.

배경: Dagster의 `retention`(`config/dagster-shared/dagster.yaml`)은 **RUNNING instigator의 tick만** 그 instigator의 다음 tick에서
지운다. run·event_log에는 보존 설정이 없고, 멈췄거나 workspace에서 빠진 instigator의 tick은 아무도 지우지 않는다. 2026-11-23
수집 실패 감사 §1.4: n150 event_logs 2.0 GB·job_ticks 1.1 GB가 무기한 증가.

## 1. 무엇을 지우나

| 대상 | 조건(설정 키) | 함께 지우는 것 |
|---|---|---|
| SUCCESS run | 마지막 갱신(`runs.update_timestamp`)이 30일 전(`runs.success_days`) | 그 run의 event_logs, run_tags(FK cascade), asset_event_tags, asset_check_executions |
| FAILURE·CANCELED run | 90일 전(`runs.failure_days`) | 같음 |
| 멈춘 instigator의 tick | instigator가 RUNNING이 아니고(STOPPED·행 없음·14일 안에 갱신되지 않은 DECLARED_IN_CODE) 14일(`ticks.stopped_instigator_days`) 안에 tick이 없는 selector의, 14일보다 오래된 tick | — |

**지우지 않는 run**(나이가 넘어도):

- 진행 중·대기 상태(QUEUED·NOT_STARTED·STARTING·STARTED·CANCELING·MANAGED) — 종료 상태만 지운다.
- 자산 상태를 쥔 run: `asset_keys.last_run_id`가 가리키는 run, 자산의 (asset_key, event 종류, partition)별 **최신** event를 가진
  run, asset check (asset_key, check_name, partition)별 최신 실행의 run. 지우면 자산 카탈로그·partition 상태가 바뀐다.
- 아직 있는 backfill(`bulk_actions`)의 run, concurrency slot·대기 step을 쥔 run.
- job별(같은 `pipeline_name`·같은 `.dagster/repository` tag) **가장 최근 SUCCESS run**(2026-12-12 — 월 1회 job의 "마지막 성공"을
  watchdog·테넌트 판정이 읽는다, §6).
- **계보 묶음은 통째로만 지운다.** Dagster는 재실행·자동 재시도 run에 `dagster/root_run_id`(모든 후손)·`dagster/parent_run_id`
  (직계)를 단다. 묶음(키 = root tag 또는 자기 run_id)의 run이 하나라도 위 이유나 나이로 남아야 하면 묶음 전체를 남긴다 — 남는
  run의 조상이 지워지면 FROM_FAILURE 재실행이 `DagsterRunNotFoundError`로, run group 조회가 예외로 깨진다. 상태가 섞인 묶음(실패
  root + 성공 재실행)은 모든 run이 각자의 보존 일수를 넘겨야 지운다.

배치는 계보 묶음 단위다(`batch.runs` = 묶음 수, 대개 run 하나짜리). 정리 시작 뒤 누가 보존 일수를 넘은 run을 재실행하면 그 새 자식은
판정 snapshot에 없어 조상이 지워질 수 있다(일요일 06시대·보존 일수를 넘은 run 재실행 — 받아들인 경합).

DECLARED_IN_CODE 행은 workspace에 있고 code 기본값으로 도는 instigator다 — Dagster scheduler는 돌지 않는 것을 지우고 남은 것을
갱신한다. 14일 안에 갱신된 DECLARED_IN_CODE는 살아 있는 것으로 보고 손대지 않는다(n150의 5개는 10-14 weather·transport가 odroid로
옮기기 전 행이다).

RUNNING instigator의 tick은 손대지 않는다 — Dagster가 자기 tick 때 보존 설정대로 지운다(월 1회 schedule처럼 14일 안에 tick이
없어도 다음 tick에 지운다). selector가 NULL인 옛 형식 tick은 세기만 하고 지우지 않는다(두 호스트 0행).

## 2. 왜 Dagster `delete_run`이 아닌가

Dagster 1.13.24의 `DagsterInstance.delete_run(run_id)`은 `runs` 행 삭제(run_tags는 FK cascade)와 `delete_events`(그 run의
event_logs, materialization·observation event의 asset_event_tags 삭제, concurrency slot 해제)를 각자 연결로 부른다. 정리 job은
**같은 표들을** 한 문장(data-modifying CTE, 같은 snapshot)의 한 트랜잭션으로 지우고 넷을 더한다.

1. 배치·timeout: 계보 묶음 200개(설정)를 한 트랜잭션으로, `statement_timeout`·`lock_timeout`을 건다. `delete_run`은 run마다
   연결 셋이고 timeout을 걸 수 없다.
2. 자산 상태 보존: `delete_run`은 자산의 최신 event까지 지운다. 위 보호 규칙이 그런 run을 남긴다.
3. `asset_check_executions`: `delete_run`은 남겨 고아가 된다. 정리 job은 함께 지운다.
4. 계보: `delete_run`은 한 run만 지워 남는 재실행의 조상을 끊을 수 있다. 정리 job은 묶음째로만 지운다.

concurrency slot·대기 step은 해제 대신 그것을 쥔 run을 지우지 않는다(종료 run이면 Dagster가 이미 풀었어야 한다).

정리 job은 Dagster를 import하지 않는다. 그래서 schema가 검토한 판(Dagster 1.13.24, alembic head `29b539ebc72a`)일 때만 돈다 —
다르면 아무것도 지우지 않고 실패한다. 실행 중에 storage migrate가 Dagster를 올려도 멈추도록 쓰기 배치마다 같은 트랜잭션 안에서
schema 판을 다시 본다(`DO` 블록이 다르면 예외 → 그 배치 rollback). host 이미지의 Dagster 핀을 올리면 `test_pinned_dagster_version_matches_the_host_image`가
SQL 재검토를 요구한다. 손대지 않는 표: `snapshots`(job·실행 계획 snapshot — `delete_run`도 남긴다, 두 호스트 12행), `jobs`·
`instigators`·`asset_keys`·`kvs`·`daemon_heartbeats`.

시각: `runs.update_timestamp`·`job_ticks.timestamp`는 Dagster가 UTC naive로 쓴다. 경계는 `now() AT TIME ZONE 'UTC'`에서 뺀다.
최신 run·tick 시각이 UTC 지금보다 한 시간 넘게 앞서면(시각이 UTC가 아니다) 지우지 않는다.

## 3. 실행

- 모듈: `backend/src/kor_travel_docker_manager/dagster_storage_retention.py`, 설정: `config/dagster-storage-retention.yml`(모든 키 필수).
- 접근: 백업·수집 감시와 같은 길 — `docker exec … psql`(공용 PG 컨테이너 안 local socket, `POSTGRES_USER`). 비밀번호·DSN을 읽지
  않는다. 각 호스트가 자기 plane의 storage만 본다.
- 주기: systemd timer `ktdm-dagster-storage-retention.timer` — 일요일 06:10 KST(+최대 10분). 두 호스트 14일 실측에서 run 부하가
  낮은 시각이다(n150 06시 대 7.9 run-시간, odroid 37.4 — 하루 중 낮은 쪽). 공용 Dagster 밖이라 plane이 멈춰도 돈다.
- 순서: tick → SUCCESS → FAILURE → CANCELED. 배치가 가득 차면 `batch.pause_seconds` 쉬고 다음 배치. 한 번 실행은
  `timeouts.max_runtime_seconds`(45분)에서 멈추고 남은 것은 다음 주에 이어 지운다(`budget_exhausted: true`, 실패 아님).
- 배치가 실패하면(lock·statement timeout 등) 그 자리에서 멈추고 exit 1. 이미 커밋한 배치는 그대로이고 summary의 `deleted`에
  그 양이 남는다. tick 배치는 지우는 문장 안에서 조건(RUNNING·살아 있는 DECLARED_IN_CODE·최근 tick)을 다시 본다 — 그 문장의
  snapshot 기준이라 같은 순간에 켜진 instigator와의 경합은 남는다(지워지는 것은 14일 넘은 tick뿐이다).
- 겹침: 같은 호스트에서 정리끼리는 `/run/lock/kor-travel-docker-manager/dagster-storage-retention.lock`(tmpfiles.d가 부팅 때 root
  0700으로 만드는 디렉터리)으로 막는다. 다른 정리가 돌고 있으면 `ok: false, state: already_running`, exit 1. root로만 돈다.
  배포 lock(G)은 잡지 않는다 — 한 시간 가까이 배포를 막지 않으려고. 배포·storage migrate와 겹치면 `lock_timeout`(5초)이 그 배치를
  실패시킨다(우리 배치가 lock을 쥔 동안 migrate의 DDL은 최대 statement 60초 기다린다).
- lock 디렉터리는 tmpfiles.d(trusted installer가 설치)가 만든다 — 없으면 열기가 실패해 exit 1로 끝난다(아무것도 지우지 않는다).
- 설정 파일 자리: 설치본은 wheel이라 trusted 설치 root(`/opt/kor-travel-docker-manager`)의 `config/`를 읽는다(개발 checkout은 저장소 root).
- dry-run의 run 집계는 지울 run 전부를 한 읽기 전용 문장으로 세므로 상한이 따로다(`timeouts.plan_statement_seconds` 600초 —
  2026-11-24 30일 가정 실측(계보 묶음 판정 포함): n150 2.5만 run 14초, odroid 5.4천 run 55초). apply의 배치는 계보 묶음 200개씩이라 60초 상한 안이다.
- 출력: JSON 한 줄씩 — 배치마다 `{"event": "batch", "phase": …}`, 끝에 `{"event": "summary", …}`. journal에 남는다.
- schema 재확인은 쓰기 트랜잭션의 첫 문장이라, 그것과 DELETE 문장 사이(밀리초)에 storage migrate가 commit하는 경합은 남는다.
- 성능 관찰: 보호로 남는 계보 묶음이 쌓이면 배치마다 씨앗을 다시 훑는다. 첫 실제 run 삭제(30/90일 설정이 설치된 뒤 첫 일요일 — §6) 뒤 배치 `elapsed`를
  보고 60초 상한에 다가가면 씨앗 범위를 좁힌다.
- 디스크: PostgreSQL은 지운 행의 자리를 autovacuum 뒤 재사용한다. 파일 크기를 줄이지는 않는다(VACUUM FULL은 하지 않는다).
  run별 compute log·artifact 파일은 DB 밖이라 이 job이 지우지 않는다(code-server별 compute-log 정리, `dagster-progress-logging.md`).
- 지운 run의 경계: run_key로 중복을 막는 sensor는 지운 run의 key를 다시 낼 수 있다(`delete_run`과 같다). 테넌트가 보존 일수(30일) 넘게 열어 둔
  작업의 run id를 들고 있다면 그 run을 못 찾는다(예: Map reconcile의 `run_missing`) — 정상 상태에서는 생기지 않는다.

```sh
# dry-run(읽기 전용 트랜잭션, 지울 양만 센다)
sudo /opt/kor-travel-docker-manager/backend/.venv/bin/python -I -m kor_travel_docker_manager.dagster_storage_retention
# 한 번 실행
sudo /opt/kor-travel-docker-manager/backend/.venv/bin/python -I -m kor_travel_docker_manager.dagster_storage_retention --apply
# timer 설치(설치한 release의 deploy/systemd 두 파일)
sudo install -o root -g root -m 0644 \
  /opt/kor-travel-docker-manager/deploy/systemd/ktdm-dagster-storage-retention.{service,timer} /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now ktdm-dagster-storage-retention.timer
```

## 4. 첫 실행 예상량(2026-11-24 읽기 전용 실측 — 90/180일 기준, 30/90일로 바꾼 뒤는 §6)

| | n150 | odroid |
|---|---|---|
| 가장 오래된 run | 2026-09-30(공용 storage 시작) | 2026-10-14 |
| 지울 run(90/180일) | **0** — 첫 SUCCESS 삭제는 2026-12-29 무렵 | **0** — 2027-01-12 무렵 |
| 멈춘 instigator tick | **70,576행**, 41 selector(행 없음 35·12,249행, DECLARED_IN_CODE 5·48,548행, STOPPED 1·9,779행) | **326행**, 4 selector(행 없음 3·325행, STOPPED 1·1행 — 그날 멈춘 월 1회 schedule) |
| 건드리지 않는 RUNNING schedule의 14일 넘은 tick | 14행(월 1회 schedule 14개) | 0(오전 측정의 1개는 그 뒤 STOPPED) |
| 정상 상태 주간 run 삭제 | 약 1만 run·19만 event_log 행(하루 약 1,450 run, run당 event 약 19행) | 약 5천 run·10만 event_log 행(하루 약 750 run) |

storage 크기(같은 날): n150 event_logs 2,040 MB·job_ticks 1,093 MB·run_tags 233 MB·runs 136 MB, odroid event_logs 858 MB·
job_ticks 184 MB. 두 호스트 모두 partition 있는 asset event·asset check 실행·backfill은 0행이다.

## 5. 시험

- `backend/tests/test_dagster_storage_retention.py`: 설정 검증, dry-run이 읽기만 하는지, 배치·쉼·시간 상한, schema·시각 사전 확인,
  배치 실패 시 멈춤, selector 검증, SQL이 run 키 표를 빠짐없이 다루는지.
- `backend/tests/test_dagster_storage_retention_integration.py`: 실제 공용 PG·Dagster 1.13.24 storage(정본 compose의 db-init·storage
  migrate)에 Dagster API로 run·event·materialization·observation·partition·instigator·tick을 만들고 정리 — 보호마다 **그 보호
  하나로만** 남는 run을 두어(최신 observation, partition별 최신, last_run_id, check 최신, backfill, slot, 대기 step, 계보 ①②) 보호를
  하나 빼면 실패한다. 고아 0(계보 tag 포함), 정리 뒤 Dagster가 run·로그·최신 materialization·partition·run group·tick을 그대로
  읽는지, dry-run 무변경·apply와 같은 수, 두 번째 apply 0. gate는 `KTDM_REQUIRE_DOCKER_INTEGRATION` — **CI에는 fixture 이미지가
  없어 skip된다. 이 SQL을 바꾸면 `KTDM_REQUIRE_DOCKER_INTEGRATION=1` 실행 결과를 PR에 붙인다.**

## 6. 2026-12-12 창 단축 — SUCCESS 30일, FAILURE·CANCELED 90일(소유자 결정, 두 plane)

**결정.** 2026-12-12 소유자가 SUCCESS 30일, FAILURE·CANCELED 90일을 승인했다(ADR-66 정정). 설정 파일 하나를 **n150과 odroid가 함께**
쓴다 — 두 plane 모두 다음 Manager 설치 뒤 첫 일요일 timer부터 이 일수로 지운다.

**왜.** n150 `dagster_shared` 실측(2026-12-11, 읽기 전용): `runs` 99,889행(가장 오래된 run 2026-09-30 — 90일 창이라 아직 한 건도
지우지 않았다), `event_logs` 2.2 GB, `run_tags` 300 MB. 하루 약 1,450 run이 쌓인다. 90일 창의 정상 상태는 약 13만 run이다.

비용이 run 수에 비례하는 읽기가 있다. Dagster의 태그·커서 조회
`SELECT … FROM runs JOIN run_tags ON … key = $1 AND value = $2 WHERE runs.id > (커서 run의 id) ORDER BY runs.id LIMIT $4`가
n150 `pg_stat_statements`(11-15 뒤) 7만 회·평균 116 ms·합계 8,192초로 `dagster_shared` 3위다. PG 로그의 1초 넘는 표본 72건은
전부 `dagster/code_location = kortravelmap.dagster.definitions`였다(호출자는 Map 쪽 sensor). 계획은 그 태그를 단 run **전부**
(1.8만 행)를 `idx_run_tags`로 읽고 run마다 `runs_run_id_key`를 찾은 뒤 커서로 거른다 — 커서가 최근이어도 같은 일을 한다
(운영 EXPLAIN ANALYZE 94~96 ms, shared hit 83.7천 블록).

**커서가 범위를 좁히지 못하는 진짜 원인은 계획기의 오추정이다.** `idx_run_tags` 조건의 행 수를 **1,435로 추정하고 실제는 18,214**다
(key와 value를 독립으로 보고 선택도를 곱한다 — `dagster/code_location`인 행의 value는 6개뿐인데 그 상관을 모른다). 몇 행이면
"태그 행을 다 읽고 run을 찾는" nested loop가 싸 보인다. 추정이 맞으면 `runs_pkey`로 커서 뒤부터 오름차순으로 읽다 LIMIT에서 멈추는
계획이 이긴다(커서는 대개 최근이라 몇 십 행). 고치는 길은 `run_tags(key, value)`의 확장 통계(`CREATE STATISTICS … (mcv)`)나 호출자
(Map sensor)의 질의 형태다 — Dagster 소유 표에 통계 객체를 더하는 것과 Map 질의는 이 PR 밖 후속이다(`docs/tasks.md`). 보존 창 단축은
그 비용의 크기(태그를 단 run 수)를 줄일 뿐이다.

**재현(로컬 PG18 tmpfs, 운영과 같은 `runs`·`run_tags`·`event_logs` 인덱스, run당 태그 11개).** 버퍼는 결정적이고 Map run 수에 비례한다
(측정 3점에서 Map run 하나당 약 4.75 블록). 시간은 같은 WSL 호스트에서 다른 작업과 겹쳐 흔들린다(같은 표 두 번 p50 124 → 196 ms).

| 창 | Map run | shared 블록 | p50 / p95 (50회) |
| --- | --- | --- | --- |
| 지금(73일, 측정) | 1.8만 | 85.6천 | 124~196 / 166~250 ms |
| **30일 정상 상태(n150 실측 Map 30일 10,460 run, 비례 환산)** | 1.05만 | **약 49.7천(약 −42%)** | (측정 안 함) |
| 90일 정상 상태(같은 비율 × 3, 비례 환산) | 3.14만 | 약 149천(약 +74%) | (측정 안 함) |
| 참고 측정: Map 0.78만(전체 비율로 만든 30일 표) | 0.78만 | 37.2천 | 86 / 103 ms |

처음 표의 "30일 −57%"는 Map 비율을 전체 기간 평균(18%)으로 만든 표라 과대였다 — 최근 30일 Map은 22%(10,460 / 46,656)다.

**보호 하나를 더했다 — job별 최신 SUCCESS run.** 같은 `pipeline_name`·같은 repository(`.dagster/repository` tag)에서 가장 최근의
SUCCESS run은 나이와 무관하게 남긴다(§1 "지우지 않는 run"). 30일 창이 월 1회 job의 주기보다 짧아져 생긴 문제를 막는다.
비용(로컬 PG18, 10만 run·run당 event 19행, 배치 200묶음 3회): 배치 126~223 ms → 118~149 ms(같은 수준), dry-run 전체 집계 2.4~2.7초 →
4.2~4.9초. 같은 job의 더 새 SUCCESS를 `idx_runs_by_job`으로 찾아 첫 하나에서 멈추는 형태다(전체 DISTINCT ON은 배치마다 runs heap을 다
읽어 약 5배 느렸다). 측정 중 이 문장의 비용 추정이 JIT 문턱을 넘어 **JIT 컴파일만 약 1초**(배치 약 1.9~2.2초)였다 — odroid는 서버
`jit`이 on이므로 정리 job의 트랜잭션에 `SET LOCAL jit = off`를 넣었다(n150은 ADR-72로 서버 전체 off). 시험: 실제 Dagster 1.13.24 storage
통합 시험(`KTDM_REQUIRE_DOCKER_INTEGRATION=1`)에 월 1회 job 사례를 더해 통과, 보호를 빼면 `eligible 10 == 9`로 실패함을 확인했다.

- **plane watchdog `schedule_no_success`**(`plane_watchdog.py`, 창 = cycles 3 × 최대 간격 + grace, 간격은 cron과 `schedule_overrides` 중 긴 쪽 — 월 1회면 약 93일): 이번 달 run이
  한 번 실패하면 창 안 성공이 30일 넘은 지난달 run뿐인데 그것이 지워져 **한 번의 실패로 critical**이 났다(적대 리뷰 재현 —
  transport `public_parking_reference_job`). 보호 뒤 지난달 성공이 남아 창 안에 있다. 세 번 연속 실패하면 최신 성공이 93일 밖이라 그때는 정상적으로 경보한다.
- **Map MOIS 연속 degraded 판정**(`_degraded_full_run_since_last_complete`): 최신부터 직전 "완료" 전체 run까지 거슬러 본다. 직전 완료 run이
  그 job의 최신 SUCCESS면 보호로 남는다. 다만 그 사이에 같은 job의 **전체가 아닌** SUCCESS run이 끼면 최신 SUCCESS는 그 run이고 직전 완료
  전체 run은 30일 뒤 지워질 수 있다 — 그러면 판정이 "완료 run 못 찾음 → degraded 아님"으로 열린다. 테넌트 후속(Map): 판정 기준을 Map DB에
  남기거나, 못 찾을 때 닫힌 쪽으로.
- **Map feature operation sensor의 커서 anchor**(`feature_operation_sensors._dagster_run_page`): watermark run이 지워지면
  `FeatureOperationObservationError`. watermark는 sensor가 따라가는 최신 Map run(분 단위로 앞으로 간다)이라 정상 상태에서는 며칠 안의 run이고,
  최신 SUCCESS 보호와 무관하게 남는다. sensor가 30일 넘게 멈춘 뒤 재개하면 anchor가 지워져 있을 수 있다(90일 창에서도 같은 성질, 기간만 다르다).
  테넌트 후속(Map): anchor가 없을 때 watermark를 다시 잡는 복구.

**값.** SUCCESS 30일, FAILURE·CANCELED 90일. 30일은 Dagster UI에서 한 달 치 실행 이력을 남기고, 실패는 원인 조사에 석 달을 둔다.
보호 규칙(자산 최신 event·backfill·계보 묶음·job별 최신 SUCCESS)으로 자산 카탈로그·partition 상태와 "마지막 성공"은 창과 무관하다.
주기(주 1회)·배치·시간 상한은 그대로다.

**첫 실행 예상량(2026-12-12 읽기 전용).**

| | n150 | odroid |
| --- | --- | --- |
| 가장 오래된 run | 2026-09-30 | 2026-10-14 |
| SUCCESS 30일 넘음 | 약 5~6만 run(2026-12-13 기준 11-13 이전) | **14,321 run**(전체 40,363 중) |
| FAILURE·CANCELED 90일 넘음 | 0(첫 삭제 2026-12-29 무렵) | 0(첫 삭제 2027-01-12 무렵, 30일 넘은 것은 4,641) |
| event_log | run당 약 19행 → 약 100만 행 | run당 약 25행 → 약 35만 행(event_logs 1.39 GB 중) |

보호(job별 최신 SUCCESS 등)로 남는 run이 빠지므로 실제 수는 조금 적다. 배치는 계보 묶음 200개·45분 상한이라 n150 첫 회는
`budget_exhausted: true`로 다음 주에 이어 지울 수 있다(실패 아님). 지운 자리는 autovacuum 뒤 재사용되고 파일은 줄지 않는다(§3).
첫 apply 전 각 호스트에서 dry-run으로 양을 확인한다(`… dagster_storage_retention`, `--apply` 없이).

**잃는 것.** 30일 넘은 SUCCESS run(job별 최신 하나 제외)의 로그·event를 UI에서 볼 수 없다(compute log 파일은 code-server별 정리 몫).
run_key로 중복을 막는 sensor가 지운 run의 key를 다시 낼 수 있는 창이 90일에서 30일로 짧아진다(§3 마지막 항목) — 테넌트 sensor가 30일 넘은
run_key를 다시 내는지는 이 작업에서 확인하지 않았다(테넌트 저장소 몫).
