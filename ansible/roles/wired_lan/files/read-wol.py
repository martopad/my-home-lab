#!/usr/bin/env python3
"""Print the NIC's live Wake-on-LAN options (ETHTOOL_GWOL), e.g. 'supported=pumbg current=g'.
Needs root; stands in for ethtool, which the boxes do not install."""
import array, fcntl, socket, struct, sys

dev = sys.argv[1]
s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
b = array.array("B", struct.pack("III6s", 5, 0, 0, b"\0" * 6))  # ETHTOOL_GWOL
fcntl.ioctl(s.fileno(), 0x8946, struct.pack("16sP", dev.encode(), b.buffer_info()[0]))  # SIOCETHTOOL
_, supported, current, _ = struct.unpack("III6s", b.tobytes())
flags = lambda v: "".join(c for bit, c in ((1, "p"), (2, "u"), (4, "m"), (8, "b"), (16, "a"), (32, "g"), (64, "s")) if v & bit) or "d"
print(f"supported={flags(supported)} current={flags(current)}")
