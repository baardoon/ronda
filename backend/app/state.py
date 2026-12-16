"""State of a run, built only from its events.

The engine and the replay of a saved run share apply(), so what is on disk
always explains what was on screen.

  step: waiting -> running -> ok | changed | skipped | failed | interrupted
  host: waiting -> running -> ok | changed | failed | interrupted | reverted | offline
        waiting -> skipped | not_started
  run:  running -> ok | failed | stopped | halted | interrupted
"""
from dataclasses import dataclass, field

STEPS = ("check_before", "search", "snapshot", "upgrade", "restart", "check_after")
# Not part of a normal update: at the end if it can go back on its own, or a run by itself.
ROLLBACK = "rollback"
BACKUP = "backup"       # only if some host has a command for it
REBOOT = "reboot"       # a run by itself
ALL_STEPS = (*STEPS, BACKUP, REBOOT, ROLLBACK)
DONE = ("ok", "changed", "skipped")
RETRYABLE = ("failed", "interrupted", "not_started")


@dataclass
class Step:
    status: str = "waiting"
    started: float = 0
    seconds: float = 0
    message: str = ""
    data: dict = field(default_factory=dict)


@dataclass
class HostState:
    name: str
    critical: bool = False
    status: str = "waiting"
    message: str = ""
    steps: dict = field(default_factory=lambda: {s: Step() for s in STEPS})

    @property
    def snapshot(self):
        return self.steps["snapshot"].data.get("snapshot") if "snapshot" in self.steps else None

    @property
    def nothing_pending(self):
        found = self.steps["search"].data
        return not found.get("packages") and not found.get("removals")


@dataclass
class RunState:
    id: str = ""
    status: str = "running"
    reason: str = ""
    started: float = 0
    finished: float = 0
    settings: dict = field(default_factory=dict)
    step_names: list = field(default_factory=lambda: list(STEPS))
    titles: dict = field(default_factory=dict)      # of the columns of a playbook
    hosts: dict = field(default_factory=dict)

    def apply(self, event):
        kind = event["type"]
        host = self.hosts.get(event.get("host"))
        step = host.steps[event["step"]] if host and "step" in event else None
        if kind == "run_started":
            self.id, self.started, self.settings = event["run"], event["time"], event["settings"]
            self.step_names = event["steps"]
            self.hosts = {h["name"]: HostState(h["name"], h["critical"], steps={s: Step() for s in self.step_names})
                          for h in event["hosts"]}
        elif kind == "step_added":   # playbooks show their columns as they reach them
            self.step_names = [*self.step_names, event["step"]]
            self.titles[event["step"]] = event["title"]
            for each in self.hosts.values():
                each.steps[event["step"]] = Step()
        elif kind == "run_resumed":
            self.status, self.reason = "running", ""
            for name in event["hosts"]:
                retried = self.hosts[name]
                retried.status, retried.message = "waiting", ""
                for key, old in retried.steps.items():
                    if old.status not in DONE:
                        retried.steps[key] = Step()
        elif kind == "host_started":
            host.status = "running"
        elif kind == "host_finished":
            host.status, host.message = event["status"], event.get("message", "")
        elif kind == "step_started":
            step.status, step.started = "running", event["time"]
        elif kind == "step_finished":
            step.status, step.seconds = event["status"], event["seconds"]
            step.message, step.data = event["message"], event["data"]
        elif kind == "run_interrupted":
            self.mark_interrupted()
        elif kind == "run_stopping":
            self.reason = event["reason"]
        elif kind == "run_finished":
            self.status, self.finished = event["status"], event["time"]

    def mark_interrupted(self):
        """The process that was running this died without finishing it."""
        if self.status != "running":
            return
        self.status = "interrupted"
        for host in self.hosts.values():
            if host.status == "running":
                host.status = "interrupted"
                for step in host.steps.values():
                    if step.status == "running":
                        step.status = "interrupted"
            elif host.status == "waiting":
                host.status = "not_started"
