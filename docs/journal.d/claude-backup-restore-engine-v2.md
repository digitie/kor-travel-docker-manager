## 2026-12-18 — [향후] Common 백업 엔진 v2 복원 UI·엔진 채택(임시 고정)

- Common 백업 엔진 v2(manifest v2·directory 형식, Common draft PR)의 head에 엔진 사본 두 파일(`services/_common_backup/`)과 프런트 제작본을 **임시** 고정했다. Common PR이 릴리스되면 릴리스 커밋으로 다시 고정한다.
- 옛 복원 흐름(`db-backup restore-plan`·`rehearse-restore`의 3종 세트 판정·scratch 리허설, 백업 이력의 CLI 안내 줄)을 엔진 경로로 바꿨다: `ktdctl db-restore`(plan·swap·status·runs·drill·verify·rollback·resolve·drop-previous·create·gc·adopt-legacy), API `/api/v1/backup-engine/*`, 백업 이력 패널의 엔진 백업 표·복원 검증·Common `RestoreSwapDialog`.
- Manager 고유 동작은 유지했다: 패널 확인(`usePanelConfirm`), 파괴적 동작 표시(`destructive`·`data-dangerous`), 역할(`hasAdminRole` — drill은 operator, 복원 교체는 admin), 감사 기록.
- 다음: Common 백업 엔진 v2 릴리스 뒤 사본·제작본을 릴리스 커밋으로 다시 고정하고 옛 리허설 코드를 지운다.
