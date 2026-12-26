# weather 경보 평가·발송

> 결정: [ADR-70](decisions.md#adr-70-weather-경보-규칙은-n150-중앙-prometheus가-평가하고-발화는-수집-경보plane-watchdog가-telegram으로-보낸다).
> 발송 규칙의 정본은 [plane-watchdog.md](plane-watchdog.md) §3.4·§7, 임계값은 `config/plane-watchdog.yml`.

## 1. 중앙 구성과 Weather 경로

| 무엇 | 어디 | 비고 |
|---|---|---|
| weather API `/metrics` | odroid `12201` | bearer token 필요(없으면 401) — `KOR_TRAVEL_WEATHER_METRICS_TOKEN` |
| weather code-server metrics | odroid `12203` | 중앙 Prometheus만 부른다([ports.md](ports.md) "포트를 부르는 곳") |
| 수집·규칙 평가 | n150 중앙 Prometheus `kor-travel-prometheus`(`12102`) | job `kor-travel-weather-api`·`kor-travel-weather-dagster`, 규칙 `config/prometheus/rules/*.yml` |
| 발송 | n150 Manager backend 수집 경보 규칙 `prometheus_alerts` | `/api/v1/alerts`의 firing → 대시보드·로그·Telegram |
| weather 자체 Prometheus(`14104`) | 없음 | odroid에 두지 않는다(ADR-70). registry·compose 잔재도 지웠다(T-MGR-06p) |
| Alertmanager | 없음 | ADR-58 결정 11 그대로 |

흐름: weather API·code-server → (n150 Prometheus 수집, API 30초·code-server 15초) → 규칙 평가(`for:`는 Prometheus가 센다) → firing →
수집 경보가 평가 주기(`interval_seconds`)마다 읽음 → 위험이면 Telegram 바로, 주의면 매일 `digest_hour_kst` 요약.

## 2. 수집 설정(파생물)

`config/prometheus/prometheus.yml`의 job은 registry에서 파생된다(`services/prometheus_targets.py`, B-8).

- `kor-travel-weather-api`: registry 컨테이너 `kor-travel-weather-api`의 `metrics_path`와 `metrics_bearer_secret`
  (`kor-travel-weather-metrics-token`) → `authorization.credentials_file: /run/secrets/kor-travel-weather-metrics-token`.
  `prometheus` 서비스가 그 이름의 compose secret을 받는다(원천은 root `.env` `KOR_TRAVEL_WEATHER_METRICS_TOKEN`).
- `kor-travel-weather-dagster`: code-server의 `metrics_port`(12203)와 `metrics_job`(weather 규칙이 고르는 이름).

- weather API 수집 주기는 `metrics_interval: 30s` — 그 `/metrics`는 수집마다 DB를 읽어서 전역 15초면
  odroid 부하가 두 배다. code-server는 전역 15초.

규칙이 고르는 job이 파생 job인지, secret 배선, 규칙 디렉터리 bind, 수집 주기는 `backend/tests/test_prometheus_rules.py`가 본다.

**job 이름 변경(series 끊김)**: code-server job은 `kor-travel-weather-dagster-code-server` → `kor-travel-weather-dagster`로 바뀐다.
옛 job label의 series는 거기서 끊기고 새 이름으로 새 series가 시작된다. 저장소의 Grafana에는 datasource만 있어(대시보드 없음) 깨질
것이 없지만, 손으로 만든 대시보드·쿼리가 `job="kor-travel-weather-dagster-code-server"`를 쓰면 새 이름으로 고친다.

## 3. 규칙 사본

`config/prometheus/rules/kor-travel-weather.yml`은 weather `deploy/prometheus/alerts.yml`의 사본이다. 머리 주석
`# source: kor-travel-weather@<40자 sha> deploy/prometheus/alerts.yml`이 어느 commit인지 말한다. 손으로 고치지 않는다.

**odroid에 배포된 weather release와 같은 commit이어야 한다.** 규칙이 아직 배포되지 않은 metric을 `absent()`로 고르면 거짓으로
울리고, 배포됐는데 사본이 옛것이면 새 경보가 평가되지 않는다.

앱을 규칙이 쓰는 지표가 없는 이전 버전으로 되돌릴 때는 규칙을 먼저 뺀다. 그 규칙이 없는 앞 Manager로 되돌리고 §5의 명령으로 `prometheus`만 다시 만든
뒤 앱을 되돌린다. Manager에는 경보 하나만 끄는 설정이 없다. 예: Weather의 `ktw_collection_locations`가 없어지면 `KorTravelWeatherLocationsUnknown`이 울린다.

중앙 후보는 아래 여덟 사본을 평가한다. 각 파일 첫 줄이 승인한 원문 좌표다. 실제 배포와 일치하는지는 전환 전에 별도로 확인한다.

| 앱 | 사본 파일 | 규칙 수 |
|---|---|---:|
| Manager | `kor-travel-docker-manager.yml` | 7 |
| Geo | `kor-travel-geo.yml` | 5 |
| Weather | `kor-travel-weather.yml` | 19 |
| Pinvi | `pinvi.yml` | 3 |
| Map | `kor-travel-map.yml` | 7 |
| Concierge | `kor-travel-concierge.yml` | 6 |
| Forest | `kor-travel-forest.yml` | 8 |
| Transport | `kor-travel-transport.yml` | 9 |

## 4. 사본 갱신 절차

1. 설치 기록으로 각 앱의 승인 commit을 확인하고 `services/prometheus_stage.py`의 `rule_paths`가 가리키는 파일을 그 Git 객체에서 읽는다. Pinvi는 `infra/prometheus/alerts.yml`, 나머지는 `deploy/prometheus/alerts.yml`이다. Manager는 #738 기준 원문을 쓰고 후보에서 바뀌지 않았는지 대조한다.
2. registry·Compose·수집 설정을 `check_sources`로 검사하고 그 결과와 승인 SHA, 원문으로 `rule_copy`를 만든다. 머리 한 줄을 제외한 모든 바이트를 대조한다. 규칙과 관계없는 주석도 원문대로 둔다.
3. `pytest backend/tests/test_prometheus_rules.py backend/tests/test_prometheus_targets_are_derived.py`와 CI의 Prometheus 2.53.1 `promtool check config`로 전체를 검사한다. 합성 자격과 격리된 서버로 두 인증 job에서 정상 200, 302 실패, 이동 대상 요청 0건을 확인한다.
4. 기준본과 후보를 각각 해당 버전의 생성기로 검증한다. 이번 전환은 설정 9경로(registry·Compose·수집 설정·사본 6개)와 별도 심사한 코드·시험·문서를 한 번에 승인한다. 단일 파일용 검사기를 그대로 쓰거나 중간 단계의 성공 기록을 대신 만들지 않는다.

## 5. 적용 체크리스트(n150 — odroid는 바꾸지 않는다)

### 전환 전

- 한 앱이라도 준비되지 않으면 묶음 전체를 보류한다. 기존 12대상과 양쪽 Manager·Dagster daemon·watchdog·node-exporter, 실행 중인 Map·Pinvi 세대, Geo UI, Weather API·code-server와 중지 상태를 대조한다. Weather API에서 `ktw_sync_state_pairs`가 한 건 이상인지 확인한다. 없으면 `KorTravelWeatherSyncStateUnknown`이 잘못 발화할 수 있다.
- 중앙과 같은 출발지에서 두 신규 API의 직접 경로, 지표 본문, 응답 시간과 15초 간격 부하를 확인한다. Map(`127.0.0.1:12701/metrics`)은 지표 활성화, 전용 키 누락·오류 401과 정상 200을 모두 확인한다. Concierge(`127.0.0.1:12601/metrics`)는 인증 헤더 없이 200이어야 한다. 403이면 중단하고 키나 접근 허용 범위를 바꾸지 않는다. Transport와 Geo는 앱과 n150의 root `.env`에 같은 전용 값을 넣은 뒤 이 구성이 든 Manager를 설치한다. Transport는 앱이 지표를 켠 뒤에 `prometheus`를 다시 만든다.
- Map과 Weather는 서로 다른 전용 자격을 쓴다. 파일 권한, 실제 공급 경로와 200을 확인하고 값은 인자·출력·기록에 남기지 않는다. 두 job의 `follow_redirects: false`는 첫 요청을 암호화하지 않는다. Weather 원격 HTTP 구간의 전송 경계 승인을 따로 확인한다.
- 독점 작업 창에서 직전 설치·실행 바인딩, 실제 마운트 경로와 내용, 이미지 ID, 프로젝트, 실행 사용자, 자격 메타데이터와 TSDB를 확인한다. 구 릴리스가 정리 대상에 들어가지 않도록 하고 복구본과 복구 승인을 확보한다. 기준과 실물이 다르면 중단한다.

### 전환과 인수

1. [운영 배포 절차](prod-deployment.md)에 따라 새 생성기를 포함한 해당 Manager wheel과 승인 키트를 설치한다. `pin rebind-execution`과 `pin verify`를 함께 수행한다. 앱 재빌드나 전체 스택 재시작은 하지 않는다.
2. n150의 실제 C6c·Compose 렌더와 `ktdctl targets validate`를 통과하고 변경 직전에 보호 대상과 세 bind를 다시 대조한다. 승인된 프로젝트에서 `prometheus`만 `up -d --no-deps --no-build --pull never --force-recreate prometheus`로 한 번 재생성한다. compose에는 `--project-directory`·`--env-file`·`-f`를 모두 설치 root(`/opt/kor-travel-docker-manager`)의 전체 경로로 준다. release 실제 경로에서 실행하면 설정과 규칙 bind가 그 release에 묶인다. 재설치만 하거나 reload하면 기존 컨테이너가 옛 경로를 계속 읽을 수 있다.
3. 새 컨테이너 ID와 실제 로드한 설정·규칙·두 인증 파일의 메타데이터, 이미지·TSDB 동일성, 비대상 서비스 불변을 확인한다. 기동 120초 이후 `/api/v1/targets`의 11개 job·14개 대상 각각에서 서로 다른 정상 수집 3회를 확인한다. `/api/v1/rules`의 6그룹·41규칙 본문과 평가 상태를 대조한다.
   승인 키트의 지표 선택자 23건을 모두 검사한다. Map의 `kor_travel_map_db_pool_wait_seconds_bucket`은 `le="1.0"`과 `le="10.0"`을 각각 확인한다. 10초 구간을 빠뜨린 이전 22건 결과로는 인수하지 않는다.
4. 기동 11분 이후 다시 검사한다. `/api/v1/alerts`와 대시보드 수집 경보의 읽기·유지·전달을 대조한다. 재기동 유예 중에는 기존 경보가 유지될 수 있다([수집 경보](plane-watchdog.md) §3.4). Weather의 `KorTravelWeatherScrapeDown`은 위험 등급이며 `critical_alertnames`에는 이 경보와 `KorTravelWeatherSyncStateUnknown`이 있다. 예기치 않은 pending·firing은 원인을 분류할 때까지 인수를 보류한다.
5. 공개 도메인에서 로그인·대시보드·로그아웃과 WebSocket 재연결 반복 여부를 확인한다. 긴 `for`와 다음 실행 시점은 후속 확인으로 남긴다.

### 중단과 복구

연결이 끊기면 명령을 반복하지 말고 현재 설치와 컨테이너 상태부터 다시 확인한다. 경보만으로 자동 복구하지 않는다.
복구가 승인되면 직전 Manager 설치와 실행 바인딩을 함께 복원·검증하고 이전 설정·자격·이미지로 중앙 Prometheus만 재생성한다.
TSDB는 삭제하지 않는다. 직전 대상과 경보 전달, 보호 서비스 상태를 다시 확인한다.

## 6. 소유자가 넣을 것

- `KT_OPS_TELEGRAM_CHAT_ID`(두 호스트 root `.env`, ADR-73 — 옛 `KTDM_ALERT_TELEGRAM_CHAT_ID`는 퇴역): 경보를 받을 **사람이나 그룹의 chat id**. 봇 자신의 id(토큰 앞 숫자)를 넣으면
  Telegram이 403을 돌려주고 한 통도 가지 않는다. 봇에게 먼저 말을 건 계정·그룹의 id여야 한다.
- 즉시 깨울 weather 경보를 더 정하려면 둘 중 하나: weather 규칙의 `severity`를 `critical`로(weather 저장소에서, §4로 사본 갱신) 또는
  Manager `critical_alertnames`에 이름 추가(release 변경).
