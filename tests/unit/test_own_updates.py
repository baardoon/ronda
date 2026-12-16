"""New versions of the application, its domain, and playbooks uploaded from a computer."""
import base64
import json
import os

import pytest
from test_playbooks import SITE, play, stats
from test_web import PASSWORD, add, client, sign_up, web  # noqa: F401

from app import releases

DAILY = {"check": True, "auto": True, "time": "05:00", "timezone": "UTC"}


@pytest.fixture
def app(client, monkeypatch):  # noqa: F811
    """Version 1.2.3, with the updater there and 1.3.0 published."""
    own = client.app.state.releases
    own.current, own.url, own.latest = "1.2.3", "https://github.com/example/app", lambda url: "1.3.0"
    (own.folder / "alive").touch()
    told = []
    monkeypatch.setattr(own.notifier, "version", lambda *what: told.append(what))
    own.told = told
    return own


def test_a_new_version_is_said_once_and_asked_for(app, client):  # noqa: F811
    assert client.post("/api/updates/check").json()["newer"] == "1.3.0"
    client.post("/api/updates/check")
    assert app.told == [("new_version", "1.3.0")] and client.get("/api/session").json()["newer"] == "1.3.0"
    assert client.post("/api/updates/start").status_code == 200
    assert app.wanted.read_text() == "1.3.0\n" and client.get("/api/updates").json()["requested"]


@pytest.mark.parametrize("published", ["1.2.3", "1.2.2", "0.9.9"])
def test_never_back(app, client, published):  # noqa: F811
    app.latest = lambda url: published
    assert client.post("/api/updates/check").json()["newer"] == ""
    assert client.post("/api/updates/start").status_code == 400 and not app.wanted.exists()


def test_not_without_the_updater_nor_with_hosts_in_progress(app, client):  # noqa: F811
    client.post("/api/updates/check")
    app.manager.working.add("web1")
    assert "in progress" in client.post("/api/updates/start").json()["message"]
    app.manager.working.clear()
    os.utime(app.folder / "alive", (1, 1))
    assert "updater" in client.post("/api/updates/start").json()["message"]
    assert not app.wanted.exists()


def test_on_its_own_at_its_time_and_not_twice_after_failing(app, client):  # noqa: F811
    client.put("/api/updates", json=DAILY)
    client.post("/api/updates/check")
    due = client.portal.call(app.options)["next"]
    client.portal.call(app.tick, due - 5)
    assert not app.wanted.exists()
    app.manager.working.add("web1")          # it waits for the hosts
    client.portal.call(app.tick, due + 5)
    assert not app.wanted.exists() and client.portal.call(app.options)["next"] == due
    app.manager.working.clear()
    client.portal.call(app.tick, due + 20)
    assert app.wanted.exists() and client.portal.call(app.options)["next"] > due
    app.wanted.unlink()
    (app.folder / "result").write_text("failed 1.3.0 start\n")
    client.portal.call(app.tick, client.portal.call(app.options)["next"] + 5)
    last = client.get("/api/updates").json()["last"]
    assert not app.wanted.exists() and last["version"] == "1.3.0" and "did not start" in last["reason"]
    assert app.told[-1][0] == "update_failed" and not (app.folder / "result").exists()


def test_asked_for_twice(app, client):  # noqa: F811
    client.post("/api/updates/check")
    client.post("/api/updates/start")
    app.wanted.unlink()                      # the updater has read it, and it is downloading
    assert client.get("/api/updates").json()["requested"]
    client.post("/api/updates/start")
    assert not app.wanted.exists()
    (app.folder / "result").write_text("failed 1.3.0 download\n")
    client.portal.call(app.result)
    now = client.get("/api/updates").json()
    assert not now["requested"] and "downloaded" in now["last"]["reason"]
    client.post("/api/updates/start")        # and it can be tried again
    assert app.wanted.exists()
    # Already in the new version: neither what was left asked for nor its answer mean anything.
    told = len(app.told)
    app.current = "1.3.0"
    (app.folder / "result").write_text("failed 1.3.0 version\n")
    client.portal.call(app.result)
    assert client.get("/api/updates").json()["last"] is None and len(app.told) == told


@pytest.mark.parametrize("wanted, stays", [("0.0.1", False), ("9999.0.0", True)])
def test_what_was_left_asked_for(app, wanted, stays):
    app.wanted.write_text(wanted + "\n")
    releases.Releases(app.db, app.manager, app.notifier, "ronda")
    assert app.wanted.exists() is stays


@pytest.mark.parametrize("text", ["", "ok", "ok ../../etc", "ok 1.2.3; rm"])
def test_a_strange_result(app, client, text):  # noqa: F811
    (app.folder / "result").write_text(text)
    client.portal.call(app.result)
    assert (client.get("/api/updates").json()["last"] or {}).get("version") in (None, "1.2.3")


def test_the_settings_of_runs_are_apart(app, client):  # noqa: F811
    client.put("/api/updates", json=DAILY)
    assert set(client.get("/api/settings").json()) == {"parallel", "max_consecutive_failures", "step_timeout", "snapshot_days"}


def test_the_domain_and_its_proxy(client):  # noqa: F811
    by_name = {"Host": "app.example.com", "X-Forwarded-For": "192.0.2.77", "X-Forwarded-Proto": "https"}
    assert client.put("/api/domain", json={"domain": "no spaces"}).status_code == 422
    assert client.post("/api/domain/trust", headers=by_name).status_code == 409      # no name yet
    client.put("/api/domain", json={"domain": "App.Example.com"})
    assert client.post("/api/domain/trust").status_code == 409                       # not through it
    seen = client.get("/api/domain", headers=by_name).json()
    assert (seen["arrived"], seen["trusted"], seen["https"], seen["peer"]) == (True, False, False, "testclient")
    assert client.post("/api/domain/trust", headers=by_name).status_code == 200
    seen = client.get("/api/domain", headers=by_name).json()
    assert seen["trusted"] and seen["https"] and seen["peer"] == "testclient"
    client.put("/api/domain", json={"domain": "other.example.com"})      # the proxy is the same
    reply = client.post("/api/login", json={"name": "admin", "password": PASSWORD}, headers=by_name)
    assert "Secure" in reply.headers["set-cookie"]
    client.cookies.set("session", reply.cookies.get("session") or reply.headers["set-cookie"].split("=")[1].split(";")[0])
    client.put("/api/domain", json={"domain": ""})
    assert not client.app.state.proxies.trusts("testclient")


def pack(**files):
    return [{"path": k.replace("__", "/").replace("_yml", ".yml"), "content": base64.b64encode(v.encode()).decode()}
            for k, v in files.items()]


def test_playbooks_from_a_computer(web):  # noqa: F811
    client = web()
    sign_up(client)
    host = add(client)
    made = client.post("/api/repositories/upload", json={"name": "mine", "files": pack(site_yml=SITE, roles__web__tasks__main_yml="- ping:\n")})
    assert made.status_code == 201, made.text
    number = made.json()["id"]
    run = {"playbook": "site.yml", "hosts": [host]}
    assert client.post(f"/api/repositories/{number}/run", json=run).status_code == 400      # not read yet
    read = client.get(f"/api/repositories/{number}/changes").json()
    assert "+- ping:" in read["diff"]
    client.post(f"/api/repositories/{number}/approve", json={"commit": read["commit"]})

    def launch(settings, playbook, check, handle, cancelled, env):
        launch.files = sorted(os.listdir(settings.playbooks_dir))
        handle(stats(ok={"web1": 1}))
        return "successful", 0
    client.app.state.manager.launch = launch
    play(client, number, host)
    assert launch.files == ["roles", "site.yml"]
    # The same again is not a version; without the role, it is one that deletes it.
    same = pack(site_yml=SITE, roles__web__tasks__main_yml="- ping:\n")
    client.put(f"/api/repositories/{number}/files", json={"files": same})
    assert client.get("/api/repositories").json()[0]["latest"] == read["commit"]
    client.put(f"/api/repositories/{number}/files", json={"files": pack(site_yml=SITE)})
    saved = client.get("/api/repositories").json()[0]
    assert saved["approved"] == read["commit"] != saved["latest"]
    assert "-- ping:" in client.get(f"/api/repositories/{number}/changes").json()["diff"]
    assert client.post(f"/api/repositories/{number}/fetch").json()["code"] == "uploaded"


@pytest.mark.parametrize("path", ["../x.yml", "/etc/x.yml", "a/../../x.yml", ".git/config", "a/.GIT/hooks/x", "a//b", "a\\b", "a\nb", "."])
def test_paths_that_leave_the_folder(client, path):  # noqa: F811
    files = [*pack(site_yml=SITE), {"path": path, "content": "eA=="}]
    assert client.post("/api/repositories/upload", json={"name": "x", "files": files}).status_code == 422


def test_uploads_that_are_not_playbooks(client):  # noqa: F811
    for files in (pack(vars_yml="a: 1\n"), pack(site_yml=SITE, a="x", a__b="y")):
        reply = client.post("/api/repositories/upload", json={"name": "x", "files": files})
        assert reply.status_code == 400, reply.text
    assert client.get("/api/repositories").json() == [] and list(client.app.state.manager.data_dir.glob("repositories/*")) == []


def test_only_who_has_signed_in_sends_big_files(client):  # noqa: F811
    big = {"name": "big", "files": pack(site_yml=SITE, files__big="x" * 2_000_000)}
    assert client.post("/api/repositories/upload", json=big).status_code == 201
    client.cookies.clear()
    assert client.post("/api/repositories/upload", json=big).status_code in (401, 413)
    assert client.post("/api/login", json={"name": "a", "password": "x" * 2_000_000}).status_code == 413


def test_what_is_published(monkeypatch):
    import io
    monkeypatch.undo()
    for body, expected in (({"tag_name": "v2.0.1"}, "2.0.1"), ({"tag_name": "nightly"}, None), ([], None)):
        monkeypatch.setattr("urllib.request.urlopen", lambda *a, body=body, **k: io.BytesIO(json.dumps(body).encode()))
        if expected:
            assert releases.latest("https://github.com/example/app") == expected
        else:
            with pytest.raises(releases.UserError):
                releases.latest("https://github.com/example/app")
