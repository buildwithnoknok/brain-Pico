# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
from noknok import Conductor
c = Conductor()
c.enumerate()
h = [m for m in c.modules if type(m).__name__ == "NoknokPicoHub"] if hasattr(c, "modules") else []
if not h:
    h = getattr(c, "picohub", [])
print("hub list", h)
if h:
    s = (h[0] if isinstance(h, list) else h).status()
    for k in sorted(s): print(" ", k, s[k])
