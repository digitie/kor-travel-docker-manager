"""신뢰 설치기(ADR-51 D, I-2) 계약 테스트.

설치기를 끝까지 돌리는 hermetic 테스트는 없다 — root·systemd·`/opt`가 필요하다. 최종 수락은
n150 절차(`docs/prod-deployment.md` §3)다. 여기서는 root 없이 확인할 수 있는 것만 본다:
문법, n150 헬퍼가 넘기는 인자의 호환, G lock 구간을 잘라 실제로 실행한 결과, 그리고 설치본의
실행 비트가 오는 유일한 자리인 git index.
"""

from __future__ import annotations

import fcntl
import io
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tomllib
from collections.abc import Sequence
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[2]
_INSTALLER = _ROOT / "scripts" / "install-ktdm-trusted-release"


def _run(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["bash", str(_INSTALLER), *args], capture_output=True, text=True, check=False
    )


def test_installer_parses() -> None:
    subprocess.run(["bash", "-n", str(_INSTALLER)], check=True)


def test_the_helper_arguments_are_accepted() -> None:
    """n150 헬퍼는 `--restart-backend --expected-source-revision SHA CLONE`을 넘긴다.

    옛 옵션이 'unknown option'으로 죽으면 새 설치기의 첫 실행이 헬퍼에서 막힌다. 인자 검사는
    root 검사보다 먼저 하므로, 틀린 revision을 주면 실행 계정과 무관하게 그 자리에서 멈춘다.
    """

    completed = _run("--restart-backend", "--allow-live", "--expected-source-revision", "x", "/tmp")

    assert completed.returncode == 126
    assert "must be a full 40-hex revision" in completed.stderr


def test_an_option_without_its_value_is_refused() -> None:
    completed = _run("--expected-source-revision")

    assert completed.returncode == 126
    assert "--expected-source-revision requires a value" in completed.stderr


def test_prebuilt_backend_options_require_both_inputs() -> None:
    base = ("--expected-source-revision", "f" * 40, "--wheelhouse", "/tmp")
    for supplied in (("--backend-wheel", "/tmp/pkg.whl"), ("--expected-backend-wheel-sha256", "a" * 64)):
        result = _run(*base, *supplied)
        assert result.returncode == 126
        assert "are required together" in result.stderr


def test_retired_options_are_refused() -> None:
    completed = _run("--env-file", "/opt/kor-travel-docker-manager/.env")

    assert completed.returncode == 126
    assert "unknown option: --env-file" in completed.stderr


def test_help_describes_the_usage() -> None:
    completed = _run("--help")

    assert completed.returncode == 0
    assert "usage: install-ktdm-trusted-release" in completed.stdout


def _lock_block(lock_dir: Path) -> str:
    """설치기의 `# >>> G` ~ `# <<< G` 구간을 비-root로 돌릴 수 있게 잘라 낸다.

    바꾸는 것은 소유자 지정과 uid 기대값뿐이다. umask·mode·nlink·flock은 원문 그대로 남는다.
    """

    text = _INSTALLER.read_text(encoding="utf-8")
    block = text[text.index("# >>> G") : text.index("# <<< G")]
    assert "-o root -g root " in block and '"0:600:1"' in block
    block = block.replace("-o root -g root ", "").replace(
        '"0:600:1"', f'"{os.getuid()}:600:1"'
    )
    return (
        "set -euo pipefail\n"
        'die() { echo "$1" >&2; exit 126; }\n'
        f"LOCK_DIR={lock_dir}\n"
        'LOCK="${LOCK_DIR}/global-mutation.lock"\n'
        f"{block}\n"
        "echo HELD\n"
    )


def test_the_lock_is_created_private_under_a_permissive_umask(tmp_path: Path) -> None:
    """없던 G를 만들 때 0600이어야 한다 — 다른 획득자는 0600·nlink 1이 아니면 거부하므로,
    0644로 생기면 재부팅 전까지 Manager의 모든 mutation이 막힌다."""

    lock_dir = tmp_path / "lock"

    completed = subprocess.run(
        ["bash", "-c", "umask 002\n" + _lock_block(lock_dir)],
        capture_output=True,
        text=True,
        check=False,
    )

    assert completed.returncode == 0, completed.stderr
    assert completed.stdout.strip() == "HELD"
    lock = lock_dir / "global-mutation.lock"
    assert stat.S_IMODE(lock.stat().st_mode) == 0o600
    assert stat.S_IMODE(lock_dir.stat().st_mode) == 0o700


def test_a_second_mutation_is_refused_without_waiting(tmp_path: Path) -> None:
    lock_dir = tmp_path / "lock"
    lock_dir.mkdir(mode=0o700)
    lock = lock_dir / "global-mutation.lock"
    descriptor = os.open(lock, os.O_CREAT | os.O_RDWR, 0o600)
    os.chmod(lock, 0o600)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        completed = subprocess.run(
            ["bash", "-c", _lock_block(lock_dir)],
            capture_output=True,
            text=True,
            check=False,
            timeout=30,
        )
    finally:
        os.close(descriptor)

    assert completed.returncode == 2
    assert "another manager mutation is already active" in completed.stderr


def test_root_launchers_are_executable_in_the_git_index() -> None:
    """설치기는 archive의 실행 비트를 그대로 쓴다(ADR-51 D) — git index가 유일한 정본이다.

    옛 설치기는 archive mode를 전부 0644로 눕힌 뒤 손으로 든 목록만 0755로 되돌렸고, 그 목록에서
    빠진 `rotate-pinned-pair`가 설치본에서 조용히 실행 불가가 된 적이 있다(2026-09-02).
    """

    listed = subprocess.run(
        ["git", "-C", str(_ROOT), "ls-files", "-s", "--", "scripts"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    modes = {
        line.split("\t", 1)[1].rsplit("/", 1)[-1]: line.split(" ", 1)[0]
        for line in listed.splitlines()
        if line
    }

    for name in (
        "install-ktdm-trusted-release",
        "run-pinned-rebuild-once",
        "run-m05-isolated-e2e-once",
        "rotate-pinned-pair",
    ):
        assert modes.get(name) == "100755", name


def test_a_symlinked_lock_directory_is_refused(tmp_path: Path) -> None:
    real = tmp_path / "real"
    real.mkdir(mode=0o700)
    lock_dir = tmp_path / "lock"
    lock_dir.symlink_to(real)

    completed = subprocess.run(
        ["bash", "-c", _lock_block(lock_dir)], capture_output=True, text=True, check=False
    )

    assert completed.returncode == 126
    assert "lock directory is a symlink" in completed.stderr


def test_a_planted_fifo_is_refused_instead_of_hanging(tmp_path: Path) -> None:
    """lock 자리에 FIFO가 있으면 `>>` 열기가 영원히 막힌다 — 열기 전에 거부해야 한다."""

    lock_dir = tmp_path / "lock"
    lock_dir.mkdir(mode=0o700)
    os.mkfifo(lock_dir / "global-mutation.lock")

    completed = subprocess.run(
        ["bash", "-c", _lock_block(lock_dir)],
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )

    assert completed.returncode == 126
    assert "not a regular file" in completed.stderr


def _extract_block() -> str:
    text = _INSTALLER.read_text(encoding="utf-8")
    return text[text.index("# >>> extract") : text.index("# <<< extract")]


def test_the_release_keeps_index_exec_bits_and_drops_group_other_write(tmp_path: Path) -> None:
    """release는 `git archive`를 그대로 풀고 group/other 쓰기만 지운다(ADR-51 D).

    `tar.umask=0`과 `umask 000`으로 archive의 world-writable mode가 그대로 풀리는 최악의 경우를
    만든다 — 옛 설치기가 모든 mode를 0644로 눕혔던 이유다. 설치기의 추출 구간을 그대로 돌린다.
    """

    release = tmp_path / "release"
    release.mkdir()
    script = (
        "set -euo pipefail\n"
        "umask 000\n"
        f'git_src() {{ git -C "{_ROOT}" -c tar.umask=0 "$@" scripts deploy; }}\n'
        "SHA=HEAD\n"
        f'REL="{release}"\n' + _extract_block()
    )

    subprocess.run(["bash", "-c", script], check=True)

    extracted = list(release.rglob("*"))
    assert len(extracted) > 10
    for path in extracted:
        assert not stat.S_IMODE(path.lstat().st_mode) & 0o022, path
    for name in (
        "install-ktdm-trusted-release",
        "run-pinned-rebuild-once",
        "run-m05-isolated-e2e-once",
        "rotate-pinned-pair",
    ):
        assert stat.S_IMODE((release / "scripts" / name).stat().st_mode) == 0o755, name
    unit = release / "deploy" / "systemd" / "ktdm-backend.service"
    assert stat.S_IMODE(unit.stat().st_mode) == 0o644


def _reference_copy_block() -> str:
    text = _INSTALLER.read_text(encoding="utf-8")
    start = text.index("# UI는 docker-compose.yml을 제자리에서 고친다.")
    end = text.index("# 모든 `.env` 쓰기는 G 아래에 있다", start)
    return text[start:end]


def test_every_install_rewrites_the_read_only_reference_compose_from_git(tmp_path: Path) -> None:
    """UI는 docker-compose.yml을 제자리에서 고친다 — C6c 보호 참조의 원본은 git에서 쓴 사본이다
    (ADR-51 결정 5). 추출 분기 **밖**에서 매번 쓴다: 같은 revision을 다시 설치하면 추출을 건너뛰므로,
    분기 안에만 있으면 빠진 사본이 영영 복구되지 않는다. UI가 고친 파일이 아니라 git에서 쓴다."""

    release = tmp_path / "release"
    release.mkdir()
    # UI가 고친 compose — 사본의 원천이 되면 안 된다.
    (release / "docker-compose.yml").write_text("services: {edited: {}}\n", encoding="utf-8")
    script = (
        "set -euo pipefail\n"
        f'git_src() {{ git -C "{_ROOT}" "$@"; }}\n'
        "SHA=HEAD\n"
        f'REL="{release}"\n' + _reference_copy_block()
    )

    for _ in range(2):  # 두 번째는 이미 있는 읽기 전용 사본을 덮어쓴다(같은 revision 재설치)
        subprocess.run(["bash", "-c", script], check=True)

    copy = release / ".ktdm-release-compose.yml"
    expected = subprocess.run(
        ["git", "-C", str(_ROOT), "show", "HEAD:docker-compose.yml"],
        capture_output=True,
        check=True,
    ).stdout
    assert copy.read_bytes() == expected
    assert stat.S_IMODE(copy.stat().st_mode) == 0o444
    assert not (release / ".ktdm-release-compose.yml.tmp").exists()


def test_the_reference_copy_is_written_outside_the_extraction_branch() -> None:
    text = _INSTALLER.read_text(encoding="utf-8")
    marker = text.index('> "${REL}/.ktdm-source-revision"')
    branch_end = text.index("\nfi\n", marker)
    copy = text.index("# UI는 docker-compose.yml을 제자리에서 고친다.")
    switch = text.index('ln -sfn "${NAME}" "${APP}.new"')

    assert branch_end < copy < switch


def _preflight_block() -> str:
    text = _INSTALLER.read_text(encoding="utf-8")
    return text[text.index("# >>> preflight") : text.index("# <<< preflight")]


def _run_preflight(
    release: Path,
) -> subprocess.CompletedProcess[str]:
    script = (
        "set -euo pipefail\n"
        'die() { echo "$1" >&2; exit 126; }\n'
        f'REL="{release}"\n' + _preflight_block() + "echo PASSED\n"
    )
    environment = dict(os.environ)
    return subprocess.run(
        ["bash", "-c", script], capture_output=True, text=True, check=False, env=environment
    )


def _release_with(tmp_path: Path, env_text: str, *, host: str = "n150") -> Path:
    release = tmp_path / "release"
    release.mkdir()
    (release / "docker-compose.yml").write_text(
        "name: preflight-probe\n"
        "x-url: &url\n"
        "  URL: postgresql://app:${PREFLIGHT_NEEDED:?set PREFLIGHT_NEEDED in .env}@h/db\n"
        "services:\n"
        "  one:\n"
        "    image: busybox\n"
        "    environment:\n"
        "      <<: *url\n"
        "      OTHER: ${PREFLIGHT_OTHER:-x}\n"
        "  offhost:\n"
        "    image: busybox\n"
        "    environment:\n"
        "      REQUIRED: ${OFFHOST_REQUIRED:?missing offhost}\n"
        "    env_file: [/must-not-read/offhost.env]\n",
        encoding="utf-8",
    )
    (release / ".env").write_text(f"KTDM_HOST={host}\n" + env_text, encoding="utf-8")
    python = release / "backend/.venv/bin/python"
    python.parent.mkdir(parents=True)
    # installer의 실제 -I/-c 인자를 검사하고 정본 public validator를 실행한다.
    # 작은 synthetic 서비스의 registry 소유권만 격리하며 Compose/필수값/파일 검증은 실제다.
    python.write_text(
        f"#!{sys.executable}\n"
        "import sys\n"
        f"sys.path.insert(0, {str(_ROOT / 'backend/src')!r})\n"
        "from pathlib import Path\n"
        "from dotenv import dotenv_values\n"
        "from kor_travel_docker_manager.services import compose_service as m\n"
        "assert sys.argv[1:3] == ['-I', '-c'] and len(sys.argv) == 4\n"
        "def authority(root):\n"
        "    selected = dotenv_values(Path(root)/'.env')['KTDM_HOST']\n"
        "    return selected, {'one': frozenset({'n150'}), 'offhost': frozenset({'odroid'})}\n"
        "m._candidate_release_scope_owners = authority\n"
        "exec(sys.argv[3])\n",
        encoding="utf-8",
    )
    python.chmod(0o700)
    return release


def _compose_available() -> bool:
    try:
        return (
            subprocess.run(
                ["docker", "compose", "version"], capture_output=True, check=False, timeout=30
            ).returncode
            == 0
        )
    except (OSError, subprocess.SubprocessError):
        return False


@pytest.mark.skipif(not _compose_available(), reason="docker compose가 없다")
def test_the_preflight_refuses_a_release_whose_compose_the_env_cannot_resolve(
    tmp_path: Path,
) -> None:
    """새 `${X:?}`가 `.env`에 없으면 flip 전에 멈춘다 — 넘기면 모든 compose 명령이 죽는다(M1)."""

    missing = _run_preflight(_release_with(tmp_path, "PREFLIGHT_OTHER=hunter2\n"))

    assert missing.returncode == 126, missing.stderr
    assert "not flipping" in missing.stderr
    assert "host-local compose config failed" in missing.stderr
    assert "PASSED" not in missing.stdout


@pytest.mark.skipif(not _compose_available(), reason="docker compose가 없다")
def test_the_preflight_passes_when_the_env_resolves_the_compose(tmp_path: Path) -> None:
    present = _run_preflight(_release_with(tmp_path, "PREFLIGHT_NEEDED=value\n"))

    assert present.returncode == 0, present.stderr
    assert present.stdout.strip() == "PASSED"


def test_the_preflight_suppresses_child_errors_and_values(tmp_path: Path) -> None:
    """child 오류 문구에 값이 섞여도 설치기는 정해진 실패 설명만 출력한다."""

    release = _release_with(tmp_path, "PREFLIGHT_NEEDED=s3cr3t-value\n")
    child = release / "backend/.venv/bin/python"
    child.write_text(
        "#!/bin/sh\n"
        "echo 'error: PREFLIGHT_NEEDED resolved to s3cr3t-value near UNRELATED_WORD' >&2\n"
        "exit 1\n",
        encoding="utf-8",
    )
    child.chmod(0o700)

    refused = _run_preflight(release)

    assert refused.returncode == 126
    assert "host-local compose config failed" in refused.stderr
    assert "s3cr3t" not in refused.stderr
    assert "UNRELATED_WORD" not in refused.stderr


def test_the_preflight_runs_after_the_env_copy_and_before_anything_is_flipped() -> None:
    text = _INSTALLER.read_text(encoding="utf-8")
    env_copy = text.index('cp -p -- "${APP}/.env" "${REL}/.env"')
    preflight = text.index("# >>> preflight")
    first_host_write = text.index("install -T -o root -g root")
    flip = text.index('ln -sfn "${NAME}" "${APP}.new"')

    assert env_copy < preflight < first_host_write < flip
    assert "compose_service.validate_host_compose_preflight()" in _preflight_block()
    assert "docker compose" not in _preflight_block()


_TOKENS = ("KOR_TRAVEL_WEATHER_METRICS_TOKEN", "KOR_TRAVEL_GEO_METRICS_TOKEN", "KOR_TRAVEL_MAP_API_METRICS_TOKEN",
           "TRANSPORT_METRICS_TOKEN", "FOREST_METRICS_TOKEN", "PINVI_METRICS_TOKEN", "KTDM_METRICS_TOKEN")


@pytest.mark.parametrize("host,change,missing", [
    ("n150", {}, ()),
    ("n150", {"KOR_TRAVEL_GEO_METRICS_TOKEN": None}, ("KOR_TRAVEL_GEO_METRICS_TOKEN",)),
    ("n150", {"KOR_TRAVEL_GEO_METRICS_TOKEN": "", "FOREST_METRICS_TOKEN": "  "},
     ("KOR_TRAVEL_GEO_METRICS_TOKEN", "FOREST_METRICS_TOKEN")),
    # 아직 수집하지 않는 대상의 토큰은 없어도 된다.
    ("n150", {"TRANSPORT_METRICS_TOKEN": None}, ()),
    ("n150", dict.fromkeys(("KTDM_METRICS_TOKEN", "PINVI_METRICS_TOKEN")), ("KTDM_METRICS_TOKEN", "PINVI_METRICS_TOKEN")),
    ("n150", {"KTDM_METRICS_TOKEN": "s3cr3t-short"}, ("KTDM_METRICS_TOKEN",)),
    ("odroid", {**dict.fromkeys(_TOKENS), "KTDM_METRICS_TOKEN": "s3cr3t-value" * 3}, ()),
    ("odroid", dict.fromkeys(_TOKENS), ("KTDM_METRICS_TOKEN",)),
])
def test_missing_metrics_tokens_are_named_before_the_flip(
    tmp_path: Path, host: str, change: dict[str, str | None], missing: tuple[str, ...],
) -> None:
    """토큰 없이 설치하면 이후 n150의 compose 명령이 모두 멈춘다. 실제 registry·compose로 보고 값은 출력하지 않는다."""
    values = {**dict.fromkeys(_TOKENS, "s3cr3t-value" * 3), **change}
    release = _identity_release(tmp_path, f"KTDM_HOST={host}\n" + "".join(
        f'{name}="{value}"\n' for name, value in values.items() if value is not None))
    for name in ("docker-compose.yml", ".ktdm-release-compose.yml"):
        shutil.copyfile(_ROOT / "docker-compose.yml", release / name)
    # 설치된 패키지가 아니라 이 checkout의 코드를 읽힌다.
    (release / "backend/.venv/bin/python").write_text(
        f"#!{sys.executable}\nimport sys\nsys.path.insert(0, {str(_ROOT / 'backend/src')!r})\n"
        "assert sys.argv[1:3] == ['-I', '-c']\nexec(sys.argv[3])\n", encoding="utf-8")
    targets = release / "config/docker-targets.yml"
    if host == "odroid":  # 이 장비를 odroid로 보이게 주소를 바꾼다.
        targets.write_text(targets.read_text().replace("addr: 127.0.0.1", "addr: 192.0.2.9").replace("addr: 192.0.2.2", "addr: 127.0.0.1"))
    text = _INSTALLER.read_text(encoding="utf-8")
    start, end = text.index("# >>> scrape-tokens"), text.index("# <<< scrape-tokens")
    assert text.index('cp -p -- "${APP}/.env" "${REL}/.env"') < start < text.index("# >>> preflight")
    assert start < text.index('ln -sfn "${NAME}" "${APP}.new"')
    result = subprocess.run(
        ["bash", "-c", "set -euo pipefail\ndie() { echo \"$1\" >&2; exit 126; }\n"
         f'REL="{release}"\nAPP=/install-root\n' + text[start:end] + "echo PASSED\n"],
        capture_output=True, text=True, check=False,
    )
    assert "s3cr3t" not in result.stdout + result.stderr
    if missing:
        assert result.returncode == 126
        assert "/install-root/.env: " + " ".join(missing) + "; not flipping" in result.stderr
    else:
        assert (result.returncode, result.stdout) == (0, "PASSED\n"), result.stderr


#: 수집 토큰 검사가 생기기 직전의 release. 되돌릴 때 새 installer가 이 코드를 설치한다.
_BEFORE_TOKEN_CHECK = "5a8a94e7e697733a51bd30b7fb2fabad7aec914a"


def _run_token_check(tmp_path: Path, source: Path) -> subprocess.CompletedProcess[str]:
    """새 installer의 토큰 구간을 `source`의 backend 코드로 돌린다. `.env`에는 토큰이 하나도 없다."""
    release = _identity_release(tmp_path, "KTDM_HOST=n150\n")
    (release / "backend/.venv/bin/python").write_text(
        f"#!{sys.executable}\nimport sys\nsys.path.insert(0, {str(source)!r})\n"
        "assert sys.argv[1:3] == ['-I', '-c']\nexec(sys.argv[3])\n", encoding="utf-8")
    text = _INSTALLER.read_text(encoding="utf-8")
    block = text[text.index("# >>> scrape-tokens"):text.index("# <<< scrape-tokens")]
    return subprocess.run(
        ["bash", "-c", "set -euo pipefail\ndie() { echo \"$1\" >&2; exit 126; }\n"
         f'REL="{release}"\nAPP=/install-root\n' + block + "echo PASSED\n"],
        capture_output=True, text=True, check=False,
    )


def test_rolling_back_to_the_release_before_the_token_check_is_allowed(tmp_path: Path) -> None:
    archive = subprocess.run(["git", "archive", _BEFORE_TOKEN_CHECK, "backend/src"], cwd=_ROOT, capture_output=True, check=False)
    if archive.returncode:
        pytest.skip("직전 release의 커밋이 이 checkout에 없다(얕은 clone)")
    subprocess.run(["tar", "-x", "-C", str(tmp_path)], input=archive.stdout, check=True)
    source = tmp_path / "backend/src"
    assert "missing_scrape_tokens" not in (source / "kor_travel_docker_manager/services/compose_service.py").read_text(encoding="utf-8")
    result = _run_token_check(tmp_path, source)
    assert (result.returncode, result.stdout) == (0, "PASSED\n"), result.stderr


@pytest.mark.parametrize(("module", "passes"), [
    ("def other(): ...\n", True),
    ("import a_module_that_does_not_exist\n", False),
    ("from kor_travel_docker_manager.services import missing_name\n", False),
    ("def missing_scrape_tokens(root): raise ImportError('nested')\n", False),
    ("def missing_scrape_tokens(root): open('/does/not/exist')\n", False),
    (None, False),
])
def test_only_a_missing_token_check_is_skipped(tmp_path: Path, module: str | None, passes: bool) -> None:
    """함수가 없는 옛 release만 건너뛴다. 모듈을 읽지 못하거나 검사가 실패하면 멈춘다."""
    package = tmp_path / "source/kor_travel_docker_manager/services"
    package.mkdir(parents=True)
    for directory in (package, package.parent):
        (directory / "__init__.py").write_text("", encoding="utf-8")
    if module is not None:
        (package / "compose_service.py").write_text(module, encoding="utf-8")
    result = _run_token_check(tmp_path, tmp_path / "source")
    if passes:
        assert (result.returncode, result.stdout) == (0, "PASSED\n"), result.stderr
    else:
        assert result.returncode == 126 and "could not check the metrics tokens" in result.stderr


@pytest.mark.skipif(not _compose_available(), reason="docker compose가 없다")
def test_normal_preflight_keeps_odroid_local_required_fields(tmp_path: Path) -> None:
    release = _release_with(tmp_path, "", host="odroid")
    compose = release / "docker-compose.yml"
    compose.write_text(
        compose.read_text().replace("    env_file: [/must-not-read/offhost.env]\n", "")
    )
    refused = _run_preflight(release)
    assert refused.returncode == 126
    assert "not flipping" in refused.stderr
    assert "PASSED" not in refused.stdout
    (release / ".env").write_text("KTDM_HOST=odroid\nOFFHOST_REQUIRED=synthetic-local\n")
    accepted = _run_preflight(release)
    assert accepted.returncode == 0, accepted.stderr
    assert accepted.stdout.strip() == "PASSED"


# --- 2026-10-16 T-MGR-01a-F (1): flip 전 자기 식별 ---------------------------------------------
# smoke import는 config를 로드하지 않아 `KTDM_HOST` 누락·비로컬 주소가 flip **뒤에야** 모든 ktdctl·backend 조회를
# 죽였다(#477 리뷰 차단 2번 후속). 새 release의 `targets validate --json`을 `.env`만으로 돌려 flip 전에 멈춘다.


def _host_identity_block() -> str:
    text = _INSTALLER.read_text(encoding="utf-8")
    return text[text.index("# >>> host-identity") : text.index("# <<< host-identity")]


def test_host_identity_runs_after_the_env_copy_and_before_anything_is_flipped() -> None:
    text = _INSTALLER.read_text(encoding="utf-8")
    env_copy = text.index('cp -p -- "${APP}/.env" "${REL}/.env"')
    marker = text.index('> "${REL}/.ktdm-source-revision"')
    identity = text.index("# >>> host-identity")
    first_host_write = text.index("install -T -o root -g root")
    flip = text.index('ln -sfn "${NAME}" "${APP}.new"')

    # 추출 분기 밖이다 — 같은 sha 재설치(.env만 바뀐 경우)도 다시 본다.
    assert marker < text.index("\nfi\n", marker) < env_copy < identity < first_host_write < flip
    assert '"targets", "validate", "--json"' in _host_identity_block()
    assert "-u KTDM_HOST" in _host_identity_block()


def _identity_release(tmp_path: Path, env_text: str | None) -> Path:
    """설치기가 만든 release의 최소 모양: 표식·config·`.env`·release venv의 python."""

    import sys

    import yaml

    from kor_travel_docker_manager.services._common.yaml_strict import (
        load_yaml_rejecting_duplicate_keys,
    )

    release = tmp_path / "release"
    (release / "config").mkdir(parents=True)
    config = load_yaml_rejecting_duplicate_keys(
        (_ROOT / "config" / "docker-targets.yml").read_text(encoding="utf-8")
    )
    # 이 장비의 실제 인터페이스로 판정하게 한다: default 호스트는 loopback(항상 로컬), 나머지는 TEST-NET.
    for index, spec in enumerate(config["hosts"].values()):
        spec["addr"] = "127.0.0.1" if spec.get("default") else f"192.0.2.{index + 1}"
    (release / "config" / "docker-targets.yml").write_text(
        yaml.safe_dump(config, allow_unicode=True, sort_keys=False), encoding="utf-8"
    )
    (release / ".ktdm-source-revision").write_text("a" * 40 + "\n", encoding="utf-8")
    if env_text is not None:
        (release / ".env").write_text(env_text, encoding="utf-8")
    python = release / "backend" / ".venv" / "bin" / "python"
    python.parent.mkdir(parents=True)
    python.write_text(f'#!/bin/sh\nexec "{sys.executable}" "$@"\n', encoding="utf-8")
    python.chmod(0o755)
    return release


def _run_identity(release: Path, **extra_env: str) -> subprocess.CompletedProcess[str]:
    script = (
        "set -euo pipefail\n"
        'die() { echo "$1" >&2; exit 126; }\n'
        f'REL="{release}"\n' + _host_identity_block() + "echo PASSED\n"
    )
    environment = {**os.environ, **extra_env}
    return subprocess.run(
        ["bash", "-c", script], capture_output=True, text=True, check=False, env=environment
    )


def _hosts() -> tuple[str, str]:
    from kor_travel_docker_manager.services._common.yaml_strict import (
        load_yaml_rejecting_duplicate_keys,
    )

    hosts = load_yaml_rejecting_duplicate_keys(
        (_ROOT / "config" / "docker-targets.yml").read_text(encoding="utf-8")
    )["hosts"]
    default = next(name for name, spec in hosts.items() if spec.get("default"))
    other = next(name for name in hosts if name != default)
    return default, other


#: 설치기 식별 테스트는 실제 인터페이스로 판정한다. `/usr/sbin/ip`가 없는 곳(Windows·macOS 개발 PC)에서는 skip — CI
#: (ubuntu)와 n150에는 있다.
_HAS_IP = Path("/usr/sbin/ip").exists()


@pytest.mark.skipif(not _HAS_IP, reason="/usr/sbin/ip 없음(Linux 전용)")
def test_host_identity_passes_for_the_local_host(tmp_path: Path) -> None:
    default, _ = _hosts()
    completed = _run_identity(_identity_release(tmp_path, f"OTHER=x\nKTDM_HOST={default}\n"))

    assert completed.returncode == 0, completed.stderr
    assert completed.stdout.strip() == "PASSED"


@pytest.mark.skipif(not _HAS_IP, reason="/usr/sbin/ip 없음(Linux 전용)")
@pytest.mark.parametrize(
    ("env_text", "reason"),
    [
        (None, "requires hosts and KTDM_HOST"),
        ("KTDM_HOST=\n", "requires hosts and KTDM_HOST"),
        ("KTDM_HOST=mars\n", "KTDM_HOST must be a declared hosts key"),
        ("KTDM_HOST={other}\n", "KTDM_HOST address is not assigned to this host"),
    ],
)
def test_host_identity_refuses_before_the_flip(tmp_path: Path, env_text: str | None, reason: str) -> None:
    default, other = _hosts()
    release = _identity_release(tmp_path, None if env_text is None else env_text.format(other=other))
    # 운영자 셸의 KTDM_HOST가 `.env`의 공백을 메우지 못한다 — backend 유닛은 `.env`만 본다.
    completed = _run_identity(release, KTDM_HOST=default)

    assert completed.returncode == 126, completed.stdout
    assert "not flipping" in completed.stderr
    assert reason in completed.stderr
    assert "PASSED" not in completed.stdout


def _local_ipv4() -> list[str]:
    import json

    data = json.loads(
        subprocess.run(["/usr/sbin/ip", "-j", "-4", "address", "show"], capture_output=True, check=True).stdout
    )
    return sorted({a["local"] for i in data for a in i.get("addr_info", []) if a.get("family") == "inet"})


@pytest.mark.skipif(not _HAS_IP, reason="/usr/sbin/ip 없음(Linux 전용)")
def test_host_identity_refuses_two_local_declared_addresses(tmp_path: Path) -> None:
    """선언 주소 둘이 이 장비에 있으면(보조 IPv4·VIP) 어느 이름이든 식별이 모호하다 — flip 전에 멈춘다."""

    import yaml

    local = _local_ipv4()
    # 이 장비에 IPv4가 둘 이상 있어야 "선언 주소 둘이 로컬"을 실제로 만들 수 있다(loopback + LAN). 하나뿐이면 skip.
    if len(local) < 2:
        pytest.skip("이 장비의 IPv4가 둘 미만이다")
    default, other = _hosts()
    release = _identity_release(tmp_path, f"KTDM_HOST={default}\n")
    path = release / "config" / "docker-targets.yml"
    config = yaml.safe_load(path.read_text(encoding="utf-8"))
    config["hosts"][default]["addr"], config["hosts"][other]["addr"] = local[0], local[1]
    path.write_text(yaml.safe_dump(config, allow_unicode=True, sort_keys=False), encoding="utf-8")

    completed = _run_identity(release)

    assert completed.returncode == 126, completed.stdout
    assert "not flipping" in completed.stderr
    assert "more than one declared host address is assigned to this host" in completed.stderr


@pytest.mark.skipif(not _HAS_IP, reason="/usr/sbin/ip 없음(Linux 전용)")
def test_the_pre_flip_validate_names_every_consumer_origin_override(tmp_path: Path) -> None:
    """T-MGR-01c: 같은 flip 전 `targets validate`가 root `.env`의 소비자 origin 재정의도 거부한다. 문구는 식별 실패가 아니라
    중립이고, 위반 줄을 **전부** 낸다(마지막 줄만 남기면 둘째 위반이 가려진다)."""

    default, _ = _hosts()
    variables = ["KOR_TRAVEL_MAP_DOCKER_GEO_BASE_URL", "PINVI_KOR_TRAVEL_WEATHER_BASE_URL"]
    release = _identity_release(
        tmp_path, f"KTDM_HOST={default}\n" + "".join(f"{v}=http://10.9.9.9:1\n" for v in variables)
    )
    (release / "docker-compose.yml").write_bytes((_ROOT / "docker-compose.yml").read_bytes())

    completed = _run_identity(release)

    assert completed.returncode == 126, completed.stdout
    assert "targets validate failed" in completed.stderr and "not flipping" in completed.stderr
    assert "identify this host" not in completed.stderr
    assert [v for v in variables if v not in completed.stderr] == []
    assert "10.9.9.9" not in completed.stderr  # 재정의된 값은 싣지 않는다


# --- 2026-10-17 T-MGR-NH NH-4 리뷰 OS-1: 떠 있는 plane의 workspace bind 파일이 새 release에 있어야 한다 -----------


def _plane_binds_block() -> str:
    text = _INSTALLER.read_text(encoding="utf-8")
    return text[text.index("# >>> plane-binds") : text.index("# <<< plane-binds")]


def test_plane_binds_runs_before_anything_is_flipped() -> None:
    text = _INSTALLER.read_text(encoding="utf-8")
    assert text.index("# <<< host-identity") < text.index("# >>> plane-binds") < text.index("install -T -o root -g root")
    assert text.index("# >>> plane-binds") < text.index('ln -sfn "${NAME}" "${APP}.new"')


def _run_plane_binds(
    tmp_path: Path,
    mounted: str,
    shipped: list[str],
    root: str | None = None,
    info_exit: int = 0,
    current_ships: tuple[str, ...] = (),
) -> subprocess.CompletedProcess[str]:
    """가짜 docker: `info`는 `info_exit`, `ps -aq`는 컨테이너 하나(`-a` 없이 부르면 빈 목록 — 멈춘 plane을 놓친다),
    `inspect`는 그 workspace bind source 한 줄."""
    release = tmp_path / "release"
    (release / "config" / "dagster-shared").mkdir(parents=True, exist_ok=True)
    for name in shipped:
        (release / "config" / "dagster-shared" / name).write_text("load_from: []\n", encoding="utf-8")
    # 지금 설치된 release(APP) — 전환 판정이 본다.
    current = tmp_path / "current"
    (current / "config" / "dagster-shared").mkdir(parents=True, exist_ok=True)
    for name in current_ships:
        (current / "config" / "dagster-shared" / name).write_text("load_from: []\n", encoding="utf-8")
    root = str(current) if root is None else root
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    docker = bin_dir / "docker"
    docker.write_text(
        "#!/bin/sh\n"
        'case "$1" in\n'
        f"  info) exit {info_exit} ;;\n"
        '  ps) [ "$2" = "-aq" ] && printf "gone\\nabc123\\n" ;;\n'
        f'  inspect) [ "$4" = gone ] && exit 1; echo {root}/config/dagster-shared/{mounted} ;;\n'
        "esac\n",
        encoding="utf-8",
    )
    docker.chmod(0o755)
    script = (
        "set -euo pipefail\n"
        'die() { echo "$1" >&2; exit 126; }\n'
        f'REL="{release}"\nAPP={current}\nplane_rebind=""\n' + _plane_binds_block()
        + 'echo "PASSED rebind=${plane_rebind}"\n'
    )
    environment = {**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}"}
    return subprocess.run(["bash", "-c", script], capture_output=True, text=True, check=False, env=environment)


def test_plane_binds_refuses_a_workspace_the_new_release_does_not_ship(tmp_path: Path) -> None:
    refused = _run_plane_binds(tmp_path, "workspace.yaml", ["workspace.n150.yaml", "workspace.odroid.yaml"])
    assert refused.returncode == 126 and "PASSED" not in refused.stdout
    assert "binds config/dagster-shared/workspace.yaml," in refused.stderr
    assert "dagster-plane converge --dry-run" in refused.stderr and "--confirm" in refused.stderr


def test_plane_binds_passes_a_host_workspace_the_new_release_ships(tmp_path: Path) -> None:
    passed = _run_plane_binds(tmp_path, "workspace.n150.yaml", ["workspace.n150.yaml", "workspace.odroid.yaml"])
    assert passed.returncode == 0 and "PASSED" in passed.stdout, passed.stderr


def test_plane_binds_ignores_planes_outside_this_install_root(tmp_path: Path) -> None:
    # 같은 호스트의 격리 테스트 plane(다른 체크아웃의 bind)은 이 release와 무관하다.
    ignored = _run_plane_binds(tmp_path, "workspace.yaml", ["workspace.n150.yaml"], root="/home/someone/checkout")
    assert ignored.returncode == 0 and "PASSED" in ignored.stdout, ignored.stderr


def test_plane_binds_compares_the_path_relative_to_the_install_root(tmp_path: Path) -> None:
    # basename이 아니라 설치 root 기준 상대경로로 대조한다 — 같은 이름이 다른 디렉터리에 있어도 통과하지 않는다.
    release = tmp_path / "release"
    (release / "config" / "elsewhere").mkdir(parents=True)
    (release / "config" / "elsewhere" / "workspace.yaml").write_text("load_from: []\n", encoding="utf-8")
    refused = _run_plane_binds(tmp_path, "workspace.yaml", [])
    assert refused.returncode == 126 and "binds config/dagster-shared/workspace.yaml," in refused.stderr


def test_plane_binds_refuses_when_docker_does_not_answer(tmp_path: Path) -> None:
    refused = _run_plane_binds(tmp_path, "workspace.n150.yaml", ["workspace.n150.yaml"], info_exit=1)
    assert refused.returncode == 126 and "docker daemon did not answer" in refused.stderr


def test_plane_binds_lets_the_one_alias_transition_through_and_says_to_converge(tmp_path: Path) -> None:
    # 지금 설치된 release에는 그 파일이 있다(옛 별칭) — 옛 converge는 bind 차이를 못 봐서 설치 전에 고칠 길이 없다. 거부하지 않고
    # 기록하며, 새 release의 converge를 바로 돌리라고 말한다.
    passed = _run_plane_binds(
        tmp_path, "workspace.yaml", ["workspace.n150.yaml"], current_ships=("workspace.yaml", "workspace.n150.yaml")
    )
    assert passed.returncode == 0, passed.stderr
    assert "PASSED rebind=config/dagster-shared/workspace.yaml" in passed.stdout
    assert "dagster-plane converge --dry-run" in passed.stderr and "right after this install" in passed.stderr


def test_the_install_success_message_names_the_pending_converge() -> None:
    text = _INSTALLER.read_text(encoding="utf-8")
    installed = text.index('echo "installed ${SHA} (previous: ${PREV#ktdm-release-})"')
    reminder = text.index('NEXT: the shared Dagster plane still binds ${plane_rebind}')
    cleanup = text.index("prune_releases\n", installed)
    # 성공 경로의 stdout 마지막 줄: 옛 release 정리 뒤, `exit 0` 바로 앞, stderr가 아니다.
    assert installed < cleanup < reminder < text.index("exit 0", installed)
    line = text[text.rindex("\n", 0, reminder) + 1 : text.index("\n", reminder)]
    assert ">&2" not in line
    assert text.index('plane_rebind=""') < text.index("# >>> plane-binds")


def test_plane_binds_refuses_a_file_neither_release_ships(tmp_path: Path) -> None:
    refused = _run_plane_binds(tmp_path, "workspace.yaml", ["workspace.n150.yaml"], current_ships=("workspace.n150.yaml",))
    assert refused.returncode == 126 and "PASSED" not in refused.stdout
    assert (
        "running Dagster plane binds config/dagster-shared/workspace.yaml, which neither the current nor the new release ships"
        in refused.stderr
    )


def test_plane_binds_refuses_an_empty_directory_left_in_the_current_release(tmp_path: Path) -> None:
    # docker가 없는 bind source를 디렉터리로 만들어 둔 경우 — 파일이 아니므로 전환 허용 대상이 아니다.
    (tmp_path / "current" / "config" / "dagster-shared" / "workspace.yaml").mkdir(parents=True)
    refused = _run_plane_binds(tmp_path, "workspace.yaml", ["workspace.n150.yaml"])
    assert refused.returncode == 126 and "which neither the current nor the new release ships" in refused.stderr


# --- 2026-10-17: release root를 설치 root symlink에서 정한다(데이터 디스크에 release를 두는 호스트) ---------------


def _release_root_block() -> str:
    text = _INSTALLER.read_text(encoding="utf-8")
    return text[text.index("# >>> release-root") : text.index("# <<< release-root")]


def _run_release_root(tmp_path: Path, target: str, *, app_dir: Path | None = None) -> subprocess.CompletedProcess[str]:
    """release-root 구획만 돌린다. `stat` shim이 `tmp_path` 밖은 root 소유·0755로, 안은 root 소유·실제 mode로 보여 준다 —
    테스트는 root가 아니라서 소유자는 흉내 내고, mode(group/other 쓰기)·symlink·정규화 검사는 실제 파일로 본다."""
    app = (app_dir or (tmp_path / "opt")) / "kor-travel-docker-manager"
    app.parent.mkdir(parents=True, exist_ok=True)
    app.symlink_to(target)
    shim = tmp_path / "shim"
    shim.mkdir(exist_ok=True)
    real_stat = subprocess.run(["bash", "-c", "command -v stat"], capture_output=True, text=True).stdout.strip()
    (shim / "stat").write_text(
        "#!/bin/bash\n"
        'fmt="$2"; path="$3"\n'
        'if [[ "$fmt" == "%u" ]]; then echo 0; exit 0; fi\n'
        f'if [[ "$path" == "{tmp_path}"* ]]; then exec {real_stat} "$@"; fi\n'
        "echo 755\n",
        encoding="utf-8",
    )
    (shim / "stat").chmod(0o755)
    script = (
        "set -euo pipefail\n"
        'die() { echo "$1" >&2; exit 126; }\n'
        f'export PATH="{shim}:$PATH"\n'
        f'APP="{app}"\n' + _release_root_block() + 'echo "ROOT=${RELEASE_ROOT}"\n'
    )
    return subprocess.run(["bash", "-c", script], capture_output=True, text=True, check=False)


def _trusted(tmp_path: Path, *parts: str) -> Path:
    path = tmp_path.joinpath(*parts)
    path.mkdir(parents=True, exist_ok=True)
    for node in [tmp_path, *path.relative_to(tmp_path).parents, path.relative_to(tmp_path)]:
        (tmp_path / node).chmod(0o755)
    return path


def test_an_absolute_symlink_puts_releases_under_its_parent(tmp_path: Path) -> None:
    root = _trusted(tmp_path, "srv", "ktdm-releases")
    _trusted(tmp_path, "opt")
    passed = _run_release_root(tmp_path, f"{root}/ktdm-release-" + "a" * 40)
    assert passed.returncode == 0, passed.stderr
    assert passed.stdout.splitlines()[-1] == f"ROOT={root}"


def test_a_group_writable_release_root_is_refused(tmp_path: Path) -> None:
    root = _trusted(tmp_path, "srv", "ktdm-releases")
    _trusted(tmp_path, "opt")
    root.chmod(0o775)
    refused = _run_release_root(tmp_path, f"{root}/ktdm-release-" + "a" * 40)
    assert refused.returncode == 126 and "release root must be a root-owned directory chain" in refused.stderr


def test_a_symlink_inside_the_release_root_path_is_refused(tmp_path: Path) -> None:
    real = _trusted(tmp_path, "data", "releases")
    _trusted(tmp_path, "opt")
    (tmp_path / "srv").symlink_to(real.parent)
    refused = _run_release_root(tmp_path, f"{tmp_path}/srv/releases/ktdm-release-" + "a" * 40)
    assert refused.returncode == 126 and "release root must be a canonical directory" in refused.stderr


@pytest.mark.parametrize("shape", ["srv/ktdm-releases/../ktdm-releases", "srv/./ktdm-releases", "srv//ktdm-releases"])
def test_an_uncanonical_release_root_is_refused(tmp_path: Path, shape: str) -> None:
    _trusted(tmp_path, "srv", "ktdm-releases")
    _trusted(tmp_path, "opt")
    refused = _run_release_root(tmp_path, f"{tmp_path}/{shape}/ktdm-release-" + "a" * 40)
    assert refused.returncode == 126 and "release root must be a canonical directory" in refused.stderr, refused.stdout


def test_the_filesystem_root_is_not_a_release_root(tmp_path: Path) -> None:
    _trusted(tmp_path, "opt")
    refused = _run_release_root(tmp_path, "/ktdm-release-" + "a" * 40)
    assert refused.returncode == 126 and "other than /" in refused.stderr


def test_a_symlink_target_with_unexpected_characters_is_refused(tmp_path: Path) -> None:
    root = _trusted(tmp_path, "srv", "ktdm-releases")
    _trusted(tmp_path, "opt")
    refused = _run_release_root(tmp_path, f"{root}/ktdm-release-a b")
    assert refused.returncode == 126 and "unexpected characters" in refused.stderr


def test_the_install_root_directory_is_checked_too(tmp_path: Path) -> None:
    root = _trusted(tmp_path, "srv", "ktdm-releases")
    opt = _trusted(tmp_path, "opt")
    opt.chmod(0o777)
    refused = _run_release_root(tmp_path, f"{root}/ktdm-release-" + "a" * 40)
    assert refused.returncode == 126 and "install root directory must be a root-owned directory chain" in refused.stderr


def test_a_relative_symlink_keeps_the_release_root_next_to_the_install_root(tmp_path: Path) -> None:
    # 종전 동작: 상대 symlink면 설치 root와 같은 디렉터리.
    opt = _trusted(tmp_path, "opt")
    passed = _run_release_root(tmp_path, "ktdm-release-" + "a" * 40)
    assert passed.returncode == 0, passed.stderr
    assert passed.stdout.splitlines()[-1] == f"ROOT={opt}"


def test_the_flip_keeps_relative_links_for_opt_and_absolute_links_elsewhere() -> None:
    text = _INSTALLER.read_text(encoding="utf-8")
    flip = text[text.index('if [[ "${RELEASE_ROOT}" == "$(dirname -- "${APP}")" ]]; then') :]
    assert flip.index('ln -sfn "${NAME}" "${APP}.new"') < flip.index('ln -sfn "${REL}" "${APP}.new"')
    # GC는 release root 안에서만 돈다 — 그 밖의 경로를 지우는 줄이 없다.
    assert 'for old in "${RELEASE_ROOT}"/ktdm-release-*; do' in text
    assert '[[ "${old}" == "${REL}" || "${old}" == "${RELEASE_ROOT}/${PREV}" ]] || candidates+=("${old}")' in text
    assert "/opt/ktdm-release-*" not in text
    assert [line for line in text.splitlines() if "rm -rf --" in line] == [
        '  rm -rf -- "${REL}"',
        '    if ! rm -f -- "${old}/.ktdm-source-revision" || ! rm -rf -- "${old}"; then',
    ]


def _installer_section(name: str) -> str:
    text = _INSTALLER.read_text()
    return text[text.index(f"# >>> {name}"):text.index(f"# <<< {name}")]


# --- 2026-12-23: 컨테이너가 쓰는 옛 release는 지우지 않는다 ---------------------------------------------------

_NEW, _PREVIOUS, _OLD, _UNUSED = (f"ktdm-release-{digit * 40}" for digit in "abcd")


# 실제 docker처럼 `--format`에 적힌 항목만 낸다. 없는 항목을 물으면 실패한다.
_FAKE_INSPECT = '''import json, re, sys
template = sys.argv[sys.argv.index("--format") + 1]
def value(item, path):
    for key in path.split("."):
        item = item[key]
    return item
for line in open(sys.argv[1], encoding="utf-8"):
    item = json.loads(line)
    print(re.sub(r"{{(json )?[.]([A-Za-z.]+)}}",
                 lambda m: json.dumps(value(item, m[2])) if m[1] else str(value(item, m[2])), template))
'''


class _Host:
    """release 넷(새 것·직전·옛 것 둘)과 설치 root symlink, 가짜 docker를 가진 서버."""

    def __init__(self, tmp_path: Path, layout: str) -> None:
        self.tmp = tmp_path
        self.app = tmp_path / "opt" / "kor-travel-docker-manager"
        self.app.parent.mkdir()
        # 상대 symlink(release가 설치 root 옆)와 절대 symlink(데이터 디스크) 두 구조.
        self.root = self.app.parent if layout == "opt" else tmp_path / "srv" / "ktdm-releases"
        self.root.mkdir(parents=True, exist_ok=True)
        for name in (_NEW, _PREVIOUS, _OLD, _UNUSED):
            (self.root / name / "config" / "rules").mkdir(parents=True)
            (self.root / name / ".ktdm-source-revision").write_text("x\n", encoding="utf-8")
        self.app.symlink_to(_NEW if layout == "opt" else self.root / _NEW)
        self.containers: list[dict] = []
        self.keep_directories = False

    def container(self, name: str, *sources: str | Path, held: Sequence[str] = (), **labels: str | Path) -> None:
        """`held`는 도는 컨테이너가 시작할 때 붙인 경로(파일시스템 안의 경로)다. 비우면 멈춘 컨테이너다."""
        pid = len(self.containers) + 1 if held else 0
        if held:
            (self.tmp / "proc" / str(pid)).mkdir(parents=True)
            (self.tmp / "proc" / str(pid) / "mountinfo").write_text("".join(
                f"{number} 1 252:0 {path} /inside/{number} ro,relatime - ext4 /dev/disk rw\n"
                for number, path in enumerate(held, 10)
            ), encoding="utf-8")
        self.containers.append({
            "Name": f"/{name}",
            "State": {"Pid": pid},
            "Mounts": [{"Type": "bind", "Source": str(source)} for source in sources],
            "Config": {
                "Labels": {f"com.docker.compose.project.{key}": str(value) for key, value in labels.items()} or None,
            },
        })

    def finish(self, *, previous: str = _PREVIOUS, docker: str | None = None) -> subprocess.CompletedProcess[str]:
        lines = self.tmp / "containers.jsonl"
        lines.write_text("".join(json.dumps(item) + "\n" for item in self.containers), encoding="utf-8")
        bin_dir = self.tmp / "bin"
        bin_dir.mkdir()
        (self.tmp / "inspect.py").write_text(_FAKE_INSPECT, encoding="utf-8")
        fake = bin_dir / "docker"
        # `-a` 없이 부르면 멈춘 컨테이너를 놓친다 — 그때는 빈 목록을 준다.
        fake.write_text("#!/bin/bash\n" + (docker or (
            'case "$1" in\n'
            f'  ps) [[ "$2" == -aq ]] && seq {len(self.containers)}; exit 0 ;;\n'
            f'  inspect) [[ "$#" -gt 5 ]] || exit 1; exec "{sys.executable}" "{self.tmp}/inspect.py" "{lines}" "$@" ;;\n'  # ID가 없으면 실제처럼 실패한다.
            "  *) exit 97 ;;\n"
            "esac\n"
        )), encoding="utf-8")
        fake.chmod(0o755)
        if self.keep_directories:  # 디렉터리를 지우다 끊긴 경우
            (bin_dir / "rm").write_text('#!/bin/bash\n[[ "$1" != -rf ]] || exit 1\nexec /bin/rm "$@"\n', encoding="utf-8")
            (bin_dir / "rm").chmod(0o755)
        text = _INSTALLER.read_text(encoding="utf-8")
        finish = text[text.index("finish_install() {") : text.index("if ! ${CLI_ONLY}; then\n# host 파일")]
        script = (
            f'set -euo pipefail\nAPP="{self.app}"\nRELEASE_ROOT="{self.root}"\nNAME={_NEW}\nSHA={"a" * 40}\n'
            f'REL="{self.root}/{_NEW}"\nPREV={previous}\nplane_rebind=config/workspace.yaml\n'
            + _installer_section("release-gc").replace('f"/proc/{pid}/', f'f"{self.tmp}/proc/{{pid}}/')
            + finish + "finish_install\n"
        )
        return subprocess.run(
            ["bash", "-c", script], capture_output=True, text=True, check=False,
            env={**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}"},
        )

    def left(self) -> set[str]:
        """revision 표식까지 온전한 release."""
        return {path.parent.name for path in self.root.glob("ktdm-release-*/.ktdm-source-revision")}


@pytest.fixture(params=["opt", "srv"])
def host(tmp_path: Path, request: pytest.FixtureRequest) -> _Host:
    return _Host(tmp_path, request.param)


def _assert_only_the_used_release_is_kept(host: _Host, result: subprocess.CompletedProcess[str]) -> None:
    assert result.returncode == 0, result.stderr
    assert host.left() == {_NEW, _PREVIOUS, _OLD}
    assert not (host.root / _UNUSED).exists()
    assert f"kept old release {_OLD}: still used by " in result.stderr
    assert _UNUSED not in result.stderr
    assert result.stdout.splitlines()[-1].startswith("NEXT: ")


def test_old_releases_nobody_uses_are_removed(host: _Host) -> None:
    host.container("current", host.app / "config" / "rules", working_dir=host.app)
    host.container("whole-disk", "/", host.root)  # 상위 디렉터리를 붙인 감시 컨테이너는 release를 쓰는 것이 아니다.
    host.container("similar-name", host.root / f"{_OLD}-copy" / "config")
    host.container("other", "/somewhere/else", "", working_dir="")
    result = host.finish()
    assert result.returncode == 0 and result.stderr == "", result.stderr
    assert host.left() == {_NEW, _PREVIOUS}
    assert not (host.root / _OLD).exists() and not (host.root / _UNUSED).exists()


def test_old_releases_are_removed_when_there_is_no_container(host: _Host) -> None:
    assert host.finish().returncode == 0
    assert host.left() == {_NEW, _PREVIOUS}


def test_a_mounted_old_release_is_kept_and_every_user_is_named(host: _Host) -> None:
    host.container("prometheus", "/data", host.root / _OLD / "config" / "rules")
    host.container("gateway", host.root / _OLD)
    host.container("unrelated", "/data")
    result = host.finish()
    _assert_only_the_used_release_is_kept(host, result)
    assert "still used by gateway, prometheus — " in result.stderr
    assert "unrelated" not in result.stderr


@pytest.mark.parametrize("label", ["config_files", "working_dir", "environment_file"])
def test_a_compose_label_inside_an_old_release_keeps_it(host: _Host, label: str) -> None:
    path = host.root / _OLD
    value = path if label == "working_dir" else f"{host.app}/first.yml,{path}/second.yml"
    host.container("labelled", **{label: value})
    result = host.finish()
    _assert_only_the_used_release_is_kept(host, result)
    assert "still used by labelled — " in result.stderr


def test_a_relative_compose_file_is_read_from_the_working_directory(host: _Host) -> None:
    (host.root / "project").mkdir()
    host.container("relative", working_dir=host.root / "project", config_files=f"../{_OLD}/docker-compose.yml")
    _assert_only_the_used_release_is_kept(host, host.finish())


@pytest.mark.parametrize("target", [".", "config"])
def test_a_symlink_into_an_old_release_is_resolved(host: _Host, target: str) -> None:
    (host.tmp / "pinned").symlink_to(host.root / _OLD / target)
    host.container("through-link", host.tmp / "pinned" / "rules")
    _assert_only_the_used_release_is_kept(host, host.finish())


def test_a_mount_that_leaves_the_old_release_through_a_symlink_keeps_it(host: _Host) -> None:
    # 실제 경로는 release 밖이지만, 지우면 다음 시작에서 이 경로를 찾지 못한다.
    (host.tmp / "shared").mkdir()
    (host.root / _OLD / "shared").symlink_to(host.tmp / "shared")
    host.container("out-link", host.root / _OLD / "shared")
    _assert_only_the_used_release_is_kept(host, host.finish())


def test_a_source_already_missing_inside_an_old_release_keeps_it(host: _Host) -> None:
    host.container("missing-file", host.root / _OLD / "gone" / "file.yml")
    _assert_only_the_used_release_is_kept(host, host.finish())


# 도는 컨테이너가 붙잡은 경로는 그 파일시스템 안의 경로라, 데이터 디스크에서는 host의 경로와 앞부분이 다르다.
@pytest.mark.parametrize("prefix", ["", "/opt", "/data/releases"])
@pytest.mark.parametrize("inside", ["/config/rules", ""])
def test_a_folder_a_running_container_still_holds_keeps_its_release(host: _Host, prefix: str, inside: str) -> None:
    # 설치 root를 거쳐 붙여서 적힌 경로는 새 release로 풀린다. 지우면 폴더가 비고 reload가 규칙을 잃는다.
    host.container(
        "prometheus", host.app / "config" / "rules", held=["/", f"{prefix}/{_OLD}{inside}", "/data/tsdb"]
    )
    result = host.finish()
    _assert_only_the_used_release_is_kept(host, result)
    assert "still used by prometheus — recreate from " in result.stderr


def test_a_single_file_a_running_container_holds_does_not_keep_its_release(host: _Host) -> None:
    (host.root / _OLD / "gateway.conf").write_text("x", encoding="utf-8")
    gone = f"ktdm-release-{'9' * 40}"
    host.container("gateway", host.app / "gateway.conf", held=[f"/opt/{_OLD}/gateway.conf"])
    host.container("replaced", host.app / "gateway.conf", held=[f"/opt/{_OLD}/gateway.conf//deleted"])
    host.container("already-gone", host.app / "gateway.conf", held=[f"/opt/{gone}/gateway.conf//deleted"])
    host.container("current", host.app / "config", held=[f"/opt/{_NEW}/config", f"/opt/{_PREVIOUS}/config", "/opt"])
    host.container("similar-name", "/data", held=[f"/opt/{_OLD}-copy/config", f"/opt/x{_OLD}/config"])
    result = host.finish()
    assert result.returncode == 0 and result.stderr == "", result.stderr
    assert host.left() == {_NEW, _PREVIOUS}


def test_an_interrupted_removal_leaves_no_revision_marker(host: _Host) -> None:
    # 표식이 남은 반쪽 트리는 다음 설치가 완성된 release로 알고 다시 쓴다.
    host.keep_directories = True
    result = host.finish()
    assert (host.root / _OLD).is_dir()
    assert _OLD not in host.left()
    # 설치는 끝났으므로 성공으로 끝나고, 못 지운 것과 남은 할 일을 알린다.
    assert result.returncode == 0, result.stderr
    assert f"could not remove old release {_OLD}" in result.stderr and f"could not remove old release {_UNUSED}" in result.stderr
    assert result.stdout.splitlines()[-1].startswith("NEXT: ")


def test_only_directories_the_installer_made_are_removed(host: _Host) -> None:
    kept = [host.root / f"ktdm-release-{name}" for name in ("notes", "a" * 39, _OLD.removeprefix("ktdm-release-") + ".bak")]
    for path in kept:
        path.mkdir()
    link = host.root / f"ktdm-release-{'e' * 40}"
    link.symlink_to(host.root / _NEW)
    result = host.finish()
    assert result.returncode == 0 and result.stderr == "", result.stderr
    assert all(path.is_dir() for path in kept) and link.is_symlink()
    assert host.left() == {_NEW, _PREVIOUS, link.name}  # 링크 너머 활성 release의 표식이 그대로다.


def test_a_container_that_vanishes_during_the_first_look_does_not_stop_the_cleanup(host: _Host) -> None:
    first = host.tmp / "first"
    result = host.finish(docker=(
        f'if [[ "$1" == ps ]]; then echo 1; [[ -e "{first}" ]] || echo 2; exit 0; fi\n'
        """echo '{"name":"/a","pid":0,"mounts":[],"labels":null}'\n"""
        f'[[ -e "{first}" ]] || {{ touch "{first}"; exit 1; }}\n'
    ))
    assert result.returncode == 0 and result.stderr == "", result.stderr
    assert host.left() == {_NEW, _PREVIOUS}


def test_nothing_is_removed_when_a_running_container_cannot_be_read(host: _Host) -> None:
    host.container("exited", "/data", held=["/data"])
    (host.tmp / "proc" / "1" / "mountinfo").unlink()
    result = host.finish()
    assert result.returncode == 0, result.stderr
    assert host.left() == {_NEW, _PREVIOUS, _OLD, _UNUSED}
    assert f"kept all of them: {_OLD} {_UNUSED}" in result.stderr


@pytest.mark.parametrize("docker", [
    'exit 1',
    '[[ "$1" == ps ]] && { echo 1; exit 1; }; echo "{}"',
    '[[ "$1" == ps ]] && { echo 1; exit 0; }; exit 1',
    # 목록과 inspect 사이에 하나가 사라졌다: 나머지만 나오고 실패로 끝난다.
    """[[ "$1" == ps ]] && { echo 1; echo 2; exit 0; }; echo '{"name":"/a","pid":0,"mounts":[],"labels":null}'; exit 1""",
    """[[ "$1" == ps ]] && { echo 1; exit 0; }; echo '{"name":"/a","pid":0,"mounts":['""",
], ids=["down", "ps-fails-late", "inspect-fails", "container-vanished", "truncated"])
def test_nothing_is_removed_when_docker_cannot_tell(host: _Host, docker: str) -> None:
    result = host.finish(docker=docker + "\n")
    assert result.returncode == 0, result.stderr
    assert host.left() == {_NEW, _PREVIOUS, _OLD, _UNUSED}
    assert f"kept all of them: {_OLD} {_UNUSED}" in result.stderr
    assert result.stdout.splitlines()[-1].startswith("NEXT: ")


def test_the_release_check_cannot_hang_or_hide_a_failed_inspect() -> None:
    calls = [line for line in _installer_section("release-gc").splitlines() if re.search(r"\bdocker (ps|inspect)\b", line)]
    assert len(calls) == 2 and all(re.search(r"\btimeout \d+ docker ", line) for line in calls)
    # inspect의 실패는 파이프 앞쪽이라 pipefail이 있어야 보인다.
    assert "\nset -euo pipefail\n" in _INSTALLER.read_text(encoding="utf-8")


def test_reinstalling_the_active_release_removes_nothing(host: _Host) -> None:
    result = host.finish(previous=_NEW, docker="exit 97\n")
    assert result.returncode == 0 and result.stderr == ""
    assert host.left() == {_NEW, _PREVIOUS, _OLD, _UNUSED}


def _run_release_users(monkeypatch: pytest.MonkeyPatch, release: Path, source: str) -> str:
    """설치기 안의 Python만 이 프로세스에서 돌린다."""
    program = _installer_section("release-gc").split("python3 -I -c '", 1)[1].split("' \"$@\"", 1)[0]
    line = json.dumps({"name": "/aliased", "pid": 0, "mounts": [{"Source": source}], "labels": None})
    output = io.StringIO()
    monkeypatch.setattr(sys, "argv", ["-c", str(release)])
    monkeypatch.setattr(sys, "stdin", io.StringIO(line + "\n"))
    monkeypatch.setattr(sys, "stdout", output)
    exec(compile(program, "release-gc", "exec"), {"__name__": "release_gc"})
    return output.getvalue()


def test_the_same_directory_bind_mounted_elsewhere_is_recognised(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # 데이터 디스크의 release root는 두 경로로 보일 수 있다. bind mount는 symlink가 아니라 realpath로 풀리지 않는다.
    release = tmp_path / "srv" / _OLD
    release.mkdir(parents=True)
    real_stat = os.stat
    alias = f"/not-a-real-disk/releases/{_OLD}"
    monkeypatch.setattr(os, "stat", lambda path, **kw: real_stat(release if str(path) == alias else path, **kw))
    assert _run_release_users(monkeypatch, release, f"{alias}/config/rules") == f"{release}\taliased\n"
    assert _run_release_users(monkeypatch, release, "/not-a-real-disk/releases/other/config") == ""


def test_an_unreadable_path_is_not_treated_as_unused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    release = tmp_path / _OLD
    release.mkdir()
    real_stat = os.stat

    def guarded(path, **kw):
        if str(path) == "/not-a-real-disk/closed":
            raise PermissionError(13, "denied", str(path))
        return real_stat(path, **kw)

    monkeypatch.setattr(os, "stat", guarded)
    with pytest.raises(PermissionError):
        _run_release_users(monkeypatch, release, "/not-a-real-disk/closed/config")


@pytest.mark.parametrize("load,active,pid,accepted", [
    ("loaded", "inactive", "0", True),
    ("not-found", "inactive", "0", True),
    ("loaded", "active", "123", False),
    ("loaded", "activating", "0", False),
    ("loaded", "inactive", "123", False),
    ("loaded", "failed", "0", False),
])
def test_cli_only_requires_both_services_already_stopped(load, active, pid, accepted):
    script = "set -euo pipefail\ndie() { echo \"$1\" >&2; exit 126; }\n"
    script += f"systemctl() {{ printf '%s\\n' LoadState={load} ActiveState={active} MainPID={pid}; }}\n"
    script += _installer_section("cli-service-state") + "\nrequire_cli_services_stopped\n"
    result = subprocess.run(["bash", "-c", script], capture_output=True, text=True)
    assert (result.returncode == 0) is accepted


@pytest.mark.parametrize("exit_code", [0, 1])
def test_cli_only_finishes_by_cli_validation_without_service_start(tmp_path, exit_code):
    executable = tmp_path / "backend/.venv/bin/ktdctl"
    executable.parent.mkdir(parents=True)
    executable.write_text(f"#!/bin/bash\n[[ \"$*\" == 'targets validate --json' ]] || exit 99\nexit {exit_code}\n")
    executable.chmod(0o700)
    script = f"set -euo pipefail\nAPP={tmp_path}\nPREV=ktdm-release-old\nSRC=/owned-source\nCLI_ONLY=true\n"
    script += "finish_install() { echo FINISHED; }\nsystemctl() { exit 98; }\n"
    script += _installer_section("cli-finish")
    result = subprocess.run(["bash", "-c", script], capture_output=True, text=True)
    assert result.returncode == exit_code
    assert ("FINISHED" in result.stdout) is (exit_code == 0)
    if exit_code:
        assert "--cli-only" in result.stderr


def test_cli_only_argument_is_accepted_before_host_access():
    result = _run("--cli-only", "--expected-source-revision", "x")
    assert result.returncode == 126
    assert "must be a full 40-hex revision" in result.stderr


def test_cli_only_excludes_host_files_and_unit_mutations():
    text = _INSTALLER.read_text()
    start = text.index("if ! ${CLI_ONLY}; then\n# host 파일")
    end = text.index('systemctl enable "${units[@]}"\nfi', start)
    block = text[start:end]
    assert "systemd-tmpfiles --create" in block
    assert "/etc/systemd/system/ktdm-backend.service" in block
    assert "/etc/systemd/system/ktdm-frontend.service" in block
    assert "/etc/logrotate.d/kor-travel-docker-manager" in block
    assert "systemctl daemon-reload" in block
    assert text.index("# <<< cli-finish") < text.index("systemctl reset-failed")
    assert text.count("require_cli_services_stopped") == 3


@pytest.mark.parametrize("has_unit", [True, False])
def test_a_release_without_the_access_unit_still_installs(tmp_path: Path, has_unit: bool) -> None:
    """이전 release로 되돌리는 설치. host 파일 구간 전체를 실제로 실행한다(host 경로와 명령만 바꿔 끼운다)."""

    text = _INSTALLER.read_text(encoding="utf-8")
    start = text.index("if ! ${CLI_ONLY}; then\n# host 파일")
    end_mark = 'systemctl enable "${units[@]}"\nfi'
    block = text[start:text.index(end_mark, start) + len(end_mark)]
    release, host, bin_dir = tmp_path / "release", tmp_path / "host", tmp_path / "bin"
    names = ["tmpfiles.d/kor-travel-docker-manager.conf", "systemd/ktdm-backend.service"]
    for name in [*names, *(["systemd/ktdm-admin-access.service"] if has_unit else [])]:
        path = release / "deploy" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"new {name}\n", encoding="utf-8")
    (release / ".env").write_text("", encoding="utf-8")
    python = release / "backend" / ".venv" / "bin" / "python"
    python.parent.mkdir(parents=True)
    python.write_text(f'#!/bin/bash\nexec "{sys.executable}" "$@"\n', encoding="utf-8")
    python.chmod(0o755)
    for directory in ("etc/systemd/system", "etc/logrotate.d", "usr/lib/tmpfiles.d"):
        (host / directory).mkdir(parents=True)
    installed = host / "etc/systemd/system/ktdm-admin-access.service"
    installed.write_text("already installed\n", encoding="utf-8")
    bin_dir.mkdir()
    for name in ("systemctl", "systemd-tmpfiles"):
        (bin_dir / name).write_text(f'#!/bin/bash\necho "{name} $*" >> "{tmp_path}/calls"\n', encoding="utf-8")
        (bin_dir / name).chmod(0o755)
    block = re.sub(r"(?<![\w}])/(etc|usr/lib)/", rf"{host}/\1/", block).replace("-o root -g root ", "")

    result = subprocess.run(
        ["bash", "-c", f'set -euo pipefail\ndie() {{ echo "$*" >&2; exit 1; }}\nCLI_ONLY=false\nREL="{release}"\n{block}'],
        capture_output=True, text=True, check=False, env={**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}"},
    )

    assert result.returncode == 0, result.stderr
    calls = (tmp_path / "calls").read_text(encoding="utf-8").splitlines()
    assert calls[-2:] == [
        "systemctl daemon-reload",
        "systemctl enable ktdm-backend.service" + (" ktdm-admin-access.service" if has_unit else ""),
    ]
    assert (host / "etc/systemd/system/ktdm-backend.service").read_text(encoding="utf-8").startswith("new ")
    assert installed.read_text(encoding="utf-8").startswith("new " if has_unit else "already installed")


def test_installer_has_no_control_bytes() -> None:
    """sed 역참조 `\1`이 편집 중 0x01로 바뀌어 pip 핀을 못 찾던 회귀(n150 설치 실패) 방지."""
    data = _INSTALLER.read_bytes()
    bad = sorted({b for b in data if b < 0x20 and b not in (0x09, 0x0A)})
    assert not bad, f"제어 문자 {bad!r}가 설치기에 있다"


def test_pip_pin_extraction_reads_backreference() -> None:
    """설치기와 같은 sed 식으로 `pip==X`에서 X를 뽑는지 확인한다."""
    line = next(
        ln for ln in _INSTALLER.read_text(encoding="utf-8").splitlines() if "PIP_PIN=\"$(" in ln
    )
    expr = line.split("sed -n -E '", 1)[1].split("'", 1)[0]
    out = subprocess.run(
        ["sed", "-n", "-E", expr],
        input="other==1\npip==26.3\n",
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    assert out == "26.3"


def _run_host_python(tmp_path: Path, project: str, host: str) -> subprocess.CompletedProcess[str]:
    """실제 블록을 가짜 git·python3로 돌린다."""
    (tmp_path / "pyproject.toml").write_text(project, encoding="utf-8")
    stub = f"""set -euo pipefail
die() {{ echo "$1" >&2; exit 126; }}
git_src() {{ [[ "$*" == "show abc:backend/pyproject.toml" ]] && cat '{tmp_path}/pyproject.toml'; }}
python3() {{ echo '{host}'; }}
SHA=abc
"""
    return subprocess.run(
        ["bash", "-c", stub + _installer_section("host-python") + "\necho continued\n"],
        capture_output=True, text=True, check=False,
    )


def _project(python_line: str) -> str:
    return f'[tool.poetry.dependencies]\n{python_line}\nfastapi = "==0.168.4"\npython-dotenv = "==1.2.4"\n'


@pytest.mark.parametrize("host", ["3.12", "3.15"])
def test_a_host_python_the_release_was_not_tested_on_is_refused(tmp_path: Path, host: str) -> None:
    result = _run_host_python(tmp_path, _project('python = "~3.14"'), host)
    assert result.returncode == 126
    assert f"host python3 is {host}" in result.stderr and "3.14 only" in result.stderr


@pytest.mark.parametrize(("declared", "host"), [("~3.14", "3.14"), ("^3.11", "3.14"), ("^3.12", "3.15")])
def test_the_pinned_python_and_older_revisions_are_not_blocked(tmp_path: Path, declared: str, host: str) -> None:
    result = _run_host_python(tmp_path, _project(f'python = "{declared}"'), host)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "continued"


@pytest.mark.parametrize("line", [
    'python = "~3.14" # 운영과 같은 버전', "python = '~3.14'", 'python = "~3.14.0"', 'python = ">=3.14,<3.15"',
    'python = "~3.14"\npython = "~3.14"', "# python 없음",
])
def test_an_unreadable_python_pin_stops_the_install(tmp_path: Path, line: str) -> None:
    """표기가 바뀌어 읽지 못하면 확인이 조용히 꺼지지 않고 멈춘다."""
    result = _run_host_python(tmp_path, _project(line), "3.14")
    assert result.returncode == 126
    assert "cannot read the python version" in result.stderr


def test_the_host_python_check_also_covers_an_already_built_release() -> None:
    text = _INSTALLER.read_text(encoding="utf-8")
    end = text.index("# <<< host-python")
    assert end < text.index('if [[ "$(cat "${REL}/.ktdm-source-revision"') < text.index('rm -rf -- "${REL}"')


def test_ci_and_the_installer_use_the_same_python_pin(tmp_path: Path) -> None:
    root = _INSTALLER.parents[1]
    source = (root / "backend/pyproject.toml").read_text(encoding="utf-8")
    project = tomllib.loads(source)
    pin = project["tool"]["poetry"]["dependencies"]["python"].removeprefix("~")
    workflow = (root / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    assert set(re.findall(r'python-version: "([^"]+)"', workflow)) == {pin}
    assert project["tool"]["ruff"]["target-version"] == "py" + pin.replace(".", "")
    # 설치 프로그램이 실제 파일에서 같은 값을 읽는지 본다.
    assert _run_host_python(tmp_path, source, pin).returncode == 0
    refused = _run_host_python(tmp_path, source, "3.0")
    assert refused.returncode == 126 and f"tested on {pin} only" in refused.stderr
