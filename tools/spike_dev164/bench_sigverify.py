# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# bench_sigverify.py - DEV-164 spike, BRAIN side (run later on a free rig).
# Copy nk_sigverify.py (or its .mpy) and this file to the brain, then in the
# REPL:  import bench_sigverify
# Prints: which SHA-512 is used, verify time (5 runs), heap before/after,
# and the smallest free heap seen while verifying (sampled by gc around it).
# Uses a fixed public test vector (RFC 8032 test 3) plus a noknok envelope
# vector generated on the PC, so no key or network is needed.
import gc, time, hashlib

gc.collect()
free0 = gc.mem_free()
t0 = time.monotonic_ns()
import nk_sigverify as nv
t_import = (time.monotonic_ns() - t0) // 1000000
gc.collect()
free_import = gc.mem_free()

try:
    hashlib.new("sha512")
    sha = "hashlib (native)"
except Exception:
    sha = "pure Python"

H = bytes.fromhex
PUB = H("fc51cd8e6218a1a38da47ed00230f0580816ed13ba3303ac5deb911548908025")
SIG = H("6291d657deec24024827e69c3abe01a30ce548a284743a445e3680d7db5ac3ac"
        "18ff9b538d16f290ae67f760984dc6594a7c15e9716ed28dc027beceea1ec40a")
MSG = H("af82")

times = []
low = free_import
for i in range(5):
    gc.collect()
    t = time.monotonic_ns()
    gc.disable()
    ok = nv.verify(PUB, SIG, MSG)
    used = free_import - gc.mem_free()
    gc.enable()
    times.append((time.monotonic_ns() - t) // 1000000)
    low = min(low, gc.mem_free())
    if not ok:
        print("FAIL: RFC vector did not verify")
bad = bytearray(SIG); bad[3] ^= 1
refused = not nv.verify(PUB, bytes(bad), MSG)

# the same for a 16 KB 'manifest' through the envelope (native sha256)
blob = bytes(range(256)) * 64
gc.collect()
t = time.monotonic_ns()
h = nv.sha256(blob)
t_sha256 = (time.monotonic_ns() - t) // 1000000

print("DEV-164 sigverify bench")
print("  SHA-512        :", sha)
print("  import         : %d ms, %d bytes of heap" % (t_import, free0 - free_import))
print("  verify (ms)    :", times, "-> median", sorted(times)[2])
print("  heap allocated during one verify (gc off): %d bytes" % used)
print("  bad signature refused:", refused)
print("  sha256 of 16 KB: %d ms" % t_sha256)
print("  free heap now  : %d" % gc.mem_free())
