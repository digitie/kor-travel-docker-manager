## 2026-12-22 — feat: kor-travel-forest 등록 켜기

- 꺼 둔 forest 등록을 활성 절로 옮겼다. 공용 Dagster의 위치(gRPC 12406)와 상한 1, 백업 role, 포트 문서, workspace·instance digest를 함께 맞췄다.
- 실행 묶음 상한은 넣지 않았다. 위치 상한이 1이라 묶음 상한 1은 하는 일이 없고, 묶음은 위치보다 작아야 한다는 규칙과도 맞지 않는다.
- [첫 배포 문서](forest-onboarding.md)를 등록이 켜진 상태에 맞추고, 미리 있어야 할 nginx 이미지와 운영 콘솔 변수를 적었다.
- 이 등록이 든 Manager는 forest 컨테이너가 n150에 뜬 뒤에만 설치한다.
- 리뷰를 반영해 공용 Dagster 이미지를 먼저 옮기는 단계, 자동 백업 등록, 비밀값의 형식, 설치가 두 서버의 digest에 미치는 영향을 문서에 더했다.
