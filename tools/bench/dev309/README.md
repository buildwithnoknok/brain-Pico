# DEV-309 bench scripts - a corrupted module image never gets past the brain

QA-Testing T-MOD-004. Copy this folder to the bench host (agent-hq: `~/dev/dev309/`), reserve the rig, run:

    bash ~/dev/dev309/corrupt_image_check.sh 3        # 3 rounds, verdict in ~/runs/t-mod-004/<date_time>/verdict.txt

| File | What it does |
| --- | --- |
| `corrupt_image_check.sh [ROUNDS]` | Unattended: modules + versions before (`../dev190/probe.py`, read-only), the brain check below ROUNDS times, modules after, verdict `RESULT T-MOD-004 PASS|FAIL ...`, exit 0 only on PASS. Env: `PICO_PORT` (default rig3's Pico), `OUT`, `BP` (brain-Pico checkout, default `~/brain-Pico`) |
| `corrupt_image_check.py` | Runs ON the brain (`pico.py run`). With the brain's own code (`noknok_fetch`, `noknok_main`) on a test-only cache slot `/data/fw_t004test.*`: a download with one byte flipped and one 100 bytes short must be refused by `fetch_to_cache` (old cache entry kept, no `.tmp` left); a cache file damaged after its sidecar was written must be refused by `open_cached`, `_cache_open`, `_cached_image` (parked-module rescue) and `_cached_usb_image` (USB flash), and `_cache_damage` must name it (the online pass then fetches it again); an intact image must pass every gate (control). The slot is removed at the end |

What it does NOT do: it sends nothing to any module, flashes nothing and parks nothing, so it is safe on a shared rig and
costs no module flash cycles. Every flash path of the brain (I2C app update, parked-module rescue, USB update) takes its
image through these gates; the module-side CRC check (bootloader VERIFY) is a second line covered by the bootloader suite.
To see it fail: replace `nf.open_cached` by a version without the check - the cache cases then report ACCEPTED and
the result drops to `corrupt rejected 2 of 4`.
