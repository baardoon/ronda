"""HTTP API and the static files of the interface."""
import asyncio
import contextlib
import json
import logging
import os
import re
import sqlite3
import tempfile
import time
import uuid
from importlib.metadata import version
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import unquote
from zoneinfo import available_timezones

import segno
from fastapi import Cookie, Depends, FastAPI, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from starlette.requests import HTTPConnection
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware
from pydantic import Base64Bytes, Field, StringConstraints

from . import auth, copies, fleet, health, importing, notify, passkeys, recipes, reports, repositories, trail, vault
from .advisories import Advisories
from .channels import CHANNELS, TOKEN
from .db import ADDRESS, Database
from .errors import UserError
from .gate import (PROJECT, ApiKeys, Body, Mine, Password, Problem, Tag, Text, User, UserName, client, complete, confirm_password,
                   held_back, must, open_session, operating, own, private, public, second_factor_required, viewing, with_password)
from .integrations import PLATFORMS, PROVIDERS
from .manager import LIMITS, ROWS, InUse, Manager, output, seen
from .messages import LANGUAGES, PHRASES
from .releases import Releases
from .schedules import Scheduler, next_time
from .sso import Sso
from .state import ALL_STEPS

from . import people  # noqa: E402, F401  its routes

log = logging.getLogger("uvicorn.error")
FRONTEND = Path(__file__).resolve().parents[2] / "frontend" / "dist"
HEADERS = {
    "Content-Security-Policy": "default-src 'self'; img-src 'self' data:; object-src 'none'; "
                               "base-uri 'none'; form-action 'self'; frame-ancestors 'none'",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
}


COLUMN = re.compile(r"^c[0-9]{1,5}$")   # of a playbook


DOMAIN = re.compile(r"^(?=.*[a-z])[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+$")


class TooBig(HTTPException):
    """Of this kind because the others become a 400 while the body is read."""


Address = Annotated[str, StringConstraints(strip_whitespace=True, max_length=253), must(fleet.valid_address)]
Port = Annotated[int, Field(ge=1, le=65535)]
Language = Literal[LANGUAGES]


class Setup(Body):
    code: str = Field(max_length=100)
    name: UserName
    password: Password
    language: Language = "en"


class Login(Body):
    name: str = Field(max_length=64)
    password: str = Field(max_length=256)
    code: str = Field("", max_length=20)


class PasswordOnly(Body):
    password: str = Field(max_length=256)


class Code(Body):
    code: str = Field(max_length=20)


class PasswordAndCode(PasswordOnly):
    code: str = Field("", max_length=20)


Encoded = Annotated[str, Field(max_length=8192)]


class NewPasskey(Body):
    name: Text
    client_data: Encoded
    device_data: Encoded
    public: Encoded


class PasskeyLogin(Body):
    id: Encoded
    client_data: Encoded
    device_data: Encoded
    signature: Encoded


class NewPassword(Body):
    current: str = Field(max_length=256)
    password: Password


class Profile(Body):
    language: Language


class NewKey(Body):
    name: Text
    private: str = Field("", max_length=20_000)   # empty: create one
    passphrase: str = Field("", max_length=256)


class Scan(Body):
    address: Address
    port: Port = 22


class Tags(Body):
    hosts: list[int] = Field(min_length=1, max_length=1000)
    add: list[Tag] = Field([], max_length=20)
    remove: list[Tag] = Field([], max_length=20)


class HostBody(Body):
    name: Annotated[str, StringConstraints(strip_whitespace=True), must(fleet.valid_name)]
    address: Address
    port: Port = 22
    system: Literal["linux", "windows"] = "linux"
    icon: Annotated[str, Field(max_length=32, pattern=r"^[a-z0-9 -]*$")] = ""    # empty: the one of its system
    user: Annotated[str, StringConstraints(strip_whitespace=True, max_length=100)]
    key_id: int
    sudo_password: str | None = Field(None, max_length=256)   # None: leave as it is
    host_key: Annotated[str, Field(max_length=2000), must(fleet.HOST_KEY.match)]
    critical: bool = False
    is_self: bool = False
    often_off: bool = False
    depends: list[int] = Field([], max_length=50)             # hosts it needs
    tags: list[Tag] = Field([], max_length=20)
    checks: list[Annotated[dict, must(fleet.valid_check)]] = Field([], max_length=20)
    policy_id: int | None = None                              # None: the default one
    integration_id: int | None = None
    snapshot_ref: Annotated[str, Field(max_length=64, pattern=r"^[A-Za-z0-9_.:/-]*$")] = ""
    backup: Annotated[str, StringConstraints(strip_whitespace=True, max_length=1000), must(str.isprintable)] = ""


class SnapshotNote(Body):
    note: Annotated[str, StringConstraints(strip_whitespace=True, max_length=200), must(str.isprintable)] = ""
    keep: bool = False


class NewSnapshot(SnapshotNote):
    host_id: int


class Copy(Body):
    password: str = Field(max_length=256)                    # of the account
    secret: str = Field(min_length=12, max_length=256)       # of the file


class Hours(Body):
    days: list[Annotated[int, Field(ge=0, le=6)]] = Field(min_length=1, max_length=7)
    since: str = Field(pattern=r"^([01][0-9]|2[0-3]):[0-5][0-9]$")
    until: str = Field(pattern=r"^([01][0-9]|2[0-3]):[0-5][0-9]$")
    timezone: Annotated[str, must(lambda name: name in available_timezones())]


class PolicyBody(Body):
    name: Text
    security_only: bool = False
    exclude: list[Annotated[str, Field(pattern=r"^[A-Za-z0-9*?][A-Za-z0-9.+*?-]*$", max_length=100)]] = \
        Field([], max_length=100)
    snapshot: Literal["available", "always", "never"] = "available"
    snapshot_days: Annotated[int, Field(ge=0, le=365)] | None = None      # None: what Settings says. 0: never deleted
    snapshot_max: int = Field(0, ge=0, le=100)                            # 0: no limit
    auto_rollback: bool = False
    reboot: Literal["never", "needed", "always"] = "never"
    removals: Literal["allow", "stop"] = "allow"
    restart_services: bool = True
    keep_services: list[Annotated[str, Field(pattern=r"^[A-Za-z0-9*?][A-Za-z0-9_.@:+*?-]*$", max_length=100)]] = \
        Field([], max_length=100)
    clean: bool = False
    min_free_mb: int = Field(500, ge=50, le=100_000)
    check_seconds: int = Field(25, ge=0, le=1800)
    hours: Hours | None = None                                            # when its hosts can be touched. None: always


class Connection(Body):
    kind: Annotated[str, must(lambda kind: kind in PROVIDERS)]
    config: dict[Annotated[str, Field(max_length=32)], Annotated[str, Field(max_length=500)]]


class IntegrationBody(Connection):
    name: Text
    secret: str | None = Field(None, max_length=500)          # None: leave as it is


class Confirmation(Body):
    name: str = Field(max_length=64)


class NewRun(Body):
    kind: Literal["search", "update", "reboot"]
    hosts: list[int] = Field(min_length=1, max_length=1000)
    force: bool = False      # outside the hours of their policies too


class Retry(Body):
    hosts: list[str] = Field([], max_length=1000)


class Wave(Body):
    tag: Tag
    wait: int = Field(ge=0, le=720)     # hours from when it ends well until the next one


class WaveAction(Body):
    action: Literal["now", "cancel"]


class Switch(Body):
    check: bool


class ImportFrom(Body):
    text: str = Field("", max_length=1_000_000)
    integration_id: int | None = None


class ScheduleBody(Body):
    name: Text
    enabled: bool = True
    kind: Literal["search", "update", "reboot", "playbook", "report"]
    waves: list[Wave] = Field([], max_length=5)      # those that go first, by their tag; then, the rest
    repository_id: int | None = None
    playbook: str = Field("", max_length=500)
    snapshot: bool = False
    days: list[Annotated[int, Field(ge=0, le=6)]] = Field(min_length=1, max_length=7)   # 0 is Monday
    weeks: list[Annotated[int, Field(ge=1, le=5)]] = Field([], max_length=5)   # of the month; 5 is the last. Empty: all
    until: str = Field("", pattern=r"^(([01][0-9]|2[0-3]):[0-5][0-9])?$")      # no more hosts are started after it
    without: Annotated[str, StringConstraints(strip_whitespace=True, max_length=32)] = ""
    parallel: Annotated[int, Field(ge=1, le=50)] | None = None                 # None: what Settings says
    max_failures: Annotated[int, Field(ge=0, le=1000)] | None = None
    time: str = Field(pattern=r"^([01][0-9]|2[0-3]):[0-5][0-9]$")
    timezone: Annotated[str, must(lambda name: name in available_timezones())]
    target: Literal["all", "tag", "hosts"] = "all"
    tag: Annotated[str, StringConstraints(strip_whitespace=True, max_length=32)] = ""
    hosts: list[int] = Field([], max_length=1000)


class ChannelBody(Body):
    kind: Annotated[str, must(lambda kind: kind in CHANNELS)]
    name: Text
    config: dict[Annotated[str, Field(max_length=32)], Annotated[str, Field(max_length=1000)]] = {}
    secret: str | None = Field(None, max_length=2000)         # None: leave as it is
    wanted: Literal["problems", "changes", "always"] = "problems"


GitSecret = Annotated[str, StringConstraints(strip_whitespace=True, max_length=2000), must(str.isprintable)]


class RepositoryEdit(Body):
    name: Text
    login: Annotated[str, StringConstraints(strip_whitespace=True, max_length=100), must(str.isprintable)] = ""
    secret: GitSecret | None = None          # None: leave as it is
    vault: GitSecret | None = None
    key_id: int | None = None


class GitUrl(Body):
    url: Annotated[str, StringConstraints(strip_whitespace=True, max_length=500), must(repositories.valid_url)]


class RepositoryBody(RepositoryEdit, GitUrl):
    branch: Annotated[str, StringConstraints(strip_whitespace=True, max_length=200),
                      must(lambda name: not name or repositories.BRANCH.match(name))] = ""
    host_key: Annotated[str, Field(max_length=2000), must(lambda key: not key or fleet.HOST_KEY.match(key))] = ""


def plain_path(name):
    """Inside the folder, and without surprises for Git or for who reads it."""
    parts = name.split("/")
    return name.isprintable() and "\\" not in name and all(p not in ("", ".", "..") and p.lower() != ".git" for p in parts)


class UploadedFile(Body):
    path: Annotated[str, Field(min_length=1, max_length=300), must(plain_path)]
    content: Base64Bytes


class Files(Body):
    files: list[UploadedFile] = Field(min_length=1, max_length=1000)


class Upload(Files):
    name: Text
    vault: GitSecret | None = None


class Approval(Body):
    commit: str = Field(pattern=r"^[0-9a-f]{40}$")


class NewPlaybookRun(Body):
    playbook: str = Field(max_length=500)
    hosts: list[int] = Field(min_length=1, max_length=1000)
    check: bool = False
    snapshot: bool = False


class BotToken(Body):
    token: str = Field(max_length=200)


class Limits(Body):
    parallel: int = Field(ge=LIMITS["parallel"][0], le=LIMITS["parallel"][1])
    max_consecutive_failures: int = Field(
        ge=LIMITS["max_consecutive_failures"][0], le=LIMITS["max_consecutive_failures"][1])
    step_timeout: int = Field(ge=LIMITS["step_timeout"][0], le=LIMITS["step_timeout"][1])
    snapshot_days: int = Field(7, ge=LIMITS["snapshot_days"][0], le=LIMITS["snapshot_days"][1])


class Domain(Body):
    domain: Annotated[str, StringConstraints(strip_whitespace=True, to_lower=True, max_length=253),
                      must(lambda name: not name or DOMAIN.match(name))]


class UpdateOptions(Body):
    check: bool
    auto: bool
    time: str = Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    timezone: Annotated[str, must(lambda name: name in available_timezones())]


def environment(db):
    """What this installation is for, if it is not the real one."""
    row = db.one("SELECT value FROM settings WHERE name = 'environment'")
    return json.loads(row["value"]) if row else ""


@public.get("/session")
async def session_info(request: Request, session: Annotated[str | None, Cookie()] = None):
    app = request.app.state
    user = app.sessions.user(session)
    info = {"project": PROJECT, "setup": app.setup is not None, "user": None,
            "passkeys": bool(app.db.one("SELECT 1 FROM passkeys")), "sso": app.sso.label(), "environment": environment(app.db)}
    if user:
        info.update(user=user["name"], language=user["language"], version=version(PROJECT),
                    second_factor=bool(user["totp"]), recovery_left=len(json.loads(user["recovery"])), newer=app.releases.newer() if user["role"] == "admin" else "",
                    role=user["role"], tags=json.loads(user["tags"]), external=bool(user["sso"]), held_back=held_back(app.db, user),
                    license="MIT", url=app.releases.url,
                    platforms=[{k: p[k] for k in ("id", "name", "icon")} for p in PLATFORMS])
    return info


@public.get("/manifest")
async def manifest(request: Request):
    """So that a phone can keep it among its applications."""
    name, kind = PROJECT[0].upper() + PROJECT[1:], environment(request.app.state.db)
    return {"name": f"{name} ({kind})" if kind else name, "start_url": "/", "display": "standalone",
            "background_color": "#101011", "theme_color": "#101011",
            "icons": [{"src": "/icon-512.png", "sizes": "512x512", "type": "image/png"},
                      {"src": "/icon.svg", "sizes": "any", "type": "image/svg+xml"}]}


@public.get("/phrases")
async def phrases():
    return PHRASES


@public.post("/setup")
async def setup(body: Setup, request: Request, response: Response):
    app = request.app.state
    if not app.setup:
        raise Problem(409, "already_set_up")
    if app.attempts.blocked("setup"):
        raise Problem(429, "too_many_attempts")
    if not app.setup.matches(body.code):
        app.attempts.failed("setup")
        raise Problem(403, "wrong_code")
    hashed = await auth.slow(auth.hasher.hash, body.password)
    if not app.setup:  # two at once
        raise Problem(409, "already_set_up")
    app.setup = None
    user_id = app.db.insert("users", name=body.name, password=hashed, language=body.language, created=time.time())
    app.db.audit(body.name, "setup")
    open_session(request, response, user_id)


class Invitation(Body):
    token: str = Field(max_length=100)
    password: Password


@public.post("/invitation")
async def accept_invitation(body: Invitation, request: Request, response: Response):
    """Whoever has the link chooses the password. It works once."""
    app, key = request.app.state, ("invitation", client(request))
    if app.attempts.blocked(key):
        raise Problem(429, "too_many_attempts")
    if not auth.invited(app.db, body.token):
        app.attempts.failed(key)
        raise Problem(403, "link_expired")
    hashed = await auth.slow(auth.hasher.hash, body.password)
    user = auth.invited(app.db, body.token)
    if not user:    # two at once
        raise Problem(403, "link_expired")
    app.db.update("users", user["id"], password=hashed, invite="", invite_until=0)
    app.sessions.close_all(user["id"])
    app.db.audit(user["name"], "link_used")
    if user["totp"]:        # the link is only in place of the password
        return {"user": user["name"]}
    open_session(request, response, user["id"])
    return {}


@public.post("/restore")
async def restore(request: Request):
    """Instead of the first user: the copy of another installation, which is the body."""
    app = request.app.state
    if not app.setup:
        raise Problem(409, "already_set_up")
    if app.attempts.blocked("setup"):
        raise Problem(429, "too_many_attempts")
    if not app.setup.matches(unquote(request.headers.get("x-setup-code", ""))):
        app.attempts.failed("setup")
        raise Problem(403, "wrong_code")
    data = await request.body()
    with tempfile.TemporaryDirectory(prefix="restore-") as folder:
        async with app.slow_copies:
            await asyncio.to_thread(copies.unpack, data, unquote(request.headers.get("x-copy-password", "")), folder)
        if not app.setup:  # meanwhile, someone has created the user
            raise Problem(409, "already_set_up")
        copies.install(folder, app.manager.data_dir, app.db, app.vault)
    app.setup = None
    app.proxies.trust(saved_domain(app.db)["proxy"])
    app.db.audit("system", "restored")


def second_factor(app, user, code):
    """Asked only after the password, so what it says does not help a stranger."""
    code = code.strip().replace(" ", "")
    if app.attempts_code.blocked(user["id"]):
        raise Problem(429, "too_many_attempts")
    if not code:
        raise Problem(403, "code_required")
    # Read again: another request may have used the same code meanwhile.
    user = app.db.one("SELECT * FROM users WHERE id = ?", user["id"])
    step = auth.check_totp(app.vault.decrypt(user["totp"]), code, user["totp_last"])
    if step:
        app.db.update("users", user["id"], totp_last=step)
        return
    left = auth.use_recovery_code(user["recovery"], code)
    if left is None:
        app.attempts_code.failed(user["id"])
        app.db.audit(user["name"], "code_failed")
        raise Problem(403, "wrong_code")
    app.db.update("users", user["id"], recovery=left)
    app.db.audit(user["name"], "recovery_code_used")


@public.post("/login")
async def login(body: Login, request: Request, response: Response):
    app = request.app.state
    # Per address and user, so a stranger cannot lock the owner out from elsewhere;
    # and per user, more generous, against many addresses at once.
    keys = [(app.attempts, (client(request), body.name.lower())), (app.attempts_wide, body.name.lower())]
    if any(limit.blocked(key) for limit, key in keys):
        raise Problem(429, "too_many_attempts")
    user = app.db.one("SELECT * FROM users WHERE name = ?", body.name)
    if not await auth.slow(auth.check_password, user and user["password"], body.password):
        for limit, key in keys:
            limit.failed(key)
        app.db.audit(body.name if user else "?", "login_failed")
        raise Problem(403, "wrong_login")
    if user["totp"]:
        second_factor(app, user, body.code)
    if user["disabled"]:
        raise Problem(403, "disabled")
    app.db.update("users", user["id"], seen=time.time())
    app.db.audit(user["name"], "login")
    open_session(request, response, user["id"], strong=bool(user["totp"]))


@public.post("/logout")
async def logout(request: Request, response: Response, session: Annotated[str | None, Cookie()] = None):
    request.app.state.sessions.close(session)
    response.delete_cookie("session", path="/api")


@own.put("/password", dependencies=[Depends(with_password)])
async def change_password(body: NewPassword, user: User, request: Request, response: Response):
    app = request.app.state
    await confirm_password(app, user, body.current)
    hashed = await auth.slow(auth.hasher.hash, body.password)
    app.db.update("users", user["id"], password=hashed)
    app.sessions.close_all(user["id"])
    app.db.audit(user["name"], "password_changed")
    open_session(request, response, user["id"], bool(user["strong"]))


@own.post("/second-factor/start", dependencies=[Depends(with_password)])
async def start_second_factor(body: PasswordOnly, user: User, request: Request):
    app = request.app.state
    await confirm_password(app, user, body.password)
    if user["totp"]:
        raise Problem(409, "already_set_up")
    app.new_factors[user["id"]] = secret = auth.new_secret()
    name = PROJECT[0].upper() + PROJECT[1:]
    return {"secret": secret, "image": segno.make(auth.totp_uri(name, user["name"], secret), error="m").svg_data_uri(scale=5, border=3, light="#fff")}


@own.post("/second-factor", dependencies=[Depends(with_password)])
async def set_second_factor(body: Code, user: User, request: Request, response: Response):
    """Only once the phone gives a good code: nobody is left outside by a bad scan."""
    app = request.app.state
    secret = app.new_factors.get(user["id"])
    step = secret and auth.check_totp(secret, body.code.replace(" ", ""))
    if not step:
        raise Problem(403, "wrong_code")
    del app.new_factors[user["id"]]
    codes, saved = auth.recovery_codes()
    app.db.update("users", user["id"], totp=app.vault.encrypt(secret), totp_last=step, recovery=saved)
    app.sessions.close_all(user["id"])   # those opened with the password alone
    app.db.audit(user["name"], "second_factor_on")
    open_session(request, response, user["id"], strong=True)
    return {"recovery": codes}


@own.post("/second-factor/remove", dependencies=[Depends(with_password)])
async def remove_second_factor(body: Login, user: User, request: Request):
    app = request.app.state
    await confirm_password(app, user, body.password)
    if second_factor_required(app.db):
        raise Problem(409, "second_factor_required")
    if user["totp"]:
        second_factor(app, user, body.code)
        app.db.update("users", user["id"], totp=None, recovery="[]")
        app.db.audit(user["name"], "second_factor_off")


# Passkeys: instead of the password and the second factor, because the device asks who you are.

def site_name(request):
    return request.headers.get("host", "").rsplit(":", 1)[0].lower()


@public.post("/passkeys/challenge")
async def passkey_challenge(request: Request):
    return {"challenge": request.app.state.challenges.new("login")}


@public.post("/passkeys/login")
async def passkey_login(body: PasskeyLogin, request: Request, response: Response):
    app, key = request.app.state, ("passkey", client(request))
    if app.attempts.blocked(key):
        raise Problem(429, "too_many_attempts")
    saved = app.db.one("SELECT passkeys.*, users.name AS user, users.disabled FROM passkeys JOIN users ON users.id = user_id"
                       " WHERE credential = ?", body.id)
    try:
        if not saved:
            raise passkeys.Rejected("unknown")
        counter = passkeys.verify(app.challenges, "login", saved, *map(
            passkeys.decode, (body.client_data, body.device_data, body.signature)))
    except passkeys.Rejected as reason:
        app.attempts.failed(key)
        app.db.audit(saved["user"] if saved else "?", "login_failed", f"passkey: {reason}")
        raise Problem(403, "wrong_passkey") from None
    if saved["disabled"]:
        raise Problem(403, "disabled")
    app.db.update("passkeys", saved["id"], counter=counter, used=time.time())
    app.db.update("users", saved["user_id"], seen=time.time())
    app.db.audit(saved["user"], "login_passkey", saved["name"])
    open_session(request, response, saved["user_id"], strong=True)


@own.get("/passkeys")
async def list_passkeys(user: User, request: Request):
    return request.app.state.db.all("SELECT id, name, origin, created, used FROM passkeys WHERE user_id = ? ORDER BY id", user["id"])


@own.post("/passkeys/start", dependencies=[Depends(with_password), Depends(complete)])
async def start_passkey(body: PasswordAndCode, user: User, request: Request):
    """It will open the door on its own, so it asks for all that the door asks for now."""
    app = request.app.state
    await confirm_password(app, user, body.password)
    if user["totp"]:
        second_factor(app, user, body.code)
    mine = app.db.all("SELECT credential FROM passkeys WHERE user_id = ?", user["id"])
    return {"challenge": app.challenges.new(f"new:{user['id']}"), "algorithms": passkeys.ALGORITHMS,
            "user": passkeys.encode(f"{PROJECT}:{user['id']}".encode()), "name": user["name"],
            "known": [row["credential"] for row in mine]}


@own.post("/passkeys", dependencies=[Depends(with_password), Depends(complete)], status_code=201)
async def add_passkey(body: NewPasskey, user: User, request: Request):
    app = request.app.state
    try:
        new = passkeys.register(app.challenges, f"new:{user['id']}", site_name(request), *map(
            passkeys.decode, (body.client_data, body.device_data, body.public)))
    except passkeys.Rejected as reason:
        log.warning("A passkey was not accepted: %s", reason)
        raise Problem(403, "wrong_passkey") from None
    app.db.insert("passkeys", user_id=user["id"], name=body.name, created=time.time(), **new)
    app.db.audit(user["name"], "passkey_added", body.name)


@own.delete("/passkeys/{passkey_id}")
async def delete_passkey(passkey_id: int, user: User, request: Request):
    db = request.app.state.db
    saved = db.one("SELECT * FROM passkeys WHERE id = ? AND user_id = ?", passkey_id, user["id"])
    if not saved:
        raise Problem(404, "not_found")
    db.run("DELETE FROM passkeys WHERE id = ?", passkey_id)
    db.audit(user["name"], "passkey_deleted", saved["name"])


@own.put("/profile")
async def profile(body: Profile, user: User, request: Request):
    request.app.state.db.update("users", user["id"], language=body.language)


# Keys. The private part goes in and never comes out.

@private.get("/keys")
async def list_keys(request: Request):
    return request.app.state.db.all(
        "SELECT id, name, public, created, (SELECT count(*) FROM hosts WHERE key_id = keys.id) AS hosts"
        " FROM keys ORDER BY name")


@private.post("/keys", status_code=201)
async def add_key(body: NewKey, user: User, request: Request):
    app = request.app.state
    if body.private.strip():
        try:
            pair = await asyncio.to_thread(vault.import_key, body.private, body.passphrase, PROJECT)
        except UserError as error:
            raise Problem(400, "bad_key", str(error)) from None
    else:
        pair = vault.generate_key(PROJECT)
    key_id = app.db.insert("keys", name=body.name, private=app.vault.encrypt(pair[0]), public=pair[1],
                           created=time.time())
    app.db.audit(user["name"], "key_added", body.name)
    return {"id": key_id, "name": body.name, "public": pair[1]}


@private.delete("/keys/{key_id}")
async def delete_key(key_id: int, user: User, request: Request):
    db = request.app.state.db
    key = db.one("SELECT name FROM keys WHERE id = ?", key_id)
    if not key:
        raise Problem(404, "not_found")
    if db.one("SELECT 1 FROM hosts WHERE key_id = ?1 UNION SELECT 1 FROM repositories WHERE key_id = ?1", key_id):
        raise Problem(409, "key_in_use")
    db.run("DELETE FROM keys WHERE id = ?", key_id)
    db.audit(user["name"], "key_deleted", key["name"])


# Hosts

def public_host(row, busy, ends):
    row = {k: v for k, v in row.items() if k not in ("sudo_password", "private")} | {
        "has_sudo_password": bool(row["sudo_password"]), "fingerprint": fleet.fingerprint(row["host_key"]),
        "busy": row["name"] in busy}
    for name in ("tags", "checks", "packages", "left_out"):
        row[name] = json.loads(row[name]) if row[name] else ([] if name != "packages" else None)
    for name in ("os", "risk", "vitals", "depends"):
        row[name] = json.loads(row[name])
    row["support_end"] = ends(row["os"], row["vitals"])
    row["health"] = health.problems(row["vitals"], row["support_end"])
    row["waiting"] = json.loads(row["waiting"]) if row["waiting"] else None
    for name in ("critical", "is_self", "reboot", "often_off"):
        row[name] = bool(row[name])
    return row


@viewing.get("/hosts")
async def list_hosts(request: Request, mine: Mine):
    app = request.app.state
    busy = app.manager.busy_hosts()
    ends = app.advisories.support()
    rebooted = {r["host_id"]: r["time"] for r in app.db.all(
        "SELECT host_id, MAX(time) AS time FROM history WHERE kind = 'reboot' AND status IN ('ok', 'changed') GROUP BY host_id")}
    hosts = [public_host(r, busy, ends) | {"rebooted": rebooted.get(r["id"])}
             for r in app.db.all("SELECT * FROM hosts ORDER BY critical, name") if r["id"] in mine.hosts]
    for host in hosts:
        host["depends"] = [i for i in host["depends"] if i in mine.hosts]
        # Those of the machine it was before, if it was changed, cannot be used.
        host["snapshots"] = app.db.all(
            "SELECT id, name, run_id, created, error FROM snapshots WHERE host_id = ? AND integration_id = ? AND ref = ?"
            " ORDER BY created DESC", host["id"], host["integration_id"], host["snapshot_ref"])
    return hosts


@private.post("/hosts/scan")
async def scan_host(body: Scan):
    try:
        key = await asyncio.to_thread(fleet.scan, body.address, body.port)
    except (UserError, OSError, TimeoutError) as error:
        raise Problem(400, "no_ssh", str(error)) from None
    return {"host_key": key, "fingerprint": fleet.fingerprint(key)}


def in_circle(app, host_id, depends):
    """Whether some of those it needs, or the ones they need, needs it."""
    needs = {r["id"]: json.loads(r["depends"]) for r in app.db.all("SELECT id, depends FROM hosts")}
    left, seen_already = list(depends), set()
    while left:
        number = left.pop()
        if number == host_id:
            return True
        if number not in seen_already:
            seen_already.add(number)
            left += needs.get(number, [])
    return False


@private.post("/hosts/import")
async def propose_hosts(body: ImportFrom, request: Request):
    """Only what there is: each one is added later like any other, after confirming its fingerprint."""
    app = request.app.state
    if body.integration_id:
        provider = app.manager.provider(body.integration_id)
        found = await asyncio.to_thread(importing.from_platform, provider)
        found = [{**f, "integration_id": body.integration_id if f["ref"] else None} for f in found]
    else:
        found = await asyncio.to_thread(importing.from_inventory, body.text)
    return importing.proposed(found, app.db.all("SELECT name, address, port, integration_id, snapshot_ref FROM hosts"))


def host_values(body, app, host_id=None):
    windows = body.system == "windows"
    if not (fleet.WINDOWS_USER if windows else fleet.USER).match(body.user):
        raise Problem(422, "invalid", field="user")
    if windows and any(c["type"] == "container" for c in body.checks):
        raise Problem(422, "invalid", field="checks")
    if not app.db.one("SELECT 1 FROM keys WHERE id = ?", body.key_id):
        raise Problem(400, "no_key")
    if body.policy_id and not app.db.one("SELECT 1 FROM policies WHERE id = ?", body.policy_id):
        raise Problem(400, "not_found")
    if body.integration_id and not app.db.one("SELECT 1 FROM integrations WHERE id = ?", body.integration_id):
        raise Problem(400, "not_found")
    if bool(body.integration_id) != bool(body.snapshot_ref):
        raise Problem(422, "no_guest")
    values = body.model_dump(exclude={"sudo_password"})
    if not set(body.depends) <= {r["id"] for r in app.db.all("SELECT id FROM hosts")} or in_circle(app, host_id, body.depends):
        raise Problem(422, "circle", field="depends")
    values.update(tags=json.dumps(sorted(set(body.tags))), checks=json.dumps(body.checks), depends=json.dumps(sorted(set(body.depends))))
    if body.sudo_password is not None:
        values["sudo_password"] = app.vault.encrypt(body.sudo_password)
    return values


@private.post("/hosts", status_code=201)
async def add_host(body: HostBody, user: User, request: Request):
    app = request.app.state
    host_id = app.db.insert("hosts", created=time.time(), **host_values(body, app))
    app.db.audit(user["name"], "host_added", body.name)
    return {"id": host_id}


@private.post("/hosts/tags")
async def tag_hosts(body: Tags, user: User, request: Request):
    """All or none: nothing is changed if one of them cannot be."""
    db, changes = request.app.state.db, {}
    for host_id in dict.fromkeys(body.hosts):
        row = db.one("SELECT tags FROM hosts WHERE id = ?", host_id)
        if not row:
            raise Problem(404, "not_found")
        kept = [tag for tag in json.loads(row["tags"]) if tag not in body.remove]
        changes[host_id] = kept + [tag for tag in dict.fromkeys(body.add) if tag not in kept]
        if len(changes[host_id]) > 20:
            raise Problem(422, "invalid", field="tags")
    for host_id, tags in changes.items():
        db.update("hosts", host_id, tags=json.dumps(tags))
    db.audit(user["name"], "hosts_tagged", ", ".join([*("+" + t for t in body.add), *("-" + t for t in body.remove)]) + f" ({len(changes)})")


def idle_host(app, host_id):
    row = app.db.one("SELECT * FROM hosts WHERE id = ?", host_id)
    if not row:
        raise Problem(404, "not_found")
    if row["name"] in app.manager.busy_hosts():
        raise Problem(409, "in_use")
    return row


@private.put("/hosts/{host_id}")
async def edit_host(host_id: int, body: HostBody, user: User, request: Request):
    app = request.app.state
    row = idle_host(app, host_id)
    # A saved password must not be sent to another machine without typing it again.
    moved = (row["address"], row["port"], row["host_key"]) != (body.address, body.port, body.host_key)
    if moved and row["sudo_password"] and body.sudo_password is None:
        raise Problem(400, "sudo_password_again")
    again = {"os": "{}"} if body.system != row["system"] else {}
    if row["waiting"] and not body.often_off:
        again["waiting"] = ""
    app.db.update("hosts", host_id, **host_values(body, app, host_id), **again)
    app.db.audit(user["name"], "host_edited", body.name)


@viewing.get("/hosts/{host_id}/history")
async def host_history(host_id: int, request: Request, mine: Mine, before: float | None = None):
    mine.check(host_id)
    rows = request.app.state.db.all(
        "SELECT run_id, time, kind, status, message, packages FROM history WHERE host_id = ? AND time < ? ORDER BY time DESC LIMIT 20",
        host_id, before or 1e12)
    return [{**r, "packages": json.loads(r["packages"])} for r in rows]


@viewing.get("/hosts/{host_id}/changes")
async def host_changes(host_id: int, request: Request, mine: Mine):
    """What is pending, with what changes in each package."""
    mine.check(host_id)
    app = request.app.state
    row = app.db.one("SELECT * FROM hosts WHERE id = ?", host_id)
    if not row:
        raise Problem(404, "not_found")
    return app.advisories.of_host(row)


@viewing.get("/vulnerabilities")
async def list_vulnerabilities(request: Request, mine: Mine):
    return request.app.state.advisories.all(mine.hosts)


@private.put("/vulnerabilities")
async def set_vulnerabilities(body: Switch, user: User, request: Request):
    request.app.state.advisories.configure(body.check)
    request.app.state.db.audit(user["name"], "settings_changed")


@operating.post("/vulnerabilities/check")
async def look_for_vulnerabilities(request: Request, mine: Mine):
    await request.app.state.advisories.look()
    return request.app.state.advisories.all(mine.hosts)


@viewing.get("/reports")
async def get_report(request: Request, mine: Mine, since: float, until: float, zone: str = "UTC", hosts: str = ""):
    """What was done between two moments. `hosts`: their ids, separated by commas; without it, all."""
    if not 0 < until - since <= 5 * 366 * 86400 or not 0 <= since < 1e11:
        raise Problem(422, "invalid")
    try:
        wanted = {int(i) for i in hosts.split(",")} if hosts else None
        if mine.tags:
            wanted = set(mine.hosts) & (wanted if wanted is not None else set(mine.hosts))
        return reports.report(request.app.state.db, since, until, zone, wanted)
    except (ValueError, KeyError, OSError):      # neither a time zone nor a list of numbers
        raise Problem(422, "invalid") from None


@operating.delete("/hosts/{host_id}/waiting")
async def forget_waiting(host_id: int, user: User, request: Request, mine: Mine):
    """What was left for when it is on again."""
    mine.check(host_id)
    db = request.app.state.db
    row = db.one("SELECT name FROM hosts WHERE id = ?", host_id)
    if not row:
        raise Problem(404, "not_found")
    db.update("hosts", host_id, waiting="")
    db.audit(user["name"], "waiting_cancelled", row["name"])


@private.delete("/hosts/{host_id}")
async def delete_host(host_id: int, user: User, request: Request):
    app = request.app.state
    row = idle_host(app, host_id)
    app.db.run("DELETE FROM hosts WHERE id = ?", host_id)
    for other in app.db.all("SELECT id, depends FROM hosts"):       # its number can be used again
        if host_id in json.loads(other["depends"]):
            app.db.update("hosts", other["id"], depends=json.dumps([i for i in json.loads(other["depends"]) if i != host_id]))
    app.db.audit(user["name"], "host_deleted", row["name"])


@operating.post("/hosts/{host_id}/test")
async def test_host(host_id: int, request: Request, mine: Mine):
    mine.check(host_id)
    app = request.app.state
    idle_host(app, host_id)
    row = app.db.one(f"{ROWS} WHERE hosts.id = ?", host_id)
    result = await app.manager.test(row)
    failed = result.status == "failed"
    app.db.update("hosts", host_id, status="failed" if failed else "ok", message=result.message, **seen(result.data))
    return {"ok": not failed, "message": result.message}


# Policies

@viewing.get("/policies")
async def list_policies(request: Request):
    rows = request.app.state.db.all(
        "SELECT *, (SELECT count(*) FROM hosts WHERE coalesce(policy_id, 1) = policies.id) AS hosts"
        " FROM policies ORDER BY id != 1, name")
    return [{**r, "hours": json.loads(r["hours"]) if r["hours"] else None, **{name: json.loads(r[name]) for name in ("exclude", "keep_services")},
             **{name: bool(r[name]) for name in ("security_only", "auto_rollback", "restart_services", "clean")}} for r in rows]


def policy_values(body):
    return {**body.model_dump(), "exclude": json.dumps(body.exclude), "keep_services": json.dumps(body.keep_services),
            "hours": body.hours.model_dump_json() if body.hours and body.hours.since != body.hours.until else ""}


@private.post("/policies", status_code=201)
async def add_policy(body: PolicyBody, user: User, request: Request):
    db = request.app.state.db
    policy_id = db.insert("policies", **policy_values(body))
    db.audit(user["name"], "policy_saved", body.name)
    return {"id": policy_id}


@private.put("/policies/{policy_id}")
async def edit_policy(policy_id: int, body: PolicyBody, user: User, request: Request):
    db = request.app.state.db
    if not db.update("policies", policy_id, **policy_values(body)):
        raise Problem(404, "not_found")
    db.audit(user["name"], "policy_saved", body.name)


@private.delete("/policies/{policy_id}")
async def delete_policy(policy_id: int, user: User, request: Request):
    db = request.app.state.db
    policy = db.one("SELECT name FROM policies WHERE id = ?", policy_id)
    if not policy:
        raise Problem(404, "not_found")
    if policy_id == 1 or db.one("SELECT 1 FROM hosts WHERE policy_id = ?", policy_id):
        raise Problem(409, "policy_in_use")
    db.run("DELETE FROM policies WHERE id = ?", policy_id)
    db.audit(user["name"], "policy_deleted", policy["name"])


# Integrations. The interface builds their forms from what each one declares.

@private.get("/integrations")
async def list_integrations(request: Request):
    rows = request.app.state.db.all(
        "SELECT id, kind, name, config, (SELECT count(*) FROM hosts WHERE integration_id = integrations.id) AS hosts,"
        " (SELECT count(*) FROM snapshots WHERE integration_id = integrations.id) AS snapshots"
        " FROM integrations ORDER BY name")
    return {"kinds": [{"kind": k, "title": p.title, "fields": p.fields, "pinned": p.pinned} for k, p in PROVIDERS.items()],
            "saved": [{**r, "config": json.loads(r["config"])} for r in rows]}


def integration_values(body):
    """The secret is declared by the integration, but it travels and is stored apart."""
    known = {f["name"] for f in PROVIDERS[body.kind].fields if not f.get("secret")} | {"fingerprint"}
    if not set(body.config) <= known:
        raise Problem(422, "invalid")
    return {k: v.strip() for k, v in body.config.items()}


@private.post("/integrations/fingerprint")
async def integration_fingerprint(body: Connection):
    provider = PROVIDERS[body.kind](integration_values(body), "")
    return {"fingerprint": await asyncio.to_thread(provider.read_fingerprint)}


async def try_integration(body, secret):
    """Nothing is saved until it works."""
    config = integration_values(body)
    await asyncio.to_thread(PROVIDERS[body.kind](config, secret).guests)
    return config


@private.post("/integrations", status_code=201)
async def add_integration(body: IntegrationBody, user: User, request: Request):
    app = request.app.state
    config = await try_integration(body, body.secret or "")
    integration_id = app.db.insert("integrations", kind=body.kind, name=body.name, config=json.dumps(config),
                                   secret=app.vault.encrypt(body.secret), created=time.time())
    app.db.audit(user["name"], "integration_saved", body.name)
    return {"id": integration_id}


@private.put("/integrations/{integration_id}")
async def edit_integration(integration_id: int, body: IntegrationBody, user: User, request: Request):
    app = request.app.state
    saved = app.db.one("SELECT * FROM integrations WHERE id = ?", integration_id)
    if not saved or saved["kind"] != body.kind:
        raise Problem(404, "not_found")
    # As with sudo: a saved secret is not sent anywhere else.
    if body.secret is None and integration_values(body) != json.loads(saved["config"]):
        raise Problem(400, "secret_again")
    secret = app.vault.decrypt(saved["secret"]) if body.secret is None else body.secret
    config = await try_integration(body, secret)
    app.db.update("integrations", integration_id, name=body.name, config=json.dumps(config),
                  secret=app.vault.encrypt(secret))
    app.db.audit(user["name"], "integration_saved", body.name)


@private.delete("/integrations/{integration_id}")
async def delete_integration(integration_id: int, user: User, request: Request):
    db = request.app.state.db
    saved = db.one("SELECT name FROM integrations WHERE id = ?", integration_id)
    if not saved:
        raise Problem(404, "not_found")
    if db.one("SELECT 1 FROM hosts WHERE integration_id = ?", integration_id):
        raise Problem(409, "integration_in_use")
    db.run("DELETE FROM integrations WHERE id = ?", integration_id)
    db.audit(user["name"], "integration_deleted", saved["name"])


@private.get("/integrations/{integration_id}/guests")
async def list_guests(integration_id: int, request: Request):
    provider = request.app.state.manager.provider(integration_id)
    return await asyncio.to_thread(provider.guests)


# Snapshots

@viewing.get("/snapshots")
async def list_snapshots(request: Request, mine: Mine):
    manager = request.app.state.manager
    busy = manager.busy_hosts()
    names = ("id", "name", "host_id", "host", "integration", "ref", "run_id", "kind", "created", "expires", "note", "error", "days", "most")
    return [{**{n: s[n] for n in names}, "keep": bool(s["keep"]), "busy": s["host"] in busy,
             "usable": bool(s["usable"]) and not s["is_self"]} for s in manager.snapshots() if not mine.tags or s["host_id"] in mine.hosts]


@operating.get("/snapshots/others")
async def other_snapshots(request: Request, mine: Mine):
    return await request.app.state.manager.others(mine.names() if mine.tags else None)


@operating.post("/snapshots", status_code=201)
async def take_snapshot(body: NewSnapshot, user: User, request: Request, mine: Mine):
    mine.check(body.host_id)
    return {"id": await request.app.state.manager.create_snapshot(body.host_id, body.note, body.keep, user["name"])}


@operating.put("/snapshots/{snapshot_id}")
async def edit_snapshot(snapshot_id: int, body: SnapshotNote, user: User, request: Request, mine: Mine):
    app = request.app.state
    row = snapshot_of(app, snapshot_id, mine)
    app.db.update("snapshots", snapshot_id, keep=int(body.keep), note=body.note)
    if bool(row["keep"]) != body.keep:
        app.db.audit(user["name"], "snapshot_kept" if body.keep else "snapshot_released", row["name"])


def snapshot_of(app, snapshot_id, mine):
    row = app.db.one("SELECT * FROM snapshots WHERE id = ?", snapshot_id)
    if not row:
        raise Problem(404, "not_found")
    mine.check(row["host_id"])
    return row


@operating.post("/snapshots/{snapshot_id}/rollback", status_code=201)
async def rollback_host(snapshot_id: int, body: Confirmation, user: User, request: Request, mine: Mine):
    app = request.app.state
    snapshot = snapshot_of(app, snapshot_id, mine)
    host = app.db.one("SELECT name FROM hosts WHERE id = ?", snapshot["host_id"])
    if not host:
        raise Problem(404, "not_found")
    # Data will be lost: the person has typed which host it is.
    if body.name.strip() != host["name"]:
        raise Problem(400, "wrong_confirmation")
    return {"id": app.manager.start("rollback", [snapshot["host_id"]], user["name"], snapshot)}


@operating.delete("/snapshots/{snapshot_id}")
async def delete_snapshot(snapshot_id: int, user: User, request: Request, mine: Mine):
    app = request.app.state
    snapshot = snapshot_of(app, snapshot_id, mine)
    await app.manager.delete_snapshot(snapshot)
    app.db.audit(user["name"], "snapshot_deleted", snapshot["name"])


# Runs

@viewing.get("/runs")
async def list_runs(request: Request, mine: Mine, before: float | None = None):
    db, rows = request.app.state.db, []
    for row in db.run("SELECT * FROM runs WHERE started < ? ORDER BY started DESC, id DESC", before or 1e12):
        row = dict(row)
        there = mine.within(row)
        if there or not mine.tags:
            rows.append({**row, "there": there})
            if len(rows) == 50:
                break
    active = request.app.state.manager.active

    def done(row):
        hosts = active[row["id"]].run.state.hosts.values() if row["id"] in active else ()
        return sum(h.status not in ("waiting", "running") for h in hosts if h.name in row["there"])

    def counts(row):
        if len(row["there"]) == len(json.loads(row["hosts"])):
            return json.loads(row["counts"])
        found = [r["status"] for r in db.all("SELECT host_id, status FROM history WHERE run_id = ?", row["id"]) if r["host_id"] in row["there"].values()]
        return {status: found.count(status) for status in set(found)}
    return [{**{k: v for k, v in r.items() if k != "there"}, "hosts": list(r["there"]), "counts": counts(r), "seen": bool(r["seen"]), "done": done(r),
             "playbook": r["playbook"] and json.loads(r["playbook"])} for r in rows]


@operating.post("/runs", status_code=201)
async def start_run(body: NewRun, user: User, request: Request, mine: Mine):
    manager = request.app.state.manager
    mine.check(*body.hosts)
    if body.force and user["role"] != "admin":      # the hours are a decision of who administers
        raise Problem(403, "not_allowed")
    if body.kind != "search" and not body.force:
        outside = manager.outside(body.hosts, time.time())
        if outside:
            raise Problem(409, "outside_hours", hosts=[r["name"] for r in outside])
    return {"id": manager.start(body.kind, body.hosts, user["name"], force=body.force)}


@operating.post("/runs/{run_id}/seen")
async def run_seen(run_id: str, request: Request, mine: Mine):
    """Its result is not shown in the menu any more."""
    mine.run(request.app.state.manager.row(run_id))
    request.app.state.db.run("UPDATE runs SET seen = 1 WHERE id = ? AND status != 'running'", run_id)


@viewing.get("/runs/{run_id}")
async def get_run(run_id: str, request: Request, mine: Mine):
    manager = request.app.state.manager
    return only(manager.state(run_id), mine.run(manager.row(run_id)))


def only(state, names):
    """A run as somebody sees it who cannot see all its hosts."""
    hosts = [h for h in state["hosts"] if h["name"] in names]
    return {**state, "hosts": hosts, "partial": len(hosts) < len(state["hosts"])}


@operating.post("/runs/{run_id}/stop")
async def stop_run(run_id: str, user: User, request: Request, mine: Mine, cut: bool = False):
    mine.run(request.app.state.manager.row(run_id), whole=True)
    request.app.state.manager.stop(run_id, user["name"], cut)


@operating.post("/runs/{run_id}/retry")
async def retry_run(run_id: str, body: Retry, user: User, request: Request, mine: Mine):
    manager = request.app.state.manager
    saved = manager.row(run_id)
    there = mine.run(saved)
    names = body.hosts or [h["name"] for h in manager.state(run_id)["hosts"] if h["status"] in ("failed", "interrupted") and h["name"] in there]
    if not set(names) <= set(there):
        raise Problem(404, "not_found")
    if saved["kind"] in ("update", "reboot") and user["role"] != "admin" and names:
        outside = manager.outside([there[n] for n in names], time.time())
        if outside:
            raise Problem(403, "outside_hours", hosts=[r["name"] for r in outside])
    manager.retry(run_id, names, user["name"])


@viewing.get("/runs/{run_id}/output")
async def get_output(run_id: str, host: str, step: str, request: Request, mine: Mine, offset: int = 0):
    app = request.app.state
    if host not in mine.run(app.manager.row(run_id)) or \
            not (step in ALL_STEPS or COLUMN.match(step)) or offset < 0:
        raise Problem(404, "not_found")
    return output(app.manager.data_dir, run_id, host, step, offset)


@viewing.get("/runs/{run_id}/stream")
async def stream_run(run_id: str, request: Request, mine: Mine, user: User, session: Annotated[str | None, Cookie()] = None):
    app, manager = request.app.state, request.app.state.manager
    names = mine.run(manager.row(run_id))

    def visible(message):
        """The same message without the hosts this person cannot see, or nothing if it is about one of them."""
        if "full" in message:
            return {"full": only(message["full"], names)}
        if "output" in message:
            return message if message["output"][0] in names else None
        if message.get("host") and message["host"]["name"] not in names:
            message = {k: v for k, v in message.items() if k != "host"}
        if "hosts" in message:
            message = {**message, "hosts": [h for h in message["hosts"] if h["name"] in names]}
        return message

    def still():
        """What somebody can do may change while they are looking."""
        now = user if user["api"] else app.sessions.user(session)
        return now and (user["api"] or (now["role"], json.loads(now["tags"])) == (user["role"], user["tags"]))

    async def lines():
        async with contextlib.aclosing(manager.watch(run_id)) as messages:
            async for message in messages:
                if not still():
                    return
                message = visible(message)
                if message is None:
                    continue
                yield f"data: {json.dumps(message, ensure_ascii=False)}\n\n" if message else ": still here\n\n"

    return StreamingResponse(lines(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})


# Playbooks of the user

def repository_of(app, repository_id):
    row = app.db.one("SELECT * FROM repositories WHERE id = ?", repository_id)
    if not row:
        raise Problem(404, "not_found")
    return row, app.manager.folder(row)


@operating.get("/repositories")
async def list_repositories(request: Request):
    rows = request.app.state.db.all(
        "SELECT id, name, url, branch, login, key_id, latest, approved, playbooks, needs, checked, error,"
        " secret IS NOT NULL AS has_secret, vault IS NOT NULL AS has_vault, recipe != '' AS made FROM repositories ORDER BY name")
    return [{**r, "playbooks": json.loads(r["playbooks"]), "needs": json.loads(r["needs"]),
             "has_secret": bool(r["has_secret"]), "has_vault": bool(r["has_vault"]), "made": bool(r["made"])} for r in rows]


async def read_repository(app, folder, url, branch, login, secret, key_id, host_key):
    key = ""
    if repositories.ssh_server(url):
        saved = app.db.one("SELECT private FROM keys WHERE id = ?", key_id)
        if not saved:
            raise Problem(400, "no_key")
        if not host_key:
            raise Problem(422, "invalid", field="host_key")
        key = app.vault.decrypt(saved["private"])
    return await asyncio.to_thread(repositories.fetch, folder, url, branch, login, secret, key, host_key)


@private.post("/repositories/scan")
async def scan_git_server(body: GitUrl):
    server = repositories.ssh_server(body.url)
    if not server:
        raise Problem(422, "invalid", field="url")
    return await scan_host(Scan(address=server[0], port=server[1]))


@private.post("/repositories", status_code=201)
async def add_repository(body: RepositoryBody, user: User, request: Request):
    """Nothing is saved until it can be read."""
    app, name = request.app.state, uuid.uuid4().hex
    if app.db.one("SELECT 1 FROM repositories WHERE name = ?", body.name):
        raise Problem(409, "name_taken")
    folder = app.manager.folder({"folder": name})
    try:
        latest = await read_repository(app, folder, body.url, body.branch, body.login, body.secret or "", body.key_id, body.host_key)
        repository_id = app.db.insert(
            "repositories", **body.model_dump(exclude={"secret", "vault"}), secret=app.vault.encrypt(body.secret),
            vault=app.vault.encrypt(body.vault), folder=name, latest=latest, checked=time.time(), created=time.time())
    except BaseException:
        repositories.remove(folder)
        raise
    app.db.audit(user["name"], "repository_added", f"{body.name}: {body.url}")
    return {"id": repository_id}


@private.post("/repositories/upload", status_code=201)
async def add_upload(body: Upload, user: User, request: Request):
    """Like a repository, but its versions come from the computer of the person."""
    app, name = request.app.state, uuid.uuid4().hex
    if app.db.one("SELECT 1 FROM repositories WHERE name = ?", body.name):
        raise Problem(409, "name_taken")
    folder = app.manager.folder({"folder": name})
    try:
        latest = await asyncio.to_thread(repositories.upload, folder, [(f.path, f.content) for f in body.files])
        repository_id = app.db.insert(
            "repositories", name=body.name, url="", branch="", login="", vault=app.vault.encrypt(body.vault),
            folder=name, latest=latest, checked=time.time(), created=time.time())
    except BaseException:
        repositories.remove(folder)
        raise
    app.db.audit(user["name"], "repository_added", body.name)
    return {"id": repository_id}


@private.put("/repositories/{repository_id}/files")
async def upload_again(repository_id: int, body: Files, user: User, request: Request):
    """The whole set again: what is missing is deleted. Nothing new runs until it is approved."""
    app = request.app.state
    row, folder = repository_of(app, repository_id)
    if row["url"] or row["recipe"]:
        raise Problem(409, "not_uploaded")
    latest = await asyncio.to_thread(repositories.upload, folder, [(f.path, f.content) for f in body.files], row["latest"])
    app.db.update("repositories", repository_id, latest=latest, checked=time.time())
    app.db.audit(user["name"], "repository_uploaded", row["name"])


# Those made here by choosing steps: each time they are saved is one more version, to be approved like the others.

def save_recipe(app, body, file, before=None):
    """Returns its text, what to keep to go on editing, and the secrets."""
    old = json.loads(app.vault.decrypt(before["secrets"]) or "{}") if before else {}
    secrets = {name: old.get(name) if value is None else value for name, value in body.secrets.items()}
    if None in secrets.values():
        raise Problem(422, "invalid", field="secrets")
    text = recipes.write(body, secrets)
    recipe = {"file": file, "steps": body.model_dump()["steps"]}
    return text, {"recipe": json.dumps(recipe), "secrets": app.vault.encrypt(json.dumps(secrets) if secrets else "")}


@private.post("/playbooks/preview")
async def preview_playbook(body: recipes.Draft):
    return {"text": recipes.write(body, body.secrets), "file": recipes.file_name(body.name)}


@private.post("/playbooks", status_code=201)
async def make_playbook(body: recipes.SavedRecipe, user: User, request: Request):
    app, name = request.app.state, uuid.uuid4().hex
    if app.db.one("SELECT 1 FROM repositories WHERE name = ?", body.name):
        raise Problem(409, "name_taken")
    folder, file = app.manager.folder({"folder": name}), recipes.file_name(body.name)
    text, values = save_recipe(app, body, file)
    try:
        latest = await asyncio.to_thread(repositories.upload, folder, [(file, text.encode())])
        number = app.db.insert("repositories", name=body.name, url="", branch="", login="", folder=name, latest=latest,
                               checked=time.time(), created=time.time(), **values)
    except BaseException:
        repositories.remove(folder)
        raise
    app.db.audit(user["name"], "playbook_made", body.name)
    return {"id": number}


def recipe_of(app, repository_id):
    row, folder = repository_of(app, repository_id)
    if not row["recipe"]:
        raise Problem(404, "not_found")
    return row, folder, json.loads(row["recipe"])


@private.get("/playbooks/{repository_id}")
async def read_playbook(repository_id: int, request: Request):
    app = request.app.state
    row, _, recipe = recipe_of(app, repository_id)
    return {"id": row["id"], "name": row["name"], "steps": recipe["steps"], "file": recipe["file"],
            "secrets": sorted(json.loads(app.vault.decrypt(row["secrets"]) or "{}"))}


@private.put("/playbooks/{repository_id}")
async def change_playbook(repository_id: int, body: recipes.SavedRecipe, user: User, request: Request):
    """Nothing new runs until it is approved, except the secrets: they are not part of the version."""
    app = request.app.state
    row, folder, recipe = recipe_of(app, repository_id)
    if app.db.one("SELECT 1 FROM repositories WHERE name = ? AND id != ?", body.name, repository_id):
        raise Problem(409, "name_taken")
    text, values = save_recipe(app, body, recipe["file"], row)
    latest = await asyncio.to_thread(repositories.upload, folder, [(recipe["file"], text.encode())], row["latest"])
    app.db.update("repositories", repository_id, name=body.name, latest=latest, checked=time.time(), **values)
    app.db.audit(user["name"], "playbook_changed", body.name)


@private.put("/repositories/{repository_id}")
async def edit_repository(repository_id: int, body: RepositoryEdit, user: User, request: Request):
    """The address stays: another one is another repository, with nothing approved."""
    app = request.app.state
    row, _ = repository_of(app, repository_id)
    if repositories.ssh_server(row["url"]) and not app.db.one("SELECT 1 FROM keys WHERE id = ?", body.key_id):
        raise Problem(400, "no_key")
    values = {"name": body.name, "login": body.login, "key_id": body.key_id}
    values.update({n: app.vault.encrypt(getattr(body, n)) for n in ("secret", "vault") if getattr(body, n) is not None})
    app.db.update("repositories", repository_id, **values)
    app.db.audit(user["name"], "repository_edited", body.name)


@private.post("/repositories/{repository_id}/fetch")
async def fetch_repository(repository_id: int, request: Request):
    app = request.app.state
    row, folder = repository_of(app, repository_id)
    if not row["url"]:
        raise Problem(409, "uploaded")
    try:
        latest = await read_repository(app, folder, row["url"], row["branch"], row["login"], app.vault.decrypt(row["secret"]),
                                       row["key_id"], row["host_key"])
    except UserError as error:
        app.db.update("repositories", repository_id, error=str(error), checked=time.time())
        raise
    app.db.update("repositories", repository_id, latest=latest, error="", checked=time.time())


@private.get("/repositories/{repository_id}/changes")
async def repository_changes(repository_id: int, request: Request):
    row, folder = repository_of(request.app.state, repository_id)
    return await asyncio.to_thread(repositories.changes, folder, row["approved"], row["latest"])


@private.post("/repositories/{repository_id}/approve")
async def approve_repository(repository_id: int, body: Approval, user: User, request: Request):
    app = request.app.state
    row, folder = repository_of(app, repository_id)
    if body.commit != row["latest"]:   # what the person read is no longer the last version
        raise Problem(409, "changed_since")
    needs = app.manager.needs(row, body.commit)
    found = await asyncio.to_thread(repositories.playbooks, folder, body.commit)
    installed = json.loads(row["needs"]) if row["approved"] == body.commit else \
        await asyncio.to_thread(repositories.install, folder, body.commit, needs)
    await asyncio.to_thread(repositories.approve, folder, body.commit)
    app.db.update("repositories", repository_id, approved=body.commit, playbooks=json.dumps(found), needs=json.dumps(installed))
    app.db.audit(user["name"], "repository_approved", f"{row['name']}: {body.commit}")
    if needs.parent.is_dir() and not app.manager.active:   # a run in progress may be using the previous ones
        for old in needs.parent.iterdir():
            if old != needs:
                await asyncio.to_thread(repositories.remove, old)


@operating.post("/repositories/{repository_id}/run", status_code=201)
async def run_playbook(repository_id: int, body: NewPlaybookRun, user: User, request: Request, mine: Mine):
    mine.check(*body.hosts)
    app = request.app.state
    row, _ = repository_of(app, repository_id)
    return {"id": app.manager.start_playbook(row, body.playbook, body.hosts, body.check, user["name"], body.snapshot)}


@private.delete("/repositories/{repository_id}")
async def delete_repository(repository_id: int, user: User, request: Request):
    app = request.app.state
    row, folder = repository_of(app, repository_id)
    if app.db.one("SELECT 1 FROM schedules WHERE repository_id = ?", repository_id):
        raise Problem(409, "repository_in_use")
    if app.manager.active:
        raise Problem(409, "wait_for_runs")
    app.db.run("DELETE FROM repositories WHERE id = ?", repository_id)
    await asyncio.to_thread(repositories.remove, folder)
    await asyncio.to_thread(repositories.remove, app.manager.needs(row, "x").parent)
    app.db.audit(user["name"], "repository_deleted", row["name"])


# Schedules

def schedule_values(body, db):
    if body.kind == "playbook":
        saved = db.one("SELECT playbooks FROM repositories WHERE id = ?", body.repository_id)
        if not saved or body.playbook not in json.loads(saved["playbooks"]):
            raise Problem(422, "invalid", field="playbook")
    else:
        body.repository_id, body.playbook, body.snapshot = None, "", False
    if body.target == "tag" and not body.tag or body.target == "hosts" and not body.hosts:
        raise Problem(422, "no_target")
    if body.kind not in ("update", "reboot"):
        body.waves = []
    if len({w.tag for w in body.waves}) != len(body.waves):
        raise Problem(422, "invalid", field="waves")
    if body.kind not in ("update", "reboot") or body.until == body.time:
        body.until = ""      # a playbook cut halfway is worse than one that ends late
    if body.kind == "report":
        body.parallel = body.max_failures = None
    days, weeks = sorted(set(body.days)), sorted(set(body.weeks))
    return {**body.model_dump(), "days": json.dumps(days), "weeks": json.dumps(weeks), "hosts": json.dumps(body.hosts),
            "waves": json.dumps([w.model_dump() for w in body.waves]),
            "next": next_time(days, body.time, body.timezone, time.time(), weeks)}


@viewing.get("/schedules")
async def list_schedules(request: Request, mine: Mine):
    app, rows = request.app.state, []
    for row in request.app.state.db.all("SELECT * FROM schedules ORDER BY name"):
        targets = [h["id"] for h in app.scheduler.targets(row)]
        there = [i for i in targets if i in mine.hosts]
        if there or not mine.tags:
            rows.append({**row, "count": len(there), "partial": len(there) < len(targets),
                         "hosts": json.dumps([i for i in json.loads(row["hosts"]) if i in mine.hosts or not mine.tags])})
    return [{**r, "enabled": bool(r["enabled"]), "snapshot": bool(r["snapshot"]), "days": json.loads(r["days"]), "weeks": json.loads(r["weeks"]), "hosts": json.loads(r["hosts"]),
             "waves": json.loads(r["waves"]), "progress": json.loads(r["progress"]) if r["progress"] else None} for r in rows]


@private.post("/schedules", status_code=201)
async def add_schedule(body: ScheduleBody, user: User, request: Request):
    db = request.app.state.db
    schedule_id = db.insert("schedules", created=time.time(), **schedule_values(body, db))
    db.audit(user["name"], "schedule_saved", body.name)
    return {"id": schedule_id}


@private.put("/schedules/{schedule_id}")
async def edit_schedule(schedule_id: int, body: ScheduleBody, user: User, request: Request):
    db = request.app.state.db
    before, values = db.one("SELECT * FROM schedules WHERE id = ?", schedule_id), schedule_values(body, db)
    if not before:
        raise Problem(404, "not_found")
    if any(before[name] != values[name] for name in ("kind", "waves", "target", "tag", "hosts", "without")):
        values["progress"] = ""     # the waves that were left were those of before
    db.update("schedules", schedule_id, **values)
    db.audit(user["name"], "schedule_saved", body.name)


def whole_schedule(app, schedule, mine):
    if mine.tags and not {h["id"] for h in app.scheduler.targets(schedule)} <= set(mine.hosts):
        raise Problem(403, "other_hosts")


@operating.post("/schedules/{schedule_id}/run")
async def run_schedule(schedule_id: int, user: User, request: Request, mine: Mine):
    """Now, besides its own times, which do not change."""
    app = request.app.state
    saved = app.db.one("SELECT * FROM schedules WHERE id = ?", schedule_id)
    if not saved:
        raise Problem(404, "not_found")
    whole_schedule(app, saved, mine)
    if saved["progress"]:
        raise Problem(409, "waves_left")
    run_id, result = app.scheduler.start(saved, user["name"])
    if not run_id and saved["kind"] != "report":
        raise Problem(409, {"busy": "in_use", "outside": "outside_hours"}.get(result, "no_hosts"), hosts=[])
    app.db.update("schedules", schedule_id, last=time.time(), run_id=run_id, result=result)
    app.db.audit(user["name"], "schedule_run", saved["name"])
    return {"run": run_id, "result": result}


@operating.post("/schedules/{schedule_id}/waves")
async def go_on_with_waves(schedule_id: int, body: WaveAction, user: User, request: Request, mine: Mine):
    """Start the next wave without waiting, or leave it."""
    app = request.app.state
    saved = app.db.one("SELECT * FROM schedules WHERE id = ?", schedule_id)
    if not saved or not saved["progress"]:
        raise Problem(404, "not_found")
    whole_schedule(app, saved, mine)
    run_id = None
    if body.action == "cancel":
        app.db.update("schedules", schedule_id, progress="")
    else:
        run_id = app.scheduler.advance(saved, time.time(), user["name"])
        if not run_id:
            raise Problem(409, "in_use")
    app.db.audit(user["name"], "waves_" + body.action, saved["name"])
    return {"run": run_id}


@private.delete("/schedules/{schedule_id}")
async def delete_schedule(schedule_id: int, user: User, request: Request):
    db = request.app.state.db
    saved = db.one("SELECT name FROM schedules WHERE id = ?", schedule_id)
    if not saved:
        raise Problem(404, "not_found")
    db.run("DELETE FROM schedules WHERE id = ?", schedule_id)
    db.audit(user["name"], "schedule_deleted", saved["name"])


# Notifications. As with integrations, each channel declares its fields.

def channel_values(body, app, saved=None):
    channel = CHANNELS[body.kind]
    names = [f["name"] for f in channel.fields if not f.get("secret")]
    if not set(body.config) <= set(names):
        raise Problem(422, "invalid")
    config = {name: body.config.get(name, "").strip() for name in names}
    secret = None if body.secret is None else body.secret.strip()
    if secret is None and saved and saved["secret"]:
        # As with sudo: a saved secret is not sent anywhere else.
        before = json.loads(saved["config"])
        if any(before[name] != config[name] for name in channel.place):
            raise Problem(400, "secret_again")
        secret = app.vault.decrypt(saved["secret"])
    wrong = channel.wrong(config, secret or "")
    if wrong:
        raise Problem(422, "invalid", field=wrong)
    return {**body.model_dump(include={"kind", "name", "wanted"}), "language": "", "config": json.dumps(config),
            "secret": app.vault.encrypt(secret), "detail": channel.detail(config, secret or ""), "error": ""}


def channel_of(app, channel_id):
    row = app.db.one("SELECT * FROM channels WHERE id = ?", channel_id)
    if not row:
        raise Problem(404, "not_found")
    return row


@private.get("/channels")
async def list_channels(request: Request):
    rows = request.app.state.db.all("SELECT id, kind, name, config, secret IS NOT NULL AS has_secret, detail, wanted,"
                                    " sent, error FROM channels ORDER BY name")
    return {"kinds": [{"kind": kind, "fields": channel.fields} for kind, channel in CHANNELS.items()],
            "saved": [{**r, "config": json.loads(r["config"]), "has_secret": bool(r["has_secret"])} for r in rows]}


@private.post("/channels", status_code=201)
async def add_channel(body: ChannelBody, user: User, request: Request):
    app = request.app.state
    values = channel_values(body, app)
    channel_id = app.db.insert("channels", created=time.time(), **values)
    app.db.audit(user["name"], "channel_saved", body.name)
    return {"id": channel_id}


@private.put("/channels/{channel_id}")
async def edit_channel(channel_id: int, body: ChannelBody, user: User, request: Request):
    app = request.app.state
    saved = channel_of(app, channel_id)
    if saved["kind"] != body.kind:
        raise Problem(422, "invalid")
    values = channel_values(body, app, saved)
    app.db.update("channels", channel_id, **values)
    app.db.audit(user["name"], "channel_saved", body.name)


@private.delete("/channels/{channel_id}")
async def delete_channel(channel_id: int, user: User, request: Request):
    app = request.app.state
    saved = channel_of(app, channel_id)
    app.db.run("DELETE FROM channels WHERE id = ?", channel_id)
    app.db.audit(user["name"], "channel_deleted", saved["name"])


@private.post("/channels/{channel_id}/test")
async def test_channel(channel_id: int, request: Request):
    app = request.app.state
    await app.notifier.test(channel_of(app, channel_id))


@private.post("/channels/telegram-chats")
async def telegram_chats(body: BotToken):
    token = body.token.strip()
    if not TOKEN.match(token):
        raise Problem(422, "invalid", field="token")
    return await asyncio.to_thread(CHANNELS["telegram"].chats, token)


@viewing.get("/settings")
async def get_settings(request: Request):
    return request.app.state.manager.settings()


@private.put("/settings")
async def put_settings(body: Limits, user: User, request: Request):
    db = request.app.state.db
    for name, value in body.model_dump().items():
        db.run("INSERT INTO settings VALUES (?, ?) ON CONFLICT (name) DO UPDATE SET value = excluded.value",
               name, json.dumps(value))
    db.audit(user["name"], "settings_changed")


class Environment(Body):
    name: Annotated[str, StringConstraints(strip_whitespace=True, max_length=24), must(str.isprintable)]


@private.put("/environment")
async def put_environment(body: Environment, user: User, request: Request):
    db = request.app.state.db
    db.run("INSERT INTO settings VALUES ('environment', ?) ON CONFLICT (name) DO UPDATE SET value = excluded.value", json.dumps(body.name))
    db.audit(user["name"], "settings_changed", body.name)


# A name of one's own, through a reverse proxy

def saved_domain(db):
    row = db.one("SELECT value FROM settings WHERE name = 'domain'")
    return json.loads(row["value"]) if row else {"domain": "", "proxy": ""}


def save_domain(app, domain, proxy):
    app.db.run("INSERT INTO settings VALUES ('domain', ?) ON CONFLICT (name) DO UPDATE SET value = excluded.value",
               json.dumps({"domain": domain, "proxy": proxy}))
    app.proxies.trust(proxy)


def through(request, domain):
    """Whether this very request came by that name through a proxy."""
    return bool(domain) and request.headers.get("host", "").split(":")[0].lower() == domain and \
        "x-forwarded-for" in request.headers


@private.get("/domain")
async def get_domain(request: Request):
    """Only about the request of who asks: what others send could be made up."""
    app, peer = request.app.state, request.scope.get("peer", "")
    saved = saved_domain(app.db)
    return {**saved, "peer": peer, "arrived": through(request, saved["domain"]), "trusted": app.proxies.trusts(peer),
            "https": request.url.scheme == "https"}


@private.put("/domain")
async def put_domain(body: Domain, user: User, request: Request):
    app = request.app.state
    save_domain(app, body.domain, saved_domain(app.db)["proxy"] if body.domain else "")
    app.db.audit(user["name"], "domain_changed", body.domain)


@private.post("/domain/trust")
async def trust_proxy(user: User, request: Request):
    """The proxy this person is arriving through, so it is not typed nor guessed."""
    app, peer = request.app.state, request.scope.get("peer", "")
    domain = saved_domain(app.db)["domain"]
    if not peer or not through(request, domain):
        raise Problem(409, "not_through_proxy")
    save_domain(app, domain, peer)
    app.db.audit(user["name"], "proxy_trusted", peer)


@private.get("/updates")
async def get_updates(request: Request):
    return request.app.state.releases.status()


@private.put("/updates")
async def put_updates(body: UpdateOptions, user: User, request: Request):
    request.app.state.releases.configure(body.check, body.auto, body.time, body.timezone)
    request.app.state.db.audit(user["name"], "settings_changed")


@private.post("/updates/check")
async def look_for_version(request: Request):
    await request.app.state.releases.look()
    return request.app.state.releases.status()


@private.post("/updates/start")
async def start_update(user: User, request: Request):
    request.app.state.releases.request(user["name"])


@private.post("/copy")
async def download_copy(body: Copy, user: User, request: Request):
    """With it and its password, anyone can enter every host: the account password is asked again."""
    app = request.app.state
    await confirm_password(app, user, body.password)
    async with app.slow_copies:
        made = await asyncio.to_thread(copies.make, app.manager.data_dir, app.vault.path, body.secret)
    app.db.audit(user["name"], "copy_downloaded")
    return Response(made, media_type="application/octet-stream",
                    headers={"Content-Disposition": f'attachment; filename="{PROJECT}-{time.strftime("%Y-%m-%d")}.copy"'})


MAX_BODY = 1_000_000
MAX_UPLOAD = 20_000_000     # files of a person who has signed in
UPLOADS = re.compile(r"^/api/repositories/(upload|\d+/files)$")


class Proxies:
    """Who is believed when it says who is asking, and that it was over HTTPS."""

    def __init__(self, fixed=""):
        self.fixed = [x.strip() for x in fixed.split(",") if x.strip()]
        self.trust("")

    def trust(self, address):
        self.middleware = ProxyHeadersMiddleware(None, trusted_hosts=[*self.fixed, *([address] if address else [])])

    def trusts(self, address):
        return address in self.middleware.trusted_hosts


class Forwarded:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        scope["peer"] = scope["client"][0] if scope.get("client") else ""
        proxies = scope["app"].state.proxies.middleware
        proxies.app = self.app
        await proxies(scope, receive, send)


class Guard:
    """Security headers, and a header that a page of another site cannot send."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        ADDRESS.set(scope["client"][0] if scope.get("client") else "")
        headers = dict(scope["headers"])
        # A key is sent by a program, never by a browser on its own.
        if scope["method"] not in ("GET", "HEAD") and headers.get(b"x-requested-with") != b"app" and b"authorization" not in headers:
            return await JSONResponse({"code": "forbidden"}, 403)(scope, receive, send)
        received, limit = 0, MAX_BODY
        if UPLOADS.match(scope["path"]):
            user = scope["app"].state.sessions.user(HTTPConnection(scope).cookies.get("session"))
            limit = MAX_UPLOAD if user and user["role"] == "admin" else limit
        setup = scope["app"].state.setup
        if scope["path"] == "/api/restore" and setup and not scope["app"].state.attempts.blocked("setup") \
                and setup.matches(headers.get(b"x-setup-code", b"").decode("latin-1")):
            limit = copies.LIMIT

        async def receive_some():
            """Before knowing who it is, nobody can fill the memory."""
            nonlocal received
            message = await receive()
            received += len(message.get("body", b""))
            if received > limit:
                raise TooBig(413)
            return message

        async def send_with_headers(message):
            if message["type"] == "http.response.start":
                extra = dict(HEADERS)
                if scope["path"].startswith("/api/"):
                    extra["Cache-Control"] = "no-store"
                message["headers"] = [*message["headers"], *((k.lower().encode(), v.encode()) for k, v in extra.items())]
            await send(message)
        await self.app(scope, receive_some, send_with_headers)


def problem(status, code, message="", **more):
    return JSONResponse({"code": code, "message": message, **more}, status)


def create_app(data_dir, key_file=None, frontend=FRONTEND, run_step=None, trusted_proxies=""):
    data_dir = Path(data_dir).resolve()
    db = Database(data_dir / "app.db")
    empty = not any(db.one(f"SELECT 1 FROM {table}") for table in ("keys", "hosts", "integrations", "channels",
                                                               "repositories"))
    empty = empty and not db.one("SELECT 1 FROM users WHERE totp IS NOT NULL")
    secrets = vault.Vault(key_file or data_dir / "master.key", may_create=empty)

    @contextlib.asynccontextmanager
    async def lifespan(app):
        db.start_serving()
        if app.state.setup:
            log.info("First start. Code to create the user: %s", app.state.setup.value)
        app.state.manager.recover()
        app.state.manager.fill_history()
        always = [asyncio.create_task(app.state.manager.keep_expiring()),
                  asyncio.create_task(app.state.manager.keep_waking()),
                  asyncio.create_task(app.state.scheduler.keep_running()),
                  asyncio.create_task(app.state.releases.keep_looking()),
                  asyncio.create_task(app.state.advisories.keep_looking()),
                  asyncio.create_task(app.state.forwarder.keep_sending())]
        yield
        for task in always:
            task.cancel()
        await app.state.manager.close()
        db.close()

    app = FastAPI(lifespan=lifespan, openapi_url=None)
    app.state.db, app.state.vault = db, secrets
    app.state.sessions, app.state.api_keys = auth.Sessions(db), ApiKeys(db)
    app.state.sso, app.state.forwarder = Sso(db, secrets), trail.Forwarder(db, PROJECT)
    app.state.attempts, app.state.attempts_wide = auth.Attempts(5), auth.Attempts(50)
    app.state.attempts_code, app.state.new_factors = auth.Attempts(10, 3600), {}
    app.state.slow_copies = asyncio.Lock()      # each one takes memory
    app.state.challenges = passkeys.Challenges()
    app.state.setup = None if db.one("SELECT 1 FROM users") else auth.SetupCode()
    app.state.manager = manager = Manager(db, secrets, data_dir, run_step)
    app.state.notifier = manager.notifier = notify.Notifier(db, secrets, PROJECT, manager.tasks)
    app.state.advisories = manager.advisories = Advisories(db, manager, manager.notifier)
    app.state.scheduler = Scheduler(db, manager, manager.notifier)
    app.state.releases = Releases(db, manager, manager.notifier, PROJECT)
    app.state.proxies = Proxies(trusted_proxies)
    app.state.proxies.trust(saved_domain(db)["proxy"])
    app.add_middleware(Guard)
    app.add_middleware(Forwarded)
    for router in (public, own, viewing, operating, private):
        app.include_router(router)

    @app.exception_handler(Problem)
    async def on_problem(request, error):
        return problem(error.status, error.code, error.message, **error.more)

    @app.exception_handler(TooBig)
    async def on_too_big(request, error):
        return problem(413, "too_big")

    @app.exception_handler(InUse)
    async def on_in_use(request, error):
        return problem(409, "in_use", str(error))

    @app.exception_handler(UserError)
    async def on_user_error(request, error):
        return problem(400, "error", str(error))

    @app.exception_handler(LookupError)
    async def on_missing(request, error):
        return problem(404, "not_found")

    @app.exception_handler(sqlite3.IntegrityError)
    async def on_duplicate(request, error):
        return problem(409, "name_taken")

    @app.exception_handler(RequestValidationError)
    async def on_invalid(request, error):
        where = [p for p in error.errors()[0]["loc"] if p != "body"]  # never the value: it may be a password
        if where[:1] == ["steps"] and len(where) > 2:      # its number, its kind and what is wrong in it
            return problem(422, "invalid_step", step=where[1] + 1, field=str(next((p for p in where[3:] if isinstance(p, str)), "")))
        return problem(422, "invalid", field=str(where[0]) if where else "")

    if Path(frontend).is_dir():
        app.mount("/", StaticFiles(directory=frontend, html=True))
    return app


def serve(data_dir, key_file, host, port, trusted_proxies):
    import uvicorn
    os.umask(0o077)
    uvicorn.run(create_app(data_dir, key_file, trusted_proxies=trusted_proxies or ""), host=host, port=port, server_header=False,
                proxy_headers=False,
                timeout_graceful_shutdown=3)
