## 2026-12-13 — cAdvisor의 컨테이너 표본 복구

- Docker 29의 containerd 저장소를 지원하는 cAdvisor 0.55.1을 적용한다. C6c에서 이 서비스에만 containerd 소켓의 경로와 권한을 검증한다.
- WSL의 overlayfs에서 이름이 있는 CPU·메모리 표본을 확인했다. 경로 변경과 쓰기 마운트, 잘못된 소유권·권한 거부를 검사한다.
