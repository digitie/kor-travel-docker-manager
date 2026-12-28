"""Android push credentials are confined to the Pinvi API runtime."""

from test_f1d_compose_contract import _pinvi_runtime_services, _resolved_compose


def test_pinvi_fcm_api_only() -> None:
    path = "/run/secrets/pinvi-fcm.json"
    values = {
        "PINVI_PUSH_ENABLED": "true",
        "PINVI_FCM_PROJECT_ID": "fixture-project",
        "PINVI_PUSH_ENCRYPTION_KEY": "fixture-encryption",
        "PINVI_FCM_CREDENTIALS_HOST_FILE": "/srv/fixture.json",
    }
    for settings in ({}, values):
        services = _resolved_compose(*_pinvi_runtime_services(), environment_update=settings)[
            "services"
        ]
        api = services["pinvi-api"]
        assert api["environment"]["PINVI_PUSH_ENABLED"] == ("true" if settings else "false")
        assert api["environment"]["PINVI_FCM_CREDENTIALS_FILE"] == path
        (mount,) = [v for v in api["volumes"] if v["target"] == path]
        assert mount["read_only"] and mount["type"] == "bind"
        assert mount["source"].endswith("/fixture.json" if settings else "/pinvi-fcm.disabled.json")
        for name, service in services.items():
            assert "fixture-encryption" not in str(service.get("build"))
            if name != "pinvi-api":
                assert path not in str(service)
                assert "fixture-encryption" not in str(service)
