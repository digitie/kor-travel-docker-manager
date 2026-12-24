## 2026-12-24 — 꺼진 일정 경보에 유예, 관리자 로그인 기록 보관 달 수, weather 규칙 갱신

- 배포가 잠시 멈춘 뜸한 일정까지 `long_schedule_off`가 알렸다. 꺼진 것을 처음 본 뒤 한 시간이 지나야 알리게 했다. 처음 본 때는 파일에 남겨 Manager를 다시 시작해도 이어서 센다.
- compose가 pinvi-api와 pinvi-admin-bootstrap에 `PINVI_ADMIN_AUTH_EVENT_RETENTION_MONTHS`를 넘긴다. 기본은 앱과 같은 12달이다. 값이 같으므로 이 설정만으로 동작이 달라지지는 않는다. 잘못된 값은 짝 배포가 앱을 멈추기 전에 걸린다.
- weather 규칙 사본을 #427이 병합된 커밋으로 맞췄다. 저장한 외부 API 키를 쓸 수 없을 때 알리는 규칙이 하나 늘었다. 적용하려면 설치 뒤 `prometheus`를 다시 만든다. 그 지표가 없는 옛 버전에서는 울리지 않는다.
- 백업 cron 안내에서 `CRON_TZ=UTC`를 뺐다. Debian과 Ubuntu의 cron은 이 줄을 읽지 않고 서버 시간대를 쓴다.
