"""Snapshots. The engine only knows this interface, never a platform.

To support a platform, implement Provider in a module of app/integrations.
Methods are blocking and raise an exception if they fail. `ref` is how the
platform calls the host: an identifier chosen by the person who configures it.
"""
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Protocol

from .errors import UserError
from .integrations import PROVIDERS


class Provider(Protocol):
    title: str
    fields: list      # settings it needs: name, label, example and secret

    def guests(self) -> list[dict]:
        """What can have snapshots: ref, name and detail. Also proves that the settings work."""

    def machines(self) -> list[dict]:
        """What could be added as hosts: name, address, system (linux or windows), running, detail,
        and ref if it can have snapshots. What cannot be found out is left empty."""

    def validate(self, ref: str) -> None:
        """Fail if this one cannot have snapshots."""

    def create(self, ref: str, name: str) -> str:
        """Take a snapshot and return its identifier."""

    def rollback(self, ref: str, snapshot_id: str) -> None:
        """Return to the snapshot, and leave it running if it was."""

    def snapshots(self, ref: str) -> list[dict]:
        """All it has, also the ones of others: name, created (a time, or None) and detail."""

    def delete(self, ref: str, snapshot_id: str) -> None:
        """Nothing to do if it no longer exists."""


class Simulated:
    """Keeps a list of snapshots but protects nothing. For tests and demos."""

    def __init__(self, data_dir):
        self.dir = Path(data_dir) / "simulated-snapshots"

    def _path(self, ref, snapshot_id):
        return self.dir / f"{ref}@{snapshot_id}.json"

    def create(self, ref, name):
        self.dir.mkdir(parents=True, exist_ok=True)
        with self._path(ref, name).open("x") as f:
            json.dump({"ref": ref, "created": datetime.now(UTC).isoformat(), "rollbacks": 0}, f)
        return name

    def rollback(self, ref, snapshot_id):
        path = self._path(ref, snapshot_id)
        record = json.loads(path.read_text())
        record["rollbacks"] += 1
        path.write_text(json.dumps(record))

    def delete(self, ref, snapshot_id):
        self._path(ref, snapshot_id).unlink(missing_ok=True)


def get_provider(settings):
    """The provider of the terminal commands. None if there is not one."""
    name, options = settings.snapshot_provider, dict(settings.snapshot_options)
    if name == "none":
        return None
    if name == "simulated":
        return Simulated(settings.data_dir)
    if name not in PROVIDERS:
        raise UserError(f"Unknown snapshot provider: {name}. Valid: none, simulated, {', '.join(PROVIDERS)}")
    path = options.pop("secret_file", None)
    try:
        secret = Path(path).expanduser().read_text().strip() if path else ""
    except OSError as error:
        raise UserError(f"Cannot read the secret: {error}") from None
    return PROVIDERS[name](options, secret)
