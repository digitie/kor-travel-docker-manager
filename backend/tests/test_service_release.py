"""서비스 release의 관측 전용 등록·신뢰 경계·원자 교체 회귀."""

from __future__ import annotations

import copy
import json
import os
import stat
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

from kor_travel_docker_manager.services import service_release as release
from kor_travel_docker_manager.services import service_release_compose as compose

A = "sha256:" + "a" * 64
B = "sha256:" + "b" * 64
C = "sha256:" + "c" * 64
SHA = "d" * 40


class Docker:
    """읽기 API만 제공하므로 변경 API 호출은 테스트를 실패시킨다."""

    def __init__(self):
        self.records = {"api": [self.container(A)]}
        self.metadata = {image: {
            "Id": image, "Created": "2026-10-28T00:00:00.123456789Z",
            "Config": {"Labels": {"org.opencontainers.image.revision": SHA},
                       "Env": ["SECRET=must-not-return"]},
        } for image in (A, B, C)}
        self.calls = []
        self.on_list = None
        self.containers = SimpleNamespace(list=self.list)
        self.images = SimpleNamespace(get=self.get)

    @staticmethod
    def container(image):
        return {"Id": "container-1", "Image": image,
                "Config": {"Healthcheck": {"Test": ["CMD", "probe"]},
                           "Env": ["SECRET=must-not-return"]},
                "State": {"Running": True, "StartedAt": "2026-10-28T00:00:00Z",
                          "Health": {"Status": "healthy"}}}

    def list(self, *, all, filters):
        assert all is True
        self.calls.append(("list", filters))
        if self.on_list:
            self.on_list(self)
        name = filters["label"][1].split("=", 1)[1]
        return [SimpleNamespace(attrs=copy.deepcopy(item)) for item in self.records.get(name, [])]

    def get(self, image):
        self.calls.append(("image", image))
        return SimpleNamespace(attrs=copy.deepcopy(self.metadata[image]))


@pytest.fixture
def setup(tmp_path, monkeypatch):
    monkeypatch.setattr(release, "_OWNER_UID", os.getuid())
    # /tmp 상위의 sticky/world-write는 운영 신뢰 경로가 아니다. 별도 테스트로 검사한다.
    monkeypatch.setattr(release, "_trusted_ancestors", release._directory)
    locked = []

    @contextmanager
    def lock():
        locked.append(True)
        try:
            yield
        finally:
            locked.pop()

    monkeypatch.setattr(release, "manager_mutation_lock", lock)
    root = tmp_path / "releases"
    root.mkdir(mode=0o755)
    profile = {"service": "sample", "groups": {"core": {
        "project": "shared", "working_dir": str(tmp_path),
        "config_files": ["compose.yml"], "env_file": None,
        "runtime_services": ["api"], "oneshot_images": {"migrate": B},
    }}}
    client = Docker()
    original = client.list

    def guarded(**kwargs):
        # adopt의 Docker 관측은 G 획득 뒤에만 가능하다.
        assert locked
        return original(**kwargs)

    client.containers.list = guarded
    return root, profile, client


def adopt(setup, **kwargs):
    root, profile, client = setup
    return release.adopt_release(profile, root=root, client=client, **kwargs)


def read(setup):
    return release.read_current_release("sample", root=setup[0])


def verify(setup):
    root, _, client = setup
    client.containers.list = client.list
    return release.verify_release("sample", root=root, client=client)


def test_adopt_read_verify_and_no_raw_metadata(setup):
    root, profile, client = setup
    result = adopt(setup)
    assert read(setup) == result
    assert result["source_sha"] == SHA
    assert result["previous"] is None
    assert "SECRET" not in json.dumps(result)
    leaf = Path(result["release_directory"])
    assert (root / "current" / "sample").readlink() == leaf
    assert leaf.parent == root
    assert (leaf.stat().st_mode & 0o777) == 0o711
    assert (root / "current").stat().st_mode & 0o777 == 0o755
    for name in ("images.yml", "manifest.json"):
        assert (leaf / name).stat().st_mode & 0o777 == 0o644
    assert "release_directory" not in json.loads((leaf / "manifest.json").read_text())
    overlay = yaml.safe_load((leaf / "images.yml").read_text())
    assert overlay == {"services": {"api": {"image": A}, "migrate": {"image": B}}}
    assert not any("migrate" in str(call[1]) for call in client.calls if call[0] == "list")
    assert verify(setup)["result"] == "healthy"
    assert profile["groups"]["core"]["config_files"] == ["compose.yml"]


@pytest.mark.parametrize(("created", "utc"), [
    ("2026-12-14T16:18:50.189903906+09:00", "2026-12-14T07:18:50.189903906Z"),
    ("2024-03-01T00:15:00.000000010+05:30", "2024-02-29T18:45:00.000000010Z"),
    ("2026-12-31T22:40:00.1200-03:30", "2027-01-01T02:10:00.1200Z"),
    ("2026-01-01T00:00:00+00:45", "2025-12-31T23:15:00Z"),
])
def test_docker_created_offset_matches_repeated_utc_observation(setup, created, utc):
    client = setup[2]
    client.metadata[A]["Created"] = created
    client.metadata[B]["Created"] = utc
    first = adopt(setup)
    assert read(setup) == first
    assert first["images"]["api"]["image_created_at"] == utc
    client.metadata[A]["Created"] = utc
    client.metadata[B]["Created"] = created
    for role, image in (("api", A), ("migrate", B)):
        assert release._metadata(client, image) == first["images"][role]
    assert adopt(setup) == first
    assert verify(setup)["result"] == "healthy"


@pytest.mark.parametrize(("stored", "offset", "second"), [
    ("T07:18:50.189903906+00:00", "T16:18:50.189903906+09:00", "T07:18:50.1899039060-00:00"),
    ("T07:18:50.1200-00:00", "T03:48:50.12-03:30", "T07:18:50.120+00:00"),
    ("T07:18:50Z", "T16:18:50.000000000+09:00", "T07:18:50.00+00:00"),
    ("t07:18:50.123456789+00:00", "T07:18:50.123456789z", "t07:18:50.123456789Z"),
])
def test_docker_created_equivalent_across_both_passes(setup, stored, offset, second):
    client = setup[2]
    day = "2026-12-14"
    times = iter([stored, offset, offset, second])

    def observe(docker):
        docker.metadata[A]["Created"] = day + next(times)

    client.on_list = observe
    first = adopt(setup)
    path = Path(first["release_directory"]) / "manifest.json"
    original = path.read_bytes()
    image = read(setup)["images"]["api"]
    assert image["image_created_at"] == day + stored
    observed = release._metadata(client, A)
    assert not (observed != image)  # candidate 직접 비교
    assert observed != {**image, "id": B}
    assert observed != {**image, "source_sha": None}
    assert observed != {**image, "image_created_at": None}
    assert adopt(setup) == first
    assert list(times) == []
    assert path.read_bytes() == original


@pytest.mark.parametrize(("existing", "changed_pass"), [(False, 2), (True, 1), (True, 2)])
def test_docker_created_one_nanosecond_drift_refused(setup, existing, changed_pass):
    root, _, client = setup
    first = adopt(setup) if existing else None
    times = iter(["2026-10-28T00:00:00.123456789+00:00"] * (changed_pass - 1)
                 + ["2026-10-28T09:00:00.123456788+09:00"])

    def observe(docker):
        docker.metadata[B]["Created"] = next(times)

    client.on_list = observe
    with pytest.raises(release.ServiceReleaseError, match="replace_current" if changed_pass == 1 else "관측 도중"):
        adopt(setup)
    if existing:
        assert read(setup) == first
    else:
        assert not (root / "current" / "sample").exists()


@pytest.mark.parametrize("created", [None, "2026-01-02T03:04:05Z",
                                     "2026-01-02T03:04:05.123456700+00:00"])
def test_docker_created_preserves_existing_utc_and_missing(setup, created):
    setup[2].metadata[A]["Created"] = created
    assert adopt(setup)["images"]["api"]["image_created_at"] == created


@pytest.mark.parametrize("created", [
    123, "", "2026-01-01T00:00:00", "2026-02-29T00:00:00+09:00",
    "2026-01-01T24:00:00Z", "2026-01-01T00:00:00+24:00",
    "2026-01-01T00:00:00-09:60", "2026-01-01T00:00:00+09",
    "2026-01-01T00:00:00+0900", "2026-01-01T00:00:00.Z",
    "2026-01-01T00:00:00.1Z ", "2026-01-01 00:00:00+09:00",
    "0001-01-01T00:00:00+01:00", "9999-12-31T23:59:59-00:30",
])
def test_invalid_docker_created_rejected(setup, created):
    setup[2].metadata[A]["Created"] = created
    with pytest.raises(release.ServiceReleaseError):
        release._metadata(setup[2], A)


def test_manifest_still_rejects_non_utc_image_created_at(setup):
    leaf = Path(adopt(setup)["release_directory"])
    path = leaf / "manifest.json"
    data = json.loads(path.read_text())
    data["images"]["api"]["image_created_at"] = "2026-12-14T16:18:50.189903906+09:00"
    path.write_text(json.dumps(data))
    with pytest.raises(release.ServiceReleaseError, match="UTC"):
        read(setup)


@pytest.mark.parametrize("count", [0, 2])
def test_missing_or_duplicate_runtime_is_rejected(setup, count):
    root, _, client = setup
    client.records["api"] = [client.container(A) for _ in range(count)]
    with pytest.raises(release.ServiceReleaseError, match="정확히 하나"):
        adopt(setup)
    assert not (root / "current" / "sample").exists()


@pytest.mark.parametrize("health", ["starting", "unhealthy", None])
def test_enabled_health_requires_healthy(setup, health):
    setup[2].records["api"][0]["State"]["Health"] = {"Status": health}
    with pytest.raises(release.ServiceReleaseError):
        adopt(setup)


@pytest.mark.parametrize("check", [None, {"Test": ["NONE"]}])
def test_no_healthcheck_or_explicit_none_requires_only_running(setup, check):
    container = setup[2].records["api"][0]
    container["Config"]["Healthcheck"] = check
    container["State"].pop("Health")
    assert adopt(setup)["health"]["result"] == "healthy"


@pytest.mark.parametrize("state", [{"Restarting": True}, {"Status": "restarting"}])
@pytest.mark.parametrize("probed", [True, False])
def test_a_container_waiting_to_restart_is_not_healthy(setup, state, probed):
    adopt(setup)
    container = setup[2].records["api"][0]
    if not probed:
        container["Config"]["Healthcheck"] = None
    # 재시작 간격이 길어지면 RestartCount가 그대로여도 Docker는 Running을 true로 보고한다.
    container["State"].update(state, Running=True)
    report = verify(setup)
    assert (report["result"], report["issues"]) == ("drift", ["api: 컨테이너가 재시작을 되풀이합니다"])


_CHANGED = ["api: 컨테이너가 확인 중 다시 시작되었거나 바뀌었습니다"]


def _restart(container, field):
    if field == "stopped":
        container["State"].update(Running=False, Status="exited")
    else:
        target = container["State"] if field == "StartedAt" else container
        target[field] = 11 if field == "RestartCount" else "changed"


def test_the_second_look_comes_late_enough_to_see_a_quick_crash(restart_watch_seconds):
    assert restart_watch_seconds >= 15


@pytest.mark.parametrize("field", ["RestartCount", "StartedAt", "Id", "stopped"])
def test_without_a_healthcheck_a_restart_between_two_looks_is_not_healthy(setup, restart_watch, field):
    container = setup[2].records["api"][0]
    container["Config"]["Healthcheck"] = None
    container["RestartCount"] = 10
    adopt(setup)
    restart_watch.waits.clear()
    restart_watch.during = lambda: _restart(container, field)
    report = verify(setup)
    assert report["result"] == "drift" and restart_watch.waits == [15.0]
    assert report["issues"] == (["api: 컨테이너가 running/healthy 조건을 만족하지 않습니다"] if field == "stopped" else _CHANGED)


def test_an_old_restart_count_alone_is_healthy_and_a_healthcheck_skips_the_wait(setup, restart_watch):
    container = setup[2].records["api"][0]
    container["RestartCount"] = 10
    adopt(setup)
    restart_watch.waits.clear()
    assert (verify(setup)["result"], restart_watch.waits) == ("healthy", [])
    container["Config"]["Healthcheck"] = None
    assert (verify(setup)["result"], restart_watch.waits) == ("healthy", [15.0])


@pytest.mark.parametrize("probed", [True, False])
@pytest.mark.parametrize("registered", [True, False], ids=["same-image-again", "first"])
def test_adopt_refuses_a_container_that_restarts_between_two_looks(setup, restart_watch, probed, registered):
    container = setup[2].records["api"][0]
    if not probed:
        container["Config"]["Healthcheck"] = None
    container["RestartCount"] = 0
    if registered:
        adopt(setup)
    restart_watch.waits.clear()
    restart_watch.during = lambda: container.update(RestartCount=1)
    with pytest.raises(release.ServiceReleaseError, match="관측 도중"):
        adopt(setup)
    assert restart_watch.waits == [15.0]
    assert (setup[0] / "current" / "sample").exists() is registered


def test_a_watch_keeps_the_first_look_and_waits_only_once(setup, restart_watch):
    """healthy로 보이는 순간마다 다시 봐도, 처음 본 실행이 아니면 정상이 아니다."""
    adopt(setup)
    setup[2].containers.list = setup[2].list
    manifest = {"sample": read(setup)}
    container = setup[2].records["api"][0]
    watch = release.RestartWatch()
    restart_watch.waits.clear()
    assert compose._verify(manifest, setup[2], watch=watch)["sample"]["result"] == "healthy"
    assert compose._verify(manifest, setup[2], watch=watch)["sample"]["result"] == "healthy"
    assert restart_watch.waits == [15.0] and not watch.changed
    container["RestartCount"] = 1
    for _ in range(2):
        assert compose._verify(manifest, setup[2], watch=watch)["sample"]["issues"] == _CHANGED
    assert restart_watch.waits == [15.0] and watch.changed == _CHANGED


def test_stopped_container_and_missing_oneshot_image_rejected(setup):
    client = setup[2]
    client.records["api"][0]["State"]["Running"] = False
    with pytest.raises(release.ServiceReleaseError):
        adopt(setup)
    client.records["api"][0]["State"]["Running"] = True
    del client.metadata[B]
    with pytest.raises(release.ServiceReleaseError, match="one-shot"):
        adopt(setup)


@pytest.mark.parametrize("revision", ["e" * 40, None, "tag-is-not-source-sha"])
def test_mixed_or_unknown_source_is_not_guessed(setup, revision):
    setup[2].metadata[B]["Config"]["Labels"]["org.opencontainers.image.revision"] = revision
    result = adopt(setup)
    assert result["source_sha"] is None
    assert result["images"]["api"]["source_sha"] == SHA


def test_verify_reports_expected_actual_image_drift(setup):
    adopt(setup)
    setup[2].records["api"][0]["Image"] = C
    report = verify(setup)
    assert report["result"] == "drift"
    assert report["images"]["api"] == {"expected": A, "actual": C}


def test_idempotent_and_explicit_replace_preserve_previous(setup):
    first = adopt(setup)
    assert adopt(setup) == first
    assert len(list(setup[0].glob("sample-adopt-*"))) == 1
    setup[2].records["api"][0]["Image"] = C
    with pytest.raises(release.ServiceReleaseError, match="replace_current"):
        adopt(setup)
    assert read(setup) == first
    second = adopt(setup, replace_current=True)
    assert second["previous"] == first["release_directory"]
    assert second["images"]["api"]["id"] == C
    assert adopt(setup) == second


@pytest.mark.parametrize("change", ["missing", "new", "coordinates", "role"])
def test_replace_cannot_silently_change_layout(setup, change):
    first = adopt(setup)
    group = setup[1]["groups"]["core"]
    if change == "missing":
        group["oneshot_images"] = {}
    elif change == "new":
        group["runtime_services"].append("new-api")
    elif change == "coordinates":
        group["project"] = "other"
    else:
        group["runtime_services"] = []
        group["oneshot_images"]["api"] = A
    setup[2].calls.clear()
    with pytest.raises(release.ServiceReleaseError, match="좌표 또는 서비스 역할"):
        adopt(setup, replace_current=True)
    assert setup[2].calls == []
    assert read(setup) == first


def test_same_project_distinct_group_coordinates_and_cross_profile_shared_project(setup):
    root, profile, client = setup
    profile["groups"]["admin"] = {
        **profile["groups"]["core"], "config_files": ["admin.yml"],
        "runtime_services": ["admin"], "oneshot_images": {},
    }
    client.records["admin"] = [client.container(C)]
    result = adopt(setup)
    assert set(result["images"]) == {"api", "admin", "migrate"}
    profile["service"] = "another"
    assert release.adopt_release(profile, root=root, client=client)["service"] == "another"


def test_duplicate_service_between_groups_rejected_before_docker(setup):
    setup[1]["groups"]["other"] = copy.deepcopy(setup[1]["groups"]["core"])
    with pytest.raises(release.ServiceReleaseError, match="중복"):
        adopt(setup)
    assert setup[2].calls == []


@pytest.mark.parametrize("overlay", [
    "services: {}\n",
    "services:\n  api:\n    image: " + A + "\n",
    "services:\n  api:\n    image: " + A + "\n    command: evil\n  migrate:\n    image: " + B + "\n",
    "services:\n  api:\n    image: " + A + "\n    image: " + A + "\n  migrate:\n    image: " + B + "\n",
])
def test_incomplete_extra_or_duplicate_overlay_rejected(setup, overlay):
    leaf = Path(adopt(setup)["release_directory"])
    (leaf / "images.yml").write_text(overlay)
    with pytest.raises(release.ServiceReleaseError):
        read(setup)


@pytest.mark.parametrize("target", ["relative", "outside", "indirect"])
def test_pointer_must_point_to_absolute_direct_safe_leaf(setup, tmp_path, target):
    first = adopt(setup)
    pointer = setup[0] / "current" / "sample"
    pointer.unlink()
    if target == "relative":
        destination = Path(first["release_directory"]).name
    elif target == "outside":
        destination = str(tmp_path)
    else:
        indirect = setup[0] / "indirect"
        indirect.symlink_to(first["release_directory"])
        destination = str(indirect)
    pointer.symlink_to(destination)
    with pytest.raises(release.ServiceReleaseError):
        read(setup)


@pytest.mark.parametrize("damage", ["missing", "symlink", "hardlink", "writable", "unknown-schema", "oversize"])
def test_unsafe_or_incomplete_release_files_rejected(setup, tmp_path, damage):
    leaf = Path(adopt(setup)["release_directory"])
    file = leaf / "manifest.json"
    if damage in {"missing", "symlink", "hardlink"}:
        backup = tmp_path / "backup.json"
        backup.write_bytes(file.read_bytes())
        file.unlink()
        if damage == "symlink":
            file.symlink_to(backup)
        elif damage == "hardlink":
            os.link(backup, file)
    elif damage == "writable":
        file.chmod(0o666)
    elif damage == "oversize":
        file.write_text("x" * (release._MAX_BYTES + 1))
    else:
        value = json.loads(file.read_text())
        value["schema"] = "unknown"
        file.write_text(json.dumps(value))
    with pytest.raises(release.ServiceReleaseError):
        read(setup)


@pytest.mark.parametrize("failure", ["manifest-write", "pointer-replace"])
def test_atomic_failure_keeps_previous_current(setup, monkeypatch, failure):
    first = adopt(setup)
    setup[2].records["api"][0]["Image"] = C

    def fail(*args, **kwargs):
        raise OSError("injected")

    if failure == "manifest-write":
        monkeypatch.setattr(release, "atomic_write_json", fail)
    else:
        original = release.os.replace

        def replace(source, target):
            if Path(target).name == "sample":
                raise OSError("injected")
            return original(source, target)

        monkeypatch.setattr(release.os, "replace", replace)
    with pytest.raises(release.ServiceReleaseError):
        adopt(setup, replace_current=True)
    assert read(setup) == first
    assert not list((setup[0] / "current").glob(".*.tmp"))


def test_lock_contention_prevents_all_docker_and_state_writes(setup, monkeypatch):
    @contextmanager
    def busy():
        raise RuntimeError("G busy")
        yield

    monkeypatch.setattr(release, "manager_mutation_lock", busy)
    with pytest.raises(RuntimeError, match="G busy"):
        adopt(setup)
    assert setup[2].calls == []
    assert list(setup[0].iterdir()) == []


@pytest.mark.parametrize("field", ["Id", "Image", "StartedAt", "Health"])
def test_runtime_changes_between_snapshots_preserve_pointer(setup, field):
    first = adopt(setup)
    client = setup[2]
    client.records["api"][0]["Image"] = C
    observations = 0

    def change(docker):
        nonlocal observations
        observations += 1
        if observations != 2:
            return
        container = docker.records["api"][0]
        if field == "Id":
            container[field] = "replacement-container"
        elif field == "Image":
            container[field] = A
        elif field == "StartedAt":
            container["State"][field] = "2026-10-28T01:00:00Z"
        else:
            container["State"]["Health"]["Status"] = "starting"

    client.on_list = change
    with pytest.raises(release.ServiceReleaseError, match="관측 도중"):
        adopt(setup, replace_current=True)
    assert read(setup) == first


@pytest.mark.parametrize("directory", ["root", "current", "leaf"])
def test_group_writable_state_directory_rejected(setup, directory):
    first = adopt(setup)
    target = {"root": setup[0], "current": setup[0] / "current",
              "leaf": Path(first["release_directory"])}[directory]
    target.chmod(0o775)
    with pytest.raises(release.ServiceReleaseError, match="권한"):
        read(setup)


def test_wrong_owner_and_symlink_in_root_path_rejected(setup, monkeypatch):
    first = adopt(setup)
    monkeypatch.setattr(release, "_OWNER_UID", os.getuid() + 1)
    with pytest.raises(release.ServiceReleaseError):
        read(setup)
    monkeypatch.setattr(release, "_OWNER_UID", os.getuid())
    alias = setup[0].parent / "alias"
    alias.symlink_to(setup[0], target_is_directory=True)
    with pytest.raises(release.ServiceReleaseError):
        release.read_current_release("sample", root=alias)
    assert read(setup) == first


def test_reader_fixes_pointer_target_once_during_concurrent_pointer_replace(setup, monkeypatch):
    first = adopt(setup)
    setup[2].records["api"][0]["Image"] = C
    second = adopt(setup, replace_current=True)
    pointer = setup[0] / "current" / "sample"
    pointer.unlink()
    pointer.symlink_to(first["release_directory"])
    original = release.os.readlink
    reads = 0

    def changing(path, *args, **kwargs):
        nonlocal reads
        result = original(path, *args, **kwargs)
        if Path(path) == pointer:
            reads += 1
            pointer.unlink()
            pointer.symlink_to(second["release_directory"])
        return result

    monkeypatch.setattr(release.os, "readlink", changing)
    assert read(setup) == first
    assert reads == 1
    monkeypatch.setattr(release.os, "readlink", original)
    assert read(setup) == second


def test_verify_reports_health_failure_without_hiding_observed_image(setup):
    adopt(setup)
    setup[2].records["api"][0]["State"]["Health"]["Status"] = "unhealthy"
    report = verify(setup)
    assert report["result"] == "drift"
    assert report["images"]["api"] == {"expected": A, "actual": A}


def test_explicit_replace_can_reregister_oneshot_image_only(setup):
    first = adopt(setup)
    setup[1]["groups"]["core"]["oneshot_images"]["migrate"] = C
    with pytest.raises(release.ServiceReleaseError, match="replace_current"):
        adopt(setup)
    second = adopt(setup, replace_current=True)
    assert second["images"]["migrate"]["id"] == C
    assert second["previous"] == first["release_directory"]


@pytest.mark.parametrize("damage", ["owner", "writable", "symlink"])
def test_every_root_ancestor_requires_root_owned_nonwritable_real_directory(monkeypatch, damage):
    root = Path("/srv/releases/public")
    visited = []
    unsafe = Path("/srv")

    def metadata(path):
        visited.append(path)
        mode = stat.S_IFDIR | 0o755
        owner = 0
        if path == unsafe:
            if damage == "owner":
                owner = 1000
            elif damage == "writable":
                mode |= 0o020
            else:
                mode = stat.S_IFLNK | 0o777
        return SimpleNamespace(st_mode=mode, st_uid=owner)

    monkeypatch.setattr(Path, "lstat", metadata)
    monkeypatch.setattr(Path, "resolve", lambda path: path)
    with pytest.raises(release.ServiceReleaseError):
        release._root(root)
    assert unsafe in visited


def test_compose_lexical_coordinates_preserve_symlink_project_root(setup, tmp_path):
    actual = tmp_path / "nvme"
    actual.mkdir()
    lexical = tmp_path / "apps"
    lexical.symlink_to(actual, target_is_directory=True)
    setup[1]["groups"]["core"]["working_dir"] = str(lexical)
    setup[1]["groups"]["core"]["env_file"] = ".env"
    result = adopt(setup)
    group = result["groups"]["core"]
    assert group["working_dir"] == str(lexical)
    assert group["config_files"] == [str(lexical / "compose.yml")]
    assert group["env_file"] == str(lexical / ".env")
    assert read(setup) == result


def test_docker_failure_reports_type_without_sensitive_exception_text(setup):
    def failing(**kwargs):
        raise ConnectionError("SECRET=docker-connection-details")

    setup[2].containers.list = failing
    with pytest.raises(release.ServiceReleaseError) as caught:
        adopt(setup)
    assert "runtime 조회 실패 (ConnectionError)" in str(caught.value)
    assert "SECRET" not in str(caught.value)


@pytest.mark.parametrize("filename", ["manifest.json", "images.yml"])
def test_fifo_state_file_is_rejected_without_waiting_for_writer(setup, filename):
    first = adopt(setup)
    pointer = setup[0] / "current" / "sample"
    original_target = pointer.readlink()
    file = Path(first["release_directory"]) / filename
    file.unlink()
    os.mkfifo(file, mode=0o644)
    script = """
import os
import sys
from pathlib import Path
from kor_travel_docker_manager.services import service_release as release

release._OWNER_UID = os.getuid()
release._trusted_ancestors = release._directory
try:
    release.read_current_release("sample", root=Path(sys.argv[1]))
except release.ServiceReleaseError:
    raise SystemExit(0)
raise SystemExit("FIFO was accepted")
"""
    # 수정 전 코드는 writer가 없는 FIFO open에서 멈춘다. 자식만 종료할 수 있게 격리한다.
    completed = subprocess.run(
        [sys.executable, "-c", script, str(setup[0])],
        capture_output=True, text=True, timeout=3, check=False,
    )
    assert completed.returncode == 0, completed.stderr
    assert pointer.readlink() == original_target


def test_pinned_manifest_verification_does_not_reread_pointer(setup, monkeypatch):
    manifest = adopt(setup)
    client = setup[2]
    client.containers.list = client.list
    def unexpected(*args, **kwargs):
        raise AssertionError("pinned wrapper must not reread current")
    monkeypatch.setattr(release, "read_current_release", unexpected)
    assert release.verify_release_manifest(manifest, client=client)["result"] == "healthy"
    client.records["api"][0]["Image"] = C
    drift = release.verify_release_manifest(manifest, client=client)
    assert drift["result"] == "drift"
    assert drift["images"]["api"] == {"expected": A, "actual": C}
