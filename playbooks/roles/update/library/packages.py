#!/usr/bin/python3
"""The package manager of the host, whichever it is: APT, DNF or APK.

  ready    fail unless it can be used safely: space, locks and no broken packages
  pending  what an upgrade would do, and the command that does it
  clean    remove what was installed for something that is gone, and the downloads
"""
import fcntl
import fnmatch
import os
import re
import shutil
import subprocess
import time

from ansible.module_utils.basic import AnsibleModule

QUIET = {"LC_ALL": "C", "DEBIAN_FRONTEND": "noninteractive", "APT_LISTCHANGES_FRONTEND": "none"}


def run(*args):
    return subprocess.run(args, capture_output=True, text=True, env=dict(os.environ, **QUIET))


class Problem(Exception):
    def __init__(self, message, done=None):
        super().__init__(message)
        self.output = {"stdout": done.stdout, "stderr": done.stderr} if done else {}


def excluded(name, patterns):
    return any(fnmatch.fnmatch(name.split(":")[0], pattern) for pattern in patterns)


def choose(packages, security_only, exclude):
    """Split into what the settings allow and the names left out."""
    chosen, left_out = [], []
    for package in packages:
        if excluded(package["name"], exclude) or (security_only and not package["security"]):
            left_out.append(package["name"])
        elif package["current"]:  # new packages come along if something needs them
            chosen.append(package)
    return chosen, left_out


class Apt:
    locks = ["/var/lib/dpkg/lock-frontend", "/var/lib/dpkg/lock", "/var/lib/apt/lists/lock"]
    # Inst openssl [3.5.4-1] (3.5.4-2 Debian-Security:13/stable-security [amd64])
    INSTALL = re.compile(r"^Inst (\S+) (?:\[([^\]]+)\] )?\((\S+) (.*?)(?: \[[^\]]+\])?\)")
    REMOVE = re.compile(r"^Remv (\S+)")
    KEEP = ["--force-confdef", "--force-confold"]   # the configuration of the administrator

    def __init__(self, lock_timeout):
        self.lock_timeout = lock_timeout

    def check(self):
        audit = run("dpkg", "--audit")
        if audit.returncode or audit.stdout.strip():
            raise Problem("There are half-installed packages. See: dpkg --audit", audit)

    def repair(self):
        """Finish an installation that was cut short."""
        return run("dpkg", *self.KEEP, "--configure", "-a").stdout

    def refresh(self):
        deadline = time.monotonic() + self.lock_timeout
        while True:
            # Without this option a repository that is down would go unnoticed.
            done = run("apt-get", "-q", "-o", "APT::Update::Error-Mode=any", "update")
            if done.returncode == 0:
                return
            if "Could not get lock" not in done.stderr or time.monotonic() >= deadline:
                errors = [x for x in done.stderr.splitlines() if x.startswith("E:")]
                raise Problem("Could not refresh the package lists. " + " ".join(errors), done)
            time.sleep(1)

    @classmethod
    def parse(cls, text):
        packages, removals = [], []
        for line in text.splitlines():
            match = cls.INSTALL.match(line)
            if match:
                name, current, candidate, origin = match.groups()
                packages.append({"name": name, "current": current or "", "candidate": candidate,
                                 "security": "-security" in origin.lower()})
                continue
            match = cls.REMOVE.match(line)
            if match:
                removals.append(match.group(1))
        return packages, removals

    def simulate(self, arguments):
        plan = run("apt-get", "-s", "-q", *arguments)
        if plan.returncode:
            raise Problem("APT cannot work out the upgrade.", plan)
        return (*self.parse(plan.stdout), plan.stdout)

    def pending(self, security_only, exclude):
        arguments, left_out = ["dist-upgrade"], []
        packages, removals, text = self.simulate(arguments)
        if security_only or exclude:
            chosen, left_out = choose(packages, security_only, exclude)
            packages, removals = [], []
            if chosen:
                arguments = ["install", "--only-upgrade", *("%s=%s" % (p["name"], p["candidate"]) for p in chosen)]
                packages, removals, text = self.simulate(arguments)
                # A dependency may bring back something that was excluded.
                forced = [p["name"] for p in packages if excluded(p["name"], exclude)]
                if forced:
                    raise Problem("Excluded, but other updates need it: %s." % ", ".join(forced))
                left_out = [name for name in left_out if name not in {p["name"] for p in packages}]
        options = ["Dpkg::Options::=" + x for x in self.KEEP] + ["DPkg::Lock::Timeout=%d" % self.lock_timeout]
        command = ["apt-get", "-y", "-q", *(x for option in options for x in ("-o", option)), *arguments]
        return packages, removals, left_out, command, text

    def cleaning(self):
        wait = ["-o", "DPkg::Lock::Timeout=%d" % self.lock_timeout]
        return [["apt-get", "-y", "-q", *wait, "autoremove"], ["apt-get", "-q", *wait, "clean"]]


class Dnf:
    """DNF 4 and 5. RPM already keeps the configuration that was edited."""
    locks = ["/usr/lib/sysimage/rpm/.rpm.lock", "/var/lib/rpm/.rpm.lock"]
    NEVRA = re.compile(r"^(.+)-[^-\s]+-[^-\s]+\.\w+$")

    def __init__(self, lock_timeout):
        pass   # it waits on its own

    def check(self):
        done = run("rpm", "-q", "rpm")
        if done.returncode:
            raise Problem("The package database cannot be read.", done)

    def repair(self):
        return ""

    def refresh(self):
        done = run("dnf", "-q", "makecache", "--refresh")
        if done.returncode:
            raise Problem("Could not refresh the package lists. " + " ".join(done.stderr.split())[:500], done)

    @staticmethod
    def parse(text, installed, advisories):
        """`text`: name|version|architecture per line; `installed`: the same from rpm."""
        current = {}
        for line in filter(None, installed.splitlines()):
            if line.count("|") == 2:   # not "package x is not installed"
                name, version, arch = line.split("|")
                current[name, arch] = version
        secure = {m.group(1) for m in map(Dnf.NEVRA.match, advisories.split()) if m}
        found = {}
        for line in filter(None, map(str.strip, text.splitlines())):
            name, version, arch = line.split("|")
            before = current.get((name, arch)) or next((v for (n, _), v in current.items() if n == name), "")
            found[name, arch] = {"name": name, "current": before.replace("(none):", ""), "arch": arch,
                                 "candidate": version[2:] if version.startswith("0:") else version, "security": name in secure}
        return [found[key] for key in sorted(found)]

    @staticmethod
    def removals(text):
        """From the summary of a transaction. A package replaced by another is also removed, but not
        the old version of one that comes in: DNF 5 lists it too, and an old kernel gives way to the new."""
        gone, coming, part = set(), set(), ""
        for line in text.splitlines():
            words = line.split()
            if line and not line[0].isspace():
                part = words[0].rstrip(":")
            elif words and words[0] == "replacing":
                gone.add(re.sub(r"\.\w+$", "", words[1]))
            elif words and part == "Removing":
                gone.add(words[0])
            elif words and part in ("Installing", "Upgrading", "Downgrading", "Reinstalling"):
                coming.add(words[0])
        return sorted(gone - coming)

    def pending(self, security_only, exclude):
        query = run("dnf", "-q", "repoquery", "--upgrades", "--latest-limit=1", "--qf", "%{name}|%{evr}|%{arch}\n")
        if query.returncode:
            raise Problem("DNF cannot work out the upgrade.", query)
        names = sorted({line.split("|")[0].strip() for line in query.stdout.splitlines() if "|" in line})
        if not names:
            return [], [], [], [], "Nothing to upgrade."
        installed = run("rpm", "-q", "--qf", "%{NAME}|%{EVR}|%{ARCH}\n", *names)
        advisories = run("dnf", "-q", "updateinfo", "list", "--updates", "--security")
        packages = self.parse(query.stdout, installed.stdout, advisories.stdout)
        arguments, left_out = ["upgrade"], []
        if security_only or exclude:
            packages, left_out = choose(packages, security_only, exclude)
            if not packages:
                return [], [], left_out, [], "Everything pending is left out."
            arguments += ["--exclude=" + pattern for pattern in exclude]
            arguments += ["%s-%s.%s" % (p["name"], p["candidate"], p["arch"]) for p in packages]
        plan = run("dnf", "--assumeno", *arguments)   # it always ends with an error: the answer is no
        text = plan.stdout + plan.stderr
        if re.search(r"^(Error|Failed to resolve)|^ Problem", text.replace("Error: Operation aborted", ""), re.M):
            raise Problem("DNF cannot work out the upgrade.", plan)
        for package in packages:
            del package["arch"]
        return packages, self.removals(plan.stdout), left_out, ["dnf", "-y", *arguments], text

    def cleaning(self):
        return [["dnf", "-y", "autoremove"], ["dnf", "clean", "packages"]]


class Apk:
    """It has no list of security updates, and leaves new configuration files aside as .apk-new."""
    locks = []   # it waits on its own
    # (1/2) Upgrading musl (1.2.5-r0 -> 1.2.5-r1)
    STEP = re.compile(r"^\(\s*\d+/\d+\) (Upgrading|Downgrading|Replacing|Installing|Purging) (\S+) \((?:(\S+) -> )?(\S+?)\)")

    def __init__(self, lock_timeout):
        self.base = ["apk", "--no-progress", "--wait", str(lock_timeout)]

    def check(self):
        done = run(*self.base, "info", "-e", "apk-tools")
        if done.returncode:
            raise Problem("The package database cannot be read.", done)

    def repair(self):
        return ""

    def refresh(self):
        done = run(*self.base, "update")
        if done.returncode:
            raise Problem("Could not refresh the package lists. " + " ".join((done.stderr or done.stdout).split())[:500], done)

    @classmethod
    def parse(cls, text):
        packages, removals = [], []
        for action, name, current, candidate in filter(None, (m and m.groups() for m in map(cls.STEP.match, text.splitlines()))):
            if action == "Purging":
                removals.append(name)
            else:
                packages.append({"name": name, "current": current or "", "candidate": candidate, "security": False})
        return packages, removals

    def simulate(self, names):
        plan = run(*self.base, "upgrade", "--simulate", *names)
        if plan.returncode:
            raise Problem("APK cannot work out the upgrade.", plan)
        return (*self.parse(plan.stdout), plan.stdout)

    def pending(self, security_only, exclude):
        if security_only:
            raise Problem("Alpine does not say which updates are for security. Use a policy that updates everything.")
        names, left_out = [], []
        packages, removals, text = self.simulate(names)
        if exclude:
            chosen, left_out = choose(packages, False, exclude)
            packages, removals, names = [], [], [p["name"] for p in chosen]
            if names:
                packages, removals, text = self.simulate(names)
                forced = [p["name"] for p in packages if excluded(p["name"], exclude)]
                if forced:
                    raise Problem("Excluded, but other updates need it: %s." % ", ".join(forced))
        return packages, removals, left_out, [*self.base, "upgrade", *names], text

    def cleaning(self):
        # It already removes what is not needed. Cleaning fails where nothing is kept.
        return [[*self.base, "cache", "clean"]] if os.path.isdir("/etc/apk/cache") else []


def locked(paths):
    for path in filter(os.path.exists, paths):
        with open(path, "r+") as f:
            try:
                fcntl.lockf(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                return path
    return None


def ready(manager, min_free_mb, lock_timeout):
    for path, minimum in min_free_mb.items():
        if os.path.isdir(path):
            stat = os.statvfs(path)
            free = stat.f_bavail * stat.f_frsize // 1024**2
            if free < int(minimum):
                raise Problem("Only %d MB free in %s, %s MB required." % (free, path, minimum))
    deadline = time.monotonic() + lock_timeout
    while True:
        lock = locked(manager.locks)
        if not lock:
            break
        if time.monotonic() >= deadline:
            raise Problem("Another package manager is running (%s is locked)." % lock)
        time.sleep(1)
    manager.check()


def main():
    module = AnsibleModule(argument_spec={
        "action": {"choices": ["ready", "pending", "clean"], "required": True},
        "min_free_mb": {"type": "dict", "default": {}},
        "lock_timeout": {"type": "int", "default": 60},
        "repair": {"type": "bool", "default": False},
        "refresh": {"type": "bool", "default": True},
        "security_only": {"type": "bool", "default": False},
        "exclude": {"type": "list", "elements": "str", "default": []},
    })
    options = module.params
    manager = (Apt if shutil.which("apt-get") else Apk if shutil.which("apk") else Dnf)(options["lock_timeout"])
    try:
        if options["action"] == "ready":
            ready(manager, options["min_free_mb"], options["lock_timeout"])
            module.exit_json(changed=False)
        if options["action"] == "clean":
            text = ""
            for command in manager.cleaning():
                done = run(*command)
                text += done.stdout
                if done.returncode:
                    raise Problem("The host was updated, but it could not be cleaned.", done)
            module.exit_json(changed=True, stdout=text)
        repaired = manager.repair() if options["repair"] else ""
        if options["refresh"]:
            manager.refresh()
        packages, removals, left_out, command, text = manager.pending(options["security_only"], options["exclude"])
    except Problem as problem:
        module.fail_json(msg=str(problem), **problem.output)
    module.exit_json(changed=bool(repaired), packages=packages, removals=removals, left_out=left_out,
                     command=command, stdout=repaired + text)


if __name__ == "__main__":
    main()
