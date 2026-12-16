"""SQLite: users, hosts, keys and the list of runs. Events and output are files."""
import contextlib
import contextvars
import sqlite3
import threading
import time
from pathlib import Path

# Never edit a migration that has been released: add another one.
MIGRATIONS = [
    """
    CREATE TABLE users (
      id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE COLLATE NOCASE,
      password TEXT NOT NULL, language TEXT NOT NULL DEFAULT 'en', created REAL NOT NULL);
    CREATE TABLE sessions (
      token TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users ON DELETE CASCADE,
      created REAL NOT NULL, used REAL NOT NULL);
    CREATE TABLE keys (
      id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE COLLATE NOCASE,
      public TEXT NOT NULL, private BLOB NOT NULL, created REAL NOT NULL);
    CREATE TABLE hosts (
      id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE COLLATE NOCASE,
      address TEXT NOT NULL, port INTEGER NOT NULL, user TEXT NOT NULL,
      key_id INTEGER NOT NULL REFERENCES keys, sudo_password BLOB, host_key TEXT NOT NULL,
      critical INTEGER NOT NULL, is_self INTEGER NOT NULL, tags TEXT NOT NULL, checks TEXT NOT NULL,
      created REAL NOT NULL,
      status TEXT NOT NULL DEFAULT 'unknown', message TEXT NOT NULL DEFAULT '',
      packages TEXT, checked REAL, updated REAL, reboot INTEGER NOT NULL DEFAULT 0);
    CREATE TABLE runs (
      id TEXT PRIMARY KEY, kind TEXT NOT NULL, user TEXT NOT NULL, status TEXT NOT NULL,
      started REAL NOT NULL, finished REAL, hosts TEXT NOT NULL, counts TEXT NOT NULL DEFAULT '{}');
    CREATE TABLE settings (name TEXT PRIMARY KEY, value TEXT NOT NULL);
    CREATE TABLE audit (
      id INTEGER PRIMARY KEY, time REAL NOT NULL, user TEXT NOT NULL, action TEXT NOT NULL, target TEXT NOT NULL);
    """,
    """
    CREATE TABLE policies (
      id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE COLLATE NOCASE,
      security_only INTEGER NOT NULL DEFAULT 0, exclude TEXT NOT NULL DEFAULT '[]',
      snapshot TEXT NOT NULL DEFAULT 'available', auto_rollback INTEGER NOT NULL DEFAULT 0,
      reboot TEXT NOT NULL DEFAULT 'never');
    INSERT INTO policies (id, name) VALUES (1, 'Default');
    CREATE TABLE integrations (
      id INTEGER PRIMARY KEY, kind TEXT NOT NULL, name TEXT NOT NULL UNIQUE COLLATE NOCASE,
      config TEXT NOT NULL, secret BLOB, created REAL NOT NULL);
    CREATE TABLE snapshots (
      id INTEGER PRIMARY KEY, integration_id INTEGER NOT NULL REFERENCES integrations ON DELETE CASCADE,
      ref TEXT NOT NULL, name TEXT NOT NULL, host_id INTEGER REFERENCES hosts ON DELETE SET NULL,
      run_id TEXT NOT NULL, created REAL NOT NULL, error TEXT NOT NULL DEFAULT '',
      UNIQUE (integration_id, ref, name));
    ALTER TABLE hosts ADD COLUMN policy_id INTEGER REFERENCES policies;
    ALTER TABLE hosts ADD COLUMN integration_id INTEGER REFERENCES integrations;
    ALTER TABLE hosts ADD COLUMN snapshot_ref TEXT NOT NULL DEFAULT '';
    ALTER TABLE hosts ADD COLUMN left_out TEXT NOT NULL DEFAULT '[]';
    ALTER TABLE runs ADD COLUMN snapshot_id INTEGER REFERENCES snapshots ON DELETE SET NULL;
    """,
    """
    CREATE TABLE schedules (
      id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE COLLATE NOCASE, enabled INTEGER NOT NULL,
      kind TEXT NOT NULL, days TEXT NOT NULL, time TEXT NOT NULL, timezone TEXT NOT NULL,
      target TEXT NOT NULL, tag TEXT NOT NULL, hosts TEXT NOT NULL, next REAL NOT NULL,
      last REAL, run_id TEXT, result TEXT NOT NULL DEFAULT '', created REAL NOT NULL);
    CREATE TABLE webhooks (
      id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE COLLATE NOCASE, url BLOB NOT NULL, server TEXT NOT NULL,
      wanted TEXT NOT NULL, language TEXT NOT NULL, sent REAL, error TEXT NOT NULL DEFAULT '', created REAL NOT NULL);
    """,
    """
    CREATE TABLE channels (
      id INTEGER PRIMARY KEY, kind TEXT NOT NULL, name TEXT NOT NULL UNIQUE COLLATE NOCASE,
      config TEXT NOT NULL, secret BLOB, detail TEXT NOT NULL, wanted TEXT NOT NULL, language TEXT NOT NULL,
      sent REAL, error TEXT NOT NULL DEFAULT '', created REAL NOT NULL);
    INSERT INTO channels SELECT id, 'webhook', name, '{}', url, server, wanted, language, sent, error, created FROM webhooks;
    DROP TABLE webhooks;
    """,
    "ALTER TABLE hosts ADD COLUMN backup TEXT NOT NULL DEFAULT '';",
    """
    CREATE TABLE repositories (
      id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE COLLATE NOCASE, url TEXT NOT NULL, branch TEXT NOT NULL,
      login TEXT NOT NULL, secret BLOB, folder TEXT NOT NULL, latest TEXT NOT NULL, approved TEXT,
      playbooks TEXT NOT NULL DEFAULT '[]', checked REAL NOT NULL, error TEXT NOT NULL DEFAULT '', created REAL NOT NULL);
    ALTER TABLE runs ADD COLUMN playbook TEXT;
    """,
    """
    ALTER TABLE repositories ADD COLUMN key_id INTEGER REFERENCES keys;
    ALTER TABLE repositories ADD COLUMN host_key TEXT NOT NULL DEFAULT '';
    ALTER TABLE repositories ADD COLUMN vault BLOB;
    ALTER TABLE repositories ADD COLUMN needs TEXT NOT NULL DEFAULT '[]';
    ALTER TABLE schedules ADD COLUMN repository_id INTEGER REFERENCES repositories;
    ALTER TABLE schedules ADD COLUMN playbook TEXT NOT NULL DEFAULT '';
    ALTER TABLE schedules ADD COLUMN snapshot INTEGER NOT NULL DEFAULT 0;
    """,
    """
    ALTER TABLE users ADD COLUMN totp BLOB;
    ALTER TABLE users ADD COLUMN totp_last INTEGER NOT NULL DEFAULT 0;
    ALTER TABLE users ADD COLUMN recovery TEXT NOT NULL DEFAULT '[]';
    """,
    "ALTER TABLE hosts ADD COLUMN system TEXT NOT NULL DEFAULT 'linux';",
    """
    CREATE TABLE passkeys (
      id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users ON DELETE CASCADE,
      name TEXT NOT NULL, credential TEXT NOT NULL UNIQUE, public BLOB NOT NULL, origin TEXT NOT NULL,
      counter INTEGER NOT NULL, created REAL NOT NULL, used REAL);
    """,
    """
    ALTER TABLE hosts ADD COLUMN os TEXT NOT NULL DEFAULT '{}';
    ALTER TABLE hosts ADD COLUMN icon TEXT NOT NULL DEFAULT '';
    ALTER TABLE policies ADD COLUMN removals TEXT NOT NULL DEFAULT 'allow';
    ALTER TABLE policies ADD COLUMN restart_services INTEGER NOT NULL DEFAULT 1;
    ALTER TABLE policies ADD COLUMN keep_services TEXT NOT NULL DEFAULT '[]';
    ALTER TABLE policies ADD COLUMN clean INTEGER NOT NULL DEFAULT 0;
    ALTER TABLE policies ADD COLUMN min_free_mb INTEGER NOT NULL DEFAULT 500;
    ALTER TABLE policies ADD COLUMN check_seconds INTEGER NOT NULL DEFAULT 25;
    ALTER TABLE schedules ADD COLUMN weeks TEXT NOT NULL DEFAULT '[]';
    ALTER TABLE schedules ADD COLUMN until TEXT NOT NULL DEFAULT '';
    ALTER TABLE schedules ADD COLUMN without TEXT NOT NULL DEFAULT '';
    ALTER TABLE schedules ADD COLUMN parallel INTEGER;
    ALTER TABLE schedules ADD COLUMN max_failures INTEGER;
    """,
    """
    ALTER TABLE snapshots ADD COLUMN keep INTEGER NOT NULL DEFAULT 0;
    ALTER TABLE snapshots ADD COLUMN note TEXT NOT NULL DEFAULT '';
    ALTER TABLE policies ADD COLUMN snapshot_days INTEGER;
    ALTER TABLE policies ADD COLUMN snapshot_max INTEGER NOT NULL DEFAULT 0;
    ALTER TABLE hosts ADD COLUMN often_off INTEGER NOT NULL DEFAULT 0;
    ALTER TABLE hosts ADD COLUMN waiting TEXT NOT NULL DEFAULT '';
    ALTER TABLE runs ADD COLUMN seen INTEGER NOT NULL DEFAULT 0;
    UPDATE runs SET seen = 1;
    CREATE TABLE history (
      host_id INTEGER NOT NULL REFERENCES hosts ON DELETE CASCADE, run_id TEXT NOT NULL, time REAL NOT NULL,
      kind TEXT NOT NULL, status TEXT NOT NULL, message TEXT NOT NULL, packages TEXT NOT NULL,
      PRIMARY KEY (host_id, run_id));
    """,
    """
    ALTER TABLE history ADD COLUMN seconds REAL;
    CREATE INDEX history_time ON history (time);
    CREATE TABLE exposure (
      host_id INTEGER NOT NULL REFERENCES hosts ON DELETE CASCADE, name TEXT NOT NULL, found REAL NOT NULL,
      installed REAL, run_id TEXT NOT NULL DEFAULT '', PRIMARY KEY (host_id, name, found));
    """,
    """
    CREATE TABLE changes (
      system TEXT NOT NULL, name TEXT NOT NULL, current TEXT NOT NULL, candidate TEXT NOT NULL, text TEXT NOT NULL,
      cves TEXT NOT NULL, severity TEXT NOT NULL, time REAL NOT NULL, PRIMARY KEY (system, name, current, candidate));
    CREATE TABLE cves (
      id TEXT PRIMARY KEY, score REAL, summary TEXT NOT NULL DEFAULT '', epss REAL, exploited INTEGER NOT NULL DEFAULT 0,
      looked REAL NOT NULL DEFAULT 0, told INTEGER NOT NULL DEFAULT 0);
    ALTER TABLE hosts ADD COLUMN risk TEXT NOT NULL DEFAULT '{}';
    ALTER TABLE hosts ADD COLUMN vitals TEXT NOT NULL DEFAULT '{}';
    ALTER TABLE hosts ADD COLUMN depends TEXT NOT NULL DEFAULT '[]';
    ALTER TABLE policies ADD COLUMN hours TEXT NOT NULL DEFAULT '';
    ALTER TABLE schedules ADD COLUMN waves TEXT NOT NULL DEFAULT '[]';
    ALTER TABLE schedules ADD COLUMN progress TEXT NOT NULL DEFAULT '';
    """,
    """
    ALTER TABLE users ADD COLUMN role TEXT NOT NULL DEFAULT 'admin';
    ALTER TABLE users ADD COLUMN tags TEXT NOT NULL DEFAULT '[]';
    ALTER TABLE users ADD COLUMN disabled INTEGER NOT NULL DEFAULT 0;
    ALTER TABLE users ADD COLUMN sso TEXT NOT NULL DEFAULT '';
    ALTER TABLE users ADD COLUMN seen REAL;
    UPDATE users SET seen = (SELECT max(created) FROM sessions WHERE user_id = users.id);
    ALTER TABLE users ADD COLUMN invite TEXT NOT NULL DEFAULT '';
    ALTER TABLE users ADD COLUMN invite_until REAL NOT NULL DEFAULT 0;
    CREATE UNIQUE INDEX users_sso ON users (sso) WHERE sso != '';
    ALTER TABLE sessions ADD COLUMN strong INTEGER NOT NULL DEFAULT 0;
    UPDATE sessions SET strong = 1 WHERE user_id IN (SELECT id FROM users WHERE totp IS NOT NULL);
    ALTER TABLE audit ADD COLUMN address TEXT NOT NULL DEFAULT '';
    CREATE TABLE api_keys (
      id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE COLLATE NOCASE, digest TEXT NOT NULL UNIQUE, start TEXT NOT NULL,
      role TEXT NOT NULL, tags TEXT NOT NULL, created REAL NOT NULL, created_by TEXT NOT NULL, expires REAL, used REAL);
    """,
    """
    ALTER TABLE repositories ADD COLUMN recipe TEXT NOT NULL DEFAULT '';
    ALTER TABLE repositories ADD COLUMN secrets BLOB;
    """,
]


KEPT = 2             # copies from before a change of version
AUDITED = 100_000     # entries: anyone can fail to sign in


# From where each request comes, for what is written down while it is served.
ADDRESS = contextvars.ContextVar("address", default="")


class Database:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.thread = None
        self.open()

    def open(self):
        self.path.touch(mode=0o600)
        self.connection = sqlite3.connect(self.path, isolation_level=None, check_same_thread=False)
        self.connection.row_factory = sqlite3.Row
        self.connection.execute("PRAGMA journal_mode=WAL")
        self.connection.execute("PRAGMA foreign_keys=ON")
        self.migrate()

    def migrate(self):
        version = self.one("PRAGMA user_version")["user_version"]
        if version > len(MIGRATIONS):
            raise RuntimeError("The database belongs to a newer version of the application.")
        if 0 < version < len(MIGRATIONS):
            copy = self.path.with_name(f"{self.path.name}.v{version}-{int(time.time())}.bak")
            copy.touch(mode=0o600)
            # They keep what was deleted since, so only the last ones stay.
            for old in sorted(self.path.parent.glob(f"{self.path.name}.v*.bak"), key=lambda p: p.stat().st_mtime)[:-KEPT]:
                old.unlink()
            with contextlib.closing(sqlite3.connect(copy)) as backup:
                self.connection.backup(backup)
        for number, script in enumerate(MIGRATIONS[version:], version + 1):
            self.connection.executescript(f"BEGIN; {script} PRAGMA user_version={number}; COMMIT;")

    def _execute(self, query, args):
        # Created in one thread and then used in another, but never in two at once.
        # Sharing it gives wrong answers without any error, so it is checked here.
        self.thread = self.thread or threading.get_ident()
        if threading.get_ident() != self.thread:
            raise RuntimeError("The database was used from another thread.")
        return self.connection.execute(query, args)

    def start_serving(self):
        self.thread = threading.get_ident()

    def all(self, query, *args):
        return [dict(row) for row in self._execute(query, args)]

    def one(self, query, *args):
        row = self._execute(query, args).fetchone()
        return dict(row) if row else None

    def run(self, query, *args):
        return self._execute(query, args)

    def insert(self, table, **values):
        columns = ", ".join(values)
        marks = ", ".join("?" * len(values))
        return self.run(f"INSERT INTO {table} ({columns}) VALUES ({marks})", *values.values()).lastrowid

    def update(self, table, row_id, **values):
        assigned = ", ".join(f"{name} = ?" for name in values)
        return self.run(f"UPDATE {table} SET {assigned} WHERE id = ?", *values.values(), row_id).rowcount

    def audit(self, user, action, target=""):
        number = self.insert("audit", time=time.time(), user=user, action=action, target=target, address=ADDRESS.get())
        self.run("DELETE FROM audit WHERE id <= ?", number - AUDITED)

    def close(self):
        self.connection.close()

    def replace(self, path):
        """Go on with the database of a copy."""
        self.close()
        for end in ("-wal", "-shm"):
            self.path.with_name(self.path.name + end).unlink(missing_ok=True)
        self.path.write_bytes(Path(path).read_bytes())
        self.open()
