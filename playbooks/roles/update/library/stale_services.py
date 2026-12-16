#!/usr/bin/python3
"""Find services that still run code replaced by an update.

When a package replaces a program or library, the processes that had it loaded
keep the old file, which the kernel lists as "(deleted)" in /proc/PID/maps.
"""
import fnmatch
import glob
import os
import re
import shutil

from ansible.module_utils.basic import AnsibleModule

# Only executable segments of installed files: data files and temporary or
# shared memory are replaced all the time.
DELETED = re.compile(r"^\S+ ..x. \S+ \S+ \S+\s+/(?:usr|lib\w*|bin|sbin|opt)/.* \(deleted\)$", re.M)


def unit_of(cgroup):
    """Service of a cgroup v1 or v2 listing; None for sessions and containers."""
    for line in cgroup.splitlines():
        number, controllers, path = line.split(":", 2)
        if number != "0" and controllers != "name=systemd":
            continue
        parts = path.strip("/").split("/")
        if parts[0] != "system.slice":
            continue
        for part in parts:
            if part.endswith(".service"):
                return part[: -len(".service")]
            if part.endswith(".scope"):
                return None
    return None


def openrc_daemons():
    """PID of the main process of each service of OpenRC, from what it writes down."""
    found = {}
    for path in glob.glob("/run/openrc/daemons/*/*"):
        try:
            with open(path) as f:
                pidfile = next((line.strip()[8:] for line in f if line.startswith("pidfile=")), "")
            with open(pidfile) as f:
                found[int(f.read().split()[0])] = path.split("/")[-2]
        except (OSError, ValueError, IndexError):
            continue
    return found


def openrc_service(pid, daemons):
    """The service that started a process, if it is not inside a container."""
    if os.readlink("/proc/%s/ns/mnt" % pid) != os.readlink("/proc/1/ns/mnt"):
        return None
    with open("/proc/%s/cgroup" % pid) as f:
        match = re.search(r"/openrc[./]([^/\n]+)$", f.read(), re.M)
    if match:
        return match.group(1)
    pid = int(pid)
    while pid > 1:
        if pid in daemons:
            return daemons[pid]
        with open("/proc/%d/stat" % pid) as f:
            pid = int(f.read().rpartition(")")[2].split()[1])
    return None


def in_container():
    """It uses the kernel of its host: one installed inside changes nothing."""
    if os.path.exists("/run/systemd/container") or os.path.exists("/run/.containerenv"):
        return True
    try:
        with open("/proc/1/environ", "rb") as f:
            return any(v.startswith(b"container=") for v in f.read().split(b"\0"))
    except OSError:
        return False


def new_kernel():
    """A kernel installed after the system started. Not every distribution leaves a note."""
    if in_container():
        return False
    with open("/proc/stat") as f:
        started = next(int(line.split()[1]) for line in f if line.startswith("btime "))
    return any(os.stat(path).st_ctime > started for path in glob.glob("/boot/vmlinuz-*"))


def main():
    module = AnsibleModule(
        argument_spec={"exclude": {"type": "list", "elements": "str", "default": []},
                       "only_reboot": {"type": "bool", "default": False}},
        supports_check_mode=True,
    )
    reboot = os.path.exists("/run/reboot-required") or new_kernel()
    if module.params["only_reboot"]:
        module.exit_json(changed=False, reboot_required=reboot)
    stale, openrc = set(), not shutil.which("systemctl")
    daemons = openrc_daemons() if openrc else {}
    for pid in filter(str.isdigit, os.listdir("/proc")):
        try:
            with open("/proc/%s/maps" % pid, errors="replace") as f:
                if not DELETED.search(f.read()):
                    continue
            if openrc:
                unit = openrc_service(pid, daemons)
            else:
                with open("/proc/%s/cgroup" % pid) as f:
                    unit = unit_of(f.read())
        except OSError:  # the process has just ended
            continue
        if unit:
            stale.add(unit)
    excluded = {u for u in stale if any(fnmatch.fnmatch(u, p) for p in module.params["exclude"])}
    module.exit_json(
        changed=False,
        services=sorted(stale - excluded),
        manager="openrc" if openrc else "systemd",
        excluded=sorted(excluded),
        reboot_required=reboot,
    )


if __name__ == "__main__":
    main()
