"""Encryption of the secrets kept in the database, with a key that is not in it."""
import os
from pathlib import Path

from cryptography.exceptions import UnsupportedAlgorithm
from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import serialization as ser
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from .errors import UserError


class Vault:
    def __init__(self, path, may_create):
        """`may_create`: only when there is nothing encrypted yet. A lost key must be
        noticed, not replaced by a new one that opens nothing."""
        self.path = path = Path(path)
        if not path.exists():
            if not may_create:
                raise UserError(f"The master key is missing: {path}. Without it, the saved keys cannot be read.")
            path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            with open(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as f:
                f.write(Fernet.generate_key() + b"\n")
        try:
            self.fernet = Fernet(path.read_bytes().strip())
        except ValueError:
            raise UserError(f"{path} is not a valid master key.") from None

    def replace(self, key):
        """The one of a copy that is being restored."""
        fernet = Fernet(key.strip())
        try:
            self.path.write_bytes(key)
        except OSError as error:
            raise UserError(f"The master key cannot be written: {error.strerror}.") from None
        self.fernet = fernet

    def encrypt(self, text):
        return self.fernet.encrypt(text.encode()) if text else None

    def decrypt(self, data):
        try:
            return self.fernet.decrypt(data).decode() if data else ""
        except InvalidToken:
            raise UserError("The master key is not the one that encrypted the saved keys.") from None


def _export(key, comment):
    private = key.private_bytes(ser.Encoding.PEM, ser.PrivateFormat.OpenSSH, ser.NoEncryption()).decode()
    public = key.public_key().public_bytes(ser.Encoding.OpenSSH, ser.PublicFormat.OpenSSH).decode()
    return private, f"{public} {comment}"


def generate_key(comment):
    return _export(Ed25519PrivateKey.generate(), comment)


def import_key(text, passphrase, comment):
    """Accepts OpenSSH and PEM keys. The passphrase is used once and not kept."""
    data, secret = text.strip().encode() + b"\n", passphrase.encode() or None
    load = ser.load_ssh_private_key if b"OPENSSH PRIVATE KEY" in data else ser.load_pem_private_key
    try:
        return _export(load(data, secret), comment)
    except (ValueError, TypeError, UnsupportedAlgorithm, AttributeError):
        raise UserError("The private key is not valid, or the passphrase is wrong.") from None
