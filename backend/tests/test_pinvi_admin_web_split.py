"""PinVi 관리 화면을 나누는 구성(docs/ui-password.md 3.9). 기본은 나누지 않은 상태다."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import yaml

from kor_travel_docker_manager.services import (
    compose_service,
    ops_console,
    pinvi_admin_login,
    pinvi_web_candidate,
    registry,
    ui_password_rotation,
    ui_password_store,
)
from kor_travel_docker_manager.services.pinned_runtime_rebuild import generation_companion_services
from kor_travel_docker_manager.services.runtime_topology import (
    RUNTIME_SLOTS,
    installed_container_name,
    runtime_topology,
)
from kor_travel_docker_manager.services.service_release import ServiceReleaseError

_ROOT = Path(__file__).resolve().parents[2]
_WEB, _ADMIN = pinvi_admin_login.PINVI_WEB, pinvi_admin_login.PINVI_ADMIN_WEB
_SECRETS = {"PINVI_ADMIN_UI_PASSWORD_HASH": "hash-value", "PINVI_ADMIN_UI_SESSION_SECRET": "s" * 32,
            "PINVI_ADMIN_PROXY_SECRET": "p" * 32}
_SPLIT = {"PINVI_WEB_SURFACE": "public", "PINVI_WEB_ADMIN_VALUES": "", "PINVI_WEB_AUTH_VOLUME": "kor-travel-pinvi-web-empty",
          "PINVI_ADMIN_WEB_ORIGIN": "https://admin.example"}


def _services() -> dict[str, Any]:
    return yaml.safe_load((_ROOT / "docker-compose.yml").read_text(encoding="utf-8"))["services"]


def _render(tmp_path: Path, values: dict[str, str], *profiles: str) -> dict[str, Any]:
    """PinVi 웹 둘만 실제 compose로 렌더한다."""

    if shutil.which("docker") is None:
        pytest.skip("docker compose가 없다")
    services = {name: {key: value for key, value in _services()[name].items() if key not in {"build", "depends_on"}}
                for name in (_WEB, _ADMIN)}
    source, env = tmp_path / "compose.yml", tmp_path / "root.env"
    volumes = {"kor-travel-pinvi-ui-auth": {}, "kor-travel-pinvi-web-empty": {}}
    source.write_text(yaml.safe_dump({"name": "t", "services": services, "volumes": volumes}), encoding="utf-8")
    env.write_text("".join(f"{key}={value}\n" for key, value in values.items()), encoding="utf-8")
    command = ["docker", "compose", "--env-file", str(env), "-f", str(source)]
    for profile in profiles:
        command += ["--profile", profile]
    done = subprocess.run([*command, "config", "--format", "json"], capture_output=True, text=True, check=False,
                          env={"PATH": "/usr/local/bin:/usr/bin:/bin", "HOME": str(tmp_path)})
    if done.returncode and "is not a docker command" in done.stderr:
        pytest.skip("docker compose가 없다")
    assert done.returncode == 0, done.stderr
    return yaml.safe_load(done.stdout)


def test_the_admin_web_exists_only_after_the_split(tmp_path: Path) -> None:
    before = _render(tmp_path, _SECRETS, *compose_service._frozen_compose_profiles(_SECRETS))
    assert set(before["services"]) == {_WEB}
    environment = before["services"][_WEB]["environment"]
    assert {name: environment[name] for name in _SECRETS} == _SECRETS
    assert environment["PINVI_WEB_SURFACE"] == environment["PINVI_ADMIN_WEB_ORIGIN"] == ""
    assert before["services"][_WEB]["volumes"][0]["source"] == "kor-travel-pinvi-ui-auth"
    assert pinvi_admin_login.problems(before, [_WEB]) == []

    values = {**_SECRETS, **_SPLIT}
    after = _render(tmp_path, values, *compose_service._frozen_compose_profiles(values))
    assert set(after["services"]) == {_WEB, _ADMIN}
    public, admin = (after["services"][name] for name in (_WEB, _ADMIN))
    assert not any(public["environment"][name] for name in _SECRETS)
    assert not public["environment"].get("PINVI_ADMIN_UI_PASSWORD_DB")
    assert {name: admin["environment"][name] for name in _SECRETS} == _SECRETS
    assert admin["environment"]["PINVI_WEB_SURFACE"] == "admin"
    assert admin["image"] == public["image"]
    assert [item["volumes"][0]["source"] for item in (public, admin)] == ["kor-travel-pinvi-web-empty", "kor-travel-pinvi-ui-auth"]
    assert pinvi_admin_login.problems(after, [_WEB, _ADMIN]) == []


def test_no_target_or_release_starts_the_admin_web() -> None:
    config = registry.load_targets_config()
    for name, spec in config["targets"].items():
        for field in ("services", "runtime_services", "containers"):
            assert _ADMIN not in (spec.get(field) or []), name
    assert _ADMIN in config["unowned_services"]
    assert _ADMIN not in str(config["service_releases"])
    assert compose_service._frozen_compose_profiles({"PINVI_WEB_SURFACE": "all"}) == ("bootstrap",)
    assert installed_container_name(_ADMIN) == _services()[_ADMIN]["container_name"]


def _document(web: dict[str, str], volume: str = "kor-travel-pinvi-web-empty") -> dict[str, Any]:
    mount = {"type": "volume", "source": volume, "target": "/var/lib/kor-travel/pinvi-ui"}
    return {"services": {"pinvi-api": {}, _WEB: {"environment": web, "volumes": [mount]},
                         _ADMIN: {"environment": {"PINVI_WEB_SURFACE": "admin", **_SECRETS}}}}


@pytest.mark.parametrize(("web", "services", "message"), [
    ({"PINVI_WEB_SURFACE": "public"}, [_WEB, _ADMIN], None),
    ({"PINVI_WEB_SURFACE": "public", **dict.fromkeys(_SECRETS, "")}, [_WEB], None),
    ({}, [_WEB], None),
    ({"PINVI_WEB_SURFACE": "all"}, [_ADMIN], "two containers"),
    ({}, [_ADMIN], "two containers"),
    ({"PINVI_WEB_SURFACE": "admin"}, [_WEB], "must be empty, all or public"),
    ({"PINVI_WEB_SURFACE": "Public"}, [_WEB], "must be empty, all or public"),
    *(({"PINVI_WEB_SURFACE": "public", name: "p" * 32}, [_WEB], name)
      for name in (*_SECRETS, "PINVI_ADMIN_UI_PASSWORD_DB")),
    ({"PINVI_ADMIN_WEB_ORIGIN": "https://admin.example/"}, [_WEB], "PINVI_ADMIN_WEB_ORIGIN"),
    ({"PINVI_ADMIN_WEB_ORIGIN": "https://a.example,https://b.example"}, [_WEB], "PINVI_ADMIN_WEB_ORIGIN"),
])
def test_a_half_done_split_is_refused(web: dict[str, str], services: list[str], message: str | None) -> None:
    found = pinvi_admin_login.problems(_document(web), services)
    assert found == [] if message is None else len(found) == 1 and message in found[0]
    assert "p" * 32 not in str(found)


def test_the_public_web_may_not_keep_the_password_store() -> None:
    found = pinvi_admin_login.problems(_document({"PINVI_WEB_SURFACE": "public"}, "kor-travel-pinvi-ui-auth"), [_WEB])
    assert len(found) == 1 and "password store" in found[0]


def test_the_api_origin_is_checked_too() -> None:
    document = _document({"PINVI_WEB_SURFACE": "public"})
    document["services"]["pinvi-api"] = {"environment": {"PINVI_ADMIN_WEB_ORIGIN": "admin.example"}}
    assert "PINVI_ADMIN_WEB_ORIGIN" in str(pinvi_admin_login.problems(document, ["pinvi-api"]))


def test_a_rebuild_carries_the_admin_web_with_the_public_web() -> None:
    topology = runtime_topology()
    images = {slot: f"sha256:{index:064x}" for index, slot in enumerate(RUNTIME_SLOTS)}
    web = {"image": images["pinvi_web"]}
    assert dict(generation_companion_services({"services": {_WEB: web, _ADMIN: web}}, images, excluded_services=(),
                                              topology=topology)) == {_ADMIN: "pinvi_web"}


def test_the_password_store_follows_the_admin_web(monkeypatch: pytest.MonkeyPatch) -> None:
    pinvi, split = ui_password_rotation.BY_APP["pinvi"], ui_password_rotation.PINVI_SPLIT
    assert ui_password_rotation.in_use(pinvi, {"PINVI_WEB_SURFACE": "public"}) is split
    assert ui_password_rotation.in_use(pinvi, {"PINVI_WEB_SURFACE": "all"}) is pinvi
    assert ui_password_rotation.in_use(ui_password_rotation.BY_APP["map"], {"PINVI_WEB_SURFACE": "public"}).app == "map"
    assert (split.app, split.store, split.volume_suffix) == (pinvi.app, pinvi.store, pinvi.volume_suffix)
    assert ui_password_rotation.container_name(split, registry.load_targets_config()) == "pinvi-admin-web-latest"
    seen: list[str] = []
    monkeypatch.setattr(ui_password_store, "_service_problem", lambda app, *_: seen.append(app.service))
    ui_password_store.problems(_document({"PINVI_WEB_SURFACE": "public"}), [_WEB, _ADMIN], docker=object())  # type: ignore[arg-type]
    assert seen == [_ADMIN]
    seen.clear()
    ui_password_store.problems(_document({}), [_WEB], docker=object())  # type: ignore[arg-type]
    assert seen == [_WEB]


def test_only_one_web_cannot_be_replaced_after_the_split(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(pinvi_web_candidate.candidate, "_paired_current_hooks", lambda *_a: pytest.fail("관문을 지났다"))
    client = SimpleNamespace(containers=SimpleNamespace(list=lambda **_k: [object()]))
    with pytest.raises(ServiceReleaseError, match="rebuild-pinned"):
        pinvi_web_candidate.apply_current({"runtime_services": [_WEB], "service": "pinvi"}, {"map": {}}, "", "", _ROOT, 1,
                                          False, client, ())


def test_the_ops_origin_follows_the_admin_address() -> None:
    config = registry.load_targets_config()
    item = next(app for app in ops_console.apps(config) if app.app == "pinvi")
    assert {"PINVI_ADMIN_WEB_ORIGIN", "KTDM_PROD_URL_PINVI"} <= set(ops_console.source_variables(item, config))

    def origin(values: dict[str, str]) -> str:
        return next(line for line in ops_console.render_dotenv(item, config, values) if "ALLOWED_ORIGINS" in line).partition("=")[2]

    assert origin({"KTDM_PROD_URL_PINVI": "https://web.example"}) == "https://web.example"
    assert origin({"KTDM_PROD_URL_PINVI": "https://web.example", "PINVI_ADMIN_WEB_ORIGIN": "https://admin.example"}) == "https://admin.example"
    assert origin({}) == ""


@pytest.mark.parametrize(("split", "admin_running", "commands", "refused"), [
    (False, None, [], False),
    (False, True, [], True),
    (True, None, [["stop", _WEB]], False),
    (True, False, [["stop", _WEB]], False),
    (True, True, [], False),
])
def test_two_webs_never_open_the_password_store_together(
    monkeypatch: pytest.MonkeyPatch, split: bool, admin_running: bool | None, commands: list[list[str]], refused: bool
) -> None:
    """처음 나눌 때는 옛 공개 웹을 먼저 멈추고, 되돌릴 때 관리 웹이 남아 있으면 아무것도 바꾸지 않는다."""

    service, ran = compose_service.ComposeService(), []
    monkeypatch.setattr(service, "_inspect_container_running", lambda *_a, **_k: admin_running)
    monkeypatch.setattr(service, "_run_pinned_runtime_rebuild_compose", lambda args, **_k: ran.append(args))
    resolved = {"services": {_WEB: {}, **({_ADMIN: {}} if split else {})}}
    if refused:
        with pytest.raises(compose_service.DeploymentContractError, match="remove its container first"):
            service._require_no_stray_admin_web(resolved)
    else:
        service._require_no_stray_admin_web(resolved)
    service._stop_web_before_split(SimpleNamespace(resolved=resolved))  # type: ignore[arg-type]
    assert ran == commands
