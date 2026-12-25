## 2026-12-25 — Common 화면 1.14.0·Python 1.16.0 채택 준비

- API 계약을 Common 규약(openapi M5·M7·M8·N2)과 대조해 맞췄다. 응답의 시각에 UTC 표시(`Z`)를 붙이고, `/readyz`와 `/version`을 더하고, 산출물에 세션 쿠키 인증을 선언했다. 발급한 키는 `X-KTDM-Api-Key` 헤더로만 받는다.
- 화면은 시간대 표시가 있는 시각만 KST로 바꾼다. 표시가 없으면 짐작하지 않고 원문을 보인다.
- 중앙 Prometheus가 geo에 전용 토큰을 보내고 transport 백엔드를 수집한다. transport 경보 규칙 9개의 사본을 더했다. 두 토큰은 n150의 root `.env`에 있어야 하고, 없으면 compose 후보 검사가 멈춘다([설치 전 확인](prod-deployment.md)).
- installer는 수집 토큰이 없거나 비어 있으면 그 이름을 알리고 새 버전으로 바꾸기 전에 멈춘다. 전에는 compose 검사 실패라고만 나왔다.
- Manager와 PinVi의 지표도 전용 토큰으로 수집한다(`KTDM_METRICS_TOKEN`, `PINVI_METRICS_TOKEN`). Manager의 것은 모든 서버에 같은 값으로 두고 installer가 확인한다. 설정 `KTDM_METRICS_REQUIRE_KEY`와 주소의 `?key=`는 없앴다.
- 배포 직전 점검 `scripts/check-host-package-window`를 더했다. 운영체제의 자동 패키지 업데이트가 돌고 있거나 30분 안에 시작하면 기다리게 한다. installer도 먼저 돌린다([작업 원칙](prod-deployment.md)).
- 화면 규칙(Common ui-ux)과 대조해 맞췄다. 진행 중 단추는 초점을 지키고, 쓰기 요청은 연달아 누르거나 Enter를 쳐도 한 번만 보낸다. 손가락 화면에서 누르는 자리는 44px, 글자는 12px부터다. 움직임 줄이기에서도 도는 표시는 천천히 돈다.
- API 문서 화면(`/docs`, `/redoc`)을 기본으로 끈다. 개발할 때만 `KTDM_API_DOCS_ENABLED=true`로 켠다. 대시보드의 API 링크 세 개는 `/health`로 바꿨다.
- 관리 화면 접속 제한에 관리 도구(Grafana, RustFS 콘솔, 공용 Dagster, Manager)를 등록했다. 등록만으로는 걸리지 않는다([절차](admin-access.md)).
