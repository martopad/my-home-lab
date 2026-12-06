# bcachefs module fails to build after a kernel update; box boots to emergency mode

Host: `un100d03` (see `inventories/homelab.yaml`)
Happened: 2026-12-06, right after `emerge` updated the kernel to `6.18.65-gentoo-dist-bin`
(the box was on 6.18.60 before).
Status: **worked around** with a pinned bcachefs-tools plus a one-line patch, both now in this
repo. The workaround has to be removed or re-checked when bcachefs-tools 1.40 is out (see
"When to revisit").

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

## Workaround (in this repo)

- **Pin to `sys-fs/bcachefs-tools-1.37.4-r1`.** It is the stable version, needs no keyword and
  does not require `CONFIG_RUST`, so it builds on `gentoo-kernel-bin`. (The old
  `package.accept_keywords/bcachefs` file, which the role used to copy, is removed.)
- **Patch it** with `roles/create_storage_pool/files/inode-state-6.18.64.patch`. It changes the
  version guard in `libbcachefs/vfs/fs.c` to `(6,18,64)`, like the upstream fix. The role
  installs it to `/etc/portage/patches/sys-fs/bcachefs-tools-1.37.4-r1/`; Portage applies it on
  every build, including the module rebuild on each kernel update.
- **`nofail` on the pool1 mount** (`roles/common/tasks/mount_storage_pool.yaml`, option `opts`).
  If the module is ever missing again, the box boots without pool1 (NFS and Samba then have
  nothing to serve) instead of stopping in emergency mode. Without `opts` in that task,
  `ansible.posix.mount` rewrites `fstab` back to `defaults`.

Result on the box: kernel 6.18.65-gentoo-dist-bin booted by default, the 1.37.4 module loads
(vermagic matches), pool1 mounted read-write after "recovering from clean shutdown", NFS
exporting both paths.

## When to revisit

Do this when `sys-fs/bcachefs-tools` 1.40 (or newer) is available:

1. **Check its ebuild for `CONFIG_RUST` before upgrading.** I have not verified whether 1.40
   still requires it. If it does, `gentoo-kernel-bin` cannot be used and the box needs a
   source-built kernel with Rust enabled (not decided; see below).
2. If it does not require Rust: remove the two patch tasks in
   `roles/create_storage_pool/tasks/main.yaml`, delete `files/inode-state-6.18.64.patch`, and
   remove the old patch directory on the box.
3. Note that the patch directory name contains the version
   (`bcachefs-tools-1.37.4-r1`). Portage ignores it silently for any other version, so if
   Portage ever picks a different version, the patch stops applying and the module build
   fails again with the `inode_state_set_raw` error.

## Open

- **Kernel stays `gentoo-kernel-bin`.** The plan to switch to the source-built `gentoo-kernel`
  (so that `--getbinpkg` still pulls binaries) was put on hold: the binhost has no
  `gentoo-kernel` packages, so it would mean building kernels on the box.
- **Five packages from the interrupted update are still pending** (rust-bin, clang-21, glib,
  shared-mime-info, neovim). The next `emerge` will reinstall `rust-bin` without `rust-src`,
  which was only needed while trying the Rust build.
- `/` was 88% full (5.8 GB free) with about 20 old kernels installed.

## Recovery notes (if this happens again)

- Boot the previous kernel from the GRUB menu; the old entries stay available.
- If you repair the drive from another PC in a chroot, **do not** let that chroot generate the
  initramfs or `grub.cfg` for good: the initramfs takes CPU microcode from the *host* CPU's
  vendor (an AMD PC puts no Intel microcode in the N100's initramfs, which showed up as
  `reg_file_data_sampling: Vulnerable: No microcode`), and `grub-mkconfig` writes host-specific
  entries. Regenerate both on the box itself: `emerge --config sys-kernel/gentoo-kernel-bin:<version>`.
- Backups taken during the fix are on the box in `/root/backup-2026-12-06/` (original `fstab`,
  `grub.cfg`, the first initramfs, network unit states).
