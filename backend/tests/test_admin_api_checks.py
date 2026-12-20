from fastapi import FastAPI
from fastapi.testclient import TestClient

from kor_travel_docker_manager.api import admin
from kor_travel_docker_manager.services.auth_service import require_admin_session


def test_docker_check_is_admin_only_fixed_and_redacted(monkeypatch):
    app = FastAPI()
    app.include_router(admin.router)
    app.dependency_overrides[require_admin_session] = lambda: object()
    client = TestClient(app)
    path = "/admin/api-checks/"
    calls = []

    def ping():
        calls.append(True)
        return True

    monkeypatch.setattr(admin, "_docker_ping", ping)
    for role in ("viewer", "operator", ""):
        monkeypatch.setenv("KTDM_ADMIN_SESSION_ROLES", role)
        assert client.post(path + "docker").status_code == 403
    monkeypatch.setenv("KTDM_ADMIN_SESSION_ROLES", "admin")
    assert client.post(path + "unknown").status_code == 404
    assert not calls
    data = client.post(path + "docker").json()
    assert data == {"id": "docker", "status": "ok", "elapsed_ms": data["elapsed_ms"]}
    assert data["elapsed_ms"] >= 0 and calls == [True]

    def fail():
        raise RuntimeError("internal detail")

    monkeypatch.setattr(admin, "_docker_ping", fail)
    response = client.post(path + "docker")
    assert response.json()["status"] == "failed"
    assert "internal detail" not in response.text
