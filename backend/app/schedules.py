"""Runs that start on their own, on some days of the week at a fixed time."""
import asyncio
import json
import logging
import time
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from .errors import UserError

log = logging.getLogger("uvicorn.error")
REPORTED = ("reported", "no_channels")   # a report starts no run
GRACE = 1800   # later than this, it is not started: nobody expects an update at another time


def in_weeks(day, weeks):
    """Whether it is, for instance, the second Tuesday of its month. 5 is the last one."""
    return not weeks or (day.day + 6) // 7 in weeks and day.day <= 28 or 5 in weeks and (day + timedelta(days=7)).month != day.month


def next_time(days, at, timezone, after, weeks=()):
    """The next moment, in seconds, strictly after another. Days: 0 is Monday."""
    zone, (hour, minute) = ZoneInfo(timezone), map(int, at.split(":"))
    today = datetime.fromtimestamp(after, zone).date()
    for ahead in range(9 if not weeks else 70):
        day = today + timedelta(days=ahead)
        if day.weekday() in days and in_weeks(day, weeks):
            # Through UTC, so an hour that does not exist that day becomes a real one.
            moment = datetime(day.year, day.month, day.day, hour, minute, tzinfo=zone).astimezone(UTC).timestamp()
            if moment > after:
                return moment
    raise ValueError("no days")


class Scheduler:
    def __init__(self, db, manager, notifier):
        self.db, self.manager, self.notifier = db, manager, notifier

    async def keep_running(self, every=15):
        while True:
            try:
                self.tick(time.time())
            except Exception:
                log.exception("Could not start what was scheduled")
            await asyncio.sleep(every)

    def tick(self, now):
        for schedule in self.db.all("SELECT * FROM schedules WHERE enabled = 1 AND next <= ? ORDER BY next", now):
            # The next time is written before starting, so a failure never repeats it.
            self.db.update("schedules", schedule["id"], next=next_time(
                json.loads(schedule["days"]), schedule["time"], schedule["timezone"], now, json.loads(schedule["weeks"])))
            run_id = None
            if now - schedule["next"] > GRACE:
                result = "missed"
            else:
                try:
                    run_id, result = self.start(schedule)
                except UserError as error:
                    result = str(error)
                except Exception:
                    log.exception("Could not start the schedule %s", schedule["name"])
                    result = "error"
            self.db.update("schedules", schedule["id"], last=now, run_id=run_id, result=result)
            if not run_id and result not in REPORTED:
                self.db.audit(f"schedule:{schedule['name']}", "schedule_skipped", result)
                self.notifier.not_started(schedule["name"], result)

    def start(self, schedule, user=None):
        """A host that is in another run is left out; the others are not made to wait."""
        hosts = self.targets(schedule)
        if not hosts:
            return None, "no_hosts"
        if schedule["kind"] == "report":
            sent = self.notifier.report(self.summary([h["id"] for h in hosts], schedule["last"]))
            return None, "reported" if sent else "no_channels"
        busy = self.manager.busy_hosts()
        free = [h for h in hosts if h["name"] not in busy]
        if not free:
            return None, "busy"
        ids, user = [h["id"] for h in free], user or f"schedule:{schedule['name']}"
        limits = {"parallel": schedule["parallel"], "max_consecutive_failures": schedule["max_failures"]}
        limits = {name: value for name, value in limits.items() if value is not None}
        if schedule["kind"] == "playbook":   # the version approved by now, whichever it was when it was scheduled
            repository = self.db.one("SELECT * FROM repositories WHERE id = ?", schedule["repository_id"])
            run_id = self.manager.start_playbook(repository, schedule["playbook"], ids, False, user, bool(schedule["snapshot"]),
                                                 limits)
        else:
            now = time.time()
            until = schedule["until"] and next_time(range(7), schedule["until"], schedule["timezone"], now)
            run_id = self.manager.start(schedule["kind"], ids, user, limits=limits, until=until)
        left_out = [h["name"] for h in hosts if h["name"] in busy]
        return run_id, f"busy: {', '.join(left_out)}" if left_out else ""

    def targets(self, schedule):
        hosts = self.db.all("SELECT id, name, tags FROM hosts WHERE is_self = 0 OR ? ORDER BY critical, name",
                            schedule["kind"] in ("search", "report"))   # the one running this can be looked at, not updated
        if schedule["without"]:
            hosts = [h for h in hosts if schedule["without"] not in json.loads(h["tags"])]
        if schedule["target"] == "tag":
            return [h for h in hosts if schedule["tag"] in json.loads(h["tags"])]
        if schedule["target"] == "hosts":
            return [h for h in hosts if h["id"] in json.loads(schedule["hosts"])]
        return hosts

    def summary(self, ids, last):
        """What a report says: how the hosts are now, and what happened since the previous one."""
        now = time.time()
        since = last or now - 7 * 86400
        rows = [self.db.one("SELECT * FROM hosts WHERE id = ?", number) for number in ids]
        counted = {h["name"]: json.loads(h["packages"] or "[]") for h in rows}
        runs = [json.loads(r["hosts"]) for r in self.db.all("SELECT hosts FROM runs WHERE started > ?", since)]
        return {
            "hosts": len(rows), "since": since, "runs": sum(any(i in ids for i in run.values()) for run in runs),
            "failed": {h["name"]: h["message"] for h in rows if h["status"] == "failed"},
            "pending": {name: (len(found), sum(p["security"] for p in found)) for name, found in counted.items() if found},
            "updated": [h["name"] for h in rows if (h["updated"] or 0) > since],
            "reboot": [h["name"] for h in rows if h["reboot"]],
            "unseen": [h["name"] for h in rows if (h["checked"] or 0) < now - 7 * 86400],
        }
