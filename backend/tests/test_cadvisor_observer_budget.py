"""cAdvisor의 현재운영 수집 범위를 source에 결박한다. 실제 Docker를 실행하지 않는다."""

from pathlib import Path

import yaml

_ROOT = Path(__file__).resolve().parents[2]
_DISABLED = (
    "percpu,sched,tcp,udp,disk,diskIO,hugetlb,referenced_memory,cpu_topology,resctrl"
    ",memory_numa,advtcp,process,cpuset"
)


# v0.55.1 cmd/cadvisor.go의 ignoreMetrics 기본집합. 명시 Set은 추가가 아니라 교체다.
_DEFAULT_DISABLED = {
    "memory_numa", "tcp", "udp", "advtcp", "sched", "process",
    "hugetlb", "referenced_memory", "cpu_topology", "resctrl", "cpuset",
}


def _command() -> list[str]:
    compose = yaml.safe_load((_ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
    return compose["services"]["cadvisor"]["command"]


def test_collection_budget_preserves_original_args_and_has_no_conflicting_flags() -> None:
    command = _command()
    additions = [
        "--housekeeping_interval=${CADVISOR_HOUSEKEEPING_INTERVAL:-15s}",
        "--disable_metrics=" + _DISABLED,
        # 2026-12-12 I1: Docker label 전부를 series label로 싣지 않는다(odroid /metrics 3.68 MB → 0.57 MB).
        "--store_container_labels=false",
        "--whitelisted_container_labels=com.docker.compose.project,com.docker.compose.service",
    ]
    assert all(command.count(argument) == 1 for argument in additions)
    assert [argument for argument in command if argument not in additions] == [
        "--logtostderr",
        "--docker_only=true",
        "--port=${CADVISOR_PORT:-12103}",
    ]
    options = [argument.split("=", 1)[0] for argument in command]
    assert len(options) == len(set(options)), "중복 flag의 마지막 값이 예산을 덮으면 안 된다"


def test_only_the_declared_metric_families_are_disabled() -> None:
    disabled = next(argument.split("=", 1)[1] for argument in _command() if argument.startswith("--disable_metrics="))
    families = disabled.split(",")
    assert disabled == _DISABLED and len(families) == len(set(families))
    # cpu/memory 전체 family를 끄는 설정과 개별 비용 항목 제외는 구분한다.
    assert not {"cpu", "memory"} & set(families)


def test_explicit_metrics_retain_every_default_disabled_family() -> None:
    disabled = next(argument.split("=", 1)[1] for argument in _command() if argument.startswith("--disable_metrics="))
    assert _DEFAULT_DISABLED <= set(disabled.split(",")), "명시 목록이 기본 off 항목을 다시 켜면 안 된다"


def test_cadvisor_socket_scope_and_mount_contract() -> None:
    import pytest

    from kor_travel_docker_manager.services import c6c_deployment as contract

    socket = "/run/containerd/containerd.sock"
    compose = yaml.safe_load((_ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
    volumes = compose["services"]["cadvisor"]["volumes"]
    assert set(volumes) == {
        "/var/run/docker.sock:/var/run/docker.sock:ro",
        "/sys:/sys:ro",
        f"{socket}:{socket}:ro",
    }
    assert [k for k, v in contract._CANDIDATE_ALLOWED_SYSTEM_BINDS.items() if v == socket] == [
        ("cadvisor", socket, True)
    ]

    def check(items: list[str]) -> None:
        mounts = tuple(contract._candidate_volume_mounts(items, environment={}))
        contract._assert_candidate_cadvisor_mount_set(
            mounts, compose_directory=None, resolved_document=False
        )

    check(volumes)
    others = [item for item in volumes if socket not in item]
    for invalid in [[], [f"{socket}:{socket}:rw"], [f"/run:{socket}:ro"], [f"{socket}:/run:ro"]]:
        with pytest.raises(contract.ComposeCandidateContractError):
            check(others + invalid)


def test_containerd_socket_identity_must_be_exact(monkeypatch) -> None:
    import os
    import stat

    import pytest

    from kor_travel_docker_manager.services import c6c_deployment as contract

    socket = "/run/containerd/containerd.sock"
    original = Path.stat

    def inspect(mode: int, uid: int, gid: int) -> None:
        def metadata(path, **kwargs):
            if path == Path(socket):
                return os.stat_result((mode, 1, 1, 1, uid, gid, 0, 0, 0, 0))
            return original(path, **kwargs)

        with monkeypatch.context() as patch:
            patch.setattr(Path, "stat", metadata)
            patch.setattr(Path, "resolve", lambda path, **kwargs: path)
            contract._capture_candidate_system_bind_snapshot(
                service="cadvisor", source=socket, target=socket, read_only=True
            )

    for mode, uid, gid in (
        (stat.S_IFREG | 0o660, 0, 0),
        (stat.S_IFSOCK | 0o666, 0, 0),
        (stat.S_IFSOCK | 0o660, 1, 0),
        (stat.S_IFSOCK | 0o660, 0, 1),
    ):
        with pytest.raises(contract.ComposeCandidateContractError):
            inspect(mode, uid, gid)
