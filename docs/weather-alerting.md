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
| weather 자체 Prometheus(`14104`) | 없음 | odroid에 두지 않는다(ADR-70). registry·compose 잔재도 지웠다(T-MGR-06p) |
| Alertmanager | 없음 | ADR-58 결정 11 그대로 |

흐름: weather API·code-server → (n150 Prometheus 수집, 15초) → 규칙 평가(`for:`는 Prometheus가 센다) → firing →
수집 경보가 평가 주기(`interval_seconds`)마다 읽음 → 위험이면 Telegram 바로, 주의면 매일 `digest_hour_kst` 요약.

## 2. 수집 설정(파생물)

`config/prometheus/prometheus.yml`의 job은 registry에서 파생된다(`services/prometheus_targets.py`, B-8).

- `kor-travel-weather-api`: registry 컨테이너 `kor-travel-weather-api`의 `metrics_path`와 `metrics_bearer_secret`
  (`kor-travel-weather-metrics-token`) → `authorization.credentials_file: /run/secrets/kor-travel-weather-metrics-token`.
  `prometheus` 서비스가 그 이름의 compose secret을 받는다(원천은 root `.env` `KOR_TRAVEL_WEATHER_METRICS_TOKEN`).
- `kor-travel-weather-dagster`: code-server의 `metrics_port`(12203)와 `metrics_job`(weather 규칙이 고르는 이름).

- weather API 수집 주기는 `metrics_interval: 30s`(weather 자신의 Prometheus와 같다) — 그 `/metrics`는 수집마다 DB를 읽어서 전역 15초면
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

같은 규약의 다른 사본: `config/prometheus/rules/kor-travel-geo.yml`(geo `deploy/prometheus/alerts.yml`, 규칙
`GeoUiAdminRolesIssue`·`GeoUiScrapeDown`). 갱신은 아래 §4를 저장소 이름·경로만 바꿔 그대로 따른다 — 머리 주석 블록은 유지하고
sha만 고친 뒤 정본 파일을 통째 붙인다(정본 자신의 머리 주석은 본문의 일부로 함께 들어간다). geo 규칙에는 `absent()`가 없어
사본이 앞서도 거짓으로 울지 않고 아무것도 고르지 않는다. `test_every_rule_copy_names_its_source_commit`이 디렉터리의
모든 사본(이후 pinvi 등 포함)의 source 줄을 본다.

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
4. Manager PR → 머지 → §5의 n150 적용(0·2·4·5단계). 규칙 사본만 바뀐 release여도 **`--force-recreate`가 필요하다**(§5-4).

## 5. 적용 체크리스트(n150 — odroid는 바꾸지 않는다)

odroid 쪽 변경은 없다. weather API(12201)·code-server(12203)는 이미 n150에서 닿는다(2026-12-03 n150에서 `/metrics` 401 실측 —
닿고, 인증을 요구한다). 아래는 운영 배포 담당(Codex)이 n150에서 한다. **token 값은 어디에도 출력하지 않는다**(명령줄 인자에도
싣지 않게 `-H @<(…)`로 넘긴다). `<odroid addr>`는 registry `hosts.odroid.addr`다.

```bash
# n150, 0·1단계 공용 — token을 화면·ps에 내지 않고 odroid weather API /metrics를 읽는다.
probe() {
  sudo sh -c 'printf "Authorization: Bearer %s\n" "$(grep -m1 "^KOR_TRAVEL_WEATHER_METRICS_TOKEN=" /opt/kor-travel-docker-manager/.env | cut -d= -f2-)"' \
    | curl -s -H @- "$@" "http://<odroid addr>:12201/metrics"
}
probe -o /dev/null -w '%{http_code}\n'        # 1단계: 200이어야 한다
probe | grep -c '^ktw_sync_state_pairs'        # 0단계: 1 이상이어야 한다
```

0. **순서 게이트 — 하드 스톱.** 규칙 사본의 source commit(지금 `a114e057`, weather #329·#330 머지본 — 수집 정지·credential 없음 경보)이 odroid에서 **이미 돌고 있어야** 한다.
   추가 게이트(#329): `probe | grep -c '^ktw_sync_last_success_age_seconds{'`가 켜진 정규 수집 pair 수와 같고, 각 값이 같은 label의
   `ktw_sync_stall_threshold_seconds`보다 작아야 한다 — 이미 멈춰 있는 수집이 있으면 사본을 올리는 순간 `CollectionStalled`가 울린다
   (오경보가 아니라 그동안 못 보던 정지다). `CollectionStalled`·`CredentialMissing`은 `critical_alertnames`에 넣지 않는다(09시 요약). 적용 전 `probe | grep '^ktw_sync_skipped{' | grep 'reason="credential_missing"'`가 1인 pair가 있으면 24시간 뒤 `CredentialMissing`이 울린다 — key를 복구하거나 그 provider를 끌지 먼저 정한다.
   위 `probe | grep -c '^ktw_sync_state_pairs'`가 **1 이상**이 아니면 여기서 멈춘다(2026-12-03 실측 0 — 그때 odroid는 아직 그 이전
   weather였다). 무시하고 진행하면 `KorTravelWeatherSyncStateUnknown`(`absent()`, `for: 30m`)이 30분 뒤 거짓으로 울리고(이 경보는
   `critical_alertnames`라 바로 Telegram으로 간다) `KorTravelWeatherSyncFailed`는 평가되지 않는다.
1. **token 일치 확인.** `probe -o /dev/null -w '%{http_code}'`가 **200**이어야 한다. **401**이면 n150 root `.env`(root 0600)의
   `KOR_TRAVEL_WEATHER_METRICS_TOKEN`을 odroid weather API가 쓰는 값으로 맞춘다 — odroid 쪽을 바꾸지 않는다(PinVi·Map이 쓰는 weather
   token과는 다른 값이다). 값을 옮길 때도 출력하지 않는다. 맞춘 뒤 다시 200을 확인한다.
2. **Manager 설치.** 이 PR을 담은 trusted release를 n150에 설치한다(`docs/prod-deployment.md`의 설치 절차). backend가 다시 시작하며
   수집 경보 규칙 `prometheus_alerts`가 켜진다.
3. **`.env` 검사.** `ktdctl targets validate`(root `.env` 재정의 거부 등) 통과.
4. **`prometheus` 강제 재생성.**

   ```bash
   sudo docker compose --project-directory /opt/kor-travel-docker-manager up -d --no-deps --force-recreate prometheus
   ```

   `/opt/kor-travel-docker-manager`는 release 디렉터리를 가리키는 symlink이고 컨테이너는 bind를 만들 때의 release 경로에 묶인다.
   `--force-recreate` 없이 `up -d`를 하면 compose 설정 해시가 같을 때(규칙 사본만 바뀐 release, token만 바뀐 `.env`) **아무것도 하지
   않아** 옛 release의 설정·규칙을 계속 읽는다. SIGHUP·`/-/reload`도 옛 경로를 다시 읽을 뿐이다. 데이터 디렉터리는 유지된다.
   **token을 바꿨을 때(1단계)·규칙 사본을 갱신했을 때(§4)도 이 명령 그대로다.**
5. **확인.**
   - `curl -s http://127.0.0.1:12102/api/v1/targets` — `kor-travel-weather-api`·`kor-travel-weather-dagster` 둘 다 `health: up`
     (api가 down이고 `lastError`가 401이면 1단계 token 불일치).
   - `curl -s http://127.0.0.1:12102/api/v1/rules` — 그룹 `kor-travel-weather`의 규칙 **15개**(지금 사본 기준 — promtool `15 rules found`),
     모두 `health: ok`.
   - `curl -s http://127.0.0.1:12102/api/v1/alerts` — 재생성 뒤 **약 10분은 비거나 pending만 보일 수 있다**(Prometheus는 `for` ≤
     for-grace-period 10분인 규칙의 `for`를 처음부터 다시 센다). 수집 경보는 그 동안(기동 시각 + grace + 1분) 해소를 판정하지 않으므로
     이미 알린 경보가 거짓으로 풀리지 않는다 — 패널 점검 항목이 **"유예 중"**("Prometheus 재시작 직후 유예 중 — …뒤부터 해소를
     판정합니다 · 발화 N · 유지 M")으로 보인다. Manager도 함께 재시작했으면 울리던 경보는 `plane-watchdog/held-alerts.json`에서
     되살아나므로 `for`가 긴 규칙이 유예 뒤에도 pending이어도 풀리지 않는다(plane-watchdog §3.4).
   - 대시보드 `서비스 관리 › 수집 경보`의 점검 항목 "중앙 Prometheus 경보 읽기"가 정상, "Prometheus 경보 규칙(weather 등)"이 정상 또는 발화.
   - **적용 직후 예상되는 발화**: `KorTravelWeatherSyncFailed`는 provider/dataset마다 "가장 최근에 끝난 run이 failed·partial"인
     동안 켜지는 상태 경보다. 적용 직후에는 최근 48시간 안 마지막 run이 실패한 쌍이 `cause="unclassified"`(원인 서명이 붙기 전에 실패한
     run)로 한꺼번에 울린다 — 정상이다. `severity: warning`이라 Telegram에는 바로 가지 않고 다음 매일 요약에 묶여 오며, 그 쌍의 다음
     run이 성공하면 풀린다(`keep_firing_for: 15m`만큼 늦게).
6. **Telegram.** `KT_OPS_TELEGRAM_CHAT_ID`(ADR-73 정본 — 옛 `KTDM_ALERT_TELEGRAM_CHAT_ID`는 퇴역)가 소유자 chat id로 들어가 있어야 밖으로 나간다(§6). 없으면 화면에 "chat이 비어 있어
   보내지 않습니다"로 보이고 경보는 패널·로그에만 남는다.

**즉시 발송(위험)**: 사본의 weather 규칙은 모두 `severity: warning`이다. 사본을 고치지 않고 Manager 쪽에서 올릴 경보는
`config/plane-watchdog.yml` `prometheus_alerts.critical_alertnames`다 — 지금 `KorTravelWeatherScrapeDown`(odroid 다운·token 401)과
`KorTravelWeatherSyncStateUnknown`(sync 상태 조회 실패). 둘 다 다른 weather 경보를 모두 침묵시키는 단절이라 09시 요약을 기다리지 않는다.

되돌리기: 이전 Manager release로 재설치 → 4단계와 같은 `--force-recreate` 명령. weather 쪽은 바뀐 것이 없다. 수집 경보만 끄려면
`config/plane-watchdog.yml`의 `prometheus_alerts.enabled: false`(release 변경)다.

## 6. 소유자가 넣을 것

- `KT_OPS_TELEGRAM_CHAT_ID`(두 호스트 root `.env`, ADR-73 — 옛 `KTDM_ALERT_TELEGRAM_CHAT_ID`는 퇴역): 경보를 받을 **사람이나 그룹의 chat id**. 봇 자신의 id(토큰 앞 숫자)를 넣으면
  Telegram이 403을 돌려주고 한 통도 가지 않는다. 봇에게 먼저 말을 건 계정·그룹의 id여야 한다.
- 즉시 깨울 weather 경보를 더 정하려면 둘 중 하나: weather 규칙의 `severity`를 `critical`로(weather 저장소에서, §4로 사본 갱신) 또는
  Manager `critical_alertnames`에 이름 추가(release 변경).
