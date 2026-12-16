"""Hosts proposed from an inventory of Ansible or from a platform. Nothing is added here: a person
chooses which ones, and their fingerprints are confirmed as when adding them one by one."""
import ipaddress
import json
import re
import subprocess
import tempfile
from pathlib import Path

from .errors import UserError
from .inventory import BIN, ansible_env

MOST = 1000
WINDOWS = ("winrm", "psrp")


def _plain(value):
    """What is written there as it is: templates belong to whoever wrote them."""
    text = str(value) if isinstance(value, (str, int)) and not isinstance(value, bool) else ""
    return "" if "{{" in text else text.strip()


def from_inventory(text):
    with tempfile.TemporaryDirectory(prefix="import-") as folder:
        path = Path(folder) / "hosts.yml"       # this name is good for both formats
        path.write_text(text)
        try:
            # Only files with a list: the other kinds of inventory are programs, or ask other services.
            done = subprocess.run(
                [str(BIN / "ansible-inventory"), "-i", str(path), "--list"], capture_output=True, text=True, timeout=60,
                stdin=subprocess.DEVNULL, cwd=folder, env={
                    "HOME": folder, **ansible_env(), "ANSIBLE_INVENTORY_ENABLED": "ansible.builtin.yaml,ansible.builtin.ini",
                    "ANSIBLE_INVENTORY_UNPARSED_FAILED": "1"})
        except subprocess.TimeoutExpired:
            raise UserError("That is not an inventory of Ansible.") from None
    try:
        data = json.loads(done.stdout) if done.returncode == 0 else None
    except ValueError:
        data = None
    if not data:
        raise UserError("That is not an inventory of Ansible.")
    variables, groups = data.pop("_meta", {}).get("hostvars", {}), {}

    def members(group, seen=()):
        inner = data.get(group) or {}
        found = set(inner.get("hosts") or [])
        for child in inner.get("children") or []:
            if child not in seen:
                found |= members(child, (*seen, group))
        return found
    for group in data:
        if group not in ("all", "ungrouped"):
            for name in members(group):
                groups.setdefault(name, []).append(group[:32])
    found = []
    for name in sorted(set(variables) | members("all") | set(groups))[:MOST]:
        own = variables.get(name, {})
        if _plain(own.get("ansible_connection")) == "local":
            continue
        port = _plain(own.get("ansible_port"))
        windows = own.get("ansible_connection") in WINDOWS or own.get("ansible_shell_type") in ("powershell", "cmd")
        found.append({"name": name, "address": _plain(own.get("ansible_host")) or name, "user": _plain(own.get("ansible_user")),
                      "port": int(port) if port.isdigit() and own.get("ansible_connection") not in WINDOWS else 22,
                      "tags": sorted(groups.get(name, [])), "system": "windows" if windows else "linux", "ref": "", "detail": "", "running": True})
    if not found:
        raise UserError("That is not an inventory of Ansible.")
    return found


def from_platform(provider):
    return [{"port": 22, "user": "", "tags": [], "ref": "", "detail": "", **machine} for machine in provider.machines()[:MOST]]


def proposed(found, hosts):
    """With names that can be used, and saying which ones are already here."""
    names, places = {h["name"].lower() for h in hosts}, {(h["address"].lower(), h["port"]) for h in hosts}
    refs = {(h["integration_id"], h["snapshot_ref"]) for h in hosts if h["snapshot_ref"]}
    for item in found:
        item["name"] = re.sub(r"[^A-Za-z0-9_.-]+", "-", item["name"]).strip("-.")[:64] or "host"
        item["exists"] = item["name"].lower() in names or (item["address"].lower(), item["port"]) in places or \
            bool(item["ref"]) and (item.get("integration_id"), item["ref"]) in refs
    return found


def usable(address):
    """Whether an address of a machine is good to reach it from outside."""
    try:
        there = ipaddress.ip_interface(address).ip
    except ValueError:
        return ""
    return "" if there.is_loopback or there.is_link_local or there.is_unspecified else str(there)
