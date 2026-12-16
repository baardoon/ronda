"""Going back, policies and reboots on the hosts of the lab.

The platform is a fake one, but its snapshots are real copies of what an update
changes, so what comes back is really the previous version.
"""
import json
import os
import subprocess
import sys
import threading
from pathlib import Path

import pytest
from conftest import docker
from fake_pve import TOKEN, Backend, FakePVE
from test_lab import APK, GOOD, INVENTORY, RPM, changed_inventory, cli, events, installed, results, served, steps  # noqa: F401

PLATFORMS = [{"id": "absent", "name": "Absent", "package": "not-there"}, {"id": "lab", "name": "Lab product", "package": "lab-app"}]
GUESTS = {101: "debian-root", 102: "ubuntu-broken"}


class Copies(Backend):
    """Copies inside the host. After going back, SSH takes a while to answer."""

    def snapshot(self, vmid, name):
        docker(GUESTS[vmid], f"mkdir -p /snap/{name} && cp -a --parents /usr/lib/lab /etc/lab-app.conf /var/lib/dpkg /snap/{name}")

    def rollback(self, vmid, name):
        docker(GUESTS[vmid], f"cp -a /snap/{name}/. / && systemctl restart lab-app")
        docker(GUESTS[vmid], "systemctl stop ssh.socket ssh.service 2>/dev/null; pkill sshd; true")

    def start(self, vmid):
        unit = "ssh.service" if GUESTS[vmid] == "debian-root" else "ssh.socket"
        threading.Timer(8, docker, (GUESTS[vmid], f"systemctl start {unit}")).start()


def test_going_back_from_the_web(fresh, application, tmp_path):
    fresh(*GUESTS.values())
    app, call = application, application.call
    pve = FakePVE({v: {"name": n} for v, n in GUESTS.items()}, tmp_path, Copies())
    try:
        integration = call("POST", "/integrations", kind="proxmox", name="lab", secret=TOKEN.rpartition("=")[2],
                           config={"url": pve.url, "token_id": "updates@pve!lab", "fingerprint": pve.fingerprint})["id"]
        careful = call("POST", "/policies", name="Careful", snapshot="always", auto_rollback=True)["id"]
        key = call("POST", "/keys", name="lab")
        good, broken = (app.lab_host(name, key, integration_id=integration, snapshot_ref=str(v), policy_id=careful)
                        for v, name in GUESTS.items())
        assert call("POST", f"/hosts/{good}/test")["ok"] is True

        # The one that fails goes back on its own; the other stays updated.
        run = app.run("update", good, broken)
        assert {h["name"]: h["status"] for h in run["hosts"]} == {"debian-root": "changed", "ubuntu-broken": "reverted"}, run
        assert (installed("debian-root"), installed("ubuntu-broken")) == ("2.0 2.0", "1.0 1.0")
        assert served("ubuntu-broken") == ("1.0", "1.0")

        # And the other, when a person asks for it.
        host = next(h for h in call("GET", "/hosts") if h["name"] == "debian-root")
        run = app.follow(call("POST", f"/snapshots/{host['snapshots'][0]['id']}/rollback", name="debian-root")["id"])
        assert run["status"] == "ok", run
        assert installed("debian-root") == "1.0 1.0" and served("debian-root") == ("1.0", "1.0")
        host = next(h for h in call("GET", "/hosts") if h["name"] == "debian-root")
        assert len(host["packages"]) == 2 and host["updated"] is None
    finally:
        pve.close()


@pytest.mark.parametrize("host", [GOOD[1], *RPM])
def test_only_security_and_excluded_packages(cli, fresh, tmp_path, host):  # noqa: F811
    fresh(host)
    cli("run", "-l", host, *changed_inventory(tmp_path, update_security_only=True))
    assert installed(host) == "1.0 2.0" and served(host) == ("1.0", "2.0")
    cli("run", "-l", host, *changed_inventory(tmp_path, update_exclude=["lab-*"]))
    assert installed(host) == "1.0 2.0" and ("upgrade", "skipped") in steps(cli.data, host)
    cli("run", "-l", host, *changed_inventory(tmp_path, update_exclude=["lab-lib"]))
    assert installed(host) == "2.0 2.0"


def test_a_unit_that_starts_to_fail_is_noticed(cli, fresh):  # noqa: F811
    fresh(GOOD[0])
    unit = "[Service]\\nType=oneshot\\nExecStart=/bin/false\\n"
    docker(GOOD[0], f"printf '{unit}' | tee /etc/systemd/system/old.service > /etc/systemd/system/new.service; "
                    "systemctl daemon-reload; systemctl start old.service || true; "
                    "echo 'DPkg::Post-Invoke {\"systemctl start new.service || true\";};' > /etc/apt/apt.conf.d/99test")
    out = cli("run", "-l", GOOD[0], code=1)
    assert "new.service has started to fail" in out and "old.service" not in out


def test_reboot_when_needed(cli, fresh, tmp_path):  # noqa: F811
    name = f"update-lab-{GOOD[0]}-1"

    def inspect(template):
        return subprocess.run(["docker", "inspect", "-f", template, name], capture_output=True, text=True).stdout.strip()
    fresh(GOOD[0])
    docker(GOOD[0], "touch /run/reboot-required")
    # Docker changes the published port when a container restarts: use its own address.
    address = inspect("{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}")
    (tmp_path / "known_hosts").write_text(f"{address} {docker(GOOD[0], 'cat /etc/ssh/ssh_host_ed25519_key.pub')}\n")
    changed = changed_inventory(tmp_path, update_reboot="needed")
    data = json.loads(Path(changed[1]).read_text())
    data["all"]["hosts"][GOOD[0]].update(
        ansible_host=address, ansible_port=22, ansible_ssh_common_args=f"-F none -o UserKnownHostsFile={tmp_path}/known_hosts")
    Path(changed[1]).write_text(json.dumps(data))
    before = inspect("{{.State.StartedAt}}")
    out = cli("run", "-l", GOOD[0], *changed)
    assert inspect("{{.State.StartedAt}}") != before, "it did not reboot"
    assert served(GOOD[0]) == ("2.0", "2.0") and "must be rebooted" not in out
    # Asked for by a person, without updating anything.
    before = inspect("{{.State.StartedAt}}")
    done = subprocess.run([str(Path(sys.executable).with_name("ansible-playbook")), *changed, "-l", GOOD[0], "playbooks/reboot.yml"],
                          cwd=Path(__file__).parents[2], capture_output=True, text=True, env={**os.environ, "LC_ALL": "C.UTF-8"})
    assert done.returncode == 0, done.stdout + done.stderr
    assert inspect("{{.State.StartedAt}}") != before and docker(GOOD[0], "systemctl is-active ssh") == "active"


def test_backup_command(cli, fresh, tmp_path):  # noqa: F811
    fresh(GOOD[1])
    out = cli("run", "-l", GOOD[1], *changed_inventory(tmp_path, update_backup="echo no space >&2; exit 3"), code=1)
    assert "no space" in out and installed(GOOD[1]) == "1.0 1.0"
    cli("run", "-l", GOOD[1], *changed_inventory(tmp_path, update_backup="dpkg-query -W lab-app | tee /root/copy"))
    assert "1.0" in docker(GOOD[1], "cat /root/copy") and installed(GOOD[1]) == "2.0 2.0"


@pytest.mark.parametrize("host", [GOOD[1], *RPM, APK])
def test_services_left_alone_and_cleaning(cli, fresh, tmp_path, host):  # noqa: F811
    fresh(host)
    out = cli("run", "-l", host, *changed_inventory(tmp_path, update_restart=False, update_clean=True, update_removals="stop",
                                                         update_platforms=PLATFORMS))
    assert installed(host) == "2.0 2.0" and served(host) != ("2.0", "2.0"), "it was restarted"
    system = next(e["data"]["system"] for e in events(cli.data) if e["type"] == "step_finished" and e["step"] == "check_before" and e["data"])
    assert host not in GOOD or system == {"id": "lab", "name": "Lab product 1.0"}, system
    assert "lab-app" in out and ("restart", "ok") in steps(cli.data, host)
    output = "".join(p.read_text() for p in cli.data.rglob("*upgrade*") if p.is_file())
    assert "Remove what nobody needs" in output and "...ignoring" not in output
    fresh(host)
    cli("run", "-l", host, *changed_inventory(tmp_path, update_restart_exclude_more=["lab-*"]))
    assert installed(host) == "2.0 2.0" and served(host) != ("2.0", "2.0")


def test_a_host_that_is_off(cli, fresh, tmp_path):  # noqa: F811
    off = changed_inventory(tmp_path, GOOD[0], ansible_port=9, update_often_off=True)
    cli("run", "-l", GOOD[0], *off)
    assert results(cli.data) == {GOOD[0]: "offline"}
    cli("run", "-l", GOOD[0], *changed_inventory(tmp_path, GOOD[0], ansible_port=9), code=1)
    assert results(cli.data) == {GOOD[0]: "failed"}
