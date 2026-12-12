"""읽기 전용 Prometheus 질의 gateway를 실제 nginx 컨테이너로 돌려 본다(ADR-73).

compose `kor-travel-prometheus-query-gateway`의 **그 entrypoint·이미지·설정 파일**을 그대로 쓰고(`--network none`), upstream
Prometheus 자리에는 같은 컨테이너 안의 busybox httpd를 둔다. Docker가 없으면 건너뛴다.
"""

from __future__ import annotations

import shutil
import subprocess
import time
import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest
import yaml

_ROOT = Path(__file__).resolve().parents[2]
_SERVICE = "kor-travel-prometheus-query-gateway"
_STUB_PORT = "19090"


def _docker_available() -> bool:
    if shutil.which("docker") is None:
        return False
    try:
        return subprocess.run(["docker", "version"], capture_output=True, timeout=20, check=False).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


pytestmark = pytest.mark.skipif(not _docker_available(), reason="Docker daemon not available")


def _service() -> dict:
    return yaml.safe_load((_ROOT / "docker-compose.yml").read_text(encoding="utf-8"))["services"][_SERVICE]


def _start(allowed: str) -> str:
    service = _service()
    entrypoint = [part.replace("$$", "$") for part in service["entrypoint"]]
    name = f"ktdm-promgw-test-{uuid.uuid4().hex[:10]}"
    template = service["volumes"][0].split(":")[1]
    environment = dict(service["environment"])
    environment.update(PROMETHEUS_PORT=_STUB_PORT, KT_PROM_QUERY_ALLOWED_SOURCES=allowed)
    command = ["docker", "run", "-d", "--rm", "--network", "none", "--name", name, "--user", service["user"],
               "-v", f"{_ROOT / 'config/prometheus/query-gateway.conf'}:{template}:ro"]
    for key, value in environment.items():
        command += ["-e", f"{key}={value}"]
    command += ["--entrypoint", entrypoint[0], service["image"], *entrypoint[1:]]
    subprocess.run(command, check=True, capture_output=True, timeout=300)
    # upstream 자리: 같은 이미지의 nginx 두 번째 프로세스가 어떤 경로든 `stub-ok`로 답한다(이미지에 httpd가 없다).
    stub = (
        "pid /tmp/stub/nginx.pid; error_log stderr warn; events {} http { access_log off; "
        "client_body_temp_path /tmp/stub/cb; proxy_temp_path /tmp/stub/p; fastcgi_temp_path /tmp/stub/f; "
        "uwsgi_temp_path /tmp/stub/u; scgi_temp_path /tmp/stub/s; "
        f"server {{ listen 127.0.0.1:{_STUB_PORT}; location / {{ return 200 'stub-ok'; }} }} }}"
    )
    subprocess.run(
        ["docker", "exec", name, "sh", "-c",
         f"mkdir -p /tmp/stub && printf '%s' \"$0\" > /tmp/stub/nginx.conf && nginx -c /tmp/stub/nginx.conf", stub],
        check=False, capture_output=True, timeout=30,  # 기동을 거부한 gateway(아래 시험)는 이미 없다
    )
    return name


def _get(name: str, path: str, *extra: str) -> tuple[int, str]:
    done = subprocess.run(
        ["docker", "exec", name, "wget", "-S", "-q", "-O", "-", *extra, f"http://127.0.0.1:12107{path}"],
        capture_output=True, text=True, timeout=30, check=False,
    )
    status = 0
    for line in done.stderr.splitlines():
        parts = line.strip().split()
        if len(parts) >= 2 and parts[0].startswith("HTTP/") and parts[1].isdigit():
            status = int(parts[1])
    return status, done.stdout


@pytest.fixture
def gateway() -> Iterator[str]:
    name = _start("127.0.0.1")
    try:
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline and _get(name, "/health")[0] != 204:
            time.sleep(0.3)
        yield name
    finally:
        subprocess.run(["docker", "rm", "-f", name], capture_output=True, timeout=60, check=False)


def test_the_gateway_forwards_queries_and_hides_everything_else(gateway: str) -> None:
    assert _get(gateway, "/health")[0] == 204
    status, body = _get(gateway, "/api/v1/query?query=up")
    assert (status, body.strip()) == (200, "stub-ok")
    # upstream에 같은 이름의 파일이 있어도 gateway가 넘기지 않는다.
    assert _get(gateway, "/api/v1/targets")[0] == 404
    for path in ("/", "/graph", "/-/quit", "/-/reload", "/api/v1/status/config", "/api/v1/series", "/api/v1/admin/tsdb/snapshot"):
        assert _get(gateway, path)[0] == 404, path
    # POST 본문 상한(16 KiB)을 넘으면 upstream에 닿지 않는다.
    assert _get(gateway, "/api/v1/query", "--post-data", "query=" + "x" * 20000)[0] == 413


def test_a_source_outside_the_allow_list_is_refused() -> None:
    name = _start("192.0.2.10")
    try:
        deadline = time.monotonic() + 30
        status = 0
        while time.monotonic() < deadline:
            status = _get(name, "/api/v1/query?query=up")[0]
            if status:
                break
            time.sleep(0.3)
        assert status == 403
    finally:
        subprocess.run(["docker", "rm", "-f", name], capture_output=True, timeout=60, check=False)


def test_an_empty_or_malformed_allow_list_refuses_to_start() -> None:
    for allowed in ("", "all;evil"):
        name = _start(allowed)
        try:
            deadline = time.monotonic() + 20
            running = True
            while time.monotonic() < deadline:
                state = subprocess.run(["docker", "inspect", "-f", "{{.State.Running}}", name],
                                       capture_output=True, text=True, timeout=20, check=False)
                running = state.returncode == 0 and state.stdout.strip() == "true"
                if not running:
                    break
                time.sleep(0.3)
            assert not running, allowed
        finally:
            subprocess.run(["docker", "rm", "-f", name], capture_output=True, timeout=60, check=False)
