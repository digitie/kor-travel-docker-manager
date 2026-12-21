## 2026-12-21 — refactor: Pinvi 날씨 직접 조회와 Map 날씨 연동 설정 정리

- Map 날씨 적재 연결과 Pinvi의 Map 날씨 선택 설정을 전환 순서에 맞춰 정리한다. 날씨 서비스와 교통·장소 연결은 유지한다.
- Manager의 Map 코드 서버에서 Weather 관리자 자격·주소·제한 시간을 제거하고 Pinvi API의 Map 날씨 옵션 5개를 제거했다. Weather 읽기 자격은 pinvi-api에만 전달한다. 교통·장소·Map Valkey 및 Weather·Prometheus 설정은 유지한다. 전환·원복 순서는 `docs/docker-management.md` 7.3d에 기록했다.
- 회귀 시험은 이전 구성에서 2건 실패를 확인한 후 관련 3파일 218건을 통과했다. 합성 입력으로 #747과 양쪽 호스트의 Compose 렌더를 대조해 위 8개 키 외 차이 없음을 확인했다. 운영 변경은 없었다.
- 다음: Weather와 Pinvi 직결을 확인한 후 Map 전환을 진행한다. 구 실행 환경과 승인된 일정 상태는 원복에 대비해 보존한다.
