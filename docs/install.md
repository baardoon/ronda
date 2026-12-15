# Installation guide

## What you need

- **Where it runs:** any machine with Docker and Compose. About 500 MB of disk and
  512 MB of memory for a few hosts.
- **The hosts to update:** SSH and Python 3, and root or a user with sudo. Debian,
  Ubuntu, Fedora, Rocky Linux and Alpine are tested.

Do not add the machine that runs it as an ordinary host: restarting Docker in the middle
of an update would cut that same update. If you add it, mark it as such and it will
only be searched.

## 1. Start it

From a copy of this repository:

```sh
docker compose up -d --build
docker compose logs | grep -i code
```

The second command shows the code that creates your user. Open
<http://127.0.0.1:8080> and enter it.

## 2. Open it from other machines

By default only the machine where it runs can open it. From your computer, for a try:

```sh
ssh -L 8080:127.0.0.1:8080 SERVER
```

To keep it, put a reverse proxy with HTTPS in front. With Caddy on the same machine:

```
ronda.example.com {
    reverse_proxy 127.0.0.1:8080
}
```

The application has to know which proxy to believe. One on the same machine arrives
from the gateway of the Docker network:

```sh
docker network inspect ronda_default -f '{{(index .IPAM.Config 0).Gateway}}'
```

Write that address in a file called `compose.override.yaml`, and run `docker compose up
-d` again:

```yaml
services:
  ronda:
    environment:
      TRUSTED_PROXIES: 192.0.2.1
```

With other proxies, do not buffer the answers (`proxy_buffering off` in nginx), or the
progress will arrive late. Do not expose it to the Internet: use a VPN.

Then turn on the **second factor** in **Settings**, and keep the recovery codes away from
the phone.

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

## 4. A way back

An update cannot be undone without one of these:

- A platform with snapshots, in **Integrations**: see [Proxmox VE](proxmox.md).
- A **backup command** in the host, such as `restic backup /etc /srv`. Restoring it is
  up to you.

## Update it

```sh
git pull
docker compose up -d --build
```

It waits for the hosts in progress, so it can take a while. The database is converted on
starting, and a copy of the previous one stays beside it. Make a backup first: an older
version cannot read a newer database.

## Back it up and restore it

Stop it, so that the copy is whole:

```sh
docker compose stop
docker compose cp -a ronda:/data ./backup
docker compose start
```

The copy includes the master key, which opens the saved SSH keys: keep it as you would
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
