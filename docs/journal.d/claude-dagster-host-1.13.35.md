## 2026-12-23 — 공용 Dagster host 1.13.35 준비

- host를 앱보다 먼저 올리는 순서와 되돌리는 방법을 `docs/dagster-host-upgrade.md`에 적었다. 1.13.24와 1.13.35의 storage migration 목록은 같다.
- `scripts/dagster-shared-cutover.sh`는 앱과 host의 버전이 정확히 같아야 통과했다. host를 먼저 올리면 앱 전환이 막히므로 "같은 minor, host 이하"로 바꿨다. 더 높은 앱은 전처럼 거부한다.
- 두 버전을 섞어 실제로 띄우는 시험(`scripts/dagster-version-mix/`)을 넣었다. amd64에서 54개를 통과했다. storage 정의는 그대로였고, 앱과 host를 되돌린 뒤에도 새 host가 남긴 run을 읽었다.
