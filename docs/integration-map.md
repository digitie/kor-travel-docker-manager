# 배포·수집·경보 연동 경로

앱이 경보 규칙의 원본을 관리한다. Manager는 배포된 버전을 확인한 뒤 중앙 수집과 규칙 평가를 연결한다.

| 경계 | 확인 위치 | 확인할 동작 |
|---|---|---|
| 소비 범위 | [kor-travel-common.lock.json](../kor-travel-common.lock.json) | 패키지 버전과 잠금 파일 경로를 대조한다. |
| API | [backend/src/kor_travel_docker_manager/main.py](../backend/src/kor_travel_docker_manager/main.py) | 잘못된 입력의 응답과 공개 필드, 관리자 권한을 확인한다. |
| 관리 화면 | [frontend/src/app/layout.tsx](../frontend/src/app/layout.tsx) | 세션 변경 후 이전 데이터가 남는지 확인한다. |
| 배포 대상 | [config/docker-targets.yml](../config/docker-targets.yml) | 예약 상태와 실행 주체가 둘 이상 생기지 않는지 확인한다. |
| 검사 | [.github/workflows/common-adoption.yml](../.github/workflows/common-adoption.yml) | 공용 검사기의 고정 리비전과 이 저장소의 실제 검사 범위를 확인한다. |
