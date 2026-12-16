#!/usr/bin/python3
"""How the host is, whatever is updated: its disks, its kernel and until when it is supported."""
import os
import re

from ansible.module_utils.basic import AnsibleModule

REAL = {"ext2", "ext3", "ext4", "xfs", "btrfs", "zfs", "f2fs", "jfs", "reiserfs", "bcachefs", "vfat", "nfs", "nfs4", "cifs"}


def mounts(text):
    """Where there is something that can be filled."""
    for line in text.splitlines():
        device, path, kind = line.split()[:3]
        path = re.sub(r"\\(\d{3})", lambda m: chr(int(m.group(1), 8)), path)
        if path == "/" or kind in REAL and (device.startswith("/dev/") or kind not in ("vfat",)):
            yield path, kind


def disks(text):
    found, seen = [], set()
    for path, kind in mounts(text):
        if kind in ("nfs", "nfs4", "cifs"):     # of another machine, and it can be hung
            continue
        try:
            stat, device = os.statvfs(path), os.stat(path).st_dev
        except OSError:
            continue
        used, free = stat.f_blocks - stat.f_bfree, stat.f_bavail
        if device in seen or not stat.f_blocks or os.path.isfile(path):
            continue
        seen.add(device)
        found.append({"path": path, "total_mb": stat.f_blocks * stat.f_frsize // 1024**2, "free_mb": free * stat.f_frsize // 1024**2,
                      "used": round(100 * used / max(1, used + free))})
    return sorted(found, key=lambda d: d["path"])[:30]


def main():
    module = AnsibleModule(argument_spec={}, supports_check_mode=True)
    with open("/proc/mounts") as f:
        found = disks(f.read())
    with open("/proc/uptime") as f:
        uptime = int(float(f.read().split()[0]))
    release = {}
    try:
        with open("/etc/os-release") as f:
            release = dict(line.rstrip().split("=", 1) for line in f if "=" in line)
    except OSError:
        pass
    module.exit_json(changed=False, vitals={
        "disks": found, "uptime": uptime, "kernel": os.uname().release,
        "release": release.get("VERSION_ID", "").strip("\"'"), "base": release.get("ID", "").strip("\"'"),
        "support_end": release.get("SUPPORT_END", "").strip("\"'")})


if __name__ == "__main__":
    main()
