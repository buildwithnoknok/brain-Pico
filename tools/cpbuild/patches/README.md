# Patch series (ADR-007)

Empty on purpose (DEV-182: prove the unpatched build first). A patch is one `NNNN-short-name.patch`
(`git format-patch` against the pinned tag), applied in name order by `../build.sh`. Its header says: the reason
(ticket), the test that shows the fix, and the upstream issue/PR link. Review triggers (ADR-007): more than 10
patches, an upgrade taking more than about a day, or more than a third failing to apply.
