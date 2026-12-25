## 2026-12-25 — Common 화면 1.14.0·Python 1.16.0 채택

- 화면 묶음을 1.14.0으로, backend 사본의 원본 커밋을 Python 1.16.0으로 올렸다. 사본 20개의 내용은 1.15.0과 같다. 탭 제목은 이제 공용 `AdminShell`이 정하므로 앱에서 맞추던 코드를 지웠다.
- API 계약을 규약과 대조해 맞춘다.
- 화면은 시간대 표시가 있는 시각만 KST로 바꾼다. 표시가 없으면 짐작하지 않고 원문을 보인다.
- 중앙 Prometheus가 geo에 전용 토큰을 보내고 transport 백엔드를 수집한다. transport 경보 규칙 9개의 사본을 더했다. 두 토큰은 n150의 root `.env`에 있어야 하고, 없으면 compose 후보 검사가 멈춘다([설치 전 확인](prod-deployment.md)).
- installer는 수집 토큰이 없거나 비어 있으면 그 이름을 알리고 새 버전으로 바꾸기 전에 멈춘다. 전에는 compose 검사 실패라고만 나왔다.
- Manager와 PinVi의 지표도 전용 토큰으로 수집한다(`KTDM_METRICS_TOKEN`, `PINVI_METRICS_TOKEN`). Manager의 것은 모든 서버에 같은 값으로 두고 installer가 확인한다. 설정 `KTDM_METRICS_REQUIRE_KEY`는 없앴다.
- 배포 직전 점검 `scripts/check-host-package-window`를 더했다. 운영체제의 자동 패키지 업데이트가 돌고 있거나 30분 안에 시작하면 기다리게 한다. installer도 먼저 돌린다([작업 원칙](prod-deployment.md)).
- 화면 규칙(Common ui-ux)과 대조해 맞췄다. 진행 중 단추는 초점을 지키고, 쓰기 요청은 연달아 누르거나 Enter를 쳐도 한 번만 보낸다. 손가락 화면에서 누르는 자리는 44px, 글자는 12px부터다. 움직임 줄이기에서도 도는 표시는 천천히 돈다.
- API 문서 화면(`/docs`, `/redoc`)을 기본으로 끈다. 개발할 때만 `KTDM_API_DOCS_ENABLED=true`로 켠다. 대시보드의 API 링크 세 개는 `/health`로 바꿨다.
- 관리 화면 접속 제한에 관리 도구(Grafana, RustFS 콘솔, 공용 Dagster, Manager)를 등록했다. 등록만으로는 걸리지 않는다([절차](admin-access.md)).
- PinVi 관리 화면을 다른 컨테이너와 주소로 나누는 구성을 더했다. 꺼 둔 상태이고 root `.env`의 `PINVI_WEB_SURFACE=public`일 때만 관리 웹이 생긴다. 값이 덜 바뀌었으면 컨테이너를 만들기 전에 멈춘다([절차](ui-password.md) 3.9).
- 유가 수집 경보의 창을 새 정기 시각(00:00, 06:40, 16:00)의 가장 긴 간격에 맞췄다.
- 관리 화면을 나눈 상태의 재구축과 새 버전 배포가 관리 웹도 함께 만든다. 공개 웹만 만들어 관리 화면이 사라지거나 두 곳에 열리는 명령은 시작하기 전에 멈춘다. 서비스의 소유자는 `compose_service_owners` 한 곳에서 정하고, 실행할 때의 소유자 검사는 컨테이너를 멈추기 전에 먼저 지난다.
- 수집 토큰 검사가 생기기 전의 release로 되돌릴 때는 installer가 그 검사만 건너뛴다. 되돌리는 순서와 odroid geo가 토큰을 받는 순서를 문서에 적었다.
- 오류 응답(5xx) 경보에서 상태 확인 경로 `/readyz`를 뺐다(forest, transport, geo).
- 백업 이력, 엔진 백업, 버전 고정 화면의 조회 오류와 공개 키 목록, 비밀번호 변경의 오류에도 요청 번호를 보인다.
- 앱 묶음을 재시작하는 동안에는 개별 시작·중지·재시작도 막는다. 중지한 컨테이너를 뒤이은 재시작이 다시 켜지 않게 한다.
