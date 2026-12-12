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
| kor-travel-map-valkey | 10s → 30s | 6 → 3 | 60초 → 90초 |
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

code-server 다섯 개의 healthcheck을 Common heartbeat 래퍼(같은 프로세스) + `find /tmp/kt-heartbeat -mmin +2 -exec false {} +`로 바꿨다 —
판정 규칙과 주기는 그대로, 점검마다 Python+grpc를 띄우지 않는다. 설명은 compose 머리 "공용 plane code-server의 healthcheck" 주석.
정지 판정: 래퍼 스레드가 자기 gRPC 포트로 serving 경로를 4초 예산으로 돌아야 갱신하므로 proxy가 멈추면 파일이 낡는다(로컬 Docker
SIGSTOP 실측 unhealthy → SIGCONT healthy). **배포 게이트**: 각 code-server 이미지가 Common 0.1.0.dev7(`088fa94`, #115 병합 커밋) 이상이어야 한다.

**바깥 escalation(적대 리뷰 P1).** GIL을 쥔 채 정지한 code-server는 래퍼 스레드도 멈춰 스스로 PID 1을 끝내지 못하고 Docker는
unhealthy를 재시작하지 않는다. 그래서 healthcheck은 파일이 2분 넘게 낡았을 때만 `python -I -m kortravelcommon.heartbeat check
--max-age 120 --escalate-after 600 --escalate-never-healthy-after 1800 --hold-while-run-workers --escalate-ceiling 7200`(별도
프로세스)를 띄우고, 그 check가 writer를 SIGKILL한다. 신선하면 find만 돈다. 기동 중에는 낡은 표지 때문에 start_interval마다 check가 뜬다.

**배포 게이트(강제).** `docker compose config --format json | python3 scripts/h1-image-capability-preflight.py [서비스...]`가 0이어야
`up`한다 — curl·heartbeat healthcheck을 받은 서비스마다 이미지에 그 능력이 있는지 일회성 컨테이너로 확인하고 모자라면 1로 끝난다.
