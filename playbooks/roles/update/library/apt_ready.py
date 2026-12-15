#!/usr/bin/python3
"""Fail unless APT can be used safely: space, locks and no broken packages."""
import fcntl
import os
import subprocess
import time

from ansible.module_utils.basic import AnsibleModule

LOCKS = ["/var/lib/dpkg/lock-frontend", "/var/lib/dpkg/lock", "/var/lib/apt/lists/lock"]


def locked():
    for path in LOCKS:
        if not os.path.exists(path):
            continue
        with open(path, "r+") as f:
            try:
                fcntl.lockf(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                return path
    return None


def main():
    module = AnsibleModule(
        argument_spec={
            "min_free_mb": {"type": "dict", "default": {}},
            "lock_timeout": {"type": "int", "default": 60},
        },
        supports_check_mode=True,
    )
    for path, minimum in module.params["min_free_mb"].items():
        if not os.path.isdir(path):
            continue
        stat = os.statvfs(path)
        free = stat.f_bavail * stat.f_frsize // 1024**2
        if free < int(minimum):
            module.fail_json(msg="Only %d MB free in %s, %s MB required." % (free, path, minimum))

    deadline = time.monotonic() + module.params["lock_timeout"]
    while True:
        lock = locked()
        if not lock:
            break
        if time.monotonic() >= deadline:
            module.fail_json(msg="Another package manager is running (%s is locked)." % lock)
        time.sleep(1)

    audit = subprocess.run(["dpkg", "--audit"], capture_output=True, text=True)
    if audit.returncode or audit.stdout.strip():
        module.fail_json(msg="There are half-installed packages. See: dpkg --audit",
                         stdout=audit.stdout, stderr=audit.stderr)
    module.exit_json(changed=False)


if __name__ == "__main__":
    main()
