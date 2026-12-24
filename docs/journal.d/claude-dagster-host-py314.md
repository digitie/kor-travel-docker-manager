## 2026-12-24 — 공용 Dagster host를 Python 3.14로

- host 이미지를 Python 3.14.11과 Common 1.12.0으로 만들었다. Dagster 1.13.35와 나머지 71개 패키지는 그대로다. storage migration은 없다.
- 일곱 앱이 모두 3.14로 배포된 뒤에 바꾼다. 이 변경이 든 Manager를 설치하면 `rebuild-pinned`가 host까지 바꾸므로, 이미지를 먼저 옮기고 설치와 교체를 이어서 한다.
- 섞어 띄우는 시험에 "켜고 끈 일정과 센서, 센서 커서가 그대로"와 "Dagster가 같으면 옛 host와 새 앱도 정상"을 넣었다. 결과와 순서는 `docs/dagster-host-upgrade.md`에 있다.
