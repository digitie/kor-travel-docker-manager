from fastapi.testclient import TestClient

from kor_travel_docker_manager.main import app
from kor_travel_docker_manager.services.c6c_deployment import _retry_after_header


def test_invalid_login_body_does_not_echo_input() -> None:
    value = "synthetic-input-" * 20
    response = TestClient(app).post("/api/v1/auth/login", json={"username": "x", "password": value})
    assert response.status_code == 422
    assert value not in response.text
    error = response.json()["detail"][0]
    assert set(error) == {"loc", "msg", "type"}
    assert error["loc"] == ["body", "password"]


def test_retry_after_integer_bounds() -> None:
    assert _retry_after_header("001") == 1
    assert _retry_after_header("300") == 300
    for raw in (None, "0", "301", " 1", "+1", "２", "2.0", "2\n", "9" * 5000):
        assert _retry_after_header(raw) is None
