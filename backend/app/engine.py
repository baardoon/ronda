"""Decides which hosts are updated, when, and what happens if one fails."""
import asyncio
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime

from .errors import UserError
from .fleet import answers
from .runner import AnsibleStep, StepResult
from .snapshots import get_provider
from .state import BACKUP, DONE, REBOOT, RETRYABLE, ROLLBACK, STEPS
from .store import Busy, Redactor, Run, host_lock, new_run_id

LOOKING = {"check_before", "search"}
OFF = object()   # instead of the reason of a failure
BROKEN = ("failed", "interrupted", "reverted")


class Engine:
    """One pass over several hosts. `hosts` are inventory hosts."""

    boot_timeout = 300   # seconds for a host to answer after going back to a snapshot
    boot_poll = 5
    elsewhere_poll = 5

    def __init__(self, settings, hosts, run, run_step=None, provider=None):
        self.settings = settings
        self.hosts = {h.name: h for h in hosts}
        self.run = run
        self.run.redact = Redactor({s for h in hosts for s in h.secrets})
        self.provider = provider or get_provider(settings)
        self.run_step = run_step or AnsibleStep(settings, self.run.redact)
        self.stopping = False
        self._failures = 0
        self.running = set()         # names, known by the other runs too
        self.on_search = None        # what to do with the changes of the packages
        self.elsewhere = lambda name: False     # whether another run is touching something related

    @property
    def changing(self):
        return bool({"upgrade", REBOOT} & set(self.run.state.step_names))

    @classmethod
    def start(cls, settings, hosts, steps=STEPS, **kwargs):
        """`steps` can be others, such as only searching, or going back."""
        get_provider(settings)  # fail before creating anything
        if "upgrade" in steps and any(h.backup for h in hosts):
            place = steps.index("search") + 1
            steps = (*steps[:place], BACKUP, *steps[place:])
        if STEPS[-1] in steps and any(h.auto_rollback for h in hosts):
            steps = (*steps, ROLLBACK)
        engine = cls(settings, hosts, Run(settings.data_dir, new_run_id(settings.data_dir)), **kwargs)
        engine._opening = ("run_started", {
            "settings": settings.to_dict(),
            "steps": list(steps),
            "hosts": [{"name": h.name, "critical": h.critical} for h in hosts],
        })
        engine._names = [h.name for h in hosts]
        return engine

    @classmethod
    def retry(cls, settings, hosts, run, names=None, **kwargs):
        """Continue from the step that failed. Steps already done are not repeated,
        so the snapshot is still the one taken before the first attempt."""
        state = run.state
        if names:
            for name in names:
                if name not in state.hosts:
                    raise UserError(f"{name} is not part of run {run.id}.")
                if state.hosts[name].status not in RETRYABLE:
                    raise UserError(f"{name} cannot be retried: it is {state.hosts[name].status}.")
        else:
            names = [n for n, h in state.hosts.items() if h.status in ("failed", "interrupted")]
        if not names:
            raise UserError("There is nothing to retry.")
        missing = set(names) - {h.name for h in hosts}
        if missing:
            raise UserError(f"No longer in the inventory: {', '.join(sorted(missing))}.")
        engine = cls(settings, hosts, run, **kwargs)
        engine._opening = ("run_resumed", {"hosts": names})
        engine._names = names
        return engine

    def stop(self, reason="user"):
        """Finish the hosts in progress and start no more."""
        if not self.stopping:
            self.stopping = True
            self.run.emit("run_stopping", reason=reason)

    async def execute(self):
        try:
            return await self._execute()
        finally:
            if isinstance(self.run_step, AnsibleStep):
                self.run_step.close()

    async def _execute(self):
        with self.run.lock():
            self.run.record_interruption()
            kind, values = self._opening
            self.run.emit(kind, **values)
            pending = []
            for name in self._names:
                # Looking is harmless; updating it could cut this very process.
                if self.hosts[name].is_self and not set(self.run.state.step_names) <= LOOKING:
                    self.run.emit("host_finished", host=name, status="skipped",
                                  message="This is the machine running the update.")
                else:
                    pending.append(name)
            normal = [n for n in pending if not self.run.state.hosts[n].critical]
            critical = [n for n in pending if self.run.state.hosts[n].critical]
            with ThreadPoolExecutor(max_workers=self.settings.parallel) as self._pool:
                await self._group(normal, self.settings.parallel)
                await self._group(critical, 1)
            self.run.emit("run_finished", status=self._final_status())
        return self.run.state

    def _final_status(self):
        hosts = self.run.state.hosts.values()
        if self.stopping and any(h.status == "not_started" for h in hosts):
            return "halted" if self.run.state.reason == "failures" else "stopped"
        return "failed" if any(h.status in BROKEN for h in hosts) else "ok"

    async def _group(self, names, limit):
        waiting, tasks = list(names), {}
        while (waiting and not self.stopping) or tasks:
            held = False
            for name in [] if self.stopping else list(waiting):
                if len(tasks) >= limit:
                    break
                why = self._why_not(name)
                if not why:
                    if self._must_wait(name, waiting):
                        continue
                    if self.changing and self.elsewhere(name):
                        held = True
                        continue
                waiting.remove(name)
                if why:
                    self.run.emit("host_finished", host=name, status="not_started", message=why)
                else:
                    self._begin(name, tasks)
            if not tasks:
                if held:
                    await asyncio.sleep(self.elsewhere_poll)
                elif waiting and not self.stopping:     # they depend on each other in a circle
                    self._begin(waiting.pop(0), tasks)
                continue
            finished, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED,
                                             timeout=self.elsewhere_poll if held else None)
            for task in finished:
                self.running.discard(tasks.pop(task))
                task.result()
        for name in waiting:
            self.run.emit("host_finished", host=name, status="not_started")

    def _begin(self, name, tasks):
        self.running.add(name)
        tasks[asyncio.create_task(self._host(name))] = name

    def _why_not(self, name):
        """The reason to leave a host alone, or nothing."""
        host, hosts = self.hosts[name], self.run.state.hosts
        if not self.changing:
            return ""
        if host.hours and not host.hours(time.time()):
            return "Outside the hours of its policy."
        for other in host.depends:
            if other in hosts and (hosts[other].status in BROKEN or hosts[other].message.startswith("It depends on ")):
                return f"It depends on {other}, which failed."
        return ""

    def _must_wait(self, name, waiting):
        """For those it needs. One that is critical and goes at the end is not waited for."""
        return self.changing and any(other in waiting or other in self.running for other in self.hosts[name].depends if other != name)

    async def _host(self, name):
        self.run.emit("host_started", host=name)
        try:
            with host_lock(self.settings.data_dir, self.hosts[name]):
                failure = await self._steps(name)
        except Busy as error:
            failure = str(error)
        if failure is OFF:     # neither a failure nor a success
            self.run.emit("host_finished", host=name, status="offline", message="")
            return
        steps = self.run.state.hosts[name].steps
        undone = failure is not None and ROLLBACK in steps and steps[ROLLBACK].status == "changed"
        status = "reverted" if undone else "failed" if failure is not None else \
            "changed" if any(s.status == "changed" for s in steps.values()) else "ok"
        self.run.emit("host_finished", host=name, status=status, message=failure or "")

        # Counted as hosts finish, which is not the order in which they started.
        self._failures = self._failures + 1 if failure is not None else 0
        limit = self.settings.max_consecutive_failures
        if limit and self._failures >= limit:
            self.stop("failures")

    async def _steps(self, name):
        """Run what is left for a host. Returns the reason if a step fails."""
        state, host = self.run.state.hosts[name], self.hosts[name]
        failure = None
        for step in self.run.state.step_names:
            if state.steps[step].status in DONE:
                continue
            undoing = step == ROLLBACK and not host.restore
            if failure is not None and not (undoing and self._can_undo(name)):
                continue
            self.run.emit("step_started", host=name, step=step)
            begin = time.monotonic()
            try:
                if undoing and failure is None:
                    result = StepResult("skipped", "Not needed.")
                else:
                    result = await self._step(name, state, step)
            except Exception as error:  # a bug or a provider must not affect other hosts
                text = str(error) if isinstance(error, UserError) else f"{type(error).__name__}: {error}"
                result = StepResult("failed", text)
            off = step == "check_before" and result.unreachable and host.often_off and not await self._answers(host)
            if off:
                result = StepResult("skipped", "It does not answer: it must be off.")
            self.run.emit("step_finished", host=name, step=step, status=result.status,
                          seconds=round(time.monotonic() - begin, 1),
                          message=result.message, data=result.data)
            if off:
                return OFF
            if result.status == "failed":
                failure = result.message if failure is None else \
                    f"{failure} It could not go back on its own either: {result.message}"
        return failure

    async def _answers(self, host):
        """Refusing the key, or being another machine, is still a failure."""
        return await asyncio.get_running_loop().run_in_executor(self._pool, answers, *host.server)

    def _can_undo(self, name):
        """Only what an update broke, and only with a snapshot taken by this run."""
        state = self.run.state.hosts[name]
        touched = any(state.steps[s].status == "failed" for s in ("upgrade", "restart", "check_after"))
        return self.hosts[name].auto_rollback and touched and bool(state.snapshot)

    async def _step(self, name, state, step):
        if step in (BACKUP, "snapshot", "upgrade", "restart") and state.nothing_pending:
            return StepResult("skipped", "Nothing to update.")
        if step == BACKUP and not self.hosts[name].backup:
            return StepResult("skipped", "This host has no backup command.")
        loop = asyncio.get_running_loop()
        if step == "snapshot":
            return await loop.run_in_executor(self._pool, self._snapshot, name)
        if step == ROLLBACK:
            return await self._rollback(name, state)
        variables = {}
        if step == "check_after" and "failed_units" in state.steps["check_before"].data:
            variables["update_failed_units"] = state.steps["check_before"].data["failed_units"]
        return await self._ansible(name, step, step, variables)

    async def _ansible(self, name, playbook, step, variables=None):
        loop = asyncio.get_running_loop()

        def on_task(task, status):
            loop.call_soon_threadsafe(
                lambda: self.run.emit("task", host=name, step=step, task=task, status=status))

        output = self.run.output_path(name, step)
        result = await loop.run_in_executor(self._pool, self.run_step, name, playbook, output, on_task, variables)
        # Too long for the events of the run: whoever wants them keeps them.
        changes = result.data.pop("changes", [])
        if step == "search" and result.status != "failed" and self.on_search:
            self.on_search(self.run.state.hosts[name], result.data.get("packages", []), changes)
        return result

    async def _rollback(self, name, state):
        """Return to a snapshot and check that the host came back well."""
        host = self.hosts[name]
        snapshot, provider = host.restore or state.snapshot, host.provider or self.provider
        if not provider:
            raise UserError("The snapshot provider is no longer configured.")
        loop = asyncio.get_running_loop()
        if isinstance(self.run_step, AnsibleStep):
            self.run_step.forget_connection(name)
        await loop.run_in_executor(self._pool, provider.rollback, snapshot["ref"], snapshot["id"])
        data = {"restored": snapshot}
        deadline = time.monotonic() + self.boot_timeout
        while True:
            result = await self._ansible(name, "check_after", ROLLBACK)
            if not result.unreachable or time.monotonic() >= deadline:
                break
            await asyncio.sleep(self.boot_poll)
        if result.status == "failed":
            return StepResult("failed", f"It is back at the snapshot, but something is wrong. {result.message}", data)
        return StepResult("changed", data=data)

    def _snapshot(self, name):
        return take_snapshot(self.settings, self.hosts[name], self.provider, self.run.id)


def take_snapshot(settings, host, provider, run_id):
    """Blocking. Skipped if there is none and it is not mandatory."""
    provider, ref = host.provider or provider, host.snapshot_ref or host.name
    if host.snapshot == "never":
        return StepResult("skipped", "Not wanted for this host.")
    if not provider:
        if host.snapshot == "always":
            raise UserError("It must have a snapshot before updating, and no provider is configured.")
        return StepResult("skipped", "No snapshot provider.")
    created = datetime.now(UTC).isoformat(timespec="seconds")
    try:
        snapshot_id = provider.create(ref, f"update-{run_id}")
    except Exception as error:
        if settings.snapshot_required or host.snapshot == "always":
            raise
        return StepResult("skipped", f"Going on without snapshot: {error}")
    return StepResult("changed", data={"snapshot": {
        "id": snapshot_id, "ref": ref, "created": created, "provider": settings.snapshot_provider}})


def rollback(settings, host, run, provider=None):
    """Return a host to the snapshot of a run. The caller has already asked for confirmation."""
    state = run.state.hosts.get(host.name)
    if not state or not state.snapshot:
        raise UserError(f"There is no snapshot of {host.name} in run {run.id}.")
    provider = provider or get_provider(settings)
    if not provider:
        raise UserError("No snapshot provider.")
    with run.lock(), host_lock(settings.data_dir, host):
        run.redact = Redactor(host.secrets)
        run.record_interruption()
        run.emit("rollback_started", host=host.name, snapshot=state.snapshot)
        try:
            provider.rollback(state.snapshot["ref"], state.snapshot["id"])
        except Exception as error:
            run.emit("rollback_failed", host=host.name, message=str(error))
            raise UserError(f"The rollback of {host.name} failed: {error}") from error
        run.emit("host_finished", host=host.name, status="reverted")
