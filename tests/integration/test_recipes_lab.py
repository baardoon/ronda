"""A playbook made by choosing steps, from the form to hosts of several distributions."""
from conftest import docker
from test_lab import BROKEN, GOOD, RPM

KEY = "ssh-ed25519 " + "A" * 60 + " ana@example.com"
SECRET = "a secret 'with' $things {{ inside }}"


def steps(page="one"):
    return [
        {"kind": "packages", "title": "Application", "state": "latest", "names": ["lab-app"]},
        {"kind": "file", "title": "Settings", "action": "write", "path": "/etc/lab-made", "content": f"{page} {{{{ TOKEN }}}}\n", "mode": "0600"},
        {"kind": "service", "title": "Restart", "name": "lab-app", "state": "restarted", "enabled": True, "after_change": True},
        {"kind": "user", "title": "Ana", "name": "ana", "state": "present", "shell": "/bin/sh", "keys": [KEY]},
        {"kind": "user", "title": "Ana manages", "name": "ana", "state": "present", "sudo": True, "only": "RedHat"},
        {"kind": "command", "title": "As Ana", "command": "echo \"I am $(id -un) in $(pwd)\" '{{.Names}}'", "user": "ana", "folder": "/tmp", "only_reads": True},
        {"kind": "command", "title": "Token", "command": "echo \"it is $TOKEN\"; exit 4", "codes": [4], "only_reads": True},
        {"kind": "reboot", "title": "Reboot"},
        {"kind": "check", "title": "Service", "what": "service", "service": "lab-app"},
        {"kind": "check", "title": "Port", "what": "port", "port": 8080},
        {"kind": "check", "title": "Health", "what": "url", "url": "http://127.0.0.1:8080/health"},
        {"kind": "command", "title": "Last", "command": "touch /etc/lab-last"}]


def test_made_by_choosing(application, fresh):
    names = [GOOD[1], GOOD[2], *RPM, BROKEN]
    fresh(GOOD[0])
    fresh(*names)
    key = application.call("POST", "/keys", name="lab")
    ids = {n: application.lab_host(n, key) for n in [*names, GOOD[0]]}
    number = application.call("POST", "/playbooks", name="Made", steps=steps(), secrets={"TOKEN": SECRET})["id"]

    def play(check=False):
        latest = application.call("GET", "/repositories")[0]["latest"]
        application.call("POST", f"/repositories/{number}/approve", commit=latest)
        run = application.call("POST", f"/repositories/{number}/run", playbook="made.yml", hosts=list(ids.values()), check=check)
        run = application.follow(run["id"])
        return run, {h["name"]: h for h in run["hosts"]}
    _, hosts = play(check=True)
    assert "failed" not in {h["status"] for h in hosts.values()}, "\n".join(f"{n} {h}" for n, h in hosts.items() if h["status"] == "failed")
    assert docker(RPM[0], "ls /etc/lab-made /etc/lab-last 2>/dev/null; id ana 2>/dev/null; true") == ""

    # This one does not have what Ansible needs for its packages, and here it cannot be downloaded.
    del ids[GOOD[0]]
    run, hosts = play()
    assert len(run["titles"]) == len(steps())
    failed = {n: h["message"] for n, h in hosts.items() if h["status"] not in ("ok", "changed")}
    assert set(failed) == {BROKEN}, failed
    for name in names[:-1]:
        assert docker(name, "cat /etc/lab-made; stat -c %a /etc/lab-made") == f"one {SECRET}\n600"
        assert docker(name, "stat -c '%U %a' /home/ana/.ssh/authorized_keys; cat /home/ana/.ssh/authorized_keys; ls /etc/lab-last").splitlines() == \
            ["ana 600", KEY, "/etc/lab-last"]
    assert docker(RPM[1], "sudo -l -U ana | grep -c NOPASSWD") == "1"
    assert docker(BROKEN, "ls /etc/lab-last 2>/dev/null || echo none") == "none"
    said = "".join(application.web.get(f"/runs/{run['id']}/output", params={"host": GOOD[2], "step": s}).text for s in run["titles"])
    assert "I am ana in /tmp {{.Names}}" in said and "it is " in said and SECRET not in said
    # The summary says what changed; a file with a secret, without its lines.
    changes = {run["titles"][s]: d.get("data", {}).get("changes", []) for s, d in hosts[GOOD[2]]["steps"].items()}
    assert changes["Settings"] == [{"task": "Settings", "diff": ""}], changes
    assert changes["Ana"] and changes["Last"] and not changes["Port"], changes
    assert SECRET not in str(application.call("GET", f"/runs/{run['id']}")), "the secret is in the summary"

    # Again, with nothing to do: nothing changes except the command that says it changes something.
    _, hosts = play()
    states = {t: hosts[GOOD[2]]["steps"][s]["status"] for s, t in run["titles"].items()}
    assert states.pop("Restart") == "skipped" and states.pop("Last") == "changed" and "changed" not in states.values(), states
