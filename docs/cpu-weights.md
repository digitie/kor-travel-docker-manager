# CPU 비중·상한 정책

공용 Dagster plane과 테넌트 컨테이너의 CPU 비중(`cpu_shares`)·상한(`cpus`)의 정본이다. 값은
`docker-compose.yml`에 두고 `backend/tests/test_cpu_weights.py`가 이 규칙과 결박한다. odroid의 호스트 측
compose(`/opt/kor-travel-odroid/compose.yml`, transport 저장소 compose)는 저장소 밖이므로 같은 값을 배포 담당이
옮긴다(아래 §3).

## 1. 왜 바꿨나 (2026-12-03 odroid 실측, 읽기 전용)

- odroid(Cortex-A55 4코어)가 CPU 96.5%로 포화. load average 15 안팎.
- weather code-server와 weather API가 `cpu_shares: 4096`, 공용 daemon·webserver는 지정 없음(기본 1024)이었다.
  CFS 비중은 경합할 때만 효력이 있으므로 포화 상태에서 schedule을 tick하는 daemon이 weather batch run(2시간짜리
  `kma_short_forecast_job` 등, code-server 컨테이너 안에서 도는 run worker)에 1:4로 밀렸다.
- 4096은 n150 시절 "다른 프로젝트의 부하에서 이 컨테이너를 지킨다"(weather `deploy/n150.md`)는 이유로 붙었다. 공용 plane
  합류(ADR-54) 뒤에는 그 컨테이너가 batch 실행 장소이고, 지켜야 할 것은 tick을 내는 daemon이 됐다 — 이유가 뒤집혔다.

## 2. 규칙

| 대상 | `cpu_shares` | `cpus` | 이유 |
|---|---|---|---|
| 공용 daemon·webserver(`kor-travel-dagster-daemon`·`-webserver`) | 2048 | 없음 | schedule tick·sensor·StartRun·GraphQL은 짧고 지연에 민감하다. 상한을 두면 스스로 throttle된다. |
| batch code-server(run worker가 도는 컨테이너) | 기본(1024, 생략) | 2 (4코어 호스트) | 포화 때도 daemon·API 몫으로 최소 2코어를 남긴다. 유휴 때 비중은 비용이 없지만 상한은 batch를 조금 늦춘다 — 받아들인다. |
| API·UI | 기본(1024) | 없음 | 요청 처리. 별도 근거 없이 올리지 않는다. |

- 비중은 상대값이다. 2048 대 1024이면 경합 시 daemon 한 개가 code-server 한 개의 두 배 시간을 받는다. `cpus: 2`는 CFS
  quota(기간 100ms당 200ms)로, 유휴 코어가 있어도 2코어를 넘지 않는다.
- code-server의 비중을 기본보다 올리지 않는다(`test_no_code_server_outweighs_the_default`). 상한은 호스트 코어 수 미만이어야
  한다(`test_code_server_caps_leave_headroom`).

## 3. odroid 적용(배포 담당)

odroid는 이 compose를 쓰지 않는다. 같은 규칙을 호스트 측 정의에 옮긴다.

- `/opt/kor-travel-odroid/compose.yml`: `kor-travel-weather-dagster-code-server`의 `cpu_shares: 4096`을 지우고 `cpus: 2`를
  넣는다. `kor-travel-weather-api`의 `cpu_shares: 4096`도 지운다(API 규칙 — 기본).
- 공용 daemon·webserver는 odroid Manager 설치본(`/opt/kor-travel-docker-manager`)에서 이 compose로 만들어지므로 다음
  plane 수렴(재생성)에서 2048이 붙는다.
- transport code-server는 transport 저장소 compose가 정본이다(`cpus: 2`, transport 쪽 PR).

`docker update --cpu-shares/--cpus`로 컨테이너를 재생성하지 않고 즉시 바꿀 수 있다(실행 중 run에 영향 없음). 다만 다음
재생성 때 compose 값으로 돌아가므로 compose도 같이 바꾼다.

## 4. 기대 효과

- 포화 때 daemon(2048)은 code-server(1024, 최대 2코어)보다 먼저 CPU를 받는다. tick 루프가 batch에 밀려 늦는 일이 줄어든다.
- batch code-server 하나가 4코어를 다 쓰는 일이 없어져 API·daemon·PG가 최소 2코어를 나눠 쓴다.
- batch run은 경합이 없을 때 최대 2코어로 제한되므로 조금 길어질 수 있다. 2시간 `kma_short_forecast_job`처럼 이미 긴 run은
  배포 drain 시간(weather·transport 저장소의 2단계 drain 절차)에 영향을 준다.
