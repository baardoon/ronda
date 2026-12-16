"""Snapshots of Proxmox VE containers and virtual machines, through its API.

The token needs, on the guests: VM.Audit, VM.Snapshot, VM.Snapshot.Rollback and
VM.PowerMgmt.
"""
import hashlib
import http.client
import json
import re
import socket
import ssl
import time
import urllib.parse

from ..errors import UserError


class Proxmox:
    title = "Proxmox VE"
    # What the interface asks for. "secret" is stored encrypted and never shown.
    fields = [
        {"name": "url", "label": "URL", "example": "https://pve.example.com:8006"},
        {"name": "token_id", "label": "Token ID", "example": "updates@pve!snapshots"},
        {"name": "secret", "label": "Secret", "secret": True},
    ]
    pinned = True   # accepts the fingerprint of a certificate nobody signed
    poll = 1

    def __init__(self, config, secret):
        url = urllib.parse.urlsplit(config.get("url", "").strip())
        try:
            self.host, self.port = url.hostname, url.port or 8006
        except ValueError:
            self.host = None
        if url.scheme != "https" or not self.host or url.path not in ("", "/") or url.query or url.username:
            raise UserError("The URL must look like https://pve.example.com:8006")
        if not re.fullmatch(r"[^\s@!=]+@[^\s@!=]+![^\s@!=]+", config.get("token_id", "")):
            raise UserError("The token ID must look like user@pve!name")
        if not re.fullmatch(r"[\x21-\x7e]*", secret):
            raise UserError("The secret is not valid.")
        self.authorization = f"PVEAPIToken={config['token_id']}={secret}"
        self.fingerprint = config.get("fingerprint", "")

    # The API

    def _connect(self, verify=True):
        context = ssl.create_default_context()
        if self.fingerprint or not verify:
            context.check_hostname, context.verify_mode = False, ssl.CERT_NONE
        connection = http.client.HTTPSConnection(self.host, self.port, timeout=30, context=context)
        try:
            connection.connect()
        except ssl.SSLCertVerificationError:
            raise UserError("The certificate is not signed by a known authority. Confirm its fingerprint.") from None
        except (OSError, socket.gaierror) as error:
            raise UserError(f"Cannot connect to {self.host}, port {self.port}: {error}") from None
        return connection

    @staticmethod
    def _seen(connection):
        digest = hashlib.sha256(connection.sock.getpeercert(binary_form=True)).hexdigest().upper()
        return ":".join(digest[i:i + 2] for i in range(0, 64, 2))

    def read_fingerprint(self):
        connection = self._connect(verify=False)
        try:
            return self._seen(connection)
        finally:
            connection.close()

    def _call(self, method, path, **values):
        connection = self._connect()
        try:
            # Before sending anything: the token must not reach another server.
            if self.fingerprint and self._seen(connection) != self.fingerprint:
                raise UserError("The certificate of the server has changed. Nothing was sent to it.")
            body = urllib.parse.urlencode(values)
            connection.request(method, "/api2/json" + path, body or None, {
                "Authorization": self.authorization,
                **({"Content-Type": "application/x-www-form-urlencoded"} if body else {})})
            reply = connection.getresponse()
            text = reply.read().decode(errors="replace")
        except (OSError, http.client.HTTPException) as error:
            raise UserError(f"{self.host} does not answer: {error}") from None
        finally:
            connection.close()
        try:
            data = json.loads(text)
        except ValueError:
            data = {}
        if reply.status == 401:
            raise UserError("The token is not valid.")
        if reply.status >= 400:
            details = data.get("errors") or data.get("message") or reply.reason
            details = "; ".join(f"{k}: {v}" for k, v in details.items()) if isinstance(details, dict) else details
            raise UserError(f"Error {reply.status}: {str(details).strip()}")
        return data.get("data")

    def _finish(self, node, task, limit=1800):
        """Snapshots and rollbacks are tasks: the first answer only says that they started."""
        path = f"/nodes/{node}/tasks/{urllib.parse.quote(task, safe='')}/status"
        deadline = time.monotonic() + limit
        while time.monotonic() < deadline:
            status = self._call("GET", path)
            if status["status"] == "stopped":
                result = status.get("exitstatus", "")
                if result != "OK" and not result.startswith("WARNINGS"):
                    raise UserError(result or "The task failed.")
                return
            time.sleep(self.poll)
        raise UserError(f"The task has not finished after {limit} s.")

    def _guest(self, ref):
        """Looked up every time, because guests move between nodes."""
        for guest in self._call("GET", "/cluster/resources?type=vm"):
            if str(guest["vmid"]) == ref:
                return guest["node"], f"/nodes/{guest['node']}/{guest['type']}/{guest['vmid']}", guest
        raise UserError(f"Guest {ref} does not exist, or the token cannot see it.")

    def _exists(self, path, name):
        return next((s for s in self._call("GET", path + "/snapshot") if s["name"] == name), None)

    # The interface of app.snapshots

    def guests(self):
        kinds = {"lxc": "CT", "qemu": "VM"}
        found = [g for g in self._call("GET", "/cluster/resources?type=vm") if not g.get("template")]
        return [{"ref": str(g["vmid"]), "name": g.get("name", ""), "detail": f"{kinds.get(g['type'], g['type'])} {g['vmid']}"}
                for g in sorted(found, key=lambda g: g["vmid"])]

    def validate(self, ref):
        _, path, _ = self._guest(ref)
        if not self._call("GET", path + "/feature?feature=snapshot").get("hasFeature"):
            raise UserError("This guest cannot have snapshots: its storage does not support them, "
                            "or it uses folders or disks of the host.")

    def create(self, ref, name):
        self.validate(ref)
        node, path, guest = self._guest(ref)
        existing = self._exists(path, name)
        if existing and not existing.get("snapstate"):
            return name   # a previous attempt of the same run was cut short after taking it
        memory = {"vmstate": 0} if guest["type"] == "qemu" else {}
        self._finish(node, self._call("POST", path + "/snapshot", snapname=name,
                                      description="Taken by hand" if name.startswith("manual-") else "Taken before an update", **memory))
        return name

    def snapshots(self, ref):
        _, path, _ = self._guest(ref)
        return [{"name": s["name"], "created": s.get("snaptime"), "detail": (s.get("description") or "").strip()[:200]}
                for s in self._call("GET", path + "/snapshot") if s["name"] != "current"]

    def rollback(self, ref, snapshot_id):
        node, path, guest = self._guest(ref)
        if not self._exists(path, snapshot_id):
            raise UserError("The snapshot no longer exists.")
        self._finish(node, self._call("POST", f"{path}/snapshot/{snapshot_id}/rollback"))
        # Without its memory, the guest stays off after going back.
        if guest.get("status") == "running" and self._call("GET", path + "/status/current")["status"] != "running":
            self._finish(node, self._call("POST", path + "/status/start"))

    def delete(self, ref, snapshot_id):
        node, path, _ = self._guest(ref)
        if self._exists(path, snapshot_id):
            self._finish(node, self._call("DELETE", f"{path}/snapshot/{snapshot_id}"))
