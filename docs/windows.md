# Windows Server

**Experimental.** Tried from start to end on Windows Server 2025: search, update, reboot and check. Not yet with
WSUS, nor going back to a snapshot. Start with a server that does not matter and that has a snapshot.

## What it needs

- Windows Server 2022 or 2025, with 8 GB free on the system disk.
- OpenSSH from Microsoft, with PowerShell as its shell. Nothing else is installed.
- A user of the group of administrators.

## Add it

1. **Add host**, and choose **Windows Server** as the system. In a Windows in another language, the
   user may have another name, such as `Administrador`.
2. Run the command that the page shows, on the server, in PowerShell **as administrator**. It
   turns on OpenSSH, opens its port in the firewall and authorises the key.
3. Compare the fingerprint and save.

That key opens the server for every administrator in it, because that is how OpenSSH works in
Windows: the file is `C:\ProgramData\ssh\administrators_authorized_keys`.

## What it does

| Step | On Windows |
|---|---|
| Check before | The version, the permissions, the free space and your checks |
| Search | Windows Update, or the WSUS server if it has one |
| Back up | Your command, in PowerShell |
| Update | Security, critical, cumulative and definition updates. Never the optional ones or another version of Windows |
| Restart | Only if the policy allows it. If not, it says that a reboot is pending |
| Check after | Your checks: services, TCP ports and URLs |

Exclusions take the number, `KB890830`, or part of the title with wildcards, `*removal tool*`.

An update can take hours: each step of a Windows host has at least four.

From the terminal, install first what `playbooks/requirements.yml` asks for:
`ansible-galaxy collection install -r playbooks/requirements.yml`.

## Not yet

Windows 10 and 11, drivers, containers as a check, and applications that do not come from Windows Update.
