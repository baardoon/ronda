"""Git repositories with playbooks. Nothing runs until a person approves its exact version."""
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path, PurePosixPath

import yaml

from .errors import UserError

URL = re.compile(r"^https?://[A-Za-z0-9.\-\[\]:]+/[^\s?#@]+$")
BRANCH = re.compile(r"^(?!.*(\.\.|//|@\{))[A-Za-z0-9_][A-Za-z0-9_./-]*$")
PROTOCOLS = "https:http"
EMPTY = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"   # what Git calls a tree without files
MAX_DIFF = 400_000
# Folders whose YAML files are parts of a playbook, not playbooks.
PARTS = {"roles", "tasks", "handlers", "vars", "defaults", "meta", "group_vars", "host_vars", "templates", "files",
         "collections", "molecule", "tests", "inventory", "inventories"}
# Characters that can make a change look different from what it is.
DECEPTIVE = re.compile("[\x00-\x08\x0b-\x1f\x7f-\x9f​-‏‪-‮⁠-⁩﻿]")


def valid_url(text):
    return bool(URL.match(text))


def git(folder, *args, login="", secret="", timeout=60, env=None):
    """Without the configuration of the machine, and without asking anything.
    The password travels in the environment: arguments are visible to other users."""
    command = ["git", "-c", "core.hooksPath=/dev/null", "-c", "http.followRedirects=false", "-c", "gc.auto=0",
               "-c", "credential.helper="]
    if secret:
        command += ["-c", 'credential.helper=!f() { echo "username=$GIT_LOGIN"; echo "password=$GIT_SECRET"; }; f']
    environment = {"PATH": os.environ.get("PATH", os.defpath), "HOME": "/nonexistent", "LC_ALL": "C.UTF-8",
                   "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_ATTR_NOSYSTEM": "1",
                   "GIT_TERMINAL_PROMPT": "0", "GIT_ALLOW_PROTOCOL": PROTOCOLS,
                   "GIT_LOGIN": login or "git", "GIT_SECRET": secret, **(env or {})}
    for name in ("HTTPS_PROXY", "HTTP_PROXY", "NO_PROXY", "https_proxy", "http_proxy", "no_proxy",
                 "SSL_CERT_FILE", "GIT_SSL_CAINFO"):
        if name in os.environ:
            environment[name] = os.environ[name]
    try:
        done = subprocess.run([*command, "--git-dir", str(folder), *args], capture_output=True, env=environment,
                              stdin=subprocess.DEVNULL, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise UserError("The Git server does not answer.") from None
    if done.returncode:
        lines = done.stderr.decode(errors="replace").strip().splitlines() or ["failed"]
        reason = next((x for x in lines if x.startswith(("fatal:", "error:"))), lines[-1])
        raise UserError(f"Git: {reason.split(': ', 1)[-1]}")
    return done.stdout.decode(errors="replace")


def fetch(folder, url, branch="", login="", secret=""):
    """Bring the last version, which is not the one that runs. Returns its commit."""
    if secret and not url.startswith("https://"):
        raise UserError("A password is only sent over HTTPS.")
    if not Path(folder).exists():
        Path(folder).mkdir(parents=True, mode=0o700)
        git(folder, "init", "--bare", "-q")
    source = f"refs/heads/{branch}" if branch else "HEAD"
    git(folder, "fetch", "-q", "--no-tags", "--no-recurse-submodules", "--", url, f"+{source}:refs/app/latest",
        login=login, secret=secret, timeout=300)
    return git(folder, "rev-parse", "refs/app/latest^{commit}").strip()


def approve(folder, commit):
    """Keep the version even if it disappears from the branch."""
    git(folder, "update-ref", "refs/app/approved", commit)


def changes(folder, approved, latest):
    """What a person reads before approving."""
    log = git(folder, "log", "--format=%h %s", "-n", "50", f"{approved}..{latest}" if approved else latest)
    diff = git(folder, "diff", "--no-ext-diff", "--no-textconv", "--no-color", approved or EMPTY, latest)
    visible = DECEPTIVE.sub(lambda m: f"\\u{ord(m[0]):04x}", diff[:MAX_DIFF])
    return {"commit": latest, "commits": [DECEPTIVE.sub("?", x) for x in log.splitlines()], "diff": visible,
            "truncated": len(diff) > MAX_DIFF}


class _Loader(yaml.SafeLoader):
    pass


_Loader.add_multi_constructor("", lambda loader, tag, node: None)   # !vault, !unsafe...


def is_playbook(text):
    try:
        plays = yaml.load(text, _Loader)
    except (yaml.YAMLError, ValueError, RecursionError):
        return False
    return isinstance(plays, list) and bool(plays) and all(
        isinstance(p, dict) and ("hosts" in p or "import_playbook" in p or "ansible.builtin.import_playbook" in p)
        for p in plays)


def playbooks(folder, commit):
    found = []
    for name in git(folder, "ls-tree", "-r", "-z", "--name-only", commit).split("\0"):
        path = PurePosixPath(name)
        if path.suffix not in (".yml", ".yaml") or len(path.parts) > 4 or name.startswith("-") or \
                any(p in PARTS or p.startswith(".") for p in path.parts) or not name.isprintable():
            continue
        found.append(name)
    return [name for name in sorted(found)[:300] if is_playbook(git(folder, "show", f"{commit}:{name}"))]


def export(folder, commit, target):
    """The files of one version, without the rest of the repository."""
    with tempfile.TemporaryDirectory(prefix="index-") as private:
        env = {"GIT_INDEX_FILE": f"{private}/index"}
        git(folder, "read-tree", commit, env=env)
        git(folder, "--work-tree", str(target), "checkout-index", "-a", "-q", f"--prefix={target}/", env=env)


def remove(folder):
    shutil.rmtree(folder, ignore_errors=True)
