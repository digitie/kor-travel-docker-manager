# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Youn-sok Choi (digitie)
"""공개 API 키 발급과 저장용 지문. 권한, 저장, 폐기와 캐시는 앱이 담당한다."""

import secrets
import string
from hashlib import sha256

_ALPHABET = string.ascii_letters + string.digits


def generate_public_api_key() -> str:
    """기존 네 서비스와 같은 영문 대소문자·숫자 32자 키를 발급한다."""
    return "".join(secrets.choice(_ALPHABET) for _ in range(32))


def hash_public_api_key(api_key: str) -> str:
    """난수 API 키의 기존 조회 지문을 계산한다. 사용자 비밀번호에는 사용하지 않는다."""
    normalized = api_key.strip().encode("utf-8")
    return sha256(normalized).hexdigest()
