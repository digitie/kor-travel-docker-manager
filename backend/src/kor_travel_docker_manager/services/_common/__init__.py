# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Youn-sok Choi (digitie)
"""독립 실행용 Common 사본. 아래 고정값과 파일이 맞는지는 import 시점과 test_deploy_runs_copy가,
고정값이 Common 원본과 같은지는 저장소 루트 `kor-travel-common.vendored.json`과 Common의
`tools/check_vendored_copies.py`가, dagster-host wheel 증명(docker/dagster-host/vendor/common-source.json)에도
있는 파일의 해시가 그 증명과 같은지는 test_common_copy_pins_match_the_vendored_wheel_proof가 검증한다.

backend는 kor-travel-common 패키지에 의존하지 않는다(test_application_stack_install). 대신 원본
파일을 그대로 옮겨 두고 SHA-256으로 고정한다. 원본은
kor-travel-common@7a6c193550fc4e905316aeb62b5dfa46ada08380(Python 1.8.0 릴리스 PR #257 브랜치 —
머지 전이다. 머지되면 그 릴리스 커밋으로 다시 고정한다)의
packages/py/kor-travel-common/src/kortravelcommon/ 아래 파일이다. `context.py`·`request_id.py`는
원본의 `ops/` 아래에 있다 — `request_id.py`의 `from .context import`가 그대로 풀리도록 같은
디렉터리에 둔다. 나머지는 같은 이름의 최상위 파일이다. `yaml_strict.py`는 PyYAML을 쓰고(backend가
이미 의존한다) 나머지는 표준 라이브러리만 쓴다. `secret_scrub.py`는 Manager `services/secret_scrub.py`가
Common으로 승격된 것이고, Manager 쪽 파일은 `.env` 읽기·앱 key 조각·파생 토큰만 남긴 얇은 층이다.
dagster-host 이미지는 아직 Common 1.6.0 wheel이다. 그 wheel과 다른 사본은 `_HOST_WHEEL_LAGS`에 둔다
(wheel에 없거나 1.6.0 뒤에 바뀐 파일). dagster-host wheel을 올리면 비운다.
사본의 docstring·주석이 가리키는 `kortravelcommon.stall`·`kortravelcommon.scheduling`·
`kortravelcommon.ops.redaction`은 Manager에 없다 — 해시가 깨지므로 고치지 않는다.
갱신할 때는 해당 커밋의 `git cat-file blob` 결과를 그대로 쓰고 원본의 SHA-256을 대조한다.
"""

from hashlib import sha256
from pathlib import Path

_SHA256 = {
    "auth.py": "ccb33fe448934723aa6840a3068eda9ba2f0f31c0dfb82c07f4ceaf6f58ec932",
    "context.py": "5f361d4bee1a5f71c5020cf1a2f0d5dc1ce943f0f919bac5578e01bc4cf1ed6e",
    "cron_period.py": "e6819bcc8f4e038c1524de6e6b4ec19a9d94ef1f03283d1be7760e523cc7ef0e",
    "dagster_deploy_runs.py": "521768d8c7dfe11bee4a613c3bd1b2308a73c859f85b75f060b61e39448c0649",
    "dagster_tick_watch.py": "762dabaa6c7aad7643f4c2823cda101570762a5d67cdb3e7fec4575bef4be3ee",
    "health.py": "db85b22b98fde572c0a2e24fe909d9b3fd02c6b84048b36db07d08872400bb34",
    "origins.py": "0cc2387c4742b89d9a479a97684eb5b93df0c323f429fe470627aba79b9ce724",
    "public_api_keys.py": "2fc194e82bd46373cbc9055b9279b941df30296d72964724c782c0adf1d9cca9",
    "request_id.py": "36db8d9db34ae0f56485508145b5a3765b1fc47c0fc9582b4158cbbb11479ce2",
    "secret_scrub.py": "581453f599b3405c79f6c25bc86741ce335c58eec0701c92639e5a73cbc8a8f5",
    "secure_state_file.py": "a9715a228ba45ee38aee15d17a39395f3d4500e740b6838a513c644b4e17b3d8",
    "yaml_strict.py": "efa00283c385fd4bea2e434c2e544351ac7fb232e4a1d15364f1a0007f733ff7",
}

#: dagster-host 이미지의 Common 1.6.0 wheel(증명 `common-source.json`)과 다른 사본 — wheel에 없거나
#: (`cron_period`·`dagster_tick_watch`·`secret_scrub`·`secure_state_file`·`yaml_strict`) 1.6.0 뒤에 바뀐
#: 파일(`context.py`: `action_id_var` 추가). dagster-host wheel을 올리면 비운다.
_HOST_WHEEL_LAGS = frozenset(
    {
        "context.py",
        "cron_period.py",
        "dagster_tick_watch.py",
        "secret_scrub.py",
        "secure_state_file.py",
        "yaml_strict.py",
    }
)

for _name, _expected in _SHA256.items():
    _source = Path(__file__).with_name(_name)
    if (
        _source.parent.is_symlink()
        or _source.is_symlink()
        or not _source.is_file()
        or sha256(_source.read_bytes()).hexdigest() != _expected
    ):
        raise ImportError(f"Common 승인본과 다른 파일입니다: {_name}")
