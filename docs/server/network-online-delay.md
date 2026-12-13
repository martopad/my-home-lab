# Boot delay: `systemd-networkd-wait-online` times out, NFS/Samba start 2 minutes late

Host: `un100d03` (see `host_vars/un100d03.yaml` in my-home-lab-site-config)
Found: 2026-12-06 (while recovering the box after a failed kernel update)
Status: **fixed on the box and in this repo** (role `configure_network`, see "In Ansible").
**Superseded 2026-12-13:** the box moved from dhcpcd to NetworkManager, the manager the other lab hosts and
gentoo-bootstrap use. `NetworkManager-wait-online` now holds `network-online.target` until NM's connections are up;
the role `networkmanager_only` enables it and keeps systemd-networkd (and dhcpcd) disabled, and `wired_lan` owns the
Ethernet profile. The dhcpcd drop-in below and the `configure_network` role are gone. The analysis stays as the
record of why systemd-networkd must stay off.
All box timestamps below are UTC (the box logs in UTC).

## Symptom

- Every boot, `systemd-networkd-wait-online.service` failed after exactly 120 s:
  `systemd-networkd-wait-online: Timeout occurred while waiting for network connectivity.`
- `systemctl is-system-running` reported `degraded`; the failed unit was the only one.
- NFS and Samba came up 2 minutes after boot. `nfs-server.service` became active in the
  same second the wait timed out (17:36:21 on 2026-12-06).
- The network itself was fine the whole time: link up, address 192.0.2.156, SSH worked.

## Root cause

Two network managers were enabled, and the wrong one was being waited on.

| Unit | Enabled on | Does what |
|---|---|---|
| `systemd-networkd` (+ its sockets, `systemd-networkd-wait-online`) | 2026-02-23 19:27 | Enabled, but `/etc/systemd/network/` has no `.network` files, so it manages **no** links (`networkctl list` shows every link `unmanaged`). Probably left over from the initial install. |
| `dhcpcd` | 2026-02-24 13:46 | Actually configures `enp1s0` (DHCP). |

Enabling `systemd-networkd` automatically enables `systemd-networkd-wait-online` (`Also=` in
its unit). That unit waits for networkd-managed links to come online. There are none, so it
can never succeed and always runs into its 120 s timeout.

It matters because `network-online.target` is wanted by `nfs-server`, `nfs-mountd`,
`nfs-idmapd`, `rpc-statd`, `smb` and `nmb`. They all start only after the wait finishes.

### Why just disabling the failing unit is not enough

`dhcpcd.service` ships with `Before=network-online.target`, which looks like it should hold
the target back until there is an address. It does not, in practice. From `man dhcpcd`: if
no interface has carrier when it starts, dhcpcd forks into the background right away. On
this box the link comes up a few seconds after dhcpcd starts, so dhcpcd logged
`no interfaces have a carrier`, reported "started" within a second, and nothing waited for
the address. Disabling only the wait-online unit would let NFS/Samba start before the link
and the address exist.

## Fix applied (on the box, 2026-12-06)

1. Make dhcpcd wait for an IPv4 address before it reports "started"
   (`--waitip=4`; the default 30 s timeout still applies, so a missing cable cannot block boot):

   ```
   # /etc/systemd/system/dhcpcd.service.d/wait-for-address.conf
   [Service]
   ExecStart=
   ExecStart=/sbin/dhcpcd -q --waitip=4
   ```

2. Disable the unused networkd units (this also removes the units it pulls in via `Also=`:
   its sockets and `systemd-network-generator`):

   ```
   systemctl daemon-reload
   systemctl disable systemd-networkd.service systemd-networkd-wait-online.service
   ```

Neither step touches the running network; both take effect on the next boot.
`systemd-resolved` is unaffected (it still gets `192.0.2.1` for `enp1s0` from dhcpcd).

The state before the change is saved on the box in
`/root/backup-2026-12-06/networkd-state-before.txt`.

## Result (after rebooting)

| | Before | After |
|---|---|---|
| `network-online.target` reached | 130 s after kernel start (17:34:11 to 17:36:21) | 20 s after kernel start (17:55:11 to 17:55:31) |
| `nfs-server` active | 17:36:21 (+130 s) | 17:55:31 (+20 s) |
| `smb` active | not measured (it also waits for `network-online.target`) | 17:55:32 (+21 s) |
| `systemctl is-system-running` | `degraded` | `running` |
| Failed units | `systemd-networkd-wait-online` | none |
| `systemd-networkd` at boot | active, managing nothing | inactive |
| IP / default route / DNS | 192.0.2.156 via 192.0.2.1 | unchanged |
| pool1, NFS exports | mounted, 2 exports | unchanged |

With the fix, `dhcpcd.service` takes about 9.6 s at boot, which is the time it waits for
carrier plus the lease (`systemd-analyze critical-chain nfs-server.service`).

How to re-check:

```
systemctl is-system-running
systemctl --failed
systemd-analyze critical-chain nfs-server.service
```

## Rollback

```
rm /etc/systemd/system/dhcpcd.service.d/wait-for-address.conf
rmdir /etc/systemd/system/dhcpcd.service.d
systemctl daemon-reload
systemctl enable systemd-networkd.service systemd-networkd-wait-online.service
```

## Alternatives considered

- **Keep networkd, but tell wait-online which interface to watch**
  (`ExecStart=/usr/lib/systemd/systemd-networkd-wait-online -i enp1s0:routable --timeout=60`
  in a drop-in for `systemd-networkd-wait-online.service`). Trial-run by hand on the box:
  the command exits 0 immediately, where the default and `--any` time out. It works, but it
  keeps an unused service watching an interface it does not manage. Not applied.
- **Only disable `systemd-networkd-wait-online`.** Rejected, see above: NFS/Samba would
  start before the address exists.
- **Let networkd be the only manager and drop dhcpcd** (the usual systemd setup). Rejected
  for now: a different DHCP client can get a different lease, which would change
  192.0.2.156 and break SSH and the NFS clients. dhcpcd identifies itself with a DUID and
  IAID derived from the NIC's MAC address (not recorded here; the box logs both at every
  boot: `journalctl -u dhcpcd | grep -E 'DUID|IAID'`). If this is ever done, configure
  networkd with the same DUID/IAID (or add a router reservation) first, and keep the console
  handy.

## In Ansible

Role `ansible/roles/configure_network`, applied to hosts with `network_via_dhcpcd: True` in their
host_vars (`un100d03` has it). It installs the drop-in from
`ansible/roles/configure_network/files/dhcpcd-wait-for-address.conf` (an exact copy of the file
that was tested on the box), runs `daemon-reload` when it changes, and disables
`systemd-networkd.service` and `systemd-networkd-wait-online.service`.

Checked with `ansible-playbook --check --diff` against `un100d03`: all tasks report `ok`,
nothing would change, because the fix had already been applied by hand. The role has not been
run for real on a fresh host.

The drop-in only takes effect on the next boot unless dhcpcd is restarted, so do not restart
it remotely without console access.
