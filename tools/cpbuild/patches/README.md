# Patch series (ADR-007)

Empty on purpose (DEV-182: prove the unpatched build first). A patch is one `NNNN-short-name.patch`
(`git format-patch` against the pinned tag), applied in name order by `../build.sh`. Its header says: the reason
(ticket), the test that shows the fix, and the upstream issue/PR link. Review triggers (ADR-007): more than 10
patches, an upgrade taking more than about a day, or more than a third failing to apply.

`espressif/`: patches for the ESP32-S3 brain build (DEV-224, CircuitPython 11.x), not applied by `../build.sh`
(which builds the Pico). `0001-wifi-connect-returns-at-timeout.patch` = DEV-399 / DEV-447: the S3 join no longer holds the product, and a
corrected password is used at the next try. Goes with the first official version that fixes CircuitPython issue 7557.
`0002-dualbank-confirm-info-watchdog.patch` = DEV-224: `dualbank.confirm()`, `dualbank.info()`, a 45 s watchdog for
an image that is not confirmed yet, `flash()` refused until it is. `0003-frozen-first.patch` = DEV-225: frozen
`boot.py` / `code.py` / `safemode.py` run and frozen modules win over files on the drive (board setting
`CIRCUITPY_FROZEN_FIRST`, default off). `0004-dualbank-retry-invalid.patch` = DEV-226: an image that failed once may be
flashed again (board setting `CIRCUITPY_DUALBANK_RETRY_INVALID`, default off); the brain counts the attempts.
`0005` was dropped (DEV-415): the official build option `CIRCUITPY_SKIP_SAFE_MODE_WAIT = 1` in both board files does the job. `0006-nvs-keep-old-value-after-cut.patch` and `0007-early-errno-xtensa.patch` = DEV-445: two
official fixes in the submodule `esp-idf` that are not in CircuitPython 11.0.1 (Espressif: a power cut during a save keeps the
old Store; Adafruit: no crash at power-on). **Drop both when the next CircuitPython release has them.** `0008-second-ctrl-c-during-traceback.patch` = DEV-462: two
Ctrl-C in a row on the console no longer crash the brain. Goes with the first official version that fixes it. The S3 build is `../build_s3.sh`, the board `../boards/noknok_s3_zero/`.

`raspberrypi/`: the Pico 2 W build with two slots (`../build_pico.sh`, board `../boards/noknok_pico2w/`; not applied by
`../build.sh`). `0001-rp2350-dualbank.patch` = DEV-223: `dualbank` for the RP2350 with the boot ROM's A/B partitions, nvm
and drive behind both slots. `0002-cyw43-ap-wpa2-only.patch` = DEV-428: the protected setup hotspot announces WPA2 only, no
WPA1 element (one line in the submodule `lib/cyw43-driver`). `0003-official-rejoin-after-failed-join.patch` and
`0004-official-cyw43-retry-aborted-join.patch` = DEV-448: official, unmodified (CircuitPython pull request 12170 and cyw43-driver 3);
the right WiFi password works after a wrong one. **Drop both as soon as we build on a version that contains them.** That build also takes the API part of `espressif/0002` and the whole of `espressif/0003`.
