# Changes

## 0.9.4

- The summary of an update tells, host by host, what was updated, whether there was a snapshot, which services were
  restarted, whether it needs a reboot and how long it took; its packages open from there, and print with it.
- The summary of a playbook tells what each host changed: its tasks, and the lines of the files. A file with a secret
  says that it changed, without its lines.
- Windows Server 2025 has been updated and rebooted from start to end on a real server.
- Windows: the command that prepares a server also opens the port of SSH when its firewall rule does not exist.

## 0.9.3

- In playbooks made by choosing steps, the **reboot** step failed in containers: it did not notice that the host was back.
- Hosts without D-Bus, such as a minimal Debian 12, can be rebooted too.
- After an update, a reboot is also offered when only some **services** are left to restart.
- An installation that is not the real one can say so: give it a name in Settings, such as "Pre-production", and it is shown
  in a band at the top, under the logo and in the title of the page.
- **All**, when choosing the hosts of a playbook.

## 0.9.2

- **Make playbooks by choosing steps**, without writing code: packages, services, files, users, scheduled tasks, reboots,
  checks and your own commands. Each step can have conditions, such as only on Debian or only if the previous one changed
  something. There are examples to start from.
- The result is an ordinary playbook: you can read it, download it and use it without Ronda. Like the others, it is
  reviewed and approved before it runs, can be simulated, can take a snapshot first and can be scheduled.
- **Secrets** for those playbooks, kept encrypted. They are not in the playbook and are hidden in the output.
- When an update needs a **reboot**, it can be done from the run itself: at the top, in the summary and in the detail
  of each host.

## 0.9.1

- Going back to a snapshot turns the machine on, also if it was already off. Before, it stayed off and the
  check waited five minutes for nothing.
- A Proxmox server that takes long to answer no longer makes a snapshot or a way back fail: what it was doing goes
  on there, so it is asked again for up to five minutes.

## 0.9.0

For teams. Nothing of this has to be set up to go on as before: who already was a user is an administrator.

- **People with roles**: viewer, operator and administrator, and only the hosts with some tags if you want.
  Each one is invited with a link and chooses the password.
- **Account of the company**: sign in with Entra ID, Google, Okta, Keycloak or any other with OpenID
  Connect. What each one can do comes from their groups. See [People and access](docs/access.md).
- **Second factor for everyone**, if you want to require it.
- **Activity** with filters, with the address it was done from, and downloaded as CSV. It can be sent to a log
  server with syslog.
- **API keys** for other programs, with a panel summary and metrics for Prometheus. See [API](docs/api.md).
- **Notifications** written again: the name of the host when there is only one, how many updates and how
  many are about security, which packages, and a button in Telegram instead of a bare link.

## 0.8.0

Know what is urgent:

- **Vulnerabilities**, a new page: those that the pending updates fix, which ones are being exploited, how
  serious they are and on which hosts. A notification tells about each serious one, once. Each host reads
  them from its own repositories; how serious they are comes from public lists that are downloaded whole,
  so nothing about the hosts is sent. It can be turned off in that page.
- **What changes in each package**, before updating it: open it in the page of the host.
- Hosts can be ordered by **risk**.
- **Condition** of each host: its disks, services that do not work, and until when its system is supported.

Update with less risk:

- **In waves**: a schedule can update first the hosts with a tag, wait for hours or days, and go on with the
  rest only if they went well.
- **Hosts that need others**, such as a DNS or a database: they are never updated at the same time, and if
  the one they need fails, they are not touched.
- **Hours** in each policy: outside them, its hosts are neither updated nor rebooted without asking.

Less work by hand:

- **Reboot** one or several hosts, checking them before and after. It can be scheduled too.
- **Import hosts** from an Ansible inventory or from a platform, confirming their fingerprints at once.

Besides, a package that fixes a known vulnerability counts as a security update, also in Alpine. The
interface is built with Node 26.

## 0.7.5

- **Settings** in tabs: general, notifications, account and security, system and activity.
- **Hosts** can be found by name, address, system or tag, filtered by state, system, tag and last update, and
  ordered by any column.
- "It must be rebooted" goes away once the host is rebooted: it is looked at in every search, and not only
  after updating packages. In a container, a kernel installed inside no longer asks for it.
- Asking twice for a new version of the application no longer leaves a failure that did not happen:
  "The updater did not accept that version", with the new version already running.

## 0.7.4

- **Summary** when a run ends: how it went, why something failed, what is left to do, and what changed,
  by package or by host. It can be printed, or downloaded as a file that opens on its own.
- **Reports**, a new page: how the hosts are now, what was done in a period (updates, failures, time of
  each host, most updated packages), for all the hosts, a tag or one of them.
- **Exposure time**: how long the security updates wait since they are found until they are installed.
  It is counted from this version.

## 0.7.3

- **Snapshots**, a page of its own: all of them, when each one will be deleted, notes, deleting several
  at once, taking one by hand, and keeping the ones that matter. It also shows the ones that were not
  taken from here, which are never touched.
- Policies say how many days and how many snapshots are kept for each host.
- **Hosts that are often off**: not answering is no longer a failure. The search or the update is left
  for when they are on again.
- **History** of each host: what was updated, and when.
- **Copy of the application**: one encrypted file, in Settings, to restore it in a new installation.
- The menu no longer lists the recent runs: only the one in progress, and those that failed until
  they are opened.
- In a small window, the menu shows all the pages, and the mark of the current one is in its place.

## 0.7.2

- Starting a run shows what is happening in general, beside the hosts. One is only opened when you
  choose it, and Esc goes back.
- **Notifications rewritten**: a title that says it all, one line, and short lists with only what
  matters. Each service gets its own format: Telegram, email, ntfy, Slack and Discord. With a domain
  in Settings, they link to the run. Telegram only makes a sound when there is a problem.
  Other webhooks get the same fields as before and some more, but `message` is written differently.
- **Report**: a schedule can send how all the hosts are and what has changed.
- Policies: reboot always, stop if the update would remove packages, services that are never
  restarted, cleaning afterwards, free space required, and how long the checks may take.
- Schedules: weeks of the month, a time after which no more hosts start, hosts left out by tag, their
  own limits, and **Run now**.
- Tags for several hosts at once.
- The system of each host, with its icon. Distributions, Windows Server and Proxmox
  products are recognised after searching or testing the connection; for the rest (ESXi, TrueNAS...) it
  can be chosen by hand. The icon does not make a system supported.
- The version and the licence, below signing out. Larger icon and name.

## 0.7.1

- Fixes updates of Linux hosts, which in some installations of 0.7.0 failed in the first check with
  "Python is missing on the host [...] /usr/bin/pwsh". Those hosts were not touched.

## 0.7.0

- An interface of its own for phones and tablets: the menu by the thumb, the steps of each host in a
  strip, and the details on the whole screen. It can be added to the home screen.
- **Passkeys**: sign in with the fingerprint, face or PIN of your device. Needs HTTPS and a name.
- The machine that runs this application, and its hypervisor, can now be searched for updates.
  They are still never updated from here.
- Looking for a new version shows that it is looking, and the answer in green or red.
- Larger icon and name.
- **Experimental: Windows Server 2022 and 2025**, with Windows Update through SSH. It has not been
  tried on a real server yet: start with one that does not matter. See `docs/windows.md`.

## 0.6.1

- The application says when there is a new version and can update itself: from the web, or
  on its own at the time you choose. It copies the data first and, if the new version does
  not start, the previous one comes back. Needs the updater, which `install.sh` sets up.
- `install.sh` installs it with one command, from the published image.
- Playbooks can be uploaded from a computer: files, or a folder with its roles.
- **Domain**, in Settings, gives the configuration for Nginx Proxy Manager, Traefik, Caddy
  or nginx, and recognises the proxy without editing files.
- Stopping the container during its first second no longer waits for an hour.

## 0.6.0

- Second factor, limits against strangers, icon and installation guide.

## 0.5.0

- Playbooks of your own from a Git repository. Alpine.
