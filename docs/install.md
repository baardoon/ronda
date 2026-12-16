# Installation guide

## What you need

- **Where it runs:** any machine with Docker and Compose. About 500 MB of disk and
  512 MB of memory for a few hosts.
- **The hosts to update:** SSH and Python 3, and root or a user with sudo. Debian,
  Ubuntu, Fedora, Rocky Linux and Alpine are tested. For Windows, see [its guide](windows.md).

Do not add the machine that runs it as an ordinary host: restarting Docker in the middle
of an update would cut that same update. If you add it, mark it as such and it will
only be searched.

## 1. Install it

As root, on the server:

```sh
curl -fsSLO https://raw.githubusercontent.com/baardoon/ronda/main/install.sh
less install.sh
sh install.sh --listen 0.0.0.0
```

| Option | Meaning |
|---|---|
| `--listen ADDRESS` | Who can open it. `0.0.0.0` is the whole network. Default: only this machine |
| `--port PORT` | Default: 8080 |
| `--dir FOLDER` | Default: `/opt/ronda` |
| `--no-updater` | Without the service that updates it from the web |

At the end it shows the address and the code that creates your user. Running it again repairs
the installation and keeps the settings and the data.

By hand, without the script: copy `compose.yaml` to a folder, write `VERSION=` and `LISTEN=` in a
file called `.env` next to it, and run `docker compose up -d`.

## 2. Give it a name with HTTPS

1. Make the name point to your reverse proxy.
2. In **Settings, System**, write it and choose your proxy: Nginx Proxy Manager, Traefik, Caddy or
   nginx. It shows what to put there.
3. Come in by the new name and press **Trust this proxy**. That is all: no files to edit.

Another proxy works too if it keeps the `Host` header and sends `X-Forwarded-For` and
`X-Forwarded-Proto`. Do not expose it to the Internet: use a VPN.

Then turn on the **second factor** in **Settings, Account and security**, and keep the recovery codes away from
the phone.

With the name and HTTPS you can also add **passkeys** there: you sign in with the fingerprint, face or
PIN of your device, without the password or the code. Browsers do not allow them with an IP
address. A passkey belongs to that name: if you change it, add a new one.

On a phone or tablet, the menu of the browser can add it to the home screen.

## 3. Add the first host

1. **Add host**: name, address and user. Without a key yet, it creates one.
2. Run on the host the command that the page shows. It authorises the key.
3. Compare the fingerprint with the one of the host, and confirm it:
   `ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub`
4. Add **checks**: the service, port or address that tells you that it works. They are
   what decides whether an update went well.
5. **Search for updates** changes nothing. Look at the list, and then **Update**.

Start with a host that does not matter. If something fails, the step shows why, and
**Retry** goes on from there.

To add several at once, **Import** reads an Ansible inventory, or asks Proxmox VE what it has. The key has to be
authorised on all of them, and their fingerprints are confirmed together.

## 4. A way back

An update cannot be undone without one of these:

- A platform with snapshots, in **Integrations**: see [Proxmox VE](proxmox.md).
- A **backup command** in the host, such as `restic backup /etc /srv`. Restoring it is
  up to you.

## Update it

**Settings, System** says when there is a new version. With the updater, press **Update**, or turn on
**Update on its own** and choose the time. Either way:

1. It waits until no host is in progress, and downloads the new version.
2. It copies the data to the `backups` folder of the installation. The last three stay.
3. It starts the new version. If it does not start, the previous one comes back with its data.

The updater is a service outside the container, `ronda-updater`. The application never has
access to Docker: it can only ask for a version number, and the updater only accepts a later one
from the image in `compose.yaml`. It changes nothing else in the server. Its log:
`journalctl -u ronda-updater`.

Without the updater, change `VERSION` in `.env` and run `docker compose up -d`. Make a backup
first: an older version cannot read a newer database.

## Back it up and restore it

From the web: **Settings, System** downloads one encrypted file with the hosts, SSH keys,
policies, schedules, settings and users. To restore it, install the application again and, on the first screen,
choose **I have a copy**. Stop the previous installation first: both would run the same schedules.
The output of past runs is not included.

With the files, to keep everything:

In the folder of the installation. Stop it, so that the copy is whole:

```sh
docker compose stop
docker compose cp -a ronda:/data ./backup
docker compose start
```

The copy, like the ones in `backups`, includes the master key, which opens the saved SSH keys: keep it as you would
keep those. To restore it, in a new installation without data:

```sh
docker compose create
docker compose cp -a ./backup/. ronda:/data
docker compose up -d
```

## When something goes wrong

| What happens | What to do |
|---|---|
| Forgotten password | `docker compose exec ronda ronda reset-password USER` |
| Lost phone and recovery codes | `docker compose exec ronda ronda reset-second-factor USER` |
| "Python is missing" | Install `python3` on the host |
| The host key changed | If you reinstalled the host, confirm the new one in **Edit**. If not, find out why first |
| It asks for a sudo password | Save it in the host, or allow sudo without a password for that user |
| It does not start | `docker compose logs` |
