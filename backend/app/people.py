"""Who can enter: people, the account of the company and keys for programs. And what they did."""
import json
import time
from typing import Annotated, Literal

from fastapi import Request, Response
from fastapi.responses import PlainTextResponse, RedirectResponse
from pydantic import Field, StringConstraints

from . import auth, health, trail
from .errors import UserError
from .gate import (PROJECT, ROLES, Body, Mine, Problem, Tag, Text, User, UserName, in_thread, must, open_session, private, public,
                   save_setting, second_factor_required, viewing)
from .sso import Refused, safe_url

Role = Literal[ROLES]
Line = Annotated[str, StringConstraints(strip_whitespace=True, max_length=500), must(lambda x: not x or x.isprintable())]


class Permission(Body):
    role: Role
    tags: list[Tag] = Field([], max_length=20)      # only hosts with some of them. Empty: all


class NewPerson(Permission):
    name: UserName


class Person(Permission):
    disabled: bool = False


class NewApiKey(Body):
    name: Text
    role: Literal[ROLES[:2]]
    tags: list[Tag] = Field([], max_length=20)
    days: Annotated[int, Field(ge=1, le=3650)] | None = 365       # None: it does not expire


class Rule(Permission):
    who: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200), must(str.isprintable)]


class Service(Body):
    enabled: bool
    label: Annotated[str, StringConstraints(strip_whitespace=True, max_length=40)] = ""
    issuer: Annotated[Line, must(lambda url: not url or safe_url(url))] = ""
    client_id: Line = ""
    secret: str | None = Field(None, max_length=2000)             # None: leave as it is
    claim: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)] = "groups"
    scopes: Line = ""
    rules: list[Rule] = Field([], max_length=50)


class Security(Body):
    second_factor: bool


class Forward(Body):
    enabled: bool
    host: Annotated[str, StringConstraints(strip_whitespace=True, max_length=253, pattern=r"^[A-Za-z0-9._:-]*$")] = ""
    port: int = Field(514, ge=1, le=65535)
    protocol: Literal["udp", "tcp", "tls"] = "udp"


# People

def tags_of(body):
    """Who administers can change the tags, so limiting them would only seem to."""
    return json.dumps([] if body.role == "admin" else sorted(set(body.tags)))


def describe(role, tags):
    return role + (f" ({', '.join(json.loads(tags))})" if json.loads(tags) else "")


def person_of(db, user_id):
    row = db.one("SELECT * FROM users WHERE id = ?", user_id)
    if not row:
        raise Problem(404, "not_found")
    return row


def keep_an_admin(db, user_id):
    """One with a password here: the service of the company may stop working."""
    if not db.one("SELECT 1 FROM users WHERE id != ? AND role = 'admin' AND disabled = 0 AND sso = '' AND password != ''", user_id):
        raise Problem(409, "last_admin")


def new_link(app, user_id):
    token, digest, until = auth.invitation()
    app.db.update("users", user_id, invite=digest, invite_until=until)
    return {"id": user_id, "token": token, "until": until}


@private.get("/users")
async def list_users(request: Request):
    db = request.app.state.db
    keys = {r["user_id"] for r in db.all("SELECT DISTINCT user_id FROM passkeys")}
    return [{"id": r["id"], "name": r["name"], "role": r["role"], "tags": json.loads(r["tags"]), "disabled": bool(r["disabled"]),
             "external": bool(r["sso"]), "second_factor": bool(r["totp"]), "passkeys": r["id"] in keys, "seen": r["seen"],
             "invited": r["invite_until"] if r["invite"] and r["invite_until"] > time.time() else None,
             "ready": bool(r["sso"] or r["password"])} for r in db.all("SELECT * FROM users ORDER BY name")]


@private.post("/users", status_code=201)
async def add_user(body: NewPerson, user: User, request: Request):
    app = request.app.state
    tags = tags_of(body)
    number = app.db.insert("users", name=body.name, password="", role=body.role, tags=tags, language=user["language"], created=time.time())
    app.db.audit(user["name"], "user_added", f"{body.name}: {describe(body.role, tags)}")
    return new_link(app, number)


@private.put("/users/{user_id}")
async def edit_user(user_id: int, body: Person, user: User, request: Request):
    app = request.app.state
    row, tags = person_of(app.db, user_id), tags_of(body)
    if row["sso"] and (body.role, tags) != (row["role"], row["tags"]):
        raise Problem(409, "managed_elsewhere")
    if body.disabled and user_id == user["id"]:
        raise Problem(409, "yourself")
    if row["role"] == "admin" and (body.role != "admin" or body.disabled):
        keep_an_admin(app.db, user_id)
    app.db.update("users", user_id, role=body.role, tags=tags, disabled=int(body.disabled))
    if body.disabled:
        app.sessions.close_all(user_id)
    app.db.audit(user["name"], "user_edited", f"{row['name']}: {describe(body.role, tags)}{', disabled' if body.disabled else ''}")


@private.post("/users/{user_id}/link")
async def link_for(user_id: int, user: User, request: Request):
    """To choose the password, the first time or when it is forgotten."""
    app = request.app.state
    row = person_of(app.db, user_id)
    if row["sso"]:
        raise Problem(409, "managed_elsewhere")
    app.db.audit(user["name"], "link_made", row["name"])
    return new_link(app, user_id)


@private.post("/users/{user_id}/second-factor/remove")
async def remove_factor_of(user_id: int, user: User, request: Request):
    """The phone was lost. What they opened with it is closed."""
    app = request.app.state
    row = person_of(app.db, user_id)
    if user_id == user["id"]:       # for oneself it asks for the code
        raise Problem(409, "yourself")
    app.db.update("users", user_id, totp=None, recovery="[]")
    app.db.run("DELETE FROM passkeys WHERE user_id = ?", user_id)
    app.sessions.close_all(user_id)
    app.db.audit(user["name"], "second_factor_reset", row["name"])


@private.delete("/users/{user_id}")
async def delete_user(user_id: int, user: User, request: Request):
    db = request.app.state.db
    row = person_of(db, user_id)
    if user_id == user["id"]:
        raise Problem(409, "yourself")
    if row["role"] == "admin":
        keep_an_admin(db, user_id)
    db.run("DELETE FROM users WHERE id = ?", user_id)
    db.audit(user["name"], "user_deleted", row["name"])


@private.get("/security")
async def get_security(request: Request):
    return {"second_factor": second_factor_required(request.app.state.db)}


@private.put("/security")
async def put_security(body: Security, user: User, request: Request):
    if body.second_factor and not user["strong"]:     # who asks for it would be the first one left outside
        raise Problem(409, "second_factor_first")
    save_setting(request.app.state.db, "security", body.model_dump())
    request.app.state.db.audit(user["name"], "second_factor_for_all" if body.second_factor else "second_factor_optional")


# Keys for programs

@private.get("/api-keys")
async def list_api_keys(request: Request):
    return [{**r, "tags": json.loads(r["tags"])} for r in request.app.state.db.all(
        "SELECT id, name, start, role, tags, created, created_by, expires, used FROM api_keys ORDER BY name")]


@private.post("/api-keys", status_code=201)
async def add_api_key(body: NewApiKey, user: User, request: Request):
    """It is shown now and never again."""
    app, tags = request.app.state, json.dumps(sorted(set(body.tags)))
    token, number = app.api_keys.add(name=body.name, role=body.role, tags=tags, created_by=user["name"],
                                     expires=time.time() + body.days * 86400 if body.days else None)
    app.db.audit(user["name"], "api_key_added", f"{body.name}: {describe(body.role, tags)}")
    return {"id": number, "key": token}


@private.delete("/api-keys/{key_id}")
async def delete_api_key(key_id: int, user: User, request: Request):
    db = request.app.state.db
    row = db.one("SELECT name FROM api_keys WHERE id = ?", key_id)
    if not row:
        raise Problem(404, "not_found")
    db.run("DELETE FROM api_keys WHERE id = ?", key_id)
    db.audit(user["name"], "api_key_deleted", row["name"])


# The account of the company

def back_to(request):
    """The address of this request: the service only accepts the ones it was told."""
    return f"{request.url.scheme}://{request.headers.get('host', '')}/api/sso/callback"


@private.get("/sso")
async def get_sso(request: Request):
    return {**request.app.state.sso.public(), "back": back_to(request)}


@private.put("/sso")
async def put_sso(body: Service, user: User, request: Request):
    app = request.app.state
    saved = app.sso.read()
    # As with sudo: a saved secret is not sent anywhere else.
    if body.secret is None and saved["secret"] and (saved["issuer"], saved["client_id"]) != (body.issuer, body.client_id):
        raise Problem(400, "secret_again")
    if body.enabled:
        if not body.issuer or not body.client_id or not (body.secret or body.secret is None and saved["secret"]):
            raise Problem(422, "invalid", field="issuer" if not body.issuer else "client_id" if not body.client_id else "secret")
        if not body.rules:
            raise Problem(422, "no_rules")
        app.sso.known.clear()
        await in_thread(app.sso.discover, body.issuer)
    values = body.model_dump(exclude={"secret"})
    for rule in values["rules"]:
        rule["tags"] = [] if rule["role"] == "admin" else sorted(set(rule["tags"]))
    app.sso.save(values, body.secret)
    app.db.audit(user["name"], "sso_changed", "; ".join(f"{r['who']}: {describe(r['role'], json.dumps(r['tags']))}" for r in values["rules"]) if body.enabled else "off")


@public.get("/sso/start")
async def start_sso(request: Request):
    app = request.app.state
    saved = app.sso.read()
    if not saved["enabled"]:
        raise Problem(404, "not_found")
    try:
        found = await in_thread(app.sso.discover, saved["issuer"])
    except UserError as error:
        return failed(app, "sso_failed", str(error))
    place, browser = app.sso.begin(saved, found, back_to(request))
    reply = RedirectResponse(place, 303)
    # Lax and not strict: the person comes back from another site.
    reply.set_cookie("sso", browser, max_age=600, httponly=True, samesite="lax", secure=request.url.scheme == "https", path="/api/sso")
    return reply


def failed(app, code, detail, name="?"):
    app.db.audit(name, "login_failed", f"sso: {detail}"[:500])
    reply = RedirectResponse(f"/#/sso/{code}", 303)
    reply.delete_cookie("sso", path="/api/sso")
    return reply


@public.get("/sso/callback")
async def finish_sso(request: Request, code: str = "", state: str = "", error: str = ""):
    app = request.app.state
    saved = app.sso.read()
    try:
        if not saved["enabled"]:
            raise Refused("sso_failed", "it is off")
        started = app.sso.take(state, request.cookies.get("sso", ""))
        if error or not code:
            raise Refused("sso_failed", error or "no code")
        said = await in_thread(app.sso.finish, saved, app.sso.secret(saved), started, code)
        user = app.sso.enter(saved, said)
    except Refused as reason:
        return failed(app, reason.code, str(reason))
    except UserError as reason:
        return failed(app, "sso_failed", str(reason))
    app.db.audit(user["name"], "login_sso", describe(user["role"], user["tags"]))
    reply = RedirectResponse("/", 303)
    reply.delete_cookie("sso", path="/api/sso")
    open_session(request, reply, user["id"], strong=True)
    return reply


# What each one did

@private.get("/audit")
async def get_audit(request: Request, before: int | None = None, since: float | None = None, until: float | None = None,
                    user: str = "", action: str = "", text: str = ""):
    return trail.search(request.app.state.db, before, since, until, user, action, text)


@private.get("/audit/options")
async def audit_options(request: Request):
    db = request.app.state.db
    return {name + "s": [r[name] for r in db.all(f"SELECT DISTINCT {name} FROM audit ORDER BY {name} COLLATE NOCASE LIMIT 500")] for name in ("user", "action")}


@private.get("/audit/export")
async def export_audit(who: User, request: Request, since: float | None = None, until: float | None = None,
                       user: str = "", action: str = "", text: str = ""):
    db = request.app.state.db
    rows = trail.search(db, None, since, until, user, action, text, 100_000)
    db.audit(who["name"], "audit_exported", str(len(rows)))
    return Response(trail.table(rows), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{PROJECT}-audit-{time.strftime("%Y-%m-%d")}.csv"'})


@private.get("/audit/forward")
async def get_forward(request: Request):
    return request.app.state.forwarder.status()


@private.put("/audit/forward")
async def put_forward(body: Forward, user: User, request: Request):
    if body.enabled and not body.host:
        raise Problem(422, "invalid", field="address")
    app = request.app.state
    await app.forwarder.configure(body.model_dump())
    app.db.audit(user["name"], "forward_changed", f"{body.protocol}: {body.host}:{body.port}" if body.enabled else "off")


# For other programs: one look at everything

def overview(app, mine):
    hosts, ends = [], app.advisories.support()
    for row in app.db.all("SELECT * FROM hosts ORDER BY name"):
        if row["id"] not in mine.hosts:
            continue
        packages, risk, vitals = json.loads(row["packages"] or "[]"), json.loads(row["risk"]), json.loads(row["vitals"])
        hosts.append({"name": row["name"], "status": row["status"], "pending": len(packages), "security": sum(bool(p["security"]) for p in packages),
                      "exploited": risk.get("exploited", 0), "critical": risk.get("critical", 0), "reboot": bool(row["reboot"]),
                      "attention": len(health.problems(vitals, ends(json.loads(row["os"]), vitals))), "checked": row["checked"], "updated": row["updated"],
                      "disks": {d["path"]: d["used"] for d in vitals.get("disks", [])}})
    active = [r for r in app.manager.active if not mine.tags or mine.within(app.manager.row(r))]
    return hosts, active


@viewing.get("/summary")
async def summary(request: Request, mine: Mine):
    hosts, active = overview(request.app.state, mine)
    return {"hosts": len(hosts), "failed": [h["name"] for h in hosts if h["status"] == "failed"],
            "pending": sum(h["pending"] > 0 for h in hosts), "packages": sum(h["pending"] for h in hosts), "security": sum(h["security"] for h in hosts),
            "exploited": sum(h["exploited"] > 0 for h in hosts), "critical": sum(h["critical"] > 0 for h in hosts),
            "reboot": [h["name"] for h in hosts if h["reboot"]], "attention": [h["name"] for h in hosts if h["attention"]],
            "checked": min((h["checked"] or 0 for h in hosts), default=0), "running": len(active)}


METRICS = {
    "host_up_to_date": ("1 if nothing is pending", lambda h: int(not h["pending"])),
    "host_failed": ("1 if it failed the last time", lambda h: int(h["status"] == "failed")),
    "host_pending_packages": ("Packages that can be updated", lambda h: h["pending"]),
    "host_security_packages": ("Those that are about security", lambda h: h["security"]),
    "host_exploited_vulnerabilities": ("Being exploited, and with an update waiting", lambda h: h["exploited"]),
    "host_critical_vulnerabilities": ("Critical, and with an update waiting", lambda h: h["critical"]),
    "host_reboot_needed": ("1 if it has to be rebooted", lambda h: int(h["reboot"])),
    "host_last_search_seconds": ("When its updates were last searched for", lambda h: h["checked"]),
    "host_last_update_seconds": ("When it was last updated", lambda h: h["updated"]),
}


@viewing.get("/metrics")
async def metrics(request: Request, mine: Mine):
    """In the format of Prometheus."""
    hosts, active = overview(request.app.state, mine)
    label = lambda text: text.replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ")  # noqa: E731
    lines = [f"# HELP {PROJECT}_runs_in_progress Runs that have not finished", f"# TYPE {PROJECT}_runs_in_progress gauge", f"{PROJECT}_runs_in_progress {len(active)}"]
    for name, (text, value) in METRICS.items():
        lines += [f"# HELP {PROJECT}_{name} {text}", f"# TYPE {PROJECT}_{name} gauge"]
        lines += [f'{PROJECT}_{name}{{host="{label(h["name"])}"}} {value(h)}' for h in hosts if value(h) is not None]
    lines += [f"# HELP {PROJECT}_host_disk_used_percent How full each disk is", f"# TYPE {PROJECT}_host_disk_used_percent gauge"]
    lines += [f'{PROJECT}_host_disk_used_percent{{host="{label(h["name"])}",path="{label(p)}"}} {used}' for h in hosts for p, used in h["disks"].items()]
    return PlainTextResponse("\n".join(lines) + "\n", media_type="text/plain; version=0.0.4")
