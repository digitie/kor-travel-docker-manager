## 2026-12-22 — Next.js 16.5.3과 보안 의존성 갱신

- Next.js와 함께 움직이는 패키지를 16.5.3으로 올렸다. 16.5.2에서 고친 공개 취약점 8건이 대상이다. 16.5의 `AGENTS.md` 자동 기록과 자동 업그레이드 안내는 껐다.
- Dependabot `ignore`의 major 제외를 `update-types`로 바꿔 보안 수정 PR을 막지 않게 했다.
- 보안 수정 버전으로 sharp, cross-spawn과 Dagster 호스트 이미지의 certifi·filelock을 올렸다. 호스트 이미지 태그가 바뀌어 배포 전에 새로 빌드해야 한다.
- 공용 UI·토큰·토스트를 1.7.4로, Common Python 사본과 호스트 이미지의 wheel을 1.10.0으로, 공용 정책 기준을 #303 카탈로그 커밋으로 맞췄다. 1.10.0은 `feature` 모듈만 더했고 Manager가 쓰는 파일의 해시는 그대로다.
- PinVi API에 `PINVI_GRAFANA_HEALTH_URL`(같은 호스트의 공용 Grafana)을 넘긴다. PinVi가 Grafana 상태 확인을 웹에서 API로 옮겼다.
- PinVi API에 MCP 토큰 서명 키(`PINVI_MCP_JWT_SECRET`)를 넘긴다. PinVi를 만들거나 다시 만드는 명령은 값이 없거나, 32자보다 짧거나, 공백이 있거나, 접속 토큰 키와 같으면 바꾸기 전에 멈춘다. 다른 앱의 명령은 막지 않는다. PinVi를 다시 만들기 전에 root `.env`에 값을 넣는다.
- forest 켜기 문서의 명령은 값이 비면 멈춘다. 암호화 키는 쓴 뒤 셸에서 지우고, 첫 수집 전에 백엔드를 고치는 방법을 더했다. 쓰지 않게 된 Dagster 값 두 개를 빼고, 프록시 설정 확인, 일정과 센서의 처음 상태, 실행 상태 기록의 센서 행, 관리 웹 배포에 필요한 이미지 ID를 적었다.
- 소유자 결정(2026-12-22): Map Valkey는 Map의 주소 조회 캐시로 다시 쓴다. Map 코드가 준비될 때까지 컨테이너를 그대로 둔다. 배포 문서, 포트 표, 할 일을 맞췄다. compose와 환경 변수는 바꾸지 않았다.
