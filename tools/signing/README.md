# Signing products and releases (DEV-397, ADR-018)

A brain with `NOKNOK_REQUIRE_SIGNED = 1` in `settings.toml` installs only products and module firmware signed by noknok.
The default is `0`: nothing is checked and everything installs as before.

| File | Runs on | What |
|---|---|---|
| `nk_sign.py` | the signer's PC | make keys, sign, check. Needs `pip install cryptography`. Its header lists the commands |
| `bench_sigverify.py` | brain | time and memory of one check |
| `../../software/noknok_signed.py` | brain | the rules and the three public keys |
| `../../software/noknok_sigverify.py` | brain and PC | the mathematics (Ed25519, check only) |

**What is signed:** `b"noknok-sig-v1\0" + kind + b"\0" + sha256(file)`. The kind is `product`, `release` or `keys`. The
signature is a separate file next to the signed one, `<file>.sig`.

**Private keys never go into a repository, CI, an agent session or a chat.** `nk_sign.py` refuses to write one inside a
git folder.

## Test on a bench brain

1. `python tools/signing/nk_sign.py testkey <folder outside every repository>`
2. Put the printed `NOKNOK_TEST_KEY = "..."` line and `NOKNOK_REQUIRE_SIGNED = 1` into the bench brain's `settings.toml`.
   The brain logs `[sign] TEST KEY trusted` whenever it uses it.
3. Sign the file with that key. The `.sig` file must be reachable at the same address plus `.sig`.

Remove both lines afterwards. A customer brain has neither.

## The real keys (DEV-401)

Paste the three public keys into `ROOT`, `PRODUCT` and `RELEASE` in `noknok_signed.py`. Nothing else changes. They are
empty today, so a brain with the switch on and no test key refuses every signature.

To replace a key later: `nk_sign.py keysfile` writes `keys.json` with a higher number, the root key signs it, and both
files go to the Ecosystem repo as `software/keys.json` and `software/keys.json.sig`. A brain looks for them at every install.

## Order for switching it on

1. Real keys made and their public parts in the brain code (DEV-401).
2. Every catalog manifest has its `.sig` in poc, and CI checks it (DEV-401).
3. The hotspot has a password (DEV-398) and the app can show the approval of an unsigned product (DEV-400).
4. The first release record is published and signed, and a brain can be brought to a release (DEV-396).
5. Only then a brain release with `NOKNOK_REQUIRE_SIGNED = 1`.

A brain switched on too early refuses every catalog product and gets no module updates.

## Measured (20 Dec 2026)

One check: 626 ms on the Pico 2 W, 561 ms on the ESP32-S3, about 17 KB of memory, freed afterwards. Both CircuitPython 11.0.0.
