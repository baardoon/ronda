"""Runs started from the web: what is in progress, and what is written down at the end."""
import asyncio
import contextlib
import dataclasses
import functools
import json
import logging
import time

from . import recipes, reports
from .config import load_settings
from .engine import Engine
from .errors import UserError
from .fleet import Workspace, answers
from .integrations import PROVIDERS
from .playbook_run import PlaybookRun
from .repositories import export
from .runner import AnsibleStep, StepResult
from .schedules import open_at
from .state import REBOOT, ROLLBACK, STEPS
from .store import Redactor, Run, open_run

log = logging.getLogger("uvicorn.error")
KINDS = {
    "search": ("check_before", "search"),
    "update": STEPS,
    "rollback": (ROLLBACK, "search"),
    "reboot": ("check_before", REBOOT, "check_after"),
}
DEFAULTS = {"parallel": 3, "max_consecutive_failures": 3, "step_timeout": 3600, "snapshot_days": 7}
WINDOWS_TIMEOUT = 4 * 3600
LIMITS = {"parallel": (1, 50), "max_consecutive_failures": (0, 1000), "step_timeout": (60, 86400),
          "snapshot_days": (0, 365)}   # 0: never deleted
ROWS = """SELECT hosts.*, keys.private, security_only, exclude, snapshot, auto_rollback, policies.reboot AS reboot_policy,
  policies.snapshot_days, snapshot_max, hours, removals, restart_services, keep_services, clean, min_free_mb, check_seconds
  FROM hosts JOIN keys ON keys.id = key_id JOIN policies ON policies.id = coalesce(policy_id, 1)"""


def seen(data):
    """What the first check says of a host, whatever comes after it."""
    values = {"os": json.dumps(data["system"])} if data.get("system") else {}
    if data.get("vitals"):
        values["vitals"] = json.dumps({**data["vitals"], "failed": data.get("failed_units") or []})
    return values


class InUse(UserError):
    pass


class Manager:
    def __init__(self, db, vault, data_dir, run_step=None):
        self.db, self.vault, self.data_dir, self.run_step = db, vault, data_dir, run_step
        self.launch = None      # tests replace Ansible here
        self.active = {}        # run id -> Engine
        self.tasks = set()
        self.closing = False
        self.notifier = self.advisories = None
        self.working = set()    # hosts with an operation outside a run

    def settings(self):
        saved = {r["name"]: json.loads(r["value"]) for r in self.db.all("SELECT * FROM settings") if r["name"] in DEFAULTS}
        return {**DEFAULTS, **saved}

    def busy_hosts(self):
        return self.working | {name for engine in self.active.values() for name in engine._names}

    def _rows(self, ids):
        rows = [self.db.one(f"{ROWS} WHERE hosts.id = ?", i) for i in dict.fromkeys(ids)]
        if not rows or None in rows:
            raise UserError("Some hosts no longer exist.")
        busy = self.busy_hosts() & {r["name"] for r in rows}
        if busy:
            raise InUse(f"Already in a run: {', '.join(sorted(busy))}.")
        providers = {}
        for row in rows:
            number = row["integration_id"]
            if number and number not in providers:
                providers[number] = self.provider(number)
            row["provider"] = providers.get(number)
            row["known"] = self.advisories.known(row) if self.advisories else []
        return rows

    # Hosts that need others, and when they can be touched

    def needed(self):
        """name -> the names of those it depends on."""
        rows = self.db.all("SELECT id, name, depends FROM hosts")
        names = {r["id"]: r["name"] for r in rows}
        return {r["name"]: tuple(names[i] for i in json.loads(r["depends"]) if i in names) for r in rows}

    def _elsewhere(self, engine, name):
        needed = self.needed()
        related = {*needed.get(name, ()), *(other for other, needs in needed.items() if name in needs)}
        return any(related & other.running for other in self.active.values() if other is not engine and getattr(other, "changing", False))

    def outside(self, ids, now):
        """Those whose policy does not let them be touched at this moment."""
        rows = [self.db.one(f"{ROWS} WHERE hosts.id = ?", i) for i in dict.fromkeys(ids)]
        return [r for r in rows if r and r["hours"] and not open_at(json.loads(r["hours"]), now)]

    def allowed(self, ids, now):
        shut = {r["id"] for r in self.outside(ids, now)}
        return [i for i in ids if i not in shut]

    def support(self):
        return self.advisories.support() if self.advisories else lambda system, vitals: ""

    def provider(self, integration_id):
        saved = self.db.one("SELECT * FROM integrations WHERE id = ?", integration_id)
        if not saved or saved["kind"] not in PROVIDERS:
            raise UserError("The integration no longer exists.")
        return PROVIDERS[saved["kind"]](json.loads(saved["config"]), self.vault.decrypt(saved["secret"]))

    def _launch(self, rows, build, groups=False, own=None):
        if self.closing:
            raise UserError("The application is shutting down.")
        workspace = Workspace(rows, self.vault, groups)
        try:
            limits = {k: v for k, v in self.settings().items() if k != "snapshot_days"}
            limits.update(own or {})   # those of a schedule
            if any(r["system"] == "windows" for r in rows):   # its updates can take hours
                limits["step_timeout"] = max(limits["step_timeout"], WINDOWS_TIMEOUT)
            settings = load_settings(data_dir=str(self.data_dir), inventory=str(workspace.inventory), **limits)
            engine = build(settings, workspace)
        except BaseException:
            workspace.close()
            raise
        engine.watchers = set()
        engine.run.listeners.append(lambda event, state: self._publish(engine, event, state))
        self.active[engine.run.id] = engine
        task = asyncio.create_task(self._follow(engine, workspace))
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)
        return engine.run.id

    def start(self, kind, ids, user, snapshot=None, limits=None, until=None, force=False):
        """`until`: from that moment no more hosts are started. `force`: whatever the hours of their policies are."""
        rows, needed = self._rows(ids), self.needed()
        for row in rows:
            row["needs"] = needed[row["name"]]
            if row["hours"] and kind in ("update", "reboot") and not force:
                row["open"] = functools.partial(open_at, json.loads(row["hours"]))
        steps = KINDS[kind]
        if snapshot:
            self._restore(rows[0], snapshot)
        elif not any(r["provider"] and r["snapshot"] != "never" or r["snapshot"] == "always" for r in rows):
            steps = tuple(s for s in steps if s != "snapshot")
        run_id = self._launch(rows, lambda settings, workspace: Engine.start(
            settings, workspace.hosts, steps=steps, run_step=self.run_step), own=limits)
        self._prepare(run_id, until)
        if not snapshot:
            for row in rows:     # what it was waiting for is being done
                if row["waiting"] and kind in ("update", json.loads(row["waiting"])["kind"]):
                    self.db.update("hosts", row["id"], waiting="")
        if until:
            timer = asyncio.get_running_loop().call_later(max(0, until - time.time()), self.active[run_id].stop, "window")
            self.active[run_id].run.listeners.append(lambda event, state: event["type"] == "run_finished" and timer.cancel())
        self.db.insert("runs", id=run_id, kind=kind, user=user, status="running", started=time.time(),
                       hosts=json.dumps({r["name"]: r["id"] for r in rows}), snapshot_id=snapshot and snapshot["id"])
        self.db.audit(user, kind, f"{run_id}: {', '.join(r['name'] for r in rows)}")
        return run_id

    def _prepare(self, run_id, until=None):
        engine, ids = self.active[run_id], None
        engine.until = until
        engine.elsewhere = functools.partial(self._elsewhere, engine)

        def on_search(host, packages, changes):
            nonlocal ids
            ids = ids or json.loads(self.db.one("SELECT hosts FROM runs WHERE id = ?", run_id)["hosts"])
            before = host.steps.get("check_before")
            system = before and before.data.get("system") or \
                json.loads((self.db.one("SELECT os FROM hosts WHERE id = ?", ids[host.name]) or {"os": "{}"})["os"])
            self.advisories.save(system.get("name", ""), packages, changes)
        if self.advisories:
            engine.on_search = on_search

    def folder(self, repository):
        return self.data_dir / "repositories" / repository["folder"]

    def needs(self, repository, commit):
        return self.data_dir / "repositories" / f"{repository['folder']}.needs" / commit

    def start_playbook(self, repository, path, ids, check, user, snapshot=False, limits=None):
        """Only the approved version, even if there is a newer one."""
        if not repository["approved"] or path not in json.loads(repository["playbooks"]):
            raise UserError("The playbook is not in the approved version.")
        rows = [r for r in self._rows(ids) if not r["is_self"]]
        if not rows:
            raise UserError("This application runs there.")
        if repository["recipe"]:
            rows = [r for r in rows if r["system"] == "linux"]
            if not rows:
                raise UserError("This playbook is only for Linux.")
        hidden = json.loads(self.vault.decrypt(repository["secrets"]) or "{}")

        def build(settings, workspace):
            files = workspace.dir / "files"
            files.mkdir(mode=0o700)
            export(self.folder(repository), repository["approved"], files)
            password, vault_file = self.vault.decrypt(repository["vault"]), ""
            if password:
                vault_file = str(workspace.dir / "vault")
                workspace._write(workspace.dir / "vault", password + "\n")
            return PlaybookRun(dataclasses.replace(settings, playbooks_dir=str(files)), workspace.hosts, path, check,
                               snapshot and not check, self.needs(repository, repository["approved"]), vault_file,
                               {*hidden.values(), *([password] if len(password) >= 4 else [])},
                               env={recipes.SECRET + name: value for name, value in hidden.items()},
                               **({"launch": self.launch} if self.launch else {}))
        run_id = self._launch(rows, build, groups=True, own=limits)
        self.db.insert("runs", id=run_id, kind="playbook", user=user, status="running", started=time.time(),
                       hosts=json.dumps({r["name"]: r["id"] for r in rows}),
                       playbook=json.dumps({"repository": repository["id"], "name": repository["name"], "path": path,
                                            "commit": repository["approved"], "check": check}))
        self.db.audit(user, "playbook", f"{run_id}: {path}, {', '.join(r['name'] for r in rows)}")
        return run_id

    def _restore(self, row, snapshot):
        if row["is_self"]:
            raise UserError("This application runs there.")
        if (row["id"], row["integration_id"], row["snapshot_ref"]) != \
                (snapshot["host_id"], snapshot["integration_id"], snapshot["ref"]):
            raise UserError("The snapshot belongs to another machine: the host has been configured again since.")
        row["auto_rollback"] = False
        row["restore"] = {"id": snapshot["name"], "ref": snapshot["ref"], "created": snapshot["created"]}

    def retry(self, run_id, names, user):
        saved = self.row(run_id)
        if run_id in self.active:
            raise InUse("The run has not finished.")
        if saved["kind"] == "playbook":
            raise UserError("A playbook cannot continue halfway: run it again.")
        run = open_run(self.data_dir, run_id)
        names = names or [n for n, h in run.state.hosts.items() if h.status in ("failed", "interrupted")]
        ids = json.loads(saved["hosts"])
        if not names or not set(names) <= set(ids):
            raise UserError("There is nothing to retry.")
        rows = self._rows([ids[n] for n in names])
        for row, name in zip(rows, names):
            row["name"] = name  # it may have been renamed since
        if saved["kind"] == "rollback":
            snapshot = self.db.one("SELECT * FROM snapshots WHERE id = ?", saved["snapshot_id"])
            if not snapshot:
                raise UserError("The snapshot no longer exists.")
            self._restore(rows[0], snapshot)
        needed = self.needed()
        for row in rows:
            row["needs"] = needed.get(self.db.one("SELECT name FROM hosts WHERE id = ?", row["id"])["name"], ())
        self._launch(rows, lambda settings, workspace: Engine.retry(
            settings, workspace.hosts, run, names, run_step=self.run_step))
        self._prepare(run_id)
        self.db.update("runs", run_id, status="running", finished=None)
        self.db.audit(user, "retry", f"{run_id}: {', '.join(names)}")

    def stop(self, run_id, user, cut=False):
        engine = self.active.get(run_id)
        if engine:
            engine.stop(**({"cut": True} if cut and isinstance(engine, PlaybookRun) else {}))
            self.db.audit(user, "stop", run_id)

    def row(self, run_id):
        row = self.db.one("SELECT * FROM runs WHERE id = ?", run_id)
        if not row:
            raise LookupError(run_id)
        return row

    def state(self, run_id):
        saved = self.row(run_id)
        engine = self.active.get(run_id)
        state = engine.run.state if engine else open_run(self.data_dir, run_id).state
        return {**header(state), "kind": saved["kind"], "user": saved["user"],
                "playbook": saved["playbook"] and json.loads(saved["playbook"]),
                "hosts": [dataclasses.asdict(h) for h in state.hosts.values()]}

    async def _follow(self, engine, workspace):
        run_id = engine.run.id
        try:
            await engine.execute()
        except Exception:
            log.exception("Run %s stopped because of an internal error", run_id)
        finally:
            workspace.close()
            del self.active[run_id]
            try:
                self._record(open_run(self.data_dir, run_id))
            except Exception:
                log.exception("Run %s could not be written down", run_id)
            finally:
                for queue in engine.watchers:
                    queue.put_nowait(None)

    def _record(self, run):
        counts = {}
        for host in run.state.hosts.values():
            counts[host.status] = counts.get(host.status, 0) + 1
        self.db.update("runs", run.id, status=run.state.status, counts=json.dumps(counts), seen=0,
                       finished=run.state.finished or time.time())
        if self.notifier:
            saved = self.row(run.id)
            self.notifier.finished(run.state, saved["kind"], saved["user"])

    def _publish(self, engine, event, state):
        kind = event["type"]
        if kind == "task":
            message = {"output": [event["host"], event["step"]]}
        else:
            message = {"run": header(state)}
            if "host" in event:
                message["host"] = dataclasses.asdict(state.hosts[event["host"]])
            if kind in ("run_started", "run_resumed", "step_added"):
                message["hosts"] = [dataclasses.asdict(h) for h in state.hosts.values()]
            if kind == "step_finished" and event["data"].get("snapshot"):
                self._save_snapshot(engine, event)
            if kind == "host_finished":
                self._update_host(engine.run.id, state.hosts[event["host"]])
        for queue in engine.watchers:
            queue.put_nowait(message)

    def _save_snapshot(self, engine, event):
        row = self.db.one("SELECT hosts FROM runs WHERE id = ?", engine.run.id)
        host_id, taken = json.loads(row["hosts"])[event["host"]], event["data"]["snapshot"]
        self.db.run("INSERT OR IGNORE INTO snapshots (integration_id, ref, name, host_id, run_id, created)"
                    " SELECT integration_id, ?, ?, id, ?, ? FROM hosts WHERE id = ?",
                    taken["ref"], taken["id"], engine.run.id, event["time"], host_id)

    async def delete_snapshot(self, snapshot):
        """Only what this application took: the platform may have others."""
        host = self.db.one("SELECT name FROM hosts WHERE id = ?", snapshot["host_id"])
        name = host and host["name"]
        if name in self.busy_hosts():
            raise InUse("The host is in a run.")
        self.working.add(name)
        try:
            provider = self.provider(snapshot["integration_id"])
            await asyncio.to_thread(provider.delete, snapshot["ref"], snapshot["name"])
            self.db.run("DELETE FROM snapshots WHERE id = ?", snapshot["id"])
        except Exception as error:
            self.db.update("snapshots", snapshot["id"], error=str(error))
            raise
        finally:
            self.working.discard(name)

    async def create_snapshot(self, host_id, note, keep, user):
        """One asked for by a person, apart from the updates."""
        row = self._rows([host_id])[0]
        if not row["provider"]:
            raise UserError("This host has no snapshots: choose where they are taken when editing it.")
        self.working.add(row["name"])
        try:
            name = await asyncio.to_thread(row["provider"].create, row["snapshot_ref"], f"manual-{time.strftime('%Y%m%d-%H%M%S')}")
            number = self.db.insert("snapshots", integration_id=row["integration_id"], ref=row["snapshot_ref"], name=name,
                                    host_id=host_id, run_id="", created=time.time(), note=note, keep=int(keep))
        finally:
            self.working.discard(row["name"])
        self.db.audit(user, "snapshot_taken", f"{row['name']}: {name}")
        return number

    def snapshots(self):
        """All of them, the newest first, with when and why each one will be deleted."""
        general, counted = self.settings()["snapshot_days"], {}
        rows = self.db.all(
            "SELECT s.*, h.name AS host, h.status AS host_status, p.snapshot_days AS days, coalesce(p.snapshot_max, 0) AS most,"
            " i.name AS integration, r.kind, h.integration_id = s.integration_id AND h.snapshot_ref = s.ref AS usable, h.is_self"
            " FROM snapshots s JOIN integrations i ON i.id = s.integration_id LEFT JOIN runs r ON r.id = s.run_id"
            " LEFT JOIN hosts h ON h.id = s.host_id LEFT JOIN policies p ON p.id = coalesce(h.policy_id, 1) AND h.id"
            " ORDER BY s.created DESC, s.id DESC")
        for row in rows:
            days = general if row["days"] is None else row["days"]
            row["expires"] = row["created"] + days * 86400 if days and not row["keep"] else None
            if row["host_id"] and not row["keep"]:
                counted[row["host_id"]] = counted.get(row["host_id"], 0) + 1
                # With a host that is failing, the old ones may be what it needs.
                if row["most"] and counted[row["host_id"]] > row["most"] and row["host_status"] != "failed":
                    row["expires"] = 0
        return rows

    async def expire(self):
        for snapshot in self.snapshots():
            if snapshot["expires"] is None or snapshot["expires"] > time.time():
                continue
            try:
                await self.delete_snapshot(snapshot)
                self.db.audit("system", "snapshot_expired", snapshot["name"])
            except InUse:
                pass  # next time
            except Exception as error:
                log.warning("Could not delete the snapshot %s of %s: %s", snapshot["name"], snapshot["ref"], error)

    async def others(self, only=None):
        """What the platforms have that was not taken from here, only to show it; and which of ours are gone."""
        rows = self.db.all("SELECT name, integration_id, snapshot_ref FROM hosts WHERE integration_id IS NOT NULL ORDER BY name")
        rows = [r for r in rows if only is None or r["name"] in only]
        ours = self.db.all("SELECT id, integration_id, ref, name FROM snapshots")
        providers = {}
        for number in {r["integration_id"] for r in rows}:
            with contextlib.suppress(UserError):
                providers[number] = self.provider(number)
        slots = asyncio.Semaphore(4)

        async def look(row):
            async with slots:
                try:
                    return await asyncio.to_thread(providers[row["integration_id"]].snapshots, row["snapshot_ref"]), ""
                except Exception as error:
                    return None, str(error) if isinstance(error, UserError) else type(error).__name__
        found, gone, errors = [], [], {}
        for row, (there, error) in zip(rows, await asyncio.gather(*map(look, rows))):
            if error:
                errors[row["name"]] = error
                continue
            mine = {s["name"]: s["id"] for s in ours if (s["integration_id"], s["ref"]) == (row["integration_id"], row["snapshot_ref"])}
            found += [{"host": row["name"], **s} for s in there if s["name"] not in mine]
            gone += [number for name, number in mine.items() if name not in {s["name"] for s in there}]
        return {"others": found, "gone": gone, "errors": errors}

    async def keep_expiring(self, every=3600):
        while True:
            try:
                await self.expire()
            except Exception:
                log.exception("Could not delete old snapshots")
            await asyncio.sleep(every)

    async def wake(self):
        """What was left for when a host was on again. Only those that answer are visited."""
        rows = [r for r in self.db.all("SELECT id, name, address, port, waiting FROM hosts WHERE waiting != ''")]
        groups = {}
        for row in rows:
            left = json.loads(row["waiting"])
            if left["until"] and left["until"] < time.time():   # its time is over: the next one
                self.db.update("hosts", row["id"], waiting="")
            elif row["name"] not in self.busy_hosts() and await asyncio.to_thread(answers, row["address"], row["port"], 2):
                groups.setdefault((left["kind"], left["user"], left["until"]), []).append(row["id"])
        for (kind, user, until), ids in groups.items():
            if kind == "update":    # the others, when their hours come
                ids = self.allowed(ids, time.time())
                if not ids:
                    continue
            try:
                self.start(kind, ids, user, until=until)
            except UserError as error:
                log.warning("Could not start what was left for later: %s", error)

    async def keep_waking(self, every=60):
        while True:
            await asyncio.sleep(every)
            try:
                await self.wake()
            except Exception:
                log.exception("Could not look for the hosts that were off")

    def _write_history(self, run_id, host, saved):
        steps = host.steps
        done = "upgrade" in steps and steps["upgrade"].status == "changed" and \
            not (ROLLBACK in steps and "restored" in steps[ROLLBACK].data)
        self.db.run("INSERT OR REPLACE INTO history (host_id, run_id, time, kind, status, message, packages, seconds)"
                    " SELECT id, ?, ?, ?, ?, ?, ?, ? FROM hosts WHERE id = ?",
                    run_id, max([s.started for s in steps.values()] or [0]) or time.time(), saved["kind"], host.status, host.message,
                    json.dumps(steps["search"].data.get("packages", []) if done and "search" in steps else []), sum(s.seconds or 0 for s in steps.values()),
                    json.loads(saved["hosts"])[host.name])

    def fill_history(self, most=200):
        """Once, with the runs from before it was kept."""
        if self.db.one("SELECT 1 FROM history"):
            self._fill_seconds()
            return
        for row in self.db.all("SELECT * FROM runs WHERE status != 'running' ORDER BY started DESC LIMIT ?", most):
            try:
                for host in open_run(self.data_dir, row["id"]).state.hosts.values():
                    if host.status not in ("skipped", "not_started", "waiting"):
                        self._write_history(row["id"], host, row)
            except Exception as error:     # its files may have been deleted
                log.info("Run %s is not in the history: %s", row["id"], error)

    def _fill_seconds(self):
        """Once, how long each host took, in what was kept before that was."""
        for row in self.db.all("SELECT DISTINCT run_id FROM history WHERE seconds IS NULL"):
            try:
                hosts = open_run(self.data_dir, row["run_id"]).state.hosts.values()
                ids = json.loads(self.db.one("SELECT hosts FROM runs WHERE id = ?", row["run_id"])["hosts"])
                for host in hosts:
                    self.db.run("UPDATE history SET seconds = ? WHERE run_id = ? AND host_id = ?",
                                sum(s.seconds or 0 for s in host.steps.values()), row["run_id"], ids[host.name])
            except Exception as error:     # its files may have been deleted
                log.info("How long the run %s took is not known: %s", row["run_id"], error)
            self.db.run("UPDATE history SET seconds = 0 WHERE run_id = ? AND seconds IS NULL", row["run_id"])

    def _update_host(self, run_id, host):
        """What the list of hosts shows comes from the last time each one was visited."""
        saved = self.db.one("SELECT hosts, kind FROM runs WHERE id = ?", run_id)
        if not saved or host.status in ("skipped", "not_started"):
            return
        self._write_history(run_id, host, saved)
        if "search" not in host.steps and REBOOT not in host.steps:
            return
        if host.status == "offline":
            self._leave_for_later(run_id, json.loads(saved["hosts"])[host.name], saved["kind"])
            return
        values = {"status": "failed" if host.status in ("failed", "reverted") else "ok", "message": host.message}
        search, before = host.steps.get("search"), host.steps.get("check_before")
        values.update(seen(before.data) if before else {})
        # Each time, and not only after updating: someone may have rebooted it since.
        if before and "reboot_required" in before.data:
            values["reboot"] = int(bool(before.data["reboot_required"]))
        if not search:
            again = host.steps[REBOOT]
            if again.status in ("ok", "changed"):
                values["reboot"] = int(bool(again.data.get("reboot_required")))
            self.db.update("hosts", json.loads(saved["hosts"])[host.name], **values)
            return
        if search.status == "ok":
            values.update(checked=search.started, packages=json.dumps(search.data.get("packages", [])),
                          left_out=json.dumps(search.data.get("left_out", [])))
        upgrade, restart = host.steps.get("upgrade"), host.steps.get("restart")
        undone = ROLLBACK in host.steps and "restored" in host.steps[ROLLBACK].data
        done = upgrade and upgrade.status == "changed"
        reports.follow(self.db, json.loads(saved["hosts"])[host.name], run_id, search, done and upgrade.started,
                       undone and host.steps[ROLLBACK].data["restored"])
        if undone:
            values.update(updated=None, reboot=0)
        elif done:
            values.update(packages="[]", updated=upgrade.started)
        if restart and restart.status in ("ok", "changed") and not undone:
            values["reboot"] = int(bool(restart.data.get("reboot_required")))
        self.db.update("hosts", json.loads(saved["hosts"])[host.name], **values)
        if self.advisories:
            self.advisories.rate(json.loads(saved["hosts"])[host.name])

    def _leave_for_later(self, run_id, host_id, kind):
        row, until = self.db.one("SELECT waiting FROM hosts WHERE id = ?", host_id), getattr(self.active.get(run_id), "until", None)
        values = {"status": "offline", "message": ""}
        if row and not (row["waiting"] and json.loads(row["waiting"])["kind"] == "update") and kind in ("search", "update"):
            user = self.row(run_id)["user"]
            values["waiting"] = json.dumps({"kind": kind, "user": user, "since": time.time(), "until": until})
        self.db.update("hosts", host_id, **values)

    def recover(self):
        """After a restart: runs cut short are marked, and their hosts checked again.
        They are never continued without asking."""
        ids = set()
        for row in self.db.all("SELECT * FROM runs WHERE status = 'running'"):
            try:
                run = open_run(self.data_dir, row["id"])
            except UserError:  # its files were deleted
                self.db.update("runs", row["id"], status="interrupted", finished=time.time())
                continue
            run.record_interruption()
            self._record(run)
            saved = json.loads(row["hosts"])
            for host in run.state.hosts.values():
                if host.status == "interrupted" and self.db.update(
                        "hosts", saved[host.name], status="failed", message="The last run was interrupted."):
                    ids.add(saved[host.name])
        if ids:
            self.start("search", sorted(ids), "system")

    async def watch(self, run_id):
        """The whole state first, then what changes. Reconnecting is starting again."""
        engine, queue = self.active.get(run_id), asyncio.Queue()
        if engine:
            engine.watchers.add(queue)
        try:
            yield {"full": self.state(run_id)}
            while engine:
                try:
                    message = await asyncio.wait_for(queue.get(), 15)
                except TimeoutError:
                    yield {}  # keeps proxies from closing the connection
                    continue
                if message is None:
                    break
                yield message
            yield {"end": True}
        finally:
            if engine:
                engine.watchers.discard(queue)

    async def test(self, row):
        """Connect to a host and run the first check, without saving a run."""
        workspace, step = Workspace([row], self.vault), self.run_step
        try:
            settings = load_settings(data_dir=str(self.data_dir), inventory=str(workspace.inventory), step_timeout=120)
            step = step or AnsibleStep(settings, Redactor(workspace.hosts[0].secrets))
            result = await asyncio.to_thread(step, row["name"], "check_before", workspace.dir / "output", lambda *_: None)
            if result.status != "failed" and row["integration_id"]:
                try:
                    await asyncio.to_thread(self.provider(row["integration_id"]).validate, row["snapshot_ref"])
                except Exception as error:
                    return StepResult("failed", f"SSH works, but snapshots do not. {error}")
            return result
        finally:
            if isinstance(step, AnsibleStep):
                step.close()
            workspace.close()

    async def close(self):
        self.closing = True
        for engine in self.active.values():
            engine.stop("shutdown")
        if self.active:
            log.info("Waiting for the hosts in progress to finish")
        while self.tasks:   # a run that ends adds its notifications
            await asyncio.gather(*self.tasks, return_exceptions=True)


def header(state):
    return {"id": state.id, "status": state.status, "reason": state.reason, "started": state.started,
            "finished": state.finished, "steps": state.step_names,
            "titles": state.titles}


def output(data_dir, run_id, host, step, offset):
    """A piece of the output of a step, from a byte. Names were validated by the caller."""
    path = Run(data_dir, run_id).output_path(host, step)
    if not path.exists():
        return {"text": "", "next": 0}
    with path.open("rb") as f:
        f.seek(offset)
        data = f.read(512 * 1024)
    while data and data[-1] >= 0x80:  # do not cut a character in half
        data = data[:-1]
    return {"text": data.decode(errors="replace"), "next": offset + len(data)}
