## 2026-12-24 — Concierge MCP 상태 점검

- MCP에는 상태를 답하는 주소가 없어 Manager의 원격 화면이 정상인 MCP를 `down`으로 보였다. concierge가 만드는 `/health`를 Manager에 등록했다. 새 concierge 이미지를 배포하면 정상으로 보인다.
- compose에도 점검을 넣었다. 서버가 답하면 정상으로 본다. `/health`가 없는 옛 이미지로 되돌려도 비정상이 되지 않는다.
- 이 설정은 concierge 컨테이너를 다시 만들 때 들어간다. 그 전에는 지금처럼 점검 없이 돈다.
