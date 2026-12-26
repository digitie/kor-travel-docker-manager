## 2026-12-26 — Weather 지점 수 경보와 code-server만 다시 만드는 절차, Common 채택

- Weather 경보 규칙 사본에 세 개를 더했다: 받은 지점이 크게 줄 때(`KorTravelWeatherLocationsShrunk`), 일부 지점이 만료했을 때(`KorTravelWeatherLocationsLost`), 지점 수 지표가 없을 때(`KorTravelWeatherLocationsUnknown`).
- 이 지표를 내는 Weather 버전이 배포되고 `/metrics`에 `ktw_collection_locations`가 보인 뒤에 설치하고 `prometheus`를 다시 만든다. 먼저 설치하면 마지막 경보가 거짓으로 울린다.
- Map code-server 하나만 다시 만드는 절차를 `docs/docker-management.md` 7.4a에 적었다. 도는 이미지를 명령에서 지정해야 한다.
- 통합 시험의 Docker 정리가 제한 시간을 넘기는 일을 할 일로 남겼다.
- Common 화면 1.15.0과 Python 1.17.0을 채택했다. backend 사본의 내용은 같고 원본 커밋만 옮겼다. 공용 Dagster 이미지의 Common은 그대로다.
- 복원 창의 거절 안내와 실패한 단계에 정해 둔 글을 보인다. 코드와 요청 번호는 그대로 보인다. 글은 `frontend/src/lib/restoreErrors.ts`에서 코드로 고른다.
