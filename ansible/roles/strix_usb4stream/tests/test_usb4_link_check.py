"""Unit tests for files/usb4-link-check.  Run from ansible/roles/strix_usb4stream:  python3 -I -m unittest discover -s tests"""
import contextlib
import importlib.machinery
import importlib.util
import io
import os
from pathlib import Path
import sys
import tempfile
import threading
import unittest

SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "files", "usb4-link-check")
loader = importlib.machinery.SourceFileLoader("usb4_link_check", SCRIPT)
check = importlib.util.module_from_spec(importlib.util.spec_from_loader("usb4_link_check", loader))
sys.dont_write_bytecode = True   # keep __pycache__ out of files/
loader.exec_module(check)

PCI = {0: "0000:c7:00.5", 1: "0000:c7:00.6"}
PORTS = ["--port", "0000:c7:00.5=front", "--port", "0000:c7:00.6=back"]


class LinkCheck(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.sysfs = Path(tmp.name)
        (self.sysfs / "bus/thunderbolt/devices").mkdir(parents=True)
        for domain in PCI:                                    # the box's own routers: never a link
            self.device(domain, f"{domain}-0", "thunderbolt_device")

    def device(self, domain, name, devtype, **files):
        real = self.sysfs / f"devices/pci0000:00/0000:00:08.3/{PCI[domain]}/domain{domain}/{name}"
        real.mkdir(parents=True)
        for key, value in dict(files, uevent=f"DEVTYPE={devtype}").items():
            (real / key).write_text(f"{value}\n")
        (self.sysfs / "bus/thunderbolt/devices" / name).symlink_to(real)

    def link(self, domain, rx=("20.0 Gb/s", 2), tx=None):
        tx = tx or rx
        self.device(domain, f"{domain}-2", "thunderbolt_xdomain", device_name="peer",
                    rx_speed=rx[0], rx_lanes=rx[1], tx_speed=tx[0], tx_lanes=tx[1])

    def run_check(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = check.main(["--sysfs", str(self.sysfs), "--settle", "0", *PORTS, *args])
        return code, out.getvalue()

    def test_both_at_full_speed(self):
        self.link(0), self.link(1)
        code, out = self.run_check()
        self.assertEqual(code, 0)
        self.assertIn("front (0-2) to peer: 40 Gb/s (2 x 20)", out)
        self.assertNotIn("Reseat", out)

    def test_slow_link_is_named(self):
        self.link(0, rx=("10.0 Gb/s", 2)), self.link(1)
        code, out = self.run_check()
        self.assertEqual(code, 1)
        self.assertIn("SLOW  front (0-2) to peer: 20 Gb/s (2 x 10), expected 40", out)
        self.assertIn("ok    back (1-2)", out)
        self.assertIn("Reseat", out)

    def test_full_rate_on_one_lane_is_slow(self):
        self.link(0), self.link(1, rx=("20.0 Gb/s", 1))
        code, out = self.run_check()
        self.assertEqual(code, 1)
        self.assertIn("back (1-2) to peer: 20 Gb/s (1 x 20)", out)

    def test_slower_direction_counts(self):
        self.link(0, tx=("10.0 Gb/s", 2)), self.link(1)
        self.assertEqual(self.run_check()[0], 1)

    def test_other_box_off_is_no_failure(self):
        code, out = self.run_check()
        self.assertEqual(code, 0)
        self.assertIn("no USB4 link", out)

    def test_one_dead_link_fails(self):
        self.link(0)
        code, out = self.run_check()
        self.assertEqual(code, 1)
        self.assertIn("only 1 of 2 links are up", out)

    def test_unreadable_speed_fails(self):
        self.link(0, rx=("unknown", 2)), self.link(1)
        code, out = self.run_check()
        self.assertEqual(code, 1)
        self.assertIn("speed unknown", out)

    def test_waits_for_a_late_link(self):
        self.link(0)
        timer = threading.Timer(0.3, self.link, [1])
        timer.start()
        self.addCleanup(timer.join)
        self.assertEqual(self.run_check("--wait", "10")[0], 0)

    def test_expectations_are_options(self):
        self.link(0, rx=("10.0 Gb/s", 2))
        self.assertEqual(self.run_check("--links", "1", "--min-gbps", "20")[0], 0)

    def test_bad_port_option(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            self.run_check("--port", "front")


if __name__ == "__main__":
    unittest.main()
