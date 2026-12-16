# Security

This application can act as administrator on every host it knows. Whoever
controls it controls them all. Keep it in a private network or behind a VPN.

## What it does

- No default password. The first user needs a code that is only in the log.
- Passwords are hashed with Argon2, attempts are limited, and sessions expire
  after a day without use.
- An optional second factor (TOTP), with recovery codes that work once. A code cannot be
  used twice. If both are lost: `docker compose exec ronda ronda reset-second-factor USER`.
- People only see and touch the hosts that their role and tags allow: the server checks it in each request.
- Invitations work once, for three days, and only their hash is kept. The same for API keys, which never
  reach the settings.
- With the account of the company, the signature of the answer is checked, and it never opens the account of a user with a password.
- What each person does is written down, with their address, and can be sent to another server.
- Requests have a maximum size, and checking passwords is limited, also for strangers.
- SSH private keys and sudo passwords are encrypted in the database and never
  sent to the browser. While a run needs them they are written to `/tmp`, which
  is in memory with the Compose file of this project.
- The key of each SSH server is confirmed by a person when it is added. If it
  changes, the connection is refused.
- Tokens of integrations are encrypted too, and only sent to a server whose
  certificate is valid or has the fingerprint a person confirmed.
- Tokens, passwords and webhook addresses of notifications are encrypted, never shown
  again and left out of errors. A mail password is never sent without encryption. Messages include names of hosts and errors.
- Going back to a snapshot asks for the name of the host. A snapshot is not used if
  the host now points to another machine.
- A saved sudo password or token is not sent to another address without
  typing it again.
- What people type is never evaluated as an Ansible template, and the only commands are
  the backup command of each host and the playbooks a person approved. Those made by choosing
  steps are approved too, and only an administrator can make or change them.
- Saved passwords, and the secrets of those playbooks, are hidden in the output of Ansible.
- The container has no root user, no capabilities, a read-only file system and
  no access to the Docker socket. There is no telemetry: once a day it asks GitHub for the
  last version, which can be turned off.
- The updater runs as root outside the container. It only takes a version number from the
  application, later than the current one, and only of the image in `compose.yaml`.

## What it does not do

- The master key is in the data volume by default. Encryption protects a copy of
  the database, not a copy of the whole volume: use `KEY_FILE`, the path of
  a file mounted from another place, to keep the key apart. Nothing protects the keys from someone who controls the container.
- An administrator can do anything on every host, also with commands of their own. Give that role to few people.
- A playbook of yours runs inside the application, so it can read the master key and the
  saved keys. That is why a version only runs after a person has seen and approved it.
  What it downloads from Ansible Galaxy is kept with that version, but not shown.
- Whoever publishes the image decides what an update contains. Updating on its own is off by
  default.
- It speaks HTTP. Use a reverse proxy with HTTPS to open it from other machines.

## Reporting a problem

Please report it privately, through "Report a vulnerability" in the Security tab
of the repository, not in a public issue.
