"""Who is asking and what they can do. Each route belongs to the router of the role it needs."""
import asyncio
import hashlib
import json
import secrets
import time
from importlib.metadata import packages_distributions
from typing import Annotated

from fastapi import APIRouter, Cookie, Depends, Request
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints

from . import auth

PROJECT = packages_distributions()["app"][0]
ROLES = ("viewer", "operator", "admin")      # each one can do what the previous ones can
RECENT = 600                                 # seconds since signing in, for whoever has no password here


class Problem(Exception):
    """An error the interface knows how to explain, by its code."""

    def __init__(self, status, code, message="", **more):
        self.status, self.code, self.message, self.more = status, code, message, more


def must(check):
    def validate(value):
        if not check(value):
            raise ValueError("not valid")
        return value
    return AfterValidator(validate)


class Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)]
# With a colon are those that are not people: schedules and keys.
UserName = Annotated[Text, must(lambda name: name.isprintable() and ":" not in name and name.lower() not in ("system", "updater", "?"))]
Password = Annotated[str, Field(min_length=auth.MIN_PASSWORD, max_length=256)]
Tag = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=32, pattern=r"^[^,]*$")]


class ApiKeys:
    """For programs. They never administer, and only a hash of each one is stored."""

    def __init__(self, db):
        self.db = db

    @staticmethod
    def digest(token):
        return hashlib.sha256(token.encode()).hexdigest()

    def add(self, **values):
        token = f"{PROJECT}_{secrets.token_urlsafe(32)}"
        return token, self.db.insert("api_keys", digest=self.digest(token), start=token[:len(PROJECT) + 5], created=time.time(), **values)

    def user(self, token):
        now = time.time()
        row = self.db.one("SELECT * FROM api_keys WHERE digest = ? AND (expires IS NULL OR expires > ?)", self.digest(token), now)
        if not row:
            return None
        if now - (row["used"] or 0) > 60:
            self.db.update("api_keys", row["id"], used=now)
        return {"id": None, "name": f"key:{row['name']}", "role": row["role"] if row["role"] in ROLES[:2] else "viewer",
                "tags": row["tags"], "language": "en", "sso": "", "strong": 1, "api": True}


def setting(db, name, default):
    row = db.one("SELECT value FROM settings WHERE name = ?", name)
    return {**default, **json.loads(row["value"])} if row else dict(default)


def save_setting(db, name, value):
    db.run("INSERT INTO settings VALUES (?, ?) ON CONFLICT (name) DO UPDATE SET value = excluded.value", name, json.dumps(value))


def second_factor_required(db):
    return setting(db, "security", {"second_factor": False})["second_factor"]


def held_back(db, user):
    """Signed in, but without the second factor that everyone has to use here."""
    return not user["strong"] and second_factor_required(db)


# Everything that uses the database is async: plain functions run in other threads,
# and the connection is not shared between threads.
async def current_user(request: Request, session: Annotated[str | None, Cookie()] = None):
    app, header = request.app.state, request.headers.get("authorization", "")
    if header:      # with a key, the cookie does not count
        kind, _, token = header.partition(" ")
        user = app.api_keys.user(token.strip()) if kind.lower() == "bearer" else None
    else:
        user = app.sessions.user(session)
    if not user:
        raise Problem(401, "login_required")
    return {"api": False, **user, "tags": json.loads(user["tags"])}


User = Annotated[dict, Depends(current_user)]


def needs(role):
    async def check(user: User, request: Request):
        if held_back(request.app.state.db, user):
            raise Problem(403, "second_factor_required")
        if ROLES.index(user["role"]) < ROLES.index(role):
            raise Problem(403, "not_allowed")
    return check


async def person(user: User):
    if user["api"]:
        raise Problem(403, "not_allowed")


async def with_password(user: User):
    """What opens the door here does not belong to who signs in with another service: it would work after they leave."""
    if user["api"] or user["sso"]:
        raise Problem(409, "managed_elsewhere")


async def complete(user: User, request: Request):
    if held_back(request.app.state.db, user):
        raise Problem(403, "second_factor_required")


public = APIRouter(prefix="/api")
own = APIRouter(prefix="/api", dependencies=[Depends(person)])                # the account of each person
viewing = APIRouter(prefix="/api", dependencies=[Depends(needs("viewer"))])
operating = APIRouter(prefix="/api", dependencies=[Depends(needs("operator"))])
private = APIRouter(prefix="/api", dependencies=[Depends(needs("admin"))])    # anything that does not say otherwise


class Scope:
    """The hosts that somebody can see and touch: all of them, or those with some of their tags."""

    def __init__(self, db, tags):
        self.db, self.tags, self._hosts = db, set(tags), None

    @property
    def hosts(self):
        """id -> when it was added."""
        if self._hosts is None:
            self._hosts = {r["id"]: r["created"] for r in self.db.all("SELECT id, tags, created FROM hosts")
                           if not self.tags or self.tags & set(json.loads(r["tags"]))}
        return self._hosts

    def check(self, *ids):
        """The others do not exist for them."""
        if not all(i in self.hosts for i in ids) and self.tags:
            raise Problem(404, "not_found")

    def names(self):
        return {r["name"] for r in self.db.all("SELECT id, name FROM hosts") if r["id"] in self.hosts}

    def within(self, run):
        """The hosts of a run they can see, as name -> id. The number of a deleted host can be used again."""
        hosts = json.loads(run["hosts"])
        return {n: i for n, i in hosts.items() if self.hosts.get(i, 1e12) <= run["started"]} if self.tags else hosts

    def run(self, run, whole=False):
        seen = self.within(run)
        if self.tags and not seen:
            raise Problem(404, "not_found")
        if whole and len(seen) < len(json.loads(run["hosts"])):
            raise Problem(403, "other_hosts")
        return seen


async def scope_of(user: User, request: Request):
    return Scope(request.app.state.db, user["tags"])

Mine = Annotated[Scope, Depends(scope_of)]


def open_session(request, response, user_id, strong=False):
    response.set_cookie("session", request.app.state.sessions.open(user_id, strong), max_age=auth.MAX_AGE,
                        httponly=True, samesite="strict", secure=request.url.scheme == "https", path="/api")


def client(request):
    return request.client.host if request.client else ""


async def confirm_password(app, user, password):
    if user["sso"]:
        if time.time() - user["since"] > RECENT:
            raise Problem(403, "sign_in_again")
        return
    key = ("password", user["id"])
    if app.attempts.blocked(key):
        raise Problem(429, "too_many_attempts")
    if not await auth.slow(auth.check_password, user["password"], password):
        app.attempts.failed(key)
        raise Problem(403, "wrong_password")


def in_thread(function, *args):
    return asyncio.to_thread(function, *args)
