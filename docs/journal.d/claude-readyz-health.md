## 2026-12-25 — 앱의 준비 상태를 화면과 경보에 표시

- Map, PinVi, Forest, Transport, 공개 유가 API gateway, Concierge, Weather, Geo의 준비 상태 주소를 `ready_path`로 등록했다. 다른 서버의 앱은 이 주소로 보고, 앱이 도는 서버의 Manager는 수집할 때마다 부른다.
- 앱이 떠 있어도 준비되지 않았으면 화면에 "준비 안 됨"과 그 뜻, 먼저 할 일이 나오고, 3분 넘게 이어지면 `KorTravelManagerAppNotReady` 경보가 울린다. 컨테이너를 다시 띄우지는 않는다. compose의 상태 점검은 `/health`를 그대로 쓴다.
- 일곱 앱의 Common 1.16 채택판이 모두 배포된 뒤에 설치한다.
- 권장 백업 시각을 새 수집 시각과 겹치지 않게 고쳤다.
- Forest 일정을 멈추고 되살리는 도구의 이름과 사용법을 Common 도구에 맞춰 고쳤다.
- 컨테이너 상세 창의 탭이 좁은 화면에서 아래 내용과 겹치지 않는다. 영어로 남아 있던 항목 이름을 한국어로 바꿨다.
- 중앙 Prometheus가 transport 백엔드를 전용 토큰으로 수집하고 경보 규칙 9개를 평가한다. `TRANSPORT_METRICS_TOKEN`이 n150의 root `.env`에 있어야 한다. transport의 새 버전이 지표를 켠 뒤에 설치한다.
- transport의 오류 응답(5xx) 경보에서 상태 확인 경로 `/readyz`를 뺐다.
- 문체부 테마 목록의 붙임 모드 `KOR_TRAVEL_MAP_MCST_THEME_ATTACH_MODE`를 Map code-server에 넘긴다. 기본은 `off`라 지금 동작과 같다. 모르는 값이면 컨테이너를 만들기 전에 멈춘다.
