"""registry connection의 원격 HTTP 응답만 관측한다. Docker 상태/변경 권한은 추정하지 않는다."""

import asyncio
import errno
import re
from collections.abc import Mapping
from typing import Any
from urllib.parse import urlsplit

import httpx

_PROBE_SECONDS = 2.0
_PARALLEL_PROBES = 4
#: 나쁜 순서. 주소가 여럿이면 가장 나쁜 것을 그 항목의 상태로 본다.
_WORST_FIRST = ("unreachable", "refused", "down", "denied", "auth", "up")


def _http_urls(connection: str) -> list[str]:
    if not connection.startswith(("http://", "https://")):
        return []
    return list(dict.fromkeys(re.findall(r"https?://[^\s,;]+", connection)))


def health_url(connection: str, health_path: str | None, health_port: int | None = None) -> str:
    """등록한 상태 주소. 없으면 connection의 주소를 그대로 쓴다. `health_port`가 있으면 connection의 포트 대신 쓴다."""

    urls = _http_urls(connection)
    if health_path is None or not urls:
        return connection
    parsed = urlsplit(urls[0])
    origin = parsed.netloc if health_port is None else f"{re.sub(r':[0-9]*$', '', parsed.netloc)}:{health_port}"
    return f"{parsed.scheme}://{origin}{health_path}"


def readiness_urls(specs: Mapping[str, Mapping[str, Any]]) -> dict[str, str]:
    """이 서버에서 부를 준비 상태 주소(`ready_path`). 앱의 자기 포트를 loopback으로 부르므로 gateway(`health_port`)를 지나지 않는다."""

    return {
        name: f"http://127.0.0.1:{urlsplit(_http_urls(str(spec['connection']))[0]).port}{spec['ready_path']}"
        for name, spec in specs.items() if spec.get("ready_path")
    }


async def probe_readiness(specs: Mapping[str, Mapping[str, Any]]) -> dict[str, bool]:
    """준비됐다고 답한 앱만 `True`다. 503, 시간 초과, 없는 주소는 모두 `False`다."""

    states = await _probe_connections(readiness_urls(specs))
    return {name: state == "up" for name, state in states.items()}


def _refused(error: BaseException | None) -> bool:
    """서버까지 갔지만 그 포트가 거절했는가. httpx는 원래 오류를 `__cause__`나 `__context__`에 둔다."""

    seen: set[int] = set()
    while error is not None and id(error) not in seen:
        seen.add(id(error))
        if isinstance(error, OSError) and error.errno == errno.ECONNREFUSED:
            return True
        error = error.__cause__ or error.__context__
    return False


def _response_state(status_code: int) -> str:
    if 200 <= status_code < 400:
        return "up"
    # 401과 403은 앱이 답한 것이다. 403은 접근 규칙이 막은 것이라 로그인 요구와 나눈다.
    # 없는 주소(404)는 등록이 틀렸을 수 있어 정상으로 보지 않는다.
    return {401: "auth", 403: "denied"}.get(status_code, "down")


def registered_state(state: str, health_path: str | None) -> str:
    """등록한 상태 주소는 로그인 없이 열려야 한다. 거기서 로그인을 요구하면 접근 규칙이 바뀐 것이라 `denied`다."""

    return "denied" if health_path is not None and state == "auth" else state


async def _probe_connections(
    connections: Mapping[str, str], *, timeout_seconds: float = _PROBE_SECONDS,
    transport: httpx.AsyncBaseTransport | None = None,
) -> dict[str, str]:
    limiter = asyncio.Semaphore(_PARALLEL_PROBES)
    endpoints = {name: _http_urls(connection) for name, connection in connections.items()}

    # client를 만들 때 인증서 묶음을 읽느라 event loop가 멈춘다. http 주소만 부를 때는 쓸 일이 없으므로 읽지 않는다.
    secure = any(url.startswith("https://") for urls in endpoints.values() for url in urls)
    async with httpx.AsyncClient(
        timeout=timeout_seconds, follow_redirects=False, trust_env=False,
        verify=secure,
        limits=httpx.Limits(max_connections=_PARALLEL_PROBES), transport=transport,
    ) as client:
        async def probe(url: str) -> str:
            async with limiter:
                try:
                    parsed = urlsplit(url)
                    if parsed.username is not None or parsed.password is not None:
                        return "unreachable"
                    # body를 읽지 않고 header만 관측한다. 느린 header도 socket 연산별
                    # timeout을 연장하며 무한 대기하지 않도록 전체 예산으로 감싼다.
                    async with asyncio.timeout(timeout_seconds), client.stream("GET", url) as response:
                        return _response_state(response.status_code)
                except (TimeoutError, httpx.HTTPError, ValueError) as exc:
                    # raw 예외에는 URL/인증값이 있을 수 있으므로 응답·로그에 복사하지 않는다.
                    return "refused" if _refused(exc) else "unreachable"

        urls = list(dict.fromkeys(url for values in endpoints.values() for url in values))
        values = await asyncio.gather(*(probe(url) for url in urls))
        observations = dict(zip(urls, values, strict=True))
    return {
        name: (
            min((observations[url] for url in urls), key=_WORST_FIRST.index) if urls else "remote"
        )
        for name, urls in endpoints.items()
    }


def probe_remote_connections(connections: Mapping[str, str]) -> dict[str, str]:
    """동기 상태 수집 worker에서 한 snapshot을 최대 4개씩 관측한다. 재시도/redirect/body는 없다."""
    if not connections:
        return {}
    return asyncio.run(_probe_connections(connections))
