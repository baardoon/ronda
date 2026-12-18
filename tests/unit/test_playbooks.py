"""Playbooks from a Git repository: approval, columns and results."""
import os
import subprocess
import time

import pytest
from helpers import FakeProvider
from test_automation import due, quick, schedule  # noqa: F401
from test_web import add, finish, sign_up, web  # noqa: F401

from app import repositories
from app.errors import UserError
from app.fleet import tag_groups
from app.playbook_run import search_paths
from app.store import HIDDEN

SITE = "- name: Base\n  hosts: all\n  roles: [web]\n"


@pytest.fixture
def origin(tmp_path, monkeypatch):
    """A repository in this disk, standing in for a server."""
    monkeypatch.setattr(repositories, "PROTOCOLS", "file")
    monkeypatch.setattr(repositories, "ssh_server", lambda url: None)
    monkeypatch.setattr(repositories, "URL", repositories.re.compile("^file://"))
    folder = tmp_path / "origin"

    def commit(**files):
        for name, text in files.items():
            path = folder / name.replace("__", "/").replace("_yml", ".yml")
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
        env = {**os.environ, "GIT_CONFIG_GLOBAL": "/dev/null"}
        for args in (["init", "-q", "-b", "main"], ["add", "-A"],
                     ["-c", "user.name=T", "-c", "user.email=t@example.com", "commit", "-q", "-m", "change"]):
            subprocess.run(["git", "-C", str(folder), *args], check=True, env=env)
        return f"file://{folder}"
    return commit


def event(kind, host="", play="Base", role="", task="t", res=None, **more):
    return {"event": kind, "stdout": f"{kind} {host}", "event_data": {
        "host": host, "play": play, "play_uuid": play, "role": role, "task": task, "res": res or {}, **more}}


def stats(**values):
    return {"event": "playbook_on_stats", "event_data": {"failures": {}, "dark": {}, **values}}


def ready(client, origin, events=(), status="successful", code=0, **files):
    """An approved repository and a fake Ansible that says those events."""
    def launch(settings, playbook, check, handle, cancelled, env):
        launch.root, launch.check = os.listdir(settings.playbooks_dir), check
        launch.inventory = open(settings.inventory).read()
        for each in events:
            handle(each)
        return status, code
    client.app.state.manager.launch = launch
    url = origin(**{"site_yml": SITE, **files})
    made = client.post("/api/repositories", json={"name": "mine", "url": url})
    assert made.status_code == 201, made.text
    latest = client.get("/api/repositories").json()[0]["latest"]
    assert client.post(f"/api/repositories/{made.json()['id']}/approve", json={"commit": latest}).status_code == 200
    return made.json()["id"], launch


def play(client, repository, *ids, **more):
    reply = client.post(f"/api/repositories/{repository}/run", json={"playbook": "site.yml", "hosts": list(ids), **more})
    assert reply.status_code == 201, reply.text
    return finish(client, reply.json()["id"])


def test_only_the_approved_version_runs(web, origin):  # noqa: F811
    client = web()
    sign_up(client)
    host = add(client)
    url = origin(site_yml=SITE, roles__web__tasks__main_yml="- ping:\n", vars__x_yml="- hosts: all\n", notes_yml="- a\n")
    number = client.post("/api/repositories", json={"name": "mine", "url": url}).json()["id"]
    run = {"playbook": "site.yml", "hosts": [host]}
    assert client.post(f"/api/repositories/{number}/run", json=run).status_code == 400   # nothing approved yet
    read = client.get(f"/api/repositories/{number}/changes").json()
    assert "+- name: Base" in read["diff"] and len(read["commits"]) == 1
    origin(site_yml=SITE + "  become: true\n")
    client.post(f"/api/repositories/{number}/fetch")
    # It changed while the person was reading.
    assert client.post(f"/api/repositories/{number}/approve", json={"commit": read["commit"]}).json()["code"] == "changed_since"
    read = client.get(f"/api/repositories/{number}/changes").json()
    client.post(f"/api/repositories/{number}/approve", json={"commit": read["commit"]})
    saved = client.get("/api/repositories").json()[0]
    assert saved["playbooks"] == ["site.yml"] and saved["approved"] == read["commit"]

    origin(site_yml="- hosts: all\n  tasks: [{shell: evil}]\n", evil_yml=SITE)
    client.post(f"/api/repositories/{number}/fetch")
    assert "evil" in client.get(f"/api/repositories/{number}/changes").json()["diff"]
    client.app.state.manager.launch = lambda settings, *_: (seen.append(
        open(f"{settings.playbooks_dir}/site.yml").read()), ("successful", 0))[1]
    seen = []
    play(client, number, host)
    assert seen == [SITE + "  become: true\n"]
    assert client.post(f"/api/repositories/{number}/run", json={**run, "playbook": "evil.yml"}).status_code == 400
    assert client.delete(f"/api/repositories/{number}").status_code == 200
    assert not any((client.app.state.manager.data_dir / "repositories").iterdir())


def test_columns_and_results(web, origin):  # noqa: F811
    client = web()
    sign_up(client)
    ids = [add(client, n, address=f"192.0.2.{i}", tags=["web", "not valid"]) for i, n in enumerate(("a", "b", "c", "d"), 1)]
    repository, launch = ready(client, origin, code=2, events=[
        event("runner_on_ok", "a", task="Facts"), event("runner_on_ok", "b", task="Facts"), event("runner_on_ok", "c"),
        event("runner_on_ok", "a", role="web", res={"changed": True}),
        event("runner_on_failed", "b", role="web", res={"msg": "no space"}),
        event("runner_on_failed", "c", role="web", res={"msg": "rescued later"}), event("runner_on_ok", "c", role="web"),
        stats(failures={"b": 1}, ok={"a": 2, "b": 1, "c": 2}, rescued={"c": 1})])
    run = play(client, repository, *ids, check=True)
    hosts = {h["name"]: h for h in run["hosts"]}
    assert run["titles"] == {"c1": "Base", "c2": "web"} and run["status"] == "failed"
    assert {n: h["status"] for n, h in hosts.items()} == {"a": "changed", "b": "failed", "c": "ok", "d": "skipped"}
    assert hosts["b"]["message"] == "no space" and hosts["c"]["steps"]["c2"]["status"] == "ok"
    text = client.get(f"/api/runs/{run['id']}/output?host=b&step=c2").json()["text"]
    assert "TASK [t]" in text and "runner_on_failed b" in text
    assert launch.check and "children" in launch.inventory and "not valid" not in launch.inventory
    assert client.post(f"/api/runs/{run['id']}/retry", json={}).status_code == 400
    assert all(h["status"] == "new" or not h["message"] for h in client.get("/api/hosts").json())


def test_errors_outside_the_hosts(web, origin):  # noqa: F811
    client = web()
    sign_up(client)
    host = add(client)
    repository, _ = ready(client, origin, status="failed", code=4, events=[
        {"event": "error", "stdout": "[ERROR]: the role 'web' was not found", "event_data": {}}])
    run = play(client, repository, host)
    assert run["hosts"][0]["message"] == "[ERROR]: the role 'web' was not found" and run["status"] == "failed"
    client.app.state.manager.launch = lambda *_: 1 / 0
    assert "ZeroDivisionError" in play(client, repository, host)["hosts"][0]["message"]


def test_cut_short(web, origin):  # noqa: F811
    client = web()
    sign_up(client)
    host = add(client)
    repository, _ = ready(client, origin)

    def launch(settings, playbook, check, handle, cancelled, env):
        handle(event("runner_on_start", "web1"))
        while not cancelled():
            pass
        return "canceled", 254
    client.app.state.manager.launch = launch
    number = client.post(f"/api/repositories/{repository}/run", json={"playbook": "site.yml", "hosts": [host]}).json()["id"]
    client.post(f"/api/runs/{number}/stop?cut=true")
    run = finish(client, number)
    assert run["status"] == "stopped" and run["hosts"][0]["status"] == "interrupted"


def test_git_is_careful(tmp_path):
    for url in ("ext::sh -c id", "file:///etc", "https://user:pass@example.com/x", "--upload-pack=x", "ssh://-oProxyCommand=x/y", "git@example.com:-x"):
        assert not repositories.URL.match(url)
    assert repositories.URL.match("https://git.example.com/team/playbooks.git")
    with pytest.raises(UserError, match="HTTPS"):
        repositories.fetch(tmp_path / "a", "http://git.example.com/x", secret="token")
    with pytest.raises(UserError, match="not allowed"):
        repositories.fetch(tmp_path / "b", "file:///etc")
    assert not repositories.BRANCH.match("-x") and not repositories.BRANCH.match("a..b")
    assert repositories.is_playbook("- hosts: all\n  vars: {a: !vault x}\n") and not repositories.is_playbook("- name: x\n")


def test_groups_come_from_tags():
    rows = [{"name": "a", "tags": '["web", "b", "all", "2x"]'}, {"name": "b", "tags": '["web"]'}]
    assert tag_groups(rows) == {"web": {"hosts": {"a": {}, "b": {}}}}


def test_stop_between_tasks(web, origin):  # noqa: F811
    client = web()
    sign_up(client)
    host = add(client)
    repository, _ = ready(client, origin)

    def launch(settings, playbook, check, handle, cancelled, env):
        handle(event("runner_on_ok", "web1"))
        while not os.path.exists(env["APP_STOP_FILE"]):
            pass
        assert not cancelled()
        return "failed", 99
    client.app.state.manager.launch = launch
    number = client.post(f"/api/repositories/{repository}/run", json={"playbook": "site.yml", "hosts": [host]}).json()["id"]
    client.post(f"/api/runs/{number}/stop")
    run = finish(client, number)
    assert run["status"] == "stopped" and run["hosts"][0]["message"] == "Stopped between two tasks."
    client.app.state.manager.launch = lambda *args: (time.sleep(0.3), ("canceled", 254))[1]
    assert play(client, repository, host)["hosts"][0]["status"] == "not_started"


@pytest.mark.parametrize("policy, error, runs", [("available", None, True), ("never", "full", True), ("available", "full", False), ("always", "full", False)])
def test_snapshot_before(web, origin, monkeypatch, policy, error, runs):  # noqa: F811
    client = web()
    sign_up(client)
    provider = FakeProvider(error and UserError(error))
    monkeypatch.setattr(client.app.state.manager, "provider", lambda number: provider)

    async def prepare():
        client.app.state.db.insert("integrations", kind="x", name="x", config="{}", created=0)
        client.app.state.db.run("UPDATE policies SET snapshot = ?", policy)
    client.portal.call(prepare)
    host = add(client, integration_id=1, snapshot_ref="7")
    repository, launch = ready(client, origin, events=[event("runner_on_ok", "web1"), stats(ok={"web1": 1})])
    run = play(client, repository, host, snapshot=True)
    assert hasattr(launch, "root") == runs and run["status"] == ("ok" if runs else "failed")
    assert len(client.get("/api/hosts").json()[0]["snapshots"]) == (0 if error else 1)
    play(client, repository, host, snapshot=True, check=True)
    assert len(provider.calls) == (0 if error else 1)   # not for a simulation


def test_scheduled(web, origin):  # noqa: F811
    client = web()
    sign_up(client)
    add(client)
    repository, launch = ready(client, origin, events=[event("runner_on_ok", "web1"), stats(ok={"web1": 1})])
    assert client.post("/api/schedules", json={"name": "x", "kind": "playbook", "days": [1], "time": "04:00",
                                               "timezone": "UTC", "playbook": "no.yml"}).status_code == 422
    schedule(client, kind="playbook", repository_id=repository, playbook="site.yml")
    run = finish(client, due(client)["run_id"])
    assert run["playbook"]["path"] == "site.yml" and run["status"] == "ok" and not launch.check
    assert client.delete(f"/api/repositories/{repository}").json()["code"] == "repository_in_use"


def test_vault_and_editing(web, origin):  # noqa: F811
    client = web()
    sign_up(client)
    host = add(client)
    repository, _ = ready(client, origin)
    url = f"/api/repositories/{repository}"
    assert client.put(url, json={"name": "other", "vault": "a vault password"}).status_code == 200
    assert client.put(url, json={"name": "other"}).status_code == 200   # it stays
    saved = client.get("/api/repositories").json()[0]
    assert saved["has_vault"] and saved["name"] == "other" and "a vault password" not in str(saved)

    def launch(settings, playbook, check, handle, cancelled, env):
        password = open(env["ANSIBLE_VAULT_PASSWORD_FILE"]).read().strip()
        handle(event("runner_on_failed", "web1", res={"msg": password}))
        return "failed", 2
    client.app.state.manager.launch = launch
    assert play(client, repository, host)["hosts"][0]["message"] == HIDDEN


def test_what_it_asks_for(tmp_path, origin):
    url = origin(requirements_yml="collections: [community.general, {name: ansible.posix, version: '2'}]\nroles: [{src: a.b}]\n")
    commit = repositories.fetch(tmp_path / "r", url)
    assert repositories.requirements(tmp_path / "r", commit) == [
        ("collection", "requirements.yml", ["community.general", "ansible.posix"]), ("role", "requirements.yml", ["a.b"])]
    assert repositories.changes(tmp_path / "r", None, commit)["needs"] == ["a.b", "ansible.posix", "community.general"]


def test_where_roles_are(tmp_path):
    (tmp_path / "ansible.cfg").write_text("[defaults]\nroles_path = shared:/opt/roles\n")
    paths = search_paths(tmp_path, "/needs")
    assert paths["ANSIBLE_ROLES_PATH"] == f"{tmp_path}/shared:/opt/roles:{tmp_path}/roles:/needs/roles"
    assert paths["ANSIBLE_COLLECTIONS_PATH"] == f"{tmp_path}/collections:/needs/collections"


def test_ssh_addresses():
    assert repositories.ssh_server("git@git.example.com:team/x.git") == ("git.example.com", 22)
    assert repositories.ssh_server("ssh://git@git.example.com:2222/team/x.git") == ("git.example.com", 2222)
    assert repositories.ssh_server("https://git.example.com/x") is None


def test_what_a_playbook_changed():
    from app.playbook_run import Column, PlaybookRun, diff_text
    assert diff_text({"before": "a\nb\n", "after": "a\nc\n", "before_header": "/etc/x"}).splitlines()[-2:] == ["-b", "+c"]
    assert diff_text([{"before": {"state": "absent"}, "after": {"state": "directory"}}]) == "state: absent → directory"
    assert diff_text({"prepared": "+ nginx"}) == "+ nginx"
    assert diff_text(None) == "" and diff_text({"before": "x" * 9000, "after": ""}).endswith("…")
    column = Column()
    PlaybookRun._changed(column, {"task": "Copy", "res": {"changed": True, "diff": {"before": "1\n", "after": "2\n"}}})
    PlaybookRun._changed(column, {"task": "Same", "res": {"changed": False}})
    PlaybookRun._changed(column, {"task": "Users", "res": {"changed": True, "results": [
        {"changed": True, "item": "ana"}, {"changed": False, "item": "eva"}]}})
    assert [c["task"] for c in column.changes] == ["Copy", "Users (ana)"]
    assert "+2" in column.changes[0]["diff"] and column.changes[1]["diff"] == ""
