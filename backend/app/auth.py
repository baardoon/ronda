"""Users, sessions and the limit of attempts."""
import hashlib
import hmac
import secrets
import time

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

IDLE = 24 * 3600
MAX_AGE = 7 * 24 * 3600
MIN_PASSWORD = 10

hasher = PasswordHasher()
# Verified when the user does not exist, so both cases take the same time.
NOBODY = hasher.hash(secrets.token_hex(16))


def check_password(stored, password):
    try:
        return hasher.verify(stored or NOBODY, password) and stored is not None
    except (VerificationError, InvalidHashError):
        return False


def _digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


class Sessions:
    """Only a hash of each token is stored: reading the database does not open a session."""

    def __init__(self, db):
        self.db = db

    def open(self, user_id):
        now, token = time.time(), secrets.token_urlsafe(32)
        self.db.run("DELETE FROM sessions WHERE created < ? OR used < ?", now - MAX_AGE, now - IDLE)
        self.db.insert("sessions", token=_digest(token), user_id=user_id, created=now, used=now)
        return token

    def user(self, token):
        now = time.time()
        row = token and self.db.one(
            "SELECT users.*, used FROM sessions JOIN users ON users.id = user_id"
            " WHERE token = ? AND sessions.created > ? AND used > ?", _digest(token), now - MAX_AGE, now - IDLE)
        if row and now - row["used"] > 60:
            self.db.run("UPDATE sessions SET used = ? WHERE token = ?", now, _digest(token))
        return row

    def close(self, token):
        self.db.run("DELETE FROM sessions WHERE token = ?", _digest(token or ""))

    def close_all(self, user_id):
        self.db.run("DELETE FROM sessions WHERE user_id = ?", user_id)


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
        if len(self.failures) > 10_000:  # somebody is inventing names
            self.failures.clear()
        self.failures.setdefault(key, []).append(time.monotonic())


class SetupCode:
    """Shown only in the log, so the first visitor must be who installed this."""

    def __init__(self):
        self.value = "-".join(secrets.token_hex(2) for _ in range(4))

    def matches(self, text):
        return hmac.compare_digest(text.strip().lower().encode(), self.value.encode())
