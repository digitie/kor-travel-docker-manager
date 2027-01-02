## 2027-01-02 — feat: PinVi 내 차와 Map 보강 자료의 설정을 전달

- `pinvi-api`에 `PINVI_BLUELINK_*` 네 값을 넘긴다. 넷이 모두 있어야 켜지고, 비우면 기존 동작 그대로다.
- Map 수집 서비스에 `KOR_TRAVEL_MAP_ENCKC_API_KEY`를 넘긴다. Map API가 이 이름을 받으면 C6c 사전 점검이 거절한다.
- `KOR_TRAVEL_MAP_SPOT100_ENABLED`는 Map API와 수집 서비스가 같은 원천을 본다. 이용 조건을 확인할 때까지 꺼 둔다.
- Transport #508의 경보 규칙을 병합 커밋에서 옮겼다. 공항 출발 상태가 30분 넘게 오지 않으면 알리는 규칙이 새로 들어왔다.
- core 배포의 상태 목록(receipt, 보호 입력, probe 출력, 작업 프로세스 입력) 상한을 32 MiB에서 64 MiB로 올리고 한 상수로 모았다.
  Dagster 로그를 매일 정리하지 않는 앱은 목록이 계속 커져, 앞 단계를 통과한 뒤 dry-run에서 거절됐다. 소유자, 권한, checksum 검사는 그대로다.
  항목 수 상한(10만 개)은 그대로다.
- `ALLOWED_EMAILS`로 끝나는 설정은 개인정보라 화면과 실패 출력에서 가린다.
