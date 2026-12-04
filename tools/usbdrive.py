#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# usbdrive.py - find the USB drive that belongs to ONE named board on a Linux bench host (DEV-326).
#
# Why: bench scripts used /dev/disk/by-label/CIRCUITPY (or RP2350), which is simply the first drive
# with that label. With two boards on one host (agent-hq: Pico brain + S3-Zero), restore_brain.sh
# wrote the Pico brain files onto the S3-Zero's drive (4 Dec 2026). A drive is now picked only
# through the board's own USB connection, and a script refuses when the label is ambiguous.
#
#   usbdrive.py port (--serial SERIAL | --port PATH)   -> the board's serial port (/dev/serial/by-id/...)
#   usbdrive.py usbpath PORT                           -> sysfs path of its USB device (stays the same
#                                                         when the board reboots into its UF2 loader)
#   usbdrive.py drive USBPATH LABEL                    -> /dev/sdXN with LABEL on that USB device
#   usbdrive.py count LABEL                            -> how many block devices carry LABEL
#   usbdrive.py others USBPATH LABEL                   -> drives with LABEL on OTHER USB devices
#                                                         (one per line; exit 2 if there is any)
#
# Exit 0 = printed the answer, 1 = not found, 2 = ambiguous / bad arguments. Messages on stderr.
import glob
import os
import subprocess
import sys


class UsbDriveError(Exception):
    """code 1 = not found, 2 = ambiguous / bad arguments."""
    def __init__(self, code, msg):
        Exception.__init__(self, msg)
        self.code = code


def die(code, msg):
    raise UsbDriveError(code, msg)


def resolve_port(serial=None, port=None):
    if bool(serial) == bool(port):
        die(2, "name the board: --serial SERIAL or --port /dev/serial/by-id/... (exactly one)")
    if port:
        if not os.path.exists(port):
            die(1, "serial port %s not found" % port)
        return port
    hits = sorted(glob.glob("/dev/serial/by-id/usb-*_%s-if00" % serial))
    if not hits:
        die(1, "no serial port with USB serial %s in /dev/serial/by-id/" % serial)
    if len(hits) > 1:
        die(2, "USB serial %s matches several ports: %s" % (serial, " ".join(hits)))
    return hits[0]


def usb_device_path(port):
    """/dev/ttyACMx -> /sys/devices/.../1-1.2 (the USB device, not its interface)."""
    tty = os.path.basename(os.path.realpath(port))
    dev = os.path.realpath("/sys/class/tty/%s/device" % tty)        # .../1-1.2:1.0 (interface)
    if not os.path.exists(dev):
        die(1, "no sysfs device for %s" % port)
    usb = os.path.dirname(dev) if ":" in os.path.basename(dev) else dev
    if not os.path.exists(os.path.join(usb, "idVendor")):
        die(1, "%s is not on a USB device (sysfs %s)" % (port, usb))
    return usb


def blockdevs():
    """[(name, label, sysfs device path of the disk)] for every partition / disk with a label."""
    out = subprocess.run(["lsblk", "-nrpo", "NAME,LABEL,PKNAME"], capture_output=True, text=True).stdout
    rows = []
    for line in out.splitlines():
        parts = line.split(" ")
        name = parts[0]
        label = parts[1].replace("\\x20", " ") if len(parts) > 1 else ""
        disk = parts[2] if len(parts) > 2 and parts[2] else name
        sysdev = os.path.realpath("/sys/block/%s/device" % os.path.basename(disk))
        rows.append((name, label, sysdev))
    return rows


def count(label):
    return sum(1 for _, lab, _ in blockdevs() if lab == label)


def others(usbpath, label):
    usbpath = os.path.realpath(usbpath).rstrip("/") + "/"
    return [name for name, lab, sysdev in blockdevs() if lab == label and not sysdev.startswith(usbpath)]


def drive(usbpath, label):
    usbpath = os.path.realpath(usbpath).rstrip("/") + "/"
    hits = [name for name, lab, sysdev in blockdevs() if lab == label and sysdev.startswith(usbpath)]
    if not hits:
        die(1, "no %s drive on USB device %s" % (label, usbpath))
    if len(hits) > 1:
        die(2, "several %s drives on USB device %s: %s" % (label, usbpath, " ".join(hits)))
    return hits[0]


def main(argv):
    try:
        return run(argv)
    except UsbDriveError as e:
        sys.stderr.write(str(e) + "\n")
        return e.code


def run(argv):
    if len(argv) >= 2 and argv[1] == "port":
        a = argv[2:]
        serial = a[a.index("--serial") + 1] if "--serial" in a and a.index("--serial") + 1 < len(a) else None
        port = a[a.index("--port") + 1] if "--port" in a and a.index("--port") + 1 < len(a) else None
        print(resolve_port(serial, port))
    elif len(argv) == 3 and argv[1] == "usbpath":
        print(usb_device_path(argv[2]))
    elif len(argv) == 4 and argv[1] == "drive":
        print(drive(argv[2], argv[3]))
    elif len(argv) == 3 and argv[1] == "count":
        print(count(argv[2]))
    elif len(argv) == 4 and argv[1] == "others":
        o = others(argv[2], argv[3])
        for name in o:
            print(name)
        return 2 if o else 0
    else:
        die(2, __doc__ or "usage: see the header of usbdrive.py")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
