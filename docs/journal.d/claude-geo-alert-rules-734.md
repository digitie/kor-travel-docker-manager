## 2026-12-24 — Geo와 Forest 경보 규칙 사본 갱신

- Geo 사본을 #734, Forest 사본을 #55가 병합된 commit으로 맞췄다. 두 앱 모두 그 버전이 운영에 배포돼 있다.
- 바뀐 것은 주석과 경보 설명뿐이다. 식, 기준값, `for`, 라벨은 그대로라 울리는 조건은 같다. 설명은 설치 뒤 `prometheus`를 다시 만들 때 반영된다.

## 2026-12-24 — PinVi 재구축 전에 되돌릴 버전을 확인

- 새 PinVi 이미지가 선언한 이전 커밋과 떠 있는 PinVi의 커밋이 다르면 `rebuild-pinned`가 바꾸기 전에 멈춘다. 전에는 경고만 하고 배포했다.
- 급할 때는 `--accept-no-rollback "사유"`로 배포한다. 결정은 state root의 `pinvi-no-rollback.jsonl`에 남는다. launcher는 `--prebuilt-only`와 함께 받는다.
- 같은 PinVi를 다시 재구축하거나 다시 맞출 때도, 그 버전도 바로 앞 버전도 아닌 PinVi가 떠 있으면 멈춘다. 전에는 배포 기록만 보고 덮어썼다.
- 라벨이 없는 이미지는 전과 같다. DB를 바꾸지 않는 `apply-core-candidate pinvi`에는 넣지 않았다. 이전 이미지로 돌아갈 때도 쓰는 명령이라 라벨을 보면 되돌리기가 막힌다.
