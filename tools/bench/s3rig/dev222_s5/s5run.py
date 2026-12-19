# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
# DEV-222 S5 test driver (throwaway spike): ESP32-S3-Zero, two CP slots + ESP-IDF rollback.
# Needs the S5 test build (dualbank.confirm/info/_cuttest). Console = CH340 UART on COM30.
#   python s5run.py info
#   python s5run.py stream IMAGE [--stop-at BYTES]   stream an app image into the other slot via dualbank.flash
#   python s5run.py switch                           dualbank.switch() (validates the image, writes otadata)
#   python s5run.py reset                            microcontroller.reset(), wait for boot, info
#   python s5run.py confirm
#   python s5run.py hangwdt SECONDS                  arm the CP watchdog (RESET) and hang without feeding it
#   python s5run.py cut MS MODE                      RTC-watchdog reset MS after starting a switch (MODE 0 = one switch,
#                                                    MODE 1 = toggle loop), then wait for boot and record the result
# Every step appends a JSON line to s5_results.jsonl.
import base64, json, sys, time
import zs

LOG = "s5_results.jsonl"
ST = {0: "NEW", 1: "PENDING_VERIFY", 2: "VALID", 3: "INVALID", 4: "ABORTED", -1: "UNDEF"}


def rec(**kw):
    kw["t"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    with open(LOG, "a") as f:
        f.write(json.dumps(kw) + "\n")
    print(json.dumps(kw))


def fmt(p):
    return None if p is None else "%s:%s:%s" % (p[0], p[1], ST.get(p[2], p[2]))


def info_raw(s):
    out, err = zs.raw_exec(s, "import dualbank,microcontroller\nprint(repr(dualbank.info()));print(microcontroller.cpu.reset_reason)")
    if err:
        raise RuntimeError(err)
    lines = out.strip().splitlines()
    t = eval(lines[0])
    return {"running": fmt(t[0]), "boot": fmt(t[1]), "last_invalid": fmt(t[2]),
            "ota_0": fmt(t[3]), "ota_1": fmt(t[4]), "reset_reason": lines[1].split(".")[-1]}


def wait_boot(s, secs=25):
    """Collect console output after a reset until CP is up; return (bootlog, info)."""
    buf = zs.read_for(s, secs, b"Press any key to enter the REPL")
    if b"Press any key" not in buf:
        buf += zs.read_for(s, 5)
    zs.raw_enter(s)
    return buf.decode(errors="replace"), info_raw(s)


def bootlines(log):
    keep = [l.strip() for l in log.splitlines()
            if l.startswith(("rst:", "ESP-ROM", "boot:")) or "partition" in l.lower() or "ota" in l.lower()
            or "rollback" in l.lower() or "E (" in l or "W (" in l]
    return keep[:12]


def main():
    cmd = sys.argv[1]
    with zs.opn() as s:
        if cmd == "info":
            zs.raw_enter(s)
            i = info_raw(s)
            out, _ = zs.raw_exec(s, "import os\nv=os.statvfs('/');print(v[0]*v[2]//1024, v[0]*v[3]//1024)")
            i["fs_total_free_kb"] = out.strip()
            rec(step="info", **i)
        elif cmd == "stream":
            img = open(sys.argv[2], "rb").read()
            stop = int(sys.argv[4]) if len(sys.argv) > 4 and sys.argv[3] == "--stop-at" else len(img)
            zs.raw_enter(s)
            zs.raw_exec(s, "import dualbank, binascii\nA=binascii.a2b_base64")
            t0 = time.time()
            CH = 4096
            err = None
            for o in range(0, min(stop, len(img)), CH):
                c = base64.b64encode(img[o:o + CH]).decode()
                out, e = zs.raw_exec(s, "dualbank.flash(A('%s'),offset=%d)" % (c, o), timeout=20)
                if e:
                    err = "at %d: %s" % (o, e.strip().splitlines()[-1])
                    break
                if o % (CH * 64) == 0:
                    print("  %d/%d" % (o, len(img)), flush=True)
            rec(step="stream", image=sys.argv[2], bytes=min(stop, len(img)), secs=round(time.time() - t0), error=err)
        elif cmd == "switch":
            zs.raw_enter(s)
            out, e = zs.raw_exec(s, "import dualbank,time\nt=time.monotonic_ns()\ndualbank.switch()\nprint((time.monotonic_ns()-t)//1000)", timeout=30)
            i = info_raw(s)
            rec(step="switch", us=out.strip() or None, error=(e.strip().splitlines()[-1] if e else None), **i)
        elif cmd == "reset":
            zs.raw_enter(s)
            s.write(b"import microcontroller\nmicrocontroller.reset()\x04")
            log, i = wait_boot(s)
            rec(step="reset", bootlog=bootlines(log), **i)
        elif cmd == "confirm":
            zs.raw_enter(s)
            out, e = zs.raw_exec(s, "import dualbank\nprint(dualbank.confirm())")
            i = info_raw(s)
            rec(step="confirm", rc=out.strip(), error=e or None, **i)
        elif cmd == "hangwdt":
            zs.raw_enter(s)
            s.write(("from microcontroller import watchdog as w\nfrom watchdog import WatchDogMode\n"
                     "w.timeout=%s\nw.mode=WatchDogMode.RESET\nwhile True:\n pass\n\x04" % sys.argv[2]).encode())
            log, i = wait_boot(s, float(sys.argv[2]) + 25)
            rec(step="hangwdt", secs=sys.argv[2], bootlog=bootlines(log), **i)
        elif cmd == "cut":
            ms, mode = int(sys.argv[2]), int(sys.argv[3])
            zs.raw_enter(s)
            before = info_raw(s)
            s.write(("import dualbank\ndualbank._cuttest(%d,%d)\n\x04" % (ms, mode)).encode())
            try:
                log, i = wait_boot(s, 30)
                ok = True
            except Exception as ex:
                log, i, ok = "", {"error": str(ex)}, False
            rec(step="cut", ms=ms, mode=mode, before_running=before["running"], booted=ok,
                bootlog=bootlines(log), **i)
        else:
            raise SystemExit("unknown step")


if __name__ == "__main__":
    main()
