# 공용 PostgreSQL 접속 예산(n150·odroid, 2026-12-12)

공용 운영 콘솔(ADR-73, [ops-console-prerequisites.md](ops-console-prerequisites.md))이 앱 API 프로세스마다 DB 연결을 더 연다.
그 전에 두 호스트의 공용 instance `kor-travel-shared-postgres`(포트 `11000`)에서 앱별 연결 상한을 세고, `max_connections` 안에 드는지 본다.
공용 Dagster role 한 몫의 예산은 [daemon-pool-adoption.md](daemon-pool-adoption.md) "접속 예산"이 정본이고, 이 문서는 그것을 포함한 instance 전체를 본다.

## 1. 요약

- 두 instance 모두 PostgreSQL 18.6, `max_connections` **100**(이미지 기본 `postgresql.conf` — compose `command:`에 없다), `superuser_reserved_connections` 3,
  `reserved_connections` 0 → 비-superuser 자리 **97**.
- 실측 최고(Manager 지표 `ktdm_shared_postgres_client_connections`, 수집 시작 2026-11-27 이후 약 15일): **n150 59 · odroid 56**. 중앙값 34·38, p90 43·43.
  즉 지금은 자리의 60% 안쪽에서 돈다.
- **풀 상한의 합은 이미 자리를 넘는다** — 모든 pool이 overflow까지 다 차는 최악은 n150 140, odroid 206(weather run 몫 80을 엔진 상한 그대로 곱한 값 포함, §3). 상한의 합이 자리보다 큰 것은
  과다 약정(overcommit)이고 지금도 그렇다. 실제 동시 사용이 그 근처에 간 적은 없다.
- **운영 콘솔이 바꾸는 것**: geo `main`의 운영 엔진 넷(기록 2+1 · 실시간 3+2 · REST 4+2 · leader 1)은 프로세스당 **15**다. 다섯 앱이 이 모양을
  따르면 odroid(geo·weather·transport)만 최악 +45 — 실측 최고 56에 더하면 **101 > 97**이다. 한 엔진으로 모으고(geo 진행 중 4+4+1 = 9) 더 줄여
  **2+2+1 = 5**로 두면 odroid +15, n150 +17(Map·PinVi 5씩 + Concierge `main`의 7 — 2026-12-12 재생성이라 실측 최고에 들어 있지 않다)이다.
- 권장: (a) 운영 콘솔 pool은 프로세스당 **5**(`2+2` + leader 1), (b) 큰 기본값을 그대로 쓰는 서빙 pool을 줄인다(§4 — Concierge MCP·API, PinVi,
  weather 실행 엔진), (c) instance 전체 연결에 대한 수집 경보를 더한다(Manager 후속), (d) `max_connections` 상향은 소유자 결정으로 남긴다(§5).
- `ktdctl targets validate`에 정적 합계 검사는 **넣지 않는다**(§6 — ADR-50).

## 2. 실측(2026-12-12 21시 KST, 읽기 전용)

각 호스트 공용 PostgreSQL 컨테이너 안에서 admin으로(`docker exec --user postgres … psql`, `default_transaction_read_only=on`) 읽었다. 비밀번호·DSN은 읽지 않았다.

| | n150 | odroid |
|---|---|---|
| `max_connections` / `superuser_reserved` / `reserved` | 100 / 3 / 0 (`postgresql.conf`) | 100 / 3 / 0 (`postgresql.conf`) |
| 비-superuser 자리 | 97 | 97 |
| 유한 role 한도 | `kor_travel_dagster_shared_app` **60**, `kt_ops_monitor` 0(NOLOGIN) | `kor_travel_dagster_shared_app` **45**(host compose 리터럴 — §5), `kt_ops_monitor` 0 |
| 유한 DB 한도 | `kor_travel_map` `datconnlimit` 55(= `floor(0.57 × 97)`, `map_application_connection_cap`) | 없음 |
| 지금 client 연결 | 27 | 28 |
| 15일 최고 / p90 / 중앙값 | 59(12-01 07시) / 43 / 34 | 56(12-04 01시) / 43 / 38 |
| 7일 최고 / p99 | 48 / 41 | 47 / 44 |

지금 연결(role · DB · 상태):

| 호스트 | role | DB | 연결 |
|---|---|---|---|
| n150 | `kor_travel_dagster_shared_app` | `dagster_shared` | 12(idle) |
| n150 | `kor_travel_concierge_app` | `kor_travel_concierge` | 8(idle) |
| n150 | `pinvi_application_runtime` | `pinvi` | 4(idle) |
| n150 | `ktm_feature_service` | `kor_travel_map` | 1(idle) |
| n150 | `shared_admin`(superuser) | `dagster_shared`·`postgres` | 2(수집 경보 1 + 이 조회 1) |
| odroid | `kor_travel_dagster_shared_app` | `dagster_shared` | 15(idle) |
| odroid | `kor_travel_weather_app` | `kor_travel_weather` | 5(idle) |
| odroid | `kor_travel_transport_app` | `kor_travel_transport` | 4(idle, `application_name` = `kor-travel-transport-api`) |
| odroid | `kor_travel_geo_app` | `kor_travel_geo` | 2(idle) |
| odroid | `shared_admin`(superuser) | `dagster_shared`·`postgres` | 2 |

n150에는 옛 DB `kor_travel_geo_dagster`·`kor_travel_map_dagster`·`pinvi_dagster`가 남아 있지만 연결은 0이다. 모든 앱 API 컨테이너는 uvicorn **프로세스 하나**다
(`docker top` — `--workers`가 없거나 `PINVI_API_WORKERS=1`). superuser 연결도 97 안의 자리를 먼저 쓰고, 97이 다 찼을 때만 남은 3에 들어간다.

## 3. 앱별 연결 상한(최악)

"최악"은 프로세스 수 × (pool_size + max_overflow) + 전용 연결(NullPool·leader)이다. 값은 각 저장소 `origin/main`(2026-12-12)의 코드 기본값과 운영
컨테이너 env(pool 키가 없음 = 코드 기본값)에서 읽었다. Dagster run worker의 앱 DB 연결은 그 location 동시 run 상한 × run당 연결로 센다.

### 3.1 n150(자리 97)

| 몫 | 구성(지금) | 최악(지금) | 지금 |
|---|---|---|---|
| 공용 Dagster role | daemon 3 engine × (4+4) = 24 · webserver ≈6 · run worker 전역 6 × 2 = 12 · start_run 3 | **45**(role 한도 60) | 12 |
| Map | API 1 × (5+10) = 15(`make_async_engine` 기본) · run worker Map location 4 × ≈2(resource마다 `pool_size=1, max_overflow=0`) = 8 · code-server sensor ≈2 | **25**(DB 한도 55) | 1 |
| PinVi | API 1 × (10+5) = 15(`pinvi_database_pool_size`·`_max_overflow` 기본) · Telegram planner 잠금 NullPool 1 · backup NullPool 1 · ETL run 2 × 1 + sensor 1 = 3 | **20** | 4 |
| Concierge | API 1 × (5+10) = 15 + 운영 콘솔 7(`OpsRuntime` 2+2 · telemetry 1+1 · leader NullPool 1) · MCP 1 × (5+10) = 15 · code-server sensor 3 + run 2 × 4 = 11 | **48** | 8 |
| 운영 콘솔(Map·PinVi, 미채택) | geo `main` 모양이면 앱마다 15 | **+30** | — |
| Manager(superuser) | 수집 경보 1 + 손 조회 | 2 | 2 |
| **합** | | **140**(운영 콘솔 포함 170) / 97 | 27 |

forest를 켜면 이 표에 아래 몫이 더해진다(§3.3).

### 3.2 odroid(자리 97)

| 몫 | 구성(지금) | 최악(지금) | 지금 |
|---|---|---|---|
| 공용 Dagster role | daemon 24 · webserver ≈6 · run worker 전역 5 × 2 = 10 · start_run 3 | **43**(role 한도 45) | 15 |
| geo | API 1 × (10+5) = 15(`KTG_PG_POOL_SIZE`·`_MAX_OVERFLOW` 기본) + 운영 콘솔 15(`main`: 기록 2+1 · 실시간 3+2 · REST 4+2 · leader 1) · run geo location 1 × (10+5) = 15 | **45** | 2 |
| weather | API 1 × (10+10) = 20(`repository.py` 고정값) · run weather location 4 × (10+10) = 80 | **100**(실사용은 run당 1~2) | 5 |
| transport | API 1 × (5+5) = 10 · collector run transport location 3 × (2+0) = 6 | **16** | 4 |
| 운영 콘솔(weather·transport, 미채택) | geo `main` 모양이면 앱마다 15 | **+30** | — |
| Manager(superuser) | | 2 | 2 |
| **합** | | **206**(운영 콘솔 포함 236) / 97 | 28 |

weather run worker의 80은 엔진 한 개 상한을 그대로 곱한 값이라 과장이다 — 그래도 상한이 코드에 고정돼 있어(env로 줄일 수 없다) run 하나가 병렬 질의를 늘리면
그만큼 열 수 있다는 뜻이다. 실측 최고 56은 이 몫이 실제로는 작다는 것을 보여 준다.

### 3.3 forest를 켤 때 n150에 더해지는 몫(2026-12-22 추정, 아직 0)

| 몫 | 구성 | 최악 |
|---|---|---|
| forest | 백엔드 10(업무 3+2, 운영 콘솔 2+2, 단독 실행 잠금 1) · 수집 run 1 × 3 = 3 · 회수 센서 2 · 코드 서버의 부하 기록 1 | **16** |
| 공용 Dagster role | 전역 상한이 그대로라 run worker 몫은 늘지 않는다 | +0 |

pool 크기는 forest의 `docs/runbooks/deployment.md` "DB 접속 예산"을 따른다. 실행해서 잰 값이 아니다. 수집 run은 location 상한 1이라 하나다
([dagster-tenant-fairness.md](dagster-tenant-fairness.md) §2). §4의 기준은 "실측 최고 + 새 몫의 최악 ≤ 77"이고, 77은 비-superuser 자리 97의 80%다.
§2의 최고 59에 15를 더하면 **74로 기준 안이며 여유는 3이다.**

켜기 직전에 §7로 최고를 다시 잰다. **62를 넘으면 먼저 여유를 만든다.** 후보는 §4.2의 PinVi API 5+5(최악 5 감소)와 Concierge MCP 2+2(최악 11
감소)이다. 둘 다 최악을 낮추는 일이라, 쉬는 연결이 실제로 많은 쪽을 먼저 줄여야 실측 최고도 내려간다.

**수집 화면을 넣는 앱은 코드 서버마다 최대 2를 더한다.** 수집이 도는 동안의 부하 기록 1과, 화면에서 저장한 외부 서비스 키 읽기 1이다. 둘 다 잠깐 열고
닫는다. 키를 화면에서 저장하지 않는 앱은 1이다. forest는 수집 실행이 키를 읽고 나서 자기 연결을 열므로 키 읽기가 실행의 3 안에 들고, 코드 서버의
몫은 부하 기록 1이다. 위의 두 문단은 이것을 더하기 전의 계산이다. 다시 셀 때는 §7로 최고를 재고, 거기에 새 몫의 최악을 더해 §4의 기준과 견준다.
배포나 백업처럼 사람이 할 때만 잠깐 여는 연결은 넣지 않는다. 다른 앱이 수집 화면을 넣을 때는 그 PR에서 §3의 그 앱 줄을 함께 고친다.

## 4. 권장 pool 크기와 예산

목표는 "상한의 합 ≤ 97"이 아니다 — §3이 보이듯 지금 구성으로는 닿지 않고, 닿게 하려면 서빙 pool을 실측 없이 크게 깎아야 한다. 목표는 둘이다:
(1) **실측 최고 + 새 몫의 최악 ≤ 자리의 80%(≈ 77)**, (2) 실제로 쓰지 않는 큰 기본값(overflow 10~20)을 걷어 한 앱의 폭주가 instance를 다 먹지 못하게 한다.

### 4.1 운영 콘솔(다섯 앱 공통 — 가장 먼저)

- **프로세스당 5 = 운영 엔진 하나 `pool_size 2 + max_overflow 2` + 브리지 leader 전용 세션 1**(pooler 없이 직결, ops-console-prerequisites §3.2).
  관리자 한두 명이 보는 화면이고, tailer·브리지·기록·REST가 한 엔진을 나눠 쓴다. geo가 진행 중인 통합(`ops_pg_pool_size`·`ops_pg_max_overflow`, 기본
  4+4)은 모양이 맞다 — 기본값만 2+2로, 또는 운영 env로 2+2를 준다.
- 엔진을 여럿 두지 않는다(geo `main`의 15가 그 예). 상주 연결은 `pool_size`만큼 남으므로 여럿이면 쉴 때도 자리를 먹는다.
- 이것으로 운영 콘솔이 더하는 최악은 n150 +10(Map·PinVi — Concierge 7은 이미 `main`, 2026-12-12 재생성), odroid +15(geo·weather·transport)다. 상주는 앱마다 ≈3.

### 4.2 앱 서빙·실행 pool(형제 저장소 후속 — 이 PR은 앱을 바꾸지 않는다)

| 앱 | 지금 | 권장 | 근거 |
|---|---|---|---|
| Concierge MCP | 5+10(API와 같은 모듈 엔진) | **2+2** — 컨테이너 env `DATABASE_POOL_SIZE=2`·`DATABASE_MAX_OVERFLOW=2` | 사람 하나가 쓰는 MCP. 지금 n150 최악 몫 1위 앱의 1/3 |
| Concierge API | 5+10 | **5+5** | 단일 프로세스, 지금 상주 8(세 컨테이너 합) |
| PinVi API | 10+5 | **5+5** — `PINVI_DATABASE_POOL_SIZE=5` | 단일 worker. 사용자 트래픽이 자라면 실측(`ObservedAsyncQueuePool` 지표)으로 되돌린다 |
| Map API | 5+10 | 그대로(15) | DB 한도 55가 이미 Map 전체를 막는다. `TimedAsyncQueuePool` 지표로 overflow 사용을 보고 5+5로 줄일지 정한다 |
| weather API | 10+10(고정) | **5+5, env로 조정 가능하게** | 상한이 코드 고정값이라 운영에서 줄일 수 없다 |
| weather run worker | 10+10 × location 4 | **2+2** | run 하나가 엔진 상한을 다 쓸 이유가 없다. 4 × 4 = 16 |
| geo code-server(run) | 10+5 × location 1 | **2+2** — code-server 컨테이너 env `KTG_PG_POOL_SIZE=2`·`KTG_PG_MAX_OVERFLOW=2` | run 하나(직렬). API 컨테이너는 `KTG_API_MAX_CONCURRENCY`와 짝이라 그대로 |
| transport | 5+5 · collector 2+0 | 그대로 | 이미 작다 |
| 공용 Dagster role | daemon 4+4 × 3 | 그대로(2026-11-25 소유자 결정) | 넘치는 징후가 보이면 3+3(상한 18)이 남은 수단(daemon-pool-adoption.md) |

### 4.3 권장 뒤 예산표

| n150 | 최악(지금) | 최악(권장) | 예산 몫(권장 최악 / 97) |
|---|---|---|---|
| 공용 Dagster role | 45 | 45 | 46% |
| Map(+ 운영 콘솔 5) | 25 | 30 | 31% |
| PinVi(+ 운영 콘솔 5) | 20 | 20 | 21% |
| Concierge | 48 | 32(API 10 + 운영 7 + MCP 4 + code-server 11) | 33% |
| Manager | 2 | 2 | 2% |
| **합 / 자리** | 140 | **129 / 97** | 상한 합은 여전히 초과(과다 약정) |
| **실측 최고 + 새 최악** | | 59 + 17(Map 5 · PinVi 5 · Concierge 운영 7) = **76 / 97(78%)** | 여유 21 |

| odroid | 최악(지금) | 최악(권장) | 예산 몫 |
|---|---|---|---|
| 공용 Dagster role | 43 | 43 | 44% |
| geo(+ 운영 콘솔) | 45 | 15 + 5 + 4 = 24 | 25% |
| weather(+ 운영 콘솔) | 100 | 10 + 16 + 5 = 31 | 32% |
| transport(+ 운영 콘솔) | 16 | 21 | 22% |
| Manager | 2 | 2 | 2% |
| **합 / 자리** | 206 | **121 / 97** | 상한 합은 여전히 초과 |
| **실측 최고 + 새 최악** | | 56 + 15 = **71 / 97(73%)** | 여유 26 |

geo `main` 모양(앱마다 15) 그대로면 odroid는 56 + 45 = **101**로 자리를 넘는다. 이것이 이 문서가 막으려는 구체적인 실패다 — 넘치는 순간 비-superuser의
새 접속은 한도와 무관하게 모두 `remaining connection slots are reserved for roles with the SUPERUSER attribute`로 거절된다(run worker면 run 실패,
API면 503).

**한도는 칸막이이지 예약이 아니다.** 공용 Dagster role 60(odroid 45)과 Map DB 55는 각자 "한 테넌트가 instance를 다 먹지 못하게" 막을 뿐, 다른 앱의 몫을
남겨 두지 않는다(daemon-pool-adoption.md "공용 instance 여유"). 앱 role별 `CONNECTION LIMIT`은 지금 없고, 이 문서도 새로 걸자고 하지 않는다 — 걸면
그 앱의 pool 상한과 한도를 두 저장소에서 함께 맞춰야 하고(어긋나면 그 앱만 `too many connections for role`로 실패), 그것이 막는 일(한 앱의 누수)은
§5의 instance 경보가 더 싸게 알린다. 앱 하나가 실제로 새는 일이 생기면 그 앱 role에 한해 다시 본다.

## 5. Manager 쪽 후속

- **instance 전체 연결 경보**(수집 경보 규칙 하나): 지금 규칙 `dagster_role_connections`는 공용 Dagster role 하나만 본다. instance 전체는
  `ktdm_shared_postgres_client_connections`·`_connection_capacity` 지표로 나오지만 경보가 없다. 같은 표본(`plane_watchdog_probe`)으로 "최근 3회 연속 자리의
  80% 이상 = 주의, 95% = 위험"을 낸다. 이것이 정적 검사(§6) 대신 넘침을 잡는다.
- **odroid 공용 Dagster role 한도 45**: Manager 기본은 60이지만 odroid plane은 아직 host compose(`/opt/kor-travel-odroid/compose.yml`, 리터럴)라
  `KTDM_DAGSTER_SHARED_ROLE_CONNECTION_LIMIT`이 효과가 없다(.env.example 주석). 최악 43 / 45 = 96%로 위험선에 붙어 있다 — odroid plane을 Manager compose로
  수렴할 때 60이 된다(그 전에는 그대로 둔다).
- **`max_connections` 상향은 소유자 결정**: n150(14 GB, 가용 8 GB)은 150으로 올려도 메모리 여유가 있다(idle backend는 수 MB, lock table은
  `max_locks_per_transaction` 256 × 늘어난 MaxBackends만큼 ≈ +4 MB). 그러나 (1) `max_connections`는 C6c `-c` 허용 목록(`_POSTGRES_ALLOWED_COMMAND_SETTINGS`)에
  없어 Manager 코드 변경이 먼저이고, (2) 공용 postgres 재기동 = 전 테넌트 다운타임(shared-postgres-onboarding.md §6.1 C9)이며, (3) 동시 active 연결이 늘면
  `work_mem` 64 MB × 병렬의 메모리 위험도 함께 는다. odroid(7 GB, 가용 3 GB, 메모리 상한 있음)는 올리지 않는다. 지금 실측(최고 59/56)과 §4 권장으로
  80% 안에 들므로 서두를 일은 아니다. 올리면 Map DB 한도 55는 다음 격리 수렴 때 `floor(0.57 × 자리)`로 따라 오른다.

## 6. `ktdctl targets validate`에 합계 검사를 넣지 않는 이유(ADR-50)

검토한 모양: registry target마다 연결 예산을 적고, `targets validate`가 호스트별 합을 97(또는 적어 둔 `max_connections`)과 비교해 넘으면 exit 1.

- **무엇을 막는가**: registry 안에 적힌 숫자끼리의 산술 오류뿐이다. 실제 연결 수를 정하는 pool 크기는 형제 저장소의 코드 기본값과 각 호스트 env에 있고,
  Manager는 그것을 읽지 않는다. 앱이 pool을 키워도 검사는 초록이고, 넘침(§4의 101)은 그대로 일어난다.
- **새 실패 모드**: (1) 오늘 구성으로 이미 빨강이다 — 상한 합 129·121 > 97(§4.3). 초록으로 만들려면 실제보다 작은 숫자를 적어야 하고, 그 순간 검사는
  거짓말을 결박한다. (2) `targets validate`는 "편집 후 재기동 전" 정본 pre-flight라(cli `_cmd_targets_validate`) 무관한 registry 편집·재기동을 예산 숫자
  하나가 막는다. (3) 한 사실(pool 크기)을 앱 저장소와 Manager registry 두 곳에 독립 선언하게 된다 — 이 저장소가 반복해서 지운 모양이다.
- **대신**: 넘침은 실측으로 잡는다 — §5의 instance 경보(지표는 이미 있다)와 이 문서의 표. 앱이 pool을 바꾸는 PR은 이 문서 §3·§4의 그 앱 줄을 함께 고친다
  (shared-postgres-onboarding.md P11·합류 체크리스트 "예상 최대 연결 수"와 같은 규칙).

## 7. 다시 재는 법(읽기 전용)

```bash
# 각 호스트에서(odroid는 n150에서 ssh 192.168.1.13). 컨테이너 안 admin, 비밀번호를 읽지 않는다.
docker exec -i --user postgres kor-travel-shared-postgres sh -c \
  'PGOPTIONS="-c default_transaction_read_only=on" psql -X -q -U "$POSTGRES_USER" -p 11000 -d "${POSTGRES_DB:-postgres}"' <<'SQL'
SELECT name, setting, source FROM pg_settings
 WHERE name IN ('max_connections','superuser_reserved_connections','reserved_connections');
SELECT rolname, rolconnlimit FROM pg_roles WHERE rolconnlimit <> -1;
SELECT datname, datconnlimit FROM pg_database WHERE datconnlimit <> -1;
SELECT usename, datname, application_name, state, count(*) FROM pg_stat_activity
 WHERE backend_type = 'client backend' GROUP BY 1,2,3,4 ORDER BY 1,2,3,4;
SQL

# 이력(n150 Prometheus, loopback)
curl -fsS --get http://127.0.0.1:12102/api/v1/query \
  --data-urlencode 'query=max_over_time(ktdm_shared_postgres_client_connections[30d])'
```

앱 pool 크기는 각 앱 API·code-server 컨테이너 env의 pool 키(없으면 코드 기본값)와 `docker top`의 프로세스 수로 센다. DSN은 출력하지 않는다.
