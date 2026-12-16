"""A copy of this application in one file: its data and the key that opens it.

It can enter every host, so it is always encrypted with a password of the person who makes it.
"""
import contextlib
import io
import os
import shutil
import sqlite3
import tarfile
import tempfile
from base64 import urlsafe_b64encode
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

from .db import MIGRATIONS
from .errors import UserError

MAGIC = b"update-tool-copy-1\n"
SALT = 16
LIMIT = 100_000_000      # bytes of the file: it is handled in memory
FOLDER = "repositories"


def _cipher(password, salt):
    return Fernet(urlsafe_b64encode(Scrypt(salt=salt, length=32, n=2**16, r=8, p=1).derive(password.encode())))


def make(data_dir, key_path, password):
    """Blocking. It uses its own connection to the database, so it can run in another thread."""
    data_dir = Path(data_dir)
    with tempfile.TemporaryDirectory(prefix="copy-") as folder:
        copy = Path(folder) / "app.db"
        with contextlib.closing(sqlite3.connect(data_dir / "app.db")) as source, \
                contextlib.closing(sqlite3.connect(copy, isolation_level=None)) as target:
            source.backup(target)
            # The output of the runs is not copied, and nobody stays signed in.
            target.executescript("PRAGMA journal_mode=DELETE; DELETE FROM sessions; DELETE FROM runs; VACUUM;")
        packed = io.BytesIO()
        with tarfile.open(fileobj=packed, mode="w:gz") as tar:
            tar.add(copy, "app.db")
            tar.add(key_path, "master.key")
            if (data_dir / FOLDER).is_dir():
                tar.add(data_dir / FOLDER, FOLDER)
    salt = os.urandom(SALT)
    made = MAGIC + salt + _cipher(password, salt).encrypt(packed.getvalue())
    if len(made) > LIMIT:
        raise UserError("The copy is too large: remove playbook repositories that are not used.")
    return made


def unpack(data, password, folder):
    """Blocking. Everything is checked here, before anything is replaced."""
    start = len(MAGIC) + SALT
    if not data.startswith(MAGIC):
        raise UserError("That file is not a copy of this application.")
    try:
        packed = _cipher(password, data[len(MAGIC):start]).decrypt(data[start:])
    except InvalidToken:
        raise UserError("The password of the copy is wrong, or the file is damaged.") from None
    try:
        with tarfile.open(fileobj=io.BytesIO(packed), mode="r:gz") as tar:
            tar.extractall(folder, filter="data")
        with contextlib.closing(sqlite3.connect(Path(folder) / "app.db")) as db:
            version = db.execute("PRAGMA user_version").fetchone()[0]
            sound = db.execute("PRAGMA quick_check").fetchone()[0] == "ok"
            sealed = db.execute("SELECT private FROM keys LIMIT 1").fetchone()
            has_user = db.execute("SELECT 1 FROM users").fetchone()
        opener = Fernet((Path(folder) / "master.key").read_bytes().strip())
        if sealed:
            opener.decrypt(sealed[0])
    except (tarfile.TarError, sqlite3.Error, OSError, ValueError, InvalidToken):
        raise UserError("The password of the copy is wrong, or the file is damaged.") from None
    if not sound or not has_user:
        raise UserError("The password of the copy is wrong, or the file is damaged.")
    if version > len(MIGRATIONS):
        raise UserError("The copy was made by a newer version: install that one first.")


def install(folder, data_dir, db, vault):
    """In place of an application that has not been used yet."""
    folder, data_dir = Path(folder), Path(data_dir)
    vault.replace((folder / "master.key").read_bytes())   # first: it may not be possible to write it
    shutil.rmtree(data_dir / FOLDER, ignore_errors=True)
    if (folder / FOLDER).is_dir():
        shutil.copytree(folder / FOLDER, data_dir / FOLDER, symlinks=True)
    db.replace(folder / "app.db")
