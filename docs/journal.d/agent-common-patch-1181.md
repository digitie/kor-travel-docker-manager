## 2026-12-30 — 공용 실행·백업 도구와 Python 검사 기준 정렬

- 실행 도구와 백업 도구가 같은 제작 커밋을 참조한다. Python 검사와 테스트 기대값을 맞춘다.
- [Common #382](https://github.com/digitie/kor-travel-common/pull/382)의 Python 1.19.1 제작 커밋 `dc906a64f1c22832e2639c882a563a2e117faf6c`과 UI·tokens·toast 1.18.1 중 이 앱이 사용하는 패키지를 반영한다. 정책 기준은 [Common #383](https://github.com/digitie/kor-travel-common/pull/383)의 병합본 `7835473e45c9df50eedd7a1fabc6caa1a7c7735d`이다.
- CI는 PR에서 의존성 캐시를 읽고 main 푸시에서만 새 항목을 저장한다.
- 주기를 단축한 직후 직전 긴 주기를 새 지연으로 오인하지 않도록 감시한다. 첫 조회, 다음 tick과 유예 시간 이후에는 기존 판정을 유지한다.
- 설치용 wheel과 공용 Dagster 호스트 입력을 맞춘다. 수집 주기 변경 직후에는 새 일정의 첫 실행 기회를 기다린 뒤 지연 여부를 판단한다.
- 공개 웹과 분리한 PinVi 관리 포트의 접근 경로만 선택적으로 제한할 수 있게 한다. 공개 웹 및 API의 접근 정책이나 프록시 신뢰 단계는 자동 변경하지 않는다.
