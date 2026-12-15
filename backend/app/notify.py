"""Messages to other services when something ends, through webhooks."""
import asyncio
import http.client
import json
import logging
import ssl
import time
from urllib.parse import urlsplit

from .errors import UserError

log = logging.getLogger("uvicorn.error")
WHEN = ("problems", "changes", "always")
LISTED = 20
TEXTS = {
    "en": {
        "search": "Search for updates", "update": "Update", "rollback": "Go back to snapshot",
        "problems": "{0} of {1} hosts with problems", "pending": "{0} packages pending on {1} hosts",
        "changed": "{0} of {1} hosts updated", "ok": "finished, {0} hosts", "more": "and {0} more",
        "unfinished": "it did not finish", "by": "Started by: {0}", "test": "Test message: it works.", "not_started": "{0} did not start",
        "missed": "The application was off at that time.", "busy": "All its hosts were in another run.",
        "no_hosts": "It has no hosts.", "error": "Internal error: see the log of the application.",
    },
    "es": {
        "search": "Buscar actualizaciones", "update": "Actualizar", "rollback": "Volver al snapshot",
        "problems": "{0} de {1} equipos con problemas", "pending": "{0} paquetes pendientes en {1} equipos",
        "changed": "{0} de {1} equipos actualizados", "ok": "terminado, {0} equipos", "more": "y {0} más",
        "unfinished": "no ha terminado", "by": "Iniciado por: {0}", "test": "Mensaje de prueba: funciona.", "not_started": "{0} no se ha iniciado",
        "missed": "La aplicación estaba apagada a esa hora.", "busy": "Todos sus equipos estaban en otra ejecución.",
        "no_hosts": "No tiene equipos.", "error": "Error interno: mira el registro de la aplicación.",
    },
}


def valid_url(url):
    try:
        parts = urlsplit(url)
        return parts.scheme in ("http", "https") and bool(parts.hostname) and parts.port != 0 \
            and not parts.username and url.isascii() and url.isprintable() and " " not in url
    except ValueError:
        return False


def send(url, payload, timeout=10):
    """Redirects are not followed, and no error includes the address: it is often a secret."""
    parts = urlsplit(url)
    kind = http.client.HTTPSConnection if parts.scheme == "https" else http.client.HTTPConnection
    connection = kind(parts.hostname, parts.port, timeout=timeout)
    try:
        path = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
        connection.request("POST", path, json.dumps(payload).encode(), {"Content-Type": "application/json"})
        status = connection.getresponse().status
    except ssl.SSLCertVerificationError:
        raise UserError("The certificate of the server is not valid.") from None
    except (OSError, http.client.HTTPException) as error:
        raise UserError(f"The server does not answer ({type(error).__name__}).") from None
    finally:
        connection.close()
    if not 200 <= status < 300:
        raise UserError(f"The server answered {status}.")


def describe(state, kind, user, language):
    """What happened, as (importance, title, lines)."""
    text, hosts = TEXTS[language], list(state.hosts.values())
    bad = [h for h in hosts if h.status in ("failed", "interrupted", "reverted")]
    pending = {h.name: len(h.steps["search"].data.get("packages", [])) for h in hosts if "search" in h.steps}
    pending = {name: count for name, count in pending.items() if count}
    changed = [h for h in hosts if h.status == "changed"]
    if bad:
        level, summary = "problems", text["problems"].format(len(bad), len(hosts))
        lines = [f"{h.name}: {h.message or h.status}" for h in bad]
    elif state.status != "ok":
        level, summary, lines = "problems", text["unfinished"], []
    elif kind == "search" and pending:
        level, summary = "changes", text["pending"].format(sum(pending.values()), len(pending))
        lines = [f"{name}: {count}" for name, count in pending.items()]
    elif changed and kind != "search":
        level, summary = "changes", text["changed"].format(len(changed), len(hosts))
        lines = [h.name for h in changed]
    else:
        level, summary, lines = "always", text["ok"].format(len(hosts)), []
    if len(lines) > LISTED:
        lines = [*lines[:LISTED], text["more"].format(len(lines) - LISTED)]
    return level, f"{text[kind]}: {summary}", [*lines, text["by"].format(user.removeprefix("schedule:"))]


class Notifier:
    waits = (0, 5, 30)   # seconds before each attempt

    def __init__(self, db, vault, project, tasks):
        self.db, self.vault, self.project, self.tasks = db, vault, project, tasks

    def payload(self, event, title, lines, **more):
        """Chat services read one of these names each and ignore the rest."""
        title = f"{self.project}: {title}"
        message = "\n".join(lines)
        whole = f"{title}\n{message}"[:1900]   # the shortest limit among them is 2000
        return {"event": event, "title": title, "message": message[:1900], "text": whole, "content": whole, **more}

    def finished(self, state, kind, user):
        def build(language):
            level, title, lines = describe(state, kind, user, language)
            return level, self.payload("run_finished", title, lines, run={
                "id": state.id, "kind": kind, "status": state.status, "user": user,
                "hosts": {h.name: h.status for h in state.hosts.values()}})
        self._queue(build)

    def not_started(self, name, reason):
        def build(language):
            text = TEXTS[language]
            return "problems", self.payload("schedule_not_started", text["not_started"].format(name),
                                            [text.get(reason, reason)], schedule=name)
        self._queue(build)

    def _queue(self, build):
        for hook in self.db.all("SELECT * FROM webhooks"):
            level, payload = build(hook["language"])
            if WHEN.index(hook["wanted"]) >= WHEN.index(level):
                task = asyncio.create_task(self._deliver(hook, payload))
                self.tasks.add(task)
                task.add_done_callback(self.tasks.discard)

    async def _deliver(self, hook, payload):
        error = ""
        for wait in self.waits:
            await asyncio.sleep(wait)
            try:
                await asyncio.to_thread(send, self.vault.decrypt(hook["url"]), payload)
                error = ""
                break
            except UserError as problem:
                error = str(problem)
            except Exception as problem:
                error = type(problem).__name__
        if error:
            log.warning("Could not send the notification %s: %s", hook["name"], error)
        self.db.update("webhooks", hook["id"], error=error, sent=time.time())

    async def test(self, hook):
        payload = self.payload("test", hook["name"], [TEXTS[hook["language"]]["test"]])
        await asyncio.to_thread(send, self.vault.decrypt(hook["url"]), payload)
        self.db.update("webhooks", hook["id"], error="", sent=time.time())
