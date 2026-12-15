#!/usr/bin/python3
"""Find services that still run code replaced by an update.

When a package replaces a program or library, the processes that had it loaded
keep the old file, which the kernel lists as "(deleted)" in /proc/PID/maps.
"""
import fnmatch
import glob
import os
import re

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


def new_kernel():
    """A kernel installed after the system started. Not every distribution leaves a note."""
    with open("/proc/stat") as f:
        started = next(int(line.split()[1]) for line in f if line.startswith("btime "))
    return any(os.stat(path).st_ctime > started for path in glob.glob("/boot/vmlinuz-*"))


def main():
    module = AnsibleModule(
        argument_spec={"exclude": {"type": "list", "elements": "str", "default": []}},
        supports_check_mode=True,
    )
    stale = set()
    for pid in filter(str.isdigit, os.listdir("/proc")):
        try:
            with open("/proc/%s/maps" % pid, errors="replace") as f:
                if not DELETED.search(f.read()):
                    continue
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
        excluded=sorted(excluded),
        reboot_required=os.path.exists("/run/reboot-required") or new_kernel(),
    )


if __name__ == "__main__":
    main()
