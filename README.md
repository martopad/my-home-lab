# my-home-lab

Ansible for my home lab, one repository and one entry point (`ansible/site.yaml`):

| Deployment | Hosts (group) | Play | What it does | Docs |
|---|---|---|---|---|
| local AI | the desktop and the two Strix Halo boxes (`vllm`) | `ansible/local_ai.yaml` | llama-swap, opencode, the Strix Halo model pool, DeepSeek V4.1 Flash | [docs/local-ai](docs/local-ai/README.md) |
| storage server | the NAS (`homelab`) | `ansible/storage_server.yaml` | bcachefs pool, NFS, Samba, NetworkManager as the only network manager | [docs/server](docs/server/README.md) |
| public server | the internet-facing server (`dmz`) | `ansible/public_server.yaml` | GRUB refresh after updates; no services yet | [docs/router.md](docs/router.md#the-dmz) |

All of them target Gentoo; every host syncs its Gentoo tree over git, see [docs/portage-git.md](docs/portage-git.md). Every host can run an nftables firewall, see [docs/firewall.md](docs/firewall.md). The roles are in `ansible/roles/`, the model catalog and defaults of the local-AI group in
`ansible/group_vars/vllm.yaml`.

## Site configuration

The real inventory and host variables are not in this repository. They live in the private
`my-home-lab-site-config`, checked out next to this one. `ansible/inventory.example.yaml` and
`ansible/host_vars/*.example.yaml` are scrubbed copies (`scripts/make-examples.sh` generates them,
`scripts/check-examples.sh` fails when they are stale); start from them.

## Run

    cd ansible
    ansible-playbook -i ../../my-home-lab-site-config/inventory.yaml site.yaml --check --diff
    ansible-playbook -i ../../my-home-lab-site-config/inventory.yaml site.yaml -l homelab        # one group
    ansible-playbook -i ../../my-home-lab-site-config/inventory.yaml site.yaml --tags local_ai     # one deployment

The root-gated local-AI plays need extra connection variables; see the header of `ansible/local_ai.yaml`.

## Branches

`main` is all deployments. `experimental/glm`, `experimental/gufo` and `experimental/mm31` are the local-AI
variants that were retired from or never reached `main`; they predate this layout's `site.yaml` and the scripts,
so rebase them onto `main` before using them. The matching site-config for each is listed in the private repository's README.

## Before pushing

`scripts/prepush-scan.sh` refuses a push whose history holds a real inventory or host_vars file, an IP, a MAC or a
home path (and runs gitleaks when installed).

## History

This repository is the merge of two earlier ones, with their commit history kept: `local-ai-setup` and
`server-ansible`. The first `Merge the server-ansible history` commit joins the two lines.
