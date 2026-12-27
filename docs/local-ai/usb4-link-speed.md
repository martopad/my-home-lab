# USB4 link speed between m5ai01 and m5ai02

The two USB4 links between the boxes come up at either 40 or 20 Gb/s. After a power-off it is usually 20. Nothing in
Linux or the BIOS makes 40 certain. This page says what to do and what is known. Everything here was measured on
2026-12-27 unless a date says otherwise.

## In short

- **Restart, do not power off.** A warm restart kept each link's speed every time, good or bad, including restarts that
  went through the BIOS setup.
- **After a power-off or a power cut, check the speed** (next section) and reseat a slow cable.
- **`usb4-link-check.service` fails when a link is slow**, so it shows up in `systemctl --failed`.

## Check the speed

```bash
systemctl status usb4-link-check                  # on either box: which link is slow, and what to do
/usr/local/sbin/usb4-link-check                   # the same check, now
cd /sys/bus/thunderbolt/devices; grep . [01]-2/rx_speed [01]-2/rx_lanes      # the raw values
```

Full speed is `20.0 Gb/s` **and** `2` lanes on both links. `rx_speed` is per lane, so `20.0 Gb/s` on one lane is only 20.

The service runs at boot and after every connect or disconnect, and waits up to 90 s for both links. It also fails when
only one of the two links is up. It does not fail when there is no link at all, because then the other box is off.

## Bring a slow link back to 40

1. Leave both boxes running. Work on one cable at a time, and leave alone any cable that is already at 40.
2. Unplug the slow cable at the m5ai02 end, wait about 3 s, push it fully back in.
3. Wait 15 s and check. Repeat if it is still slow.

It is a matter of luck: the front link reached 40 on 3 of 3 reseats that day, the back link on 1 of 5. Turning
the plug over is not needed: the same way round gave both speeds. The time unplugged (5 to 90 s) made no difference.

## BIOS settings

Hidden menu: Del, then Alt+F5, save and exit, then Del again.

| Setting | Value on both boxes | Why |
|---|---|---|
| USB4 pre-CM Enable (CBS > FCH Common Options > USB4 Configuration Options) | **Disabled** (default Auto) | The only setting that seemed to help: 0 of 20 link starts at 40 with it on at least one box, 7 of 46 with it off on both. Likely, not proven. |
| UCSI Support (Advanced > USB/Thunderbolt Configurations) | Disabled (default) | Does nothing here: the BIOS adds no UCSI device for Linux, and the mailbox stays empty in both locations. |
| PD Thunderbolt3 Alt Mode (same menu) | Enabled (default) | Off on both boxes did not help: 1 of 12 link starts at 40. |
| Reconfig Rebalance Resources by OS (same menu) | Disabled (default) | Not tested. By its name it is about PCIe resources, not link speed. |

## What is known about the cause

- **Each port says whether it can do 40, and one "no" gives 20.** It is one bit in the port's sideband register
  LINK_CONF (0x0c, second byte): `f3` = yes, `d3` = no. The bit matched the speed on every link that came up.
- **"No" is the resting state.** With the cable out, both boxes read `d3`. Something sets it to `f3` after a cable is
  connected, separately on each box.
- **After a power-off, it is nearly always the box that was switched on that says no.** Once it was the other one.
- **It is decided before Linux is involved.** On the box that stayed up, the bit was set about 2 s before the link
  started, and the link started about 16 s before the other box's USB4 driver.
- **Linux cannot change it.** The register refuses writes, whether the link is up, down or in reset.
- That points at the USB-C port controller and its firmware. This is an inference: neither is visible from Linux.

Link starts at 40 after a power cycle, with pre-CM off on both boxes:

| Cables | Link | At 40 |
|---|---|---|
| straight | front to front | 0 of 16 |
| straight | back to back | 6 of 16 |
| crossed | m5ai01 front to m5ai02 back | 1 of 7 |
| crossed | m5ai01 back to m5ai02 front | 0 of 7 |

Both cables and all four ports have reached 40, so none of them is simply broken.

**Tried without success:** warm restarts, reloading the driver, resetting the port (`gen3_retrain`), the firmware's own
reset of the USB4 controllers, sleep and wake, power-cycling either box or both together, and 45 or 120 s switched off.

**Do not poll the port registers in debugfs while a link is coming up.** A recorder that did so cost one try a lane on
both links and another try the whole link. `usb4-link-check` reads only what the kernel already holds in sysfs.

## Does 20 matter?

Little, as far as is known. The driver's documentation gives about 22 against 19 Gb/s of bulk throughput per cable. DS41
itself has not been compared at 20 and 40.
