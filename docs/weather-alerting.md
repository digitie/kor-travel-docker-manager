# weather 경보 평가·발송

> 결정: [ADR-70](decisions.md#adr-70-weather-경보-규칙은-n150-중앙-prometheus가-평가하고-발화는-수집-경보plane-watchdog가-telegram으로-보낸다).
> 발송 규칙의 정본은 [plane-watchdog.md](plane-watchdog.md) §3.4·§7, 임계값은 `config/plane-watchdog.yml`.

## 1. 지금 구성

| 무엇 | 어디 | 비고 |
|---|---|---|
| weather API `/metrics` | odroid `12201` | bearer token 필요(없으면 401) — `KOR_TRAVEL_WEATHER_METRICS_TOKEN` |
| weather code-server metrics | odroid `12203` | 인증 없음(odroid 방화벽 exporter 집합) |
| 수집·규칙 평가 | n150 중앙 Prometheus `kor-travel-prometheus`(`12102`) | job `kor-travel-weather-api`·`kor-travel-weather-dagster`, 규칙 `config/prometheus/rules/*.yml` |
| 발송 | n150 Manager backend 수집 경보 규칙 `prometheus_alerts` | `/api/v1/alerts`의 firing → 대시보드·로그·Telegram |
| weather 자체 Prometheus(`14104`) | 없음 | odroid에 두지 않는다(ADR-70). registry 잔재 정리는 T-MGR-06p |
| Alertmanager | 없음 | ADR-58 결정 11 그대로 |

흐름: weather API·code-server → (n150 Prometheus 수집, 15초) → 규칙 평가(`for:`는 Prometheus가 센다) → firing →
수집 경보가 평가 주기(`interval_seconds`)마다 읽음 → 위험이면 Telegram 바로, 주의면 매일 `digest_hour_kst` 요약.

## 2. 수집 설정(파생물)

`config/prometheus/prometheus.yml`의 job은 registry에서 파생된다(`services/prometheus_targets.py`, B-8).

- `kor-travel-weather-api`: registry 컨테이너 `kor-travel-weather-api`의 `metrics_path`와 `metrics_bearer_secret`
  (`kor-travel-weather-metrics-token`) → `authorization.credentials_file: /run/secrets/kor-travel-weather-metrics-token`.
  `prometheus` 서비스가 그 이름의 compose secret을 받는다(원천은 root `.env` `KOR_TRAVEL_WEATHER_METRICS_TOKEN`).
- `kor-travel-weather-dagster`: code-server의 `metrics_port`(12203)와 `metrics_job`(weather 규칙이 고르는 이름).

규칙이 고르는 job이 파생 job인지, secret 배선, 규칙 디렉터리 bind는 `backend/tests/test_prometheus_rules.py`가 본다.

## 3. 규칙 사본

`config/prometheus/rules/kor-travel-weather.yml`은 weather `deploy/prometheus/alerts.yml`의 사본이다. 머리 주석
`# source: kor-travel-weather@<40자 sha> deploy/prometheus/alerts.yml`이 어느 commit인지 말한다. 손으로 고치지 않는다.

**odroid에 배포된 weather release와 같은 commit이어야 한다.** 규칙이 아직 배포되지 않은 metric을 `absent()`로 고르면 거짓으로
울리고, 배포됐는데 사본이 옛것이면 새 경보가 평가되지 않는다.

## 4. 사본 갱신 절차(weather 규칙이 바뀐 weather release가 odroid에 배포된 뒤)

1. 배포된 weather commit을 확인한다(odroid 배포 기록 또는 weather `docs/journal.md`의 배포 항목).
2. weather 체크아웃에서 그 commit의 파일로 사본을 통째 바꾸고 머리 주석의 sha만 고친다:

   ```bash
   SHA=<배포된 weather commit 40자>
   { sed -n '1,/^groups:/p' config/prometheus/rules/kor-travel-weather.yml | sed '$d' \
       | sed "s/kor-travel-weather@[0-9a-f]\{40\}/kor-travel-weather@$SHA/"
     git -C <weather 체크아웃> show "$SHA:deploy/prometheus/alerts.yml"; } > /tmp/kor-travel-weather.yml
   mv /tmp/kor-travel-weather.yml config/prometheus/rules/kor-travel-weather.yml
   ```

3. 검사: `docker run --rm --entrypoint promtool -v "$PWD/config/prometheus/rules:/r:ro" prom/prometheus:v2.53.1 check rules /r/kor-travel-weather.yml`,
   backend `pytest backend/tests/test_prometheus_rules.py`. 규칙이 새 job 이름을 고르면 registry(`metrics_job`)부터 맞춘다.
4. Manager PR → 머지 → §5의 n150 적용(2·4·5단계만).

## 5. 적용 체크리스트(n150 — odroid는 바꾸지 않는다)

odroid 쪽 변경은 없다. weather API(12201)·code-server(12203)는 이미 n150에서 닿는다(2026-12-03 n150에서 `/metrics` 401 실측 —
닿고, 인증을 요구한다). 아래는 운영 배포 담당(Codex)이 한다. 값은 어디에도 출력하지 않는다.

0. **순서 게이트 — weather 먼저.** 규칙 사본의 source commit(지금 `c4af8706`, weather #328 머지본)이 **odroid에서 이미 돌고 있어야**
   Manager를 적용한다. 그 전이면 weather API가 `ktw_sync_state_pairs`·`ktw_sync_failing`을 내지 않아
   `KorTravelWeatherSyncStateUnknown`(`absent()`, `for: 30m`)이 30분 뒤 거짓으로 울리고 `KorTravelWeatherSyncFailed`는 평가되지 않는다.
   확인: odroid weather API 이미지가 그 commit인지 배포 기록으로 보거나, 1단계 뒤 n150에서 token을 붙인 `/metrics`에
   `ktw_sync_state_pairs`가 있는지 본다(값·token은 출력하지 않는다 — `grep -c '^ktw_sync_state_pairs'`).
1. **token 일치 확인(읽기 전용).** odroid weather API 컨테이너의 `KOR_TRAVEL_WEATHER_METRICS_TOKEN`과 n150 root `.env`의 같은 이름이
   같은 값인지 **해시로만** 비교한다(예: 각 호스트에서 값을 `sha256sum`에 흘려 앞 12자만 본다). 다르면 n150 root `.env`(root 0600)를
   odroid 값으로 바꾼다 — weather API 쪽을 바꾸지 않는다(PinVi·Map이 쓰는 weather token과는 다른 값이다).
2. **Manager 설치.** 이 PR을 담은 trusted release를 n150에 설치한다(`docs/prod-deployment.md`의 설치 절차). backend가 다시 시작하며
   수집 경보 규칙 `prometheus_alerts`가 켜진다.
3. **`.env` 검사.** `ktdctl targets validate`(root `.env` 재정의 거부 등) 통과.
4. **`prometheus` 재생성.** 설정·규칙은 Manager release 트리의 bind라 새 release를 보려면 컨테이너를 다시 만들어야 한다(SIGHUP이나
   `/-/reload`는 옛 release 경로를 다시 읽는다). 설치 root에서 `docker compose -f docker-compose.yml up -d --no-deps prometheus`
   (또는 대시보드의 재생성). 데이터 디렉터리는 유지된다.
5. **확인.**
   - `curl -s http://127.0.0.1:12102/api/v1/targets` — `kor-travel-weather-api`·`kor-travel-weather-dagster` 둘 다 `health: up`
     (api가 down이고 `lastError`가 401이면 1단계 token 불일치).
   - `curl -s http://127.0.0.1:12102/api/v1/rules` — 그룹 `kor-travel-weather`, 규칙 수가 사본과 같고 `health: ok`.
   - `curl -s http://127.0.0.1:12102/api/v1/alerts` — firing 목록(있으면 수집 경보 패널에 같은 수가 보인다).
   - 대시보드 `서비스 관리 › 수집 경보`의 점검 항목 "중앙 Prometheus 경보 읽기"가 정상, "Prometheus 경보 규칙(weather 등)"이 정상 또는 발화.
   - **적용 직후 예상되는 발화**: `KorTravelWeatherSyncFailed`는 provider/dataset마다 "가장 최근에 끝난 run이 failed·partial"인
     동안 켜지는 상태 경보다. 적용 직후에는 최근 48시간 안 마지막 run이 실패한 쌍이 `cause="unclassified"`(원인 서명이 붙기 전에 실패한
     run)로 한꺼번에 울린다 — 정상이다. `severity: warning`이라 Telegram에는 바로 가지 않고 다음 매일 요약에 묶여 오며, 그 쌍의 다음
     run이 성공하면 풀린다(`keep_firing_for: 15m`만큼 늦게).
6. **Telegram.** `KTDM_ALERT_TELEGRAM_CHAT_ID`가 소유자 chat id로 들어가 있어야 밖으로 나간다(§6). 없으면 화면에 "chat이 비어 있어
   보내지 않습니다"로 보이고 경보는 패널·로그에만 남는다.

되돌리기: 이전 Manager release로 재설치 → `prometheus` 재생성. weather 쪽은 바뀐 것이 없다. 수집 경보만 끄려면
`config/plane-watchdog.yml`의 `prometheus_alerts.enabled: false`(release 변경)다.

## 6. 소유자가 넣을 것

- `KTDM_ALERT_TELEGRAM_CHAT_ID`(n150 root `.env`): 경보를 받을 **사람이나 그룹의 chat id**. 봇 자신의 id(토큰 앞 숫자)를 넣으면
  Telegram이 403을 돌려주고 한 통도 가지 않는다. 봇에게 먼저 말을 건 계정·그룹의 id여야 한다.
- 즉시 깨울 weather 경보가 있으면 weather 규칙의 `severity`를 `critical`로 — weather 저장소에서 정하고 §4로 사본을 맞춘다.
