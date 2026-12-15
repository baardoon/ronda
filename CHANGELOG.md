# Changes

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
