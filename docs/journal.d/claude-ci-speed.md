## 2026-12-17 — CI 소요 시간 단축

- 측정: 최근 성공 CI의 임계 경로는 백엔드 pytest 단계(456~740초)였다. 5,383건 junit을 모으니 합계 435초 중 `test_f1d_compose_contract.py` 303건이 153초였고, 그 시험 하나가 280KB 정본 `docker-compose.yml`을 7번 YAML 파싱하는 것이 시험 시간의 대부분이었다(`docker compose config` subprocess는 12% 남짓).
- F1D 시험의 정본 파싱을 원문 키로 재사용하고 호출마다 깊은 사본을 돌려준다. 파일은 매번 다시 읽어 원문이 바뀌면 다시 파싱하고, 사본이라 시험끼리 상태가 새지 않는다.
- CI 백엔드 pytest를 `pytest-xdist`(`-n auto`)로 러너 vCPU 수만큼 나눈다. 잔재 회수가 pid 기준이라 worker끼리 겹치지 않는다. 느린 시험은 `--durations=25`로 계속 남긴다.
- 결과: 테스트 단계 450초(단일 프로세스) → 358초(xdist만) → 143초(xdist+파싱 재사용), 백엔드 job 약 8분 → 2분 47초. 이제 백엔드와 프론트엔드 job이 각각 약 2분 45초로 비슷하다.
- 프론트엔드 job은 PR이 `frontend/`, `.nvmrc`, workflow를 바꾸지 않으면 성공으로 끝나며 단계를 건너뛴다. 공통 프론트엔드 정책 workflow도 같은 경로에서만 PR로 돈다. 두 workflow 모두 같은 PR의 이전 실행을 취소한다(main push는 끝까지 실행). 계정 전체 runner 대기열이 실제 대기 시간의 대부분이라 job 수를 줄이는 쪽이 효과가 크다.
- 다음: 다른 시험 파일(`test_dagster_daemon_liveness_contract.py`, `test_dagster_shared_cutover_script.py` 등)도 정본 compose를 시험마다 파싱한다. 남은 단일 최장 시험은 `test_m05_isolated_e2e_driver.py::test_ledger_claim_attempt_failure_blocks_the_execution`(병렬 실행 시 26초)이다.
