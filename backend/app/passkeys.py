"""Passkeys (WebAuthn): signing in with the fingerprint, the face or the PIN of a device.

What the maker of the device certifies is not asked for, so there is nothing of it to read:
the public key is taken as the browser gives it, from a person who has already signed in."""
import base64
import binascii
import hashlib
import hmac
import ipaddress
import json
import secrets
import time
from urllib.parse import urlsplit

from cryptography.exceptions import InvalidSignature, UnsupportedAlgorithm
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, padding, rsa

LIFE = 300            # seconds to touch the sensor
WAITING = 5000        # anyone can ask for a challenge
PRESENT, VERIFIED, WITH_KEY = 1, 4, 64
ALGORITHMS = [-7, -257]   # ES256, and RS256 for Windows Hello


class Rejected(Exception):
    pass


def encode(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def decode(text):
    try:
        return base64.b64decode(text + "=" * (-len(text) % 4), altchars=b"-_", validate=True)
    except (binascii.Error, ValueError):
        raise Rejected("not base64") from None


class Challenges:
    """Each one works once, for one purpose. In memory: a restart forgets them."""

    def __init__(self):
        self.waiting = {}

    def new(self, purpose):
        now = time.monotonic()
        for old in [c for c, (_, until) in self.waiting.items() if until < now]:
            del self.waiting[old]
        while len(self.waiting) >= WAITING:
            del self.waiting[next(iter(self.waiting))]
        challenge = encode(secrets.token_bytes(32))
        self.waiting[challenge] = (purpose, now + LIFE)
        return challenge

    def use(self, challenge, purpose):
        saved = self.waiting.pop(challenge, None)
        return bool(saved) and saved[0] == purpose and saved[1] >= time.monotonic()


def site(origin):
    """The name passkeys belong to. Browsers only give them to a name, and over HTTPS."""
    url = urlsplit(origin)
    name = url.hostname or ""
    try:
        ipaddress.ip_address(name)
        raise Rejected("an address is not a name")
    except ValueError:
        pass
    if not name or url.scheme != "https" and not (url.scheme == "http" and name == "localhost"):
        raise Rejected("not over HTTPS")
    return name


def _client(raw, kind, challenges, purpose):
    """Where the browser says it was, after checking that it answers to us."""
    try:
        data = json.loads(raw)
        answered, origin, seen = data["challenge"], data["origin"], data["type"]
        if not all(isinstance(x, str) for x in (answered, origin, seen)):
            raise TypeError
    except (ValueError, KeyError, TypeError):
        raise Rejected("not readable") from None
    if not challenges.use(answered, purpose) or seen != kind or data.get("crossOrigin"):
        raise Rejected("not an answer to us")
    return origin


def _device(raw, origin):
    """The counter, after checking the site and that the device recognised the person."""
    if len(raw) < 37 or not hmac.compare_digest(raw[:32], hashlib.sha256(site(origin).encode()).digest()):
        raise Rejected("for another site")
    if raw[32] & PRESENT == 0 or raw[32] & VERIFIED == 0:
        raise Rejected("the person was not verified")
    return int.from_bytes(raw[33:37])


def register(challenges, purpose, name, client_data, device_data, public):
    """What to keep of a new one. `name` is how this site was asked for."""
    origin = _client(client_data, "webauthn.create", challenges, purpose)
    counter = _device(device_data, origin)
    if site(origin) != name:
        raise Rejected("for another site")
    size = int.from_bytes(device_data[53:55])
    credential = device_data[55:55 + size]
    if device_data[32] & WITH_KEY == 0 or not 16 <= size <= 1023 or len(credential) != size:
        raise Rejected("no key")
    _load(public)
    return {"credential": encode(credential), "public": public, "origin": origin, "counter": counter}


def _load(public):
    try:
        key = serialization.load_der_public_key(public)
    except (ValueError, UnsupportedAlgorithm):
        raise Rejected("not a key") from None
    if isinstance(key, ec.EllipticCurvePublicKey) and isinstance(key.curve, ec.SECP256R1) or \
            isinstance(key, rsa.RSAPublicKey) and 2048 <= key.key_size <= 4096:
        return key
    raise Rejected("a kind of key that is not used")


def verify(challenges, purpose, saved, client_data, device_data, signature):
    """The new counter. `saved` is what register() gave."""
    origin = _client(client_data, "webauthn.get", challenges, purpose)
    if origin != saved["origin"]:
        raise Rejected("for another site")
    counter = _device(device_data, origin)
    key, signed = _load(saved["public"]), device_data + hashlib.sha256(client_data).digest()
    try:
        if isinstance(key, rsa.RSAPublicKey):
            key.verify(signature, signed, padding.PKCS1v15(), hashes.SHA256())
        else:
            key.verify(signature, signed, ec.ECDSA(hashes.SHA256()))
    except InvalidSignature:
        raise Rejected("wrong signature") from None
    # Many devices always say 0. One that counts and goes backwards has been copied.
    if (counter or saved["counter"]) and counter <= saved["counter"]:
        raise Rejected("the counter went backwards")
    return counter
