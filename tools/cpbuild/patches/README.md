# Patch series (ADR-007)

Empty on purpose (DEV-182: prove the unpatched build first). A patch is one `NNNN-short-name.patch`
(`git format-patch` against the pinned tag), applied in name order by `../build.sh`. Its header says: the reason
(ticket), the test that shows the fix, and the upstream issue/PR link. Review triggers (ADR-007): more than 10
patches, an upgrade taking more than about a day, or more than a third failing to apply.

`espressif/`: patches for the ESP32-S3 brain build (DEV-224, CircuitPython 11.x), not applied by `../build.sh`
(which builds the Pico). `0001-wifi-connect-returns-at-timeout.patch` = DEV-399 (S3 join no longer holds the product).
