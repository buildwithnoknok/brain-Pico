# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# dev317_probe.py - DEV-317, Pico side, READ-ONLY. Who answers on the brain's I2C buses after a failure.
# Writes nothing to any module and nothing to the Pico's flash. (pico.py run dev317_probe.py 30)
import busio
import noknok

for name, sda, scl, _ in noknok.i2c_bus_pins():
    try:
        i2c = busio.I2C(scl, sda, frequency=100000)
    except Exception as e:
        print("P17 bus %s open error %r" % (name, e))
        continue
    while not i2c.try_lock():
        pass
    try:
        found = ["0x%02X" % a for a in i2c.scan()]
    finally:
        i2c.unlock()
    print("P17 bus %s scan: %s" % (name, " ".join(found) or "(nothing)"))
    print("P17 bus %s X035 at 0x7E (bootloader): %s, 0x7F (staging): %s" %
          (name, "0x7E" in found and "yes" or "no", "0x7F" in found and "yes" or "no"))
    i2c.deinit()
