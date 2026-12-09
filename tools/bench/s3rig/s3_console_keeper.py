#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# s3_console_keeper.py - DEV-350: open the DevKit's on-board CH340 console ONCE and share it through a pty,
# so that opening the console (pico.py, s3_console.py, flow_runner) never resets the S3.
#
#   s3_console_keeper.py [--device /dev/serial/by-path/...] [--link ~/s3rig/console]
#
# WHY. On an ESP32-S3 DevKitC the CH340's DTR/RTS drive EN and IO0 (auto-reset circuit). The Linux ch341 driver
# raises DTR AND RTS on EVERY open (and on every baud change from B0): on this board DTR=1/RTS=1 holds the S3 in
# reset until a program lowers them again. Whatever the program does afterwards (pyserial dtr=False, rts=False in
# either order, stty -hupcl, an O_NONBLOCK raw open) the pulse has already happened: measured 9 Dec 2026, 19 of 20
# opens reset the S3 (rst:0x1 banner on the console). There is no host setting that avoids it. The only way to
# "open without a reset" is to never open it again: this keeper holds the CH340 open all the time (lowering RTS
# first, then DTR, which boots the S3 once) and gives every client a pty (`--link`). Opening a pty has no modem
# lines, so clients can open and close as often as they like.
#
# It also survives power cuts: the CH340 on the DevKit vanishes when the board loses power (the S3Power plug) and
# comes back with it. The keeper waits for the device node, reopens, and releases the lines again (one extra
# reset right after power-on, while the S3 is still booting: harmless). The pty and its link stay put meanwhile.
# While the CH340 is gone, bytes written to the pty are dropped.
#
# A second pty, `<link>-log` (~/s3rig/console-log), gets a copy of everything the S3 prints: listeners (s3_console.py
# capture / wait, s3_cut.py) use it, so they never steal bytes from the REPL client on the first pty.
# Clients: point `port` in ~/.config/noknok/s3rig.json (and PICO_PORT / PICO_SERIAL of the rig profiles) at the
# link instead of the by-path name. Run it as a service: s3-console-keeper.service next to this file.
# Stdlib only (os, termios, select).
import argparse, errno, fcntl, os, select, struct, sys, termios, time

DEFAULT_DEVICE = None
DEFAULT_LINK = "~/s3rig/console"


def log(msg):
    print("%s keeper: %s" % (time.strftime("%H:%M:%S"), msg), flush=True)


def device_from_conf():
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from s3rig_conf import conf
    return conf().get("console_device") or ""


def raw_115200(fd):
    a = termios.tcgetattr(fd)
    a[0] = a[1] = a[3] = 0                                      # iflag, oflag, lflag: raw
    a[2] = (a[2] & ~(termios.CSIZE | termios.PARENB | termios.CSTOPB | termios.HUPCL | termios.CBAUD)) \
        | termios.CS8 | termios.CREAD | termios.CLOCAL | termios.B115200
    a[4] = a[5] = termios.B115200
    a[6][termios.VMIN], a[6][termios.VTIME] = 0, 0
    termios.tcsetattr(fd, termios.TCSANOW, a)


def release_lines(fd):
    """The kernel raised DTR+RTS (S3 held in reset). RTS first (DTR=1/RTS=0 only moves IO0), then DTR: the S3 boots."""
    for bit in (termios.TIOCM_RTS, termios.TIOCM_DTR):
        fcntl.ioctl(fd, termios.TIOCMBIC, struct.pack("I", bit))


def open_device(path):
    fd = os.open(path, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
    raw_115200(fd)
    release_lines(fd)
    return fd


def pump(dev_path, master, log_master=None):
    """Copy bytes between the CH340 and the pty master until the CH340 goes away. Returns when it did.
    Everything the S3 prints is copied to `log_master` too: a pty has ONE input queue, so two programs reading the
    same pty steal bytes from each other (seen 9 Dec: a `wait` listener and pico.py both lost characters)."""
    fd = open_device(dev_path)
    log("opened %s, lines released" % dev_path)
    try:
        while True:
            r, _, _ = select.select([fd, master] + ([log_master] if log_master is not None else []), [], [], 1.0)
            if not os.path.exists(dev_path):
                return
            if fd in r:
                data = os.read(fd, 4096)                        # raises OSError (EIO) when the device is unplugged
                if not data:
                    return
                for m in (master, log_master):
                    if m is None:
                        continue
                    try:
                        os.write(m, data)
                    except OSError:
                        pass                                    # nobody reads that pty (buffer full): drop
            if log_master is not None and log_master in r:
                try:
                    os.read(log_master, 4096)                   # the log pty is listen-only: input is discarded
                except OSError:
                    time.sleep(0.05)
            if master in r:
                try:
                    data = os.read(master, 4096)
                except OSError as e:
                    if e.errno in (errno.EIO, errno.EAGAIN):    # no client attached right now
                        time.sleep(0.05)
                        continue
                    raise
                if data:
                    try:
                        os.write(fd, data)
                    except BlockingIOError:
                        pass
    finally:
        try:
            os.close(fd)
        except OSError:
            pass


def make_pty(link):
    """A pty whose slave stays open (held here), raw, linked as `link`. Returns the master fd."""
    master, slave = os.openpty()
    a = termios.tcgetattr(slave)
    a[0] = a[1] = a[3] = 0
    a[2] = (a[2] & ~termios.CSIZE) | termios.CS8 | termios.CREAD | termios.CLOCAL
    termios.tcsetattr(slave, termios.TCSANOW, a)
    fcntl.fcntl(master, fcntl.F_SETFL, fcntl.fcntl(master, fcntl.F_GETFL) | os.O_NONBLOCK)
    _held.append(slave)                                         # keep the slave open: the pty never goes away
    tmp = link + ".tmp"
    if os.path.lexists(tmp):
        os.unlink(tmp)
    os.symlink(os.ttyname(slave), tmp)
    os.replace(tmp, link)
    return master


_held = []


def main():
    ap = argparse.ArgumentParser(description="DEV-350 S3 console keeper (one open of the CH340, clients use a pty)")
    ap.add_argument("--device", help="CH340 by-path name (default: console_device in s3rig.json)")
    ap.add_argument("--link", default=DEFAULT_LINK, help="symlink clients open (default %s)" % DEFAULT_LINK)
    ap.add_argument("--log-link", help="listen-only copy of the console output (default: <link>-log)")
    a = ap.parse_args()
    dev = a.device or os.environ.get("S3_CONSOLE_DEVICE") or device_from_conf()
    if not dev.startswith("/dev/"):
        sys.exit("no device: pass --device or set \"console_device\" (by-path name of the DevKit CH340) in s3rig.json")
    link = os.path.expanduser(a.link)
    log_link = os.path.expanduser(a.log_link) if a.log_link else link + "-log"
    master = make_pty(link)
    log_master = make_pty(log_link)
    log("clients: %s (REPL, read+write), %s (listen only); CH340: %s" % (link, log_link, dev))
    while True:
        if not os.path.exists(dev):
            time.sleep(0.5)
            continue
        time.sleep(0.3)                                         # let udev finish
        try:
            pump(dev, master, log_master)
        except OSError as e:
            log("device error: %s" % e)
        log("CH340 gone (power cut or unplugged), waiting")
        time.sleep(0.5)


if __name__ == "__main__":
    sys.exit(main())
