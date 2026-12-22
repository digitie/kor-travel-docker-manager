## 2026-12-23 — 공용 Dagster host 1.13.35

- 공용 daemon과 webserver 이미지를 Dagster 1.13.35, dagster-postgres 0.29.35, SQLAlchemy 2.0.59, Common Python 1.11.0으로 올렸다. backend의 Common 사본과 화면은 1.10.0 그대로 둔다. 1.11.0과 짝인 UI 1.9.0은 Node와 backend 고정 버전까지 바꿔서 따로 올린다. 서버 반영은 따로 한다.
- 보존 정리 SQL을 다시 검토했다. run을 지우는 코드와 표 정의가 두 버전에서 같아 검토한 버전 표시만 올렸다.
- host를 앱보다 먼저 올리는 순서와 되돌리는 방법을 `docs/dagster-host-upgrade.md`에 적었다. 1.13.24와 1.13.35의 storage migration 목록은 같다.
- `scripts/dagster-shared-cutover.sh`는 앱과 host의 버전이 정확히 같아야 통과했다. host를 먼저 올리면 앱 전환이 막히므로 "같은 minor, host 이하"로 바꿨다. 더 높은 앱은 전처럼 거부한다.
- StartRun 응답이 끊겨도 run이 두 번 뜨지 않는지 실제 코드 서버와 워커로 보는 시험을 넣었다. 1.13.35가 워커 프로세스의 생존까지 보게 되면서 낡은 시험용 객체도 고쳤다.
- 두 버전을 섞어 실제로 띄우는 시험(`scripts/dagster-version-mix/`)을 넣었다. amd64에서 54개를 통과했다. storage 정의는 그대로였고, 앱과 host를 되돌린 뒤에도 새 host가 남긴 run을 읽었다.
