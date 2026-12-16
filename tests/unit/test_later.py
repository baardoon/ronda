"""Hosts that are off, what happened to each one, the page of snapshots and the copy of the application."""
import json
import socket
import time

import pytest
from fake_pve import TOKEN, FakePVE
from helpers import FakeSteps
from test_web import HEADERS, PASSWORD, add, client, finish, host, sign_up, start, web  # noqa: F401

from app import copies
from app import manager as manager_module
from app.integrations.proxmox import Proxmox
from app.inventory import parse_inventory
from app.runner import StepResult

DAY = 86400


class Switch(FakeSteps):
    """Hosts in `off` cannot be reached."""
    off = {"pc"}

    def __call__(self, name, step, *rest, **more):
        result = super().__call__(name, step, *rest, **more)
        return StepResult("failed", "Cannot connect.", unreachable=True) if name in self.off else result


@pytest.fixture
def server():
    """Something that answers, to know that a machine is on."""
    with socket.create_server(("127.0.0.1", 0)) as listening:
        yield listening.getsockname()[1]


@pytest.fixture
def dead():
    with socket.create_server(("127.0.0.1", 0)) as closed:
        port = closed.getsockname()[1]
    return port


def do(client, action, *args, **more):
    async def call():
        result = action(*args, **more)
        return await result if hasattr(result, "__await__") else result
    return client.portal.call(call)


def named(client, name):
    return next(h for h in client.get("/api/hosts").json() if h["name"] == name)


def test_off_is_not_a_failure_and_is_done_later(web, dead, server):
    client = web(Switch())
    sign_up(client)
    pc = add(client, "pc", address="127.0.0.1", port=dead, often_off=True)
    run = finish(client, start(client, "update", pc, add(client, "web1")))
    assert {h["name"]: h["status"] for h in run["hosts"]} == {"pc": "offline", "web1": "changed"} and run["status"] == "ok"
    saved = named(client, "pc")
    assert saved["status"] == "offline" and (saved["waiting"]["kind"], saved["waiting"]["user"]) == ("update", "admin")
    # A search does not replace the update it was waiting for.
    finish(client, start(client, "search", pc))
    assert named(client, "pc")["waiting"]["kind"] == "update"
    manager = client.app.state.manager
    do(client, manager.wake)
    assert not manager.active
    client.steps.off = set()
    do(client, client.app.state.db.update, "hosts", pc, port=server)
    do(client, manager.wake)
    wait = time.time() + 5
    while named(client, "pc")["status"] != "ok" and time.time() < wait:
        time.sleep(0.02)
    saved = named(client, "pc")
    assert (saved["status"], saved["waiting"]) == ("ok", None) and saved["updated"]


def test_what_was_left_can_be_cancelled_or_be_too_late(web, dead):
    client = web(Switch())
    sign_up(client)
    pc = add(client, "pc", address="127.0.0.1", port=dead, often_off=True)
    finish(client, start(client, "search", pc))
    assert client.delete(f"/api/hosts/{pc}/waiting").status_code == 200 and named(client, "pc")["waiting"] is None
    run = do(client, client.app.state.manager.start, "update", [pc], "admin", until=time.time() + 60)
    finish(client, run)
    left = named(client, "pc")["waiting"]
    assert left["until"] > time.time()
    do(client, client.app.state.db.update, "hosts", pc, waiting=json.dumps({**left, "until": time.time() - 1}))
    do(client, client.app.state.manager.wake)
    assert named(client, "pc")["waiting"] is None


def test_still_a_failure(web, dead, server):
    """If it is not usually off, or if it answers but does not let us in."""
    client = web(Switch())
    sign_up(client)
    number = add(client, "pc", address="127.0.0.1", port=dead)
    assert finish(client, start(client, "search", number))["status"] == "failed"
    client.put(f"/api/hosts/{number}", json=host(client, "pc", address="127.0.0.1", port=server, often_off=True))
    assert finish(client, start(client, "search", number))["status"] == "failed"
    assert named(client, "pc")["waiting"] is None


def test_history(client):  # noqa: F811
    number = add(client)
    first = finish(client, start(client, "search", number))["id"]
    second = finish(client, start(client, "update", number))["id"]
    rows = client.get(f"/api/hosts/{number}/history").json()
    assert [(r["run_id"], r["kind"], r["status"], len(r["packages"])) for r in rows] == \
        [(second, "update", "changed", 1), (first, "search", "ok", 0)]
    # The runs of previous versions are read from their files, once.
    do(client, client.app.state.db.run, "DELETE FROM history")
    do(client, client.app.state.manager.fill_history)
    assert client.get(f"/api/hosts/{number}/history").json() == rows


def test_results_not_seen(web):
    client = web(FakeSteps(fail={("web1", "search")}))
    sign_up(client)
    run = finish(client, start(client, "search", add(client)))["id"]
    assert client.get("/api/runs").json()[0]["seen"] is False
    client.post(f"/api/runs/{run}/seen")
    assert client.get("/api/runs").json()[0]["seen"] is True


# Snapshots

@pytest.fixture
def pve(tmp_path, monkeypatch):
    monkeypatch.setattr(Proxmox, "poll", 0.01)
    fake = FakePVE({101: {"name": "web1"}, 102: {"name": "db"}}, tmp_path)
    yield fake
    fake.close()


@pytest.fixture
def protected(client, pve):  # noqa: F811
    body = {"kind": "proxmox", "name": "lab", "secret": TOKEN.rpartition("=")[2],
            "config": {"url": pve.url, "token_id": "updates@pve!lab", "fingerprint": pve.fingerprint}}
    integration = client.post("/api/integrations", json=body).json()["id"]
    return add(client, integration_id=integration, snapshot_ref="101")


def taken(client, host_id, age, **more):
    db = client.app.state.db
    integration = named(client, "web1")["integration_id"]
    return do(client, db.insert, "snapshots", integration_id=integration, ref="101", name=f"update-{age}", host_id=host_id, run_id="",
              created=time.time() - age * DAY, **more)


def test_taken_by_hand_and_kept(client, pve, protected):  # noqa: F811
    number = client.post("/api/snapshots", json={"host_id": protected, "note": "before the new disk"}).json()["id"]
    pve.guests[101]["snapshots"]["mine"] = {"name": "mine", "description": "by me", "snaptime": 5}
    shown, = client.get("/api/snapshots").json()
    assert (shown["host"], shown["note"], shown["keep"], shown["usable"], shown["kind"]) == ("web1", "before the new disk", False, True, None)
    assert 6.9 * DAY < shown["expires"] - time.time() < 7 * DAY and shown["name"] in pve.guests[101]["snapshots"]
    assert client.get("/api/snapshots/others").json() == {
        "others": [{"host": "web1", "name": "mine", "created": 5, "detail": "by me"}], "gone": [], "errors": {}}
    client.put(f"/api/snapshots/{number}", json={"keep": True, "note": "x"})
    shown, = client.get("/api/snapshots").json()
    assert (shown["keep"], shown["note"], shown["expires"]) == (True, "x", None)
    del pve.guests[101]["snapshots"][shown["name"]]
    assert client.get("/api/snapshots/others").json()["gone"] == [number]
    assert client.post("/api/snapshots", json={"host_id": add(client, "b", address="192.0.2.9")}).status_code == 400


def test_how_long_they_are_kept(client, pve, protected):  # noqa: F811
    manager = client.app.state.manager
    names = lambda: [s["name"] for s in client.get("/api/snapshots").json()]  # noqa: E731
    for age in (1, 2, 3, 20):
        taken(client, protected, age)
    taken(client, protected, 30, keep=1)
    policy = client.get("/api/policies").json()[0]
    body = {k: v for k, v in policy.items() if k not in ("id", "hosts")}
    assert body["snapshot_days"] is None and body["snapshot_max"] == 0
    client.put("/api/policies/1", json={**body, "snapshot_days": 0})
    do(client, manager.expire)
    assert len(names()) == 5, "never deleted"
    client.put("/api/policies/1", json={**body, "snapshot_days": 10})
    do(client, manager.expire)
    assert names() == ["update-1", "update-2", "update-3", "update-30"]
    # No more than two, unless the host is failing: the old ones may be what it needs.
    client.put("/api/policies/1", json={**body, "snapshot_max": 2})
    do(client, client.app.state.db.update, "hosts", protected, status="failed")
    do(client, manager.expire)
    assert len(names()) == 4
    do(client, client.app.state.db.update, "hosts", protected, status="ok")
    do(client, manager.expire)
    assert names() == ["update-1", "update-2", "update-30"]
    assert manager_module.DEFAULTS["snapshot_days"] == 7


# The copy

SECRET = "correct horse battery"


def test_copy_and_restore(client, tmp_path, web, monkeypatch):  # noqa: F811
    add(client, "web1")
    folder = tmp_path / "repositories" / "one"
    folder.mkdir(parents=True)
    (folder / "site.yml").write_text("- hosts: all")
    assert client.post("/api/copy", json={"password": "wrong", "secret": SECRET}).json()["code"] == "wrong_password"
    assert client.post("/api/copy", json={"password": PASSWORD, "secret": "short"}).status_code == 422
    made = client.post("/api/copy", json={"password": PASSWORD, "secret": SECRET})
    assert made.status_code == 200 and b"OPENSSH" not in made.content and made.content.startswith(copies.MAGIC)

    from fastapi.testclient import TestClient

    from app.web import create_app
    other = tmp_path / "other"
    app = create_app(other, frontend="/nowhere", run_step=FakeSteps())
    with TestClient(app, headers=HEADERS) as fresh:
        send = lambda code, secret=SECRET, body=made.content: fresh.post(  # noqa: E731
            "/api/restore", content=body, headers={"X-Setup-Code": code, "X-Copy-Password": secret.replace(" ", "%20")})
        code = app.state.setup.value
        assert send("nope").json()["code"] == "wrong_code"
        assert "password of the copy is wrong" in send(code, "another password").text
        assert "not a copy" in send(code, body=b"x" * 100).text
        assert fresh.get("/api/session").json()["setup"] is True
        assert send(code).status_code == 200, send(code).text
        assert send(code).json()["code"] == "already_set_up"
        assert fresh.post("/api/login", json={"name": "admin", "password": PASSWORD}).status_code == 200
        assert [h["name"] for h in fresh.get("/api/hosts").json()] == ["web1"]
        assert finish(fresh, start(fresh, "search", 1))["status"] == "ok", "its key can be opened"
    assert (other / "repositories" / "one" / "site.yml").exists()
    # And it starts again with what it was given.
    with TestClient(create_app(other, frontend="/nowhere", run_step=FakeSteps()), headers=HEADERS) as again:
        assert again.get("/api/session").json()["setup"] is False


def test_a_copy_of_a_newer_version(client, tmp_path, monkeypatch):  # noqa: F811
    made = client.post("/api/copy", json={"password": PASSWORD, "secret": SECRET}).content
    monkeypatch.setattr(copies, "MIGRATIONS", [])
    with pytest.raises(Exception, match="newer version"):
        copies.unpack(made, SECRET, tmp_path / "x")


def test_behind_another_machine_it_cannot_be_known():
    names = {"a": "-F none -o UserKnownHostsFile=/x", "b": "-o ProxyJump=gate", "c": "-J gate"}
    hosts = parse_inventory(list(names), {n: {"ansible_host": "192.0.2.1", "update_often_off": True, "ansible_ssh_common_args": v}
                                          for n, v in names.items()})
    assert [h.often_off for h in hosts] == [True, False, False] and hosts[0].server == ("192.0.2.1", 22)


def test_the_reboot_is_looked_at_each_time(web):
    waiting = {"web1": True}

    class Rebooted(FakeSteps):
        def __call__(self, name, step, *rest, **more):
            result = super().__call__(name, step, *rest, **more)
            if step == "check_before":
                result.data = {"reboot_required": waiting[name]}
            return result
    client = web(Rebooted(pending={"packages": [], "removals": []}))
    sign_up(client)
    number = add(client)
    finish(client, start(client, "search", number))
    assert named(client, "web1")["reboot"]
    waiting["web1"] = False                  # someone rebooted it, and there is nothing to update
    finish(client, start(client, "update", number))
    assert not named(client, "web1")["reboot"]
