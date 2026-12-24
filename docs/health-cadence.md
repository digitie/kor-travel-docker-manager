# 배포 상태 점검 간격 정합

사용자가 승인한 상태 점검 간격을 Manager Compose 정본에 반영한다. 이미 운영에서90초인 Weather를 다시3배로 늘리지 않고90초로 맞춘다. 데이터 수집 주기와 비즈니스 튜닝은 이 변경의 대상이 아니다.

| 기존 Manager 서비스 키 | 기존 정본 | 목표 |
| --- | --- | --- |
| kor-travel-geo-api | 10s | 30s |
| kor-travel-geo-dagster-code-server | 30s | 90s |
| kor-travel-geo-ui | 10s | 30s |
| kor-travel-weather-api | 10s | 90s |
| kor-travel-weather-dagster-code-server | 30s | 90s |
| kor-travel-dagster-webserver | 30s | 90s |
| kor-travel-shared-postgres | 10s | 30s |
| rustfs | 10s | 30s |

서비스 선언의 변경은 위 기존8개 healthcheck.interval뿐이다. 재구축 outer wait는 아래와 같이 해당 선언에서 파생한다. 검사 Test, timeout/retries/start_period/start_interval, Env, 이미지, 포트, PG 스키마와 자식 worker/orphan 보호를 바꾸지 않는다. Weather Web에는 healthcheck를 새로 만들지 않는다. Transport는 외부 프로젝트로 Manager에 새 서비스를 추가하지 않으며 소유 저장소 PR83의30→90초/legacy DB5→15초 정책과 별도로 연결한다.

Geo580의 운영 override CS 이름과 Manager 서비스 키가 다를 수 있다. 이 저장소는 여기 이미 있는 kor-travel-geo-dagster-code-server 키만 고친다. 배포자는 각 배포 정본의 실제 서비스 이름으로 완성된 Compose와 실행 중인 Config.Healthcheck.Interval을 대조한다.

실행 간격이 늘면 지속 장애 발견도 늦어질 수 있다. 이 변경이 timeout을 늘리거나 readiness를 축소하는 것은 아니다. stdlib bytecode와 Common HTTP 점검은 이미 별도 소스에 있으므로 새 helper를 만들지 않는다.

## 검증과 적용 상태

신규9회귀는 기존 source에서8FAIL/1PASS였고, 수정 후 기존 상태 점검·공용 PG·서비스 참조와 함께134PASS였다. 전체 Compose 구조 대조에서8개 interval 외 모든 필드가 같고 새 서비스는0개다. 전체 Ruff와 frontend35/type-check/lint/build를 통과했다. 실제 Docker/SSH/PG 호출은0이다. 최종 CI·독립 리뷰와 운영 적용/효과는 별도로 확인한다.

소스 머지나 Compose 파일 저장만으로 실행 중인 컨테이너에 적용됐다고 기록하지 않는다. 운영자는 별도 전개 절차로 필요한 대상만 적용하고 API/UI/DB 상태를 보존한다. 동일 구성의 전후 CPU 표본과 실제 점검 횟수·duration·오류 수를 비교하기 전에는 CPU 개선을 확정하지 않는다.

## 재구축 기동 예산

간격만 조정한 첫 CI는2986PASS/38SKIP/5FAIL이었다. 세 시험은 plane의 파생 상한을465초로 고정한 기대값이 낡았고, 두 시험은 CS 기동 창600 + (90 + 10) × 5 = 1100초가 기존900초 compose wait보다 길다는 실제 계약 충돌을 잡았다. 이 실패를 보존하고 guard나 HC 값을 낮추지 않았다.

compose_service._compose_wait_timeout_seconds는 frozen transaction의 서비스 healthcheck에서 start_period + (interval + timeout) × retries + 기존15초 여유를 계산한다. 기존900초는 하한으로 유지하고 기존 허용 최대3600초를 넘거나 잘못된 선언은 runtime stop 전에 거절한다. 무한대기나 임의 큰 상수로 대체하지 않는다. nanosecond render와 duration 문자열, Docker0 기본값을 처리한다.

현재 정본의 최대는 Weather API1140 + 15 = 1155초이고 CS는1100 + 15 = 1115초다. 두 rebuild up 호출은 live checkout 대신 같은 frozen render의 파생값을 전달한다. shared plane의 기존900초 clamp는 유지하고 현재 webserver 파생635초를 그대로 사용한다. HC Test/timeout/retries/start_period는 여전히 그대로다.

보강 뒤 관련 재구축·plane249회귀와 전체 Ruff가 통과했다. 실제 기동 시간이나 CPU 개선을 실행한 결과는 아니다.

## 2026-12-03 — n150 상주 probe 30초(호스트 fork 감축)

odroid 포화 조사(호스트 fork 41/s)를 계기로 Manager compose(n150)에 남은 10초 상주 probe를 30초로 올렸다 — 줄어드는 것은
n150의 fork다. odroid 몫은 아래 호스트 compose 단계다. 판정 창(간격 × retries)은
거의 그대로 두고, 기동은 `start_interval`이 빠르게 덮는다.

| 서비스 | 간격 | retries | 판정 창 |
|---|---|---|---|
| kor-travel-concierge-api | 10s → 30s | 12 → 4 | 120초 그대로(`start_interval: 5s` 추가) |
| kor-travel-map-api | 10s → 30s | 20 → 7 | 200초 → 210초 |
| kor-travel-map-ui | 10s → 30s | 20 → 7 | 200초 → 210초 |
| cadvisor | 10s → 30s | 12 → 4 | 120초 그대로(`start_interval: 5s` 추가) |

`test_no_always_on_probe_runs_more_often_than_every_30_seconds`가 profile 밖 서비스의 상주 간격 30초 이상을 고정한다. odroid
호스트 compose(`/opt/kor-travel-odroid/compose.yml`)의 공용 PG·RustFS·weather Valkey는 아직 10초다(Manager 정본은 PG·RustFS
30초) — 배포 담당이 옮긴다(`docs/cpu-weights.md` §3과 같은 경로). plane watchdog의 storage 질의는 세션 재사용으로 바꿨다
(`docs/plane-watchdog.md` §4).

## 공용 daemon 후속

PR511의 공용 daemon interval360/start_interval45와 빌드 bytecode 준비는
[별도 후속 범위](daemon-health-cadence.md)로 정산한다. 위 기존8개 interval 정책은 유지한다.

## 2026-12-12 — code-server healthcheck heartbeat 파일(H1 2단계)

code-server 다섯 개의 healthcheck을 Common heartbeat 래퍼(같은 프로세스) + `find /tmp/kt-heartbeat -mmin +2 -exec python -I -m kortravelcommon.heartbeat check … {} +`(아래 바깥 escalation)로 바꿨다 —
판정 규칙과 주기는 그대로, 점검마다 Python+grpc를 띄우지 않는다. 설명은 compose 머리 "공용 plane code-server의 healthcheck" 주석.
정지 판정: 래퍼 스레드가 자기 gRPC 포트로 serving 경로를 4초 예산으로 돌아야 갱신하므로 proxy가 멈추면 파일이 낡는다(로컬 Docker
SIGSTOP 실측 unhealthy → SIGCONT healthy). **배포 게이트**: 각 code-server 이미지가 Common 0.1.0.dev7(`088fa94`, #115 병합 커밋) 이상이어야 한다.

**바깥 escalation(적대 리뷰 P1).** GIL을 쥔 채 정지한 code-server는 래퍼 스레드도 멈춰 스스로 PID 1을 끝내지 못하고 Docker는
unhealthy를 재시작하지 않는다. 그래서 healthcheck은 파일이 2분 넘게 낡았을 때만 `python -I -m kortravelcommon.heartbeat check
--max-age 120 --escalate-after 600 --escalate-never-healthy-after 1800 --hold-while-run-workers --escalate-ceiling 7200`(별도
프로세스)를 띄우고, 그 check가 writer를 SIGKILL한다. 신선하면 find만 돈다. 기동 중에는 낡은 표지 때문에 start_interval마다 check가 뜬다.

**배포 게이트(강제).** 아래 H1 1단계 절의 사전 점검(`h1_preflight.py`, Manager mutation 경계·release admission에서 자동)이 escalation healthcheck에 dev7을 요구한다. 수동으로는 `docker compose config --format json | python3 scripts/h1-image-capability-preflight.py [서비스...]`가 0이어야
`up`한다 — curl·heartbeat healthcheck을 받은 서비스마다 이미지에 그 능력이 있는지 일회성 컨테이너로 확인하고 모자라면 1로 끝난다.

## 2026-12-12 — HTTP 점검을 curl exec로, 앱 컨테이너 init(H1 1단계)

점검마다 인터프리터를 띄우던 HTTP 전용 healthcheck을 같은 curl argv(exec, 셸 없음)로 바꿨다 — geo-api·geo-ui·concierge-api·map-api·map-ui·
pinvi-api·weather-api. `curl -q --silent --fail --location --max-redirs 0 --max-time <N> --max-filesize 1048576 --noproxy * --output /dev/null <url>`
(`--max-redirs 0`이면 3xx는 실패 47 — strict 2xx, 응답 1MiB 상한은 `Content-Length`가 있을 때만 — bookworm curl 7.88은 chunked 본문에
`--max-filesize`를 강제하지 않는다 —, 전체 시간 상한은 늘). 주기·timeout·retries·start_period는 그대로이고 `--max-time`은 각
서비스의 옛 HTTP 예산(concierge 2초, weather 3초, 나머지 4초)이다. URL은 컨테이너 listen 포트 변수(`*_CONTAINER_PORT` 등)로 쓴다.

pinvi-web에는 healthcheck을 새로 둔다 — pinvi H1 A 이미지의 HEALTHCHECK가 기본 CMD 포트 3000을 보므로 listen 포트(`${PINVI_WEB_PORT:-12805}`)로
덮어야 한다(`/`는 정적 첫 화면 200, redirect 없음). **전환형**(적대 리뷰 P1 — 배포 순서 교착): n150의 지금 pinvi-web 이미지에는 curl이 없고,
pinvi H1 A 이미지는 compose healthcheck이 없으면 자기 HEALTHCHECK(3000)으로 unhealthy가 된다. 그래서 pinvi-web만 `CMD-SHELL`로 curl이 있으면
curl, 없으면 Node fetch(같은 포트·strict 2xx·redirect 비추종·4초)를 쓴다 — 이 compose와 pinvi 이미지 중 어느 쪽을 먼저 배포해도 healthy다.
후속 `T-H1-PINVI-WEB-EXEC`에서 curl exec로 줄인다. 같은 서비스와 pinvi-web에 `init: true`를 더했다(n150 실측 좀비 map-api 3·map-ui 6·pinvi-web 4·pinvi-api 1 — npm·sh가 남긴 자식).

로컬 x86 자식 CPU(30회 평균): `python -I -m kortravelcommon.http_health` 25.8 ms, `python -c urllib` 비슷, `node -e` 29.5 ms → curl 5.9 ms.
odroid는 Python 분당 약 7.5회·Node 6.7회 spawn이었다(읽기 전용 `docker inspect`).

**배포 순서(원자 단위).**

1. 프로젝트 H1 A 이미지(curl 포함)를 먼저 각 호스트에 배포한다 — geo-ui(geo #665), weather-api(weather #349), map-api·map-ui(map #1646),
   concierge-api(concierge #294). geo-api·pinvi-api 이미지에는 이미 curl이 있다. Transport frontend·admin·fuel web은 Transport 저장소
   compose 몫이다(Transport #372 — fuel-web은 새 fuel 이미지 검증·`images.yml` 갱신과 같은 배포).
2. 그다음 이 compose(Manager #685)를 적용한다. pinvi-web은 위 전환형이라 pinvi #866 이미지보다 **앞이든 뒤든** 된다(앞이면 Node 갈래,
   뒤면 curl 갈래). 다만 pinvi #866 이미지를 #685 **없이**(지금 n150 compose — pinvi-web healthcheck 없음) 먼저 올리면 이미지 HEALTHCHECK가
   3000을 봐 unhealthy이므로, pinvi 이미지는 #685와 같은 배포 또는 그 뒤에 올린다.
3. 2단계(code-server heartbeat, Manager #687)는 Common `py-v0.1.0.dev7`(앞 실행 파일로 escalation하지 않는 수정) 핀 이미지가 배포된 뒤다.

**배포 게이트(강제, 적대 리뷰 P1).** 판정은 `backend/src/kor_travel_docker_manager/services/h1_preflight.py` 하나이고, Manager가 compose를 바꾸는
두 낮은 경계가 **compose에 넘길 바로 그 렌더**(stdin, 이미지가 sha256 ID로 고정된 경우 포함)로 mutation 전에 부른다 — 모자라면 Docker를
건드리지 않고 멈춘다(건너뛰기 스위치 없음).

- `ComposeService._run_unlocked`(frozen 단일 파일 렌더 `-f -`): `ensure`, pinned rebuild(`_run_pinned_runtime_rebuild_compose` →
  `_run_frozen_recovery` → `run`), shared plane converge, 서비스 rotate·설정 변경 재생성(`docker_service`)이 모두 지난다.
- `service_release_compose._run_mutation`(`docker [--host H] compose … -f -`): release candidate(UI·core·geo·weather·pinvi)와 current recreate.
  대상 daemon도 호출자와 같다(`--host`를 그대로 쓴다).
- **release admission(재리뷰 P1-2)**: 위 경계는 컨테이너를 만드는 순간이라, 그 전에 runtime을 멈추거나 snapshot·backup·migration을 하는
  경로는 실패가 서비스를 내린 채 남긴다(Weather는 migration까지 적용된 채). 그래서 후보 경로는 멈춤·snapshot·backup·migration·첫 재생성
  **전**, plan 모드(`execute=False`)에서도 같은 렌더·같은 daemon으로 `service_release_compose.preflight_capabilities`를 부른다 — Weather
  (`admission`: runtime 세 서비스 + migration이 필요하면 migration one-shot), Transport core(`admission`, state snapshot 전), Geo·PinVi
  (역할별 순차 재생성 전 — 한쪽만 바뀐 채 멈추지 않게), UI 후보(plan 보고).
- **Concierge 활성화(재리뷰 P1-1)**: `concierge_activation._activate_canonical_concierge_locked`의 `up --force-recreate --no-build`는 위
  경계를 지나지 않는다 — 바로 앞 `config --format json`으로 해석한 문서로 같은 판정을 하고, 모자라면 `ConciergeActivationError`로
  재생성 전에 멈춘다(예: curl 없는 옛 Concierge API 이미지로 되돌리는 재생성).
- **공용 Dagster 컷오버(재리뷰 P1-1)**: `scripts/dagster-shared-cutover.sh`의 `tup`(compose `up -d --no-deps`)은 `h1_guard`가 같은 compose
  파일·env의 `config --format json`(legacy-dagster profile 포함)을 설치본 CLI에 넣어 막는다. 펜스(`b-drain`) 전과 되돌리기 재생성 전에도
  한 번 본다. pinned 스위치는 Manager pinned rebuild(위 경계)를 지나므로 따로 보지 않는다.

`up`·`create`·`run`만 본다(컨테이너를 새로 만드는 명령 — `restart`는 옛 정의를 그대로 쓴다). 서비스를 명시하지 않은 `up`은 렌더 전체,
`--no-deps`가 없으면 `depends_on` 닫힘까지다. 확인하는 능력:

| 렌더에서 | 이미지에 요구 |
|---|---|
| `CMD curl …`(절대 경로 포함) | `curl --version` |
| `CMD-SHELL …` | `sh -c true`, 안에 curl이 있으면 curl도 |
| pinvi-web 전환형(`command -v curl` … `node`) | curl **또는** node |
| `<python> [플래그…] -m kortravelcommon.heartbeat`(healthcheck) | 그 인터프리터로 `check_heartbeat` import, `--escalate-*`이면 py 0.1.0.dev7(`check_heartbeat(pid1_started=…)`) |
| 같은 래퍼가 `command`에 | 위 import + `--probe module:factory` import, 그리고 entrypoint(compose 덮어쓰기 > 이미지 `ENTRYPOINT`)의 절대 경로 스크립트가 `kortravelcommon.heartbeat`를 안다(Map `dagster-entrypoint.sh`의 18-argv 봉인 분기) — tini·sh 같은 통과형은 제외 |

이미지가 로컬에 없으면 "lacks curl"이 아니라 **"이미지를 찾을 수 없다(로컬에 없음·pull 안 됨)"**로 멈춘다(`docker image inspect` 먼저).
`--no-build` 없는 `up`이 `build:`로 만들 이미지만 확인을 건너뛴다(고정 배포 경로는 모두 `--no-build`). `--build`면 `build:`가 있는 서비스는
같은 tag를 이 호출에서 새로 만드므로 옛 로컬 이미지로 판정하지 않고 건너뛴다(재리뷰 P2-a — 빌드 뒤 확인은 하지 않는다). docker 호출 자체가
실패하면(시간 초과·실행 불가) "curl이 없다"가 아니라 **docker 오류**로 보고하고 캐시하지 않는다(재리뷰 P2-b — 회복 뒤 다시 본다).

**entrypoint 판정의 한계(재리뷰 P2-c).** heartbeat 래퍼 `command`의 entrypoint 점검은 휴리스틱이다: entrypoint 중 **절대 경로** 스크립트가
`kortravelcommon.heartbeat`를 언급하면 통과, 언급하지 않아도 argv 봉인 문구(`sealed`·`launch contract`, 대소문자 무시)가 없으면 통과다
(Geo `ktg-dagster-entrypoint`·Transport `/entrypoint.sh`처럼 `exec "$@"`로 넘기는 스크립트). 그래서 (1) 봉인하면서 그 문구를 쓰지 않는
스크립트, (2) PATH 이름(상대 경로)으로 가리킨 스크립트, (3) 바이너리 entrypoint는 판정하지 못한다(거짓 음성). 지금 봉인 entrypoint는 Map
`dagster-entrypoint.sh` 하나이고 그 문구를 쓴다 — 새 프로젝트가 argv를 봉인하면 같은 문구를 쓰거나 이 판정을 고친다. 점검은 `docker image inspect`와
`docker run --rm --network none --user 0 --pull never --entrypoint …` 일회성 컨테이너이고, 이미지 ID·능력 단위로 프로세스 안에 캐시한다.
Manager 밖 렌더(odroid 호스트 compose 등)를 손으로 바꿀 때는 같은 판정을 CLI로 본다:
`docker compose config --format json | python3 scripts/h1-image-capability-preflight.py [서비스...]`(0 통과, 1 모자람, 2 모르는 서비스).

**odroid 호스트 compose(저장소 밖, Codex 배포 몫).** odroid의 geo·weather 서비스는 이 compose가 아니라 `/opt/kor-travel-odroid/compose.yml`
(project `kor-travel-odroid`)에서 돈다(`config/docker-targets.yml` releases geo·weather). #685는 그 파일을 바꾸지 않는다. 2026-12-12 읽기
전용 관측(적대 리뷰 A): geo-api `CMD python`(이미지에 `/usr/bin/curl` 있음), geo-ui `CMD node`(curl 없음), weather-api `CMD python`(curl 없음),
셋 다 `init` 없음. 손으로 바꿀 것(각 이미지가 준비된 뒤, 위 CLI로 렌더를 먼저 확인):

- `kor-travel-geo-api`: `test: ["CMD", "curl", "-q", "--silent", "--fail", "--location", "--max-redirs", "0", "--max-time", "4", "--max-filesize", "1048576", "--noproxy", "*", "--output", "/dev/null", "http://127.0.0.1:<geo-api listen 포트>/v1/healthz"]`, `init: true`. 지금 이미지로 바로 가능.
- `kor-travel-geo-ui`: 같은 argv로 `/login`(`/`는 307), `init: true` — geo #665 이미지 배포 뒤.
- `kor-travel-weather-api`: 같은 argv(`--max-time 3`)로 `/health`, `init: true` — weather #349 이미지 배포 뒤.
- 주기·timeout·retries·start_period는 지금 값을 그대로 둔다. `kor-travel-shared-postgres`·`kor-travel-rustfs`·`kor-travel-weather-valkey`
  10초 → 30초(`start_period`·`start_interval` 유지)는 같은 파일의 별도 drift 정리다.
- 반영은 그 서비스만 `docker compose -p kor-travel-odroid up -d --no-deps <서비스>`(Manager release 경로를 쓰면 위 게이트가 자동으로 막는다).

## 2026-12-23 — Weather·Concierge 웹 상태 점검

두 웹에는 상태 점검이 없어 서버가 응답하지 않아도 `running`으로 보였다. `/login`이 200인지 보는 점검과 `init: true`를 넣었다.

| 서비스 | 방식 | 간격 | 기동 창 |
|---|---|---|---|
| kor-travel-weather-web | curl exec | 90초(Weather API와 같음) | 300초 |
| kor-travel-concierge-ui | curl이 있으면 curl, 없으면 Node | 30초 | 600초(`build` 모드가 먼저 빌드한다) |

Concierge MCP에도 2026-12-24에 점검을 넣었다. 30초마다 curl로 `/health`를 부르고, 답이 오면 코드와 상관없이 정상으로 본다. `/health`가 없는
옛 이미지는 404로 답하기 때문이다. Manager 화면의 원격 상태는 이와 달리 200~399일 때만 정상이라, 옛 이미지에서는 `down`으로 보인다.

운영 Weather 웹은 따로 둔 Compose로 뜬다. `deploy/web-start`의 patch를 적용해야 점검이 붙는다(`docs/prod-deployment.md` §7.1).
