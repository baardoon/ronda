"""Signing in with the account of the company: OpenID Connect, with a code that only this server can use."""
import base64
import hashlib
import hmac
import json
import secrets
import ssl
import time
import urllib.error
import urllib.request
from urllib.parse import quote, urlencode, urlsplit

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec, padding, rsa
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature

from .errors import UserError
from .gate import ROLES, save_setting, setting

LIFE = 600             # seconds to sign in there
WAITING = 5000         # anyone can start
KEPT = 3600            # what the service says about itself
MOST = 2_000_000
CLOCK = 120            # seconds that two clocks can differ
EMPTY = {"enabled": False, "label": "", "issuer": "", "client_id": "", "secret": "", "claim": "groups", "scopes": "", "rules": []}


class Refused(Exception):
    """With the code the interface explains, and the detail for the log."""

    def __init__(self, code, detail=""):
        super().__init__(detail or code)
        self.code = code


def encode(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def decode(text):
    return base64.b64decode(text + "=" * (-len(text) % 4), altchars=b"-_", validate=True)


def safe_url(url):
    """Everything travels encrypted. Only for trying it, without it in this same machine."""
    parts = urlsplit(url)
    return bool(parts.hostname) and not parts.username and (parts.scheme == "https" or parts.scheme == "http" and parts.hostname in ("localhost", "127.0.0.1"))


class Stay(urllib.request.HTTPRedirectHandler):
    """The secret is not taken to another address."""

    def redirect_request(self, *args):
        return None


def ask(url, form=None, headers=None):
    if not safe_url(url):
        raise UserError("The address of the service must start with https://")
    request = urllib.request.Request(url, urlencode(form).encode() if form else None, {"Accept": "application/json", **(headers or {})})
    opener = urllib.request.build_opener(Stay, urllib.request.HTTPSHandler(context=ssl.create_default_context()))
    try:
        with opener.open(request, timeout=15) as reply:
            found = json.loads(reply.read(MOST))
    except urllib.error.HTTPError as error:
        raise UserError(f"{urlsplit(url).hostname} answered {error.code}.") from None
    except ValueError:
        raise UserError(f"{urlsplit(url).hostname} did not answer what was expected.") from None
    except OSError as error:
        raise UserError(f"Cannot connect to {urlsplit(url).hostname}: {getattr(error, 'reason', error)}") from None
    if not isinstance(found, dict):
        raise UserError(f"{urlsplit(url).hostname} did not answer what was expected.")
    return found


def verify(token, keys):
    """What a token says, if one of those keys signed it. The kind of signature is not left to who sends it."""
    try:
        head, body, signature = token.split(".")
        header, said, signature = json.loads(decode(head)), json.loads(decode(body)), decode(signature)
        kind, signed = header["alg"], f"{head}.{body}".encode()
    except (ValueError, KeyError, TypeError, AttributeError):
        raise Refused("sso_failed", "the token cannot be read") from None
    for key in keys:
        if header.get("kid") and key.get("kid") and key["kid"] != header["kid"] or key.get("use", "sig") != "sig":
            continue
        try:
            number = lambda name: int.from_bytes(decode(key[name]))  # noqa: B023, E731
            if kind in ("RS256", "PS256") and key["kty"] == "RSA":
                way = padding.PKCS1v15() if kind == "RS256" else padding.PSS(padding.MGF1(hashes.SHA256()), 32)
                rsa.RSAPublicNumbers(number("e"), number("n")).public_key().verify(signature, signed, way, hashes.SHA256())
                return said
            if kind == "ES256" and key["kty"] == "EC" and key.get("crv") == "P-256" and len(signature) == 64:
                ec.EllipticCurvePublicNumbers(number("x"), number("y"), ec.SECP256R1()).public_key().verify(
                    encode_dss_signature(int.from_bytes(signature[:32]), int.from_bytes(signature[32:])), signed, ec.ECDSA(hashes.SHA256()))
                return said
        except (InvalidSignature, ValueError, KeyError, TypeError):
            continue
    raise Refused("sso_failed", f"no key of the service signed it ({kind})")


def check(said, issuer, client_id, nonce, now=None):
    now = now or time.time()
    audience = said.get("aud") if isinstance(said.get("aud"), list) else [said.get("aud")]
    if said.get("iss") != issuer or client_id not in audience or said.get("azp", client_id) != client_id:
        raise Refused("sso_failed", "the token is for another application")
    if not isinstance(said.get("exp"), int | float) or said["exp"] < now - CLOCK or said.get("nbf", 0) > now + CLOCK:
        raise Refused("sso_failed", "the token is not valid now: look at the clocks")
    if not hmac.compare_digest(str(said.get("nonce", "")).encode(), nonce.encode()):
        raise Refused("sso_failed", "the answer is for another request")
    if not isinstance(said.get("sub"), str) or not said["sub"]:
        raise Refused("sso_failed", "it does not say who it is")


def permission(said, claim, rules):
    """The first rule that fits, in order. A rule is for a group, an address, a domain or everyone."""
    groups = said.get(claim) or []
    groups = {str(g) for g in groups} if isinstance(groups, list) else {str(groups)}
    mail = str(said.get("email", "")).lower() if said.get("email_verified") in (True, "true") else ""
    for rule in rules:
        who = rule["who"]
        if who == "*" or who in groups or mail and (who.lower() == mail or who.startswith("@") and mail.endswith(who.lower())):
            return rule
    return None


def name_of(said):
    for claim in ("preferred_username", "email", "name", "sub"):
        text = "".join(c for c in str(said.get(claim) or "") if c.isprintable() and c != ":").strip()[:50]
        if text:
            return text
    return "?"


class Sso:
    def __init__(self, db, vault):
        self.db, self.vault, self.waiting, self.known = db, vault, {}, {}
        self.ask = ask

    def read(self):
        return setting(self.db, "sso", EMPTY)

    def label(self):
        saved = self.read()
        return (saved["label"] or urlsplit(saved["issuer"]).hostname) if saved["enabled"] else ""

    def public(self):
        saved = self.read()
        return {**{k: v for k, v in saved.items() if k != "secret"}, "has_secret": bool(saved["secret"])}

    def save(self, values, secret):
        """`secret`: None leaves the saved one."""
        before = self.read()
        secret = before["secret"] if secret is None else base64.b64encode(self.vault.encrypt(secret)).decode() if secret else ""
        save_setting(self.db, "sso", {**values, "secret": secret})
        self.known.clear()

    def secret(self, saved):
        return self.vault.decrypt(base64.b64decode(saved["secret"])) if saved["secret"] else ""

    def discover(self, issuer):
        """In a thread."""
        found, until = self.known.get(issuer, (None, 0))
        if until < time.monotonic():
            found = self.ask(issuer.rstrip("/") + "/.well-known/openid-configuration")
            if found.get("issuer") != issuer:
                raise UserError(f"The service says that its address is {str(found.get('issuer'))[:200]}. Write it exactly like that.")
            if not all(safe_url(str(found.get(n, ""))) for n in ("authorization_endpoint", "token_endpoint", "jwks_uri")):
                raise UserError("The service does not say where to sign in.")
            self.known[issuer] = (found, time.monotonic() + KEPT)
        return found

    def begin(self, saved, found, back):
        """Where to send the browser, and what it has to bring back with it."""
        now = time.monotonic()
        for old in [k for k, v in self.waiting.items() if v["until"] < now]:
            del self.waiting[old]
        while len(self.waiting) >= WAITING:
            del self.waiting[next(iter(self.waiting))]
        state, nonce, verifier, browser = (secrets.token_urlsafe(32) for _ in range(4))
        self.waiting[state] = {"nonce": nonce, "verifier": verifier, "browser": browser, "back": back, "issuer": saved["issuer"], "until": now + LIFE}
        asked = " ".join(dict.fromkeys(["openid", "profile", "email", *saved["scopes"].split()]))
        place = found["authorization_endpoint"]
        return place + ("&" if "?" in place else "?") + urlencode({
            "response_type": "code", "client_id": saved["client_id"], "redirect_uri": back, "scope": asked, "state": state, "nonce": nonce,
            "code_challenge": encode(hashlib.sha256(verifier.encode()).digest()), "code_challenge_method": "S256"}), browser

    def take(self, state, browser):
        """Once, and only for the browser that started."""
        started = self.waiting.pop(state, None)
        if not started or started["until"] < time.monotonic() or not hmac.compare_digest(started["browser"].encode(), browser.encode()):
            raise Refused("sso_again")
        return started

    def finish(self, saved, secret, started, code):
        """In a thread: who it is, according to the service."""
        if started["issuer"] != saved["issuer"]:
            raise Refused("sso_again")
        found = self.discover(saved["issuer"])
        form = {"grant_type": "authorization_code", "code": code, "redirect_uri": started["back"], "code_verifier": started["verifier"],
                "client_id": saved["client_id"]}
        headers = {}
        if "client_secret_basic" in found.get("token_endpoint_auth_methods_supported", ["client_secret_basic"]):
            pair = f"{quote(saved['client_id'], safe='')}:{quote(secret, safe='')}"
            headers["Authorization"] = "Basic " + base64.b64encode(pair.encode()).decode()
        else:
            form["client_secret"] = secret
        answer = self.ask(found["token_endpoint"], form, headers)
        said = verify(answer.get("id_token"), self.ask(found["jwks_uri"]).get("keys", []))
        check(said, saved["issuer"], saved["client_id"], started["nonce"])
        if saved["claim"] not in said and found.get("userinfo_endpoint") and answer.get("access_token"):
            more = self.ask(found["userinfo_endpoint"], headers={"Authorization": f"Bearer {answer['access_token']}"})
            if more.get("sub") == said["sub"]:
                said = {**more, **said}
        return said

    def enter(self, saved, said):
        """The person in the database, with what the rules say today. Never one that already existed with a password."""
        rule, who = permission(said, saved["claim"], saved["rules"]), f"{saved['issuer']}|{said['sub']}"
        user = self.db.one("SELECT * FROM users WHERE sso = ?", who)
        if not rule or rule["role"] not in ROLES:
            if user:
                self.db.run("DELETE FROM sessions WHERE user_id = ?", user["id"])
            raise Refused("sso_not_allowed", name_of(said))
        if user and user["disabled"]:
            raise Refused("disabled", user["name"])
        values = {"role": rule["role"], "tags": json.dumps([] if rule["role"] == "admin" else rule["tags"])}
        if user:
            self.db.update("users", user["id"], **values)
            return {**user, **values}
        name, number = name_of(said), 2
        base = name
        while name.lower() in ("system", "updater", "?") or self.db.one("SELECT 1 FROM users WHERE name = ?", name):
            name, number = f"{base} ({number})", number + 1
        first = self.db.one("SELECT language FROM users WHERE role = 'admin' ORDER BY id LIMIT 1")      # each one can change it later
        user_id = self.db.insert("users", name=name, password="", sso=who, created=time.time(), language=first["language"] if first else "en", **values)
        self.db.audit(name, "user_added", "sso")
        return self.db.one("SELECT * FROM users WHERE id = ?", user_id)
