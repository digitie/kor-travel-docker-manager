## 2026-12-23 — 경보 간격을 schedule별로 정한다

- 유가 schedule의 cron에 재시도 시각이 더해지면(transport #471) "주기 내 성공 없음" 창이 24시간 30분에서 14시간 45분으로 준다. 이 schedule만 정기 간격 8시간을 `config/plane-watchdog.yml`의 `max_gap_overrides`에 적어 창을 그대로 둔다. 다른 schedule은 전처럼 cron으로 계산한다.
- 창만큼의 run을 따로 읽는 판정도 같은 간격을 쓴다.
- 적은 schedule이 돌지 않으면 주의 경보를 낸다. 이름이 바뀌었을 때 지정이 조용히 풀리지 않게 한다.
- 다음: 이 변경이 든 Manager를 설치한 뒤 transport #471을 배포한다.
