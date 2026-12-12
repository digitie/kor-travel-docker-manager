# ops-console-prerequisites.md — 공용 운영 콘솔의 Manager 몫(구현·계약·배포)

- 정본 지위: Manager 쪽 구현 정본. **설계 정본은 kor-travel-common**
  [`docs/architecture/ops-console.md`](https://github.com/digitie/kor-travel-common/blob/main/docs/architecture/ops-console.md)(accepted 2026-12-12)
  와 그 ADR-022·023이다 — 여기는 Manager가 무엇을 어떻게 마련했는지와 앱이 기대도 되는 계약만 적는다. 결정 근거는 [ADR-73](decisions.md).
- 상태: 저장소 구현 완료(2026-12-12). **운영 적용 전**(§5 — Codex).
- 개요는 [`platform-topology.md`](platform-topology.md) §11, 작업은 [`tasks.md`](tasks.md) "공용 운영 콘솔 외부 선행".

다섯 앱(geo·map·transport·weather·pinvi)이 각자 관리자 화면 안에 공용 운영 콘솔을 두고, 앱 API가 호스트·컨테이너 지표(Prometheus),
DB 활동(`ops_monitor`), 실패 경보(공용 Telegram)를 읽거나 보낸다. Manager는 그 외부 선행 다섯을 마련한다.

| # | 선행 | 이 저장소의 구현 |
|---|---|---|
| 1 | n150 node_exporter + scrape | 정본 `deploy/host-monitoring/compose-mon.yml`, registry `node` target `host: all`, `config/prometheus/prometheus.yml` 파생 |
| 2 | odroid 앱 → n150 Prometheus 질의 | 읽기 전용 질의 gateway `kor-travel-prometheus-query-gateway`(`12107`), `config/prometheus/query-gateway.conf` |
| 3 | 앱 DB마다 `ops_monitor` | `ktdctl ops-monitor provision|verify`(`services/ops_monitor.py`) |
| 4 | 공용 운영 Telegram | root `.env` `KT_OPS_TELEGRAM_BOT_TOKEN`·`KT_OPS_TELEGRAM_CHAT_ID` → 다섯 앱 API + 수집 경보 |
| 5 | registry 파생 origin·proxy | registry target `ops_console` 블록 → 앱 API env `KT_OPS_*`, `ktdctl ops-console env <target>` |

## 1. node_exporter(두 호스트)

- 정본 파일: [`deploy/host-monitoring/compose-mon.yml`](../deploy/host-monitoring/compose-mon.yml) — `prom/node-exporter:v1.9.1`(다중 아키텍처
  index digest 핀), host network·`pid: host`·`/:/host:ro,rslave`, `0.0.0.0:12106`, nobody·read-only·no-new-privileges, docker-init, 로그 상한.
  기본 collector에 `pressure`(PSI)·`filesystem`·`meminfo`·`cpu`·`diskstats`가 있다. 컨테이너 overlay·가상 FS는 디스크 여유에서 뺀다.
- registry: `node` target(external project `kor-travel-host-monitoring`, working dir `/opt/kor-travel-host-monitoring`)이 `host: all`이다.
  Manager는 상태·로그·start/stop을 보고, 중앙 Prometheus job `kor-travel-node-exporter`는 등록에서 파생한다(B-8) — n150 `127.0.0.1:12106`·
  odroid `192.168.1.13:12106`, `host` label.
- Manager compose에 넣지 않는 이유: 호스트 `/` bind가 C6c 후보 계약 bind 경계의 예외라서(2026-10-16 T-MGR-04 판단, `ports.md` node_exporter).
- odroid의 지금 호스트 파일(`/opt/kor-travel-odroid/compose-mon.yml`, cAdvisor 블록 포함)은 이 PR이 바꾸지 않는다 — T-OPS-01b에서 정본으로 수렴.
- **노출은 의도한 절충이다**: 두 호스트 모두 `0.0.0.0:12106`(인증 없음, 읽기 전용 호스트 지표)이다. odroid는 n150 Prometheus가 LAN으로 긁어야
  하고, 한 정본 파일로 두 호스트를 같게 두려고 n150도 같은 값을 쓴다(n150 cAdvisor `12103`과 같은 노출 수준). 지표에는 비밀이 없지만 마운트
  경로·커널·디스크 구성이 LAN에 보인다. 좁히려면 odroid 방화벽 exporter 집합(`ports.md`, n150 addr만)과 n150 호스트별 listen 주소를 함께 정한다(후속).

앱이 쓸 PromQL 예(고정 목록은 앱 몫, host label로 고른다):

```promql
1 - avg by (host) (rate(node_cpu_seconds_total{mode="idle"}[5m]))                       # CPU 사용률
node_memory_MemAvailable_bytes / node_memory_MemTotal_bytes                             # 메모리 여유 비율
rate(node_pressure_memory_waiting_seconds_total[5m])                                    # 메모리 PSI(some)
node_filesystem_avail_bytes{mountpoint="/"} / node_filesystem_size_bytes{mountpoint="/"} # 루트 디스크 여유
```

## 2. 읽기 전용 Prometheus 질의 gateway

| 항목 | 값 |
|---|---|
| 서비스 | `kor-travel-prometheus-query-gateway`(n150, registry `prom` target, nginx 1.27 digest 핀, uid 101) |
| 앱이 부를 주소 | 앱 API env `KT_OPS_PROMETHEUS_URL` — n150 앱 `http://127.0.0.1:12107`, odroid 앱 `http://192.168.1.14:12107`(registry `prom.consumer_origin`의 R1 렌더) |
| 넘기는 경로 | `GET`·`POST` `/api/v1/query`, `/api/v1/query_range` → `127.0.0.1:12102`. 그 밖의 경로 404, 그 밖의 메서드 403 |
| 출발지 | `127.0.0.1` + 운영 콘솔 앱이 도는 다른 호스트의 addr(오늘 odroid `192.168.1.13`) — 밖은 403. compose `KT_PROM_QUERY_ALLOWED_SOURCES` 리터럴이 registry 파생물 |
| 상한 | 본문 16 KiB, 주소당 초당 20회(순간 40, 넘으면 429), upstream 연결 3초·응답 30초. bucket은 출발지 주소별이라 n150의 Map·PinVi(둘 다 `127.0.0.1`)가 하나를, odroid의 셋이 하나를 나눠 쓴다 |
| upstream URI | `proxy_pass …/api/v1/query`처럼 경로를 **명시**한다 — upstream은 클라이언트가 보낸 원래 URI(인코딩·`..`)가 아니라 정해진 경로 + query string만 받는다 |
| 컨테이너 | uid 101, 읽기 전용 루트, tmpfs `/tmp`(8 MiB), `cap_drop: ALL`, no-new-privileges, docker-init |
| 상태 확인 | `GET /health` → 204(upstream을 부르지 않는다 — gateway 장애와 Prometheus 장애를 가른다) |
| 질의 비용 | gateway는 PromQL을 고르지 못한다 — 비싼 질의 상한은 Prometheus 자체 `--query.timeout`(기본 2분)·`--query.max-samples`(기본 5천만)다. 고정 PromQL만 쓰는 지금은 그대로 두고, 앱이 붙은 뒤 실측해 낮출지 정한다(후속) |
| 인증 | 없음(ADR-73 근거: 지표는 비밀이 아니고 쓰기 경로가 없다. 출발지 + 읽기 전용이 경계) |
| 공개 host | 없음 — HAProxy에 붙이지 않는다 |

- Prometheus 자체(`12102`)는 **loopback 전용·lifecycle API 없음**이다(ADR-73 후속, 2026-12-12). 같은 호스트의 Grafana·수집 경보·자기 수집·이 gateway만
  부른다. 앱은 `12102`를 직접 부르지 않는다. 사람은 Grafana나 SSH 터널(`ssh -L 12102:127.0.0.1:12102 n150`)로 본다. 설정·규칙 변경은
  `/-/reload`가 아니라 `up -d --no-deps --force-recreate prometheus`다(`docs/weather-alerting.md` §3 4단계).
- 설정 파일은 `envsubst`로 두 값(`PROM_QUERY_GATEWAY_PORT`·`PROMETHEUS_PORT`)만 푼다. 파일 내용이 바뀌면 compose `PROM_QUERY_GATEWAY_CONF_DIGEST`가
  바뀌어 재생성된다(공용 Dagster gateway와 같은 이유 — 설치본 symlink bind).
- 앱 쪽 실패 처리: gateway·Prometheus 불통이면 지표만 `unavailable`(설계 §14). 429면 다음 주기까지 기다린다.

## 3. `ops_monitor`(앱 DB마다)

### 3.1 모양

| 객체 | 소유 | 권한 |
|---|---|---|
| 역할 `kt_ops_monitor`(cluster 전역 하나) | — | NOLOGIN·비superuser·`CONNECTION LIMIT 0`·비밀번호 없음, `pg_read_all_stats`의 INHERIT 구성원. **구성원 0**, 그 밖의 역할을 물려받지 않음 |
| 스키마 `ops_monitor` | `kt_ops_monitor` | PUBLIC 없음, 앱 runtime 역할 USAGE만(CREATE 없음) |
| 스키마 `ops_monitor_ext` | instance admin(superuser) | `kt_ops_monitor` USAGE만 — `pg_stat_statements`가 없던 DB에서 여기에 만든다 |
| 함수(아래) | `kt_ops_monitor` | `SECURITY DEFINER`, `SET search_path = pg_catalog, pg_temp`, 객체 스키마 한정, PUBLIC EXECUTE 없음, 앱 runtime 역할 EXECUTE만 |

앱별 DB·runtime 역할은 registry `ops_console`이 정본이다: map `kor_travel_map`/`ktm_feature_service`, pinvi `pinvi`/`pinvi_application_runtime`, geo
`kor_travel_geo`/`kor_travel_geo_app`, weather `kor_travel_weather`/`kor_travel_weather_app`, transport `kor_travel_transport`/`kor_travel_transport_app`,
concierge `kor_travel_concierge`/`kor_travel_concierge_app`(오늘은 역할 하나 = DB 소유자 = runtime — EXECUTE를 받는다; db-init 기본값이며 운영 DSN 사용자와의 일치는 배포 전 실측으로 확인)
(앱 db-init·Map `.env.example`과 시험으로 결박 — 이 줄도 registry와 시험으로 결박). runtime 역할은 **운영 앱 API가 실제로 붙는 DSN 사용자**다
(2026-12-12 n150 map·pinvi, odroid geo·weather·transport API 컨테이너 env에서 실측해 일치 확인). PinVi만 예외적으로 compose
db-init·`.env.example`의 기본값(`pinvi_app`)이 개발 placeholder이고 운영값은 root `.env`의 `PINVI_APP_DB_USER`
(`pinvi_application_runtime`)라, PinVi 줄은 db-init 기본값이 아니라 이 운영값에 결박한다 — 둘이 어긋나면 `ops-monitor provision`이
`runtime role(s) … do not exist on this instance`로 멈춘다. 앱 migration 역할·DB 소유 역할은 EXECUTE를 받지 않는다.
**geo·concierge는 둘째 runtime 역할이 있다**(ADR-74 — [`runtime-db-roles.md`](runtime-db-roles.md)): registry `runtime_roles`가
`[kor_travel_geo_app, kor_travel_geo_runtime]`·`[kor_travel_concierge_app, kor_travel_concierge_runtime]`이라 둘 다 EXECUTE를 받는다(위 줄은 첫째 =
오늘 DSN 사용자를 적는다). runtime 역할은 `kor-travel-shared-db-init-<app>-runtime` one-shot이 만들기 전에는 없으므로 그 전의 provision·verify는 그 DB만
`runtime role(s) … do not exist`로 멈춘다 — one-shot을 먼저 돌린다. 앱이 DSN을 runtime 역할로 옮긴 뒤 첫째(소유 역할)를 빼면 위 "DB 소유 역할은 EXECUTE를
받지 않는다"가 이 둘에도 성립한다.

### 3.2 함수 계약(v1 — 앱은 `ops_monitor.contract_version()`으로 확인)

| 함수 | 반환 열 | 경계 |
|---|---|---|
| `contract_version() → integer` | `1` | — |
| `db_activity()` | `pid`, `usename`, `application_name`, `backend_type`, `state`, `wait_event_type`, `wait_event`, `backend_start`, `xact_start`, `query_start`, `state_change`, `backend_xid_age`, `backend_xmin_age`, `query_id`, `query_excerpt`, `blocked_by integer[]`, `other_db_blocker_count` | `pg_stat_activity` 중 `datid` = 현재 DB만. `blocked_by`는 `pg_blocking_pids`에서 **현재 DB의 pid만** 남기고, 다른 DB의 차단자는 수(`other_db_blocker_count`)만 준다. `query_excerpt`는 300자, superuser 세션이거나 비밀 낱말(아래)이 든 문장이면 `NULL` |
| `db_locks()` | `blocked_pid`, `blocking_pid`, `locktype`, `mode`, `relation`, `wait_start` | 현재 DB 세션의 미획득 lock → 현재 DB 안의 차단자 쌍. `relation`은 현재 DB 관계일 때만 `schema.table` |
| `db_statements(p_limit integer DEFAULT 50)` | `query_id`, `toplevel`, `calls`, `total_exec_time_ms`, `mean_exec_time_ms`, `max_exec_time_ms`, `rows`, `shared_blks_hit`, `shared_blks_read`, `temp_blks_written`, `query_normalized` | `pg_stat_statements`의 `dbid` = 현재 DB만, `total_exec_time` 내림차순, `p_limit`은 1~500. 정규화 문 1000자, superuser 문장·비밀 낱말 문장은 `NULL`. **확장이 앱 소유 스키마에 있으면 이 함수는 없다**(`verify`: `statements unavailable`) |

비밀 낱말 = password·secret·token·api key·private key·credential·bearer·authoriz·pgcrypto `pgp_`·encrypt/decrypt·`crypt(`·hmac·`digest(`
(`ops_monitor.SECRET_TEXT_PATTERN`, 대소문자 무시). 앱 쪽 가림(common §10)은 그 위에 한 번 더 건다.

앱은 함수가 없으면(아직 provision 전) 자원 화면 DB 항목을 `unavailable`로 둔다(설계 §7.1).

**앱 쪽 규칙**: 앱 migration은 `CREATE EXTENSION pg_stat_statements`를 하지 않고(이미 `ops_monitor_ext` 등에 있다 — 다른 스키마로 다시
만들려 하면 실패하거나 앱 소유 스키마로 옮겨 `db_statements`가 사라진다), 앱 코드는 `pg_stat_statements`를 스키마 없이 참조하지 않는다
(그 스키마에 USAGE가 없다). 문장 통계는 `ops_monitor.db_statements()`로만 읽는다. `ops_monitor`·`ops_monitor_ext`에 객체를 만들지 않는다. 브리지 leader의 전용 세션(advisory lock)은
pooler를 거치지 않는다 — 공용 instance는 pooler가 없고 앱 DSN이 그대로 직접 연결이다(`127.0.0.1:11000`).
운영 콘솔 연결 예산: API 프로세스당 **5**(운영 엔진 하나 2+2 + leader 1)를 권장한다 — 엔진을 여럿 두면(geo `main` 15) odroid가 자리 97을
넘는다([pg-connection-budget.md](pg-connection-budget.md) §4.1).

### 3.3 명령

```bash
sudo ktdctl ops-monitor provision --dry-run          # 이 호스트의 대상 DB와 역할만 출력
sudo ktdctl ops-monitor provision --print-sql        # 실행할 SQL(비밀 없음)
sudo ktdctl ops-monitor provision [--target map]     # 멱등 적용(DB 하나 = transaction 하나)
sudo ktdctl ops-monitor verify [--target map] [--json]
```

- 대상은 **이 호스트에서 도는** `ops_console` 앱(registry `host`)이다 — n150: map·pinvi, odroid: geo·weather·transport.
- 이 호스트 공용 PostgreSQL 컨테이너(registry `kor-travel-shared-postgresql`)에 `docker exec --user postgres … psql`로 컨테이너 안 unix
  socket에 admin으로 붙는다. 비밀번호를 읽지 않는다. SQL은 stdin으로 들어간다.
- `provision`은 앱 DB를 만들지 않는다(없으면 `absent`). 다른 소유자의 `ops_monitor` 스키마나 남의 객체가 있으면 **고치지 않고 거부**한다.
  어긋난 ACL·모니터 역할 구성원은 되돌린다.
- `verify` 종료 코드: 0 = 위반 없음(`unavailable` 포함), 1 = 위반·오류·DB 없음, 2 = 컨테이너·daemon을 볼 수 없음. 검사: 모니터 역할 속성·
  구성원 0, runtime 역할(존재·비superuser·`kt_ops_monitor`/`pg_read_all_stats`/`pg_monitor` 비구성원), DB 소유자 비구성원, 두 스키마 소유·ACL,
  함수 집합·소유·`SECURITY DEFINER`·search_path·ACL, 다른 객체 없음, runtime 역할로 실제 호출(smoke — 문장 함수가 있으면 `db_statements(1)`까지
불러 `shared_preload_libraries`에 확장이 빠진 instance를 잡는다).

### 3.4 시험

`backend/tests/test_ops_monitor_pg18.py` — 일회용 `postgres:18-alpine` 컨테이너(`--network none`)에서: 두 번 provision(멱등) → verify 초록, 앱이
다른 DB 세션을 못 봄, 같은 DB 차단 쌍, **다른 DB 차단자는 지워지고 수만 남음**(공유 catalog lock으로 재현), 문장이 현재 DB만, 앱이 권한을
넓히지 못함(CREATE·SET ROLE·확장 직접 조회·함수 변경·스키마 삭제), 어긋남 넷을 verify가 잡고 provision이 되돌림, 앱이 먼저 만든 스키마 거부,
없는 DB를 만들지 않음, 앱 소유 스키마의 확장은 `unavailable`.

### 3.5 백업·복원과의 관계

두 스키마는 앱 DB 안의 Manager 소유 객체다. superuser(Manager `db-backup`)로 복원하면 그대로 돌아온다. 앱 자체 절차로 **비-superuser**가
복원하면 `CREATE SCHEMA … AUTHORIZATION kt_ops_monitor`·확장 생성이 실패한다 — 그 절차는 `ops_monitor`·`ops_monitor_ext`를 빼고 복원한 뒤
`ktdctl ops-monitor provision`을 다시 돌린다.

## 4. 앱 env(registry `ops_console` 파생)와 origin·proxy

### 4.1 env 계약 — 다섯 앱이 같은 이름

| env | 값(compose) | 뜻 |
|---|---|---|
| `KT_OPS_APP` | `map`·`pinvi`·`geo`·`weather`·`transport` | 경보 첫 줄 `[map]` 등 |
| `KT_OPS_LIVE_ALLOWED_ORIGINS` | `${KTDM_PROD_URL_MAP:-}` 등(관리자 화면 공개 origin) | WS `{ops}/live`의 `Origin` 허용 목록(설계 §5.1·§5.2 4) — 공백·쉼표로 여럿일 수 있고 끝 `/`는 무시해 비교한다(`KTDM_PROD_URL_*`는 scheme+host 값). 비면 앱이 거부(fail-closed)해야 한다 |
| `KT_OPS_PROMETHEUS_URL` | `${KT_OPS_PROMETHEUS_URL:-http://127.0.0.1:12107}`(n150) / `…192.168.1.14:12107`(odroid) | §2 gateway |
| `KT_OPS_TELEGRAM_BOT_TOKEN` | `${KT_OPS_TELEGRAM_BOT_TOKEN:-}` | 공용 운영 bot token(비밀). 비면 경보 꺼짐 |
| `KT_OPS_TELEGRAM_CHAT_ID` | `${KT_OPS_TELEGRAM_CHAT_ID:-}` | 공용 운영 그룹 chat id(비밀 아님) |

| 앱 | 받는 곳 | 관리자 origin env |
|---|---|---|
| map | Manager compose `kor-travel-map-api` | `KTDM_PROD_URL_MAP` |
| pinvi | Manager compose `pinvi-api` | `KTDM_PROD_URL_PINVI` |
| geo | Manager compose `kor-travel-geo-api` — **오늘 odroid는 호스트 compose**(`/opt/kor-travel-odroid/compose.yml`)라 `ktdctl ops-console env geo` 줄을 붙인다 | `KTDM_PROD_URL_GEO` |
| weather | Manager compose `kor-travel-weather-api` — 위와 같다 | `KTDM_PROD_URL_WEATHER` |
| transport | 형제 저장소 배포 env — `ktdctl ops-console env transport` | `KTDM_PROD_URL_TRANSPORT`(관찰 컨테이너 공개 링크) |
| concierge | Manager compose `kor-travel-concierge-api`(2026-12-12 P1 추가). UI(`kor-travel-concierge-ui`)도 ticket 발급에 같은 `KT_OPS_LIVE_ALLOWED_ORIGINS`·`KTC_OPS_LIVE_TICKET_SECRET`(root `KOR_TRAVEL_CONCIERGE_OPS_LIVE_TICKET_SECRET`)과 `KTC_OPS_LIVE_URL`을 받는다 — 세션이 BFF에 있어 BFF가 발급한다 | `KTDM_PROD_URL_CONCIERGE` |

`ktdctl ops-console env <target> [--format json]`은 그 호스트 root `.env`로 compose와 같은 규칙(비었으면 기본값)으로 값을 풀어 `KEY=value`
줄을 낸다. **bot token은 값을 내지 않고** `# KT_OPS_TELEGRAM_BOT_TOKEN=<root .env KT_OPS_TELEGRAM_BOT_TOKEN: set — …>`처럼 설정 여부만 보인다
— 운영자가 root `.env`에서 직접 옮긴다.

ticket 서명 비밀(설계 §5.2 2, BFF ↔ API 공유 32바이트)은 **앱 소유 비밀**이라 이 env에 없다(앱마다 다르다 — 각 앱 배포 설정).

### 4.2 앞단 proxy(WS upgrade·idle ≥ 60초)

브라우저는 앱 API의 **공개 origin**(`KTDM_PROD_URL_<APP>_API` — map `KTDM_PROD_URL_MAP_API`, pinvi `KTDM_PROD_URL_PINVI_API`, geo
`KTDM_PROD_URL_GEO_API`, weather `KTDM_PROD_URL_WEATHER_API`, transport `KTDM_PROD_URL_TRANSPORT_API`)의 `{ops}/live`에 직접 붙는다.
그 앞의 proxy는 OPNsense HAProxy 하나다(Manager가 소유하지 않는 설정). 요구:

- 해당 backend가 `Upgrade: websocket`을 통과시킨다(HAProxy는 HTTP 모드에서 기본 통과).
- `timeout tunnel` ≥ 60초(권장 `3600s` — 연결 수명 lease 15분보다 길게). `timeout tunnel`이 없으면 `timeout client`·`timeout server`가 idle
  상한이 되므로 그 둘이 60초 미만이면 WS가 끊긴다. 서버 `hb` 15초·uvicorn ping 20초라 60초면 넉넉하다.
- 이 저장소의 Manager 소유 proxy(공용 Dagster gateway·질의 gateway)는 앱 API 앞에 있지 않다.

## 5. 배포 노트(Codex — 이 PR은 호스트를 건드리지 않았다)

값은 화면에 내지 않는다. root `.env` = `/opt/kor-travel-docker-manager/.env`(root 0600).

### 5.1 순서

1. **(완료 2026-12-12, 두 호스트 — 재실행하지 않는다. 옛 chat 키가 없으면 아래 스크립트는 "source value empty"로 멈춘다; 기록용)**
   **두 호스트 root `.env`에 Telegram 정본 두 키를 먼저 넣는다**(Manager 설치 전 — 아니면 수집 경보 Telegram이 꺼진다). 값은 옛 키에서
   옮긴다(n150: chat = `KTDM_ALERT_TELEGRAM_CHAT_ID` = 운영 그룹 `-5132489958`, token = `PINVI_TELEGRAM_BOT_TOKEN_DEFAULT`; odroid: tasks.md
   2026-11-24 절차로 같은 값):
   ```bash
   sudo sh -ec 'umask 077; f=/opt/kor-travel-docker-manager/.env; cp -p "$f" "$f.bak-ops-$(date +%Y%m%dT%H%M%S)"
     get() { sed -n "s/^$1=//p" "$f" | tail -n 1; }
     t=$(get PINVI_TELEGRAM_BOT_TOKEN_DEFAULT); c=$(get KTDM_ALERT_TELEGRAM_CHAT_ID)
     [ -n "$t" ] && [ -n "$c" ] || { echo "source value empty — stop (nothing written)" >&2; exit 1; }
     put() { if [ -n "$(get "$1")" ]; then echo "$1: already has a value (kept)"; return; fi
             grep -v "^$1=" "$f" > "$f.tmp"; printf "%s=%s\n" "$1" "$2" >> "$f.tmp"; cat "$f.tmp" > "$f"; rm -f "$f.tmp"; }
     put KT_OPS_TELEGRAM_BOT_TOKEN "$t"; put KT_OPS_TELEGRAM_CHAT_ID "$c"
     for k in KT_OPS_TELEGRAM_BOT_TOKEN KT_OPS_TELEGRAM_CHAT_ID; do printf "%s=%sB\n" "$k" "$(get $k | tr -d "\n" | wc -c | tr -d " ")"; done'
   ```
   - 옛 값이 비어 있으면 아무것도 쓰지 않고 멈춘다. 새 키는 **값이 있는지**로 판단한다(빈 `KEY=` 줄은 지우고 다시 쓴다). 소유·권한은
     `cat >`로 원래 파일에 쓰므로 그대로다. 마지막 줄은 값 길이만 찍는다 — 두 호스트의 길이가 같아야 한다(`bindings.md` U-4).
   - 설치 뒤 `ktdctl targets validate`는 옛 키에 값이 있는데 새 키가 비면 `warning: root .env has … but … is empty`를 stderr에 낸다
     (종료 코드는 그대로 0 — 설정 오류가 아니라 경보가 꺼진 상태다).
   - 옛 `KTDM_ALERT_TELEGRAM_CHAT_ID`는 설치 확인 뒤 지운다(읽는 곳이 없다). 2026-12-12부터 값이 남아 있으면 `ktdctl targets validate`가
     `warning: root .env still has retired KTDM_ALERT_TELEGRAM_CHAT_ID …`를 낸다(종료 코드 0 — 경고 기간; 거부로 올리는 것은 후속).
     **지우기 전 확인**: 지금 release와 남은 직전 release가 둘 다 `bc569771`(#691, 정본 키로 바꾼 release) 이후여야 한다 — 그보다 옛 release로
     롤백하면 그 release는 옛 키를 읽으므로, 그때는 줄을 먼저 되살린다. 저장소 밖 호스트 스크립트가 읽지 않는지도 본다
     (`grep -l KTDM_ALERT_TELEGRAM_CHAT_ID ~/*.sh /etc/systemd/system/*ktdm* 2>/dev/null` → 빈 출력). 지우기(G 아래, 백업은 release 밖 root 0700):
     ```bash
     sudo bash -ec 'R=/opt/kor-travel-docker-manager; f=$R/.env; for s in "$(readlink "$R")" $(ls -d /opt/ktdm-release-* | xargs -n1 basename); do
         git -C /var/lib/kor-travel-docker-manager/src merge-base --is-ancestor bc569771b4f89b4cc112a3013c4628523cd5bb3b "${s#ktdm-release-}"            || { echo "release $s predates bc569771 — keep the line" >&2; exit 1; }; done
       umask 077; exec 9>>/run/lock/kor-travel-docker-manager/global-mutation.lock; flock -n 9
       b=/var/lib/kor-travel-docker-manager/env-backups; install -d -m 0700 "$b"; cp -p "$f" "$b/env.$(date +%Y%m%dT%H%M%S)"
       grep -v "^KTDM_ALERT_TELEGRAM_CHAT_ID=" "$f" > "$f.tmp"; cat "$f.tmp" > "$f"; rm -f "$f.tmp"'
     sudo /opt/kor-travel-docker-manager/backend/.venv/bin/ktdctl targets validate >/dev/null   # stderr에 retired 경고가 없어야 한다
     ```
     `PINVI_TELEGRAM_BOT_TOKEN_DEFAULT`는 PinVi 사용자 알림이 계속 쓴다.
   - **token 교체**: `KT_OPS_TELEGRAM_BOT_TOKEN`을 바꾸면 그 키를 읽는 프로세스를 모두 다시 띄워야 한다 — Manager backend(수집 경보)와
     다섯 앱 API(compose env는 컨테이너 생성 때 고정된다 → Map·PinVi는 재구축/재생성, geo·weather·transport는 각 호스트 compose·배포 env 갱신 뒤
     재생성). 하나라도 빠지면 그 앱만 옛 token으로 401을 받는다.
2. **두 호스트 Manager 설치**(이 PR의 merge commit, 평소 설치 절차). 설치 뒤 `ktdctl targets validate`(경고 없음 확인).
   - 설치 직후 n150 Manager는 `node`(node_exporter) 컨테이너를 등록만 하고 아직 없다고 본다 — 상태 화면에 offline으로 보일 뿐 **경보는
     없다**(수집 경보에 컨테이너 부재 규칙이 없고, 중앙 Prometheus 규칙은 weather job만 고른다 — 2026-12-12 확인). 그래서 3이 설치 뒤여도 된다.
3. **n150 node_exporter**:
   ```bash
   sudo install -D -m 0644 /opt/kor-travel-docker-manager/deploy/host-monitoring/compose-mon.yml /opt/kor-travel-host-monitoring/compose-mon.yml
   sudo docker compose -p kor-travel-host-monitoring -f /opt/kor-travel-host-monitoring/compose-mon.yml up -d
   ```
   odroid는 바꾸지 않는다(이미 같은 이름·포트로 돈다 — 정본 수렴은 T-OPS-01b).
4. **n150 Prometheus 재생성 + gateway 기동**(설치 root에서, `--dry-run` 먼저):
   ```bash
   cd /opt/kor-travel-docker-manager
   sudo docker compose up -d --no-deps --dry-run prometheus kor-travel-prometheus-query-gateway
   sudo docker compose up -d --no-deps prometheus kor-travel-prometheus-query-gateway
   ```
   (Prometheus는 데이터 디렉터리를 유지한다. 30초 cadvisor scrape(I1) 등 미반영 `prometheus.yml` 변경도 함께 붙는다.)
5. **ops_monitor**: 각 호스트에서 `sudo ktdctl ops-monitor provision --dry-run` → `provision` → `verify`(n150: map·pinvi, odroid: geo·weather·transport).
6. **앱 env**: Map·PinVi는 다음 정상 재구축/회전(pinned rebuild·core candidate)에서 compose env가 함께 들어간다 — 이 PR 때문에 따로 재생성하지
   않는다(앱이 아직 읽지 않는 env다). geo·weather(odroid 호스트 compose)와 transport(형제 배포 env)는 각 앱의 콘솔 채택 PR이 배포될 때
   `sudo ktdctl ops-console env <target>` 줄을 붙인다(token은 root `.env`에서 직접 옮긴다).
7. **HAProxy**(소유자·OPNsense): 다섯 앱 API backend의 `timeout tunnel` ≥ 60초 확인(§4.2) — 앱 WS 채택 전에.

### 5.2 확인

```bash
# n150
curl -fsS http://127.0.0.1:12106/metrics | grep -c '^node_pressure_'           # > 0 (PSI)
curl -fsS 'http://127.0.0.1:12102/api/v1/query?query=up{job="kor-travel-node-exporter"}' # host=n150·odroid 둘 다 1
curl -fsS -o /dev/null -w '%{http_code}\n' http://127.0.0.1:12107/health             # 204
curl -fsS 'http://127.0.0.1:12107/api/v1/query?query=vector(1)'                       # status success
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:12107/api/v1/targets        # 404
curl -s -o /dev/null -w '%{http_code}\n' -X DELETE http://127.0.0.1:12107/api/v1/query # 403
curl -s -o /dev/null -w '%{http_code}\n' --path-as-is 'http://127.0.0.1:12107/api/v1/query/../targets' # 404
docker inspect -f '{{.HostConfig.ReadonlyRootfs}} {{.HostConfig.CapDrop}}' kor-travel-prometheus-query-gateway # true [ALL]
# odroid → n150
curl -fsS 'http://192.168.1.14:12107/api/v1/query?query=vector(1)'                    # status success
# 다른 LAN 장비(운영자 PC) → n150
curl -s -o /dev/null -w '%{http_code}\n' http://192.168.1.14:12107/api/v1/query?query=vector(1)  # 403
# 두 호스트
sudo ktdctl ops-monitor verify --json                                                # 종료 0
sudo ktdctl ops-console env transport                                                # odroid — token 줄은 'set'
```

수집 경보 Telegram: 경보 패널의 Telegram 상태가 `disabled_reason` 없음(키가 비면 이유가 보인다).

### 5.3 되돌리기

- gateway: `sudo docker compose rm -sf kor-travel-prometheus-query-gateway`(앱은 지표만 `unavailable`이 된다).
- n150 node_exporter: `sudo docker compose -p kor-travel-host-monitoring -f /opt/kor-travel-host-monitoring/compose-mon.yml down`(Prometheus `up`이
  0이 될 뿐, 다른 영향 없음). Prometheus 설정은 직전 Manager release로 되돌린 뒤 `up -d --no-deps prometheus`.
- `ops_monitor`(앱 DB마다, admin으로): `DROP SCHEMA ops_monitor CASCADE;` — 앱은 함수 없음을 `unavailable`로 처리한다. `ops_monitor_ext`에 이
  PR이 만든 확장이 있으면 `DROP EXTENSION pg_stat_statements; DROP SCHEMA ops_monitor_ext;`(그 DB에 확장이 원래 없었을 때만). 마지막에 bootstrap
  DB에서 `DROP ROLE kt_ops_monitor;`(모든 DB의 `ops_monitor`를 지운 뒤).
- Telegram 키: root `.env` 백업으로 되돌리고 직전 Manager release를 설치하면 수집 경보가 옛 두 키를 다시 읽는다.

## 6. 결박

- `backend/tests/test_ops_console_env_is_derived.py` — 앱 API env == 파생, 토큰이 앱 API 밖으로 새지 않음, gateway 포트·허용 목록·digest·두 경로,
  DB 이름·역할 == 앱 db-init·Map `.env.example`, `ops_console` 오타 거부, 렌더가 토큰을 내지 않음, 수집 경보 키 == 앱 키, node_exporter 정본 파일 ==
  registry 좌표, SQL의 모든 함수가 `SECURITY DEFINER`+search_path.
- `backend/tests/test_consumer_origin_defaults.py` — `KT_OPS_PROMETHEUS_URL`이 R2 소비자로 스캔된다(하한 `_KNOWN_CONSUMERS`).
- `backend/tests/test_prometheus_targets_are_derived.py` — n150 node_exporter static_config.
- `backend/tests/test_ops_monitor_pg18.py` — §3.4.
- [`bindings.md`](bindings.md) B-11·B-12.
