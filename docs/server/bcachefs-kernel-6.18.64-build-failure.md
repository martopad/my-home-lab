# bcachefs module fails to build after a kernel update; box boots to emergency mode

Host: `un100d03` (see `host_vars/un100d03.yaml` in my-home-lab-site-config)
Happened: 2026-12-06, right after `emerge` updated the kernel to `6.18.65-gentoo-dist-bin`
(the box was on 6.18.60 before).
Status: **resolved on 2026-12-28** with bcachefs-tools 1.40.2, without a source-built kernel and
without the patch (see "Update to 1.40.2"). The sections up to "Update to 1.40.2" describe the
failure and the workaround that was in place from 2026-12-06 to 2026-12-28.

## What happened

1. The `@world` update installed kernel 6.18.65. The dist-kernel subslot rebuild of
   `sys-fs/bcachefs-tools` (which builds the out-of-tree `bcachefs.ko`) failed, so no
   `bcachefs.ko` existed for the new kernel. The emerge was interrupted with 5 packages left.
2. The new kernel booted, but mounting pool1 failed. The `fstab` line had no `nofail`, so
   `local-fs.target` failed and systemd dropped to **emergency mode**.
3. Emergency mode was a dead end: root has no password on purpose (`*` in `/etc/shadow`,
   console access is a HID autologin), and `sulogin` refuses a locked account
   ("root account is locked"). Recovery needed the drive in another PC, or booting the old
   kernel from GRUB.

## Root causes (two separate ones)

**1. Newer bcachefs-tools need a kernel built with `CONFIG_RUST`.**
`CONFIG_RUST` is the kernel option for Rust support. Gentoo's bcachefs-tools ebuild requires
it from 1.38.2-r1 onwards, because the module now contains Rust code. `gentoo-kernel-bin`
(the prebuilt kernel we use) is built without it. A source-built `gentoo-kernel` can enable
it through a fragment in `/etc/kernel/config.d/`, but the official binhost has no kernel
packages at all, so that means compiling the kernel on the box. Kernel 7.3.7 does not help
yet: 1.39.7's Rust glue calls `kernel::workqueue::system_unbound()`, which that kernel lacks.

**2. Even without Rust, bcachefs-tools 1.36.1 to 1.39.7 do not build on kernels >= 6.18.64.**
Stable kernels 6.18.64 and newer backported `inode_state_read()`, `inode_state_read_once()`
and `inode_state_set_raw()` from 6.19. bcachefs defines its own copies when
`LINUX_VERSION_CODE < KERNEL_VERSION(6,19,0)`, so on 6.18.64+ the module fails with
`redefinition of 'inode_state_set_raw'`. Upstream: koverstreet/bcachefs-tools issue #1241,
fixed on master (to ship in 1.40) by changing the guard to `(6,18,64)`.

## Workaround (removed on 2026-12-28)

- **Pin to `sys-fs/bcachefs-tools-1.37.4-r1`.** It is the stable version, needs no keyword and
  does not require `CONFIG_RUST`, so it builds on `gentoo-kernel-bin`. (The old
  `package.accept_keywords/bcachefs` file, which the role used to copy, is removed.)
- **Patch it** with `ansible/roles/create_storage_pool/files/inode-state-6.18.64.patch`. It changes the
  version guard in `libbcachefs/vfs/fs.c` to `(6,18,64)`, like the upstream fix. The role
  installs it to `/etc/portage/patches/sys-fs/bcachefs-tools-1.37.4-r1/`; Portage applies it on
  every build, including the module rebuild on each kernel update.
- **`nofail` on the pool1 mount** (`ansible/roles/common/tasks/mount_storage_pool.yaml`, option `opts`).
  If the module is ever missing again, the box boots without pool1 (NFS and Samba then have
  nothing to serve) instead of stopping in emergency mode. Without `opts` in that task,
  `ansible.posix.mount` rewrites `fstab` back to `defaults`.

Result on the box: kernel 6.18.65-gentoo-dist-bin booted by default, the 1.37.4 module loads
(vermagic matches), pool1 mounted read-write after "recovering from clean shutdown", NFS
exporting both paths.

## Update to 1.40.2 (2026-12-28)

- **1.40.2 does not need `CONFIG_RUST`** (the ebuild requires it only for a kernel with CFI). The
  module builds its own Rust `libcore`, so it needs `rust-src`.
- **The role now sets** `>=sys-fs/bcachefs-tools-1.40.2 ~amd64` in
  `package.accept_keywords/bcachefs-tools` and `dev-lang/rust-bin rust-src` in
  `package.use/bcachefs-tools`. The patch and its two tasks are gone. Without the keyword,
  Portage picks the stable 1.38.8, which still requires `CONFIG_RUST`.
- **Order used:** first `emerge --oneshot sys-fs/bcachefs-tools` on the running kernel (6.18.67),
  so that the fallback kernel has a 1.40.2 module too, then the usual `@world` update (kernel
  6.18.71_p1, which rebuilt the module), then a reboot.
- **The first mount upgraded the pool from format 1.37 to 1.40** and took about one minute
  (recovery passes, mostly `check_allocations`). Upstream's changelog says going back to a
  version older than 1.38 needs offline downgrade tooling, so treat this as one-way.
- **Fallback kernels:** 6.18.67 has the 1.40.2 module. 6.18.65 and older still have 1.37.4, which
  is not expected to be able to use the upgraded pool (not tested).
- **Verified:** pool mounted read-write, NFS, Samba, sshd and nftables active, no failed units,
  a read of 2.3 GB of files without errors.
- **Still to watch:** 1.40.2 prints `kernel does not have CONFIG_RUST enabled; this will be
  required for bcachefs in the near future`. Check this before the next bcachefs-tools update.
- Rollback material is on the box in `/root/backup-2026-12-28/` (the 1.37.4 modules, `fstab`,
  `grub.cfg`, `/etc/portage`, the superblock before the upgrade, build logs). The 1.37.4 binary
  package is in `/var/cache/binpkgs`.

## Resolved (2026-12-06, after the fix)

- **The interrupted `@world` update was finished** with the usual command
  (`emerge --verbose --deep --update --changed-use --with-bdeps=y --getbinpkg @world`, no
  `--sync`: the tree was synced earlier that day). It merged `neovim` 0.12.6, `glib`,
  `shared-mime-info` and a `rust-bin` reinstall without `rust-src` (that flag was only needed
  while trying the Rust build). `@world` shows 0 pending packages.
- **`emerge --depclean`** removed 15 obsolete packages (old `rust-bin` 1.98.1, the llvm/clang
  22 slot, `bindgen`, `libunwind`). The previous kernel package was excluded, see below.
- **`/` was 88% full (5.8 GB free)**, now 30% (32 GB free): 15 orphaned old kernel versions
  (about 11 GB) and 13.4 GiB of unneeded distfiles were removed. Kept: kernels 6.18.65, 6.18.60
  and 6.18.57.
- **Rebooted afterwards to confirm:** 6.18.65 booted from the regenerated `grub.cfg`, 0 failed
  units, pool1 mounted, NFS and Samba up, `network-online.target` reached 21 s after the
  kernel started.

## Open

- **Kernel stays `gentoo-kernel-bin`.** The plan to switch to the source-built `gentoo-kernel`
  (so that `--getbinpkg` still pulls binaries) was put on hold: the binhost has no
  `gentoo-kernel` packages, so it would mean building kernels on the box.
- **`emerge --depclean` removes the previous kernel package.** A plain run selects
  `gentoo-kernel-bin` 6.18.60 for removal; on 2026-12-06 it was run with
  `--exclude sys-kernel/gentoo-kernel-bin` to keep that fallback. Decide whether to keep doing
  that or accept that only the newest kernel stays installed.
- **Old kernel files pile up again.** Portage does not remove the kernel and initramfs files
  in `/boot` or the module directories in `/lib/modules` once a kernel package is gone, and
  `gentoolkit` (`eclean-kernel`, `eclean-dist`) is not installed. 18 versions (11 GB) had
  accumulated; they were deleted by hand. Expect this to recur.
- **The fallback kernels 6.18.60 and 6.18.57 were never booted after the cleanup.** Their
  files and `bcachefs.ko` are present and the regenerated `grub.cfg` passes
  `grub-script-check`, but only 6.18.65 has been booted.
- **Not touched on the box:** 4 config files in `/etc` that emerge says need updating
  (`dispatch-conf`), 29 unread Gentoo news items, and 480 MB in `/lost+found` (likely `fsck`
  leftovers, not looked at).

## Recovery notes (if this happens again)

- Boot the previous kernel from the GRUB menu ("Advanced options"). Only the three newest
  kernels are kept (6.18.65, 6.18.60, 6.18.57 as of 2026-12-06), and each has a `bcachefs.ko`.
- If you repair the drive from another PC in a chroot, **do not** let that chroot generate the
  initramfs or `grub.cfg` for good: the initramfs takes CPU microcode from the *host* CPU's
  vendor (an AMD PC puts no Intel microcode in the N100's initramfs, which showed up as
  `reg_file_data_sampling: Vulnerable: No microcode`), and `grub-mkconfig` writes host-specific
  entries. Regenerate both on the box itself: `emerge --config sys-kernel/gentoo-kernel-bin:<version>`.
- Backups taken during the fix are on the box in `/root/backup-2026-12-06/` (original `fstab`,
  `grub.cfg` before and after, the first initramfs, network unit states, and the compressed
  build logs of the failed bcachefs-tools builds, `build-bcachefs-tools-*.log.gz`).
