# Signing products and releases (DEV-397, ADR-018)

A brain with `NOKNOK_REQUIRE_SIGNED = 1` in `settings.toml` installs only products and module firmware signed by noknok.
The default is `0`: nothing is checked and everything installs as before.

| File | Runs on | What |
|---|---|---|
| `nk_sign.py` | the signer's PC | make keys, sign one file or the whole catalog, check. Needs `pip install cryptography`. Its header lists the commands |
| `ci_verify.py` | CI of poc and Ecosystem, any PC | checks every published signature. Python only, no packages, no secret |
| `bench_sigverify.py` | brain | time and memory of one check |
| `../../software/noknok_signed.py` | brain | the rules and the three public keys |
| `../../software/noknok_sigverify.py` | brain and PC | the mathematics (Ed25519, check only) |

**What is signed:** `b"noknok-sig-v1\0" + kind + b"\0" + sha256(file)`. The kind is `product`, `release` or `keys`. The
signature is a separate file next to the signed one, `<file>.sig`.

**Private keys never go into a repository, CI, an agent session or a chat.** `nk_sign.py` refuses to write one inside a
git folder. `keygen` wants a passphrase of at least 16 characters: plain letters, digits, signs and single spaces, best
five or six random words. The key file itself slows a guesser down very little, so the passphrase is the protection.
`nk_sign.py check <key.pem> <public key>` tries a backup and signs nothing.

**Every signature is a decision of a person.** `sign` and `catalog` show the whole content, then you type `SIGN`, and only
then the passphrase is asked. Without a keyboard (pipe, CI, agent) both refuse. `--test-key` is the separate way for bench
keys: no questions, but it takes only a key without a passphrase, and never one that brains trust.

## Sign the catalog

1. The changed products are committed on a branch of [poc](https://github.com/buildwithnoknok/poc). Check that branch out.
2. See what needs a signature (no key needed): `python tools/signing/nk_sign.py catalog <poc folder>`
3. Sign: `python tools/signing/nk_sign.py catalog <poc folder> <product key.pem>`. It shows product, version and every file
   with its sha256, and signs after you type `SIGN` and the passphrase.
4. Commit the `.sig` files on the same branch, then merge. A manifest and its `.sig` must reach `main` together.

Text from a file is shown with everything but plain ASCII escaped (`\x1b`, `\n`), so a manifest cannot hide or fake a
line of that list. **If you see a `\x`, `\u` or `\n` in it, do not sign.**

It signs nothing if one file is not committed, does not match its manifest, or if the key is not the product key in
`noknok_signed.py`. After a key was replaced, add `--ecosystem <Ecosystem folder>`.

A release record is signed with `nk_sign.py sign <release key.pem> release <release.json>`. A file that does not fit the
kind (a product manifest as `release`, for example) is refused.

GitHub can serve an old copy of a file for about 5 minutes after a push. A brain that gets a new manifest with an old
`.sig` in that time refuses it; the next try works.

## The CI check

`ci_verify.py` runs the brain's own check (`noknok_signed.py`) with the public keys in that file.

| Found | `--mode report` | `--mode required` (today) |
|---|---|---|
| signature missing | warning | error |
| signature wrong, damaged, for another kind of file, or from an unknown key | error | error |
| a listed file does not match its manifest; a `.sig` without its file | error | error |

The mode is one line in the `signatures.yml` workflow of poc and of Ecosystem. It is `required` since
28 Dec 2026, when every catalog product was signed with the real key.

Host test of both tools: `python tools/test_dev401_catalog.py`.

## Test on a bench brain

1. `python tools/signing/nk_sign.py testkey <folder outside every repository>`
2. Put the printed `NOKNOK_TEST_KEY = "..."` line and `NOKNOK_REQUIRE_SIGNED = 1` into the bench brain's `settings.toml`.
   The brain logs `[sign] TEST KEY trusted` whenever it uses it.
3. Sign one file: `nk_sign.py sign <test key.pem> <kind> <file> --test-key`, or a whole copy of poc:
   `nk_sign.py catalog <poc copy> <test key.pem> --test-key`. The `.sig` file must be reachable at the same address plus `.sig`.

Remove both lines afterwards. A customer brain has neither.

## The real keys

Paste the three public keys into `ROOT`, `PRODUCT` and `RELEASE` in `noknok_signed.py`. Nothing else changes. They are
empty today, so a brain with the switch on and no test key refuses every signature.

To replace a key later: `nk_sign.py keysfile` writes `keys.json` with a higher number, the root key signs it (`sign`
with kind `keys` shows the number and both new keys with their ids first: compare them), and both
files go to the Ecosystem repo as `software/keys.json` and `software/keys.json.sig`. A brain looks for them at every install.

## Order for switching it on

1. Real keys made and their public parts in the brain code (DEV-422).
2. Every catalog manifest has its `.sig` in poc, and the CI check is on `required` (DEV-422).
3. The hotspot has a password (DEV-398) and the app can show the approval of an unsigned product (DEV-400).
4. The first release record is published and signed, and a brain can be brought to a release (DEV-396).
5. Only then a brain release with `NOKNOK_REQUIRE_SIGNED = 1`.

A brain switched on too early refuses every catalog product and gets no module updates.

## Measured (20 Dec 2026)

One check: 626 ms on the Pico 2 W, 561 ms on the ESP32-S3, about 17 KB of memory, freed afterwards. Both CircuitPython 11.0.0.
