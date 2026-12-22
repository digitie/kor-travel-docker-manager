## 2026-12-23 — 경보 기준을 schedule별로 정한다

- 유가 schedule의 cron에 재시도 시각이 더해지면(transport #471) "주기 내 성공 없음" 창이 24시간 30분에서 14시간 45분으로 준다. 모자란 회차 하나가 실패 4건을 남겨, 다음 회차의 첫 실패에서 연속 실패 5회 경보도 난다. 이 schedule만 `config/plane-watchdog.yml`의 `schedule_overrides`에 정기 간격 8시간과 연속 실패 9회를 적는다. 다른 schedule과 job은 그대로다.
- 재기동 뒤 따로 읽는 run을 10개에서 30개로 늘렸다. 10개로는 창 안의 성공이 잘려 위험 경보가 일찍 날 수 있었다. 읽은 run이 창을 다 덮지 못하면 성공이 없다고 판정하지 않는다.
- 적은 schedule이 돌지 않으면 `schedule_override_unused` 주의 경보를 낸다. 최근 24시간 안에 도는 location에서만 내고, 새로 설치한 곳의 첫 회차 전에는 내지 않는다.
- Transport 교체로 추가될 수 있는 일정에 `rail_amenity_collection_job_schedule` 하나를 더했다(transport #473). 정지 조건은 그대로다.
- 다음: 이 변경이 든 Manager를 설치한 뒤 transport #471과 #473을 배포한다. 되돌릴 때는 transport를 먼저 되돌린다.
