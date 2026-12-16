<img src="docs/icon.svg" width="72" alt="">

# Ronda

Updates Linux and Windows servers through SSH and checks that they still work. No agents:
the servers only need SSH, and Python on Linux.

For each host: check that it is healthy, search for updates, take a snapshot,
upgrade, restart the services that need it, and check again. A host that fails
does not affect the others.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/run-dark.png">
  <img src="docs/screenshots/run-light.png" alt="An update of nine hosts: one failed its last check, the rest went on, and the critical ones go at the end">
</picture>

- Debian, Ubuntu, Fedora, Rocky Linux and Alpine, as root or with sudo.
- Windows Server 2022 and 2025, through Windows Update. **New and experimental**: see [Windows](docs/windows.md).
- Which vulnerabilities the pending updates fix, and which ones are being exploited.
- Critical hosts last and one at a time. It stops after several failures in a row.
- In waves: first some hosts and, if they go well, the rest. Hosts that need others never go at the same time.
- Schedules, and notices by email, Telegram, ntfy or webhook.
- Your own playbooks: made by choosing steps, from Git or from your computer.
- Updates itself from the web, and goes back if the new version does not start.
- An interface of its own for phones and tablets. Signing in with passkeys.
- For teams: [roles, the account of the company and a record of who did what](docs/access.md).
- [API](docs/api.md) with keys, and metrics for Prometheus.
- One container and one volume. No account, no telemetry.

> **Status: beta.** Every Linux distribution above is tested with real updates in containers.
> Windows has not been tried on a real server yet. Snapshots need Proxmox VE, and going back with
> it has only been tested against a simulated server so far.

In English, Spanish and French.

## Install

Needs a Linux server with Docker and Compose. As root:

```sh
curl -fsSLO https://raw.githubusercontent.com/baardoon/ronda/main/install.sh
sh install.sh --listen 0.0.0.0
```

Without `--listen`, only that machine can open it. It installs in `/opt/ronda`, with a small
service outside the container that [updates it from the web](docs/install.md#update-it). At
the end it shows the address and the code that creates your user: enter it and add a host. The page gives
you the command that authorises its SSH key on the server.

To give it a name with HTTPS, write it in **Settings, System**: it gives you what to put in
your reverse proxy. Do not expose it to the Internet: see [SECURITY.md](SECURITY.md).

The [installation guide](docs/install.md) goes on from here: HTTPS, the first host,
updating, backups and common problems.

In the file `.env` of that folder:

| Variable | Meaning |
|---|---|
| `VERSION` | The version that runs |
| `LISTEN` | Address it listens on. Default: 127.0.0.1 |
| `TRUSTED_PROXIES` | Addresses of the reverse proxy, separated by commas. Not needed if it is accepted in Settings |
| `PORT` | Default: 8080 |

![The list of hosts, with the packages waiting in one of them](docs/screenshots/hosts-light.png)

## Going back

With the platform of your servers connected in **Integrations**, a snapshot is taken
before each update, and you can return to it from the web. It is optional: see
[Proxmox VE](docs/proxmox.md).

Without any platform, give the host a **backup command**, such as `restic backup /etc
/srv`. It runs when there is something to update and, if it fails, nothing is touched.

**Playbooks** runs your own, as they are, from a Git repository or uploaded from your computer. The tags of the
hosts are the groups, and the columns are the plays and roles. Nothing new runs until
you have seen the changes and approved that exact version. Add only repositories you
trust: a playbook can also run code inside the application. What its
`requirements.yml` asks for is downloaded once, on approving, and stays the same for
that version. It can take a snapshot first, run on a schedule, read encrypted files
with the Ansible Vault password, and stop between two tasks.

You can also **make one by choosing steps**, without writing code: packages, services, files,
users, scheduled tasks, reboots, checks and your own commands. What you get is an ordinary
playbook, which is reviewed and approved like the others and can be downloaded. Only an
administrator can make or change them. Its secrets are kept encrypted: a command reads
them as `$NAME`, and a file as `{{ NAME }}`. To use it without Ronda, give them in the environment:

```sh
SECRET_TOKEN=... ansible-playbook -i inventory.yml my-playbook.yml
```

The packages are for Debian, Ubuntu, Fedora, Red Hat and similar. On others, such as Alpine, use a
command. Windows is not included yet.

**Policies** say what is updated, whether the snapshot is required, when to reboot
and whether a failed update goes back on its own. That last one is off by default,
because going back also loses the data written since the snapshot. They can also stop
an update that would remove packages, leave some services without restarting, and clean
up afterwards.

**Snapshots** shows all of them, when each one will be deleted, and the ones that were
not taken from here. One can be taken by hand, and the important ones can be kept.

## What is urgent

**Vulnerabilities** lists the ones that an update already available fixes, with the hosts that still have
them. Each host reads them, and what changes in each package, from its own repositories: the changelogs in
Debian and Ubuntu, the advisories in Fedora and Rocky Linux, and the security database of Alpine. Not on Windows yet.

How serious they are comes from public lists: scores from NVD, the ones being exploited from CISA, and the
chances of it from FIRST (EPSS). When a system stops being supported comes from endoflife.date. They are
downloaded whole, once a day, so nobody learns which hosts or packages you have. A server without access to
the Internet works the same, without that information, and it can be turned off in the same page.

It is a help to decide what goes first, not a scanner: a vulnerability without an update does not appear.

## Reports

Each run ends with a **summary**: what changed, what failed and why, and what is left to do. **Reports** adds
them up for a period: updates and failures, the time each host takes, and how long the security updates
wait from the search that finds them until they are installed. Both can be printed or downloaded.

## On its own

**Schedules** search or update on the days and at the time you choose, for all the
hosts, the ones with a tag, or a list. Critical hosts still go last, and it stops
after several failures in a row. They can be limited to some weeks of the month and to
a time after which no more hosts start. If the application was off at that time, the run
is not started late: it waits for the next one, and tells you.

**In waves**, a schedule updates first the hosts with a tag, waits for the hours or days you say and then goes
on with the rest, only if all of them went well. If one failed and you put it right before that time, it goes on.
The second wave installs what there is at that moment, which can be newer than what the first one tried.

A policy can have **hours**: outside them no host is started, not even by a schedule. By hand, it asks first.
Playbooks of your own do not look at them.

**Notifications**, in Settings, tell you when something fails, or also when there are
updates, by email, Telegram, ntfy or a webhook. Slack and Discord get their own format;
Mattermost and similar services show the text. Others can read the JSON: `event`,
`title`, `message`, `sections` and `run`, with the result of each host. A schedule can
also send a **report** of how all the hosts are, every week for example.

Start with a schedule that only searches. Before one that updates, give the hosts
checks and a snapshot: nobody will be watching.

## Use it from the terminal

The same engine, without the web, for any Ansible inventory. Needs Python 3.13
or later and an SSH client.

```sh
python3 -m venv .venv
.venv/bin/pip install -c backend/constraints.txt -e backend
```

Hosts come from any Ansible inventory:

```yaml
all:
  vars:
    ansible_user: ops          # root, or a user with sudo
  hosts:
    web1:
      ansible_host: 192.0.2.10
      update_checks:
        - {type: service, name: nginx}
        - {type: http, url: "http://127.0.0.1/"}
    dns1:
      ansible_host: 192.0.2.11
      update_critical: true
      update_checks:
        - {type: tcp, port: 53}
```

```sh
.venv/bin/ronda run -i inventory.yml          # add -l web1 for only some hosts
.venv/bin/ronda show                          # the last run
.venv/bin/ronda retry RUN                     # go on from the step that failed
.venv/bin/ronda rollback RUN HOST             # back to the snapshot; asks first
```

Host keys must already be in `known_hosts`: unknown ones are rejected. Private
keys with a passphrase need `ssh-agent`.

Ctrl+C, or closing the terminal, finishes the hosts in progress and starts no more. An upgrade is never
cut in half.

### Host settings

Set them in the inventory, for a host or a group. Defaults are in
[`playbooks/roles/update/defaults/main.yml`](playbooks/roles/update/defaults/main.yml).

| Variable | Meaning |
|---|---|
| `update_checks` | How to know that the host works: `service`, `tcp`, `http` or `container`. **Without checks, only SSH and the package manager are verified** |
| `update_backup` | Command that backs up the host before updating. If it fails, it is not updated |
| `update_security_only` | Only packages from a security repository |
| `update_exclude` | Packages left as they are. Accepts wildcards |
| `update_reboot` | `never` (only says it), `needed` or `always` (after each update) |
| `update_platforms` | Products to recognise by one of their packages, only to say which system it is |
| `update_removals` | `allow`, or `stop`: no update if it would remove packages |
| `update_clean` | Afterwards, remove what no package needs and the downloads. Default: no |
| `update_restart` | `false`: no service is restarted, only reported |
| `update_snapshot` | `available`, `always` (no update without it) or `never` |
| `update_snapshot_ref` | How the platform calls the host. Default: its name |
| `update_auto_rollback` | Go back if the update fails. **Undoes data too.** Default: no |
| `update_critical` | Goes at the end, one at a time, in inventory order |
| `update_depends` | Names of the hosts it needs. They go first, never at the same time, and if one fails this one is not touched |
| `update_changelogs` | `false`: what changes in each package is not read. Default: yes |
| `update_often_off` | If it does not answer, it is off, not failing. Default: no |
| `update_self` | The machine running this tool, or its hypervisor: searched, never updated |
| `update_min_free_mb` | Free space required, per path |
| `update_restart_services` | Always restarted after an upgrade |
| `update_restart_exclude` | Never restarted, only reported. Replaces the list of the role |
| `update_restart_exclude_more` | The same, added to that list |

### Run settings

In a YAML file, passed with `--config`:

```yaml
inventory: inventory.yml
data_dir: data
parallel: 3                   # hosts at a time
max_consecutive_failures: 3   # 0: never stop
step_timeout: 3600            # seconds
snapshot_provider: none
snapshot_required: true       # do not update a host whose snapshot failed
```

### Without this tool

```sh
ansible-playbook -i inventory.yml playbooks/update.yml
```

## Known limits

- Snapshots only with Proxmox VE. Other platforms can be added in
  `backend/app/integrations`, with the interface of `backend/app/snapshots.py`.
- "Only security" looks at the repository of the newest version: if an ordinary
  update replaced a security one, it is left out.
- The history of runs is never deleted on its own.
- Passwords written in the inventory are hidden in the output. Values that
  Ansible resolves later (Vault, lookups) are not recognised: use `no_log`.

## Develop

`tests/lab` starts seven servers in containers, without privileged mode. One of
them fails on purpose. Needs a recent Docker (tested with 29) and cgroup v2.

```sh
.venv/bin/pip install -c backend/constraints.txt -e 'backend[dev]'
.venv/bin/pytest tests/unit          # seconds
.venv/bin/pytest tests/integration   # minutes: real updates in the lab
tests/lab/lab up                     # or use the lab by hand
```

The interface is in `frontend` (Svelte). With Node 26: `npm ci`, then `npm run
dev` with `ronda serve` running, or `npm run build` to let `ronda serve` show it.

## License

[MIT](LICENSE)
