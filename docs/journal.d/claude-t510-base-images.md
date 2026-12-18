## 2026-12-18 — [향후] 컨테이너 베이스 이미지 common T-510 권장안 통일 계획

- common 컨테이너 베이스 이미지 권장안(T-510, 강제 아님)에 맞춘 이미지 통일·최적화를 `docs/tasks.md`에 `T-BASEIMG-20261218`로 기록했다. Dockerfile·compose는 바꾸지 않았다.
- 다음: `prod-deployment.md` §2에 공용 buildx builder·binfmt·GC 절차를 먼저 두고, dagster-host digest·gateway nginx 줄을 옮긴다.
