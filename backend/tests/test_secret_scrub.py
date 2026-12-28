"""실패 출력 스크러버 하나(ADR-51 잃는 보장 G) — 규칙과, 심은 비밀이 실패 출력 어디에도 없는지.

CLI는 `main()`을 그대로 부른다. 명령 처리기가 여러 종류의 예외를 던지게 하고 stdout·stderr 전부에서
심은 값을 찾는다 — 규칙 목록을 흉내 내지 않고 출력이라는 효과를 본다.
"""

from __future__ import annotations

import subprocess
from pathlib import Path
from unittest.mock import patch

import pytest
import yaml

from kor_travel_docker_manager import cli
from kor_travel_docker_manager.services.errors import DeploymentContractError
from kor_travel_docker_manager.services.secret_scrub import (
    REDACTED,
    redact_secret_text,
    scrub_failure_text,
)

_ENV_TOKEN = "planted-token-9f3c71a2"
_ENV_SERVICE_KEY = "planted-svc-key-5d18e0b4"
#: PinVi 예약 알림 planner 공유 키 — 이름이 TOKEN·SECRET·API_KEY 어디에도 걸리지 않는다(`PLANNER_KEY` 조각).
_ENV_PLANNER_KEY = "planted-planner-key-3e9b42c1"
_PROCESS_SECRET = "planted-process-secret-77aa"
_SQL_SECRET = "pa'ss-planted-42"


@pytest.fixture()
def planted(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    env_file = tmp_path / ".env"
    env_file.write_text(
        f"KOR_TRAVEL_MAP_API_SERVICE_TOKEN={_ENV_TOKEN}\n"
        f"KOR_TRAVEL_MAP_DATA_GO_KR_SERVICE_KEY={_ENV_SERVICE_KEY}\n"
        f"PINVI_TELEGRAM_PLANNER_KEY={_ENV_PLANNER_KEY}\n"
        f'KTDM_C6C_PINVI_ADMIN_PASSWORD="{_SQL_SECRET}"\n'
        "KOR_TRAVEL_GEO_PUBLIC_API_KEY_CACHE_TTL_S=30\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("KOR_TRAVEL_DOCKER_MANAGER_ENV_FILE", str(env_file))
    monkeypatch.setenv("KTDM_LAUNCHER_SECRET", _PROCESS_SECRET)
    return env_file


_SECRETS = (
    _ENV_TOKEN, _ENV_SERVICE_KEY, _ENV_PLANNER_KEY, _PROCESS_SECRET, _SQL_SECRET, _SQL_SECRET.replace("'", "''")
)


def _assert_scrubbed(output: str) -> None:
    for secret in _SECRETS:
        assert secret not in output, secret


# --------------------------------------------------------------------------- 규칙


def test_the_rules(planted: Path) -> None:
    text = (
        f"token {_ENV_TOKEN} key {_ENV_SERVICE_KEY} planner {_ENV_PLANNER_KEY} env {_PROCESS_SECRET} "
        f"sql PASSWORD '{_SQL_SECRET.replace(chr(39), chr(39) * 2)}' "
        "dsn postgresql://ktm:dsn-pass-1234@127.0.0.1:12700/db ttl=30"
    )

    scrubbed = scrub_failure_text(text, planted)

    _assert_scrubbed(scrubbed)
    assert "dsn-pass-1234" not in scrubbed
    assert "postgresql://ktm:<redacted>@127.0.0.1:12700/db" in scrubbed
    # 4자 미만 값은 가리지 않는다 — `ttl=30`이 `ttl=<redacted>`가 되면 원인 문구가 망가진다.
    assert "ttl=30" in scrubbed


def test_longer_secrets_are_replaced_first() -> None:
    environment = {"A_TOKEN": "abcd", "B_TOKEN": "abcdefgh"}

    assert redact_secret_text("x abcdefgh y", environment) == f"x {REDACTED} y"


def test_extra_values_are_scrubbed_too() -> None:
    assert redact_secret_text("run secret-xyz-123", {}, ("secret-xyz-123",)) == f"run {REDACTED}"


def test_an_unreadable_env_withholds_the_text(tmp_path: Path) -> None:
    unreadable = tmp_path / ".env"
    unreadable.write_bytes(b"KOR_TRAVEL_MAP_API_SERVICE_TOKEN=\xff\xfe\n")

    scrubbed = scrub_failure_text(f"cause {_ENV_TOKEN}", unreadable)

    assert _ENV_TOKEN not in scrubbed
    assert "withheld" in scrubbed


# --------------------------------------------------------------------------- CLI


def _pinvi_pair_failures() -> list[BaseException]:
    chained = DeploymentContractError("outer contract failure")
    chained.__cause__ = RuntimeError(f"inner cause names {_ENV_TOKEN}")
    return [
        DeploymentContractError(f"contract refused; saw {_ENV_SERVICE_KEY}"),
        ValueError(f"bad value {_PROCESS_SECRET}"),
        OSError(f"cannot open {_ENV_TOKEN}"),
        subprocess.TimeoutExpired(cmd=["psql", f"PASSWORD '{_SQL_SECRET}'"], timeout=5),
        yaml.MarkedYAMLError(problem=f"bad yaml near {_ENV_SERVICE_KEY}"),
        chained,
    ]


@pytest.mark.parametrize("failure", _pinvi_pair_failures(), ids=lambda exc: type(exc).__name__)
@pytest.mark.parametrize("json_output", [False, True])
def test_no_rebuild_failure_output_carries_a_planted_secret(
    planted: Path,
    capsys: pytest.CaptureFixture[str],
    failure: BaseException,
    json_output: bool,
) -> None:
    """재구축이 어떤 예외로 실패하든 원인은 보이고 심은 비밀은 stdout·stderr 어디에도 없다."""

    argv = ["pinvi-pair", "rebuild-pinned", "--confirm", *(["--json"] if json_output else [])]
    with patch.object(cli.compose_service, "rebuild_pinned_runtime", side_effect=failure):
        status = cli.main(argv)

    captured = capsys.readouterr()
    assert status == 2
    _assert_scrubbed(captured.out + captured.err)
    assert type(failure).__name__ in captured.err
    if failure.__cause__ is not None:
        # 예외 체인 전체가 남는다 — 바깥 문구만이 아니라 원인의 문구도(비밀은 가린 채).
        assert f"inner cause names {REDACTED}" in captured.err
    if json_output:
        assert '"status": "failed"' in captured.out


def test_an_unhandled_command_failure_is_scrubbed(
    planted: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """명령 처리기가 잡지 않은 예외도 가린 원문으로 끝난다 — 기본 traceback이 비밀을 싣고 가지 않는다."""

    def broken(_args: object) -> int:
        raise RuntimeError(f"invariant broke near {_ENV_TOKEN}")

    monkeypatch.setattr(cli, "_cmd_targets_list", broken)

    status = cli.main(["targets", "list"])

    captured = capsys.readouterr()
    assert status == 1
    assert "RuntimeError: invariant broke near" in captured.err
    _assert_scrubbed(captured.out + captured.err)


def test_a_targets_config_failure_is_scrubbed(
    planted: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """config 읽기 실패(OSError·YAML)는 한 줄로 끝나되 그 한 줄도 가린다."""

    def broken(_args: object) -> int:
        raise OSError(f"cannot read targets near {_ENV_SERVICE_KEY}")

    monkeypatch.setattr(cli, "_cmd_targets_list", broken)

    with pytest.raises(SystemExit) as exited:
        cli.main(["targets", "list"])

    captured = capsys.readouterr()
    assert exited.value.code == 1
    assert "cannot read targets" in captured.err
    _assert_scrubbed(captured.out + captured.err)


@pytest.mark.parametrize("json_output", [False, True])
def test_compose_process_output_is_scrubbed(
    planted: Path, capsys: pytest.CaptureFixture[str], json_output: bool
) -> None:
    cli._emit_process_result(
        {
            "returncode": 1,
            "stdout": f"started with {_ENV_TOKEN}",
            "stderr": f"error: required variable {_ENV_SERVICE_KEY} is missing",
            "init_results": [{"stderr": f"nested {_PROCESS_SECRET}"}],
        },
        json_output=json_output,
    )

    captured = capsys.readouterr()
    assert f"started with {REDACTED}" in captured.out
    assert f"required variable {REDACTED} is missing" in captured.out + captured.err
    _assert_scrubbed(captured.out + captured.err)


def test_the_minimum_length_is_four() -> None:
    environment = {"SHORT_TOKEN": "abc", "LONG_TOKEN": "wxyz"}

    assert redact_secret_text("abc wxyz", environment) == f"abc {REDACTED}"


def test_nested_structures_keep_their_shape() -> None:
    from kor_travel_docker_manager.services.secret_scrub import redact_structure

    environment = {"A_TOKEN": "s3cret-value"}
    value = {"command": [["docker", "run", "--token=s3cret-value"]], "returncode": 1}

    assert redact_structure(value, environment) == {
        "command": [["docker", "run", f"--token={REDACTED}"]],
        "returncode": 1,
    }


def test_the_frontend_mirror_lists_the_same_key_parts() -> None:
    """UI 사전 검증은 서버 규칙을 흉내 낸다 — 조각 목록이 어긋나면 서버 422를 보고서야 안다."""

    import re

    from kor_travel_docker_manager.services.secret_scrub import SENSITIVE_KEY_PARTS

    source = (
        Path(__file__).resolve().parents[2] / "frontend" / "src" / "lib" / "configValidation.ts"
    ).read_text(encoding="utf-8")
    block = re.search(r"const SENSITIVE_KEY_PARTS = \[(.*?)\];", source, re.DOTALL)
    assert block is not None
    assert tuple(re.findall(r"'([A-Z_]+)'", block.group(1))) == SENSITIVE_KEY_PARTS


#: `*KEY`로 끝나지만 비밀이 아닌 이름 — 값이 플래그라 가리면 실패 출력의 `true`·`false`가 전부 치환된다. 지금은 없다.
_PUBLIC_KEY_NAMES: frozenset[str] = frozenset()


def test_every_compose_key_name_is_sensitive_unless_declared_public() -> None:
    """compose·`.env.example`에 새 `*KEY` 이름이 생기면 가림 규칙에 걸리는지 선언 시점에 본다.

    2026-11-24 `PINVI_TELEGRAM_PLANNER_KEY`가 어느 조각에도 걸리지 않아 Manager inspect env 화면과 실패 출력에 원문이
    나갈 수 있었다. 규칙을 `_KEY` 전체로 넓히지 않았으므로(플래그 값 치환) 이 검사가 **`KEY`·`KEYS` 토큰을 가진 이름**의
    틈을 막는다(`_KEY_ID`·`_KEYS` 포함, `VALKEY`는 토큰이 아니다). 이름에 그런 토큰이 없는 비밀(예: 비밀 원천을 보간하는
    다른 이름)은 이 검사의 범위 밖이다.
    """

    import re

    from kor_travel_docker_manager.services.secret_scrub import is_sensitive_key

    root = Path(__file__).resolve().parents[2]
    text = "\n".join(
        (root / name).read_text(encoding="utf-8") for name in ("docker-compose.yml", ".env.example")
    )
    names = {
        name
        for name in re.findall(r"(?<![A-Za-z0-9_])([A-Z][A-Z0-9_]*[A-Z0-9])(?![A-Za-z0-9_])", text)
        if {"KEY", "KEYS"} & set(name.split("_"))
    }
    assert "PINVI_TELEGRAM_PLANNER_KEY" in names  # 추출이 낡아 아무것도 못 보면 항진이 된다
    assert _PUBLIC_KEY_NAMES <= names, "공개 예외 목록에 없어진 이름이 남아 있다"
    assert sorted(name for name in names - _PUBLIC_KEY_NAMES if not is_sensitive_key(name)) == []


def test_the_planner_key_is_redacted_in_container_inspect_env() -> None:
    """Manager 컨테이너 상세 화면은 inspect env를 이 함수로 거른다 — planner 키 원문이 나가면 안 된다."""

    from kor_travel_docker_manager.services.docker_service import _redact_env_pair

    assert _redact_env_pair("PINVI_PUSH_ENCRYPTION_KEY=fixture") == f"PINVI_PUSH_ENCRYPTION_KEY={REDACTED}"
    assert _redact_env_pair(f"PINVI_TELEGRAM_PLANNER_KEY={_ENV_PLANNER_KEY}") == (
        f"PINVI_TELEGRAM_PLANNER_KEY={REDACTED}"
    )


def test_the_concierge_browser_map_key_is_redacted_in_container_inspect_env() -> None:
    """Concierge UI 지도 키의 새 실행 env 이름(T-212)도 inspect env 화면에서 가린다 — 옛 이름은 `SERVICE_KEY`로 가려졌다."""

    from kor_travel_docker_manager.services.docker_service import _redact_env_pair
    from kor_travel_docker_manager.services.secret_scrub import is_sensitive_key

    assert is_sensitive_key("KTC_VWORLD_BROWSER_KEY")
    assert _redact_env_pair("KTC_VWORLD_BROWSER_KEY=planted-browser-key-7c1d") == (
        f"KTC_VWORLD_BROWSER_KEY={REDACTED}"
    )


# --------------------------------------------------------------------------- G-2 적대 리뷰


def test_a_key_set_in_both_process_and_env_file_is_scrubbed_in_both_forms(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """compose는 프로세스 환경을, 스크러버는 `.env`를 앞세웠다 — 둘이 다르면 한쪽이 빠져나갔다."""

    env_file = tmp_path / ".env"
    env_file.write_text("KTDM_DUAL_PASSWORD=env-file-value-1234\n", encoding="utf-8")
    monkeypatch.setenv("KTDM_DUAL_PASSWORD", "process-value-5678")

    scrubbed = scrub_failure_text("saw process-value-5678 and env-file-value-1234", env_file)

    assert "process-value-5678" not in scrubbed
    assert "env-file-value-1234" not in scrubbed


def test_an_env_file_value_is_scrubbed_in_its_raw_uninterpolated_form(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """재구축은 `.env`를 보간하지 않은 원문으로 psql·컨테이너에 넘긴다 — 원문 형태도 가린다."""

    monkeypatch.delenv("KTDM_HOLE", raising=False)
    env_file = tmp_path / ".env"
    env_file.write_text("KTDM_RAW_PASSWORD=pre${KTDM_HOLE}post-9d21\n", encoding="utf-8")

    scrubbed = scrub_failure_text("LINE 1: PASSWORD 'pre${KTDM_HOLE}post-9d21'", env_file)

    assert "post-9d21" not in scrubbed


def test_a_cli_action_contract_error_carrying_a_compose_tail_is_scrubbed(
    planted: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """`ComposeCandidateContractError`는 `ValueError`다 — `action`·`ensure`가 문구를 그대로 찍었다."""

    tail = f"compose candidate resolution failed\n--- stderr ---\ninvalid value {_ENV_TOKEN}"
    with patch.object(
        cli.docker_service, "control_container", side_effect=ValueError(tail)
    ):
        status = cli.main(["action", "kor-travel-map-api", "start"])

    captured = capsys.readouterr()
    assert status == 2
    assert "compose candidate resolution failed" in captured.err
    _assert_scrubbed(captured.out + captured.err)


def test_every_cli_exception_print_goes_through_the_scrubber() -> None:
    """예외 문구를 그대로 찍는 자리가 다시 생기면 새 compose tail이 가리지 않은 채 나간다."""

    source = Path(cli.__file__).read_text(encoding="utf-8")

    assert "print(str(exc)" not in source
    assert '"detail": str(exc)' not in source


@pytest.mark.parametrize(
    "text",
    [
        "${DB_URL:-postgres://u:planted-url-pw@h}",
        "psql -dpostgresql://u:planted-url-pw@h/db",
        "1postgres://u:planted-url-pw@h",
        "connection-string-for-primary-db-postgres://u:planted-url-pw@h",
        "redis://:planted-url-pw@h:6379/0",
    ],
)
def test_url_password_is_redacted_even_when_glued_to_the_scheme(text: str) -> None:
    from kor_travel_docker_manager.services._common.secret_scrub import redact_url_password
    from kor_travel_docker_manager.services.secret_scrub import (
        redact_structure,
        redact_value_credentials,
    )

    assert "planted-url-pw" not in redact_url_password(text)
    assert "planted-url-pw" not in redact_secret_text(text, {})
    assert "planted-url-pw" not in redact_value_credentials(text)
    assert "planted-url-pw" not in str(redact_structure({"k": [text, (text,)]}, {}))


def test_withheld_structure_hides_bytes_and_set_members(tmp_path: Path) -> None:
    from kor_travel_docker_manager.services.secret_scrub import scrub_failure_structure

    unreadable = tmp_path / ".env"
    unreadable.write_bytes(b"KOR_TRAVEL_MAP_API_SERVICE_TOKEN=\xff\xfe\n")  # UTF-8이 아니라 읽지 못한다
    out = scrub_failure_structure(
        {"a": b"secretbytes", "s": {"setsecret", ("tuplesecret",)}, "n": 3}, unreadable
    )
    assert "secretbytes" not in str(out) and "setsecret" not in str(out)
    assert "tuplesecret" not in str(out)
    assert out["n"] == 3


def test_place_ai_only_reaches_pinvi_api() -> None:
    compose = Path(__file__).resolve().parents[2] / "docker-compose.yml"
    services = yaml.safe_load(compose.read_text())["services"]
    for suffix, default in (("API_KEY", ""), ("ENABLED", "false"), ("MONTHLY_LIMIT", "300")):
        name = f"PINVI_PLACE_AI_{suffix}"
        assert {
            service: spec["environment"][name]
            for service, spec in services.items()
            if name in (spec.get("environment") or {})
        } == {"pinvi-api": f"${{{name}:-{default}}}"}


def test_place_ai_key_scrubbed(planted: Path) -> None:
    from kor_travel_docker_manager.services.docker_service import _redact_env_pair

    value = "synthetic-place-ai-fixture"
    pair = f"PINVI_PLACE_AI_API_KEY={value}"
    with planted.open("a") as stream:
        stream.write(pair + "\n")
    assert _redact_env_pair(pair) == f"PINVI_PLACE_AI_API_KEY={REDACTED}"
    assert value not in scrub_failure_text(f"upstream failure {value}", planted)
