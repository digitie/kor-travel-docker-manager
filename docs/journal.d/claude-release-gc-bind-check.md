## 2026-12-23 — 컨테이너가 쓰는 옛 release를 설치기가 지우지 않게 했다

- 중앙 Prometheus가 지워진 release의 설정과 규칙 폴더를 마운트하고 있던 것을 찾아 다시 만들었다. 원인은 설치기의 옛 release 정리였다. 설치 root가 아니라 release 실제 경로로 만든 컨테이너가 있는지 보지 않고 지웠다
- 이제 멈춘 것까지 모든 컨테이너의 마운트 원본과 compose 라벨을 보고, 쓰는 release는 남기고 컨테이너 이름을 알린다. 적힌 경로와 symlink를 푼 경로의 상위 폴더를 따라가며 장치·inode로 비교한다. 데이터 디스크의 release root는 bind mount로 붙어 있어, symlink를 풀어도 경로 글자가 다를 수 있다
- Docker에서 확인하지 못하면 아무것도 지우지 않는다. 새 release는 이미 떠 있으므로 설치는 성공으로 끝나고, 남은 release는 다음 설치가 다시 본다
