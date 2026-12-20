"""복원 중 작업자가 중단되면 실행을 변경하지 않고 조회에만 표시한다."""

import os

import pytest

from kor_travel_docker_manager.services import backup_engine as be
from kor_travel_docker_manager.services._common_backup import db_backup as eng
from kor_travel_docker_manager.services._common_backup import db_restore_swap as swap


@pytest.mark.skipif(os.name != "posix", reason="역할 잠금")
def test_abandoned_run_observation(monkeypatch, tmp_path):
    monkeypatch.setenv("KTDM_BACKUP_ROOT", str(tmp_path))
    target = be.swap_target("geo")
    run_id = swap.new_run_id()
    run = swap._Run(target, swap._new_record(
        "restore_swap", run_id, target, executor="t", requester=None, reason="시험"), None)
    with eng.role_lock(target.root, target.role, target.modes):
        assert "abandoned" not in be.read_run("geo", run_id)
    assert be.read_run("geo", run_id)["abandoned"] is True
    assert "abandoned" not in swap.load_run(target, run_id)
    run.finish("done")
    assert be.read_run("geo", run_id) == run.record
