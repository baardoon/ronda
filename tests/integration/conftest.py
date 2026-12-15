import json
import os
import re
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest

LAB = Path(__file__).resolve().parents[1] / "lab"


@pytest.fixture(scope="session", autouse=True)
def lab():
    was_up = (LAB / ".state/inventory.yml").exists()
    subprocess.run([LAB / "lab", "up"], check=True)
    yield
    if not was_up:
        subprocess.run([LAB / "lab", "down"], check=True)


@pytest.fixture
def fresh():
    def reset(*hosts):
        subprocess.run([LAB / "lab", "reset", *hosts], check=True, capture_output=True)
    return reset


def docker(host, command):
    """Look at a host through Docker, not through what is being tested."""
    done = subprocess.run(["docker", "exec", f"update-lab-{host}-1", "sh", "-c", command],
                          capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    return done.stdout.strip()


class Application:
    """The web application in its own process, used as the page does."""

    def __init__(self, folder):
        self.data = folder / "data"
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        log = folder / "log"
        with log.open("w") as out:
            self.process = subprocess.Popen(
                [sys.executable, "-m", "app.cli", "serve", "-d", str(self.data), "--port", str(port)],
                stdout=out, stderr=out, env={**os.environ, "TMPDIR": str(folder)})
        for _ in range(150):
            if "Uvicorn running" in log.read_text():
                break
            time.sleep(0.1)
        self.web = httpx.Client(base_url=f"http://127.0.0.1:{port}/api", timeout=60, headers={"X-Requested-With": "app"})
        code = re.search(r"create the user: (\S+)", log.read_text())[1]
        self.call("POST", "/setup", code=200, json={"code": code, "name": "admin", "password": "a long password"})

    def call(self, method, path, code=None, json=None, **body):
        reply = self.web.request(method, path, json=json or body or None)
        assert reply.status_code == code if code else reply.status_code < 300, reply.text
        return reply.json() if reply.content else None

    def follow(self, run_id):
        """Until the end, through the live stream."""
        with self.web.stream("GET", f"/runs/{run_id}/stream") as reply:
            for line in reply.iter_lines():
                if line == 'data: {"end": true}':
                    break
        return self.call("GET", f"/runs/{run_id}")

    def run(self, kind, *ids):
        return self.follow(self.call("POST", "/runs", kind=kind, hosts=list(ids))["id"])

    def lab_host(self, name, key, authorise=True, **more):
        v = json.loads((LAB / ".state/inventory.yml").read_text())["all"]["hosts"][name]
        scanned = self.call("POST", "/hosts/scan", address="127.0.0.1", port=v["ansible_port"])
        assert scanned["fingerprint"] in docker(name, "ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub")
        if authorise:
            self.authorise(name, v["ansible_user"], key)
        return self.call("POST", "/hosts", **{
            "name": name, "address": "127.0.0.1", "port": v["ansible_port"], "user": v["ansible_user"],
            "key_id": key["id"], "sudo_password": v.get("ansible_become_password", ""), "host_key": scanned["host_key"],
            "checks": [{"type": "service", "name": "lab-app"},
                       {"type": "http", "url": "http://127.0.0.1:8080/health", "contains": "healthy"}], **more})["id"]

    @staticmethod
    def authorise(name, user, key):
        home = "/root" if user == "root" else f"/home/{user}"
        docker(name, f"echo '{key['public']}' >> {home}/.ssh/authorized_keys")

    def stop(self):
        self.web.close()
        self.process.terminate()
        self.process.wait(120)


@pytest.fixture
def application(tmp_path):
    app = Application(tmp_path)
    yield app
    if app.process.poll() is None:
        app.stop()
