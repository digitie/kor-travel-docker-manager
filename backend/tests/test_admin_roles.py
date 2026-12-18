"""세션 역할 해석(api/roles.py). 라우트 가드는 test_api.py의 역할 시험이 본다."""

import pytest

from kor_travel_docker_manager.api.roles import BASELINE_ROLES, ROLES_ENV, session_roles


def test_unset_env_is_the_single_admin(monkeypatch):
    monkeypatch.delenv(ROLES_ENV, raising=False)
    assert session_roles() == ("viewer", "operator", "admin")


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("viewer", ("viewer",)),
        ("operator", ("viewer", "operator")),
        (" Admin ", BASELINE_ROLES),
        ("viewer,operator", ("viewer", "operator")),
        ("viewer,,admin", BASELINE_ROLES),
    ],
)
def test_roles_expand_by_hierarchy(monkeypatch, raw, expected):
    monkeypatch.setenv(ROLES_ENV, raw)
    assert session_roles() == expected


@pytest.mark.parametrize("raw", ["", ",", "root", "admin,root", "adm in", "Kelvin", "ＡＤＭＩＮ"])
def test_empty_unknown_or_malformed_roles_are_no_roles(monkeypatch, raw):
    monkeypatch.setenv(ROLES_ENV, raw)
    assert session_roles() == ()
