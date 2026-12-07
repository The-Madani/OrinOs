# Recovering OrinOs

This guide is installed locally. Show it with `orinos-recovery --guide en`.
The current installer uses a separate FAT32 ESP at `/boot`. There is no automatic
system rollback or snapshot integration in this release. A filesystem snapshot
does not replace a backup on another device.

## Inspect first

Boot the live USB in UEFI mode. Open a terminal and identify partitions:

```bash
lsblk -f
```

Match the intended root and EFI partitions by filesystem, size and UUID. The
names `ROOT_PARTITION` and `EFI_PARTITION` below are placeholders; replace them
with the partitions you identified. Never format or repartition during recovery.

For an encrypted root, unlock it read-only (enter its passphrase yourself):

```bash
sudo cryptsetup open --readonly /dev/ROOT_PARTITION orinos-rescue-root
sudo mount -o ro /dev/mapper/orinos-rescue-root /mnt
```

For an unencrypted root:

```bash
sudo mount -o ro /dev/ROOT_PARTITION /mnt
```

If the installed Btrfs root uses a subvolume, mount that same subvolume using
the `subvol=` option from its fstab; do not guess a subvolume name. Inspect
`/mnt/etc/fstab` before mounting the ESP or a separate `/home`:

```bash
sudo mount -o ro /dev/EFI_PARTITION /mnt/boot
orinos-recovery --target /mnt
```

The inspector checks mount, fstab and boot-file presence. It cannot prove
filesystem integrity, firmware bootability or successful login. A package lock
is reported, never removed. Do not delete it while a package operation is active.

## Back up personal data

Connect a different backup device and mount it at `/media/BACKUP`. Check its
identity and free space. Mount a separate home partition read-only if applicable.
If `rsync` is available, first preview and then copy:

```bash
sudo rsync -aHAXn --numeric-ids /mnt/home/ /media/BACKUP/orinos-home/
sudo rsync -aHAX --numeric-ids /mnt/home/ /media/BACKUP/orinos-home/
```

No deletion option is used. Backups contain personal files: protect the backup
device, and verify that selected files can be restored to a separate directory.
Use an encrypted external backup for sensitive files. Never publish a home or
`/etc` archive as a diagnostic report.

## Repair after backup

Unmount the read-only mounts. For encryption, close the read-only rescue mapping
and reopen it without `--readonly`. Mount the identified root and ESP read-write
at `/mnt` and `/mnt/boot`, then confirm both with `findmnt` before proceeding.
These commands change the installed system, so run them only after identifying
and backing up that system:

```bash
findmnt /mnt
findmnt /mnt/boot
sudo arch-chroot /mnt
```

Inside the chroot, with working internet access, repair packages through a full
upgrade; never run `pacman -Sy` followed by a selective install:

```bash
pacman -Syu linux
mkinitcpio -P
```

With no network, `mkinitcpio -P` can rebuild images from already installed
packages. Stop if package files are missing; use the matching verified archives
or reconnect for a full upgrade. Do not disable signature verification.

For an installation that already uses GRUB, rebuild its configuration:

```bash
grub-mkconfig -o /boot/grub/grub.cfg
```

If its EFI executable is missing, reinstall GRUB to the mounted ESP first:

```bash
grub-install --target=x86_64-efi --efi-directory=/boot --bootloader-id=GRUB
grub-mkconfig -o /boot/grub/grub.cfg
```

For systemd-boot use `bootctl update` only after verifying its existing loader
entries; rEFInd has a different recovery procedure. Do not switch bootloaders as
an incidental repair. An error from mkinitcpio or a loader command is a stop
condition, not a successful repair.

Exit the chroot, inspect again, and unmount the target. Close only the rescue
mapping you opened after its filesystems have been unmounted:

```bash
exit
orinos-recovery --target /mnt
sudo umount -R /mnt
sudo cryptsetup close orinos-rescue-root
```

The final command applies only to encrypted recovery. Reboot without the USB
and verify login, files and the services you use. Keep the backup until those
checks pass.

## Future snapshot support

Automatic Btrfs/Snapper rollback needs a tested subvolume layout, separate
personal data and swap, retention/space limits, and a recovery boot path. Kernel,
initramfs, the separate ESP and pacman's database must agree after rollback.
Installing Snapper alone does not meet these requirements. Until that integration
is validated, the supported path is backup, live-media inspection and explicit
repair as described above.
