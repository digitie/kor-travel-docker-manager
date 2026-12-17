# 병렬 작업 기록과 인계

## 작업을 시작할 때

조각 도구는 Common 저장소의 `tools/fragments.py`다(설정 `docs/fragments.toml`, 규칙은 Common
`docs/runbooks/repo-tooling.md` §2). 아래 명령은 Common을 이 저장소 옆(`../kor-travel-common`)에
체크아웃했다고 가정한다. CI는 Common 재사용 workflow `fragments-check.yml`로 같은 검사를 한다.

저장소 루트에서 `python3 ../kor-travel-common/tools/fragments.py --config docs/fragments.toml print journal`로 아직 접지 않은 기록을 읽는다.
최신 조각의 `- 다음:`과 [인계 요약](resume.md), [기존 일지](journal.md) 상단을 함께 확인한다.
열린 작업은 [백로그](tasks.md)에서 관리한다.

## 일반 PR

브랜치 이름의 `/`를 `-`로 바꿔 `docs/journal.d/<이름>.md`를 **새로** 만든다.
영숫자로 시작하고 영숫자와 점, 밑줄, 붙임표만 쓴다. 같은 이름이 있으면 PR 번호 등을 붙인다.
병합 전에는 자기 조각만 수정하고 병합 뒤 정정은 새 조각에 남긴다.
UTF-8, LF로 쓰고 상대 링크는 접힌 뒤의 `docs/journal.md` 위치를 기준으로 쓴다.

```markdown
## 2026-12-13 — 작업 제목

- 변경 내용과 결정 근거, 검증 결과를 적는다.
- 다음: 인계할 한 작업을 적는다. 없으면 이 줄을 생략한다.
```

`python3 ../kor-travel-common/tools/fragments.py --config docs/fragments.toml check`로 형식을 검사한다.
일반 PR은 일지와 인계 요약을 직접 수정하지 않는다. 소유자가 우선순위를 바꾸면
`docs/resume.md`만 수정하는 별도 PR을 연다.

## 기록을 모을 때

주 1회 또는 조각이 10개를 넘으면 담당자 한 명이 열린 접기 PR이 없는지 확인한다.
전체 이력이 있는 깨끗한 저장소에서 다음 명령을 실행한다.

```sh
gh pr list --search 'fold journal fragments in:title'
git fetch origin main
git switch -c docs/fold-journal-YYYYMMDD origin/main
python3 ../kor-travel-common/tools/fragments.py --config docs/fragments.toml print journal
python3 ../kor-travel-common/tools/fragments.py --config docs/fragments.toml apply
```

main의 첫 부모 이력에서 최근에 병합된 순으로 기존 일지 앞에 붙인다.
같은 커밋이면 파일명 순이다. 조각의 앞뒤 빈 줄만 정리하며 본문은 유지한다.
각 조각의 후속 작업을 대조해 `docs/resume.md`에 현재 상태와 다음 한 작업을 요약한다.
일지, 접은 조각 삭제, 인계 요약만 커밋하고 `docs: fold journal fragments (YYYY-MM-DD)` PR을 연다.
그사이 들어온 다른 조각은 다음 접기까지 그대로 둔다.
