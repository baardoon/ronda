"""A playbook as anyone would have it, from a Git server to four hosts."""
import functools
import http.server
import os
import subprocess
import threading

import pytest
from conftest import docker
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
