"""앱별 전용 입력과 렌더 검사기의 실패 시 출력 범위를 확인한다."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize("group,db", [("transport", "fuel_ev_auth"), ("forest", "forest_auth")])
@pytest.mark.parametrize(
    "fault",
    ["", "missing", "short", "role", "database", "override", "other", "copy", "domain", "invalid"],
)
def test_host_contract(group, db, fault):
    prefix = group.upper() + "_MAP_AUTH_"
    inputs = {
        "DATABASE_URL": f"postgresql+asyncpg://{db}:fixture%40@db.invalid:5432/{db}?ssl=require",
        "GOOGLE_CLIENT_ID": "fixture-id",
        "GOOGLE_CLIENT_SECRET": "fixture-client-secret",
        "PKCE_SECRET": "fixture-pkce-" * 3,
        "DOMAIN": "",
    }
    example = ROOT / "deploy" / "map-auth" / f"{group}.env.example"
    assert example.read_text().splitlines() == [prefix + key + "=" for key in inputs]
    worker = {}
    if fault == "missing":
        del inputs["GOOGLE_CLIENT_SECRET"]
    elif fault == "short":
        inputs["PKCE_SECRET"] = "x" * 31
    elif fault == "role":
        inputs["DATABASE_URL"] = inputs["DATABASE_URL"].replace(db, "wrong", 1)
    elif fault == "database":
        inputs["DATABASE_URL"] = inputs["DATABASE_URL"].replace("/" + db + "?", "/wrong?")
    elif fault == "override":
        inputs["DATABASE_URL"] += "&database=wrong"
    elif fault == "other":
        other = "FOREST" if group == "transport" else "TRANSPORT"
        worker[other + "_MAP_AUTH_DATABASE_URL"] = ""
    elif fault == "copy":
        worker["OTHER"] = inputs["GOOGLE_CLIENT_SECRET"]
    elif fault == "domain":
        inputs["DOMAIN"] = "https://fixture.invalid/"
    env = {prefix + k: v for k, v in inputs.items()}
    services = {"backend": {"environment": env}, "worker": {"environment": worker}}
    result = subprocess.run(
        [sys.executable, str(ROOT / "scripts/check_map_auth.py"), group],
        input="fixture" if fault == "invalid" else json.dumps({"services": services}),
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == (1 if fault else 0)
    assert "fixture" not in result.stdout + result.stderr
    assert "Traceback" not in result.stderr
