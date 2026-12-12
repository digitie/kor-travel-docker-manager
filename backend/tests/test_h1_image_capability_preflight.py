"""H1 이미지 능력 사전 점검(`scripts/h1-image-capability-preflight.py`)이 무엇을 요구하는지 — Docker 없이."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import yaml

_ROOT = Path(__file__).resolve().parents[2]
_SPEC = importlib.util.spec_from_file_location(
    "h1_preflight", _ROOT / "scripts" / "h1-image-capability-preflight.py"
)
assert _SPEC and _SPEC.loader
preflight = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(preflight)


def test_needs_reads_curl_probes_and_heartbeat_wrappers() -> None:
    assert preflight._needs({"healthcheck": {"test": ["CMD", "curl", "-q", "http://x"]}}) == {"curl"}
    wrapped = {"command": ["/usr/local/bin/python", "-m", "kortravelcommon.heartbeat", "run", "--"]}
    assert preflight._needs(wrapped) == {"heartbeat"}
    escalating = {"healthcheck": {"test": ["CMD", "find", "f", "-exec", "python", "-I", "-m",
                                           "kortravelcommon.heartbeat", "check", "{}", "+"]}}
    assert preflight._needs(escalating) == {"heartbeat"}
    assert preflight._needs({"healthcheck": {"test": ["CMD", "pg_isready"]}}) == set()


def test_every_new_h1_probe_in_the_compose_is_covered() -> None:
    """compose의 curl·heartbeat healthcheck은 모두 점검 대상이다(빠지면 옛 이미지에 붙을 수 있다)."""
    services = yaml.safe_load((_ROOT / "docker-compose.yml").read_text(encoding="utf-8"))["services"]
    for name, service in services.items():
        test = (service.get("healthcheck") or {}).get("test") or []
        text = " ".join(str(word) for word in (test if isinstance(test, list) else [test]))
        if "curl" in text.split() and isinstance(test, list) and test[:2] == ["CMD", "curl"]:
            assert "curl" in preflight._needs(service), name
        if "kortravelcommon.heartbeat" in " ".join(str(w) for w in service.get("command") or []):
            assert "heartbeat" in preflight._needs(service), name
