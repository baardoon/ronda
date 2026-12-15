"""Messages when something ends: what they say and who wants them."""
import asyncio
import json
import logging
import time

from .channels import CHANNELS
from .errors import UserError
from .messages import translate

log = logging.getLogger("uvicorn.error")
WHEN = ("problems", "changes", "always")
LISTED = 20
TEXTS = {
    "en": {
        "search": "Search for updates", "update": "Update", "rollback": "Go back to snapshot",
        "problems": "{0} of {1} hosts with problems", "pending": "{0} packages pending on {1} hosts",
        "changed": "{0} of {1} hosts updated", "altered": "changes on {0} of {1} hosts", "ok": "finished, {0} hosts", "more": "and {0} more",
        "unfinished": "it did not finish", "by": "Started by: {0}", "test": "Test message: it works.", "not_started": "{0} did not start",
        "missed": "The application was off at that time.", "busy": "All its hosts were in another run.",
        "no_hosts": "It has no hosts.", "error": "Internal error: see the log of the application.",
        "new_version": "version {0} is available", "updated": "updated to version {0}", "update_failed": "could not be updated to version {0}",
    },
    "es": {
        "search": "Buscar actualizaciones", "update": "Actualizar", "rollback": "Volver al snapshot",
        "problems": "{0} de {1} equipos con problemas", "pending": "{0} paquetes pendientes en {1} equipos",
        "changed": "{0} de {1} equipos actualizados", "altered": "cambios en {0} de {1} equipos", "ok": "terminado, {0} equipos", "more": "y {0} más",
        "unfinished": "no ha terminado", "by": "Iniciado por: {0}", "test": "Mensaje de prueba: funciona.", "not_started": "{0} no se ha iniciado",
        "missed": "La aplicación estaba apagada a esa hora.", "busy": "Todos sus equipos estaban en otra ejecución.",
        "no_hosts": "No tiene equipos.", "error": "Error interno: mira el registro de la aplicación.",
        "new_version": "está disponible la versión {0}", "updated": "actualizada a la versión {0}", "update_failed": "no se ha podido actualizar a la versión {0}",
    },
    "fr": {
        "search": "Rechercher des mises à jour", "update": "Mettre à jour", "rollback": "Revenir au snapshot",
        "problems": "{0} machines sur {1} avec des problèmes", "pending": "{0} paquets en attente sur {1} machines",
        "changed": "{0} machines sur {1} mises à jour", "altered": "changements sur {0} machines sur {1}", "ok": "terminé, {0} machines", "more": "et {0} de plus",
        "unfinished": "n'est pas allé au bout", "by": "Lancé par : {0}", "test": "Message de test : cela fonctionne.", "not_started": "{0} n'a pas démarré",
        "missed": "L'application était arrêtée à cette heure-là.", "busy": "Toutes ses machines étaient dans une autre exécution.",
        "no_hosts": "Aucune machine.", "error": "Erreur interne : voir le journal de l'application.",
        "new_version": "la version {0} est disponible", "updated": "mise à jour vers la version {0}", "update_failed": "la mise à jour vers la version {0} a échoué",
    },
}


def describe(state, kind, user, language):
    """What happened, as (importance, title, lines)."""
    text, hosts = TEXTS[language], list(state.hosts.values())
    bad = [h for h in hosts if h.status in ("failed", "interrupted", "reverted")]
    pending = {h.name: len(h.steps["search"].data.get("packages", [])) for h in hosts if "search" in h.steps}
    pending = {name: count for name, count in pending.items() if count}
    changed = [h for h in hosts if h.status == "changed"]
    if bad:
        level, summary = "problems", text["problems"].format(len(bad), len(hosts))
        lines = [f"{h.name}: {translate(h.message or h.status, language)}" for h in bad]
    elif state.status != "ok":
        level, summary, lines = "problems", text["unfinished"], []
    elif kind == "search" and pending:
        level, summary = "changes", text["pending"].format(sum(pending.values()), len(pending))
        lines = [f"{name}: {count}" for name, count in pending.items()]
    elif changed and kind != "search":
        level, summary = "changes", text["altered" if kind == "playbook" else "changed"].format(len(changed), len(hosts))
        lines = [h.name for h in changed]
    else:
        level, summary, lines = "always", text["ok"].format(len(hosts)), []
    if len(lines) > LISTED:
        lines = [*lines[:LISTED], text["more"].format(len(lines) - LISTED)]
    what = f"Playbook {state.settings['playbook']}" if kind == "playbook" else text[kind]
    return level, f"{what}: {summary}", [*lines, text["by"].format(user.removeprefix("schedule:"))]


class Notifier:
    waits = (0, 5, 30)   # seconds before each attempt

    def __init__(self, db, vault, project, tasks):
        self.db, self.vault, self.project, self.tasks = db, vault, project, tasks

    def payload(self, event, title, lines, problem=False, **more):
        """Chat services read one of these names each and ignore the rest."""
        title = f"{self.project}: {title}"
        message = "\n".join(lines)
        whole = f"{title}\n{message}"[:1900]   # the shortest limit among them is 2000
        return {"event": event, "title": title, "message": message[:1900], "text": whole, "content": whole,
                "problem": problem, **more}

    def finished(self, state, kind, user):
        def build(language):
            level, title, lines = describe(state, kind, user, language)
            return level, self.payload("run_finished", title, lines, level == "problems", run={
                "id": state.id, "kind": kind, "status": state.status, "user": user,
                "hosts": {h.name: h.status for h in state.hosts.values()}})
        self._queue(build)

    def not_started(self, name, reason):
        def build(language):
            text = TEXTS[language]
            return "problems", self.payload("schedule_not_started", text["not_started"].format(name),
                                            [text.get(reason) or translate(reason, language)], True, schedule=name)
        self._queue(build)

    def version(self, what, number, reason=""):
        """About this application itself: there is a new version, or it has changed."""
        def build(language):
            text = TEXTS[language]
            return "problems" if reason else "changes", self.payload(
                what, text[what].format(number), [translate(reason, language)] if reason else [], bool(reason), version=number)
        self._queue(build)

    def language(self):
        """The one the person has chosen now, not when the notification was added."""
        user = self.db.one("SELECT language FROM users ORDER BY id LIMIT 1")
        return user["language"] if user else "en"

    def _queue(self, build):
        for channel in self.db.all("SELECT * FROM channels"):
            level, payload = build(self.language())
            if WHEN.index(channel["wanted"]) >= WHEN.index(level):
                task = asyncio.create_task(self._deliver(channel, payload))
                self.tasks.add(task)
                task.add_done_callback(self.tasks.discard)

    async def _send(self, channel, payload):
        await asyncio.to_thread(CHANNELS[channel["kind"]].send, json.loads(channel["config"]),
                                self.vault.decrypt(channel["secret"]), payload)

    async def _deliver(self, channel, payload):
        error = ""
        for wait in self.waits:
            await asyncio.sleep(wait)
            try:
                await self._send(channel, payload)
                error = ""
                break
            except UserError as problem:
                error = str(problem)
            except Exception as problem:
                error = type(problem).__name__
        if error:
            log.warning("Could not send the notification %s: %s", channel["name"], error)
        self.db.update("channels", channel["id"], error=error, sent=time.time())

    async def test(self, channel):
        payload = self.payload("test", channel["name"], [TEXTS[self.language()]["test"]])
        await self._send(channel, payload)
        self.db.update("channels", channel["id"], error="", sent=time.time())
