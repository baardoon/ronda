"""Progress of a run in a terminal: a live matrix, or plain lines in a log."""
import shutil
import sys
import time

from .state import ALL_STEPS

TITLES = {"check_before": "Check", "search": "Search", "backup": "Backup", "snapshot": "Snapshot",
          "upgrade": "Upgrade", "restart": "Restart", "check_after": "Verify", "rollback": "Go back"}
# The symbol alone is enough: colour only reinforces it.
SYMBOLS = {"waiting": "·", "running": "▸", "ok": "✓", "changed": "●", "skipped": "–",
           "failed": "✗", "interrupted": "!", "not_started": "–", "reverted": "↶"}
COLOURS = {"running": "33", "ok": "32", "changed": "32", "failed": "31", "interrupted": "31"}
RUN = {"running": "Running", "ok": "Finished", "failed": "Finished with failures",
       "stopped": "Stopped", "halted": "Stopped after too many failures in a row",
       "interrupted": "Interrupted"}


def duration(seconds):
    seconds = int(seconds)
    return f"{seconds} s" if seconds < 60 else f"{seconds // 60} min {seconds % 60:02d} s"


def packages(host):
    found = host.steps["search"].data.get("packages", [])
    security = sum(p["security"] for p in found)
    return f"{len(found)} packages" + (f", {security} security" if security else "")


def matrix(state, now, colour=False):
    names = max([4, *map(len, state.hosts)])
    lines = ["Host".ljust(names) + "  " + "".join(
        (TITLES.get(n) or state.titles.get(n, n))[:11].ljust(12) for n in state.step_names)]
    groups = [[h for h in state.hosts.values() if h.critical == c] for c in (False, True)]
    for critical, hosts in enumerate(groups):
        if critical and hosts:
            lines.append("Critical, one at a time")
        for host in hosts:
            line = host.name.ljust(names) + "  "
            for name in state.step_names:
                step = host.steps[name]
                status = step.status
                seconds = now - step.started if status == "running" else step.seconds
                text = SYMBOLS[status]
                if status not in ("waiting", "skipped", "interrupted"):
                    text += " " + duration(seconds)
                text = text.ljust(12)
                line += f"\033[{COLOURS[status]}m{text}\033[0m" if colour and status in COLOURS else text
            if host.status in ("not_started", "reverted", "interrupted", "skipped"):
                line += host.status.replace("_", " ")
            lines.append(line.rstrip())
    return lines


def summary(state):
    lines = []
    for host in state.hosts.values():
        if host.message:
            lines.append(f"{host.name}: {host.message}")
        data = host.steps["restart"].data if "restart" in host.steps else {}
        if data.get("reboot_required"):
            lines.append(f"{host.name}: the system must be rebooted to complete the update.")
        if data.get("not_restarted"):
            lines.append(f"{host.name}: restart when convenient: {', '.join(data['not_restarted'])}.")
    counts = {}
    for host in state.hosts.values():
        counts[host.status] = counts.get(host.status, 0) + 1
    detail = ", ".join(f"{n} {status.replace('_', ' ')}" for status, n in counts.items())
    lines.append(f"{RUN[state.status]}: {detail}.")
    return lines


class PlainView:
    def __init__(self, out=sys.stdout):
        self.out = out

    def __call__(self, event, state):
        kind, host = event["type"], event.get("host", "")
        if kind == "step_finished":
            step = state.hosts[host].steps[event["step"]]
            note = event["message"] or (packages(state.hosts[host]) if event["step"] == "search" else "")
            print(f"{SYMBOLS[step.status]} {host}  {TITLES.get(event['step'], event['step'])}: {step.status}, "
                  f"{duration(step.seconds)}" + (f". {note}" if note else ""), file=self.out, flush=True)
        elif kind == "run_stopping":
            print(stopping(state), file=self.out, flush=True)

    def refresh(self, state):
        pass


class LiveView:
    """Redraws the matrix in place."""

    def __init__(self, out=sys.stdout):
        self.out = out
        self.drawn = 0

    def __call__(self, event, state):
        if event["type"] != "task":
            self.refresh(state)

    def refresh(self, state):
        lines = matrix(state, time.time(), colour=True)
        if state.status == "running" and state.reason:
            lines.append(stopping(state))
        up = f"\033[{self.drawn}A" if self.drawn else ""
        self.out.write(up + "".join(f"\r\033[K{line}\n" for line in lines) + "\033[J")
        self.out.flush()
        self.drawn = len(lines)


def stopping(state):
    why = "Too many failures in a row" if state.reason == "failures" else "Stopping"
    return f"{why}: finishing the hosts in progress, no more will start."


def choose_view(state_hosts, plain=False, out=sys.stdout):
    size = shutil.get_terminal_size()
    width = max([4, *map(len, state_hosts)]) + 2 + 12 * len(ALL_STEPS) + 12
    # A line that wraps, or a table taller than the screen, cannot be redrawn.
    fits = len(state_hosts) + 4 < size.lines and width <= size.columns
    return LiveView(out) if out.isatty() and fits and not plain else PlainView(out)
