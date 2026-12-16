"""Configuration, inventory, storage, terminal and the Ansible modules."""
import json

import pytest
from helpers import FakeSteps

import packages as package_manager
import stale_services
from app import view
from app.config import load_settings
from app.errors import UserError
from app.inventory import Host, load_inventory, parse_inventory
from app.snapshots import Simulated, get_provider
from app.store import HIDDEN, Redactor, open_run


def test_settings_file_and_command_line(tmp_path):
    path = tmp_path / "config.yml"
    path.write_text("inventory: hosts.yml\nparallel: 5\n")
    settings = load_settings(path, parallel=7)
    assert settings.inventory == str(tmp_path / "hosts.yml")
    assert settings.parallel == 7 and settings.snapshot_provider == "none"


@pytest.mark.parametrize("text", ["paralel: 2", "parallel: many", "parallel: 0", "- a", "a: [", "parallel: true"])
def test_wrong_settings(tmp_path, text):
    path = tmp_path / "config.yml"
    path.write_text(text)
    with pytest.raises(UserError):
        load_settings(path)


def inventory(**hosts):
    return parse_inventory(list(hosts), hosts)


def test_inventory():
    web, dns, me = inventory(
        web={"ansible_host": "192.0.2.1", "ansible_become_password": "hunter22", "port": 1},
        dns={"update_critical": "yes"},
        me={"update_self": True})
    assert (web.critical, dns.critical, me.is_self) == (False, True, True)
    assert web.address == "192.0.2.1:22" and web.secrets == {"hunter22"}
    assert "hunter22" not in repr(web)


def test_local_connections_are_the_machine_itself():
    assert inventory(localhost={})[0].is_self
    assert inventory(x={"ansible_connection": "local"})[0].is_self


@pytest.mark.parametrize("name", ["web:db", "a,b", "!a", "web*", "../a", "-v"])
def test_names_that_ansible_would_read_as_patterns(name):
    with pytest.raises(UserError):
        inventory(**{name: {}})


def test_real_inventory_files(tmp_path):
    path = tmp_path / "hosts.ini"
    path.write_text("[web]\nweb1 ansible_host=192.0.2.1\nweb2\n[dns]\ndns1 update_critical=true\n")
    assert [(h.name, h.critical) for h in load_inventory(str(path))] == \
        [("web1", False), ("web2", False), ("dns1", True)]
    assert [h.name for h in load_inventory(str(path), "web")] == ["web1", "web2"]
    for wrong in (tmp_path / "missing", None):
        with pytest.raises(UserError):
            load_inventory(wrong)
    with pytest.raises(UserError):
        load_inventory(str(path), "nobody")


def test_secrets_are_hidden_everywhere():
    redact = Redactor({'pa"ss', "pa"})
    assert redact({"a": ['x pa"ss y'], "n": 1}) == {"a": [f"x {HIDDEN} y"], "n": 1}
    assert redact(json.dumps({"a": 'pa"ss'})) == json.dumps({"a": HIDDEN})


def test_secrets_do_not_reach_the_events(start):
    steps = FakeSteps()
    original = steps.__call__
    hosts = [Host("a", address="a", secrets={"hunter22"})]

    def leaky(*args):
        result = original(*args)
        result.message = "sudo said hunter22"
        return result
    leaky_steps = type("Leaky", (), {"__call__": staticmethod(leaky)})()
    engine = start(hosts, leaky_steps)
    assert "sudo said" in engine.run.path.read_text()
    assert "hunter22" not in engine.run.path.read_text()


def test_interrupted_run(start, tmp_path):
    """The file ends in the middle of a line, as after a power cut."""
    engine = start(["a", "b"], FakeSteps(), parallel=1)
    lines = engine.run.path.read_text().splitlines(keepends=True)
    cut = next(i for i, x in enumerate(lines) if '"step_started"' in x and '"upgrade"' in x)
    engine.run.path.write_text("".join(lines[:cut + 1]) + '{"seq": 99, "ty')
    run = open_run(tmp_path)
    assert run.state.status == "interrupted"
    assert run.state.hosts["a"].status == run.state.hosts["a"].steps["upgrade"].status == "interrupted"
    assert run.state.hosts["b"].status == "not_started"

    from app.engine import Engine
    from helpers import make_hosts
    steps = FakeSteps()
    start(None, steps, engine=Engine.retry(engine.settings, make_hosts("a", "b"), run, run_step=steps))
    assert steps.calls == [("a", "upgrade"), ("a", "restart"), ("a", "check_after")]
    saved = open_run(tmp_path).state
    assert saved == run.state and saved.hosts["b"].status == "not_started"


def test_simulated_snapshots(tmp_path):
    provider = Simulated(tmp_path)
    snapshot = provider.create("a", "s1")
    provider.rollback("a", snapshot)
    with pytest.raises(FileExistsError):
        provider.create("a", "s1")
    provider.delete("a", snapshot)
    with pytest.raises(FileNotFoundError):
        provider.rollback("a", snapshot)
    assert get_provider(load_settings()) is None
    with pytest.raises(UserError):
        get_provider(load_settings(snapshot_provider="magic"))


def test_matrix(start):
    engine = start(["web", "crit"], FakeSteps(fail=[("web", "upgrade")]))
    lines = view.matrix(engine.run.state, 0)
    assert "✗" in lines[1] and lines[2].startswith("Critical") and lines[3].startswith("crit")
    assert view.summary(engine.run.state)[-1] == "Finished with failures: 1 failed, 1 changed."


def test_apt_simulation():
    text = """Reading package lists...
Remv old-lib [1.0]
Inst openssl [3.5.4-1] (3.5.4-2 Debian-Security:13/stable-security [amd64])
Inst curl [8.1] (8.2 Debian:13.2/stable, Debian-Security:13/stable-security [amd64]) []
Inst tzdata [2025b] (2025c Ubuntu:26.04/resolute-updates [all])
Inst new-kernel (6.12 Ubuntu:26.04/resolute-security [amd64])
Conf openssl (3.5.4-2 Debian-Security:13/stable-security [amd64])
"""
    packages, removals = package_manager.Apt.parse(text)
    assert removals == ["old-lib"]
    assert [(p["name"], p["current"], p["candidate"], p["security"]) for p in packages] == [
        ("openssl", "3.5.4-1", "3.5.4-2", True), ("curl", "8.1", "8.2", True),
        ("tzdata", "2025b", "2025c", False), ("new-kernel", "", "6.12", True)]


@pytest.mark.parametrize("cgroup, unit", [
    ("0::/system.slice/nginx.service", "nginx"),
    ("0::/system.slice/system-postgresql.slice/postgresql@17-main.service", "postgresql@17-main"),
    ("12:pids:/x\n1:name=systemd:/system.slice/cron.service\n", "cron"),
    ("0::/system.slice/docker-0123.scope", None),
    ("0::/user.slice/user-1000.slice/user@1000.service/app.slice/x.service", None),
    ("0::/init.scope", None),
])
def test_unit_of_a_process(cgroup, unit):
    assert stale_services.unit_of(cgroup) == unit


def test_replaced_files():
    line = "7f0-7f1 {} 00001000 fd:01 1234    {}"
    assert stale_services.DELETED.search(line.format("r-xp", "/usr/lib/libssl.so.3 (deleted)"))
    for mode, path in [("r--p", "/usr/share/x (deleted)"), ("r-xp", "/usr/lib/libssl.so.3"),
                       ("r-xp", "/memfd:jit (deleted)"), ("rwxp", "/tmp/x (deleted)")]:
        assert not stale_services.DELETED.search(line.format(mode, path))


def test_the_reason_inside_a_failed_module():
    from app.runner import _reason
    inner = {"msg": "The module interpreter '/usr/bin/python3' was not found.", "module_stderr": "not found"}
    assert _reason({"msg": "The following modules failed to execute: ansible.legacy.setup.",
                    "failed_modules": {"ansible.legacy.setup": inner}}, "runner_on_failed") == inner["msg"]


def test_parse_the_plan_of_apk():
    text = """(1/3) Upgrading musl (1.2.5-r0 -> 1.2.5-r1)
(2/3) Installing new-lib (2.0-r0)
(3/3) Purging old-lib (1.0-r3)
OK: 12 MiB in 20 packages"""
    packages, removals = package_manager.Apk.parse(text)
    assert packages == [{"name": "musl", "current": "1.2.5-r0", "candidate": "1.2.5-r1", "security": False},
                        {"name": "new-lib", "current": "", "candidate": "2.0-r0", "security": False}]
    assert removals == ["old-lib"]


def test_the_table_fits_in_a_normal_terminal(monkeypatch):
    from app.state import ALL_STEPS, STEPS
    monkeypatch.setattr(view.shutil, "get_terminal_size", lambda: view.shutil.os.terminal_size((100, 30)))
    out = type("Terminal", (), {"isatty": lambda self: True})()
    assert isinstance(view.choose_view(["web1"], STEPS, out=out), view.LiveView)
    assert isinstance(view.choose_view(["web1"], ALL_STEPS, out=out), view.PlainView)


def test_what_dnf_removes():
    five = """Package            Arch   Version  Repository  Size
Upgrading:
 lab-app           noarch 2.0-1    lab         1.0 KiB
   replacing lab-app noarch 1.0-1  lab         1.0 KiB
Installing:
 kernel-core       x86_64 7.2-1    updates     90 MiB
 new-tool          noarch 2.0-1    updates     1 KiB
   replacing old-tool noarch 1.0-1 updates     1 KiB
Removing:
 kernel-core       x86_64 6.9-1    updates     90 MiB
 unused            noarch 1.0-1    updates     1 KiB

Transaction Summary:
 Upgrading:         1 package
"""
    assert package_manager.Dnf.removals(five) == ["old-tool", "unused"]
    four = """Upgrading:
 lab-app      noarch   2.0-1   lab   10 k
Installing:
 new-tool     noarch   2.0-1   lab   10 k
     replacing  old-tool.noarch 1.0-1

Transaction Summary
"""
    assert package_manager.Dnf.removals(four) == ["old-tool"]


@pytest.mark.parametrize("container", [True, False])
def test_a_new_kernel_means_nothing_in_a_container(monkeypatch, container):
    monkeypatch.setattr(stale_services, "in_container", lambda: container)
    monkeypatch.setattr(stale_services.glob, "glob", lambda pattern: [__file__])
    monkeypatch.setattr(stale_services.os, "stat", lambda path: type("Stat", (), {"st_ctime": 1e12}))
    assert stale_services.new_kernel() is not container
