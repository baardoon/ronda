"""Every text exists in every language, with the same gaps to fill."""
import re
from pathlib import Path

import pytest

from app.messages import LANGUAGES, PHRASES, translate
from app.notify import TEXTS

LIB = Path(__file__).resolve().parents[2] / "frontend/src/lib"
TEXT = r"""('(?:[^'\\]|\\.)*'|"(?:[^"\\]|\\.)*")"""


def gaps(text):
    return sorted(set(re.findall(r"\{\d\}", text)))


def test_the_interface():
    texts = {m[1]: m.groups()[1:] for m in re.finditer(rf"\b(\w+): \[{TEXT},\s*{TEXT}\]", (LIB / "i18n.js").read_text())}
    french = {m[1]: m[2] for m in re.finditer(rf"\b(\w+): {TEXT},", (LIB / "fr.js").read_text())}
    assert len(texts) > 300 and set(texts) == set(french)
    assert {k for k, (en, es) in texts.items() if not gaps(en) == gaps(es) == gaps(french[k])} == set()


def test_notifications():
    assert set(TEXTS) == set(LANGUAGES)
    for texts in TEXTS.values():
        assert {k: gaps(v) for k, v in texts.items()} == {k: gaps(v) for k, v in TEXTS["en"].items()}


def test_messages():
    assert all(len(p) == len(LANGUAGES) and gaps(p[0]) == gaps(p[1]) == gaps(p[2]) for p in PHRASES)


@pytest.mark.parametrize("text, spanish, french", [
    ("Not healthy: service web is inactive.", "No funciona bien: el servicio web está parado.", "Ne fonctionne pas bien : le service web est arrêté."),
    ("Not healthy: http://127.0.0.1/ answered 503; new.service has started to fail.",
     "No funciona bien: http://127.0.0.1/ ha respondido 503; new.service ha empezado a fallar.",
     "Ne fonctionne pas bien : http://127.0.0.1/ a répondu 503; new.service a commencé à échouer."),
    ("Task failed: Module failed: Only 3 MB free in /, 500 MB required.", "Solo quedan 3 MB libres en / y hacen falta 500 MB.",
     "Seulement 3 Mo libres dans /, 500 Mo nécessaires."),
    ("Cannot connect. Task failed: Failed to connect to the host via ssh: ssh: connect to host web1 port 22: Connection refused",
     "No se puede conectar. No responde en web1, puerto 22: conexión rechazada",
     "Connexion impossible. Pas de réponse à web1, port 22 : connexion refusée"),
    ("Something {odd} from elsewhere", "Something {odd} from elsewhere", "Something {odd} from elsewhere"), ("", "", "")])
def test_translate(text, spanish, french):
    assert (translate(text, "en"), translate(text, "es"), translate(text, "fr")) == (text, spanish, french)
