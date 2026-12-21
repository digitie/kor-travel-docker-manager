# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Youn-sok Choi (digitie)
"""앱별 가공이 끝난 OpenAPI 문서를 일정한 형식으로 저장하고 검사한다."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any


def render_openapi(
    schema: dict[str, Any], *, sort_keys: bool = True, trailing_newline: bool = True
) -> str:
    """기본은 키 정렬과 마지막 줄바꿈이다. 기존 계약에 따라 각각 끌 수 있다."""
    content = json.dumps(schema, ensure_ascii=False, indent=2, sort_keys=sort_keys)
    return content + "\n" if trailing_newline else content


def write_openapi(output: Path, content: str) -> None:
    """상위 디렉터리를 준비하고 렌더링 결과를 UTF-8로 저장한다."""
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(content, encoding="utf-8", newline="\n")


def check_openapi(
    output: Path,
    render: Callable[[], str],
    *,
    ignore_outer_whitespace: bool = False,
    missing_message: str | None = None,
    stale_message: str | None = None,
) -> int:
    """파일이 있을 때만 렌더링한다. 파일 누락이나 차이가 있으면 CLI 종료값 1을 준다."""
    try:
        saved = output.read_text(encoding="utf-8")
    except FileNotFoundError:
        print(missing_message or f"OpenAPI file is missing: {output}", file=sys.stderr)
        return 1

    current = render()
    if ignore_outer_whitespace:
        saved, current = saved.strip(), current.strip()
    if saved == current:
        return 0
    print(
        stale_message or f"OpenAPI file is stale: {output}\nRun: python scripts/export_openapi.py",
        file=sys.stderr,
    )
    return 1


def openapi_cli(
    schema: Callable[[], dict[str, Any]],
    default_output: Path,
    argv: Sequence[str] | None = None,
    *,
    description: str | None = None,
    sort_keys: bool = True,
    write_prefix: str = "wrote ",
) -> int:
    """단일 문서 CLI에서 상대 경로는 기본 출력 파일의 디렉터리를 기준으로 해석한다."""
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument(
        "--output", type=Path, default=default_output.name, help="OpenAPI JSON output path."
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Fail if the output file is missing or differs from the generated schema.",
    )
    args = parser.parse_args(argv)
    output = default_output.parent / args.output

    def render() -> str:
        return render_openapi(schema(), sort_keys=sort_keys)

    if args.check:
        return check_openapi(output, render)
    write_openapi(output, render())
    print(f"{write_prefix}{output}")
    return 0
