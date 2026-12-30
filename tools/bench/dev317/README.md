# DEV-317 bench: PicoHub (CH32X035) stage-1 1.1.0 through the brain's daily pass

Bench only. X035 stage-1 1.1.0 is NOT published (Ecosystem `modules.json` deliberately leaves CH32X035 out of
`bootloader.stage1`). These tools never touch the public registry or index.

| File | Where it runs | What |
|---|---|---|
| `planx_x035.py` | Pico | plan X (3 Dec): direct `ModuleFlasher.flash_stage1` installs, 1.0.0 <-> 1.1.0 |
| `planx_forensic.sh` | Pi | READ-ONLY SWD readout (chip info, option bytes/RDPR, flash heads, SRAM). Never -p/-w/-u |
| `dev317_run.sh` | Pi | FINAL run (4 Dec): N x the brain's own daily pass installs 1.1.0; stops untouched at a failure |
| `dev317_watch.py` | Pi | listens to the brain console during one pass, classifies it (exit 0 OK / 1 FAIL / 2-4 no attempt) |
| `dev317_restore.py` | Pico | after each pass: checks 1.1.0 is on the chip, puts 1.0.0 + app 0.4.1 back, resets the remembered "bl" |
| `dev317_probe.py` | Pico | READ-ONLY I2C scan of both buses after a failure |

## Test channel (agent-hq, not in git)
`agents@192.168.1.148:~/dev317_channel/`, served by `python3 -m http.server 8317` (log `~/dev317_channel.log`):
- `modules_test.json` = Ecosystem registry (main) + `bootloader.stage1.CH32X035` -> `http://192.168.1.148:8317/index_x035_110.json`
- `index_x035_110.json` -> `s1_x035_110.bin` (1.1.0, 3672 B, crc32 e3aaf47c = `git show e2fae9c:firmware/bin/noknok_stage1_x035.bin` in module-I2C-bootloader)

The brain gets a bench `noknok_main.mpy` (main source, `MODULE_REGISTRY_URL` replaced by
`http://192.168.1.148:8317/modules_test.json`, mpy-cross 10.3.1). Only the rig brain under test ever gets it.
Stop the server and delete the folder after the run.

## Final run (Pi4RFID, PicoHub + LEDs 16x, Pico fed from the PicoHub = gate topology)
Prerequisites: `rig reserve pi4rfid`, WCH-LinkE on the Pi4RFID (`lsusb` 1a86:8010), clamp on the PicoHub J8 pads.
1. Versions first (brain code/noknok, PicoHub app 0.4.1 + stage-1 1.0.0, other modules on main).
2. Put the main `.mpy` set, then the bench `noknok_main.mpy`, plus `s1_x035_100.bin`, `picohub_041.bin`,
   `dev317_restore.py`, `dev317_probe.py` on the brain. On the Pi, in `~/dev/pico/dev317/`: these scripts,
   `force_due.py` (from `../dev298/`), `planx_forensic.sh`.
3. `sh planx_forensic.sh baseline` while healthy (RDPR baseline; option bytes start `a5 5a`). Check the X035
   still answers on I2C afterwards.
4. `setsid nohup bash dev317_run.sh 10 > ~/runs/dev317/run.out 2>&1 < /dev/null &` - one check after ~5 min,
   then only `cat ~/runs/dev317/VERDICT`.
5. Afterwards: main `noknok_main.mpy` back, delete the bench files and the brain's cached X035 stage-1
   (`fw_stage1_3*` in the cache folder), hard reset, check versions, release the rig.

## Reading out a failure (BEFORE any recovery)
The run script already did steps 1-2. Do NOT run `minichlink -p`, `-u`, `-E` or `-w` before step 4: `-p`
mass-erases and destroys the evidence (that is what happened on 2 Dec).
1. `p<i>_probe.txt`: who answers on I2C. Silent everywhere = stage-0 never reached a stage-1; only 0x7E = parked
   in the new stage-1 (then it can still be asked 0xB1/0xB3); 0x7F = app running but unassigned.
2. `forensic_*_final_p<i>_fail.txt`: option bytes at 0x1FFFF800. Byte 0/1 `a5 5a` = not protected; anything else
   = read protection on (the 2 Dec symptom). If protected, the flash reads return errors/zeros: that IS the result.
   If not protected: compare the stage-1 head at 0x08000400 with the first 64 B of `s1_x035_110.bin`
   (`xxd -l 64`), and the stage-0 head with `noknok_stage0_x035.bin`; SRAM head = the handoff cell / last error.
3. Power-cycle J1 once (`shelly.py cycle Test2 --seconds 10`; this also restarts the brain), wait 60 s, run
   `dev317_probe.py` and `planx_forensic.sh final_p<i>_aftercycle` again. Silent after a power cycle = stage-0 also
   fails on a cold boot.
4. Only now recover: `minichlink -p` (if protected), `minichlink -w ~/picohub_swd.bin 0x08000000`, `minichlink -b`;
   the brain's next daily pass brings app 0.4.1 back (or `dev317_restore.py`).
