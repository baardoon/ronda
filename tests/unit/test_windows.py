"""Windows hosts: what is handed to Ansible, and what is understood from Windows Update."""
import importlib.util
import json
import re
from pathlib import Path

import pytest
import yaml
from test_web import add, client, host, web  # noqa: F401

from app import fleet
from app.fleet import Workspace
from app.manager import ROWS

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("windows_updates", ROOT / "playbooks/roles/update/filter_plugins/windows_updates.py")
plugin = importlib.util.module_from_spec(spec)
spec.loader.exec_module(plugin)

CUMULATIVE = {"title": "2026-12 Cumulative Update for Microsoft server operating system (KB5072033)", "kb": ["5072033"],
              "categories": ["Security Updates", "Windows Server 2025"]}
TOOL = {"title": "Windows Malicious Software Removal Tool x64 - v5.137 (KB890830)", "kb": ["890830"], "categories": ["Update Rollups"]}


def test_updates_become_packages():
    assert plugin.update_packages({"b": TOOL, "a": CUMULATIVE}) == [
        {"name": "2026-12 Cumulative Update for Microsoft server operating system", "current": "", "candidate": "KB5072033", "security": True},
        {"name": "Windows Malicious Software Removal Tool x64 - v5.137", "current": "", "candidate": "KB890830", "security": False}]
    assert plugin.update_packages({"a": {"title": "A driver", "kb": [], "categories": None}})[0]["candidate"] == ""


@pytest.mark.parametrize("text, matches", [
    ("KB890830", ["KB890830", "kb890830"]), ("*removal tool*", [TOOL["title"]]), ("KB5*", ["KB5072033"]), ("a.c", ["a.c"])])
def test_exclusions(text, matches):
    pattern, = plugin.update_patterns([text])
    assert all(re.search(pattern, m) for m in matches)
    assert not any(re.search(pattern, m) for m in ("KB8908301", "Something else", "abc", "xKB890830"))
    assert "\\Z" not in pattern and "\\z" not in pattern and "(?>" not in pattern      # .NET would not read them the same


def test_the_inventory_of_both(client):  # noqa: F811
    add(client, "lin1")
    add(client, "win1", system="windows", user="Administrator", sudo_password="")
    state = client.app.state
    rows = client.portal.call(state.db.all, ROWS + " ORDER BY name")
    workspace = Workspace(rows, state.vault)
    try:
        yaml.SafeLoader.add_constructor("!unsafe", lambda loader, node: node.value)
        hosts = yaml.safe_load(workspace.inventory.read_text())["all"]["hosts"]
    finally:
        workspace.close()
    assert hosts["win1"]["ansible_shell_type"] == "powershell" and hosts["win1"]["ansible_become"] is False
    assert "ControlMaster=no" in hosts["win1"]["ansible_ssh_args"] and "ansible_python_interpreter" not in hosts["win1"]
    assert not {"ansible_shell_type", "ansible_become", "ansible_ssh_args"} & set(hosts["lin1"])
    # The identity of the server is verified the same.
    assert "HostKeyAlias" in hosts["win1"]["ansible_ssh_common_args"]


@pytest.mark.parametrize("user, linux, windows", [
    ("Administrator", True, True), ("CORP\\ops", False, True), ("ops@corp.example.com", False, True), ("Ana Ruiz", False, True),
    ("-oProxyCommand=x", False, False), ("a\nb", False, False), ("a;b", False, False), ("", False, False)])
def test_users(client, user, linux, windows):  # noqa: F811
    for system, good in (("linux", linux), ("windows", windows)):
        reply = client.post("/api/hosts", json=host(client, system, system=system, user=user, sudo_password=""))
        assert reply.status_code == (201 if good else 422), (system, user)


def test_no_containers_on_windows(client):  # noqa: F811
    check = {"type": "container", "name": "web"}
    assert fleet.valid_check(check)
    reply = client.post("/api/hosts", json=host(client, system="windows", user="ops", sudo_password="", checks=[check]))
    assert reply.json()["field"] == "checks"


def test_the_same_steps_exist_for_both():
    tasks = ROOT / "playbooks/roles/update/tasks"
    assert {p.name.removeprefix("windows_") for p in tasks.glob("windows_*.yml")} == {p.name for p in tasks.glob("[!w]*.yml")}
    version = yaml.safe_load((ROOT / "playbooks/requirements.yml").read_text())["collections"][0]["version"]
    assert re.fullmatch(r"\d+\.\d+\.\d+", version) and json.dumps(version)
