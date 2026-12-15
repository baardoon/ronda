"""Schedules and notifications."""
import json
import threading
import time
from datetime import datetime
from http.server import BaseHTTPRequestHandler, HTTPServer
from zoneinfo import ZoneInfo

import pytest
from helpers import FakeSteps
from test_web import add, client, finish, sign_up, web  # noqa: F401

from app.notify import Notifier, valid_url
from app.schedules import GRACE, next_time

MADRID = "Europe/Madrid"


@pytest.fixture(autouse=True)
def quick(monkeypatch):
    monkeypatch.setattr(Notifier, "waits", (0, 0, 0))


@pytest.fixture
def receiver():
    """A server that keeps what it is sent. `answers`: what it replies, in order."""
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = self.rfile.read(int(self.headers["Content-Length"]))
            server.received.append((self.path, json.loads(body)))
            self.send_response(server.answers.pop(0) if server.answers else 204)
            self.send_header("Location", "/elsewhere")
            self.end_headers()

        def log_message(self, *args):
            pass
    server = HTTPServer(("127.0.0.1", 0), Handler)
    server.received, server.answers = [], []
    server.url = f"http://127.0.0.1:{server.server_port}/hook/secret-part?k=1"
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server
    server.shutdown()
    server.server_close()


def at(text, zone=MADRID):
    return datetime.fromisoformat(text).replace(tzinfo=ZoneInfo(zone)).timestamp()


def schedule(client, **values):
    reply = client.post("/api/schedules", json={"name": "Nightly", "kind": "update", "days": list(range(7)),
                                                "time": "04:00", "timezone": MADRID, **values})
    assert reply.status_code == 201, reply.text
    return reply.json()["id"]


async def tick(client):
    client.app.state.scheduler.tick(time.time())


def due(client, late=0):
    """Make the only schedule due, and let the clock of the application see it."""
    async def make_due():
        client.app.state.db.run("UPDATE schedules SET next = ?", time.time() - late)
        await tick(client)
    client.portal.call(make_due)
    return client.get("/api/schedules").json()[0]


def hook(client, receiver, **values):
    reply = client.post("/api/webhooks", json={"name": "chat", "url": receiver.url, **values})
    assert reply.status_code == 201, reply.text
    return reply.json()["id"]


def wait(condition):
    for _ in range(500):
        if condition():
            return
        time.sleep(0.01)
    raise AssertionError("it does not happen")


# When

@pytest.mark.parametrize("days, after, expected", [
    ([0, 1, 2, 3, 4, 5, 6], "2026-12-15 03:59", "2026-12-15 04:00"),
    ([0, 1, 2, 3, 4, 5, 6], "2026-12-15 04:00", "2026-12-16 04:00"),
    ([1], "2026-12-15 04:00", "2026-12-22 04:00"),          # a Tuesday, only on Tuesdays
    ([6], "2026-12-15 12:00", "2026-12-20 04:00"),
    ([6], "2026-03-28 12:00", "2026-03-29 04:00"),          # the clocks change that night
    ([6], "2026-10-24 12:00", "2026-10-25 04:00"),
])
def test_next_time(days, after, expected):
    assert next_time(days, "04:00", MADRID, at(after)) == at(expected)


def test_an_hour_that_does_not_exist_or_happens_twice():
    assert next_time([6], "02:30", MADRID, at("2026-03-28 12:00")) == at("2026-03-29 03:30")
    first = next_time([6], "02:30", MADRID, at("2026-10-24 12:00"))
    assert next_time(range(7), "02:30", MADRID, first) == at("2026-10-26 02:30"), "only once that night"


# Schedules

def test_it_starts_on_its_own(client):  # noqa: F811
    add(client, "web1", tags=["lab"]), add(client, "web2"), add(client, "me", tags=["lab"], is_self=True)
    schedule(client, target="tag", tag="lab")
    saved = due(client)
    run = finish(client, saved["run_id"])
    assert [h["name"] for h in run["hosts"]] == ["web1"] and run["user"] == "schedule:Nightly"
    assert saved["count"] == 1 and saved["next"] > time.time()
    runs = len(client.get("/api/runs").json())
    client.portal.call(tick, client)
    assert len(client.get("/api/runs").json()) == runs, "only once"


def test_too_late_is_not_started(client, receiver):  # noqa: F811
    add(client)
    hook(client, receiver, language="es")
    schedule(client)
    saved = due(client, late=GRACE + 60)
    assert (saved["run_id"], saved["result"]) == (None, "missed") and client.get("/api/runs").json() == []
    wait(lambda: receiver.received)
    assert "Nightly no se ha iniciado" in receiver.received[0][1]["title"]


def test_paused_or_without_hosts(client):  # noqa: F811
    number = schedule(client)
    assert due(client)["result"] == "no_hosts"
    add(client)
    body = {"name": "Nightly", "kind": "update", "days": [0], "time": "04:00", "timezone": MADRID, "enabled": False}
    assert client.put(f"/api/schedules/{number}", json=body).status_code == 200
    due(client)
    assert client.get("/api/runs").json() == []


def test_hosts_in_another_run_are_left_out(web):  # noqa: F811
    client = web(FakeSteps(seconds={"web1": 0.3}))
    sign_up(client)
    first, _ = add(client, "web1"), add(client, "web2", address="192.0.2.2")
    schedule(client)
    running = client.post("/api/runs", json={"kind": "search", "hosts": [first]}).json()["id"]
    saved = due(client)
    assert saved["result"] == "busy: web1"
    assert [h["name"] for h in finish(client, saved["run_id"])["hosts"]] == ["web2"]
    finish(client, running)


@pytest.mark.parametrize("values", [
    {"days": []}, {"days": [7]}, {"time": "24:00"}, {"time": "4:00"}, {"timezone": "Mars/Base"},
    {"target": "tag"}, {"target": "hosts"}, {"kind": "rollback"}])
def test_wrong_schedules(client, values):  # noqa: F811
    body = {"name": "x", "kind": "update", "days": [0], "time": "04:00", "timezone": MADRID, **values}
    assert client.post("/api/schedules", json=body).status_code == 422


# Notifications

def test_what_each_webhook_wants(web, receiver):  # noqa: F811
    client = web(FakeSteps(fail={("web2", "upgrade")}))
    sign_up(client)
    ids = [add(client, "web1"), add(client, "web2", address="192.0.2.2")]
    hook(client, receiver, wanted="problems")
    finish(client, client.post("/api/runs", json={"kind": "search", "hosts": ids}).json()["id"])
    finish(client, client.post("/api/runs", json={"kind": "update", "hosts": ids}).json()["id"])
    wait(lambda: receiver.received)
    time.sleep(0.1)
    (path, message), = receiver.received
    assert path == "/hook/secret-part?k=1"
    assert "1 of 2 hosts with problems" in message["text"] == message["content"] and "web2: " in message["message"]
    assert message["run"]["hosts"] == {"web1": "changed", "web2": "failed"}


def test_pending_packages_are_told(client, receiver):  # noqa: F811
    hook(client, receiver, wanted="changes")
    finish(client, client.post("/api/runs", json={"kind": "search", "hosts": [add(client)]}).json()["id"])
    wait(lambda: receiver.received)
    assert "pending on 1 hosts" in receiver.received[0][1]["title"]


def test_retries_and_the_address_is_never_shown(client, receiver, tmp_path, caplog):  # noqa: F811
    number = hook(client, receiver, wanted="always")
    receiver.answers = [500, 302]
    run = {"kind": "search", "hosts": [add(client)]}
    finish(client, client.post("/api/runs", json=run).json()["id"])
    wait(lambda: len(receiver.received) == 3 and client.get("/api/webhooks").json()[0]["sent"])
    assert client.get("/api/webhooks").json()[0]["error"] == ""
    receiver.answers = [404] * 4
    finish(client, client.post("/api/runs", json=run).json()["id"])
    wait(lambda: client.get("/api/webhooks").json()[0]["error"])
    reply = client.post(f"/api/webhooks/{number}/test")
    assert reply.status_code == 400 and "404" in reply.text
    assert all(path != "/elsewhere" for path, _ in receiver.received)
    shown = client.get("/api/webhooks").text + client.get("/api/audit").text + reply.text + caplog.text
    assert "secret-part" not in shown
    assert b"secret-part" not in b"".join(p.read_bytes() for p in tmp_path.glob("app.db*"))


def test_editing_keeps_the_address(client, receiver):  # noqa: F811
    number = hook(client, receiver)
    assert client.put(f"/api/webhooks/{number}", json={"name": "other", "wanted": "always"}).status_code == 200
    assert client.post(f"/api/webhooks/{number}/test").status_code == 200
    assert receiver.received[0][0] == "/hook/secret-part?k=1"
    assert client.delete(f"/api/webhooks/{number}").status_code == 200 and client.get("/api/webhooks").json() == []


def test_closing_sends_what_is_left(client, receiver):  # noqa: F811
    hook(client, receiver, wanted="always")
    client.post("/api/runs", json={"kind": "search", "hosts": [add(client)]})
    client.__exit__(None, None, None)
    assert len(receiver.received) == 1


@pytest.mark.parametrize("url", ["ftp://example.com", "example.com", "http://", "http://u:p@example.com/",
                                 "http://example.com/a b", "http://example.com:99999/", "http://example.com/\r\nX: 1"])
def test_wrong_addresses(url):
    assert not valid_url(url)
