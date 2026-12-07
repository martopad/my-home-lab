Automating the services/configurations I do on my homelab.

Current use-cases:
1. Provision bcachefs storage pools.
2. Provision nfs servers.
3. Provision samba servers.
4. Configure the network (dhcpcd as the only manager, so `network-online.target` is accurate).

How to use:
```
ansible-playbook --inventory inventories/homelab.yaml  --private-key <YOUR_KEY> main.yaml
```

Notes:
- My server uses Gentoo Linux Distribution.
- This repo assumes that the user already provisioned the target machines to have proper permissions. Permisisons like ssh auth, root access, and etc.

Known issues / troubleshooting:
- [bcachefs module fails to build after a kernel update, box boots to emergency mode](docs/bcachefs-kernel-6.18.64-build-failure.md)
- [Boot delay: `systemd-networkd-wait-online` times out, NFS/Samba start 2 minutes late](docs/network-online-delay.md)
