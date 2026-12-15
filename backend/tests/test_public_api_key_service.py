"""공용 발급기 전환 전후의 키로 Manager 저장·조회·폐기 계약을 확인한다."""

import re
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from kor_travel_docker_manager import database
from kor_travel_docker_manager.models import Base, PublicApiKey
from kor_travel_docker_manager.services import public_api_key_service as keys
from kor_travel_docker_manager.services._common import public_api_keys


@pytest.fixture(autouse=True)
def isolated_keys(monkeypatch):
    engine = create_engine("sqlite://")
    monkeypatch.setattr(database, "engine", engine)
    monkeypatch.setattr(database, "SessionLocal", sessionmaker(bind=engine))
    monkeypatch.setattr(keys, "_db_initialized", False)
    monkeypatch.setattr(keys, "_db_engine_id", None)
    Base.metadata.create_all(engine)
    try:
        yield
    finally:
        engine.dispose()


def test_service_uses_the_bundled_common_module():
    # 별도 설치한 Common이나 데몬 호스트의 휠로 대체되지 않아야 한다.
    expected = Path(keys.__file__).parent / "_common" / "public_api_keys.py"
    assert Path(public_api_keys.__file__) == expected
    assert keys.generate_public_api_key is public_api_keys.generate_public_api_key
    assert keys.hash_public_api_key is public_api_keys.hash_public_api_key


def test_existing_fingerprint_is_accepted_until_revoked():
    # 기존 발급기의 자료를 독립적으로 구성한다. 대소문자와 양끝 공백 처리도 보존한다.
    original = "Ab" + uuid4().hex[2:]
    row_id = str(uuid4())
    with database.get_db_session() as session:
        session.add(PublicApiKey(
            public_api_key_id=row_id,
            key_hash=sha256(original.encode()).hexdigest(),
            key_hint=original[-6:],
        ))
        session.commit()

    padded = f" \t{original}\n"
    assert keys.public_api_key_is_valid(padded)
    assert not keys.public_api_key_is_valid(original.lower())
    keys.revoke_public_api_key(row_id, revoked_by="tester")
    assert not keys.public_api_key_is_valid(padded)


def test_issue_returns_plaintext_once_and_only_stores_fingerprint_and_hint():
    issued = keys.create_public_api_key(label=" 확인용 ", created_by="tester")
    value = issued["key"]
    assert re.fullmatch(r"[a-zA-Z0-9]{32}", value)
    with database.get_db_session() as session:
        row = session.scalars(select(PublicApiKey)).one()
        assert row.key_hash == sha256(value.encode()).hexdigest()
        assert row.key_hint == value[-6:]
        assert row.label == "확인용"
    assert keys.list_public_api_keys() == [issued["item"]]
    assert "key" not in issued["item"]
    assert "key_hash" not in issued["item"]
    assert keys.public_api_key_is_valid(value)
