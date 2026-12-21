import hashlib
from contextlib import contextmanager
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest

from kor_travel_docker_manager import cli
from kor_travel_docker_manager.services import rotation_precondition as guard


@pytest.mark.parametrize(
    "drift",
    [
        None,
        "pending",
        "blocked",
        "stale",
        "binding",
        "consumed",
        "generation",
        "restart",
        "legacy",
        "execution",
        "bad",
        "public",
    ],
)
def test_guard(tmp_path, monkeypatch, drift):
    path = tmp_path / "deploy-status.json"
    path.write_bytes(b"committed")
    expected = "1" * 64 + ":" + hashlib.sha256(path.read_bytes()).hexdigest()
    pins = NS(pinset_sha256="2" * 64, map_revision="m", pinvi_revision="p")
    bound = Mock()
    bound.current.execution_identity_sha256 = "1" * 64
    bound.current_matches.return_value = drift != "binding"
    bound.is_unconditionally_blocked_current.return_value = drift == "blocked"
    bound.has_block_for_current.return_value = drift == "consumed"

    def pending():
        if drift == "pending":
            raise guard.DeploymentContractError("pending")

    monkeypatch.setattr(guard, "require_no_pending_runtime_pair_rotation", pending)
    monkeypatch.setattr(guard, "clear_runtime_pin_registry_cache", lambda: None)
    monkeypatch.setattr(guard, "load_runtime_pin_registry", lambda: pins)
    monkeypatch.setattr(guard, "require_published_pin_parity", lambda pins: None)
    monkeypatch.setattr(
        guard,
        "verify_runtime_pin_registry",
        lambda: dict(
            pinset_sha256=pins.pinset_sha256,
            published_copy="stale" if drift == "stale" else "current",
            current_pinset_is_blocked=False,
        ),
    )
    monkeypatch.setattr(guard, "load_runtime_execution_registry", lambda: bound)
    monkeypatch.setattr(
        guard,
        "verify_runtime_execution_registry",
        lambda: dict(
            execution_public_copy="missing" if drift == "public" else "current",
            execution_identity_sha256="3" * 64 if drift == "execution" else "1" * 64,
        ),
    )
    monkeypatch.setattr(
        guard, "_capture_pinned_runtime_rebuild_environment_snapshot", lambda: NS(effective={})
    )
    monkeypatch.setattr(guard, "pinned_runtime_state_root", lambda env: tmp_path)
    monkeypatch.setattr(
        guard,
        "read_deploy_status",
        lambda p: (
            None
            if drift == "legacy"
            else NS(
                **vars(pins),
                databases={"db": 1},
                restart=True if drift == "restart" else None,
                state="committed",
            )
        ),
    )
    if drift == "generation":
        path.write_bytes(b"changed")
    if drift is None:
        guard.check_rotation_precondition(expected, "m")
        return
    with pytest.raises(guard.DeploymentContractError):
        guard.check_rotation_precondition("" if drift == "bad" else expected, "m")


def test_refusal_inside_lock(monkeypatch):
    events = []

    @contextmanager
    def lock(**kwargs):
        events.append("enter")
        try:
            yield
        finally:
            events.append("leave")

    def refuse(expected, manager):
        events.append("check")
        raise guard.DeploymentContractError("generation changed")

    monkeypatch.setattr(cli, "_runtime_pin_mutation_lock", lock)
    monkeypatch.setattr(cli, "trusted_manager_source_revision", lambda: "m")
    monkeypatch.setattr(guard, "check_rotation_precondition", refuse)
    monkeypatch.setattr(cli, "rotate_pair_with_execution", lambda **kwargs: pytest.fail("rotation"))
    assert (
        cli.main(
            [
                "pin",
                "rotate-pair",
                "--map-revision",
                "a" * 40,
                "--pinvi-revision",
                "b" * 40,
                "--reason",
                "test",
                "--expect-current",
                "1" * 64 + ":" + "2" * 64,
                "--confirm",
            ]
        )
        == 2
    )
    assert events == ["enter", "check", "leave"]


@pytest.mark.parametrize(
    "option",
    [
        "--map-revision",
        "--map-rev",
        "--pinvi-revision",
        "--expect-current",
        "--expect-c",
        "--reason",
    ],
)
@pytest.mark.parametrize("use_equals", [True, False])
def test_rotation_rejects_duplicate_and_abbreviation(option, use_equals):
    argv = [
        "pin",
        "rotate-pair",
        "--map-revision",
        "a" * 40,
        "--pinvi-revision",
        "b" * 40,
        "--reason",
        "test",
        "--expect-current",
        "e" * 64 + ":" + "f" * 64,
    ]
    parser = cli.build_parser()
    assert parser.parse_args(argv).map_revision == "a" * 40
    with pytest.raises(SystemExit):
        parser.parse_args(argv + ([option + "=x"] if use_equals else [option, "x"]))


@pytest.mark.parametrize("drift", ["equal", "timestamp", "block", "history"])
def test_published_pin_parity(monkeypatch, drift):
    from dataclasses import replace

    from kor_travel_docker_manager.services import runtime_pin_registry as r

    original = r.build_registry(
        release_version=5,
        map_revision="a" * 40,
        pinvi_revision="b" * 40,
        rotated_by="tester",
        reason="test",
    )
    public = original
    if drift == "block":
        public = replace(
            original,
            blocked_pinsets=(
                r.BlockedPinset(
                    original.pinset_sha256, "a" * 40, "b" * 40, "blocked", "2026-09-01T00:00:00Z"
                ),
            ),
        )
    if drift == "history":
        public = replace(
            original, history=(r.PinRotation("c" * 64, original.rotated_at, "tester", "changed"),)
        )
    payload = public.to_payload()
    if drift == "timestamp":
        payload["published_at"] = "2026-10-01T00:00:00Z"
    monkeypatch.setattr(r, "_read_registry_document", lambda _: payload)
    if drift in ("equal", "timestamp"):
        r.require_published_pin_parity(original)
    else:
        with pytest.raises(r.RuntimePinRegistryError, match="published runtime pins differ"):
            r.require_published_pin_parity(original)
