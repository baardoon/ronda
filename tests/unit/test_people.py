"""Who can do what: roles, hosts of each one, keys, the account of the company and the trail."""
import functools
import json
import socket
import threading
import time
from urllib.parse import parse_qs, urlsplit

import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from fastapi.routing import APIRoute
from helpers import FakeSteps
from test_web import HEADERS, PASSWORD, add, client, finish, sign_up, start, web  # noqa: F401
from fastapi.testclient import TestClient

from app import auth, sso, trail
from app.gate import PROJECT, operating, own, private, public, viewing

VIEWER = """GET /hosts; GET /hosts/{host_id}/history; GET /hosts/{host_id}/changes; GET /vulnerabilities; GET /reports; GET /policies;
 GET /snapshots; GET /runs; GET /runs/{run_id}; GET /runs/{run_id}/output; GET /runs/{run_id}/stream; GET /schedules; GET /settings;
 GET /summary; GET /metrics"""
OPERATOR = """DELETE /hosts/{host_id}/waiting; POST /hosts/{host_id}/test; POST /vulnerabilities/check; GET /snapshots/others; POST /snapshots;
 PUT /snapshots/{snapshot_id}; POST /snapshots/{snapshot_id}/rollback; DELETE /snapshots/{snapshot_id}; POST /runs; POST /runs/{run_id}/seen;
 POST /runs/{run_id}/stop; POST /runs/{run_id}/retry; GET /repositories; POST /repositories/{repository_id}/run;
 POST /schedules/{schedule_id}/run; POST /schedules/{schedule_id}/waves"""
ANYONE = """GET /session; GET /manifest; GET /phrases; POST /setup; POST /invitation; POST /restore; POST /login; POST /logout;
 POST /passkeys/challenge; POST /passkeys/login; GET /sso/start; GET /sso/callback"""


def routes(router):
    return {f"{m} {r.path.removeprefix('/api')}" for r in router.routes if isinstance(r, APIRoute) for m in r.methods}


def listed(text):
    return {" ".join(x.split()) for x in text.split(";")}


def browser(admin, **options):
    """Another one, against the same server."""
    other = TestClient(admin.app, **{"headers": HEADERS, **options})
    other.portal = admin.portal
    return other


def in_db(client, what, *args, **values):  # noqa: F811
    client.portal.call(functools.partial(getattr(client.app.state.db, what), *args, **values))


def enter(admin, name, role, *tags):
    """A person invited by the first one, in a browser of their own."""
    made = admin.post("/api/users", json={"name": name, "role": role, "tags": list(tags)})
    assert made.status_code == 201, made.text
    other = browser(admin)
    assert other.post("/api/invitation", json={"token": made.json()["token"], "password": PASSWORD}).status_code == 200
    other.number = made.json()["id"]
    return other


def test_each_route_has_its_role(client):  # noqa: F811
    """One that is added without thinking about it is for who administers."""
    assert routes(viewing) == listed(VIEWER) and routes(operating) == listed(OPERATOR) and routes(public) == listed(ANYONE)
    viewer, operator = enter(client, "eva", "viewer"), enter(client, "oscar", "operator")
    assert len(routes(private)) > 50

    def asked(who, what):
        method, path = what.split()
        for name in ("host_id", "snapshot_id", "repository_id", "schedule_id", "key_id", "policy_id", "integration_id", "channel_id", "user_id", "run_id"):
            path = path.replace("{%s}" % name, "999")
        return who.request(method, "/api" + path, json={})
    for what in routes(private):
        assert asked(viewer, what).json() == asked(operator, what).json() == {"code": "not_allowed", "message": ""}, what
    for what in routes(operating):
        assert asked(viewer, what).status_code == 403 and asked(operator, what).status_code != 403, what
    for what in routes(viewing) - {"GET /reports"}:
        assert asked(viewer, what).status_code in (200, 404, 422), what
    assert not routes(own) & (routes(private) | routes(public))


@pytest.fixture
def teams(client):  # noqa: F811
    client.app.state.manager.run_step = FakeSteps(fail=[("db1", "upgrade")])
    ids = {name: add(client, name, tags=tags, address=f"192.0.2.{n}") for n, (name, tags) in enumerate((("web1", ["web"]), ("web2", ["web", "dmz"]), ("db1", ["db"])), 1)}
    return ids, enter(client, "wendy", "operator", "web"), enter(client, "vera", "viewer", "web")


def test_each_one_sees_and_touches_their_hosts(client, teams):  # noqa: F811
    ids, wendy, vera = teams
    client.put(f"/api/hosts/{ids['web1']}", json={**client_host(client, "web1"), "depends": [ids["db1"]], "tags": ["web"]})
    for who in (wendy, vera):
        hosts = who.get("/api/hosts").json()
        assert [h["name"] for h in hosts] == ["web1", "web2"] and hosts[0]["depends"] == []
        assert who.get(f"/api/hosts/{ids['db1']}/history").status_code == who.get(f"/api/hosts/{ids['db1']}/changes").status_code == 404
    assert wendy.post("/api/runs", json={"kind": "search", "hosts": [ids["web1"], ids["db1"]]}).status_code == 404
    assert wendy.post(f"/api/hosts/{ids['db1']}/test").status_code == 404 and wendy.post(f"/api/hosts/{ids['web1']}/test").status_code == 200
    # Changing a tag would be giving themselves more hosts.
    assert wendy.post("/api/hosts/tags", json={"hosts": [ids["web1"]], "add": ["db"]}).status_code == 403
    assert start(wendy, "search", ids["web1"])


def client_host(client, name):  # noqa: F811
    row = next(h for h in client.get("/api/hosts").json() if h["name"] == name)
    return {k: row[k] for k in ("name", "address", "port", "user", "key_id", "host_key")} | {"sudo_password": ""}


def test_a_run_with_hosts_of_others(client, teams):  # noqa: F811
    ids, wendy, vera = teams
    run = start(client, "update", *ids.values())
    finish(client, run)
    only_db = start(client, "search", ids["db1"])
    finish(client, only_db)
    listed_runs = {r["id"]: r for r in vera.get("/api/runs").json()}
    assert set(listed_runs) == {run} and listed_runs[run]["hosts"] == ["web1", "web2"] and listed_runs[run]["counts"] == {"changed": 2}
    seen = vera.get(f"/api/runs/{run}")
    assert seen.json()["partial"] and "db1" not in seen.text and client.get(f"/api/runs/{run}").json()["partial"] is False
    with vera.stream("GET", f"/api/runs/{run}/stream") as lines:
        text = "".join(lines.iter_text())
    assert "web1" in text and "db1" not in text
    for path in (f"/api/runs/{only_db}", f"/api/runs/{only_db}/stream", f"/api/runs/{run}/output?host=db1&step=search"):
        assert vera.get(path).status_code == 404, path
    assert vera.get(f"/api/runs/{run}/output?host=web1&step=search").status_code == 200
    assert wendy.post(f"/api/runs/{run}/stop").json()["code"] == "other_hosts"
    assert wendy.post(f"/api/runs/{run}/retry", json={"hosts": ["db1"]}).status_code == 404
    assert "db1" not in vera.get("/api/reports", params={"since": 1, "until": 1e8}).text
    assert {h["name"] for h in vera.get("/api/reports", params={"since": time.time() - 999, "until": time.time() + 9, "hosts": f"{ids['db1']},{ids['web1']}"}).json()["hosts"]} == {"web1"}


def test_a_deleted_host_leaves_nothing_to_the_next_one(client, teams):  # noqa: F811
    """SQLite gives its number to the next host."""
    ids, _, vera = teams
    run = start(client, "search", ids["db1"])
    finish(client, run)
    client.delete(f"/api/hosts/{ids['db1']}")
    assert add(client, "web3", tags=["web"]) == ids["db1"]
    assert vera.get(f"/api/runs/{run}").status_code == 404


def test_while_it_runs_only_theirs_arrive(client, teams):  # noqa: F811
    ids, _, vera = teams
    client.app.state.manager.run_step = FakeSteps(seconds=dict.fromkeys(ids, .05))
    run = start(client, "search", *ids.values())
    with vera.stream("GET", f"/api/runs/{run}/stream") as lines:
        text = "".join(lines.iter_text())
    assert '"end": true' in text and "web2" in text and "db1" not in text


def test_schedules_and_hours_of_others(client, teams):  # noqa: F811
    ids, wendy, vera = teams
    body = {"name": "all", "kind": "update", "days": [0], "time": "04:00", "timezone": "UTC", "target": "all"}
    client.post("/api/schedules", json=body)
    client.post("/api/schedules", json={**body, "name": "web", "target": "tag", "tag": "web"})
    client.post("/api/schedules", json={**body, "name": "db", "target": "hosts", "hosts": [ids["db1"]]})
    assert [(s["name"], s["count"], s["partial"]) for s in vera.get("/api/schedules").json()] == [("all", 2, True), ("web", 2, False)]
    saved = {s["name"]: s["id"] for s in client.get("/api/schedules").json()}
    assert wendy.post(f"/api/schedules/{saved['all']}/run").json()["code"] == "other_hosts"
    policy = {"name": "Default", "hours": {"days": [(time.gmtime().tm_wday + 3) % 7], "since": "00:00", "until": "00:01", "timezone": "UTC"}}
    assert client.put("/api/policies/1", json=policy).status_code == 200
    ask = {"kind": "update", "hosts": [ids["web1"]]}
    assert wendy.post("/api/runs", json=ask).json()["code"] == "outside_hours"
    assert wendy.post("/api/runs", json={**ask, "force": True}).json()["code"] == "not_allowed"
    assert client.post("/api/runs", json={**ask, "force": True}).status_code == 201


def test_invitations(client):  # noqa: F811
    made = client.post("/api/users", json={"name": "ana", "role": "admin", "tags": ["web"]}).json()
    ana = browser(client)
    assert ana.post("/api/login", json={"name": "ana", "password": ""}).status_code == 403
    assert ana.post("/api/invitation", json={"token": "x", "password": PASSWORD}).json()["code"] == "link_expired"
    assert ana.post("/api/invitation", json={"token": made["token"], "password": PASSWORD}).status_code == 200
    assert ana.post("/api/invitation", json={"token": made["token"], "password": "another password"}).status_code == 403
    assert ana.get("/api/session").json()["role"] == "admin" and ana.get("/api/session").json()["tags"] == []   # an admin sees all
    again = client.post(f"/api/users/{made['id']}/link").json()["token"]
    assert again not in client.get("/api/users").text
    in_db(client, "update", "users", made["id"], invite_until=time.time() - 1)
    assert ana.post("/api/invitation", json={"token": again, "password": PASSWORD}).json()["code"] == "link_expired"
    for name in ("schedule:x", "key:x", "system", " "):
        assert client.post("/api/users", json={"name": name, "role": "viewer"}).status_code == 422
    assert client.post("/api/users", json={"name": "ANA", "role": "viewer"}).json()["code"] == "name_taken"


def test_nobody_is_left_outside_or_inside(client):  # noqa: F811
    me = client.get("/api/users").json()[0]["id"]
    assert client.put(f"/api/users/{me}", json={"role": "viewer"}).json()["code"] == "last_admin"
    assert client.delete(f"/api/users/{me}").json()["code"] == "yourself"
    client.post("/api/users", json={"name": "bea", "role": "admin"})       # has not chosen a password yet
    assert client.put(f"/api/users/{me}", json={"role": "viewer"}).json()["code"] == "last_admin"
    carl = enter(client, "carl", "operator")
    assert carl.get("/api/hosts").status_code == 200
    assert client.put(f"/api/users/{carl.number}", json={"role": "viewer", "disabled": True}).status_code == 200
    assert carl.get("/api/hosts").status_code == 401
    assert carl.post("/api/login", json={"name": "carl", "password": PASSWORD}).json()["code"] == "disabled"
    assert carl.post("/api/login", json={"name": "carl", "password": "x"}).json()["code"] == "wrong_login"
    client.put(f"/api/users/{carl.number}", json={"role": "viewer"})
    assert carl.post("/api/login", json={"name": "carl", "password": PASSWORD}).status_code == 200
    assert client.delete(f"/api/users/{carl.number}").status_code == 200 and carl.get("/api/hosts").status_code == 401


def test_second_factor_for_everyone(client):  # noqa: F811
    dora = enter(client, "dora", "operator")
    assert client.put("/api/security", json={"second_factor": True}).json()["code"] == "second_factor_first"
    secret = client.post("/api/second-factor/start", json={"password": PASSWORD}).json()["secret"]
    assert client.post("/api/second-factor", json={"code": auth.totp(secret, int(time.time() // auth.STEP))}).status_code == 200
    assert client.put("/api/security", json={"second_factor": True}).status_code == 200
    assert client.get("/api/hosts").status_code == 200
    assert dora.get("/api/session").json()["held_back"] is True
    for path in ("/api/hosts", "/api/runs", "/api/repositories"):
        assert dora.get(path).json()["code"] == "second_factor_required"
    assert dora.post("/api/passkeys/start", json={"password": PASSWORD}).json()["code"] == "second_factor_required"
    mine = dora.post("/api/second-factor/start", json={"password": PASSWORD}).json()["secret"]
    assert dora.post("/api/second-factor", json={"code": auth.totp(mine, int(time.time() // auth.STEP))}).status_code == 200
    assert dora.get("/api/hosts").status_code == 200
    assert dora.post("/api/second-factor/remove", json={"name": "", "password": PASSWORD, "code": "1"}).json()["code"] == "second_factor_required"
    assert client.post(f"/api/users/{dora.number}/second-factor/remove").status_code == 200 and dora.get("/api/hosts").status_code == 401


def test_keys_for_programs(client, teams):  # noqa: F811
    ids, *_ = teams
    made = client.post("/api/api-keys", json={"name": "panel", "role": "viewer", "tags": ["web"]}).json()
    does = client.post("/api/api-keys", json={"name": "robot", "role": "operator"}).json()
    assert made["key"].startswith(PROJECT + "_") and made["key"] not in client.get("/api/api-keys").text
    assert made["key"].encode() not in client.app.state.db.path.read_bytes()
    program = browser(client, headers={"Authorization": f"Bearer {made['key']}"})
    robot = browser(client, headers={"Authorization": f"Bearer {does['key']}"})
    assert [h["name"] for h in program.get("/api/hosts").json()] == ["web1", "web2"]
    assert program.post("/api/runs", json={"kind": "search", "hosts": [ids["web1"]]}).status_code == 403
    run = robot.post("/api/runs", json={"kind": "search", "hosts": [ids["db1"]]})
    assert run.status_code == 201 and finish(client, run.json()["id"])["user"] == "key:robot"
    for who in (program, robot):        # neither the settings nor the account of anyone
        assert who.get("/api/users").status_code == who.get("/api/passkeys").status_code == 403
        assert who.put("/api/password", json={"current": PASSWORD, "password": PASSWORD}).status_code in (403, 409)
    assert client.post("/api/api-keys", json={"name": "x", "role": "admin"}).status_code == 422
    summary = program.get("/api/summary").json()
    assert summary["hosts"] == 2 and summary["pending"] == 0 and summary["running"] == 0
    text = robot.get("/api/metrics").text
    assert f'{PROJECT}_host_pending_packages{{host="db1"}} 1' in text and "db1" not in program.get("/api/metrics").text
    # With a bad key, the open session of the browser does not help.
    assert client.get("/api/hosts", headers={"Authorization": "Bearer nothing"}).status_code == 401
    in_db(client, "update", "api_keys", made["id"], expires=time.time() - 1)
    assert program.get("/api/hosts").status_code == 401
    client.delete(f"/api/api-keys/{does['id']}")
    assert robot.get("/api/hosts").status_code == 401


class Company:
    """A service of identity, which signs for real."""
    issuer = "https://login.example.com/one"

    def __init__(self):
        self.key, self.said, self.forms = rsa.generate_private_key(65537, 2048), {}, []

    def token(self, key=None, kind="RS256", **more):
        head = {"alg": kind, "kid": "k1"}
        said = {"iss": self.issuer, "aud": "app", "sub": "123", "exp": time.time() + 300, "nonce": self.nonce, "preferred_username": "lola", **self.said, **more}
        text = ".".join(sso.encode(json.dumps(x).encode()) for x in (head, said))
        return text + "." + sso.encode((key or self.key).sign(text.encode(), padding.PKCS1v15(), hashes.SHA256()))

    def ask(self, url, form=None, headers=None):
        numbers = self.key.public_key().public_numbers()
        if url.endswith("/openid-configuration"):
            return {"issuer": self.issuer, "authorization_endpoint": f"{self.issuer}/auth", "token_endpoint": f"{self.issuer}/token", "jwks_uri": f"{self.issuer}/keys"}
        if url.endswith("/keys"):
            return {"keys": [{"kty": "RSA", "kid": "k1", "n": sso.encode(numbers.n.to_bytes(256)), "e": sso.encode(numbers.e.to_bytes(3))}]}
        self.forms.append((form, headers))
        return {"id_token": self.token()}


@pytest.fixture
def company(client):  # noqa: F811
    there = Company()
    client.app.state.sso.ask = there.ask
    in_db(client, "run", "UPDATE users SET name = 'lola', language = 'es' WHERE id = 1")      # the first one has the same name as who will arrive
    there.body = {"enabled": True, "issuer": there.issuer, "client_id": "app", "secret": "very-secret", "rules": [
        {"who": "admins", "role": "admin"}, {"who": "web-team", "role": "operator", "tags": ["web"]}, {"who": "@example.com", "role": "viewer"}]}
    assert client.put("/api/sso", json=there.body).status_code == 200

    def go(**more):
        one = browser(client, follow_redirects=False)
        place = one.get("/api/sso/start").headers["location"]
        asked = {k: v[0] for k, v in parse_qs(urlsplit(place).query).items()}
        there.nonce, there.asked = asked["nonce"], asked
        return one, one.get("/api/sso/callback", params={"code": "c", "state": asked["state"], **more})
    there.go = go
    return there


def test_the_account_of_the_company(client, teams, company):  # noqa: F811
    assert "very-secret" not in client.get("/api/sso").text and b"very-secret" not in client.app.state.db.path.read_bytes()
    company.said = {"groups": ["staff", "web-team"]}
    lola, reply = company.go()
    assert reply.headers["location"] == "/" and lola.get("/api/session").json()["user"] == "lola (2)"     # not the one that was here
    assert lola.get("/api/session").json()["role"] == "operator" and len(lola.get("/api/hosts").json()) == 2
    form, headers = company.forms[0]
    assert form["code_verifier"] and form["redirect_uri"].endswith("/api/sso/callback") and headers["Authorization"].startswith("Basic ")
    assert company.asked["code_challenge_method"] == "S256"
    # Nothing that would open the door without the service.
    for path, body in (("/api/passkeys/start", {"password": ""}), ("/api/second-factor/start", {"password": ""})):
        assert lola.post(path, json=body).json()["code"] == "managed_elsewhere"
    number = next(u["id"] for u in client.get("/api/users").json() if u["external"])
    assert client.post(f"/api/users/{number}/link").json()["code"] == "managed_elsewhere"
    assert client.put(f"/api/users/{number}", json={"role": "admin"}).json()["code"] == "managed_elsewhere"
    assert lola.get("/api/session").json()["language"] == "es"
    company.said = {"groups": ["admins"]}                  # the rules are looked at each time
    lola, _ = company.go()
    assert lola.get("/api/session").json()["role"] == "admin" and len(client.get("/api/users").json()) == 4
    assert lola.post("/api/copy", json={"password": "", "secret": "a secret for it"}).status_code == 200
    in_db(client, "run", "UPDATE sessions SET created = created - 700")
    assert lola.post("/api/copy", json={"password": "", "secret": "a secret for it"}).json()["code"] == "sign_in_again"
    in_db(client, "run", "UPDATE sessions SET created = created - 43200 WHERE user_id = ?", number)
    assert lola.get("/api/hosts").status_code == 401
    lola, _ = company.go()
    company.said = {"groups": ["nobody"]}                   # no longer in the company
    _, reply = company.go()
    assert reply.headers["location"] == "/#/sso/sso_not_allowed" and lola.get("/api/hosts").status_code == 401
    company.said = {"email": "lola@example.com", "email_verified": False}
    assert "sso_not_allowed" in company.go()[1].headers["location"]
    company.said["email_verified"] = True
    assert company.go()[0].get("/api/session").json()["role"] == "viewer"
    client.put(f"/api/users/{number}", json={"role": "viewer", "disabled": True})
    assert company.go()[1].headers["location"].endswith("disabled")


def test_what_the_service_did_not_say(client, company):  # noqa: F811
    company.said = {"groups": ["admins"]}
    good = company.token
    strange = rsa.generate_private_key(65537, 2048)
    for change in ({"key": strange}, {"aud": "other"}, {"iss": "https://evil.example.com"}, {"exp": time.time() - 999}, {"nonce": "x"},
                   {"kind": "none"}, {"kind": "HS256"}, {"azp": "other"}, {"sub": ""}):
        company.token = lambda change=change: good(**change)
        lola, reply = company.go()
        assert reply.headers["location"] == "/#/sso/sso_failed" and lola.get("/api/hosts").status_code == 401, change
    company.token = good
    # The answer of one browser does not sign in another, nor twice.
    first = browser(client, follow_redirects=False)
    state = parse_qs(urlsplit(first.get("/api/sso/start").headers["location"]).query)["state"][0]
    for who in (browser(client, follow_redirects=False), first):
        assert who.get("/api/sso/callback", params={"code": "c", "state": state}).headers["location"] == "/#/sso/sso_again"
    assert company.go(error="access_denied")[1].headers["location"] == "/#/sso/sso_failed"


def test_settings_of_the_service(client, company):  # noqa: F811
    body = {**company.body, "secret": None}
    assert client.put("/api/sso", json=body).status_code == 200
    assert client.put("/api/sso", json={**body, "client_id": "other"}).json()["code"] == "secret_again"
    assert client.put("/api/sso", json={**body, "rules": []}).json()["code"] == "no_rules"
    assert client.put("/api/sso", json={**body, "issuer": "http://login.example.com/one", "secret": "x"}).status_code == 422
    assert "Write it exactly" in client.put("/api/sso", json={**body, "issuer": company.issuer + "/", "secret": "x"}).json()["message"]
    assert client.get("/api/session").json()["sso"] == "login.example.com"
    assert client.put("/api/sso", json={**body, "enabled": False}).status_code == 200
    lola = browser(client, follow_redirects=False)
    assert client.get("/api/session").json()["sso"] == "" and lola.get("/api/sso/start").status_code == 404


def test_the_trail(client, teams):  # noqa: F811
    client.post("/api/users", json={"name": "=cmd()", "role": "viewer"})
    rows = client.get("/api/audit", params={"action": "user_added", "text": "wendy"}).json()
    assert [(r["user"], r["target"], r["address"]) for r in rows] == [("admin", "wendy: operator (web)", "testclient")]
    assert client.get("/api/audit", params={"text": "%"}).json() == [] and client.get("/api/audit", params={"until": 1}).json() == []
    options = client.get("/api/audit/options").json()
    assert "link_used" in options["actions"] and "wendy" in options["users"]
    in_db(client, "audit", "=cmd()", "login")
    reply = client.get("/api/audit/export")
    assert "attachment" in reply.headers["content-disposition"] and "'=cmd()" in reply.text and ",=cmd()" not in reply.text
    assert client.get("/api/audit").json()[0]["action"] == "audit_exported"


def test_sending_it_to_another_server(client):  # noqa: F811
    server, got = socket.create_server(("127.0.0.1", 0)), []
    port = server.getsockname()[1]

    def listen():
        while True:
            try:
                with server.accept()[0] as one:
                    text = b""
                    while more := one.recv(65536):
                        text += more
                    got.append(text.decode())
            except OSError:
                return
    threading.Thread(target=listen, daemon=True).start()
    body, forwarder = {"enabled": True, "host": "127.0.0.1", "port": port, "protocol": "tcp"}, client.app.state.forwarder
    assert client.put("/api/audit/forward", json=body).status_code == 200
    client.post("/api/api-keys", json={"name": 'a"]b', "role": "viewer"})
    client.portal.call(forwarder.tick)
    time.sleep(.1)
    assert ' test ' in got[0] and 'target="a\\"\\]b: viewer"' in got[1] and "setup" not in got[1]      # nothing from before
    length, _, rest = got[1].partition(" ")
    assert rest.encode()[int(length):int(length) + 1] in (b"", *(b"%d" % n for n in range(10)))
    server.shutdown(socket.SHUT_RDWR)       # closing is not enough while someone waits on it
    server.close()
    client.delete("/api/api-keys/1")
    client.portal.call(forwarder.tick)
    assert "Cannot connect" in client.get("/api/audit/forward").json()["error"]
    server = socket.create_server(("127.0.0.1", port))
    threading.Thread(target=listen, daemon=True).start()
    client.portal.call(forwarder.tick)
    time.sleep(.1)
    assert "api_key_deleted" in got[-1] and client.get("/api/audit/forward").json()["error"] == ""
    server.shutdown(socket.SHUT_RDWR)       # closing is not enough while someone waits on it
    server.close()
    assert client.put("/api/audit/forward", json={**body, "port": port}).status_code == 400


def test_one_line_is_one_line():
    row = {"id": 1, "time": 0, "user": "x\n<13>1 fake", "action": "login_failed", "target": "", "address": ""}
    assert b"\n" not in trail.message(row, "app", "here") and trail.message(row, "app", "here").startswith(b"<108>1 1970-01-01T00:00:00.000Z here app - login_failed [")


def test_who_was_here_before_goes_on_being_admin(web):  # noqa: F811
    first = web()
    sign_up(first)
    assert first.get("/api/session").json()["role"] == "admin"
