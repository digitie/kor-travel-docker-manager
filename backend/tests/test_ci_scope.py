"""PR의 화면 검사만 줄이고 Git 오류를 성공으로 처리하지 않는다."""

import re
import subprocess
import tomllib
from pathlib import Path
from unittest.mock import Mock

import pytest
import yaml

from scripts import ci_scope

ROOT = Path(__file__).resolve().parents[2]
CI = yaml.safe_load((ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8"))


@pytest.mark.parametrize(
    ("paths", "expected"),
    [
        (["frontend/한글\t줄\n바꿈.ts", "docs/moved.md"], "true"),
        ([".nvmrc"], "true"),
        ([".github/workflows/ci.yml"], "true"),
        (["scripts/_common/ci_changed_paths.py"], "true"),
        (["scripts/ci_scope.py"], "true"),
        (["kor-travel-common.policy.toml"], "true"),
        (["docs/a.md", "new-directory/file"], "true"),
        (["docs/a.md", "frontend/package.json"], "true"),
        (["docs/a.md"], "false"),
        (["backend/file.py", "docs/a.md"], "false"),
        ([], "true"),
    ],
)
def test_scope_output(
    paths: list[str], expected: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    output = tmp_path / "output"
    diff = Mock(return_value=paths)
    monkeypatch.setattr(ci_scope, "changed", diff)
    monkeypatch.setenv("GITHUB_EVENT_NAME", "pull_request")
    monkeypatch.setenv("BASE", "HEAD^1")
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    ci_scope.main()
    diff.assert_called_once_with("HEAD^1")
    assert output.read_text(encoding="utf-8") == f"run={expected}\n"


def test_diff_failure_is_fatal_only_on_pr(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ci_scope, "changed", Mock(side_effect=subprocess.CalledProcessError(1, "git")))
    assert ci_scope.needs_frontend("push", "HEAD^1")
    assert ci_scope.needs_frontend("workflow_dispatch", "HEAD^1")
    assert ci_scope.needs_frontend("pull_request", "")
    with pytest.raises(subprocess.CalledProcessError):
        ci_scope.needs_frontend("pull_request", "HEAD^1")


def test_scope_only_narrows_prs_targeting_the_default_branch() -> None:
    # PyYAML은 on을 True로 읽는다. 다른 브랜치 push 결과로 PR의 gate를 대체하지 않는다.
    assert CI[True] == {"pull_request": None, "push": {"branches": ["main"]}, "workflow_dispatch": None}
    changes = CI["jobs"]["changes"]
    checkout, scope = changes["steps"]
    assert checkout["with"]["fetch-depth"] == 2
    assert scope["env"]["BASE"] == (
        "${{ github.base_ref == github.event.repository.default_branch && 'HEAD^1' || '' }}"
    )
    assert scope["run"] == "python3 -B -m scripts.ci_scope"
    assert scope["id"] == "scope"
    assert changes["outputs"]["frontend"] == "${{ steps.scope.outputs.run }}"


def test_gate_waits_for_every_job_and_only_frontend_can_skip() -> None:
    jobs = CI["jobs"]
    gate = jobs["gate"]
    assert set(gate["needs"]) == set(jobs) - {"gate"}
    assert gate["if"] == "${{ !cancelled() }}"
    assert {name for name, job in jobs.items() if "if" in job} == {"frontend", "gate"}
    frontend = jobs["frontend"]
    assert frontend["needs"] == "changes"
    assert frontend["if"] == (
        "${{ !cancelled() && (needs.changes.result != 'success' || needs.changes.outputs.frontend != 'false') }}"
    )
    guard = frontend["steps"][0]
    assert guard["working-directory"] == "."
    assert guard["env"] == {
        "CHANGES": "${{ needs.changes.result }}",
        "FRONTEND": "${{ needs.changes.outputs.frontend }}",
    }
    assert guard["run"] == 'test "$CHANGES" = success && test "$FRONTEND" = true'
    assert all("if" not in step for step in frontend["steps"] if "run" in step)
    assert gate["steps"][0]["with"] == {
        "needs": "${{ toJSON(needs) }}",
        "skippable": "frontend: frontend\n",
    }


def test_policy_and_gate_share_the_common_revision() -> None:
    policy = tomllib.loads((ROOT / "kor-travel-common.policy.toml").read_text(encoding="utf-8"))
    assert policy["gate"] == {"workflow": ".github/workflows/ci.yml"}
    jobs = CI["jobs"]
    common = "digitie/kor-travel-common/.github"
    pin = jobs["fragments"]["with"]["common-ref"]
    assert re.fullmatch("[0-9a-f]{40}", pin)
    assert jobs["policy"]["uses"] == f"{common}/workflows/policy-check.yml@{pin}"
    assert jobs["gate"]["steps"][0]["uses"] == f"{common}/actions/gate@{pin}"
