"""The trail of who did what: how it is looked up, exported, and sent to another server (syslog, RFC 5424)."""
import asyncio
import csv
import io
import logging
import socket
import ssl
from datetime import UTC, datetime

from .errors import UserError
from .gate import save_setting, setting

log = logging.getLogger("uvicorn.error")
EMPTY = {"enabled": False, "host": "", "port": 514, "protocol": "udp"}
NOTICE = 13 * 8 + 5         # of an audit
AT_ONCE = 500
BAD = ("login_failed", "code_failed")


def search(db, before=None, since=None, until=None, user="", action="", text="", most=100):
    query, args = "SELECT * FROM audit WHERE 1", []
    for condition, value in (("id < ?", before), ("time >= ?", since), ("time < ?", until), ("user = ? COLLATE NOCASE", user), ("action = ?", action)):
        if value:
            query += f" AND {condition}"
            args.append(value)
    if text:
        query += " AND (target LIKE ?1 ESCAPE '!' OR user LIKE ?1 ESCAPE '!' OR address LIKE ?1 ESCAPE '!')".replace("?1", f"?{len(args) + 1}")
        args.append("%" + text.replace("!", "!!").replace("%", "!%").replace("_", "!_") + "%")
    return db.all(query + f" ORDER BY id DESC LIMIT {int(most)}", *args)


def plain(value):
    """A spreadsheet must not take a name for a formula."""
    text = str(value)
    return "'" + text if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text


def table(rows):
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(["id", "time", "user", "action", "target", "address"])
    for r in rows:
        writer.writerow([r["id"], stamp(r["time"]), *(plain(r[n]) for n in ("user", "action", "target", "address"))])
    return "\ufeff" + out.getvalue()


def stamp(moment):
    return datetime.fromtimestamp(moment, UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def message(row, application, machine):
    def quoted(value):
        text = "".join(c if c.isprintable() else " " for c in str(value))[:2000]
        return text.replace("\\", "\\\\").replace('"', '\\"').replace("]", "\\]")
    fields = " ".join(f'{n}="{quoted(row[n])}"' for n in ("id", "user", "action", "target", "address"))
    level = NOTICE - 1 if row["action"] in BAD else NOTICE
    text = "".join(c if c.isprintable() else " " for c in f"{row['user']} {row['action']} {row['target']}".strip())[:2000]
    # 32473 is the number kept for examples: the fields have no owner that gives them a meaning.
    return f"<{level}>1 {stamp(row['time'])} {machine} {application} - {row['action'][:32]} [audit@32473 {fields}] {text}".encode()


def send(place, messages):
    """In a thread. Over TCP and TLS each one goes with its length, so nothing in it can pass for another."""
    address = (place["host"], place["port"])
    try:
        if place["protocol"] == "udp":
            family, kind, _, _, there = socket.getaddrinfo(*address, type=socket.SOCK_DGRAM)[0]
            with socket.socket(family, kind) as out:
                for each in messages:
                    out.sendto(each[:8000], there)
            return
        with socket.create_connection(address, timeout=10) as out:
            if place["protocol"] == "tls":
                out = ssl.create_default_context().wrap_socket(out, server_hostname=place["host"])
            out.sendall(b"".join(b"%d %s" % (len(each), each) for each in messages))
            if place["protocol"] == "tls":
                out.unwrap()
            else:
                out.shutdown(socket.SHUT_WR)
    except OSError as error:
        raise UserError(f"Cannot connect to {place['host']}, port {place['port']}: {error}") from None


class Forwarder:
    """What could not be sent is sent later: it remembers up to which one it got."""

    def __init__(self, db, application):
        self.db, self.application, self.machine = db, application, socket.gethostname() or "-"

    def read(self):
        return setting(self.db, "forward", EMPTY)

    def status(self):
        return {**self.read(), "error": setting(self.db, "forwarded", {"error": ""})["error"]}

    def last(self):
        return (self.db.one("SELECT max(id) AS id FROM audit")["id"] or 0)

    async def configure(self, values):
        """It is tried before saving it. From here on, not what there was before."""
        if values["enabled"]:
            await self.test(values)
        before = self.read()
        save_setting(self.db, "forward", values)
        if values["enabled"] and not before["enabled"]:
            save_setting(self.db, "forwarded", {"id": self.last(), "error": ""})

    async def test(self, values):
        row = {"id": 0, "time": datetime.now(UTC).timestamp(), "user": "system", "action": "test", "target": "", "address": ""}
        await asyncio.to_thread(send, values, [message(row, self.application, self.machine)])

    async def tick(self):
        place = self.read()
        while place["enabled"]:
            done = setting(self.db, "forwarded", {"id": 0, "error": ""})
            rows = self.db.all("SELECT * FROM audit WHERE id > ? ORDER BY id LIMIT ?", done["id"], AT_ONCE)
            if not rows:
                return
            try:
                await asyncio.to_thread(send, place, [message(r, self.application, self.machine) for r in rows])
            except UserError as error:
                save_setting(self.db, "forwarded", {**done, "error": str(error)})
                return
            save_setting(self.db, "forwarded", {"id": rows[-1]["id"], "error": ""})

    async def keep_sending(self, every=10):
        while True:
            await asyncio.sleep(every)
            try:
                await self.tick()
            except Exception:
                log.exception("Could not send what was done to the other server")
