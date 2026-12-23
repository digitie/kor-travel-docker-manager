# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Youn-sok Choi (digitie)
"""Common 백업 엔진(manifest v2·directory 형식) 사본. 아래 고정값과 파일이 맞는지는 import 시점과
test_backup_engine이, 고정값이 Common 원본과 같은지는 저장소 루트 `kor-travel-common.backup.vendored.json`과
Common의 `tools/check_vendored_copies.py`가 검증한다.

원본은 kor-travel-common@921bb02bf8ca8affde867f4aa4f0e4ead1f6c512(py-v1.12.0)이다.
백업 사본도 test_common_copy_pins_match_the_vendored_wheel_proof에서 같은 wheel과 대조한다.

두 파일은 표준 라이브러리와 같은 디렉터리의 상대 import(`from .db_backup import`)만 쓴다. 갱신할 때는
해당 커밋의 `git cat-file blob` 결과를 그대로 쓰고 원본의 SHA-256을 대조한다(고치지 않는다).
"""

from hashlib import sha256
from pathlib import Path

_SHA256 = {
    "db_backup.py": "9eea9c47647650d5ce3efc80a0dcd70fc1c65ff0191b42117191c263c8b152a7",
    "db_restore_swap.py": "f52d4b7693900c1a4806be0aa5e5f69457164338eb2aba6811a4528ecf5dd631",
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
