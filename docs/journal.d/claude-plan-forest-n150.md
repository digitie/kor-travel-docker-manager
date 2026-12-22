## 2026-12-22 — kor-travel-forest 등록 준비, 비밀번호 변경 가용 여부, Map UI 프록시 관문

- forest를 `config/docker-targets.yml`의 `disabled_registrations`에 **꺼 둔 채** 등록했다. 활성 설정과 파생물은 바뀌지 않는다. 켜는 방법은
  `docs/forest-onboarding.md`에 적었다. 소유자 결정: 포트 `12400-12499`, transport의 끝자리 규칙 유지.
- 로더는 꺼 둔 블록을 검증하지 않는다. 꺼 둔 앱의 오타가 운영 중인 앱의 명령을 멈추면 안 되기 때문이다. 검증은 시험이 켠 모양으로 합쳐서 한다.
- transport 이름으로 고정됐던 core 후보 배포를 프로필(서비스 이름, arch, 공개 웹 유무)로 나눴다. transport의 동작은 그대로다.
- `prom`의 `port_band`를 실제 포트에 맞춰 `12100-12199`로 고쳤다. 공용 Dagster gateway는 추가 origin 목록을 받는다(기본 없음).
- 비밀번호 변경 준비 상태의 503은 고장이 아니라 꺼진 기본 상태였다. 다섯 앱 모두 저장소 경로와 볼륨이 없었다. `ktdctl ui-password status`와
  운영 화면이 로그인 방식과 변경 기능을 따로 보인다. 운영 비밀번호는 바꾸지 않았다.
- Map UI 신뢰 프록시의 머지 전 관문을 확인했다. n150의 12705에 LAN에서 직접 닿으므로 값은 0으로 둔다.
- 소유자가 비밀번호 변경을 여섯 앱(Forest 포함) 모두에 켜기로 했다. 선택 override를 없애고 볼륨과 값 없는 경로 변수를 정식 구성에 넣었다. env에
  줄이 있는 앱만 켜지므로 하나씩 켤 수 있다. 근거: override는 배포 경로마다 따로 챙겨야 하고, 한 곳이 빠지면 폐기한 비밀번호가 되살아난다.
- 켠 앱은 저장소, 볼륨, 경로가 없거나 이미지가 기능을 지원하지 않으면 컨테이너를 멈추기 전에 배포가 멈춘다. 저장소를 자동으로 다시 만들지 않는다.
- `ktdctl ui-password`에 준비, 켜기, 끄기, 처음 해시 폐기, 백업, 복원, 관문을 두었다. 순서와 되돌리기는 `docs/ui-password.md`에 있다.
- 값 없는 선언은 채워지지 않으면 `docker inspect`의 Env에 `=` 없는 이름으로 남는다(compose 5.1.4). 이것을 오류로 보던 release 검증 두 곳을 고쳤다.
  그래서 새 Manager를 Transport의 새 compose보다 먼저 설치해야 한다.
- 운영 이미지로 격리 리허설을 했다. 결과는 `docs/ui-password.md` §6에 있다. 운영에서는 상태만 읽었다.
- Map Valkey의 감시 규칙, probe, 설정, 시험을 지웠다(소유자 결정: n150에서 내린다). Map은 `720d37752`보다 앞의 이미지로 되돌릴 수 없다. DB migration
  482가 먼저 막는다.
- Forest의 첫 관리자 비밀번호는 Transport 관리 화면과 같게 한다(소유자 결정). 소유자가 한 번 실행할 `scripts/copy-transport-password-to-forest.py`를
  두었다. 해시는 두 서버 사이의 파이프로만 지나간다. 가짜 값으로만 시험했고 운영에서는 실행하지 않았다.
- 도메인 다섯 개가 forest의 맞는 포트로 가는지 확인하는 단계를 배포 절차에 넣었다.
- 다음: 운영에서 앱별로 켜고, `ui_password` 백업 cron을 걸고, Map Valkey 컨테이너를 내린다. Map UI의 신뢰 프록시 값과 12705 접근 제한은 common T-517에서 다룬다.
