## 2026-12-25 — Forest와 Transport 상태를 준비 상태 경로로 읽음

- Forest 백엔드, Transport 백엔드, 공개 유가 API gateway의 상태를 `/health` 대신 `/readyz`로 읽는다. 프로세스가 살아 있어도 요청을 받지 못하면 화면에 `down`으로 나온다.
- 두 앱의 `/health` 경로는 그대로 남는다. 두 앱의 Common 1.16 채택판이 배포된 뒤에 설치한다.
- 권장 백업 시각을 새 수집 시각과 겹치지 않게 고쳤다.
- Forest 일정을 멈추고 되살리는 도구의 이름과 사용법을 Common 도구에 맞춰 고쳤다.
- 컨테이너 상세 창의 탭이 좁은 화면에서 아래 내용과 겹치지 않는다. 영어로 남아 있던 항목 이름을 한국어로 바꿨다.
- 중앙 Prometheus가 transport 백엔드를 전용 토큰으로 수집하고 경보 규칙 9개를 평가한다. `TRANSPORT_METRICS_TOKEN`이 n150의 root `.env`에 있어야 한다. transport의 새 버전이 지표를 켠 뒤에 설치한다.
