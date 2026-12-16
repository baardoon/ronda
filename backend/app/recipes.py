"""Playbooks made by choosing steps. What runs is an ordinary playbook, which also works without this application.

Each step is a play of its own, so each one is a column of the run."""
import posixpath
import re
import shlex
import unicodedata
from typing import Annotated, Literal

import yaml
from pydantic import AfterValidator, Field, StringConstraints, model_validator

from .errors import UserError
from .gate import Body, Text, must

SECRET = "SECRET_"          # before the name of each secret, in the environment of Ansible
TEMPLATE = re.compile(r"\{\{|\{%|\{#")
REFERENCE = re.compile(r"\{\{ *([A-Z][A-Z0-9_]*) *\}\}")
# Deleting one of these, or what hangs directly from the root, leaves no system.
VITAL = {"/etc/ssh", "/etc/pam.d", "/etc/systemd", "/usr/bin", "/usr/lib", "/usr/lib64", "/usr/sbin", "/usr/share", "/usr/local",
         "/var/lib", "/var/log", "/boot/efi", "/boot/grub", "/boot/grub2", "/var/lib/dpkg", "/var/lib/rpm", "/var/lib/docker"}
REAL = {"when": ["not ansible_check_mode"]}      # it depends on something that a simulation has not done
# A container keeps the boot_id of its host, so its first process is compared too.
# Without D-Bus, the first order does not work; without systemd, neither does the second.
RESTART = {"reboot_timeout": 600,
           "reboot_command": 'sh -c "shutdown -r now || systemctl reboot || reboot"',
           "boot_time_command": "sh -c \"cat /proc/sys/kernel/random/boot_id; cut -d' ' -f22 /proc/1/stat\""}
NEEDS_REBOOT = """\
if [ -e /run/reboot-required ]; then echo yes
elif ! systemd-detect-virt --container --quiet; then
  started=$(awk '/^btime/ {print $2}' /proc/stat)
  if [ -n "$(find /boot -maxdepth 1 -name 'vmlinuz-*' -newerct "@$started")" ]; then echo yes; fi
fi
"""
BINDINGS = "import importlib.util as i, sys; sys.exit(not any(map(i.find_spec, ('apt', 'libdnf5', 'dnf'))))"
RUNNING = "if command -v systemctl >/dev/null; then systemctl is-active {0}; else rc-service {0} status; fi"


def lines(text):
    return all(c in "\n\t" or not unicodedata.category(c).startswith("C") for c in text)


def whole_path(path):
    return path.startswith("/") and path.isprintable() and posixpath.normpath(path) == path and not path.startswith("//")


def one_line(size, pattern=None, least=1):
    return Annotated[str, StringConstraints(strip_whitespace=True, min_length=least, max_length=size, pattern=pattern), must(str.isprintable)]


def many_lines(size, least=0):
    return Annotated[str, AfterValidator(lambda text: text.replace("\r\n", "\n")), Field(min_length=least, max_length=size), must(lines)]


Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80), must(str.isprintable),
                  must(lambda text: not TEMPLATE.search(text))]
Path = Annotated[str, StringConstraints(strip_whitespace=True, max_length=300), must(whole_path)]
Account = one_line(32, r"^[a-z_][a-z0-9_-]*$")
Package = one_line(100, r"^[A-Za-z0-9@][A-Za-z0-9@+._:=~/-]*$")
Unit = one_line(100, r"^[A-Za-z0-9][A-Za-z0-9@._:\\-]*$")
SecretName = Annotated[str, Field(pattern=r"^[A-Z][A-Z0-9_]{0,39}$"),
                       must(lambda name: name not in ("PATH", "HOME", "IFS", "SHELL", "USER", "ENV", "PWD"))]
SecretValue = one_line(1000, least=4)      # in one line, and not so short that hiding it would hide everything


class Step(Body):
    title: Title
    only: Literal["", "Debian", "RedHat"] = ""      # the families of Ansible
    after_change: bool = False                      # only if the previous one changed something
    go_on: bool = False                             # even if it fails


class Packages(Step):
    kind: Literal["packages"]
    state: Literal["present", "latest", "absent"]
    names: list[Package] = Field(min_length=1, max_length=100)

    def tasks(self, this, secrets):
        fresh = {} if self.state == "absent" else {"update_cache": True}
        # A small system may not have what Ansible needs. It installs it by itself, but not in a simulation.
        return [{"name": "See if it can be simulated", "ansible.builtin.command": {"argv": ["python3", "-c", BINDINGS]},
                 "register": f"{this}_ready", "changed_when": False, "failed_when": False, "check_mode": False, "when": ["ansible_check_mode"]},
                {"ansible.builtin.package": {"name": self.names, "state": self.state, **fresh},
                 "when": [f"not ansible_check_mode or {this}_ready.rc == 0"]}]


class Service(Step):
    kind: Literal["service"]
    name: Unit
    state: Literal["", "started", "stopped", "restarted", "reloaded"] = ""
    enabled: bool | None = None

    @model_validator(mode="after")
    def something(self):
        if not self.state and self.enabled is None:
            raise ValueError("nothing to do")
        return self

    def tasks(self, this, secrets):
        return [{"ansible.builtin.service": {"name": self.name, **({"state": self.state} if self.state else {}),
                                             **({} if self.enabled is None else {"enabled": self.enabled})}}]


class File(Step):
    kind: Literal["file"]
    action: Literal["write", "folder", "line", "delete"]
    path: Path
    content: many_lines(200_000) = ""
    line: one_line(2000, least=0) = ""
    starts: one_line(500, least=0) = ""      # the line that is replaced
    owner: Account | Literal[""] = ""
    mode: Annotated[str, Field(pattern=r"^([0-7]{3,4})?$")] = ""

    @model_validator(mode="after")
    def sensible(self):
        if self.action == "delete" and (self.path.count("/") < 2 or self.path in VITAL):
            raise UserError(f"Without {self.path} the system would not work.")
        if self.action == "line" and not self.line:
            raise ValueError("nothing to write")
        return self

    def tasks(self, this, secrets):
        rights = {**({"owner": self.owner} if self.owner else {}), **({"mode": self.mode.zfill(4)} if self.mode else {})}
        if self.action == "delete":
            return [{"ansible.builtin.file": {"path": self.path, "state": "absent"}}]
        if self.action == "folder":
            return [{"ansible.builtin.file": {"path": self.path, "state": "directory", **rights}}]
        if self.action == "line":
            same = {"regexp": r"^\s*" + re.escape(self.starts)} if self.starts else {}
            return [{"ansible.builtin.lineinfile": {"path": self.path, "line": self.line, **same, "create": True, **rights}}]
        content, used = filled(self.content, secrets)
        # With secrets, what changes in the file is not shown.
        return [{"ansible.builtin.copy": {"dest": self.path, "content": content, **rights},
                 **({"diff": False, "vars": {n: secret(n) for n in used}} if used else {})}]


class Person(Step):
    kind: Literal["user"]
    name: Annotated[Account, must(lambda name: name != "root")]
    state: Literal["present", "absent"]
    shell: Path | Literal[""] = ""       # as it is, or the one of the system
    sudo: bool = False
    keys: list[one_line(2000, r"^(ssh-(ed25519|rsa)|ecdsa-sha2-nistp(256|384|521)|sk-[a-z0-9@.-]+) [A-Za-z0-9+/=]+( .*)?$")] = Field(default=[], max_length=20)
    remove_home: bool = False

    def tasks(self, this, secrets):
        rules = f"/etc/sudoers.d/90-{self.name}"
        if self.state == "absent":
            return [{"name": "Do not delete the user of this connection",
                     "ansible.builtin.assert": {"that": [f"ansible_user | default('') != '{self.name}'"],
                                                "fail_msg": "This user is the one that Ansible enters with.", "quiet": True}},
                    {"ansible.builtin.user": {"name": self.name, "state": "absent", **({"remove": True} if self.remove_home else {})}},
                    {"name": "Remove its permissions", "ansible.builtin.file": {"path": rules, "state": "absent"}}]
        tasks = [{"ansible.builtin.user": {"name": self.name, **({"shell": self.shell} if self.shell else {})}}]
        # A simulation has not created it, and what follows needs it. As that user: it owns the folder.
        exists = {"when": [f"not (ansible_check_mode and {this} is changed)"]}
        if self.keys:
            tasks += [{"name": "Folder of its keys", "ansible.builtin.file": {"path": "~/.ssh", "state": "directory", "mode": "0700"},
                       "become_user": self.name, **exists},
                      {"name": "Its keys", "ansible.builtin.lineinfile": {"path": "~/.ssh/authorized_keys", "line": Ours("{{ item }}"),
                                                                         "create": True, "mode": "0600"},
                       "loop": self.keys, "become_user": self.name, **exists}]
        if self.sudo:
            tasks.append({"name": "What it needs to be an administrator",
                          "ansible.builtin.package": {"name": "sudo", "state": "present", "update_cache": True}, **REAL})
            tasks.append({"name": "Administrator without a password", "ansible.builtin.copy": {
                "dest": rules, "content": f"{self.name} ALL=(ALL) NOPASSWD:ALL\n", "mode": "0440", "validate": "/usr/sbin/visudo -cf %s"}, **REAL})
        return tasks


class Cron(Step):
    kind: Literal["cron"]
    name: Annotated[one_line(80), must(lambda text: not TEMPLATE.search(text))]
    state: Literal["present", "absent"]
    when: one_line(100, r"^(\S+( +\S+){4})?$", least=0) = ""
    command: one_line(1000, least=0) = ""
    user: Account = "root"

    @model_validator(mode="after")
    def complete(self):
        if self.state == "present" and not (self.when and self.command):
            raise ValueError("incomplete")
        if not all(re.fullmatch(r"[0-9A-Za-z*/,-]+", part) for part in self.when.split()):
            raise ValueError("not a time")
        return self

    def tasks(self, this, secrets):
        about = {"name": self.name, "user": self.user, "state": self.state}
        if self.state == "present":
            about |= dict(zip(("minute", "hour", "day", "month", "weekday"), self.when.split())) | {"job": self.command}
        return [{"ansible.builtin.cron": about}]


class Reboot(Step):
    kind: Literal["reboot"]
    always: bool = False

    def tasks(self, this, secrets):
        if self.always:
            return [{"ansible.builtin.reboot": RESTART}]
        return [{"name": "See if it needs one", "ansible.builtin.shell": {"cmd": NEEDS_REBOOT}, "register": f"{this}_needed",
                 "changed_when": False, "check_mode": False},
                {"ansible.builtin.reboot": RESTART, "when": [f"{this}_needed.stdout | default('') == 'yes'"]}]


class Check(Step):
    kind: Literal["check"]
    what: Literal["service", "port", "url"]
    service: Unit | Literal[""] = ""
    port: int | None = Field(default=None, ge=1, le=65535)
    url: one_line(500, r"^(https?://[^\s{}]+)?$", least=0) = ""
    status: int = Field(default=200, ge=100, le=599)

    @model_validator(mode="after")
    def complete(self):
        if not getattr(self, self.what):
            raise ValueError("incomplete")
        return self

    def tasks(self, this, secrets):
        again = {"retries": 5, "delay": 3, "until": f"{this} is succeeded"}
        if self.what == "service":
            return [{"ansible.builtin.shell": {"cmd": RUNNING.format(shlex.quote(self.service))}, "changed_when": False, **again, **REAL}]
        if self.what == "port":
            return [{"ansible.builtin.wait_for": {"port": self.port, "timeout": 30}, **REAL}]
        return [{"ansible.builtin.uri": {"url": self.url, "status_code": self.status}, **again, **REAL}]


class Command(Step):
    kind: Literal["command"]
    command: Annotated[many_lines(20_000, least=1), must(str.strip)]
    folder: Path | Literal[""] = ""
    user: Account | Literal[""] = ""
    codes: list[Annotated[int, Field(ge=0, le=255)]] = Field(default=[0], min_length=1, max_length=20)
    bad_text: one_line(200, least=0) = ""         # it has failed if it says this
    only_reads: bool = False                  # it changes nothing, so it is not shown as a change

    def tasks(self, this, secrets):
        used = [n for n in secrets if re.search(rf"\$(\{{{n}\b|{n}\b)", self.command)]
        failed = [f"{this}.rc | default(0) not in {sorted(set(self.codes))}"]
        told = {}
        if self.bad_text:
            told = {"vars": {"bad_text": self.bad_text}}
            failed = [f"{failed[0]} or bad_text in ({this}.stdout | default('')) + ({this}.stderr | default(''))"]
        return [{"ansible.builtin.shell": {"cmd": self.command, **({"chdir": self.folder} if self.folder else {})},
                 **({"become_user": self.user} if self.user else {}),
                 **({"environment": {n: secret(n) for n in used}} if used else {}), **told,
                 "failed_when": failed, **({"changed_when": False} if self.only_reads else {}), **REAL},
                {"name": "What it said", "ansible.builtin.debug": {"msg": Ours(f"{{{{ ({this}.stdout_lines | default([])) + ({this}.stderr_lines | default([])) }}}}")},
                 "when": [f"{this} is not skipped"]}]


AnyStep = Annotated[Packages | Service | File | Person | Cron | Reboot | Check | Command, Field(discriminator="kind")]


class Recipe(Body):
    name: Text
    steps: list[AnyStep] = Field(min_length=1, max_length=50)


class SavedRecipe(Recipe):
    # With no value, the one that was saved. Those that are missing are deleted.
    secrets: dict[SecretName, SecretValue | None] = Field(default={}, max_length=50)


class Draft(Recipe):
    secrets: list[SecretName] = Field(default=[], max_length=50)


class Unsafe(str):
    """Ansible must take it as it is, even with {{ inside."""


class Ours(str):
    """A template written here, not by the person."""


class Dumper(yaml.SafeDumper):
    def increase_indent(self, flow=False, indentless=False):
        return super().increase_indent(flow, False)

    def ignore_aliases(self, data):
        return True


def _text(dumper, value, tag="tag:yaml.org,2002:str"):
    return dumper.represent_scalar(tag, str(value), style="|" if "\n" in value else None)


Dumper.add_representer(str, _text)
Dumper.add_representer(Ours, _text)
Dumper.add_representer(Unsafe, lambda dumper, value: _text(dumper, value, "!unsafe"))


def literal(text):
    return Unsafe(text) if TEMPLATE.search(text) else text


def secret(name):
    return Ours(f"{{{{ lookup('ansible.builtin.env', '{SECRET}{name}', default=undef()) }}}}")


def filled(content, secrets):
    """The text of a file, where {{ NAME }} is a secret. Returns it and which ones it has."""
    used = sorted({n for n in REFERENCE.findall(content) if n in secrets})
    if not used:
        return literal(content), []
    if TEMPLATE.search(REFERENCE.sub(lambda m: "" if m[1] in used else m[0], content)):
        raise UserError("A file with secrets cannot have other text between double braces.")
    return Ours(content), used


def _plain(value):
    """What the person wrote is never a template. The rest is written here."""
    if isinstance(value, dict):
        return {k: _plain(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_plain(v) for v in value]
    return literal(value) if type(value) is str else value


def write(recipe, secrets=()):
    """The playbook, as text."""
    plays = []
    for number, step in enumerate(recipe.steps, 1):
        this, tasks, conditions = f"step_{number}", [], []
        if step.only:
            conditions.append(f"ansible_facts['os_family'] == '{step.only}'")
        if step.after_change and number > 1:
            conditions.append(f"step_{number - 1} is changed")
        for task in step.tasks(this, secrets):
            main = "name" not in task
            module = next(k for k in task if k.startswith("ansible.builtin."))
            done = {"name": step.title if main else task.pop("name"), module: task.pop(module), **task,
                    **({"register": this} if main else {})}
            when = conditions + done.pop("when", [])
            if when:
                done["when"] = when
            if step.go_on and not module.endswith(".assert"):      # that one protects
                done["ignore_errors"] = True
            tasks.append(_plain(done))
        plays.append({"name": step.title, "hosts": "all", "become": True, "gather_facts": number == 1,
                      # To become another user without leaving files that others can read.
                      **({"vars": {"ansible_pipelining": True}} if "become_user" in str(tasks) else {}), "tasks": tasks})
    head = f"# {recipe.name}\n"
    if any(SECRET in str(p) for p in plays):
        head += f"# Its secrets are read from the environment: {SECRET}NAME=... ansible-playbook ...\n"
    return head + "---\n" + "\n".join(yaml.dump([p], Dumper=Dumper, sort_keys=False, allow_unicode=True, width=1000) for p in plays)


def file_name(name):
    """Chosen once: the schedules look for it."""
    plain = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    plain = re.sub(r"[^a-z0-9]+", "-", plain).strip("-")
    return f"{plain if plain and plain != 'requirements' else 'playbook'}.yml"
