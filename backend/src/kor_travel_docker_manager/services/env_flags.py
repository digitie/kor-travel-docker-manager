"""Manager 앱 정책의 env 토글. 파싱 규칙(`env_flag`)은 Common 사본 `_common/secure_state_file.py`가 정본이다.

`insecure_mode_allowed`는 "개발 전용 완화"라는 앱 정책 이름이라 Common으로 옮기지 않았다
(Common `docs/evidence/ops-followup/py-primitives.md` Manager 행).
"""

from __future__ import annotations

from kor_travel_docker_manager.services._common.secure_state_file import env_flag

__all__ = ["env_flag", "insecure_mode_allowed"]


def insecure_mode_allowed(env_name: str) -> bool:
    """개발 전용 완화 env를 하나의 규칙으로 파싱한다. 규칙 자체는 `env_flag` 참고."""

    return env_flag(env_name)
