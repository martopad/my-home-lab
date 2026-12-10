# Gentoo ebuild repository over git

All Gentoo hosts sync the `gentoo` repository with `sync-type = git`
([Portage with Git](https://wiki.gentoo.org/wiki/Portage_with_Git)) instead of rsync. The `portage_gentoo_git` role does the
conversion with `eselect repository`; `portage_gentoo_git_managed: true` in a host's host_vars opts it in.

## Run

The play is tagged `never`, so a routine run never touches `/etc/portage`. It needs root (the `prod` users of the
Strix Halo boxes have no sudo), so run it explicitly, one connection style per host. From `ansible/`:

    INV=../../my-home-lab-site-config/inventory.yaml
    # pool boxes, root connection
    ansible-playbook -i $INV site.yaml --tags portage_git -l m5ai02,m5ai01 \
      -e ansible_user=root -e ansible_private_key_file=$ROOT_KEY --check --diff
    # the NAS
    ansible-playbook -i $INV site.yaml --tags portage_git -l un100d03 -u root --check --diff
    # this desktop
    ansible-playbook -i $INV site.yaml --tags portage_git -l localhost -K --check --diff

Drop `--check --diff` for the real run. A host that is already git reports "already git, nothing to do".

## What the role does (only when the tree is not yet git)

1. Refuses to start while `emerge`/`emaint` runs, or when the backup path already exists.
2. Ensures `dev-vcs/git`, `app-eselect/eselect-repository`, `app-crypt/gnupg` and the Gentoo release keys.
3. Moves `/var/db/repos/gentoo` to `/var/db/gentoo.rsync-backup` (outside `/var/db/repos`, same filesystem: instant).
4. `eselect repository add gentoo git https://github.com/gentoo-mirror/gentoo.git`, then `emaint sync -r gentoo` twice
   (the first one clones, depth 1, commit signature verified).
5. Verifies a `.git` exists and `portageq repos_config /` says `sync-type = git`.

If a step fails after the move, the old tree is put back. The backup is left for you to delete once the box is checked.

The wiki's `eselect repository remove -f gentoo` is not used: on a stock box `gentoo` comes from portage's built-in defaults
and is not in `repos.conf`, so `remove` would only fail, and with `-f` it would delete the old tree instead of keeping it.

Nothing is installed or upgraded apart from the tooling above. The tree is newer than the old one, so a later
`emerge -uDN @world` may propose different versions (for example `dist-kernel`): review it before running.
