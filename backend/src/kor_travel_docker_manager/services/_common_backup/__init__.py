# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Youn-sok Choi (digitie)
"""Common 백업 엔진(manifest v2·directory 형식) 사본. 아래 고정값과 파일이 맞는지는 import 시점과
test_backup_engine이, 고정값이 Common 원본과 같은지는 저장소 루트 `kor-travel-common.backup.vendored.json`과
Common의 `tools/check_vendored_copies.py`가 검증한다.

**임시 고정(TEMPORARY)**: 원본은 kor-travel-common@48a3f918d400ad63222be2d9cb32495a429f7ebf — 아직 머지되지 않은
Common draft PR(백업 엔진 v2, Python 1.9.0 후보)의 head다. 그 PR이 릴리스되면 릴리스 커밋으로 다시
고정한다. 그때까지 `vendored-copies-check`의 "common_commit이 main 조상" 검사는 실패한다.

`services/_common/`과 따로 둔 이유: 그 표는 dagster-host wheel 증명(`common-source.json`)과 대조되는데
엔진 두 파일은 그 wheel에 없다. 같은 표에 넣으면 wheel을 올리는 PR과 서로 엮인다. 릴리스 고정 때
`_common/`으로 합칠 수 있다.

두 파일은 표준 라이브러리와 같은 디렉터리의 상대 import(`from .db_backup import`)만 쓴다. 갱신할 때는
해당 커밋의 `git cat-file blob` 결과를 그대로 쓰고 원본의 SHA-256을 대조한다(고치지 않는다).
"""

from hashlib import sha256
from pathlib import Path

_SHA256 = {
    "db_backup.py": "e9fecfc86c62b8c5eace746b4d2cdc3b4c090132b4fddb6cb4e339125341b036",
    "db_restore_swap.py": "f2cd27c39eeec68614c8d28b9fb7886f5626e5964d4e883c0a626d5c8661e9e3",
}

for _name, _expected in _SHA256.items():
    _source = Path(__file__).with_name(_name)
    if (
        _source.parent.is_symlink()
        or _source.is_symlink()
        or not _source.is_file()
        or sha256(_source.read_bytes()).hexdigest() != _expected
    ):
        raise ImportError(f"Common 승인본과 다른 파일입니다: {_name}")
