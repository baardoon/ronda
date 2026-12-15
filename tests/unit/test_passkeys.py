"""Signing in with a passkey. A device is imitated here, with real keys and signatures."""
import hashlib
import json

import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, padding, rsa
from test_web import PASSWORD, client, sign_up, web  # noqa: F401

from app import auth, passkeys
from app.passkeys import decode, encode

HOME = "https://app.example.com"


class Device:
    def __init__(self, kind="ec", counts=False):
        self.key = ec.generate_private_key(ec.SECP256R1()) if kind == "ec" else rsa.generate_private_key(65537, 2048)
        self.id, self.counter, self.counts = hashlib.sha256(str(id(self)).encode()).digest(), 0, counts

    def says(self, kind, challenge, origin=HOME, flags=0x05, site=None, extra=b"", **more):
        self.counter += self.counts
        client = json.dumps({"type": kind, "challenge": challenge, "origin": origin, **more}).encode()
        site = site or origin.split("//")[1].split(":")[0]
        return client, hashlib.sha256(site.encode()).digest() + bytes([flags]) + self.counter.to_bytes(4) + extra

    def create(self, challenge, flags=0x45, **more):
        client, data = self.says("webauthn.create", challenge, flags=flags,
                                 extra=bytes(16) + len(self.id).to_bytes(2) + self.id + b"cose", **more)
        public = self.key.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
        return {"name": "Phone", "client_data": encode(client), "device_data": encode(data), "public": encode(public)}

    def get(self, challenge, kind="webauthn.get", **more):
        client, data = self.says(kind, challenge, **more)
        signed = data + hashlib.sha256(client).digest()
        signature = self.key.sign(signed, ec.ECDSA(hashes.SHA256())) if isinstance(self.key, ec.EllipticCurvePrivateKey) \
            else self.key.sign(signed, padding.PKCS1v15(), hashes.SHA256())
        return {"id": encode(self.id), "client_data": encode(client), "device_data": encode(data), "signature": encode(signature)}


@pytest.fixture
def home(client):  # noqa: F811
    client.headers["Host"] = "app.example.com"
    return client


def enrol(home, device, **more):
    made = home.post("/api/passkeys/start", json={"password": PASSWORD}).json()
    return home.post("/api/passkeys", json=device.create(made["challenge"], **more))


def enter(home, device, change=None, **more):
    challenge = home.post("/api/passkeys/challenge").json()["challenge"]
    return home.post("/api/passkeys/login", json={**device.get(challenge, **more), **(change or {})})


@pytest.mark.parametrize("kind", ["ec", "rsa"])
def test_it_signs_in(home, kind):
    device = Device(kind, counts=kind == "rsa")
    assert not home.get("/api/session").json()["passkeys"]
    assert enrol(home, device).status_code == 201
    home.post("/api/logout")
    assert home.get("/api/session").json()["passkeys"] and home.get("/api/passkeys").status_code == 401
    for _ in range(2):
        assert enter(home, device).status_code == 200
    assert home.get("/api/session").json()["user"] == "admin"
    saved, = home.get("/api/passkeys").json()
    assert saved["name"] == "Phone" and saved["used"] and "public" not in saved
    assert home.delete(f"/api/passkeys/{saved['id']}").status_code == 200
    assert enter(home, device).status_code == 403


@pytest.mark.parametrize("wrong", [
    {"origin": "https://evil.example.com"}, {"origin": "https://app.example.com:8443"}, {"origin": "http://app.example.com"},
    {"origin": HOME, "site": "evil.example.com"}, {"flags": 0x01}, {"flags": 0x04}, {"kind": "webauthn.create"}, {"crossOrigin": True},
    {"change": {"signature": encode(b"x" * 70)}}, {"change": {"signature": "%%"}}, {"change": {"client_data": encode(b"[]")}},
    {"change": {"client_data": encode(b"{")}}, {"change": {"device_data": encode(b"short")}}, {"change": {"id": "unknown"}}])
def test_what_is_not_accepted(home, wrong):
    device = Device()
    enrol(home, device)
    home.post("/api/logout")
    reply = enter(home, device, **wrong)
    assert (reply.status_code, reply.json()["code"]) == (403, "wrong_passkey")
    assert home.get("/api/session").json()["user"] is None
    assert enter(home, device).status_code == 200


def test_an_answer_works_once_and_for_what_it_was_asked(home):
    device, other = Device(), Device()
    enrol(home, device)
    answer = device.get(home.post("/api/passkeys/challenge").json()["challenge"])
    assert home.post("/api/passkeys/login", json=answer).status_code == 200
    assert home.post("/api/passkeys/login", json=answer).status_code == 403
    assert home.post("/api/passkeys/login", json=device.get("invented")).status_code == 403
    # A challenge to sign in, which anyone gets, does not add a device.
    challenge = home.post("/api/passkeys/challenge").json()["challenge"]
    assert home.post("/api/passkeys", json=other.create(challenge)).status_code == 403


def test_a_copied_device(home):
    device = Device(counts=True)
    enrol(home, device)
    assert enter(home, device).status_code == 200
    device.counter -= 1
    assert enter(home, device).status_code == 403


@pytest.mark.parametrize("more", [{"origin": "https://192.0.2.1"}, {"origin": "http://app.example.com"},
                                  {"origin": "https://other.example.com"}, {"flags": 0x41}, {"flags": 0x05}])
def test_devices_that_are_not_added(home, more):
    assert enrol(home, Device(), **more).status_code == 403 and home.get("/api/passkeys").json() == []


def test_adding_one_asks_for_everything(home):
    assert home.post("/api/passkeys/start", json={"password": "wrong"}).status_code == 403
    made = home.post("/api/second-factor/start", json={"password": PASSWORD}).json()
    step = int(auth.time.time() // 30)
    assert home.post("/api/second-factor", json={"code": auth.totp(made["secret"], step)}).status_code == 200
    ask = lambda **more: home.post("/api/passkeys/start", json={"password": PASSWORD, **more})  # noqa: E731
    assert ask().json()["code"] == "code_required" and ask(code="000000").status_code == 403
    assert ask(code=auth.totp(made["secret"], step + 1)).status_code == 200


def test_too_many(home):
    device = Device()
    enrol(home, device)
    for _ in range(5):
        enter(home, device, change={"signature": encode(b"x")})
    assert enter(home, device).status_code == 429


def test_challenges_do_not_fill_the_memory(monkeypatch):
    monkeypatch.setattr(passkeys, "WAITING", 10)
    challenges = passkeys.Challenges()
    made = [challenges.new("login") for _ in range(30)]
    assert len(challenges.waiting) == 10 and not challenges.use(made[0], "login") and challenges.use(made[-1], "login")
    old = challenges.new("login")
    challenges.waiting[old] = ("login", 0)
    assert not challenges.use(old, "login") and decode(encode(b"\xff\xfe")) == b"\xff\xfe"
