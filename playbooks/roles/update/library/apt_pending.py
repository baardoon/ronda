#!/usr/bin/python3
"""Refresh the package lists and report what an upgrade would do."""
import fnmatch
import os
import re
import subprocess
import time

from ansible.module_utils.basic import AnsibleModule

# Inst openssl [3.5.4-1] (3.5.4-2 Debian-Security:13/stable-security [amd64])
INSTALL = re.compile(r"^Inst (\S+) (?:\[([^\]]+)\] )?\((\S+) (.*?)(?: \[[^\]]+\])?\)")
REMOVE = re.compile(r"^Remv (\S+)")


def parse(text):
    packages, removals = [], []
    for line in text.splitlines():
        match = INSTALL.match(line)
        if match:
            name, current, candidate, origin = match.groups()
            packages.append({
                "name": name,
                "current": current or "",
                "candidate": candidate,
                "security": "-security" in origin.lower(),
            })
            continue
        match = REMOVE.match(line)
        if match:
            removals.append(match.group(1))
    return packages, removals


def choose(packages, security_only, exclude):
    """Split into what the settings allow and the names left out."""
    chosen, left_out = [], []
    for package in packages:
        name = package["name"]
        excluded = any(fnmatch.fnmatch(name.split(":")[0], pattern) for pattern in exclude)
        if excluded or (security_only and not package["security"]):
            left_out.append(name)
        elif package["current"]:  # new packages come along if something needs them
            chosen.append(package)
    return chosen, left_out


def main():
    module = AnsibleModule(argument_spec={
        "lock_timeout": {"type": "int", "default": 60},
        "refresh": {"type": "bool", "default": True},
        "security_only": {"type": "bool", "default": False},
        "exclude": {"type": "list", "elements": "str", "default": []},
    })
    security_only, exclude = module.params["security_only"], module.params["exclude"]
    env = dict(os.environ, LC_ALL="C", DEBIAN_FRONTEND="noninteractive")

    def run(*args):
        return subprocess.run(args, capture_output=True, text=True, env=env)

    def simulate(arguments):
        plan = run("apt-get", "-s", "-q", *arguments)
        if plan.returncode:
            module.fail_json(msg="APT cannot work out the upgrade.", stdout=plan.stdout, stderr=plan.stderr)
        return (*parse(plan.stdout), plan.stdout)

    deadline = time.monotonic() + module.params["lock_timeout"]
    while module.params["refresh"]:
        # Without this option a repository that is down would go unnoticed.
        update = run("apt-get", "-q", "-o", "APT::Update::Error-Mode=any", "update")
        if update.returncode == 0:
            break
        if "Could not get lock" not in update.stderr or time.monotonic() >= deadline:
            errors = [x for x in update.stderr.splitlines() if x.startswith("E:")]
            module.fail_json(msg="Could not refresh the package lists. " + " ".join(errors),
                             stdout=update.stdout, stderr=update.stderr)
        time.sleep(1)

    arguments, left_out = ["dist-upgrade"], []
    packages, removals, text = simulate(arguments)
    if security_only or exclude:
        chosen, left_out = choose(packages, security_only, exclude)
        packages, removals = [], []
        if chosen:
            arguments = ["install", "--only-upgrade", *("%s=%s" % (p["name"], p["candidate"]) for p in chosen)]
            packages, removals, text = simulate(arguments)
            # A dependency may bring back something that was excluded.
            forced = [p["name"] for p in packages
                      if any(fnmatch.fnmatch(p["name"].split(":")[0], pattern) for pattern in exclude)]
            if forced:
                module.fail_json(msg="Excluded, but other updates need it: %s." % ", ".join(forced), stdout=text)
            left_out = [name for name in left_out if name not in {p["name"] for p in packages}]
    module.exit_json(changed=False, packages=packages, removals=removals, left_out=left_out,
                     arguments=arguments, stdout=text)


if __name__ == "__main__":
    main()
