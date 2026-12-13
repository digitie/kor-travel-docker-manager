"""작업 일지 조각 검사·미리보기·접기. docs/journal-guide.md 참고."""

import argparse
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DIR = "docs/journal.d"
LOG = "docs/journal.md"
SUMMARY = "docs/resume.md"


def git(*args: str) -> bytes:
    return subprocess.check_output(["git", *args], cwd=ROOT)


def require(ok: bool, message: str) -> None:
    if not ok:
        raise SystemExit(message)


def check(name: str, raw: bytes) -> None:
    require(bool(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*\.md", name)), name)
    text = raw.decode()
    require("\r" not in text and "\0" not in text, name)
    require(bool(re.match(r"\n*## \S", text)), name)
    fence = ""
    for line in text.splitlines():
        if fence:
            if re.fullmatch(
                r" {0,3}" + fence[0] + "{" + str(len(fence)) + r",}\s*", line
            ):
                fence = ""
        elif match := re.match(r" {0,3}(`{3,}|~{3,})", line):
            fence = match[1]
        else:
            require(
                not re.match(r" {0,3}(#(?:\s|$)|<{7}|>{7}|\|{7}|={7}(?: |$))", line),
                name,
            )
    require(not fence, name)


def order(ref: str, entries: dict[str, bytes]) -> list[str]:
    history = git(
        "log",
        "--first-parent",
        "--diff-merges=first-parent",
        "--no-renames",
        "--diff-filter=A",
        "--name-only",
        "--format=%x00%H",
        ref,
        "--",
        DIR,
    )
    times: dict[str, int] = {}
    stamp = 0
    for line in history.decode().splitlines():
        if line.startswith("\0"):
            stamp -= 1
        elif line:
            times.setdefault(line, stamp)
    return sorted(entries, key=lambda p: (p in times, -times.get(p, 0), p))


def ordered(ref: str, entries: dict[str, bytes]) -> bytes:
    paths = order(ref, entries)
    return b"".join(entries[p].strip(b"\n") + b"\n\n" for p in paths)


def policy(base: str) -> None:
    # CI는 GitHub의 시험 병합 커밋을 기준 브랜치와 비교한다.
    base = git("merge-base", base, "HEAD").decode().strip()
    fields = (
        git("diff", "--name-status", "--no-renames", "-z", base, "HEAD")
        .decode()
        .split("\0")
    )
    changes = dict(zip(fields[1::2], fields[0:-1:2], strict=True))
    removed = {}
    added = False
    for path, status in changes.items():
        if path.startswith(DIR + "/"):
            require(
                status in ("A", "D"), f"이미 병합한 조각은 변경할 수 없습니다 {path}"
            )
            if status == "D":
                removed[path] = git("show", f"{base}:{path}")
            else:
                added = True
    if removed:
        require(set(changes) <= {LOG, SUMMARY, *removed}, "접기 PR을 분리하세요")
        names = (
            git("ls-tree", "-r", "--name-only", "-z", base, "--", DIR)
            .decode()
            .split("\0")[:-1]
        )
        paths = order(base, dict.fromkeys(names, b""))
        require(
            set(paths[-len(removed) :]) == set(removed),
            "오래된 조각부터 연속으로 접으세요",
        )
        expected = ordered(base, removed) + git("show", f"{base}:{LOG}")
        require(
            git("show", f"HEAD:{LOG}") == expected,
            "접은 기록의 내용이나 순서가 다릅니다",
        )
    elif set(changes) != {SUMMARY}:
        require(LOG not in changes, "일지 정본은 접기 PR에서만 변경하세요")
        require(added, "새 작업 기록 조각이 필요합니다")
        if SUMMARY in changes:
            require(changes[SUMMARY] == "A", "인계 요약 변경은 별도 PR로 분리하세요")
    summary = ROOT / SUMMARY
    require(
        not summary.is_symlink()
        and summary.is_file()
        and bool(summary.read_bytes().strip()),
        SUMMARY,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--print", choices=["journal"], dest="preview")
    mode.add_argument("--apply", action="store_true")
    parser.add_argument("--base", default="origin/main")
    args = parser.parse_args()
    folder = ROOT / DIR
    require(not folder.is_symlink(), DIR)
    entries = {}
    for path in folder.iterdir() if folder.exists() else ():
        require(not path.is_symlink() and path.is_file(), str(path))
        data = path.read_bytes()
        check(path.name, data)
        entries[f"{DIR}/{path.name}"] = data
    if args.check:
        return
    if args.apply:
        require(
            git("rev-parse", "--is-shallow-repository").strip() == b"false",
            "전체 이력 필요",
        )
        require(
            git("rev-parse", "HEAD") == git("rev-parse", args.base),
            "최신 기준 커밋에서 시작하세요",
        )
        require(
            git("branch", "--show-current").strip() not in (b"", b"main"),
            "접기 브랜치 필요",
        )
        require(not git("status", "--porcelain"), "작업 트리를 먼저 정리하세요")
        tracked = set(git("ls-files", "-z", "--", DIR).decode().split("\0")[:-1])
        require(tracked == set(entries), "추적하지 않는 조각이 있습니다")
        if entries:
            journal = ROOT / LOG
            require(not journal.is_symlink(), LOG)
            data = ordered("HEAD", entries) + journal.read_bytes()
            temporary = journal.with_suffix(".md.tmp")
            with temporary.open("xb") as stream:
                stream.write(data)
            temporary.replace(journal)
            for path in entries:
                (ROOT / path).unlink()
    elif args.preview:
        print(ordered("HEAD", entries).decode(), end="")
    else:
        print(f"접을 일지 조각 {len(entries)}개")


if __name__ == "__main__":
    main()
