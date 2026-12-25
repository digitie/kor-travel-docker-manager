## 2026-12-25 — Common 화면 1.14.0·Python 1.16.0 채택 준비

- API 계약을 Common 규약(openapi M5·M7·M8·N2)과 대조해 맞췄다. 응답의 시각에 UTC 표시(`Z`)를 붙이고, `/readyz`와 `/version`을 더하고, 산출물에 세션 쿠키 인증을 선언했다. 지표 경로의 키는 `X-KTDM-Api-Key` 헤더로 받고 주소의 `?key=`는 옮기는 동안만 함께 받는다.
- 화면은 시간대 표시가 있는 시각만 KST로 바꾼다. 표시가 없으면 짐작하지 않고 원문을 보인다.
- 중앙 Prometheus가 geo에 전용 토큰을 보내고 transport 백엔드를 수집한다. transport 경보 규칙 9개의 사본을 더했다. 두 토큰은 n150의 root `.env`에 있어야 하고, 없으면 compose 후보 검사가 멈춘다([설치 전 확인](../prod-deployment.md)).
- installer는 수집 토큰이 없거나 비어 있으면 그 이름을 알리고 새 버전으로 바꾸기 전에 멈춘다. 전에는 compose 검사 실패라고만 나왔다.
