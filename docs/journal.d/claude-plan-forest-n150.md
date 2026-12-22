## 2026-12-22 — kor-travel-forest 등록 준비, 비밀번호 변경 가용 여부, Map UI 프록시 관문

- forest를 `config/docker-targets.yml`의 `disabled_registrations`에 **꺼 둔 채** 등록했다. 활성 설정과 파생물은 바뀌지 않는다. 켜는 방법은
  `docs/forest-onboarding.md`에 적었다. 소유자 결정: 포트 `12400-12499`, transport의 끝자리 규칙 유지.
- 로더는 꺼 둔 블록을 검증하지 않는다. 꺼 둔 앱의 오타가 운영 중인 앱의 명령을 멈추면 안 되기 때문이다. 검증은 시험이 켠 모양으로 합쳐서 한다.
- transport 이름으로 고정됐던 core 후보 배포를 프로필(서비스 이름, arch, 공개 웹 유무)로 나눴다. transport의 동작은 그대로다.
- `prom`의 `port_band`를 실제 포트에 맞춰 `12100-12199`로 고쳤다. 공용 Dagster gateway는 추가 origin 목록을 받는다(기본 없음).
- 비밀번호 변경 준비 상태의 503은 고장이 아니라 꺼진 기본 상태였다. 다섯 앱 모두 저장소 경로와 볼륨이 없었다. `ktdctl ui-password status`와
  운영 화면이 로그인 방식과 변경 기능을 따로 보인다. 운영 비밀번호는 바꾸지 않았다.
- Map UI 신뢰 프록시의 머지 전 관문을 확인했다. n150의 12705에 LAN에서 직접 닿으므로 값은 0으로 둔다.
- 다음: 소유자가 HAProxy 설정, 12705 접근 제한, 비밀번호 변경을 켤 앱을 정한다.
