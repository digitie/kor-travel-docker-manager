## 2026-12-25 — Forest와 Transport 상태를 준비 상태 경로로 읽음

- Forest 백엔드, Transport 백엔드, 공개 유가 API gateway의 상태를 `/health` 대신 `/readyz`로 읽는다. 프로세스가 살아 있어도 요청을 받지 못하면 화면에 `down`으로 나온다.
- 두 앱의 `/health` 경로는 그대로 남는다. 두 앱의 Common 1.16 채택판이 배포된 뒤에 설치한다.
- 권장 백업 시각을 새 수집 시각과 겹치지 않게 고쳤다.
- Forest, Transport, geo의 오류 응답 경보가 상태 확인 경로(`/readyz` 등)를 세지 않는다. 각 앱의 규칙 사본을 다시 받았다.
- Forest 일정을 멈추고 되살리는 도구의 이름과 사용법을 Common 도구에 맞춰 고쳤다.
