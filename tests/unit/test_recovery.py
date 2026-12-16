"""Policies, snapshots of a platform and going back."""
import time

import pytest
import yaml
from fake_pve import TOKEN, FakePVE
from helpers import FakeProvider, FakeSteps, make_hosts
from test_web import add, client, finish, host, web  # noqa: F401

import health_check
import packages
from app import manager as manager_module
from app.engine import Engine
from app.errors import UserError
from app.fleet import Workspace
from app.integrations.proxmox import NoAnswer, Proxmox
from app.manager import ROWS
from app.runner import StepResult

SECRET = TOKEN.rpartition("=")[2]


@pytest.fixture
def pve(tmp_path):
    fake = FakePVE({101: {"name": "web1"}, 102: {"name": "db", "type": "qemu", "node": "pve2"},
                    103: {"name": "nas", "feature": False}, 900: {"name": "base", "template": 1}}, tmp_path)
    yield fake
    fake.close()


@pytest.fixture(autouse=True)
def quick(monkeypatch):
    monkeypatch.setattr(Proxmox, "poll", 0.01)
    monkeypatch.setattr(Engine, "boot_poll", 0.01)


def config(pve, **values):
    return {"url": pve.url, "token_id": "updates@pve!lab", "fingerprint": pve.fingerprint, **values}


def connect(pve, **values):
    return Proxmox(config(pve, **values), SECRET)


# The integration

def test_guests(pve):
    assert connect(pve).guests() == [
        {"ref": "101", "name": "web1", "detail": "CT 101"}, {"ref": "102", "name": "db", "detail": "VM 102"},
        {"ref": "103", "name": "nas", "detail": "CT 103"}]


@pytest.mark.parametrize("ref", ["101", "102"])
def test_snapshot_and_back(pve, ref):
    provider, guest = connect(pve), pve.guests[int(ref)]
    assert provider.create(ref, "update-1") == provider.create(ref, "update-1") == "update-1"
    provider.rollback(ref, "update-1")
    assert guest["status"] == "running", "it must be started again"
    guest["status"] = "stopped"
    provider.rollback(ref, "update-1")
    assert guest["status"] == "running", "it was off, perhaps because of the update: it is checked next"
    pve.backend.start = lambda vmid: 1 / 0
    with pytest.raises(UserError, match="could not be started"):
        provider.rollback(ref, "update-1")
    provider.delete(ref, "update-1")
    provider.delete(ref, "update-1")
    assert guest["snapshots"] == {}
    with pytest.raises(UserError, match="no longer exists"):
        provider.rollback(ref, "update-1")


@pytest.mark.parametrize("arrives", [True, False])
def test_a_server_that_is_slow_to_answer(pve, monkeypatch, arrives):
    """It went back, and then it did not answer: the order to start may have arrived or not."""
    provider, guest, real, silent = connect(pve), pve.guests[101], Proxmox._call, []
    provider.create("101", "update-1")

    def call(self, method, path, **values):
        kind = "start" if path.endswith("/start") else "task" if "/tasks/" in path else "state" if path.endswith("/current") else ""
        if kind and silent.count(kind) < 2:
            silent.append(kind)
            if kind == "start" and arrives:
                real(self, method, path, **values)
            raise NoAnswer("Error 596: Connection timed out")
        return real(self, method, path, **values)
    monkeypatch.setattr(Proxmox, "_call", call)
    provider.rollback("101", "update-1")
    assert guest["status"] == "running" and {"task", "state", "start"} == set(silent)
    silent.clear()
    monkeypatch.setattr(Proxmox, "patience", 0)         # not for ever
    with pytest.raises(UserError, match="596"):
        provider.rollback("101", "update-1")


def test_what_the_platform_refuses(pve):
    provider = connect(pve)
    for ref, reason in (("103", "cannot have snapshots"), ("555", "does not exist")):
        with pytest.raises(UserError, match=reason):
            provider.create(ref, "update-1")
    pve.fail_next = "storage is full"
    with pytest.raises(UserError, match="storage is full"):
        provider.create("101", "update-1")


def test_the_token_is_only_sent_to_the_known_server(pve):
    with pytest.raises(UserError, match="not signed"):
        connect(pve, fingerprint="").guests()
    with pytest.raises(UserError, match="has changed"):
        connect(pve, fingerprint="00:11").guests()
    assert pve.requests == []
    assert connect(pve, fingerprint="").read_fingerprint() == pve.fingerprint
    with pytest.raises(UserError, match="token is not valid"):
        Proxmox(config(pve), "wrong").guests()


@pytest.mark.parametrize("wrong", [{"url": "http://pve.example.com"}, {"url": "https://a/b"}, {"url": "x"},
                                   {"url": "https://a:b"}, {"token_id": "root"}, {"token_id": "a@b!c\r\nX: y"}])
def test_wrong_settings_of_the_integration(wrong):
    with pytest.raises(UserError):
        Proxmox({"url": "https://pve.example.com", "token_id": "a@pve!b", **wrong}, "x")


# The engine

def test_goes_back_on_its_own_only_if_asked(start):
    for wanted, expected in ((False, "failed"), (True, "reverted")):
        hosts, provider = make_hosts("a", "b"), FakeProvider()
        for h in hosts:
            h.auto_rollback = wanted
        steps = FakeSteps(fail=[("a", "check_after")])
        original = steps.__class__.__call__

        class Healed(FakeSteps):
            """Healthy again once it is back at the snapshot."""
            def __call__(self, host, step, *rest):
                if any(c[0] == "rollback" for c in provider.calls):
                    self.fail.clear()
                return original(self, host, step, *rest)
        engine = start(hosts, Healed(fail=[("a", "check_after")]), provider=provider)
        state = engine.run.state
        assert (state.hosts["a"].status, state.hosts["b"].status, state.status) == (expected, "changed", "failed")
        assert [c[0] for c in provider.calls].count("rollback") == int(wanted)
        if wanted:
            assert state.hosts["b"].steps["rollback"].status == "skipped"


def test_no_rollback_for_what_the_update_did_not_touch(start):
    hosts, provider = make_hosts("a"), FakeProvider()
    hosts[0].auto_rollback = True
    engine = start(hosts, FakeSteps(fail=[("a", "check_before")]), provider=provider)
    assert engine.run.state.hosts["a"].status == "failed" and provider.calls == []


def test_a_failed_automatic_rollback_is_told(start):
    class Broken(FakeProvider):
        def rollback(self, ref, snapshot_id):
            raise UserError("there is a newer snapshot")
    hosts = make_hosts("a")
    hosts[0].auto_rollback = True
    engine = start(hosts, FakeSteps(fail=[("a", "upgrade")]), provider=Broken())
    assert engine.run.state.hosts["a"].status == "failed"
    assert "could not go back on its own either: there is a newer snapshot" in engine.run.state.hosts["a"].message


@pytest.mark.parametrize("snapshot, provider, result", [
    ("available", False, ("changed", "skipped")), ("available", True, ("changed", "changed")),
    ("always", False, ("failed", "failed")), ("never", True, ("changed", "skipped"))])
def test_when_to_take_snapshots(start, snapshot, provider, result):
    hosts = make_hosts("a")
    hosts[0].snapshot = snapshot
    engine = start(hosts, FakeSteps(), provider=FakeProvider() if provider else None)
    a = engine.run.state.hosts["a"]
    assert (a.status, a.steps["snapshot"].status) == result


def test_units_that_failed_before_are_known_after(start):
    class Steps(FakeSteps):
        def __call__(self, host, step, *rest):
            result = super().__call__(host, step, *rest)
            return StepResult("ok", data={"failed_units": ["old.service"]}) if step == "check_before" else result
    steps = Steps()
    start(["a"], steps)
    assert steps.variables["a", "check_after"] == {"update_failed_units": ["old.service"]}


# The web

def integrate(client, pve, **values):
    body = {"kind": "proxmox", "name": "lab", "config": config(pve), "secret": SECRET, **values}
    return client.post("/api/integrations", json=body)


def protected(client, pve, **values):
    integration = integrate(client, pve).json()["id"]
    return add(client, integration_id=integration, snapshot_ref="101", **values)


def test_integrations(client, pve):
    assert integrate(client, pve, secret="wrong").json()["message"] == "The token is not valid."
    number = integrate(client, pve).json()["id"]
    listed = client.get("/api/integrations")
    assert SECRET not in listed.text and listed.json()["saved"][0]["name"] == "lab"
    assert len(client.get(f"/api/integrations/{number}/guests").json()) == 3
    body = {"kind": "proxmox", "name": "renamed", "config": config(pve)}
    assert client.put(f"/api/integrations/{number}", json=body).status_code == 200
    body["config"]["url"] = "https://pve.example.com"
    assert client.put(f"/api/integrations/{number}", json=body).json()["code"] == "secret_again"
    body = {"kind": "proxmox", "config": {**config(pve), "fingerprint": ""}}
    assert client.post("/api/integrations/fingerprint", json=body).json() == {"fingerprint": pve.fingerprint}
    add(client, integration_id=number, snapshot_ref="101")
    assert client.delete(f"/api/integrations/{number}").json()["code"] == "integration_in_use"


def test_update_then_go_back(client, pve):
    host_id = protected(client, pve)
    run = finish(client, start_run(client, "update", host_id))
    assert "snapshot" in run["steps"] and len(pve.guests[101]["snapshots"]) == 1
    snapshot = client.get("/api/hosts").json()[0]["snapshots"][0]
    path = f"/api/snapshots/{snapshot['id']}/rollback"
    assert client.post(path, json={"name": "other"}).json()["code"] == "wrong_confirmation"
    run = finish(client, client.post(path, json={"name": "web1"}).json()["id"])
    assert (run["kind"], run["steps"], run["status"]) == ("rollback", ["rollback", "search"], "ok")
    saved = client.get("/api/hosts").json()[0]
    assert saved["updated"] is None and len(saved["packages"]) == 1 and pve.guests[101]["status"] == "running"
    assert client.delete(f"/api/snapshots/{snapshot['id']}").status_code == 200
    assert pve.guests[101]["snapshots"] == {} and client.get("/api/hosts").json()[0]["snapshots"] == []


def test_a_failed_rollback_can_be_retried(client, pve):
    host_id = protected(client, pve)
    finish(client, start_run(client, "update", host_id))
    snapshot = client.get("/api/hosts").json()[0]["snapshots"][0]
    pve.fail_next = "guest is locked"
    run_id = client.post(f"/api/snapshots/{snapshot['id']}/rollback", json={"name": "web1"}).json()["id"]
    assert "guest is locked" in finish(client, run_id)["hosts"][0]["message"]
    client.post(f"/api/runs/{run_id}/retry", json={})
    assert finish(client, run_id)["status"] == "ok"


def test_a_snapshot_of_another_machine_is_not_used(client, pve):
    host_id = protected(client, pve)
    finish(client, start_run(client, "update", host_id))
    snapshot = client.get("/api/hosts").json()[0]["snapshots"][0]
    client.put(f"/api/hosts/{host_id}", json=host(client, integration_id=1, snapshot_ref="102"))
    assert client.get("/api/hosts").json()[0]["snapshots"] == []
    reply = client.post(f"/api/snapshots/{snapshot['id']}/rollback", json={"name": "web1"})
    assert reply.status_code == 400 and "another machine" in reply.json()["message"]


def test_old_snapshots_are_deleted_and_only_ours(client, pve):
    host_id = protected(client, pve)
    finish(client, start_run(client, "update", host_id))
    pve.guests[101]["snapshots"]["mine"] = {"name": "mine"}
    manager = client.app.state.manager

    def expire():
        client.portal.call(manager.expire)
        return set(pve.guests[101]["snapshots"])
    assert len(expire()) == 2, "they are recent"
    client.portal.call(age, manager)
    pve.fail_next = "storage is busy"
    assert len(expire()) == 2
    assert "storage is busy" in client.get("/api/hosts").json()[0]["snapshots"][0]["error"]
    assert expire() == {"mine"} and client.get("/api/hosts").json()[0]["snapshots"] == []


async def age(manager):
    manager.db.run("UPDATE snapshots SET created = ?", time.time() - 8 * 86400)


def test_policies(client, pve):
    assert [p["name"] for p in client.get("/api/policies").json()] == ["Default"]
    policy = {"name": "Careful", "security_only": True, "exclude": ["linux-image-*"], "snapshot": "always"}
    number = client.post("/api/policies", json=policy).json()["id"]
    host_id = add(client, policy_id=number)
    run = finish(client, start_run(client, "update", host_id))
    assert "no provider is configured" in run["hosts"][0]["message"]
    for wrong in (1, number):
        assert client.delete(f"/api/policies/{wrong}").json()["code"] == "policy_in_use"
    assert client.post("/api/policies", json={"name": "x", "exclude": ["-o"]}).json()["code"] == "invalid"
    assert client.put("/api/policies/1", json={"name": "Default", "reboot": "needed"}).status_code == 200


def test_a_database_of_the_previous_version(tmp_path, monkeypatch):
    from app import db as database
    with monkeypatch.context() as m:
        m.setattr(database, "MIGRATIONS", database.MIGRATIONS[:1])
        old = database.Database(tmp_path / "app.db")
        old.insert("keys", name="k", public="p", private=b"x", created=1)
        old.insert("hosts", name="a", address="a", port=22, user="u", key_id=1, host_key="k", critical=0, is_self=0,
                   tags="[]", checks="[]", created=1)
        old.close()
    new = database.Database(tmp_path / "app.db")
    row = new.one(f"{manager_module.ROWS} WHERE hosts.name = 'a'")
    assert (row["snapshot"], row["reboot_policy"], row["integration_id"]) == ("available", "never", None)


def start_run(client, kind, *ids):
    return client.post("/api/runs", json={"kind": kind, "hosts": list(ids)}).json()["id"]


# The modules

def test_choosing_packages():
    p = [{"name": n, "current": c, "candidate": "2", "security": s} for n, c, s in
         (("a", "1", True), ("b", "1", False), ("linux-image-6", "1", True), ("new", "", False))]
    names = lambda *args: ([x["name"] for x in packages.choose(p, *args)[0]], packages.choose(p, *args)[1])  # noqa: E731
    assert names(False, ["linux-image-*"]) == (["a", "b"], ["linux-image-6"])
    assert names(True, []) == (["a", "linux-image-6"], ["b", "new"])


@pytest.mark.parametrize("state, expected", [
    ('{"Status": "running"}', None), ('{"Status": "exited"}', "container web is exited"),
    ('{"Status": "running", "Health": {"Status": "starting"}}', "container web is starting"),
    ('{"Status": "running", "Health": {"Status": "healthy"}}', None), (None, "container web does not exist")])
def test_containers(monkeypatch, state, expected):
    done = type("Done", (), {"returncode": int(state is None), "stdout": state or ""})
    monkeypatch.setattr(health_check.shutil, "which", lambda name: name == "docker")
    monkeypatch.setattr(health_check.subprocess, "run", lambda *a, **k: done)
    assert health_check.problem({"type": "container", "name": "web"}, 1) == expected


def test_more_options_of_a_policy(client):
    options = {"removals": "stop", "restart_services": False, "keep_services": ["postgresql*", "user@1000"], "clean": True,
               "min_free_mb": 2000, "check_seconds": 120, "reboot": "always"}
    number = client.post("/api/policies", json={"name": "Slow", **options}).json()["id"]
    saved = next(p for p in client.get("/api/policies").json() if p["id"] == number)
    assert {name: saved[name] for name in options} == options
    add(client, policy_id=number)
    state = client.app.state
    workspace = Workspace(client.portal.call(state.db.all, ROWS), state.vault)
    yaml.SafeLoader.add_constructor("!unsafe", lambda loader, node: node.value)
    values = yaml.safe_load(workspace.inventory.read_text())["all"]["hosts"]["web1"]
    workspace.close()
    assert values["update_min_free_mb"] == {"/": 2000, "/boot": 100} and values["update_check_retries"] == 25
    assert (values["update_removals"], values["update_restart"], values["update_clean"], values["update_reboot"]) == ("stop", False, True, "always")
    assert values["update_restart_exclude_more"] == ["postgresql*", "user@1000"]
    for wrong in ({"check_seconds": 9999}, {"min_free_mb": 0}, {"keep_services": ["{{ x }}"]}, {"removals": "x"}):
        assert client.post("/api/policies", json={"name": "x", **wrong}).status_code == 422
