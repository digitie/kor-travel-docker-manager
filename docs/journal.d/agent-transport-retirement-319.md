## 2026-12-21 — refactor: Map 교통 연결과 전용 Valkey 배포 설정 정리

- 날씨·교통 직결이 모두 확인된 뒤 쓰는 구성이다. Map의 교통 자격·조회 설정과 전용 Valkey 기동·볼륨 선언을 제거했다. 기존 데이터·컨테이너·볼륨은 삭제하지 않는다.
- Pinvi API만 전용 Transport 주소와 자격을 받는다. 기존 교통 스위치·동시성, Map 장소 인증과 C6c 격리, Odroid 외부 서비스와 Prometheus는 유지한다.
- 두 호스트 대상 검증과 합성 Compose 모델 대조로 배포 차이를 확인했다. 이전 registry의 인프라 기동 실패 경로도 시험한다.
- 다음: [전환 순서와 원복](docker-management.md#73b-map-valkey-map-adr-114--adr-59)에 따라 실제 응답·권한·일정·mount를 별도로 확인한다. 운영 적용은 하지 않았다.
