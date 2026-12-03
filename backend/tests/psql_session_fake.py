"""plane watchdog storage 테스트용 가짜 psql 세션.

`StorageClient`는 오래 사는 psql 세션(`PsqlSession`)으로 질의한다. 테스트는 질의 하나마다 `runner(argv, input=script)`가
`CompletedProcess`를 돌려주는 옛 모양으로 응답을 적는다 — 이 helper가 그 runner를 세션 factory로 감싼다. 실제
`PsqlSession`의 framing·오류 처리는 `test_plane_watchdog_psql_session.py`가 진짜 프로세스로 본다.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any


def runner_client(pr: Any, runner: Callable[..., Any], *, timeout: int = 7, sessions: list | None = None) -> Any:
    class Session:
        def __init__(self, argv):
            self.argv = tuple(argv)
            self.closed = False
            if sessions is not None:
                sessions.append(self)

        def alive(self) -> bool:
            return not self.closed

        def run(self, script: str, *, timeout: float) -> str:
            completed = runner(list(self.argv), input=script)
            if completed.returncode:
                self.closed = True
                tail = (completed.stderr or "").strip().splitlines()[-1:] or ["(stderr 없음)"]
                error = pr.SessionLost if completed.returncode == 2 else pr.ProbeError
                raise error(f"storage 질의 실패(exit {completed.returncode}): {tail[0][:300]}")
            return completed.stdout

        def close(self) -> None:
            self.closed = True

    return pr.StorageClient(statement_timeout_seconds=timeout, session_factory=Session)
