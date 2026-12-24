## 2026-12-24 — 공영주차장, 고캠핑, 관광사진 일정을 꺼 둔 목록에서 지움

- 손으로 한 번씩 받아 결과를 확인하고 세 일정을 켰다. 그래서 `config/plane-watchdog.yml`의 `stopped_schedules`에서 지웠다. 한 달에 한 번 도는 공영주차장은 다시 꺼지면 알린다. 매주 도는 나머지 둘은 `min_gap_days`(7일)보다 뜸하지 않아 꺼져도 이 경보가 울리지 않는다.
- 두 서버의 공용 Dagster host를 Python 3.14 이미지로 바꿨다. 결과는 `docs/dagster-host-upgrade.md`의 "Python 3.12 → 3.14"에 있다.

## 2026-12-25 — Common 화면 1.12.0과 Python 1.14.0 채택

- 첫 메뉴와 화면 제목이 "대시보드"에서 "홈"이 됐고, 로그인 화면이 메뉴와 같은 이름("Docker Manager")과 색을 쓴다. 계정은 전처럼 하나다.
- backend 사본 19개는 1.12.0과 내용이 같아 원본 커밋만 바꿨다. 공용 Dagster host 이미지가 쓰는 모듈도 같아 이미지는 그대로 둔다.
- 두 값이 섞여 있던 Common 정책 커밋을 모든 workflow에서 하나로 맞췄다.
