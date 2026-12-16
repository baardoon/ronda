"""Where notifications are sent. Each channel declares its fields, and the interface
builds its form from them. No error includes an address or a secret."""
import html
import http.client
import json
import re
import smtplib
import ssl
from email.message import EmailMessage
from email.utils import formataddr, formatdate, make_msgid, parseaddr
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


# How a message looks. First the title, which says it all; then one line; then short lists.

# Where there is no colour. They are letters, not drawings.
MARKS = {"bad": "\u2715", "news": "\u25cf", "good": "\u2713"}
COLOURS = {"bad": "#cf3434", "news": "#b07a00", "good": "#23834a"}


def lines_of(items):
    """Names alone share a line; with something to say, each has its own."""
    alone = [i["name"] for i in items if i["name"] and not i["detail"]]
    rest = [i["detail"] for i in items if not i["name"]]
    told = [(i["name"], i["detail"]) for i in items if i["name"] and i["detail"]]
    return ", ".join(alone), told, rest


def drawn(lead, sections, mark, quote=lambda text: text, strong=lambda text: text):
    """In lines, with the marks of each service."""
    lines = [quote(lead)] if lead else []
    for part in sections:
        alone, told, rest = lines_of(part["items"])
        lines += ["", strong(quote(part["title"]))]
        if alone:
            lines.append(quote(alone))
        lines += [f"{mark} {quote(name)}: {quote(detail)}" for name, detail in told]
        lines += [quote(text) for text in rest]
    return lines


def plain(lead, sections):
    return "\n".join(drawn(lead, [{"title": t, "items": [{"name": n, "detail": d} for n, d in items]} for t, items in sections], "-")).strip()


def fitting(lines, limit):
    """Whole lines, so that no mark is left open."""
    kept, size = [], 0
    for line in lines:
        size += len(line) + 1
        if size > limit:
            return [*kept, "..."]
        kept.append(line)
    return kept


def page(payload):
    """The message as a page for the mail. The styles go in each element: many programs ignore the rest."""
    e, colour = html.escape, COLOURS[payload["tone"]]
    parts = []
    for part in payload["sections"]:
        alone, told, rest = lines_of(part["items"])
        rows = "".join(f'<tr><td style="padding:7px 16px 7px 0;border-top:1px solid #e7e7e8;font-weight:600;vertical-align:top;white-space:nowrap">{e(n)}</td>'
                       f'<td style="padding:7px 0;border-top:1px solid #e7e7e8;color:#5d5d62;width:100%">{e(d)}</td></tr>' for n, d in told)
        parts.append(f'<p style="margin:22px 0 6px;font-size:13px;color:#6b6b70">{e(part["title"])}</p>'
                     + (f'<p style="margin:0">{e(alone)}</p>' if alone else "")
                     + (f'<table role="presentation" cellspacing="0" cellpadding="0" style="width:100%;font-size:14px;border-collapse:collapse">{rows}</table>' if rows else "")
                     + "".join(f'<p style="margin:6px 0 0;color:#6b6b70">{e(text)}</p>' for text in rest))
    link = f'<p style="margin:26px 0 0"><a href="{e(payload["link"])}" style="display:inline-block;padding:8px 16px;border-radius:6px;background:#1b1b1c;color:#ffffff;text-decoration:none;font-weight:600">{e(payload["open"])}</a></p>' if payload["link"] else ""
    return ('<!doctype html><html><body style="margin:0;padding:24px 12px;background:#f5f5f5">'
            '<div style="max-width:560px;margin:0 auto;padding:24px 26px;background:#ffffff;border:1px solid #e7e7e8;'
            f'border-top:3px solid {colour};font:14px/1.5 -apple-system,Segoe UI,Roboto,Helvetica,Arial,sans-serif;color:#1b1b1c;overflow-wrap:anywhere">'
            f'<h1 style="margin:0;font-size:19px;line-height:1.3">{e(payload["title"])}</h1>'
            f'<p style="margin:4px 0 0;color:#5d5d62">{e(payload["lead"])}</p>{"".join(parts)}{link}</div>'
            f'<p style="max-width:560px;margin:12px auto 0;font:12px sans-serif;color:#6b6b70">{e(payload["app"])}</p></body></html>')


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
        host = (urlsplit(secret).hostname or "").lower()
        if host == "hooks.slack.com":
            payload = Webhook.slack(payload)
        elif host in ("discord.com", "discordapp.com", "canary.discord.com", "ptb.discord.com"):
            payload = Webhook.discord(payload)
        post(secret, payload)

    @staticmethod
    def slack(payload):
        quote = lambda text: html.escape(text, quote=False)  # noqa: E731
        lines = drawn(payload["lead"], payload["sections"], "\u2022", quote, lambda text: f"*{text}*")
        return {"attachments": [{"color": COLOURS[payload["tone"]], "fallback": quote(payload["title"]), "title": quote(payload["title"]),
                                 **({"title_link": payload["link"]} if payload["link"] else {}),
                                 "text": "\n".join(fitting(lines, 2900)), "mrkdwn_in": ["text"], "footer": payload["app"]}]}

    @staticmethod
    def discord(payload):
        quote = lambda text: re.sub(r"([\\*_~`|>\[\]#])", r"\\\1", text)  # noqa: E731
        lines = drawn(payload["lead"], payload["sections"], "-", quote, lambda text: f"**{text}**")
        return {"allowed_mentions": {"parse": []}, "username": payload["app"], "embeds": [{
            "title": payload["title"][:250], "description": "\n".join(fitting(lines, 3900)), "color": int(COLOURS[payload["tone"]][1:], 16),
            **({"url": payload["link"]} if payload["link"] else {})}]}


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
        quote = lambda text: html.escape(text, quote=False)  # noqa: E731
        title = f"{MARKS[payload['tone']]} <b>{quote(payload['title'])}</b>"
        lines = [title,
                 *drawn(payload["lead"], payload["sections"], "\u2022", quote, lambda text: f"<b>{text}</b>")]
        lines = fitting(lines, 3700)
        # Only problems make a sound.
        message = {"chat_id": config["chat"], "text": "\n".join(lines), "parse_mode": "HTML",
                   "disable_notification": payload["tone"] != "bad", "link_preview_options": {"is_disabled": True}}
        if not payload["link"]:
            cls.call(secret, "sendMessage", message)
            return
        try:
            cls.call(secret, "sendMessage", {**message, "reply_markup": {"inline_keyboard": [[{"text": payload["open"], "url": payload["link"]}]]}})
        except UserError as error:
            if "URL" not in str(error).upper():
                raise
            # It does not want a button to an address that only exists in this network: the title is the link.
            linked = f'{MARKS[payload["tone"]]} <b><a href="{html.escape(payload["link"])}">{quote(payload["title"])}</a></b>'
            cls.call(secret, "sendMessage", {**message, "text": "\n".join([linked, *lines[1:]])})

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
                                "priority": {"bad": 4, "news": 3, "good": 2}[payload["tone"]],
                                **({"click": payload["link"]} if payload["link"] else {})},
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
        mail["Subject"], mail["To"] = payload["title"], Email.detail(config, "")
        mail["From"] = formataddr((payload["app"], config["sender"]))
        mail["Date"], mail["Message-ID"] = formatdate(localtime=False), make_msgid(domain=config["sender"].partition("@")[2])
        mail["Auto-Submitted"] = "auto-generated"
        mail.set_content(payload["message"] + (f"\n\n{payload['link']}" if payload["link"] else ""))
        mail.add_alternative(page(payload), subtype="html")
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
