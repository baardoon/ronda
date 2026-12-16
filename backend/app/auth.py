"""Users, sessions, the second factor and the limit of attempts."""
import asyncio
import base64
import hashlib
import hmac
import json
import secrets
import struct
import time
from urllib.parse import quote

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

IDLE = 24 * 3600
MAX_AGE = 7 * 24 * 3600
MAX_AGE_SSO = 12 * 3600      # so that who leaves the company does not stay here
INVITED = 3 * 24 * 3600
MIN_PASSWORD = 10

hasher = PasswordHasher()
# Verified when the user does not exist, so both cases take the same time.
NOBODY = hasher.hash(secrets.token_hex(16))


def check_password(stored, password):
    stored = stored if stored and stored.startswith("$") else None      # nobody has chosen one yet, or it is elsewhere
    try:
        return hasher.verify(stored or NOBODY, password) and stored is not None
    except (VerificationError, InvalidHashError):
        return False


# Each check takes 64 MB of memory on purpose: many at once must wait, not add up.
_checking = asyncio.Semaphore(2)


async def slow(function, *args):
    async with _checking:
        return await asyncio.to_thread(function, *args)


def _digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


class Sessions:
    """Only a hash of each token is stored: reading the database does not open a session."""

    def __init__(self, db):
        self.db = db

    def open(self, user_id, strong=False):
        now, token = time.time(), secrets.token_urlsafe(32)
        self.db.run("DELETE FROM sessions WHERE created < ? OR used < ?", now - MAX_AGE, now - IDLE)
        self.db.insert("sessions", token=_digest(token), user_id=user_id, created=now, used=now, strong=int(strong))
        self.db.run("UPDATE users SET seen = ? WHERE id = ?", now, user_id)
        return token

    def user(self, token):
        now = time.time()
        row = token and self.db.one(
            "SELECT users.*, used, strong, sessions.created AS since FROM sessions JOIN users ON users.id = user_id"
            " WHERE token = ? AND sessions.created > ? AND used > ? AND disabled = 0", _digest(token), now - MAX_AGE, now - IDLE)
        if row and row["sso"] and row["since"] < now - MAX_AGE_SSO:
            return None
        if row and now - row["used"] > 60:
            self.db.run("UPDATE sessions SET used = ? WHERE token = ?", now, _digest(token))
        return row

    def close(self, token):
        self.db.run("DELETE FROM sessions WHERE token = ?", _digest(token or ""))

    def close_all(self, user_id):
        self.db.run("DELETE FROM sessions WHERE user_id = ?", user_id)


def invitation():
    """To choose a password without anyone else knowing it. Only its hash is kept."""
    token = secrets.token_urlsafe(32)
    return token, _digest(token), time.time() + INVITED


def invited(db, token):
    return db.one("SELECT * FROM users WHERE invite = ? AND invite_until > ? AND disabled = 0 AND sso = ''", _digest(token), time.time())


class Attempts:
    """Failures allowed per key in a period. In memory: a restart clears it."""

    def __init__(self, limit=5, period=300):
        self.limit, self.period, self.failures = limit, period, {}

    def blocked(self, key):
        recent = [t for t in self.failures.get(key, []) if t > time.monotonic() - self.period]
        if recent:
            self.failures[key] = recent
        else:
            self.failures.pop(key, None)
        return len(recent) >= self.limit

    def failed(self, key):
        if len(self.failures) > 10_000:  # somebody is inventing names: forget what no longer counts, then the oldest
            for old in list(self.failures):
                self.blocked(old)
            while len(self.failures) > 10_000:
                del self.failures[next(iter(self.failures))]
        self.failures.setdefault(key, []).append(time.monotonic())


# The second factor: codes of an application of the phone (TOTP, RFC 6238).

STEP = 30


def new_secret():
    return base64.b32encode(secrets.token_bytes(20)).decode()


def totp(secret, step):
    digest = hmac.digest(base64.b32decode(secret), struct.pack(">Q", step), "sha1")
    start = digest[-1] & 15
    return f"{(int.from_bytes(digest[start:start + 4]) & 0x7FFFFFFF) % 1_000_000:06}"


def check_totp(secret, code, last=0, now=None):
    """The step of the code, or None. A clock half a minute off is fine; using a code twice is not."""
    current, found = int((now or time.time()) // STEP), None
    for step in (current - 1, current, current + 1):
        if hmac.compare_digest(totp(secret, step).encode(), code.encode()) and step > last:
            found = step
    return found


def totp_uri(project, user, secret):
    return f"otpauth://totp/{quote(f'{project}:{user}')}?secret={secret}&issuer={quote(project)}"


def recovery_codes():
    """For the day the phone is lost. Each works once; only their hashes are kept."""
    codes = [f"{secrets.token_hex(3)}-{secrets.token_hex(3)}" for _ in range(8)]
    return codes, json.dumps([_digest(code) for code in codes])


def use_recovery_code(saved, code):
    """The codes left, or None if it is not one of them."""
    codes, used = json.loads(saved), _digest(code.strip().lower())
    return json.dumps([c for c in codes if c != used]) if used in codes else None


class SetupCode:
    """Shown only in the log, so the first visitor must be who installed this."""

    def __init__(self):
        self.value = "-".join(secrets.token_hex(2) for _ in range(4))

    def matches(self, text):
        return hmac.compare_digest(text.strip().lower().encode(), self.value.encode())
