"""Playbooks made by choosing steps."""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml
from test_playbooks import event, stats
from test_web import add, finish, sign_up, web  # noqa: F401

from app import recipes
from app.errors import UserError
from app.store import HIDDEN

COMMAND = {"kind": "command", "title": "Say", "command": "echo $TOKEN"}
KEY = "ssh-ed25519 " + "A" * 60 + " ana@example.com"
STEPS = [
    {"kind": "packages", "title": "Web server", "state": "present", "names": ["nginx", "curl"], "only": "Debian"},
    {"kind": "file", "title": "Page", "action": "write", "path": "/srv/a.txt", "content": "{{ x }} and {% y %}\n", "mode": "640"},
    {"kind": "file", "title": "Token", "action": "write", "path": "/srv/b.txt", "content": "token={{ TOKEN }}\n"},
    {"kind": "file", "title": "Line", "action": "line", "path": "/etc/ssh/sshd_config", "line": "Port 22", "starts": "Port"},
    {"kind": "service", "title": "Again", "name": "nginx", "state": "restarted", "enabled": True, "after_change": True},
    {"kind": "user", "title": "Ana", "name": "ana", "state": "present", "sudo": True, "keys": [KEY]},
    {"kind": "user", "title": "Not Ana", "name": "ana", "state": "absent", "go_on": True},
    {"kind": "cron", "title": "Nightly", "name": "clean", "state": "present", "when": "0 4 * * 1-5", "command": "date '+{{%F}}'"},
    {"kind": "reboot", "title": "Reboot"}, {"kind": "reboot", "title": "Always", "always": True},
    {"kind": "check", "title": "Service", "what": "service", "service": "nginx"},
    {"kind": "check", "title": "Port", "what": "port", "port": 80},
    {"kind": "check", "title": "Page", "what": "url", "url": "http://127.0.0.1/"},
    {"kind": "command", "title": "Names", "command": "docker ps --format '{{.Names}}'\necho ${TOKEN}", "codes": [0, 3],
     "bad_text": "no {{", "user": "ana", "folder": "/srv"}]


def write(*steps, secrets=("TOKEN",)):
    return recipes.write(recipes.Recipe(name="Mine", steps=list(steps)), secrets)


def ansible(folder, *args, **env):
    (folder / "ansible.cfg").touch()
    return subprocess.run([str(Path(sys.executable).with_name("ansible-playbook")), "-i", "localhost,", "-c", "local", *args], text=True,
                          capture_output=True, cwd=folder, env={**os.environ, "LC_ALL": "C.UTF-8", "ANSIBLE_CONFIG": str(folder / "ansible.cfg"), **env})


def test_every_step_is_valid_for_ansible(tmp_path):
    (tmp_path / "all.yml").write_text(write(*STEPS))
    done = ansible(tmp_path, "--syntax-check", "all.yml")
    assert done.returncode == 0, done.stderr


def test_what_is_written_is_what_arrives(tmp_path):
    """With Ansible, in a folder of this computer and without becoming anyone: nothing is taken as a template, except the secrets."""
    target = tmp_path / "out"
    target.mkdir()
    text = write({"kind": "file", "title": "Plain", "action": "write", "path": f"{target}/a", "content": "{{ x }} {% y %}\n\tz\n"},
                 {"kind": "file", "title": "Filled", "action": "write", "path": f"{target}/b", "content": "t={{ TOKEN }}\n", "mode": "600"},
                 {"kind": "command", "title": "Run", "command": "echo '{{.Names}}' $TOKEN > c\necho seen; exit 3", "folder": str(target), "codes": [3]},
                 {"kind": "file", "title": "Line", "action": "line", "path": f"{target}/a", "line": "{{ new }}", "starts": "{{ x"},
                 {"kind": "command", "title": "Next", "command": "touch d", "folder": str(target), "after_change": True},
                 {"kind": "command", "title": "Other", "command": "touch e", "folder": str(target), "only": "RedHat" if shutil.which("apt-get") else "Debian"},
                 {"kind": "command", "title": "Bad", "command": "echo it went wrong", "bad_text": "went wrong", "go_on": True},
                 {"kind": "command", "title": "Last", "command": "touch f", "folder": str(target)}).replace("become: true", "become: false")
    (tmp_path / "p.yml").write_text(text)
    secret = "a {{ strange }} $value 'of' \"mine\""
    done = ansible(tmp_path, "--diff", "p.yml", SECRET_TOKEN=secret)
    assert done.returncode == 0, done.stdout + done.stderr
    assert (target / "a").read_text() == "{{ new }}\n\tz\n"
    assert (target / "b").read_text() == f"t={secret}\n" and (target / "b").stat().st_mode & 0o777 == 0o600
    assert (target / "c").read_text() == f"{{{{.Names}}}} {secret}\n"
    assert {p.name for p in target.iterdir()} == {"a", "b", "c", "d", "f"}
    assert secret not in done.stdout and "seen" in done.stdout
    assert ansible(tmp_path, "p.yml").returncode != 0      # without its secret it does not go on with an empty one
    shutil.rmtree(target)
    target.mkdir()
    ansible(tmp_path, "--check", "p.yml", SECRET_TOKEN=secret)
    assert not list(target.iterdir())


@pytest.mark.parametrize("step", [
    {"kind": "packages", "state": "present", "names": ["-y"]}, {"kind": "packages", "state": "present", "names": ["a b"]},
    {"kind": "packages", "state": "present", "names": []},
    {"kind": "service", "name": "web"}, {"kind": "service", "name": "{{ x }}", "state": "started"},
    {"kind": "file", "action": "write", "path": "etc/a"}, {"kind": "file", "action": "write", "path": "/etc/../a"},
    {"kind": "file", "action": "line", "path": "/etc/a"}, {"kind": "file", "action": "write", "path": "/a", "content": "\x1b[2J"},
    {"kind": "file", "action": "write", "path": "/a/b", "mode": "999"},
    {"kind": "user", "name": "root", "state": "absent"}, {"kind": "user", "name": "a b", "state": "present"},
    {"kind": "user", "name": "ana", "state": "present", "keys": ["-----BEGIN OPENSSH PRIVATE KEY-----"]},
    {"kind": "cron", "name": "x", "state": "present", "when": "every day", "command": "a"},
    {"kind": "cron", "name": "x", "state": "present", "when": "0 4 * *", "command": "a"},
    {"kind": "cron", "name": "x", "state": "present", "when": "", "command": "a"},
    {"kind": "check", "what": "port"}, {"kind": "check", "what": "url", "url": "file:///etc/passwd"},
    {"kind": "command", "command": "  \n"}, {"kind": "command", "command": "a", "title": "{{ x }}"}, {"kind": "other"}])
def test_what_is_not_accepted(step):
    with pytest.raises(ValueError):
        write({"title": "t", **step})


@pytest.mark.parametrize("path", ["/", "/etc", "/home", "/etc/ssh", "/var/lib"])
def test_what_is_not_deleted(path):
    with pytest.raises(UserError, match="would not work"):
        write({"kind": "file", "title": "t", "action": "delete", "path": path})


def test_the_guard_of_the_user_is_not_optional():
    tasks = yaml.safe_load(write(STEPS[6]))[0]["tasks"]
    assert "ansible.builtin.assert" in tasks[0] and "ignore_errors" not in tasks[0] and tasks[1]["ignore_errors"]


def test_a_reboot_is_noticed_in_a_container():
    for step in STEPS[8:10]:
        order = yaml.safe_load(write(step))[0]["tasks"][-1]["ansible.builtin.reboot"]
        assert "/proc/1/stat" in order["boot_time_command"] and "systemctl reboot" in order["reboot_command"]


def test_secrets_next_to_templates():
    with pytest.raises(UserError, match="double braces"):
        write({"kind": "file", "title": "t", "action": "write", "path": "/a", "content": "{{ TOKEN }} {{ other }}"})


def test_names_of_files():
    assert [recipes.file_name(n) for n in ("Limpiar el año", "requirements", "日本", "../x")] == \
        ["limpiar-el-ano.yml", "playbook.yml", "playbook.yml", "x.yml"]


def test_from_the_steps_to_the_hosts(web):  # noqa: F811
    client = web()
    sign_up(client)
    host, windows = add(client), add(client, name="win1", address="192.0.2.77", system="windows")
    seen = {}

    def launch(settings, playbook, check, handle, cancelled, env):
        seen.update(text=open(f"{settings.playbooks_dir}/{playbook}").read(), token=env.get("SECRET_TOKEN"), hosts=open(settings.inventory).read())
        handle(event("runner_on_ok", "web1", play="Say", res={"changed": True, "msg": env.get("SECRET_TOKEN")}))
        handle({**event("runner_on_ok", "web1", play="Say"), "stdout": f"token is {env.get('SECRET_TOKEN')}"})
        handle(stats())
        return "successful", 0
    client.app.state.manager.launch = launch
    body = {"name": "My cleaning", "steps": [COMMAND], "secrets": {"TOKEN": "first-value"}}
    preview = client.post("/api/playbooks/preview", json={**body, "secrets": ["TOKEN"]}).json()
    assert preview["file"] == "my-cleaning.yml" and "lookup('ansible.builtin.env'" in yaml.safe_load(preview["text"])[0]["tasks"][0]["environment"]["TOKEN"]
    number = client.post("/api/playbooks", json=body).json()["id"]
    assert client.post("/api/playbooks", json=body).status_code == 409
    url = f"/api/playbooks/{number}"
    saved = client.get(url).json()
    assert saved["secrets"] == ["TOKEN"] and saved["steps"][0]["command"] == "echo $TOKEN" and "first-value" not in json.dumps(saved)

    def run(*hosts):
        return client.post(f"/api/repositories/{number}/run", json={"playbook": "my-cleaning.yml", "hosts": list(hosts)})

    def approve():
        latest = next(r["latest"] for r in client.get("/api/repositories").json())
        assert client.post(f"/api/repositories/{number}/approve", json={"commit": latest}).status_code == 200
    assert "not in the approved version" in run(host).text
    assert "echo $TOKEN" in client.get(f"/api/repositories/{number}/changes").json()["diff"]
    approve()
    assert run(windows).status_code == 400
    done = finish(client, run(host, windows).json()["id"])
    assert done["status"] == "ok" and len(done["hosts"]) == 1 and seen["token"] == "first-value" and "win1" not in seen["hosts"]
    said = client.get(f"/api/runs/{done['id']}/output", params={"host": "web1", "step": "c1"}).text
    assert "first-value" not in said and HIDDEN in said

    # Another name and other steps: the schedules go on finding it, and the approved one is what runs.
    new = {"name": "Renamed", "steps": [{**COMMAND, "command": "echo new $TOKEN"}], "secrets": {"TOKEN": None}}
    assert client.put(url, json=new).status_code == 200
    finish(client, run(host).json()["id"])
    assert "echo new" not in seen["text"]
    approve()
    assert client.put(url, json={**new, "secrets": {"TOKEN": "second-value"}}).status_code == 200      # the secret is not a version
    finish(client, run(host).json()["id"])
    assert "echo new" in seen["text"] and seen["token"] == "second-value"
    assert client.put(url, json={**new, "secrets": {"OTHER": None}}).status_code == 422
    assert client.put(f"/api/repositories/{number}/files", json={"files": [{"path": "a.yml", "content": "YQ=="}]}).status_code == 409
    wrong = client.put(url, json={**new, "steps": [COMMAND, {"kind": "cron", "title": "x", "name": "x", "state": "present", "when": "bad"}]})
    assert wrong.status_code == 422 and (wrong.json()["step"], wrong.json()["field"]) == (2, "when")
    assert client.put(url, json={**new, "steps": [{"kind": "file", "title": "x", "action": "delete", "path": "/etc"}]}).status_code == 400
    assert client.delete(f"/api/repositories/{number}").status_code == 200 and client.get(url).status_code == 404


def test_which_installation_this_is(web):  # noqa: F811
    client = web()
    assert client.get("/api/session").json()["environment"] == ""
    sign_up(client)
    assert client.put("/api/environment", json={"name": " Pre-production "}).status_code == 200
    assert client.put("/api/environment", json={"name": "x" * 25}).status_code == 422
    client.post("/api/logout")
    assert client.get("/api/session").json()["environment"] == "Pre-production"      # also before signing in
    assert client.get("/api/manifest").json()["name"].endswith("(Pre-production)")
    assert client.put("/api/environment", json={"name": ""}).status_code == 401
