"""`_compose_test_residue` — 죽은 것이 확실한 실행의 격리 프로젝트만 회수한다(대역 docker로)."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest
from _compose_test_residue import MIN_AGE_SECONDS, RUN_LABEL, stamp_run, sweep_dead_runs

_NOW = 2_000_000_000.0
_OLD = int(_NOW) - MIN_AGE_SECONDS
_MINE = "pid:[4026531836]"
_OTHER = "pid:[4026532999]"
_PREFIX = "ktdm-dagsterplane-"


class _FakeDocker:
    def __init__(self, projects: dict[str, tuple[str, list[str]]], networks: dict[str, str] | None = None) -> None:
        self.projects = projects  # project -> (실행 표시, container ids)
        self.networks = networks or {}  # project -> 실행 표시
        self.calls: list[list[str]] = []

    def __call__(self, argv, **kwargs):
        self.calls.append(argv)
        args = argv[1:]
        text = ""
        if "--format" in args:
            if args[0] == "ps":
                text = "\n".join(f"{name}\t{stamp}" for name, (stamp, _) in self.projects.items())
            elif args[0] == "network":
                text = "\n".join(f"{name}\t{stamp}" for name, stamp in self.networks.items())
        elif "--filter" in args and args[0] == "ps":
            project = args[args.index("--filter") + 1].split("=", 2)[2]
            text = "\n".join(self.projects.get(project, ("", []))[1])
        return subprocess.CompletedProcess(argv, 0, stdout=text, stderr="")

    @property
    def removals(self) -> list[list[str]]:
        return [call for call in self.calls if "rm" in call[1:3]]


@pytest.fixture
def proc(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.delenv("DOCKER_HOST", raising=False)
    monkeypatch.delenv("DOCKER_CONTEXT", raising=False)
    root = tmp_path / "proc"
    (root / "self" / "ns").mkdir(parents=True)
    (root / "self" / "ns" / "pid").symlink_to(_MINE)
    (root / "4242").mkdir()  # 살아 있는 pid
    return root


def test_only_old_dead_runs_with_the_prefix_are_removed(proc: Path) -> None:
    docker = _FakeDocker({
        f"{_PREFIX}1111-dead": (f"{_OLD}|{_MINE}|1111", ["dead1", "dead2"]),
        f"{_PREFIX}4242-live": (f"{_OLD}|{_MINE}|4242", ["live1"]),
        f"{_PREFIX}1111-young": (f"{_OLD + 1}|{_MINE}|1111", ["young1"]),
        "ktdm-readiness-1111-cccc": (f"{_OLD}|{_MINE}|1111", ["other-prefix"]),
        "kor-travel-docker-manager": ("", ["production"]),
    })
    assert sweep_dead_runs(_PREFIX, run=docker, proc=proc, now=_NOW) == [f"{_PREFIX}1111-dead"]
    assert docker.removals == [
        ["docker", "rm", "--force", "--volumes", "dead1", "dead2"],
        ["docker", "image", "rm", "--force", f"{_PREFIX}1111-dead:it"],
    ]


@pytest.mark.parametrize("stamp", [
    f"{_OLD}|{_OTHER}|1111",  # 다른 pid namespace — `--pid host` 없이 컨테이너에서 돌린 시험
    f"{_OLD}|unknown|1111",
    "",  # 표시가 없는 옛 잔재
    f"{_OLD}|{_MINE}|١٢",  # 아랍 숫자 — str.isdigit()는 참
    f"{_OLD}|{_MINE}",
    "garbage",
])
def test_a_run_whose_life_cannot_be_seen_is_kept_and_named(proc: Path, stamp: str) -> None:
    docker = _FakeDocker({f"{_PREFIX}1111-aaaa": (stamp, ["c1"])})
    with pytest.warns(UserWarning, match=f"{_PREFIX}1111-aaaa"):
        assert sweep_dead_runs(_PREFIX, run=docker, proc=proc, now=_NOW) == []
    assert docker.removals == []


def test_disagreeing_stamps_are_kept(proc: Path) -> None:
    name = f"{_PREFIX}1111-aaaa"
    docker = _FakeDocker({name: (f"{_OLD}|{_MINE}|1111", ["c1"])}, networks={name: f"{_OLD}|{_OTHER}|1111"})
    with pytest.warns(UserWarning, match=name):
        assert sweep_dead_runs(_PREFIX, run=docker, proc=proc, now=_NOW) == []
    assert docker.removals == []


def test_nothing_happens_without_proc(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DOCKER_HOST", raising=False)
    monkeypatch.delenv("DOCKER_CONTEXT", raising=False)
    docker = _FakeDocker({f"{_PREFIX}1111-bbbb": (f"{_OLD}|{_MINE}|1111", ["dead1"])})
    assert sweep_dead_runs(_PREFIX, run=docker, proc=tmp_path / "absent", now=_NOW) == []
    assert docker.calls == []


@pytest.mark.parametrize(("env", "value"), [("DOCKER_HOST", "tcp://10.0.0.5:2376"), ("DOCKER_HOST", "ssh://odroid"),
                                            ("DOCKER_CONTEXT", "remote")])
def test_a_remote_daemon_or_context_is_not_swept(proc: Path, monkeypatch: pytest.MonkeyPatch, env: str, value: str) -> None:
    monkeypatch.setenv(env, value)
    docker = _FakeDocker({f"{_PREFIX}1111-bbbb": (f"{_OLD}|{_MINE}|1111", ["dead1"])})
    assert sweep_dead_runs(_PREFIX, run=docker, proc=proc, now=_NOW) == []
    assert docker.calls == []


def test_a_local_unix_socket_is_still_swept(proc: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DOCKER_HOST", "unix:///var/run/docker.sock")
    docker = _FakeDocker({f"{_PREFIX}1111-bbbb": (f"{_OLD}|{_MINE}|1111", ["dead1"])})
    assert sweep_dead_runs(_PREFIX, run=docker, proc=proc, now=_NOW) == [f"{_PREFIX}1111-bbbb"]


def test_a_docker_timeout_warns_and_does_not_fail(proc: Path) -> None:
    def hang(argv, **kwargs):
        raise subprocess.TimeoutExpired(argv, 120)

    with pytest.warns(UserWarning, match="timed out"):
        assert sweep_dead_runs(_PREFIX, run=hang, proc=proc, now=_NOW) == []


def test_stamp_marks_every_service_and_the_default_network(proc: Path) -> None:
    document = {"services": {"pg": {"image": "x", "labels": {"kept": "yes"}}, "init": {"image": "y"}}}
    assert stamp_run(document, proc=proc) is document
    stamps = {entry["labels"][RUN_LABEL] for entry in (*document["services"].values(), document["networks"]["default"])}
    (stamp,) = stamps
    started, namespace, pid = stamp.split("|")
    assert started.isdigit() and (namespace, pid) == (_MINE, str(os.getpid()))
    assert document["services"]["pg"]["labels"]["kept"] == "yes"


def test_a_stamped_run_is_recognised_by_the_sweep(proc: Path) -> None:
    document = stamp_run({"services": {"pg": {"image": "x"}}}, proc=proc)
    stamp = document["services"]["pg"]["labels"][RUN_LABEL]
    later = int(stamp.split("|")[0]) + MIN_AGE_SECONDS
    name = f"{_PREFIX}{os.getpid()}-aaaa"
    docker = _FakeDocker({name: (stamp, ["c1"])})
    assert sweep_dead_runs(_PREFIX, run=docker, proc=proc, now=later - 1) == []
    assert sweep_dead_runs(_PREFIX, run=docker, proc=proc, now=later) == [name]
