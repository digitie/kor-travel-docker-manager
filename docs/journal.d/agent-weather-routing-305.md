## 2026-12-21 — refactor: Pinvi 날씨 직접 조회와 Map 날씨 연동 설정 정리

- Manager의 Map 코드 서버에서 Weather 관리자 자격·주소·제한 시간을 제거하고 Pinvi API의 Map 날씨 옵션 5개를 제거했다. Weather 읽기 자격은 pinvi-api에만 전달한다. 교통·장소·Map Valkey 및 Weather·Prometheus 설정은 유지한다. 전환·원복 순서는 `docs/docker-management.md` 7.3d에 기록했다.
- 회귀 시험은 이전 구성에서 2건 실패를 확인한 후 관련 3파일 218건을 통과했다. 합성 입력으로 #747과 양쪽 호스트의 Compose 렌더를 대조해 위 8개 키 외 차이 없음을 확인했다. 운영 변경은 없었다.
- Odroid Transport 전용 Valkey의 루프백 포트를 [포트 정책](ports.md#odroid-transport-전용-valkey)에 예약했다. 외부 Compose 소유이며 Manager의 실행 대상은 추가하지 않았다. 기존 Map 교통 조회·데이터는 유지한다.
- 격리한 두 호스트의 `targets validate --json`, Ruff와 OpenAPI 검사를 통과했다. 백엔드 전체는 5,563건 통과, 86건 건너뜀, 경고 10건이다. 운영 시험은 수행하지 않았다.
- 다음: Weather와 Pinvi 직결을 확인한 후 Map 전환을 진행한다. 구 실행 환경과 승인된 일정 상태는 원복에 대비해 보존한다.
