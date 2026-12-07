Automating the services/configurations I do on my homelab.

Current use-cases:
1. Provision bcachefs storage pools.
2. Provision nfs servers.
3. Provision samba servers.
4. Configure the network (dhcpcd as the only manager, so `network-online.target` is accurate).

How to use:
The inventory and the host variables are not in this repository (they hold the storage UUID and the network). They live
in the private `my-home-lab-site-config`, next to this checkout; `ansible/host_vars/un100d03.example.yaml` shows every
variable. Run from `ansible/`:
```
ansible-playbook -i ../../my-home-lab-site-config/inventory.yaml --private-key <YOUR_KEY> storage_server.yaml
```
`site.yaml` runs this together with the local-ai plays; `-l homelab` or `--tags storage_server` picks this half.

Notes:
- My server uses Gentoo Linux Distribution.
- This repo assumes that the user already provisioned the target machines to have proper permissions. Permisisons like ssh auth, root access, and etc.

Known issues / troubleshooting:
- [bcachefs module fails to build after a kernel update, box boots to emergency mode](bcachefs-kernel-6.18.64-build-failure.md)
- [Boot delay: `systemd-networkd-wait-online` times out, NFS/Samba start 2 minutes late](network-online-delay.md)
