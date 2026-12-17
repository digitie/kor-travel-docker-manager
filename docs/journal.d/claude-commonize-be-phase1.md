## 2026-12-17 — backend 중복 코드를 Common 1.6.0 고정 사본으로 교체(1단계)

- `services/_common/`에 Common 1.6.0(`04c7ea36`, 패키지 트리 `de627eeb`)의 `auth.py`·`origins.py`·`health.py`·`ops/context.py`·`ops/request_id.py`를 원문 그대로 옮기고 SHA-256으로 고정했다. backend는 여전히 Common 패키지에 의존하지 않는다. 사본 고정값 7개가 dagster-host wheel 증명(`common-source.json`)의 원본 해시와 같은지 `test_common_copy_pins_match_the_vendored_wheel_proof`로 결박했다(AGENTS.md 15).
- `request_context.py`를 지우고 Common `RequestIdMiddleware`(순수 ASGI, 들어온 값 불신)로 바꿨다. WebSocket도 미들웨어가 발급하므로 두 WS handler의 수동 발급을 지웠다. `/health`는 Common `liveness`로 바꿔 본문 `status`가 `healthy`에서 `ok`가 됐다. 대시보드의 관리도구 상태 판정·mock·운영 문서도 `ok`로 맞췄다(설치 스크립트는 상태 코드만 본다).
- `auth_service`의 Origin 정규화·신뢰 프록시 대역·secret 비교를 Common `normalize_origin`·`peer_in_networks`·`constant_time_equal`로 바꿨다. 형식이 틀린 Origin 설정 항목은 빠지고, 기본 포트는 생략형으로 맞춘다. 설정값의 탭·개행은 예전처럼 벗긴다.
- 옮기지 않은 것: `secret_scrub.py`(`.env` 실제 값을 가리는 방식이라 패턴 기반 `ops.redaction`과 의미가 다르다), `plane_watchdog_telegram.py`(`ops.alert_delivery`는 SQLAlchemy 비동기 장부에 묶여 있다), `/metrics`(`prometheus_http`는 prometheus_client 계측용이고 Manager는 캐시 기반 텍스트를 직접 만든다).
