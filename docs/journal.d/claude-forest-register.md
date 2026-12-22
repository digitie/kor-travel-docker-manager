## 2026-12-22 — feat: kor-travel-forest 등록 켜기

- 꺼 둔 forest 등록을 활성 절로 옮겼다. 공용 Dagster의 위치(gRPC 12406)와 상한 1, 백업 role, 포트 문서, workspace·instance digest를 함께 맞췄다.
- 실행 묶음 상한은 넣지 않았다. 위치 상한이 1이라 묶음 상한 1은 하는 일이 없고, 묶음은 위치보다 작아야 한다는 규칙과도 맞지 않는다.
- [첫 배포 문서](forest-onboarding.md)를 등록이 켜진 상태에 맞추고, 미리 있어야 할 nginx 이미지와 운영 콘솔 변수를 적었다.
- 이 등록은 forest 컨테이너가 n150에서 모두 정상이 된 뒤에만 병합하고, 이어서 설치한다. 그 앞 단계는 등록이 없는 Manager로 돌아간다.
- 격리한 Docker에서 첫 배포 순서(4절 2~9번)를 실제 명령으로 연습했다. `ui-password`, `dagster-plane converge`, `service-release adopt`, 백업과 복원 시험이
  통과했다. 가짜 값만 썼고 서버는 바꾸지 않았다. 되돌리는 순서(등록을 뺀 Manager → `converge` → forest 정지)도 공용
  Dagster가 정상인 채로 끝났다. 첫 수집과 도메인 확인은 하지 않았다.
- `ktdctl status forest`가 앱이 정상이어도 실패하던 것을 고쳤다. 외부 프로젝트는 등록한 compose 파일에 있는 `runtime_services`로만 묻는다. Transport, fuel, node의
  명령은 그대로다. 격리 환경의 실제 컨테이너로 고치기 전 실패와 고친 뒤 성공을 확인했다.
- 첫 수집을 확인하는 순서와 일정을 켜는 때, 멈춘 컨테이너가 화면에서 사라지는 것을 문서에 적었다.
- 리뷰를 반영해 공용 Dagster 이미지를 먼저 옮기는 단계, 자동 백업 등록, 비밀값의 형식, 설치가 두 서버의 digest에 미치는 영향을 문서에 더했다.
