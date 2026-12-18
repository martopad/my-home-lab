# The MikroTik router (role `routeros`)

The LAN's router and DHCP server is a MikroTik running RouterOS 7. Ansible configures it from the desktop over the
RouterOS API with TLS (`api-ssl`, port 8729), using `community.routeros.api_modify`. For a quick look at the router,
the REST API (HTTPS, `/rest/...`) with curl is simpler; both use the same user and certificate.

What the role manages (schema in `ansible/roles/routeros/defaults/main.yaml`, data in the router's host_vars):

| What | Variable | Ownership |
|---|---|---|
| Static DHCP leases | `routeros_dhcp_leases` | listed leases are added or updated; nothing else is touched |
| Port forwards (dst-nat from the WAN list) | `routeros_port_forwards` | the role owns the NAT rules whose comment starts with `managed:`: unlisted ones are removed; other NAT rules (defconf masquerade, hand-made ones) are never touched |

Anything else on the router (Wi-Fi, firewall filter, services, users) is configured by hand.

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
