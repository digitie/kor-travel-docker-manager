"""`ktdctl db-restore` — Common 백업 엔진 복원 CLI. 엔진 호출은 가짜로 바꾼다."""

from __future__ import annotations

import json
import os

import pytest

from kor_travel_docker_manager import cli_db_restore
from kor_travel_docker_manager.cli import main
from kor_travel_docker_manager.services import backup_engine
from kor_travel_docker_manager.services._common_backup.db_restore_swap import RestorePlan

BACKUP_ID = "20261217T030000Z-1a2b3c4d"
RUN_ID = "20261218T040000Z-00aa11bb"


class _Ctx:
    role = "geo"
    writers = ("kor-travel-geo-api",)
    tools = object()
    target = object()


@pytest.fixture
def engine(monkeypatch):
    calls: dict[str, object] = {}
    monkeypatch.setattr(backup_engine.EngineContext, "for_role",
                        classmethod(lambda cls, role, jobs=4: _Ctx()))
    plan = RestorePlan(run_id=RUN_ID, backup_id=BACKUP_ID, database="kor_travel_geo",
                       staging="kor_travel_geo__rs_00aa11bb",
                       previous="kor_travel_geo__prev_20261218040000",
                       confirm_phrase=f"RESTORE kor_travel_geo FROM {BACKUP_ID}",
                       plan_digest="d" * 64, findings=())
    monkeypatch.setattr(backup_engine, "plan_json", lambda ctx, backup_id, run_id=None: plan.to_json())

    def execute(ctx, backup_id, **kwargs):
        calls["execute"] = {"backup_id": backup_id, **{k: v for k, v in kwargs.items()
                                                        if k != "on_phase"}}
        return {"run_id": kwargs["run_id"], "state": "done", "phases": [
            {"name": "done", "status": "done", "code": None}]}

    monkeypatch.setattr(backup_engine, "execute_restore", execute)
    return calls


def test_plan_prints_phrase_token_and_gates(engine, capsys):
    assert main(["db-restore", "plan", "geo", BACKUP_ID]) == 0
    out = capsys.readouterr().out
    assert f"RESTORE kor_travel_geo FROM {BACKUP_ID}" in out and "d" * 64 in out
    assert main(["db-restore", "plan", "geo", BACKUP_ID, "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["can_run"] is True


def test_swap_requires_root_and_passes_the_plan_binding(engine, monkeypatch, capsys):
    args = ["db-restore", "swap", "geo", BACKUP_ID, "--run-id", RUN_ID, "--plan-digest", "d" * 64,
            "--confirm", f"RESTORE kor_travel_geo FROM {BACKUP_ID}", "--reason", "장애 복구 시험"]
    monkeypatch.setattr(os, "geteuid", lambda: 1000, raising=False)
    assert main(args) == 2
    assert "requires root" in capsys.readouterr().err
    assert "execute" not in engine
    monkeypatch.setattr(os, "geteuid", lambda: 0, raising=False)
    monkeypatch.setenv("SUDO_USER", "ops-person")
    assert main(args) == 0
    assert engine["execute"] == {"backup_id": BACKUP_ID, "run_id": RUN_ID, "plan_digest": "d" * 64,
                                 "confirm": f"RESTORE kor_travel_geo FROM {BACKUP_ID}",
                                 "reason": "장애 복구 시험", "executor": "ops-person"}


def test_engine_errors_exit_2_with_scrubbed_json(engine, monkeypatch, capsys):
    def blocked(ctx, backup_id, run_id=None):
        raise backup_engine.BackupEngineError("NAME_INVALID", "backup_id 형식이 올바르지 않습니다")

    monkeypatch.setattr(backup_engine, "plan_json", blocked)
    assert main(["db-restore", "plan", "geo", BACKUP_ID, "--json"]) == 2
    out = json.loads(capsys.readouterr().out)
    assert out["status"] == "failed" and out["code"] == "NAME_INVALID"


def test_destructive_actions_are_listed():
    assert set(cli_db_restore._DESTRUCTIVE) == {
        "swap", "rollback", "resolve", "drop-previous", "create", "gc", "adopt-legacy"}
