"""안전 확인용 파일 존재 검사 — "없음"과 "확인할 수 없음"을 구분한다."""

from __future__ import annotations

import os
import stat
from pathlib import Path


def _stat(path: Path | str, *, follow_symlinks: bool = True) -> os.stat_result | None:
    try:
        return os.stat(path, follow_symlinks=follow_symlinks)
    except (FileNotFoundError, NotADirectoryError):
        return None


def path_exists(path: Path | str, *, follow_symlinks: bool = True) -> bool:
    """정말 없을 때만 False다. 권한 등으로 확인하지 못하면 OSError를 낸다.

    Python 3.14의 `Path.exists()`는 상위 폴더에 들어갈 권한이 없어도 False다. 없으면
    통과하는 검사에 쓰면 읽지 못한 파일을 없는 것으로 보고 지나간다.
    """
    return _stat(path, follow_symlinks=follow_symlinks) is not None


def path_may_exist(path: Path | str) -> bool:
    """있거나 확인할 수 없으면 True. "없어야 통과"하는 검사에 쓴다. 링크는 따라가지 않는다."""
    try:
        return path_exists(path, follow_symlinks=False)
    except OSError:
        return True


def path_is_file(path: Path | str) -> bool:
    """`Path.is_file()`과 같지만 확인하지 못하면 OSError를 낸다."""
    info = _stat(path)
    return info is not None and stat.S_ISREG(info.st_mode)
