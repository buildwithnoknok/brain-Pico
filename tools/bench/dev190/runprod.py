# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
# DEV-190: run the installed product with a full traceback (code.py logs only the type).
import time, traceback
from noknok import Conductor
c0 = Conductor(); c0.enumerate()
h = c0.picohub; h = h[0] if isinstance(h, list) else h
h.cycle_rail("usb", ms=500); time.sleep(2)
del c0
t0 = time.monotonic()
try:
    exec(open("/data/product.py").read(), {"__name__": "__main__"})
except BaseException as ex:
    print("PRODUCT ENDED after %.1f s:" % (time.monotonic() - t0), repr(ex))
    traceback.print_exception(ex)
