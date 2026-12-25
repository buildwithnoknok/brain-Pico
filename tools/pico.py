#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) noknok
#
# pico.py — drive a CircuitPython Pico from the Pi4 bench host over its USB serial
# REPL, so bench scripts can be run and files pushed without Thonny or a PC.
#
#   pico.py run  <local.py> [secs]    run a script on the Pico, stream its output
#                                     (secs = wait limit, default 120; soaks pass more)
#   pico.py exec "<python>"           run a one-liner / snippet
#   pico.py put  <local> [<remote>]   copy a file onto the Pico's filesystem
#   pico.py ls   [<dir>]              list the Pico's filesystem
#   pico.py reset                     soft-reboot (Ctrl-D) so code.py runs again
#   pico.py serial                    print the board's name (for shell scripts)
#
# Uses CircuitPython's raw-REPL mode (the same protocol Thonny/mpremote use):
#   Ctrl-C  interrupt whatever is running (code.py)
#   Ctrl-A  enter raw REPL          -> device prints "raw REPL; CTRL-B to exit\r\n>"
#   <code> + Ctrl-D  execute        -> "OK", stdout, \x04, stderr, \x04, ">"
#   Ctrl-B  back to the friendly REPL
#
# Files are written THROUGH the REPL (device-side open/write), not via the
# CIRCUITPY mass-storage mount. Since DEV-18 boot.py hides the drive and leaves
# the filesystem read-only to the program, so `put` opens its own write window:
# remount rw -> write <name>.tmp -> rename over the target -> sync -> remount ro
# (same atomic pattern as noknok.write_atomic, and the old file survives a power
# cut mid-transfer). If the drive is visible (settings.toml NOKNOK_USB_DRIVE = 1)
# the remount is refused and the write fails — copy over the mount instead.
# REPL-side writes also don't trigger CircuitPython's auto-reload, so pushing a
# helper module won't reboot the board.
#
# Port: the by-id path is stable across re-enumeration; ttyACM numbering is not
# (the WCH-LinkE also exposes a CDC port and grabs ttyACM0 if it enumerates first).

import os, sys, time, glob, signal, serial

# WHICH BOARD (DEV-442, the one rule for every bench script: use brain_port()/ports() below):
# PICO_SERIAL=<serial> names it. Without a name there must be exactly one Pico: with two, stop, never guess.
# The first board picked is remembered in PICO_SERIAL, so a script (and the pico.py calls it makes) never
# moves to another Pico while its own is resetting.
# PICO_PORT=<path> (or PICO_SERIAL=/<absolute path>) uses that port as is: ESP32-S3 brain on a UART adapter, or the
# S3 rig's console keeper pty link (DEV-350, e.g. /home/agents/s3rig/console).
PORT_DIR  = '/dev/serial/by-id/'
BAUD      = 115200

CTRL_A, CTRL_B, CTRL_C, CTRL_D = b'\x01', b'\x02', b'\x03', b'\x04'


def _ambiguous(hits, pattern):
    msg = '%d boards match %s:\n  %s\nName yours with PICO_SERIAL=<serial>' % (len(hits), pattern, '\n  '.join(hits))
    # Printed as well: Python ends a background thread on SystemExit without saying anything.
    print(msg, file=sys.stderr, flush=True)
    sys.exit(2)


def brain_port(any_device=False):
    """The brain's console port, or None while it is not there. Never guesses between two boards.
    any_device=True: match PICO_SERIAL against every serial device (a brain on a USB-UART adapter)."""
    # DEV-326: a board on a USB-UART adapter (ESP32-S3 brain, UART0 console) has no Pico by-id name.
    # PICO_PORT=/dev/serial/by-id/... (or PICO_SERIAL given as a full /dev/ path, so rig profiles of
    # the app-flow runner work unchanged) names the port directly.
    name = os.environ.get('PICO_SERIAL', '')
    direct = os.environ.get('PICO_PORT') or (name if name.startswith('/') else '')
    if direct:
        return direct if os.path.exists(direct) else None
    if any_device and not name:
        sys.exit('name the board: PICO_SERIAL=<serial>')
    pattern = PORT_DIR + ('*%s*' % name if any_device else 'usb-Raspberry_Pi_Pico*%s-if00' % name)
    hits = sorted(glob.glob(pattern))
    if any_device:
        hits = [h for h in hits if '-if00' in h] or hits     # one board may list a second interface
    if len(hits) > 1:
        _ambiguous(hits, pattern)
    if not hits:
        return None
    if not name:
        # usb-Raspberry_Pi_Pico_2_W_<serial>-if00: remember the serial, not the path (the model part can change)
        os.environ['PICO_SERIAL'] = hits[0].rsplit('-if', 1)[0].rsplit('_', 1)[-1]
    return hits[0]


def ports(any_device=False):
    """brain_port() as a list ([] or one port), the drop-in for glob.glob() in the bench scripts."""
    p = brain_port(any_device)
    return [p] if p else []


def find_port():
    """The brain's console port; stops with a message when it is not there."""
    p = brain_port()
    if not p:
        sys.exit('no Pico serial port found (PICO_SERIAL=%r, PICO_PORT=%r) - is it plugged into the Pi?'
                 % (os.environ.get('PICO_SERIAL', ''), os.environ.get('PICO_PORT', '')))
    return p


class Pico:
    def __init__(self, port=None, timeout=1.0):
        port = port or find_port()
        if 'ttyUSB' in os.path.realpath(port):
            # DEV-326: a USB-UART bridge (CH340/CP210x) on an ESP32 DevKit drives EN and IO0 through
            # DTR/RTS (auto-reset circuit). pyserial asserts both on open, which holds the board in
            # reset: the port reads nothing at all. Open with both released. Native USB CDC ports
            # (ttyACM, the Pico) keep the default: CircuitPython uses DTR there to see a console.
            self.ser = serial.Serial(None, BAUD, timeout=timeout)
            self.ser.port = port
            self.ser.dtr = False
            self.ser.rts = False
            self.ser.open()
        else:
            self.ser = serial.Serial(port, BAUD, timeout=timeout)

    # ── low level ──────────────────────────────────────────────────────────
    def _read_until(self, marker, timeout=10.0, echo=False):
        """Read until `marker` appears. Returns bytes before the marker."""
        buf = b''
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            b = self.ser.read(1)
            if not b:
                continue
            buf += b
            if echo:
                sys.stdout.write(b.decode('utf-8', 'replace'))
                sys.stdout.flush()
            if buf.endswith(marker):
                return buf[:-len(marker)]
        raise TimeoutError('timed out waiting for %r; got %r' % (marker, buf[-200:]))

    def enter_raw(self):
        """Interrupt code.py and drop into raw REPL.

        Order matters: after Ctrl-C CircuitPython tears down code.py and prints
        its banner + '>>> ' — that takes a moment, and if Ctrl-A goes out before
        the prompt is back, the banner lands where the raw-REPL reply should be.
        So: Ctrl-B (in case a previous session left us in raw mode), Ctrl-C,
        wait for '>>> ', THEN Ctrl-A and wait for the raw-REPL banner."""
        self.ser.reset_input_buffer()
        self.ser.write(CTRL_B + CTRL_C + CTRL_C)
        try:
            self._read_until(b'>>> ', timeout=3.0)
        except TimeoutError as e:
            # DEV-173: a previous pico.py killed mid-run leaves the board in the RAW
            # REPL (prints 'raw REPL; CTRL-B to exit' / '>', never '>>> '). Ctrl-B
            # leaves it; send it again and accept the friendly prompt.
            seen = str(e)
            if 'raw REPL' in seen or seen.rstrip("'\")").endswith('>'):
                self.ser.write(CTRL_B)
                self._read_until(b'>>> ', timeout=5.0)
            else:
                # code.py had already finished ("Code done running ... Press any
                # key to enter the REPL") — typical right after a reset. Ctrl-C is
                # not "a key" there; a carriage return is. Then the prompt appears.
                self.ser.write(b'\r')
                self._read_until(b'>>> ', timeout=8.0)
        self.ser.write(CTRL_A)
        self._read_until(b'raw REPL; CTRL-B to exit\r\n>', timeout=5.0)

    def exit_raw(self):
        self.ser.write(CTRL_B)
        time.sleep(0.1)

    def exec_raw(self, code, echo=True, timeout=120.0):
        """Execute `code` in raw REPL. Streams stdout if echo. Returns (stdout, stderr)."""
        if isinstance(code, str):
            code = code.encode('utf-8')
        self.ser.write(code + CTRL_D)
        self._read_until(b'OK', timeout=5.0)
        out = self._read_until(b'\x04', timeout=timeout, echo=echo)
        err = self._read_until(b'\x04', timeout=5.0)
        self._read_until(b'>', timeout=5.0)
        if err:
            sys.stdout.write(err.decode('utf-8', 'replace'))
            sys.stdout.flush()
        return out, err

    # ── commands ───────────────────────────────────────────────────────────
    def run(self, path, timeout=120.0):
        """Run a script; `timeout` (s) bounds how long we wait for it to finish.
        Long bench runs (soaks) pass a larger value: ./pico.py run f.py 4500"""
        with open(path, 'rb') as f:
            code = f.read()
        self.enter_raw()
        try:
            out, err = self.exec_raw(code, echo=True, timeout=float(timeout))
        finally:
            self.exit_raw()
        return 1 if err else 0

    def exec(self, snippet):
        self.enter_raw()
        try:
            out, err = self.exec_raw(snippet, echo=True)
        finally:
            self.exit_raw()
        return 1 if err else 0

    def put(self, local, remote=None):
        remote = remote or local.split('/')[-1]
        with open(local, 'rb') as f:
            data = f.read()
        tmp = remote + '.tmp'
        self.enter_raw()
        try:
            # Open the write window (DEV-18). A refused remount (drive visible
            # to a PC) is reported by the open() below as a read-only error —
            # unless an old rw-remounting boot.py made the FS writable anyway,
            # in which case we must NOT flip it read-only afterwards (that
            # would break every following put until a hard reset): only undo
            # a remount we actually did.
            self.exec_raw("import os, storage\n"
                          "_rw = False\n"
                          "try:\n"
                          "    if storage.getmount('/').readonly:\n"
                          "        storage.remount('/', readonly=False); _rw = True\n"
                          "except Exception as e:\n import supervisor; print('remount:', e, '(a hard reset hides the drive again; safe mode:', supervisor.runtime.safe_mode_reason, 'usb:', supervisor.runtime.usb_connected, ')')\n", echo=True)
            # parent directories (lib/adafruit_httpserver/...) — create if missing
            parts = remote.strip('/').split('/')[:-1]
            for i in range(len(parts)):
                self.exec_raw("try: os.mkdir(%r)\nexcept OSError: pass\n"
                              % ('/' + '/'.join(parts[:i + 1])), echo=False)
            _, err = self.exec_raw("f = open(%r, 'wb')" % tmp, echo=True)
            if err:
                return 1
            for i in range(0, len(data), 512):
                self.exec_raw("f.write(%r)" % data[i:i + 512], echo=False)
            _, err = self.exec_raw(
                "f.close(); os.sync(); os.rename(%r, %r); os.sync()\n"
                "print('wrote', %d, 'bytes to', %r)" % (tmp, remote, len(data), remote),
                echo=True)
        finally:
            self.exec_raw("try:\n"
                          "    if _rw: storage.remount('/', readonly=True)\n"
                          "except Exception: pass\n", echo=False)
            self.exit_raw()
        return 1 if err else 0

    def ls(self, d='/'):
        return self.exec("import os\nfor n in sorted(os.listdir(%r)): print(n)" % d)

    def get(self, remote, local=None):
        """Copy a file FROM the Pico (base64 over the REPL). Read-only, so it
        is safe on a damaged filesystem — used to rescue lib/ on 15 Sep 2026."""
        import base64, os
        local = local or remote.split('/')[-1]
        self.enter_raw()
        try:
            out, err = self.exec_raw(
                "import binascii\n"
                "with open(%r, 'rb') as f:\n"
                "    while True:\n"
                "        b = f.read(3000)\n"
                "        if not b: break\n"
                "        print(binascii.b2a_base64(b).decode().strip())\n" % remote,
                echo=False)
        finally:
            self.exit_raw()
        if err:
            return 1
        data = b''.join(base64.b64decode(line) for line in out.split(b'\n') if line.strip())
        d = os.path.dirname(local)
        if d:
            os.makedirs(d, exist_ok=True)
        with open(local, 'wb') as f:
            f.write(data)
        print('got', len(data), 'bytes from', remote, '->', local)
        return 0

    def get_tree(self, remote_dir, local_dir):
        """Recursively copy a directory from the Pico."""
        import os
        self.enter_raw()
        try:
            out, _ = self.exec_raw(
                "import os\n"
                "def walk(d):\n"
                "    for n in sorted(os.listdir(d)):\n"
                "        p = d + '/' + n\n"
                "        if os.stat(p)[0] & 0x4000: walk(p)\n"
                "        else: print(p)\n"
                "walk(%r)\n" % remote_dir, echo=False)
        finally:
            self.exit_raw()
        rc = 0
        for p in out.decode().split('\n'):
            p = p.strip()
            if not p:
                continue
            rel = p[len(remote_dir):].lstrip('/')
            rc |= self.get(p, os.path.join(local_dir, rel))
        return rc

    def reset(self):
        self.ser.write(CTRL_B + CTRL_C + CTRL_C)   # Ctrl-B: leave a raw REPL left by a killed run (DEV-173)
        time.sleep(0.2)
        self.ser.write(CTRL_D)       # soft reboot -> code.py runs again
        print('soft reboot sent')
        return 0


def main(argv):
    if len(argv) < 2:
        print(__doc__ or 'usage: pico.py run|exec|put|ls|reset ...')
        return 2
    cmd, args = argv[1], argv[2:]
    if cmd == 'serial':
        # For shell scripts: PICO_SERIAL=$(python3 pico.py serial) || exit 2. Prints the board's name, or
        # nothing when no Pico is there (a power-cycle script must still run then). Exit 2 with two Picos.
        ports()
        print(os.environ.get('PICO_SERIAL', ''))
        return 0
    p = Pico()

    def _leave_raw(signum, frame):
        # DEV-173: `timeout N pico.py ...` kills us with SIGTERM mid-run. Without this the
        # board stays in the raw REPL (silent, no '>>>') and the next session times out.
        try:
            p.ser.write(CTRL_C + CTRL_B)
            p.ser.flush()
        except Exception:
            pass
        os._exit(128 + signum)
    signal.signal(signal.SIGTERM, _leave_raw)
    signal.signal(signal.SIGINT, _leave_raw)
    if cmd == 'run':   return p.run(*args)
    if cmd == 'exec':  return p.exec(args[0])
    if cmd == 'put':   return p.put(*args)
    if cmd == 'ls':    return p.ls(*args)
    if cmd == 'get':   return p.get(*args)
    if cmd == 'gettree': return p.get_tree(*args)
    if cmd == 'reset': return p.reset()
    print('unknown command', cmd)
    return 2


if __name__ == '__main__':
    sys.exit(main(sys.argv))
