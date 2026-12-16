"""The web application updating the hosts of the lab, as a person would do it."""
import sqlite3

from conftest import docker

USERS = {"debian-root": "root", "debian-sudo": "ops", "ubuntu-sudo": "ops", "ubuntu-broken": "root"}


def test_from_an_empty_installation_to_updated_hosts(fresh, application, tmp_path):
    fresh()
    app, call, ids = application, application.call, {}
    key = call("POST", "/keys", name="lab")
    for name, user in USERS.items():
        ids[name] = app.lab_host(name, key, authorise=False)
        assert call("POST", f"/hosts/{ids[name]}/test")["ok"] is False
        app.authorise(name, user, key)
        assert call("POST", f"/hosts/{ids[name]}/test") == {"ok": True, "message": ""}

    assert app.run("search", *ids.values())["status"] == "ok"
    hosts = call("GET", "/hosts")
    assert all(len(h["packages"]) == 2 for h in hosts)
    assert all(h["vitals"]["disks"][0]["path"] == "/" and h["vitals"]["release"] for h in hosts)
    assert len(call("GET", f"/hosts/{ids['debian-root']}/changes")) == 2

    run = app.run("update", *ids.values())
    assert {h["name"]: h["status"] for h in run["hosts"]} == {
        "debian-root": "changed", "debian-sudo": "changed", "ubuntu-sudo": "changed", "ubuntu-broken": "failed"}
    assert {docker(n, "dpkg-query -W -f '${Version}' lab-app") for n in USERS} == {"2.0"}
    text = app.web.get(f"/runs/{run['id']}/output", params={"host": "debian-root", "step": "upgrade"}).json()["text"]
    assert "Setting up lab-app (2.0)" in text

    docker("ubuntu-broken", "rm /etc/lab-app.reject-v2")
    call("POST", f"/runs/{run['id']}/retry", hosts=["ubuntu-broken"])
    assert app.follow(run["id"])["status"] == "ok"

    # Another server answers at the address: it is refused.
    docker("debian-root", "rm /etc/ssh/ssh_host_* && ssh-keygen -A && systemctl restart ssh")
    result = call("POST", f"/hosts/{ids['debian-root']}/test")
    assert result["ok"] is False and "HOST IDENTIFICATION HAS CHANGED" in result["message"]

    # Closing waits for the hosts in progress, and leaves no private key behind.
    call("POST", "/runs", kind="search", hosts=[ids["debian-sudo"], ids["ubuntu-sudo"]])
    app.stop()
    with sqlite3.connect(app.data / "app.db") as db:
        assert db.execute("SELECT kind, status FROM runs ORDER BY started DESC").fetchone() == ("search", "ok")
    assert not list(tmp_path.glob("run-*")) and not list(tmp_path.glob("ssh-*"))
