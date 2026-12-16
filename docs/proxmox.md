# Snapshots with Proxmox VE

Optional. It takes a snapshot of a container or virtual machine before updating
it, and lets you go back to it.

## 1. Create a token that can do only this

On a Proxmox VE node, as root. Replace `101` with the guest, and repeat the two
`acl` lines for each one:

```sh
pveum role add Snapshots --privs "VM.Audit VM.Snapshot VM.Snapshot.Rollback VM.PowerMgmt"
pveum user add updates@pve
pveum user token add updates@pve snapshots --privsep 1
pveum acl modify /vms/101 --users updates@pve --roles Snapshots
pveum acl modify /vms/101 --tokens 'updates@pve!snapshots' --roles Snapshots
```

The third command shows the secret, only once. The token cannot see or touch any
guest that is not in those lines.

Only to **import hosts** with their addresses, it needs two more permissions: `VM.GuestAgent.Audit` (`VM.Monitor`
before Proxmox VE 9), in the same role, to ask the agent of the virtual machines, and `Sys.Audit` on `/` to list
the nodes. Without them those addresses are typed by hand.

## 2. Connect it

In **Integrations**, add one with:

- **URL:** `https://pve.example.com:8006`
- **Token ID:** `updates@pve!snapshots`
- **Secret:** the one shown before

If the certificate is self-signed, which is the default, read its fingerprint and
compare it with the one shown on the node by:

```sh
openssl x509 -noout -fingerprint -sha256 -in /etc/pve/local/pve-ssl.pem
```

If you uploaded your own certificate, the file is `pveproxy-ssl.pem`.

## 3. Choose the machine of each host

Edit the host, choose the integration and the machine, and use **Save and
test**. **It must be the same server**: going back acts on the machine chosen here.

## What to know

- **Going back undoes data too.** Everything written since the snapshot is lost.
- The guest stops while it goes back. If it was running, it is started again.
- The memory of virtual machines is not saved: they start as after a power cut.
- The storage must support snapshots (ZFS, LVM-thin, Ceph, qcow2...). With folders or
  disks of the host attached, Proxmox VE does not allow them.
- With ZFS you can only go back to the most recent snapshot.
- Snapshots are deleted after 7 days; change it in Settings. Only the ones taken
  from here are deleted.
- A snapshot is not a backup: it is in the same storage as the guest.

## From the terminal

```yaml
snapshot_provider: proxmox
snapshot_options:
  url: https://pve.example.com:8006
  token_id: updates@pve!snapshots
  secret_file: pve-secret.txt
  fingerprint: "AA:BB:..."      # only if it is self-signed
```

In the inventory, `update_snapshot_ref: 101` says which guest is each host.
