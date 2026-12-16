"""The project must work for anyone: no platform in the core, nobody's data anywhere."""
import ipaddress
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PLATFORM = re.compile(r"proxmox|\bpct\b|\bqm\b|\bpve", re.I)
EXAMPLES = [ipaddress.ip_network(n) for n in
            ("192.0.2.0/24", "198.51.100.0/24", "203.0.113.0/24", "127.0.0.0/8", "0.0.0.0/32")]
IPV4 = re.compile(r"(?<![\d.])\d{1,3}(?:\.\d{1,3}){3}(?![\d.])")
DOMAIN = re.compile(r"(?:https?://|[\w.+-]@)([A-Za-z0-9.-]+\.[A-Za-z]{2,})"
                    r"|(?<![\w.])((?:[\w-]+\.)+(?:lan|local|home|internal|intranet))\b")
PUBLIC = {"github.com", "docs.ansible.com", "fonts.googleapis.com", "ansible.builtin.local", "svelte.dev", "www.w3.org",
          "api.telegram.org", "hooks.slack.com", "discord.com", "discordapp.com", "ntfy.sh", "docs.docker.com", "api.github.com", "nvd.nist.gov", "www.cisa.gov", "epss.empiricalsecurity.com",
          "endoflife.date", "secdb.alpinelinux.org", "raw.githubusercontent.com",
          "login.microsoftonline.com", "accounts.google.com", "company.okta.com"}


def files(*folders):
    names = subprocess.run(["git", "ls-files", "-co", "--exclude-standard", "-z", *folders],
                           cwd=ROOT, capture_output=True, text=True, check=True).stdout.split("\0")
    for name in filter(None, names):
        path = ROOT / name
        if path.is_file() and path != Path(__file__) and path.name != "package-lock.json" and path.suffix != ".png":
            yield name, path.read_text(errors="ignore")


def foreign(text):
    for address in IPV4.findall(text):
        try:
            if not any(ipaddress.ip_address(address) in n for n in EXAMPLES):
                yield address
        except ValueError:
            pass
    for match in DOMAIN.finditer(text):
        domain = (match[1] or match[2]).lower()
        if domain not in PUBLIC and not domain.endswith(".service") and not re.search(r"(^|\.)example(\.(com|org|net))?$", domain):
            yield domain


def test_the_core_knows_no_platform():
    core = [x for x in files("backend", "playbooks", "frontend") if not x[0].startswith("backend/app/integrations/")]
    assert core
    assert [n for n, text in core if PLATFORM.search(n + text)] == []


def test_only_example_addresses():
    found = {n: list(foreign(text)) for n, text in files()}
    assert {n: x for n, x in found.items() if x} == {}


def test_the_detector_detects():
    assert list(foreign("10.1.2.3 http://nas.lan/ me@corp.es https://corp.es")) == \
        ["10.1.2.3", "nas.lan", "corp.es", "corp.es"]
    assert list(foreign("192.0.2.7 https://app.example.com lab@example.com 1.2.3.4.5")) == []
