<!-- SPDX-FileCopyrightText: 2026 noknok (Christopher Houben) -->
<!-- SPDX-License-Identifier: CC-BY-SA-4.0 -->

# ESP32-S3 as a noknok brain - notes for builders

The brain software in this repo also runs on an ESP32-S3 (ESP32-S3-DevKitC-1 N8R8 and the
Waveshare ESP32-S3-Zero are the tested boards). The Pico 2 W stays the launch brain; the S3 is
an option for makers and for future brains. This page lists what is different on an S3. Where
it and the code disagree, the code wins.

## One codebase

- The same `software/` files run on both brains. `software/noknok_board.py` detects the board
  at every start (console pins, USB host type, reserved pins, BLE) - these are board facts, not
  settings.
- Only the pins differ, in `settings.toml`. Start from the board file:
  `software/boards/esp32s3_devkitc/settings.toml` (I2C bus A on IO8/IO9) or
  `software/boards/esp32s3_zero/settings.toml` (bus A on IO1/IO2). Same keys as the Pico file
  `software/settings.toml`, which explains each key. Bus B is optional (any two free IO pins).
- Pins the brain refuses for I2C: IO19/IO20 (USB) and IO43/IO44 (UART0 console).

## USB host (noknok LEDs, LEDs 16x)

- The S3's own USB port is the host for the noknok USB modules (`NOKNOK_USB_DP = "IO20"`,
  `NOKNOK_USB_DM = "IO19"`). `boot.py` makes it a host at power-up, so the brain then has **no
  CIRCUITPY drive and no USB console**. The console moves to UART0 (GPIO43 TX / GPIO44 RX,
  115200).
- Needs the brain image built on upstream CircuitPython with USB host on the S3 (merged upstream
  in adafruit/circuitpython#12026). Building, flashing and browser recovery:
  [tools/image/README.md](../tools/image/README.md), "ESP32-S3".

## Bluetooth LE setup

- The S3 has native BLE in CircuitPython, so in setup mode it offers BLE setup next to the
  hotspot (the phone stays on its own Wi-Fi). The Pico 2 W has no BLE in CircuitPython and uses
  the hotspot only. Protocol: [device-protocol.md](device-protocol.md) section 3.2.
- The customer chooses the route in the app; the brain lists what it offers in
  `hello.setup.routes` (DEV-324). `NOKNOK_HOTSPOT = 0` (tests) leaves BLE as the only route.
- `NOKNOK_BLE = 0` turns it off; `NOKNOK_BLE_POP` sets the setup code. The default code is
  public and not safe against an active attacker in range during setup (see the protocol page).

## Things to know before you build one

1. **Antenna.** With the DevKitC's PCB antenna the home router came in at -92 dBm and the link
   kept dropping; an external antenna gave about +28 dB (-64 dBm). An S3 brain needs a good
   antenna (or a U.FL connector) and care with placement inside the housing.
2. **CircuitPython 11 changes the S3's unique id.** CircuitPython 11 reports the S3's
   `microcontroller.cpu.uid` in a different byte order than 10.x. The short id in the setup name
   and the network name (`noknok-setup-XXXX`, `noknok-XXXX.local`) is taken from it, so an S3
   brain shows a **different short id after a CircuitPython 10 -> 11 upgrade**. The app takes
   the full device id from `hello`, not from the advertised name.
3. **Use CircuitPython 11 for BLE.** On 10.3.x a soft reload after a BLE service was created
   hard-faults the S3 (fixed upstream in 11.0.0-alpha.2). Never disable the BLE adapter in code;
   that also hard-faults.
4. **I2C bench probes.** An empty write (`i2c.writeto(addr, b"")`) never ACKs on the S3, and
   `i2c.scan()` covers 0x08-0x77 only, so modules waiting at 0x7F or parked at 0x7E do not show.
   `noknok.py` does not depend on either.
5. **Power-cut behaviour is the same as on the Pico:** the running product survives power cuts;
   a cut during a write in setup can damage `/data` (everything outside it survives and the
   brain keeps booting).
