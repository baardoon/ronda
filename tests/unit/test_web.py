"""The API with a fake Ansible: access, secrets, hosts and runs."""
import json
import sqlite3
import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from helpers import FakeSteps

from app import auth, fleet, vault
from app import db as database
from app.errors import UserError
from app.manager import ROWS
from app.web import create_app, private

HEADERS = {"X-Requested-With": "app"}
PASSWORD = "a long password"
HOST_KEY = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIIbTsMEFcBPdQZ0ZlmTvJ0kIu5B1JqWcA1s4dY6mQ0aB"
SUDO = "sudo{{ 7*7 }}secret"


@pytest.fixture
def web(tmp_path):
    """Factory: calling it again is restarting the application on the same data."""
    opened = []

    def build(steps=None):
        app = create_app(tmp_path, frontend="/nowhere", run_step=steps or FakeSteps())
        client = TestClient(app, headers=HEADERS)
        client.__enter__()
        opened.append(client)
        client.steps = steps
        return client
    yield build
    for client in opened:
        if not client.app.state.manager.closing:
            client.__exit__(None, None, None)


@pytest.fixture
def client(web):
    client = web()
    sign_up(client)
    return client


def sign_up(client):
    reply = client.post("/api/setup", json={"code": client.app.state.setup.value, "name": "admin", "password": PASSWORD})
    assert reply.status_code == 200


def host(client, name="web1", **values):
    keys = client.get("/api/keys").json()
    key = keys[0]["id"] if keys else client.post("/api/keys", json={"name": "k"}).json()["id"]
    return {"name": name, "address": "192.0.2.1", "port": 22, "user": "ops", "key_id": key,
            "host_key": HOST_KEY, "sudo_password": SUDO, **values}


def add(client, name="web1", **values):
    reply = client.post("/api/hosts", json=host(client, name, **values))
    assert reply.status_code == 201, reply.text
    return reply.json()["id"]


def finish(client, run_id):
    for _ in range(500):
        if run_id not in client.app.state.manager.active:
            return client.get(f"/api/runs/{run_id}").json()
        time.sleep(0.01)
    raise AssertionError("the run does not finish")


def start(client, kind, *ids):
    reply = client.post("/api/runs", json={"kind": kind, "hosts": list(ids)})
    assert reply.status_code == 201, reply.text
    return reply.json()["id"]


def test_everything_needs_a_session(web):
    client = web()
    sign_up(client)
    client.cookies.clear()
    routes = [r for r in private.routes if isinstance(r, APIRoute)]
    assert len(routes) > 15
    for route in routes:
        for method in route.methods:
            path = route.path.replace("{host_id}", "1").replace("{key_id}", "1").replace("{run_id}", "x")
            assert client.request(method, path, json={}).status_code == 401, path


def test_first_user(web):
    client = web()
    assert client.get("/api/session").json()["setup"] is True
    body = {"code": "0000", "name": "eve", "password": PASSWORD}
    assert client.post("/api/setup", json=body).json()["code"] == "wrong_code"
    assert client.post("/api/setup", json={**body, "password": "short"}).json() == \
        {"code": "invalid", "message": "", "field": "password"}
    code = client.app.state.setup.value
    sign_up(client)
    assert client.post("/api/setup", json={**body, "code": code}).json()["code"] == "already_set_up"
    assert client.get("/api/session").json()["user"] == "admin"


def test_the_code_cannot_be_guessed(web):
    client = web()
    body = {"code": "0000", "name": "eve", "password": PASSWORD}
    assert [client.post("/api/setup", json=body).status_code for _ in range(6)] == [403] * 5 + [429]


def test_login(web):
    client = web()
    sign_up(client)
    cookie = client.cookies["session"]
    client.post("/api/logout")
    assert client.get("/api/hosts", headers={"Cookie": f"session={cookie}"}).status_code == 401
    reply = client.post("/api/login", json={"name": "ADMIN", "password": PASSWORD})
    flags = reply.headers["set-cookie"].lower()
    assert "httponly" in flags and "samesite=strict" in flags and client.get("/api/hosts").status_code == 200
    codes = [client.post("/api/login", json={"name": "admin", "password": "x"}).status_code for _ in range(6)]
    assert codes == [403] * 5 + [429]
    assert client.post("/api/login", json={"name": "admin", "password": PASSWORD}).status_code == 429


def test_cookie_is_secure_with_https(web):
    client = web()
    client.base_url = "https://testserver"
    reply = client.post("/api/setup", json={"code": client.app.state.setup.value, "name": "a", "password": PASSWORD})
    assert "secure" in reply.headers["set-cookie"].lower()


def test_other_sites_cannot_send_requests(client):
    for headers in ({}, {"X-Requested-With": "other"}):
        reply = client.request("POST", "/api/logout", headers={"X-Requested-With": "", **headers})
        assert reply.status_code == 403
    assert client.get("/api/hosts").headers["content-security-policy"].startswith("default-src 'self'")


def test_changing_the_password_closes_other_sessions(client):
    other = client.cookies["session"]
    assert client.put("/api/password", json={"current": "no", "password": "another password"}).status_code == 403
    assert client.put("/api/password", json={"current": PASSWORD, "password": "another password"}).status_code == 200
    assert client.get("/api/hosts").status_code == 200
    client.cookies.clear()
    assert client.get("/api/hosts", headers={"Cookie": f"session={other}"}).status_code == 401


def test_secrets_go_in_and_never_come_out(client, tmp_path):
    private_key, _ = vault.generate_key("x")
    assert client.post("/api/keys", json={"name": "mine", "private": private_key}).status_code == 201
    host_id = add(client)
    run = start(client, "update", host_id)
    finish(client, run)
    body = private_key.splitlines()[1]
    answers = "".join(client.get(p).text for p in
                      ("/api/keys", "/api/hosts", "/api/runs", f"/api/runs/{run}", "/api/audit", "/api/settings"))
    sqlite3.connect(tmp_path / "app.db").execute("PRAGMA wal_checkpoint(TRUNCATE)")
    stored = b"".join(p.read_bytes() for p in tmp_path.rglob("*") if p.is_file())
    for secret in (body, SUDO, "7*7", PASSWORD, client.cookies["session"]):
        assert secret not in answers and secret.encode() not in stored
    assert client.get("/api/hosts").json()[0]["has_sudo_password"] is True
    for name in ("app.db", "master.key"):
        assert (tmp_path / name).stat().st_mode & 0o77 == 0


@pytest.mark.parametrize("wrong", [
    {"name": "a b"}, {"name": "-x"}, {"name": "x:y"}, {"address": "-oProxyCommand=x"}, {"address": "a b"}, {"port": 0},
    {"user": "-x"}, {"user": "a b"}, {"host_key": "ssh-ed25519 AAAA\nevil"}, {"host_key": "x"}, {"extra": 1},
    {"checks": [{"type": "service", "name": "--x"}]}, {"checks": [{"type": "tcp", "port": "1"}]},
    {"checks": [{"type": "http", "url": "file:///etc/shadow"}]}, {"checks": [{"type": "command", "name": "id"}]},
])
def test_invalid_hosts(client, wrong):
    assert client.post("/api/hosts", json={**host(client), **wrong}).json()["code"] == "invalid"


def test_hosts(client):
    host_id = add(client, tags=["b", "a"], critical=True)
    assert client.post("/api/hosts", json=host(client, "WEB1")).json()["code"] == "name_taken"
    assert client.post("/api/hosts", json=host(client, "x", key_id=99)).json()["code"] == "no_key"
    saved = client.get("/api/hosts").json()[0]
    assert (saved["tags"], saved["critical"], saved["status"]) == (["a", "b"], True, "unknown")
    assert client.delete(f"/api/keys/{saved['key_id']}").json()["code"] == "key_in_use"
    assert client.delete(f"/api/hosts/{host_id}").status_code == 200
    assert client.delete(f"/api/hosts/{host_id}").json()["code"] == "not_found"
    assert client.delete(f"/api/keys/{saved['key_id']}").status_code == 200


def test_the_sudo_password_does_not_follow_a_host_to_another_address(client):
    host_id = add(client)
    edit = lambda **v: client.put(f"/api/hosts/{host_id}", json={**host(client), "sudo_password": None, **v})  # noqa: E731
    assert edit(name="web2").status_code == 200
    assert edit(address="192.0.2.66").json()["code"] == "sudo_password_again"
    assert edit(address="192.0.2.66", sudo_password="new").status_code == 200


def test_search_then_update(client):
    host_id = add(client)
    run = finish(client, start(client, "search", host_id))
    assert run["steps"] == ["check_before", "search"] and run["status"] == "ok"
    saved = client.get("/api/hosts").json()[0]
    assert len(saved["packages"]) == 1 and saved["checked"] and not saved["updated"]
    run = finish(client, start(client, "update", host_id))
    assert "snapshot" not in run["steps"] and run["hosts"][0]["status"] == "changed"
    saved = client.get("/api/hosts").json()[0]
    assert saved["packages"] == [] and saved["updated"] and not saved["busy"]
    listed = client.get("/api/runs").json()
    assert [(r["kind"], r["status"], r["user"]) for r in listed] == [("update", "ok", "admin"), ("search", "ok", "admin")]


def test_failure_retry_and_busy_hosts(web):
    steps = FakeSteps(fail=[("web1", "check_after")], seconds={"web1": 0.1})
    client = web(steps)
    sign_up(client)
    one, two = add(client), add(client, "web2", address="192.0.2.2")
    run_id = start(client, "update", one, two)
    assert client.post("/api/runs", json={"kind": "search", "hosts": [one]}).json()["code"] == "in_use"
    assert client.delete(f"/api/hosts/{one}").json()["code"] == "in_use"
    assert client.post(f"/api/runs/{run_id}/retry", json={}).json()["code"] == "in_use"
    run = finish(client, run_id)
    assert {h["name"]: h["status"] for h in run["hosts"]} == {"web1": "failed", "web2": "changed"}
    assert client.get("/api/hosts").json()[0]["message"] == "broken"
    # Renamed in between: the run still knows which host it was.
    client.put(f"/api/hosts/{one}", json={**host(client, "renamed"), "sudo_password": None})
    steps.fail.clear()
    steps.calls.clear()
    assert client.post(f"/api/runs/{run_id}/retry", json={}).status_code == 200
    assert finish(client, run_id)["status"] == "ok"
    assert steps.calls == [("web1", "check_after")]
    assert client.get("/api/hosts").json()[0]["status"] == "ok"


def test_stop(web):
    steps = FakeSteps(seconds={"a": 0.1})
    client = web(steps)
    sign_up(client)
    client.put("/api/settings", json={"parallel": 1, "max_consecutive_failures": 3, "step_timeout": 60})
    run_id = start(client, "update", add(client, "a"), add(client, "b", address="192.0.2.2"))
    client.post(f"/api/runs/{run_id}/stop")
    run = finish(client, run_id)
    assert run["status"] == "stopped" and {h["status"] for h in run["hosts"]} == {"changed", "not_started"}


def test_many_requests_at_once(client):
    add(client)
    with ThreadPoolExecutor(16) as pool:
        codes = set(pool.map(lambda _: client.get("/api/hosts").status_code, range(300)))
    assert codes == {200}


def test_stream(client):
    run_id = start(client, "update", add(client))
    with client.stream("GET", f"/api/runs/{run_id}/stream") as reply:
        messages = [json.loads(x[6:]) for x in reply.iter_lines() if x.startswith("data: ")]
    assert "full" in messages[0] and messages[-1] == {"end": True}
    assert client.get("/api/runs/nope/stream").status_code == 404


def test_output_only_of_the_run(client):
    run_id = start(client, "update", add(client))
    finish(client, run_id)
    path = client.app.state.manager.data_dir / "runs" / run_id / "output" / "web1"
    path.mkdir(parents=True, exist_ok=True)
    (path / "upgrade.log").write_text("línea\n")
    get = lambda **q: client.get(f"/api/runs/{run_id}/output", params={"host": "web1", "step": "upgrade", **q})  # noqa: E731
    assert get().json() == {"text": "línea\n", "next": 7} and get(offset=7).json()["text"] == ""
    for wrong in ({"host": "../.."}, {"step": "../../events"}, {"offset": -1}):
        assert get(**wrong).status_code in (404, 422)


def test_restart_in_the_middle_of_a_run(web, tmp_path):
    client = web()
    sign_up(client)
    host_id = add(client)
    run_id = start(client, "update", host_id)
    finish(client, run_id)
    client.__exit__(None, None, None)
    # As if it had been killed while upgrading.
    path = tmp_path / "runs" / run_id / "events.jsonl"
    lines = path.read_text().splitlines(keepends=True)
    cut = next(i for i, x in enumerate(lines) if '"step_started"' in x and '"upgrade"' in x)
    path.write_text("".join(lines[:cut + 1]))
    with sqlite3.connect(tmp_path / "app.db") as raw:
        raw.execute("UPDATE runs SET status = 'running'")

    steps = FakeSteps()
    again = web(steps)
    again.post("/api/login", json={"name": "admin", "password": PASSWORD})
    runs = again.get("/api/runs").json()
    assert [(r["kind"], r["user"]) for r in runs] == [("search", "system"), ("update", "admin")]
    assert runs[1]["status"] == "interrupted"
    finish(again, runs[0]["id"])
    assert steps.steps("web1") == ["check_before", "search"], "it only looks, it does not continue"


def test_closing_waits_for_the_hosts_in_progress(web, tmp_path):
    client = web(FakeSteps(seconds={"web1": 0.05}))
    sign_up(client)
    run_id = start(client, "update", add(client))
    client.__exit__(None, None, None)
    with sqlite3.connect(tmp_path / "app.db") as raw:
        assert raw.execute("SELECT status FROM runs WHERE id = ?", (run_id,)).fetchone() == ("ok",)


def test_a_lost_master_key_is_noticed(web, tmp_path):
    client = web()
    sign_up(client)
    add(client)
    client.__exit__(None, None, None)
    (tmp_path / "master.key").unlink()
    with pytest.raises(UserError, match="missing"):
        create_app(tmp_path)


def test_keys_with_passphrase():
    from cryptography.hazmat.primitives import serialization as ser
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    locked = Ed25519PrivateKey.generate().private_bytes(
        ser.Encoding.PEM, ser.PrivateFormat.OpenSSH, ser.BestAvailableEncryption(b"phrase")).decode()
    assert vault.import_key(locked, "phrase", "c")[1].startswith("ssh-ed25519 ")
    for text, phrase in ((locked, ""), (locked, "no"), ("nonsense", "")):
        with pytest.raises(UserError):
            vault.import_key(text, phrase, "c")


def test_what_is_typed_is_never_a_template(client, tmp_path):
    add(client, checks=[{"type": "http", "url": "http://127.0.0.1/{{7*7}}"}])
    with sqlite3.connect(tmp_path / "app.db") as raw:
        raw.row_factory = sqlite3.Row
        rows = [dict(r) for r in raw.execute(ROWS)]
    workspace = fleet.Workspace(rows, client.app.state.vault)
    try:
        text = workspace.inventory.read_text()
        assert f'!unsafe "{SUDO}"' in text and '!unsafe "http://127.0.0.1/{{7*7}}"' in text
        assert workspace.inventory.stat().st_mode & 0o77 == 0
    finally:
        workspace.close()
    assert not workspace.dir.exists()


def test_migrations_keep_a_copy(tmp_path, monkeypatch):
    path = tmp_path / "x.db"
    database.Database(path).insert("settings", name="a", value="1")
    monkeypatch.setattr(database, "MIGRATIONS", [*database.MIGRATIONS, "ALTER TABLE settings ADD COLUMN extra TEXT;"])
    db = database.Database(path)
    assert db.one("SELECT * FROM settings") == {"name": "a", "value": "1", "extra": None}
    copies = list(tmp_path.glob("*.bak"))
    assert len(copies) == 1 and sqlite3.connect(copies[0]).execute("SELECT * FROM settings").fetchall() == [("a", "1")]
    monkeypatch.setattr(database, "MIGRATIONS", database.MIGRATIONS[:1])
    with pytest.raises(RuntimeError, match="newer"):
        database.Database(path)


def test_a_failed_backup_stops_the_update(web):
    client = web(FakeSteps(fail={("web1", "backup")}))
    sign_up(client)
    ids = [add(client, "web1", backup="restic backup /etc"), add(client, "web2", address="192.0.2.2")]
    run = finish(client, start(client, "update", *ids))
    hosts = {h["name"]: h for h in run["hosts"]}
    assert run["steps"][:3] == ["check_before", "search", "backup"]
    assert hosts["web1"]["status"] == "failed" and hosts["web1"]["steps"]["upgrade"]["status"] == "waiting"
    assert hosts["web2"]["status"] == "changed" and hosts["web2"]["steps"]["backup"]["status"] == "skipped"
    assert client.post("/api/hosts", json=host(client, "web3", backup="a\nb")).status_code == 422


def test_second_factor(web, capsys):
    client = web()
    sign_up(client)
    now = [time.time()]
    auth_time = auth.time
    auth.time = type("Clock", (), {"time": staticmethod(lambda: now[0]), "monotonic": staticmethod(time.monotonic)})
    try:
        assert client.post("/api/second-factor/start", json={"password": "wrong"}).status_code == 403
        made = client.post("/api/second-factor/start", json={"password": PASSWORD}).json()
        code = lambda: auth.totp(made["secret"], int(now[0] // 30))  # noqa: E731
        assert made["image"].startswith("data:image/svg+xml")
        assert client.post("/api/second-factor", json={"code": "000000"}).status_code == 403
        assert not client.get("/api/session").json()["second_factor"]
        recovery = client.post("/api/second-factor", json={"code": code()}).json()["recovery"]
        assert len(set(recovery)) == 8 and client.get("/api/session").json()["second_factor"]

        login = lambda **more: client.post("/api/login", json={"name": "admin", "password": PASSWORD, **more})  # noqa: E731
        assert login().json()["code"] == "code_required"
        assert client.post("/api/login", json={"name": "admin", "password": "x", "code": code()}).json()["code"] == "wrong_login"
        assert login(code=code()).json()["code"] == "wrong_code"   # already used to set it up
        now[0] += 60
        good = code()
        assert login(code=good).status_code == 200 and login(code=good).status_code == 403
        assert login(code=recovery[0].upper()).status_code == 200 and login(code=recovery[0]).status_code == 403
        assert client.get("/api/session").json()["recovery_left"] == 7
        for _ in range(10):
            login(code="000000")
        assert login(code=recovery[1]).status_code == 429
        everything = client.app.state.db.path.read_bytes() + client.app.state.db.path.with_name("app.db-wal").read_bytes()
        assert made["secret"].encode() not in everything and recovery[1].encode() not in everything
        from app.cli import main
        assert main(["reset-second-factor", "-d", str(client.app.state.manager.data_dir), "admin"]) == 0
        assert login().status_code == 200
    finally:
        auth.time = auth_time


def test_codes_of_the_standard():
    secret = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"   # RFC 6238, appendix B
    assert [auth.totp(secret, t // 30) for t in (59, 1111111109, 20000000000)] == ["287082", "081804", "353130"]


def test_a_stranger_cannot_fill_the_memory(client):
    big = b'{"name": "' + b"a" * 2_000_000 + b'"}'
    assert client.post("/api/login", content=big, headers={"Content-Type": "application/json"}).status_code == 413
    attempts = auth.Attempts(2)
    attempts.failed("owner")
    attempts.failed("owner")
    for number in range(9_000):
        attempts.failed(number)
    assert attempts.blocked("owner") and len(attempts.failures) <= 10_001


def test_tags_of_several(client):
    a, b = add(client, "a", tags=["x"]), add(client, "b", address="192.0.2.2", tags=["x", "y"])
    assert client.post("/api/hosts/tags", json={"hosts": [a, b], "add": ["auto", "y"], "remove": ["x"]}).status_code == 200
    assert {h["name"]: h["tags"] for h in client.get("/api/hosts").json()} == {"a": ["auto", "y"], "b": ["y", "auto"]}
    assert client.post("/api/hosts/tags", json={"hosts": [a, 99], "add": ["z"]}).status_code == 404
    assert client.post("/api/hosts/tags", json={"hosts": [a], "add": ["p,q"]}).status_code == 422
    many = [f"t{n}" for n in range(19)]
    assert client.post("/api/hosts/tags", json={"hosts": [a, b], "add": many}).json()["field"] == "tags"
    assert client.get("/api/hosts").json()[0]["tags"] == ["auto", "y"]


def test_which_system_it_is(web):
    class Steps(FakeSteps):
        def __call__(self, host, step, *rest, **more):
            result = super().__call__(host, step, *rest, **more)
            if step == "check_before":
                result.data = {"system": {"id": "debian", "name": "Debian 13.2"}}
            return result
    client = web(Steps())
    sign_up(client)
    one, two = add(client, "a"), add(client, "b", address="192.0.2.2")
    assert client.get("/api/hosts").json()[0]["os"] == {}
    finish(client, start(client, "search", one))
    client.post(f"/api/hosts/{two}/test")
    assert [h["os"]["id"] for h in client.get("/api/hosts").json()] == ["debian", "debian"]
    client.put(f"/api/hosts/{one}", json=host(client, "a", system="windows", user="ops", sudo_password=""))
    assert client.get("/api/hosts").json()[0]["os"] == {}
    assert client.get("/api/session").json()["license"] == "MIT"
    client.put(f"/api/hosts/{one}", json=host(client, "a", icon="esxi"))
    assert client.get("/api/hosts").json()[0]["icon"] == "esxi"
    assert {"esxi", "truenas"} <= {p["id"] for p in client.get("/api/session").json()["platforms"]}
    assert client.put(f"/api/hosts/{one}", json=host(client, "a", icon='"><')).status_code == 422
