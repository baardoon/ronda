"""Fakes shared by the unit tests."""
import threading
import time

from app.inventory import Host
from app.runner import StepResult

PENDING = {"packages": [{"name": "a", "current": "1", "candidate": "2", "security": False}], "removals": []}


class FakeSteps:
    """Stands in for Ansible. `fail` holds (host, step); `seconds` is per host."""

    def __init__(self, fail=(), seconds=None, pending=PENDING):
        self.fail, self.seconds, self.pending = set(fail), seconds or {}, pending
        self.calls, self.active, self.peak = [], set(), 0
        self.critical_overlap, self.variables = False, {}
        self.lock = threading.Lock()
        self.on_call = lambda host, step: None

    def __call__(self, host, step, output_path, on_task, variables=None):
        self.variables[host, step] = variables
        with self.lock:
            assert host not in self.active, "two processes on the same host"
            self.active.add(host)
            self.peak = max(self.peak, len(self.active))
            if any(h.startswith("crit") for h in self.active) and len(self.active) > 1:
                self.critical_overlap = True
            self.calls.append((host, step))
        self.on_call(host, step)
        time.sleep(self.seconds.get(host, 0.002))
        on_task("a task", "ok")
        with self.lock:
            self.active.remove(host)
        if (host, step) in self.fail:
            return StepResult("failed", "broken")
        return StepResult("changed" if step == "upgrade" else "ok",
                          data=self.pending if step == "search" else {})

    def hosts(self):
        return list(dict.fromkeys(h for h, _ in self.calls))

    def steps(self, host):
        return [s for h, s in self.calls if h == host]


class FakeProvider:
    def __init__(self, error=None):
        self.calls, self.error = [], error

    def create(self, host, name):
        if self.error:
            raise self.error
        self.calls.append(("create", host))
        return f"{host}-snap-{len(self.calls)}"

    def rollback(self, host, snapshot_id):
        if self.error:
            raise self.error
        self.calls.append(("rollback", host, snapshot_id))

    def delete(self, host, snapshot_id):
        self.calls.append(("delete", host, snapshot_id))


def make_hosts(*names):
    return [Host(n, critical=n.startswith("crit"), address=n) for n in names]
