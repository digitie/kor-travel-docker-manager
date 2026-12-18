# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Youn-sok Choi (digitie)
# ruff: noqa: E501
# Origin: kor-travel-docker-manager@917126a backend/src/kor_travel_docker_manager/services/secure_state_file.py
# Derived-From: fsync_directory, atomic_write_bytes, atomic_write_json, env_flag
# Modified: 2026-12-17 — 앱 이력 설명을 걷어내고 `str` 경로를 받게 했다. `insecure_mode_allowed`는
#   앱 정책이라 옮기지 않았다.
"""상태 파일의 원자적 쓰기와 디렉터리 fsync(표준 라이브러리만).

같은 디렉터리의 임시 파일에 쓰고 → 파일 fsync → mode 지정 → `os.replace`로 교체한 뒤 → 부모
디렉터리를 fsync한다. POSIX에서 rename의 내구성은 디렉터리 자체를 fsync해야 보장된다. 이 마지막
단계를 빠뜨리면 전원이 끊겼을 때 교체가 디스크에 남지 않을 수 있다(파일 내용 fsync와는 별개).

범위는 일부러 좁다. 기존 파일이 symlink인지(`O_NOFOLLOW`)·소유자가 누구인지 같은 정책은 파일마다
지키려는 것이 달라 여기서 정하지 않는다. 그런 정책이 필요한 자리는 이 함수로 일괄 치환하지 말고
따로 검토한다. Windows에서는 디렉터리 fsync가 조용히 생략된다(최선의 노력).
"""

from __future__ import annotations

import json
import os
import tempfile
from collections.abc import Mapping
from pathlib import Path
from typing import Any

__all__ = ["atomic_write_bytes", "atomic_write_json", "env_flag", "fsync_directory"]


def fsync_directory(path: str | os.PathLike[str]) -> None:
    """디렉터리 항목 교체(rename)가 crash 뒤에도 남게 한다. 실패해도 조용히 넘어간다.

    디렉터리 fsync를 지원하지 않는 파일시스템·OS도 있고, 이미 끝난 교체를 이 단계의 실패로
    되돌리면 안 된다(파일은 이미 올바른 내용으로 있다).
    """
    try:
        directory_fd = os.open(os.fspath(path), os.O_RDONLY | getattr(os, "O_CLOEXEC", 0))
    except OSError:
        return
    try:
        os.fsync(directory_fd)
    except OSError:
        pass
    finally:
        os.close(directory_fd)


def atomic_write_bytes(
    path: str | os.PathLike[str],
    data: bytes,
    *,
    mode: int,
    directory_mode: int | None = None,
    dir_fsync: bool = True,
) -> None:
    """`data`를 `path`에 원자적으로 쓴다. 실패하면 임시 파일을 지우고 예외를 그대로 올린다.

    `mode`는 교체 전에 임시 파일에 건다(교체 순간부터 그 권한이다). `directory_mode`를 주면 부모
    디렉터리 mode도 맞춘다 — 파일 mode만 맞아도 부모를 통과할 수 없으면 읽는 쪽은 lstat도 못 한다.
    부모 chmod 실패(소유자가 아님 등)는 원본처럼 조용히 넘어간다. 부모 mode가 보안 조건이면
    호출자가 쓰기 뒤에 `os.stat`으로 확인한다.

    Windows: `mode`에서 쓰기 비트를 빼면(예 `0o444`) 그 파일은 읽기 전용이 되어 **다음**
    `os.replace`가 `PermissionError`로 실패한다. Windows에서는 쓰기 가능한 mode를 쓴다.
    """
    target = Path(path)
    parent = target.parent
    parent.mkdir(parents=True, exist_ok=True)
    if directory_mode is not None:
        try:
            os.chmod(parent, directory_mode)
        except OSError:
            pass
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{target.name}.", suffix=".tmp", dir=str(parent)
    )
    temporary_path = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(temporary_path, mode)
        os.replace(temporary_path, target)
    except BaseException:
        temporary_path.unlink(missing_ok=True)
        raise
    if dir_fsync:
        fsync_directory(parent)


def atomic_write_json(
    path: str | os.PathLike[str],
    payload: Mapping[str, Any],
    *,
    mode: int,
    directory_mode: int | None = None,
    dir_fsync: bool = True,
) -> None:
    """`atomic_write_bytes` + JSON 직렬화(`ensure_ascii=True`, `indent=2`, 끝에 개행 하나)."""
    body = json.dumps(payload, ensure_ascii=True, indent=2) + "\n"
    atomic_write_bytes(
        path, body.encode("utf-8"), mode=mode, directory_mode=directory_mode, dir_fsync=dir_fsync
    )


def env_flag(env_name: str) -> bool:
    """opt-in 환경 변수 하나를 읽는다. 앞뒤 공백을 걷은 값이 정확히 `"1"`일 때만 True다.

    `true`·`yes`는 켜지 않는다 — 사람이 명시적으로 `1`을 export하는 토글이라 해석을 넓히지 않는다.
    """
    return os.environ.get(env_name, "").strip() == "1"
