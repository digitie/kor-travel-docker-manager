## 2026-12-18 — 공용 Dagster 호스트 이미지를 Common Python 1.8.1 wheel로

- #726이 사본만 1.8.1로 올리고 남긴 dagster-host wheel(1.6.0)을 py-v1.8.1 릴리스 자산으로 올렸다. 잠금본·Dockerfile·증명(`common-source.json`)·compose 태그(`f44779a480ae6a47`)를 함께 바꾸고 `_HOST_WHEEL_LAGS`를 비웠다.
- 호스트가 import하는 Common 모듈은 1.6.0과 바이트가 같다. code location은 모두 gRPC code-server라 앱의 Common 핀과 호스트 wheel은 서로 독립이다.
- 다음: n150·odroid에 새 호스트 이미지를 `scripts/dagster_host_image.py build`/`load`로 넣고 storage-migrate → daemon·webserver 순으로 다시 만든다.
