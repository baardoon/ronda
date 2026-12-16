"""What is known before updating, and updating with less risk: vulnerabilities, health, reboots,
waves, hosts that need others, hours and importing hosts."""
import gzip
import io
import json
import time

import pytest
from fake_pve import FakePVE
from helpers import FakeSteps, make_hosts
from test_automation import at, hook, quick, receiver, schedule, wait  # noqa: F401
from test_later import do, named
from test_recovery import config
from test_web import add, client, finish, host, start, web  # noqa: F401

import changes
import vitals
from app import advisories
from app.engine import Engine
from app.integrations.proxmox import Proxmox
from app.runner import StepResult
from app.schedules import open_at

DEBIAN = """openssl (3.5.4-1~deb13u2) trixie-security; urgency=medium

  * CVE-2026-1111 (Wrong length)

 -- Someone <a@example.com>  Mon, 01 Jun 2026 10:00:00 +0200

openssl (3.5.4-1~deb13u1) trixie-security; urgency=high

  * CVE-2026-2222

 -- Someone <a@example.com>  Mon, 01 May 2026 10:00:00 +0200

openssl (3.5.3-1) unstable; urgency=medium

  * CVE-2020-9999
"""
LISTED = """RLSA-2026:1 Important/Sec. curl-minimal-7.76.1-44.el9_9.1.x86_64
FEDORA-2026-5b security Important dnf5-5.2.18-7.fc43.x86_64 2026-11-16 00:51:31
FEDORA-2026-99 bugfix None bash-5.3.1-1.fc43.x86_64 2026-11-16 00:51:31"""
INFO = """===============
  Important: curl security update
===============
  Update ID: RLSA-2026:1
       Type: security
       CVEs: CVE-2026-3333
           : CVE-2026-4444
Description: The curl packages.
           : 
           : * a fix (CVE-2026-3333)
   Severity: Important

Name        : FEDORA-2026-5b
Title       : dnf5-5.2.18-7.fc43
Severity    : Moderate
Description : This release fixes
            : two things.
Message     : 
Reference   : 
  Title     : CVE-2026-5555 dnf5: something
"""


# What the host reads

def test_only_what_was_written_since():
    older = {"3.5.4-1~deb13u2": 3, "3.5.4-1~deb13u1": 2, "3.5.3-1": 1}
    news = changes.Apt.since(DEBIAN, "3.5.3-1", lambda a, b: older[a] > older[b])
    assert changes.cves(news) == ["CVE-2026-1111", "CVE-2026-2222"] and "3.5.3-1" not in news
    assert changes.Apt.since(DEBIAN, "3.5.4-1~deb13u2", lambda a, b: older[a] > older[b]) == ""
    assert changes.Apt.since("<html>404</html>", "1", lambda a, b: True) == ""


def test_advisories_of_dnf_4_and_5():
    found = changes.Dnf.advisories(LISTED, INFO)
    (text, numbers, severity), = found["curl-minimal"]
    assert (numbers, severity) == (["CVE-2026-3333", "CVE-2026-4444"], "important")
    assert text == "The curl packages.\n\n* a fix (CVE-2026-3333)"
    assert found["dnf5"] == [("This release fixes\ntwo things.", ["CVE-2026-5555"], "moderate")]
    assert "bash" not in found


def test_changelogs_of_dnf():
    text = ("Changelog for openssl-libs-1:3.5.10-1.el9_9.x86_64\n* Fri Dec 04 2026 A B <a@example.com> - 1:3.5.10-1\n- Rebase\n\n"
            "* Fri Jan 02 2026 A B <a@example.com> - 1:3.5.5-1\n- Older\n")
    assert "Older" not in changes.Dnf.logs(text, {"openssl-libs": "1:3.5.5-1.el9"})["openssl-libs"]


def test_what_alpine_has_fixed():
    database = {"packages": [{"pkg": {"name": "ncurses", "secfixes": {
        "6.1-r0": ["CVE-2020-1111"], "6.5-r2": ["CVE-2026-1111 GHSA-x", "CVE-2026-2222"], "6.6-r0": ["CVE-2026-3333"], "0": ["CVE-2019-1111"]}}}]}
    fixed = changes.Apk.fixed(database, {"ncurses": ("6.5-r0", "6.5-r3")}, lambda a, b: a > b)
    assert fixed == {"ncurses": ["CVE-2026-1111", "CVE-2026-2222"]}
    assert changes.Apk.sources("P:libncursesw\no:ncurses\nV:1\n\nP:musl\no:musl\n") == {"libncursesw": "ncurses", "musl": "musl"}


def test_disks_that_can_be_filled():
    text = ("/dev/sda1 / ext4 rw 0 0\nproc /proc proc rw 0 0\n/dev/loop1 /snap/x squashfs ro 0 0\ntank/data /srv/my\\040data zfs rw 0 0\n"
            "overlay /var/lib/docker/x overlay rw 0 0\n/dev/sda2 /boot/efi vfat rw 0 0\n")
    assert [path for path, _ in vitals.mounts(text)] == ["/", "/srv/my data", "/boot/efi"]


# How serious it is

def record(number, score=None, says="Something."):
    metrics = {"cvssMetricV31": [{"type": "Secondary", "cvssData": {"baseScore": 1.0}},
                                 {"type": "Primary", "cvssData": {"baseScore": score}}]} if score else {}
    return {"cve": {"id": number, "descriptions": [{"lang": "es", "value": "Algo."}, {"lang": "en", "value": says}], "metrics": metrics}}


def test_reading_a_huge_file_in_pieces():
    records = [record(f"CVE-2026-{n:04}", 5.0, "x" * 3000) for n in range(1000, 1400)]
    stream = io.BytesIO(json.dumps({"vulnerabilities": records}, indent=1).encode())
    wanted = {f"CVE-2026-{n:04}" for n in range(1000, 1400, 7)}
    assert set(advisories.read_scores(stream, {*wanted, "CVE-2026-9999"})) == wanted
    assert advisories.score_of(record("CVE-2026-1000", 9.8)["cve"]) == 9.8
    assert advisories.score_of({}) is None


class Found(FakeSteps):
    """A search that also reads what changes."""

    def __init__(self, packages, changes, **more):
        super().__init__(**more)
        self.packages, self.changes, self.before = packages, changes, {}

    def __call__(self, name, step, *rest, **more):
        result = super().__call__(name, step, *rest, **more)
        if result.status != "failed" and step == "search":
            result.data = {"packages": [dict(p) for p in self.packages], "removals": [], "changes": self.changes}
        if result.status != "failed" and step == "check_before":
            result.data = {"system": {"id": "debian", "name": "Debian 13"}, **self.before}
        return result


OPENSSL = {"name": "openssl", "current": "1", "candidate": "2", "security": False}
BASH = {"name": "bash", "current": "5", "candidate": "6", "security": False}
NEWS = [{"packages": ["openssl"], "text": "openssl (2)", "cves": ["CVE-2026-1111", "CVE-2025-2222"], "severity": ""},
        {"packages": ["bash"], "text": "bash (6)", "cves": [], "severity": ""}]


@pytest.fixture
def lists(monkeypatch):
    """The public lists. What was asked for is kept."""
    asked = []
    pack = lambda data: gzip.compress(data if isinstance(data, bytes) else json.dumps(data).encode())  # noqa: E731
    answers = {
        advisories.SCORES % 2026: pack({"vulnerabilities": [record("CVE-2026-1111", 9.8, "Remote code."), record("CVE-2026-7777", 1.0)]}),
        advisories.SCORES % 2025: pack({"vulnerabilities": [record("CVE-2025-2222")]}),
        advisories.SCORES % "modified": pack({"vulnerabilities": []}),
        advisories.EXPLOITED: json.dumps({"vulnerabilities": [{"cveID": "CVE-2026-1111"}]}).encode(),
        advisories.CHANCES: pack(b"#model\ncve,epss,percentile\nCVE-2026-1111,0.91,0.99\nCVE-2000-0001,0.1,0.1\n"),
        advisories.SUPPORT % "debian": json.dumps([{"cycle": "13", "eol": "2030-06-30"}, {"cycle": "11", "eol": "2024-08-14"}]).encode()}

    def fetch(url):
        asked.append(url)
        if url not in answers:
            raise OSError("not there")
        return io.BytesIO(answers[url])
    monkeypatch.setattr("app.advisories.fetch", fetch)
    fetch.asked, fetch.answers = asked, answers
    return fetch


def test_from_the_search_to_the_notification(web, lists, receiver):  # noqa: F811
    steps = Found([OPENSSL, BASH], NEWS)
    client = web(steps)
    from test_web import sign_up
    sign_up(client)
    hook(client, receiver, wanted="problems")
    number, other = add(client), add(client, "web2", address="192.0.2.2")
    run = finish(client, start(client, "search", number, other))
    assert all("changes" not in h["steps"]["search"]["data"] for h in run["hosts"]), "too long for the events"
    saved = named(client, "web1")
    assert [p["security"] for p in saved["packages"]] == [True, False], "it fixes a vulnerability"
    assert saved["risk"] == {"unknown": 2}
    do(client, client.app.state.advisories.look)
    assert not any("openssl" in url or "web1" in url for url in lists.asked)
    assert named(client, "web1")["risk"] == {"critical": 1, "unknown": 1, "exploited": 1}
    found = client.get("/api/vulnerabilities").json()
    assert [i["id"] for i in found["items"]] == ["CVE-2026-1111", "CVE-2025-2222"] and found["unread"] == []
    first = found["items"][0]
    assert (first["score"], first["level"], first["epss"], first["exploited"], first["summary"]) == (9.8, "critical", 0.91, True, "Remote code.")
    assert [h["name"] for h in first["hosts"]] == ["web1", "web2"] and first["packages"] == ["openssl"]
    package, bash = client.get(f"/api/hosts/{number}/changes").json()
    assert package["text"] == "openssl (2)" and [c["id"] for c in package["cves"]] == ["CVE-2026-1111", "CVE-2025-2222"]
    assert bash["cves"] == [] and bash["text"] == "bash (6)"
    wait(lambda: any(b["event"] == "vulnerabilities" for _, b in receiver.received))
    sent, = [b for _, b in receiver.received if b["event"] == "vulnerabilities"]
    assert sent["problem"] and "CVE-2026-1111" in sent["message"] and "web2" in sent["message"]
    # Once about each one, and what is known is not read again.
    do(client, client.app.state.advisories.look)
    assert len([b for _, b in receiver.received if b["event"] == "vulnerabilities"]) == 1
    db, manager = client.app.state.db, client.app.state.manager
    assert sorted(do(client, manager._rows, [number])[0]["known"]) == ["bash=6", "openssl=2"]
    finish(client, start(client, "update", number))
    assert named(client, "web1")["risk"] == {} and len(client.get("/api/vulnerabilities").json()["items"][0]["hosts"]) == 1
    do(client, db.run, "UPDATE hosts SET packages = '[]'")
    do(client, db.run, "UPDATE changes SET time = 0")
    do(client, client.app.state.advisories.forget)
    assert do(client, db.all, "SELECT * FROM cves") == do(client, db.all, "SELECT * FROM changes") == []


def test_a_list_that_does_not_answer(lists, client):  # noqa: F811
    db, service = client.app.state.db, client.app.state.advisories
    do(client, db.run, "INSERT INTO cves (id) VALUES ('CVE-2026-1111')")
    del lists.answers[advisories.EXPLOITED]
    do(client, service.look)
    row = do(client, db.one, "SELECT * FROM cves")
    assert (row["score"], row["exploited"], row["epss"]) == (9.8, 0, 0.91)
    assert "cisa.gov" in client.get("/api/vulnerabilities").json()["error"]
    before = len(lists.asked)
    do(client, service.tick, time.time())
    assert len(lists.asked) == before, "not again in a moment"
    client.put("/api/vulnerabilities", json={"check": False})
    do(client, service.tick, time.time() + 1e6)
    assert len(lists.asked) == before


# How the hosts are

def test_health(web, lists):  # noqa: F811
    from test_web import sign_up
    steps = Found([], [])
    disk = {"path": "/", "total_mb": 1000, "free_mb": 50, "used": 95}
    steps.before = {"vitals": {"disks": [disk, {**disk, "path": "/srv", "used": 20}], "base": "debian", "release": "11"}, "failed_units": ["x.service"]}
    client = web(steps)
    sign_up(client)
    finish(client, start(client, "search", add(client)))
    do(client, client.app.state.advisories.look)
    saved = named(client, "web1")
    assert saved["support_end"] == "2024-08-14"
    assert [(p["what"], p["name"]) for p in saved["health"]] == [("disk", "/"), ("service", "x.service"), ("unsupported", "2024-08-14")]


def test_reboot(web):  # noqa: F811
    from test_web import sign_up
    steps = FakeSteps()
    client = web(steps)
    sign_up(client)
    number, me = add(client), add(client, "me", address="192.0.2.9", is_self=True)
    do(client, client.app.state.db.update, "hosts", number, reboot=1)
    run = finish(client, start(client, "reboot", number, me))
    assert steps.calls == [("web1", "check_before"), ("web1", "reboot"), ("web1", "check_after")]
    assert {h["name"]: h["status"] for h in run["hosts"]} == {"web1": "ok", "me": "skipped"}
    assert not named(client, "web1")["reboot"]
    assert client.get(f"/api/hosts/{number}/history").json()[0]["kind"] == "reboot"


# Hosts that need others

def needing(**needs):
    hosts = make_hosts(*needs)
    for one in hosts:
        one.depends = tuple(needs[one.name])
    return hosts


def statuses(engine):
    return {n: h.status for n, h in engine.run.state.hosts.items()}


def test_never_at_the_same_time(request):
    start = request.getfixturevalue("start_engine")
    steps = FakeSteps(seconds={"dns": 0.05})
    together = []
    steps.on_call = lambda name, step: together.append(set(steps.active))
    start(needing(web=["dns"], dns=[], other=[]), steps, parallel=3)
    assert steps.hosts()[-1] == "web" and not any({"web", "dns"} <= x for x in together)
    assert any({"other", "dns"} <= x for x in together), "the others do not wait"


@pytest.fixture
def start_engine(tmp_path):
    import asyncio

    from app.config import load_settings

    def go(hosts, steps, kind=("check_before", "search", "upgrade", "check_after"), **settings):
        engine = Engine.start(load_settings(data_dir=str(tmp_path), **settings), hosts, steps=kind, run_step=steps)
        asyncio.run(engine.execute())
        return engine
    return go


def test_what_it_needs_failed(start_engine):
    engine = start_engine(needing(site=["web"], web=["dns"], dns=[], other=[]), FakeSteps(fail=[("dns", "upgrade")]))
    assert statuses(engine) == {"site": "not_started", "web": "not_started", "dns": "failed", "other": "changed"}
    assert engine.run.state.hosts["web"].message == "It depends on dns, which failed."
    assert engine.run.state.status == "failed"


def test_a_critical_one_still_goes_at_the_end_and_circles_do_not_hang(start_engine):
    steps = FakeSteps()
    assert set(statuses(start_engine(needing(web=["crit"], crit=[]), steps)).values()) == {"changed"}
    assert steps.hosts() == ["web", "crit"]
    assert set(statuses(start_engine(needing(a=["b"], b=["a"]), FakeSteps())).values()) == {"changed"}


def test_searching_does_not_wait(start_engine):
    steps = FakeSteps(seconds={"dns": 0.05, "web": 0.05})
    start_engine(needing(web=["dns"], dns=[]), steps, kind=("check_before", "search"))
    assert steps.peak == 2


def test_also_between_two_runs(web, monkeypatch):  # noqa: F811
    from test_web import sign_up
    monkeypatch.setattr(Engine, "elsewhere_poll", 0.01)
    steps = FakeSteps(seconds={"dns": 0.1})
    client = web(steps)
    sign_up(client)
    dns = add(client, "dns")
    site = add(client, "site", address="192.0.2.2", depends=[dns])
    together = []
    steps.on_call = lambda name, step: together.append(set(steps.active))
    first, second = start(client, "update", dns), start(client, "update", site)
    finish(client, first), finish(client, second)
    assert steps.hosts() == ["dns", "site"] and all(len(x) == 1 for x in together)


def test_circles_are_not_saved(client):  # noqa: F811
    a = add(client, "a")
    b = add(client, "b", address="192.0.2.2", depends=[a])
    c = add(client, "c", address="192.0.2.3", depends=[b])
    for needs in ([c], [a], [99]):
        assert client.put(f"/api/hosts/{a}", json=host(client, "a", depends=needs)).json()["code"] == "circle"
    client.delete(f"/api/hosts/{b}")
    assert named(client, "c")["depends"] == []


# Hours

@pytest.mark.parametrize("moment, expected", [
    ("2026-12-15 23:00", True), ("2026-12-16 03:00", True), ("2026-12-16 06:00", False), ("2026-12-16 23:00", False), ("2026-12-15 12:00", False)])
def test_hours_past_midnight(moment, expected):
    hours = {"days": [1], "since": "22:00", "until": "06:00", "timezone": "Europe/Madrid"}     # from Tuesday night
    assert open_at(hours, at(moment)) is expected
    assert open_at(None, at(moment))


def shut(client):
    """The default policy never lets them be touched now."""
    policy = client.get("/api/policies").json()[0]
    body = {k: v for k, v in policy.items() if k not in ("id", "hosts")}
    hour = time.gmtime().tm_hour
    hours = {"days": list(range(7)), "since": f"{(hour + 5) % 24:02}:00", "until": f"{(hour + 6) % 24:02}:00", "timezone": "UTC"}
    assert client.put("/api/policies/1", json={**body, "hours": hours}).status_code == 200
    assert client.get("/api/policies").json()[0]["hours"] == hours


def test_outside_its_hours(client):  # noqa: F811
    number = add(client)
    shut(client)
    reply = client.post("/api/runs", json={"kind": "update", "hosts": [number]})
    assert (reply.status_code, reply.json()["code"], reply.json()["hosts"]) == (409, "outside_hours", ["web1"])
    finish(client, start(client, "search", number))
    forced = client.post("/api/runs", json={"kind": "update", "hosts": [number], "force": True}).json()["id"]
    assert finish(client, forced)["hosts"][0]["status"] == "changed"
    schedule(client)
    assert client.post("/api/schedules/1/run").json()["code"] == "outside_hours"


def test_the_hours_end_while_updating(start_engine):
    first, second = make_hosts("a", "b")
    second.hours = lambda now: False
    engine = start_engine([first, second], FakeSteps())
    assert statuses(engine) == {"a": "changed", "b": "not_started"} and engine.run.state.status == "ok"


# In waves

@pytest.fixture
def fleet_in_waves(web):  # noqa: F811
    from test_web import sign_up
    steps = FakeSteps()
    client = web(steps)
    sign_up(client)
    add(client, "test1", tags=["test"])
    add(client, "web1", address="192.0.2.2")
    add(client, "web2", address="192.0.2.3")
    schedule(client, waves=[{"tag": "test", "wait": 24}])
    return client, steps


def turn(client, seconds=0):
    async def go():
        client.app.state.scheduler.tick(time.time() + seconds)
    client.portal.call(go)
    return client.get("/api/schedules").json()[0]


def first_wave(client):
    do(client, client.app.state.db.run, "UPDATE schedules SET next = ?", time.time())
    saved = turn(client)
    finish(client, saved["run_id"])
    do(client, client.app.state.db.run, "UPDATE schedules SET next = ?", time.time() + 1e7)     # only its waves
    return saved["run_id"]


def test_the_rest_goes_later(fleet_in_waves):
    client, steps = fleet_in_waves
    first = first_wave(client)
    assert steps.hosts() == ["test1"]
    saved = turn(client, 60)
    assert saved["progress"]["stage"] == 0 and abs(saved["progress"]["due"] - time.time() - 86400) < 60 and steps.hosts() == ["test1"]
    assert client.post("/api/schedules/1/run").json()["code"] == "waves_left"
    saved = turn(client, 86400)
    finish(client, saved["run_id"])
    assert steps.hosts() == ["test1", "web1", "web2"] and saved["run_id"] != first and saved["progress"] is None


def test_the_rest_is_not_touched_if_the_first_ones_fail(fleet_in_waves, receiver):  # noqa: F811
    client, steps = fleet_in_waves
    hook(client, receiver, wanted="problems")
    steps.fail = {("test1", "check_after")}
    run = first_wave(client)
    turn(client, 60)
    steps.fail = set()
    client.post(f"/api/runs/{run}/retry", json={"hosts": []})        # put right before its time
    finish(client, run)
    do(client, client.app.state.db.run, "UPDATE runs SET status = 'failed'")
    saved = turn(client, 86500)
    assert (saved["progress"], saved["result"]) == (None, "wave_failed") and steps.hosts() == ["test1"]
    wait(lambda: any(b["event"] == "schedule_not_started" for _, b in receiver.received))


def test_without_waiting_or_not_at_all(fleet_in_waves):
    client, steps = fleet_in_waves
    first_wave(client)
    run = client.post("/api/schedules/1/waves", json={"action": "now"}).json()["run"]
    finish(client, run)
    assert steps.hosts() == ["test1", "web1", "web2"]
    assert client.post("/api/schedules/1/waves", json={"action": "now"}).status_code == 404
    steps.calls.clear()
    first_wave(client)
    client.post("/api/schedules/1/waves", json={"action": "cancel"})
    turn(client, 86500)
    assert "web1" not in steps.hosts()


def test_the_next_wave_respects_the_hours_of_the_schedule(client):  # noqa: F811
    scheduler = client.app.state.scheduler
    saved = {"until": "06:00", "time": "02:00", "timezone": "Europe/Madrid"}
    assert scheduler.due(saved, at("2026-12-15 03:00"), 12) == at("2026-12-16 02:00")
    assert scheduler.due(saved, at("2026-12-15 03:00"), 1) == at("2026-12-15 04:00")


# Importing

def test_from_an_inventory(client):  # noqa: F811
    add(client, "old")
    text = ("[web]\nweb1 ansible_host=192.0.2.21 ansible_user=ops\nweb2 ansible_host=192.0.2.22 ansible_port=2222 ansible_password=secret-word\n"
            "[db]\ndb[1:2].example.com\n[prod:children]\nweb\n[win]\nw1 ansible_connection=winrm ansible_port=5986\nold\n")
    reply = client.post("/api/hosts/import", json={"text": text})
    found = {h["name"]: h for h in reply.json()}
    assert "secret-word" not in reply.text
    assert (found["web1"]["address"], found["web1"]["user"], found["web1"]["tags"]) == ("192.0.2.21", "ops", ["prod", "web"])
    assert found["web2"]["port"] == 2222 and found["db2.example.com"]["address"] == "db2.example.com"
    assert (found["w1"]["system"], found["w1"]["port"]) == ("windows", 22) and found["old"]["exists"] and not found["web1"]["exists"]
    yaml = "all:\n  children:\n    web:\n      hosts:\n        a: {ansible_host: 192.0.2.30, ansible_user: '{{ lookup(\"pipe\", \"id\") }}'}\n"
    assert client.post("/api/hosts/import", json={"text": yaml}).json()[0] == {
        "name": "a", "address": "192.0.2.30", "user": "", "port": 22, "tags": ["web"], "system": "linux", "ref": "", "detail": "",
        "running": True, "exists": False}
    for wrong in ("plugin: constructed\nstrict: false\n", "#!/bin/sh\necho {}\n", "a: [", ""):
        assert client.post("/api/hosts/import", json={"text": wrong}).status_code == 400, wrong


def test_from_a_platform(client, tmp_path):  # noqa: F811
    pve = FakePVE({101: {"name": "web 1", "config": {"ostype": "debian"}},
                   102: {"name": "win", "type": "qemu", "config": {"ostype": "win11"}, "agent": [
                       {"name": "Loopback", "ip-addresses": [{"ip-address": "127.0.0.1"}]},
                       {"name": "Ethernet", "ip-addresses": [{"ip-address": "fe80::1"}, {"ip-address": "192.0.2.60"}]}]},
                   103: {"name": "off", "status": "stopped", "config": {"net0": "name=eth0,bridge=vmbr0,ip=192.0.2.70/24"}},
                   104: {"name": "silent", "type": "qemu"}}, tmp_path)
    try:
        body = {"kind": "proxmox", "name": "lab", "config": config(pve), "secret": "not-a-real-secret"}
        number = client.post("/api/integrations", json=body).json()["id"]
        add(client, "other", address="192.0.2.99", integration_id=number, snapshot_ref="104")
        found = {h["name"]: h for h in client.post("/api/hosts/import", json={"integration_id": number}).json()}
    finally:
        pve.close()
    assert {n: (h["address"], h["system"], h["running"]) for n, h in found.items()} == {
        "pve1": ("192.0.2.5", "linux", True), "web-1": ("192.0.2.50", "linux", True), "win": ("192.0.2.60", "windows", True),
        "off": ("192.0.2.70", "linux", False), "silent": ("", "linux", True)}
    assert found["silent"]["exists"] and found["web-1"]["ref"] == "101" and found["pve1"]["integration_id"] is None
    assert Proxmox.title in found["pve1"]["detail"]
