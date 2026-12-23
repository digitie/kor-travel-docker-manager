"""재구축 끝에 관리자 로그인 없이 새 PinVi를 확인한다.

관리자 로그인이 분리된 PinVi에는 사람이 정하는 비밀번호뿐이라 배포가 쓸 계정이 없다. 대신 컨테이너 안에서 읽기만 한다.

- Map 연결: API 컨테이너의 `pinvi-deploy-check`가 관리 화면과 같은 함수로 Map을 읽는다. HTTP 주소도 세션도 만들지 않아
  docker를 쓸 수 있는 사람만 부를 수 있다. 실패하면 재구축이 실패한다.
- 관리자 로그인: 로그인 화면, 비밀번호 저장소, API와 웹이 나누는 비밀을 본다. 여기만 틀리면 사용자 화면은 정상이므로 문제를
  돌려주기만 하고 재구축을 실패시키지 않는다.

이 명령이 없는 이미지(되돌린 이미지 포함)는 `c6c_deployment`의 관리자 로그인 smoke로 확인한다. 어느 쪽인지는 이미지로만
정한다. 명령이 있는데 실행하지 못한 것을 "없다"로 보지 않는다. 문구에는 값도 명령의 출력도 싣지 않는다.
"""

from __future__ import annotations

import json
import secrets
import time
from collections.abc import Callable, Mapping
from typing import Any, Final

from kor_travel_docker_manager.services.c6c_deployment import (
    HttpProbeResponse,
    _cookie_opener,
    _session_request,
)
from kor_travel_docker_manager.services.errors import DeploymentContractError
from kor_travel_docker_manager.services.ui_password_store import Docker, UiPasswordError

COMMAND: Final = "pinvi-deploy-check"
COMMAND_FILE: Final = "/app/app/commands/deploy_check.py"
#: 저장소에 없는 아이디. 로그인 기록에 이 이름의 실패가 한 건 남고, 사람 계정의 실패 횟수는 늘지 않는다.
PROBE_USERNAME: Final = "deploy-check"

_MAP_FAULTS: Final[Mapping[str, str]] = {
    "map_unreachable": "PinVi가 Map에 연결하지 못했다",
    "map_denied": "Map이 PinVi의 토큰을 거절했다",
    "map_contract": "Map의 응답이 PinVi가 아는 모양이 아니다",
}
_ADMIN_FAULTS: Final[Mapping[str, str]] = {
    "missing": "비어 있다",
    "invalid": "형식이 틀렸다(공백 없는 32~512자)",
    "reused": "다른 설정과 값이 같다",
}
#: 공용 Dagster와 Map이 방금 뜬 직후의 연결 실패만 다시 본다. 명령 한 번은 50초쯤에서 스스로 끝난다.
_RETRY_WAITS: Final = (5.0, 10.0, 20.0, 30.0)
_RETRY_BUDGET_SECONDS: Final = 180.0
# 웹 컨테이너가 가진 비밀로 API의 내부 주소에 빈 객체를 보낸다. 비밀을 먼저 보므로 맞으면 422, 틀리면 404고 바뀌는 것은 없다.
_SECRET_PROBE: Final = """
const env=(name)=>(process.env[name]||"").trim();
fetch(new URL("/admin/internal/accounts",env("PINVI_API_INTERNAL_URL")||"http://127.0.0.1:12801"),{method:"PUT",body:"{}",
  headers:{"content-type":"application/json","x-pinvi-admin-proxy-secret":env("PINVI_ADMIN_PROXY_SECRET")},
  redirect:"error",signal:AbortSignal.timeout(10000)}).then((reply)=>console.log(reply.status),()=>console.log(0));
"""


def has_command(image: str, docker: Docker | None = None) -> bool:
    """API 이미지에 읽기 명령이 있는가. 확인하지 못하면 예외다."""

    try:
        code = (docker or Docker()).call(
            "run", "--rm", "--network", "none", "--log-driver", "none", "--pull", "never", "--entrypoint", "/bin/sh", image,
            "-c", '[ -f "$1" ] || exit 3', "sh", COMMAND_FILE,
        ).returncode
    except UiPasswordError as exc:
        raise DeploymentContractError(f"PinVi API image could not be inspected: {exc}") from None
    if code not in {0, 3}:
        raise DeploymentContractError("PinVi API image could not be inspected for its deploy check command")
    return code == 0


class PinviDeployCheck:
    """한 번의 재구축에서 쓰는 확인. `read_map`을 먼저, `admin_login_problems`를 웹이 뜬 뒤에 부른다."""

    def __init__(self, *, api_container: str, web_container: str, docker: Docker | None = None,
                 sleep: Callable[[float], None] = time.sleep) -> None:
        self._api, self._web, self._docker, self._sleep = api_container, web_container, docker or Docker(), sleep
        self._admin_fault: str | None = None

    def read_map(self) -> Mapping[str, Any]:
        """`{"etl_summary": …, "provider_sync": …}`. 모양은 호출자가 본다."""

        deadline = time.monotonic() + _RETRY_BUDGET_SECONDS
        for wait in (*_RETRY_WAITS, None):
            try:
                done = self._docker.call("exec", self._api, COMMAND)
            except UiPasswordError as exc:
                raise DeploymentContractError(f"PinVi deploy check could not run: {exc}") from None
            try:
                value = json.loads(done.stdout)
            except ValueError:
                value = None
            if not isinstance(value, dict) or done.returncode not in {0, 3}:
                raise DeploymentContractError(f"PinVi deploy check could not run (exit {done.returncode})")
            fault = value.get("admin_login")
            self._admin_fault = fault if fault is None or fault in _ADMIN_FAULTS else "unknown"
            if done.returncode == 0:
                return value
            reason = str(value.get("fault"))
            if reason != "map_unreachable" or wait is None or time.monotonic() + wait > deadline:
                break
            self._sleep(wait)
        raise DeploymentContractError(
            f"PinVi deploy check failed: {_MAP_FAULTS.get(reason, 'Map을 읽지 못했다')}"
        )

    def admin_login_problems(self, *, api_url: str, web_url: str) -> list[str]:
        """관리자 로그인에서 고칠 것. 확인하지 못한 것도 문제로 돌려준다. 예외를 내지 않는다."""

        checks: tuple[tuple[str, Callable[[], str | None]], ...] = (
            ("API의 관리자 설정", lambda: self._settings(api_url)),
            ("API와 웹의 비밀", self._shared_secret),
            ("로그인 화면", lambda: self._page(web_url)),
            ("로그인", lambda: self._login(web_url)),
        )
        found: list[str] = []
        for name, check in checks:
            try:
                problem = check()
            except (DeploymentContractError, UiPasswordError):
                problem = f"{name}: 응답이 없어 확인하지 못했다"
            if problem is not None:
                found.append(problem)
        return found

    def _settings(self, api_url: str) -> str | None:
        answer = _request("GET", f"{api_url}/health/admin-login")
        if answer.status == 200 and self._admin_fault is None:
            return None
        if answer.status in {200, 503}:
            return f"API의 PINVI_ADMIN_PROXY_SECRET: {_ADMIN_FAULTS.get(str(self._admin_fault), '설정이 틀렸다')}"
        return f"API의 관리자 로그인 상태를 확인하지 못했다(HTTP {answer.status})"

    def _shared_secret(self) -> str | None:
        done = self._docker.call("exec", self._web, "node", "-e", _SECRET_PROBE)
        status = done.stdout.decode("ascii", "replace").strip() if done.returncode == 0 else ""
        if status == "422" or (status == "503" and self._admin_fault is not None):
            return None  # 503은 API 쪽 설정이고 `_settings`가 이미 말했다.
        if status == "404":
            return "API와 웹의 PINVI_ADMIN_PROXY_SECRET이 다르다. 둘을 함께 다시 만든다"
        return f"API와 웹의 비밀이 같은지 확인하지 못했다(HTTP {status or '없음'})"

    @staticmethod
    def _page(web_url: str) -> str | None:
        status = _request("GET", f"{web_url}/admin/login").status
        return None if status == 200 else f"로그인 화면이 열리지 않는다(HTTP {status})"

    @staticmethod
    def _login(web_url: str) -> str | None:
        """없는 아이디로 한 번만 로그인해 본다. 실패 제한에 쌓이므로 다시 시도하지 않는다."""

        answer = _request("POST", f"{web_url}/api/auth/login", origin=web_url,
                          body={"username": PROBE_USERNAME, "password": secrets.token_urlsafe(24)})
        error = answer.payload.get("error") if isinstance(answer.payload, Mapping) else None
        if answer.status == 401:
            return None
        if answer.status == 503 and error == "AUTH_MISCONFIGURED":
            return "웹의 세션 비밀이나 처음 비밀번호 해시가 틀렸다"
        if answer.status == 503:
            return "웹이 비밀번호 저장소를 읽지 못한다"
        if answer.status == 200:
            return "없는 아이디로 로그인된다. 관리 화면을 닫고 바로 확인한다"
        return f"로그인이 틀린 비밀번호를 가려내는지 확인하지 못했다(HTTP {answer.status})"


def _request(method: str, url: str, *, origin: str | None = None, body: Mapping[str, str] | None = None) -> HttpProbeResponse:
    headers = {} if origin is None else {"Origin": origin, "Content-Type": "application/json"}
    return _session_request(
        _cookie_opener(follow_redirects=False), url, method=method, headers=headers,
        body=None if body is None else json.dumps(body).encode(), read_error_body=True,
    )
