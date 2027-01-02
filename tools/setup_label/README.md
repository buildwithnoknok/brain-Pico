# Setup code and label for a Pico 2 W brain

`station.py` gives a brain its own setup code (the password of its setup hotspot), checks it and makes the label.
You need Python 3.10+, `pip install pyserial pillow`, and a Pico 2 W on USB.

```
python station.py --sample --printer ADDRESS    # one TEST label: is the right roll in, does it look right?
python station.py --printer ADDRESS             # the real thing; the address is remembered
python station.py --picture FOLDER              # no label printer: the label as a picture
```

`--logo FILE` puts a picture in place of the word noknok (remembered). The noknok logo is a trademark and not part of this repo.

Printer: Brother QL-720NW in the same network, roll DK-11209 (62 x 29 mm). With another roll it should refuse to print and blink red.

## One device

1. Plug in one Pico. Do not press its button. (A Pico that stays silent: hold BOOTSEL while plugging it in.)
2. Wait. The script writes the released brain software, makes the code and lets the brain confirm it (2 to 4 minutes).
3. Answer how many labels you want: `1`, or `2` with one more for the packaging. Scan **each** with the phone camera and join the network it offers.
4. Joined: type `yes`. Stick one label on the underside of the product.
5. Is the Pico in a product with modules? Take all power off once (USB and charger) before you set it up in the app.

| What the script asks or says | Answer |
|---|---|
| "Does this device have its own label, and can you read it?" | `yes`: it keeps its code, nothing is printed. `no`: new code, new labels; destroy old ones |
| "type the brain's name" | the last 4 characters it just showed. Only then are the old code and WiFi erased |
| the phone reads the label but does not join (seen on Android 10) | check the label with a newer phone, see "Android 10" below |
| a label is unreadable | `print` prints the same number again; destroy the earlier ones |
| `STOP: ...` or the power failed halfway | start again with the same Pico |

## Android 10

There the camera app does not join: it stores the network with its password in the phone. From then on the phone uses that stored
password and **ignores whatever code is typed in the noknok app**. So do not scan the label with the camera app on such a phone; type the
code in the noknok app. A check "is a wrong code refused?" counts only on a phone that has never seen this label.

## Your own brain

Use `--picture`, print the picture and delete the file. Or choose a code yourself: 8 to 63 letters or digits in `settings.toml`,
`NOKNOK_SETUP_CODE = "..."`. **Without a code the setup hotspot is open**, and your WiFi password crosses it unprotected during setup.

## What keeps the label valid

| On the device | The label |
|---|---|
| update in the app, factory reset in the app or with a button, normal image (`noknok-brain-recovery.uf2`) | stays valid |
| `-wipe` image, brain software **0.143 or later** on the device before **and** in the file | stays valid: the code has a place of its own that the file does not touch |
| `-wipe` image, an older version in one of the two places | **the hotspot is open.** Older software before: the code is gone, make a new one with the station. Only the file older: the code is back after the next update |
| `NOKNOK_SETUP_CODE = ""` in `settings.toml` | the code is removed on purpose, for good |
| `flash_nuke.uf2`, or any tool that erases the whole chip | the code is gone |

To give a device away, use its own factory reset (app or button), not a file. The station refuses every image that would touch the places
where the brain keeps the code, and every `-wipe` image, whatever the file is called. A file you drag onto the Pico by hand is not checked by anybody.

## Where the code is

In the brain, on the labels and, after the first setup, in the app. The script does not show it and writes it to no file (except
`--picture`). `log.csv` in `noknok/setup-labels` in your home folder holds date, brain name, software version and result. The label goes
to the printer unencrypted over your own network, and whoever has USB access to a brain can read its code.

Tests: `python tools/test_dev348_station.py`; on a bench Pi `tools/bench/bench_dev348_station.py`.
The look of the label is the block "layout" at the top of `label.py`. ESP32-S3 brains are not supported yet.
