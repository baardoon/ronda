"""Reads hosts from any inventory Ansible understands."""
import json
import os
import re
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

from .errors import UserError

BIN = Path(sys.executable).parent
# --limit gives a meaning to other characters, so a host could become several.
SAFE_NAME = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.-]*$")
JUMP = re.compile(r"proxy(jump|command)|(^|\s)-J", re.I)     # reached through another machine
SECRET = re.compile(r"pass(word|wd|phrase)?$|secret|token|_key$", re.I)


@dataclass
class Host:
    name: str
    critical: bool = False
    is_self: bool = False
    address: str = ""          # identifies the machine, whatever its name is
    secrets: set = field(default_factory=set, repr=False)
    snapshot: str = "available"     # available: if it has a provider | always | never
    snapshot_ref: str = ""          # how the provider calls it; by default, its name
    auto_rollback: bool = False
    backup: str = ""                # command that must work before updating
    provider: object = None         # instead of the one in the settings
    often_off: bool = False         # not answering is normal, not a failure
    server: tuple = ()              # address and port, to know whether it answers
    depends: tuple = ()             # hosts it needs: never touched at the same time, and those go first
    hours: object = None            # when it can be touched: a function of the time, or None for always
    restore: dict | None = None     # snapshot to return to, when that is what the run does


def ansible_env():
    return {
        "PATH": f"{BIN}{os.pathsep}{os.environ.get('PATH', os.defpath)}",
        "LC_ALL": "C.UTF-8",
        "ANSIBLE_NOCOLOR": "1",
        "ANSIBLE_FORCE_COLOR": "0",
        "ANSIBLE_PIPELINING": "True",  # far fewer trips; a host can opt out with ansible_pipelining
        "PYTHONWARNINGS": "ignore",  # about the code of Ansible, not about the hosts
    }


def _secrets(name, value, found):
    if isinstance(value, dict):
        for key, inner in value.items():
            _secrets(str(key), inner, found)
    elif isinstance(value, list):
        for inner in value:
            _secrets(name, inner, found)
    elif isinstance(value, (str, int)) and not isinstance(value, bool) and SECRET.search(name):
        text = str(value)
        if len(text) >= 4:  # hiding "1" or "no" everywhere would ruin the output
            found.add(text)


def _true(value):
    return value is True or str(value).lower() in ("true", "yes", "1", "on")


def parse_inventory(names, variables):
    hosts = []
    for name in names:
        if not SAFE_NAME.match(name):
            raise UserError(f"Host name not supported: {name!r}. Use letters, digits, '.', '-' and '_', "
                            "and put the address in ansible_host.")
        v = variables.get(name, {})
        local = v.get("ansible_connection") in ("local", "ansible.builtin.local") or (
            name == "localhost" and "ansible_host" not in v and "ansible_connection" not in v)
        route = " ".join(str(v[k]) for k in ("ansible_ssh_common_args", "ansible_ssh_extra_args") if k in v)
        found = set()
        _secrets("", v, found)
        snapshot = str(v.get("update_snapshot", "available"))
        if snapshot not in ("available", "always", "never"):
            raise UserError(f"{name}: update_snapshot must be available, always or never.")
        hosts.append(Host(
            name=name,
            snapshot=snapshot,
            snapshot_ref=str(v.get("update_snapshot_ref", "")),
            auto_rollback=_true(v.get("update_auto_rollback")),
            backup=str(v.get("update_backup") or "").strip(),
            critical=_true(v.get("update_critical")),
            depends=tuple(v.get("update_depends") or ()) if isinstance(v.get("update_depends"), (list, type(None)))
            else (str(v["update_depends"]),),
            often_off=_true(v.get("update_often_off")) and not JUMP.search(route),   # it cannot be known
            server=(str(v.get("ansible_host", name)), int(v.get("ansible_port", 22))),
            is_self=local or _true(v.get("update_self")),
            # The same private address can exist behind two jump hosts.
            address=f"{v.get('ansible_host', name)}:{v.get('ansible_port', 22)} {route}".strip(),
            secrets=found,
        ))
    return hosts


def _ansible(command, *args):
    done = subprocess.run([str(BIN / command), *args], capture_output=True, text=True, stdin=subprocess.DEVNULL,
                          env={**os.environ, **ansible_env(), "ANSIBLE_INVENTORY_UNPARSED_FAILED": "1"})
    if done.returncode:
        raise UserError(f"Ansible cannot read the inventory:\n{done.stderr.strip()}")
    return done.stdout


def load_inventory(path, limit=None):
    if not path:
        raise UserError("No inventory given. Use --inventory or the 'inventory' setting.")
    if not Path(path).exists():
        raise UserError(f"Inventory not found: {path}")
    options = ["-i", path, *(["--limit", limit] if limit else [])]
    variables = json.loads(_ansible("ansible-inventory", *options, "--list"))["_meta"]["hostvars"]
    # ansible-inventory sorts the groups; the order of the file matters to the user.
    listed = _ansible("ansible", "all", *options, "--list-hosts").splitlines()[1:]
    hosts = parse_inventory([name.strip() for name in listed if name.strip()], variables)
    if not hosts:
        raise UserError("No hosts match.")
    return hosts
