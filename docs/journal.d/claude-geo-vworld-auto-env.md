## 2026-12-22 — geo의 옛 시도 이름 VWorld 조회 설정 전달

- geo #726이 읽는 `KTG_VWORLD_AUTO_DAILY_LIMIT`(기본 5000)와 `KTG_VWORLD_AUTO_TIMEOUT_SECONDS`(기본 2)를 compose가 `kor-travel-geo-api`에
  넘긴다. 전에는 넘기지 않아 VWorld 키를 빼야만 끌 수 있었고, 그러면 다른 VWorld 조회도 함께 꺼졌다.
- 끄기: root `.env`에 `KOR_TRAVEL_GEO_VWORLD_AUTO_DAILY_LIMIT=0`을 두고 geo API 컨테이너를 다시 만든다. 되돌리기: 그 줄을 지우고 다시 만든다.
- 주소 조회의 동시 처리 상한은 여기서 켜지 않는다. Map과 PinVi가 429를 처리한 뒤 별도 PR로 켠다.
- geo #726보다 먼저 배포해도 된다. 옛 geo 이미지는 모르는 `KTG_*` 값을 무시한다.
- **odroid는 이 compose를 쓰지 않는다.** 운영 geo API는 호스트 파일 `/opt/kor-travel-odroid/compose.yml`에서 돈다. geo #726을 배포할 때 그 파일의
  `kor-travel-geo-api` 환경(`KTG_VWORLD_API_KEY` 바로 아래)에 이 PR과 같은 두 줄을 넣어야 운영에도 적용된다. 아직 넣지 않았다.
