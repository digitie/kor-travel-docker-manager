"""공개보강 전용 자격의 전달 범위와 교체, 진단 가림을 확인한다."""

import hashlib
from pathlib import Path

import pytest
import yaml
from test_c6c_cancel_probe_resume import _rehearsal_environment
from test_f1d_compose_contract import (
    _bootstrap_candidate,
    _bootstrap_resolved,
    _valid_runtime_configs,
)

from kor_travel_docker_manager.services import c6c_deployment as c6c
from kor_travel_docker_manager.services.compose_service import _capture_compose_environment_snapshot
from kor_travel_docker_manager.services.docker_service import _redact_env_pair
from kor_travel_docker_manager.services.secret_scrub import REDACTED, scrub_failure_text

_RAW = "PINVI_KOR_TRAVEL_MAP_ENRICHMENT_TOKEN"
_DIGEST = "KOR_TRAVEL_MAP_API_PINVI_ENRICHMENT_TOKEN_SHA256"
_NEXT = _DIGEST + "_NEXT"
_TOKEN = "test-public-enrichment-" + "x" * 16
_SHA = hashlib.sha256(_TOKEN.encode()).hexdigest()
_ROTATED = hashlib.sha256(b"test-public-enrichment-new-token-0001").hexdigest()
_VALUES = {_RAW: _TOKEN, _DIGEST: _SHA, _NEXT: _ROTATED}


def test_only_the_two_apis_receive_their_own_enrichment_settings():
    root = Path(__file__).resolve().parents[2]
    services = yaml.safe_load((root / "docker-compose.yml").read_text())["services"]
    example = (root / ".env.example").read_text().splitlines()
    assert example.count(f"{_RAW}=") == 1
    assert not any(line.startswith(f"{_DIGEST}=") for line in example)
    for key in _VALUES:
        owner = "pinvi-api" if key == _RAW else "kor-travel-map-api"
        assert {name for name, service in services.items() if key in str(service)} == {owner}
        assert services[owner]["environment"][key] == "${" + key + ":-}"
        assert key in c6c.contract_locked_env_names(owner)


@pytest.mark.parametrize("next_digest", ["", _ROTATED])
def test_snapshot_derives_the_digest_without_changing_other_credentials(tmp_path, next_digest):
    path = tmp_path / ".env"
    content = f"{_RAW}={_TOKEN}\n{_NEXT}={next_digest}\n"
    path.write_text(content)
    existing = _rehearsal_environment()
    snapshot = _capture_compose_environment_snapshot(
        env_path=path, compose_path=tmp_path / "compose.yml", override_path=tmp_path / "override.yml",
        environment_override=existing, include_process_environment=False,
    )
    assert path.read_text() == content
    assert snapshot.effective[_DIGEST] == _SHA
    assert snapshot.effective[_NEXT] == next_digest
    assert all(snapshot.effective[key] == value for key, value in existing.items())
    assert c6c.derive_curation_service_principal_environment(snapshot.effective) == snapshot.effective


@pytest.mark.parametrize("updates", [
    {_RAW: "short"}, {_RAW: "x" * 513}, {_RAW: _TOKEN + " "},
    {_RAW: "", _DIGEST: _SHA}, {_DIGEST: _ROTATED}, {_RAW: "", _NEXT: _ROTATED},
    {"KOR_TRAVEL_MAP_API_PINVI_AI_RESEARCH_TOKEN_SHA256_NEXT": _SHA},
    {_NEXT: _SHA}, {_NEXT: _ROTATED.upper()}, {_NEXT: "bad"},
    {"PINVI_KOR_TRAVEL_MAP_AI_RESEARCH_TOKEN": _TOKEN},
    {"KOR_TRAVEL_MAP_API_SERVICE_TOKEN": _TOKEN},
    {"KOR_TRAVEL_MAP_API_OPS_LOGS_TOKEN": _TOKEN},
    {"KOR_TRAVEL_MAP_PLACE_RESEARCH_API_KEY": _TOKEN},
    {_NEXT: hashlib.sha256(("r" * 32).encode()).hexdigest()},
])
def test_enrichment_rejects_misconfiguration_without_printing_values(updates):
    env = {**_rehearsal_environment(), _RAW: _TOKEN, **updates}
    with pytest.raises(c6c.DeploymentContractError, match="ENRICHMENT_TOKEN") as exc:
        c6c.load_c6c_deployment_config_from_environment(env)
    for value in _VALUES.values():
        assert value not in str(exc.value)


@pytest.mark.parametrize("key", _VALUES)
def test_runtime_enforces_enrichment_holders(key):
    config = c6c.load_c6c_deployment_config_from_environment({
        **_rehearsal_environment(), _RAW: _TOKEN, _NEXT: _ROTATED,
    })
    runtime = _valid_runtime_configs(config)
    pinvi = runtime[config.pinvi_container]["Env"]
    api = runtime[config.map_container]["Env"]
    pinvi.append(f"{_RAW}={_TOKEN}")
    api.extend([f"{_DIGEST}={_SHA}", f"{_NEXT}={_ROTATED}"])
    c6c.validate_runtime_secret_isolation(runtime, config)
    owner, other = (pinvi, api) if key == _RAW else (api, pinvi)
    value = _VALUES[key]
    entry = f"{key}={value}"
    other.append(entry)
    with pytest.raises(c6c.DeploymentContractError, match="unauthorized"):
        c6c.validate_runtime_secret_isolation(runtime, config)
    other.pop()
    owner.remove(entry)
    with pytest.raises(c6c.DeploymentContractError, match="missing"):
        c6c.validate_runtime_secret_isolation(runtime, config)
    owner.append(entry)
    ui = runtime[config.map_ui_container]
    ui["Labels"] = {"debug": value}
    with pytest.raises(c6c.DeploymentContractError, match="leak"):
        c6c.validate_runtime_secret_isolation(runtime, config)
    with pytest.raises(c6c.DeploymentContractError, match="leak"):
        c6c.validate_current_map_ui_auth_runtime(ui, config)
    assert value not in repr(config)
    assert value not in _redact_env_pair(entry)


def test_failure_masks_both_file_and_process_values_and_derived_digests(tmp_path, monkeypatch):
    path = tmp_path / ".env"
    path.write_text(f"{_RAW}={_TOKEN}\n{_NEXT}={_ROTATED}\n")
    override = "override-" + _TOKEN
    monkeypatch.setenv(_RAW, override)
    for value in (*_VALUES.values(), override, hashlib.sha256(override.encode()).hexdigest()):
        assert scrub_failure_text("오류 " + value, path) == "오류 " + REDACTED


def test_compose_preflight_rejects_grants_outside_the_two_apis(tmp_path):
    candidate, environment, root_env = _bootstrap_candidate(tmp_path)
    environment.update({_RAW: _TOKEN, _NEXT: _ROTATED})
    options = dict(
        compose_path=str(Path(__file__).resolve().parents[2] / "docker-compose.yml"),
        root_env_path=str(root_env),
        environment=environment,
    )
    c6c.validate_compose_candidate_protected_values(candidate, **options)
    candidate["services"]["kor-travel-map-ui"]["environment"]["EXTRA"] = "${" + _RAW + ":-}"
    with pytest.raises(c6c.ComposeCandidateContractError):
        c6c.validate_compose_candidate_protected_values(candidate, **options)

    resolved = _bootstrap_resolved(environment)
    services = resolved["services"]
    services["pinvi-api"]["environment"][_RAW] = _TOKEN
    services["kor-travel-map-api"]["environment"].update({_DIGEST: _SHA, _NEXT: _ROTATED})
    c6c.validate_resolved_compose_candidate_protected_values(resolved, **options)
    services["kor-travel-map-ui"]["environment"]["EXTRA"] = _SHA
    with pytest.raises(c6c.ComposeCandidateContractError):
        c6c.validate_resolved_compose_candidate_protected_values(resolved, **options)
