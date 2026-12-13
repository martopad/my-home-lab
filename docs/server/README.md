Automating the services/configurations I do on my homelab.

Current use-cases:
1. Provision bcachefs storage pools.
2. Provision nfs servers.
3. Provision samba servers.
4. Configure the network: NetworkManager as the only manager, so `network-online.target` is accurate (roles
   `networkmanager_only` and `wired_lan`).

How to use:
The inventory and the host variables are not in this repository (they hold the storage UUID and the network). They live
in the private `my-home-lab-site-config`, next to this checkout; `ansible/host_vars/un100d03.example.yaml` shows every
variable. Run from `ansible/`:
```
ansible-playbook -i ../../my-home-lab-site-config/inventory.yaml --private-key <YOUR_KEY> storage_server.yaml
```
`site.yaml` runs this together with the local-ai plays; `-l homelab` or `--tags storage_server` picks this half.

Samba logins:
- `samba_users` (host_vars) lists the accounts. Each is a Unix account with a fixed uid/gid (no login shell, no home), so a
  Samba login acts as that uid on disk; use the uid your NFS clients write as and both protocols own the same files.
- No password is kept in either repository. Set it once on the server: `smbpasswd -a NAME`
  (or give the account a vaulted `password` in `samba_users`; the role then creates it).
- Guests browse and read; only the users in an export's `write_list` can write (`writable: "no"`).
  A wrong password falls back to a read-only guest session (`map to guest = bad user`).
- Backup: with `samba_passdb_backup_dir` set, the role writes a `tdbdump` of `/var/lib/samba/private/passdb.tdb` to
  `<dir>/passdb.tdb.dump`. It holds the password hashes, so the directory is root-only (0700) although it sits in the
  guest-readable share, and the file is 0600. Restore on a rebuilt server, with `smb` stopped:
  ```
  systemctl stop smb
  tdbrestore /var/lib/samba/private/passdb.tdb < <dir>/passdb.tdb.dump   # a new, empty file
  systemctl start smb
  ```
  It lives on the same pool as the data, so it covers a lost root drive, not a lost pool.
- Check for drift: `scripts/drift-check.sh` (storage pass, needs `ROOT_KEY`).

Notes:
- My server uses Gentoo Linux Distribution.
- This repo assumes that the user already provisioned the target machines to have proper permissions. Permisisons like ssh auth, root access, and etc.

Known issues / troubleshooting:
- [bcachefs module fails to build after a kernel update, box boots to emergency mode](bcachefs-kernel-6.18.64-build-failure.md)
- [Boot delay: `systemd-networkd-wait-online` times out, NFS/Samba start 2 minutes late](network-online-delay.md)
