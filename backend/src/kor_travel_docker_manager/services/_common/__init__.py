# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Youn-sok Choi (digitie)
"""독립 실행용 Common 사본. 아래 고정값과 파일이 맞는지는 import 시점과 test_deploy_runs_copy가,
고정값이 Common 원본과 같은지는 저장소 루트 `kor-travel-common.vendored.json`과 Common의
`tools/check_vendored_copies.py`가, dagster-host wheel 증명(docker/dagster-host/vendor/common-source.json)에도
있는 파일의 해시가 그 증명과 같은지는 test_common_copy_pins_match_the_vendored_wheel_proof가 검증한다.

backend는 kor-travel-common 패키지에 의존하지 않는다(test_application_stack_install). 대신 원본
파일을 그대로 옮겨 두고 SHA-256으로 고정한다. 원본은
kor-travel-common@dae61aeb842829ba0107a42c097574122fa2cfeb(py-v1.10.0)의
packages/py/kor-travel-common/src/kortravelcommon/ 아래 파일이다. `context.py`·`request_id.py`는
원본의 `ops/` 아래에 있다 — `request_id.py`의 `from .context import`가 그대로 풀리도록 같은
디렉터리에 둔다. 나머지는 같은 이름의 최상위 파일이다. `yaml_strict.py`는 PyYAML을, `validation.py`는 pydantic-core를 쓴다(둘 다 기존 의존성).
나머지는 표준 라이브러리만 쓴다. `secret_scrub.py`는 Manager `services/secret_scrub.py`가
Common으로 승격된 것이고, Manager 쪽 파일은 `.env` 읽기·앱 key 조각·파생 토큰만 남긴 얇은 층이다.
dagster-host wheel도 같은 커밋에서 만들어 두 사본 목록의 해시를 모두 대조한다.
사본의 docstring·주석이 가리키는 `kortravelcommon.stall`·`kortravelcommon.scheduling`·
`kortravelcommon.ops.redaction`은 Manager에 없다 — 해시가 깨지므로 고치지 않는다.
갱신할 때는 해당 커밋의 `git cat-file blob` 결과를 그대로 쓰고 원본의 SHA-256을 대조한다.
"""

from hashlib import sha256
from pathlib import Path

_SHA256 = {
    "auth.py": "ccb33fe448934723aa6840a3068eda9ba2f0f31c0dfb82c07f4ceaf6f58ec932",
    "backoff.py": "490684c8ae7fb4d12ec61a462204f0cd6daa0cbf93e653c0b3349021c69bbced",
    "context.py": "5f361d4bee1a5f71c5020cf1a2f0d5dc1ce943f0f919bac5578e01bc4cf1ed6e",
    "cron_period.py": "e6819bcc8f4e038c1524de6e6b4ec19a9d94ef1f03283d1be7760e523cc7ef0e",
    "dagster_deploy_runs.py": "521768d8c7dfe11bee4a613c3bd1b2308a73c859f85b75f060b61e39448c0649",
    "dagster_diagnostics.py": "3e753768bb6e3c69a02d7f4ad4ee74de0e039b0a3aa5c8a11987aa18df1dde1f",
    "dagster_tick_watch.py": "762dabaa6c7aad7643f4c2823cda101570762a5d67cdb3e7fec4575bef4be3ee",
    "health.py": "db85b22b98fde572c0a2e24fe909d9b3fd02c6b84048b36db07d08872400bb34",
    "openapi.py": "9961c3b88e3c94739648cb26a1e88256a29c1c825070abd58d53b0d4d5e0ce01",
    "origins.py": "0cc2387c4742b89d9a479a97684eb5b93df0c323f429fe470627aba79b9ce724",
    "public_api_keys.py": "2fc194e82bd46373cbc9055b9279b941df30296d72964724c782c0adf1d9cca9",
    "request_id.py": "36db8d9db34ae0f56485508145b5a3765b1fc47c0fc9582b4158cbbb11479ce2",
    "secret_scrub.py": "eef5a840d6c2af18aece9dfdda0d2a28d732294aa75006355116e21a4072e645",
    "secure_state_file.py": "a9715a228ba45ee38aee15d17a39395f3d4500e740b6838a513c644b4e17b3d8",
    "validation.py": "bbba481c4c43de85189deaa0c3f19ba64389fb8dc90713f16040212e88f73cc3",
    "yaml_strict.py": "efa00283c385fd4bea2e434c2e544351ac7fb232e4a1d15364f1a0007f733ff7",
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
