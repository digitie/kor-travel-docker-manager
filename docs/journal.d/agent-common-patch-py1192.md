## 2026-12-30 — 관리자 설정 페이지 분리와 공용 코드 1.19.2 적용

- 시스템 메뉴의 설정을 /settings로 분리하고 직접 접근·권한과 이전 진입점을 확인한다. 관리자 서비스와 백업 사본의 제작 버전과 해시를 대조한다. 별도 호스트 이미지의 실행 모듈과 진입점은 이전과 같은지 검증한다.
- [Common #388](https://github.com/digitie/kor-travel-common/pull/388)의 Python 1.19.2 제작 커밋 `06c584f6d889920cc1ac115fda8741d6b702e321`과 [검사 기준](https://github.com/digitie/kor-travel-common/commit/9cc2902c0d8eb3f15f148e09b9aed5fdad452b30)을 적용한다. 화면 패키지는 1.18.1을 유지한다.
- DB 스키마와 기존 수집 주기는 변경하지 않는다.
