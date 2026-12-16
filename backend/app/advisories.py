"""How serious the vulnerabilities are that the pending updates fix, and until when each system is supported.

Which ones each package fixes is read on the hosts. From outside come only whole public lists, the
same for everyone: nobody is told which hosts, systems or packages there are here."""
import asyncio
import csv
import gzip
import io
import json
import logging
import re
import time
import urllib.error
import urllib.request
from datetime import date

from .integrations import PLATFORMS

log = logging.getLogger("uvicorn.error")
DAY = 86400
AGAIN = 3600            # seconds before reading the same year again
SCORES = "https://nvd.nist.gov/feeds/json/cve/2.0/nvdcve-2.0-%s.json.gz"
EXPLOITED = "https://www.cisa.gov/sites/default/files/feeds/known_exploited_vulnerabilities.json"
CHANCES = "https://epss.empiricalsecurity.com/epss_scores-current.csv.gz"
SUPPORT = "https://endoflife.date/api/%s.json"
# How each system is called there, by the name Ansible gives it.
PRODUCTS = {"debian": "debian", "ubuntu": "ubuntu", "fedora": "fedora", "alpine": "alpine-linux", "rocky": "rocky-linux",
            "almalinux": "almalinux", "redhat": "rhel", "centos": "centos-stream", "oraclelinux": "oracle-linux",
            "windows-server": "windows-server", **{p["id"]: p["support"] for p in PLATFORMS if p.get("support")}}
LEVELS = ("critical", "high", "medium", "low")
SAID = {"critical": "critical", "important": "high", "moderate": "medium", "low": "low"}    # by a distribution
NUMBER = re.compile(r"^CVE-(\d{4})-\d{4,7}$")
RECORD = re.compile(r'"cve"\s*:\s*(?=\{\s*"id"\s*:\s*"(CVE-\d{4}-\d{4,7})")')


def fetch(url):
    """An open answer, to read it little by little."""
    return urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (compatible)"}), timeout=60)


def level(score):
    return "critical" if score >= 9 else "high" if score >= 7 else "medium" if score >= 4 else "low"


def score_of(record):
    """The newest way of scoring that it has, and its own authority before others."""
    metrics = record.get("metrics") or {}
    for kind in ("cvssMetricV31", "cvssMetricV40", "cvssMetricV30", "cvssMetricV2"):
        found = sorted(metrics.get(kind) or [], key=lambda m: m.get("type") != "Primary")
        if found:
            return float(found[0]["cvssData"]["baseScore"])
    return None


def read_scores(stream, wanted):
    """The file of a year is hundreds of MB: only the records that are wanted are decoded."""
    reader, decoder, text, found = io.TextIOWrapper(stream, "utf-8", "replace"), json.JSONDecoder(), "", {}
    while chunk := reader.read(1 << 18):
        text, place = text + chunk, 0
        while record := RECORD.search(text, place):
            if record[1] in wanted:
                try:
                    item, _ = decoder.raw_decode(text, record.end())
                except ValueError:
                    if len(text) - record.start() < 5_000_000:
                        place = record.start()
                        break           # the rest of it is in the next chunk
                    item = {}
                says = next((d["value"] for d in item.get("descriptions", []) if d.get("lang") == "en"), "")
                found[record[1]] = (score_of(item), " ".join(says.split())[:500])
            place = record.end()
        else:
            place = max(place, len(text) - 100)     # the beginning of one can be cut in two
        text = text[place:]
    return found


def read_chances(stream, wanted):
    rows = csv.reader(line for line in io.TextIOWrapper(stream) if not line.startswith("#"))
    return {row[0]: float(row[1]) for row in rows if row[0] in wanted}


def year_of(number):
    return max(2002, int(NUMBER.match(number)[1]))


class Advisories:
    def __init__(self, db, manager, notifier):
        self.db, self.manager, self.notifier, self.fetch = db, manager, notifier, fetch
        self.working = False

    def _read(self):
        row = self.db.one("SELECT value FROM settings WHERE name = 'advisories'")
        return {"check": True, "checked": 0, "tried": 0, "error": "", "years": {}, "support": {}, **(json.loads(row["value"]) if row else {})}

    def _write(self, **values):
        self.db.run("INSERT INTO settings VALUES ('advisories', ?) ON CONFLICT (name) DO UPDATE SET value = excluded.value",
                    json.dumps({**self._read(), **values}))

    def configure(self, check):
        self._write(check=check)

    # What the hosts say

    @staticmethod
    def _system(host):
        return json.loads(host["os"]).get("name", "")

    def _changes(self, host):
        """package -> what is known of it, for what a host has pending."""
        found = {}
        for package in json.loads(host["packages"] or "[]"):
            row = self.db.one("SELECT * FROM changes WHERE system = ? AND name = ? AND current = ? AND candidate = ?",
                              self._system(host), package["name"], package["current"], package["candidate"])
            if row:
                found[package["name"]] = {**row, "cves": json.loads(row["cves"])}
        return found

    def known(self, host):
        """So that the host does not read them again."""
        return [f"{name}={row['candidate']}" for name, row in self._changes(host).items()]

    def save(self, system, packages, changes):
        """What a search found. Something that fixes a vulnerability is a security update, whatever its repository is."""
        versions = {p["name"]: p for p in packages if p["current"]}
        for group in changes:
            numbers = [c for c in group["cves"] if NUMBER.match(c)]
            for number in numbers:
                self.db.run("INSERT OR IGNORE INTO cves (id) VALUES (?)", number)
            for name in set(group["packages"]) & set(versions):
                self.db.run("INSERT OR REPLACE INTO changes VALUES (?, ?, ?, ?, ?, ?, ?, ?)", system, name, versions[name]["current"],
                            versions[name]["candidate"], group["text"], json.dumps(numbers), group["severity"], time.time())
        for name, package in versions.items():
            row = self.db.one("SELECT cves FROM changes WHERE system = ? AND name = ? AND current = ? AND candidate = ?",
                              system, name, package["current"], package["candidate"])
            if row and row["cves"] != "[]":
                package["security"] = True

    # What it means

    def _cves(self):
        return {r["id"]: {**r, "exploited": bool(r["exploited"])} for r in self.db.all("SELECT * FROM cves")}

    @staticmethod
    def _level(cve, said):
        return level(cve["score"]) if cve["score"] is not None else SAID.get(said, "unknown")

    def rate(self, host_id=None):
        """Counts by seriousness, so that the list of hosts does not have to work it out."""
        cves = self._cves()
        for host in self.db.all("SELECT id, os, packages FROM hosts" + (" WHERE id = ?" if host_id else ""), *([host_id] if host_id else [])):
            worst = {}
            for row in self._changes(host).values():
                for number in row["cves"]:
                    if number in cves:
                        there = self._level(cves[number], row["severity"])
                        worst[number] = min(worst.get(number, "unknown"), there, key=[*LEVELS, "unknown"].index)
            counts = {name: sum(v == name for v in worst.values()) for name in (*LEVELS, "unknown")}
            counts["exploited"] = sum(cves[n]["exploited"] for n in worst)
            self.db.update("hosts", host["id"], risk=json.dumps({k: v for k, v in counts.items() if v}))

    def of_host(self, host):
        """Each pending package with what changes in it."""
        cves, changes, found = self._cves(), self._changes(host), []
        for package in json.loads(host["packages"] or "[]"):
            row = changes.get(package["name"])
            fixed = [{**cves[n], "level": self._level(cves[n], row["severity"])} for n in row["cves"] if n in cves] if row else []
            fixed.sort(key=lambda c: (not c["exploited"], -(c["score"] or 0), c["id"]))
            found.append({**package, "text": row["text"] if row else None, "cves": [self._public(c) for c in fixed]})
        return found

    @staticmethod
    def _public(cve):
        return {k: cve[k] for k in ("id", "score", "level", "summary", "epss", "exploited")}

    def all(self, only=None):
        """Each vulnerability that some host still has to fix, the most urgent first."""
        cves, found, unread = self._cves(), {}, []
        for host in self.db.all("SELECT id, name, os, packages FROM hosts ORDER BY name"):
            if only is not None and host["id"] not in only:
                continue
            changes = self._changes(host)
            if any(p["current"] and p["name"] not in changes for p in json.loads(host["packages"] or "[]")):
                unread.append(host["name"])
            for name, row in changes.items():
                for number in row["cves"]:
                    if number not in cves:
                        continue
                    there = self._level(cves[number], row["severity"])
                    item = found.setdefault(number, {**self._public({**cves[number], "level": there}), "hosts": {}, "packages": set()})
                    item["level"] = min(item["level"], there, key=[*LEVELS, "unknown"].index)
                    item["hosts"][host["id"]] = host["name"]
                    item["packages"].add(name)
        order = [*LEVELS, "unknown"]
        items = [{**i, "hosts": [{"id": n, "name": name} for n, name in i["hosts"].items()], "packages": sorted(i["packages"])}
                 for i in found.values()]
        items.sort(key=lambda i: (not i["exploited"], order.index(i["level"]), -(i["score"] or 0), -(i["epss"] or 0), i["id"]))
        saved = self._read()
        return {"items": items, "unread": unread, "working": self.working, **{k: saved[k] for k in ("check", "checked", "error")}}

    def support(self):
        """A function that says until when a host is supported, or nothing if it is not known."""
        lists = self._read()["support"]

        def ends(system, vitals):
            product = PRODUCTS.get(system.get("id", "").replace(" ", ""))
            number = vitals.get("release", "") if vitals.get("base") in PRODUCTS or not vitals.get("base") else ""
            if system.get("id") in {p["id"] for p in PLATFORMS}:    # the version is the one of the product
                number = system.get("name", "").rsplit(" ", 1)[-1]
            elif system.get("id", "").startswith("windows"):
                number = next(iter(re.findall(r"\b20\d\d\b", system.get("name", ""))), "")
            elif not number:
                number = system.get("name", "").rsplit(" ", 1)[-1]
            for cycle, end in lists.get(product, []):
                if number == cycle or number.startswith((cycle + ".", cycle + "-")):
                    return end
            return vitals.get("support_end") or ""
        return ends

    # What comes from outside

    def wanted(self):
        """Those whose score has not been looked for yet, by the file where they are."""
        years, saved = {}, self._read()["years"]
        for row in self.db.all("SELECT id FROM cves WHERE looked = 0"):
            years.setdefault(year_of(row["id"]), set()).add(row["id"])
        return {y: ids for y, ids in years.items() if time.time() - saved.get(str(y), 0) > AGAIN}

    def _download(self, years, everyone, daily):
        """In a thread. One source that fails does not stop the others."""
        found = {"scores": {}, "years": [], "support": {}, "exploited": None, "chances": None, "recent": False, "errors": []}

        def read(name, url, use):
            try:
                with self.fetch(url) as reply:
                    return use(reply)
            except (OSError, ValueError, KeyError, IndexError, EOFError, TypeError) as error:
                log.warning("Could not read %s: %s", url, error)
                found["errors"].append(name)
        for year, ids in years.items():
            scores = read("nvd.nist.gov", SCORES % year, lambda reply: read_scores(gzip.GzipFile(fileobj=reply), ids))
            if scores is not None:
                found["years"].append(year)
                found["scores"].update({i: scores.get(i, (None, "")) for i in ids})
        if daily and everyone:
            changed = read("nvd.nist.gov", SCORES % "modified", lambda reply: read_scores(gzip.GzipFile(fileobj=reply), everyone))
            if changed is not None:
                found["recent"] = True
                found["scores"].update(changed)
        if everyone:
            found["exploited"] = read("cisa.gov", EXPLOITED, lambda reply: {
                v["cveID"] for v in json.loads(reply.read(50_000_000))["vulnerabilities"]})
            found["chances"] = read("epss", CHANCES, lambda reply: read_chances(gzip.GzipFile(fileobj=reply), everyone))
        if daily:       # all of them, so that not even which systems there are is told
            for product in sorted(set(PRODUCTS.values())):
                cycles = read("endoflife.date", SUPPORT % product, lambda reply: [
                    [str(c["cycle"]), c["eol"]] for c in json.loads(reply.read(1_000_000)) if isinstance(c.get("eol"), str)])
                if cycles is not None:
                    found["support"][product] = cycles
        return found

    async def look(self, daily=True):
        if self.working:
            return
        self.working = True
        try:
            saved, now = self._read(), time.time()
            if daily and now - saved["checked"] > 7 * DAY:      # the list of recent changes does not go further back
                self.db.run("UPDATE cves SET looked = 0")
            everyone = {r["id"] for r in self.db.all("SELECT id FROM cves")}
            found = await asyncio.to_thread(self._download, self.wanted(), everyone, daily)
            for number, (score, summary) in found["scores"].items():
                self.db.run("UPDATE cves SET score = ?, summary = ?, looked = ? WHERE id = ?", score, summary, now, number)
            for number in everyone if found["exploited"] is not None else ():
                self.db.run("UPDATE cves SET exploited = ? WHERE id = ?", number in found["exploited"], number)
            for number, chance in (found["chances"] or {}).items():
                self.db.run("UPDATE cves SET epss = ? WHERE id = ?", chance, number)
            values = {"tried": now, "error": ", ".join(dict.fromkeys(found["errors"])),
                      "years": {**saved["years"], **{str(y): now for y in found["years"]}},
                      "support": {**saved["support"], **found["support"]}}
            if daily and not found["errors"]:
                values["checked"] = now
            self._write(**values)
            self.rate()
            self.tell()
        finally:
            self.working = False

    def tell(self):
        """Once about each one: those being exploited, and the critical ones."""
        told = {r["id"] for r in self.db.all("SELECT id FROM cves WHERE told = 1")}
        new = [i for i in self.all()["items"] if i["id"] not in told and (i["exploited"] or i["level"] == "critical")]
        for item in new:
            self.db.run("UPDATE cves SET told = 1 WHERE id = ?", item["id"])
        if new:
            self.notifier.vulnerabilities(new)

    def forget(self):
        """What no host has pending any more."""
        used, systems = set(), {}
        for host in self.db.all("SELECT os, packages FROM hosts"):
            systems = {(self._system(host), p["name"], p["current"], p["candidate"]) for p in json.loads(host["packages"] or "[]")}
            used |= systems
        for row in self.db.all("SELECT system, name, current, candidate FROM changes WHERE time < ?", time.time() - 30 * DAY):
            if tuple(row.values()) not in used:
                self.db.run("DELETE FROM changes WHERE system = ? AND name = ? AND current = ? AND candidate = ?", *row.values())
        left = {n for r in self.db.all("SELECT cves FROM changes") for n in json.loads(r["cves"])}
        for row in self.db.all("SELECT id FROM cves"):
            if row["id"] not in left:
                self.db.run("DELETE FROM cves WHERE id = ?", row["id"])

    async def tick(self, now):
        saved = self._read()
        if not saved["check"] or self.manager.active or 0 <= now - saved["tried"] < 600:    # all the hosts at once, when they finish
            return
        daily = not 0 <= now - saved["checked"] < DAY and not (saved["error"] and 0 <= now - saved["tried"] < AGAIN)
        if daily:
            self.forget()
        if daily or self.wanted():
            await self.look(daily)

    async def keep_looking(self, every=30):
        while True:
            await asyncio.sleep(every)
            try:
                await self.tick(time.time())
            except Exception:
                log.exception("Could not look for vulnerabilities")


def days_left(end):
    """Until a date, written as 2030-06-30. Nothing if it is not one."""
    try:
        return (date.fromisoformat(end) - date.today()).days
    except (ValueError, TypeError):
        return None
