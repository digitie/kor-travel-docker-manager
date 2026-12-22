## 2026-12-22 — 웹 시작 명령이 줄인 이미지를 받는다

- 앱이 웹 이미지에서 개발 도구를 빼면 `next` 명령이 없어진다. concierge, weather, PinVi 웹은 이미지에 `server.js`가 있으면 `node server.js`로, 없으면 전과 같은 명령으로 뜬다. 앱마다 이미지를 따로 바꾸고 되돌릴 수 있게 두 형태를 모두 받는다.
- concierge `prebuilt`의 이미지 기본 명령 검사도 두 형태만 받는다. geo와 Map은 이미지의 기본 명령을 써서 바꾸지 않았다.
- 운영 weather 웹은 Manager Compose가 아니라 운영 호스트에 따로 둔 Compose로 뜬다. 같은 명령을 넣는 patch와 적용 순서를 `docs/prod-deployment.md` §7.1에 적었다. 되돌릴 때는 앱 이미지가 먼저다.
