# The MikroTik router (role `routeros`)

The LAN's router and DHCP server is a MikroTik running RouterOS 7. Ansible configures it from the desktop over the
RouterOS API with TLS (`api-ssl`, port 8729), using `community.routeros.api_modify`. For a quick look at the router,
the REST API (HTTPS, `/rest/...`) with curl is simpler; both use the same user and certificate.

What the role manages (schema in `ansible/roles/routeros/defaults/main.yaml`, data in the router's host_vars):

| What | Variable | Ownership |
|---|---|---|
| Static DHCP leases | `routeros_dhcp_leases` | listed leases are added or updated; nothing else is touched |
| Port forwards (dst-nat from the WAN list) | `routeros_port_forwards` | the role owns the NAT rules whose comment starts with `managed:`: unlisted ones are removed; other NAT rules (defconf masquerade, hand-made ones) are never touched |
| DNS names of the lab's hosts | `routeros_dns_domain`, `routeros_dns_records`, `routeros_lan_network` | the role owns the static DNS entries whose comment starts with `managed:`: unlisted ones are removed; the defconf `router.lan` is never touched. It also sets the search domain on the LAN's DHCP network |
| Main Wi-Fi name | `routeros_wifi_ssid` | the SSID of the radio interfaces; their passphrase stays hand-made |
| IoT network | `routeros_iot_*` | bridge, interface list, address, pool, DHCP server and virtual AP are added or updated, never removed; the filter chains `managed-input` and `managed-forward` belong to the role completely |

Anything else on the router (the defconf firewall, services, users, Wi-Fi passphrases) is configured by hand.

## Names for the lab's hosts

The router's DNS server answers `NAME.lan` for each entry of `routeros_dns_records` (A records, TTL 10 minutes), and
the LAN's DHCP network hands out `lan` as the search domain, so `ssh m5ai01` finds `m5ai01.lan`. Clients pick the
domain up when they renew their lease (30 minutes at most). This replaces LLMNR and mDNS for these hosts (review H4):
only whoever administers the router can set the answer.

- Each record's address must be a static lease in `routeros_dhcp_leases`; the role refuses to run otherwise. In the
  site-config the addresses come from the inventory variables, so there is one place to change them.
- The role only manages the names. Ansible, `~/.ssh/config`, the firewall rules and the NFS map keep using addresses,
  on purpose: a firewall rule or a mount must not depend on a lookup.
- A node's own `/etc/hosts` self-entry (`127.0.0.1 m5ai01 localhost`) stays: it is the node's identity, not discovery.
- The IoT network gets no search domain, but it may query the router's DNS (the `managed-input` rule), so its devices
  can look the names up. RouterOS has no per-source DNS views.
- With Mullvad connected, its tunnel DNS does not know `.lan`; use the addresses then.
- Check: `resolvectl query m5ai01.lan`, and `resolvectl domain` shows `lan` on the LAN link after a renewal.

## The IoT network

IoT devices get their own Wi-Fi (a WPA2-PSK virtual AP on the 2.4 GHz radio), bridge, subnet and DHCP server. They
are not in the inventory: no reservations. The firewall keeps them off the LAN:

| From → to | |
|---|---|
| IoT → internet | allowed |
| LAN → IoT | allowed (replies come back as established), so phones and computers can control the devices |
| IoT → LAN | dropped |
| IoT → the router | DNS and DHCP only (`managed-input`); defconf drops the rest, IoT is not in the `LAN` list |
| IoT → IoT | allowed (same bridge) unless `routeros_iot_client_isolation` is true |

The role's rules live in two chains it owns, `managed-input` and `managed-forward`. `api_modify` can only append
rules, and the input jump has to come before the defconf "drop all not coming from LAN", so the role adds each jump
once with `place-before` and afterwards only checks its position: a jump that has moved fails the run with the
`move` command that fixes it. The dry run (`--check`) lists the jumps it would add.

The Wi-Fi passphrase is read from a file outside the repos (`~/.config/hap/iot-wifi-psk`, mode 600). The `automation`
user lacks the `sensitive` policy, so it can set the passphrase but not read it back: the role sets it only when it
creates the virtual AP. After changing the file, push it with `-e routeros_iot_set_passphrase=true`.

Discovery (mDNS, SSDP) does not cross from the IoT network to the LAN. Apps that work through the vendor's cloud are
unaffected; for local discovery RouterOS can repeat mDNS (`/ip dns set mdns-repeat-ifaces=bridge,bridge-iot`, not
managed by the role).

Turning `routeros_iot_enabled` off later removes nothing: delete the objects whose comment starts with `managed:iot`
and the two `managed:jump-` rules by hand.

## Run it

```
cd ansible
ansible-playbook -i ../../my-home-lab-site-config/inventory.yaml router.yaml --check --diff   # preview
ansible-playbook -i ../../my-home-lab-site-config/inventory.yaml router.yaml
```

The inventory group `routers` sets `ansible_connection: local` and points `ansible_python_interpreter` at a virtualenv
that has librouteros: the modules run on this machine and talk to the router over the network. Plays that target
`all` exclude `routers`, so a router entry never runs server roles against the controller.

## One-time setup

### On the router (terminal: WebFig/WinBox Terminal, or `ssh admin@ROUTER`)

Replace `192.0.2.1` and `192.0.2.0/24` with the router's LAN address and the LAN.

```
# a login for automation, LAN only, no SSH/WinBox
/user group add name=automation policy=read,write,api,rest-api,test
/user add name=automation group=automation address=192.0.2.0/24 password="..."

# a local CA and a certificate for the router's address
/certificate add name=lan-ca common-name=lan-ca key-usage=key-cert-sign,crl-sign days-valid=3650
/certificate sign lan-ca
/certificate add name=router-tls common-name=router.lan subject-alt-name=IP:192.0.2.1 days-valid=3650
/certificate sign router-tls ca=lan-ca
/certificate export-certificate lan-ca file-name=lan-ca

# TLS services on the LAN only; the plain-text ones off
/ip service set api-ssl certificate=router-tls available-from=192.0.2.0/24 disabled=no
/ip service set www-ssl certificate=router-tls available-from=192.0.2.0/24 disabled=no
/ip service set reverse-proxy available-from=192.0.2.0/24
/ip service set ssh available-from=192.0.2.0/24
/ip service set winbox available-from=192.0.2.0/24
/ip service disable api,telnet,ftp,www
```

RouterOS 7.25 renamed `address=` to `available-from=` for `/ip service` (the old name still works, with a warning).
Download `lan-ca.crt` from Files to the desktop.

### On the desktop

```
python3 -m venv ~/.local/share/venvs/routeros
~/.local/share/venvs/routeros/bin/pip install librouteros
ansible-galaxy collection install community.routeros     # if `ansible-galaxy collection list` lacks it

# the login, for curl and for Ansible (one copy, outside the repos)
 printf 'machine 192.0.2.1 login automation password %s\n' '...' > ~/.netrc-hap && chmod 600 ~/.netrc-hap
```

(The leading space keeps the line out of most shells' history.) The site-config reads the password from that file
(`host_vars/hap.example.yaml`), so it is never in a repository.

Check it:

```
curl --netrc-file ~/.netrc-hap --cacert ~/.config/lan-ca.crt https://192.0.2.1/rest/system/resource
```

A 401 means the login was refused: `/log print where message~"login failure"` on the router names the user and
the source address, and `/user print detail where name=automation` shows the address it accepts.
