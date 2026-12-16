"""What has been done in a period, and how long the security updates waited."""
import json
from datetime import datetime, timedelta
from statistics import median
from zoneinfo import ZoneInfo

FAILED = ("failed", "interrupted", "reverted")
MOST = 15            # packages, and updates still waiting
DAY = 86400


def follow(db, host_id, run_id, search, installed, restored):
    """Since when each security update is known, until it is installed. Only what was seen from here counts.
    `restored`: the snapshot the host went back to, which undoes what was installed after it."""
    if restored:
        installed, taken = None, restored["created"]      # a time, or its text when the run took it
        db.run("UPDATE exposure SET installed = NULL, run_id = '' WHERE host_id = ? AND installed >= ?",
               host_id, datetime.fromisoformat(taken).timestamp() if isinstance(taken, str) else taken)
    if search.status == "ok":
        packages, left = search.data.get("packages", []), search.data.get("left_out", [])
        waiting = {r["name"] for r in db.all("SELECT name FROM exposure WHERE host_id = ? AND installed IS NULL", host_id)}
        safe = {p["name"] for p in packages if p["security"]}
        for name in safe - waiting:
            db.run("INSERT OR IGNORE INTO exposure (host_id, name, found) VALUES (?, ?, ?)", host_id, name, search.started)
        # Neither pending nor excluded: someone installed it in another way, and nobody knows when.
        for name in waiting - {p["name"] for p in packages} - set(left):
            db.run("DELETE FROM exposure WHERE host_id = ? AND name = ? AND installed IS NULL", host_id, name)
        if installed:
            for package in packages:
                db.run("UPDATE exposure SET installed = ?, run_id = ? WHERE host_id = ? AND name = ? AND installed IS NULL",
                       installed, run_id, host_id, package["name"])


def starts(since, until, zone):
    """When each bar of the chart begins: days, weeks or months, so that there are never too many."""
    day = datetime.fromtimestamp(since, zone).replace(hour=0, minute=0, second=0, microsecond=0)
    length = (until - since) / DAY
    unit = "day" if length <= 32 else "week" if length <= 190 else "month"
    if unit == "week":
        day -= timedelta(days=day.weekday())
    elif unit == "month":
        day = day.replace(day=1)
    found = []
    while day.timestamp() < until:
        found.append(day)
        day = (day.replace(day=1) + timedelta(days=32)).replace(day=1) if unit == "month" else \
            day + timedelta(days=7 if unit == "week" else 1)
    return unit, found


def report(db, since, until, zone, hosts=None, now=None):
    """`hosts`: their ids, or None for all of them."""
    named = {h["id"]: h["name"] for h in db.all("SELECT id, name FROM hosts") if hosts is None or h["id"] in hosts}
    unit, days = starts(since, until, ZoneInfo(zone))
    edges = [d.timestamp() for d in days]
    bars = [{"start": d.date().isoformat(), "updated": 0, "failed": 0} for d in days]
    per_host = {i: {"id": i, "name": n, "updated": 0, "failed": 0, "packages": 0, "seconds": []} for i, n in named.items()}
    per_package, runs = {}, set()
    for row in db.all("SELECT * FROM history WHERE kind = 'update' AND time >= ? AND time < ? ORDER BY time", since, until):
        if row["host_id"] not in named:
            continue
        host, packages, failed = per_host[row["host_id"]], json.loads(row["packages"]), row["status"] in FAILED
        bar = bars[sum(edge <= row["time"] for edge in edges) - 1]
        runs.add(row["run_id"])
        host["failed"] += failed
        bar["failed"] += failed
        if packages and not failed:
            host["updated"] += 1
            bar["updated"] += 1
            if row["seconds"]:
                host["seconds"].append(row["seconds"])
        host["packages"] += len(packages)
        for package in packages:
            one = per_package.setdefault(package["name"], {"name": package["name"], "times": 0, "security": 0, "hosts": set()})
            one["times"] += 1
            one["security"] += bool(package["security"])
            one["hosts"].add(row["host_id"])
    totals = {"runs": len(runs), "updated": sum(b["updated"] for b in bars), "failed": sum(b["failed"] for b in bars),
              "packages": sum(p["times"] for p in per_package.values()), "security": sum(p["security"] for p in per_package.values())}
    for host in per_host.values():
        host["seconds"] = sum(host["seconds"]) / len(host["seconds"]) if host["seconds"] else None
    often = sorted(per_package.values(), key=lambda p: (-p["times"], p["name"]))[:MOST]
    return {"unit": unit, "bars": bars, "totals": totals, "hosts": sorted(per_host.values(), key=lambda h: h["name"]),
            "packages": [{**p, "hosts": len(p["hosts"])} for p in often],
            "exposure": exposure(db, since, until, named, now)}


def exposure(db, since, until, named, now=None):
    rows = [r for r in db.all("SELECT * FROM exposure ORDER BY found, name") if r["host_id"] in named]
    took = [(r["installed"] - r["found"]) / DAY for r in rows if r["installed"] and since <= r["installed"] < until]
    now = now or datetime.now().timestamp()
    waiting = [{"host_id": r["host_id"], "host": named[r["host_id"]], "name": r["name"], "days": (now - r["found"]) / DAY}
               for r in rows if not r["installed"]]
    return {"installed": len(took), "median": median(took) if took else None, "most": max(took, default=None),
            "waiting": len(waiting), "oldest": waiting[:MOST],
            "since": db.one("SELECT min(found) AS first FROM exposure")["first"]}
