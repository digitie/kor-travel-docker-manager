# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Youn-sok Choi (digitie)
"""독립 실행용 Common 사본. 아래 고정값과 파일이 맞는지는 import 시점과 test_deploy_runs_copy가,
고정값이 dagster-host wheel 증명(docker/dagster-host/vendor/common-source.json)의 원본 해시와 같은지는
test_common_copy_pins_match_the_vendored_wheel_proof가 검증한다.

backend는 kor-travel-common 패키지에 의존하지 않는다(test_application_stack_install). 대신 원본
파일을 그대로 옮겨 두고 SHA-256으로 고정한다. 원본은
kor-travel-common@04c7ea365623bf6ef3ea04fb925e89f028d862f2(Python 1.6.0, 패키지 트리 de627eeb)의
packages/py/kor-travel-common/src/kortravelcommon/ 아래 파일이다. `context.py`·`request_id.py`는
원본의 `ops/` 아래에 있다 — `request_id.py`의 `from .context import`가 그대로 풀리도록 같은
디렉터리에 둔다. 나머지는 같은 이름의 최상위 파일이다. 모두 표준 라이브러리만 쓴다.
갱신할 때는 해당 커밋의 git show 결과를 그대로 쓰고 원본의 SHA-256을 대조한다.
"""

from hashlib import sha256
from pathlib import Path

_SHA256 = {
    "auth.py": "ccb33fe448934723aa6840a3068eda9ba2f0f31c0dfb82c07f4ceaf6f58ec932",
    "context.py": "264e8b4fa01cbdcfe5dafb8b1d273928e8856edb52795fe3ccd54b0b97771287",
    "dagster_deploy_runs.py": "521768d8c7dfe11bee4a613c3bd1b2308a73c859f85b75f060b61e39448c0649",
    "health.py": "db85b22b98fde572c0a2e24fe909d9b3fd02c6b84048b36db07d08872400bb34",
    "origins.py": "0cc2387c4742b89d9a479a97684eb5b93df0c323f429fe470627aba79b9ce724",
    "public_api_keys.py": "2fc194e82bd46373cbc9055b9279b941df30296d72964724c782c0adf1d9cca9",
    "request_id.py": "36db8d9db34ae0f56485508145b5a3765b1fc47c0fc9582b4158cbbb11479ce2",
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
