"""배포 직전의 패키지 업데이트 점검(`scripts/check-host-package-window`)."""

from __future__ import annotations

import os
import subprocess
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts/check-host-package-window"


def _check(tmp_path: Path, *, service: str = "inactive", upgrade_in: int | None = 7200, load: str = "loaded",
           timer: str = "active", running: str = "", show_exit: int = 0) -> subprocess.CompletedProcess[str]:
    next_line = "" if upgrade_in is None else f"@{int(time.time()) + upgrade_in}"
    (tmp_path / "systemctl").write_text(
        "#!/bin/bash\n"
        f"[ {show_exit} = 0 ] || exit {show_exit}\n"
        'case "$2" in\n'
        f"  apt-daily-upgrade.service) printf 'LoadState=loaded\\nActiveState={service}\\n' ;;\n"
        "  *.service) printf 'LoadState=loaded\\nActiveState=inactive\\n' ;;\n"
        f"  apt-daily-upgrade.timer) printf 'LoadState={load}\\nActiveState={timer}\\nNextElapseUSecRealtime={next_line}\\n' ;;\n"
        "  *.timer) printf 'LoadState=loaded\\nActiveState=active\\nNextElapseUSecRealtime=@9999999999\\n' ;;\n"
        "esac\n"
    )
    (tmp_path / "pgrep").write_text(f"#!/bin/bash\n[ -n '{running}' ] && echo 123 || exit 1\n")
    for name in ("systemctl", "pgrep"):
        (tmp_path / name).chmod(0o755)
    return subprocess.run(["bash", str(SCRIPT)], capture_output=True, text=True, check=False,
                          env={**os.environ, "PATH": f"{tmp_path}:{os.environ['PATH']}"})


@pytest.mark.parametrize("state", [
    {}, {"load": "not-found", "timer": "inactive", "upgrade_in": None}, {"timer": "inactive", "upgrade_in": None},
])
def test_quiet_host_passes(tmp_path: Path, state: dict[str, object]) -> None:
    result = _check(tmp_path, **state)  # type: ignore[arg-type]
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize("state,message", [
    ({"service": "activating"}, "apt-daily-upgrade.service"),
    ({"running": "dpkg"}, "apt/dpkg"),
    ({"upgrade_in": 600}, "within 30 minutes"),
    ({"upgrade_in": -5}, "within 30 minutes"),
])
def test_running_or_due_update_makes_the_deploy_wait(tmp_path: Path, state: dict[str, object], message: str) -> None:
    result = _check(tmp_path, **state)  # type: ignore[arg-type]
    assert result.returncode == 1
    assert message in result.stderr


@pytest.mark.parametrize("state", [{"upgrade_in": None}, {"show_exit": 1}, {"service": ""}])
def test_unreadable_state_is_not_reported_as_quiet(tmp_path: Path, state: dict[str, object]) -> None:
    assert _check(tmp_path, **state).returncode == 2  # type: ignore[arg-type]


def test_installer_checks_the_window_before_it_takes_the_lock() -> None:
    installer = (ROOT / "scripts/install-ktdm-trusted-release").read_text()
    call = installer.index('"${BASH_SOURCE[0]%/*}/check-host-package-window"')
    assert installer.index('"$(id -u)" == "0"') < call < installer.index("flock -n 9")
