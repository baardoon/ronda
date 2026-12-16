"""Messages when something ends: what they say and who wants them."""
import asyncio
import json
import logging
import time

from .channels import CHANNELS, plain
from .errors import UserError
from .messages import translate

log = logging.getLogger("uvicorn.error")
WHEN = ("problems", "changes", "always")
TONES = {"problems": "bad", "changes": "news", "always": "good"}
LISTED, DETAIL = 8, 180      # hosts of each kind, and letters about each one
TEXTS = {
    "en": {
        "search": "Search for updates",
        "reboot": "Reboot", "wave_failed": "The previous wave did not go well: the rest is not touched.", "outside": "All its hosts are outside the hours of their policies.", "vulns": "{0} serious vulnerabilities to fix on {1} hosts", "vuln_lead": "They are fixed by updates that are already available", "v_exploited": "Being exploited now", "v_critical": "Critical", "r_urgent": "Serious vulnerabilities", "r_attention": "Need attention", "disk": "{0} is {1}% full", "service": "{0} does not work", "unsupported": "without support since {0}", "support_ends": "supported until {0}", "rebooted": "{0} of {1} hosts rebooted",
        "update": "Update", "rollback": "Go back to snapshot",
        "problems": "{0} of {1} hosts with problems", "pending": "{0} packages pending on {1} hosts",
        "changed": "{0} of {1} hosts updated", "altered": "changes on {0} of {1} hosts", "ok": "all well on {0} hosts", "more": "and {0} more",
        "unfinished": "a run did not finish", "window": "the time was over, {0} hosts left for the next one", "left": "Not started", "done": "Updated", "open": "Open", "test": "It works: this is how messages will arrive", "not_started": "{0} did not start", "offline": "Off: left for when they are on", "all_off": "{0} hosts are off",
        "missed": "The application was off at that time.", "busy": "All its hosts were in another run.",
        "no_hosts": "It has no hosts.", "error": "Internal error: see the log of the application.",
        "new_version": "version {0} is available", "updated": "updated to version {0}", "update_failed": "could not be updated to version {0}",
        "report": "Report", "healthy": "{0} of {1} hosts up to date", "r_failed": "With problems", "r_pending": "Pending updates", "r_security": "{0}, {1} of security", "r_updated": "Updated since the last report",
        "r_reboot": "Need a reboot", "r_unseen": "Not checked for a week", "r_runs": "{0} runs since the last one",
    },
    "es": {
        "search": "Buscar actualizaciones",
        "reboot": "Reiniciar", "wave_failed": "La oleada anterior no ha ido bien: el resto no se toca.", "outside": "Todos sus equipos están fuera del horario de su política.", "vulns": "{0} vulnerabilidades graves por corregir en {1} equipos", "vuln_lead": "Se corrigen con actualizaciones que ya están disponibles", "v_exploited": "Se están explotando ahora", "v_critical": "Críticas", "r_urgent": "Vulnerabilidades graves", "r_attention": "Necesitan atención", "disk": "{0} está al {1} %", "service": "{0} no funciona", "unsupported": "sin soporte desde el {0}", "support_ends": "con soporte hasta el {0}", "rebooted": "{0} de {1} equipos reiniciados",
        "update": "Actualizar", "rollback": "Volver al snapshot",
        "problems": "{0} de {1} equipos con problemas", "pending": "{0} paquetes pendientes en {1} equipos",
        "changed": "{0} de {1} equipos actualizados", "altered": "cambios en {0} de {1} equipos", "ok": "todo bien en {0} equipos", "more": "y {0} más",
        "unfinished": "una ejecución no ha terminado", "window": "se acabó el horario, quedan {0} equipos para la próxima", "left": "Sin empezar", "done": "Actualizados", "open": "Abrir", "test": "Funciona: así llegarán los avisos", "not_started": "{0} no se ha iniciado", "offline": "Apagados: queda para cuando se enciendan", "all_off": "{0} equipos están apagados",
        "missed": "La aplicación estaba apagada a esa hora.", "busy": "Todos sus equipos estaban en otra ejecución.",
        "no_hosts": "No tiene equipos.", "error": "Error interno: mira el registro de la aplicación.",
        "new_version": "está disponible la versión {0}", "updated": "actualizada a la versión {0}", "update_failed": "no se ha podido actualizar a la versión {0}",
        "report": "Informe", "healthy": "{0} de {1} equipos al día", "r_failed": "Con problemas", "r_pending": "Actualizaciones pendientes", "r_security": "{0}, {1} de seguridad", "r_updated": "Actualizados desde el último informe",
        "r_reboot": "Necesitan reiniciarse", "r_unseen": "Sin comprobar desde hace una semana", "r_runs": "{0} ejecuciones desde el anterior",
    },
    "fr": {
        "search": "Rechercher des mises à jour",
        "reboot": "Redémarrer", "wave_failed": "La vague précédente ne s'est pas bien passée : le reste n'est pas touché.", "outside": "Toutes ses machines sont hors des horaires de leur politique.", "vulns": "{0} vulnérabilités graves à corriger sur {1} machines", "vuln_lead": "Des mises à jour déjà disponibles les corrigent", "v_exploited": "Exploitées en ce moment", "v_critical": "Critiques", "r_urgent": "Vulnérabilités graves", "r_attention": "Demandent de l'attention", "disk": "{0} est plein à {1} %", "service": "{0} ne fonctionne pas", "unsupported": "sans support depuis le {0}", "support_ends": "pris en charge jusqu'au {0}", "rebooted": "{0} machines sur {1} redémarrées",
        "update": "Mettre à jour", "rollback": "Revenir au snapshot",
        "problems": "{0} machines sur {1} avec des problèmes", "pending": "{0} paquets en attente sur {1} machines",
        "changed": "{0} machines sur {1} mises à jour", "altered": "changements sur {0} machines sur {1}", "ok": "tout va bien sur {0} machines", "more": "et {0} de plus",
        "unfinished": "une exécution n'est pas allée au bout", "window": "l'horaire est terminé, il reste {0} machines pour la prochaine fois", "left": "Non commencées", "done": "Mises à jour", "open": "Ouvrir", "test": "Cela fonctionne : voici comment arriveront les messages", "not_started": "{0} n'a pas démarré", "offline": "Éteintes : ce sera fait à leur démarrage", "all_off": "{0} machines sont éteintes",
        "missed": "L'application était arrêtée à cette heure-là.", "busy": "Toutes ses machines étaient dans une autre exécution.",
        "no_hosts": "Aucune machine.", "error": "Erreur interne : voir le journal de l'application.",
        "new_version": "la version {0} est disponible", "updated": "mise à jour vers la version {0}", "update_failed": "la mise à jour vers la version {0} a échoué",
        "report": "Rapport", "healthy": "{0} machines sur {1} à jour", "r_failed": "Avec des problèmes", "r_pending": "Mises à jour en attente", "r_security": "{0}, dont {1} de sécurité", "r_updated": "Mises à jour depuis le dernier rapport",
        "r_reboot": "À redémarrer", "r_unseen": "Non vérifiées depuis une semaine", "r_runs": "{0} exécutions depuis le précédent",
    },
}


def listed(heading, items, language):
    """A part of a message: (heading, [(name, detail)]). Only the first ones: the rest is a click away."""
    items = [(name, " ".join(detail.split())[:DETAIL]) for name, detail in items]
    rest = len(items) - LISTED
    return heading, items[:LISTED] + ([("", TEXTS[language]["more"].format(rest))] if rest > 0 else [])


def counted(packages, language):
    safe = sum(bool(p["security"]) for p in packages)
    return TEXTS[language]["r_security"].format(len(packages), safe) if safe else str(len(packages))


def lasted(seconds):
    minutes = round(seconds / 60)
    return f"{minutes // 60} h {minutes % 60} min" if minutes >= 60 else f"{minutes} min" if minutes else f"{round(seconds)} s"


def describe(state, kind, user, language):
    """What happened, as (level, title, lead, sections). The title alone must be enough."""
    text, hosts = TEXTS[language], list(state.hosts.values())
    bad = [h for h in hosts if h.status in ("failed", "interrupted", "reverted")]
    left = [h for h in hosts if h.status == "not_started"]
    changed = [h for h in hosts if h.status == "changed"]
    off = [h for h in hosts if h.status == "offline"]
    found = {h.name: h.steps["search"].data.get("packages") for h in hosts if "search" in h.steps}
    pending = {name: packages for name, packages in found.items() if packages} if kind == "search" else {}
    reboot = [h for h in hosts if "restart" in h.steps and h.steps["restart"].data.get("reboot_required")]
    if bad:
        level, title = "problems", text["problems"].format(len(bad), len(hosts))
    elif state.reason == "window" and state.status == "stopped":
        level, title = "problems", text["window"].format(len(left))
    elif state.status != "ok":
        level, title = "problems", text["unfinished"]
    elif left:     # outside the hours of their policies
        level, title = "problems", text["window"].format(len(left))
    elif pending:
        level, title = "changes", text["pending"].format(sum(map(len, pending.values())), len(pending))
    elif changed and kind != "search":
        level, title = "changes", text[{"playbook": "altered", "reboot": "rebooted"}.get(kind, "changed")].format(len(changed), len(hosts))
    elif len(off) == len(hosts):
        level, title = "always", text["all_off"].format(len(off))
    else:
        level, title = "always", text["ok"].format(len(hosts) - len(off))
    sections = [
        ("r_failed", [(h.name, translate(h.message or h.status, language)) for h in bad]),
        ("left", [(h.name, translate(h.message, language)) for h in left]),
        ("offline", [(h.name, "") for h in off]),
        ("r_pending", [(name, counted(packages, language)) for name, packages in pending.items()]),
        ("done", [(h.name, "") for h in changed] if kind != "search" else []),
        ("r_reboot", [(h.name, "") for h in reboot])]
    what = f"Playbook {state.settings['playbook']}" if kind == "playbook" else text[kind]
    lead = [what, user.removeprefix("schedule:"), lasted(max(0, (state.finished or state.started) - state.started))]
    return level, title, " · ".join(lead), [listed(text[h], items, language) for h, items in sections if items]


def describe_report(facts, language):
    """The same, about how everything is. Only what there is something to say about."""
    text = TEXTS[language]
    behind = {*facts["failed"], *facts["pending"], *facts["unseen"]}
    sections = [
        ("r_failed", [(name, translate(why, language)) for name, why in facts["failed"].items()]),
        ("r_urgent", [(name, ", ".join(f"{text[what]}: {n}" for what, n in zip(("v_exploited", "v_critical"), counts) if n))
                      for name, counts in facts["urgent"].items()]),
        ("r_attention", [(name, ", ".join(text[p["what"]].format(p["name"], p.get("used")) for p in found))
                         for name, found in facts["attention"].items()]),
        ("r_pending", [(name, text["r_security"].format(n, safe) if safe else str(n)) for name, (n, safe) in facts["pending"].items()]),
        *((heading, [(name, "") for name in facts[key]])
          for heading, key in (("r_reboot", "reboot"), ("r_unseen", "unseen"), ("r_updated", "updated")))]
    return (text["healthy"].format(facts["hosts"] - len(behind), facts["hosts"]),
            f"{text['report']} · {text['r_runs'].format(facts['runs'])}",
            [listed(text[h], items, language) for h, items in sections if items])


class Notifier:
    waits = (0, 5, 30)   # seconds before each attempt

    def __init__(self, db, vault, project, tasks):
        self.db, self.vault, self.project, self.tasks = db, vault, project, tasks

    def payload(self, event, title, lead="", sections=(), tone="news", page="", **more):
        """Everything each channel needs to show it in its own way, and the plain text for the others.
        `tone`: bad, news or good. Chat services read "text" or "content" and ignore the rest."""
        title = title[:1].upper() + title[1:]
        saved = self.db.one("SELECT value FROM settings WHERE name = 'domain'")
        domain = json.loads(saved["value"])["domain"] if saved else ""
        message = plain(lead, sections)
        whole = f"{title}\n{message}"[:1900]   # the shortest limit among them is 2000
        return {"event": event, "title": title, "message": message[:1900], "text": whole, "content": whole, "problem": tone == "bad",
                "app": self.project[0].upper() + self.project[1:], "lead": lead, "tone": tone,
                "sections": [{"title": heading, "items": [{"name": n, "detail": d} for n, d in items]} for heading, items in sections],
                "link": f"https://{domain}/#{page}" if domain else "", "open": TEXTS[self.language()]["open"], **more}

    def finished(self, state, kind, user):
        def build(language):
            level, title, lead, sections = describe(state, kind, user, language)
            return level, self.payload("run_finished", title, lead, sections, TONES[level], f"/runs/{state.id}", run={
                "id": state.id, "kind": kind, "status": state.status, "user": user,
                "hosts": {h.name: h.status for h in state.hosts.values()}})
        self._queue(build)

    def not_started(self, name, reason):
        def build(language):
            text = TEXTS[language]
            return "problems", self.payload("schedule_not_started", text["not_started"].format(name),
                                            text.get(reason) or translate(reason, language), tone="bad", page="/schedules", schedule=name)
        self._queue(build)

    def report(self, facts):
        """Asked for, so everyone gets it, whatever else they want. Whether there was anyone."""
        def build(language):
            title, lead, sections = describe_report(facts, language)
            tone = "bad" if facts["failed"] else "news" if facts["pending"] or facts["unseen"] else "good"
            return "problems", self.payload("report", title, lead, sections, tone, "/reports", report=facts)
        self._queue(build)
        return bool(self.db.one("SELECT 1 FROM channels"))

    def vulnerabilities(self, items):
        """New ones, that some host can already fix. Being exploited is a problem; critical, only news."""
        hosts, urgent = {h["name"] for i in items for h in i["hosts"]}, [i for i in items if i["exploited"]]

        def detail(item):
            return f"{', '.join(item['packages'][:3])} · {', '.join(h['name'] for h in item['hosts'][:5])}"

        def build(language):
            text = TEXTS[language]
            sections = [listed(text[heading], [(i["id"], detail(i)) for i in found], language)
                        for heading, found in (("v_exploited", urgent), ("v_critical", [i for i in items if not i["exploited"]])) if found]
            return "problems" if urgent else "changes", self.payload(
                "vulnerabilities", text["vulns"].format(len(items), len(hosts)), text["vuln_lead"], sections,
                "bad" if urgent else "news", "/vulnerabilities", vulnerabilities=[i["id"] for i in items])
        self._queue(build)

    def version(self, what, number, reason=""):
        """About this application itself: there is a new version, or it has changed."""
        def build(language):
            return "problems" if reason else "changes", self.payload(
                what, f"{self.project}: {TEXTS[language][what].format(number)}", translate(reason, language) if reason else "",
                tone="bad" if reason else "news", page="/settings/system", version=number)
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
        payload = self.payload("test", TEXTS[self.language()]["test"], channel["name"], tone="good", page="/settings/notices")
        await self._send(channel, payload)
        self.db.update("channels", channel["id"], error="", sent=time.time())
