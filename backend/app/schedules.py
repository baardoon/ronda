"""Runs that start on their own, on some days of the week at a fixed time."""
import asyncio
import json
import logging
import time
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from . import health
from .errors import UserError

log = logging.getLogger("uvicorn.error")
REPORTED = ("reported", "no_channels", "waves")   # nothing to warn about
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


def open_at(hours, moment):
    """Whether a policy lets its hosts be touched. One that goes past midnight belongs to the day it starts."""
    if not hours:
        return True
    local = datetime.fromtimestamp(moment, ZoneInfo(hours["timezone"]))
    now, since, until = local.strftime("%H:%M"), hours["since"], hours["until"]
    if since < until:
        return since <= now < until and local.weekday() in hours["days"]
    return now >= since and local.weekday() in hours["days"] or now < until and (local.weekday() - 1) % 7 in hours["days"]


def wave_of(tags, waves):
    """In which wave a host goes: the first one whose tag it has, or the last, for the rest."""
    return next((n for n, wave in enumerate(waves) if wave["tag"] in tags), len(waves))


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
        for schedule in self.db.all("SELECT * FROM schedules WHERE enabled = 1 AND progress != ''"):
            try:
                self.advance(schedule, now)
            except Exception:
                log.exception("Could not go on with the schedule %s", schedule["name"])
                self._stop_waves(schedule, "error")
        for schedule in self.db.all("SELECT * FROM schedules WHERE enabled = 1 AND next <= ? ORDER BY next", now):
            # The next time is written before starting, so a failure never repeats it.
            self.db.update("schedules", schedule["id"], next=next_time(
                json.loads(schedule["days"]), schedule["time"], schedule["timezone"], now, json.loads(schedule["weeks"])))
            run_id = None
            if self.db.one("SELECT progress FROM schedules WHERE id = ?", schedule["id"])["progress"]:
                result = "waves"
            elif now - schedule["next"] > GRACE:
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
        waves = json.loads(schedule["waves"])
        if not waves:
            return self._launch(schedule, hosts, user)
        stage = min(wave_of(json.loads(h["tags"]), waves) for h in hosts)
        return self._start_wave(schedule, stage, user)

    def _launch(self, schedule, hosts, user=None):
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
            if schedule["kind"] in ("update", "reboot"):
                ids = self.manager.allowed(ids, now)
                if not ids:
                    return None, "outside"
            run_id = self.manager.start(schedule["kind"], ids, user, limits=limits, until=until)
        left_out = [h["name"] for h in hosts if h["name"] in busy]
        return run_id, f"busy: {', '.join(left_out)}" if left_out else ""

    # In waves: first some hosts and, if they go well, the next ones after a while

    def _start_wave(self, schedule, stage, user=None):
        waves = json.loads(schedule["waves"])
        hosts = [h for h in self.targets(schedule) if wave_of(json.loads(h["tags"]), waves) == stage]
        run_id, result = self._launch(schedule, hosts, user)
        if run_id:
            self.db.update("schedules", schedule["id"], progress=json.dumps({"stage": stage, "run": run_id, "due": None})
                           if self._following(schedule, stage) is not None else "")
        return run_id, result

    def _following(self, schedule, stage):
        """The next wave that has hosts."""
        waves = json.loads(schedule["waves"])
        return min((n for h in self.targets(schedule) if (n := wave_of(json.loads(h["tags"]), waves)) > stage), default=None)

    def _stop_waves(self, schedule, result):
        self.db.update("schedules", schedule["id"], progress="", result=result)
        self.db.audit(f"schedule:{schedule['name']}", "schedule_skipped", result)
        self.notifier.not_started(schedule["name"], result)

    def due(self, schedule, finished, wait):
        """When the next wave starts. If the schedule has an end, always within its hours."""
        moment = finished + wait * 3600
        if schedule["until"]:
            hours = {"days": range(7), "since": schedule["time"], "until": schedule["until"], "timezone": schedule["timezone"]}
            if not open_at(hours, moment):
                return next_time(range(7), schedule["time"], schedule["timezone"], moment)
        return moment

    def advance(self, schedule, now, user=None):
        """With `user`, someone who does not want to wait, nor cares about how the previous one went."""
        progress = json.loads(schedule["progress"])
        stage, following = progress["stage"], self._following(schedule, progress["stage"])
        run = self.db.one("SELECT status, finished, counts FROM runs WHERE id = ?", progress["run"])
        if run and run["status"] == "running":
            if user:
                raise UserError("The previous wave has not finished.")
            return None
        if following is None or not run:
            self.db.update("schedules", schedule["id"], progress="")
            return None
        if not user:
            if not progress["due"]:
                progress["due"] = self.due(schedule, run["finished"], json.loads(schedule["waves"])[stage]["wait"])
                self.db.update("schedules", schedule["id"], progress=json.dumps(progress))
            if now < progress["due"]:
                return None
            # Looked at now and not when it finished: it may have been put right in the meantime.
            if run["status"] != "ok" or json.loads(run["counts"]).get("not_started"):
                self._stop_waves(schedule, "wave_failed")
                return None
            if now - progress["due"] > GRACE:     # it was off, or the hosts were busy: at its time
                progress["due"] = next_time(range(7), schedule["time"], schedule["timezone"], now)
                self.db.update("schedules", schedule["id"], progress=json.dumps(progress))
                return None
        run_id, result = self._start_wave(schedule, following, user)
        if run_id:
            self.db.update("schedules", schedule["id"], last=now, run_id=run_id, result=result)
        elif result not in ("busy", "outside"):
            self._stop_waves(schedule, result)
        return run_id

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
        ends = self.manager.support()
        risks = {h["name"]: json.loads(h["risk"]) for h in rows}
        notes = {h["name"]: health.problems(json.loads(h["vitals"]), ends(json.loads(h["os"]), json.loads(h["vitals"]))) for h in rows}
        runs = [json.loads(r["hosts"]) for r in self.db.all("SELECT hosts FROM runs WHERE started > ?", since)]
        return {
            "hosts": len(rows), "since": since, "runs": sum(any(i in ids for i in run.values()) for run in runs),
            "failed": {h["name"]: h["message"] for h in rows if h["status"] == "failed"},
            "pending": {name: (len(found), sum(p["security"] for p in found)) for name, found in counted.items() if found},
            "updated": [h["name"] for h in rows if (h["updated"] or 0) > since],
            "urgent": {name: (r.get("exploited", 0), r.get("critical", 0)) for name, r in risks.items() if r.get("exploited") or r.get("critical")},
            "attention": {name: found for name, found in notes.items() if found},
            "reboot": [h["name"] for h in rows if h["reboot"]],
            "unseen": [h["name"] for h in rows if (h["checked"] or 0) < now - 7 * 86400],
        }
