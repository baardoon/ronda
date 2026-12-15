"""Where notifications are sent. Each channel declares its fields, and the interface
builds its form from them. No error includes an address or a secret."""
import http.client
import json
import re
import smtplib
import ssl
from email.message import EmailMessage
from email.utils import formatdate, make_msgid, parseaddr
from urllib.parse import urlsplit

from .errors import UserError

TELEGRAM = "https://api.telegram.org"
TIMEOUT = 10
TOKEN = re.compile(r"^\d+:[A-Za-z0-9_-]{10,}$")


def valid_url(url):
    try:
        parts = urlsplit(url)
        return parts.scheme in ("http", "https") and bool(parts.hostname) and parts.port != 0 \
            and not parts.username and url.isascii() and url.isprintable() and " " not in url
    except ValueError:
        return False


def valid_mail(text):
    return bool(re.fullmatch(r"[^\s@<>,;:\"]+@[^\s@<>,;:\"]+", text)) and parseaddr(text)[1] == text


def request(url, payload=None, headers=None):
    """Status and JSON of the answer. Redirects are not followed: the address may be a secret."""
    parts = urlsplit(url)
    kind = http.client.HTTPSConnection if parts.scheme == "https" else http.client.HTTPConnection
    connection = kind(parts.hostname, parts.port, timeout=TIMEOUT)
    try:
        path = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
        connection.request("POST", path, json.dumps(payload or {}).encode(),
                           {"Content-Type": "application/json", **(headers or {})})
        reply = connection.getresponse()
        body = reply.read(1_000_000)
    except ssl.SSLCertVerificationError:
        raise UserError("The certificate of the server is not valid.") from None
    except (OSError, http.client.HTTPException) as error:
        raise UserError(f"The server does not answer ({type(error).__name__}).") from None
    finally:
        connection.close()
    try:
        return reply.status, json.loads(body)
    except ValueError:
        return reply.status, None


def post(url, payload, headers=None):
    status, _ = request(url, payload, headers)
    if not 200 <= status < 300:
        raise UserError(f"The server answered {status}.")


class Webhook:
    fields = [{"name": "url", "secret": True, "example": "https://"}]
    place = ()

    @staticmethod
    def wrong(config, secret):
        return None if valid_url(secret) else "url"

    @staticmethod
    def detail(config, secret):
        return urlsplit(secret).hostname

    @staticmethod
    def send(config, secret, payload):
        post(secret, payload)


class Telegram:
    fields = [{"name": "token", "secret": True, "example": "123456:ABC..."}, {"name": "chat", "example": "123456789"}]
    place = ()      # it is always sent to the same server

    @staticmethod
    def wrong(config, secret):
        if not TOKEN.match(secret):
            return "token"
        return None if re.fullmatch(r"-?\d{1,20}|@[A-Za-z0-9_]{4,64}", config["chat"]) else "chat"

    @staticmethod
    def detail(config, secret):
        return config["chat"]

    @staticmethod
    def call(secret, method, payload):
        status, reply = request(f"{TELEGRAM}/bot{secret}/{method}", payload)
        if status in (401, 404):
            raise UserError("Telegram does not accept the token.")
        if status != 200:
            reason = reply.get("description") if isinstance(reply, dict) else None
            raise UserError(f"Telegram answered {status}. {str(reason or '')[:200]}".strip())
        return reply["result"]

    @classmethod
    def send(cls, config, secret, payload):
        cls.call(secret, "sendMessage", {"chat_id": config["chat"], "text": payload["text"],
                                         "link_preview_options": {"is_disabled": True}})

    @classmethod
    def chats(cls, secret):
        """Those that have written to the bot lately: nobody knows the number of their own chat."""
        found = {}
        for update in cls.call(secret, "getUpdates", {"timeout": 0}):
            message = next((v for k, v in update.items() if k != "update_id" and isinstance(v, dict) and "chat" in v), None)
            if message:
                chat = message["chat"]
                name = chat.get("title") or " ".join(filter(None, (chat.get("first_name"), chat.get("last_name"))))
                found[str(chat["id"])] = name or chat.get("username") or ""
        return [{"id": number, "name": name} for number, name in found.items()]


class Ntfy:
    fields = [{"name": "server", "default": "https://ntfy.sh"}, {"name": "topic", "example": "updates-8f3k2"},
              {"name": "token", "secret": True, "optional": True, "example": "tk_..."}]
    place = ("server",)

    @staticmethod
    def wrong(config, secret):
        if not valid_url(config["server"]) or urlsplit(config["server"]).query:
            return "server"
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", config["topic"]):
            return "topic"
        return None if re.fullmatch(r"[!-~]*", secret) else "token"

    @staticmethod
    def detail(config, secret):
        return f"{urlsplit(config['server']).hostname}, {config['topic']}"

    @staticmethod
    def send(config, secret, payload):
        post(config["server"], {"topic": config["topic"], "title": payload["title"], "message": payload["message"],
                                "priority": 4 if payload["problem"] else 3},
             {"Authorization": f"Bearer {secret}"} if secret else None)


class Email:
    fields = [{"name": "host", "example": "smtp.example.com"}, {"name": "port", "default": "587"},
              {"name": "security", "options": ["starttls", "tls", "none"], "default": "starttls"},
              {"name": "user", "optional": True}, {"name": "password", "secret": True, "optional": True},
              {"name": "sender", "example": "updates@example.com"}, {"name": "to", "example": "me@example.com"}]
    place = ("host", "port", "security", "user")

    @staticmethod
    def wrong(config, secret):
        if not re.fullmatch(r"[A-Za-z0-9._:-]{1,253}", config["host"]):
            return "host"
        if not re.fullmatch(r"\d{1,5}", config["port"]) or not 0 < int(config["port"]) < 65536:
            return "port"
        # Without encryption, anyone on the way would read the password.
        if config["security"] not in ("starttls", "tls", "none") or config["security"] == "none" and secret:
            return "security"
        if bool(config["user"]) != bool(secret):
            return "user"
        if not valid_mail(config["sender"]):
            return "sender"
        people = Email.people(config)
        return None if people and len(people) <= 20 and all(map(valid_mail, people)) else "to"

    @staticmethod
    def people(config):
        return [x for x in re.split(r"[\s,;]+", config["to"]) if x]

    @staticmethod
    def detail(config, secret):
        return ", ".join(Email.people(config))

    @staticmethod
    def send(config, secret, payload):
        mail = EmailMessage()
        mail["Subject"], mail["From"], mail["To"] = payload["title"], config["sender"], Email.detail(config, "")
        mail["Date"], mail["Message-ID"] = formatdate(localtime=False), make_msgid(domain=config["sender"].partition("@")[2])
        mail["Auto-Submitted"] = "auto-generated"
        mail.set_content(payload["message"])
        context, where = ssl.create_default_context(), (config["host"], int(config["port"]))
        try:
            if config["security"] == "tls":
                server = smtplib.SMTP_SSL(*where, timeout=TIMEOUT, context=context)
            else:
                server = smtplib.SMTP(*where, timeout=TIMEOUT)
            with server:
                if config["security"] == "starttls":
                    server.starttls(context=context)
                if secret:
                    server.login(config["user"], secret)
                server.send_message(mail)
        except ssl.SSLCertVerificationError:
            raise UserError("The certificate of the server is not valid.") from None
        except smtplib.SMTPAuthenticationError:
            raise UserError("The mail server does not accept the user or the password.") from None
        except smtplib.SMTPNotSupportedError:
            raise UserError("The mail server does not support that security or signing in.") from None
        except smtplib.SMTPRecipientsRefused:
            raise UserError("The mail server does not accept the recipient.") from None
        except smtplib.SMTPResponseException as error:
            raise UserError(f"The mail server answered {error.smtp_code}.") from None
        except (OSError, smtplib.SMTPException) as error:
            raise UserError(f"The mail server does not answer ({type(error).__name__}).") from None


CHANNELS = {"email": Email, "telegram": Telegram, "ntfy": Ntfy, "webhook": Webhook}
