"""계정이 여럿인 저장소의 `reset`·`restore`·`disable`을 진짜 docker와 SQLite로 본다(docs/ui-password.md §5).

표의 모양은 `@kor-travel/ui`의 admin-password-rotation과 admin-accounts가 만드는 것과 같다. gate는
`KTDM_REQUIRE_DOCKER_INTEGRATION`이다: 0이면 Docker나 이미지가 없을 때 skip, 1이면 받아서 돌리고 없으면 실패한다.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import sqlite3
import subprocess
import time
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from kor_travel_docker_manager.services import ui_password_rotation as rotation
from kor_travel_docker_manager.services import ui_password_store as store

pytestmark = pytest.mark.skipif(not hasattr(os, "geteuid"), reason="POSIX 소유권과 권한을 쓴다")

_NODE = "node:26.13.1-trixie-slim"
_APP = rotation.BY_APP["weather"]
_ENV_HASH = "pbkdf2_sha256$600000$" + "S" * 22 + "$" + "D" * 43
_PASSWORD = "새로 정한 비밀번호 $2'"
_ACCOUNTS = """
CREATE TABLE account (
  id TEXT PRIMARY KEY, username TEXT NOT NULL UNIQUE COLLATE NOCASE, roles TEXT NOT NULL,
  active INTEGER NOT NULL CHECK(active IN (0,1)), first INTEGER NOT NULL CHECK(first IN (0,1)),
  version INTEGER, hash TEXT, temporary_version INTEGER, temporary_until INTEGER,
  valid_from INTEGER NOT NULL DEFAULT 0, last_login_at INTEGER, created_at INTEGER NOT NULL,
  CHECK((first=1)=(hash IS NULL)), CHECK((hash IS NULL)=(version IS NULL)),
  CHECK((temporary_version IS NULL)=(temporary_until IS NULL))
) STRICT;
CREATE UNIQUE INDEX account_first ON account(first) WHERE first=1;
CREATE TABLE account_event (id INTEGER PRIMARY KEY, at INTEGER NOT NULL, actor TEXT NOT NULL, target TEXT NOT NULL, action TEXT NOT NULL) STRICT;
CREATE TABLE login_failure (account TEXT NOT NULL, hour INTEGER NOT NULL, count INTEGER NOT NULL, PRIMARY KEY(account,hour)) STRICT;
"""
_CREDENTIAL = """
CREATE TABLE credential (id INTEGER PRIMARY KEY CHECK(id=1), actor TEXT NOT NULL, version INTEGER NOT NULL CHECK(version>=0), hash TEXT,
  CHECK((version=0)=(hash IS NULL))) STRICT;
CREATE TABLE audit (id INTEGER PRIMARY KEY, actor TEXT NOT NULL, version INTEGER NOT NULL, at INTEGER NOT NULL DEFAULT (unixepoch()),
  outcome TEXT NOT NULL) STRICT;
CREATE INDEX recent ON audit(at);
"""
#: 앱 이미지의 대역. 공용 모듈은 저장소를 만드는 것과 해시를 확인하는 것만 흉내 낸다.
_MODULES = {
    "admin-password-rotation.mjs": """
import {writeFileSync} from "node:fs";import {DatabaseSync} from "node:sqlite";
export function initializePasswordStore(path,actor){writeFileSync(path,"",{flag:"wx",mode:0o600});
const db=new DatabaseSync(path);db.exec(`SCHEMA`);db.prepare("INSERT INTO credential VALUES(1,?,0,NULL)").run(actor);db.close()}
""".replace("SCHEMA", _CREDENTIAL),
    "admin-password.mjs": """
import {pbkdf2Sync} from "node:crypto";
export async function verifyAdminPassword(password,hash){const [,rounds,salt,digest]=hash.split("$");
return pbkdf2Sync(password,Buffer.from(salt,"base64url"),Number(rounds),32,"sha256").toString("base64url")===digest}
""",
    "package.json": json.dumps({"name": "@kor-travel/ui", "exports": {
        "./admin-password-rotation": "./admin-password-rotation.mjs", "./admin-password": "./admin-password.mjs"}}),
}


def _docker(*argv: str, input: bytes | None = None) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(["docker", *argv], capture_output=True, input=input, check=False, timeout=300)


@pytest.fixture(scope="module")
def image(tmp_path_factory: pytest.TempPathFactory) -> Iterator[str]:
    required = os.environ.get("KTDM_REQUIRE_DOCKER_INTEGRATION", "0") == "1"
    try:
        ready = _docker("image", "inspect", _NODE).returncode == 0 or (required and _docker("pull", _NODE).returncode == 0)
    except (OSError, subprocess.SubprocessError):
        ready = False
    if not ready:
        (pytest.fail if required else pytest.skip)(f"Docker나 {_NODE} 이미지를 쓸 수 없음")
    root = tmp_path_factory.mktemp("image")
    for name, text in _MODULES.items():
        (root / name).write_text(text, encoding="utf-8")
    (root / "Dockerfile").write_text(
        f"FROM {_NODE}\nCOPY *.mjs package.json /app/node_modules/@kor-travel/ui/\n"
        f"RUN mkdir -p $(dirname {_APP.route}) && touch {_APP.route}\nUSER node\nWORKDIR /app\n", encoding="utf-8")
    tag = f"ktdm-ui-password-test:{uuid.uuid4().hex[:12]}"
    built = _docker("build", "--quiet", "--tag", tag, str(root))
    assert built.returncode == 0, built.stderr.decode()
    yield tag
    _docker("image", "rm", "--force", tag)


@pytest.fixture
def host(image: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[store.Host]:
    monkeypatch.setattr(store.os, "geteuid", lambda: 0)
    monkeypatch.setattr(rotation, "RECORD_ROOT", tmp_path / "records")
    monkeypatch.setattr(store, "_assert_recreatable", lambda host: None)
    made = object.__new__(store.Host)
    made.app, made.docker, made.container, made.raw = _APP, store.Docker(), "absent", False
    made.project = f"ktdm-ui-password-{uuid.uuid4().hex[:12]}"
    made.volume = f"{made.project}_{_APP.volume_suffix}"
    made.env_file = tmp_path / ".env"
    made.env_file.write_text(f"WEATHER_UI_USER=admin\nWEATHER_UI_PASSWORD_HASH='{_ENV_HASH}'\n", encoding="utf-8")
    made.env_file.chmod(0o600)
    made.live = {"Image": image, "Config": {"Env": []}, "State": {"Running": False}}
    yield made
    _docker("volume", "rm", "--force", made.volume)


def _build(path: Path, *, version: int = 1, accounts: bool = True, ahead: int = 0, **first: Any) -> bytes:
    """`first`는 첫 계정의 열을 바꾼다. `ahead`만큼 앞선 시계로 적은 저장소다."""

    now = int(time.time()) + ahead
    db = sqlite3.connect(path)
    db.executescript(_CREDENTIAL)
    db.execute("INSERT INTO credential VALUES(1,'admin',?,?)", (version, "unknown" if version else None))
    if version:
        db.execute("INSERT INTO audit(actor,version,at,outcome) VALUES('admin',0,?,'changed')", (now - 100,))
    if accounts:
        db.executescript(_ACCOUNTS)
        row = {"id": "id-1", "username": "admin", "roles": '["admin","operator"]', "active": 1, "first": 1, "valid_from": now - 50,
               "created_at": 1, **first}
        for values in (row, {"id": "id-2", "username": "second", "roles": '["operator"]', "active": 0, "first": 0, "version": 4,
                             "hash": "other", "valid_from": now - 50, "created_at": 2}):
            db.execute(f"INSERT INTO account({','.join(values)}) VALUES({','.join('?' * len(values))})", tuple(values.values()))
    db.commit()
    db.close()
    return path.read_bytes()


def _put(host: store.Host, data: bytes) -> None:
    store._install(host, host.image(None), data, empty=False)


def test_the_deployment_password_is_checked_against_the_store(host: store.Host, tmp_path: Path) -> None:
    """앱을 멈추기 전에 배포 확인용 계정으로 로그인할 수 있는지 저장소로 본다."""

    document = {"services": {_APP.service: {"image": host.image(None), "environment": {
        _APP.store_env: _APP.store, _APP.login_envs[0]: _encoded("first").replace("$", "$$")}}}}

    def check(username: str, password: str) -> str | None:
        return store.login_problem(_APP, document, username=username, password=password, docker=host.docker)

    assert "켠 기록이 없다" in str(check("admin", "first"))
    rotation.RECORD_ROOT.mkdir(parents=True)
    (rotation.RECORD_ROOT / f"{_APP.app}.json").write_text(json.dumps({"app": _APP.app, "volume": host.volume}), encoding="utf-8")

    _put(host, _build(tmp_path / "a", version=0))  # 바꾸기 전에는 env의 처음 해시다
    assert check("admin", "first") is None and "비밀번호가 다르다" in str(check("admin", "other"))
    assert "계정이 없다" in str(check("Admin", "first")) and "꺼져 있다" in str(check("second", "x"))
    _put(host, _build(tmp_path / "b", version=0, accounts=False))
    assert check("admin", "first") is None and "계정이 없다" in str(check("second", "first"))

    def with_second(name: str, **columns: Any) -> None:
        path = tmp_path / name
        _build(path, version=1)
        db = sqlite3.connect(path)
        row = {"active": 1, "roles": '["admin"]', "version": 4, "hash": _encoded("second-password"), **columns}
        db.execute(f"UPDATE account SET {','.join(f'{key}=?' for key in row)} WHERE first=0", tuple(row.values()))
        db.commit()
        db.close()
        _put(host, path.read_bytes())

    with_second("c")
    assert check("second", "second-password") is None and "비밀번호가 다르다" in str(check("second", "first"))
    with_second("d", roles='["operator"]')
    assert "admin 권한" in str(check("second", "second-password"))
    with_second("e", temporary_version=4, temporary_until=9_999_999_999)
    assert "임시 비밀번호" in str(check("second", "second-password"))
    with_second("f", temporary_version=3, temporary_until=5)  # 이미 바꾼 임시 비밀번호
    assert check("second", "second-password") is None
    broken = "require('node:fs').writeFileSync(process.argv[1],'broken')"
    assert host.docker.node(host.image(None), broken, _APP.store, volume=(host.volume, _APP.root), readonly=False).returncode == 0
    assert "읽지 못했다" in str(check("admin", "first"))


def _encoded(password: str) -> str:
    def text(raw: bytes) -> str:
        return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()

    return f"pbkdf2_sha256$100000${text(b's' * 16)}${text(hashlib.pbkdf2_hmac('sha256', password.encode(), b's' * 16, 100_000))}"


def _rows(host: store.Host, sql: str) -> list[tuple[Any, ...]]:
    read = host.docker.node(host.image(None), "process.stdout.write(require('node:fs').readFileSync(process.argv[1]))", _APP.store,
                            volume=(host.volume, _APP.root))
    assert read.returncode == 0
    db = sqlite3.connect(":memory:")
    db.deserialize(read.stdout)
    return db.execute(sql).fetchall()


def _matches(password: str, encoded: str) -> bool:
    _, rounds, salt, digest = encoded.split("$")
    raw = base64.urlsafe_b64decode(salt + "=" * (-len(salt) % 4))
    made = hashlib.pbkdf2_hmac("sha256", password.encode(), raw, int(rounds))
    return base64.urlsafe_b64encode(made).rstrip(b"=").decode() == digest


@pytest.mark.parametrize(("version", "ahead", "first"), [
    (1, 0, {"active": 0}),
    (1, 0, {"temporary_version": 1, "temporary_until": 5}),  # 만료된 임시 비밀번호
    (3, 0, {"roles": '["operator"]'}),
    (2, 86_400, {}),  # 앞섰던 시계로 적은 시각이 남음
    (0, 0, {}),
])
def test_reset_revives_only_the_first_account(host: store.Host, tmp_path: Path, version: int, ahead: int, first: dict[str, Any]) -> None:
    _put(host, _build(tmp_path / "s", version=version, ahead=ahead, **first))
    other = _rows(host, "SELECT id,username,roles,active,version,hash,created_at FROM account WHERE first=0")
    before = int(time.time())
    report = store.reset("weather", host=host, ask=lambda: _PASSWORD)
    after = int(time.time())

    [(new_version, hashed)] = _rows(host, "SELECT version,hash FROM credential")
    assert new_version == version + 1 and _matches(_PASSWORD, hashed)
    [(identity, active, temporary, until, roles, valid_from)] = _rows(
        host, "SELECT id,active,temporary_version,temporary_until,roles,valid_from FROM account WHERE first=1")
    assert (identity, active, temporary, until) == ("id-1", 1, None, None) and {"admin", "operator"} <= set(json.loads(roles))
    # 지금까지의 로그인은 끝나고 새 로그인은 바로 된다.
    assert before < valid_from <= after + 1
    assert max(at for at, in _rows(host, "SELECT at FROM audit WHERE outcome='changed'")) <= after
    assert _rows(host, "SELECT id,username,roles,active,version,hash,created_at FROM account WHERE first=0") == other
    assert _rows(host, "SELECT max(valid_from) FROM account")[0][0] <= after + 1
    assert _rows(host, "SELECT actor,target,action FROM account_event") == [("Manager", "admin", "reset")]
    # env의 처음 해시는 버전 1부터 쓰이지 않으므로 그대로 둔다.
    assert host.initial == _ENV_HASH and "1개는 그대로" in report[0]
    assert _PASSWORD not in str(report) and hashed not in str(report)


def test_reset_keeps_the_history_of_a_store_without_accounts(host: store.Host, tmp_path: Path) -> None:
    _put(host, _build(tmp_path / "s", version=2, accounts=False))
    store.reset("weather", host=host, ask=lambda: _PASSWORD)
    assert _rows(host, "SELECT version FROM credential") == [(3,)]
    [(count, last)] = _rows(host, "SELECT count(*),max(at) FROM audit WHERE outcome='changed'")
    assert count == 2 and last >= int(time.time()) - 60


def test_reset_builds_a_store_only_when_none_is_usable(host: store.Host, tmp_path: Path) -> None:
    report = store.reset("weather", host=host, ask=lambda: _PASSWORD)  # 볼륨도 없다
    assert "새로 만들었다" in report[0] and _rows(host, "SELECT version FROM credential") == [(0,)]
    assert _matches(_PASSWORD, host.initial)
    image = host.image(None)
    broken = "require('node:fs').writeFileSync(process.argv[1],'broken')"
    assert host.docker.node(image, broken, _APP.store, volume=(host.volume, _APP.root), readonly=False).returncode == 0
    assert "새로 만들었다" in store.reset("weather", host=host, ask=lambda: _PASSWORD)[0]

    # 계정이 다르거나 표의 모양이 다르면 만들지 않고 멈춘다.
    for change, reason in (("UPDATE credential SET actor='someone'", "계정"), ("ALTER TABLE account DROP COLUMN roles", "고치지 못했다")):
        path = tmp_path / uuid.uuid4().hex
        _build(path)
        db = sqlite3.connect(path)
        db.execute(change)
        db.commit()
        db.close()
        write = "const fs=require('node:fs');fs.writeFileSync(process.argv[1],fs.readFileSync(0))"
        assert host.docker.node(image, write, _APP.store, volume=(host.volume, _APP.root), readonly=False,
                                input=path.read_bytes()).returncode == 0
        with pytest.raises(store.UiPasswordError, match=reason):
            store.reset("weather", host=host, ask=lambda: _PASSWORD)
        assert _rows(host, "SELECT count(*) FROM account") == [(2,)]


def test_reset_recovers_a_store_left_by_a_crash(host: store.Host, tmp_path: Path) -> None:
    """비정상 종료로 저널이 남고 권한까지 틀어진 저장소. 새로 만들면 더한 계정을 잃는다."""

    _put(host, _build(tmp_path / "s"))
    crash = """
const {DatabaseSync}=require("node:sqlite"),fs=require("node:fs");const db=new DatabaseSync(process.argv[1]);
db.exec("PRAGMA cache_size=1;PRAGMA cache_spill=1;BEGIN IMMEDIATE");
db.exec("CREATE TABLE junk(x)");for(let i=0;i<200;i++) db.prepare("INSERT INTO junk VALUES(?)").run("x".repeat(3000));
fs.chmodSync(process.argv[1],0o644);process.kill(process.pid,"SIGKILL");
"""
    # 컨테이너의 첫 프로세스는 자기를 SIGKILL로 끝내지 못한다. 자식으로 돌린다.
    child = "require('node:child_process').spawnSync(process.execPath,['-e',...process.argv.slice(1)])"
    host.docker.node(host.image(None), child, crash, _APP.store, volume=(host.volume, _APP.root), readonly=False)
    left = host.docker.node(host.image(None), "process.exit(require('node:fs').existsSync(process.argv[1]+'-journal')?0:3)", _APP.store,
                            volume=(host.volume, _APP.root))
    assert left.returncode == 0
    assert "그대로다" in store.reset("weather", host=host, ask=lambda: _PASSWORD)[0]
    assert _rows(host, "SELECT count(*) FROM account") == [(2,)]
    assert _rows(host, "SELECT count(*) FROM sqlite_master WHERE name='junk'") == [(0,)]
    assert host.version(host.image(None)) == 2


@pytest.mark.parametrize(("version", "accounts", "ended"), [(1, True, True), (0, True, True), (2, False, True), (0, False, False)])
def test_restore_ends_every_session(host: store.Host, tmp_path: Path, version: int, accounts: bool, ended: bool) -> None:
    source = tmp_path / "weather-1.sqlite"
    data = _build(source, version=version, accounts=accounts)
    source.with_suffix(".json").write_text(json.dumps({"app": "weather", "sha256": hashlib.sha256(data).hexdigest()}), encoding="utf-8")
    before = int(time.time())
    report = store.restore("weather", source, host=host)
    assert _rows(host, "SELECT version FROM credential") == [(version,)]
    assert ("모든 로그인을 끝냈다" in report[0]) is ended and any("계정 목록" in line for line in report) is accounts
    if accounts:
        assert _rows(host, "SELECT min(valid_from) FROM account")[0][0] > before
        assert _rows(host, "SELECT username,active FROM account ORDER BY id") == [("admin", 1), ("second", 0)]
    elif version:
        assert _rows(host, "SELECT max(at) FROM audit WHERE outcome='changed'")[0][0] >= before


def test_an_app_with_more_accounts_is_not_turned_off(host: store.Host, tmp_path: Path) -> None:
    _put(host, _build(tmp_path / "s", version=0))
    store.enable("weather", host=host)
    with pytest.raises(store.UiPasswordError, match="더한 계정이 1개"):
        store.disable("weather", host=host)
    assert host.values()[_APP.store_env] == _APP.store
