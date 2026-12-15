# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Youn-sok Choi (digitie)
"""독립 배포 도구의 Common 원본 고정. test_deploy_runs_copy에서 변조를 검사한다."""

from hashlib import sha256
from pathlib import Path

_source = Path(__file__).with_name("dagster_deploy_runs.py")
if (
    _source.parent.is_symlink()
    or _source.is_symlink()
    or not _source.is_file()
    or sha256(_source.read_bytes()).hexdigest() != "521768d8c7dfe11bee4a613c3bd1b2308a73c859f85b75f060b61e39448c0649"
):
    raise ImportError("Common 활성 실행 판정 파일이 승인본과 다릅니다")
