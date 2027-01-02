## 2027-01-02 — feat: 내 차 정보를 백업에서 제외

- `pinvi`의 `app.car_*`와 `transport`의 `public.my_car_*`는 정의만 백업하고 행은 담지 않는다. 주기 백업과 복원 도구의 백업에 같은 목록을 쓴다.
  까닭과 복원 뒤의 동작은 [운영 배포 문서](prod-deployment.md)에 적었다.
- Forest #73의 경보 규칙을 병합 커밋에서 옮겼다. 탐방로 통제의 낡음·줄어듦 경보 셋이 새로 들어왔다.
- 바로 켜지 않을 Forest 일정 둘(`dulle_section`, `trail_facility`)을 `plane-watchdog.yml`의 `stopped_schedules`에 적었다.
- 규칙 사본 검사기가 범위 없는 `offset`과 하루 단위를 받게 했다. Forest의 경보가 하루 전, 이레 전의 지표와 견준다.
