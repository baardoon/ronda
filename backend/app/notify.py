"""Messages when something ends: what they say and who wants them."""
import asyncio
import json
import logging
import time
from importlib.metadata import version as version_of

from .channels import CHANNELS, plain
from .errors import UserError
from .messages import translate

log = logging.getLogger("uvicorn.error")
WHEN = ("problems", "changes", "always")
TONES = {"problems": "bad", "changes": "news", "always": "good"}
LISTED, DETAIL = 8, 180      # hosts of each kind, and letters about each one
TEXTS = {
    "en": {
        "search": "Search",
        "reboot": "Reboot",
        "wave_failed": "The previous wave did not go well: the rest is not touched.",
        "outside": "All its hosts are outside the hours of their policies.",
        "vulns": "{0} serious vulnerability to fix|{0} serious vulnerabilities to fix",
        "vuln_lead": "Already fixed by an available update · {0} host|Already fixed by available updates · {0} hosts",
        "v_exploited": "Being exploited now",
        "v_critical": "Critical",
        "r_urgent": "Serious vulnerabilities",
        "r_attention": "Need attention",
        "disk": "{0} is {1}% full",
        "service": "{0} does not work",
        "unsupported": "without support since {0}",
        "support_ends": "supported until {0}",
        "rebooted": "{0} has been rebooted|{0} hosts rebooted",
        "update": "Update",
        "rollback": "Back to snapshot",
        "problems": "{0} has failed|{0} of {1} hosts have failed",
        "pending": "{0}: {1} update waiting|{0}: {1} updates waiting",
        "changed": "{0} is updated|{0} hosts updated",
        "altered": "Changes on {0}|Changes on {0} hosts",
        "ok": "{0} is up to date|All {0} hosts are up to date",
        "more": "and {0} more",
        "unfinished": "A run did not finish",
        "window": "The time was over: {0} host was left|The time was over: {0} hosts were left",
        "left": "Not started",
        "done": "Updated",
        "open": "See details",
        "test": "It works: this is how messages will arrive",
        "not_started": "{0} did not start",
        "offline": "Off: left for when they are on",
        "all_off": "{0} is off|{0} hosts are off",
        "missed": "The application was off at that time.",
        "busy": "All its hosts were in another run.",
        "no_hosts": "It has no hosts.",
        "error": "Internal error: see the log of the application.",
        "new_version": "{1} {0} is available",
        "updated": "{1} has been updated to {0}",
        "update_failed": "{1} could not be updated to {0}",
        "report": "Report",
        "healthy": "{0} of {1} hosts up to date",
        "r_failed": "With problems",
        "r_pending": "Pending updates",
        "r_security": "{0} of security",
        "r_updated": "Updated since the last report",
        "r_reboot": "Need a reboot",
        "r_unseen": "Not checked for a week",
        "r_runs": "{0} run since the last one|{0} runs since the last one",
        "pending_all": "{0} updates waiting on {1} hosts",
        "returned": "{0} is back at its snapshot|{0} hosts are back at their snapshots",
        "same": "No changes on {0}|No changes on {0} hosts",
        "packages": "{0} package|{0} packages",
        "which": "Packages",
        "by_key": "API: {0}",
        "has": "You have {0}. It is updated from Settings.",
        "all_healthy": "All {0} hosts are up to date",
    },
    "es": {
        "search": "Búsqueda",
        "reboot": "Reinicio",
        "wave_failed": "La oleada anterior no ha ido bien: el resto no se toca.",
        "outside": "Todos sus equipos están fuera del horario de su política.",
        "vulns": "{0} vulnerabilidad grave por corregir|{0} vulnerabilidades graves por corregir",
        "vuln_lead": "Ya hay actualización que la corrige · {0} equipo|Ya hay actualizaciones que lo corrigen · {0} equipos",
        "v_exploited": "Se están explotando ahora",
        "v_critical": "Críticas",
        "r_urgent": "Vulnerabilidades graves",
        "r_attention": "Necesitan atención",
        "disk": "{0} está al {1} %",
        "service": "{0} no funciona",
        "unsupported": "sin soporte desde el {0}",
        "support_ends": "con soporte hasta el {0}",
        "rebooted": "{0} se ha reiniciado|{0} equipos reiniciados",
        "update": "Actualización",
        "rollback": "Vuelta al snapshot",
        "problems": "{0} ha fallado|{0} de {1} equipos han fallado",
        "pending": "{0}: {1} actualización pendiente|{0}: {1} actualizaciones pendientes",
        "changed": "{0} está actualizado|{0} equipos actualizados",
        "altered": "Cambios en {0}|Cambios en {0} equipos",
        "ok": "{0} está al día|Los {0} equipos están al día",
        "more": "y {0} más",
        "unfinished": "Una ejecución no ha terminado",
        "window": "Se acabó el horario: queda {0} equipo|Se acabó el horario: quedan {0} equipos",
        "left": "Sin empezar",
        "done": "Actualizados",
        "open": "Ver detalles",
        "test": "Funciona: así llegarán los avisos",
        "not_started": "{0} no se ha iniciado",
        "offline": "Apagados: queda para cuando se enciendan",
        "all_off": "{0} está apagado|{0} equipos están apagados",
        "missed": "La aplicación estaba apagada a esa hora.",
        "busy": "Todos sus equipos estaban en otra ejecución.",
        "no_hosts": "No tiene equipos.",
        "error": "Error interno: mira el registro de la aplicación.",
        "new_version": "{1} {0} disponible",
        "updated": "{1} se ha actualizado a la {0}",
        "update_failed": "{1} no se ha podido actualizar a la {0}",
        "report": "Informe",
        "healthy": "{0} de {1} equipos al día",
        "r_failed": "Con problemas",
        "r_pending": "Actualizaciones pendientes",
        "r_security": "{0} de seguridad",
        "r_updated": "Actualizados desde el último informe",
        "r_reboot": "Necesitan reiniciarse",
        "r_unseen": "Sin comprobar desde hace una semana",
        "r_runs": "{0} ejecución desde el anterior|{0} ejecuciones desde el anterior",
        "pending_all": "{0} actualizaciones pendientes en {1} equipos",
        "returned": "{0} ha vuelto a su snapshot|{0} equipos han vuelto a su snapshot",
        "same": "Sin cambios en {0}|Sin cambios en {0} equipos",
        "packages": "{0} paquete|{0} paquetes",
        "which": "Paquetes",
        "by_key": "API: {0}",
        "has": "Tienes la {0}. Se actualiza desde Ajustes.",
        "all_healthy": "Los {0} equipos están al día",
    },
    "fr": {
        "search": "Recherche",
        "reboot": "Redémarrage",
        "wave_failed": "La vague précédente ne s'est pas bien passée : le reste n'est pas touché.",
        "outside": "Toutes ses machines sont hors des horaires de leur politique.",
        "vulns": "{0} vulnérabilité grave à corriger|{0} vulnérabilités graves à corriger",
        "vuln_lead": "Une mise à jour disponible la corrige · {0} machine|Des mises à jour disponibles les corrigent · {0} machines",
        "v_exploited": "Exploitées en ce moment",
        "v_critical": "Critiques",
        "r_urgent": "Vulnérabilités graves",
        "r_attention": "Demandent de l'attention",
        "disk": "{0} est plein à {1} %",
        "service": "{0} ne fonctionne pas",
        "unsupported": "sans support depuis le {0}",
        "support_ends": "pris en charge jusqu'au {0}",
        "rebooted": "{0} a redémarré|{0} machines redémarrées",
        "update": "Mise à jour",
        "rollback": "Retour au snapshot",
        "problems": "{0} a échoué|{0} machines sur {1} ont échoué",
        "pending": "{0} : {1} mise à jour en attente|{0} : {1} mises à jour en attente",
        "changed": "{0} est à jour|{0} machines mises à jour",
        "altered": "Changements sur {0}|Changements sur {0} machines",
        "ok": "{0} est à jour|Les {0} machines sont à jour",
        "more": "et {0} de plus",
        "unfinished": "Une exécution n'est pas allée au bout",
        "window": "L'horaire est terminé : il reste {0} machine|L'horaire est terminé : il reste {0} machines",
        "left": "Non commencées",
        "done": "Mises à jour",
        "open": "Voir le détail",
        "test": "Cela fonctionne : voici comment arriveront les messages",
        "not_started": "{0} n'a pas démarré",
        "offline": "Éteintes : ce sera fait à leur démarrage",
        "all_off": "{0} est éteinte|{0} machines sont éteintes",
        "missed": "L'application était arrêtée à cette heure-là.",
        "busy": "Toutes ses machines étaient dans une autre exécution.",
        "no_hosts": "Aucune machine.",
        "error": "Erreur interne : voir le journal de l'application.",
        "new_version": "{1} {0} est disponible",
        "updated": "{1} est passé à la version {0}",
        "update_failed": "{1} n'a pas pu passer à la version {0}",
        "report": "Rapport",
        "healthy": "{0} machines sur {1} à jour",
        "r_failed": "Avec des problèmes",
        "r_pending": "Mises à jour en attente",
        "r_security": "{0} de sécurité",
        "r_updated": "Mises à jour depuis le dernier rapport",
        "r_reboot": "À redémarrer",
        "r_unseen": "Non vérifiées depuis une semaine",
        "r_runs": "{0} exécution depuis le précédent|{0} exécutions depuis le précédent",
        "pending_all": "{0} mises à jour en attente sur {1} machines",
        "returned": "{0} est revenue à son snapshot|{0} machines sont revenues à leur snapshot",
        "same": "Aucun changement sur {0}|Aucun changement sur {0} machines",
        "packages": "{0} paquet|{0} paquets",
        "which": "Paquets",
        "by_key": "API : {0}",
        "has": "Vous avez la {0}. La mise à jour se fait depuis les Réglages.",
        "all_healthy": "Les {0} machines sont à jour",
    },
}


def listed(heading, items, language):
    """A part of a message: (heading, [(name, detail)]). Only the first ones: the rest is a click away."""
    items = [(name, " ".join(detail.split())[:DETAIL]) for name, detail in items]
    rest = len(items) - LISTED
    return heading, items[:LISTED] + ([("", TEXTS[language]["more"].format(rest))] if rest > 0 else [])


def many(language, key, number, *values):
    """The text for one or for several, which are written with a bar between them."""
    one, _, several = TEXTS[language][key].partition("|")
    return (one if number == 1 else several or one).format(*values)


def named(language, key, hosts, *more):
    """With one host, its name says more than its number."""
    return many(language, key, len(hosts), hosts[0] if len(hosts) == 1 else len(hosts), *more)


def counted(packages, language):
    safe = sum(bool(p["security"]) for p in packages)
    return ", ".join([many(language, "packages", len(packages), len(packages)), *([TEXTS[language]["r_security"].format(safe)] if safe else [])])


def lasted(seconds):
    minutes = round(seconds / 60)
    return f"{minutes // 60} h {minutes % 60} min" if minutes >= 60 else f"{minutes} min" if minutes else f"{round(seconds)} s"


def describe(state, kind, user, language):
    """What happened, as (level, title, lead, sections). The title alone must be enough."""
    text, hosts = TEXTS[language], list(state.hosts.values())

    def those(*statuses):
        return [h.name for h in hosts if h.status in statuses]
    bad, left, changed, off = those("failed", "interrupted", "reverted"), those("not_started"), those("changed"), those("offline")
    told = {h.name: translate(h.message or h.status, language) for h in hosts}
    found = {h.name: h.steps["search"].data.get("packages") for h in hosts if "search" in h.steps}
    packages = {name: p for name, p in found.items() if p and (kind == "search" or name in changed)}
    total = [p for each in packages.values() for p in each]
    reboot = [h.name for h in hosts if "restart" in h.steps and h.steps["restart"].data.get("reboot_required")]
    fine = [h.name for h in hosts if h.name not in off]
    level = "problems"
    if bad:
        title = named(language, "problems", bad, len(hosts))
    elif left and (state.status == "ok" or state.reason == "window"):     # outside the hours of their policies
        title = many(language, "window", len(left), len(left))
    elif state.status != "ok":
        title = text["unfinished"]
    elif kind == "search" and packages:
        level = "changes"
        title = text["pending_all"].format(len(total), len(packages)) if len(packages) > 1 else many(language, "pending", len(total), *packages, len(total))
    elif changed and kind != "search":
        level, title = "changes", named(language, {"playbook": "altered", "reboot": "rebooted", "rollback": "returned"}.get(kind, "changed"), changed)
    elif not fine:
        level, title = "always", named(language, "all_off", off)
    else:
        level, title = "always", named(language, {"playbook": "same", "reboot": "rebooted", "rollback": "returned"}.get(kind, "ok"), fine)
    per_host = [(name, counted(p, language)) for name, p in packages.items()]
    sections = [
        ("r_failed", [(name, told[name]) for name in bad]),
        ("left", [(name, told[name] if told[name] != "not_started" else "") for name in left]),
        ("offline", [(name, "") for name in off]),
        # Of one host, which ones. Of several, how many each.
        ("which", sorted(((p["name"], "") for p in total), key=lambda p: p[0])) if len(packages) == 1 and len(hosts) == 1 else
        ("r_pending" if kind == "search" else "done", per_host or [(name, "") for name in changed if kind != "search" and len(hosts) > 1]),
        ("r_reboot", [(name, "") for name in reboot])]
    who = text["by_key"].format(user[4:]) if user.startswith("key:") else user.removeprefix("schedule:")
    what = f"Playbook {state.settings['playbook']}" if kind == "playbook" else text[kind]
    lead = [what, *([counted(total, language)] if len(total) > 0 else []), lasted(max(0, (state.finished or state.started) - state.started)), who]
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
        ("r_pending", [(name, ", ".join([many(language, "packages", n, n), *([text["r_security"].format(safe)] if safe else [])]))
                       for name, (n, safe) in facts["pending"].items()]),
        *((heading, [(name, "") for name in facts[key]])
          for heading, key in (("r_reboot", "reboot"), ("r_unseen", "unseen"), ("r_updated", "updated")))]
    title = text["healthy"].format(facts["hosts"] - len(behind), facts["hosts"]) if behind else text["all_healthy"].format(facts["hosts"])
    return title, f"{text['report']} · {many(language, 'r_runs', facts['runs'], facts['runs'])}", [listed(text[h], items, language) for h, items in sections if items]


class Notifier:
    waits = (0, 5, 30)   # seconds before each attempt

    def __init__(self, db, vault, project, tasks):
        self.db, self.vault, self.project, self.tasks = db, vault, project, tasks

    def payload(self, event, title, lead="", sections=(), tone="news", page="", **more):
        """Everything each channel needs to show it in its own way, and the plain text for the others.
        `tone`: bad, news or good. Chat services read "text" or "content" and ignore the rest."""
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
                "vulnerabilities", many(language, "vulns", len(items), len(items)), many(language, "vuln_lead", len(hosts), len(hosts)), sections,
                "bad" if urgent else "news", "/vulnerabilities", vulnerabilities=[i["id"] for i in items])
        self._queue(build)

    def version(self, what, number, reason=""):
        """About this application itself: there is a new version, or it has changed."""
        def build(language):
            return "problems" if reason else "changes", self.payload(
                what, TEXTS[language][what].format(number, self.project[0].upper() + self.project[1:]),
                translate(reason, language) if reason else TEXTS[language]["has"].format(version_of(self.project)) if what == "new_version" else "",
                tone="bad" if reason else "news", page="/settings/system", version=number)
        self._queue(build)

    def language(self):
        """The one the person has chosen now, not when the notification was added."""
        user = self.db.one("SELECT language FROM users ORDER BY role != 'admin', id LIMIT 1")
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
