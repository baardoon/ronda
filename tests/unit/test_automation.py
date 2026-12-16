"""Schedules and notifications."""
import json
import socketserver
import sqlite3
import threading
import time
from datetime import datetime
from http.server import BaseHTTPRequestHandler, HTTPServer
from zoneinfo import ZoneInfo

import pytest
from helpers import FakeSteps
from test_web import add, client, finish, sign_up, web  # noqa: F401

from app import channels
from app.channels import valid_url
from app.notify import Notifier, describe
from app.state import HostState, RunState
from app.schedules import GRACE, next_time
from app.store import open_run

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
            self.send_response(server.answers.pop(0) if server.answers else 200)
            self.send_header("Location", "/elsewhere")
            self.end_headers()
            server.headers.append(dict(self.headers))
            self.wfile.write(json.dumps(server.reply).encode())

        def log_message(self, *args):
            pass
    server = HTTPServer(("127.0.0.1", 0), Handler)
    server.received, server.answers, server.headers, server.reply = [], [], [], {}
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
    reply = client.post("/api/channels", json={"kind": "webhook", "name": "chat", "secret": receiver.url, **values})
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
    schedule(client, target="tag", tag="lab", kind="update")
    saved = due(client)
    run = finish(client, saved["run_id"])
    assert [h["name"] for h in run["hosts"]] == ["web1"] and run["user"] == "schedule:Nightly"
    assert saved["count"] == 1 and saved["next"] > time.time()
    runs = len(client.get("/api/runs").json())
    client.portal.call(tick, client)
    assert len(client.get("/api/runs").json()) == runs, "only once"


@pytest.mark.parametrize("weeks, days, after, expected", [
    ([2], [1], "2026-12-15 12:00", "2027-01-12 04:00"),       # the second Tuesday
    ([1, 3], [1], "2026-12-02 12:00", "2026-12-15 04:00"),
    ([5], [6], "2026-12-15 12:00", "2026-12-27 04:00"),       # the last Sunday
    ([5], [6], "2026-12-27 12:00", "2027-01-31 04:00"),       # also in a month with five
    ([4], [6], "2027-01-01 12:00", "2027-01-24 04:00"),
    ([1], [4], "2027-02-05 12:00", "2027-03-05 04:00")])
def test_weeks_of_the_month(weeks, days, after, expected):
    assert next_time(days, "04:00", MADRID, at(after), weeks) == at(expected)


def test_options_of_a_schedule(client):  # noqa: F811
    for n, tags in enumerate((["auto"], ["auto", "slow"], []), 1):
        add(client, f"web{n}", address=f"192.0.2.{n}", tags=tags)
    number = schedule(client, target="tag", tag="auto", without="slow", parallel=1, max_failures=0, weeks=[2, 2], until="06:00")
    saved = client.get("/api/schedules").json()[0]
    assert (saved["count"], saved["weeks"], saved["until"], saved["parallel"], saved["max_failures"]) == (1, [2], "06:00", 1, 0)
    run = client.post(f"/api/schedules/{number}/run").json()["run"]
    state = finish(client, run)
    assert [h["name"] for h in state["hosts"]] == ["web1"] and state["user"] == "admin"
    used = open_run(client.app.state.manager.data_dir, run).state.settings
    assert (used["parallel"], used["max_consecutive_failures"]) == (1, 0)
    assert client.get("/api/schedules").json()[0]["next"] == saved["next"], "its own times do not change"
    # Never in the middle of a playbook, nor a search.
    client.put(f"/api/schedules/{number}", json={"name": "Nightly", "kind": "search", "days": [1], "time": "04:00", "timezone": MADRID, "until": "06:00"})
    assert client.get("/api/schedules").json()[0]["until"] == ""


def test_when_the_time_is_over_no_more_start(web, receiver):  # noqa: F811
    client = web(FakeSteps(seconds={"a": 0.15}))
    sign_up(client)
    ids = [add(client, name, address=f"192.0.2.{n}") for n, name in enumerate("abc", 1)]
    hook(client, receiver)

    async def begin():
        return client.app.state.manager.start("update", ids, "admin", limits={"parallel": 1}, until=time.time() + 0.1)
    run = finish(client, client.portal.call(begin))
    assert [h["status"] for h in run["hosts"]] == ["changed", "not_started", "not_started"] and run["reason"] == "window"
    wait(lambda: receiver.received)
    assert "2 hosts were left" in receiver.received[0][1]["title"]


def test_report(client, receiver):  # noqa: F811
    ids = [add(client, f"web{n}", address=f"192.0.2.{n}") for n in range(1, 6)]
    number, now = schedule(client, kind="report", parallel=3), time.time()

    async def make_up():
        db = client.app.state.db
        for host_id in ids:
            db.update("hosts", host_id, status="ok", checked=now, packages="[]")
        db.update("hosts", ids[0], status="failed", message="The last run was interrupted.")
        db.update("hosts", ids[1], packages='[{"name": "a", "security": true}, {"name": "b", "security": false}]', reboot=1)
        db.update("hosts", ids[2], checked=now - 30 * 86400)
        db.update("hosts", ids[3], updated=now + 5)
    client.portal.call(make_up)
    assert client.post(f"/api/schedules/{number}/run").json() == {"run": None, "result": "no_channels"}
    hook(client, receiver, wanted="problems")
    client.put("/api/profile", json={"language": "es"})
    saved = due(client)
    assert (saved["result"], saved["run_id"], saved["parallel"]) == ("reported", None, None)
    wait(lambda: receiver.received)
    sent = receiver.received[0][1]
    assert sent["title"] == "2 de 5 equipos al día" and sent["problem"] and sent["lead"].startswith("Informe")
    for line in ("- web1: ", "- web2: 2 paquetes, 1 de seguridad", "Necesitan reiniciarse\nweb2", "Sin comprobar desde hace una semana\nweb3", "\nweb4"):
        assert line in sent["message"], sent["message"]


def test_the_one_running_this_is_searched(client):  # noqa: F811
    add(client, "web3", address="192.0.2.3"), add(client, "me", is_self=True)
    schedule(client, kind="search")
    run = finish(client, due(client)["run_id"])
    assert {h["name"]: h["status"] for h in run["hosts"]} == {"me": "ok", "web3": "ok"}


def test_too_late_is_not_started(client, receiver):  # noqa: F811
    add(client)
    hook(client, receiver)
    client.put("/api/profile", json={"language": "es"})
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
    assert message["title"] == "web2 has failed" and message["text"] == message["content"] and "web2: " in message["message"]
    assert message["run"]["hosts"] == {"web1": "changed", "web2": "failed"}


def test_pending_packages_are_told(client, receiver):  # noqa: F811
    hook(client, receiver, wanted="changes")
    finish(client, client.post("/api/runs", json={"kind": "search", "hosts": [add(client)]}).json()["id"])
    wait(lambda: receiver.received)
    assert receiver.received[0][1]["title"] == "web1: 1 update waiting"
    assert "Packages\na" in receiver.received[0][1]["message"]


def test_retries_and_the_address_is_never_shown(client, receiver, tmp_path, caplog):  # noqa: F811
    number = hook(client, receiver, wanted="always")
    receiver.answers = [500, 302]
    run = {"kind": "search", "hosts": [add(client)]}
    finish(client, client.post("/api/runs", json=run).json()["id"])
    wait(lambda: len(receiver.received) == 3 and client.get("/api/channels").json()["saved"][0]["sent"])
    assert client.get("/api/channels").json()["saved"][0]["error"] == ""
    receiver.answers = [404] * 4
    finish(client, client.post("/api/runs", json=run).json()["id"])
    wait(lambda: client.get("/api/channels").json()["saved"][0]["error"])
    reply = client.post(f"/api/channels/{number}/test")
    assert reply.status_code == 400 and "404" in reply.text
    assert all(path != "/elsewhere" for path, _ in receiver.received)
    shown = client.get("/api/channels").text + client.get("/api/audit").text + reply.text + caplog.text
    assert "secret-part" not in shown
    assert b"secret-part" not in b"".join(p.read_bytes() for p in tmp_path.glob("app.db*"))


def test_editing_keeps_the_address(client, receiver):  # noqa: F811
    number = hook(client, receiver)
    assert client.put(f"/api/channels/{number}", json={"kind": "webhook", "name": "other", "wanted": "always"}).status_code == 200
    assert client.post(f"/api/channels/{number}/test").status_code == 200
    assert receiver.received[0][0] == "/hook/secret-part?k=1"
    assert client.delete(f"/api/channels/{number}").status_code == 200 and client.get("/api/channels").json()["saved"] == []


def test_closing_sends_what_is_left(client, receiver):  # noqa: F811
    hook(client, receiver, wanted="always")
    client.post("/api/runs", json={"kind": "search", "hosts": [add(client)]})
    client.__exit__(None, None, None)
    assert len(receiver.received) == 1


@pytest.mark.parametrize("url", ["ftp://example.com", "example.com", "http://", "http://u:p@example.com/",
                                 "http://example.com/a b", "http://example.com:99999/", "http://example.com/\r\nX: 1"])
def test_wrong_addresses(url):
    assert not valid_url(url)


# The other channels

BOT = "123456:abcdefghijklmnop"


def channel(client, kind, config, secret=None, status=201, **values):
    reply = client.post("/api/channels", json={"kind": kind, "name": kind, "config": config, "secret": secret, **values})
    assert reply.status_code == status, reply.text
    return reply.json().get("id") or reply.json().get("field")


def send_test(client, number):
    return client.post(f"/api/channels/{number}/test")


def test_telegram(client, receiver, monkeypatch):  # noqa: F811
    monkeypatch.setattr(channels, "TELEGRAM", f"http://127.0.0.1:{receiver.server_port}")
    receiver.reply = {"ok": True, "result": [
        {"update_id": 1, "message": {"chat": {"id": 42, "first_name": "Ana", "last_name": "B"}, "text": "/start"}},
        {"update_id": 2, "my_chat_member": {"chat": {"id": -100, "title": "Servers"}}}]}
    assert client.post("/api/channels/telegram-chats", json={"token": BOT}).json() == [
        {"id": "42", "name": "Ana B"}, {"id": "-100", "name": "Servers"}]
    number = channel(client, "telegram", {"chat": "42"}, BOT)
    assert send_test(client, number).status_code == 200
    path, message = receiver.received[-1]
    assert path == f"/bot{BOT}/sendMessage" and message["chat_id"] == "42" and message["text"].startswith("\u2713 <b>It works")
    assert message["parse_mode"] == "HTML" and message["disable_notification"] is True
    receiver.answers, receiver.reply = [400, 401], {"ok": False, "description": "Bad Request: chat not found"}
    assert "chat not found" in send_test(client, number).text
    assert "does not accept the token" in send_test(client, number).text
    assert BOT not in client.get("/api/channels").text


def test_ntfy(client, receiver):  # noqa: F811
    server = f"http://127.0.0.1:{receiver.server_port}"
    number = channel(client, "ntfy", {"server": server, "topic": "updates"}, "tk_secret")
    assert send_test(client, number).status_code == 200
    (path, message), = receiver.received
    assert path == "/" and message["topic"] == "updates" and message["priority"] == 2
    assert receiver.headers[0]["Authorization"] == "Bearer tk_secret"
    # The saved token does not travel to another server.
    body = {"kind": "ntfy", "name": "ntfy", "config": {"server": "https://ntfy.example.com", "topic": "updates"}}
    assert client.put(f"/api/channels/{number}", json=body).json()["code"] == "secret_again"
    assert "tk_secret" not in client.get("/api/channels").text


@pytest.fixture
def mail():
    """The least a mail server must do. It asks for user and password if `users`."""
    class Handler(socketserver.StreamRequestHandler):
        def say(self, text):
            self.wfile.write(text.encode() + b"\r\n")

        def handle(self):
            self.say("220 hello")
            while line := self.rfile.readline().decode().strip():
                word = line.split()[0].upper()
                server.lines.append(line)
                if word == "DATA":
                    self.say("354 go on")
                    text = b""
                    while (part := self.rfile.readline()) != b".\r\n":
                        text += part
                    server.mails.append(text.decode())
                self.say({"QUIT": "221 bye", "RCPT": server.recipient}.get(word, "250 ok"))
    server = socketserver.ThreadingTCPServer(("127.0.0.1", 0), Handler)
    server.lines, server.mails, server.recipient = [], [], "250 ok"
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server
    server.shutdown()
    server.server_close()


def test_email(client, mail):  # noqa: F811
    config = {"host": "127.0.0.1", "port": str(mail.server_address[1]), "security": "none", "user": "",
              "sender": "updates@example.com", "to": "a@example.com, b@example.com"}
    number = channel(client, "email", config)
    client.put("/api/profile", json={"language": "es"})
    assert send_test(client, number).status_code == 200, send_test(client, number).text
    assert "From: Ronda <updates@example.com>" in mail.mails[0] and "Subject: Funciona" in mail.mails[0]
    assert "text/plain" in mail.mails[0] and "text/html" in mail.mails[0]
    assert sum(line.lower().startswith("rcpt") for line in mail.lines) == 2
    mail.recipient = "550 no"
    assert "does not accept the recipient" in send_test(client, number).text
    # Asked to encrypt, it never goes on in clear.
    number = channel(client, "email", {**config, "security": "starttls", "user": "me"}, "pass-word", name="other")
    sent = len(mail.mails)
    reply = send_test(client, number)
    assert reply.status_code == 400 and "security" in reply.text and len(mail.mails) == sent
    assert not any("AUTH" in line for line in mail.lines) and "pass-word" not in client.get("/api/channels").text


@pytest.mark.parametrize("kind, config, secret, field", [
    ("telegram", {"chat": "42"}, "nothing", "token"), ("telegram", {"chat": "me"}, BOT, "chat"),
    ("ntfy", {"server": "ntfy.sh", "topic": "a"}, None, "server"),
    ("ntfy", {"server": "https://ntfy.sh", "topic": "a/b"}, None, "topic"),
    ("email", {"host": "mx", "port": "25", "security": "none", "user": "u", "sender": "a@b", "to": "a@b"}, "p", "security"),
    ("email", {"host": "mx", "port": "25", "security": "tls", "sender": "a@b\nBcc: x@y", "to": "a@b"}, None, "sender"),
    ("email", {"host": "mx", "port": "0", "security": "tls", "sender": "a@b", "to": "a@b"}, None, "port"),
    ("webhook", {}, None, "url")])
def test_wrong_channels(client, kind, config, secret, field):  # noqa: F811
    assert channel(client, kind, config, secret, status=422) == field


def test_webhooks_of_the_previous_version_are_kept(tmp_path):
    from app import db as database
    path = tmp_path / "app.db"
    with sqlite3.connect(path) as old:
        for script in database.MIGRATIONS[:3]:
            old.executescript(script)
        old.execute("INSERT INTO webhooks VALUES (1, 'chat', X'01', 'example.com', 'always', 'es', NULL, '', 5)")
        old.execute("PRAGMA user_version=3")
    old.close()
    saved = database.Database(path).one("SELECT * FROM channels")
    assert (saved["kind"], saved["secret"], saved["detail"], saved["config"]) == ("webhook", b"\x01", "example.com", "{}")


def example(**more):
    items = [{"name": f"web{n}", "detail": "a <b>&_x_* [l](http://e)"} for n in range(60)]
    return {"title": "1 < 2", "lead": "Update", "tone": "bad", "link": "https://updates.example.com/#/runs/1", "open": "Open", "app": "App",
            "sections": [{"title": "Failed", "items": items}, {"title": "Updated", "items": [{"name": "a", "detail": ""}, {"name": "b", "detail": ""}]}], **more}


def test_each_service_gets_its_own_format(monkeypatch):
    sent = []
    monkeypatch.setattr(channels, "request", lambda url, payload=None, headers=None: sent.append(payload) or (200, {"result": {}}))
    channels.Telegram.send({"chat": "1"}, BOT, example())
    channels.Webhook.send({}, "https://hooks.slack.com/services/x", example())
    channels.Webhook.send({}, "https://discord.com/api/webhooks/1/x", example())
    channels.Webhook.send({}, "https://chat.example.com/hook", example())
    telegram, slack, discord, other = sent
    # What comes from a host is never taken as format, and cutting it leaves no mark open.
    assert telegram["text"].startswith("\u2715 <b>1 &lt; 2</b>") and "a &lt;b&gt;&amp;" in telegram["text"] and telegram["disable_notification"] is False
    assert telegram["text"].count("<b>") == telegram["text"].count("</b>") and len(telegram["text"]) < 4096
    assert telegram["reply_markup"]["inline_keyboard"] == [[{"text": "Open", "url": "https://updates.example.com/#/runs/1"}]]
    assert slack["attachments"][0]["color"] == "#cf3434" and "<b>" not in slack["attachments"][0]["text"]
    assert len(discord["embeds"][0]["description"]) <= 4096 and "\\_x\\_\\*" in discord["embeds"][0]["description"]
    assert discord["allowed_mentions"] == {"parse": []} and other == example()
    mail = channels.page(example())
    assert "<b>" not in mail and "a, b" in mail and 'href="https://updates.example.com/#/runs/1"' in mail
    assert "href" not in channels.page(example(link=""))


def test_telegram_without_a_button(monkeypatch):
    """It refuses the addresses of some private networks, and then the title is the link."""
    sent = []

    def request(url, payload=None, headers=None):
        sent.append(payload)
        return (400, {"description": "Bad Request: inline keyboard button URL is invalid"}) if "reply_markup" in payload else (200, {"result": {}})
    monkeypatch.setattr(channels, "request", request)
    channels.Telegram.send({"chat": "1"}, BOT, example())
    assert len(sent) == 2 and sent[1]["text"].startswith('\u2715 <b><a href="https://updates.example.com/#/runs/1">1 &lt; 2</a></b>')


def told(kind, language="en", reason="", status="ok", user="admin", **hosts):
    """The title and the line below it. Each host: its status and how many packages it had, one of security."""
    state = RunState(id="x", status=status, reason=reason, started=1, finished=61)
    for name, (how, number) in hosts.items():
        state.hosts[name] = host = HostState(name, status=how)
        host.steps["search"].data = {"packages": [{"name": f"p{n}", "security": not n} for n in range(number)]}
    return describe(state, kind, user, language)[1:3]


def test_what_they_say():
    ok, off = ("ok", 0), ("offline", 0)
    assert told("search", "es", a=ok, b=ok) == ("Los 2 equipos están al día", "Búsqueda · 1 min · admin")
    assert told("search", "es", a=ok)[0] == "a está al día" and told("search", "fr", a=ok, b=off)[0] == "a est à jour"
    assert told("search", "es", a=("ok", 1), b=ok)[0] == "a: 1 actualización pendiente"
    assert told("search", "es", a=("ok", 5), b=("ok", 2)) == ("7 actualizaciones pendientes en 2 equipos", "Búsqueda · 7 paquetes, 2 de seguridad · 1 min · admin")
    assert told("update", "es", a=("changed", 3), b=("changed", 1), user="key:panel") == ("2 equipos actualizados", "Actualización · 4 paquetes, 2 de seguridad · 1 min · API: panel")
    assert told("update", "es", a=("changed", 3), b=("failed", 1), status="failed")[0] == "b ha fallado"
    assert told("update", "es", a=("failed", 0), b=("failed", 1), c=ok, status="failed")[0] == "2 de 3 equipos han fallado"
    assert told("reboot", a=("changed", 0))[0] == "a has been rebooted" and told("search", a=off)[0] == "a is off"
    assert told("update", a=("changed", 1), b=("not_started", 0), status="stopped", reason="window")[0] == "The time was over: 1 host was left"
