# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# noknok_install.py - DEV-120: install a product's files on the brain (product.py plus helper
# modules and data files from the manifest's files[]), power-cut safe.
#
# How it works
#   - Two slot folders, /data/p0 and /data/p1. An install downloads every file into the slot
#     that is NOT in use, checks each one (size, sha256, compile check for .py, header for
#     .mpy), and only then flips ONE Store key ("pslot") to the new slot. The Store writes
#     atomically, so after a power cut the brain runs the complete old product or the
#     complete new one, never a mix. A failed required file throws the new slot away.
#   - The record {"n": slot, "src": manifest_url, "fp": fingerprint} ties the
#     slot to the product in the saved credentials: a slot whose src is not the product in
#     wifi.json is not run (a new setup, a factory reset or a cut between the flip and the
#     credentials save then downloads the product the credentials name).
#   - DEV-473: a power cut during any save can empty the whole Store of a Pico. So the record is
#     also in the slot folder itself (KEPT), written at an install only, after the files are checked
#     and before the Store flips. kept() gives it back, and only when every file still matches.
#   - DEV-512: a cut can also damage the slot folder itself. The next install puts such a folder aside
#     (/data/bad0, bad1 ...) and makes a new one; before, every later install failed.
#   - DEV-365 (ADR-015, level I2): every files[] entry must have size and sha256, also from a
#     maker's own source. An entry without them is refused before any file is downloaded. A
#     product set up long ago with a script_url only keeps running from /data/product.py.
#   - DEV-367: "boards" in the record = the fixed addresses of the manifest's third-party boards
#     ({"30": "soldered_pir"}). noknok_thirdparty.attach() names a board without an ID from it.
#   - Only reviewed sources (D1, decided 4 Dec 2026): raw files of the public poc repo's main
#     branch. A maker testing on their own brain adds their source in settings.toml
#     (NOKNOK_DEV_SOURCES, comma separated https prefixes); that needs USB access to the
#     brain, which is full control anyway.
#   - File names that could shadow brain code (noknok*, adafruit_*, code, boot, a built-in or
#     a library on the drive) are refused: the slot folder sits first on sys.path while the
#     product runs.
#
# Setup / boot time only (filesystem writes, DEV-18 / ADR-003), always before a Conductor
# exists (DEV-32). Imported only where an install or a source check happens.

import os
import noknok as nk

__version__ = "1.8.0"   # 1.8.0 = DEV-512: a damaged slot folder is put aside instead of blocking every install; 1.7.1 = DEV-59: the switch for signatures is noknok.signed_only(); 1.7.0 = DEV-473: second copy of the record, in the slot folder; 1.6.3 = DEV-470: product_path() removed, nothing used it; 1.6.2 = DEV-443: drive_damaged(); 1.6.1 = DEV-437: checksum of the installed files, a broken drive is named

SLOT_KEY = "pslot"
SLOTS = (nk.DATA_DIR + "/p0", nk.DATA_DIR + "/p1")
PRODUCT = "product.py"
KEPT = "noknok_slot.json"       # DEV-473; no product file can have this name (_RESERVED, "noknok*")
MAX_FILES = 8
MAX_BOARDS = 8                  # fixed board addresses kept in the Store record (~22 bytes each)
MAX_TOTAL = 128 * 1024          # bytes over all files (the brain's flash and RAM, not a policy)
MAX_MANIFEST = 16 * 1024        # the biggest poc manifest is ~7 KB
CHUNK = 1024
POC_MAIN = "https://raw.githubusercontent.com/buildwithnoknok/poc/main/"
EXTS = ("py", "mpy", "json", "txt", "bmp", "bin")
_NAME_CHARS = "abcdefghijklmnopqrstuvwxyz0123456789_"
_RESERVED = ("code", "boot", "main", "safemode", "settings", "product")
_BUILTINS = ("os sys time gc json math random struct re array binascii hashlib collections "
             "board busio digitalio analogio pwmio microcontroller supervisor storage wifi "
             "socketpool ssl rtc usb usb_host usb_cdc usb_hid usb_midi neopixel_write displayio "
             "terminalio fontio bitmaptools vectorio asyncio select errno io audiocore "
             "audiobusio audiopwmio keypad rotaryio countio alarm ipaddress mdns espidf rp2pio "
             "zlib traceback micropython uctypes builtins").split()


class InstallError(Exception):
    """str() = the reason; .code = its short name when it has one (DEV-397)."""
    def __init__(self, text, code=None):
        super().__init__(text)
        self.code = code


# -- sources and names --------------------------------------------------------------------

def sources():
    """Trusted URL prefixes: poc main plus the bench/maker extras from settings.toml."""
    out = [POC_MAIN]
    try:
        extra = os.getenv("NOKNOK_DEV_SOURCES") or ""
    except Exception:
        extra = ""
    for s in str(extra).split(","):
        s = s.strip()
        if s.startswith("https://") and len(s) > 12:
            out.append(s)
    return out


def url_ok(url):
    """True if `url` is an https URL under a trusted prefix (no path tricks)."""
    if not isinstance(url, str) or ".." in url or "?" in url or "#" in url:
        return False
    for p in sources():
        if url.startswith(p) and len(url) > len(p):
            return True
    return False


def _shadow(stem):
    """True if a module called `stem` already exists for the brain (would be shadowed)."""
    import sys
    if stem in _BUILTINS or stem in sys.modules:
        return True
    try:                                          # DEV-225: the program is in the image, not on the drive
        import noknok_image
        if stem in noknok_image.MODULES:
            return True
    except ImportError:
        pass
    for base in ("/", "/lib/"):
        for suffix in (".py", ".mpy", ""):
            try:
                os.stat(base + stem + suffix)
                return True
            except OSError:
                pass
    return False


def dest_problem(dest):
    """None if `dest` is an allowed file name in a slot, else the reason (plain text)."""
    if not isinstance(dest, str) or not 4 <= len(dest) <= 32:
        return "bad file name"
    stem, dot, ext = dest.rpartition(".")
    if not dot or ext not in EXTS:
        return "file type not allowed (%s)" % ", ".join(EXTS)
    if not stem or stem[0] not in _NAME_CHARS[:26] or any(c not in _NAME_CHARS for c in stem):
        return "name must be lower-case letters, digits, _"
    if dest == PRODUCT:
        return None
    if stem in _RESERVED or stem.startswith("noknok") or stem.startswith("adafruit_"):
        return "name is reserved for the brain"
    if ext in ("py", "mpy") and _shadow(stem):
        return "name is already a module on the brain"
    return None


# -- plans: what to install ---------------------------------------------------------------

def manifest_boards(m):
    """DEV-367: {"30": "soldered_pir"} from the third-party entries with a fixed `address` in
    modules_required / modules_optional. A bad entry is left out: it never stops an install."""
    out = {}
    for k in ("modules_required", "modules_optional"):
        rows = m.get(k)
        for r in rows if isinstance(rows, list) else ():
            try:
                t, a = r["type"], int(r["address"], 16)
                if r.get("thirdparty") is True and isinstance(t, str) and len(t) <= 24 \
                        and 0x08 <= a <= 0x77 and len(out) < MAX_BOARDS:
                    out["%02x" % a] = t
            except (KeyError, TypeError, ValueError, AttributeError):
                pass
    return out


def manifest_optional(m):
    """DEV-389: the types the product can do without: in modules_optional and not also required.
    A bad entry is left out."""
    def types(k):
        rows = m.get(k)
        return {r["type"] for r in (rows if isinstance(rows, list) else ())
                if isinstance(r, dict) and isinstance(r.get("type"), str) and len(r["type"]) <= 24}
    return sorted(types("modules_optional") - types("modules_required"))[:MAX_BOARDS]


def release_problem(need, src=None):
    """DEV-395: None, or (code, text) when this brain's noknok release does not fit the manifest's
    `noknok` field. A manifest from a maker's own source (NOKNOK_DEV_SOURCES) is not checked: on
    the bench a product may need parts that are not released yet."""
    if need is None or (isinstance(src, str) and not src.startswith(POC_MAIN)):
        return None
    import noknok_release as nr
    return nr.product_problem(need, nr.installed())


def _signed_only(src):
    """noknok_signed when a manifest from `src` must be signed on this brain, else None (DEV-397)."""
    if not nk.signed_only() or (isinstance(src, str) and not src.startswith(POC_MAIN)):
        return None                              # off, or a maker's own source
    import noknok_signed
    return noknok_signed


def _version(v):
    try:
        return tuple(int(x) for x in v.split("."))
    except (AttributeError, ValueError):
        return None


def _check_not_older(pid, ver, src):
    """DEV-397: an old signed version of the installed product is refused (it may have a known
    fault). A factory reset forgets the installed version."""
    rec = record() or {}
    if not pid or rec.get("id") != pid or not _signed_only(src):
        return
    have, new = _version(rec.get("ver")), _version(ver)
    if have and (new is None or new < have):
        raise InstallError("version %s is older than the installed %s" % (ver, rec["ver"]), "version_old")


def plan_manifest(m, src=None):
    """The install plan from a product manifest's files[]. Raises InstallError. The product.py
    entry also carries the manifest's fixed board addresses ("boards", DEV-367). `src` = the
    manifest's URL. DEV-395: refused when the product needs another noknok release."""
    bad = release_problem(m.get("noknok") if isinstance(m, dict) else None, src)
    if bad:
        raise InstallError(bad[1], bad[0])
    pid, ver = m.get("id") if isinstance(m, dict) else None, m.get("version") if isinstance(m, dict) else None
    _check_not_older(pid, ver, src)
    files = m.get("files") if isinstance(m, dict) else None
    if not isinstance(files, list) or not files:
        raise InstallError("manifest has no files")
    if len(files) > MAX_FILES:
        raise InstallError("more than %d files" % MAX_FILES)
    out, seen, total = [], set(), 0
    for f in files:
        if not isinstance(f, dict):
            raise InstallError("bad files[] entry")
        dest, url = f.get("dest"), f.get("url")
        why = dest_problem(dest)
        if why:
            raise InstallError("%s: %s" % (dest, why))
        if dest in seen:
            raise InstallError("%s twice" % dest)
        seen.add(dest)
        if not url_ok(url):
            raise InstallError("%s: source not allowed" % dest)
        size, sha = f.get("size"), f.get("sha256")
        for k, v in (("size", size), ("sha256", sha)):     # DEV-365: both are required
            if v is None:
                raise InstallError("%s: no %s in the manifest" % (dest, k))
        if not isinstance(size, int) or isinstance(size, bool) or size < 0:
            raise InstallError("%s: bad size" % dest)
        if not isinstance(sha, str) or len(sha) != 64:
            raise InstallError("%s: bad sha256" % dest)
        total += size
        out.append({"dest": dest, "url": url, "size": size, "sha256": sha,
                    "required": True if dest == PRODUCT else f.get("required", True) is not False})
    if PRODUCT not in seen:
        raise InstallError("manifest has no product.py")
    if total > MAX_TOTAL:
        raise InstallError("files are %d bytes, the limit is %d" % (total, MAX_TOTAL))
    boards = manifest_boards(m)
    if boards:
        for e in out:
            if e["dest"] == PRODUCT:
                e["boards"] = boards
    opt = manifest_optional(m)
    for e in out:
        if e["dest"] == PRODUCT:
            if opt:
                e["opt"] = opt
            if isinstance(pid, str) and _version(ver):
                e["id"], e["ver"] = pid[:48], ver       # for _check_not_older()
    return out


def _sha256():
    """A SHA-256 hash object. DEV-336: CircuitPython's hashlib has only new() (10.3.1 on the
    Pico 2 W: dir(hashlib) == ['new']), no hashlib.sha256; new("sha256") also works on CPython."""
    import hashlib
    return hashlib.new("sha256")


def fingerprint(plan):
    """Short id of a plan's file set (names + hashes): what the parked re-fetch compares."""
    h = _sha256()
    for e in sorted(plan, key=lambda e: e["dest"]):
        h.update(("%s:%s:%s\n" % (e["dest"], e.get("sha256") or "", e["url"])).encode())
    return _hex(h.digest())[:16]


def _hex(b):
    return "".join("%02x" % x for x in b)


def deadline():
    """DEV-396: when one attempt must be over (time.monotonic). A socket may wait 30 s longer, so an
    attempt ends within 3 minutes."""
    import time
    return time.monotonic() + 140


def late(limit):
    import time
    return limit is not None and time.monotonic() > limit


def fetch_manifest(session, url, timeout=30, approve=None):
    """Download and parse a manifest (trusted sources only, at most MAX_MANIFEST bytes)."""
    import json
    import time
    end = time.monotonic() + 2 * timeout            # DEV-396: also a trickle ends
    if not url_ok(url):
        raise InstallError("source not allowed: %s" % url)
    resp = session.get(url, timeout=timeout)
    try:
        if resp.status_code != 200:
            raise InstallError("manifest HTTP %d" % resp.status_code)
        buf = bytearray()
        for chunk in resp.iter_content(chunk_size=CHUNK):
            buf.extend(chunk)
            if time.monotonic() > end:
                raise OSError("download too slow")
            if len(buf) > MAX_MANIFEST:
                raise InstallError("manifest larger than %d bytes" % MAX_MANIFEST)
    finally:
        try:
            resp.close()
        except Exception:
            pass
    ns = _signed_only(url)
    if ns is not None and not ns.approved(buf, approve):          # DEV-397: before the content is looked at
        try:
            ns.fetch_and_check(session, url, buf, "product")
        except ns.SignError as e:
            raise InstallError("the product is refused: %s (%s)" % (e.args[1], e.args[0]), e.args[0])
    try:
        return json.loads(bytes(buf).decode("utf-8"))
    except ValueError as e:
        raise InstallError("manifest is not JSON: %s" % e)


# -- the slots ----------------------------------------------------------------------------

def record():
    """The active slot record {"n", "src", "fp", maybe "boards"} or None (no slot install ever happened)."""
    v = nk.store().get(SLOT_KEY)
    return v if isinstance(v, dict) and v.get("n") in (0, 1) else None


DRIVE = "drive fault"            # start of the reason when the drive itself is broken or full (DEV-437)


LOW_KB, LOST_KB = 48, 8          # "full" by mistake: under 48 KB free although 8 KB belong to no file


def _in_use(bs):
    """Blocks that all files and folders need. ValueError: too many to count."""
    todo, n, left = [("", 0)], 0, 400
    while todo:                      # no recursion: small stack
        folder, depth = todo.pop()
        if depth > 40:               # a damaged folder that contains itself
            raise OSError(5, "folders without end")
        names = os.listdir(folder or "/")
        left -= 1 + len(names)
        if left < 0:
            raise ValueError
        n += 1 + sum(32 * (2 + len(x) // 13) for x in names) // bs
        for x in names:
            st = os.stat(folder + "/" + x)
            if st[0] & 0x4000:
                todo.append((folder + "/" + x, depth + 1))
            else:
                n += -(-st[6] // bs)
    return n


def drive_broken():
    """DEV-437: the reason when the drive itself does not work, else None. Asks the drive, not the error
    of a download: CircuitPython's TLS raises the same numbers (5, 28) for a lost connection. Writes, reads
    and deletes one small file. A drive that is really full, or read-only, is not broken."""
    test = nk.DATA_DIR + "/drive.tmp"
    try:
        st = os.statvfs("/")
        try:
            lost = (st[2] - st[3] - _in_use(st[0])) * st[0] // 1024
        except UnicodeError:
            raise
        except ValueError:
            lost = 0                 # a maker's many files: only the write test counts
        if st[3] * st[0] < LOW_KB * 1024 and lost >= LOST_KB:
            return "%d KB belong to no file" % lost
        data = bytes(range(256)) * 8
        nk.ensure_dir(test)
        with nk.writable():
            try:
                with open(test, "wb") as fh:
                    fh.write(data)
                with open(test, "rb") as fh:
                    if fh.read() != data:
                        return "a test file reads back wrong"
            finally:
                try:
                    os.remove(test)
                except OSError:
                    pass
    except OSError as err:           # EIO: FAT or flash error, ENODEV: no filesystem. Nothing else counts
        return "test: %r" % (err,) if err.args and err.args[0] in (5, 19) else None
    except UnicodeError as err:
        return "a file name is damaged: %r" % (err,)
    return None


def _walk():
    """(path, size) of every file, folders as (path, None). ValueError: too many to look at."""
    todo, left = [("", 0)], 2000
    while todo:
        folder, depth = todo.pop()
        if depth > 40:               # a damaged folder that contains itself
            raise OSError(5, "folders without end")
        for x in os.listdir(folder or "/"):
            left -= 1
            if left < 0:
                raise ValueError
            st = os.stat(folder + "/" + x)
            if st[0] & 0x4000:
                todo.append((folder + "/" + x, depth + 1))
            else:
                yield folder + "/" + x, st[6]


def _look():
    path = "/"
    try:
        st, need = os.statvfs("/"), 0
        for path, size in _walk():
            need += -(-size // st[0])
        if need > st[2] - st[3]:
            return "files lie on top of each other"
        for path, size in _walk():
            file_crc(path)
    except OSError as err:           # 5, 19: FAT or flash; 2, 22: listed, but not there
        return "%s: %r" % (path, err) if err.args and err.args[0] in (2, 5, 19, 22) else None
    except UnicodeError as err:
        return "a file name is damaged: %r" % (err,)
    except (ValueError, MemoryError):   # cannot tell: no damage
        return None
    return None


def drive_damaged():
    """DEV-443: the reason when the drive's own tables are damaged, else None. Only reads: every folder and
    every file, twice before it says so. Wrong content is not the drive's fault, nor is lost space."""
    return _look() and _look()


def _crc(data, crc=0):
    import binascii
    return binascii.crc32(data, crc)


def file_crc(path):
    c, buf = 0, bytearray(512)
    view = memoryview(buf)
    with open(path, "rb") as fh:
        while True:
            n = fh.readinto(buf)
            if not n:
                return c
            c = _crc(view[:n], c)


def damaged(rec):
    """DEV-437: the reason when an installed file of slot record `rec` is not what was installed (a power
    cut while the drive rewrote a neighbour), else None. Other files in the folder do not matter. An
    older record has no checksums."""
    for name, want in (rec.get("crc") or {}).items():
        try:
            if file_crc(SLOTS[rec["n"]] + "/" + name) != want:
                return "%s is damaged" % name
        except (OSError, ValueError) as err:
            return "%s cannot be read: %r" % (name, err)
    return None


def _read_kept(n):
    """(number, record) of the copy in slot `n`; (0, None) without one, or when it is damaged."""
    import json
    try:
        with open(SLOTS[n] + "/" + KEPT, "rb") as fh:
            crc, _, body = fh.read().partition(b"\n")
        if int(crc, 16) != _crc(body):
            return 0, None
        seq, rec = json.loads(body.decode("utf-8"))
        return (seq, rec) if rec["n"] == n and PRODUCT in rec["crc"] else (0, None)
    except (OSError, ValueError, KeyError, TypeError):      # UnicodeError is a ValueError
        return 0, None


def _keep(seq, rec, log):
    """Write the copy. Without it the product runs as well, so a failure only costs the copy."""
    import json
    body = json.dumps([seq, rec])
    try:
        nk.write_atomic(SLOTS[rec["n"]] + "/" + KEPT, "%08x\n%s" % (_crc(body.encode("utf-8")), body))
    except OSError as err:
        log("[install] no second copy of the product record: %r" % (err,))


def kept(src):
    """DEV-473: the Store has no slot record. The record of the last install of `src` from the drive,
    or None when there is none or one of its files is not what was installed."""
    last, rec = 0, None
    for seq, r in (_read_kept(0), _read_kept(1)):
        if r and r.get("src") == src and seq > last:
            last, rec = seq, r
    why = damaged(rec) if rec else None
    if why:
        print("[install] product on the drive not used: %s" % why)
    return None if why else rec


def _make_room(need, log):
    """Too little room for `need` bytes: delete the module firmware cache (it is downloaded again)."""
    try:
        st = os.statvfs("/")
    except (AttributeError, OSError):
        return
    if st[3] * st[0] >= need + 8 * 1024:
        return
    old = [nk.DATA_DIR + "/" + n for n in os.listdir(nk.DATA_DIR) if n.startswith("fw_")]
    if old:
        log("[install] little room: %d cached firmware files deleted" % nk.remove(*old))


def _wipe(folder, depth=0):
    """Empty a slot folder (made when it is missing). OSError or UnicodeError: it cannot be emptied."""
    if depth > 10:                               # too deep, or damaged and containing itself
        raise OSError(5, "folders without end")
    try:
        names = os.listdir(folder)
    except OSError:
        try:
            os.stat(folder)
        except OSError:
            nk.ensure_dir(folder + "/x")
            return
        raise                                    # it is there, but cannot be read
    # Look at every entry before the first one is deleted: next to a damaged entry another one can
    # point at the blocks of a file that is in use (DEV-512).
    kinds = [os.stat(folder + "/" + n)[0] for n in names]
    for n, kind in zip(names, kinds):             # a folder can only be a maker's own
        if kind & 0x4000:
            _wipe(folder + "/" + n, depth + 1)
            with nk.writable():
                os.rmdir(folder + "/" + n)
    if names:
        nk.remove(*[folder + "/" + n for n in names])
        if os.listdir(folder):                    # nk.remove() does not say what it could not delete
            raise OSError(5, "files cannot be deleted")


LOST = "the product folder is damaged"          # start of the reason: files written into it are not there


def _aside(folder, why, log):
    """DEV-512: a power cut while the drive rewrote a slot folder leaves entries that can be listed, but not
    opened or deleted, and a folder with such entries cannot be deleted. So it gets another name (that
    changes nothing inside it) and a new folder takes its place. Its blocks stay lost until the drive is
    made new (noknok_main._check_damage)."""
    i = 0
    while True:
        aside = "%s/bad%d" % (folder.rpartition("/")[0], i)
        try:
            os.stat(aside)
        except OSError:
            break
        i += 1
    with nk.writable():
        os.rename(folder, aside)                  # EROFS when the drive is read-only: the caller says so
    nk.ensure_dir(folder + "/x")
    log("[install] %s is damaged (%s): put aside as %s, a new folder is used" % (folder, why, aside))


def _empty(folder, log):
    """Make a slot folder empty, whatever a power cut did to it."""
    try:
        _wipe(folder)
    except (OSError, UnicodeError) as err:
        _aside(folder, repr(err), log)


def _lost(err):
    """True for "no such file" about a file that was just written. The folder looks empty, but it has damaged
    entries behind its end mark, and new files land there. (A lost connection never has this number.)"""
    return isinstance(err, OSError) and err.args[:1] == (2,)


def _mpy_header():
    """The first two bytes of an .mpy this runtime loads (format + version), or None."""
    for p in ("/noknok_main.mpy", "/noknok.mpy", "/lib/adafruit_requests.mpy"):
        try:
            with open(p, "rb") as fh:
                return fh.read(2)
        except OSError:
            pass
    import sys
    v = getattr(sys.implementation, "_mpy", None)   # no .mpy on the drive (DEV-225)
    return None if v is None else bytes((67, v & 0xFF))


def _check_file(path, dest, log):
    """Content check after the download. None = fine, else the reason."""
    import gc
    ext = dest.rpartition(".")[2]
    if ext == "py":
        gc.collect()
        try:
            with open(path, "r") as fh:
                compile(fh.read(), dest, "exec")
        except SyntaxError as e:
            return "does not compile: %s" % e
        except MemoryError:
            log("[install] %s: compile check skipped (not enough memory now)" % dest)
        except NameError:
            pass                                  # a build without compile()
        gc.collect()
    elif ext == "mpy":
        want = _mpy_header()
        with open(path, "rb") as fh:
            got = fh.read(2)
        if got[:1] != b"C" or (want is not None and got != want):
            return "not an .mpy for this brain (header %r)" % (got,)
    return None


def _fs_reason(err):
    """Why the drive took no file: read-only (EROFS) only when it is (DEV-243)."""
    if err.args and err.args[0] == 30:
        return "filesystem read-only (drive visible to a PC? see settings.toml)"
    why = drive_broken()
    return "%scannot write: %r" % ("%s (%s), " % (DRIVE, why) if why else "", err)


def _fetch_one(session, e, folder, log, timeout=30, limit=None):
    """Download one plan entry into `folder`, verified. (ok, reason). DEV-396: no new try and no
    further chunk after `limit` (time.monotonic). Sets e["crc"] from the downloaded bytes."""
    import time
    dest = e["dest"]
    path = folder + "/" + dest
    tmp = path + ".tmp"
    for attempt in range(1, 4):
        if late(limit):
            return False, "download took too long"
        got, expected, h, crc = 0, None, _sha256(), 0
        try:
            resp = session.get(e["url"], timeout=timeout)
            try:
                if resp.status_code != 200:
                    return False, "HTTP %d" % resp.status_code
                try:
                    expected = int(resp.headers.get("content-length"))
                except Exception:
                    pass
                with nk.writable():
                    with open(tmp, "wb") as fh:
                        for chunk in resp.iter_content(chunk_size=CHUNK):
                            fh.write(chunk)
                            got += len(chunk)
                            h.update(chunk)
                            crc = _crc(chunk, crc)
                            if got > MAX_TOTAL:
                                raise InstallError("larger than %d bytes" % MAX_TOTAL)
                            if late(limit):
                                raise InstallError("download took too long")
                        fh.flush()
                    try:
                        os.sync()
                    except Exception:
                        pass
            finally:
                try:
                    resp.close()
                except Exception:
                    pass
            if expected is not None and got != expected:
                raise OSError("truncated: %d of %d bytes" % (got, expected))
            break
        except InstallError as err:
            nk.remove(tmp)
            return False, str(err)
        except Exception as err:
            nk.remove(tmp)
            if _lost(err):
                return False, LOST
            if isinstance(err, OSError) and err.args and err.args[0] in (5, 28):   # the drive's, or TLS
                why = _fs_reason(err)
                if DRIVE in why:
                    return False, why
            if attempt == 3 or late(limit):
                return False, "download failed: %r" % (err,)
            log("[install] %s attempt %d: %r" % (dest, attempt, err))
            time.sleep(2)
    if got != e["size"]:
        nk.remove(tmp)
        return False, "size %d, manifest says %d" % (got, e["size"])
    if _hex(h.digest()) != e["sha256"].lower():
        nk.remove(tmp)
        return False, "sha256 does not match the manifest"
    why = _check_file(tmp, dest, log)
    if why:
        nk.remove(tmp)
        return False, why
    with nk.writable():
        os.rename(tmp, path)
    e["crc"] = crc
    log("[install] %s ok (%d bytes)" % (dest, got))
    return True, None


def _give_up(folder, name, log):
    """End this try; the next one (noknok_update.attempt) finds a new folder."""
    log("[install] REFUSED %s: %s" % (name, LOST))
    try:
        _aside(folder, "new files are not there", log)
    except OSError as err:
        return False, _fs_reason(err)
    return False, "%s: %s" % (name, LOST)


def install(session, plan, src, log=print, limit=None):
    """Install `plan` into the free slot and switch to it. (ok, reason). The running
    product's slot is never touched; on failure the new slot is emptied again."""
    rec = record()
    n = 1 if (rec is not None and rec["n"] == 0) else 0
    folder = SLOTS[n]
    seq = 1 + max(_read_kept(0)[0], _read_kept(1)[0])      # before the wipe
    try:
        _empty(folder, log)
        _make_room(sum(e["size"] for e in plan), log)
    except OSError as err:
        return False, _fs_reason(err)
    for e in plan:
        try:
            ok, why = _fetch_one(session, e, folder, log, limit=limit)
        except OSError as err:
            ok, why = False, LOST if _lost(err) else _fs_reason(err)
        if not ok:
            if why == LOST:
                return _give_up(folder, e["dest"], log)
            if e["required"]:
                log("[install] REFUSED %s: %s" % (e["dest"], why))
                try:
                    _wipe(folder)
                except (OSError, UnicodeError):
                    pass
                return False, "%s: %s" % (e["dest"], why)
            log("[install] optional %s left out: %s" % (e["dest"], why))
    new = {"n": n, "src": src, "fp": fingerprint(plan), "crc": {e["dest"]: e["crc"] for e in plan if "crc" in e}}
    why = damaged(new)                            # DEV-437: read back what the drive really holds
    if why:
        have = os.listdir(folder)
        for name in new["crc"]:
            if name not in have:
                return _give_up(folder, name, log)
        log("[install] REFUSED: %s" % why)
        return False, "%s, %s" % (DRIVE, why)
    for e in plan:
        if e.get("boards"):
            new["boards"] = e["boards"]
        if e.get("opt"):
            new["opt"] = e["opt"]
        if e.get("id"):
            new["id"], new["ver"] = e["id"], e["ver"]
    _keep(seq, new, log)                          # DEV-473: first, a cut in the next line can empty the Store
    nk.store().set(SLOT_KEY, new)
    log("[install] product %s now runs from %s" % (src.rsplit("/", 1)[-1], folder))
    return True, None
