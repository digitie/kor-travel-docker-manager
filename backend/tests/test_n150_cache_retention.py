"""N150 캐시 정리의 조회·재검증 경계. Docker와 운영 호스트에 접근하지 않는다."""

import importlib.util
import io
import json
import os
import stat
import sys
import time
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, call

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts/n150_cache_retention.py"
SPEC = importlib.util.spec_from_file_location("n150_cache_retention", SCRIPT)
assert SPEC and SPEC.loader
cache = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(cache)

KEY = "a1" * 12 + "b"
NPM = "pinvi-pw-run42-npm-cache"
MODULES = "pinvi-pw-run42-node-modules"
FILTERS = ("--builder", "default", "--filter", "type=regular", "--filter", "until=240h")
FORMAT = ("--format", "{{json .}}")
TAG = b"Signature: 8a477f597d28d172789f06886806bc55"
STAMP = b"a" * 64 + b"\n"


@pytest.fixture(autouse=True)
def docker(monkeypatch):
    command = Mock(side_effect=AssertionError("unexpected Docker command"))
    monkeypatch.setattr(cache, "docker", command)
    monkeypatch.setattr(cache, "build_opener", Mock(side_effect=AssertionError("network")))
    monkeypatch.setattr(cache, "manager_mutation_lock", Mock(side_effect=AssertionError("lock")))
    return command


def build(**changes):
    row = dict(ID=KEY, Parents=[], Type="regular", Reclaimable=True, Shared=False, Mutable=False)
    return json.dumps(row | changes)


def test_build_ids_only_accept_unshared_immutable_regular_cache(docker):
    invalid = ["", "a" * 24, "a" * 26, KEY.upper(), "-" + KEY[1:], KEY + "\n", ".*"]
    rows = [build(ID=value) for value in invalid]
    rows += [build(Type="source.local"), build(Shared=True), build(Mutable=True)]
    rows += [build(Reclaimable=1), build(Reclaimable=False)]
    docker.side_effect = ["\n".join([*rows, build()])]
    assert cache.build_ids() == [KEY]


@pytest.fixture
def idle(monkeypatch):
    ready = Mock(return_value=True)
    monkeypatch.setattr(cache, "ready", ready)
    monkeypatch.setattr(cache, "available", lambda: 100)
    return ready


@pytest.mark.parametrize("apply", [False, True])
def test_plan_and_apply_exact_commands(idle, docker, monkeypatch, capsys, apply):
    candidate = Mock(return_value=True)
    monkeypatch.setattr(cache, "candidate", candidate)
    monkeypatch.setattr(cache, "time", SimpleNamespace(time=lambda: 20 * 86400))
    docker.side_effect = [build(), NPM, build(), "", ""]
    cache.clean(apply)

    expected = [
        call("buildx", "du", *FILTERS, *FORMAT),
        call("volume", "ls", "-qf", "dangling=true"),
    ]
    if apply:
        selected = ("--filter", f"id={KEY}")
        expected += [
            call("buildx", "du", *FILTERS, *selected, *FORMAT),
            call("buildx", "prune", *FILTERS, *selected, "--force"),
            call("volume", "rm", NPM),
        ]
    assert docker.call_args_list == expected
    assert candidate.call_args_list == [call(NPM, 6 * 86400)] * (2 if apply else 1)
    assert "build_candidates=1 runner_candidates=1" in capsys.readouterr().out


def test_plan_caps_work_per_run(idle, monkeypatch, docker, capsys):
    monkeypatch.setattr(cache, "candidate", Mock(return_value=True))
    rows = "\n".join(build(ID=f"{i:025d}") for i in range(20))
    docker.side_effect = [rows, "\n".join(f"pinvi-pw-{i}-npm-cache" for i in range(4))]
    cache.clean(False)
    assert "build_candidates=16 runner_candidates=2" in capsys.readouterr().out


@pytest.mark.parametrize(
    "again",
    ["", build(ID="b" * 25), build(Shared=True), build() + "\n" + build()],
)
def test_no_prune_unless_recheck_returns_only_selected_id(idle, docker, again):
    docker.side_effect = [build(), "", again]
    cache.clean(True)
    assert docker.call_args_list[-1] == call(
        "buildx", "du", *FILTERS, "--filter", f"id={KEY}", *FORMAT
    )


@pytest.mark.parametrize(
    ("free", "pressure", "count", "version", "expected"),
    [
        (21, "0", 0, "1.13.35", False),
        (20, "14.99", 0, "1.13.35", True),
        (20, "14.99", 0, "1.13.24", True),
        (20, "15", 0, "1.13.35", False),
        (20, "unknown", 0, "1.13.35", False),
        (20, "0", 1, "1.13.35", False),
        (20, "0", False, "1.13.35", False),
        (20, "0", 0, None, False),
        (20, "0", 0, "1.13.36rc1", False),
    ],
)
def test_pressure_and_dagster_guards(monkeypatch, free, pressure, count, version, expected):
    fs = SimpleNamespace(f_blocks=100, f_bfree=free, f_bavail=free)
    monkeypatch.setattr(cache, "os", SimpleNamespace(statvfs=lambda _: fs))
    io_file = Mock()
    io_file.read_text.return_value = f"some avg60=0 total=1\nfull avg10=0 avg60={pressure} total=1"
    monkeypatch.setattr(cache, "Path", lambda _: io_file)
    queries = []

    def answer(request, timeout):
        queries.append(json.loads(request.data)["query"])
        data = {"version": version} if queries[-1] == "{version}" else {"runsOrError": {"count": count}}
        return io.BytesIO(json.dumps({"data": data}).encode())

    monkeypatch.setattr(cache, "build_opener", lambda _: SimpleNamespace(open=answer))
    assert cache.ready() is expected
    # 1.13.35보다 낮은 host에는 이 상태를 묻지 않는다.
    assert all(("SUSPENDED" in query) is (version == "1.13.35") for query in queries[1:])


@pytest.fixture
def cli(monkeypatch, docker):
    host = Mock()
    host.lstat.return_value = SimpleNamespace(st_uid=0, st_mode=stat.S_IFREG | 0o600)
    host.read_text.return_value = "test-machine"
    monkeypatch.setattr(cache, "HOST", host)
    monkeypatch.setattr(cache, "Path", lambda _: host)
    system = SimpleNamespace(geteuid=lambda: 0, uname=lambda: SimpleNamespace(machine="x86_64"))
    monkeypatch.setattr(cache, "os", system)
    monkeypatch.setattr(sys, "argv", [str(SCRIPT)])
    monkeypatch.setattr(cache, "manager_mutation_lock", Mock(return_value=nullcontext()))
    monkeypatch.setattr(cache, "clean", Mock())
    docker.side_effect = ["unix:///var/run/docker.sock"]
    return host


def test_default_is_plan_and_lock_contention_skips_apply(cli, monkeypatch, docker):
    cache.main()
    cache.clean.assert_called_once_with(False)
    monkeypatch.setattr(sys, "argv", [str(SCRIPT), "--apply"])
    docker.side_effect = ["unix:///var/run/docker.sock"]
    cache.manager_mutation_lock.side_effect = cache.ManagerMutationActiveError()
    cache.main()
    cache.clean.assert_called_once_with(False)


def test_unsafe_host_marker_or_nonlocal_context_blocks_cleanup(cli, docker):
    cli.lstat.return_value.st_mode |= 0o020
    with pytest.raises(SystemExit, match="host check"):
        cache.main()
    docker.assert_not_called()
    cli.lstat.return_value.st_mode &= ~0o020
    docker.side_effect = ["tcp://example.invalid"]
    with pytest.raises(SystemExit, match="local Docker"):
        cache.main()
    cache.clean.assert_not_called()


def modules(path):
    (path / ".bin").mkdir()
    (path / ".package-lock.json").write_text("{}")
    (path / ".pinvi-install-key").write_bytes(STAMP)
    (path / "pkg").mkdir()
    (path / "pkg/cli.js").touch()
    (path / ".bin/cli").symlink_to("../pkg/cli.js")
    (path / "alias").symlink_to("pkg")


@pytest.fixture
def tree(tmp_path, monkeypatch, npm):
    """실제 디렉터리와 링크를 순회하되 볼륨 루트의 소유자와 장치만 모사한다."""
    original = Path.lstat

    def root_owned(path):
        result = original(path)
        if path == tmp_path:
            return os.stat_result((*result[:4], 0, *result[5:]))
        return result

    monkeypatch.setattr(Path, "lstat", root_owned)
    monkeypatch.setattr(cache, "Path", lambda p: tmp_path if p == "/" else Path(p))
    if npm:
        index = tmp_path / "_cacache/index-v5/ab/cd"
        index.mkdir(parents=True)
        (index / ("a" * 60)).touch()
        (tmp_path / "_cacache/CACHEDIR.TAG").write_bytes(TAG)
        (tmp_path / ".pinvi-runner.lock").touch()
        (tmp_path / "_pinvi-node").mkdir()
    else:
        modules(tmp_path)
    return tmp_path, time.time() + 86400


@pytest.mark.parametrize("npm", [True, False])
def test_real_cache_layout_rejects_recent_descendant(tree, npm):
    path, cutoff = tree
    assert cache.cold_tree(path, cutoff, npm)
    leaf = path / ("_cacache/CACHEDIR.TAG" if npm else "pkg/cli.js")
    os.utime(leaf, (cutoff + 1, cutoff + 1))
    assert not cache.cold_tree(path, cutoff, npm)


@pytest.mark.parametrize(
    ("npm", "name", "content"),
    [
        (True, "_cacache/CACHEDIR.TAG", b"Signature: invalid"),
        (True, ".pinvi-runner.lock", b"busy"),
        (True, "unexpected", b""),
        (True, "_cacache/unexpected", b""),
        (True, "_pinvi-node/node-v26.13.1-linux-x64-npm12.0.0", b""),
        (False, ".pinvi-install-key", STAMP.rstrip()),
        (False, ".pinvi-install-key", b"z" * 64 + b"\n"),
        (False, "notes", b""),
        (False, ".hidden", b""),
    ],
)
def test_bad_markers_or_unexpected_files_reject_tree(tree, npm, name, content):
    path, cutoff = tree
    (path / name).write_bytes(content)
    assert not cache.cold_tree(path, cutoff, npm)


@pytest.mark.parametrize("npm", [False])
@pytest.mark.parametrize("missing", [".bin", ".package-lock.json", ".pinvi-install-key"])
def test_modules_require_all_markers(tree, npm, missing):
    path, cutoff = tree
    (path / missing).rename(path / "pkg" / missing)
    assert not cache.cold_tree(path, cutoff, npm)


@pytest.mark.parametrize(
    ("image", "source", "rw", "expected"),
    [
        (cache.EXPORTER, "/", False, False),
        ("other", "/", False, True),
        (cache.EXPORTER, "/", True, True),
        ("other", "runner", False, True),
        ("other", "runner/_data/pkg", False, True),
    ],
)
def test_mount_overlap(tmp_path, monkeypatch, docker, image, source, rw, expected):
    proc = tmp_path / "empty-proc"
    monkeypatch.setattr(cache, "Path", lambda p: proc if p == "/proc" else Path(p))
    mount = {"Source": str(tmp_path / source), "RW": rw, "Destination": "/host"}
    docker.side_effect = ["container", f"{json.dumps(image)} {json.dumps([mount])}"]
    assert cache.referenced(tmp_path / "runner/_data") is expected


@pytest.fixture
def local_volumes(tmp_path, monkeypatch):
    monkeypatch.setattr(cache, "VOLUMES", tmp_path)
    monkeypatch.setattr(cache, "cold_tree", Mock(return_value=True))
    monkeypatch.setattr(cache, "referenced", Mock(return_value=False))

    def inspect(name, **changes):
        path = tmp_path / name / "_data"
        path.mkdir(parents=True, exist_ok=True)
        info = dict(
            Name=name,
            Scope="local",
            Driver="local",
            Options=None,
            Labels=None,
            Mountpoint=str(path),
            CreatedAt="2000-01-01T00:00:00Z",
        )
        return json.dumps([info | changes])

    return inspect


@pytest.fixture
def volume(local_volumes, monkeypatch):
    monkeypatch.setattr(cache, "duplicate", Mock(return_value=True))
    return local_volumes


def test_only_later_identical_copy_is_disposable(local_volumes, docker):
    first = "pinvi-pw-run01-node-modules"
    info = local_volumes(first)
    local_volumes(MODULES)
    retained = cache.VOLUMES / first / "_data"
    later = cache.VOLUMES / MODULES / "_data"
    modules(retained)
    modules(later)
    names = f"{first}\n{MODULES}"
    docker.side_effect = [names, names, info, names, info, names, info]
    cutoff = time.time()
    assert not cache.duplicate(retained, cutoff)
    assert cache.duplicate(later, cutoff)
    cache.referenced.return_value = True
    assert not cache.duplicate(later, cutoff)
    cache.referenced.return_value = False
    (later / "pkg/cli.js").write_text("different")
    assert not cache.duplicate(later, cutoff)


@pytest.mark.parametrize(
    "name",
    ["pinvi-pw-npm-cache", "pinvi-pw-node-modules", "db", NPM + "-bak"],
)
def test_protected_names_never_inspected(docker, name):
    assert not cache.candidate(name, time.time())
    docker.assert_not_called()


@pytest.mark.parametrize(
    "change",
    [
        {"Labels": {"owner": "app"}},
        {"Options": {"type": "bind"}},
        {"Driver": "other"},
        {"Scope": "global"},
        {"Mountpoint": "/elsewhere"},
        {"Name": "other"},
        {"CreatedAt": "2100-01-01T00:00:00Z"},
    ],
)
def test_unknown_volume_metadata_rejected(volume, docker, change):
    docker.side_effect = [volume(NPM, **change)]
    assert not cache.candidate(NPM, time.time())
    cache.cold_tree.assert_not_called()


@pytest.mark.parametrize(
    ("name", "twin", "allowed"),
    [(NPM, False, True), (MODULES, False, False), (MODULES, True, True)],
)
def test_only_modules_require_retained_twin(volume, docker, name, twin, allowed):
    cutoff = time.time()
    path = cache.VOLUMES / name / "_data"
    docker.side_effect = [volume(name)]
    cache.duplicate.return_value = twin
    assert cache.candidate(name, cutoff) is allowed
    cache.cold_tree.assert_called_once_with(path, cutoff, name == NPM)
    if name == MODULES:
        cache.duplicate.assert_called_once_with(path, cutoff)
    else:
        cache.duplicate.assert_not_called()


@pytest.mark.parametrize(
    "reason",
    ["referenced", "mounted-later", "changed", "warm", "lost-twin", "busy", "busy-after"],
)
def test_never_remove_unsafe_volume(volume, idle, docker, reason):
    name = MODULES if reason == "lost-twin" else NPM
    info = volume(name)
    again = volume(name, Labels={"new": "owner"}) if reason == "changed" else info
    docker.side_effect = ["", name, info, again, ""]
    cache.referenced.side_effect = [reason == "referenced", reason == "mounted-later"]
    cache.cold_tree.side_effect = [True, reason != "warm"]
    cache.duplicate.side_effect = [True, reason != "lost-twin"]
    idle.side_effect = [True, reason != "busy", reason != "busy-after"]

    cache.clean(True)

    inspections = 1 if reason in {"referenced", "busy"} else 2
    assert (
        docker.call_args_list
        == [
            call("buildx", "du", *FILTERS, *FORMAT),
            call("volume", "ls", "-qf", "dangling=true"),
        ]
        + [call("volume", "inspect", name)] * inspections
    )


@pytest.mark.parametrize("mutation", ["changed", "disappeared", "earlier-mismatch"])
def test_revalidate_twin_after_hash(local_volumes, docker, monkeypatch, mutation):
    first, second = ("pinvi-pw-run0" + n + "-node-modules" for n in ("1", "2"))
    infos = [local_volumes(name) for name in (MODULES, first, second)]
    path, retained, another = [cache.VOLUMES / n / "_data" for n in (MODULES, first, second)]
    for root in (path, retained, another):
        modules(root)
    docker.side_effect = [infos[0], f"{first}\n{second}", *infos[1:]]
    original = cache.digest

    def concurrent(folder, *, metadata_only=False):
        result = original(folder, metadata_only=metadata_only)
        if folder == retained and not metadata_only:
            if mutation == "changed":
                (folder / "pkg/cli.js").write_text("new")
            if mutation == "disappeared":
                folder.rename(folder.with_name("moved"))
        return result

    if mutation == "earlier-mismatch":
        (retained / "pkg/cli.js").write_text("other")
    monkeypatch.setattr(cache, "digest", concurrent)
    assert cache.candidate(MODULES, time.time()) is (mutation == "earlier-mismatch")


def test_defer_parent_layers_even_if_buildx_reports_them_as_reclaimable(docker):
    child = "b" * 25
    docker.side_effect = ["\n".join([build(Parents=None), build(ID=child, Parents=[KEY])])]
    assert cache.build_ids() == [child]
