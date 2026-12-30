## 2026-12-30 — Transport 재시도 센서 교체 검사

- Transport의 작업별 센서 세 개와 통합 센서 `transport_infra_retry` 사이의 교체를 검사한다. 기존 상태가 서로 다르거나 대상 작업이 맞지 않으면 발행을 막는다.
- 후보의 기본 상태가 `STOPPED`인지 확인하고 발행 뒤 복원할 상태를 결과에 담는다. Python 갱신 범위는 백엔드와 백업 사본이며 Dagster 호스트의 wheel은 1.12.0으로 둔다. CI 변경 경로 판정도 공용 도구로 옮겼다.
- [Common #371](https://github.com/digitie/kor-travel-common/pull/371)과 [#372](https://github.com/digitie/kor-travel-common/pull/372)를 통합한 Python 1.19.0과 UI·tokens·toast 1.18.0을 채택했다. 제작 커밋은 `87faca4454f0f3561c6d56c869acbaf27477e60c`이고 중앙 정책과 카탈로그는 [Common #376](https://github.com/digitie/kor-travel-common/pull/376)의 `27b878aba72911037e67d093e4f17a7f1b2ff7be`에 고정했다.
- 운영 교체는 Manager를 먼저 반영한다. 3개 센서를 1개로 통합할 때 기존 실행·정지 상태를 보존한다. 원복할 때는 Transport의 `docs/runbooks/transport-retry-split.patch`로 분리한 후보를 사전 검증한다. 기존 e366a4b는 그대로 원복에 쓰지 않는다.
- WSL Ubuntu 26.04에서 `python3 -B ../common/tools/fragments.py --root . check`로 문서 조각을 검사했다(종료 코드 0).
- Ubuntu 26.04 WSL2 ext4에서 프론트엔드 단위 시험 138건과 의존성·타입·lint 검사를 통과했다. 격리 브라우저 32건, Transport 후보와 교체 경로 201건, 호스트 패키지와 CI 변경 범위 35건이 통과했다. 운영 센서 교체와 상태 복원은 아직 수행하지 않았다.
