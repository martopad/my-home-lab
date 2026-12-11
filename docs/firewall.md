# Host firewall

nftables on every host, default-drop inbound, one rule fragment per service. Role: `ansible/roles/firewall`,
playbook: `ansible/firewall.yaml`, checks: `scripts/check-firewall.sh`.

Addresses below are documentation addresses (`192.0.2.0/24`); the real ones live in the private site-config.

## How it is put together

On each host, under `/etc/nftables/rules/`:

| File | Written by | What it holds |
|---|---|---|
| `main.nft` | the firewall role | the skeleton: default-drop `input`, typed ICMP/ICMPv6, DHCP replies, `jump services`, then log and drop the rest; `forward` drops, `output` accepts |
| `conf.d/<prio>-<name>.nft` | the firewall role, or any role that runs as root | one `add rule inet filter services ...` per service |
| `last-good/`, `.applied` | the role, after a good load | the last rule set that loaded and passed the new-connection check, and its hash |

The stock `nftables.service` (Gentoo, systemd) loads `main.nft`, which includes `conf.d/*.nft`. It runs before
`network-pre.target`, so there is no unprotected window at boot. The table is `inet`, so IPv4 and IPv6 are one rule set:
IPv6 gets no service rules at all (only ICMPv6, neighbour discovery, DHCPv6), and stays closed when the router starts
handing out a prefix. Rootless podman never goes through these chains (published ports are bound on loopback by pasta,
`--net=host` containers are host sockets).

### Who adds a rule

- **The firewall role** itself: SSH (`firewall_ssh_from`), the transitional LLMNR rules, and `firewall_rules` from `host_vars`.
- **A role that runs as root** ships its rule next to its service, in its own `tasks/firewall.yaml`, using the
  firewall role's `rule` tasks (data, never nft syntax):
  ```yaml
  - ansible.builtin.include_role: {name: firewall, tasks_from: rule}
    vars:
      firewall_rule: {name: nfs4, proto: tcp, ports: [2049], from: "{{ nfs_client_ips }}"}
  ```
  `ansible/firewall.yaml` includes those files for the hosts that have the service (today: `provision_nfs_server`,
  `provision_samba_server`). Add a new service the same way.
- **`prod`-side services** (llama-swap, the DS41 launchers) cannot write to `/etc`, so their ports are listed in the
  host's `firewall_rules`.

A rule needs a `name`, `proto` (`tcp`/`udp`), exactly one of `ports`/`sports`, and at least one of `from` (IPv4) or
`from6` (IPv6). A rule with no source fails, so a port cannot be opened to everyone by leaving a line out.

## Site data (host_vars)

```yaml
firewall_managed: true
firewall_mode: audit                 # audit first, enforce later
firewall_ssh_from: ["192.0.2.185"]   # the desktop; required on every host that is reached over SSH
firewall_rules:                      # prod-side services
  - { name: llama-swap, proto: tcp, ports: [23817], from: ["192.0.2.185"] }
```

The storage server also needs `nfs_client_ips` (the machines that mount the export; use the same list in `nfs_exports`
instead of `*`). The NFS server role serves NFSv4 only (`nfs_v3_enabled: false`, the default): `/etc/nfs.conf` says
`vers3=n` and rpcbind and statd are masked, so nothing listens on port 111. Clients must mount with `vers=4.2,proto=tcp`
(role `autofs_nfs` does, for autofs): without `proto=tcp` autofs probes rpcbind on every fresh mount and the firewall's
drop makes each mount stall. Samba's rule follows `samba_hosts_allow`. All variables are documented in
`ansible/roles/firewall/defaults/main.yaml`.

### Audit and enforce

`firewall_mode: audit` renders the same rules, but the last rule logs `fw-audit: ` and **accepts**. Nothing is
blocked, and the kernel log shows what enforce would drop:

```sh
journalctl -k | grep 'fw-audit'
```

Run every host in audit across normal use (on a model box: a full DS41 cold load, a chat request, an unload and an
Ansible run). Whatever shows up is either a missing rule or a service you did not know was exposed. Then switch to
`enforce` (`fw-drop: `).

## Running it

Never part of a routine run: both plays carry the `never` tag, so ask for them by name, **one host at a time**, least
critical first.

```sh
cd ansible
# look first (reads only)
ansible-playbook -i ../../my-home-lab-site-config/inventory.yaml firewall.yaml --tags firewall \
  -l m5ai02 -e ansible_user=root -e ansible_private_key_file=$ROOT_KEY --check --diff
# then for real
ansible-playbook -i ../../my-home-lab-site-config/inventory.yaml firewall.yaml --tags firewall \
  -l m5ai02 -e ansible_user=root -e ansible_private_key_file=$ROOT_KEY
```

The NAS plays already connect as root (`-l un100d03`); the desktop is `-l localhost` and runs with `become` (`-K` once
sudo asks for a password).

### Before the first run on a host

- The address you connect **from** must be in `firewall_ssh_from` (the role refuses to load otherwise), and you must
  connect **by address**. The NAS is found by name through LLMNR, which resolves to an IPv6 link-local address, and the
  SSH rule is IPv4-only: set `ansible_host` to its IPv4 address.
- Reserve the desktop's address on the router. Every allow rule is keyed on it. Keep **one** DHCP client per NIC:
  two (NetworkManager and dhcpcd) give the NIC two leases, and the address peers see can change between connections.
  The role's report warns when an interface carries more than one global IPv4 address.
- Be able to reach a console (the Strix boxes are headless).
- While a box is still found by name over LLMNR, set `firewall_transitional_llmnr: true` (see the defaults): a drop
  policy breaks the unicast replies on the desktop (IPv4 from `firewall_llmnr_reply_from`, IPv6 link-local from
  `firewall_llmnr_reply_from6`) and the queries on the NAS. Remove it once the NAS is addressed by IP
  and LLMNR is off.

### What a load does

1. dry-runs the whole rule set in the kernel (`nft -c`, the error names the bad fragment);
2. arms a dead-man switch: after `firewall_rollback_seconds` (300) `fw-revert` restores the last good rule set;
3. loads it (the flush and the includes are one nft transaction);
4. opens a **new** connection (the old one survives the load through the `established` rule, and a `ControlPersist`
   master would hide a lock-out) and pings over it;
5. only then disarms the switch, enables `nftables.service` at boot, and keeps the rule set as the last good one.

Nothing is loaded when the files on disk are already what was last loaded and the unit is active.

### If something goes wrong

- The host is reachable but the load failed: the role reverts by itself.
- The host is not reachable: wait for the switch (5 minutes by default), or at the console run
  `/usr/local/sbin/fw-revert` (restores the last good set; with none, removes the firewall and disables the unit, so
  a bad first rollout does not return at the next boot). The bad set stays in `conf.d.bad/`.
- Last resort: `nft flush ruleset; systemctl disable --now nftables`.

## Checks

`scripts/check-firewall.sh` needs no host and no root. It renders four fixture hosts
(`ansible/tests/firewall`) through the real playbook, compares the result with `ansible/tests/firewall/expected/`, runs
`nft -c` on every rule set, and runs the load sequence inside a throwaway user and network namespace with a stub
`systemctl` (first load, rerun, change, failed load reverted, failed first rollout, a typo in a fragment, the
SSH-address guard). After an intended rule change, `scripts/check-firewall.sh --update` rewrites `expected/`.

## What a firewall does not do here

It limits who can connect, not who they claim to be. A device that takes the desktop's address passes every rule, and
the sandboxed `opencode-pod` connects from the desktop's own address. Keys, the llama-swap API key and the NFS export
options (named clients, no `insecure`) do the authentication.
