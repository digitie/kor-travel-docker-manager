"""관리자 기준 역할(`viewer` ⊂ `operator` ⊂ `admin`)과 라우트 가드.

kor-travel-common ADR-024·`docs/standards/admin-console.md` AC-10~15의 기준 역할을 따른다.
Manager backend는 common Python 패키지에 의존하지 않으므로(`pyproject.toml`) 같은 이름·위계를
여기 둔다 — 결박 사유와 대응 정본은 `docs/bindings.md` U-5에 있다.

- `viewer`(조회자): 상태·로그·백업 목록·고정 버전 조회
- `operator`(운영자): 컨테이너 시작·중지·재시작, target ensure, 백업 실행, 고정 버전 회전 요청·취소
- `admin`(관리자): 컨테이너 설정 변경·초기화(파괴적), 공개 API 키·비밀번호·로그인 기록

Manager는 브라우저가 backend를 직접 부르고 backend가 세션 쿠키를 직접 검증한다. 중간에
프록시(BFF)가 없으므로 역할을 헤더로 넘기지 않고, 세션을 검증한 backend가 매 요청
`KTDM_ADMIN_SESSION_ROLES`를 읽어 세션 역할을 정한다(관리자 계정이 하나라 계정별 역할이 없다).

- 변수가 없으면 기존 단일 관리자와 같게 `admin`이다(소유자 잠금 방지, AC-13).
- 빈 값·모르는 역할·형식 오류는 역할 없음이고 모든 가드가 403이다(fail-closed, AC-15).
  운영·개발 구분 없이 같다 — 조용히 `admin`으로 올리지 않는다.
"""

from __future__ import annotations

import os
import re
from collections.abc import Callable
from typing import Annotated, Literal

from fastapi import Depends, HTTPException, status

from kor_travel_docker_manager.services.auth_service import (
    AdminSessionContext,
    require_admin_session,
)

AdminRole = Literal["viewer", "operator", "admin"]
VIEWER: AdminRole = "viewer"
OPERATOR: AdminRole = "operator"
ADMIN: AdminRole = "admin"
#: 낮은 권한부터. 뒤의 역할은 앞의 역할을 모두 포함한다.
BASELINE_ROLES: tuple[AdminRole, ...] = (VIEWER, OPERATOR, ADMIN)
#: kortravelcommon `roles_env_name("KTDM_")`와 같은 이름.
ROLES_ENV = "KTDM_ADMIN_SESSION_ROLES"

_ROLE = re.compile(r"[a-z][a-z0-9_]{0,63}")


def session_roles() -> tuple[AdminRole, ...]:
    """현재 세션의 실효 역할(낮은 순, 위계 포함). 판정할 수 없으면 빈 튜플이다."""
    raw = os.environ.get(ROLES_ENV)
    if raw is None:
        return BASELINE_ROLES
    parts = [part.strip() for part in raw.split(",") if part.strip()]
    # 대소문자 접기로 다른 역할이 되지 않게 ASCII 형식부터 본다(common `_role_name`과 같다).
    if not parts or not all(part.isascii() and _ROLE.fullmatch(part.lower()) for part in parts):
        return ()
    names = {part.lower() for part in parts}
    if not names <= set(BASELINE_ROLES):
        return ()
    top = max(BASELINE_ROLES.index(name) for name in names)
    return BASELINE_ROLES[: top + 1]


def has_role(required: AdminRole) -> bool:
    return required in session_roles()


def require_role(required: AdminRole) -> Callable[[AdminSessionContext], AdminSessionContext]:
    """세션(401)을 먼저 확인하고 `required` 이상의 역할을 요구한다(403)."""

    def dependency(
        session: Annotated[AdminSessionContext, Depends(require_admin_session)],
    ) -> AdminSessionContext:
        if not has_role(required):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={
                    "code": "ROLE_FORBIDDEN",
                    "message": "이 작업을 할 권한이 없습니다.",
                    "required_role": required,
                },
            )
        return session

    dependency.__name__ = f"require_{required}"
    return dependency


require_viewer = require_role(VIEWER)
require_operator = require_role(OPERATOR)
require_admin_role = require_role(ADMIN)
