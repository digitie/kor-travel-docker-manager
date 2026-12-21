"""운영 접속 없이 Transport 전용 설정과 다른 역할의 불변성을 검사한다."""

import os

import pytest

from kor_travel_docker_manager.services import transport_runtime as tr
from kor_travel_docker_manager.services.service_release import ServiceReleaseError

PW = "ab" * 32


def row(name, project="example", **env):
    return dict(
        Config=dict(
            Env=[k + "=" + v for k, v in env.items()],
            Labels={
                "com.docker.compose.project": project,
                "com.docker.compose.service": name,
            },
        )
    )


@pytest.fixture
def root(tmp_path, monkeypatch):
    monkeypatch.setattr(tr.release, "_OWNER_UID", os.getuid())
    monkeypatch.setattr(tr.release, "_trusted_ancestors", tr.release._directory)
    return tmp_path


def test_credential(root):
    vk = row("transport-valkey", "kor-travel-transport-valkey", VALKEYCLI_AUTH=PW)
    vk.update(
        Name="/kor-travel-transport-valkey",
        HostConfig=dict(NetworkMode="host"),
        State=dict(Running=True, Health=dict(Status="healthy")),
    )
    path = root / "fixture"
    path.write_text(tr.PASSWORD + "=" + PW + "\n")
    path.chmod(0o600)
    assert tr._credential(path, [vk]) == PW
    for bad in ([], [vk, vk], [dict(vk, State=dict(Running=False))]):
        with pytest.raises(ServiceReleaseError):
            tr._credential(path, bad)
    path.chmod(0o640)
    with pytest.raises(ServiceReleaseError):
        tr._credential(path, [vk])
    path.chmod(0o600)
    path.write_text(path.read_text() * 2)
    with pytest.raises(ServiceReleaseError):
        tr._credential(path, [vk])


@pytest.mark.parametrize("active", [False, True])
def test_recreate_only_api(monkeypatch, active):
    manifest = dict(groups=dict(core=dict(project="example")))
    change = {tr.URL: tr.LOCAL, tr.PASSWORD: PW} if active else {}
    live = row(tr.API, **change)
    services = {
        k: dict(environment={}) for k in (tr.API, "dagster-code-server", "frontend", "migrate")
    }
    monkeypatch.setattr(tr.candidate, "_inventory", lambda _: [live])
    tr.preserve_current(None, manifest, "core", dict(services=services))
    assert services[tr.API]["environment"] == change
    assert all(not v["environment"] for k, v in services.items() if k != tr.API)
    services["frontend"]["environment"][tr.PASSWORD] = PW
    with pytest.raises(ServiceReleaseError) as fail:
        tr.preserve_current(None, manifest, "core", dict(services=services))
    assert PW not in str(fail.value)


def test_gateway_recreate_and_tamper(root, monkeypatch):
    files = {tr.ALLOW: b"allow", tr.TEMPLATE: b"template"}
    tr._store(root, files)
    paths = tr._material(root, files)
    live = row(tr.GATEWAY, SETTING="x$y")
    live["Mounts"] = [
        dict(Type="bind", Source=str(v), Destination=k, RW=False) for k, v in paths.items()
    ]
    monkeypatch.setattr(tr.candidate, "_inventory", lambda _: [live])
    manifest = dict(
        groups=dict(admin=dict(project="example")), release_directory=str(root / "current-id")
    )
    spec = dict(volumes=[dict(type="bind", target=k, read_only=True) for k in paths])
    resolved = dict(services={tr.GATEWAY: spec})
    tr.preserve_current(None, manifest, "admin", resolved)
    assert spec["environment"] == {"SETTING": "x$$y"}
    assert all(
        v["source"] == str(paths[v["target"]]) and not v["bind"]["create_host_path"]
        for v in spec["volumes"]
    )
    paths[tr.TEMPLATE].chmod(0o600)
    paths[tr.TEMPLATE].write_bytes(b"broken")
    with pytest.raises(ServiceReleaseError):
        tr._store(root, files)
    with pytest.raises(ServiceReleaseError):
        tr.preserve_current(None, manifest, "admin", resolved)
