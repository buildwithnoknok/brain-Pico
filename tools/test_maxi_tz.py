# SPDX-License-Identifier: MIT
# test_maxi_tz.py - DEV-73: check Smart Lamp Maxi's on-device summer-time rules
# against the tz database (zoneinfo). Host Python, any OS:
#   python -I tools/test_maxi_tz.py [path/to/smart_lamp_maxi.py]
# (default: the sibling poc clone, ../poc/scripts/smart_lamp_maxi.py). SKIPPED (exit 0)
# when that file or the tz database is missing (Windows Python has none: pip install tzdata).
# Loads only the pure helpers from the product script (everything above the
# "Behaviour tuning" banner), then compares utc_offset_s() with zoneinfo
# around every transition 2026-2030 and at random instants.
# DEV-294/DEV-328: the Pico's RTC runs on UTC, so the script gets a time module whose
# localtime/mktime ARE UTC (gmtime/timegm). It used to need TZ=UTC + time.tzset(),
# which Windows does not have; it also exited 0 on a failure.
import calendar, os, sys, time, random, types
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

HERE = os.path.dirname(os.path.abspath(__file__))
# poc DEV-364 (ADR-015): scripts/<name>.py is a one-line stub; the product source is scripts/src/<name>.py
_POC = os.path.join(HERE, "..", "..", "poc", "scripts")
script = sys.argv[1] if len(sys.argv) > 1 else next(
    (p for p in (os.path.join(_POC, "src", "smart_lamp_maxi.py"), os.path.join(_POC, "smart_lamp_maxi.py"))
     if os.path.exists(p)), os.path.join(_POC, "src", "smart_lamp_maxi.py"))
try:
    ZoneInfo("Europe/Zurich")
except Exception:                               # Windows Python ships no tz database
    print("SKIPPED: no tz database for zoneinfo (pip install tzdata, or run on Linux/the Pi)")
    sys.exit(0)
if not os.path.exists(script):
    print("SKIPPED: %s not found (clone poc next to brain-Pico, or pass the path)" % script)
    sys.exit(0)
src = open(script, encoding="utf-8").read()
src = src.split("# ── Behaviour tuning")[0].replace(
    "from noknok import Conductor, BLACK, WHITE, GREY, DARK_GREY, LANDSCAPE", "")

utc_time = types.ModuleType("time")            # the Pico: RTC on UTC
for k in dir(time):
    if not k.startswith("__"):
        setattr(utc_time, k, getattr(time, k))
utc_time.localtime = time.gmtime
utc_time.mktime = lambda t: calendar.timegm(tuple(t)[:6] + (0, 0, 0))
ns = {}
real_time, sys.modules["time"] = sys.modules["time"], utc_time
try:
    exec(src, ns)                               # the script's `import time` gets utc_time
finally:
    sys.modules["time"] = real_time

IANA = {"utc": "UTC", "uk": "Europe/London", "cet": "Europe/Zurich",
        "eet": "Europe/Helsinki", "us_e": "America/New_York",
        "us_c": "America/Chicago", "us_m": "America/Denver",
        "us_p": "America/Los_Angeles", "jp": "Asia/Tokyo"}

def ref(t, zone):
    return int(datetime.fromtimestamp(t, timezone.utc)
               .astimezone(ZoneInfo(IANA[zone])).utcoffset().total_seconds())

fails = checks = 0
start, end = int(datetime(2026, 1, 1, tzinfo=timezone.utc).timestamp()), \
             int(datetime(2031, 1, 1, tzinfo=timezone.utc).timestamp())
points = list(range(start, end, 3600))                 # every hour for 5 years
random.seed(73)
points += [random.randrange(start, end) for _ in range(20000)]
for zone in IANA:
    for t in points:
        checks += 1
        a, b = ns["utc_offset_s"](t, zone), ref(t, zone)
        if a != b:
            fails += 1
            if fails <= 10:
                print("FAIL", zone, datetime.fromtimestamp(t, timezone.utc), a, b)
print("hhmm:", ns["fmt_hhmm"](7 * 60 + 5), ns["parse_hhmm"]("23:59"), ns["parse_hhmm"]("bad"))
print("%d checks, %d failures -> %s" % (checks, fails, "PASS" if fails == 0 else "FAIL"))
sys.exit(1 if fails else 0)
