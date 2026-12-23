## 2026-12-23 — PinVi API의 앞단 주소를 설정으로 받음

- root `.env`의 `PINVI_API_FORWARDED_ALLOW_IPS`를 `pinvi-api`의 `FORWARDED_ALLOW_IPS`로 넘긴다. 키가 없으면 uvicorn 기본값과 같아 동작이 바뀌지 않는다.
- `*`, 대역, 잘못 적은 주소가 있거나 같은 값을 정하는 다른 uvicorn 설정이 있으면 `pinvi-api`를 만드는 명령만 멈춘다.
- 다음: 실제 값과 적용 시점은 소유자에게 알린 뒤 정한다. 관리 화면의 접속 주소는 common [T-517](https://github.com/digitie/kor-travel-common/pull/304)이 맡는다.
