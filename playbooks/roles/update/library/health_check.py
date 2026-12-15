#!/usr/bin/python3
"""Check services, TCP ports and URLs, with retries."""
import json
import os
import re
import shutil
import socket
import ssl
import subprocess
import time
import urllib.error
import urllib.request

from ansible.module_utils.basic import AnsibleModule

REQUIRED = {"service": "name", "tcp": "port", "http": "url", "container": "name"}


def container_problem(name, timeout):
    for program in ("docker", "podman"):
        if not shutil.which(program):
            continue
        done = subprocess.run([program, "container", "inspect", "--format", "{{json .State}}", "--", name],
                              capture_output=True, text=True, timeout=timeout)
        if done.returncode:
            continue
        state = json.loads(done.stdout)
        health = (state.get("Health") or {}).get("Status") or "none"
        if state["Status"] != "running":
            return "container %s is %s" % (name, state["Status"])
        # "starting" is not healthy yet: there are retries for that.
        return None if health in ("none", "healthy") else "container %s is %s" % (name, health)
    return "container %s does not exist" % name


def openrc(*args, timeout=30):
    """None where there is systemd."""
    if shutil.which("systemctl"):
        return None
    path = os.environ.get("PATH", "") + ":/sbin:/usr/sbin"
    return subprocess.run(args, capture_output=True, text=True, timeout=timeout, env=dict(os.environ, PATH=path, NO_COLOR="1"))


def failed_units():
    done = openrc("rc-status", "--nocolor", "--crashed")
    if done:
        return sorted(line.split()[0] for line in done.stdout.splitlines() if line.strip())
    done = subprocess.run(["systemctl", "list-units", "--failed", "--plain", "--no-legend", "--full"],
                          capture_output=True, text=True, timeout=30)
    return sorted(line.split()[0] for line in done.stdout.splitlines() if line.strip())


def problem(check, timeout):
    """None if the check passes, otherwise what is wrong."""
    try:
        if check["type"] == "service":
            done = openrc("rc-service", "--nocolor", "--", re.sub(r"\.service$", "", check["name"]), "status", timeout=timeout)
            if done:
                said = re.search(r"status: (\w+)", done.stdout + done.stderr)
                return "service %s is %s" % (check["name"], said.group(1) if said else "unknown") if done.returncode else None
            done = subprocess.run(["systemctl", "is-active", "--", check["name"]],
                                  capture_output=True, text=True, timeout=timeout)
            if done.returncode:
                return "service %s is %s" % (check["name"], done.stdout.strip() or "unknown")
        elif check["type"] == "tcp":
            address = (check.get("host", "127.0.0.1"), int(check["port"]))
            socket.create_connection(address, timeout).close()
        elif check["type"] == "container":
            return container_problem(check["name"], timeout)
        else:
            context = None
            if check["url"].startswith("https:") and not check.get("validate_certs", True):
                context = ssl._create_unverified_context()
            expected, text = check.get("status"), ""
            try:
                with urllib.request.urlopen(check["url"], timeout=timeout, context=context) as reply:
                    status = reply.status
                    text = reply.read(1024**2).decode(errors="replace")
            except urllib.error.HTTPError as error:
                status = error.code
            if status != int(expected) if expected else status >= 400:
                return "%s answered %d" % (check["url"], status)
            if check.get("contains") and check["contains"] not in text:
                return "%s does not contain: %s" % (check["url"], check["contains"])
    except Exception as error:
        return "%s %s: %s" % (check["type"], check[REQUIRED[check["type"]]], getattr(error, "reason", None) or error)
    return None


def main():
    module = AnsibleModule(
        argument_spec={
            "checks": {"type": "list", "elements": "dict", "default": []},
            "retries": {"type": "int", "default": 1},
            "delay": {"type": "int", "default": 5},
            "timeout": {"type": "int", "default": 10},
            "failed_before": {"type": "list", "elements": "str"},
        },
        supports_check_mode=True,
    )
    checks = module.params["checks"]
    for check in checks:
        if not check.get(REQUIRED.get(check.get("type"))):
            module.fail_json(msg="Invalid check: %s" % check)
        if check["type"] == "http" and not check["url"].startswith(("http://", "https://")):
            module.fail_json(msg="Invalid check: %s" % check)

    before = module.params["failed_before"]
    retries, log = max(1, module.params["retries"]), []
    for attempt in range(1, retries + 1):
        # All of them every time: they must be healthy at once.
        problems = [p for p in (problem(c, module.params["timeout"]) for c in checks) if p]
        failing = failed_units()
        if before is not None:
            problems += ["%s has started to fail" % unit for unit in failing if unit not in before]
        if not problems:
            done = "%d checks passed." % len(checks) if checks else \
                "No checks are configured for this host: only failed services were looked at."
            module.exit_json(changed=False, failed_units=failing, stdout="\n".join(log + [done]))
        log += ["Attempt %d of %d: %s" % (attempt, retries, text) for text in problems]
        if attempt < retries:
            time.sleep(module.params["delay"])
    module.fail_json(msg="Not healthy: %s." % "; ".join(problems), stdout="\n".join(log))


if __name__ == "__main__":
    main()
