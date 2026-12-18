"""A playbook of the user: one Ansible process for all its hosts, as it may depend on several.

The columns are not known beforehand. They appear as it reaches each play or role."""
import asyncio
import configparser
import contextlib
import difflib
import json
import os
import shlex
import tempfile
import time
from pathlib import Path

import ansible_runner

from .engine import take_snapshot
from .errors import UserError
from .inventory import ansible_env
from .runner import FILLER, StepResult, _reason, safe_ssh
from .store import Busy, Redactor, Run, host_lock, new_run_id

FACTS = ("gather_facts", "ansible.builtin.gather_facts")
CALLBACKS = Path(__file__).with_name("callbacks")
INTERRUPTED = 99   # the code of Ansible after Ctrl+C
WORST = {"": 0, "skipped": 1, "ok": 2, "changed": 3, "failed": 4}


class Column:
    """What one host did in one play or role."""

    def __init__(self):
        self.status, self.message, self.seconds, self.since = "", "", 0.0, 0.0
        self.changes = []      # the tasks that changed something, and how


MOST_CHANGES, LONGEST_DIFF = 50, 4000


def _shown(value):
    return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, sort_keys=True)


def diff_text(found):
    """What Ansible says that it changed, as a person reads it: a unified diff, or a value before and after."""
    parts = []
    for one in found if isinstance(found, list) else [found]:
        if not isinstance(one, dict):
            continue
        if one.get("prepared"):
            parts.append(str(one["prepared"]))
            continue
        before, after = one.get("before"), one.get("after")
        if isinstance(before, dict) and isinstance(after, dict):
            parts += [f"{k}: {_shown(before.get(k, ''))} → {_shown(after.get(k, ''))}"
                      for k in sorted(set(before) | set(after)) if before.get(k) != after.get(k)]
        elif before is not None or after is not None:
            before, after = _shown(before or ""), _shown(after or "")
            parts.append("".join(difflib.unified_diff(
                before.splitlines(keepends=True), after.splitlines(keepends=True),
                str(one.get("before_header") or "before"), str(one.get("after_header") or "after"), n=1, lineterm="\n")).rstrip("\n"))
    text = "\n".join(p for p in parts if p).strip()
    return text if len(text) <= LONGEST_DIFF else text[:LONGEST_DIFF] + "\n…"


def search_paths(root, needs):
    """Where the repository says, then the usual places, then what was downloaded for it."""
    config = configparser.ConfigParser(interpolation=None, strict=False)
    with contextlib.suppress(configparser.Error, UnicodeDecodeError):
        config.read(root / "ansible.cfg")
    found = {}
    for kind, names in (("roles", ("roles_path",)), ("collections", ("collections_path", "collections_paths"))):
        said = next((config["defaults"][n] for n in names if config.has_option("defaults", n)), "")
        paths = [str(root / Path(p.strip()).expanduser()) for p in said.split(":") if p.strip()]
        paths += [str(root / kind)] + ([str(Path(needs) / kind)] if needs else [])
        found[f"ANSIBLE_{kind.upper()}_PATH"] = ":".join(paths)
    return found


def launch(settings, playbook, check, handle, cancelled, env):
    """Blocking: runs in a thread. Returns how ansible-runner ended and its code."""
    root = Path(settings.playbooks_dir)
    env = {**ansible_env(), "ANSIBLE_RETRY_FILES_ENABLED": "False", "ANSIBLE_CALLBACK_PLUGINS": str(CALLBACKS), **env}
    with tempfile.TemporaryDirectory(prefix="playbook-") as private, \
            tempfile.TemporaryDirectory(prefix="ssh-", ignore_cleanup_errors=True) as connections:
        run = ansible_runner.run(
            private_data_dir=private, project_dir=str(root), playbook=playbook,
            cmdline=f"-i {shlex.quote(settings.inventory)} --diff" + (" --check" if check else ""),
            envvars={**env, **safe_ssh(connections)},
            timeout=settings.step_timeout, event_handler=handle, cancel_callback=cancelled, quiet=True)
        return run.status, run.rc


class PlaybookRun:
    """Offers what the manager uses of an Engine."""

    def __init__(self, settings, hosts, playbook, check=False, snapshot=False, needs=None, vault_file="",
                 secrets=(), launch=launch, env=None):
        self.settings, self.playbook, self.check, self.launch = settings, playbook, check, launch
        self.hosts = {h.name: h for h in hosts}
        self.run = Run(settings.data_dir, new_run_id(settings.data_dir))
        self.run.redact = Redactor({s for h in hosts for s in h.secrets} | set(secrets))
        self.snapshot = snapshot
        self.stop_file = self.run.dir.resolve() / "stop"
        self.env = {**search_paths(Path(settings.playbooks_dir), needs), "APP_STOP_FILE": str(self.stop_file),
                    **({"ANSIBLE_VAULT_PASSWORD_FILE": vault_file} if vault_file else {}), **(env or {})}
        self._names = list(self.hosts)
        self.cancelled = self.stopping = self.asked = False
        self.keys = {}                                   # (play, role) -> name of the column
        self.columns = {n: {} for n in self._names}      # host -> name of the column -> Column
        self.at = {}                                     # host -> column in progress
        self.failed = {}                                 # host -> column of its last failure
        self.seen, self.stats, self.other = set(), None, []

    def stop(self, reason="user", cut=False):
        """Between two tasks, or cut short if the person insists. A shutdown waits for the end."""
        if not self.stopping:
            self.stopping = True
            self.run.emit("run_stopping", reason=reason)
        if reason == "user":
            self.asked = True
            self.stop_file.touch()
            self.cancelled = self.cancelled or cut

    async def execute(self):
        with self.run.lock():
            self.run.emit("run_started", settings={**self.settings.to_dict(), "playbook": self.playbook},
                          steps=["snapshot"] if self.snapshot else [],
                          hosts=[{"name": h.name, "critical": h.critical} for h in self.hosts.values()])
            try:
                with contextlib.ExitStack() as locks:
                    for host in self.hosts.values():
                        locks.enter_context(host_lock(self.settings.data_dir, host))
                    for name in self._names:
                        self.run.emit("host_started", host=name)
                    if not self.snapshot or await self._snapshots():
                        await self._launch()
            except Busy as error:
                self.other.append(str(error))
                self._end("failed", 1)
        return self.run.state

    async def _snapshots(self):
        """All of them before anything changes. If one that is mandatory fails, nothing runs."""
        limit, failed = asyncio.Semaphore(self.settings.parallel), {}

        async def one(name):
            async with limit:
                self.run.emit("step_started", host=name, step="snapshot")
                begin = time.monotonic()
                try:
                    result = await asyncio.to_thread(take_snapshot, self.settings, self.hosts[name], None, self.run.id)
                except Exception as error:
                    failed[name] = str(error) if isinstance(error, UserError) else f"{type(error).__name__}: {error}"
                    result = StepResult("failed", failed[name])
                self.run.emit("step_finished", host=name, step="snapshot", status=result.status, message=result.message,
                              seconds=round(time.monotonic() - begin, 1), data=result.data)
        await asyncio.gather(*map(one, self._names))
        if not failed and not self.asked:
            return True
        for name in self._names:
            self.run.emit("host_finished", host=name, status="failed" if name in failed else "not_started",
                          message=failed.get(name, ""))
        self.run.emit("run_finished", status="failed" if failed else "stopped")
        return False

    async def _launch(self):
        loop = asyncio.get_running_loop()

        def handle(event):
            loop.call_soon_threadsafe(self._event, event)
            return False
        try:
            status, code = await asyncio.to_thread(
                self.launch, self.settings, self.playbook, self.check, handle, lambda: self.cancelled, self.env)
            if self.asked and code == INTERRUPTED:
                status = "canceled"
        except Exception as error:   # nothing may leave the hosts without an end
            self.other.append(f"{type(error).__name__}: {error}")
            status, code = "failed", 1
        self._end(status, code)

    def _column(self, data):
        key = (data.get("play_uuid"), data.get("role") or "")
        if key not in self.keys:
            self._add(key, data.get("role") or data.get("play") or self.playbook)
        return self.keys[key]

    def _add(self, key, title):
        self.keys[key] = f"c{len(self.keys) + 1}"
        self.run.emit("step_added", step=self.keys[key], title=str(title)[:100])

    def _open(self, host, name):
        if self.at.get(host) == name:
            return
        self._close(host)
        column = self.columns[host].setdefault(name, Column())
        self.at[host], column.since = name, time.monotonic()
        self.run.emit("step_started", host=host, step=name)

    def _close(self, host, status=None):
        name = self.at.pop(host, None)
        if name:
            column = self.columns[host][name]
            column.seconds += time.monotonic() - column.since
            self._write_step(host, name, status)

    def _write_step(self, host, name, status=None):
        column = self.columns[host][name]
        self.run.emit("step_finished", host=host, step=name, status=status or column.status or "ok",
                      seconds=round(column.seconds, 1), message=column.message,
                      data={"changes": column.changes} if column.changes else {})

    def _print(self, host, name, text):
        path = self.run.output_path(host, name)
        with open(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600), "a") as f:
            f.write(self.run.redact(text) + "\n")

    def _event(self, event):
        kind, data = event["event"], event.get("event_data") or {}
        text, host = FILLER.sub("", event.get("stdout") or "").strip("\r\n"), data.get("host")
        if kind == "playbook_on_stats":
            self.stats = data
        elif host not in self.hosts:
            # Not about our hosts: errors of the playbook, or plays on localhost.
            if text and not kind.startswith("playbook_on_") and kind not in ("runner_on_ok", "runner_on_skipped"):
                self.other.append(text)
        elif data.get("task_action") in FACTS and kind in ("runner_on_start", "runner_on_ok"):
            self.seen.add(host)   # every play does it: it would be a column that says nothing
        else:
            name = self._column(data)
            self._open(host, name)
            if text:
                self._print(host, name, f"TASK [{data.get('task') or ''}]\n{text}")
            if kind in ("runner_on_ok", "runner_on_failed", "runner_on_unreachable", "runner_on_skipped"):
                self._result(self.columns[host][name], kind, data)
                if kind == "runner_on_ok":
                    self._changed(self.columns[host][name], data)
                if kind in ("runner_on_failed", "runner_on_unreachable") and not data.get("ignore_errors"):
                    self.failed[host] = name
                self.run.emit("task", host=host, step=name, task=data.get("task", ""), status=self.columns[host][name].status)

    @staticmethod
    def _changed(column, data):
        res = data.get("res") or {}
        # In a loop, each item says its own; the task, all of them together.
        for one in res.get("results") or [res]:
            if isinstance(one, dict) and one.get("changed") and len(column.changes) < MOST_CHANGES:
                item = one.get("item") if "results" in res else None
                task = str(data.get("task") or "") + (f" ({_shown(item)[:80]})" if item is not None else "")
                column.changes.append({"task": task[:200], "diff": diff_text(one.get("diff"))})

    @staticmethod
    def _result(column, kind, data):
        res = data.get("res") or {}
        if kind == "runner_on_skipped":
            status = "skipped"
        elif kind == "runner_on_ok" or data.get("ignore_errors"):
            status = "changed" if res.get("changed") else "ok"
        else:
            status, column.message = "failed", _reason(res, kind)
        if WORST[status] > WORST[column.status]:
            column.status = status

    def _end(self, status, code):
        stats, known = self.stats or {}, self.stats is not None and status not in ("canceled", "timeout")
        bad = {h for h in self.hosts if stats.get("failures", {}).get(h) or stats.get("dark", {}).get(h)}
        reason = self._reason(status, code)
        # It failed somewhere that is not one of the hosts, such as localhost or the playbook itself.
        outside = not known or (code != 0 and not bad)
        if outside and status != "canceled" and not self.keys:
            self._add((None, ""), self.playbook)
        for host in self.hosts:
            columns = self.columns[host]
            if not known and self.at.get(host):
                self._close(host, "interrupted")
            self._close(host)
            if known:
                for name in self.keys.values():
                    if name == self.failed.get(host) and host in bad:
                        break   # it did not go any further
                    if name not in columns:
                        if columns:
                            self.run.emit("step_finished", host=host, step=name, status="skipped", seconds=0, message="", data={})
                    elif columns[name].status == "failed":   # a rescue in the playbook took care of it
                        columns[name].status, columns[name].message = "ok", ""
                        self._write_step(host, name)
            states = {c.status for c in columns.values()}
            message = next((c.message for c in columns.values() if c.status == "failed"), "")
            if host in bad or (not known and message):
                end = "failed"
            elif status == "canceled" and not columns:
                end = "not_started"
            elif status == "canceled":
                end = "interrupted"
                message = "Cut short by a person." if self.cancelled else "Stopped between two tasks."
            elif outside and (not known or not columns):
                end, message = "failed", reason
                if not columns:
                    name = next(iter(self.keys.values()))
                    columns[name] = Column()
                    columns[name].status, columns[name].message = "failed", reason
                    self._print(host, name, "\n".join(self.other) or reason)
                    self._write_step(host, name)
            elif not columns and host not in self.seen:
                end, message = "skipped", "The playbook has nothing for this host."
            else:
                end = "changed" if "changed" in states else "ok"
            self.run.emit("host_finished", host=host, status=end, message=message)
        self.run.emit("run_finished", status="stopped" if status == "canceled" else "failed" if outside or bad else "ok")
        self.stop_file.unlink(missing_ok=True)

    def _reason(self, status, code):
        if status == "timeout":
            return f"Not finished after {self.settings.step_timeout} s."
        lines = [x.strip() for text in self.other for x in text.splitlines()]
        error = next((x for x in lines if "ERROR" in x or x.startswith("fatal:")), "")
        return error[:500] or (lines[-1][:500] if lines and self.stats is None else "") or \
            f"Ansible failed (code {code}). See the output."
