## 2026-12-17 — 프런트 중복 부품을 Common UI 1.4.0으로 교체 (1단계)

- `StatStrip`은 Common `createStatStrip`에 Manager `ops-stat*` 표현만 입힌다. Common이 값에 붙이는 `text-2xl`/`text-lg`는 utilities 층이라 `.ops-stat__value`(30px)를 덮으므로 주입한 `cn`에서 그 두 클래스만 뺀다. 톤 이름은 Common 것(`success`/`warning`/`destructive`)으로 바꾸고, 정리 가능 용량 설명은 `title` 대신 Common `HelpTip`으로 보인다.
- `AppErrorPanel`·`lib/error-recovery`는 Common `createAppErrorPanel`·`createErrorRecovery`·`useErrorRecovery`로 교체했다. 저장소 키 접두사는 옛 값을 유지한다. 페이지 이탈 중 취소된 fetch로 자동 새로고침하지 않는 처리도 함께 얻는다.
- `CopyableCommand`는 화면은 그대로 두고 복사 상태·타이머를 Common `useClipboardCopy`에 맡긴다.
- `useConfirm`은 화면을 Common `ControlledConfirm`으로 그린다. Common `ConfirmDialogProvider`는 루트 하나에서 뒤 요청이 앞 요청을 밀어내는 모델이라 쓰지 않았다 — Manager는 확인창이 연 패널에 묶여 동시 요청 거부·패널 해제/인증 중단 시 취소가 필요하다.
- 시각 표기(`lib/format` `formatTimestamp`, `BackupHistoryPanel`·`RuntimePinPanel` 자체 포맷터)를 Common `@kor-travel/ui/ops` `formatKst`(항상 KST)로 통일했다. 바이트는 Common `formatBytes`(SI 1000)를 쓰지 않고 Manager 2진(1024) 표기를 유지한다 — Docker 메모리 한도(`512m` = 512 MiB)와 백엔드 디스크 정리 용량이 2진이라 같은 화면에서 "GB"가 두 뜻이 된다. `BackupHistoryPanel`의 사본은 `lib/format`으로 합쳤다. Common에 2진 옵션이 생기면 그때 옮긴다.
