"""A playbook as anyone would have it, from a Git server to four hosts."""
import functools
import http.server
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest
from conftest import LAB, docker
from test_lab import BROKEN, GOOD, RPM

FILES = {
    "ansible.cfg": "[defaults]\nroles_path = shared\nhost_key_checking = False\n",
    "deploy/site.yml": """
- name: Base
  hosts: all
  become: true
  tasks:
    - block:
        - command: /bin/false
      rescue:
        - debug: {msg: "it had a plan for that"}
- hosts: web
  become: true
  roles: [motd]
- name: Last
  hosts: ubuntu-broken
  tasks:
    - command: /bin/false
""",
    "shared/motd/tasks/main.yml": "- copy: {content: \"{{ text }} {{ inventory_hostname }}\\n\", dest: /etc/lab-motd}\n  notify: tell\n",
    "shared/motd/defaults/main.yml": "text: hello from\n",
    "shared/motd/handlers/main.yml": "- name: tell\n  command: touch /etc/lab-told\n",
}


@pytest.fixture
def git_server(tmp_path):
    source = tmp_path / "source"
    for name, text in FILES.items():
        (source / name).parent.mkdir(parents=True, exist_ok=True)
        (source / name).write_text(text)
    git = functools.partial(subprocess.run, check=True, env={**os.environ, "GIT_CONFIG_GLOBAL": "/dev/null"}, cwd=source)
    git(["git", "init", "-q", "-b", "main"])
    git(["git", "add", "-A"])
    git(["git", "-c", "user.name=T", "-c", "user.email=t@example.com", "commit", "-q", "-m", "First version"])
    git(["git", "clone", "-q", "--bare", ".", str(tmp_path / "served/site.git")])
    git(["git", "--git-dir", str(tmp_path / "served/site.git"), "update-server-info"])

    class Quiet(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *args):
            pass
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=tmp_path / "served"))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}/site.git"
    server.shutdown()


def test_a_playbook_of_someone_else(application, fresh, git_server):
    names = [GOOD[1], *RPM, BROKEN]
    fresh(*names)
    key = application.call("POST", "/keys", name="lab")
    ids = {n: application.lab_host(n, key, tags=["web"] if n != BROKEN else []) for n in names}
    number = application.call("POST", "/repositories", name="site", url=git_server)["id"]
    read = application.call("GET", f"/repositories/{number}/changes")
    application.call("POST", f"/repositories/{number}/approve", commit=read["commit"])
    assert application.call("GET", "/repositories")[0]["playbooks"] == ["deploy/site.yml"]

    def play(check):
        run = application.call("POST", f"/repositories/{number}/run", playbook="deploy/site.yml", hosts=list(ids.values()), check=check)
        return application.follow(run["id"])
    play(check=True)
    assert docker(RPM[0], "ls /etc/lab-motd 2>/dev/null || echo none") == "none"
    run = play(check=False)
    hosts = {h["name"]: h for h in run["hosts"]}
    assert list(run["titles"].values()) == ["Base", "motd", "Last"], run["titles"]
    assert {n: h["status"] for n, h in hosts.items()} == {**dict.fromkeys(names, "changed"), BROKEN: "failed"}
    for name in names[:-1]:
        assert docker(name, "cat /etc/lab-motd; ls /etc/lab-told") == f"hello from {name}\n/etc/lab-told"
        assert hosts[name]["steps"]["c2"]["status"] == "changed"
    assert hosts[BROKEN]["steps"]["c2"]["status"] == "skipped" and hosts[BROKEN]["steps"]["c3"]["status"] == "failed"
    assert hosts[BROKEN]["steps"]["c1"]["status"] != "failed"   # the playbook had taken care of it


def test_ssh_vault_collections_and_stopping(application, fresh, tmp_path):
    """The Git server is one of the hosts, reached with a key and its verified fingerprint."""
    server, target = GOOD[0], GOOD[1]
    fresh(server, target)
    key = application.call("POST", "/keys", name="lab")
    host = application.lab_host(target, key)
    row = application.call("GET", "/hosts")[0]
    application.authorise(server, "root", key)

    source, password = tmp_path / "source", tmp_path / "password"
    source.mkdir()
    password.write_text("the vault password")
    encrypted = subprocess.run([Path(sys.executable).with_name("ansible-vault"), "encrypt_string", "--name", "hidden",
                                "--vault-password-file", password, "a hidden value"],
                               check=True, capture_output=True, text=True, env={**os.environ, "LC_ALL": "C.UTF-8"}).stdout
    files = {"requirements.yml": "collections:\n  - {name: community.general, version: 12.0.1}\n", "vars.yml": encrypted,
             "site.yml": """
- name: Everything
  hosts: all
  become: true
  vars_files: [vars.yml]
  tasks:
    - community.general.ini_file: {path: /etc/lab.ini, section: lab, option: a, value: "{{ hidden }}", mode: "0600"}
    - command: sleep 6
    - file: {path: /etc/lab-too-far, state: touch, mode: "0600"}
"""}
    docker(server, "git init -q -b main --bare /srv/site.git && git init -q -b main /tmp/w")
    for name, text in files.items():
        subprocess.run(["docker", "exec", "-i", f"update-lab-{server}-1", "sh", "-c", f"cat > /tmp/w/{name}"], input=text, text=True, check=True)
    docker(server, "cd /tmp/w && git add -A && git -c user.name=T -c user.email=t@example.com commit -qm First && git push -q /srv/site.git main")

    port = json.loads((LAB / ".state/inventory.yml").read_text())["all"]["hosts"][server]["ansible_port"]
    url = f"ssh://root@127.0.0.1:{port}/srv/site.git"
    new = {"name": "site", "url": url, "key_id": key["id"], "vault": "the vault password"}
    wrong = application.web.post("/repositories", json={**new, "host_key": row["host_key"]})   # that of another machine
    assert wrong.status_code == 400 and "fingerprint is another" in wrong.text
    found = application.call("POST", "/repositories/scan", url=url)
    number = application.call("POST", "/repositories", json={**new, "host_key": found["host_key"]})["id"]
    read = application.call("GET", f"/repositories/{number}/changes")
    assert read["needs"] == ["community.general"]
    application.web.timeout = 300
    application.call("POST", f"/repositories/{number}/approve", commit=read["commit"])
    assert application.call("GET", "/repositories")[0]["needs"] == ["community.general 12.0.1"]

    run = application.call("POST", f"/repositories/{number}/run", playbook="site.yml", hosts=[host])["id"]
    for _ in range(200):
        if docker(target, "cat /etc/lab.ini 2>/dev/null || true"):
            break
        time.sleep(0.1)
    time.sleep(1.5)   # inside the long task
    application.call("POST", f"/runs/{run}/stop")
    done = application.follow(run)
    assert done["status"] == "stopped" and done["hosts"][0]["message"] == "Stopped between two tasks.", done
    assert "a = a hidden value" in docker(target, "cat /etc/lab.ini")
    assert docker(target, "ls /etc/lab-too-far 2>/dev/null || echo none") == "none"
    assert done["hosts"][0]["steps"]["c1"]["seconds"] > 5   # the long task was not cut
