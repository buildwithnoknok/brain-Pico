# DEV-164 signing spike (not production code)

Ed25519 signature check for products and releases, written for CircuitPython.
Design and decisions: Confluence ADR-018 (DRAFT), threat model as its child page.
The build is DEV-397 (brain) and DEV-401 (signing tool, keys, CI check).

| File | Runs on | What |
|---|---|---|
| `nk_sigverify.py` | brain (and PC) | verify only, pure Python, no keys inside. 4.2 KB as `.mpy` |
| `nk_sign.py` | signer's PC only | keygen / sign / verify. Needs `pip install cryptography` |
| `test_sigverify_pc.py` | PC | RFC 8032 vectors, negative cases, PC timing vs the brain's `x25519.py` |
| `bench_sigverify.py` | brain | time and heap of one verify on the Pico 2 W / ESP32-S3 |

What is signed: `b"noknok-sig-v1\0" + kind + b"\0" + sha256(file)`, kind = `product`,
`release` or `keys`. The signature lives in a detached `<file>.sig` (JSON, ~270 bytes).

Run the PC test from the repo root:

    python tools/spike_dev164/test_sigverify_pc.py software

PC result 20 Dec 2026 (CPython 3.12): all checks pass; 2.8 ms per verify =
2.0 x `x25519.x25519`. Brain numbers: not measured yet (needs a free rig).

On the brain: copy `nk_sigverify.py` (or the `.mpy` made with the pinned mpy-cross)
and `bench_sigverify.py` to CIRCUITPY, then `import bench_sigverify` in the REPL.

Private keys never go into this repo, CI, an agent session or chat.

## Measured

- Pico 2 W, CircuitPython 11.0.0 (20 Dec 2026): **626 ms per verify**, pure-Python SHA-512 (no native sha512), ~17 KB heap during a verify. ESP32-S3: not measured yet.
