"""A server that answers like the API of Proxmox VE, for tests.

By default guests are only data. With a Backend that does something, such as
the one of the integration tests, snapshots have real effects.
"""
import datetime
import hashlib
import ipaddress
import json
import re
import ssl
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

TOKEN = "PVEAPIToken=updates@pve!lab=not-a-real-secret"


class Backend:
    def snapshot(self, vmid, name): ...
    def rollback(self, vmid, name): ...
    def start(self, vmid): ...


def self_signed():
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "pve.example.com")])
    now = datetime.datetime.now(datetime.UTC)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(1).not_valid_before(now).not_valid_after(now + datetime.timedelta(days=1))
            .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]), False)
            .sign(key, hashes.SHA256()))
    pem = serialization.Encoding.PEM
    return cert, cert.public_bytes(pem) + key.private_bytes(
        pem, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())


class FakePVE:
    def __init__(self, guests, folder, backend=None):
        """guests: {vmid: {"name", "type", "node", "status", "feature"}}"""
        self.guests = {v: {"type": "lxc", "node": "pve1", "status": "running", "feature": True, "snapshots": {}, **g}
                       for v, g in guests.items()}
        self.backend, self.tasks, self.requests, self.fail_next = backend or Backend(), {}, [], None
        cert, pem = self_signed()
        digest = hashlib.sha256(cert.public_bytes(serialization.Encoding.DER)).hexdigest().upper()
        self.fingerprint = ":".join(digest[i:i + 2] for i in range(0, 64, 2))
        path = folder / "pve.pem"
        path.write_bytes(pem)
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(path)
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def handle_one(self):
                length = int(self.headers.get("Content-Length") or 0)
                values = dict(urllib.parse.parse_qsl(self.rfile.read(length).decode()))
                fake.requests.append((self.command, self.path, self.headers.get("Authorization")))
                if self.headers.get("Authorization") != TOKEN:
                    return self.answer(401, None)
                self.answer(*fake.handle(self.command, urllib.parse.unquote(self.path), values))
            do_GET = do_POST = do_DELETE = handle_one

            def answer(self, status, data):
                body = json.dumps({"data": data} if status == 200 else {"data": None, "message": data}).encode()
                self.send_response(status)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args): ...

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.socket = context.wrap_socket(self.server.socket, server_side=True)
        self.url = f"https://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()

    def task(self, action):
        """Runs in the background, as in the real one."""
        number = f"UPID:pve1:{len(self.tasks):08X}:lab:"
        self.tasks[number] = {"status": "running"}
        failure, self.fail_next = self.fail_next, None

        def work():
            try:
                if failure:
                    raise RuntimeError(failure)
                action()
                result = "OK"
            except Exception as error:
                result = str(error)
            self.tasks[number] = {"status": "stopped", "exitstatus": result}
        threading.Thread(target=work, daemon=True).start()
        return 200, number

    def handle(self, method, path, values):
        path = path.removeprefix("/api2/json")
        if path == "/cluster/resources?type=vm":
            return 200, [{"vmid": v, **{k: g[k] for k in ("name", "type", "node", "status")},
                          "template": g.get("template", 0)} for v, g in self.guests.items()]
        if path == "/cluster/status":
            return 200, [{"type": "cluster", "name": "lab"}, {"type": "node", "name": "pve1", "ip": "192.0.2.5", "online": 1}]
        match = re.fullmatch(r"/nodes/(\w+)/tasks/(.+)/status", path)
        if match:
            return 200, self.tasks[match[2]]
        match = re.fullmatch(r"/nodes/(\w+)/(lxc|qemu)/(\d+)(/.*)", path)
        vmid = int(match[3]) if match else None
        guest = self.guests.get(vmid)
        if not guest or (guest["node"], guest["type"]) != (match[1], match[2]):
            return 500, "no such guest"
        rest, taken = match[4], guest["snapshots"]
        if rest == "/feature?feature=snapshot":
            return 200, {"hasFeature": int(guest["feature"])}
        if rest == "/config":
            return 200, guest.get("config", {})
        if rest == "/interfaces" and guest["type"] == "lxc":
            return 200, [{"name": "lo", "inet": "127.0.0.1/8"}, {"name": "eth0", "inet": guest.get("inet", "192.0.2.50/24")}]
        if rest == "/agent/network-get-interfaces" and "agent" in guest:
            return 200, {"result": guest["agent"]}
        if rest == "/status/current":
            return 200, {"status": guest["status"]}
        if rest == "/status/start" and method == "POST":
            def start():
                self.backend.start(vmid)
                guest["status"] = "running"
            return self.task(start)
        if rest == "/snapshot" and method == "GET":
            return 200, [*taken.values(), {"name": "current"}]
        if rest == "/snapshot" and method == "POST":
            name = values["snapname"]
            if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{1,39}", name) or name in taken:
                return 400, "invalid snapshot name"
            if guest["type"] == "lxc" and "vmstate" in values:
                return 400, "property is not defined in schema"

            def snapshot():
                self.backend.snapshot(vmid, name)
                taken[name] = {"name": name, "description": values.get("description", ""), "snaptime": int(time.time())}
            return self.task(snapshot)
        match = re.fullmatch(r"/snapshot/([\w-]+)(/rollback)?", rest)
        if match and match[1] in taken:
            if method == "DELETE":
                return self.task(lambda: taken.pop(match[1]))
            if match[2] and method == "POST":
                def back():
                    self.backend.rollback(vmid, match[1])
                    guest["status"] = "stopped"
                return self.task(back)
        return 501, "Method not implemented"
