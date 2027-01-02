# SPDX-FileCopyrightText: 2027 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# label.py - DEV-348: the setup-code label: QR code, drawing, and the data for a Brother QL printer.
# Used by station.py. Needs Pillow. Nothing here prints, logs or saves a code by itself.

import os
import socket

# ---- layout: everything about the look is here (dots, 300 per inch) -------------------------------
W, H = 696, 271                     # printable area of a DK-11209 label (62 x 29 mm)
QR_DOT = 6                          # dots per QR module: 33 modules = 16.8 mm
TEXT_X, TEXT_W = 258, 430           # the text column right of the QR code
LINES = [                           # (text, y, largest size, fixed-width letters, anchor: l/r side, t top / s baseline)
    ("Setup code", 70, 32, False, "ls"),
    ("{brand}", 70, 44, False, "rs"),
    ("{code}", 98, 72, True, "lt"),
    ("{name}", 176, 34, False, "lt"),
    ("{last}", 222, 28, False, "lt"),
]
BRAND = "noknok"                    # a maker's label; noknok's own labels have the logo here
LOGO_TOP, LOGO_H = 20, 50           # the logo in place of that word: top right, 4 mm high
LAST, LAST_TEST = "Keep this label", "TEST - not a real code"
# ---------------------------------------------------------------------------------------------------

FONTS = {False: ("arialbd.ttf", "DejaVuSans-Bold.ttf", "Arial Bold.ttf"),
         True: ("consolab.ttf", "DejaVuSansMono-Bold.ttf", "Menlo.ttc")}


def qr_text(name, code):
    """The standard WiFi format. Label codes and brain names need no escaping."""
    return "WIFI:T:WPA;S:%s;P:%s;;" % (name, code)


# ---- QR code, version 4, error correction M (33 x 33, up to 62 bytes) -----------------------------
N, DATA, ECC, MAX = 33, 32, 18, 62   # two blocks of 32 data + 18 correction bytes

EXP, LOG = [0] * 512, [0] * 256
_x = 1
for _i in range(255):
    EXP[_i], LOG[_x] = _x, _i
    _x = (_x << 1) ^ (0x11D if _x & 0x80 else 0)
for _i in range(255, 512):
    EXP[_i] = EXP[_i - 255]


def _mul(a, b):
    return EXP[LOG[a] + LOG[b]] if a and b else 0


def rs(data, n):
    """n Reed-Solomon correction bytes for data."""
    gen = [1]
    for i in range(n):
        gen = [a ^ b for a, b in zip(gen + [0], [0] + [_mul(g, EXP[i]) for g in gen])]
    rest = list(data) + [0] * n
    for i in range(len(data)):
        f = rest[i]
        for j, g in enumerate(gen):
            rest[i + j] ^= _mul(g, f)
    return rest[len(data):]


def _codewords(raw):
    if len(raw) > MAX:
        raise ValueError("too long for the label's QR code")
    bits = "0100" + format(len(raw), "08b") + "".join(format(b, "08b") for b in raw)
    bits += "0" * min(4, 2 * DATA * 8 - len(bits))
    bits += "0" * (-len(bits) % 8)
    cw = [int(bits[i:i + 8], 2) for i in range(0, len(bits), 8)]
    cw += [(0xEC, 0x11)[i % 2] for i in range(2 * DATA - len(cw))]
    a, b = cw[:DATA], cw[DATA:]
    return [x for p in zip(a, b) for x in p] + [x for p in zip(rs(a, ECC), rs(b, ECC)) for x in p]


MASKS = (lambda r, c: (r + c) % 2, lambda r, c: r % 2, lambda r, c: c % 3, lambda r, c: (r + c) % 3,
         lambda r, c: (r // 2 + c // 3) % 2, lambda r, c: r * c % 2 + r * c % 3,
         lambda r, c: (r * c % 2 + r * c % 3) % 2, lambda r, c: ((r + c) % 2 + r * c % 3) % 2)


def format_bits(mask):
    """15 bits for level M (00) and this mask."""
    d = mask << 10
    for i in range(14, 9, -1):
        if d >> i & 1:
            d ^= 0x537 << (i - 10)
    return ((mask << 10) | d) ^ 0x5412


def _frame():
    """The fixed patterns; None = free for data."""
    m = [[None] * N for _ in range(N)]
    for r0, c0 in ((0, 0), (0, N - 7), (N - 7, 0)):
        for r in range(-1, 8):
            for c in range(-1, 8):
                if 0 <= r0 + r < N and 0 <= c0 + c < N:
                    ring = max(abs(r - 3), abs(c - 3))
                    m[r0 + r][c0 + c] = int(ring in (0, 1, 3))
    for r in range(-2, 3):
        for c in range(-2, 3):
            m[26 + r][26 + c] = int(max(abs(r), abs(c)) != 1)
    for i in range(8, N - 8):
        m[6][i] = m[i][6] = 1 - i % 2
    return m


def format_places():
    """Where format bit 14 ... 0 goes, both copies."""
    one = [(8, c) for c in (0, 1, 2, 3, 4, 5, 7, 8)] + [(r, 8) for r in (7, 5, 4, 3, 2, 1, 0)]
    two = [(N - 1 - i, 8) for i in range(7)] + [(8, N - 8 + i) for i in range(8)]
    return one, two


def data_places(frame):
    """The free modules in reading order; the format places must already be taken."""
    col, up = N - 1, True
    while col > 0:
        if col == 6:
            col -= 1
        for r in (range(N - 1, -1, -1) if up else range(N)):
            for c in (col, col - 1):
                if frame[r][c] is None:
                    yield r, c
        col, up = col - 2, not up


def _penalty(m):
    score = 0
    for lines in (m, list(zip(*m))):
        for ln in lines:
            s = "".join(map(str, ln))
            run = 1
            for a, b in zip(s, s[1:] + "x"):
                if a == b:
                    run += 1
                else:
                    score += run - 2 if run >= 5 else 0
                    run = 1
            for i in range(N - 10):
                score += 40 * (s[i:i + 11] in ("10111010000", "00001011101"))
    for r in range(N - 1):
        for c in range(N - 1):
            score += 3 * (m[r][c] == m[r][c + 1] == m[r + 1][c] == m[r + 1][c + 1])
    dark = sum(map(sum, m)) * 100 // (N * N)
    return score + 10 * (abs(dark - 50) // 5)


def qr(text):
    """33 rows of 33 modules, 1 = black."""
    frame = _frame()
    one, two = format_places()
    for r, c in one + two + [(N - 8, 8)]:
        frame[r][c] = 1
    places = list(data_places(frame))
    bits = "".join(format(x, "08b") for x in _codewords(text.encode("ascii")))
    bits += "0" * (len(places) - len(bits))
    best = None
    for k, mask in enumerate(MASKS):
        m = [row[:] for row in frame]
        for (r, c), b in zip(places, bits):
            m[r][c] = int(b) ^ int(mask(r, c) == 0)
        fb = format(format_bits(k), "015b")
        for copy in (one, two):
            for (r, c), b in zip(copy, fb):
                m[r][c] = int(b)
        p = _penalty(m)
        if best is None or p < best[0]:
            best = (p, m)
    return best[1]


# ---- drawing --------------------------------------------------------------------------------------
def _font(size, mono):
    from PIL import ImageFont
    for f in FONTS[mono]:
        try:
            return ImageFont.truetype(f, size)
        except OSError:
            pass
    return ImageFont.load_default(size)


def black_logo(path):
    """A logo file as a plain black picture, cut to its edges and LOGO_H high. The shape is what is not
    transparent (or, without transparency, what is not white)."""
    from PIL import Image, ImageChops
    im = Image.open(path)
    shape = im.getchannel("A") if "A" in im.getbands() else ImageChops.invert(im.convert("L"))
    shape = shape.crop(shape.getbbox())
    w = round(shape.width * LOGO_H / shape.height)
    if w > TEXT_W - 190 or shape.height < LOGO_H:
        raise ValueError("the logo does not fit the label")
    return ImageChops.invert(shape.resize((w, LOGO_H), Image.Resampling.LANCZOS))


def draw(name, code, test=False, logo=None):
    """The label as a black and white picture, 696 x 271 dots. logo = a picture file or None."""
    from PIL import Image, ImageDraw
    im = Image.new("L", (W, H), 255)
    d = ImageDraw.Draw(im)
    m = qr(qr_text(name, code))
    top = (H - N * QR_DOT) // 2
    left = 4 * QR_DOT
    for r in range(N):
        for c in range(N):
            if m[r][c]:
                x, y = left + c * QR_DOT, top + r * QR_DOT
                d.rectangle((x, y, x + QR_DOT - 1, y + QR_DOT - 1), fill=0)
    words = {"brand": BRAND, "last": LAST_TEST if test else LAST, "name": name, "code": code}   # in one piece: a typed space is wrong
    if logo:
        pic = black_logo(logo)
        im.paste(pic, (TEXT_X + TEXT_W - pic.width, LOGO_TOP))
    for text, y, size, mono, anchor in LINES:
        if logo and text == "{brand}":
            continue
        text = text.format(**words)
        font = _font(size, mono)
        while d.textlength(text, font=font) > TEXT_W and size > 10:
            size -= 1
            font = _font(size, mono)
        d.text((TEXT_X + (TEXT_W if anchor[0] == "r" else 0), y), text, font=font, fill=0, anchor=anchor)
    return im.point(lambda v: 255 if v > 127 else 0).convert("1")


# ---- Brother QL-720NW, DK-11209 die-cut labels ----------------------------------------------------
HEAD, EDGE = 720, 12                # dots of the print head; unused dots at its edge with this label


def raster(im, copies=1):
    """The printer's own data (Brother raster command reference). The roll size is named in it: with
    another roll in the printer it refuses and blinks red instead of printing."""
    if im.size != (W, H):
        raise ValueError("wrong label size")
    px = im.convert("1").load()
    page = bytearray()
    for y in range(H):
        row = bytearray(HEAD // 8)
        for x in range(W):
            if not px[x, y]:
                at = HEAD - 1 - (EDGE + x)          # the head counts from the other side
                row[at // 8] |= 0x80 >> (at % 8)
        page += b"g\x00" + bytes([len(row)]) + row
    out = bytearray(b"\x00" * 200 + b"\x1b@" + b"\x1bia\x01")
    for n in range(copies):
        out += b"\x1biz" + bytes([0xCE, 0x0B, 62, 29]) + H.to_bytes(4, "little") + bytes([int(n > 0), 0])
        out += b"\x1biM\x40" + b"\x1biA\x01" + b"\x1biK\x08" + b"\x1bid\x00\x00" + b"M\x00"
        out += page + (b"\x1a" if n == copies - 1 else b"\x0c")
    return bytes(out)


def reachable(host, port=9100, timeout=5):
    try:
        socket.create_connection((host, port), timeout).close()
        return True
    except OSError:
        return False


def send(host, data, port=9100, timeout=20):
    """Straight to the printer: no file, no Windows print queue."""
    with socket.create_connection((host, port), timeout) as s:
        s.sendall(data)
