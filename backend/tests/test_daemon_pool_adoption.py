"""공식 Common wheel·원 runtime 잠금·daemon 한 곳의 소비 경계를 검증한다."""

from __future__ import annotations

import base64
import configparser
import csv
import hashlib
import io
import json
import os
import re
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest
import yaml

_ROOT = Path(__file__).resolve().parents[2]
_IMAGE = _ROOT / "docker/dagster-host"
_VENDOR = _IMAGE / "vendor"
_WHEEL = _VENDOR / "kor_travel_common-1.19.1-py3-none-any.whl"
# Common을 뺀 71개 runtime 버전·전체 해시 집합(Dagster 1.13.35, dagster-postgres 0.29.35, SQLAlchemy 2.0.59). 주석/행 순서는 설치 의미가 아니다.
_RUNTIME_MAP_SHA = "cd6a8ffdb6496a967a1e78514ef4cdaee02928f65a12048398aa1ab17c46da6f"


def test_vendor_whole_record_source_and_official_metadata() -> None:
    proof = json.loads((_VENDOR / "common-source.json").read_text())
    assert hashlib.sha256(_WHEEL.read_bytes()).hexdigest() == proof["wheel_sha256"]
    assert _WHEEL.stat().st_size == proof["wheel_bytes"]
    assert proof["common"] == "dc906a64f1c22832e2639c882a563a2e117faf6c"
    assert proof["release"] == "py-v1.19.1"
    assert proof["package_tree"] == "152af0bf9bfaf179e6526f55018372544aa531d3"
    assert proof["wheel_sha256"] == "5c4aaf78dd34809b8181467dd2afa1485c8ca47fc485d73495bbc3bb84a7e23a"
    assert proof["sdist_sha256"] == "983a67f71849f955cee30742796ba96c3c30db01ffd9324b2637091f637666cc"
    assert proof["product"] == proof["common"]
    # 호스트의 heartbeat 모듈은 dev7과 동일하다.
    assert proof["heartbeat_product"] == "088fa9450471b5317580f0c23139633115a1728e"
    for module in ("dagster_ops", "heartbeat", "dagster_heartbeat"):
        assert f"kortravelcommon/{module}.py" in proof["package_files"]
    assert len(proof["package_files"]) == 216
    with zipfile.ZipFile(_WHEEL) as wheel:
        names = wheel.namelist()
        assert len(names) == len(set(names))
        assert all(not Path(name).is_absolute() and ".." not in Path(name).parts for name in names)
        package = {name for name in names if name.startswith("kortravelcommon/")}
        assert package == set(proof["package_files"])
        for name, digest in proof["package_files"].items():
            assert hashlib.sha256(wheel.read(name)).hexdigest() == digest
        info = "kor_travel_common-1.19.1.dist-info/"
        rows = list(csv.reader(io.StringIO(wheel.read(info + "RECORD").decode())))
        assert sorted(row[0] for row in rows) == sorted(names)
        checked = 0
        for name, digest, size in rows:
            data = wheel.read(name)
            if digest:
                algorithm, value = digest.split("=", 1)
                assert algorithm == "sha256"
                actual = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b"=")
                assert actual.decode() == value and len(data) == int(size)
                checked += 1
            else:
                assert name == info + "RECORD" and size == ""
        assert checked == proof["record_rows_checked"] == 222
        parser = configparser.ConfigParser()
        parser.read_string(wheel.read(info + "entry_points.txt").decode())
        assert parser["console_scripts"]["kor-travel-dagster-daemon"] == (
            "kortravelcommon.daemon_pool:main"
        )
        assert parser["console_scripts"]["kor-travel-dagster-webserver"] == (
            "kortravelcommon.dagster_webserver:main"
        )
        assert parser["sqlalchemy.plugins"]["kortravel_daemon_pool"] == (
            "kortravelcommon._daemon_pool_plugin:DaemonPoolPlugin"
        )
        # dev2: webserver storage pre-ping(opt-in `KOR_TRAVEL_DAGSTER_WEBSERVER_POOL_PRE_PING=1`).
        assert parser["sqlalchemy.plugins"]["kortravel_webserver_pre_ping"] == (
            "kortravelcommon._webserver_pool_plugin:WebserverPrePingPlugin"
        )
        assert info + "licenses/LICENSE" in names and info + "licenses/NOTICE" in names


def test_wheel_core_and_cli_import_are_lazy_without_sdk_or_database() -> None:
    # zipimport로 실제 wheel 본문과 배포판 metadata를 읽는다. SDK entry point는 호출하지 않는다.
    script = """
import sys, json, importlib.metadata
sys.path.insert(0, sys.argv[1])
import kortravelcommon
import kortravelcommon.daemon_pool
import kortravelcommon.dagster_webserver
import kortravelcommon.dagster_ops  # dev3 실행 상태·제어 계약 — stdlib만 쓴다
import kortravelcommon.heartbeat  # dev6 heartbeat 래퍼 — stdlib만 쓴다
distribution = importlib.metadata.distribution("kor-travel-common")
assert distribution.version == "1.19.1"
assert len([e for e in distribution.entry_points if e.name == "kor-travel-dagster-daemon"]) == 1
assert len([e for e in distribution.entry_points if e.name == "kor-travel-dagster-webserver"]) == 1
assert not any(n == "dagster" or n.startswith("dagster.") for n in sys.modules)
assert "sqlalchemy" not in sys.modules and "psycopg2" not in sys.modules
assert ".whl/" in kortravelcommon.__file__
print(json.dumps({"lazy": True}))
"""
    result = subprocess.run(
        [sys.executable, "-I", "-B", "-c", script, str(_WHEEL)],
        env={"PATH": os.defpath, "PYTHONDONTWRITEBYTECODE": "1"},
        check=True, capture_output=True, text=True,
    )
    assert json.loads(result.stdout) == {"lazy": True}


def _requirements(text: str) -> dict[str, dict[str, object]]:
    result: dict[str, dict[str, object]] = {}
    current = ""
    for line in text.splitlines():
        match = re.match(r"^([A-Za-z0-9_.-]+)==(\S+)", line)
        if match:
            current = match[1].lower().replace("_", "-")
            result[current] = {"version": match[2], "hashes": []}
        elif "--hash=sha256:" in line:
            hashes = result[current]["hashes"]
            assert isinstance(hashes, list)
            hashes.extend(re.findall(r"--hash=sha256:([0-9a-f]{64})", line))
    for row in result.values():
        hashes = row["hashes"]
        assert isinstance(hashes, list)
        row["hashes"] = sorted(hashes)
    return result


def test_only_common_is_added_to_the_reviewed_runtime_lock() -> None:
    requirements = _requirements((_IMAGE / "requirements.txt").read_text())
    common = requirements.pop("kor-travel-common")
    proof = json.loads((_VENDOR / "common-source.json").read_text())
    assert common == {"version": "1.19.1", "hashes": [proof["wheel_sha256"]]}
    assert len(requirements) == 71
    encoded = json.dumps(requirements, sort_keys=True, separators=(",", ":")).encode()
    assert hashlib.sha256(encoded).hexdigest() == _RUNTIME_MAP_SHA
    dockerfile = (_IMAGE / "Dockerfile").read_text()
    assert "COPY vendor/" + _WHEEL.name + " /tmp/common-wheels/" + _WHEEL.name in dockerfile
    assert "--find-links /tmp/common-wheels" in dockerfile
    assert "--no-deps --require-hashes --only-binary=:all: --compile" in dockerfile


def test_only_daemon_uses_same_dsn_wrapper_after_original_guard() -> None:
    compose = yaml.safe_load((_ROOT / "docker-compose.yml").read_text())
    services = compose["services"]
    daemon = services["kor-travel-dagster-daemon"]
    environment = daemon["environment"]
    dedicated = "KOR_TRAVEL_DAGSTER_DAEMON_POSTGRES_URL"
    shared = "KOR_TRAVEL_DAGSTER_SHARED_PG_URL"
    assert environment[dedicated] == environment[shared]
    assert [name for name, service in services.items()
            if dedicated in (service.get("environment") or {})] == ["kor-travel-dagster-daemon"]
    command = daemon["command"]
    assert command[:2] == ["sh", "-ec"] and 'exec "$$@"' in command[2]
    assert "DagsterInstance" in command[2]
    assert command[3:] == [
        "sh", "kor-travel-dagster-daemon", "run", "-w",
        "/opt/dagster/dagster_home/workspace.yaml",
    ]
    probe = daemon["healthcheck"]
    assert (probe["interval"], probe["start_interval"], probe["timeout"],
            probe["retries"], probe["start_period"]) == ("360s", "45s", "60s", 2, "90s")
    assert "os.execvp('dagster-daemon', ['dagster-daemon', 'liveness-check'])" in (
        probe["test"][probe["test"].index("-c") + 1]
    )
    assert all("kor-travel-dagster-daemon" not in services[name]["command"]
               for name in ("kor-travel-dagster-webserver", "kor-travel-dagster-storage-migrate"))


def test_webserver_uses_official_alias_after_the_unchanged_storage_guard() -> None:
    services = yaml.safe_load((_ROOT / "docker-compose.yml").read_text())["services"]
    web = services["kor-travel-dagster-webserver"]
    daemon = services["kor-travel-dagster-daemon"]
    assert web["command"][:4] == daemon["command"][:4]
    assert web["command"][3:] == [
        "sh", "kor-travel-dagster-webserver", "-h", "127.0.0.1",
        "-p", "$"+"{KOR_TRAVEL_DAGSTER_WEBSERVER_PORT:-11002}",
        "-w", "/opt/dagster/dagster_home/workspace.yaml",
    ]
    assert "KOR_TRAVEL_DAGSTER_DAEMON_POSTGRES_URL" not in web["environment"]
    assert services["kor-travel-dagster-storage-migrate"]["command"] == [
        "/usr/local/bin/kor-travel-dagster-storage-migrate"
    ]
    assert {services[name]["image"] for name in (
        "kor-travel-dagster-webserver", "kor-travel-dagster-daemon",
        "kor-travel-dagster-storage-migrate",
    )} == {web["image"]}


def test_workspace_refresh_option_is_daemon_only_and_default_is_unoptimized() -> None:
    services = yaml.safe_load((_ROOT / "docker-compose.yml").read_text())["services"]
    key = "KOR_TRAVEL_DAGSTER_WORKSPACE_RELOAD_SECONDS"
    assert [name for name, service in services.items()
            if key in (service.get("environment") or {})] == ["kor-travel-dagster-daemon"]
    # `-`는 미설정만 기본60으로 처리한다. 명시 빈 문자열을 `:-`로 숨기지 않는다.
    assert services["kor-travel-dagster-daemon"]["environment"][key] == "${"+key+"-60}"


_POOL_ENV = {
    "KOR_TRAVEL_DAGSTER_DAEMON_POOL_SIZE": "4",
    "KOR_TRAVEL_DAGSTER_DAEMON_POOL_MAX_OVERFLOW": "4",
    "KOR_TRAVEL_DAGSTER_DAEMON_POOL_TIMEOUT_SECONDS": "10",
}
_PRE_PING = "KOR_TRAVEL_DAGSTER_WEBSERVER_POOL_PRE_PING"


def test_daemon_pool_env_is_daemon_only_with_the_common_defaults() -> None:
    """dev2 연결 풀 크기·대기 env는 daemon에만 렌더하고 기본값은 Common 기본(4·4·10초)이다.

    빈 값은 유효한 값이 없으므로 `:-` 보간 — 미설정·빈 값 모두 기본값이다(reload의 `-`와 다르다, 적대 리뷰 B-2).
    """

    services = yaml.safe_load((_ROOT / "docker-compose.yml").read_text())["services"]
    for key, default in _POOL_ENV.items():
        assert [name for name, service in services.items()
                if key in (service.get("environment") or {})] == ["kor-travel-dagster-daemon"]
        assert services["kor-travel-dagster-daemon"]["environment"][key] == "${" + key + ":-" + default + "}"


def test_webserver_pre_ping_is_webserver_only_and_on_by_default() -> None:
    """소유자 기본 켬(2026-11-24). `0`이면 원 동작 — daemon·migrate·code-server에는 렌더하지 않는다."""

    services = yaml.safe_load((_ROOT / "docker-compose.yml").read_text())["services"]
    assert [name for name, service in services.items()
            if _PRE_PING in (service.get("environment") or {})] == ["kor-travel-dagster-webserver"]
    assert services["kor-travel-dagster-webserver"]["environment"][_PRE_PING] == "${" + _PRE_PING + ":-1}"


def test_the_rendered_env_names_are_the_ones_the_vendored_wheel_reads() -> None:
    """Manager가 렌더하는 이름이 vendor wheel 원문의 상수와 같다 — 오타면 Common 기본값으로 조용히 돈다."""

    with zipfile.ZipFile(_WHEEL) as wheel:
        daemon = wheel.read("kortravelcommon/daemon_pool.py").decode()
        web = wheel.read("kortravelcommon/dagster_webserver.py").decode()
    for key in _POOL_ENV:
        assert f'"{key}"' in daemon, key
    assert f'PRE_PING_ENV = "{_PRE_PING}"' in web


@pytest.mark.parametrize("raw,expected", [(None, [60, 300]), ("60", [60, 300]),
                                          ("180", [180, 420]), ("", None), ("240", None)])
@pytest.mark.parametrize("exit_during_profile", [False, True])
def test_vendored_workspace_profile_preserves_grace_and_restores_on_exit(
    raw, expected, exit_during_profile,
) -> None:
    # CI는 Dagster를 설치하지 않는다. SDK 두 상수만 대역으로 주고 실제 wheel 원문을 실행한다.
    # 실제 SDK/CLI/신호 통합은 Common44 검증과 소비자 격리 gate에서 별도로 확인한다.
    script = """
import json, os, sys, types
sys.path.insert(0, sys.argv[1])
from kortravelcommon.daemon_pool import _workspace_refresh_profile, DaemonPoolConfigurationError
raw = json.loads(sys.argv[2])
key = 'KOR_TRAVEL_DAGSTER_WORKSPACE_RELOAD_SECONDS'
if raw is None:
    os.environ.pop(key, None)
else:
    os.environ[key] = raw
controller = types.SimpleNamespace(RELOAD_WORKSPACE_INTERVAL=60,
                                  DEFAULT_WORKSPACE_FRESHNESS_TOLERANCE=300)
package = types.ModuleType('dagster._daemon')
package.controller = controller
sys.modules['dagster'] = types.ModuleType('dagster')
sys.modules['dagster._daemon'] = package
seen = None
try:
    with _workspace_refresh_profile():
        seen = [controller.RELOAD_WORKSPACE_INTERVAL,
                controller.DEFAULT_WORKSPACE_FRESHNESS_TOLERANCE]
        if sys.argv[3] == 'True':
            raise SystemExit(7)
except DaemonPoolConfigurationError:
    assert seen is None
except SystemExit as exc:
    assert exc.code == 7
assert controller.RELOAD_WORKSPACE_INTERVAL == 60
assert controller.DEFAULT_WORKSPACE_FRESHNESS_TOLERANCE == 300
print(json.dumps(seen))
"""
    result = subprocess.run(
        [sys.executable, "-I", "-B", "-c", script, str(_WHEEL), json.dumps(raw),
         str(exit_during_profile)],
        env={"PATH": os.defpath, "PYTHONDONTWRITEBYTECODE": "1"},
        check=True, capture_output=True, text=True, timeout=15,
    )
    assert json.loads(result.stdout) == expected
    if expected:
        assert expected[1] - expected[0] == 240


#: backend와 backup 사본의 제작 커밋은 별도로 고정한다. host의 해당 파일과 내용이 같아야 한다.
_COPIES_COMMON = "0f3f06167fe9ce615b285f4fdee28658be0128ca"
_COPIES_AHEAD_OF_WHEEL: set[str] = set()


def test_common_copy_pins_match_the_vendored_wheel_proof() -> None:
    """backend `services/_common/·_common_backup/` 사본은 알려진 차이만 빼고 host wheel 증명의 원본 해시와 같아야 한다.

    두 곳(사본 `_SHA256`, `common-source.json` `package_files`)이 같은 사실을 따로 적으므로 여기서 결박한다
    (AGENTS.md 15). 사본의 `context.py`·`request_id.py`는 원본 `ops/` 아래 파일이다.
    """
    from kor_travel_docker_manager.services import _common, _common_backup

    proof = json.loads((_VENDOR / "common-source.json").read_text())
    ahead = set()
    for suffix, module in (("", _common), (".backup", _common_backup)):
        manifest = json.loads((_ROOT / f"kor-travel-common{suffix}.vendored.json").read_text())
        assert manifest["common_commit"] == _COPIES_COMMON
        prefix = f"backend/src/{module.__name__.replace('.', '/')}/"
        copies = [c for c in manifest["copies"] if c["path"].startswith(prefix)]
        assert module._SHA256 == {
            c["path"].removeprefix(prefix): c["sha256"] for c in copies
        }
        for copy in copies:
            source = copy["source"].split("/src/")[1]
            if proof["package_files"][source] != copy["sha256"]:
                ahead.add(Path(source).name)
    assert ahead == _COPIES_AHEAD_OF_WHEEL


def test_host_wrappers_and_plugins_preserve_the_reviewed_runtime() -> None:
    """1.12.0의 다섯 실행 모듈과 같아야 한다. 변경 때는 풀과 실행 경로를 다시 검토한다."""
    modules = (
        "__init__", "daemon_pool", "dagster_webserver",
        "_daemon_pool_plugin", "_webserver_pool_plugin",
    )
    with zipfile.ZipFile(_WHEEL) as wheel:
        hashes = b"".join(
            hashlib.sha256(wheel.read(f"kortravelcommon/{name}.py")).digest()
            for name in modules
        )
    assert hashlib.sha256(hashes).hexdigest() == "84396d48edf197f442ab234b9c2d3db504c8cbf5b24380d5f5dbfb3436ea20d2"
    assert sorted(_VENDOR.glob("*.whl")) == [_WHEEL]
    assert "kor-travel-common==1.19.1" in (_IMAGE / "requirements.in").read_text().splitlines()
