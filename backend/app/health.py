"""What deserves attention on a host before it becomes a failed update."""
from .advisories import days_left

FULL = 90            # per cent of a disk
SOON = 90            # days before the end of support


def problems(vitals, support_end):
    found = [{"what": "disk", "name": d["path"], "used": d["used"], "free_mb": d["free_mb"]}
             for d in vitals.get("disks", []) if d["used"] >= FULL]
    found += [{"what": "service", "name": name} for name in vitals.get("failed", [])]
    days = days_left(support_end)
    if days is not None and days < SOON:
        found.append({"what": "unsupported" if days < 0 else "support_ends", "name": support_end})
    return found
