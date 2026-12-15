"""Runs on disk: one directory each, with the events and the output of every step."""
import fcntl
import hashlib
import json
import os
import time
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

from .errors import UserError
from .state import RunState

HIDDEN = "********"


class Busy(UserError):
    pass


@contextmanager
def lock(path, message):
    """Held by the process, so it disappears with it: nothing to clean after a crash."""
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with path.open("a") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise Busy(message) from None
        yield


def host_lock(data_dir, host):
    digest = hashlib.sha256(host.address.encode()).hexdigest()[:24]
    return lock(Path(data_dir) / "locks" / digest, "Another operation is in progress on this host.")


class Redactor:
    def __init__(self, secrets):
        # As it is, and as it appears inside JSON. Longest first, as one may contain another.
        forms = {f for s in secrets for f in (s, json.dumps(s)[1:-1], json.dumps(s, ensure_ascii=False)[1:-1])}
        self.forms = sorted(forms, key=len, reverse=True)

    def __call__(self, value):
        if isinstance(value, str):
            for secret in self.forms:
                value = value.replace(secret, HIDDEN)
            return value
        if isinstance(value, dict):
            return {k: self(v) for k, v in value.items()}
        if isinstance(value, (list, tuple)):
            return [self(v) for v in value]
        return value


def new_run_id(data_dir):
    base = datetime.now().strftime("%Y%m%d-%H%M%S")
    for n in range(1, 1000):
        run_id = base if n == 1 else f"{base}-{n}"
        try:
            (Path(data_dir) / "runs" / run_id).mkdir(parents=True, mode=0o700)
            return run_id
        except FileExistsError:
            continue
    raise UserError("Cannot create a run.")


class Run:
    """An open run: the state in memory plus its file."""

    def __init__(self, data_dir, run_id):
        self.dir = Path(data_dir) / "runs" / run_id
        self.id = run_id
        self.path = self.dir / "events.jsonl"
        self.state = RunState(id=run_id)
        self.redact = Redactor([])
        self.listeners = []
        self._seq = 0
        if not self.dir.is_dir() or run_id != Path(run_id).name:
            raise UserError(f"Run not found: {run_id}")
        if self.path.exists():
            for line in self.path.read_text().splitlines():
                try:
                    event = json.loads(line)
                except ValueError:  # cut short by a crash
                    continue
                self.state.apply(event)
                self._seq = event["seq"]

    def lock(self):
        return lock(self.dir / "lock", f"Run {self.id} is in progress.")

    def record_interruption(self):
        """Write down what open_run() only noticed, before adding more events."""
        if self.state.status == "interrupted":
            self.emit("run_interrupted")

    def emit(self, kind, **values):
        self._seq += 1
        event = self.redact({"seq": self._seq, "time": round(time.time(), 3), "run": self.id,
                             "type": kind, **values})
        line = json.dumps(event, ensure_ascii=False)
        new = not self.path.exists()
        with open(os.open(self.path, os.O_RDWR | os.O_CREAT | os.O_APPEND, 0o600), "r+") as f:
            size = f.seek(0, 2)
            if not new and size:
                f.seek(size - 1)
                if f.read(1) != "\n":  # do not continue a line cut short by a crash
                    line = "\n" + line
            f.write(line + "\n")
        self.state.apply(event)
        for listener in self.listeners:
            listener(event, self.state)

    def output_path(self, host, step):
        path = self.dir / "output" / host
        path.mkdir(parents=True, exist_ok=True, mode=0o700)
        return path / f"{step}.log"


def list_runs(data_dir):
    root = Path(data_dir) / "runs"
    return sorted(p.name for p in root.iterdir() if p.is_dir()) if root.is_dir() else []


def open_run(data_dir, run_id=None):
    """Open a saved run, the last one by default, noticing if it was interrupted."""
    runs = list_runs(data_dir)
    if not runs:
        raise UserError(f"There are no runs in {data_dir}.")
    run = Run(data_dir, run_id or runs[-1])
    try:
        with run.lock():
            run = Run(data_dir, run.id)
            run.state.mark_interrupted()
    except Busy:
        pass
    return run
