"""From what Windows Update says to what the rest of the steps understand, and back."""
import re

SECURITY = {"security updates", "critical updates"}


def update_packages(updates):
    """A list with the same fields as the packages of Linux."""
    found = []
    for update in updates.values():
        kb = ", ".join(f"KB{number}" for number in update.get("kb") or [])
        title = re.sub(r"\s*\(KB\d+\)", "", update["title"]) if kb else update["title"]
        found.append({"name": title, "current": "", "candidate": kb,
                      "security": bool(SECURITY & {c.lower() for c in update.get("categories") or []})})
    return sorted(found, key=lambda p: (not p["security"], p["name"], p["candidate"]))


def update_patterns(exclude):
    """KB5034439, or part of a title with wildcards, as the expressions Windows Update takes."""
    wild = {"*": ".*", "?": "."}
    return ["(?i)^" + "".join(wild.get(c) or re.escape(c) for c in text) + "$" for text in exclude]


class FilterModule:
    def filters(self):
        return {"update_packages": update_packages, "update_patterns": update_patterns}
