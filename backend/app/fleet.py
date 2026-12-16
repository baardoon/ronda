"""Hosts of the web application, and how they are handed to Ansible."""
import base64
import hashlib
import ipaddress
import json
import re
import shutil
import socket
import subprocess
import tempfile
from pathlib import Path

import yaml

from .errors import UserError
from .integrations import PLATFORMS
from .inventory import SAFE_NAME, Host

KNOWN = [{"id": p["id"], "name": p["name"], "package": p["package"]} for p in PLATFORMS if p["package"]]

DNS_NAME = re.compile(r"^(?=.{1,253}$)[A-Za-z0-9_]([A-Za-z0-9_-]*[A-Za-z0-9_])?(\.[A-Za-z0-9_]([A-Za-z0-9_-]*[A-Za-z0-9_])?)*\.?$")
USER = re.compile(r"^[A-Za-z_][A-Za-z0-9_.-]*\$?$")
WINDOWS_USER = re.compile(r"^(?:[A-Za-z0-9][A-Za-z0-9.-]*\\)?[^\W_][\w.-]*(?: [\w.-]+)*\$?(?:@[A-Za-z0-9.-]+)?$")
CONTAINER = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")
GROUP = re.compile(r"^[A-Za-z_][A-Za-z0-9_-]*$")
UNIT = re.compile(r"^[A-Za-z0-9:_.\\@][A-Za-z0-9:_.\\@-]*$")
HOST_KEY = re.compile(r"^(ssh-ed25519|ecdsa-sha2-nistp(?:256|384|521)|ssh-rsa) ([A-Za-z0-9+/]+=*)$")
PREFERRED = ["ssh-ed25519", "ecdsa-sha2-nistp256", "ecdsa-sha2-nistp384", "ecdsa-sha2-nistp521", "ssh-rsa"]


def valid_address(text):
    try:
        ipaddress.ip_address(text)
        return True
    except ValueError:
        return bool(DNS_NAME.match(text))


def valid_name(text):
    return bool(SAFE_NAME.match(text)) and len(text) <= 64


def valid_check(check):
    kind = check.get("type")
    if kind == "service":
        return set(check) == {"type", "name"} and bool(UNIT.match(str(check["name"])))
    if kind == "tcp":
        return set(check) == {"type", "port"} and type(check["port"]) is int and 0 < check["port"] < 65536
    if kind == "container":
        return set(check) == {"type", "name"} and bool(CONTAINER.match(str(check["name"])))
    if kind == "http":
        return set(check) <= {"type", "url", "validate_certs", "contains"} and \
            isinstance(check.get("contains", ""), str) and len(check.get("contains", "")) <= 200 and \
            bool(re.match(r"^https?://[^\s/]+\S*$", str(check.get("url")))) and \
            isinstance(check.get("validate_certs", True), bool)
    return False


def fingerprint(key):
    digest = hashlib.sha256(base64.b64decode(key.split()[1])).digest()
    return "SHA256:" + base64.b64encode(digest).decode().rstrip("=")


def scan(address, port):
    """Ask a server for its host key. Nobody has verified it yet."""
    done = subprocess.run(
        ["ssh-keyscan", "-T", "5", "-p", str(port), "-t", "ed25519,ecdsa,rsa", "--", address],
        capture_output=True, text=True, timeout=30, stdin=subprocess.DEVNULL)
    found = {}
    for line in done.stdout.splitlines():
        key = line.partition(" ")[2].strip()
        if not line.startswith("#") and HOST_KEY.match(key):
            found[key.split()[0]] = key
    for kind in PREFERRED:
        if kind in found:
            return found[kind]
    raise UserError(f"There is no SSH server answering at {address}, port {port}.")


def answers(address, port, seconds=5):
    """Blocking. Whether there is anything at all there: it says nothing of whether it can be entered."""
    try:
        socket.create_connection((address, port), seconds).close()
        return True
    except OSError:
        return False


class _Dumper(yaml.SafeDumper):
    pass


# Everything a person typed is marked, so Ansible never evaluates it as a template.
_Dumper.add_representer(str, lambda dumper, text: dumper.represent_scalar("!unsafe", text, style='"'))


def tag_groups(rows):
    """The tags are the groups of a playbook. Ansible does not allow every name."""
    groups, taken = {}, {r["name"] for r in rows} | {"all", "ungrouped", "localhost"}
    for row in rows:
        for tag in json.loads(row["tags"]):
            if GROUP.match(tag) and tag not in taken:
                groups.setdefault(tag, {"hosts": {}})["hosts"][row["name"]] = {}
    return groups


class Workspace:
    """Temporary inventory of a run: the only place where secrets are in clear."""

    # An update can reset the network, so connections are not kept. The user is already an
    # administrator: there is nobody to become.
    WINDOWS = {"ansible_connection": "ssh", "ansible_shell_type": "powershell", "ansible_become": False,
               "ansible_ssh_args": "-C -o ControlMaster=no -o ControlPath=none"}

    def __init__(self, rows, vault, groups=False):
        self.dir = Path(tempfile.mkdtemp(prefix="run-"))
        try:
            hosts, known, self.hosts = {}, [], []
            for row in rows:
                key = self.dir / f"key-{row['key_id']}"
                if not key.exists():
                    self._write(key, vault.decrypt(row["private"]))
                alias = f"host-{row['id']}"
                known.append(f"{alias} {row['host_key']}\n")
                password = vault.decrypt(row["sudo_password"])
                hosts[row["name"]] = {
                    "ansible_host": row["address"], "ansible_port": row["port"], "ansible_user": row["user"],
                    "ansible_ssh_private_key_file": str(key),
                    "ansible_ssh_common_args":
                        f"-F none -o IdentitiesOnly=yes -o HostKeyAlias={alias} -o GlobalKnownHostsFile=/dev/null"
                        f" -o UserKnownHostsFile={self.dir}/known_hosts -o PasswordAuthentication=no"
                        " -o ServerAliveInterval=15 -o ServerAliveCountMax=8",
                    **(self.WINDOWS if row["system"] == "windows" else {"ansible_python_interpreter": "auto_silent"}),
                    "update_checks": json.loads(row["checks"]),
                    "update_security_only": bool(row["security_only"]),
                    "update_exclude": json.loads(row["exclude"]),
                    "update_reboot": row["reboot_policy"],
                    "update_platforms": KNOWN,
                    "update_removals": row["removals"],
                    "update_restart": bool(row["restart_services"]),
                    "update_restart_exclude_more": json.loads(row["keep_services"]),
                    "update_clean": bool(row["clean"]),
                    "update_min_free_mb": {"/": row["min_free_mb"], "/boot": 100},
                    "update_check_retries": 1 + row["check_seconds"] // 5,   # one every 5 seconds
                    "update_backup": row["backup"],
                    "update_known_changes": row.get("known", []),
                    **({"ansible_become_password": password} if password else {}),
                }
                self.hosts.append(Host(row["name"], critical=bool(row["critical"]), is_self=bool(row["is_self"]),
                                       address=f"{row['address']}:{row['port']}",
                                       secrets={password} if len(password) >= 4 else set(),
                                       snapshot=row["snapshot"], snapshot_ref=row["snapshot_ref"], backup=row["backup"],
                                       auto_rollback=bool(row["auto_rollback"]), provider=row.get("provider"),
                                       restore=row.get("restore"), depends=row.get("needs", ()), hours=row.get("open"), often_off=bool(row["often_off"]),
                                       server=(row["address"], row["port"])))
            self._write(self.dir / "known_hosts", "".join(known))
            self.inventory = self.dir / "inventory.yml"
            inventory = {"hosts": hosts}
            if groups:
                inventory["children"] = tag_groups(rows)
            self._write(self.inventory, yaml.dump({"all": inventory}, Dumper=_Dumper, sort_keys=False))
        except BaseException:
            self.close()
            raise

    @staticmethod
    def _write(path, text):
        path.touch(mode=0o600)
        path.write_text(text)

    def close(self):
        shutil.rmtree(self.dir, ignore_errors=True)
