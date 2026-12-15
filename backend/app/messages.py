"""Translations of what the engine, the playbooks and the integrations say in English.

They are written down in English, in files that anyone may read later, and translated
when they are shown. What is not here, like the words of another program, stays as it is."""
import re

LANGUAGES = ("en", "es", "fr")
PHRASES = [   # English, Spanish, French. The most specific first.
    ("Not healthy: {0}.", "No funciona bien: {0}.", "Ne fonctionne pas bien : {0}."),
    ("service {0} is {1}", "el servicio {0} está {1}", "le service {0} est {1}"),
    ("container {0} does not exist", "el contenedor {0} no existe", "le conteneur {0} n'existe pas"),
    ("container {0} is {1}", "el contenedor {0} está {1}", "le conteneur {0} est {1}"),
    ("tcp {0}: {1}", "puerto {0}: {1}", "port {0} : {1}"),
    ("http {0}: {1}", "{0}: {1}", "{0} : {1}"),
    ("service {0}: {1}", "servicio {0}: {1}", "service {0} : {1}"),
    ("container {0}: {1}", "contenedor {0}: {1}", "conteneur {0} : {1}"),
    ("{0} has started to fail", "{0} ha empezado a fallar", "{0} a commencé à échouer"),
    ("{0} does not contain: {1}", "{0} no contiene: {1}", "{0} ne contient pas : {1}"),
    ("inactive", "parado", "arrêté"), ("failed", "en fallo", "en échec"), ("activating", "arrancando", "en cours de démarrage"),
    ("exited", "parado", "arrêté"), ("restarting", "reiniciándose", "en cours de redémarrage"), ("paused", "en pausa", "en pause"),
    ("unhealthy", "con fallos", "défaillant"), ("starting", "arrancando", "en cours de démarrage"),
    ("unknown", "en estado desconocido", "dans un état inconnu"), ("interrupted", "interrumpido", "interrompu"),
    ("reverted", "devuelto al snapshot", "ramené au snapshot"),
    ("[Errno 111] Connection refused", "conexión rechazada", "connexion refusée"), ("timed out", "no responde", "ne répond pas"),
    ("Invalid check: {0}", "Comprobación no válida: {0}", "Vérification non valide : {0}"),
    ("Failed to connect to the host via ssh: ssh: connect to host {0} port {1}: {2}", "No responde en {0}, puerto {1}: {2}", "Pas de réponse à {0}, port {1} : {2}"),
    ("Failed to connect to the host via ssh: {0}", "{0}", "{0}"),
    ("Connection refused", "conexión rechazada", "connexion refusée"), ("Connection timed out", "tiempo agotado", "délai dépassé"),
    ("No route to host", "no hay ruta hasta el equipo", "aucune route vers la machine"),
    ("Cannot connect. {0}", "No se puede conectar. {0}", "Connexion impossible. {0}"),
    ("Not finished after {0} s.", "No ha terminado en {0} s.", "Pas terminé au bout de {0} s."),
    ("Ansible failed (code {0}). See the output.", "Ansible ha fallado (código {0}). Mira la salida.", "Ansible a échoué (code {0}). Voir la sortie."),
    ("Ansible did not run anything on this host.", "Ansible no ha ejecutado nada en este equipo.", "Ansible n'a rien exécuté sur cette machine."),
    ("The playbook has nothing for this host.", "El playbook no tiene nada para este equipo.", "Le playbook n'a rien pour cette machine."),
    ("Stopped between two tasks.", "Detenido entre dos tareas.", "Arrêté entre deux tâches."),
    ("Could not download what {0} asks for: {1}", "No se ha podido descargar lo que pide {0}: {1}", "Impossible de télécharger ce que demande {0} : {1}"),
    ("Ansible Galaxy does not answer.", "Ansible Galaxy no responde.", "Ansible Galaxy ne répond pas."),
    ("{0} is not valid YAML.", "{0} no es YAML válido.", "{0} n'est pas du YAML valide."),
    ("Git: Could not read from remote repository.", "El servidor de Git no deja leer el repositorio: comprueba la dirección y que la clave esté autorizada en él.", "Le serveur Git ne laisse pas lire le dépôt : vérifiez l'adresse et que la clé y est autorisée."),
    ("Cut short by a person.", "Cortado a mitad por una persona.", "Interrompu par une personne."),
    ("The playbook is not in the approved version.", "El playbook no está en la versión aprobada.", "Le playbook n'est pas dans la version approuvée."),
    ("A playbook cannot continue halfway: run it again.", "Un playbook no puede continuar a medias: ejecútalo de nuevo.", "Un playbook ne peut pas reprendre à mi-chemin : relancez-le."),
    ("The Git server is not the one that was verified: its fingerprint is another.", "El servidor de Git no es el que se verificó: su huella es otra.", "Le serveur Git n'est pas celui qui a été vérifié : son empreinte est différente."),
    ("The Git server does not answer.", "El servidor de Git no responde.", "Le serveur Git ne répond pas."),
    ("A password is only sent over HTTPS.", "Una contraseña solo se envía por HTTPS.", "Un mot de passe n'est envoyé que par HTTPS."),
    ("Git: could not read Username for {0}", "El repositorio no existe o es privado: {0}", "Le dépôt n'existe pas ou est privé : {0}"),
    ("Git: could not read Password for {0}", "El repositorio no existe o es privado: {0}", "Le dépôt n'existe pas ou est privé : {0}"),
    ("Git: Authentication failed for {0}", "El repositorio rechaza el token: {0}", "Le dépôt refuse le jeton : {0}"),
    ("Git: couldn't find remote ref {0}", "La rama no existe: {0}", "La branche n'existe pas : {0}"),
    ("The module interpreter '{0}' was not found.", "Falta Python en el equipo: instala el paquete python3. No está en {0}.", "Python manque sur la machine : installez le paquet python3. Il n'est pas dans {0}."),
    ("Failed. See the output.", "Ha fallado. Mira la salida.", "Échec. Voir la sortie."),
    ("Another operation is in progress on this host.", "Hay otra operación en curso en este equipo.", "Une autre opération est en cours sur cette machine."),
    ("This is the machine running the update.", "Es el equipo que lanza la actualización.", "C'est la machine qui lance la mise à jour."),
    ("The last run was interrupted.", "La última ejecución se interrumpió.", "La dernière exécution a été interrompue."),
    ("Task failed: Module failed: {0}", "{0}", "{0}"), ("Task failed: {0}", "{0}", "{0}"),
    ("{0} is not supported yet: it needs APT or DNF, and systemd.", "{0} todavía no es compatible: necesita APT o DNF, y systemd.", "{0} n'est pas encore pris en charge : il faut APT ou DNF, et systemd."),
    ("DNF cannot work out the upgrade.", "DNF no puede calcular la actualización.", "DNF ne peut pas calculer la mise à jour."),
    ("The package database cannot be read.", "No se puede leer la base de datos de paquetes.", "La base de données des paquets est illisible."),
    ("Only {0} MB free in {1}, {2} MB required.", "Solo quedan {0} MB libres en {1} y hacen falta {2} MB.", "Seulement {0} Mo libres dans {1}, {2} Mo nécessaires."),
    ("Another package manager is running ({0} is locked).", "Hay otro gestor de paquetes en marcha ({0} está bloqueado).", "Un autre gestionnaire de paquets est en cours ({0} est verrouillé)."),
    ("There are half-installed packages. See: {0}", "Hay paquetes a medio instalar. Mira: {0}", "Des paquets sont à moitié installés. Voir : {0}"),
    ("APT cannot work out the upgrade.", "APT no puede calcular la actualización.", "APT ne peut pas calculer la mise à jour."),
    ("Could not refresh the package lists. {0}", "No se ha podido actualizar la lista de paquetes. {0}", "Impossible d'actualiser la liste des paquets. {0}"),
    ("Excluded, but other updates need it: {0}.", "Excluido, pero otras actualizaciones lo necesitan: {0}.", "Exclu, mais d'autres mises à jour en ont besoin : {0}."),
    ("It is back at the snapshot, but something is wrong. {0}", "Ha vuelto al snapshot, pero algo va mal. {0}", "Revenu au snapshot, mais quelque chose ne va pas. {0}"),
    ("It must have a snapshot before updating, and no provider is configured.", "Su política exige un snapshot antes de actualizar, y no tiene con qué hacerlo.", "Sa politique exige un snapshot avant la mise à jour, et rien n'est configuré pour le faire."),
    ("No snapshot provider.", "Sin proveedor de snapshots.", "Aucun fournisseur de snapshots."),
    ("The snapshot provider is no longer configured.", "El proveedor de snapshots ya no está configurado.", "Le fournisseur de snapshots n'est plus configuré."),
    ("SSH works, but snapshots do not. {0}", "SSH funciona, pero los snapshots no. {0}", "SSH fonctionne, mais pas les snapshots. {0}"),
    ("Some hosts no longer exist.", "Algunos equipos ya no existen.", "Certaines machines n'existent plus."),
    ("The integration no longer exists.", "La integración ya no existe.", "L'intégration n'existe plus."),
    ("The application is shutting down.", "La aplicación se está cerrando.", "L'application est en cours d'arrêt."),
    ("This application runs there.", "Esta aplicación corre ahí.", "Cette application y tourne."),
    ("The snapshot belongs to another machine: the host has been configured again since.", "El snapshot es de otra máquina: el equipo se ha vuelto a configurar desde entonces.", "Le snapshot appartient à une autre machine : celle-ci a été reconfigurée depuis."),
    ("There is nothing to retry.", "No hay nada que reintentar.", "Il n'y a rien à relancer."),
    ("The snapshot no longer exists.", "El snapshot ya no existe.", "Le snapshot n'existe plus."),
    ("The certificate of the server is not valid.", "El certificado del servidor no es válido.", "Le certificat du serveur n'est pas valide."),
    ("The mail server does not answer ({0}).", "El servidor de correo no responde ({0}).", "Le serveur de messagerie ne répond pas ({0})."),
    ("The mail server answered {0}.", "El servidor de correo ha respondido {0}.", "Le serveur de messagerie a répondu {0}."),
    ("The mail server does not accept the user or the password.", "El servidor de correo no acepta el usuario o la contraseña.", "Le serveur de messagerie refuse l'utilisateur ou le mot de passe."),
    ("The mail server does not accept the recipient.", "El servidor de correo no acepta el destinatario.", "Le serveur de messagerie refuse le destinataire."),
    ("The mail server does not support that security or signing in.", "El servidor de correo no admite esa seguridad o iniciar sesión.", "Le serveur de messagerie n'accepte pas cette sécurité ou la connexion."),
    ("The server does not answer ({0}).", "El servidor no responde ({0}).", "Le serveur ne répond pas ({0})."),
    ("The server answered {0}.", "El servidor ha respondido {0}.", "Le serveur a répondu {0}."),
    ("Telegram does not accept the token.", "Telegram no acepta el token.", "Telegram refuse le jeton."),
    ("Telegram answered {0}. {1}", "Telegram ha respondido {0}. {1}", "Telegram a répondu {0}. {1}"),
    ("The certificate is not signed by a known authority. Confirm its fingerprint.", "El certificado no está firmado por una autoridad conocida. Confirma su huella.", "Le certificat n'est pas signé par une autorité connue. Confirmez son empreinte."),
    ("The certificate of the server has changed. Nothing was sent to it.", "El certificado del servidor ha cambiado. No se le ha enviado nada.", "Le certificat du serveur a changé. Rien ne lui a été envoyé."),
    ("Cannot connect to {0}, port {1}: {2}", "No se puede conectar con {0}, puerto {1}: {2}", "Connexion impossible à {0}, port {1} : {2}"),
    ("{0} does not answer: {1}", "{0} no responde: {1}", "{0} ne répond pas : {1}"),
    ("The URL must look like {0}", "La URL debe parecerse a {0}", "L'URL doit ressembler à {0}"),
    ("The token ID must look like {0}", "El ID del token debe parecerse a {0}", "L'ID du jeton doit ressembler à {0}"),
    ("The secret is not valid.", "El secreto no es válido.", "Le secret n'est pas valide."),
    ("The token is not valid.", "El token no es válido.", "Le jeton n'est pas valide."),
    ("The task failed.", "La tarea ha fallado.", "La tâche a échoué."),
    ("The task has not finished after {0} s.", "La tarea no ha terminado en {0} s.", "La tâche n'est pas terminée au bout de {0} s."),
    ("Guest {0} does not exist, or the token cannot see it.", "La máquina {0} no existe, o el token no puede verla.", "La machine {0} n'existe pas, ou le jeton ne peut pas la voir."),
    ("This guest cannot have snapshots: its storage does not support them, or it uses folders or disks of the host.", "Esta máquina no puede tener snapshots: su almacenamiento no los admite, o usa carpetas o discos del anfitrión.", "Cette machine ne peut pas avoir de snapshots : son stockage ne les prend pas en charge, ou elle utilise des dossiers ou des disques de l'hôte."),
    ("{0} answered {1}", "{0} ha respondido {1}", "{0} a répondu {1}"),
]
PATTERNS = [(re.compile(re.sub(r"\\\{\d\\\}", "(.*?)", re.escape(english)), re.S), others) for english, *others in PHRASES]


def translate(text, language):
    """The interface does the same, in app.svelte.js, with this same list."""
    if language == "en" or not text:
        return text
    for pattern, others in PATTERNS:
        match = pattern.fullmatch(text)
        if match:
            parts = ["; ".join(translate(piece, language) for piece in group.split("; ")) for group in match.groups()]
            return others[LANGUAGES.index(language) - 1].format(*parts)
    return text
