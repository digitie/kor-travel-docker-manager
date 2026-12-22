## 2026-12-23 — 재시작을 되풀이하는 컨테이너를 실패로 본다

- `service-release`는 상태 점검이 없는 컨테이너를 `Running`만으로 판정했다. 재시작을 기다리는 동안에도 Docker는 `Running`을 true로 두므로, 켜졌다 죽기를 되풀이하는 컨테이너가 정상으로 기록될 수 있었다.
- 이제 `Status`가 `restarting`이면 실패다. 재시작 간격이 길어지면 `RestartCount`를 두 번 읽어도 같을 수 있어 이것을 먼저 본다. 상태 점검이 없으면 5초 뒤 한 번 더 보고, `RestartCount`, `StartedAt`, ID가 바뀌었으면 실패다. 오래 돈 컨테이너는 `RestartCount`가 0이 아닐 수 있어 값 자체는 보지 않는다.
- Weather와 Concierge 웹에 상태 점검과 `init`을 넣었다. 운영 Weather 웹은 Manager Compose로 뜨지 않으므로 `deploy/web-start`의 patch에도 같은 내용을 넣었다. Concierge의 지금 이미지에는 curl이 없어 curl이 없으면 Node로 확인한다.
