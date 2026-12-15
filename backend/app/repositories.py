"""Git repositories with playbooks. Nothing runs until a person approves its exact version."""
import contextlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path, PurePosixPath

import yaml

from .errors import UserError

URL = re.compile(r"^https?://[A-Za-z0-9.\-\[\]:]+/[^\s?#@]+$")
SSH = (re.compile(r"^ssh://(?:[A-Za-z0-9_][A-Za-z0-9_.-]*@)?([A-Za-z0-9][A-Za-z0-9.-]*)(?::([0-9]{1,5}))?/[^\s?#]+$"),
       re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.-]*@([A-Za-z0-9][A-Za-z0-9.-]*)():[^\s?#-][^\s?#]*$"))
BRANCH = re.compile(r"^(?!.*(\.\.|//|@\{))[A-Za-z0-9_][A-Za-z0-9_./-]*$")
PROTOCOLS = "https:http:ssh"
EMPTY = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"   # what Git calls a tree without files
MAX_DIFF = 400_000
# Folders whose YAML files are parts of a playbook, not playbooks.
PARTS = {"roles", "tasks", "handlers", "vars", "defaults", "meta", "group_vars", "host_vars", "templates", "files",
         "collections", "molecule", "tests", "inventory", "inventories"}
# Characters that can make a change look different from what it is.
DECEPTIVE = re.compile("[\x00-\x08\x0b-\x1f\x7f-\x9f​-‏‪-‮⁠-⁩﻿]")


def valid_url(text):
    return bool(URL.match(text) or ssh_server(text))


def ssh_server(url):
    """Its address and port, or None if it is not an SSH one."""
    match = next(filter(None, (pattern.match(url) for pattern in SSH)), None)
    return match and (match[1], int(match[2] or 22))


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
        if any("Host key verification failed" in x for x in lines):
            raise UserError("The Git server is not the one that was verified: its fingerprint is another.")
        reason = next((x for x in lines if x.startswith(("fatal:", "error:"))), lines[-1])
        raise UserError(f"Git: {reason.split(': ', 1)[-1]}")
    return done.stdout.decode(errors="replace")


@contextlib.contextmanager
def ssh_access(key, host_key):
    """The only moment when the key is in clear. The server must be the one that was verified."""
    with tempfile.TemporaryDirectory(prefix="git-") as private:
        for name, text in (("key", key), ("known_hosts", f"git {host_key}\n")):
            with open(os.open(f"{private}/{name}", os.O_WRONLY | os.O_CREAT, 0o600), "w") as f:
                f.write(text)
        yield {"GIT_SSH_COMMAND": f"ssh -F none -i {private}/key -o IdentitiesOnly=yes -o BatchMode=yes"
                                  f" -o StrictHostKeyChecking=yes -o HostKeyAlias=git -o GlobalKnownHostsFile=/dev/null"
                                  f" -o UserKnownHostsFile={private}/known_hosts -o ConnectTimeout=15"}


def fetch(folder, url, branch="", login="", secret="", key="", host_key=""):
    """Bring the last version, which is not the one that runs. Returns its commit."""
    if secret and not url.startswith("https://"):
        raise UserError("A password is only sent over HTTPS.")
    if not Path(folder).exists():
        Path(folder).mkdir(parents=True, mode=0o700)
        git(folder, "init", "--bare", "-q")
    source = f"refs/heads/{branch}" if branch else "HEAD"
    with ssh_access(key, host_key) if ssh_server(url) else contextlib.nullcontext({}) as env:
        git(folder, "fetch", "-q", "--no-tags", "--no-recurse-submodules", "--", url, f"+{source}:refs/app/latest",
            login=login, secret=secret, timeout=300, env=env)
    return git(folder, "rev-parse", "refs/app/latest^{commit}").strip()


def upload(folder, files, previous=""):
    """Files from a person's computer, as one more version. Returns its commit."""
    if not Path(folder).exists():
        Path(folder).mkdir(parents=True, mode=0o700)
        git(folder, "init", "--bare", "-q")
    with tempfile.TemporaryDirectory(prefix="upload-") as private:
        work = Path(private, "files")
        work.mkdir()
        for name, content in files:
            path = work / name
            try:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(content)
            except OSError:
                raise UserError(f"Two files cannot be saved together: {name}") from None
        env = {"GIT_INDEX_FILE": f"{private}/index", "GIT_AUTHOR_NAME": "upload", "GIT_AUTHOR_EMAIL": "upload",
               "GIT_COMMITTER_NAME": "upload", "GIT_COMMITTER_EMAIL": "upload"}
        # Forced: what its own .gitignore leaves out was also chosen by the person.
        git(folder, "--work-tree", str(work), "add", "-A", "-f", "--", str(work), env=env)
        tree = git(folder, "write-tree", env=env).strip()
        if previous and tree == git(folder, "rev-parse", f"{previous}^{{tree}}").strip():
            return previous
        commit = git(folder, "commit-tree", tree, *(["-p", previous] if previous else []), "-m", "Upload", env=env).strip()
    if not playbooks(folder, commit):
        raise UserError("There are no playbooks in those files.")
    git(folder, "update-ref", "refs/app/latest", commit)
    return commit


def approve(folder, commit):
    """Keep the version even if it disappears from the branch."""
    git(folder, "update-ref", "refs/app/approved", commit)


def changes(folder, approved, latest):
    """What a person reads before approving."""
    log = git(folder, "log", "--format=%h %s", "-n", "50", f"{approved}..{latest}" if approved else latest)
    diff = git(folder, "diff", "--no-ext-diff", "--no-textconv", "--no-color", approved or EMPTY, latest)
    visible = DECEPTIVE.sub(lambda m: f"\\u{ord(m[0]):04x}", diff[:MAX_DIFF])
    return {"commit": latest, "commits": [DECEPTIVE.sub("?", x) for x in log.splitlines()], "diff": visible,
            "truncated": len(diff) > MAX_DIFF, "needs": sorted({str(n) for _, _, names in requirements(folder, latest) for n in names})}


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


def requirements(folder, commit):
    """What it asks for from outside: (kind, file, names)."""
    files = set(git(folder, "ls-tree", "-r", "-z", "--name-only", commit).split("\0"))
    found = []
    for path in ("requirements", "collections/requirements", "roles/requirements"):
        name = next((path + end for end in (".yml", ".yaml") if path + end in files), None)
        if not name:
            continue
        try:
            wanted = yaml.load(git(folder, "show", f"{commit}:{name}"), _Loader)
        except yaml.YAMLError:
            raise UserError(f"{name} is not valid YAML.") from None
        if isinstance(wanted, list):   # the old format, only for roles
            wanted = {"roles": wanted}
        for kind in ("collections", "roles"):
            items = wanted.get(kind) if isinstance(wanted, dict) else None
            if items:
                found.append((kind[:-1], name, [(x.get("name") or x.get("src") or "?") if isinstance(x, dict) else x for x in items]))
    return found


def install(folder, commit, target):
    """Download what it asks for, once, so the approved version always runs with the same.
    Returns what was installed."""
    wanted = requirements(folder, commit)
    target = Path(target)
    shutil.rmtree(target, ignore_errors=True)
    if not wanted:
        return []
    with tempfile.TemporaryDirectory(prefix="galaxy-") as private:
        files = Path(private, "files")
        files.mkdir()
        export(folder, commit, files)
        Path(private, "ansible.cfg").touch()
        env = {"PATH": f"{Path(sys.executable).parent}:{os.environ.get('PATH', os.defpath)}", "HOME": private,
               "LC_ALL": "C.UTF-8", "ANSIBLE_CONFIG": f"{private}/ansible.cfg", "ANSIBLE_NOCOLOR": "1",
               "GIT_TERMINAL_PROMPT": "0", "GIT_ALLOW_PROTOCOL": "https", "PYTHONWARNINGS": "ignore",
               **{k: v for k, v in os.environ.items() if k.lower() in ("https_proxy", "http_proxy", "no_proxy", "ssl_cert_file")}}
        try:
            for kind, name, _ in wanted:
                done = subprocess.run(
                    ["ansible-galaxy", kind, "install", "-r", name, "-p", str(target / f"{kind}s")], cwd=files, env=env,
                    capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=600)
                if done.returncode:
                    lines = [x for x in (done.stderr + done.stdout).splitlines() if "ERROR" in x] or ["failed"]
                    raise UserError(f"Could not download what {name} asks for: {lines[0][:400]}")
        except BaseException as error:
            shutil.rmtree(target, ignore_errors=True)
            if isinstance(error, subprocess.TimeoutExpired):
                raise UserError("Ansible Galaxy does not answer.") from None
            raise
    found = []
    for path in target.glob("collections/ansible_collections/*/*/MANIFEST.json"):
        about = json.loads(path.read_text())["collection_info"]
        found.append(f"{about['namespace']}.{about['name']} {about['version']}")
    for path in target.glob("roles/*/meta/.galaxy_install_info"):
        about = yaml.safe_load(path.read_text()) or {}
        found.append(f"{path.parts[-3]} {about.get('version') or ''}".strip())
    return sorted(found)


def remove(folder):
    shutil.rmtree(folder, ignore_errors=True)
