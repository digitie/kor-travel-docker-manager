# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Youn-sok Choi (digitie)
"""독립 실행용 Common 사본. 아래 고정값과 파일이 맞는지는 import 시점과 test_deploy_runs_copy가,
고정값이 Common 원본과 같은지는 저장소 루트 `kor-travel-common.vendored.json`과 Common의
`tools/check_vendored_copies.py`가, dagster-host wheel 증명(docker/dagster-host/vendor/common-source.json)에도
있는 파일의 해시가 그 증명과 같은지는 test_common_copy_pins_match_the_vendored_wheel_proof가 검증한다.

backend는 kor-travel-common 패키지에 의존하지 않는다(test_application_stack_install). 대신 원본
파일을 그대로 옮겨 두고 SHA-256으로 고정한다. 원본은
kor-travel-common@5c0c9b51655e06290fd283132fae2468b701a2de(py 1.16.0)의
packages/py/kor-travel-common/src/kortravelcommon/ 아래 파일이다. `context.py`·`request_id.py`는
원본의 `ops/` 아래에 있다 — `request_id.py`의 `from .context import`가 그대로 풀리도록 같은
디렉터리에 둔다. `client_ip.py`는 원본의 `web/` 아래에 있다. `web/metrics_auth.py`는 원본의 `from ..auth import`가
그대로 풀리도록 여기서도 `web/` 아래에 둔다. 나머지는 같은 이름의 최상위 파일이다. `yaml_strict.py`는 PyYAML을,
`validation.py`는 pydantic-core를, `client_ip.py`는 Starlette을 쓴다(모두 기존 의존성).
나머지는 표준 라이브러리만 쓴다. `secret_scrub.py`는 Manager `services/secret_scrub.py`가
Common으로 승격된 것이고, Manager 쪽 파일은 `.env` 읽기·앱 key 조각·파생 토큰만 남긴 얇은 층이다.
dagster-host wheel은 다른 커밋일 수 있다. 내용이 다른 사본은 그 시험의 목록이 전부여야 한다.
사본의 docstring·주석이 가리키는 `kortravelcommon.stall`·`kortravelcommon.scheduling`·
`kortravelcommon.ops.redaction`은 Manager에 없다 — 해시가 깨지므로 고치지 않는다.
갱신할 때는 해당 커밋의 `git cat-file blob` 결과를 그대로 쓰고 원본의 SHA-256을 대조한다.
"""

from hashlib import sha256
from pathlib import Path

_SHA256 = {
    "auth.py": "ccb33fe448934723aa6840a3068eda9ba2f0f31c0dfb82c07f4ceaf6f58ec932",
    "backoff.py": "490684c8ae7fb4d12ec61a462204f0cd6daa0cbf93e653c0b3349021c69bbced",
    "client_ip.py": "4bf783f6aa1926283d8da2f43b61fd58911db34176f243bf76baf9b014cfc96a",
    "context.py": "d90a0aa7d10880ea9a4072b945171b4faf7493c2947cf07ff35d793ef601d77b",
    "cron_period.py": "7f6b3f745c7b9f1a11f3df312672656571e2e7e8f9efacf5852bbe17f74b71a8",
    "dagster_deploy_runs.py": "521768d8c7dfe11bee4a613c3bd1b2308a73c859f85b75f060b61e39448c0649",
    "dagster_diagnostics.py": "3ca33966a62a6861c05eb49cefa730129b7f8d16271333a043f9b132a83d75bc",
    "dagster_tick_watch.py": "762dabaa6c7aad7643f4c2823cda101570762a5d67cdb3e7fec4575bef4be3ee",
    "health.py": "568fae130ea6b67072ee8503ba14df61449db9b730724b537cdf7b65bf73b8ce",
    "openapi.py": "9961c3b88e3c94739648cb26a1e88256a29c1c825070abd58d53b0d4d5e0ce01",
    "origins.py": "0cc2387c4742b89d9a479a97684eb5b93df0c323f429fe470627aba79b9ce724",
    "public_api_keys.py": "2fc194e82bd46373cbc9055b9279b941df30296d72964724c782c0adf1d9cca9",
    "request_id.py": "5fcfa07526906d1075dcb39bb0f12177cc0f3cf10fb78fdcfccb35d1843f743c",
    "secret_scrub.py": "2be5e9a50034ed53fc61e20c0c6d5949f6c81f3edc3061d9d36d1b8037899327",
    "secure_state_file.py": "a9715a228ba45ee38aee15d17a39395f3d4500e740b6838a513c644b4e17b3d8",
    "validation.py": "bbba481c4c43de85189deaa0c3f19ba64389fb8dc90713f16040212e88f73cc3",
    "web/metrics_auth.py": "65b82014ddd1dd4363061df4fdd3e26ed7e8cff0a60382a508d0d37a0375e0be",
    "yaml_strict.py": "0b41f9ba54a066ca7a5947776340e038dcb3a5f47777cbb4f778e6705b694d70",
}

for _name, _expected in _SHA256.items():
    _source = Path(__file__).parent / _name
    if (
        _source.parent.is_symlink()
        or _source.is_symlink()
        or not _source.is_file()
        or sha256(_source.read_bytes()).hexdigest() != _expected
    ):
        raise ImportError(f"Common 승인본과 다른 파일입니다: {_name}")
