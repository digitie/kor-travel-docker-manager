# CPU 비중·상한과 5분 특보 슬롯 예약

공용 Dagster plane과 테넌트 컨테이너의 CPU 비중(`cpu_shares`)·상한(`cpus`), 그리고 weather run 슬롯 예약의 정본이다.
값은 `docker-compose.yml`·`config/docker-targets.yml`에 두고 `backend/tests/test_cpu_weights.py`·
`test_shared_dagster_host_instance.py`가 결박한다. odroid의 Dagster plane·weather는 이 compose가 아니라 호스트 측
`/opt/kor-travel-odroid/compose.yml`(project `kor-travel-odroid`, 저장소 밖)에서 돈다 — §4의 호스트 단계를 배포 담당이 한다.

## 1. 실측 (2026-12-03 odroid, 읽기 전용)

- odroid(Cortex-A55 4코어) CPU 96.5%, load 15 안팎. cgroup v2.
- weather code-server·API `cpu_shares: 4096`, 공용 daemon·webserver는 지정 없음(기본 1024).
- **5분 특보가 늦은 원인은 daemon tick이 아니라 run 큐다.** tick은 제시간(약 1초)이었고, 특보 run(실제 작업 약 8초)의
  생성→시작 대기가 24시간 p50 145초·p90 422초·최대 879초였다. 특보 218회 중 106회는 weather location 상한(3)을 batch
  run이 다 쥔 때(p50 204초), 87회는 공용 전체 상한(5)이 찬 때였다. 막힘이 없을 때도 p50 79초(dequeue + run worker 기동 25~30초).
- weather batch는 I/O·DB 대기 위주다 — 단기예보(평균 120분, 7일 최장 236분)가 평균 약 0.34코어.

## 2. CPU 비중·상한 규칙

| 대상 | `cpu_shares` | `cpus` | 이유 |
|---|---|---|---|
| 공용 daemon·webserver | 2048 | 없음 | schedule tick·sensor·StartRun·GraphQL은 짧고 지연에 민감하다. 상한을 두면 스스로 throttle된다. |
| weather code-server | 기본(1024, 생략) | **없음** | I/O 위주 batch라 상한은 CPU를 아끼지 못하고 run이 슬롯을 더 오래 쥐며 worker 기동만 늦춰 특보 큐 대기를 키운다. |
| transport code-server | 기본 | 2 | 관측 0.1~0.8코어 — 상한은 안전망일 뿐 평소 닿지 않는다(transport 저장소 compose). |
| weather API | 4096(odroid 호스트 compose) 그대로 | 없음 | 요청 지연에 민감하다. 낮추지 않는다. |
| 그 밖의 API·UI | 기본 | 없음 | 별도 근거 없이 올리지 않는다. |

- 비중은 경합할 때만 효력이 있다(유휴 비용 0). cgroup v2에서 Docker/runc는 `cpu_shares`를 `cpu.weight`로 바꾸는데 선형이
  아니다 — 기본(1024 → weight 100) 대비 **2048은 약 1.74배, 4096은 약 3배**다(2배·4배가 아니다).
- code-server의 비중을 기본보다 올리지 않는다(`test_no_code_server_outweighs_the_default`). 상한을 두면 호스트 코어 수
  미만이어야 한다(`test_code_server_caps_leave_headroom`).

## 3. 특보 슬롯 예약

weather는 특보 두 job(`kma_regional_alert_events_job` 5분, `kma_weather_alerts_job` 매시)과 export 사전 구성
(`weather_export_prebuild_job`)을 뺀 모든 job에 `kortravelweather/capacity=batch`를 단다(weather `capacity.py`). odroid 호스트
튜닝(`hosts.odroid.dagster_tag_concurrency_limits`)은 **weather location 4·batch 3**이다(전역 5 그대로) — 슬롯 하나는 늘 예약
job 몫이다. 5분 특보와 export 사전 구성은 `dagster/priority` 10이라 전역 상한이 찰 때도 다음 빈 슬롯을 먼저 받는다.

- 왜 4·3인가: batch 수요가 평균 약 2.21 동시 실행(weather 2.26 − 예약 0.05, 24시간)이다. batch 2면 coalescing schedule이 매시 tick을
  건너뛰어 nowcast·초단기·AirKorea·상세 상태가 Map의 :25/:40 읽기 때 낡는다. batch는 그대로 3, 늘어난 1자리가 예약 몫이다.
- ADR-69(2026-11-28, 전역 6과 함께 weather 4 → 같은 날 되돌림)와 다르다: 전역은 5 그대로이고 batch 동시 실행은 늘지 않는다.
- 추정 효과(같은 24시간 재생): weather 상한이 특보를 막던 106회(49%)가 사라진다. 나머지는 "막힘 없음" 분포(p50 약 80초,
  p90 약 270초)에 가까워진다 — 남는 80초는 dequeue·run worker 기동 비용이다.
- **남는 위험**: transport 3 + weather batch(최대 3)가 전역 5를 채우면 예약 job도 전역 슬롯을 기다린다. 그때는 priority 10으로
  다음 빈 슬롯을 먼저 받는다(transport 5분 run은 짧아 슬롯이 자주 빈다). 같은 날 전역 상한이 찼던 특보 생성 시점은 87/218회였다.
- 매시 특보(`kma_weather_alerts_job`, 평균 약 6분)는 batch일 때 큐 대기 p50 502초였다 — 예약에 넣었다. 매시 약 6분 예약 슬롯을
  쓰므로 그 사이 5분 특보는 batch가 3 미만일 때만 weather 슬롯을 얻는다.

## 4. odroid 적용(배포 담당)

1. CPU(재생성 없이 즉시, 실행 중 run 영향 없음):
   `docker update --cpu-shares 2048 kor-travel-dagster-daemon kor-travel-dagster-webserver`,
   `docker update --cpu-shares 1024 kor-travel-weather-dagster-code-server-latest`. weather API는 그대로 둔다.
2. 같은 값을 `/opt/kor-travel-odroid/compose.yml`에 옮긴다: `kor-travel-dagster-daemon`(약 738행)·`kor-travel-dagster-webserver`
   (약 805행)에 `cpu_shares: 2048`, `kor-travel-weather-dagster-code-server`의 `cpu_shares: 4096` 삭제. API의 4096은 유지.
3. 슬롯 예약 — **instance 설정이 두 군데다.**
   - 지금 daemon·webserver는 Manager가 렌더한 `/var/lib/kor-travel-docker-manager/dagster-instance/<sha>.yaml`을 붙이고 있다. 이
     release를 설치하고 `ktdctl dagster-instance-config prepare`/`show --json`으로 새 파일(weather 4·batch 3)을 만든다.
   - 그런데 `/opt/kor-travel-odroid/compose.yml`은 daemon을 **호스트 파일** `/opt/kor-travel-odroid/config/dagster-shared/dagster.yaml`로
     정의한다. 그 파일에도 같은 두 값(`dagster/code_location`=weather 4, `kortravelweather/capacity`=batch 3)을 넣는다 — 안 그러면 호스트
     compose 전체 `up -d`가 daemon을 상한 없는 설정으로 재생성한다. 두 파일의 tag 상한 목록이 같은지 대조한다.
   - 순서: weather 새 release(tag)가 먼저 → 설정 두 곳 → 공용 daemon(queue 상한은 daemon이 읽는다)과 같은 파일·digest를 쓰는 consumer를
     계획된 창에서 재생성. 순서가 바뀌어도 tag 없는 run은 batch 상한을 받지 않을 뿐 해는 없다.
4. **weather 컨테이너 교체는 언제나 `docker compose … up -d --no-deps <서비스 이름들>`로 한다.** `--no-deps` 없이 올리면 depends_on으로
   공용 PG·plane까지 재생성될 수 있다(위 3의 호스트 파일 문제와 겹치면 tag 상한이 사라진다).
