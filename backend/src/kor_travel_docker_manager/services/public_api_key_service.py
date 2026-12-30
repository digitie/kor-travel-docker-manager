from contextlib import nullcontext
from uuid import uuid4

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from kor_travel_docker_manager import database
from kor_travel_docker_manager._time import utc_iso, utcnow
from kor_travel_docker_manager.models import Base, PublicApiKey

from ._common.public_api_keys import (
    generate_public_api_key,
    hash_public_api_key,
)

#: 키를 전하는 헤더(Common openapi N2·M8.1). 주소에 실은 키는 접근 기록에 남으므로 받지 않는다.
PUBLIC_API_KEY_HEADER = "X-KTDM-Api-Key"

_db_initialized = False
_db_engine_id: int | None = None


def create_public_api_key(
    *, label: str | None, created_by: str | None, transaction: Session | None = None
) -> dict[str, object]:
    _ensure_db()
    api_key = generate_public_api_key()
    now = utcnow()
    item = PublicApiKey(
        public_api_key_id=str(uuid4()),
        key_hash=hash_public_api_key(api_key),
        key_hint=api_key[-6:],
        label=_normalize_label(label),
        state="active",
        created_at=now,
        created_by=created_by,
    )
    with (
        nullcontext(transaction) if transaction is not None else database.get_db_session()
    ) as session:
        session.add(item)
        session.flush()
        summary = _public_api_key_summary(item)
        if transaction is None:
            session.commit()
    return {"key": api_key, "item": summary}


def list_public_api_keys(*, limit: int = 100) -> list[dict[str, object]]:
    _ensure_db()
    with database.get_db_session() as session:
        rows = session.scalars(
            select(PublicApiKey).order_by(PublicApiKey.created_at.desc()).limit(limit)
        ).all()
        return [_public_api_key_summary(row) for row in rows]


def revoke_public_api_key(
    public_api_key_id: str, *, revoked_by: str | None, transaction: Session | None = None
) -> dict[str, object]:
    _ensure_db()
    now = utcnow()
    with (
        nullcontext(transaction) if transaction is not None else database.get_db_session()
    ) as session:
        row = session.scalars(
            update(PublicApiKey)
            .where(
                PublicApiKey.public_api_key_id == public_api_key_id,
                PublicApiKey.state == "active",
            )
            .values(state="revoked", revoked_at=now, revoked_by=revoked_by)
            .returning(PublicApiKey)
        ).first()
        if row is None:
            raise KeyError(public_api_key_id)
        summary = _public_api_key_summary(row)
        if transaction is None:
            session.commit()
    return summary


def public_api_key_is_valid(api_key: str) -> bool:
    key = api_key.strip()
    if not key or len(key) > 128:
        return False
    # 활성 키는 요청당 DB 조회(key_hash 유니크 인덱스)로 확인한다. 프로세스 로컬 캐시를 두지 않으므로
    # 키 폐기가 모든 워커에 즉시 반영된다(멀티워커 일관성). 키는 고엔트로피라 직접 해시 조회로 충분하다.
    key_hash = hash_public_api_key(key)
    _ensure_db()
    with database.get_db_session() as session:
        active_id = session.scalars(
            select(PublicApiKey.id).where(
                PublicApiKey.key_hash == key_hash,
                PublicApiKey.state == "active",
            )
        ).first()
    if active_id is not None:
        return True
    return False


def _ensure_db() -> None:
    global _db_engine_id, _db_initialized
    engine_id = id(database.engine)
    if _db_initialized and _db_engine_id == engine_id:
        return
    Base.metadata.create_all(bind=database.engine)
    _db_initialized = True
    _db_engine_id = engine_id


def _public_api_key_summary(row: PublicApiKey) -> dict[str, object]:
    return {
        "public_api_key_id": row.public_api_key_id,
        "label": row.label,
        "key_hint": row.key_hint,
        "state": row.state,
        "created_at": utc_iso(row.created_at),
        "created_by": row.created_by,
        "revoked_at": utc_iso(row.revoked_at) if row.revoked_at else None,
        "revoked_by": row.revoked_by,
    }


def _normalize_label(label: str | None) -> str | None:
    if label is None:
        return None
    trimmed = label.strip()
    return trimmed[:80] if trimmed else None
