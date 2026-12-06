# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# s3rig_conf.py - DEV-326: host-local settings of the ESP32-S3 rig, from ~/.config/noknok/s3rig.json.
# Nothing secret lives there (port path, Shelly plug NAME, BLE name prefix, test SSID, path of the PoP file);
# the Shelly device ids stay in shelly.json and the setup code in its own mode-600 file.
# D-017 (Christopher, 3 Dec 2026): ONE standard bench BLE setup code for all rigs, in ~/.bench-ble-code on the
# bench host (like ~/.bench-wifi): never in a repo, chat, log or ticket, never on a product or customer unit.
# Example (README.md):
#   {"port": "/dev/serial/by-id/usb-1a86_USB_Serial-if00-port0", "plug": "S3Power",
#    "ble_prefix": "noknok-setup", "ssid": "agent24-open", "pop_file": "~/.bench-ble-code",
#    "board": "s3-devkitc", "mac": "aa:bb:cc:dd:ee:ff"}
import json, os

DEFAULT_POP_FILE = "~/.bench-ble-code"
PATH = os.path.expanduser(os.environ.get("S3RIG_CONF", "~/.config/noknok/s3rig.json"))


def conf():
    try:
        with open(PATH) as f:
            return json.load(f)
    except FileNotFoundError:
        return {}
