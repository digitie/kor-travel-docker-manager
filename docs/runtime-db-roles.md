# runtime-db-roles.md — 공용 PostgreSQL 앱 DB의 runtime LOGIN 역할(`<app>_runtime`)

- 정본 지위: Manager 쪽 구현·절차 정본. 결정 근거는 [ADR-74](decisions.md). 권한 계약의 정본은 kor-travel-common
  [`docs/architecture/ops-console.md`](https://github.com/digitie/kor-travel-common/blob/main/docs/architecture/ops-console.md) §5.7
  "금지와 권한 강제"·§13.1 2와 common ADR-022 결정 3("원장 우회는 권한으로 막는다")이다.
- 상태: 저장소 구현(2026-12-12). **운영 적용 전**(§7). 앱 전환은 geo·concierge 에이전트 몫(§6).

## 1. 왜 — 오늘은 역할이 하나라 §5.7 권한이 아무것도 막지 못한다

common §5.7은 원장(`ops_event`·`ops_event_pending`·`ops_event_txmark`·`ops_event_seq`) 직접 쓰기를 **권한으로** 막는다: 원장 함수는 원장 소유
역할의 `SECURITY DEFINER`이고 앱 runtime 역할은 `emit_event` EXECUTE와 `ops_event`·watermark SELECT만 받는다. 원장을 우회한 INSERT·`nextval`은
"`seq` 순서 = commit 순서" 불변 조건을 깨 tailer가 이벤트를 **조용히** 건너뛴다(정확성 결함, 보이지 않는다).

그런데 PostgreSQL에서 GRANT·REVOKE는 객체 소유자를 막지 못한다 — 소유자는 모든 권한을 갖고, 회수돼도 스스로 다시 준다. 앱 프로세스가 DB 소유
역할로 붙으면 common 생성기가 내는 `GRANT EXECUTE … TO <runtime>`은 무의미하다.

**2026-12-12 실측(읽기 전용 — 역할·소유자·DSN 사용자 이름만, 비밀 없음)**:

| 앱 | 호스트 | 앱 DSN 사용자(실행 컨테이너 env) | DB·스키마·표 소유자 | 판정 |
|---|---|---|---|---|
| geo | odroid | `kor_travel_geo_app`(api·code-server) | `kor_travel_geo_app`(표 61) | **단일 역할** |
| concierge | n150 | `kor_travel_concierge_app`(api·mcp·code-server) | `kor_travel_concierge_app`(표 57, `ops_console` 원장 이미 있음 — 함수 ACL `=X/…_app` 자기 자신뿐) | **단일 역할** |
| weather | odroid | `kor_travel_weather_app`(api·code-server) | `kor_travel_weather_app`(표 61) | **단일 역할** |
| transport | odroid | `kor_travel_transport_app`(backend·code-server) | `kor_travel_transport_app`(표 106) | **단일 역할** |
| pinvi | n150 | `pinvi_application_runtime`(api·code-server) | `pinvi_application_runtime`(DB `pinvi`·`pinvi_dagster`, 스키마 전부, 표 80). 옛 M05 NOLOGIN 역할(`pinvi_migration_owner` 등)이 잔재로 남음 | **단일 역할**(이름만 runtime) |
| map | n150 | `ktm_feature_service`(api·code-server) | `ktm_feature_schema_owner`(NOLOGIN, 표 165). `ktm_feature_service`는 그 구성원(**INHERIT false, SET true**) + `ktm_feature_runtime` 등 INHERIT | **역할 분리됨, 단 같은 LOGIN이 `SET ROLE`로 소유자가 된다**(Map ADR-100 — migration이 같은 DSN으로 돈다). 기본 세션은 최소 권한이지만 탈취된 세션은 소유자가 된다 |
| 공용 Dagster | 두 호스트 | `kor_travel_dagster_shared_app` | 같은 역할(`dagster_shared` 표 43) | 단일 역할 — 원장이 없는 Dagster storage라 이 결정의 대상이 아니다 |

forest(n150, 꺼짐)는 `kor_travel_forest_app` 하나로 시작한다 — 앱의 compose가 DSN 하나만 받는다. 역할 분리는 다른 단일 역할 앱과 함께 한다.

곁가지 발견(이 문서 범위 밖, 따로 다룬다): n150 `pinvi` DB의 ACL이 비어 있다(`datacl` NULL = PUBLIC CONNECT·TEMP 기본값) — 다른 앱 DB와 달리 PUBLIC
CONNECT가 회수되지 않았다.

## 2. 모양 — LOGIN 둘, 구성원 관계 0

| 역할 | 뜻 | 누가 만들고 무엇을 받나 | 누가 쓰나 |
|---|---|---|---|
| 소유 역할(`kor_travel_<app>_app`, 오늘 그대로) | DB·스키마·표·원장 함수 소유 | 앱 db-init(변경 없음) | **migration·DDL만** — migration runner one-shot(긴 수명 컨테이너에는 두지 않는다) |
| runtime 역할(`kor_travel_<app>_runtime`, 새로) | 앱 프로세스의 DB 주체 | Manager one-shot: LOGIN·비밀번호·앱 DB CONNECT·(geo) `x_extension` USAGE. **그 밖의 권한은 앱 migration이 준다** | API·MCP·Dagster code-server(run worker) |

runtime 역할의 불변 조건(one-shot이 매번 맞춘다):

- `LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS`.
- **어느 역할의 구성원도 아니다** — 있으면 떼어 낸다(`REVOKE … GRANTED BY <grantor>`). 소유 역할의 구성원이면 `SET ROLE`로 소유자가 되어 분리가
  무의미하다(Map의 오늘 모양이 그렇다).
- **아무것도 소유하지 않는다**(`pg_shdepend` owner 의존 0) — 소유하면 runtime 역할이 아니므로 one-shot이 바꾸지 않고 거부한다.
- 앱 DB CONNECT를 명시적으로 받는다(그 DB의 PUBLIC CONNECT는 앱 db-init이 이미 회수 — one-shot도 멱등으로 한 번 더 한다). **다른 DB를 막는 것은
  그 DB의 db-init 몫이다** — PUBLIC CONNECT가 남은 DB(n150 `pinvi`, §1 곁가지)에는 이 역할도 붙을 수 있다. one-shot은 그런 DB를 찾으면
  `warning - … can also CONNECT to: …`를 stderr에 내고(템플릿 DB 제외) 계속한다 — 고치지 않는다(남의 DB ACL이다).

Manager가 **주지 않는** 것: 앱 표·시퀀스·함수·원장 권한, `ALTER DEFAULT PRIVILEGES`, `pg_read_all_*`·`pg_maintain` 같은 predefined 역할. 앱 객체
권한의 정본은 앱 migration이다(common §13.1 2 "앱 runtime 역할에 권한 부여를 같은 migration에서"). Manager가 앱 표를 알 필요가 없고, 두 곳이
같은 GRANT를 나눠 갖지 않는다.

## 3. one-shot `kor-travel-shared-db-init-<app>-runtime`

| 항목 | 값 |
|---|---|
| 서비스 | `kor-travel-shared-db-init-geo-runtime`, `kor-travel-shared-db-init-concierge-runtime`(본문 하나 = compose `x-runtime-role-command`) |
| 위치 | **어느 target에도 없다**(registry `unowned_services`), compose profile `runtime-role` — `ensure`·`up`이 돌리지 않는다 |
| 실행 | 앱 DB가 있는 호스트의 설치 루트에서 비밀번호를 stdin으로 파이프해 `docker compose run --rm --no-deps -T kor-travel-shared-db-init-<app>-runtime`(아래 명령 — 파이프·`-T` 없이 치면 입력을 기다린다) |
| 비밀번호 | root `.env` `KOR_TRAVEL_GEO_SHARED_RUNTIME_PASSWORD` / `KOR_TRAVEL_CONCIERGE_SHARED_RUNTIME_PASSWORD`를 운영자가 **stdin으로 파이프**한다(`run -T`) → 컨테이너 안 0600 임시 파일 → psql이 `\set rp \`cat …\``로 직접 읽는다(명령줄·env·compose secret 미노출). 32~256자 URI unreserved(`[A-Za-z0-9._~-]`)만 — DSN에 그대로 들어간다 |
| 문장 흔적 | `ALTER ROLE … PASSWORD`를 담은 transaction에서 `pg_stat_statements.track_utility`·`log_statement`·`log_min_duration_statement`·`log_lock_waits`·`log_min_error_statement`를 `SET LOCAL`로 끈다 — 공용 instance는 `pg_stat_statements.track=all`이라 그대로 두면 평문 문장이 통계(PGDATA dump로 영속)·느린 문장/lock 대기 로그에 남는다 |
| 거부(아무것도 안 바꿈) | 비밀번호가 비었거나 형식이 틀림 · 앱 DB가 없거나 소유자가 db-init 소유 역할이 아님(앱 db-init 전) · runtime 역할이 무엇이든 소유 · 다른 역할에 runtime 역할의 구성원 자격이 부여되어 있음 |
| 멱등·회전 | 다시 돌리면 같은 상태이고 비밀번호는 stdin 값으로 바뀐다. 역할 속성·비밀번호·DB 및 스키마 권한은 앱 DB의 한 transaction에서 적용한다 |
| 관리 접속 | 다른 db-init과 같다 — `127.0.0.1:${KOR_TRAVEL_SHARED_DB_PORT}`에 `shared_admin` + `kor-travel-shared-postgres-password` |

**compose secret을 쓰지 않는 이유**(적대 리뷰 #700): 최상위 `secrets:`는 Manager의 compose 변경 검사(`c6c_deployment.
_validate_candidate_external_resource_references` — 일반 `ComposeService.run`·odroid plane 수렴·UI compose 저장)가 문서 전체에서 풀어 보고
`environment is unresolved`로 거부한다(#318 weather token 사고와 같은 모양). secret으로 두면 이 앱 DB가 없는 호스트에도 키가 있어야 하는 전역 전제가
된다. stdin이면 compose는 이 비밀번호를 어디서도 참조하지 않는다 — 키는 그 앱 DB 호스트의 root `.env`에만 있으면 된다.

```bash
cd /opt/kor-travel-docker-manager
sudo sh -c 'sed -n "s/^KOR_TRAVEL_GEO_SHARED_RUNTIME_PASSWORD=//p" .env | tail -n 1 | docker compose run --rm --no-deps -T kor-travel-shared-db-init-geo-runtime'
```

`-T`를 빼면 stdin이 터미널이라 입력을 기다린다. 키가 비었으면 빈 stdin이 되어 형식 오류로 거부한다.

## 4. registry `ops_console.runtime_roles`

geo `[kor_travel_geo_app, kor_travel_geo_runtime]`, concierge `[kor_travel_concierge_app, kor_travel_concierge_runtime]` — 첫째는 오늘 DSN 사용자, 둘째가
runtime 역할이다. `ktdctl ops-monitor provision`이 둘 다에 `ops_monitor` EXECUTE를 준다. **one-shot 전에는 그 DB의 provision·verify가**
`runtime role(s) kor_travel_<app>_runtime do not exist on this instance`로 멈춘다(다른 DB는 그대로 진행) — 배포 순서 §7이 one-shot을 먼저 둔다.
앱 전환이 끝나면 첫째를 뺀다(§6 5).

## 5. 이 분리가 만드는 실패 모드(ADR-50 — 무엇을 새로 만드는가)

| # | 실패 | 언제 | 보이는 모양 | 막는 법 / 되돌리기 |
|---|---|---|---|---|
| F1 | 권한 누락 | DSN 전환 직후 | 42501 `permission denied for table/sequence/function …` | 전환 전 runtime으로 읽기 smoke(§6 3). 되돌리기 = DSN을 소유 역할로 |
| F2 | 새 객체 권한 누락 | 다음 migration 뒤 | 새 표만 42501 | migration에 `ALTER DEFAULT PRIVILEGES FOR ROLE <owner> IN SCHEMA … GRANT …`. 소유 역할이 아닌 역할(admin)이 만든 객체는 적용되지 않는다 |
| F3 | 소유자 전용 동작 | runtime이 DDL·`TRUNCATE`·`REFRESH MATERIALIZED VIEW`·`ALTER`·`CREATE INDEX`·시퀀스 `setval`을 부를 때 | 42501 / `must be owner of …` | PG17+ `MAINTAIN` 권한(REFRESH MV·VACUUM·ANALYZE·REINDEX·LOCK), `TRUNCATE` 권한, 나머지는 소유 역할 `SECURITY DEFINER` 함수로 감싸 EXECUTE만 준다. 적재 job이 표 교체 DDL을 하면 그 job은 소유 역할 one-shot으로 |
| F4 | 소유 DSN이 다시 긴 수명 컨테이너로 | 운영 실수 | 경계가 장식이 된다(조용함) | 소유 비밀번호는 root `.env` 한 키(앱 db-init secret)에만 두고 앱 DSN 값에는 runtime만 둔다. migration runner만 소유 DSN을 조립한다 |
| F5 | 비밀번호 둘 | 회전 | one-shot 재실행부터 앱 DSN 교체·재생성까지 **새 연결이 인증 실패**(열린 연결은 유지) | runtime 회전 = root `.env` 값 교체 → one-shot 재실행 → **바로 이어** 앱 DSN 값 교체 → 재생성. 무중단이 필요하면 역할을 하나 더 두는 대신 저부하 시각에 한다 |
| F6 | provision 순서 | Manager 설치 뒤 one-shot 전 | `ops-monitor provision/verify`가 그 DB만 빨강 | §7 순서. 조용히 넘어가지 않는다 |
| F7 | 복원 | 비-superuser 복원·다른 instance로 복원 | dump의 `GRANT … TO kor_travel_<app>_runtime`이 "role does not exist" | 역할은 cluster 전역이라 per-DB dump에 없다 — 복원 전 one-shot(관리 백업 `db-backup`도 같다). `pg_restore`는 그 GRANT만 경고로 남기고 계속한다 |
| F8 | 문장 흔적의 비밀번호 | `ALTER ROLE … PASSWORD` | 공용 instance는 `pg_stat_statements.track=all`·`log_min_duration_statement=1s`·`log_lock_waits=on`이라 평문 문장이 통계(PGDATA dump)·로그에 남을 수 있다 | one-shot이 그 transaction에서 넷을 `SET LOCAL`로 끈다(실컨테이너 시험이 통계·로그에 없음을 본다). 기존 앱 db-init들의 `ALTER ROLE … PASSWORD`는 같은 노출이 남아 있다(후속) |
| F9 | 임시 객체 | 앱이 도는 중 회전 | runtime 세션의 `TEMP` 표가 `pg_shdepend` 소유로 잡혀 one-shot이 `owns N object(s)`로 거부 | 안전 쪽 거부다 — 그 세션이 끝난 뒤(또는 앱 재생성 뒤) 다시 돌린다 |

## 6. 앱 쪽 후속(geo·concierge 에이전트 — 이 PR은 앱 저장소를 건드리지 않는다)

순서는 바꾸지 않는다: **Manager가 역할·비밀번호를 먼저(§7) → 앱 migration이 권한 → 앱 DSN 전환 → 소유 역할은 migration 전용**.

1. **받는 것**: 역할 `kor_travel_<app>_runtime`(LOGIN, 위 §2 불변 조건), 비밀번호는 그 호스트 root `.env`의 `KOR_TRAVEL_<APP>_SHARED_RUNTIME_PASSWORD`
   (앱은 이 이름을 읽지 않는다 — 운영자가 DSN 값으로 옮긴다). DSN 모양은 오늘과 같고 사용자·비밀번호만 다르다:
   `postgresql+<driver>://kor_travel_<app>_runtime:<password>@127.0.0.1:11000/kor_travel_<app>`.
2. **migration(소유 역할로 실행)**: 원장은 common `LedgerConfig(runtime_roles=["kor_travel_<app>_runtime"], …)`로 다시 생성·재부여(concierge는 이미 만든
   `ops_console` 원장에 runtime 역할 GRANT를 더하는 migration), 앱 표·시퀀스는 앱이 실제로 쓰는 권한만(`SELECT`·`INSERT`·`UPDATE`·`DELETE`,
   시퀀스 `USAGE`), `ALTER DEFAULT PRIVILEGES FOR ROLE kor_travel_<app>_app …`. 역할 이름은 설정값으로 받는다(개발·시험 DB에도 같은 이름의 역할이 있어야
   migration이 돈다 — 개발 compose의 db-init에 같은 역할을 더한다). 앱 CI에 "runtime 역할로 붙어 원장 직접 INSERT가 42501"인 시험을 둔다.
3. **전환 전 smoke**: runtime DSN으로 대표 읽기·쓰기 경로(앱 smoke 명령)와 `SELECT ops_monitor.contract_version()`. 소유자 전용 동작(§5 F3) 목록을
   코드에서 찾아 처리한다 — geo는 적재(full load)·`mv_refresh`(REFRESH MV → `MAINTAIN`)·표 교체 DDL 여부, concierge는 crawl worker의 DDL·`TRUNCATE`.
4. **DSN 전환**: concierge — n150 root `.env` `KOR_TRAVEL_CONCIERGE_DOCKER_DATABASE_URL`의 사용자·비밀번호를 runtime으로 바꾸고(api·mcp·code-server가
   같은 값을 받는다) `ktdctl compose-boundary activate-concierge --confirm`. geo — odroid 호스트 compose(`/opt/kor-travel-odroid/compose.yml`)의 geo
   api·code-server `KTG_PG_DSN`(적재가 DDL을 하면 그 경로는 소유 DSN을 받는 별도 one-shot으로 — §5 F3), Manager root `.env`
   `KOR_TRAVEL_GEO_DOCKER_PG_DSN`(Manager compose geo 서비스용)도 같은 값으로. migration은 소유 DSN을 그 실행에만 넣는다 — 소유 비밀번호는 root
   `.env` `KOR_TRAVEL_<APP>_SHARED_APP_PASSWORD` 그대로다. **concierge는 Manager compose에 migration 서비스가 없다**(손으로 `alembic upgrade head`).
   전환 뒤에는 API 이미지로 일회 실행하고 소유 DSN을 env 파일로 넘긴다(명령줄에 비밀번호를 쓰지 않는다 — 아래는 형태이며 앱 저장소가 확정한다):
   ```bash
   cd /opt/kor-travel-docker-manager
   sudo sh -ec 'umask 077; t=$(mktemp); trap "rm -f $t" EXIT
     pw=$(sed -n "s/^KOR_TRAVEL_CONCIERGE_SHARED_APP_PASSWORD=//p" .env | tail -n 1)
     # 소유 비밀번호가 URI unreserved가 아니면 percent-encoding해서 넣는다.
     printf "DATABASE_URL=postgresql+asyncpg://kor_travel_concierge_app:%s@127.0.0.1:11000/kor_travel_concierge\n" "$pw" > "$t"
     docker compose run --rm --no-deps -T --env-from-file "$t" kor-travel-concierge-api alembic upgrade head'
   ```
   `--env-from-file`과 서비스 `environment:`의 `DATABASE_URL` 중 어느 쪽이 이기는지는 앱 저장소가 확정할 때 실측한다(runtime DSN이 이기면 42501로
   안전하게 실패한다). Manager 쪽 후속(별도 PR): 이 실행을 profile 뒤 one-shot(`kor-travel-concierge-migrate`, 소유 DSN만 받음)으로 굳힌다. geo의 DDL·적재 경로도 같은 방식.
5. **정리**(전환 7일 뒤): Manager PR로 registry `ops_console.runtime_roles`에서 소유 역할을 빼고 `ops-monitor provision`(EXECUTE 회수). 앱의 원장
   `LedgerConfig.runtime_roles`에 소유 역할이 남아 있으면 뺀다.

되돌리기: 4는 DSN 값을 백업으로 되돌리고 재생성(역할·권한은 그대로 둬도 무해). 2는 앱 migration downgrade. runtime 역할은 앱 migration이 그 이름을
참조하는 동안 **지우지 않는다**(지우면 다음 migration이 "role does not exist"로 멈춘다) — 지우려면 앱이 GRANT를 걷어낸 뒤 그 DB에서
`DROP OWNED BY kor_travel_<app>_runtime;`, 그다음 `DROP ROLE kor_travel_<app>_runtime;`.

weather·transport·pinvi는 원장을 채택할 때 같은 one-shot을 하나 더한다(서비스 하나 + secret 하나 + registry 둘째 항목 + `unowned_services`). Map은
자기 모델(ADR-100 — 같은 LOGIN의 `SET ROLE`)이라 이 one-shot을 쓰지 않는다; 원장 우회를 DB가 막게 하려면 Map 저장소가 migration을 별도 LOGIN으로
옮기는 결정을 따로 한다.

## 7. 배포(이 PR은 호스트를 건드리지 않았다)

값은 화면에 내지 않는다. root `.env` = `/opt/kor-travel-docker-manager/.env`(root 0600). 아래 비밀번호 생성은 값을 출력하지 않고 길이만 찍는다.

live `.env` 편집은 다른 손 편집과 같이 host 변경 lock G 아래에서 한다(`docker-management.md` — Manager backend·installer가 같은 파일을 읽는다).

```bash
# 그 호스트에서(KEY = KOR_TRAVEL_CONCIERGE_SHARED_RUNTIME_PASSWORD 또는 KOR_TRAVEL_GEO_SHARED_RUNTIME_PASSWORD)
sudo KEY=<KEY> flock /run/lock/kor-travel-docker-manager/global-mutation.lock sh -ec 'umask 077; f=/opt/kor-travel-docker-manager/.env; cp -p "$f" "$f.bak-runtime-$(date +%Y%m%dT%H%M%S)"
  cur=$(sed -n "s/^$KEY=//p" "$f" | tail -n 1)
  if [ -n "$cur" ]; then echo "$KEY: already has a value (kept)"; else
    grep -v "^$KEY=" "$f" > "$f.tmp"; printf "%s=%s\n" "$KEY" "$(openssl rand -hex 32)" >> "$f.tmp"; cat "$f.tmp" > "$f"; rm -f "$f.tmp"; fi
  printf "%s=%sB\n" "$KEY" "$(sed -n "s/^$KEY=//p" "$f" | tail -n 1 | tr -d "\n" | wc -c | tr -d " ")"'
```

### 7.1 n150 — concierge(Claude)

1. 이 PR merge commit이 든 Manager release 설치(평소 절차). 설치 뒤 `ktdctl ops-monitor verify --target conc`는 concierge가 빨강이다(F6 — 정상, 2~4에서 풀린다).
2. 위 명령으로 `KOR_TRAVEL_CONCIERGE_SHARED_RUNTIME_PASSWORD`(64B).
3. `cd /opt/kor-travel-docker-manager && sudo sh -c 'sed -n "s/^KOR_TRAVEL_CONCIERGE_SHARED_RUNTIME_PASSWORD=//p" .env | tail -n 1 | docker compose
   run --rm --no-deps -T kor-travel-shared-db-init-concierge-runtime'` → 마지막 줄 `ktdm-runtime-role: kor_travel_concierge_runtime ready …`. n150에서는
   `warning - … can also CONNECT to: pinvi`가 함께 나올 것이다(§2, 곁가지 — 별건).
4. `sudo ktdctl ops-monitor provision --target conc` → `sudo ktdctl ops-monitor verify --target conc`(종료 0).
5. 확인(읽기 전용): `sudo docker exec --user postgres kor-travel-shared-postgres psql -U shared_admin -p 11000 -XAtc "SELECT rolcanlogin, rolsuper,
   (SELECT count(*) FROM pg_auth_members WHERE member = r.oid) FROM pg_roles r WHERE rolname = 'kor_travel_concierge_runtime'"` → `t|f|0`.
6. 앱 전환(§6 2~4)은 concierge PR이 배포될 때 — 이 단계에서는 앱 컨테이너를 재생성하지 않는다.

되돌리기(앱이 아직 runtime을 참조하지 않을 때만): ① 직전 Manager release 재설치(registry 둘째 항목이 사라진다) ② `sudo ktdctl ops-monitor provision
--target conc`(runtime의 `ops_monitor` EXECUTE 회수) ③ 관리자로 `kor_travel_concierge`에서 `DROP OWNED BY kor_travel_concierge_runtime;`(CONNECT 등
남은 권한), bootstrap DB에서 `DROP ROLE kor_travel_concierge_runtime;` ④ root `.env`의 키는 값만 비운다(줄을 지워도 compose는 참조하지 않으므로 무해).
①을 건너뛰고 역할만 지우면 그 DB의 provision·verify가 다시 F6 상태가 된다.

### 7.2 odroid — geo(Codex)

1. 이 PR merge commit이 든 Manager release 설치. 롤백 기준에는 Prometheus를 loopback으로 제한한 #697이 포함되어야 한다. 설치 뒤 `ktdctl ops-monitor verify --target geo`는 geo가 빨강(F6).
2. 위 명령으로 `KOR_TRAVEL_GEO_SHARED_RUNTIME_PASSWORD`.
3. `cd /opt/kor-travel-docker-manager && sudo sh -c 'sed -n "s/^KOR_TRAVEL_GEO_SHARED_RUNTIME_PASSWORD=//p" .env | tail -n 1 | docker compose
   run --rm --no-deps -T kor-travel-shared-db-init-geo-runtime'`.
4. `sudo ktdctl ops-monitor provision --target geo` → `verify --target geo`(종료 0).
5. 확인: 7.1 5와 같은 질의(`kor_travel_geo_runtime`) + `SELECT has_schema_privilege('kor_travel_geo_runtime', 'x_extension', 'USAGE')`를
   `-d kor_travel_geo`로 → `t`.
6. 앱 전환(§6 2~4)은 geo PR 배포 때 — odroid 호스트 compose의 `KTG_PG_DSN` 교체도 그때.

되돌리기: 7.1과 같다(`--target geo`, `kor_travel_geo` DB, `kor_travel_geo_runtime`).

## Concierge 운영 관측 보존 역할

`kor-travel-shared-db-init-concierge-ops-maintenance`는 runtime 역할과 같은 방식으로
`kor_travel_concierge_ops_maintenance` 로그인과 Concierge DB CONNECT를 만든다. root `.env`의
`KOR_TRAVEL_CONCIERGE_OPS_MAINTENANCE_PASSWORD`를 표준 입력으로 전달한다. 앱 0036이 부여하는
정비 권한으로 보존 작업을 실행한다.

n150에서 앱 접속을 runtime으로 전환하기 전에 운영 이미지와 정비 DB 접속을 정비 서비스 전용으로 설정한다.
`/etc/kor-travel-docker-manager/concierge-ops-retention.env`는 root 소유 0600으로 만들고
`KTC_OPS_RETENTION_IMAGE`에 0036을 포함한 로컬 API 이미지 ID, `DATABASE_URL`에 정비 역할 접속 값을 둔다.
`deploy/systemd/ktdm-concierge-ops-retention.service`와 `.timer`를 설치한다.
`systemctl start ktdm-concierge-ops-retention.service`가 성공하는지 확인하고 타이머를 활성화한다.
타이머는 KST 06시를 제외하고 매시 08분에 한 번 실행된다.

Manager root `.env`에서 `KOR_TRAVEL_CONCIERGE_OPS_PURGE_INTERVAL_SECONDS=0`으로 API의 자체 보존 작업을 끈 뒤
§6의 앱 접속 전환을 마친다. 접속을 되돌릴 때 타이머를 끄고 이전 접속과 보존 주기를 함께 복구한다.

## 8. 시험

`backend/tests/test_runtime_db_roles.py`:

- 정적 — one-shot의 역할·DB·소유 역할 == registry `ops_console`(둘째·`database`·첫째) == 앱 db-init 기본값, runtime 이름은 literal, compose는 비밀번호
  키를 어디서도 참조하지 않는다(secret·보간 0), one-shot은 profile 뒤·target 밖, `.env.example`에 두 키, 스크립트의 GRANT는 CONNECT·확장 스키마 USAGE
  둘뿐이고 비밀번호는 stdin → 파일로만 읽으며 `ALTER ROLE` 앞에서 통계·로그 넷을 끈다. 새 서비스 둘은 `test_pinned_runtime_rebuild` 지문에도 의도한
  변경으로 들어갔다.
- 실컨테이너(일회용 `postgres:18-alpine`, `--network none`, TCP scram) — 거부 셋(비밀번호 형식·DB 없음/소유자 다름)은 아무것도 만들지 않는다; 역할 속성·
  구성원 0; 자기 DB만 CONNECT; 확장 스키마 함수 호출; 소유 역할이 만든 원장에서 runtime은 `SECURITY DEFINER` `emit_event`로만 쓰고 직접 INSERT·DELETE·
  GRANT 없는 표·`public`/새 스키마 CREATE·`SET ROLE` 소유자·함수 교체가 모두 거부, 대조로 소유 역할의 직접 INSERT는 통과; 재실행이 비밀번호를
  회전하고(옛 값 거부) 드리프트(소유 역할 구성원 + `CREATEDB`)를 되돌림; 무엇이든 소유한 역할은 거부; registry 두 역할로 `ops-monitor provision`·
  `verify` 초록; `track=all`·모든 문장 로그에서도 비밀번호가 `pg_stat_statements`·서버 로그에 없음; PUBLIC CONNECT가 남은 다른 DB를 경고.

## 9. 남은 것

- `ops-monitor verify`는 runtime 역할이 **DB 소유자의 구성원이 된 드리프트**를 보지 않는다(오늘 검사는 superuser·`kt_ops_monitor`·`pg_read_all_stats`·
  `pg_monitor`). one-shot 재실행이 고치지만 감시는 없다 — 후속으로 verify에 "runtime 역할 ∈ datdba 구성원이면 위반"을 더한다(위치와 무관하게,
  소유 역할 자신은 제외).
- 기존 앱 db-init의 `ALTER ROLE … PASSWORD`도 통계·로그 노출(F8)이 있다 — 같은 `SET LOCAL` 넷을 그쪽에 더하는 후속.
- 재실행은 `VALID UNTIL`·`CONNECTION LIMIT`·역할 수준 GUC는 되돌리지 않는다(권한 상승 경로가 아니라 범위 밖).
