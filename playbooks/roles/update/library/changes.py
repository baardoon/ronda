#!/usr/bin/python3
"""What changes in the packages that are pending, and which vulnerabilities (CVE) it fixes.

Everything comes from the repositories of the host, with its own configuration. It is only
information: what cannot be read is left out, and it never fails.
"""
import concurrent.futures
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
import urllib.request

from ansible.module_utils.basic import AnsibleModule

CVE = re.compile(r"CVE-\d{4}-\d{4,7}")
LONGEST = 4000       # letters kept of each text
AT_ONCE = 4
SEVERITIES = ("low", "moderate", "important", "critical")


def run(*args, **more):
    try:
        return subprocess.run(args, capture_output=True, text=True, errors="replace", env=dict(os.environ, LC_ALL="C"),
                              timeout=more.get("timeout", 60)).stdout
    except (OSError, subprocess.TimeoutExpired):
        return ""


def cves(text):
    return sorted(set(CVE.findall(text)))


def cut(text):
    text = text.strip()
    return text if len(text) <= LONGEST else text[:LONGEST].rsplit("\n", 1)[0] + "\n[...]"


class Apt:
    ENTRY = re.compile(r"^\S+ \(([^)\s]+)\) [^;\n]+;.*$", re.M)
    URI = re.compile(r"^'([^']+)'", re.M)

    @staticmethod
    def newer(version, installed):
        return subprocess.run(["dpkg", "--compare-versions", version, "gt", installed]).returncode == 0

    @classmethod
    def since(cls, text, installed, newer=None):
        """The entries after what is installed. The newest are at the top."""
        for entry in cls.ENTRY.finditer(text):
            if not (newer or cls.newer)(entry.group(1), installed):
                return text[:entry.start()]
        return text if cls.ENTRY.search(text) else ""

    @staticmethod
    def download(uri):
        """With the proxies and the certificates of APT."""
        with tempfile.TemporaryDirectory() as folder:
            os.chmod(folder, 0o755)     # it downloads as another user
            target = os.path.join(folder, "changelog")
            run("/usr/lib/apt/apt-helper", "download-file", uri, target)
            try:
                with open(target, errors="replace") as f:
                    return f.read(5000000)
            except OSError:
                return ""

    def find(self, packages, deadline):
        groups = {}     # many packages come from the same source
        for package in packages:
            if time.monotonic() > deadline:
                break
            uri = self.URI.search(run("apt-get", "changelog", "--print-uris", "%(name)s=%(candidate)s" % package))
            if uri:
                groups.setdefault(uri.group(1), []).append(package)
        with concurrent.futures.ThreadPoolExecutor(AT_ONCE) as pool:
            texts = pool.map(lambda uri: self.download(uri) if time.monotonic() < deadline else "", groups)
            for group, text in zip(groups.values(), texts):
                # The changelog has the version of the source, which is not always the one of the package.
                source = run("dpkg-query", "-W", "-f", "${source:Version}", group[0]["name"]).strip()
                news = self.since(text, source or group[0]["current"]) if text else ""
                if news:
                    yield [p["name"] for p in group], cut(news), cves(news), ""


class Dnf:
    """The advisories of the distribution, and the changelog of what has none."""
    NEVRA = re.compile(r"(?:^|\s)(\S+)-[^-\s]+-[^-\s]+\.\w+(?=\s|$)", re.M)
    ADVISORY = re.compile(r"^(?:Name|  Update ID)\s*: (\S+)", re.M)
    SEVERITY = re.compile(r"^\s*Severity\s*: (\w+)", re.M)
    LOG = re.compile(r"^Changelogs? for (\S+)-[^-\s]+-[^-\s]+\.\w+$", re.M)

    @classmethod
    def advisories(cls, listed, info):
        """name -> [(text, CVE, severity)]. `listed` says which packages each advisory is for."""
        found, starts = {}, list(cls.ADVISORY.finditer(info))
        for one, following in zip(starts, starts[1:] + [None]):
            text = info[one.start():following.start() if following else len(info)]
            says = re.search(r"^\s*Description\s*: (.*?)(?=^\s*\w[\w ]*?\s*: |\Z)", text, re.M | re.S)
            says = re.sub(r"^\s*: ?", "", says.group(1), flags=re.M) if says else ""
            severity = cls.SEVERITY.search(text)
            found[one.group(1)] = (says.strip(), cves(text), severity.group(1).lower() if severity else "")
        by_package = {}
        for line in listed.splitlines():
            number, name = line.split(" ", 1)[0], cls.NEVRA.search(line)
            if number not in found or not name:
                continue
            says, numbers, severity = found[number]
            word = re.search(r"(\w+)/Sec\.", line)      # DNF 4 says it only in the list
            entry = (says, numbers, severity or (word.group(1).lower() if word else ""))
            if entry not in by_package.setdefault(name.group(1), []):
                by_package[name.group(1)].append(entry)
        return by_package

    @classmethod
    def logs(cls, text, installed):
        """name -> what was written since the version that is installed."""
        found, starts = {}, list(cls.LOG.finditer(text))
        for one, following in zip(starts, starts[1:] + [None]):
            name, body = one.group(1), text[one.end():following.start() if following else len(text)]
            entries = re.split(r"^(?=\* )", body, flags=re.M)[1:]
            before, news = installed.get(name, "").split(":")[-1], []
            for entry in entries:
                if before and entry.split("\n", 1)[0].rstrip().split(":")[-1].split(" ")[-1] in (before, before.rsplit(".", 1)[0]):
                    break
                news.append(entry)
            else:
                news = news[:5]     # where it was is not there: the last ones
            found[name] = "".join(news)
        return found

    def find(self, packages, deadline):
        names = [p["name"] for p in packages]
        told = self.advisories(run("dnf", "-q", "updateinfo", "list", "--updates", timeout=120),
                               run("dnf", "-q", "updateinfo", "info", "--updates", timeout=120))
        logs = self.logs(run("dnf", "-q", "repoquery", "--upgrades", "--latest-limit=1", "--changelogs", *names, timeout=120),
                         {p["name"]: p["current"] for p in packages})
        for name in names:
            entries = told.get(name, [])
            log = logs.get(name, "")
            text = "\n\n".join([e[0] for e in entries if e[0]] + ([log] if log else []))
            severity = max((e[2] for e in entries if e[2] in SEVERITIES), key=SEVERITIES.index, default="")
            if text or entries:
                yield [name], cut(text), sorted({c for e in entries for c in e[1]} | set(cves(log))), severity


class Apk:
    """It publishes which version of each package fixed what, and no list of changes."""
    URL = "https://secdb.alpinelinux.org/%s/%s.json"

    @staticmethod
    def newer(version, installed):
        return run("apk", "version", "-t", version, installed).strip() == ">"

    @staticmethod
    def sources(installed):
        """name -> the package it was built from."""
        blocks = (dict(line.split(":", 1) for line in block.splitlines() if line[:2] in ("P:", "o:")) for block in installed.split("\n\n"))
        return {b["P"]: b["o"] for b in blocks if "P" in b and "o" in b}

    @classmethod
    def fixed(cls, database, origins, newer=None):
        """`origins`: origin -> (installed, candidate)."""
        newer, found = newer or cls.newer, {}
        for entry in database.get("packages", []):
            name, fixes = entry["pkg"]["name"], entry["pkg"].get("secfixes") or {}
            if name in origins:
                installed, candidate = origins[name]
                found[name] = cves(" ".join(str(x) for version, numbers in fixes.items() if version != "0" and numbers
                                            and newer(version, installed) and not newer(version, candidate) for x in numbers))
        return found

    def find(self, packages, deadline):
        with open("/etc/alpine-release") as f:
            release = f.read().strip().split(".")
        branch = "v" + ".".join(release[:2]) if "_" not in release[-1] else "edge"
        source, origins, names = {}, {}, {}
        for path in ("/lib/apk/db/installed", "/usr/lib/apk/db/installed"):
            if not source and os.path.exists(path):
                with open(path, errors="replace") as f:
                    source = self.sources(f.read())
        for package in packages:
            origin = source.get(package["name"], package["name"])
            origins[origin] = (package["current"], package["candidate"])
            names.setdefault(origin, []).append(package["name"])
        found, read = {}, 0
        for part in ("main", "community"):
            try:
                with urllib.request.urlopen(self.URL % (branch, part), timeout=20) as reply:
                    database = json.loads(reply.read(20000000).decode())
            except (OSError, ValueError):
                continue
            found.update(self.fixed(database, origins))
            read += 1
        for origin in origins if read == 2 else found:      # one that is not there never had any
            yield names[origin], "", found.get(origin, []), ""


def main():
    module = AnsibleModule(argument_spec={
        "packages": {"type": "list", "elements": "dict", "required": True},
        "known": {"type": "list", "elements": "str", "default": []},     # name=version, read before
        "seconds": {"type": "int", "default": 120},
    }, supports_check_mode=True)
    known = set(module.params["known"])
    wanted = [p for p in module.params["packages"] if p.get("current") and "%(name)s=%(candidate)s" % p not in known]
    found, problem = [], ""
    if wanted:
        manager = (Apt if shutil.which("apt-get") else Apk if shutil.which("apk") else Dnf)()
        try:
            for names, text, numbers, severity in manager.find(wanted, time.monotonic() + module.params["seconds"]):
                found.append({"packages": names, "text": text, "cves": numbers, "severity": severity})
        except Exception as error:      # only information: the search is already done
            problem = "%s: %s" % (type(error).__name__, error)
    module.exit_json(changed=False, changes=found, problem=problem)


if __name__ == "__main__":
    main()
