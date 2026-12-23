# 공용 Dagster 실행 한도와 큐 확인 주기

## 목적과 범위

> 2026-10-22: 소유자 지시로 `max_concurrent_runs`를 2에서 **6**으로 올렸다(n150 Map 전체 feature 적재). 아래 2는 그 전 기록이다.

공용 instance의 `concurrency.runs.max_concurrent_runs`를 12에서 2로,
공식 `run_queue.dequeue_interval_seconds`를 기본 5초에서 명시적 30초로 바꾼다.
새 dispatch의 동시 부하와 큐 확인 빈도를 줄이는 설정이다. 이미 실행 중인 run을
취소하거나 중지하지 않고, scheduler·sensor의 평가나 QUEUED 생성도 막지 않는다.

Geo 등 각 location·run group의 tag 상한, pool 제한, 업무 cron, monitor·heartbeat·
healthcheck와 이미지·CLI는 보존한다. 개별 tag 상한이 전역 2보다 높아도 유효하다.
실제 dispatch는 전역 한도와 해당 tag 제한을 함께 만족해야 한다.

## 구현·검증 계획

공용 `config/dagster-shared/dagster.yaml`의 두 scalar만 바꾸고, 원본 바이트의
SHA256 앞 16자를 기존 Compose instance digest anchor 한 곳에 갱신한다.
새 렌더러는 만들지 않으며 기존 `test_workspace_digest_validate.py`의 파일 해시
검증과 모든 소비자 같은 digest 검증을 그대로 사용한다.

회귀는 두 값, 개별 상한의 양의 정수 유효성, 전역보다 높은 tag 상한 조합,
그 밖의 instance 설정과 Compose 모델 보존을 확인한다. 테스트 전용 통합
Docker·DB fixture와 운영 접근은 이 source 작업에서 실행하지 않는다.

## 적용과 한계

현재 운영 instance YAML과 이 저장소 YAML이 전체 동일하다고 가정하지 않는다.
운영 적용자는 실제 원본의 두 scalar만 변경하고 그 결과의 digest를 별도로
계산해야 한다. 이후 같은 구성·부하의 CPU·대기 지연을 측정해야 하며, 설정
구현만으로 CPU 개선이나 backlog 해소를 주장하지 않는다. 대기 중인 run의
시작 확인은 최대 한 polling 간격만큼 늦어질 수 있고, 전역 슬롯이 부족하면
더 오래 대기한다.

이 PR514는 Common 소비자 PR513과 별도다. source 구현과 관련 단위 회귀는
완료했으며 운영 측정은 하지 않았다.

## 실제 source 검증

- 새 정책 테스트는 변경 전 `12 != 2`로 실패했고, 변경 뒤 관련 4개 파일
  130개 테스트가 44.71초에 통과했다. Ruff와 diff 공백 검사도 통과했다.
- 별도 전체 모델 대조에서 instance는 두 scalar 이외 동일하고 모든 tag
  상한이 동일하다. Compose는 기존 raw 파일 SHA256 앞 16자 anchor를
  `344105d5c06a22d3`로 변경한 효과만 있으며, 7개 소비자가 같은 값을 받는다.
- `max_concurrent_runs`보다 큰 tag 상한은 오류가 아니다. 전역 상한과
  독립적인 양의 정수인지 검사하고, 실제로 더 큰 tag 상한이 남아 있는지
  회귀로 확인했다.
- 전체 backend suite·frontend·실제 SDK/DB/Docker·운영 실행은 이 작업에서
  재실행하지 않았다. frontend tree는 기준 main과 같고 CI 결과는 별도로
  확인한다. 운영 CPU·backlog·공정성 효과는 아직 미검증이다.

## 기존 instance snapshot 회귀 정산

최초 최종6f419f7 CI는 1FAIL/3049PASS/39SKIP이었다. 유일 실패는 NH-4의
`test_instance_bytes_unchanged`가 이전 정책 원문 SHA7925…를 고정했던 것이다.
이번 두 scalar 변경 뒤 원문 SHA3441…로 snapshot을 갱신하고 검사 이름·설명을
현재 범위에 맞췄다. 원문 전체 SHA 검증은 그대로 유지한다. 제품 config·Compose는
6f419f7과 byte 동일하다. 관련 host/workspace/digest/config 59개 테스트와 Ruff가
통과했으며 이전 CI 실패는 보존한다. 새 전체 CI 결과는 별도 판정한다.


## PR513 최신 feature 통합

최종513 f72e49를 ordinary merge해 Common92d 정식 wholewheel과 content tag73c를
동시에 보존한다. PR514의 정책 두 scalar와 raw source SHA/digest7소비자는 기존24e3과 같다.
cAdvisor는 최신 main #517의 기본15초/env 덮어쓰기·14제외·단일flags다.
base는 main이며 PR513이 먼저 merge되어야 한다. 이 문서의 과거 '별도'는 정책 변경의
책임범위가 별도라는 뜻이다. source branch는 이제513 제품을 포함하며 먼저 merge하지 않는다.
실제 운영 원본463c 또는 Geo override를 source 정본으로 덮는 작업은 하지 않았다.

## 2026-10-18 최신 main513 정합

앞 절의 Common92d/tag73c·PR513 선행 미완료는 당시 통합 이력이다. 현재는 PR513이
main0f0b4f1에 머지되어 선행을 충족했다. 최신 Common ff849ea wholewheel·두 공식 CLI·
host tag930a44266e814ab6·Weather 주소5env 전달을 main과 byte 동일하게 보존한다.
main 대비 제품 차이는 기존 두 scalar·instance digest7개 소비자와 회귀뿐이다.

별도 소유 mirror/sterile env에서 관련5모듈70PASS·실제 Compose 렌더11건 제외,
Ruff/diff PASS를 확인했다. 원130/59·과거 CI 수치는 해당 이전 검증의 기록이며 합산하지 않는다.
새 integration head의 독립2리뷰·CI와 실제 daemon dispatch·CPU/대기 수용은 별도다.
운영 RC20b 및 e02 후보를 변경하거나 이미 채택된 정책을 다시 적용하지 않았다.

## 2026-12-11 — 큐 확인 15초 + launch thread 2개

**실측(odroid 공용 instance, 읽기 전용, 최근 48시간 run 1,698개).** `event_logs`의 `PIPELINE_ENQUEUED`→`PIPELINE_STARTING`(큐 대기)과
`PIPELINE_STARTING`→`PIPELINE_START`(launch·run worker 기동), 같은 run의 `Started process for run` engine event(StartRun 응답)로 쟀다.

| location | run | 큐 대기 p50 / p90 | launch p50 / p90 |
| --- | --- | --- | --- |
| geo | 115 | 212초 / 2,850초 | 27초 / 90초 |
| transport | 768 | 71초 / 449초 | 45초 / 72초 |
| weather | 815 | 224초 / 2,728초 | 70초 / 89초 |
| 전체 | 1,698 | 133초 / 2,091초 | 56초 / 85초 |

- StartRun(STARTING → "Started process") p50 **25초**, p90 39초, 최대 598초.
- 연속한 두 `PIPELINE_STARTING`의 간격은 한 번도 10초 밑이 아니었다(10~60초 575번, 60~120초 592번) — 같은 확인에서 꺼낸 run도
  앞 run의 StartRun이 끝나야 다음이 나간다(`dequeue_use_threads` 기본 false, `_dequeue_runs_iter_loop`).
- 분 단위 표본으로 전역 5가 다 찬 시간 34.3%, weather location 상한이 찬 시간 16.9%, transport 3.2%, 평균 동시 run 3.99.

**판단.** 큐 대기의 긴 꼬리(p90 35분 안팎)는 **자리 부족**이다 — 전역 상한을 올리는 것은 ADR-69(6으로 올렸다 되돌림)가 이미 실패를
보였으므로 손대지 않는다. 줄일 수 있는 것은 자리와 무관한 두 몫이다.

1. `dequeue_interval_seconds` 30 → **15**: 자리가 난 뒤 다음 확인까지 평균 15초 → 7.5초. 확인 한 번은 진행 중·대기 run 조회 몇 개라
   공용 PG·daemon 비용이 작다(2026-10의 30초는 dispatch 부하를 줄이려던 것이고, 동시 run 수는 상한이 정한다).
2. `dequeue_use_threads: true`, `dequeue_num_workers: 2`: 같은 확인에서 꺼낸 run의 StartRun을 둘씩 함께 보낸다. 꺼낼 run은 thread에
   넘기기 전에 전역·tag 상한으로 한 번에 정해지므로(`_get_runs_to_dequeue`) 동시 run 수는 바뀌지 않는다. 2로 묶는 것은 4코어
   호스트에서 run 프로세스 spawn(Python import)이 한꺼번에 몰리지 않게 하려는 것이다. 확인 한 번은 여전히 마지막 StartRun이 끝날 때까지
   기다린다(`as_completed`).

StartRun 예산(proxy 300 < daemon 360 < 시작 감시 600)과 재제출 횟수·간격, 전역·tag 상한은 그대로다. Dagster 1.13.24로 이 YAML을
`dagster_instance_config`에 넣어 세 키가 schema를 통과함을 확인했다(로컬 `python:3.12-slim` + `dagster==1.13.24`).

**기대·확인.** 기대: 둘 이상 꺼낸 확인에서 둘째 run의 대기가 StartRun 한 번(p50 25초)만큼, 모든 run의 대기가 평균 7.5초 준다. 자리가
없어서 기다린 시간은 줄지 않는다. 적용 뒤 48시간, 적용 전 같은 길이 구간과 같은 질의로 비교한다.

- 큐 대기 p50·p90, launch p50, StartRun(STARTING → "Started process") p50·p90.
- 한 번의 확인에서 run을 둘 이상 꺼낸 횟수 — 연속 `PIPELINE_STARTING` 간격 2초 미만 묶음 수(전에는 10초 미만이 0건이었다). daemon 로그의
  "Launched N runs."에서 N ≥ 2인 줄 수로도 센다.
- **중복 기동 신호**: StartRun 재제출 수(daemon 로그 `DagsterUserCodeUnreachableError`·"Retrying"과 run의 같은 STARTING 반복), code-server
  로그의 "unexpectedly exited with code 0"와 "Ignoring a duplicate run" 실패 수, transport `CollectionLeaseLost` 수. 이 경로는 StartRun
  예산이 막는 것이 전제다 — thread 2개가 같은 weather code-server에 StartRun을 동시에 보내면 그 code-server의 자식 spawn이 겹쳐 StartRun이
  길어질 수 있다. 같은 location에 2초 안에 STARTING이 둘인 경우의 StartRun 시간을 따로 본다.
- 호스트 load, daemon heartbeat(`liveness-check`) 실패 수.

**되돌림.** 위 중복 기동 신호가 하나라도 늘거나 StartRun p90이 나빠지면 `dequeue_use_threads: false`와 `dequeue_num_workers` 줄 삭제,
`dequeue_interval_seconds: 30`으로 **셋 다** 되돌린다(이 절 이전 상태). 되돌림도 digest가 바뀌므로 같은 적용 절차다.

**적용 — 선행 조건(게이트).** 이 PR의 렌더는 main의 최신 기본 YAML 위에 있다. 그래서 수렴하면 이 PR의 세 키만 바뀌는 것이 아니다. 같은
수렴에 이미 main에 있는 다음 두 가지가 함께 따라온다.

- **transport `run_group=highway` 상한 제거와 plane watchdog의 `realtime_collection_job` 전환**(#682). 2026-12-11 odroid는 아직 transport
  `b027d4aa`를 돌리고, 거기서는 `highway_collection_job`·`highway_retention_job`이 `run_group=highway`를 단다. 그 상태로 수렴하면 두 job이
  상한 1 없이 겹쳐 돈다. 그러므로 **odroid 수렴은 transport #366·#367이 odroid에 배포된 뒤에만** 한다. n150도 그 transport보다 옛 것을
  돌리면 같은 조건이다.
- Map 운영 경고 logger 셋(`kortravelmap.client` 등, 2026-12-04). n150에만 의미가 있고 odroid에서는 무해하다.

**적용 — 절차(소유자·Codex).**

1. `ktdctl dagster-instance-config prepare` 뒤 `show --json`으로 새 파일을 확인하고, `dagster-plane converge --dry-run`이 보여 주는
   **현재 마운트 파일 대비 diff를 검토**한다. odroid 2026-12-11 기준 예상 diff는 `highway` 상한 3줄 삭제, `run_queue` 세 키, logger 3개, 그리고 #686의
   `retention.sensor.purge_after_days.failure: 14`(30에서)다. **#686이 함께 설치된 뒤 수렴한다** — #684만 담은 release로 먼저 수렴하면
   #686 설치 뒤 digest가 다시 바뀌어 daemon·webserver를 한 번 더 재생성한다.
   odroid의 weather location 4·`external_weather` 2·batch 3은 `hosts.odroid` override가 그대로 유지한다.
2. `dagster-plane converge --confirm`. 다시 만드는 것은 **daemon·webserver 둘**이다. queue 설정은 daemon만 읽는다. code-server는 다시
   만들 필요가 없다(`docs/prod-deployment.md` §8.2).
3. **odroid의 두 번째 정본.** 호스트 compose(`/opt/kor-travel-odroid/compose.yml`)도 daemon·webserver를 정의한다. 거기서는 **호스트 파일**
   `/opt/kor-travel-odroid/config/dagster-shared/dagster.yaml`을 마운트한다(`docs/cpu-weights.md` §4-3). 2026-12-11 그 파일은
   `dequeue_interval_seconds: 30`, `max_user_code_failure_retries: 3`, `highway` 상한을 담은 옛 내용이다. 지금 컨테이너는 Manager 렌더를
   붙이고 있지만, 호스트 compose 전체 `up -d`가 한 번 돌면 이 옛 파일로 되돌아간다. 그래서 2번 뒤에 그 파일을 Manager가 렌더한 새 파일과
   같은 내용으로 바꾼다(사본을 남기고, tag 상한 목록과 `run_queue`를 대조한다). 같은 transport 게이트를 따른다.
4. 공용 PG WAL 변경(#683, PG 재생성)과 **같은 창에 넣지 않는다.** 두 효과를 따로 재고 따로 되돌리기 위해서다.

### 2026-12-12 — n150에서의 적용 확인(읽기 전용)

**n150 렌더.** `hosts.n150`은 `dagster_max_concurrent_runs: 6`(= 기본)뿐이고 tag·로그 override가 없어 Manager는 기본
`config/dagster-shared/dagster.yaml`의 **원 bytes**를 마운트한다(`host-dagster-instance-config.md`). 그래서 위 세 키는 n150에 그대로 간다
— 별도 n150 값이 없다. 2026-12-11 n150 설치본(release `568d3fa4`)의 파일은 sha256 `1a081f8b…`이고 daemon env의
`KOR_TRAVEL_DAGSTER_INSTANCE_DIGEST`도 `1a081f8bbce856ee`라 **아직 수렴 전**이다(`dequeue_interval_seconds: 30`, threads 없음). 설치본 대비
이 저장소 head의 차이는 주석을 빼면 넷이다: `run_group=highway` 상한 3줄 삭제(n150에 transport가 없어 무해), `run_queue` 세 키, sensor
FAILURE tick 보존 30→14일(`dagster-tick-index.md` 2026-12-12). n150 4코어 — worker 2는 odroid와 같은 이유로 둔다.

**순서.** #686(sensor FAILURE 14)을 담은 release를 **먼저 설치한 뒤** 수렴한다. #684만 담은 release로 수렴하고 나서 #686을 설치하면
instance digest가 다시 바뀌어 daemon·webserver를 한 번 더 재생성한다.

**n150 대기(24시간, run 1,153, 2026-12-11 `event_logs`).** `PIPELINE_ENQUEUED`→`PIPELINE_STARTING` p50 11.3~18.8초·p95 24~30초(job 8개).
n150은 run이 짧고(p50 2~6초) 전역 6이 차는 일이 드물어 대기의 거의 전부가 30초 확인 주기다(균등 0~30초, 평균 15초). STARTING→START는
1.7~3.6초.

**기대·확인.** 수렴 뒤 같은 질의로 p50 약 6~10초·p95 약 15초(확인 주기 15초의 균등 대기 + launch). 큐 확인 비용(진행·대기 run 조회)은
호출 수가 2배가 될 뿐이며 공용 PG에서 `runs` 상태 조회는 문장당 0.1 ms 수준이다. 절차·되돌림은 위와 같다(n150은 호스트 compose
사본이 없어 3번이 없다).

## 2026-12-14 — StartRun 시간 초과 뒤 같은 실행을 다시 보내지 않기

Dagster 1.13.24의 코드 서버는 응답 전에 프로세스를 시작한다. 두 번째 요청이 오면
`_executions[run_id]`가 덮인다. 뒤 워커가 중복을 보고 정상 종료해도
`_check_for_orphaned_runs`는 미완료 실행을 실패 처리한다. 프록시의 `StartRun`은
자식 RPC 예외를 그대로 내보내므로 바깥에서는 `UNKNOWN`과 내부 시간 초과 상태가 함께 보인다.

Manager 호스트 이미지의 `kor-travel-dagster-daemon run`만 Common 진입점 앞에서
`DefaultRunLauncher.launch_run_from_grpc_client`를 감싼다. 직접 시간 초과와 프록시 내부
시간 초과는 원래 IPC 오류 이벤트와 데몬 경고를 남기고 큐에 되넣지 않는다. 실행 상태를
덮어쓰지 않는다. 워커가 끝내 시작하지 않으면 시작 감시가 STARTING 기준 600초 뒤
START_TIMEOUT으로 실패시킨다. 그동안 슬롯을 쓴다. 연결 불가·위치 로드 오류의
10회·60초 재시도와 명시적 거부의 실패 처리는 유지한다. 이 방어는 다른 호출자가
보낸 중복 요청을 막지 않는다. 코드 서버에서 원자적으로 중복을 거부하려면 각 이미지 소유자의 작업이 필요하다.

### 응답 유실과 시작 감시의 경합

- `UNAVAILABLE`만으로 전송 전 장애와 응답 유실을 구별할 수 없다. 직접 또는 프록시 내부에서
  이 상태를 받으면 같은 코드 서버에 읽기 전용 `CanCancelExecution`을 최대 3초간 요청한다.
  1.13.24의 자식은 실행 잠금 안에서 해당 ID의 등록과 종료 요청 여부를 확인한다.
  등록이 확인된 경우에만 재제출을 막는다. 이 조회는 워커를 취소하거나 성공을 판정하지 않는다.
- 확인할 수 없거나 미등록이면 10회·60초 정책을 유지한다. 기본 런처가 첫 RPC 전에 저장한
  `GRPC_INFO_TAG`가 있으면 재연결 후 다음 StartRun 직전에도 다시 확인한다. 태그 자체는 수신 증거가 아니다.
  두 번 모두 조회가 실패하거나 프록시의 자식이 교체된 경우, 등록 직전의 경합에는 여전히 중복 위험이 있다.
- 감시는 여러 실행을 한 번에 읽는다. 그 뒤 시작하거나 종료한 실행을 잘못 실패시키지 않도록
  데몬의 `monitor_starting_run` 한 호출에만 조회 객체를 전달한다. SDK가 디버그 정보를 수집한 뒤
  `report_run_failed`를 호출하는 시점에 상태를 다시 읽고 여전히 STARTING일 때만 기록한다.
  다른 스레드의 instance, NOT_STARTED 감시와 다른 실패 경로는 바꾸지 않는다.
- **원자적 보장 범위**를 구분해야 한다. 최종 조회 이후 쓰기 사이에는 경합이 남는다.
  1.13.24 `event_methods.handle_new_event`가 실패 이벤트를 먼저 저장하고
  `SqlRunStorage.handle_run_event`가 실패 사유 태그와 실행 행을 각기 별도 쓰기로 반영한다.
  PostgreSQL은 AUTOCOMMIT이며 실행 갱신 조건은 run_id뿐이다. 데몬에서 행 잠금을 잡고 SDK를
  호출하면 SDK의 다른 연결이 그 잠금을 기다린다. 상태 행만 조건부 갱신하면 실패 이벤트와 태그가
  남을 수 있다. 완전한 원자성은 워커와 감시가 공유하는 SDK 저장 경로의 변경이 필요하다.

### 시험과 적용

- `backend`에서 `python -m pytest -q tests/test_dagster_shared_storage_integration.py::test_start_run_timeout_prevents_resubmission`을 실행한다.
  로컬 Docker와 공용 PostgreSQL 시험 이미지가 필요하다. 호스트 이미지 안에서
  `scripts/check_dagster_start_run.py`가 임시 SQLite와 루프백 gRPC를 쓴다. 실제 큐·런처와
  프록시 메서드에 오류를 주입한다. 늦은 워커의 시작·성공 이벤트와 감시 시각은 시험이 제공한다.
  워커 등록 직후 응답 유실, 재연결 때만 등록 확인, 실제 연결 전 실패, 감시 판정 중 시작,
  정상 응답, 명시적 거부, 일반 UNKNOWN, 연결 복구와 재시도 소진도 확인한다.
  실제 코드 서버와 실제 워커를 띄우고 StartRun 응답만 끊는 시험도 있다. 도는 워커와 이미 끝난 워커 모두 StartRun과 본문이 한 번씩만 실행돼야 한다.
  1.13.35부터 `CanCancelExecution`은 등록된 워커 프로세스가 살아 있는지도 본다. 죽은 워커는 등록되지 않은 것으로 답한다.
- 판정은 잠금본의 gRPC 예외 형식에 의존한다. 외부 상태가 UNKNOWN이면 내부 상태 줄
  `status = StatusCode.DEADLINE_EXCEEDED`가 있어야 한다. 두 상태 이외의 통신 오류나 프록시의
  오류 형식 변경에는 기존 재시도가 적용돼 중복 가능성이 남는다. 버전 변경 때 같은 시험을 반복한다.
- 소유자가 병합본에서 `python3 scripts/dagster_host_image.py tag`로 두 해시 일치를 확인한다.
  WSL ext4와 로컬 Docker 캐시를 확인한 뒤 Odroid용은
  `python3 scripts/dagster_host_image.py build --platform linux/arm64`로 만들고
  `python3 scripts/dagster_host_image.py load --ssh <호스트> <tar>`로 전달한다.
  n150에 적용할 때는 별도로 `linux/amd64`를 쓴다. 기존 설치본과 이미지 태그를 보관한다.
- 적용 전에 이전 데몬이 보낸 StartRun이 정리됐는지, 같은 ID의 재제출 대기 건이 없는지 확인한다.
  새 데몬은 이미 큐로 돌아간 실행의 과거 요청까지 판별하지 못한다. 시작 감시가 켜져 있고
  제한이 600초인지 확인한다. 이번 변경은 instance YAML과 작업 공간을 바꾸지 않는다.
- Manager가 관리하는 호스트는 설치본과 이미지를 맞추고 `ktdctl dagster-plane converge --dry-run`에서
  예상한 변경만 있는지 확인한 뒤 `ktdctl dagster-plane converge --confirm`으로 반영한다.
  Odroid 별도 호스트 Compose를 쓰는 경우 해당 파일을 백업하고 공용 호스트 이미지 참조를
  같은 태그로 맞춘다. 웹서버·데몬을 재생성하고 일회성 마이그레이션 서비스도 같은 태그를 참조하게 한다.
  코드 서버 재빌드나 재시작은 필요 없다.
- **진입점 확인**은 데몬 컨테이너에서 `command -v kor-travel-dagster-daemon`이
  `/opt/ktdm/bin/kor-travel-dagster-daemon`을 가리키고 실행 명령도 이 진입점을 쓰는지 본다.
  `dagster-daemon run`이나 기존 Common 실행 파일의 절대 경로는 이 방어를 건너뛴다.
  데몬 생존 검사와 감시 하트비트를 확인한다. 48시간 동안 `StartRun deadline exceeded run_id=`
  및 `StartRun response lost`·`StartRun already registered` 경고별로 재등록·중복 시작 유무, 정상 진행 또는 START_TIMEOUT, 큐 대기와 슬롯 점유를 대조한다.
- 감시가 멈추거나 시작 실패·큐 적체가 늘면 진행 중인 실행을 확인하고 기존 설치본과 호스트 이미지
  참조를 함께 복원해 같은 절차로 수렴한다. 이전 이미지에는 중복 재제출 위험이 다시 생긴다.
  시간 초과 건을 일괄 재제출하지 않는다.
