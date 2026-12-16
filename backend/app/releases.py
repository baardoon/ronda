"""New versions of this application. Here it only asks: what replaces the container runs
outside (see `updater`), because a container with access to Docker would own the machine."""
import asyncio
import contextlib
import json
import logging
import re
import time
import urllib.error
import urllib.request
from importlib.metadata import metadata, version

from .errors import UserError
from .schedules import GRACE, next_time

log = logging.getLogger("uvicorn.error")
VERSION = re.compile(r"^\d{1,4}\.\d{1,4}\.\d{1,4}$")
DAY = 86400
ALIVE = 90      # seconds since the updater was last seen
PATIENCE = 2 * 3600
CHANGING = 30 * 60   # seconds the updater has to say how it went
DEFAULTS = {"check": True, "auto": False, "time": "05:00", "timezone": "UTC", "next": 0}
REASONS = {
    "download": "The new version could not be downloaded. Nothing was changed.",
    "backup": "The data could not be copied. Nothing was changed.",
    "start": "The new version did not start. The previous one is back, with its data.",
    "version": "The updater did not accept that version.",
}


def numbers(text):
    return tuple(map(int, text.split("."))) if VERSION.match(text or "") else ()


def repository(project):
    """Where this application is published, from its own metadata. Empty: it does not look."""
    for line in metadata(project).get_all("Project-URL") or []:
        name, _, url = line.partition(", ")
        if name == "Repository":
            return url.rstrip("/")
    return ""


def latest(url):
    """The last published version. It sends nothing about this installation."""
    request = urllib.request.Request(url.replace("https://github.com/", "https://api.github.com/repos/") + "/releases/latest",
                                     headers={"Accept": "application/vnd.github+json", "User-Agent": "app"})
    try:
        with urllib.request.urlopen(request, timeout=15) as reply:
            found = json.loads(reply.read(1_000_000))["tag_name"].removeprefix("v")
    except urllib.error.HTTPError as error:
        raise UserError("No version has been published." if error.code == 404 else f"The server answered {error.code}.") from None
    except (OSError, ValueError, KeyError, AttributeError, TypeError) as error:
        raise UserError(f"The server does not answer ({type(error).__name__}).") from None
    if not numbers(found):
        raise UserError("No version has been published.")
    return found


class Releases:
    def __init__(self, db, manager, notifier, project):
        self.db, self.manager, self.notifier = db, manager, notifier
        self.url, self.current, self.latest = repository(project), version(project), latest
        self.folder = manager.data_dir / "update"
        self.folder.mkdir(mode=0o700, exist_ok=True)
        self.wanted = self.folder / "wanted"
        # Asked for again while it was already changing: there is nothing left to do.
        with contextlib.suppress(OSError):
            if numbers(self.wanted.read_text()[:32].strip()) <= numbers(self.current):
                self.wanted.unlink()

    def _read(self, name, default):
        row = self.db.one("SELECT value FROM settings WHERE name = ?", name)
        return {**default, **(json.loads(row["value"]) if row else {})}

    def _write(self, name, values):
        self.db.run("INSERT INTO settings VALUES (?, ?) ON CONFLICT (name) DO UPDATE SET value = excluded.value",
                    name, json.dumps(values))

    def options(self):
        return self._read("updates", DEFAULTS)

    def found(self):
        return self._read("release", {"latest": "", "checked": 0, "error": "", "told": "", "last": None, "asked": None})

    def newer(self):
        """The version to go to, or nothing."""
        there = self.found()["latest"]
        return there if numbers(there) > numbers(self.current) else ""

    def changing(self):
        """Asked for, and not known yet how it went. The updater deletes what it reads before starting."""
        asked = self.found()["asked"]
        return self.wanted.exists() or bool(
            asked and numbers(asked["version"]) > numbers(self.current) and 0 <= time.time() - asked["time"] < CHANGING)

    def updater(self):
        try:
            return time.time() - (self.folder / "alive").stat().st_mtime < ALIVE
        except OSError:
            return False

    def status(self):
        options, found = self.options(), self.found()
        last = found["last"]
        if last and not last["ok"] and numbers(last["version"]) <= numbers(self.current):
            last = None     # it is here in the end
        return {"current": self.current, "newer": self.newer(), "url": self.url, "checked": found["checked"],
                "error": found["error"], "last": last, "updater": self.updater(), "requested": self.changing(),
                **{k: options[k] for k in ("check", "auto", "time", "timezone")}}

    def configure(self, check, auto, at, timezone):
        self._write("updates", {"check": check, "auto": auto, "time": at, "timezone": timezone,
                                "next": next_time(range(7), at, timezone, time.time())})

    async def look(self):
        if not self.url:
            return
        there, error = "", ""
        try:
            there = await asyncio.to_thread(self.latest, self.url)
        except UserError as problem:
            error = str(problem)
        found = self.found()
        found.update(checked=time.time(), error=error, latest=there or found["latest"])
        new = there if numbers(there) > numbers(self.current) and there != found["told"] else ""
        if new:
            found["told"] = new
        self._write("release", found)
        if new:
            self.notifier.version("new_version", new)

    def request(self, user):
        there = self.newer()
        if not there:
            raise UserError("This is already the last version.")
        if not self.updater():
            raise UserError("The updater is not running on the server.")
        if self.manager.active or self.manager.working:
            raise UserError("There are hosts in progress. Wait until they finish.")
        if self.changing():
            return
        self.wanted.write_text(there + "\n")
        self._write("release", {**self.found(), "asked": {"version": there, "time": time.time()}})
        self.db.audit(user, "app_update", there)

    def result(self):
        """What the updater left written, said once."""
        file = self.folder / "result"
        try:
            words = file.read_text()[:200].split()
        except OSError:
            return
        file.unlink()
        if len(words) < 2 or not VERSION.match(words[1]):
            return
        ok, found = words[0] == "ok", self.found()
        if not ok and numbers(words[1]) <= numbers(self.current):
            return      # asked for twice: it was already done
        found["asked"] = None
        reason = "" if ok else REASONS.get(words[2] if len(words) > 2 else "", REASONS["start"])
        found["last"] = {"ok": ok, "version": words[1], "reason": reason, "time": time.time()}
        self._write("release", found)
        self.db.audit("updater", "app_updated" if ok else "app_update_failed", words[1])
        self.notifier.version("updated" if ok else "update_failed", words[1], reason)

    async def tick(self, now):
        self.result()
        options, found = self.options(), self.found()
        if options["check"] and not 0 <= now - found["checked"] < DAY:
            await self.look()
        if not options["auto"] or now < options["next"] or self.changing():
            return
        failed = found["last"] and not found["last"]["ok"] and found["last"]["version"]
        late = now - options["next"] > max(GRACE, PATIENCE)
        if not late and self.newer() and self.newer() != failed:
            try:
                self.request("updater")
            except UserError:
                return   # hosts in progress, or the updater is not there: again in a moment
        self._write("updates", {**options, "next": next_time(range(7), options["time"], options["timezone"], now)})

    async def keep_looking(self, every=15):
        while True:
            try:
                await self.tick(time.time())
            except Exception:
                log.exception("Could not look for new versions")
            await asyncio.sleep(every)
