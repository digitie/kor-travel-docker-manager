"""Run directly. Synthetic values only; no Docker, process environment or env files."""

from pathlib import Path
from types import SimpleNamespace as NS
from unittest import TestCase
from unittest.mock import patch

from kor_travel_docker_manager.services import compose_service as cs
from kor_travel_docker_manager.services.transport_metrics_admission import (
    FAIL,
    FLAG,
    HOSTS,
    PROJECT,
    TOKEN,
    Admission,
    component,
)

SHA = "a" * 40
ADDR = "192.168.50.13"
VALUE = "Z" * 40


def rows(d):
    return [k + "=" + v for k, v in d.items()]


def record(values, new=False):
    return {
        "Id": "two" if new else "one",
        "Image": "next" if new else "old",
        "Config": {
            "Labels": {
                "com.docker.compose.project": PROJECT,
                "com.docker.compose.service": "backend",
            },
            "Env": rows(values),
        },
        "State": {"Status": "created" if new else "running", "Running": not new},
    }


class Test(TestCase):
    def setUp(self):
        self.old = {
            FLAG: "false",
            TOKEN: "",
            HOSTS: "localhost,backend",
            "RELEASE_SHA": "b" * 40,
            "RUN_DB_MIGRATIONS": "false",
            "OTHER": "abc$X$$",
        }
        self.change = {FLAG: "true", TOKEN: VALUE, HOSTS: "localhost,backend," + ADDR}
        self.doc = {
            "services": {
                "backend": {
                    "image": "next",
                    "environment": {
                        **self.change,
                        "OTHER": "ignored",
                        "RUN_DB_MIGRATIONS": "false",
                    },
                    "env_file": ["ignored"],
                },
                "frontend": {},
                "dagster-code-server": {},
            }
        }

    def normal(self):
        image = NS(attrs={"Config": {"Env": ["RELEASE_SHA=" + SHA]}})
        with patch.object(component.candidate, "_inventory", return_value=[record(self.old)]):
            return component._preserve_environment(
                NS(images={"next": image}),
                PROJECT,
                "backend",
                "next",
                release_env="RELEASE_SHA",
                source_sha=SHA,
            )

    def plan(self, extra="", **kw):
        raw = ("\n".join(rows(self.change)) + "\n" + extra).encode()
        args = dict(
            project=PROJECT,
            volume={"verified": True},
            seed=None,
            initial=record(self.old),
            image="next",
            sha=SHA,
            normal=self.normal(),
            snapshot=NS(effective=self.change, env_file_bytes=raw),
            addr=ADDR,
        )
        return Admission(**{**args, **kw})

    def test_default_stays_off(self):
        bind, check, _ = self.normal()
        bind(self.doc)
        self.assertEqual(self.doc["services"]["backend"]["environment"][FLAG], "false")
        with self.assertRaises(FAIL):
            check([record({**self.old, **self.change, "RELEASE_SHA": SHA}, True)])

    def test_projected_and_created(self):
        a = self.plan()
        a.bind(self.doc)
        frozen = cs._escape_materialized_compose_environment_values(self.doc)
        a.verify_projection(frozen)
        self.assertEqual(frozen["services"]["backend"]["environment"]["OTHER"], "abc$$X$$$$")
        a.check([record(self.old)])
        new = record({**self.old, **self.change, "RELEASE_SHA": SHA}, True)
        with self.assertRaises(FAIL):
            a.check([new])
        a.check([new], after_create=True)
        new["State"] = {"Running": True, "Status": "running"}
        a.check([new])
        for wrong in [
            record(self.old),
            {**new, "Id": "third"},
            record({**a.expected, "OTHER": "changed"}, True),
        ]:
            with self.assertRaises(FAIL):
                a.check([wrong])

    def test_identity(self):
        for opts in [
            dict(seed={}),
            dict(volume=None),
            dict(image="old"),
            dict(project="other"),
            dict(addr="127.0.0.1"),
            dict(addr="*"),
        ]:
            with self.assertRaises(FAIL):
                self.plan(**opts)

    def test_duplicates(self):
        for raw in [
            FLAG + "=false",
            TOKEN.lower() + "=" + VALUE,
            "export " + TOKEN + "=" + VALUE,
            HOSTS + "=x",
        ]:
            with self.assertRaises(FAIL):
                self.plan(raw)

    def test_token(self):
        for value in ["", "a" * 31, "$" * 40, "a" * 40 + "\nX=x", "b " * 32]:
            self.change[TOKEN] = value
            with self.assertRaises(FAIL):
                self.plan()

    def test_authority(self):
        for key in [
            "TRANSPORT_ADMIN_WRITE_TOKEN",
            "TRANSPORT_SERVICE_EXPORT_TOKEN",
            "FUEL_REFRESH_INTERNAL_TOKEN",
        ]:
            with patch.dict(self.old, {key: " " + VALUE + " "}):
                with self.assertRaises(FAIL) as refusal:
                    self.plan()
                self.assertNotIn(VALUE, str(refusal.exception))
        for update in [
            {FLAG: "true"},
            {TOKEN: "prior"},
            {HOSTS: "*"},
            {FLAG.lower(): "false"},
            {"RUN_DB_MIGRATIONS": "true"},
        ]:
            with patch.dict(self.old, update):
                with self.assertRaises(FAIL):
                    self.plan()

    def test_existing(self):
        self.old[HOSTS] = self.change[HOSTS]
        self.old[TOKEN] = VALUE
        self.plan().bind(self.doc)
        del self.old[FLAG], self.old[TOKEN]
        self.plan()

    def test_hosts(self):
        for value in [ADDR, "*", self.change[HOSTS] + ",extra", "localhost,backend"]:
            self.change[HOSTS] = value
            with self.assertRaises(FAIL):
                self.plan()

    def test_render(self):
        for key in [FLAG, TOKEN, HOSTS, "RUN_DB_MIGRATIONS"]:
            with patch.dict(self.doc["services"]["backend"]["environment"], {key: "wrong"}):
                with self.assertRaises(FAIL):
                    self.plan().bind(self.doc)

    def test_exposure(self):
        a = self.plan()
        a.bind(self.doc)
        self.doc["services"]["frontend"]["command"] = "bad " + VALUE
        with self.assertRaises(FAIL):
            a.verify_projection(self.doc)

    def test_bad_create(self):
        a = self.plan()
        a.bind(self.doc)
        new = record(a.expected, True)
        for invalid in [
            [],
            [new, new],
            [{**new, "Id": "one"}],
            [{**new, "Image": "other"}],
            [{**new, "State": {"Status": "running"}}],
            [record(self.old, True)],
        ]:
            with self.assertRaises(FAIL):
                a.check(invalid, after_create=True)
        with self.assertRaises(FAIL):
            a.check([record({**self.old, FLAG: "true"})])

    def test_early_exposure(self):
        self.doc["services"]["frontend"]["environment"] = {"BAD": VALUE}
        with self.assertRaises(FAIL):
            self.plan().bind(self.doc)
        self.change["TRANSPORT_SERVICE_EXPORT_TOKEN"] = VALUE
        with self.assertRaises(FAIL):
            self.plan()

    def test_snapshot_drift(self):
        raw = "\n".join(rows(self.change)).encode()
        path = Path("/synthetic/unused")
        with (
            patch.object(cs, "_env_file_identity", return_value=NS(exists=True)),
            patch.object(Path, "read_bytes", return_value=raw) as read,
        ):
            snap = cs._capture_compose_environment_snapshot(
                env_path=path,
                compose_path=path,
                override_path=path,
                environment_override=None,
                include_process_environment=False,
                interpolate_env_file=False,
            )
            self.plan(snapshot=snap)
            cs._revalidate_compose_environment_snapshot(snap)
            read.return_value = raw + b"\nOTHER=changed"
            with self.assertRaises(cs.ComposeCandidateContractError):
                cs._revalidate_compose_environment_snapshot(snap)


def test_loopback_probe():
    from kor_travel_docker_manager.services.transport_metrics_admission import probe_script

    script = probe_script(ADDR, 12302)
    assert VALUE not in script
    data = b"""# TYPE transport_http_requests_total counter
# TYPE transport_metrics_errors_total counter
# TYPE transport_fuel_state_pairs gauge
# TYPE transport_secret_unreadable gauge
"""
    for denied, allowed, body, ok in [
        (401, 200, data, True),
        (200, 200, data, False),
        (401, 302, data, False),
        (401, 200, data[:100], False),
        (401, 200, data + b"x" * 1048576, False),
    ]:
        with (
            patch("http.client.HTTPConnection") as factory,
            patch.dict("os.environ", {TOKEN: VALUE}),
            patch("builtins.print") as out,
        ):
            conn = factory.return_value
            response = conn.getresponse.return_value
            conn.getresponse.side_effect = [NS(status=denied), response]
            response.status = allowed
            response.getheader.return_value = "text/plain; version=0.0.4"
            response.read.return_value = body
            exec(script, {})
            out.assert_called_once_with("true" if ok else "false")
            for call in factory.call_args_list:
                assert call.args == ("127.0.0.1", 12302)
            if ok:
                assert conn.request.call_count == 2
                conn.request.assert_called_with(
                    "GET",
                    "/v1/ops/metrics",
                    headers={
                        "Host": ADDR,
                        "Authorization": "Bearer " + VALUE,
                    },
                )
