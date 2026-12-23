"""여행 장소 조사 자격의 분리, 런타임 배선과 진단 출력 가림을 검증한다."""

import hashlib
import json
from dataclasses import replace
from pathlib import Path

import pytest
import yaml
from test_c6c_cancel_probe_resume import _rehearsal_environment
from test_f1d_compose_contract import _valid_runtime_configs

from kor_travel_docker_manager import cli
from kor_travel_docker_manager.api.routes import _config_failure_detail
from kor_travel_docker_manager.services import c6c_deployment as c6c
from kor_travel_docker_manager.services.docker_service import _redact_env_pair
from kor_travel_docker_manager.services.secret_scrub import REDACTED, scrub_failure_text

_RAW = "PINVI_KOR_TRAVEL_MAP_AI_RESEARCH_TOKEN"
_DIGEST = "KOR_TRAVEL_MAP_API_PINVI_AI_RESEARCH_TOKEN_SHA256"
_KEY = "KOR_TRAVEL_MAP_PLACE_RESEARCH_API_KEY"
_ENABLED = "KOR_TRAVEL_MAP_API_AI_RESEARCH_WORKER_ENABLED"
_TOKEN = "test-place-research-request-" + "x" * 16
_SHA = hashlib.sha256(_TOKEN.encode()).hexdigest()
_PROVIDER = "test-place-research-provider-" + "y" * 16
_INPUT = {_RAW: _TOKEN, _KEY: _PROVIDER, _ENABLED: "true"}
_MAP = {_DIGEST: _SHA, _KEY: _PROVIDER, _ENABLED: "true"}


def test_compose_only_grants_each_api_its_own_research_settings():
    path = Path(__file__).resolve().parents[2] / "docker-compose.yml"
    services = yaml.safe_load(path.read_text(encoding="utf-8"))["services"]
    holders = {
        (name, key)
        for name, service in services.items()
        for key in service.get("environment") or {}
        if key in {_RAW, *_MAP}
    }
    assert holders == {("pinvi-api", _RAW)} | {("kor-travel-map-api", key) for key in _MAP}
    for service, key in holders:
        assert key in c6c.contract_locked_env_names(service)


@pytest.mark.parametrize("other", [
    "KOR_TRAVEL_MAP_API_SERVICE_TOKEN", "KOR_TRAVEL_MAP_KOR_TRAVEL_GEO_API_KEY",
    "KOR_TRAVEL_MAP_API_OPS_READ_TOKEN", "PINVI_KOR_TRAVEL_MAP_CURATION_SNAPSHOT_TOKEN",
    "KOR_TRAVEL_MAP_UI_SESSION_SECRET", "KOR_TRAVEL_MAP_ADMIN_FEATURE_CREATE_TOKEN",
])
@pytest.mark.parametrize("credential", [_RAW, _KEY])
def test_existing_credentials_cannot_be_reused(credential, other):
    env = {**_rehearsal_environment(), **_INPUT}
    env[credential] = env[other]
    with pytest.raises(c6c.DeploymentContractError, match=credential) as exc:
        c6c.load_c6c_deployment_config_from_environment(env)
    assert other in str(exc.value)
    assert env[other] not in str(exc.value)


@pytest.mark.parametrize("other", [
    "KOR_TRAVEL_MAP_API_OPS_LOGS_TOKEN",
    "PINVI_KOR_TRAVEL_TRANSPORT_SERVICE_TOKEN",
    "PINVI_KOR_TRAVEL_FOREST_SERVICE_TOKEN",
    "KT_OPS_LIVE_TICKET_SECRET_MAP",
    "RUSTFS_SECRET_KEY",
])
@pytest.mark.parametrize("credential", [_RAW, _KEY])
def test_research_cannot_reuse_sensitive_values_shared_with_other_services(credential, other):
    env = {**_INPUT, other: _INPUT[credential]}
    with pytest.raises(c6c.DeploymentContractError, match=credential):
        c6c.derive_curation_service_principal_environment(env)


def test_provider_key_must_be_independent_even_before_activation():
    principals = [{"token_sha256": hashlib.sha256(_PROVIDER.encode()).hexdigest()}]
    with pytest.raises(c6c.DeploymentContractError, match=_KEY):
        c6c.derive_curation_service_principal_environment({
            _KEY: _PROVIDER,
            "KOR_TRAVEL_MAP_API_CACHE_TARGET_SERVICE_PRINCIPALS": json.dumps(principals),
        })


@pytest.mark.parametrize(("updates", "name"), [
    ({_RAW: "short"}, _RAW),
    ({_RAW: "", _DIGEST: _SHA}, _DIGEST),
    ({_DIGEST: "0" * 64}, _DIGEST),
    ({_KEY: _TOKEN}, _RAW),
    ({_KEY: _SHA}, _KEY),
    ({_KEY: "invalid key"}, _KEY),
    ({_KEY: ""}, _KEY),
    ({_RAW: ""}, _RAW),
    ({_ENABLED: "yes"}, _ENABLED),
])
def test_invalid_research_configuration_identifies_the_setting_without_values(updates, name):
    with pytest.raises(c6c.DeploymentContractError, match=name) as exc:
        c6c.derive_curation_service_principal_environment({**_INPUT, **updates})
    for text in ("admin Feature read", _TOKEN, _SHA, _PROVIDER):
        assert text not in str(exc.value)


def _runtime(config):
    runtime = _valid_runtime_configs(config)
    runtime[config.pinvi_container]["Env"].append(f"{_RAW}={_TOKEN}")
    runtime[config.map_container]["Env"].extend(f"{k}={v}" for k, v in _MAP.items())
    return runtime


@pytest.fixture
def config():
    return c6c.load_c6c_deployment_config_from_environment({**_rehearsal_environment(), **_INPUT})


@pytest.mark.parametrize("key", [_RAW, *_MAP])
def test_enabled_runtime_requires_exact_holders(config, key):
    runtime = _runtime(config)
    c6c.validate_runtime_secret_isolation(runtime, config)
    holder = config.pinvi_container if key == _RAW else config.map_container
    other = config.map_container if key == _RAW else config.pinvi_container
    entry = next(item for item in runtime[holder]["Env"] if item.startswith(key + "="))
    runtime[other]["Env"].append(entry)
    with pytest.raises(c6c.DeploymentContractError, match="unauthorized"):
        c6c.validate_runtime_secret_isolation(runtime, config)
    runtime[other]["Env"].remove(entry)
    runtime[holder]["Env"].remove(entry)
    with pytest.raises(c6c.DeploymentContractError, match="missing"):
        c6c.validate_runtime_secret_isolation(runtime, config)


def test_runtime_revalidates_provider_key_and_worker_flag(config):
    for key in (config.map_service_token, ""):
        invalid = replace(config, research_key=key)
        runtime = _runtime(invalid)
        env = runtime[invalid.map_container]["Env"]
        env[env.index(f"{_KEY}={_PROVIDER}")] = f"{_KEY}={key}"
        with pytest.raises(c6c.DeploymentContractError, match=_KEY):
            c6c.validate_runtime_secret_isolation(runtime, invalid)


@pytest.mark.parametrize(("field", "value"), [
    ("Env", [f"OTHER={_TOKEN}"]), ("Labels", {"debug": _SHA}), ("Cmd", [_PROVIDER]),
])
def test_misplaced_values_are_rejected_even_without_their_names(config, field, value):
    runtime = _runtime(config)
    ui = runtime[config.map_ui_container]
    if field == "Env":
        ui[field].extend(value)
    else:
        ui[field] = value
    with pytest.raises(c6c.DeploymentContractError, match="leak"):
        c6c.validate_runtime_secret_isolation(runtime, config)
    with pytest.raises(c6c.DeploymentContractError, match="leak"):
        c6c.validate_current_map_ui_auth_runtime(ui, config)


def test_old_runtime_can_omit_disabled_settings_but_cannot_enable_worker():
    config = c6c.load_c6c_deployment_config_from_environment(_rehearsal_environment())
    runtime = _valid_runtime_configs(config)
    c6c.validate_runtime_secret_isolation(runtime, config)
    runtime[config.map_container]["Env"].append(f"{_ENABLED}=true")
    with pytest.raises(c6c.DeploymentContractError, match="wiring"):
        c6c.validate_runtime_secret_isolation(runtime, config)


def test_inspect_and_failure_mask_both_token_sources_and_derived_hashes(config, tmp_path, monkeypatch):
    path = tmp_path / ".env"
    path.write_text(f"{_RAW}={_TOKEN}\n{_KEY}={_PROVIDER}\n", encoding="utf-8")
    override = "override-" + _TOKEN
    monkeypatch.setenv("KOR_TRAVEL_DOCKER_MANAGER_ENV_FILE", str(path))
    monkeypatch.setenv(_RAW, override)
    for name, value in ((_RAW, _TOKEN), (_DIGEST, _SHA), (_KEY, _PROVIDER)):
        assert value not in repr(config)
        assert value not in _redact_env_pair(f"{name}={value}")
    values = [_TOKEN, _SHA, _PROVIDER, override, hashlib.sha256(override.encode()).hexdigest()]
    text = "failure " + " ".join(values)
    expected = "failure " + " ".join([REDACTED] * len(values))
    assert scrub_failure_text(text, path) == expected
    detail = _config_failure_detail({"error": text, "restoration": {"stderr": text}})
    assert detail == {"message": expected, "restoration": {"stderr": expected}}


def test_cli_failure_masks_research_values_without_a_declared_digest(tmp_path, monkeypatch, capsys):
    path = tmp_path / ".env"
    path.write_text(f"{_RAW}={_TOKEN}\n{_KEY}={_PROVIDER}\n", encoding="utf-8")
    monkeypatch.setenv("KOR_TRAVEL_DOCKER_MANAGER_ENV_FILE", str(path))

    def fail(_args):
        raise RuntimeError(f"research failed {_TOKEN} {_SHA} {_PROVIDER}")

    monkeypatch.setattr(cli, "_cmd_targets_list", fail)
    assert cli.main(["targets", "list"]) == 1
    output = capsys.readouterr()
    assert f"research failed {REDACTED} {REDACTED} {REDACTED}" in output.err
    for value in (_TOKEN, _SHA, _PROVIDER):
        assert value not in output.out + output.err


def test_request_token_limit_matches_pinvi():
    derive = c6c.derive_curation_service_principal_environment
    assert derive({_RAW: "x" * 512})[_DIGEST]
    with pytest.raises(c6c.DeploymentContractError, match="512"):
        derive({_RAW: "x" * 513})
