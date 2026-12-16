"""What was done in a period, and how long the security updates waited."""
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest
from test_later import do
from test_web import add, client, finish, start, web  # noqa: F401

from app import reports
from app.db import Database
from app.runner import StepResult

DAY = 86400
MADRID = ZoneInfo("Europe/Madrid")


def at(*date):
    return datetime(*date, tzinfo=MADRID).timestamp()


def search(when, *names, left=()):
    result = StepResult("ok", data={"packages": [{"name": n, "security": n.startswith("s"), "current": "1", "candidate": "2"} for n in names],
                                    "left_out": list(left)})
    result.started = when
    return result


@pytest.fixture
def db(tmp_path):
    db = Database(tmp_path / "app.db")
    db.run("INSERT INTO keys (id, name, private, public, created) VALUES (1, 'k', '', '', 0)")
    for name in ("web1", "web2"):
        db.run("INSERT INTO hosts (name, address, port, user, key_id, host_key, critical, is_self, tags, checks, created)"
               " VALUES (?, '192.0.2.1', 22, 'ops', 1, '', 0, 0, '[]', '[]', 0)", name)
    yield db
    db.close()


def rows(db):
    return [(r["name"], r["found"], r["installed"]) for r in db.all("SELECT * FROM exposure ORDER BY found, name")]


def test_how_long_a_security_update_waits(db):
    reports.follow(db, 1, "a", search(1 * DAY, "ssl", "curl"), None, None)
    reports.follow(db, 1, "b", search(2 * DAY, "ssl", "sudo"), None, None)        # found again: since the first time
    assert rows(db) == [("ssl", DAY, None), ("sudo", 2 * DAY, None)]
    reports.follow(db, 1, "c", search(3 * DAY, "sudo", left=["ssl"]), None, None)  # excluded is still waiting
    assert len(rows(db)) == 2
    reports.follow(db, 1, "d", search(4 * DAY, "sudo", left=["ssl"]), 4 * DAY, None)
    assert rows(db) == [("ssl", DAY, None), ("sudo", 2 * DAY, 4 * DAY)]
    found = reports.exposure(db, 0, 5 * DAY, {1: "web1"}, now=11 * DAY)
    assert (found["installed"], found["median"], found["most"], found["waiting"]) == (1, 2, 2, 1)
    assert found["oldest"] == [{"host_id": 1, "host": "web1", "name": "ssl", "days": 10}] and found["since"] == DAY
    reports.follow(db, 1, "e", search(5 * DAY), None, None)                       # installed by someone else
    assert rows(db) == [("sudo", 2 * DAY, 4 * DAY)]


@pytest.mark.parametrize("text", [True, False])
def test_going_back_leaves_it_waiting_again(db, text):
    reports.follow(db, 1, "a", search(1 * DAY, "ssl"), 2 * DAY, None)
    taken = {"created": datetime.fromtimestamp(1.5 * DAY, MADRID).isoformat() if text else 1.5 * DAY}
    reports.follow(db, 1, "b", search(3 * DAY, "ssl"), None, taken)
    assert rows(db) == [("ssl", DAY, None)]


@pytest.mark.parametrize("since, until, unit, first, count", [
    ((2026, 10, 20), (2026, 10, 27), "day", "2026-10-20", 7),        # with the change of hour inside
    ((2026, 10, 1), (2026, 12, 16), "week", "2026-09-28", 12),
    ((2025, 12, 16), (2026, 12, 16), "month", "2025-12-01", 13)])
def test_the_bars(since, until, unit, first, count):
    found, days = reports.starts(at(*since), at(*until), MADRID)
    assert (found, days[0].date().isoformat(), len(days)) == (unit, first, count)
    assert all(d.hour == 0 for d in days)


def test_report(db):
    def past(host, run, when, status, packages="[]", seconds=60, kind="update"):
        db.run("INSERT INTO history (host_id, run_id, time, kind, status, message, packages, seconds) VALUES (?,?,?,?,?,'',?,?)",
               host, run, when, kind, status, packages, seconds)
    two = '[{"name": "ssl", "security": true}, {"name": "curl", "security": false}]'
    past(1, "a", at(2026, 12, 1, 0, 30), "changed", two)
    past(2, "a", at(2026, 12, 1, 0, 40), "failed", two)
    past(1, "b", at(2026, 12, 3, 23, 59), "changed", two, 120)
    past(2, "b", at(2026, 12, 3, 23, 59), "ok")
    past(1, "c", at(2026, 12, 3), "ok", kind="search")
    past(1, "d", at(2026, 12, 4), "changed", two)                    # after the period
    found = reports.report(db, at(2026, 12, 1), at(2026, 12, 4), "Europe/Madrid")
    assert [(b["start"], b["updated"], b["failed"]) for b in found["bars"]] == \
        [("2026-12-01", 1, 1), ("2026-12-02", 0, 0), ("2026-12-03", 1, 0)]
    assert found["totals"] == {"runs": 2, "updated": 2, "failed": 1, "packages": 6, "security": 3}
    assert [(h["name"], h["updated"], h["failed"], h["packages"], h["seconds"]) for h in found["hosts"]] == \
        [("web1", 2, 0, 4, 90), ("web2", 0, 1, 2, None)]
    assert found["packages"][0] == {"name": "curl", "times": 3, "security": 0, "hosts": 2}
    only = reports.report(db, at(2026, 12, 1), at(2026, 12, 4), "Europe/Madrid", {2})
    assert only["totals"]["failed"] == 1 and only["totals"]["updated"] == 0 and len(only["hosts"]) == 1


def test_asking_for_it(client):  # noqa: F811
    number = add(client)
    run = finish(client, start(client, "update", number))["id"]
    now = datetime.now().timestamp()
    ask = {"since": now - DAY, "until": now + DAY, "zone": "Europe/Madrid"}
    reply = client.get("/api/reports", params=ask)
    assert reply.status_code == 200 and reply.json()["totals"]["updated"] == 1
    assert client.get("/api/reports", params={**ask, "hosts": "999"}).json()["totals"]["updated"] == 0
    for wrong in ({"zone": "Nowhere/None"}, {"zone": "../../etc/passwd"}, {"hosts": "a"}, {"until": 0}, {"since": "nan"}, {"until": 1e12}):
        assert client.get("/api/reports", params={**ask, **wrong}).status_code == 422, wrong
    # How long it took is added to what was kept by the previous version.
    db = client.app.state.db
    before = do(client, db.one, "SELECT seconds FROM history WHERE run_id = ?", run)
    do(client, db.run, "UPDATE history SET seconds = NULL")
    do(client, client.app.state.manager.fill_history)
    assert do(client, db.one, "SELECT seconds FROM history WHERE run_id = ?", run) == before
