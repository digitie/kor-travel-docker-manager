"""실제 Git 저장소에서 병렬 작업과 접기 검증을 재현한다."""

import shutil
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory


def verify(root: Path) -> None:
    def run(*args: str, reject: bool = False) -> bytes:
        result = subprocess.run(args, cwd=root, capture_output=True, check=False)
        if bool(result.returncode) != reject:
            raise RuntimeError(args, result.stderr.decode())
        return result.stdout

    def git(*args: str) -> None:
        run("git", *args)

    def save() -> None:
        git("add", "docs")
        git("commit", "-m", "기록")

    for script in ("assemble_fragments.py", "check_fragment_policy.py"):
        source = Path(__file__).with_name(script)
        shutil.copy(source, root / "scripts" / script)
    cli = (sys.executable, "scripts/assemble_fragments.py")
    policy = (sys.executable, "scripts/check_fragment_policy.py")
    git("init", "-b", "main")
    git("config", "user.name", "CI")
    git("config", "user.email", "ci@example.invalid")
    folder = root / "docs/journal.d"
    folder.mkdir(parents=True)
    log = root / "docs/journal.md"
    old = "## 기존 기록\n".encode()
    summary = root / "docs/resume.md"
    summary.write_text("인계 요약")
    log.write_bytes(old)
    git("add", "scripts", ".gitignore")
    save()
    git("branch", "start")
    for name in ("a", "z", "later"):
        git("switch", "-c", name, "start")
        folder.mkdir(exist_ok=True)
        (folder / f"{name}.md").write_text(f"## {name}\n")
        save()
        run(*policy, "start")
    git("switch", "main")
    for name in ("a", "z"):
        git("merge", "--no-ff", "--no-edit", name)
    git("switch", "-c", "fold")
    if run(*cli, "--print", "journal") != b"## z\n\n## a\n\n":
        raise RuntimeError("병합 순서 오류")
    a = folder / "a.md"
    a.write_text("## changed\n")
    run(*cli, "--apply", "--base", "main", reject=True)
    save()
    run(*policy, "main", reject=True)
    git("switch", "-c", "link", "main")
    summary.unlink()
    summary.symlink_to("journal.d/a.md")
    save()
    run(*policy, "main", reject=True)
    git("switch", "-c", "partial", "main")
    (folder / "z.md").unlink()
    log.write_bytes(b"## z\n\n" + old)
    save()
    run(*policy, "main", reject=True)
    git("switch", "-c", "complete", "main")
    run(*cli, "--apply", "--base", "main")
    save()
    run(*policy, "main")
    git("switch", "main")
    git("merge", "--no-ff", "--no-edit", "later")
    git("merge", "--no-ff", "--no-edit", "complete")
    run(*policy, "HEAD^1")
    if (
        log.read_bytes() != b"## z\n\n## a\n\n" + old
        or not (folder / "later.md").exists()
    ):
        raise RuntimeError("기록 누락")
    log.write_bytes(old)
    save()
    run(*policy, "HEAD~2", reject=True)


if __name__ == "__main__":
    with TemporaryDirectory() as tmp:
        workspace = Path(tmp)
        (workspace / "scripts").mkdir()
        (workspace / ".gitignore").write_text("__pycache__/\n")
        verify(workspace)
