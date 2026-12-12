# 공용 Dagster plane 수집 감시(plane watchdog)

> 근거: Map 저장소 `docs/reports/2026-11-23-collection-failure-audit.md` §4 #1(경보)·#3(fd 지표화)·#19(location 정지 진단).
> 결정: [ADR-64](decisions.md#adr-64-공용-dagster-plane-수집-감시는-manager-backend가-dagster-밖에서-돌린다).
> 임계값 정본: `config/plane-watchdog.yml`(이 문서는 값을 다시 적지 않는다).

## 1. 왜

두 plane(n150·odroid) 모두 경보가 없어 PinVi(11-13~16)·concierge(11-14~18) run 전부 실패, odroid 특보 이벤트
11-18 07:05Z부터 100% 실패를 아무도 몰랐다. n150 PinVi·concierge 사건은 code-server의 `dagster api grpc` 프로세스가
fd(soft 1024)를 다 써서 재시작될 때까지 55·100시간 동안 모든 launch와 sensor가 실패한 것이었고, 그동안 컨테이너
healthcheck는 healthy였다(평소 fd 13~24개).

## 2. 어디서 도나

- **Manager backend 프로세스 안의 백그라운드 루프**(`services/plane_watchdog.py`, `main.py` lifespan). backend는 systemd
  `ktdm-backend.service`(root)로 돌아 Dagster plane과 독립이다 — daemon·code-server가 죽어도 감시는 돈다. Dagster sensor로
  만들지 않는다(그 plane이 멈추면 경보도 멈춘다).
- 각 호스트의 Manager가 **자기 호스트의 plane**을 본다(공용 PG가 loopback 전용이라 원격 질의는 하지 않는다). registry가
  그 호스트에 `dagster` target을 두지 않으면 storage 점검은 "해당 없음"이다.
- 평가 주기는 설정의 `interval_seconds`. 화면은 마지막 평가 시각을 보여 주고, 3주기 넘게 평가가 없으면 "감시가 멈췄다"로
  표시한다(감시자 자신의 죽음이 보인다).

## 3. 규칙

| 규칙 id | 판정 | 자료 |
|---|---|---|
| `storage_unreachable` | storage 질의가 연속 N회 실패 | 아래 질의 |
| `location_tick_stall` | location의 활성 schedule·sensor 전부가 `max(min_silence, cadence_multiplier × 가장 짧은 기대 간격)` 동안 tick 없음 | instigator별 마지막 tick |
| `schedule_no_success` | 창(`cycles × cron 최대 간격 + grace`) 안 종료 run이 있는데 성공 0 | schedule의 job 종료 run |
| `tick_failures` | location 안 schedule·sensor의 최근 tick `count`개가 모두 FAILURE | instigator별 최근 tick 5개와 오류 문구 |
| `consecutive_failures` | job의 최근 종료 run이 `count`회 연속 FAILURE(CANCELED는 건너뜀) | 종료 run |
| `launch_failure_streak` | location의 최근 종료 run이 `count`회 연속 "시작 없이 FAILURE" | 종료 run(`start_time IS NULL`) |
| `launch_failure_rate` | 최근 창에서 launch 실패 비율 | 종료 run |
| `analytics_refresh_lag` | transport 공항 수집 run의 사전집계 상태 태그가 최근 `consecutive_runs`회 연속 경보 | 그 job의 최근 종료 run과 태그 하나(§3.2) |
| `disk_usage` | 사용률(df Capacity 식) | statvfs: `/`, Docker root, 공용 PG 데이터 mount |
| `io_pressure` | PSI `io full avg300`이 `for_evaluations`회 연속 임계 이상 | `/proc/pressure/io`(없으면 "확인 불가") |
| `dagster_fd_usage` | Dagster 컨테이너 안 **프로세스별** 열린 fd / 그 pid의 nofile soft 한도의 최댓값 | `/proc/<pid>/fd`·`limits`(호스트 PID는 `docker top`) |
| `dagster_role_connections` | 공용 Dagster role의 client 연결 수 / 그 role의 `CONNECTION LIMIT`이 최근 `for_evaluations`회 연속 임계 이상(§3.3) | `pg_stat_activity`·`pg_roles`(storage DB owner) |
| `map_valkey_state` | Map Valkey의 used_memory / maxmemory, orphan 상태 키 수 — 주의는 `for_evaluations`회 연속, 메모리 위험은 바로(§3.5) | `docker exec <map-valkey> valkey-cli` `INFO memory`·읽기 전용 Lua(`EVAL_RO`) |
| `prometheus_alerts` | 중앙 Prometheus에서 firing인 경보 규칙 하나마다(§3.4) | `127.0.0.1:<prometheus 포트>/api/v1/alerts` |
| `prometheus_unreachable` | 위 경보 API를 연속 `unreachable_after_failures`회 읽지 못함 | 같은 요청 |

세부 규칙:

- **활성 instigator**: 한 번이라도 tick했고, RUNNING이거나 `activity_lookback_hours` 안에 tick한 것. DB의 status만 믿지 않는다 —
  odroid transport schedule은 instigator 행이 STOPPED인데 5분마다 tick한다(2026-11-24 실측). 반대로 사람이 모든 instigator를
  끈 location은 lookback 동안 정지 경보가 날 수 있다(R4 같은 전수 정지 창). 의도된 정지면 무시한다.
- **schedule의 job**: schedule tag(`dagster/schedule_name`)가 붙은 가장 최근 run의 job이다. 성공은 그 job의 **모든 run**(수동·요청
  실행 포함)에서 센다 — schedule tag가 붙은 run만 보면 11-16 수동 성공이 있는 MCST job을 잘못 울린다(실측).
- **창이 feed보다 긴 schedule**(일·월 단위)은 그 job의 최근 종료 run 10개를 6시간마다 따로 읽는다. 창의 앞부분을 모르면 울리지
  않는다.
- 같은 job을 `schedule_no_success`가 이미 울리면 `consecutive_failures`는 그 job을 다시 울리지 않는다.
- **측정 실패**: 측정하지 못한 규칙은 "확인 불가"로 보이고, 그 규칙의 기존 경보는 그대로 둔다(측정 실패로 경보가 풀리지 않는다).

### 3.1 code-server 재시작 제안

`tick_failures`의 오류가 EMFILE(`Too many open files`·`Errno 24`) 또는 code-server 단절(`DagsterUserCodeUnreachableError`·
`DagsterCodeLocationLoadError`)이면, `launch_failure_streak`이면, `dagster_fd_usage`가 위험(grpc·code-server 프로세스)이면 경보
문구에 **재시작 명령을 제안**한다(`sudo -n docker restart <컨테이너>`, 컨테이너는 `docker top` 명령줄의 location으로 찾는다).
n150 PinVi 사건의 sensor tick 오류에는 "Too many open files" 문구가 없고 code-server 단절만 남았다(11-14 tick_body 실측) — 그래서
단절 문구도 제안 대상이다.

자동 재시작은 소유자가 좁은 조건에서만 허용했다(2026-11-24) — §9. 그 밖의 경우는 위 제안 문구대로 사람이 한다.

### 3.2 공항 통계 사전집계 갱신(`analytics_refresh_lag`)

transport #283(`8041dfd`)은 공항 수집 op가 수집·사전집계 갱신 뒤 사전집계 상태를 판정해(transport `analytics_refresh_health`),
경보(`delayed`·`stale`·`missing`)면 **자기 run에 태그 `kortravel/analytics-refresh=<상태>`**를 단다. run은 SUCCESS 그대로다(수집은
성공했으므로 — 감사 §2.5의 부분 성공 FAILURE 소음을 되풀이하지 않는다). 상태 기준은 transport가 정본이다: 사전집계에 반영되지 않은
가장 오래된 적재 15분 이상 `delayed`, 40분 이상 또는 사전집계 2시간 초과 `stale`(대시보드가 원본 계산으로 떨어진다), 관측은 있는데
사전집계 없음 `missing`. Manager 설정은 심각도 대응과 연속 횟수만 정한다.

- **자료**: 설정한 (location, job)의 `active_hours` 안에 갱신된 최근 종료 run과 그 태그 하나, 재시도 부모 태그를 매 평가 읽는다(job 최근
  종료 run 30행 → 바깥에서 location 거름). 2026-11-24 실측 odroid 51 ms·n150 0.7 ms(둘 다 `idx_run_range`).
- **연속**: 최신 run부터 본다. 경보 값 태그는 센다. 태그 없이 SUCCESS로 끝난 run이나 `ok_values` 태그가 끊는다(그 시점 정상). 재시도
  run(`dagster/parent_run_id`·`kortravelcommon/infra_retry_parent`)은 건너뛴다 — Common 재실행이 `dagster/` 밖 태그를 복사해 부모의 경보
  태그를 물려받으므로 자기 판정인지 알 수 없다. 태그 없는 FAILURE·CANCELED와 모르는 태그 값도 건너뛴다.
- **판정 보류**: 창 안이 건너뛴 run뿐이면(지연 중 공항 run이 계속 실패 등) "확인 불가 — 판정 보류"이고 기존 경보를 풀지 않는다.
- **심각도**: 최근 `consecutive_runs`회 중 가장 낮은 것 — 위험은 최근 N회가 모두 `critical_values`일 때만. 같은 경보 key가 주의에서
  위험으로 오르면 `since`는 그대로이고 `escalated` 전이(로그 WARNING·webhook)를 한 번 낸다.
- **해당 없음**: `active_hours` 안에 끝난 그 job의 run이 없고 그 location의 schedule·sensor도 이 plane에서 활성이 아니면 "해당 없음"이다
  (n150 — 공항 job은 2026-10-14 odroid로 옮겼고 n150 storage에는 그 전 run 3,268건만 남았다). location은 활성인데 run이 없으면(job
  이름 변경·그 job만 정지) "확인 불가"로 보여 조용히 꺼지지 않는다.
- **한계**: transport가 판정 자체에 실패하거나 태그 기록에 실패한 run도 태그 없는 SUCCESS라 정상으로 읽힌다. transport가 판정마다
  상태 태그(`ok`·`check_error` 등)를 남기면 `ok_values`·건너뛰기로 구분된다 — transport 후속(그때 Common `_PARENT_ONLY_TAGS`에 이 태그를
  넣으면 재시도 건너뛰기도 필요 없어진다).
- **질의 실패**: 이 질의만 실패하면 이 규칙만 "확인 불가"이고 그 경보는 유지된다(다른 storage 규칙과 `storage_unreachable`은 그대로).
- **providers API를 쓰지 않은 이유**: transport `/v1/transport/providers`의 `airport_analytics_cache.alerting`도 같은 판정이지만, 감시가
  형제 서비스의 HTTP 경로(odroid gateway·backend 포트, 호스트 바인딩)에 새로 기대게 되고 호출마다 transport DB 질의를 일으킨다.
  run 태그는 이미 쓰는 읽기 전용 storage 경로(비밀번호·DSN 없음) 안에 있고, 판정은 transport가 run 시점에 한 그대로다. 대가: run이
  멈추면 태그도 멈춘다 — 그때는 위 두 규칙이 울린다.
- 상태의 기준(분·시간)은 transport `app/services/analytics_cache.py`가 정본이라 Manager 코드·설정에는 다시 적지 않는다(위 문단의 값은
  #283 당시 인용).

### 3.3 공용 Dagster role 연결 수(`dagster_role_connections`, 소유자 결정 2026-11-25)

공용 role `kor_travel_dagster_shared_app` 하나를 daemon·webserver·run worker·임시 start_run instance가 함께 쓴다. 한도(db-init 기본 60,
[daemon-pool-adoption.md](daemon-pool-adoption.md) "접속 예산")에 닿으면 새 접속이 `too many connections for role`로 거절되고 그때
접속하던 run worker의 run이 실패한다 — Common py dev2 뒤 바쁜 시간 동시 최악이 옛 한도 45에 닿았던 것이 이 규칙의 계기다.

- **자료**: storage DB(`dagster_shared`)에 붙은 그 질의 하나 — DB owner role(= 공용 role; db-init이 owner를 확인한다)의
  `rolconnlimit`, `pg_stat_activity`에서 그 role의 `backend_type = 'client backend'` 수(PostgreSQL이 한도에 세는 것은 일반 client
  연결뿐이다), instance 전체 client 연결 수, `max_connections`·`superuser_reserved_connections`·`reserved_connections`. role 이름을
  설정에 다시 적지 않는다(owner에서 유도, 세션은 OID로 맞춘다). owner가 superuser면(복원·수동 변경) 한도가 걸리지 않는 role이라
  "확인 불가"다. 2026-11-25 실측 n150 345 ms(디스크 대기 중)·odroid 136 ms.
- **판정**: 비율 = 연결 수 / 한도(한도가 -1이면 instance 비-superuser 자리). 최근 `for_evaluations`회 관측이 **모두** `warning_ratio`
  이상이면 주의, 모두 `critical_ratio` 이상이면 위험 — 심각도는 그 관측들 가운데 가장 낮은 비율로 정한다(한 번 튄 값으로 위험이 되지
  않는다). 한도가 0이면(모든 새 접속 거절) 연속을 기다리지 않고 바로 위험이다.
- **해소도 연속 조건**: 최근 `for_evaluations`회가 **모두** 주의선 밑이어야 풀린다. 그 사이(주의선 근처를 오감, 다시 모으는 중)는
  판정하지 않은 것으로 보아 경보를 그대로 둔다 — 점검 항목에 `해소 대기(주의선 밑 k/N회 연속)`·`판정 대기(관측 k/N회)`로, 경보가
  없으면 `주의선 넘음 k/N회 연속`으로 보인다. 주의선을 오가며 firing·resolved가 반복되지 않는다.
- **측정 실패·기동 직후**: 이 질의가 실패하거나 이번 평가에서 storage에 닿지 못했으면(그때는 같은 PG에 이 질의를 더 얹지 않는다) 이
  규칙만 "확인 불가"이고 경보는 유지된다. 연속 관측은 처음부터 다시 센다 — 끊긴 관측을 잇지 않는다. 다시 모으는 동안과 Manager 재시작
  직후에는 해소를 내지 않는다(높은 값이 "정상"으로 읽혀 `[해소]`가 나가고, 이어 다시 울린 위험이 Telegram 반복 억제 360분에 묶이던
  것을 적대 리뷰가 재현했다).
- **plane이 없는 호스트**: "해당 없음"(다른 storage 규칙과 같다).
- **조치**: daemon pool(`KOR_TRAVEL_DAGSTER_DAEMON_POOL_*`)을 줄이거나 root `.env` `KTDM_DAGSTER_SHARED_ROLE_CONNECTION_LIMIT`을 올린다 —
  올리기 전에 접속 예산·공용 instance 여유 표를 다시 센다(n150은 유한 한도 합이 이미 자리를 넘는다).

### 3.4 중앙 Prometheus 경보(`prometheus_alerts`, ADR-70)

Alertmanager 없이 Prometheus 경보 규칙(지금은 weather 규칙 — [weather-alerting.md](weather-alerting.md))을 같은 발송 경로로 보낸다.

- **어디서**: 중앙 Prometheus가 도는 호스트(registry 파생 — `config/prometheus/prometheus.yml`을 마운트하는 컨테이너의 호스트, 오늘
  n150)의 Manager만 읽는다. 다른 호스트는 "해당 없음". 주소는 loopback, 포트는 registry `prometheus` 컨테이너의 connection.
- **무엇을**: `state=firing`인 경보만(pending은 `for:`가 아직 차지 않은 것). 대상(subject)은 `경보 이름{label…}`(`severity` 제외)이라
  같은 규칙의 provider·dataset별 경보는 따로 울리고 따로 풀린다. 제목은 `경보 이름: summary`, 상세는 `description`(600자).
- **심각도**: 경보 label `severity`가 `critical_severities`에 있거나 경보 이름이 `critical_alertnames`(Manager 쪽 승격 — 사본을
  고치지 않는다; 지금 `KorTravelWeatherScrapeDown`·`KorTravelWeatherSyncStateUnknown`)에 있으면 위험(바로), 아니면 주의(매일 요약).
  대상에서 `severity`를 빼므로 같은 대상에 심각도가 둘이면 높은 쪽 하나만 남긴다.
- **연속 조건 없음**: `for:`는 Prometheus가 이미 셌다. Prometheus가 경보를 지우면 다음 평가에서 해소된다.
- **Prometheus 재시작**: Prometheus 2.53은 `for` ≤ `--rules.alert.for-grace-period`(기본 10분)인 규칙의 `for`를 되살리지 않는다 —
  재시작 직후 그 경보는 없거나(첫 평가 전) pending이다. 그래서 (1) 이미 울리는 경보가 pending으로 보이면 이전 그대로 둔다,
  (2) Prometheus 기동 시각(`/api/v1/status/runtimeinfo`)부터 for-grace-period(`/api/v1/status/flags`) + 1분 동안은 이 규칙을
  "관측됨"으로 치지 않는다 — 해소도, 해소 통지도, 그 뒤의 반복 억제(6시간)도 없다. 그 사이 새로 firing인 경보는 그대로 올린다.
  점검 항목은 그동안 **"유예 중"**(`grace`)이다 — "정상"이 아니다(해소 판정을 보류하고 이전 경보를 쥐고 있다; 상세에 남은 시간·
  발화 수·이번에 보이지 않았는데 쥐고 있는 경보 수). for-grace-period는 Prometheus `model.Duration` 형식 그대로 읽는다(`10m`,
  `1h0m0s`, `1d`, `1w`, `1d2h` — 정수, y·w·d·h·m·s·ms 순서로 각각 한 번; 순서가 어긋나거나 소수·빈 값·유한하지 않은 값은 측정
  실패라 `prometheus_unreachable`로 이어진다).
- **Manager와 Prometheus가 함께 재시작**(호스트 재부팅 등): 메모리 장부가 비면 (1)이 쓸 "이미 울리는 경보"가 없다. `for`가
  for-grace-period보다 긴 규칙(30분·1시간)은 Prometheus가 `for` 상태를 되살리지 못하면(outage tolerance 초과 등) 유예 창이 끝난 뒤에도
  pending이라, 그대로면 해소로 읽혀 거짓 "[해소]"와 6시간 억제가 나간다. 그래서 울리는 `prometheus_alerts` 경보를 상태 root
  `plane-watchdog/held-alerts.json`(0600, 대상·심각도·`since`·`last_seen`이 바뀔 때만 쓴다)에 두고 기동 때 장부를 다시 채운다(`since` 유지 — 새 경보가 아니다, webhook
  firing 전이도 다시 나가지 않는다). 다음 관측이 firing·pending이면 그대로, 정말 없으면 그때 해소한다. 규칙이 꺼져 있으면 되살리지
  않고(관측하지 않으므로 영영 풀리지 않는다) 빈 목록을 한 번 써서 다시 켤 때도 옛 경보가 되살아나지 않는다. 파일이 깨졌으면 빈 장부로 시작한다.
- **측정 실패**: 경보 API를 못 읽으면 기존 `prometheus_alerts` 경보를 그대로 두고(거짓 해소 없음), 연속 `unreachable_after_failures`회면
  `prometheus_unreachable`(위험)을 낸다 — 그동안 규칙 경보는 보낼 수 없다는 뜻이다. 다시 읽히면 풀린다. 실패 횟수는 메모리에만
  있으므로 한도 밑의 실패는 `prometheus_unreachable`도 "관측됨"으로 치지 않는다(Manager 재시작 직후 첫 실패가 이미 알린 경보를
  거짓으로 해소하지 않게). 이 규칙의 예상 밖 예외는 이 규칙의 "확인 불가"로 끝나고 같은 평가의 다른 점검을 멈추지 않는다.

### 3.5 Map Valkey 메모리·orphan 상태 키(`map_valkey_state`)

Map은 weather·transport 현재·예보 상태를 전용 Valkey(registry role `map-valkey`, 오늘 n150 `kor-travel-map-valkey`, ADR-59)에 둔다.
`maxmemory 1gb` + `noeviction`이라 차면 지우지 않고 **쓰기를 거절**한다 — Map 적재가 실패한다. 상태 키는
`ktm:state:v{N}:{dataset}:{세대}:{meta|items|ids|geo|lookup|members}`와 `…:{dataset}:current|previous|recent_counts|lock`이고 세대 id는
`YYYYMMDDTHHMMSSZ-<8 hex>`다. 불변식(Map `docs/architecture/weather-transport-valkey-state.md` D3 6·7): TTL이 없는(-1) 세대 키는 그
dataset의 `current`(또는 `previous`) 세대여야 한다. 아니면 **orphan** — 영영 만료되지 않는다. 2026-12 prod에서 `transport.fuel_stations`
orphan 16키(약 7 MB)가 나왔다(원인 수정과 적재마다 orphan sweep은 Map PR #1618). 오늘 n150 약 84 MB / 1 GB, 약 115키.

- **어디서**: registry가 role `map-valkey` 컨테이너를 이 호스트에 두는 Manager만 본다(`container_hosts` — 그 컨테이너를 `services`로
  가진 target의 호스트). 다른 호스트는 "해당 없음". 같은 호스트에 둘 이상이면 측정 실패다. registry를 못 읽어도 측정 실패다(해당 없음으로
  숨기지 않는다).
- **측정**: 평가마다 `docker exec <컨테이너> valkey-cli -e -h 127.0.0.1 -p 12704 --no-auth-warning …` 두 번 — `INFO memory`와
  `EVAL_RO <감사 Lua> 0`. 비밀번호는 컨테이너 env `VALKEYCLI_AUTH`를 valkey-cli가 스스로 읽는다(Manager는 읽지 않고 argv에도 없다). `-e`가
  없으면 valkey-cli는 오류 응답(NOAUTH·LOADING·스크립트 오류)에도 0으로 끝난다(2026-12-04 valkey 9.0 실측 — healthcheck 주석과 같다).
  둘 다 읽기만 한다. 포트 12704는 compose `--port`·`x-map-valkey-url`과 같은지 시험이 본다.
- **감사 Lua**(`plane_watchdog_probe.VALKEY_STATE_AUDIT_LUA`): `SCAN MATCH ktm:state:v* COUNT 500`으로 keyspace를 돌며 세대 키를
  `ktm:state:v{N}:{dataset}`별로 세고, `current`·`previous`가 아니면서 `TTL = -1`인 것을 orphan으로 센다. 결과는 dataset마다 (prefix, 키 수,
  orphan 수)의 평평한 목록이다. 쓰는 명령은 `SCAN`·`GET`·`TTL`뿐이고 `EVAL_RO`가 쓰기를 거절한다. **Map의 읽기 전용 감사 스크립트
  `scripts/n150/valkey-state-audit.sh`의 Lua와 같아야 한다** — 한쪽을 고치면 다른 쪽도 고친다. 스크립트가 도는 동안 Valkey는 다른 명령을
  받지 않지만, keyspace가 Map 상태 키뿐이고(약 115키) 한 번에 끝난다.
- **판정**: 메모리 비율(`used_memory / maxmemory`) ≥ `warning_ratio` 주의, ≥ `critical_ratio` 위험(대상 `memory`). `maxmemory`가 0이면
  (한도 없음 — compose 정의와 어긋남, 결국 컨테이너 `mem_limit` OOM) 비율 대신 그 자체를 주의로 낸다. 전체 시스템 메모리를 분모로 쓰지
  않는다 — 컨테이너 한도와 무관한 값이라 판정이 틀어진다. orphan 합계 > 0이면 주의(대상 `orphans`, 제목에 dataset별 수, evidence에 전부).
- **연속 조건**: 주의(메모리 ≥ `warning_ratio`, orphan)는 `for_evaluations`회 연속 관측돼야 울린다(경보 장부의 연속 횟수 — `io_pressure`와 같은
  장치). **메모리 위험(≥ `critical_ratio`)은 `critical_for_evaluations`회(기본 1 — 바로)** 울린다(소유자 결정 2026-12-04 — noeviction 쓰기 거절이
  가까워 몇 분을 기다리지 않는다). 장부는 `규칙:심각도` 키(`map_valkey_state:critical`)가 있으면 규칙 값보다 그것을 쓴다. 주의로 울리던 경보가
  위험으로 오르면 기존 승격(`escalated`)이다. orphan 경보는 dataset별로 나누지 않고 하나(대상 `orphans`)다(소유자 결정). orphan은
  Map 적재 job이 다음 실행에서 치우므로 비정상 종료 직후 잠깐 보이는 것은 정상이다. 연속으로 남는다는 것은 그 dataset의 sweep이 돌지 않는다는
  뜻이다(job 정지·은퇴한 dataset) — 사람이 Map 감사 스크립트로 확인한다.
  다음 관측에서 조건이 사라지면 풀린다.
- **측정 실패**: docker exec 오류·`timeout_seconds` 초과(두 exec 각각)·응답 모양이 다름(오류 문구, 잘린 목록, prefix 모양, orphan > 키 수)은
  이 규칙만 "확인 불가"이고 기존 경보는 그대로다. 예상 밖 예외도 이 규칙에 가둔다.
- **Prometheus·exporter를 쓰지 않은 이유**: Valkey exporter가 없고, 이 감시가 이미 호스트 로컬 점검을 평가하고 Telegram으로 보낸다.
  exporter·scrape·경보 규칙을 새로 두면 컨테이너와 비밀번호 전달 경로가 하나 더 생긴다.

## 4. storage 질의(읽기 전용)

`docker exec -i --user postgres --env PGAPPNAME=ktdm-plane-watchdog <공용 PG> psql …`로 컨테이너 안 local socket에 붙는다(백업
primitive와 같은 경로, 비밀번호·DSN을 읽지 않는다). 모든 질의는 `BEGIN READ ONLY`·`statement_timeout`·`lock_timeout 2s` 안에서
돈다. 결과는 `jsonb_agg` 한 값이다.

**세션 하나를 재사용한다(2026-12-03, `PsqlSession`).** 전에는 질의마다 `docker exec`를 새로 띄웠다 — 평가 한 번에 질의 4~6개,
각각 docker CLI·runc exec·shim·psql·PG backend fork·인증이다. 감시는 n150 Manager backend(`ktdm-backend`)에서 n150 plane만
보므로 이 변경이 줄이는 것은 n150 호스트의 fork다 — odroid 포화(2026-12-03 fork 41/s)를 줄이지 않는다. 이제 psql 프로세스
하나(PG 연결 하나)를 띄워 두고 질의를 stdin으로 차례로 보낸다. 변수는 argv `--set`이 아니라 `\set name '<값>'`(psql 메타 명령
따옴표 안에서 역슬래시·작은따옴표를 `\\`·`\'`로 escape)이다. framing은 스크립트 뒤 `SELECT '<marker>';` 한 줄이다(psql은 질의 결과를 곧바로 내보내고,
`\echo`는 다음 질의까지 버퍼에 남는다 — 2026-12-03 postgres:18 실측). TCP 연결(asyncpg·`pg_isready`)은 쓰지 않는다 — Manager
backend에 PG 드라이버가 없고, 비밀번호를 읽지 않는다는 이 감시의 원칙을 깨야 한다.

- `ON_ERROR_STOP=1`이라 SQL 오류(statement timeout 포함)는 psql을 종료 코드 3으로 끝낸다 → 측정 실패, 세션은 버린다(열린
  트랜잭션이 남지 않는다). 다음 질의가 새로 띄운다. 재시도하지 않는다(부하 두 배 방지).
- 쉬던 세션이 끊긴 경우(PG 재시작·컨테이너 재생성 — 쓰기 실패 또는 종료 코드 2)는 측정 실패로 세지 않고 새 세션으로 **한 번만**
  다시 한다. 새로 띄운 세션의 실패는 그대로 실패다.
- 대상(컨테이너·admin role·port·DB, 발견 TTL 600초)이 바뀌면 세션을 바꾼다. 시간 초과(`statement_timeout + 15초`)는 세션을 닫는다.
- 변수는 같은 스크립트 끝(marker 앞)에서 `\unset`한다 — 세션이 이어져도 다음 질의가 이전 값을 읽지 않는다. 감시를 멈추면
  (`stop()`) 세션을 닫는다(질의 잠금을 기다리지 않는다).
- 감시 루프와 재시작 스레드가 같은 클라이언트를 쓰므로 질의는 잠금으로 한 번에 하나다. PG에는 `ktdm-plane-watchdog` 유휴 연결이
  하나 상주한다(admin role, Dagster role 한도와 무관).

| 질의 | 주기 | 인덱스 | 실측(2026-11-24, 순수 실행) |
|---|---|---|---|
| instigator + 최근 tick 5개 | 매 평가 | `idx_tick_selector_timestamp` 역방향 | n150 7.7 ms(82 instigator) |
| 종료 run 증분(`update_timestamp >= cursor - 5분`) | 매 평가 | `idx_run_range(status, update_timestamp)` + `idx_run_tags_run_idx` | n150 0.3 ms·odroid 12 ms(7분 창) |
| 종료 run 시작 시 적재(`bootstrap_hours`) | 기동 1회 | 같음 | n150 48시간 239 ms·odroid 48시간 15 s(load 23) |
| 사전집계 태그(설정한 job 최근 run) | 매 평가 | `idx_run_range`(창 하한) + `idx_run_tags_run_idx` | odroid 51 ms·n150 0.7 ms |
| 공용 role 연결 수·한도·instance 자리(§3.3) | 매 평가 | 없음(catalog·`pg_stat_activity`) | n150 345 ms·odroid 136 ms(2026-11-25) |
| 긴 창 schedule의 job 최근 run | 6시간 | `idx_run_tags(key, value)` → `idx_runs_by_job` 역방향 30행 | location 거르기를 EXISTS로 하면 odroid 22.6 s(semi-join) → 바깥 거르기로 바꿈 |

odroid는 CPU 포화로 가벼운 질의도 수 초가 걸린다. `statement_timeout`·`bootstrap_hours`는 그 실측에 맞췄다.

## 5. location 정지 진단(감사 #19)

`location_tick_stall`이 처음 울릴 때(같은 location은 `min_interval_minutes`에 한 번, 전체 `max_captures`개까지) 백그라운드
스레드가 `diagnostics.directory`(기본 `/var/lib/kor-travel-docker-manager/plane-watchdog/diagnostics/<UTC>-<location>/`,
0700/0600)에 남긴다.

- `py-spy-<컨테이너>-<pid>.txt`: daemon과 그 location code-server의 Python 프로세스마다 `py-spy dump --pid`(py-spy가 있을 때).
  ptrace로 잠깐 멈춰 읽고 뗀다. **프로세스를 죽이거나 재시작하거나 signal을 보내지 않는다** — 대상 Dagster 이미지에는
  faulthandler·SIGUSR 처리기가 없어(2026-11-24 확인) SIGUSR1은 기본 동작(종료)이 된다.
- `threads-<컨테이너>-<pid>.txt`: 스레드마다 이름·상태(R/S/D)·wchan·커널 스택(항상, py-spy 없이도).
- `docker-logs-<컨테이너>.txt`: 최근 `log_tail_minutes`분 로그.
- `summary.json`: 경보 내용·수집 결과.

### 5.1 fd 누수 진단

PinVi·concierge fd 고갈은 재현되지 않아 원인이 미확정이다(가설: 당시 grpcio 1.84.0, IO 지연 조건, concierge와 공통 요소).
다음 발생 때 가르기 위해 `dagster_fd_usage` 경보가 **주의(50%)일 때 한 번, 위험(80%)으로 오를 때 한 번**(같은 경보 key라도
심각도마다) 그 컨테이너의 `dagster api grpc` 프로세스(없으면 Python 프로세스 전부)를 `<UTC>-fd-<컨테이너>/`에 남긴다.

- `fd-<컨테이너>-<pid>.txt`·`summary.json`: 열린 fd 종류별 개수(socket·pipe·anon_inode·file·device), 소켓은 그 프로세스의
  network namespace(`/proc/<pid>/net/{tcp,tcp6,udp,udp6,unix}`)와 inode로 대조한 `proto 상태 local -> remote`별 개수(대조 못 한
  소켓 수 포함), 파일은 경로별 개수, nofile 한도, **스레드 수**(`/proc/<pid>/status`).
- **패키지 버전**: 그 프로세스와 같은 인터프리터로 `docker exec <컨테이너> <python> -c …`(새 프로세스 하나)를 띄워
  grpcio·dagster·dagster-postgres·protobuf·psycopg2·sqlalchemy·kortravelcommon 버전을 읽는다.
- 읽기만 한다. 대상 프로세스에 signal·재시작이 없다.

**py-spy는 두 호스트 모두 아직 없다**(2026-11-24 확인, n150 x86_64·odroid aarch64 모두 PyPI wheel이 있다). 설치 전에는 `/proc`
스레드 상태와 로그만 남는다. 디렉터리는 지우지 않는다 — 정리는 사람이 한다.

## 6. 노출

- 화면: 대시보드 본문 "수집 경보" 패널(메뉴 `서비스 관리 › 수집 경보`). 진행 중 경보, 점검 항목(확인 불가 포함), 발송 상태,
  진단 파일, 최근 해소.
- 상태 API: `GET /api/v1/plane-alerts`(관리자 세션). 요청이 storage를 질의하지 않는다.
- 로그: firing은 WARNING `PLANE ALERT firing …`, 해소는 INFO(journald `ktdm-backend`).
- Prometheus(`/metrics`): `ktdm_plane_alerts_firing{rule,severity}`, `ktdm_plane_watchdog_last_evaluation_timestamp_seconds`,
  `ktdm_dagster_container_open_fds`·`_open_fds_total`·`_nofile_soft_limit{container}`(fd 누수 추적),
  `ktdm_dagster_location_tick_age_seconds{location}`, 공용 role 연결 `ktdm_dagster_role_connections`·`_connection_limit`(-1 = 한도 없음)·
  `_connection_ratio{role}`와 instance 전체 `ktdm_shared_postgres_client_connections`·`ktdm_shared_postgres_connection_capacity`(마지막
  관측이 실패했거나 plane이 없으면 내지 않는다).

## 7. 발송 — Telegram(소유자 결정 2026-11-24)

Manager에는 기존 알림 발송 수단이 없다(Alertmanager는 두지 않기로 했다, ADR-58 결정 11 부근; Resend 이메일 연동은 소유자
지시로 보류 #720). 화면·상태 API·로그는 늘 돈다. 외부 채널은 **Telegram 봇**이고, 2026-12-12 ADR-73부터 다섯 앱과 같은 **공용 운영 bot·그룹의 정본 두 키**를 읽는다
(`services/plane_watchdog_telegram.py`, 설정 `notifiers.telegram` — 그 전에는 PinVi 시스템 봇 token과 별도 chat 키를 재사용했다).

- **토큰**: Manager root `.env`의 `KT_OPS_TELEGRAM_BOT_TOKEN`(다섯 앱 API에도 같은 이름으로 넘긴다)을 backend가 `load_dotenv`로 읽는다.
  복사하지 않고, 화면·상태 API·로그·상태 파일에 내지 않는다. 토큰이 URL 경로에 들어가므로 httpx 예외 문구는 남기지 않고 종류만 남기며,
  httpx가 INFO로 남기는 요청 URL(`/bot<토큰>/`)은 `httpx` logger의 filter가 가린다.
- **받는 chat**: root `.env`의 `KT_OPS_TELEGRAM_CHAT_ID`(공용 운영 그룹 — 2026-12-04부터 `-5132489958`, 옛 키 `KTDM_ALERT_TELEGRAM_CHAT_ID`의
  값). 토큰이나 chat id가 비면 보내지 않고 화면에 "…이(가) 비어 있습니다"로 보인다.
발송은 전이(event)가 아니라 **매 평가의 활성 경보와 "받는 사람이 아는 것"을 맞추는 방식**이다(`TelegramNotifier.reconcile`). 그래야
보내지 못한 경보가 사라지지 않고, 억제 창이 끝났을 때 아직 울리는 경보를 놓치지 않는다. 기본값(억제 분·요약 시각·timeout)의 정본은
`config/plane-watchdog.yml`이다.

- **위험(critical)**: 활성인데 받는 사람이 모르면 바로 보낸다. 보낸 경보가 활성에서 빠지면 해소를 한 번 보낸다 — 단 그 규칙이 이번
  평가에서 **관측됐을 때만**(측정 실패·Manager 재시작 직후의 빈 목록으로 거짓 해소를 보내지 않는다; Manager가 꺼진 사이 풀린 경보도
  다음 관측에서 해소를 보낸다). 주의였다가 위험으로 오르면 "주의에서 위험으로 올랐습니다"로 바로 보낸다.
- **반복 억제**: 해소를 보낸 경보가 `repeat_suppress_minutes` 안에 다시 울리면 창이 끝날 때까지 기다린다. 창 안에 다시 풀리면 아무것도
  보내지 않고, 창이 끝났을 때 아직 울리면 보낸다.
- **주의(warning)**: 매일 KST `digest_hour_kst` 시 뒤 첫 평가에서 요약 한 통 — 지난 요약 뒤 울린 주의, 지금 울리는 주의, 그사이 풀린 주의
  (항목은 구역마다 20개 + "외 N건", 본문이 길어도 대시보드 링크는 남긴다). 셋 다 없으면 보내지 않는다.
- **실패**: 보내지 못한 것은 다음 평가에 다시 보낸다. 실패하면 간격을 늘리고(60초부터 두 배, 최대 30분, 429면 Telegram `retry_after`)
  그동안 보내지 않는다. 한 평가에 5통까지만 보낸다 — 동기 HTTP가 평가 루프를 오래 붙잡지 않게(`timeout_seconds`는 1~30). 화면에
  최근 실패 종류(`HTTP 429` 등)와 시각이 남는다.
- **메시지**: 일반 텍스트(parse_mode 없음). 호스트·규칙·대상(location 등)·제목(값)·상세(600자)·시작 시각(KST)·대시보드 링크
  (`KTDM_ALERT_DASHBOARD_URL`, 비면 `KTDM_FRONTEND_ORIGINS`의 첫 https origin + `/#plane-alerts`).
- **상태 파일**: 받는 사람이 아는 위험 경보·억제 창·요약 대기열·마지막 요약 날짜를 Manager 상태 root(`TRUSTED_STATE_ROOT`) 아래
  `plane-watchdog/telegram-state.json`(0600)에 둔다. 깨졌으면 빈 상태로 시작한다.
- **시험**: `backend/tests/conftest.py`가 두 변수를 지운다 — `main` import가 root `.env`를 올리므로 운영 체크아웃 옆에서 pytest를 돌려도
  실제 chat으로 나가지 않는다.

일반 webhook(JSON POST)은 그대로 두되 꺼져 있다(`notifiers.webhook.enabled: false`, `KTDM_ALERT_WEBHOOK_URL`). 켜면 전이(firing·escalated·
resolved)마다 보낸다.

두 호스트 root `.env`에 `KT_OPS_TELEGRAM_BOT_TOKEN`·`KT_OPS_TELEGRAM_CHAT_ID`가 같은 값으로 있어야 한다(`bindings.md` U-4,
옮기는 절차는 `ops-console-prerequisites.md` §5.1). code-server 자동 재시작은 §9.

## 8. 시험

`backend/tests/test_plane_watchdog.py`가 감사 당시 실제 사건을 `backend/tests/fixtures/plane_watchdog/`(두 호스트 storage에서 읽기
전용으로 뽑은 실물)로 재생한다: weather location 정지(11-19 17:15 → 17:50 발화 → 20:22 해소), 특보 이벤트(11-18 07:52 발화),
PinVi launch 연속 실패(11-13 19:57 발화), PinVi sensor tick 연속 실패(11-14). 공항 통계 사전집계 규칙은 odroid transport 공항 수집 run
40개(11-24 01:21~07:26Z, 실물 간격)에 시나리오 태그를 덧씌워 재생한다(#283 태그는 추출 시점 배포 전): 한 번 튄 delayed 무시 → delayed
2회 주의 → stale 1회는 아직 주의 → 태그 없는 FAILURE 건너뜀 → stale 2회 위험 → 태그 없는 SUCCESS로 해소, n150 해당 없음.
공용 role 연결 수 규칙은 n150·odroid instance 모양(자리 97)의 합성 관측열로 연속 조건·주의 → 위험 상승·연속 해소·주의선 근처 깜빡임
없음·측정 실패와 재시작 뒤 거짓 해소 없음·storage 실패 시 질의 생략·한도 0·지표를 본다. Map Valkey 규칙은
`backend/tests/test_plane_watchdog_map_valkey.py`가 valkey 9.0-alpine에서 받은 실물 출력(`map_valkey_info_memory.txt`·
`map_valkey_state_audit.txt`)의 해석, docker exec argv(비밀번호 없음)·실패 종류, 임계·maxmemory 0, 연속 조건(잠깐 보인 orphan은 울리지
않음)·측정 실패 시 경보 유지·해당 없음·registry 호스트 판정을 본다. 화면은 `frontend/e2e/plane-alerts.spec.ts`(점검 항목은 규칙 목록에서
그대로 그리므로 새 규칙에 화면 변경이 없다).

## 9. code-server 자동 재시작(소유자 승인 2026-11-24 — 제한적)

n150 PinVi(11-13~16)·concierge(11-14~18) 사건은 code-server 안 `dagster api grpc` 프로세스가 fd를 다 써서 55·100시간 동안 모든 launch와
sensor가 실패했고, 사람이 재시작할 때까지 풀리지 않았다. 소유자는 아래 조건에서만 Manager가 스스로 재시작하도록 허용했다
(`services/plane_watchdog_restart.py`, 설정 `auto_restart`, 값의 정본은 `config/plane-watchdog.yml` — 설정은 소유자 한도(fd 90%·6시간)보다
**엄격하게만** 바꿀 수 있다).

- **계기**: 그 code-server 컨테이너의 grpc 프로세스 fd 비율 ≥ `fd_ratio`(`dagster_fd_usage` 경보의 evidence), 또는 `on_launch_failure_streak`이면
  그 location의 `launch_failure_streak` 경보(횟수는 그 규칙의 `count`). launch 계기는 가장 최근 실패가 마지막 재시작 시도보다 뒤일 때만
  (재시작 전 실패로 다시 하지 않는다). code-server 부모 프로세스·daemon·webserver의 fd는 계기가 아니다.
- **location↔컨테이너**: fd 관측(`docker top` 명령줄)에서 읽는다. 한 컨테이너에 location이 둘 이상 읽히거나 한 location을 컨테이너 둘이 실으면
  모호하다 — 재시작하지 않는다(실행 중 run 확인이 엉뚱한 location을 볼 수 있다).
- **조건**: 이 호스트가 `hosts`에 있다(기본 n150) · Telegram 발송이 켜져 있다(알릴 수 없으면 하지 않는다 — chat id를 넣기 전에는 자동 재시작도
  없다) · 그 location에 실행 중 run(STARTING·STARTED·CANCELING, storage 읽기 전용 질의)이 0이고 **컨테이너 안 run worker**(compose probe와 같은
  `multiprocessing.spawn` 표지, `docker top`)도 0 — 확인하지 못하면 하지 않는다 · 같은 컨테이너의 마지막 시도가 `min_interval_hours`보다 오래됐다.
- **직전 재확인**: 재시작 전 진단(수 초~수십 초) 뒤, `control_container` 바로 앞에서 실행 중 run·worker를 **다시** 본다. 그새 run이 시작됐으면
  멈추고 30분 뒤 다시 본다.
- **한도**: 시도 시각을 재시작 **전에** 상태 파일(`TRUSTED_STATE_ROOT` 아래 `plane-watchdog/auto-restart-state.json`, 0600)에 남긴다 — SDK 단계
  실패도 한 번으로 센다(재시도 폭주 없음), Manager가 재시작해도 유지된다. 기록을 남기지 못하면 하지 않는다. 파일이 깨졌으면 사람이 확인할
  때까지 자동 재시작은 없다(fail-closed). 아무것도 바꾸지 않은 거부(C6c lock 경합·계약·registry 거부)와 직전 재확인 멈춤은 한도를 다 쓰지 않고
  30분 뒤 다시 본다. 한 번에 하나만 돈다.
- **경로(C6c 경계 안)**: 화면의 재시작 단추와 같은 정식 수명주기 경로 `docker_service.control_container(<registry id>, "restart")`만 쓴다.
  Manager compose 컨테이너(n150 code-server 다섯)면 그 경로가 C6c host lock을 **비대기**로 잡고(배포·다른 mutation이 돌고 있으면
  `ManagerMutationActiveError` — 아무것도 바꾸지 않는다) lock snapshot·Manager mutation 환경 계약을 대조한다. registry가 관리하지 않거나
  role이 code-server가 아니거나 **형제 프로젝트(`external_project`) 컨테이너**(그 경로는 C6c lock 없이 SDK로 바로 다룬다)는 거부한다. 별도의
  재시작 경로·`docker restart` 직접 호출은 없다. 컨테이너 자신의 stop grace를 쓴다 — 그동안 lock을 쥐므로 그 사이 시작한 배포·화면 조작은
  `ManagerMutationActiveError`로 거부된다(화면 재시작 단추와 같다).
- **진단**: 재시작 직전과 `post_restart_capture_seconds` 뒤에 그 컨테이너의 fd 내역 진단(§5.1과 같은 수집, 디렉터리 이름에 `-restart-before`·
  `-restart-after`)을 남긴다.
- **알림**: 결과(완료·실패와 오류, 계기, 진단 디렉터리)를 Telegram으로 바로 보내고(억제 없음 — 횟수는 한도가 묶는다) 로그 WARNING
  `PLANE AUTO-RESTART`, 화면 수집 경보 패널의 "자동 재시작" 줄·기록·보류 사유에 남긴다.
- **남는 한계**: worker 없는 orphan STARTED run(DefaultRunLauncher는 죽은 worker를 못 본다)이 `max_runtime`까지 남으면 그동안 재시작이 막힌다 —
  안전한 쪽 실패(보류 사유에 "실행 중 run N개"로 보인다).
- **odroid**: 기본 꺼짐(`hosts`에 없음). odroid의 code-server는 host compose(`/opt/kor-travel-odroid`)라 registry·C6c 경로가 n150과 다를 수 있다 —
  odroid에서 켜려면 그 호스트의 `control_container` 경로를 확인한 뒤 `hosts`에 더한다(Codex).
