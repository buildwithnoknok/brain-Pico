# Patch series (ADR-007)

Empty on purpose (DEV-182: prove the unpatched build first). A patch is one `NNNN-short-name.patch`
(`git format-patch` against the pinned tag), applied in name order by `../build.sh`. Its header says: the reason
(ticket), the test that shows the fix, and the upstream issue/PR link. Review triggers (ADR-007): more than 10
patches, an upgrade taking more than about a day, or more than a third failing to apply.

`espressif/`: patches for the ESP32-S3 brain build (DEV-224, CircuitPython 11.x), not applied by `../build.sh`
(which builds the Pico). `0001-wifi-connect-returns-at-timeout.patch` = DEV-399 (S3 join no longer holds the product).
`0002-dualbank-confirm-info-watchdog.patch` = DEV-224: `dualbank.confirm()`, `dualbank.info()`, a 45 s watchdog for
an image that is not confirmed yet, `flash()` refused until it is. `0003-frozen-first.patch` = DEV-225: frozen
`boot.py` / `code.py` / `safemode.py` run and frozen modules win over files on the drive (board setting
`CIRCUITPY_FROZEN_FIRST`, default off). `0004-dualbank-retry-invalid.patch` = DEV-226: an image that failed once may be
flashed again (board setting `CIRCUITPY_DUALBANK_RETRY_INVALID`, default off); the brain counts the attempts. The S3 build is `../build_s3.sh`, the board `../boards/noknok_s3_zero/`.
