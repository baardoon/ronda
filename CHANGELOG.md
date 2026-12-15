# Changes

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
