# DEV-190 bench scripts - USB modules behind a hub on the PicoHub host port

Copy this folder to `~/dev/dev190/` on the bench Pi (the shell scripts use that path) and run from there.
All `.py` files run ON the brain Pico via `~/dev/brain-Pico/tools/pico.py run <file> <timeout>`.
Results of the Dec 2026 run: Jira DEV-190, maker rule in Ecosystem `electrical/readme.md` section 1.

| File | What it does |
| --- | --- |
| `probe.py` | Read-only: library versions, every module incl. USB ones with firmware, firmware report, 16x status |
| `hubstat.py` | PicoHub status (rails, J2 device detected, input current, 5 V) |
| `j2cycle.py` | Power-cycles J2 (`cycle_rail("usb")`) and re-enumerates USB. Needed on rev 1.0 after a hot-plug (DEV-45) |
| `ota_cycle.sh <label>` | LEDs 16x: rescue from the cache (2.2.1, needs `/d231_leds16_old.bin` on the Pico) + hard reset, then the online update to the published version + hard reset; reads the brain events and probes. Log in `runs/<label>.log` |
| `ota_cycle8.sh <label>` | Same for the LEDs 8x (cache 1.8.2, needs `/d190_leds8_182.bin` on the Pico) |
| `rescue_setup.py` / `rescue_setup8.py` | The rescue half of the cycles (from `tools/bench/bench_dev133_rescue_setup.py`) |
| `due_cycle.sh <label>` | Online update pass only |
| `mf_edit.py` / `mf_remove.py` | Add / remove `usb_leds` in the bench product's `module_firmware`. The online pass only updates module types the installed product declares (plus the PicoHub). Smart Lamp Maxi declares only the 16x, so the 8x is skipped unless added. ALWAYS run `mf_remove.py` afterwards. Never prints the WiFi password |
| `power.py` | Load steps (idle, 16x white mid, +8x white, 16x RGBW full) with 16x VBUS/budget and PicoHub input current, then a 3-minute write soak to both modules |
| `idle.py` | The product's write rhythm (brightness + colour every 10 s) for 5 minutes, logging USB errors |
| `runprod.py` | Runs the installed `/data/product.py` under pico.py so a crash prints the full traceback (code.py logs only the exception type) |
