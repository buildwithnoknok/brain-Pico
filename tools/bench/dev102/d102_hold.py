# SPDX-License-Identifier: MIT
# d102_hold.py (DEV-102 bench, ON THE PICO): keep code.py from running for CFG["s"] seconds, then hard-reset
# the brain so the next fresh USB host sees whatever the module did meanwhile (DEV-45).
CFG = {}
import time, microcontroller
time.sleep(CFG.get("s", 20))
print("hard reset")
microcontroller.reset()
