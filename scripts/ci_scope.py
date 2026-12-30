"""PR의 프론트엔드 검사 범위를 정한다. Git 오류는 CI 실패로 전파한다."""

from __future__ import annotations

import os

from scripts._common.ci_changed_paths import changed

# 화면 검사가 읽지 않는 경로만 제외한다. 새 경로나 범위·정책 도구 변경은 검사한다.
UNRELATED = ("backend/", "config/", "deploy/", "docker/", "docs/", "tests/")


def needs_frontend(event: str, base: str) -> bool:
    if event != "pull_request" or not base:
        return True
    paths = changed(base)
    return not paths or any(not path.startswith(UNRELATED) for path in paths)


def main() -> None:
    run = needs_frontend(os.environ.get("GITHUB_EVENT_NAME", ""), os.environ.get("BASE", ""))
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
        print(f"run={str(run).lower()}", file=output)
    if not run:
        print("::notice::frontend 관련 변경이 없어 프론트엔드 검사를 건너뜁니다")


if __name__ == "__main__":
    main()
