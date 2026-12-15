"""Real updates over SSH against the hosts of tests/lab. Needs Docker."""
import json
import os
import pty
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest
from conftest import docker

ROOT = Path(__file__).resolve().parents[2]
STATE = ROOT / "tests/lab/.state"
INVENTORY = STATE / "inventory.yml"
GOOD = ["debian-root", "debian-sudo", "ubuntu-sudo"]
RPM = ["fedora-root", "rocky-sudo"]   # DNF 5 and 4
APK = "alpine-root"                    # without systemd
BROKEN = "ubuntu-broken"
CLI = [sys.executable, "-m", "app.cli"]


@pytest.fixture
def cli(tmp_path):
    def run(command, *args, code=0):
        extra = ["-i", str(INVENTORY), "--plain"] if command == "run" else []
        done = subprocess.run([*CLI, command, "-d", str(tmp_path), *extra, *args],
                              capture_output=True, text=True, timeout=300)
        assert done.returncode == code, done.stdout + done.stderr
        return done.stdout
    run.data = tmp_path
    return run


def installed(host):
    if host == APK:
        return docker(host, "apk list -I lab-app lab-lib | sort | sed 's/lab-[a-z]*-\\([0-9.]*\\)-.*/\\1/' | xargs")
    query = "rpm -q --qf '%{VERSION} '" if host in RPM else "dpkg-query -W -f '${Version} '"
    return docker(host, f"{query} lab-app lab-lib")


def served(host):
    """Versions loaded by the running service."""
    reply = json.loads(docker(host, "python3 -c \"import http.client as h; c = h.HTTPConnection('127.0.0.1', 8080); "
                                "c.request('GET', '/'); print(c.getresponse().read().decode())\""))
    return reply["app"], reply["lib"]


def events(data):
    path = sorted((data / "runs").iterdir())[-1] / "events.jsonl"
    return [json.loads(line) for line in path.read_text().splitlines()]


def results(data):
    return {e["host"]: e["status"] for e in events(data) if e["type"] == "host_finished"}


def steps(data, host, since=0):
    return [(e["step"], e["status"]) for e in events(data)[since:]
            if e["type"] == "step_finished" and e["host"] == host]


def changed_inventory(tmp_path, host=None, **values):
    data = json.loads(INVENTORY.read_text())
    (data["all"]["hosts"][host] if host else data["all"]["vars"]).update(values)
    path = tmp_path / "changed.yml"
    path.write_text(json.dumps(data))
    return ["-i", str(path)]


@pytest.mark.parametrize("snapshots", ["none", "simulated"])
def test_three_update_and_the_broken_one_does_not_matter(cli, fresh, snapshots):
    fresh()
    assert {installed(h) for h in [*GOOD, *RPM, APK, BROKEN]} == {"1.0 1.0"}
    out = cli("run", "--snapshot-provider", snapshots, code=1)

    assert results(cli.data) == {**dict.fromkeys([*GOOD, *RPM, APK], "changed"), BROKEN: "failed"}
    for host in [*GOOD, *RPM, APK]:
        assert installed(host) == "2.0 2.0"
        assert served(host) == ("2.0", "2.0"), "the service was not restarted"
        assert "edited by the administrator" in docker(host, "cat /etc/lab-app.conf")
    taken = "changed" if snapshots == "simulated" else "skipped"
    assert steps(cli.data, BROKEN) == [
        ("check_before", "ok"), ("search", "ok"), ("snapshot", taken), ("upgrade", "changed"),
        ("restart", "changed"), ("check_after", "failed")]
    assert "answered 503" in out
    for found in (e for e in events(cli.data) if e["type"] == "step_finished" and e["step"] == "search"):
        assert {p["name"]: (p["current"][:3], p["candidate"][:3], p["security"]) for p in found["data"]["packages"]} == {
            "lab-app": ("1.0", "2.0", False), "lab-lib": ("1.0", "2.0", found["host"] != APK)}, found["host"]

    password = (STATE / "sudo-password").read_text()
    written = [p for p in cli.data.rglob("*") if p.is_file()]
    assert len(written) > 10 and not any(password in p.read_text() for p in written)

    # Fix the cause and retry: only the check is repeated, with the same snapshot.
    docker(BROKEN, "rm /etc/lab-app.reject-v2")
    before = len(events(cli.data))
    run_id = events(cli.data)[0]["run"]
    cli("retry", run_id, "--plain")
    assert steps(cli.data, BROKEN, before) == [("check_after", "ok")]
    if snapshots == "simulated":
        assert len(list((cli.data / "simulated-snapshots").iterdir())) == 7
        cli("rollback", run_id, BROKEN, "--yes")
        assert results(cli.data)[BROKEN] == "reverted"

    # Nothing is left to update, so nothing is touched and no snapshot is taken.
    cli("run", "-l", GOOD[0], "--snapshot-provider", snapshots)
    assert steps(cli.data, GOOD[0]) == [
        ("check_before", "ok"), ("search", "ok"), ("snapshot", "skipped"), ("upgrade", "skipped"),
        ("restart", "skipped"), ("check_after", "ok")]


def test_a_host_that_was_already_broken_is_not_touched(cli, fresh):
    fresh(GOOD[0])
    docker(GOOD[0], "systemctl stop lab-app")
    out = cli("run", "-l", GOOD[0], code=1)
    assert "service lab-app is inactive" in out
    assert steps(cli.data, GOOD[0]) == [("check_before", "failed")] and installed(GOOD[0]) == "1.0 1.0"


def test_waits_for_another_package_manager_and_gives_up(cli, fresh, tmp_path):
    fresh(GOOD[0])
    subprocess.run(["docker", "exec", "-d", f"update-lab-{GOOD[0]}-1", "python3", "-c",
                    "import fcntl, time; f = open('/var/lib/dpkg/lock-frontend', 'w'); "
                    "fcntl.lockf(f, fcntl.LOCK_EX); time.sleep(60)"], check=True)
    out = cli("run", "-l", GOOD[0], *changed_inventory(tmp_path, update_lock_timeout=2), code=1)
    assert "Another package manager is running" in out


def test_unknown_host_key_is_rejected_without_asking(cli, tmp_path):
    (tmp_path / "known_hosts").write_text("")
    options = json.loads(INVENTORY.read_text())["all"]["vars"]["ansible_ssh_common_args"]
    options = options.replace(str(STATE / "known_hosts"), str(tmp_path / "known_hosts"))
    begin = time.monotonic()
    out = cli("run", "-l", GOOD[0], *changed_inventory(tmp_path, ansible_ssh_common_args=options), code=1)
    assert "Host key verification failed" in out and time.monotonic() - begin < 30
    assert (tmp_path / "known_hosts").read_text() == ""


def test_wrong_sudo_password(cli, tmp_path):
    out = cli("run", "-l", "ubuntu-sudo",
              *changed_inventory(tmp_path, "ubuntu-sudo", ansible_become_password="not-the-password"), code=1)
    assert "check_before" == steps(cli.data, "ubuntu-sudo")[0][0] and "not-the-password" not in out


def in_terminal(*args):
    """Start the command in its own terminal, as a person would."""
    pid, terminal = pty.fork()
    if pid == 0:
        os.environ.update(TERM="xterm", COLUMNS="120", LINES="40")
        os.execv(CLI[0], [*CLI, *args])
    return pid, terminal


def read_until_closed(terminal):
    out = b""
    while True:
        try:
            chunk = os.read(terminal, 65536)
        except OSError:
            return out.decode()
        if not chunk:
            return out.decode()
        out += chunk


def wait_for(data, kind, step=None):
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        if list(data.glob("runs/*/events.jsonl")) and \
                any(e["type"] == kind and e.get("step") == step for e in events(data)):
            return
        time.sleep(0.05)
    raise AssertionError(f"{kind} never happened")


def test_ctrl_c_finishes_the_host_in_progress(cli, fresh):
    fresh(*GOOD)
    pid, terminal = in_terminal("run", "-d", str(cli.data), "-i", str(INVENTORY), "-p", "1",
                                "-l", ",".join(GOOD))
    wait_for(cli.data, "step_started", "upgrade")
    os.write(terminal, b"\x03\x03")  # an impatient person
    out = read_until_closed(terminal)
    assert os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1]) == 3, out
    assert results(cli.data) == {GOOD[0]: "changed", GOOD[1]: "not_started", GOOD[2]: "not_started"}
    assert [installed(h) for h in GOOD] == ["2.0 2.0", "1.0 1.0", "1.0 1.0"]
    assert "Stopping: finishing the hosts in progress" in out and "\033[" in out


def test_closing_the_terminal_finishes_the_host_in_progress(cli, fresh):
    fresh(*GOOD[:2])
    pid, terminal = in_terminal("run", "-d", str(cli.data), "-i", str(INVENTORY), "-p", "1",
                                "-l", ",".join(GOOD[:2]))
    wait_for(cli.data, "step_started", "upgrade")
    os.close(terminal)
    os.waitpid(pid, 0)
    assert results(cli.data) == {GOOD[0]: "changed", GOOD[1]: "not_started"}
    assert events(cli.data)[-1]["status"] == "stopped"


def test_killed_in_the_middle_of_an_upgrade(cli, fresh):
    fresh(GOOD[0])
    process = subprocess.Popen([*CLI, "run", "-d", str(cli.data), "-i", str(INVENTORY), "-l", GOOD[0]],
                               stdout=subprocess.DEVNULL)
    wait_for(cli.data, "step_started", "upgrade")
    time.sleep(1.5)
    process.send_signal(signal.SIGKILL)
    process.wait()
    assert "Interrupted" in cli("show")
    cli("retry", events(cli.data)[0]["run"], "--plain")
    assert results(cli.data)[GOOD[0]] in ("ok", "changed")
    assert installed(GOOD[0]) == "2.0 2.0" and served(GOOD[0]) == ("2.0", "2.0")
    assert docker(GOOD[0], "dpkg --audit") == ""


def test_playbooks_without_the_application(fresh):
    fresh(GOOD[1], BROKEN)
    done = subprocess.run([Path(sys.executable).parent / "ansible-playbook", "-i", INVENTORY,
                           "-l", f"{GOOD[1]},{BROKEN}", ROOT / "playbooks/update.yml"],
                          capture_output=True, text=True, env={**os.environ, "LC_ALL": "C.UTF-8"})
    assert done.returncode == 2 and "answered 503" in done.stdout + done.stderr
    assert installed(GOOD[1]) == "2.0 2.0" and served(GOOD[1]) == ("2.0", "2.0")
