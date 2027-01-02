# Changelog - brain-Pico (Pico 2 W brain software)

Newest first. One entry per version bump, written in the same commit as the bump. Format:
`## <version> - <date>` then `- DEV-xx - what changed and why. Breaking: yes/no.`
Convention: Confluence "Development Conventions" (SD space, page 120160257).

## code.py 0.144, noknok_install 1.8.0 - 2027-01-02

- DEV-512 - **a product folder damaged by a power cut no longer blocks every later product switch.** A cut during an install can leave entries in
  the free product folder that can be listed, but not opened or deleted (1 of 20 cuts on a real brain). Every later install then stopped while it
  cleared that folder, until a factory reset and a new setup. Now the brain gives such a folder another name (`/data/bad0`, `bad1` ...) and uses a new
  one. WiFi, settings and the running product are not touched. The simulation found a second kind: the folder looks empty, but files written into
  it are gone. That is noticed after the download, and the next of the three attempts uses a new folder. An optional file lost this way is no longer
  just left out. The space of a folder put aside comes back when the drive is made new, which the brain does by itself when no product is left
  (new setup after a factory reset). Writes happen only during an install (ADR-003). New test `tools/test_dev512_damaged_slot.py`; bench:
  `bench_dev473_store_loss.py switch`. Breaking: no.

## code.py 0.143, noknok_secret 1.1.0 - 2027-01-02

- DEV-507 - **the label with the setup code stays valid after the `-wipe` file and after a power cut** (Pico 2 W). The brain kept the code in
  `settings.toml` and in the Store. The `-wipe` file erases both, and a power cut during a save can empty the Store: then the setup hotspot
  was open. Now a third copy has a flash sector of its own, the last 4 KB of slot B (`0x3A1000`). No image that was ever published writes
  there. Every cold start repairs missing copies before a hotspot can open, so brains in use get theirs at the first start after the update.
  `NOKNOK_SETUP_CODE = ""` removes all copies. The sector is reached through the small module `noknok_keep` in our board folder; no change
  to CircuitPython itself. **A brain image may have 1852 KB at most** (was 1856 KB; build, image tools and `dualbank.flash`). The label station writes and checks
  the third copy and refuses any image that touches it. ESP32-S3: unchanged. New tests `tools/test_dev507_keep.py` (a cut at
  every flash step) and `tools/bench/bench_dev507_keep.py`. Breaking: no.

## code.py 0.142, noknok_update 1.3.1, noknok_orders 1.2.1 - 2027-01-02

- DEV-59 - **the update from noknok 2.0.0 gets through in one go.** Software before 0.140 does not ask for signatures and saves the release
  record without one. After the restart the new software refused that saved record ("it is not signed"): the brain software was
  installed, but the update was reported as failed and tried again only an hour later. Now the record is downloaded once more, with its
  signature, and the update goes on. This does not count as an attempt. Found on a real brain. Test in
  `tools/test_dev505_behind.py`. Breaking: no.

## tools (release repair) - 2027-01-02

- DEV-59 - **a published release can be repaired without the unfinished work on `main`.** `brain-release` also builds commits of `release/*`
  branches, and with `base` all modules and bootloaders come from the signed record of an earlier release, except the parts named in `take`.
  `release_candidate.py` refuses a base without a good signature, a withdrawn number and a part that is older than in a release that was
  public; `NEXT-STEPS.md` shows what changed. `check_images.py` also knows the files of withdrawn releases. Steps: `tools/image/README.md`,
  "Repair a release" and "Take a release back". Tests in `tools/test_dev227_candidate.py`. No change on the brain. Breaking: no.

## code.py 0.141, noknok 1.66.0, noknok_update 1.3.0, noknok_release 1.4.0, noknok_orders 1.2.0 - 2027-01-02

- DEV-505 - **a module that cannot be updated no longer keeps the brain on its old software.** The brain software is the last part of a
  noknok release and was installed only when nothing else was left. One module with an old bootloader therefore stopped it for good. Now
  the other modules and the brain are updated, and the brain says which module stayed behind. It does not claim the release: `release` keeps
  the old number, and `updates.get` has the new field `behind`. A flash that failed is tried again as before, without a second
  brain install. An automatic order for the same release is not kept. When the module is flashed or replaced, the next module check stores
  the number. The release is refused before anything is changed when it is another major than the brain's, or when the module is older than
  the product's `min`. `report` shows the bootloader of each module (`bl`). Brains with 0.131 to 0.140 follow their old rule until they
  have this version: with such a module they need one USB flash, or the module flashed or replaced. New test
  `tools/test_dev505_behind.py`. Breaking: no.

## code.py 0.140, noknok 1.65.0, noknok_signed 1.1.0, noknok_install 1.7.1 - 2027-01-02

- DEV-59 - **a brain with the noknok image installs only what noknok signed** (ADR-018). Until now the check was off everywhere. It is part of the
  software now: an update never changes `settings.toml`, so a switch there would not have reached brains that are already in use. The old line
  `NOKNOK_REQUIRE_SIGNED = 0` no longer switches it off. `NOKNOK_ALLOW_UNSIGNED = 1` does, for benches and your own experiments. Your own
  products (`NOKNOK_DEV_SOURCES`) install as before.
  **A freshly installed brain knows its release:** the image carries the number of the noknok release it was built for
  (`tools/image/release.txt`). A brain on no release takes module firmware from that signed release, no longer from `index.json` on main, and
  stores the number once every part matches. `release_candidate.py` refuses images built for another release. Tests in
  `tools/test_dev397_signed.py` and `tools/test_dev227_candidate.py`. Breaking: yes for benches that install unsigned products from the
  noknok catalog or module firmware from main: add `NOKNOK_ALLOW_UNSIGNED = 1`.

## code.py 0.139, noknok 1.64.0, noknok_guard 1.0.0, noknok_rpc 0.12.0, noknok_feeds 0.3.4, noknok_image_step 1.2.1 - 2027-01-01

- DEV-466 - **a product that froze restarts by itself.** Until now it stood still until somebody pulled the plug. The new `noknok_guard` uses
  the chip's own watchdog: no sign of life for 8 s while the product runs, and the brain restarts. It counts as a strike (event `E30`, park reason `hang`).
  Scripts that wait on purpose keep working without a change, and it is off while the brain joins the WiFi, downloads, searches
  modules or saves. New for products: `with noknok.long_step():` around long work. `NOKNOK_WATCHDOG = "off"` switches it off; `0`, the
  old default, means on now. Not covered: a freeze before the product starts or in its first minute. `mem` shows `guard`. After new brain software
  was tried out, the brain no longer reports a hang that never happened. New tests `tools/test_dev466_guard.py` and `tools/bench/bench_dev466_guard.py`. Breaking: no.

## Tools only - 2027-01-02

- DEV-348 - `tools/setup_label/station.py` asks for one or two labels, clears a brain that was already set up completely (its WiFi file too, not
  only the Store) and no longer takes a Claude setting saved in Windows for an agent session. README: Android 10 phones. The label shows the code in one piece (a typed space
  makes the password wrong in a phone's WiFi settings); labels already printed stay valid. No change on a brain. Breaking: no.

## Tools only - 2027-01-01

- DEV-348 - new: `tools/setup_label/station.py` gives a Pico 2 W its own setup code, lets the brain confirm it and prints two labels with
  a QR code (or makes a picture of the label). It refuses every image that would erase the code of a labelled brain. Host test
  `tools/test_dev348_station.py`, bench script `tools/bench/bench_dev348_station.py`. No change on a brain. Breaking: no.

## code.py 0.138, noknok_rpc 0.11.0, noknok_ble 2.0.1 - 2027-01-01

- DEV-493 - stricter checks on requests from the network: a size limit for replies, setup values are checked for type and length, and
  only the request format the app uses is accepted. The app is unchanged. Statements about the setup hotspot and about pairing corrected
  in the README and the docs. Breaking: no for the app; the accepted request headers are in `docs/provisioning-http-api.md`.

## code.py 0.137, noknok 1.63.1, noknok_install 1.7.0 - 2027-01-01

- DEV-473 - **a power cut during a save no longer costs the installed product.** On a Pico such a cut can empty the whole Store, and with it
  the record of which folder holds the product. The product was then downloaded again, and without internet it did not run at all. Each
  install now writes the record a second time, into the product's own folder (`noknok_slot.json`). It is used only when the Store has none,
  and only if every file still has the checksum from the install; otherwise the product is downloaded as before. Written at an install only:
  a product installed by an older version gets its copy with its next install. A factory reset deletes it. New test
  `tools/test_dev473_slot_copy.py`. Breaking: no.

## code.py 0.136, noknok_orders 1.1.1, noknok_ntp 1.0.1 - 2027-01-01

- DEV-471 - a wrong date no longer stops the updates. The brain saves the time of its last update check; if the clock was wrong and far in
  the future at that moment, the next check came years later. A saved time later than now now counts as "no check yet", so the check is
  due at once. The same for the last automatic update, for an automatic update the brain planned itself and for the next attempt after
  a failed one. A date the customer chose stays. Time servers that name a date from 2100 on are not believed. New bench script
  `tools/bench/bench_dev471_wrong_date.py`. Breaking: no.

## Brain 0.134 published - 2026-12-31

- DEV-227 - image list only: brain 0.134 is the published Pico 2 W image. No change on a brain. Breaking: no.

## code.py 0.134 - 2026-12-31

- DEV-489 - **Pico 2 W: the setup hotspot is itself again after a wrong WiFi password.** The radio went on trying the failed WiFi while the
  hotspot was open. Both share one radio, so the hotspot moved to the router's channel and some answers took up to 20 s or did not come. The
  brain now leaves that WiFi before it opens the hotspot again. The ESP32-S3 is unchanged.
- DEV-490 - **Pico 2 W: an install no longer fails because the WiFi link was lost right after a restart.** After a restart that keeps the radio on, the
  radio reports about 1 s late that it left the WiFi. A join made in that time said "connected" and was gone 5 to 60 ms later, so all
  three install attempts could fail ("no DNS server", OSError 118). The first join now waits until 1.5 s after the restart, and a link that
  does not hold for 0.3 s is joined again.
- DEV-491 - `hello` names CircuitPython as "11.0.0" instead of Python's whole version line. Breaking: no.

## Release pipeline - 2026-12-31

- DEV-227 - the workflow `brain-release` also builds the Pico 2 W image, so its record covers both brains. New input `commit`: builds a brain
  version that is already published again from the same commit. The commit must be on main. No change on a brain. Breaking: no.

## tools/image/check_release.py - 2026-12-31

- DEV-223 - the check of a published release also understands the images with two slots (since 0.131): manifest, Store, and that the drive inside
  the `.uf2` holds only our `settings.toml`. Before, it stopped at the file names. Breaking: no.

## code.py 0.133, noknok_rpc 0.10.2 - 2026-12-30

- DEV-402 - a request that arrives cut off or broken is no longer shown in `status` (`full`) and in the console log, only its length and the
  kind of error. A broken setup request could show the WiFi password there. `last_bad_request` has `len` and `error`, `body` is gone.
- DEV-402 - a request `id` longer than 64 characters is not sent back (`id: null`), and the name of an unknown op is cut at 64. Such a
  reply could get longer than the brain's network can send without a pause. New test `tools/test_dev402_security.py`. Breaking: only for
  a client that uses ids longer than 64 characters; the noknok app does not.

## code.py 0.132, noknok_usb 1.12 - 2026-12-30

- DEV-484 - the problem report can say why a module is missing. The op `report` with `part: "hardware"` gives the PicoHub's power data,
  whether the USB port has power and something plugged in, every USB device that is listed, USB modules waiting in their bootloader, and
  expected, missing and silent modules. The normal report also names the last restart of the chip (`boot.reset`). Older brains
  ignore `part`. Breaking: no.

## code.py 0.131, noknok 1.63.0 - 2026-12-28

- DEV-479 - after a wipe with modules that stayed powered, the setup hotspot opened, closed again after 10 to 15 s (the brain restarted for its
  PicoHub) and opened a second time. The addresses are now repaired, and the restart done, before the hotspot opens. Setup data once accepted
  is kept: no restart of the brain's own before the WiFi join, and `reboot` answers `setup_running` in that time. Breaking: no.

## code.py 0.130, noknok_signed 1.0.3 - 2026-12-28

- DEV-422 - the three public keys that noknok products and releases are signed with. Nothing changes on a brain yet: checking stays
  off (`NOKNOK_REQUIRE_SIGNED = 0`). Otherwise the same as 0.129. Breaking: no.

## code.py 0.129, noknok 1.62.0, noknok_install 1.6.3, noknok_fetch 1.5.1 - 2026-12-27

- Test candidate: DEV-465, DEV-384, DEV-470 and DEV-462 together in one version (their entries: here and 0.126, 0.128, noknok 1.61.1).
- DEV-470 - **more parts of CircuitPython no noknok brain uses are out of the Pico 2 W image** (about 360 KB on top of 0.128). **A speaker or an
  Adafruit screen wired directly to the brain does not work.** Sound comes from the noknok Buzzer, a screen is the noknok Display
  or a supported Qwiic / Stemma QT display board. Out: all `audio...` modules, `synthio`, `displayio` with `terminalio`, `vectorio`,
  `bitmaptools`, `gifio`, `jpegio`, `framebufferio` and the other display modules, `ulab`, and small leftovers: `aesio`, `i2ctarget`,
  `bitops`, `msgpack`, `codeop`, `getpass`, `locale`, `atexit`, `warnings`, native code in `.mpy` files. The pin modules (`keypad`, `touchio`,
  `rotaryio` ...), `usb_hid`, `usb_midi` and `alarm` stay in. ESP32-S3: `hardwarekey`, `cryptography`, `memorymap`, the same small
  Python modules and three unused Bluetooth files are out.
- DEV-470 - functions nothing used are gone: the setup calls `POST /roles/detect` and `POST /roles/save` (use `/roles/assign`),
  `noknok.set_event_hook()`, `Conductor.save_roles()`, `noknok_install.product_path()`; `largest_free_block()` moved to its bench script.
  Breaking: only for an own product or script that uses one of these; no noknok product and not the noknok app does.
- DEV-462 - ESP32-S3: several Ctrl-C in a row on the console no longer crash the brain (CircuitPython patch 0008). Breaking: no.
- Bench: two scripts for crashes of the ESP32-S3 brain, `bench_s3_ctrlc.py` (bursts of Ctrl-C, also to an official CircuitPython) and
  `bench_s3_hardfault.py` (compares two images with the product running), host test `test_bench_s3_hardfault.py`; `bench_dev387_router.py`
  also takes a Pico as the router, new `bench_home_wifi.py` (a night on the usual WiFi).
- Bench: `bench_dev415_two_resets.py` also runs on ESP32-S3 images without `memorymap`: normal restart and safe mode asked for by the program;
  it says that the simulated power dip did not run. New host test `test_bench_dev415.py`.

## code.py 0.128 - 2026-12-27

- DEV-470 - **the Pico 2 W brain image is about 190 KB smaller**, so that brains can still get new features and security fixes: an image must
  fit its fixed place in the flash. Out, because no noknok brain uses it: the web workflow (`circuitpython.local`), Bluetooth over an extra
  chip (`_bleio`) with the `adafruit_ble` library, `picodvi`, `picogame`, `_eve`, `rgbmatrix`, `imagecapture`, `qrio`, `usb_video`,
  `usb_audio`, `floppyio`. Audio, `ulab`, displays and the pin modules stay in on the Pico; the ESP32-S3 has never had them. The program
  itself is unchanged, and so is the ESP32-S3 image apart from the version. New test: `tools/test_dev470_image_parts.py`.
  Breaking: only for an own product on a Pico 2 W that imports one of these modules; no noknok product does.

## code.py 0.126, noknok_ntp 1.0.0 (new), noknok_clock 1.3.0 - 2026-12-27

- DEV-465 - **the product no longer stands still when the WiFi has no internet.** After joining, the brain asked for the time and the product
  waited about 27 s: `adafruit_ntp` looks up four server names one after the other, and CircuitPython's name lookup blocks for about 7 s per
  name without a time limit. Products with a clock had the same pause every 15 min. Now `noknok_ntp` asks in small steps that never wait
  (Pico 2 W and ESP32-S3 the same). New: without an answer the brain asks again every 5 min; before, it asked only at the next join.
  The boot, before the product, waits for the time 6 s at most (was about 27 s). Answers that do not fit the question are refused.
  `adafruit_ntp` is no longer part of the brain image (the image's size limit; no noknok product uses it). Breaking: only for an own
  product that imports `adafruit_ntp`: put the library next to it, or better read the brain's clock (`noknok_clock`).

## noknok 1.61.1, noknok_feeds 0.3.3, noknok_thirdparty 0.4.1 - 2026-12-27

- DEV-384 - the maker agent guide explains more calls: `Settings.get/update/all`, `Feeds`, `FeedError` and the readings of the third-party
  boards (values, units, when None, an example). Wrong argument name in the guide fixed: `attach(c, assign_map=...)`. Docstrings only,
  the brain runs the same code. Breaking: no.

## code.py 0.125 - 2026-12-27

- Test candidate: 0.113 to 0.124 together in one version (DEV-387, DEV-238, DEV-453, DEV-210, DEV-217, DEV-452, DEV-359, DEV-454, DEV-457,
  DEV-458). No other change. Breaking: no.

## code.py 0.124, noknok_image_step 1.2.0 - 2026-12-26

- DEV-458 - **a short WiFi dropout no longer ends the update of the brain software.** The download goes on where it
  stopped, in the same start: up to 3 tries, inside the same time limit of 7 minutes. When the router does not answer, the
  brain joins the WiFi again first. Before, one dropout meant waiting an hour. A refused file (wrong size, version or
  sha256) is not tried again. `hello.image.last.why` says what happened ("the server did not answer") instead of
  "ENOMEM". A file whose size is wrong is now refused before anything is written. Pico: the memory kept for HTTPS is free
  when this download starts (it was not; a handshake without it can take 19 s). Breaking: no.
- Bench: `bench_brain_update.py` p11 breaks the line once, twice and three times and leaves one request without an answer.

## code.py 0.123.1 - 2026-12-26

- DEV-457 (review) - the second copy of the paired phones is now the first thing a fresh start writes. The start markers (failed starts, new
  WiFi, repair) are in the same flash sector as the Store and were written before it, so a power cut in the first start after the update could
  still lose the pairing. Test: the same file, now with the real start code. Breaking: no.

## code.py 0.123, noknok_pair 1.1.0 - 2026-12-26

- DEV-457 - **a power cut during a save no longer unpairs the phones on a Pico 2 W.** The paired phones have a second copy in
  `/data/wifi.json`, encrypted like the WiFi password. If the Store is lost, the brain takes them from there at the next start, before it
  answers any request: the same phone works on without a new setup, and requests without a signature stay refused. The copy is made at the
  setup, when a further phone is paired, and once at the next start of a brain that was set up before. A factory reset deletes both
  copies. Test: `tools/test_dev457_pair_copy.py` (a power cut at every single write). Not yet on a brain. Breaking: no.

## code.py 0.122 - 2026-12-26

- DEV-454 - **the product is back sooner after a power cut that damaged it.** When the first three WiFi joins failed, a brain without its
  product opened the setup hotspot and waited 5 minutes, also with the WiFi in range. At a weak signal (-70 dBm) every third or fourth join
  fails by chance, so this hit 3 of 30 cuts. Now the brain looks for networks first, as it did anyway, and tries up to 5 more joins if the
  saved one is there (at most about 35 s) before it opens the hotspot. Unchanged: network not in range, wrong password, a product that
  is there, and the hotspot itself, which is never interrupted for this. Test: `tools/test_dev437_power_cut.py` part 4.
  Not yet on a brain. Breaking: no.

## code.py 0.121, noknok 1.61.0 - 2026-12-26

- DEV-210 - **one press on the device no longer costs the customer the rest of the lost settings.** After a power cut wiped the
  settings, `origin` now stays `lost` until a restore or a reset. The brain remembers which settings were touched since, on the device or in
  the app, also when the chosen value equals the default, and a restore (`settings.set` with `restore: true`) puts back only the
  others; the reply names the ones it left alone in `kept`. The list is part of the settings record and saved with the values.
  A restore ends `lost` also when nothing was left to put back. Test: `tools/test_dev210_settings_state.py`. Not yet on a brain.
  Breaking: no (`lost` is not on any released brain yet).

## code.py 0.120, noknok 1.60.1 - 2026-12-26

- DEV-359 - a USB module that comes back as its app instead of in its bootloader is asked for its read protection again before the visit
  is repeated. Before, one protected in between still got the bootloader update. Test: `tools/test_usb_stage1.py`.
- DEV-210 - a product without settings says `origin: none` after a loss, not `lost` for ever. A product with settings says `lost` from
  the moment it has declared them (`none` for the first seconds of a start); a `restore` before that is `rejected`, try again.
  Test: `tools/test_dev210_settings_state.py`. Not yet on a brain. Breaking: no.

## code.py 0.119 - 2026-12-26

- DEV-210 / DEV-217 - **an app can put lost settings back safely.** `settings.get`, `settings.set` and `settings.reset` (scope `product`) also
  reply `origin`, `epoch` and `gen`, so the settings page sees a loss without another request. `settings.set` takes `restore: true`:
  applied only while `origin` is `lost`, else nothing changes and the reply is `ok:false, error:"not_lost"`, so a knob turned after the
  loss or a second phone is never overwritten. Test: `tools/test_dev210_settings_state.py`. Not yet on a brain.
  Breaking: no (new fields and a new option only).

## code.py 0.118 - 2026-12-26

- DEV-359 - **a read-protected module that needs a newer bootloader raises alert E11** ("a module needs a service update" in the app;
  buzzer / red flash once per published version). It goes away when the module has the published bootloader. A module that cannot
  say whether it is protected is only noted in the log: today that is every module. Test: `tools/test_stage1_bus.py`.
  Not yet on a brain. Breaking: no.

## code.py 0.117, noknok 1.60.0 - 2026-12-26

- DEV-359 - **a bootloader update goes only to a module that says its flash is not read-protected.** On a read-protected module a
  new stage-1 leaves it dead until it gets a programming clamp. The brain now asks the module's app right before the update
  (`0xB5`, 3 bytes `[0xB5, state, state ^ 0xFF]`, `0x01` = not protected, `0x02` = protected). Protected, no answer or an unclear
  answer = no bootloader update, I2C and USB alike; the module keeps running and still gets app updates.
  **No released module firmware answers `0xB5` yet, so until it does no module gets a bootloader update.** The bench scripts
  `bench_conductor_stage1.py` and `bench_stage1_rollout.py` need such a module too. New: `Conductor.flash_protection()`.
  Tests: `tools/test_stage1_bus.py`, `tools/test_usb_stage1.py`. Not yet on a brain. Breaking: no.

## code.py 0.116 - 2026-12-26

- DEV-452 - **the crash record names every missing part.** `report.crash.missing` (saved when a product stops) now lists
  third-party boards too, and a type once per missing piece: two LED Buttons gone = `["led_button", "led_button"]`. Before, a missing
  board was not named and two modules of a type looked like one. Same field, still a list of types, so an app that does not
  know the change names each part as before (a type twice when two are gone). Test: `tools/test_dev212_alerts.py`.
  Not yet on a brain. Breaking: no.

## code.py 0.115, noknok 1.59.0 - 2026-12-26

- DEV-210 - **the app can see that a power cut wiped the settings.** On a Pico 2 W a cut during a save loses everything saved in nvm,
  and the product silently went back to its defaults. `hello` and the default `status` now carry `settings` `{origin, epoch, gen, seq}`:
  `origin` is `installed`, `stored`, `lost` or `none`. `lost` stays until somebody changes a value or an app puts them back, and
  costs no extra write. The ESP32-S3 image keeps the old settings at such a cut since 0.108. Rules:
  [docs/provisioning-http-api.md](docs/provisioning-http-api.md#settings-state-hellosettings).
- Also fixed: after a failed save the next try reported success without writing.
  Test: `tools/test_dev210_settings_state.py`. Not yet on a brain. Breaking: no (new fields only).

## code.py 0.114 - 2026-12-26

- DEV-453 - **ESP32-S3: after a failed setup try the phone gets back on the setup hotspot.** The hotspot came back, but gave no
  address, so neither the setup page nor the app reached the brain until a restart. Since 0.32 we stopped the hotspot's address
  service by hand; the Pico needs that, but on the ESP32-S3 the service ends with the hotspot by itself, and one stopped by hand
  stays off. Now only the Pico does it. The hotspot for a new WiFi uses the same code. Test: `tools/test_setup_join.py`,
  `tools/test_dev418_rewifi.py`. Not yet on a brain. Breaking: no.

## code.py 0.113, noknok_rpc 0.10.1, noknok_feeds 0.3.2 - 2026-12-26

- DEV-387, DEV-238 - two faults of 0.112 with routers that do not answer pings, found in the review before it was merged.
  **The work after a join is no longer lost:** after a router restart the brain was online, but never fetched the time and never marked
  the daily update check. **No endless rejoins on a good link:** when a router stopped answering pings, the brain left the WiFi
  for about 4 s every 15 minutes, 98 times a day; now 5 times in the first half hour, then once every 6 hours. Answers to a
  product's fetches and from the time server now also count as a working link, not only requests from the app.
  Test: `tools/test_dev387_deaf_link.py`. Not yet on a brain. Breaking: no.

## code.py 0.112, noknok_rpc 0.10.0 - 2026-12-26

- DEV-387, DEV-238 - **a brain whose WiFi says "connected" but passes no traffic recovers by itself.** Until now it looked dead in
  the app until someone unplugged it: the link watch only asked the radio, and `connect()` does nothing while the radio says
  "connected". Now 8 missed router pings in a row (one every 30 s, after a miss every 5 s) count as a dead link: the brain leaves the
  network, joins again in the background and restarts the app channel, on the computer about 40 s after the link died. Pauses between
  such rejoins grow from 1 to 15 minutes. No endless rejoins on a router that does not answer pings: a request from the app counts as a
  working link, and a router that never answered gets 2 rejoins at most. New: `link.dead`, a `[WIFI]` line in the event history.
  Likely cause on the Pico: the WiFi driver can keep saying "connected" after the router ended the connection
  (georgerobotics/cyw43-driver pull request 180, not merged yet). Test: `tools/test_dev387_deaf_link.py`. Not yet on a brain.
  Breaking: no.

## Bench tools (no brain change) - 2026-12-27

- DEV-444 - **`tools/image/bench_flash_image.sh` flashes one named Pico.** It took the first console and the first RP2350
  drive it found. Now `PICO_SERIAL` names the board, with two Picos and no name it stops before touching either, and drive and
  console come from that board's own USB connection. Host test `tools/test_dev444_flash_board.py`. Breaking: only on a host
  with two Picos, and the script needs the repo's `tools/` folder around it.

## Image check (no brain change) - 2026-12-26

- DEV-449 - the issue of a red image check says in its first words what happened: "A PUBLISHED IMAGE DIFFERS" (release, file,
  what differs) or "COULD NOT CHECK". New: a trial of the alarm that touches no release (`-f test=replaced` or
  `test=unreachable`), with its own issue title. Breaking: no.

## Bench tools (no brain change) - 2026-12-25

- DEV-441 - **host tests stay off the PC's own `/data` and `/wifi.json`.** `tools/hostfs.py` gives a test its own empty
  brain drive and fails it if it reaches the real one; 13 tests use it. `python -I tools/hostfs.py` runs every host test
  under that watch. Breaking: no.
- DEV-442 - **bench scripts no longer take the first Pico they find.** `tools/pico.py` holds one rule: with two Picos
  and no `PICO_SERIAL` it stops, and a script stays on its board while that board resets. New: `pico.py serial` for shell
  scripts. Breaking: only on a host with two Picos, where the name is now required. A copied bench script needs the
  current `pico.py`.

## Image check (no brain change) - 2026-12-25 (3)

- DEV-440 - **a red image check reaches somebody.** When the job `brain-images` fails, it opens one issue in this repository
  or comments on the open one. A file added to a finished release that was switched to pre-release is now reported. A
  cut-off or unreadable answer from GitHub ends as "COULD NOT CHECK", not as a program error. Breaking: no.
- DEV-439 - `tools/test_dev409_orders.py` uses its own temporary folder, not the `/data` of the PC. Breaking: no.

## Image check (no brain change) - 2026-12-25 (2)

- DEV-433 - **a replaced recovery image is noticed.** `tools/image/check_images.py` compares every image of the releases with
  the signed release records and `tools/image/published.json`; the workflow `brain-images` runs it every day and after a
  change of a release. `nk_sign.py` shows these images before a release is signed. `check_release.py` also takes tags
  that end in `-r2`. Breaking: no.

## Signing tools (no brain change) - 2026-12-25

- DEV-438 - `nk_sign.py sign` shows the whole file first (for `keys` the number and both new key ids), refuses a file that
  does not fit the kind, asks for `SIGN`, and only then for the passphrase. `sign`, `catalog` and `keygen` need a person at a
  keyboard. Test keys have their own way: `sign ... --test-key` asks nothing and takes only a key without a passphrase.
  `keygen` wants at least 16 visible characters with single spaces. New: `check` tries a key file and its passphrase
  without signing. Breaking: only for scripts that sign with a test key, they need `--test-key` now.

## code.py 0.112, ESP32-S3 image - 2026-12-26

- DEV-447 - **ESP32-S3: a wrong WiFi password is named again.** On the bench 0.111 only said "Unknown failure 1" after the full
  15 s, because the time limit ended in the middle of a retry and the reason of the failed try was forgotten. Now the call
  reports it ("Authentication failure"), still on time, so setup does not need its second try to know. Bench results of the
  rest of the patch (two ESP32-S3-Zero): right after wrong password joined every time, `connect()` never later than its limit,
  also without a DHCP answer. This last fix ran on one ESP32-S3-Zero: named in 10 of 10 (limits 8 and 15 s). Breaking: no.

## code.py 0.111, Pico 2 W image with two slots - 2026-12-26

- DEV-448 - **Pico 2 W: the right WiFi password works after a wrong one.** CircuitPython fixed this on 25 December, too late for
  11.0.1; we take the official change unmodified (patches `raspberrypi/0003` and `0004`) until a release has it. Without it, the
  project measured only 8 good joins of 36 after a wrong password. Not yet on a brain. Breaking: no.

## code.py 0.110, ESP32-S3 image - 2026-12-26

- DEV-447 - **ESP32-S3: our WiFi patch no longer ignores a corrected password.** `wifi.radio.connect(timeout=...)` still
  returns at its time limit and lets the join finish in the background. New: the next `connect()` stops a join that is still
  running and uses its own network and password; before, the radio kept the old ones. The same goes for a router that never
  gives an address. A `connect()` with the same data now also starts the join again instead of leaving the running one alone.
  `connect()` without a time limit is unchanged. Test with the real code and a simulated radio: `tools/wifi_connect`.
  Bench results: see 0.112. Breaking: no.

## code.py 0.109, noknok 1.58.4, images with two slots (Pico 2 W, ESP32-S3) - 2026-12-25

- DEV-415 - **an official CircuitPython option replaces our own patch for the loose-plug fault (0.106).**
  `CIRCUITPY_SKIP_SAFE_MODE_WAIT = 1` in both board files; patch `espressif/0005` is gone. CircuitPython no longer waits a
  second for a second reset or the BOOT button, so a loose plug still cannot leave the brain dark. New: the BOOT button does not open
  safe mode any more, and the brain starts about a second earlier. Crashes and power dips still go through `safemode.py`.
  What to do when your own program locks the brain up: [tools/image/README.md](tools/image/README.md#your-own-program-locks-the-brain-up).
  Breaking: only for makers who used BOOT to open safe mode.
- DEV-415 - the module search listens until 2.9 s after a hard reset. With the earlier start, a newly added module that reports
  late would have been missed at every plug-in. Test: `tools/test_dev388_active_set.py`. Breaking: no.
  Both checked on a computer, not yet on a brain.

## code.py 0.108, noknok 1.58.3, safemode.py, ESP32-S3 image on CircuitPython 11.0.1 - 2026-12-25

- DEV-445 - **ESP32-S3: a power cut during a save no longer loses WiFi, pairing and settings.** CircuitPython 11.0.0 erased
  everything saved before it wrote the new version. The image is now built on 11.0.1, which writes the new version first,
  plus two official fixes that came too late for 11.0.1: Espressif's for a second way to lose the data (patch 0006) and
  CircuitPython's for a crash at power-on (patch 0007). `noknok.nvm_ready()` keeps the upper half of the 8 KB empty, so two
  copies always fit, and makes going back to an older image safe. The first start after the update writes once.
  The Pico is not affected and stays on 11.0.0. Checked in a simulation with the real code and a power cut at every step
  (`tools/nvm_cut`) and on two ESP32-S3-Zero: 24 and 31 real power cuts inside a save, nothing lost. Breaking: no.

## code.py 0.107, noknok 1.58.2, noknok_install 1.6.2 - 2026-12-25

- DEV-443 - **a damaged drive is repaired, not only the product on it.** After a power cut damaged the file table, the brain
  downloaded its product again but the drive stayed damaged for good. Now, when the installed product is missing or damaged
  and the brain is online, it reads the whole drive first. A file or folder that cannot be read, or files that lie on top
  of each other, seen again after a restart: the drive is made new and the product downloaded. Wrong content or lost space
  alone never does that. WiFi, pairing and app settings stay (they are not on the drive). Your own lines in `settings.toml` are
  kept too (without comments); if they are longer than 1 KB the drive is not made new. Other files of your own on the
  drive are lost. A power cut while the drive is made new is noticed and repaired. Only with the noknok program inside the
  image. Checked in a simulation with a power cut at every step, not yet on a brain. Breaking: no.

## code.py 0.106, images with two slots (Pico 2 W, ESP32-S3) - 2026-12-25

- DEV-415 - **a loose plug no longer leaves the brain dark.** A second reset or a short power dip in the first second of a
  start opened CircuitPython's "user" safe mode: no product, no WiFi. Patch `tools/cpbuild/patches/espressif/0005-*.patch`
  (used by both images) removes only that trigger. The BOOT button in the first second still opens safe mode; crashes and
  power dips still go through `safemode.py`. Gone: safe mode by pressing RESET twice. Built and checked on a computer,
  not yet on a brain. Breaking: no.

## code.py 0.105, Pico 2 W image with two slots - 2026-12-25

- DEV-428 - **the Pico's protected setup hotspot announces WPA2 only.** The WiFi driver also switched on WPA1 (with AES).
  Patch `tools/cpbuild/patches/raspberrypi/0002-cyw43-ap-wpa2-only.patch`; the brain program itself is unchanged.
  Only in the new Pico image, not in the older one that runs the program from the drive. Breaking: no.

## code.py 0.104, noknok 1.58.1, noknok_install 1.6.1, noknok_update 1.2.0, boot.py - 2026-12-25

- DEV-437 - **a power cut during an install repairs itself.** A Pico's drive rewrites 4 KB at a time, so a cut can damage
  files that were not being written, on an old Pico image even the noknok program itself. With the program inside the
  image (ESP32-S3, new Pico 2 W image) only the drive is at risk, and the brain now repairs it over WiFi. The installed
  product files are checked at every start against checksums saved at the install and downloaded again when damaged (not
  while the drive is visible to a PC). A drive that fails its own write test in two starts is made new, once, and
  never while the installed product is in order; network errors and a full drive never count. A full drive first gives up the
  module firmware cache. A settings.toml with bytes no editor writes, or that cannot be read, is replaced by the default (the
  first old one stays as settings.old). A brain without its product tries the saved WiFi again after 5 minutes, after a failed
  download in 1 hour, later once a day, instead of waiting in setup mode. Brains that run the program from the drive behave as before and are not protected: use the new image.
  Two formats without effect are the end. Pico 2 W: a power cut
  while the saved settings move to their new place can no longer lose them. (0.101 to 0.103 were builds for review and bench.) `NOKNOK_SLOT_CHECK = 0` allows editing installed product files on a bench brain. Breaking: no.

## code.py 0.100, noknok_image_step 1.1.0, noknok_board 1.0.2, Pico 2 W image with two slots - 2026-12-24

- DEV-223 - **Pico 2 W: two copies of the brain software.** Own board `noknok_pico2w`: two slots of 1856 KB, the saved
  settings and a 372 KB drive behind both, the noknok program inside the image. An update goes into the spare slot with the
  same calls as on the ESP32-S3 (`dualbank.flash/switch/confirm/info`). The new software runs once and has 45 seconds
  to confirm itself; after a crash, a hang or a power cut the old one is back by itself (RP2350 boot ROM). New workflow
  `brain-pico-image`, installed once with BOOTSEL. **Breaking: yes, for the Pico 2 W:** the flash is divided differently, so
  every Pico brain has to be installed once by hand with the new `.uf2`. WiFi and settings are kept, the drive is
  made new and the brain downloads its product again. Until then a Pico with the old image works as before.

## code.py 0.99.2, noknok_image_step 1.0.1 - 2026-12-24

- DEV-436 - **new brain software that cannot read the saved WiFi data falls back.** Its self-test took the brain for
  "not set up", confirmed itself and opened setup mode. An ordered update is only downloaded over WiFi, so missing WiFi
  data is now a failed self-test: the old software comes back and the product runs on. A brain that was never set up,
  or that the customer reset, still confirms as before. Works for updates from 0.99 on. Breaking: no.

## Release pipeline (no brain change) - 2026-12-24

- DEV-227 - workflow `brain-release` + `tools/image/release_candidate.py`: builds the ESP32-S3 slot image, puts it into an
  unsigned release record with all module firmware and leaves everything ready to sign as an artifact. It publishes
  nothing. `verify` checks files and signature after signing. Breaking: no.

## Signing tools (no brain change) - 2026-12-24 (2)

- DEV-424 - `nk_sign.py keygen` refuses an empty passphrase; only `testkey` writes a key without one. `nk_sign.py` and
  `ci_verify.py` show text from a file escaped, so a manifest cannot erase, fake or pad away a line of the list that is
  approved, or write its own line into the CI log. `sign` refuses a manifest or record that is not JSON. Only `manifests/catalog.json` is skipped,
  not every file of that name. Breaking: no.

## code.py 0.99.1, noknok_rpc 0.9.1 - 2026-12-24

- DEV-418 - **ESP32-S3: a corrected WiFi password works.** After a wrong password the S3's radio kept trying it and
  ignored the right one for the same network until the next restart, in the first setup and in the new-WiFi hotspot.
  Now the station part is restarted (1 ms, the hotspot stays up) when the same network gets another password. The
  Pico never had this. Breaking: no.

## code.py 0.99, noknok_image_step 1.0.0 (new) - 2026-12-24

- DEV-226 - **an ESP32-S3 brain can replace its own software.** The last part of a release (`updates.set` with
  `release`): the new image is streamed over WiFi into the spare slot, never onto the drive. Size, sha256 and version
  must match the signed record, the slot is read back, then the brain switches. The new software tests itself (Store,
  the modules that were there before, WiFi) and confirms. If it crashes, hangs, loses power or fails the test, the old
  software comes back by itself. That counts as one of the order's 3 attempts. A product, WiFi, roles and settings are
  not touched. `hello.image` = slot, version and how the last update ended.
- DEV-226 - `NOKNOK_BENCH_RELEASES` (settings.toml, bench only): another address for release records. Signatures are
  checked all the same. noknok_release 1.3.0, noknok_update 1.1.0. CircuitPython patch 0004: an image that failed once
  may be installed again. Breaking: no.

## code.py 0.98, noknok 1.58, noknok_install 1.5.1, ESP32-S3 image - 2026-12-24

- DEV-224 - **ESP32-S3: two copies of the brain software.** Own board `noknok_s3_zero`: two slots of 1856 KB, a 320 KB
  drive. A new image has 45 s to call `dualbank.confirm()`, otherwise the brain restarts into the old one, also after a
  hang. `dualbank.info()` tells slot, version and state. **Breaking for the ESP32-S3: every S3 brain is flashed once
  over serial or the browser page (new partition table). WiFi and settings survive, the drive is made new and the
  product is downloaded again.**
- DEV-225 - **the noknok program is part of the ESP32-S3 image** and wins over files on the drive; the drive may be
  empty. One command builds it (`tools/cpbuild/build_s3.sh`), two builds of one commit are byte-identical, the recovery
  page is made from it (`build_brain_s3.py --board zero-slots`). A running product has about 57 KB more free memory
  (in use 127 KB -> 70 KB). `noknok.own_image()` is true there, so automatic updates (DEV-409) are possible.
- DEV-225 - **ESP32-S3: updates of I2C modules failed at the last check** ("timeout waiting for READY", module left in its
  bootloader). On the S3 one status read blocks for 2 s while the module works on its flash, and the limit was 2 s
  (measured: 2.03 s). `module_flasher.py` now waits up to 5 s and always looks once more after a slow read. The Pico was
  not affected. Host test `tools/test_dev225_slow_read.py`. Breaking: no.
- DEV-421 - ESP32-S3 with the USB host on: the filesystem is read-only to the program again after a hard restart
  (CircuitPython opened it after `boot.py`). `noknok.lock_fs()` runs before anything else. Breaking: no.

## code.py 0.97, noknok 1.57, noknok_rpc 0.9.0, noknok_update 1.0.1, noknok_rewifi 1.0.0 (new) - 2026-12-24

- DEV-418 - **new WiFi without a button.** A brain that could not get on its WiFi for 3 minutes after it was plugged in
  opens its password-protected hotspot for 10 minutes, once per plug-in, only to change the WiFi. The product keeps
  running and the old WiFi keeps being tried; the hotspot closes when the brain is on WiFi. Over this hotspot the brain
  answers `hello`, `wifi.scan` and the new op `wifi.change`, nothing else. The new WiFi is saved only after it worked;
  product, settings and paired phones stay. No setup code on the brain = no hotspot. New key `hello.setup.wifi_change`.
  New file `noknok_rewifi.py`, loaded only when needed. New marker byte `nvm[27]`. Breaking: no.
- DEV-427 - **one restart on the Pico 2 W after that hotspot** (decision D-052). Once the brain is back on WiFi it
  restarts once, because its internet stays dead after a hotspot until a hard restart (DEV-47). The ESP32-S3 does not
  need it and does not restart. Breaking: no.
- DEV-429 - **a release update now also gets the firmware of I2C modules the product does not list.** Before, the brain
  did not download it and the update failed on every attempt. Breaking: no.
- DEV-429 - Pico 2 W: a release update frees the memory reserved for HTTPS before it downloads. Before, the secure
  connection could take about 19 s and the server hung up, on every attempt. Breaking: no.

## Signing tools (no brain change) - 2026-12-24

- DEV-401 - `tools/signing/nk_sign.py catalog` lists every catalog product without a good signature and signs them all in one
  go, after showing product, version and every file. New `tools/signing/ci_verify.py`: the check that runs in the CI of
  poc and Ecosystem, with the brain's own code. Missing signatures are warnings until the real keys exist. Host test
  `tools/test_dev401_catalog.py`. Breaking: no.

## code.py 0.96, noknok 1.56, noknok_rpc 0.8.1 - 2026-12-24

- DEV-399 - **date on every brain.** The date is valid after internet time (NTP after a join) or after the app sends its
  time with the new core op `time.set` (internet time wins). RAM only: invalid again after a power cut. Products read
  `noknok.time_valid()`; `hello.time` says `{valid, source, utc}`. Update orders now run with the app's date too.
  `time.set` also takes `utc_offset` and saves it for the night window of automatic updates when it changed (also on
  a brain without app controls). Breaking: no.
- DEV-399 - **newcomers (H6).** A module that is not part of the product is reported once ever: an event line and
  `hello.newcomers`. The running product is not touched. Breaking: no.
- DEV-399 - **faster WiFi join** on a brain that was never online since power-on: the next try comes after 5, 10, 20,
  40 s, then every 60 s (was 30 s, so the Pico joined only about 30 s after power-on). On the ESP32-S3 the link counts
  as up only once it has an address (a join that finishes in the background shows 0.0.0.0 until DHCP). An internet
  time request that times out after the join no longer marks the daily update check due, which sent the next start
  down the slow full path (about 11.5 s instead of 3.4 s on the ESP32-S3). Breaking: no.
- DEV-407 - **no needless hard reset after an address repair.** The brain restarts for a fresh USB host only when the
  carrier board's power manager really restarted (its reset cause is no longer power-on), which is when its USB port
  lost power. A repair of other modules no longer costs about 4 s of start time. Breaking: no.

## code.py 0.95, noknok 1.55, noknok_update 1.0.0 (new) - 2026-12-23

- DEV-396 - **3 attempts, then a defined end.** A first install that fails three times opens the setup hotspot and
  `hello.setup.last_install` says why. A product switch that fails three times keeps the old product. An attempt is counted
  before it starts, so a power cut counts too. A refused product is not tried again.
- DEV-396 - **release updates work** (`updates.set` with `release`): the brain gets and checks every part first, restarts,
  installs from its cache without network, and stores the release number last. One bad part = nothing is installed.
  A release that needs newer brain software is refused until the image step exists (DEV-226).
- DEV-396 - a product whose `noknok` field asks for a newer release **brings that release first**. Before, it was refused.
- DEV-396 - a brain on a release takes module firmware from that release, not the newest one. No release is published yet,
  so nothing changes for today's brains.
- DEV-396 - every download has a time limit; an attempt ends within 3 minutes.
  noknok_install 1.5.0, noknok_release 1.2.0, noknok_signed 1.0.2, noknok_fetch 1.5.0, noknok_orders 1.1.0. Breaking: no.

## code.py 0.94, noknok 1.54, noknok_secret 1.0.0 (new) - 2026-12-23

- DEV-398 - **setup code**: `NOKNOK_SETUP_CODE` in `settings.toml` (8 to 63 letters or digits) is the password of the setup
  hotspot (WPA2 only) and the code for setup over Bluetooth. The brain keeps a copy, so a lost `settings.toml` does not open
  the hotspot. A factory reset keeps it, `NOKNOK_SETUP_CODE = ""` removes it. Without a code the hotspot stays open, as before;
  `hello.setup.protected` says which.
- DEV-398 - the saved **WiFi password is encrypted** with a key from the chip's own ID (new `noknok_secret.py`), in `wifi.json`
  and in the Store copy. A brain set up before is converted at its first start; a power cut during that is safe. This hides
  the password from copied files, dumps and logs. It does not protect against someone with USB access or a hostile product,
  and old flash sectors may still hold the text a file had before.
- DEV-398 - **module search as soon as setup mode is up**, while the setup pages and Bluetooth keep answering. Result:
  `hello.setup.search` (`null` / `searching` / `done` / `failed`), then `status.modules`. New op `setup.search` searches again.
  During a search `roles.assign` answers `timeout` at once.
- Bench: `tools/bench/setup_code.py` puts the shared bench setup code on a brain without showing it.
- Host-tested only (`tools/test_dev398_setup_security.py`), not run on a brain yet. **Breaking: no without a setup code.**
  With one, the app must be able to ask for it (DEV-346). **Going back** to brain software before 0.94 loses the WiFi: it
  cannot read the encrypted password, so the brain must be set up again.

## code.py 0.93, noknok 1.53, noknok_orders 1.0.0 (new) - 2026-12-23

- DEV-409 - **update orders.** The app orders a product update for now or for a later time (`updates.set`, `updates.get`).
  An order missed because the brain was unplugged runs once the date is known. Three failed attempts end it. The brain
  installs the version it finds at the product's own address; WiFi, settings and roles stay.
- DEV-409 - **automatic-updates switch**, on by default. Off also stops the daily module update. Automatic orders and a
  check every 6 months run only at night (02:00 to 05:00 local time, random start), only while the product is not in use,
  and only on a brain whose software is part of the image. No such brain exists yet, so nothing changes today.
  Products can call `noknok.in_use(seconds)`.
- DEV-409 - a **factory reset** now also deletes a pending product switch, the approval of an unsigned product, crash data,
  the hand-set clock and all update orders, and switches automatic updates on. Module history stays.
- DEV-409 - `NOKNOK_SWITCH_RESETS = 1` makes a product switch a factory reset. Default 0 until the app warns the customer;
  `hello.switch_resets` tells the app. Breaking: no while the setting is 0.

## code.py 0.92, noknok_install 1.4.1, noknok_signed 1.0.1 - 2026-12-23

- DEV-397 - a **paired phone** (DEV-35) may approve one unsigned product for a product switch on the home WiFi
  (`provision` with `approve_unsigned`). Until now only during setup. The approval counts for that switch and replaces
  the old one only when the new product is installed. An unpaired brain still refuses. Breaking: no.

## code.py 0.91, noknok_pair 1.0.0 (new), noknok_rpc 0.8.0, noknok 1.52 - 2026-12-23

- DEV-35 - **Only paired phones can command a brain** (ADR-018 decision R). New `noknok_pair.py`: op `pair` (setup
  mode only: hotspot or setup Bluetooth) gives each phone its own 32-byte secret, up to 4 phones (`pair_full`). A brain
  with a paired phone answers every op except `hello` and `pair` only when the request is signed: HMAC-SHA256 over a
  per-boot random value (`hello.auth.boot`), a counter that must go up and the op + its args (`argj`). The counter is
  RAM only, so a normal request writes nothing (ADR-003); a restart makes old signatures useless. Refusals say why
  (`unauthorized` + `reason`). The old form endpoints (`/connect`, `/roles/*`) answer 401 on a paired brain outside
  setup mode. Setup mode stays open (the setup code protects it). The app controls (DEV-356) are on for a paired
  brain without `NOKNOK_APP_CONTROLS`. Factory reset forgets every phone (`pair` in `_RESET_KEYS`, noknok 1.52). The
  key is in no log, `status` or `report`. `noknok_rpc` 0.8.0: `authorize()` may return a dict that is merged into
  the refusal. Bench: `tools/rpc_call.py <host> pair` on the hotspot, then every call signs by itself. Contract:
  `docs/provisioning-http-api.md`, *Pairing and signed requests*. Host test: `tools/test_dev35_pairing.py`
  (54 checks). Not run on a brain yet (rigs busy). **Breaking: yes, for paired brains only:** an app before 1.24.0
  cannot command a brain that an app 1.24.0+ paired. Brains set up before (no paired phone) stay open, as before.
  Release order: app 1.24.0 first, then this brain image.
## code.py 0.90, noknok_signed 1.0.0 (new), noknok_sigverify (new), noknok_release 1.1.0, noknok_install 1.4.0, noknok_fetch 1.4.0 - 2026-12-23

- DEV-397 - **signed products and releases, switched off.** With `NOKNOK_REQUIRE_SIGNED = 1` in `settings.toml` the brain
  installs a product only with a good signature (`<manifest>.sig`), refuses an older version of the installed product,
  and takes module firmware only from the signed release record, no longer from `firmware/index.json`. During setup the
  customer can approve one unsigned product (`provision` `approve_unsigned`). A maker's own source needs no signature.
  Default `0`: nothing is asked for and everything installs as before. No public keys are built in yet. `hello` has the
  new field `signed_only`. Signing tool and order for switching it on: `tools/signing/README.md`. Breaking: no.

## code.py 0.89, noknok_release 1.0.0 (new), noknok_install 1.3.0 - 2026-12-23

- DEV-395 - **noknok releases, first part.** A release is one tested set of brain image and module firmware, listed in
  one file (`release.json`, format: Ecosystem `software/release-record.md`). New `noknok_release.py` reads and checks a
  record, lists exactly the parts that differ from it and stores the release number last (Store key `release`, kept by a
  factory reset). A module with another or unknown flash layout is listed as blocked. `hello` has the new field
  `release`: the number, or `unknown`. A product manifest can name the oldest release it runs on (`noknok`): an older
  brain, one of another major or one with an unknown release refuses the install with the reason, and `provision` answers
  `release_too_old` / `release_major` / `release_unknown` / `release_bad` when the app sends the field. Manifests without
  it install as before. **Nothing is installed from a record yet, and its signature is not checked yet** (`signed` is
  false); module versions still come from each `firmware/index.json`. Host-tested only, not run on a brain yet. Host
  test: `tools/test_dev395_release.py`. Breaking: no.

## code.py 0.88, noknok 1.51 - 2026-12-23

- DEV-408 - **A brain that cannot save because a computer owns its drive restarts itself once and carries on.** Only
  `boot.py` can hide the drive, and only at a hard reset. When it did not run or stopped early at the last one, every save
  failed with "Cannot remount path when visible via USB" until someone restarted the brain; seen once on an ESP32-S3.
  Each start now tests saving with an empty write window, and an install, switch or update check that could not be saved
  is tested again. If saving is refused the brain hard-resets once per power-on (marker `nvm[26]`) and keeps the pending
  work. Still refused: alert `E5` with the reason, no further restart. Failed downloads that could not be saved are
  reported as `E5`, not `E4`. The start log says when saving is really refused; before it only repeated the setting.
  `noknok.fs_refused` holds the reason; `tools/pico.py put` prints it with the safe-mode state. A brain in CircuitPython
  safe mode runs no `code.py`, so that case stays with `safemode.py`. Host-tested only, not run on a brain yet. Host test:
  `tools/test_dev408_refused_writes.py`. Breaking: no.

## code.py 0.87, noknok_install 1.2.0, noknok_fetch 1.3.0 - 2026-12-23

- DEV-365 - **The brain installs only files it can check (ADR-015, level I2).** Every `files[]` entry of a product
  manifest needs `size` and `sha256`; if one is missing nothing is downloaded, the old product keeps running and the event
  names the file. `provision` and `/connect` without `manifest_url` are refused with `manifest_required`. Removed: the
  single-file download by `script_url`, the built-in fallback product (`SCRIPT_URL`) and the WiFi form of the setup page
  (the page now points to the app). The same rule holds for a maker's own source (`NOKNOK_DEV_SOURCES`). A brain set up
  earlier with a `script_url` only keeps running its product, but does not look for a newer one when parked; set it up
  again to get updates. A drive error during an install is now reported with its real reason. All 24 catalog products have both
  fields. Host-tested only, not run on a brain yet. **Breaking: yes, for apps before 1.16.0** (oldest app that can
  install a product).

## code.py 0.86 - 2026-12-23

- DEV-412 - **`status {"live": true}` lists the modules that are there now.** Without it `modules` is the list from
  the last start or search, so a module pulled out since was still listed and the app let a product switch go through
  that then parked (Bob, T-APP-030 step 8b). With `live` the brain scans each I2C bus once (about 20 ms) and leaves out
  every module whose address does not answer, and every USB module its driver has marked gone; the reply adds
  `live: true`. A bus that cannot be scanned keeps its modules. Older apps never send it. Pico a324: bus B rail off ->
  Buzzer + Knob left out, 42 ms with every bus powered, about 1 s while a bus is unpowered. A module plugged back in
  comes back only with the next search (it waits at 0x7F). Breaking: no.

## noknok_rpc 0.7.5 - 2026-12-23

- DEV-413 - **An app request sent on a kept connection is no longer thrown away unread.** When all connection slots were
  taken and a new client connected, the brain closed the oldest "idle" kept-alive connection to make room. A connection
  whose next request had already arrived but was not read yet still counted as idle, so that request was lost: the app's
  "Reset device" did nothing (2 of 2 on the Pico rig) and the app saw only a closed connection. The brain now reads the
  candidates first: one with a request on its way is busy, only a really quiet one is closed. Host test:
  `tools/test_http_freeze.py`. Breaking: no.

## code.py 0.85 - 2026-12-23

- DEV-411 - **A wrong WiFi password during setup now gets the password text on the Pico 2 W.** CircuitPython on the
  Pico 2 W never says "Authentication failure": with a wrong password the join just runs out of time and raises
  `Unknown failure 1`. That is now read as a time-out. When two attempts time out on a network the boot scan saw at
  -75 dBm or better, the brain reports `setup.last_join.reason = auth` (code E2) and stops after 2 attempts instead of 3,
  so the customer waits about 33 s instead of 51 s. A weak or hidden network keeps `timeout`. The ESP32-S3 is unchanged:
  it reports the wrong password itself. Breaking: no.

## code.py 0.84 + noknok 1.50 + noknok_rpc 0.7.4 - 2026-12-21

- DEV-212 - **Alerts with stable codes, and a parked product that says why.** New `noknok_alerts.py`; codes and fields are
  in `docs/provisioning-http-api.md`.
  - `hello.alerts[]`, `status.alerts[{code, since, detail}]`, `hello.boot.reason`, `status.link.rssi` (full reply, only
    where the board can read it). New event lines carry the code after the tag, older lines stay as they are.
  - A crash event names the file and line: `[CRASH] E32 product.py:41 KeyError: ...  strike 1/3`.
  - `status.park.reason`: `script`, `module_missing` or `start`, saved in the same flash write as the third strike.
  - New op `report`: crash, versions, modules and last events for sharing. WiFi name, password, IP addresses, setup code
    and module IDs are removed. Log lines only with the app controls on.
  - Parked: the modules are searched at once, so the reset button works sooner. The product download after 60 s is gone.
    Instead, after 10 minutes without an app request the brain restarts once and installs a changed product if there is
    one. Once per park.
  - A pending product switch or module update now runs before "parked". A module update that worked gives new tries.
  - The brain's own restarts keep the crash count. Unplugging, the reset button and `reboot` from the app to a parked
    brain still give three new tries.
  Breaking: no.

## code.py 0.83 + noknok 1.49 - 2026-12-21

- DEV-390 - **Five light signals with one meaning each** (table: Ecosystem `software/led-signals.md`). `noknok_signal.py`
  now has waiting (setup, halted), busy (install, update), attention (a module is missing), stopped (parked after
  three crashes) and reset accepted (three quick flashes before every factory reset, also from the app).
  - The brain's own LED: the plain LED of a Pico, or the RGB LED of an ESP32-S3 board (built-in driver, no new library).
    Known boards show red, others dim white, because the colour order differs per board.
  - Mirror: LED Buttons and USB LED modules show the same signal in red while the brain itself is in charge. While a
    product runs its LEDs belong to the product: "attention" then stays on the brain's LED, after one long red blink
    on the modules at the start.
  - The brain's LED is opened only while it is lit, so a product can use the same LED.
  - The start-up problem blink (wrong pins, WiFi join failed) is now the family's fast fault blink for 1.4 s.
  Breaking: no.

## code.py 0.82 + noknok 1.48 - 2026-12-21

- DEV-389 - **Missing, replaced and too old modules (start-up T2).** New boot-only file `noknok_fit.py`: it runs between the
  module search and the product, on every product start.
  - *Replaced:* a new module of the same type takes the place of a missing one, with its roles
    (`Conductor.replace_missing()`). Several candidates: the lowest module ID is taken and listed in
    `status.modules_unconfirmed` until a role is assigned to it. Factory reset forgets the list.
  - *Missing:* the product starts, `status.modules_missing` / `boards_missing` name what is gone, the brain LED shows
    "attention" (one long blink every 4 s; new `noknok_signal.py`).
  - *Too old, or stuck in its bootloader:* a needed module is first updated from the on-device cache (once per cached
    version, no internet). If that does not help the product does **not** start: `state` is `halted`, `status.halt`
    says why, the LED shows "waiting" (double blink). Nothing restarts or retries by itself; the app's new op
    `modules.update` runs one online update.
  - A power cut in the middle of a replacement: the next boot finishes the same choice.
  - Optional modules (`modules_optional` in the manifest, saved at install from now on), extra modules and the PicoHub
    never halt a product; an optional module that is too old is listed in `status.modules_outdated`. The full boot path now hands over to the fast path, so this check is never skipped (except
    with `NOKNOK_FAST_BOOT = 0`).
  - Replaces the DEV-404 bridge (one forced update boot per day, then the product started anyway).
  Breaking: **yes** - a product with a needed module below its firmware floor no longer starts. The app must know the
  state `halted` and `modules.update` before this is released.

## code.py 0.81 + noknok_controls 1.0.0 - 2026-12-21

- DEV-356 - App controls, **off by default**. New `settings.toml` key `NOKNOK_APP_CONTROLS` (default 0): `/rpc` cannot
  check who is asking yet, so controls that wipe, replace or reveal things exist only when the owner switches them on.
  With `1`: the new ops `modules.search` ("search again": forget the saved module list, restart, full search) and
  `log.get` (the console log from RAM in pages of one TCP segment, WiFi password and setup code masked), plus the
  existing `factory_reset` and product switch (`provision` on the home WiFi). With `0`: the first three do not exist and
  a switch answers `controls off`. `hello.controls` tells a client which. First setup, `reboot` and settings are
  unchanged. New library file `noknok_controls.mpy`, loaded only when the controls are on. Host test
  `tools/test_dev356_controls.py`, bench `tools/bench/bench_dev356_controls.py`, `tools/bench/controls_flag.py`.
  Breaking: yes for tools that used `factory_reset` or a product switch over the home WiFi (poc `dev_install.py`, bench
  scripts): set `NOKNOK_APP_CONTROLS = 1` on that brain. The published app uses neither.

## noknok 1.47 - 2026-12-21

- DEV-388 - Module search: two modules can no longer end up on one address. The address hand-out at `0x7F` names no
  module, so when two listen at that moment both take the address: a module was missing, or its firmware version was
  misread, until the next power cycle (about 1 in 10 cold boots on the Pico rig, v1.7.0 too). The brain now asks each
  module who it is (`0xB4`) right after handing out the address, and looks once more just before it that the
  module is still alone (cuts the risky moment from about 2.1 to 0.6 ms). Two on one address: both restart through the
  bootloader and get their own (event `[MODULE] address 0x.. not answered cleanly by ...`, the search takes about
  2 s longer that time). Another module took it: that one is registered. Nobody took it: the address is free again.
  If the PicoHub may have been one of them, the existing hard reset for a fresh USB host follows. Modules with
  firmware older than `0xB4` are accepted as before. Host test `tools/test_dev388_shared_address.py`, bench script
  `tools/bench/bench_dev388_shared.py`. Breaking: no.

## code.py 0.80 + noknok 1.46 - 2026-12-20

- DEV-404 - Fast boot: a module below the product's firmware floor no longer loops. The fast path sends the boot
  to the full path (update pass) ONCE per daily cycle (Store `floor_try`); if the module is still below the floor
  afterwards (no newer image, legacy bootloader, failed flash) the product starts with the customer alert, as on
  0.78. The next try comes with the next daily check. Before: reboot every ~18 s, product never started, flash
  written each round. Breaking: no.
- DEV-405 - Fast boot: a full path that ends offline clears `ota_due`, so a brain whose WiFi is gone takes the
  slow path once, then boots fast again (was: every boot ~17 s until WiFi returned). Breaking: no.
- `ota_due` and `floor_try` are wiped by a factory reset (`Conductor._RESET_KEYS`, noknok 1.46).

## code.py 0.79 + noknok 1.45 + noknok_usb 1.11 - 2026-12-20

- DEV-388 - **Fast boot (T1 boot core).** A set-up brain remembers its modules (the *active set*, Store key
  `active`, learned automatically by the first full search, wiped by a factory reset) and stops the module search
  once all of them have answered: 0.3 s of quiet more instead of the 3 s tail (one missing: the 3 s limit, logged
  with its UID, `c.missing`). The boot's search result is handed to the product (`Conductor.hand_over()`): the
  product's first `enumerate()` / `enumerate_usb()` returns the same modules at once, with no second search. When
  nothing is due (no product switch, no daily update check, no TLS run, not parked) the brain skips the power-on
  reload and the WiFi join before the product; the app channel joins in the background (DEV-79 path). The daily
  update check is decided after that join and runs on the next boot (Store `ota_due`), on the old full path.
  `noknok_usb.discover(expected=)` stops when the expected USB modules are found (none expected: one pass, no 6 s
  wait). Switch off with `NOKNOK_FAST_BOOT = 0` in settings.toml. Known limit until T10: a module added later is
  taken in only if it already waits at 0x7F during the 0.3 s grace; otherwise a factory reset (or "search again",
  T2) teaches the brain. Bench (Pico 2 W, 5 I2C + 1 USB module): see DEV-388. Breaking: no (product API unchanged;
  a product that passes other pins to `Conductor()` just searches as before).

## tools/image + docs (CircuitPython 11.0.0 pinned) - 2026-12-19

- DEV-357 - CircuitPython **11.0.0 is now the pinned brain version** (decision D-044, 16 Dec 2026):
  `tools/image/build_brain_uf2.py` `CP_DEFAULT` 10.3.1 -> 11.0.0, so a plain build makes the CP 11 image;
  `--cp 10.3.1` still builds the previous pin. `tools/test_brain_uf2.py` looks for the UF2 and mpy-cross of the
  default version; `tools/build_mpy.ps1` defaults to mpy-cross 11.0.0 and falls back to 10.3.1 when 11.0.0 is not
  installed (same mpy v6.3 bytes). README and `tools/image/README.md` name 11.0.0. Brain code unchanged (code.py 0.78,
  noknok 1.44). `tools/cpbuild` keeps its 10.3.1 default (byte-identity with the official image is proven only there).
  Breaking: no (same flash layout, the Store survives the upgrade; 10.3.1 brains keep working).

## tools/image/check_release.py - 2026-12-16

- DEV-357 - accepts a tag that names the CircuitPython version (`brain-0.78-cp11.0.0`); before, it failed on such a
  pre-release with "versioned recovery .uf2 attached". Breaking: no.

## noknok_usb 1.10 - 2026-12-16

- DEV-385 - CircuitPython 11.0.0 no longer drops the LEDs 16x after the product starts. CP 11 gives every
  `usb.core.Device` a finaliser: when the GC frees a Device object that did transfers, it closes that object's
  endpoints in TinyUSB, and TinyUSB has ONE endpoint entry per (device address, endpoint), shared by every Device object
  for the same module. The product's second `enumerate_usb()` (and every reconnect) made a new Device object for the
  16x and dropped the old one; at the next GC the old one closed EP 0x02 under the live one: `no endpoint 0x02`, then
  `gone after 3 failed transfers (USBError())`, again after each reconnect. CP 10.3.1 has no finaliser, so it never
  showed there. Now one Device object per module (USB serial) owns the endpoints: `discover()` reuses the Device a
  module was already bound to while it answers, a replaced Device is `deinit()`ed BEFORE the new one does any transfer,
  and a probed Device that is not kept is `deinit()`ed at once (also in `find()`, the reconnect and the OTA flasher's
  `_find`). CP 10.3.1 has the same `deinit()` (only no finaliser), so the same code runs on both. A second effect showed on the bench: closing and reopening an
  endpoint restarts the host's USB data toggle but not the module's, so the first command and first reply are silently
  dropped. Every new Device is therefore synced before use: the type probe retries on the same object (3 tries needed,
  4 done), and the module updater syncs the same way (bootloader: STATUS) before `0xB0` / ERASE. `tools/test_dev385_usb_owner.py` models the CP 11 behaviour (fails on
  1.9, passes on 1.10). Bench: see the DEV-385 HANDOFF. Breaking: no.

## tools/restore (restore_brain.sh, net_check.py) - 2026-12-16

- DEV-349 - `restore_brain.sh` proves BEFORE the erase that it can mount the brain's fresh drive afterwards: udisks only
  when polkit's `pkcheck` allows this process, root only when `sudo` is passwordless (also a sudoers rule that allows
  just mount/umount, checked with `sudo -n -l`), `PICO_SUDO_PASS` is set and accepted, or the password is typed right
  then in a terminal. Otherwise it stops with "Cannot mount the brain's drive on this host - nothing erased". The plan
  prints `mount with:`. On 7 Dec 2026 it erased first, then failed to mount and left the brain empty (Bob, DEV-318).
  Bench Pi4RFID, brain 951b: on the real host (sudo needs a password, udisks refused over ssh) it refused before the
  erase and the brain kept all files; `tools/restore/test_no_mount.sh` (fake sudo + pkcheck, QA T-BRAIN-125) PASS.
  Breaking: no.
- DEV-349 - new last step `net_check.py` (skip: `--no-netcheck`): when the restored brain has WiFi set up, it listens
  to the console (sends nothing) until the product starts, pings the brain and asks `/rpc hello`. A brain that answers
  before its product starts and goes silent after it (the DEV-335 "deaf" symptom, seen after a restore on 7 Dec 2026
  with Smart Lamp Maxi as a 37 KB source product) is now `RESTORE FAILED` instead of `RESTORE OK`. Not reproduced on
  current main: Pi4RFID, brain-0.73 / CP 10.3.1 running Smart Lamp Maxi 1.1.x (precompiled, slot p1), backed up and
  restored to main (code.py 0.78) with `--data`: NETCHECK OK (22/22 pings after the product start), RESTORE OK; then
  `bench_dev335_power_cycles.sh 5`: 5/5 PASS (146/150 pings each, crash 0) (QA T-BRAIN-126). Breaking: no.
## noknok_fetch 1.2.0 - 2026-12-16

- DEV-382 - the module firmware download no longer probes the heap before it starts. `fetch_to_cache` logged
  "largest free block" by allocating bytearrays up to 64 KB (binary search). On CircuitPython 11.0.0 those probes grow
  the Python heap with new areas taken from the memory the WiFi/TLS stack also uses; in the TLS run (64 KB block held,
  DEV-335) the open HTTPS connection then stalled about 150 s and failed with `OSError(113)` (EHOSTUNREACH), and every
  later fetch of that run failed after ~18 s, so the cache was never refreshed (5/5 due boots, Bob, DEV-357). 10.3.1 hid
  it: its heap does not grow there (the probe found only ~7 KB). Now only `mem_free` is logged; `largest_free_block()`
  stays for bench tools, never with a connection open. Bench Pi4RFID, code 0.78 + this module: CP 11.0.0 due boots
  see the DEV-382 HANDOFF. `tools/bench/bench_dev205_ota.py` accepts the shorter log line. Breaking: no.

## tools/image + software/lib (CircuitPython 11 candidate) - 2026-12-15

- DEV-357 - `build_brain_uf2.py --cp 11.0.0` builds the one-file brain image on CircuitPython 11.0.0 (pins: UF2 sha256 +
  Adafruit md5, mpy-cross 11.0.0). The DEFAULT stays 10.3.1 until the launch pin is decided (DEV-357 decision); the
  flash layout of the Pico 2 W is unchanged in 11.0.0 (firmware 1536 KB, nvm Store at 0x10180000, CIRCUITPY at
  0x10181000), so a 10.3.1 brain keeps its Store across the upgrade. `tools/test_brain_uf2.py` takes `CP_VERSION=11.0.0`.
  **.mpy format unchanged:** mpy-cross 11.0.0 emits mpy v6.3 like 10.3.1, and its output for the brain libraries is
  byte-identical to 10.3.1's, so catalog products shipped as .mpy (ADR-015) and the brain .mpy load on both. Breaking: no.
- DEV-357 - `software/lib/` refreshed from the Adafruit bundle 11.x 20261215 (same mpy v6.3 header as the 10.x bundle, so
  it also serves 10.3.1): adafruit_requests 4.1.17 -> 4.1.18, adafruit_httpserver 4.8.2 -> 4.8.4 (`__init__`, `server`),
  adafruit_ntp 3.3.7 -> 3.4.1 (same `NTP(pool, tz_offset, cache_seconds, socket_timeout)` API; now resolves several
  servers). Other files byte-identical. Breaking: no.
- DEV-357 - `tools/cpbuild/build.sh` uses Adafruit's CI compiler per tag (Arm GNU 15.3.Rel1 for 11.x, 15.2.Rel1 for 10.x).
  CI run of 11.0.0: two builds byte-identical (reproducible); against the official image same size, 32 ranges differ
  (print/REPL helpers; not chased yet). The brain keeps shipping Adafruit's official UF2. Breaking: no.
- DEV-357 - `tools/image/bench_flash_image.sh` restarts the program after its "after" probe (`pico.py reset`); before, the
  brain was left in the REPL with no /rpc after a bench flash. Breaking: no.
- DEV-357 - bench (Pi4RFID, Smart Lamp Maxi, 7 modules incl. LEDs 16x on USB host), code 0.78, 3 power cuts each:
  10.3.1 and 11.0.0 both PASS 3/3, /rpc up about 23 s after power, all modules, 0 strikes. Free RAM with the product
  running: 10.3.1 about 70 KB, **11.0.0 about 247 KB** (CircuitPython 11 imports .mpy from flash in place). Pre-release
  images: GitHub release `brain-0.78-cp11.0.0` (not Latest).

## code.py 0.78 - 2026-12-14

- DEV-295 - `status {"full": true}` now fits one TCP segment too (STATUS_BUDGET, 1100 bytes of JSON): events are dropped
  first (page them with `since`; `events_total` says how many), then `link` (also in `mem`) and `last_bad_request` if it is
  still too big. Module rows (third-party boards included) and `power` always stay. A 2009-byte full reply stalled the brain's
  network whenever a second client was connected (rig3, 14 Dec: 4 of 4 runs 15-37 % ping loss, also with one kept-alive
  connection per client); single-segment replies were clean. On rig3 the full reply is now 890 bytes. The app asks for
  `full` only once (Modules and boards screen, end of the setup module check) and reads only `modules` from it. Residual: a
  brain with very many third-party boards can still need two segments (rows are never dropped). Host test
  `tools/test_thirdparty_ops.py` (4 new checks). Breaking: no (same fields; events / diagnostics were already optional).

## code.py 0.77 - 2026-12-13

- DEV-377 - a module firmware index without `size` or `crc32` is now skipped (log line, like one without version / url).
  Before, `_resolve_module_firmware()` only logged it and the image went onto the module unchecked (the download check and
  the cache sidecar skip a value that is None), although this README promises the check. No effect on today's modules: all 7
  published indexes carry both. Host test `tools/test_index_integrity.py` (4 of 5 checks failed before). Breaking: no.
- DEV-378 - README: "Room for HTTPS at boot" now describes the DEV-335 TLS run (the 64 KB block is held only in a run that
  does HTTPS work and reloads before the product), not the 0.63 behaviour. Docs only.

## noknok_feeds 0.3.1 - 2026-12-13

- DEV-281 - robustness review of the data feeds (timeouts, no network, bad data). Found with new host tests and a random
  network-failure sweep of the three data products (poc `tools/sim/test_fuzz_products.py`): Weather Board crashed (a strike
  on the brain) when Open-Meteo sent null or text for a value (`round(None)`, `min()` over None, `'str' / float`), and several
  malformed answers escaped the providers as Python errors instead of `FeedError` (geocode without coordinates, `station` as
  text, `stationboard` not a list, hourly lists of different length), and an Energy-Charts answer with timestamps years apart
  built a list of 500,000 hours. Now: every malformed answer is `FeedError("bad data")`; weather numbers are always numbers
  (null wind / rain / codes = 0, hours without a temperature left out, at least one hour); prices that are not numbers are
  skipped; more than 72 hours = bad data. The body read is cut after 3 x TIMEOUT_S in total (`"slow"`; the socket timeout is
  per read), a lost connection mid-body is `FeedError("net ...")`, an unreadable content-length no longer matters, and a
  socket whose answer was NOT read to the end (too big, HTTP error, slow, cut) is closed instead of handed back to
  adafruit_requests with unread bytes in it; a good answer keeps its socket as before. `tools/test_feeds.py`: 27 new checks (81 in all)
  (hostile answers, fake adafruit_requests). `.mpy` 6.1 -> 6.7 KB (only products that import it). No bench run in this
  change (host + simulator only). Breaking: no (same result shape; `wind` / `rain` are 0 instead of None).

## CircuitPython build CI (tools, no version bump) - 2026-12-13

- DEV-182 - `tools/cpbuild/` + `.github/workflows/cp-build.yml`: builds UNCHANGED CircuitPython 10.3.1 for the Pico 2 W
  (Arm GNU 15.2.Rel1, empty patch series `tools/cpbuild/patches/`) twice and compares the two images with each other and
  with Adafruit's official image (`compare_uf2.py`: differing ranges and their symbols). Reproducible: run a == run b.
  Two upstream build-order effects are neutralised without touching CircuitPython's source: the ulab source list
  (an unsorted `find` in py.mk, so link and qstr order depend on the filesystem) is passed sorted on the make command
  line, and gzip headers of the web-workflow files get `SOURCE_DATE_EPOCH` (a build-environment shim). Against the
  official image: same size; the differences are the 11 gzip timestamps and the ulab block (Adafruit's own unsorted
  order). The shipped brain image stays the official one. Breaking: no.

## noknok_rpc 0.7.3 - 2026-12-13

- DEV-376 - `Dispatcher.dispatch()` promised never to raise, but a request whose `op` was a JSON list or object (`{"id": 1, "op": []}`) raised `TypeError` (unhashable): over HTTP `/rpc` the client got its connection closed with no reply, over the encrypted BLE session the error left the session handler. Now only a string op is looked up and any other answers `unknown op: <type>`; an `authorize()` hook that raises answers `unauthorized`. Valid requests are unchanged. New test `tools/test_rpc_dispatch_types.py`. Breaking: no.

## code.py 0.76 - 2026-12-13

- DEV-344 - Before the product starts, the brain drops the libraries only its boot uses (adafruit_ntp, module_flasher, noknok_install, noknok_fetch, traceback) from `sys.modules` and collects, so the product gets that memory. It logs the heap before/after and what stays loaded (`[mem] product start ...`, `[mem] loaded: ...`). No trial allocation (DEV-335). Measured on rig3 (Pico 2 W, Button Light): +6000 B free at product start (104080 -> 110080); `noknok_install`/`noknok_fetch` add more on a boot that downloaded. New test `tools/test_dev344_boot_only_unload.py`; `test_dev243_write_errors.py` accepts code.py >= 0.75. Breaking: no.

## noknok_ble_session 1.1.0 - 2026-12-13

- DEV-301 - The BLE setup session (ESP32-S3 brains) uses CircuitPython's `hashlib` for SHA-256 again when the board
  runs CircuitPython 11.0.0 final or later; older and pre-release builds keep the pure-Python SHA-256 (the 11.0.0
  pre-releases leak one hash operation per `hashlib.new()`, adafruit/circuitpython#11966, fixed by #11995 in 11.0.0).
  The check reads `os.uname().version`, not `.release`: a build from main after 11.0.0-beta.0 already reports release
  "11.0.0". Same digests, wire format unchanged. The S3 image now pins the release tag 11.0.0 instead of commit
  22f8155 (`build_brain_s3.py`, `build_cp_usbhost.sh`). Minimum CircuitPython for the hashlib path: 11.0.0.
  New: `tools/test_dev301_ble_sha.py`, `tools/bench/s3rig/hashlib_leak_check.py`, `tools/bench/s3rig/ble_session_soak.py`.
  Breaking: no.

## code.py 0.75 - 2026-12-13

- DEV-243 (item 1.3) - a product download that could not be written was always logged as "filesystem read-only", whatever the real error was (a full drive, a missing folder), and such an error was retried as if the network had failed. Now "read-only" is said only for EROFS (errno 30, checked on a real brain); any other error opening the file is logged with its errno and the download stops at once; a failed rename into place logs its real error too. Tests: new `tools/test_dev243_write_errors.py` (10 checks, 5 fail on 0.74), all `tools/test_*.py` pass. Ships with the next brain image. Breaking: no.

## noknok.py 1.44 - 2026-12-13

- DEV-153 - `NoknokDisplay.status()` reports every Display error since the last `status()` call, not only the last command's. Display fw 0.7.1+ clears its error byte on every status read (DEV-44), and the driver's own `wait_ready()` polls (before every draw, `auto_wait`) read and dropped it, so an error from an earlier command in a sequence was lost. `wait_ready()` now keeps the first error code it sees (`_pending_err`); `status()` returns it (else the module's byte) and starts from 0 again. A failed status read returns `(False, None)` and keeps the pending code. Products are unaffected (none reads errors); bench/QA error checks get every error. `bench_dev41.py` needed no change any more (its regions step already sizes to `d.height`, pins come from settings.toml since DEV-74; its ErrorTap stays as a second check). Tests: new `tools/test_dev153_display_errors.py` (11 checks against `display_sim.py`, 3 fail on 1.43), all `tools/test_*.py` pass. Ships with the next brain image. Breaking: no.

## code.py 0.74 - 2026-12-13

- DEV-282 - Crash strikes decay. A product crash costs a strike (`nvm[0]`) and three park the product; until now only a power cycle, `reboot` or a product switch set the count back, so three unrelated transient faults hours or days apart (a USB module dropping out for a moment, a cable) parked a customer's lamp until a factory reset. Now a product that has run 10 min (`CRASH_STABLE_S`, same as the DEV-154 safe-mode rule) since it started sets the count back to 0: one `nvm[0]` write and one `[CRASH] product ran 600 s - strike count n back to 0` event, checked in the drivers' service hook. A fault that repeats within minutes still parks after three. Also fixed: `run_product()` added the new strike to the count it read at start, so a clear during the run would have been overwritten; it re-reads the count at crash time. The rest of DEV-282 was already done: `noknok_usb` never raises on a dropped module (DEV-319/DEV-303), a USB-error crash gets a hard reset (DEV-303), the 35 KB MemoryError came from `exec()` of the whole source (DEV-302 import) and a USB flash ends in a hard reset (DEV-133). Tests: new `tools/test_dev282_strike_decay.py` (15 checks, fails on 0.73), all `tools/test_*.py` pass. Ships with the next brain image. Breaking: no.

## noknok_clock 1.2.0 - 2026-12-11

- DEV-370 - The clock can be set by hand (noknok_clock 1.2.0), from the app or a product's knob menu (`set_manual(utc)`, `set_local(h, m, zone)`, `set_internet()`). A time set by hand is always accepted and kept as an OFFSET to internet time (whole minutes, +-12 h): `now()` / `local()` / `hm()` show internet time + offset, `time.time()` stays true UTC for network work. Without internet the RTC is set; the first NTP sync afterwards (the clock's own re-sync or code.py's sync after a late WiFi join) turns the difference into the offset, so the shown time does not jump. The offset is saved in the Store (nvm key `clock_offset`, one write per change), so after a power cut with WiFi the clock shows the same offset again. `Clock.source`: `ntp` (internet time, no offset), `manual` (an offset, or no internet time yet), `none`. New /rpc ops `clock.get` / `clock.set`, registered by `noknok_clock` itself at the first `clock()` call, so they exist only while a clock product runs; `noknok.py` and `noknok_main.py` unchanged (DEV-337). Docs: `provisioning-http-api.md` /rpc table, `device-protocol.md`. Tests: new `tools/test_dev370_manual_clock.py` (42 checks), `test_dev296_clock.py` unchanged and passing. Ships with the next brain image. Breaking: no.

## noknok_thirdparty 0.4.0, noknok_install 1.1.0 - 2026-12-10

- DEV-367 - the brain reads the fixed addresses of third-party boards from the product manifest. `noknok_install` keeps them (`modules_required` / `modules_optional` entries with `thirdparty` and `address`) in the product record (Store `pslot`, new optional key `boards`, e.g. `{"30": "soldered_pir"}`); `noknok_thirdparty.attach()` names a board WITHOUT an ID from it, on bus A and B, with `confidence: "manifest"`. The name a user saved in the app and a chip's own ID win. `noknok_main.py` / `code.py` unchanged. Products installed earlier work as before (no `boards` in their record). Tests: `test_thirdparty_robust.py` (mf-*), `test_dev120_install.py` (boards). Breaking: no.

## release brain-0.73 and image build guard (no version bump) - 2026-12-10

- DEV-158 - Published the Pico 2 W brain image [`brain-0.73`](https://github.com/buildwithnoknok/brain-Pico/releases/tag/brain-0.73) (commit 6693711: code.py 0.73, noknok.py 1.43, CircuitPython 10.3.1; system release v1.6.0). A Git checkout with `core.autocrlf=true` (Git for Windows default) silently put CRLF files into a first build, which `check_release.py` caught; the release now holds the LF rebuild. `build_brain_uf2.py` refuses CRLF files in `software/`, `.gitattributes` checks out `.py` / `.toml` with LF. Bench (rig3, agent-hq): recovery boots and keeps the saved WiFi and module records, wipe opens the setup hotspot, file list = manifest. Breaking: no.

## tools only (no version bump) - 2026-12-09 (2)

- DEV-350 (sent back by Bob: `s3_pc_run.ps1` refused the keeper link) - `s3_pc_run.ps1`, `s3_pop.py` and `pico.py` (`PICO_SERIAL`) accept any existing absolute console path, not only `/dev/...` (the empty-port guard stays: an empty or relative path still stops with exit 2). The keeper adds a listen-only copy `~/s3rig/console-log`; `s3_console.py` listens there when the `log_port` adapter is missing (it is not plugged in on agent-hq right now), because a listener and the REPL on one pty stole bytes from each other (first rework run: setup FAIL). Bench 9 Dec 2026 (DevKitC on agent-hq, keeper service, client on the Explorer PC): `s3_pc_run.ps1` 2 of 2 full rounds PASS (setup, check, wrongpop, provision + join, cut + rejoin, restore). Breaking: no.

## tools only (no version bump) - 2026-12-09

- DEV-350 - Opening the S3 DevKitC console reset the S3 on almost every open (19 of 20 on the rig, the ROM banner `rst:0x1` on the console): the CH340 on the DevKit drives EN with DTR/RTS and the Linux `ch341` driver raises both on every open, so the S3 is held in reset before any program can lower them. Setting `dtr = False` / `rts = False` (either order, before or after `open()`), `stty -hupcl` and a raw O_NONBLOCK open do not help (tried all four), so `pico.py` / `s3_console.py` need no change. New `tools/bench/s3rig/s3_console_keeper.py` (+ `s3-console-keeper.service`): holds the CH340 open once and shares it as a pty (`~/s3rig/console`); clients open the pty and never touch the modem lines; it survives `S3Power` cuts. New `s3_console.py opentest [N]` (PASS = no open reset the S3). Bench 9 Dec 2026 (DevKitC on agent-hq, code.py 0.73): through the keeper 20 of 20 `pico.py exec` REPL calls with rising `supervisor.ticks_ms()`, 20 of 20 `opentest` opens clean, keeper reopened by itself after a 5 s power cut. README "Console keeper". No product firmware change. Breaking: no (`s3rig.json` gets `console_device`, and `port` points at the link).

## tools only (no version bump) - 2026-12-07 (3)

- DEV-326 - S3 rig with a Windows PC as the BLE client (Christopher, 7 Dec 2026: do not wait for the bench host's BT 5 stick). New `tools/bench/s3rig/s3_pc_run.ps1`: one hands-free command on the PC: `setup` (bench host: factory-reset the setup data, write the bench code, wait for `setup routes`), `ble` (PC: `s3_ble_setup.py check`, `wrongpop`, `provision`; join seen on the bench host's log adapter), `cut` (`s3_cut.py --expect Connected`: power-on banner, then the WiFi join from the Store) and `restore`. It never reads the code itself, refuses when the rig is not reserved under `-Who`, and the console port must come from `s3rig.json` (an empty `PICO_PORT` makes `pico.py` take the first Pico on the host, which is another rig's brain; that happened once while the script was being written). `s3_pop.py install` / `remove` (also used by `s3_ble_setup.py`) now refuse with `RESULT SETUP` (exit 2) when neither `s3rig.json` nor `PICO_PORT` names a `/dev/...` port; every REPL call in the runner names the port. New `s3_pop.py remove`: takes `NOKNOK_BLE_POP` out again, so tablet runs (app 1.16.1 always sends the default code) keep working after a bench-code run. Bench 7 Dec 2026 (DevKitC on agent-hq, code.py 0.73, client on the Explorer PC, RSSI -49..-61 dBm): 2 of 2 full rounds PASS (setup, check, wrongpop, provision + join, cut + rejoin, restore), about 2.5 min each. Breaking: no.

## tools only (no version bump) - 2026-12-07 (2)

- DEV-326 - S3 rig: optional `log_port` in `s3rig.json` (or `S3_LOG_PORT`): `s3_console.py capture/wait` and `s3_cut.py` listen on a host-powered adapter wired RX + GND only to GPIO43, so the log runs through a power cut and opening it never resets the S3; the REPL stays on `port`. Breaking: no.

## noknok.py 1.43 - 2026-12-07

- DEV-319 - Follow-up to 1.42, found on the S3-Zero: `pins()` (used by the USB driver for the host pins), `env_pin()` and the I2C bus setup still looked pins up with `getattr(board, ...)`, so the Zero failed in `NoknokLEDs16.find()` with `no attribute 'IO20'`. All go through the new `_pin()` (= `noknok_board.board_pin`). Breaking: no.

## noknok.py 1.42, noknok_board 1.0.1 - 2026-12-07

- DEV-319 - The Waveshare ESP32-S3-Zero could not start its USB host: its CircuitPython board file has no pin names `IO19` / `IO20` (they are the chip's USB pins, wired to the USB-C socket), so `NOKNOK_USB_DP = "IO20"` / `NOKNOK_USB_DM = "IO19"` were rejected and the brain booted with "USB host port is off". New `noknok_board.board_pin()`: on an ESP32 an `IOnn` name the board file lacks resolves to the chip pin `microcontroller.pin.GPIOnn`; used by `pin_problem()`, `usb_host_at_boot()` and `noknok.pin_config()`. The DevKitC is unchanged (its board file has the names). Host tests: all `tools/test_*.py` PASS. Breaking: no.

## tools only (no version bump) - 2026-12-07

- DEV-274 / DEV-326 - `tools/bench/s3rig/s3_ble_setup.py` runs on a Windows PC with a Bluetooth LE adapter (bleak/WinRT), until the bench host gets its BT 5 stick: `S3RIG_POP_FILE` (env) sets the bench code file and wins over `s3rig.json`; the POSIX mode-600 check is skipped on Windows (the file is locked with icacls, README "Windows BLE host"). `lockout` fixed: it slept 2 s plus a full 10 s scan before the second `session.start`, so the brain's 2-8 s lock was always over and the mode could never pass. It now reconnects at the first advertisement and sends wrong frames until the lock (2^n s) outlasts the measured reconnect time. Bench 7 Dec 2026 (S3-Zero on agent-hq, code.py 0.68 / noknok_ble 2.0.0, client on the Explorer PC, RSSI about -67 dBm): check, wrongpop, plaintext, tamper, replay, lockout (2 s -> 4 s, refused "locked" after 3.5 s) and provision on agent24-open (pushed "connected" event) all PASS. Breaking: no.

- DEV-319 - `tools/bench/s3rig/s3_usb_hotplug_sim.py`: hands-free USB hot-plug bench for the S3 brain. Bench (DevKitC, self-powered hub, LEDs 16x fw 2.2.2, noknok_usb 1.7, upstream CP 22f8155): 10 of 10 simulated detach/re-attach cycles (0xB0 -> bootloader PID, then CMD_BOOT), module marked gone after 3 failed transfers in 0.32-0.57 s, back 0.51-1.02 s after the app re-enumerated, last colours replayed, no restart. Device-side detach only (VBUS stays on). Breaking: no.

## code.py 0.73 - 2026-12-06

- DEV-338 - A product switch could strand the ESP32-S3 brain off the network until a power cut. Cause, bench-proven on the S3 DevKitC: the switch ran on code.py 0.68, whose installer called `hashlib.sha256()` (DEV-336); the exception ended code.py, so the brain sat at "Code done running" with no WiFi and no `/rpc`, and the switch request was already used up, so after the cut the old product came back. 0.69 (DEV-336) removed that cause. 0.73 closes the class: `main()` now guards the whole boot path (`_main()`, everything outside the product, which keeps its own three strikes). An exception that escapes it is logged, recorded as a `[CRASH] boot path` event (in `hello.events`), counted as a strike and followed by a hard reset; past three strikes the brain parks in safe idle as before, and a fault that persists even there retries with a soft reload every 60 s without writing nvm. Ctrl-C, `SystemExit` and `supervisor.reload()` pass through. Bench (S3 DevKitC, agent24-open): 3 switches in a row to Multicolor Lamp 16x on 0.71 and again with this change, back on `/rpc` with the new product after 44-46 s each, no power cut; a forced boot-path exception hard-reset and came back by itself (strike 1/3). Host test `tools/test_dev338_boot_guard.py`. Breaking: no (code.py still calls `noknok_main.main()`).
## code.py 0.72, noknok_clock 1.0.0, noknok_feeds 0.3.0 - 2026-12-06

- DEV-296 (redo after the DEV-337 revert) - one wall clock, now in its own module `noknok_clock` (time zone, EU / US summer time, periodic NTP re-sync every 6 h, retry 15 min, never within 30 s of a feeds fetch, 2 s bound, run through `rpc.defer`). `noknok.py` stays at 1.41 and never imports it, so a product that does not use the clock pays nothing (the 1.40 version inside `noknok.py` made the brain deaf after power-up). The clock is seeded from the boot NTP sync, so a product start never costs an NTP call; without a boot sync the first try waits 15 min. code.py 0.72: `sync_time_ntp()` gains `force=`, returns True / False and records `_rtc_synced_at`; `_service()` runs `service_tasks` (where `noknok_clock` adds its re-sync check). `noknok_feeds` 0.3.0: `utc_offset` / `local_hm` / `clock_ok` wrap `noknok_clock` (same answers, hourly 2026-2030; new `zone=`), the old code stays as fallback. `noknok_clock` is in `build_mpy.ps1`, `restore_brain.sh` and the UF2 image. Host test `tools/test_dev296_clock.py`. Bench (Pi4RFID, Smart Lamp Maxi 1.1.2 using the clock): 5 of 5 power cycles reachable (T-BRAIN-093), heap total unchanged against 0.70 (393 KB, 74.8 KB free vs 78.2 KB), re-sync seen in the log 120 s after the boot sync with a bench RESYNC_S (T-BRAIN-099). Products: Smart Lamp Maxi 1.1.2 and Smart Alarm Maxi 1.0.4 (poc) use it. Breaking: no.

## code.py 0.71 - 2026-12-06

- DEV-324 - Setup route is the customer's choice on the ESP32-S3. `hello.setup.routes` lists the routes this brain offers (`["hotspot"]` on the Pico 2 W, `["hotspot", "ble"]` on the S3): in setup mode the routes running now, otherwise the ones a setup mode would start (board profile + settings), never empty. The app offers exactly these (no guessing by board). Both routes keep running together, as before. New TEST switch `NOKNOK_HOTSPOT = 0`: setup over BLE only (no hotspot, no HTTP); ignored when BLE is off or did not start, so a brain always has a route. In that mode `provision` takes the setup path (it used to key on the hotspot being up) and `wifi.scan` returns the boot list (no live scan after a failed join, DEV-136). No new imports in product mode. Host tests: `tools/test_board_profile.py` (DEV-324 section). Breaking: no (one new key in `hello`).

## Bench tools: S3 console no longer resets a DevKitC - 2026-12-06

- DEV-326 - `tools/bench/s3rig/s3_console.py` opened the console with pyserial's default DTR/RTS asserted. On the DevKitC's on-board CH340 these drive EN/IO0, so `capture` / `wait` held the S3 in reset for the whole capture (0 lines, `/rpc` down) and restarted it on close. New `open_port()` opens with both released (the rule `tools/pico.py` already had); `s3_cut.py` uses it. Also measured: the on-board CH340 is powered by the board, so its port drops with every power cut, and the first open after it re-enumerates resets the S3 once. `s3_cut.py` therefore no longer opens a dropped port (that restarted the boot under test, and the REPL reset-reason step failed); it stops with `RESULT SETUP` and says why. For cut logs on the DevKitC: a host-powered adapter listening on GPIO43 (RX + GND only), `tools/bench/s3rig/README.md`. Checked on agent-hq: capture no longer resets (uptime kept counting); a 5 s S3Power cut drops ttyUSB0 for ~5 s; first re-open reset, second did not. Breaking: no.

## code.py 0.70, noknok 1.41, noknok_feeds 0.2.1 - 2026-12-06

- DEV-337 - Reverted DEV-296 (`c.clock`, periodic NTP re-sync; noknok 1.40, code.py 0.68, noknok_feeds 0.2.0). With it in, the brain went deaf on the network after every power-up (no ping, no /rpc). Leaving only the re-sync unarmed did not help (3 of 3 deaf, with a product that never uses `c.clock`); the full revert passed 3 of 3. The time zone handling stays in the products as before; the boot-time NTP sync is unchanged. DEV-296 is reopened to redo the clock without growing the product's memory. Breaking: no (no product uses `c.clock` yet).

## Bench tools: S3 rig power plug S3Power - 2026-12-06

- DEV-326 - `tools/bench/rig/shelly.py` may now switch a third plug, `S3Power`: the Shelly formerly called "Main Testing Power Supply" (MainSupply), freed by Christopher for the ESP32-S3 rig on agent-hq (nothing else on it). The Overall Main Plug stays refused; a host file that still names the plug MainSupply stays refused under that name. s3rig docs (`README.md`, `s3_cut.py`, `s3rig_conf.py`) name `S3Power`; RUNBOOK and run_night comments list it. Checked on agent-hq: status, on, a 3 s self-restoring cut and read-back worked; Overall was refused (exit 3). Breaking: no.

## code.py 0.69, noknok_install 1.0.1 - 2026-12-05

- DEV-336 - every multi-file product switch (`provision` / `/connect` with `manifest_url`, DEV-120) crashed a real Pico brain: `noknok_install` called `hashlib.sha256()`, but CircuitPython's `hashlib` has only `new()` (10.3.1 on the Pico 2 W), and the exception ended code.py (brain at the REPL, no `/rpc`, until a hard reset). The host tests passed because CPython has `hashlib.sha256`. `noknok_install` 1.0.1 uses `hashlib.new("sha256")` for the per-file check and the fingerprint (same digest, checked on the Pico). code.py 0.69: `install_product()` catches any installer exception, logs it and keeps the old product. New host test `tools/test_dev336_cp_hashlib.py` runs the whole DEV-120 install test with a CircuitPython-shaped `hashlib` (fails on 1.0.0). Copy `noknok_install.mpy` and `noknok_main.mpy` together. Breaking: no.
## Bench tools: a drive is picked only through the named board - 2026-12-05

- DEV-326 - `tools/restore/restore_brain.sh` took "the first CIRCUITPY drive" (`/dev/disk/by-label/CIRCUITPY`) and the first Pico port. On agent-hq (Pico brain + ESP32-S3-Zero on one host) it wrote the Pico 0.65 brain files onto the S3-Zero's drive (4 Dec 2026, 23:30). Now it needs `--serial SERIAL` or `--port PATH` and refuses without; every REPL step (backup, erase, verify) goes to that port (`PICO_PORT`); before the erase it refuses when the board is not an RP2 (Pico) or when ANY other board shows a CIRCUITPY drive on the host; the fresh drive is found through the brain's own USB connection, and the copy is refused if a second CIRCUITPY drive appears. New helper `tools/usbdrive.py` (port by serial, USB device of a port, labelled drive on that USB device, drives of other boards). Same fix in `tools/usb_bench/cp_swap.sh` (needs `PICO_SERIAL` / `PICO_PORT`, RP2350 drive of that Pico) and `tools/bench/bench_dev196_recover.py`. Refusals bench-checked on agent-hq (no name, an S3-Zero named, the Pico named while the Zero's drive was visible); a full restore was not run. Breaking: yes for bench use - the three scripts now need the board named.

## Brain image tools: S3-Zero image boots CircuitPython, not TinyUF2 - 2026-12-05

- DEV-326 - `tools/image/build_brain_s3.py` wrote `otadata` blank. A blank otadata makes the ESP-IDF bootloader start the FACTORY partition when one exists, and the Waveshare ESP32-S3-Zero partition table has one (`uf2` = TinyUF2 at 0x2d0000): a freshly repaired Zero came up as a `WS3ZEROBOOT` UF2 drive instead of CircuitPython (found restoring the rig Zero). The image now writes an otadata entry that selects `ota_0` (seq 1, CRC as ESP-IDF). DevKitC unchanged in effect (no factory partition, it booted ota_0 already). Republished the same day: the Zero page (https://buildwithnoknok.github.io/brain-s3/zero/) now serves image 0.68 from `1f0a47e` with the fixed otadata (live files checked against SHA256SUMS); archive prerelease `brain-s3-0.68` (Zero only, the DevKitC stays on `brain-s3-0.65`). Breaking: no.

## noknok 1.40, code.py 0.68, noknok_feeds 0.2.0 - 2026-12-05

- DEV-296 - one wall clock, `c.clock` (`noknok.Clock`, shared via `noknok.clock()`): ok flag, local time with time zone and EU / US summer time (`local()`, `hm()`, `offset()`; zone ids as the products' `timezone` setting). Periodic NTP re-sync: a running brain used to sync once at boot and drift for weeks; now `_service()` queues a re-sync every 6 h (retry 15 min) through `rpc.defer`, so it runs alone, outside any module transaction, bounded to 2 s, and never within 30 s of a `noknok_feeds` fetch (`note_net()`). `sync_time_ntp()` gains `force=` and returns True / False. `noknok_feeds` `utc_offset` / `local_hm` / `clock_ok` are now wrappers around `c.clock` (same answers, checked hourly 2026-2030; new optional `zone=`). Smart Alarm Maxi 1.0.3 (poc) uses `c.clock`. Host test `tools/test_dev296_clock.py` (35 checks). Breaking: no.

## noknok 1.39 - 2026-12-05

- Housekeeping (DEV-317 follow-up, reported with DEV-335) - `_BL_GET_ID_SINCE` no longer lists the X035 (PicoHub, layout 3) stage-1 1.1.0: that version was dropped when DEV-317 was cancelled (code removed in module-I2C-bootloader `45909a0`), so no PicoHub answers 0xB4 at 0x7E. A parked PicoHub missing from the module state is rescued exactly as before (by its saved state); only the never-reachable 0xB4 identify branch is gone. Breaking: no.

## code.py 0.67 - 2026-12-04

- DEV-335 / DEV-334 - a Pico brain with a USB module (Smart Lamp Maxi + LEDs 16x) went deaf on the network about 1 s after the product started, on every boot: no ping, no `/rpc`, "No route to host", while WiFi stayed associated and the product kept running. Bench-bisected on Pi4RFID to the DEV-331 64 KB TLS block: CircuitPython adds a new 64 KB heap area for it, taken from the memory the WiFi stack and the USB host share, and the VM that held it lost its network receive path once the boot Conductor had started the USB host. That same VM is where the product hit `MemoryError` (3112 / 2207 bytes) after the PicoHub hard reset (DEV-334). The block is now held only in a "TLS run" (`nvm[25]`): a boot that finds TLS work (the daily module update check is due, a product switch is pending, the product is missing) reloads into one, does the HTTPS work there with the block (DEV-331 kept: the registry fetch still fails without it), and always reloads before the product. Every product now runs in a VM that never held the block. Cost: one extra reload (~5 s) on those boots only. `CODE_VERSION` (`hello` "code") now matches the file header. Host tests: new `tools/test_dev335_tls_run.py`, `tools/test_post_ota_reload.py` covers the TLS-run reload. Breaking: no.
## Docs: BLE carrier and ESP32-S3 brain notes - 2026-12-04
- DEV-276 - `docs/device-protocol.md` described BLE as "not built, not planned". It now has the BLE setup carrier (section 3.2: ESP32-S3 only, setup mode only, NUS line framing, `session.start`, encrypted frames, setup code, join events, residual risk DEV-330), and the status table matches the code (noknok_ble 2.0.0). New `docs/esp32-s3-brain.md`: one codebase, per-board `settings.toml` pins, USB host and UART console, BLE, antenna, the S3 id change with CircuitPython 11. Docs only, no code change. Breaking: no.

## Brain image tools: ESP32-S3 on upstream CircuitPython with USB host - 2026-12-04

- DEV-319 / DEV-322 - the S3 CircuitPython pin moves to upstream `22f8155`, the merge of adafruit/circuitpython#12026 (USB host for the Waveshare ESP32-S3-Zero and the ESP32-S3-DevKitC-1-N8R8; no release contains it yet). The USB-host flags now come from upstream's own board files, so `build_cp_usbhost.sh` adds only the console on UART0 (GPIO43/44) and refuses a pin whose board files lack USB host; `build_brain_s3.py` pins the same commit. The S3 repair page has a new "Updating a brain" box (S3: this page; Pico 2 W: the `.uf2` from the latest brain release with BOOTSEL; the product and module updates arrive over WiFi, the brain software itself only with this manual step). No brain code changed. Breaking: no.

## noknok 1.38, noknok_usb 1.9 - 2026-12-04

- DEV-303 (bench find) - a cheap USB-A hub on J2 can drop its devices so that they stay listed by `usb.core.find()` but every read fails; a gone module was then never found again (product kept running, rings dark). `noknok_usb` 1.9: a module gone for 3 s whose re-find sees such a stale entry power-cycles the USB port through the PicoHub (`cycle_rail("usb", 500 ms)`), at most once per 30 s for all modules; a really unplugged module is not listed and never triggers it. `noknok` 1.38: `enumerate_usb()` hands the PicoHub's rail cycle to `noknok_usb.set_port_cycler()`. Without a PicoHub nothing changes. Host test `tools/test_dev303_usb_retry.py` (part 1b). Breaking: no.

## code.py 0.66, noknok_usb 1.8 - 2026-12-04

- DEV-303 - a transient USB write error no longer costs the product. `noknok_usb` 1.8: `_send()` retries a failed write once (after the TinyUSB back-off; a module that just went gone is re-found first); it still never raises into the product (DEV-319 rule kept, which is stricter than the ticket's "raise on the second failure"). code.py 0.66: a product that dies of a USB error (`USBError`, "No USB ... found") on a brain with USB host pins is restarted with a hard reset instead of a soft reload, so the PIO-USB host on the rev 1.0 PicoHub comes back (DEV-190); the strike count survives through `nvm[24]`, so a persistent fault still parks after 3. Host test `tools/test_dev303_usb_retry.py`. Bench fix the same day (e8bba6f): the USB-error check no longer uses `type.__mro__` (CircuitPython has none, so on the board the hard reset never fired). Breaking: no.

## code.py 0.65, noknok 1.37, noknok_install 1.0.0 - 2026-12-04

- DEV-120 - multi-file products. `provision` and `/connect` accept `manifest_url` (app 1.16.0+): the brain reads the product manifest itself and installs EVERY `files[]` entry (product.py, helper modules .py/.mpy, data files) with the new `noknok_install.mpy`: into the free slot folder `/data/p0` or `/data/p1`, each file checked (size + sha256 from the manifest, compile check for .py, format header for .mpy), and only then the Store key `pslot` flips to it. A failed required file or a power cut leaves the old product running, never a mix; an optional file that fails is left out. The product runs from its slot (slot folder first on the import path, so `import helper` works); a slot of another product is never run. Sources: only `https://raw.githubusercontent.com/buildwithnoknok/poc/main/` (decided by Christopher 4 Dec 2026); a maker adds their own with `NOKNOK_DEV_SOURCES` in settings.toml; any other `script_url` / `manifest_url` is refused with `reason: "source_not_allowed"`. File names the brain uses (noknok*, adafruit_*, code, boot, built-ins, libraries on the drive) are refused. The parked re-fetch of a manifest product reads only the manifest and compares the file set (sha256 fingerprint): nothing is written when it is unchanged. `hello.capabilities` gains `files`, `hello.product.manifest_url` is new. noknok 1.37: factory reset also forgets `pslot`. Apps that send only `script_url` keep the old single-file path unchanged. Build lists (build_mpy.ps1, build_brain_uf2.py, restore_brain.sh) include `noknok_install`. Tests: new `tools/test_dev120_install.py` (46 checks); test_capabilities / test_board_profile / test_setup_join expect `files` and use poc URLs; all host tests pass. Not bench-run yet (Bob, M-tier). Breaking: a brain now refuses a product URL outside the poc repo (bench scripts with other URLs need NOKNOK_DEV_SOURCES).

## code.py 0.64, noknok_fetch 1.1.0 - 2026-12-04

- DEV-199 - a parked brain (3 crash strikes) saved the published product.py to flash on every parked boot (against ADR-003) and then failed with `MemoryError` reading both copies, so a fixed script never un-parked a large product (Smart Lamp Maxi). It now streams the published script against the file on disk in 1 KB pieces (`noknok_fetch.same_as_file`): unchanged = nothing written; changed = downloaded, saved, strikes reset, product runs. New host test `tools/test_park_refetch.py`. Copy `noknok_fetch.mpy` and `noknok_main.mpy` together. Breaking: no.

## Brain image tools: ESP32-S3 repair page published as a TEST - 2026-12-04

- DEV-322 / D-024 - the ESP32-S3 browser repair page is live as a **TEST** (the S3 is not a product): `https://buildwithnoknok.github.io/brain-s3/` (DevKitC and S3-Zero, image code.py 0.63), archive copy = brain-Pico prerelease `brain-s3-0.63`. The page and its parts sit on GitHub Pages because GitHub Release downloads send no CORS headers, so ESP Web Tools could not fetch them from another origin. `tools/image/s3/index.html` has a TEST banner; README "Publish" has the procedure. No brain code changed. Breaking: no.

## code.py 0.63 - 2026-12-04

- DEV-331 - on a Pico 2 W brain the daily module update pass was skipped on every boot: `[fw] module registry unavailable (MemoryError()) - no firmware will be installed` (since 0.61). Cause, measured on the bench: CircuitPython's TLS takes its buffers (~17 KB, then ~40 KB for an open connection and ~15 KB more when it is reused) from the Python heap, and the Store's first load (a JSON parse of the nvm record, early in `main()`) left its objects spread through the heap's one big free block: largest free block 135 KB before that load, 19-20 KB after it and still at the registry fetch. DEV-320's extra code only tipped it over the edge. `main()` now holds a 64 KB block from before the Store's first use and frees it right before the TLS work (OTA pass, product download) and when the product, the setup hotspot or safe idle starts (largest block at the registry fetch now 49+ KB; with a 48 KB block the pass hung later in an index fetch, so 64 KB). RP2 brains only; the ESP32-S3 takes no block. New host test `tools/test_dev331_tls_room.py` (25 checks); bench script `tools/bench/bench_dev331_ota_registry.py`. Breaking: no.

## code.py 0.62 - 2026-12-04

- DEV-305 - after the daily OTA pass the USB LEDs on a PicoHub were missing until the next reset: any visit of the PicoHub's power manager (X035) to its bootloader switches the USB host port J2 off, and the brain's USB host only finds the modules there again after a hard reset (DEV-45). An X035 app update or rescue already asked for that hard reset (DEV-134); the stage-1 pass's once-per-module version read, a stage-1 update and the layout gate's first read did not. They now call `_hub_bl_visit()` first, which asks for the hard reset before the product (also when the read then fails half-way). Brains without a USB host are unchanged. Known limit: in the pass where the PicoHub is visited, the USB modules miss that day's USB check, so a USB app update waits for the next due pass. Host test `tools/test_dev305_hub_visit.py` (7 checks, 4 fail without it); bench `tools/bench/bench_dev305_hub_visit.py` (Pi4RFID, PicoHub + LEDs 16x on J2: PASS, `USB: 1 module(s)` and the product up after the reset, crash counter 0). Breaking: no.
## code.py 0.61 / noknok.py 1.36 / noknok_usb 1.7 / noknok_board 1.0.0 - 2026-12-04

- DEV-320 - **one brain codebase for the Pico 2 W and the ESP32-S3.** New `noknok_board.py`: detects the brain board at every start from `board.board_id` + the chip name (no flag to set) and holds the board FACTS that are not settings: USB host backend (`pio` on RP2040/RP2350, `native` on the ESP32-S3 with fixed pins IO20/IO19, `generic` for any other chip with `usb_host` = the old behaviour, `null` without `usb_host`), setup routes (hotspot; + BLE on the S3), console (USB; UART0 IO43/IO44 in our S3 image, D-020), Store `nvm`. Pins stay settings in the board's `settings.toml`. **USB host shim:** `noknok_usb` gets its port from `noknok_board.usb_host_port()` (PIO port made in code.py on the Pico; on the S3 the port `boot.py` made a host, via `noknok_board.usb_host_at_boot()`); products and the Conductor import nothing board-specific. **Reserved pins:** `noknok.pin_config()` switches off a group that uses the S3 console pins, puts an I2C bus on the S3 USB pins, or gives the S3 USB host other pins than IO20/IO19, and says why in `config.problems`. The app sees the board: `hello.board` `{id, family, usb_host, setup[], console, heap}` and `status.board` (the id); the console logs `[boot] board <id> (<family>): ...`. `capabilities.usb_host` and the BLE carrier ask the profile (the Pico no longer imports `noknok_ble`). `noknok_board` is optional everywhere (guarded imports): without it a brain behaves as 0.59. Added to the image, `.mpy` and restore lists. Docs: README "One codebase, two brain boards", `docs/provisioning-http-api.md` (`hello.board`, `status.board`). Host test `tools/test_board_profile.py` (46 checks); `test_capabilities.py` / `test_dev209_cache_paged.py` follow the profile and version. Wire format: two new keys, nothing changed or removed. Breaking: no.
- DEV-319 (code merged ahead of its bench acceptance, ticket still In Progress) - **USB host on the ESP32-S3 + hot-plug.** `boot.py` makes the S3's USB port a host at power-up when `NOKNOK_USB_DP/DM` are set (only after the fail-open checks; safe mode or removing the keys brings the device mode back). `noknok_usb` 1.6: 3 failed transfers in a row = module gone (no exception reaches the product, so an unplug adds no crash strike); later calls look for it again by serial every 0.5 s, rebind the SAME object and replay brightness + the last whole-ring and per-pixel commands; `usb_stats()`; 30 ms back-off after a USBError. `tools/usb_sim.py` hot-plug tests incl. 10 replug cycles (54 checks). `tools/bench/s3rig/build_cp_usbhost.sh`: unchanged upstream CircuitPython at the pin with `CIRCUITPY_USB_HOST=1 CIRCUITPY_MAX3421E=0` and the UART0 console (D-019, D-020). Breaking: no.

## Host tests and bench tools - 2026-12-04

- DEV-294 / DEV-328 - all 40 host tests in `tools/` pass again on main (10 failed on Windows with `python -I`). Stubs updated: `microcontroller.cpu.uid` (code.py names its setup hotspot by the id since DEV-260) in `test_download_stream`, `test_mdns_default`, `test_post_ota_reload`, `test_safemode`, `test_wifi_store_copy`; `test_soak_probe` gets a fake `module_flasher` round trip (a module whose saved firmware differs is re-enumerated through its bootloader; the empty stub lost it, the check had failed since the test was added). `test_display_fallback` finds `display_sim` under `python -I`. `test_maxi_tz` no longer needs Linux and `TZ=UTC`: it gives the product script a UTC `time` module as the Pico's RTC is UTC (checked against zoneinfo on Linux: 574416 checks, 0 failures), defaults to the sibling `poc` clone, and now exits 1 on a failure (it exited 0). `test_maxi_tz` / `test_maxi_toggle` print SKIPPED when `poc` or the tz database is missing. `test_http_freeze`: the loop-hold bound allows 60 ms of host scheduler slack instead of 20 ms (a busy Windows PC held 71 ms; the bugs it guards against hold 500 ms or more). New `tools/bench/bench_dev249_thirdparty_t1.sh` (third-party board rig test, was a script on one bench Pi with the brain IP and the noknok module address 0x0d hard-coded; both are parameters now). No brain code changed. Breaking: no.

## Brain image tools: ESP32-S3 browser repair - 2026-12-04

- DEV-322 - **an ESP32-S3 brain is repaired from a browser.** Its USB port is a host (DEV-319), so it has no CIRCUITPY drive and no USB console, and the Pico's BOOTSEL drag does not exist. Chosen path: the chip's ROM download mode (hold BOOT, tap RESET; no firmware state can block it) plus a web page with ESP Web Tools (Chrome/Edge, Web Serial) that writes the brain image. New `tools/image/build_brain_s3.py` builds that image from our CircuitPython build (D-019/D-020) + the brain files (same set as the Pico image + the BLE setup files, `.mpy`) as parts read from the build's own partition table: bootloader + partition table, blank otadata, CircuitPython, CIRCUITPY FAT. The `nvs` partition (= nvm = the Store: WiFi copy, settings, strikes) is never written by the repair, so the brain rejoins its WiFi and fetches its product without the app; the factory-reset manifest writes it blank. CircuitPython's own `firmware.bin` is not written whole because its padding would erase the Store. Output = a static page (`tools/image/s3/index.html`, two buttons: Repair / Factory reset, no whole-chip erase) + ESP Web Tools manifests + parts + SHA256SUMS. New `tools/image/bench_flash_s3.py` (S3 rig): breaks a brain on purpose (garbage `code.py`, reboot loop, erased FAT) and repairs it with the same manifests over esptool. Shared FAT builder (`build_brain_uf2.py`) now also writes FAT12 for small volumes (S3-Zero, 960 KB); the Pico image stays byte-identical (`tools/test_brain_uf2.py` PASS). New `software/boards/esp32s3_devkitc|esp32s3_zero/settings.toml` (pins for the S3 images). Options weighed, customer steps, crash recovery on the S3 and the bench test: `tools/image/README.md` "ESP32-S3 brain". Not published yet (decision D-024). No brain code changed. Breaking: no.

## code.py 0.59 / noknok_ble 2.0.0 - 2026-12-04

- DEV-277 - **BLE setup session wire format v2** (security review). (1) AES-CTR IV is now direction | frame counter (8 bytes) | 7 zero bytes. In v1 the frame counter sat in the low IV bytes that AES-CTR itself counts up per 16-byte block, so block k+1 of frame c used the same keystream as block k of frame c+1: a passive listener who could guess one frame (e.g. `hello`) could read parts of the next (shown on the `provision` frame with the bench client). (2) Key label `noknok-ble-v2`, so a v1 client fails cleanly at the first frame. (3) The frame counter is range-checked (1 .. 2^64-1) before the MAC, instead of relying on `int.to_bytes()` raising. (4) A plaintext `hello` is dispatched without its `args`: the DEV-141 `ack` only counts inside the encrypted session. Host test `tools/test_dev274_ble_carrier.py` now models real AES-CTR block counting (29 checks, incl. "no keystream block reused" and a check that it catches the v1 layout); `tools/bench/s3rig/s3_ble_setup.py` speaks v2. Residual risk, unchanged and documented in `docs/provisioning-http-api.md`: the setup code does not stop an active attacker in range (see DEV-330). Pico 2 W: no change (no BLE). Breaking: yes for BLE clients (v1 clients are refused), no for the hotspot path.

## code.py 0.58 / noknok.py 1.35 / noknok_ble 1.0.0 - 2026-12-04

- DEV-274 - **setup over Bluetooth LE on ESP32-S3 brains**, re-implemented from the exploration draft PR #4 (kept: Nordic UART carrier for the existing `/rpc` Dispatcher, X25519 + AES-256-CTR + HMAC session with the setup code (PoP) in the key, pure-Python SHA-256 because CP 11 `hashlib` leaks on the S3 (switch back: DEV-301), 120 s idle drop, reset when the BLE stack stays dead). Changed in review: (1) on a plaintext link only `hello` is answered (PR #4 refused only `provision`; `factory_reset`, `reboot`, `settings.*`, `roles.*`, `wifi.scan` were open); (2) a wrong setup code / tampered / replayed frame drops the link and locks `session.start` for 2, 4, 8 ... 60 s; (3) the join result is pushed to the app as encrypted events (`joining`, then `connected` with ip ~2 s before the reset, or `failed` with reason), so a successful setup is seen over BLE, not only as a disconnect; (4) setup code defaults to `4242` (decision 19 Nov 2026), `NOKNOK_BLE_POP` overrides, `NOKNOK_BLE = 0` turns BLE off. BLE starts only inside `run_ap_provisioning()` (left only through `nk.hard_reset()`; the adapter is never disabled). Pico 2 W: `noknok_ble.available()` is False, nothing starts, hotspot path unchanged. `noknok.py` 1.35: on an ESP32 brain whose USB port is a host (no `usb_cdc` console) noknok's log lines now go to `print()`, i.e. the UART console; before they were dropped. Wire format and events: `docs/provisioning-http-api.md` "BLE setup carrier". `lib/adafruit_ble` (10.1.5 .mpy) added. Host test `tools/test_dev274_ble_carrier.py` (22 checks, real carrier + session + x25519 against an independent app side); bench `tools/bench/dev274_pico_check.py`; `tools/bench/s3rig/s3_ble_setup.py`: new modes `plaintext`, `lockout`, `provision` waits for the pushed join events. Bench: DevKitC (CP 11.0.0-beta.0 lab build) boots 0.58, hotspot + BLE advertising together, product mode `/rpc hello` OK; Pico 2 W a324 check PASS. BLE end to end NOT run yet (no BLE adapter on agent-hq, D-018 step 2). Breaking: no.
## code.py 0.57 / noknok_usb 1.5 - 2026-12-03

- DEV-209 - the parked-module rescue (`_cached_image`, e.g. a PicoHub left in its bootloader) and USB app images (`_cached_usb_image`, LEDs / LEDs 16x, and the OTA pass's `get_image` for USB) read the cached image with ONE `fh.read()` of the whole file. That needs one free block of the image size, which a booted, fragmented brain often does not have (MemoryError at ~16 KB): the rescue failed and the module stayed parked. They now open the cache through the new `_cache_open()` as a `noknok_fetch.CachedImage` and are read page by page, the same path the I2C OTA flash uses since DEV-205 (size and crc32 still streamed and checked against the sidecar first; layout gate unchanged). `noknok_usb.crc32()` takes the image's already-checked `known_crc32` (a `CachedImage` supports slices only), like `module_flasher.crc32()`. `noknok_fetch` is still imported only when an image is really flashed. Stage-1 images (small) are still read whole. The ticket's other half (Store write MemoryError after an OTA flash) was already fixed by DEV-302 (code.py 0.55). New host test `tools/test_dev209_cache_paged.py` (17 checks with a real 20 KB cache file and the real `UsbModuleFlasher`: largest single read 1 KB instead of 20 KB, integrity rules, every byte on the wire, VERIFY CRC; 5 of them fail on 0.56); `test_usb_stage1.py` / `test_fetch_to_cache.py` follow the new name. Not run on hardware yet. Breaking: no.
- DEV-289 - the on-device firmware cache heals itself. The online OTA pass skipped the download when the cache sidecar (`fw_<type>.json`) already named the published version + crc32, without looking at the `.bin`. A `.bin` damaged after its sidecar was written (bit-rot, a bad write) was then refused at flash time ("cached image crc32 ... != sidecar") on every due boot and never fetched again: the module stayed outdated until a new version was published, and an offline rescue from it failed too. Now the pass streams the cached `.bin` against its sidecar before it skips (`_cache_damage()`, read-only, 1 KB chunks, online OTA pass only); a damaged, truncated or missing `.bin` is fetched again and replaced via tmp + rename as before. No new filesystem write path (the ticket's "delete on failure" would have added one outside the OTA pass, ADR-003). Host test `tools/test_dev289_cache_heal.py` (8 checks, real `check_and_flash_modules()` cache loop + real `open_cached`, only the download faked; 4 fail and one crashes on the previous code). Not run on hardware yet. Breaking: no.

## Bench tools: ESP32-S3 rig - 2026-12-03

- DEV-326 - new `tools/bench/s3rig/` (README there): drives an ESP32-S3 brain from a bench host without hands. `s3_ble_setup.py` (BLE setup as the app does it, PR #4 protocol; the setup code is read from a mode-600 host file, never printed; loopback-tested against PR #4's `noknok_ble_session.Session`: right code passes, wrong code refused), `s3_pop.py` (creates the bench code and writes it to the brain as `NOKNOK_BLE_POP`), `s3_console.py` (UART0 capture / wait / Wi-Fi MAC), `s3_cut.py` (Shelly power cut + restart log, PASS on the ROM's own `rst:0x1 (POWERON` line), `s3_check.py` (preflight). `tools/pico.py`: `PICO_PORT=<path>` (or `PICO_SERIAL=/dev/...`) uses that port, for boards on a USB-UART adapter. No brain code changed. Not run on S3 hardware yet (rig not wired). Breaking: no.

## Brain image release brain-0.56 - 2026-12-03

- DEV-158 - the one-file brain image is now published as a GitHub Release per brain release (tag `brain-<code.py version>`, first: `brain-0.56`, Pico 2 W, CircuitPython 10.3.1): the recovery `.uf2` (Store kept), the `-wipe.uf2` (factory state), both `.sha256` and manifests, plus fixed-name copies so `releases/latest/download/noknok-brain-recovery.uf2` and `.../noknok-brain-wipe.uf2` always give the newest. `tools/image/README.md`: "Use a published image" (checksum check on Windows/Linux/macOS, BOOTSEL drag, Pico 2 W only - the S3 brain needs its own path, DEV-320/322) and the release procedure (who builds, public-repo file check, publish commands). `tools/test_brain_uf2.py`: the "no host path inside the .mpy" check failed on `noknok_main.mpy` and `noknok_feeds.mpy` because their `https://` URLs contain `:/`; it now looks for a real drive path (`C:/`, `C:\`) or a home folder. New `tools/image/check_release.py` (downloads a published release like a customer and checks files, checksums, UF2 structure and the public-repo rule) and `tools/image/bench_flash_image.sh` (flashes an image onto a bench Pico 2 W without pressing BOOTSEL and checks boot, Store and file list). Bench (old Pi4, Pico 2 W a324, 3 Dec 2026): recovery image over an older code version boots 0.56 with the Store byte-identical and exactly the manifest's files, `verify_brain.py` VERIFY OK with 5 modules; `-wipe` image: Store without module state, setup hotspot ~36 s after the copy. No code change on the brain. Breaking: no.

## code.py 0.56 / noknok.py 1.34 - 2026-12-02 (branch dev-316-stage1-bus-b, not released; release order: this brain on every brain first, THEN republish V003 stage-1 1.3.0)

- DEV-316 - the brain's daily stage-1 pass failed on every **bus B** module ("bootloader did not appear at 0x7E" after 2 s; v1.5.0 gate 2 Dec 2026: Buzzer 0x0C, Knob 0x0A, LED Button 0x0D failed, bus A Buzzer and Display passed). Cause: `_stage1_pass()` built the entry for `bootloader_version()` / `stage1_update()` without `"i2c_bus"`, so `Conductor._entry_bus()` fell back to bus A and the 0xB0 went to an address nobody holds on bus A (NACK, swallowed by `ModuleFlasher._write`). Fixed three ways: the pass passes the module's bus; `_entry_bus()` resolves a missing bus by UID before defaulting to A (bench scripts and other callers); `ModuleFlasher.enter_and_wait()` asks for the bootloader twice (DEV-147, as `bootloader_version()` already did) and says in the error whether the 0xB0 was ACKed at all. `flash()` and `flash_stage1()` use it. The X035 (PicoHub) failure in the same pass is a different one (it got past BOOT) and is NOT fixed here: see DEV-316. Host test `tools/test_stage1_bus.py` (28 checks incl. review cases: same address on both buses, bench-script entries without a bus, error text;  real `_stage1_pass` + `Conductor.stage1_update` + `ModuleFlasher` on a fake two-bus world; 7 of them fail on 0.55/1.33); `tools/test_rescue_paths.py` stub fixed (`microcontroller.cpu`). Not run on hardware. Breaking: no.

## code.py 0.55 / noknok.py 1.33 - 2026-12-01

- DEV-302 - two places where the brain ran out of *contiguous* memory (free memory was there, but no single block big enough). (1) **Store writes**: every write built the ~4 KB record 4-6 times as separate blocks (`json.dumps` str, `.encode()` bytes, header concatenation, and `_fit()` encoded it again); after the daily OTA pass the heap had no 4 KB hole left, so the `[FW]` event after each module update failed with `[store] write failed: MemoryError (4005..4332 bytes)` and the new state was not saved. Now `noknok.Store` takes ONE 4 KB record buffer at its first use (early in boot) and encodes the record into it piece by piece (`_RecWriter`; the biggest allocation per write is one escaped string such as an event line); the event ring is trimmed in place (1/8 of the ring at a time when the record is full). Record format unchanged: records written by 1.32 read back and vice versa. (2) **Product start**: `exec(open(product.py).read())` needed the whole source as one string; the 37 KB Smart Lamp Maxi asked for 26-35 KB and crashed 0.1 s after "running /data/product.py" on fragmented boots (the first boots after the module set changed), three times = parked. code.py now *imports* the product from its folder (`_start_product()`), which compiles from the file in small chunks; the product runs as module `product` (no product in `poc` checks `__name__`). Host test `tools/test_store_lowmem.py` (20 checks: format, full event ring, allocation peak, import start); bench script `tools/bench/bench_dev302_boots.py` (repeated hard resets with the module state forgotten, counts crashes / Store write failures). Breaking: no (a product that relied on `__name__ == "__main__"` would not run its main block; none does).

## noknok_rpc 0.7.2 - 2026-11-25

- DEV-293 / DEV-286 (part 2) - after a `Connection: close` reply the brain no longer closes the connection first: it waits up to 1 s (`LINGER_S`, non-blocking inside `poll()`, at most `LINGER_MAX` 4 at once, they take no `MAX_PENDING` slot) for the client's close, then closes its end. Why: whoever closes first keeps TCP TIME_WAIT for 2 x 60 s, and CircuitPython's lwIP takes every record from the same RAM as the Python heap (`MEMP_MEM_MALLOC`, `port_malloc`). A client that sends `Connection: close` and opens a new connection per request (Python urllib, so `tools/rpc_call.py`, and other bench tools) piled them up on the brain until ping and `/rpc` stalled. Bench Pi4RFID 25-26 Nov (brain 951b, code 0.53, router control ping from the same Pi): ONE client, 150 `Connection: close` requests: 0.7.1 31 / 35 / 31 % ping loss, ~145 s; 0.7.2 0 / 0 / 0 % (Bob's re-run on DEV-299: 0.7.1 ~38 %, 0.7.2 0-4 %, so expect 0-4 %), 17-21 s (home WiFi and Mango path, A/B alternating). What it does NOT fix: the DEV-293 two-client stall as Bob's curl harness measures it. curl sends no `Connection: close`, so the brain keeps its connection and curl already closed first on 0.7.1; 0.7.2 counted `client_closed` 0 / `brain_closed` 0 there. A/B on Bob's harness (Mango, bench_dev249_product, 2 sets per arm): compact status / mem pollers 0-36 % loss on both, `full` poller 81-96 % on both. Under that load the brain's WiFi association drops (`link.drops` 11 in 11 min under load, 0 in 4 min idle): below Python, DEV-295. New `mem.link` fields `client_closed` / `brain_closed`. Host test `tools/test_http_freeze.py` (+5 checks; 3 updated: the client now closes first). New bench tool `tools/bench/rpc/two_client_stall.py`. Breaking: no (a client that waits for the server to close gets the full reply; its close comes 1 s later).

## code.py 0.54 / noknok.py 1.32 / noknok_usb 1.4 - 2026-11-26

- DEV-298 - the daily update pass installs a newer stage-1 bootloader on CH32V203 USB modules (LEDs, LEDs 16x) that run USB bootloader 2.0.0 (flash layout 4, registry `bootloader.stage1.CH32V203`). A USB module answers `0xB1` only in its bootloader and the Pico's USB host only sees it there after a brain hard reset, so the work runs as *bootloader visits*: the version is read whenever the module is in its bootloader anyway (app update, rescue) and kept per USB serial in the Store (`usb` record, `bl`; `null` = bootloader 1.x, never offered a stage-1); a module never read gets one dedicated read visit (one extra reset in its lifetime; again only if it shows up with an app version this brain did not install, `bl_app`, e.g. after the one-time layout-4 full image); a stage-1 update costs up to 3 extra resets (ask -> install stage-1 from the cache -> push the app from the cache -> verify). Same layout and exact cached version only; at most 2 install attempts per published version and 2 read visits per module, so a failing module cannot loop. `noknok_usb.UsbModuleFlasher`: `get_version()` (3 tries: the first read after enumeration can come back empty), `flash_stage1()` (`0x06 VERIFY_STAGE1`, errors 4 and 8 with plain messages), `boot_only()`; the app flash drains a late reply first. `noknok.Conductor`: `usb_bootloader()`, `usb_schedule_visit()`, `usb_fw_pass(..., get_stage1=)`. `noknok_main`: `_usb_stage1_plan()`, `_cached_usb_stage1()`, `_resolve_stage1()` keeps the chip name. LEDs app indexes still need no `layout`. I2C modules and brains without a USB stage-1 in the registry are unchanged. Host test `tools/test_usb_stage1.py` (65 checks: wire bytes, the 4-boot sequence, power cut mid-write and after VERIFY_STAGE1, wrong image, 1.x, caps); `tools/test_usb_fw_pass.py` stub fixed (`microcontroller.cpu`). Breaking: no.

## Feeds docs and probes - 2026-11-25

- DEV-281 - bench probe scripts of the Explorer account moved into `tools/bench/feeds_probes/` (app-channel stall, Wi-Fi loss, 60 min soak); README "Data feeds" now points at the architecture repo for the design record and ADR-013. No code change, `noknok_feeds` stays 0.1.1. Breaking: no.

## noknok_feeds 0.1.1 - 2026-11-25

- DEV-281 - new library `noknok_feeds.py`: public data for products without network code in the product (the poc validator rejects sockets in a product). Providers `departures()` (transport.opendata.ch stationboard with the API's field filter: 25 KB -> 2.5 KB), `weather()` / `geocode()` (Open-Meteo), `power_price()` (Energy-Charts, hourly averages); `get_json()` with a size cap (6 KB), a 6 s timeout, a heap guard (`MIN_FREE` 50 KB) and `FeedError` for every failure; `Feeds` manager (`add`, `update`, `poll` = at most one blocking fetch per call, round robin, backoff 15/30/60/120/240 s, last good data kept, never raises); EU summer-time helpers without `time.localtime`. Not imported by the brain program; added to the three library lists (`tools/build_mpy.ps1`, `tools/image/build_brain_uf2.py`, `tools/restore/restore_brain.sh`). Host test `tools/test_feeds.py` (54 checks, real recorded API answers). **Bench on a Pico 2 W (20 + 23 Nov, weak Wi-Fi):** all three providers work over HTTPS; first connect to a server 4-13 s, later fetches 0.2-0.9 s, 33-70 KB heap per HTTPS server; with the app server up and three servers fetched heap fell 174 -> 26 KB and one fetch blocked 153 s (the connect ignores the timeout), which the heap guard now prevents; recovers by itself ~65 s after a Wi-Fi loss; 60 min soak, one server, 30 s refresh: 103 of 113 fetches ok, no leak, app channel slow or unreachable 8.6% of the hour; `.mpy` 5.9 KB. Breaking: no.

## Display bench tools + simulator - 2026-11-25

- DEV-69 - display bench scripts, simulator and docs brought up to display firmware 0.7.1 on rev 1.1 (they were written for fw 0.5.0 on a portrait rev 1.0 rework board). `tools/display_sim.py`: default geometry is now the module's boot geometry, 160x80 landscape (`make_display(80, 160)` for portrait); the error byte is read-to-clear like fw 0.7.1 (DEV-44); unknown command = error 2, too-short command = error 1 (was 1 for both); `SET_ROTATION` / `SET_ORIENT` change the virtual geometry; `panel.err_log` keeps every error for assertions; 76 checks (was 71), incl. one that fails if the firmware's `DEFAULT_ROTATION` stops being landscape. `software/bench_dev41.py`: layouts follow `d.width` / `d.height` (on the landscape default the old fixed portrait layout clipped text and raised "region 'net' is off the panel"), and an error tap records every error byte the driver's own polls read (on fw 0.7.1 `wait_ready()` consumed them, so a step only reported its last command). `software/display_test.py` `demo2`: same geometry fix (it crashed on the landscape default), wiring note points at `settings.toml`. `software/status_probe.py`: header updated (read-to-clear, pins from `settings.toml`). New `tools/sim_bench_dev41.py` runs `bench_dev41.py` against the simulator (both orientations: 8/8 steps, no module error). README display rows refreshed. Bench (Pi4RFID, 25 Nov 2026, rev 1.1 + display fw 0.7.1, noknok.py 1.30, 160x80): new `bench_dev41.py` 8/8 with no module error (21 ms per region update, about 90 ms per scrolling print line, about 17 ms per icon); the old script on the same rig fails `regions` (`region 'net' is off the panel`). noknok.py unchanged. Breaking: no (sim default geometry changed; callers that need portrait pass it, `golden_sim.py` already does).

## code.py 0.53 - 2026-11-25

- DEV-286 (part 2) - the default `status` reply now fits in one TCP segment (at most 1100 bytes of JSON before the envelope, `STATUS_BUDGET` in `noknok_main.py`). Why: a reply bigger than one segment while a second client had a connection open stalled the brain's whole network path. Bench Pi4RFID 25 Nov (bench_dev249_product, 7 third-party boards, PicoHub; status poller 1/s + 30 `mem` calls + ping 5/s): 0.52 (2848 bytes) 84 % ping loss, 22/30 calls in 83 s; the split proved size is the trigger, not the PicoHub I2C read (status without the I2C read, 1157 bytes: 0 %; the same padded to 2920 bytes: 90 %; 1459 bytes still 85 %). New default reply: third-party rows leave `modules` (`thirdparty_total` gives their count), `link` and `last_bad_request` leave it too (`link` is now also in `mem`), and events are dropped until the reply fits - with a PicoHub and many modules often all of them; `status {"since": n}` is an event page without `modules` / `power`, so up to 10 events fit. `status {"full": true}` returns the old reply with every row, `link` and `last_bad_request` (up to 3000 bytes) - not for polling next to another client. `_fit_status` serialises the reply once instead of once per dropped event. Breaking: YES - the app reads third-party rows from `status {"full": true}` (DEV-250 boards page and setup), the event history pages with `since`; bench tools that read `status.link` get it from `mem` (or `full`).

## noknok_rpc 0.7.1 - 2026-11-24

- DEV-286 - `/rpc` replies were sometimes cut after the first TCP segment (or after the headers) and `status.link.cut_replies` stayed 0. Cause: the reply is sent with a socket timeout no longer than the 0.5 s reply budget; when the client had not acknowledged the first segment yet, `send()` raised a timeout (errno 110/116) instead of "try again" (11), and adafruit_httpserver retries only "try again": the timeout escaped, the socket was closed and nothing was counted. Now a send timeout is retried like "try again" while the budget lasts (a reply that still does not fit is cut and counted, as before), and a reply that any other send error ends counts in `cut_replies` as well, with `status.link.send_errors` and `last_send_err` (errno) as new fields. Host test `tools/test_http_freeze.py` (+3 checks; the timeout case sends only the 92 header bytes on 0.7.0). Not fixed here (same ticket, open): two clients at once still stall the brain for minutes with heavy ping loss - the network stack itself, see DEV-286. Breaking: no (two new `status.link` fields).

## code.py 0.52 - 2026-11-23

- DEV-283 - `code.py` is now a stub (`import noknok_main; noknok_main.main()`); the program moved unchanged to `software/noknok_main.py` and ships precompiled as `noknok_main.mpy` (added to `tools/build_mpy.ps1`, `tools/image/build_brain_uf2.py`, `tools/restore/restore_brain.sh`; `boot.py` fails open when it is missing, like `noknok` / `noknok_rpc`). Why: CircuitPython compiles `code.py` from source at every boot, and near 170 KB the brain joined WiFi but then answered no ARP / ping / HTTP ("deaf", 0.50 at 173.9 KB: 4 of 4 boots). As `.mpy` there is no on-device compile, so the program can grow again. Also in this version (was 0.51, never released): the `thirdparty.*` ops live in `noknok_tp_rpc.mpy`. `CODE_VERSION` (`hello` → `code`) is in `noknok_main.py`; `build_brain_uf2.py` reads it there. Host tests that load the program now read `noknok_main.py`. Breaking: no for the app and products; a brain updated by hand needs `noknok_main.mpy` next to the new `code.py` (restore_brain.sh and the UF2 image include it).

## code.py 0.50 - 2026-11-20

- DEV-249 - the app can see and name third-party boards. `status.modules` lists them after the noknok modules (`thirdparty: true`, `address`, `confidence`, `uid` `tp-<type>-<bus>-<addr>`, plus `height` for the OLED or `candidates` / `hint` for unknown boards), from the rows the library caches at boot, so a status poll never probes. New ops: `thirdparty.assign {bus, address, type}` names a board the brain cannot identify, `thirdparty.set {bus, address, height}` sets the OLED panel height, `thirdparty.forget {bus, address}` undoes both and re-detects at once, `thirdparty.check` returns the pull-up load per bus, `pass` and plain-text warnings (move a board to the other bus, cut a pull-up jumper). Namings go to the Store (key `thirdparty`, nvm/FRAM), never a file, so they survive a reboot and an OTA. `code.py` never imports `noknok_thirdparty`: the ops use the copy a product loaded and answer `no library` for every other product. With third-party rows, `status` drops events (never rows) to stay under the 3000-byte reply cap. Errors and fields: `docs/provisioning-http-api.md`. Host test `tools/test_thirdparty_ops.py` (43 checks, real library + Store). Breaking: no (new ops and row fields; older apps ignore them).

## noknok.py 1.31 - 2026-11-20

- DEV-249 - factory reset (knob hold or the `factory_reset` op) also wipes the third-party board namings (Store key `thirdparty`), like roles and settings. Breaking: no.

## noknok_thirdparty 0.3.1 - 2026-11-18

- DEV-248 (from the RDM-13 exploration) - new library for third-party Qwiic / Stemma QT boards: `noknok_thirdparty.py` (core: registry, `attach()`, `assign()`, `identify()`, pull-up budget) plus one file per driver (`noknok_tp_veml7700`, `_tmp102`, `_lsm6dsox`, `_ads1115`, `_msa311`, `_ssd1306`, `_soldered_pir`) and `noknok_tp_info` (status rows, pull-up hints). Drivers are imported only when a chip answers at one of their addresses and unloaded again if nothing matches; every read returns None on an I2C hiccup, and a driver sets its chip up again after a bus power loss. Boards without an ID are never probed (the user names them). No reserved addresses (DEV-246 cancelled): boards are plugged in with the brain off and DEV-119's boot-time scan allocates noknok modules around them; hot-plug is not supported. Shipped as `.mpy` (added to `tools/build_mpy.ps1`, `tools/image/build_brain_uf2.py`, `tools/restore/restore_brain.sh`); `code.py` does not import it. Needs noknok.py 1.30 (DEV-245, PR #5) for the bus clear. Bench 2026-11-18 on the current `main` build (CircuitPython 10.3.1; 6 boards + Soldered PIR next to the PicoHub and a Buzzer): RAM core 6.4 KB, drivers 1.0-2.3 KB, all 7 boards 20.9 KB; identification cross-check 11/11; a bus power cycle on A and on B recovered every board; a board present at boot on a module's saved address made the module move, the board kept working (DEV-252 test 6). VEML7700: while auto-ranging up from the start range a zero count now reads None ("no value yet") instead of a false 0.0 lx (seen in a 0.7 lx room). For the app ops (DEV-249): `tp.remember()` / `tp.forget()` keep user namings and the OLED height in the Store (key `thirdparty`, nvm/FRAM, ADR-003), `attach()` applies them by itself (survives a reboot, bench 9/9) and caches compact status rows in `c.thirdparty_rows` (7 boards = 951 bytes JSON, status is capped at 3000). Review fixes (0.3.1): nothing in the library raises into a product - a broken saved naming (type no driver has, key that does not parse, entry that is not a dict, driver that fails in setup) is logged and skipped instead of crashing every boot, and a transfer or probe on a bus that was deinit'ed returns None (ValueError / RuntimeError, not only OSError); VEML7700 keeps the product's autorange / start step through a power-loss recovery. Host test `tools/test_thirdparty_robust.py`. Breaking: no.

## noknok.py 1.30 - 2026-11-20

- DEV-245 (renumbered: DEV-21 took 1.28 and 1.29 on main; RDM-13 WP1, from the exploration account) - I2C bus clear before a bus is opened. A third-party Qwiic / Stemma QT chip interrupted in the middle of a register read (soft reload, crash, Ctrl-C, Pico reset while the PicoHub keeps the bus powered) holds SDA low; `busio.I2C` then failed with "No pull up found" and the Conductor skipped the whole bus, PicoHub manager included ("check your wiring", 0 modules). `_init_i2c()` now calls `_bus_clear()` first: it clocks SCL (at most 9 pulses, NXP UM10204 3.1.16) until SDA is free, sends a STOP and logs `[i2c] bus A: SDA was held low - released after 1 clock pulse(s)`. A bus that is switched off (PicoHub rail off: SDA and SCL both low) is not clocked and gets no extra log line. Normal boots are unchanged (SDA high = nothing done). Bench 2026-11-18, full `main` image (code.py 0.44) installed on a Pico 2 W + PicoHub MOD-0011 with a Buzzer and 6 third-party boards: bus A jammed on purpose before each reset; stock 1.26 found 0 modules on bus A, the patched build released it after 1 pulse and found both bus A modules 5/5; with bus B switched off only busio's existing "bus B unavailable" line appears, no "still stuck". Logs in the DEV-245 pull request. `_bus_clear()` never raises (a pin already in use, e.g. a settings.toml typo that gives both buses one SCL pin, returns 0 and busio reports the bus as before, no boot crash) and uses `microcontroller.delay_us(5)` for the pulse halves. The Store's temporary bus A for the FRAM opt-in (`NOKNOK_FRAM=1`) is cleared too, so a jammed bus no longer makes the Store fall back to the nvm record. Host test `tools/test_bus_clear.py` (incl. busy SCL / SDA pin). SPDX header added to `noknok.py`. Breaking: no. Re-based onto main after DEV-233 took 1.27 (Bob, 19 Nov): version moved to 1.28; Bob re-checked on the rig with b4a4ac2 (hard reset x3 with a VEML7700 on bus A: released after 1 pulse, 5 of 5 modules found each time).

## noknok.py 1.29 - 2026-11-20

- DEV-21 - review fix (Sam): the rescue gate for `0xB4` at 0x7E is per flash layout from the stage-1's own `0xB1` reply: V003 (layout 2) from stage-1 1.3.0, X035 (layout 3, PicoHub) from 1.1.0 (`_BL_GET_ID_SINCE`). 1.28 compared the version across chip families (> 1.2.0), which shut out the X035 1.1.0 that answers `0xB4` with its fixed type 0x07. Unknown layouts never get the new command. Tests: `tools/test_foreign_device.py` rescue cases now 5 (V003 1.3.0 / 1.2.0, X035 1.1.0 / 1.0.0, unknown layout). Breaking: no.

## noknok.py 1.28 - 2026-11-20

- DEV-21 (ADR-005) - the brain asks modules who they are. New `Conductor.identify(address, bus)`: writes `0xB4` GET_ID, reads the 10-byte `[UID x8][TYPE][CRC8]` reply (same as at 0x7F) and accepts it only with a valid CRC-8, a known type and a real UID (old apps answer zeros, whose CRC-8 is also 0). Restore asks it first at every saved address: the saved UID answers = restored; another noknok module answers = stale entry, not restored, sent through the bootloader round trip so it re-enumerates as itself (`[MODULE]` event; before, a same-type, same-firmware module was restored under the wrong UID); a module saved with 0xB4-capable firmware (`GET_ID_SINCE`: Buzzer 3.6.0, Knob 2.4.0, LED Button 2.5.0, Display 0.8.0, PicoHub 0.4.0) that does not answer = foreign, not restored (a foreign chip can echo 0x01 to 0xB1, it cannot produce a UID + CRC). Modules on older firmware keep the DEV-119/DEV-204 0xB1 check, so old and new modules mix. Rescue: a parked module whose UID the state does not know is asked `0xB4` at 0x7E, only when its stage-1 is newer than 1.2.0 (DEV-22 keeps the type); stage-1 1.2.0 never gets the new command. No bus scanning. Tests: `tools/test_foreign_device.py` (+14 DEV-21 checks; the phantom check now allows the 2 GET_ID probes). Breaking: no.

## code.py 0.49 - 2026-11-20

- DEV-268 - `hello` returns `capabilities` (`i2c` always, `i2c_b` when bus B pins are set, `usb_host` when the USB host pins are set AND the build has the `usb_host` module, so not on an ESP32-S3 build today). `provision` takes an optional `requires` list (the product manifest's needs, sent by app 1.12.0+): a brain that lacks one answers `accepted:false, reason:"brain_lacks", missing:[...]` and changes nothing (no join on the hotspot, no product switch on home WiFi). An older app sends no `requires`: no check. Replaces the manifest field `brain_type`. Tests: `tools/test_capabilities.py` (11). Breaking: no.

## noknok_rpc.py 0.7.0 - 2026-11-20

- DEV-198 - HTTP keep-alive for `POST /rpc`. Every request used to be a new TCP connection that the brain closed; at about one request per second (a person changing settings fast) that alone cost the brain's network stack 44-80 % ping loss (DEV-191 churn1 71.7 %, DEV-198 verdict 44 %, bench 20 Nov 79.6 %). Now a client that keeps its connection (HTTP/1.1 without `Connection: close`; the app's single `http.Client` does) sends its next request on the same connection. Bounds: `KEEPALIVE_MAX` 2 kept connections (one of the 3 slots always free), `KEEPALIVE_IDLE` 20 s (longer than the phone's 15 s, so the phone closes first and the TIME_WAIT is on the phone), `KEEPALIVE_REQS` 200; an idle kept connection is closed when a new client needs its slot. Setup pages and other routes still close after every reply. `status.link` adds `requests`, `reused`, `ka_evicted`. Tests: `tools/test_http_freeze.py` (+15: keep-alive section; the older cases now send `Connection: close`). Bench: `tools/bench/bench_dev198_keepalive.py`. Breaking: no.

## noknok.py 1.27 - 2026-11-19

- DEV-233 - `NoknokPicoHub` supports power-manager firmware 0.4.0 (DEV-143): `set_min_input_voltage()` now accepts 12 (0 / 12 / 15 / 20), new `set_fixed_input_voltage(9 | 12 | 15 | 20 | None)` sends `0x24` and returns the result code (NO_POWER = the charger does not offer that level, the board stays on its demand level); `status()` decodes `inputs.fixed_set` (0x20) and `warnings: fixed_not_offered` (0x40). On a 0.3.x power manager the new call answers UNKNOWN (0xFF) without raising, so a product keeps running. Tests: `tools/test_picohub.py` (+12, the old "12 refused" check now expects 12 accepted and 13 refused). README PicoHub section updated. Not tested against real 0.4.0 hardware (rigs taken): see the ticket. Breaking: no.

## code.py 0.48 - 2026-11-19

- DEV-265 - the fallback `SCRIPT_URL` (used when the saved credentials carry no `script_url`: a brain provisioned without a product, or credentials restored from an older format) pointed at `trio_demo.py`, which was deleted on 24 Jun 2026: the brain got HTTP 404 on every boot and fell back to the setup hotspot, which looks like "setup did not work". It now points at the public poc product Button Light (`scripts/button_light.py`). New check `tools/test_fallback_url.py` fetches the constant and fails (exit 1) when it is not HTTP 200 and a product script; exit 2 offline. Decision (Sue/Tom): a working default product, not "report no product to the app", because the latter needs a new boot state and app handling and cannot be bench-tested overnight; revisit if a product choice should become mandatory. Breaking: no.

## code.py 0.47 - 2026-11-19

- DEV-187 - new /rpc op `mem` for bench watchers: `mem_free`, `mem_alloc`, `uptime`, `strikes`, about 100 bytes, no events / module list / I2C read. Why: the `status` reply (1.9-2.3 KB) stalled about 10 s in the lwIP send retry under concurrent hello + settings.get traffic and was then cut (DEV-175): 65 % of the watcher's memory reads failed in the DEV-181 run. `status` is unchanged and the app does not call it. Docs: `docs/device-protocol.md`, `docs/provisioning-http-api.md`. NOT bench-tested yet (rigs taken): Bob switches `night181.py`-style watchers to `mem` and counts reads over 2 h. Breaking: no.

## code.py 0.46 - 2026-11-19

- DEV-272 - the list of WiFi networks in setup mode is ONE scan taken at boot (a scan with the hotspot up or after a failed join hung the radio, DEV-130/136), so one bad scan stayed for the whole session: on the bench a boot listed 2 of 5 networks for 30+ min and "Search again" could not fix it (a power cycle did). The boot scan is now 4 passes, 1 s apart, merged (was 2): fewer missed beacons, about 6 s more before the hotspot starts. Unchanged: the first request for a name that is not in the list is refused with `network_not_found` and the same name asked again (the app's "send anyway") is tried for real (DEV-150), so a missed home network no longer blocks a customer. NOT bench-tested yet (both rigs were taken): Bob to run the failed-join series and count how often a boot lists fewer networks than the phone sees. Not done: a controlled rescan op or reboot-on-failure (DEV-272 options 3 and 4: need a bench series first). Breaking: no.

## code.py 0.45 - 2026-11-18

- DEV-260 - the setup hotspot is named after the brain: `noknok-setup-xxxx`, xxxx = the same last 4 hex digits of the chip id as the network name (`noknok-a324` -> `noknok-setup-a324`), so two brains in setup mode at once never share a name and the phone, the customer and bench scripts join the right one. The brain's own WiFi scan (the list the app shows) leaves out every `noknok-setup...` network, also other brains'. The "Connecting..." setup page names the real hotspot. Brains before 0.45 keep the plain `noknok-setup`; the app (1.10.0) accepts both. Bench scripts that look for the hotspot must use the new name. Tests: `tools/test_setup_join.py` (+2). Breaking: yes for scripts that join exactly `noknok-setup` (use the prefix).

## tools - 2026-11-17

- DEV-77 - bench-host scripts that existed only on the Pi4RFID bench host and the agents' box are now in git (`tools/bench/night/`, `power/`, `thermal/`, `diag/`, `tools/agent-hq/`, `tools/soak/gate_night.sh`), each with a header saying what it proves and how to run it; hard-coded sudo passwords and host paths removed. Bench tools only, nothing on the brain changes. Breaking: no.
- DEV-77 (part 2, old Pi4 bench host) - `tools/bench/diag/` gains scan_bus, find_module, pullup_probe, read_fw_log, dump_log, tail_log; `tools/restore/lib_reset.py` + `lib_push.sh` + `lib_import_check.py` (repair a broken /lib without a reformat); `tools/bench/host/wifi_add.sh`. Bootloader, Display and LEDs 16x helpers went to their own repos. Breaking: no.
- DEV-77 (Bob's gate tools) - `tools/bench/gate/` (release-gate chain + helpers), `tools/bench/night/leakwatch.py`, `tools/soak/soak_an.py` taken into git from the old bench host; password, IP and host paths removed. Breaking: no.
- DEV-77 (Sue's DEV-32 setups) - `tools/bench/dev32/`: the nine DEV-32 failure-state setups (offline product, self-heal, cache, buzzer alert, per-module gate), unchanged from the bench host; they predate ADR-003 (see its README). Breaking: no.
- DEV-242 (round 3) - `tools/bench/rig/check_after_cut.py`: per-cycle check for power-cut runs that proves the cut really reset the Pico (uptime limit) and that the right brain and all modules are back; `examples/powercut_soak_noknok_pi.toml` uses it with plug + USB cut (its old PASS grep could never pass). Proven on the cellar rig 17 Nov: plug + USB cut 3/3 PASS (uptime 66 s, power_on), plug-only cut correctly FAIL (uptime 190 s). Breaking: no.
- DEV-242 (round 2, bench-proven on the real Mango 17 Nov) - `mango.py`: router-side lock (`reserve`/`release`; `set`/`restore` refuse without it), `show` gives a known-state verdict (exit 0/4), `restore` proves it; `good` no longer restarts a radio that is already up (that dropped the brain for 10-20 s) and uses automatic TX power; `down` switches only the test radio, never the uplink. `run_night.py`: `expect_device` (refuses to run on the wrong brain), takes/releases the Mango lock, optional `usb_cut_hub` VBUS cut with the plug cut. Breaking: no.
- DEV-242 - unattended rig runs: `tools/bench/rig/` = run harness (`run_night.py`: reserve, supply check, loop or once, safe stop, one morning report in the QA-Testing run format), Shelly Plug M control (`shelly.py`, self-restoring power cuts, refuses non-test plugs) and GL.iNet Mango 2 WiFi profiles (`mango.py`, not yet proven on the router). Runbook: `tools/bench/rig/RUNBOOK.md`. Breaking: no.
## code.py 0.44 - 2026-11-16

- DEV-128 - a fix to the PicoHub power manager's stage-1 bootloader (CH32X035) now reaches fielded boards over the air, like the CH32V003 one. The module registry (Ecosystem `modules.json` 2.0.0) lists one stage-1 per chip family; the brain downloads each, keeps one cache slot per flash layout (`/data/fw_stage1_<layout>.bin`), and gives every module the stage-1 whose layout equals the layout it reports itself (never cross-family; no match = skipped silently). The PicoHub's cached app is restored after its stage-1 update. Old brains ignore the new registry shape (no stage-1, app updates unaffected). Host tests in `tools/test_rescue_paths.py`; bench result in the Jira hand-off. Breaking: no. The old cache file `fw_stage1.bin` is now unused.

## docs - 2026-11-08

- ADR-008 (DEV-90, DEV-177) - `docs/provisioning-http-api.md` gets the section "Planned: device status, alerts and codes" (new `hello`/`status` fields, the code list E1-E50, the power thresholds and the settings `origin` rules) as the single home for those names and values; the README gets the nvm byte map incl. the planned park-reason byte. Docs only, nothing built yet (DEV-210, DEV-211, DEV-212). Breaking: no.

## code.py 0.43 - 2026-11-07

- DEV-196 - "Recover my device" (non-wipe brain image) kept the WiFi only if the brain's Store held a copy of it, and that copy was written only at setup: a brain set up before 15 Sep 2026, or whose Store record was lost, came back in setup mode. Every boot with a good `wifi.json` now also writes a missing Store copy (no write when it is already there), so those brains heal themselves on their next normal boot. Bench: copy back after one boot; recovery 4/4 with the product running after ~45 s. Breaking: no.

## code.py 0.42 + noknok_fetch.py 1.0.0 (new) + module_flasher.py - 2026-11-06

- DEV-205 - module firmware updates no longer fail with MemoryError: the daily OTA pass streams each image into the cache in 1 KB chunks (size and CRC32 checked against the published index before the rename; a failed or partial download leaves no cache entry and keeps the old one), and I2C modules are flashed from the cache file page by page. The new helper `noknok_fetch.py` is imported only inside the OTA pass, so a normal boot loads nothing extra. `module_flasher.crc32()` accepts an image that carries its checked CRC32. Before, a 16 KB image needed one contiguous block (the largest free block on a booted brain was 11 KB), so PicoHub 0.3.1 never reached brains. Breaking: no. New file to deploy: `noknok_fetch.mpy` (build_mpy.ps1, brain image and restore scripts include it).

## noknok.py 1.26 - 2026-11-06

- DEV-204 - a module of another type at a saved address is no longer taken for the saved module: restore compares the firmware version a module reports with the one saved for it (new `fw` field in the saved state) and re-enumerates a mismatch through the bootloader round trip (`[MODULE]` line). So a PicoHub at an old Knob address can no longer be read as a held Knob at power-on (it had factory-reset a bench brain). A pass that restarted the PicoHub this way ends in one hard reset (fresh USB host, else the USB LEDs stay missing and the product parks). The 5 s knob-hold factory reset acts only on knobs / LED buttons verified in this boot (`Conductor.verify_modules`). code.py unchanged (0.41): its boot-hold call of `verified_pressables()` waits for DEV-207. Host test `tools/test_foreign_device.py` (dev204 cases), bench `tools/bench/bench_dev204_swap.py`. Breaking: no.

## code.py 0.41 - 2026-11-06

- DEV-200 - a parked brain starts the app channel first and serves only the app for 60 s before the product.py re-fetch (a stalled download had blocked `hello` for 71 s); the re-fetch is skipped if an app request created a Conductor meanwhile. Parked `hello` now answers about 6 s after boot (was 20-27 s). Breaking: no.

## noknok.py 1.25 - 2026-11-05

- DEV-188 - a re-flashed or wiped brain (no saved modules) adopts noknok modules that kept their address because they stayed powered: an unknown address that answers `0xB1` with protocol `0x01` is restarted through the bootloader round trip and enumerated again at `0x7F`. Foreign I2C boards are still never given an address or a driver; on a brain with no saved modules they get one `0xB1` probe, otherwise no write (DEV-119). Host test `tools/test_foreign_device.py` (orphan cases). Breaking: no.

## code.py 0.40 + bench tools - 2026-11-05

- DEV-189 - a parked brain (3 crash strikes) is verified reachable: it joins WiFi and answers `/rpc` (`hello` state `parked`), and the app's `reboot` gets it out of park. New: if the network side fails while parked, the brain parks offline (radio off, knob factory reset still works) instead of ending `code.py`. Bench test `tools/bench/bench_dev189_park.py`. Breaking: no.
- DEV-157 - `software/bench_dev65.py` judges only the modules it tests; the PicoHub and USB rows are printed as "not tested here" (4 false FAILs on a PicoHub rig before). Breaking: no.
- DEV-156 - `software/bench_state_collision.py` and `bench_state_merge.py` read and write the module state through `noknok.store()` (it lives in nvm since DEV-18, not in `noknok_state.json`); the collision test restores the real state in `finally` and checks the order-independent guarantee (one UID per address, the losing entry keeps its type). Breaking: no.
- DEV-173 - `tools/pico.py`: leaves a raw REPL first (Ctrl-B before Ctrl-C in `reset`, raw-REPL prompt accepted in `enter_raw`), and a run killed by `timeout` (SIGTERM/SIGINT) now sends Ctrl-C + Ctrl-B before exiting, so the board is not left silent in the raw REPL. Host test `tools/test_pico_raw.py`. Breaking: no.

## bench tools - 2026-11-04

- DEV-180 - bench/soak/usb_bench scripts and docs read the Pi sudo password from env `BENCH_SUDO_PW` (scripts abort if unset) instead of a hard-coded default; no credentials in the public repo. Not run on hardware. Breaking: no (set `BENCH_SUDO_PW`).

## docs only (no code change) - 2026-11-03

- DEV-184 - new `docs/device-protocol.md`: Device Protocol v1 overview written from the code (message format, carrier, settings model and lifetimes, what is not built, `/rpc` is unauthenticated today). `docs/provisioning-http-api.md` now says mDNS is on by default (it has been since code.py 0.36) and points to the new page; README BLE wording corrected. Breaking: no.

## settings.toml - 2026-11-02

- DEV-186 - about 1 % of the app's requests to the Smart Lamp Maxi failed (up to 6 % in one bench run), because the brain ran out of its small Python stack while reading the request (the app is answered from inside the lamp's own module calls). `settings.toml` now sets CircuitPython's own `CIRCUITPY_PYSTACK_SIZE = 8192` (default 2048). Bench, Maxi, 40 min per size: 2048 = 0.87 % / 5.93 % failed, 4096 = 0.74 %, 6144 = 0.38 %, 8192 = 0.09 % / 0.28 %. It costs ~4 KB of Python memory (6144 costs the same). Side effect: a request sent within milliseconds of the previous reply now often waits ~1 s to connect; spaced requests (the app's pattern) are not affected. Existing brains get it with the next copy of settings.toml. Breaking: no.

## noknok_rpc.py 0.6.2 - 2026-10-31

- DEV-168 (Bob's send-back, 31 Oct) - after a 30-minute WiFi outage the brain rejoined but stayed unreachable for 13 more minutes (app: "no devices found", ping from the bench mostly lost), while the lamp worked. Two likely reasons, both fixed: the brain only ever answers and never sends by itself, so the network can keep a stale path to it; and a join may turn the radio's power save back on, which until now was switched off only when the app channel was first built. Now, after every rejoin, power save is switched off again and the brain pings the router once, and while online it pings the router at every link check (every 30 s, at most 0.2 s). `status.link` gets `gw_ok` / `gw_miss` (router pings answered / not answered; no signal strength: CircuitPython 10.3.1 does not report it on the Pico 2 W); the rejoin log line names the router's answer time. Host test `tools/test_wifi_rejoin.py` extended. Breaking: no.
- DEV-168 - after a long WiFi outage the brain waited up to 5 minutes between reconnect attempts, so it could stay offline up to 5 minutes after the WiFi was back. Now it tries every 30 s, then every 60 s at most. Each attempt pauses the product for half a second (once a minute while the WiFi is away). Bench 29 Oct (network renamed for 3.5 min on a weak link): reconnected 23 s after the bench Pi. Breaking: no.

## noknok_rpc.py 0.6.1 + code.py 0.39 - 2026-10-30

- DEV-169 (Bob's retest on Pi4RFID) - with noknok_rpc 0.6, about a minute after boot every app reply stopped after its header and the brain no longer answered ping. Cause: the bench asked for `status`, whose reply carried the whole event history (~3.7 KB). With code.py loaded, CircuitPython could not get a reply that big out: it stalled ~6 s with the network stopped, and afterwards the network stayed broken. Measured: 3165 bytes go out in 0.15 s, 3663 bytes never did. Fix: `status` returns at most 10 events per reply (newest 10 by default, paging with `since`; new field `events_since`), so it stays around 2.3 KB. noknok_rpc also frees Python memory before every reply, and the brain then recovered between calls even with the big reply. Also fixed: a request whose body could not be read produced a NameError in the log instead of the real cause. Bench after the fix: 221 of 226 calls ok over 5 min with `status` every 5th call (before: 78 of 112, network down). App replies (hello ~0.8 KB, settings.get under 0.5 KB) were never affected. Breaking: `status` no longer returns all events in one reply (the app does not use `status` yet).
- DEV-181 - the brain's free memory fell by ~30 KB over a day of app use (two brains, 10 h). Found with RAM dumps through the debug probe: it was code.py's RAM log ring (last 80 lines) slowly filling with long `[rpc] poll error` lines (~280 B each, the raw request included). With the Smart Lamp Maxi about 1 % of app requests fail (they run out of Python stack deep inside the product), and each failure logged one such line. The ring now keeps at most 120 characters of a line (the console still gets the whole line), and the poll-error line no longer includes the raw request. Worst case for the ring drops from ~22 KB to ~10 KB, whatever is logged. Breaking: no.
- DEV-181 - `status` also reports `mem_alloc` (bytes in use) next to `mem_free`, so a real leak (in use keeps rising) can be told apart from the heap changing size. Breaking: no.

## code.py 0.38 + noknok.py 1.24 + noknok_usb.py 1.3 - 2026-10-31

- DEV-178 - the brain froze completely (lamp, buttons, app) when its USB console stopped being read: a computer with a terminal left open but not reading, or the CircuitPython 10 USB fault from DEV-172. CircuitPython's own print() waits for the computer without a time limit. All noknok output (the log, events, crash tracebacks, the library's messages) now goes out with a write that never waits; if nobody reads, the lines are dropped (the last 80 stay in the brain's RAM log), and the product keeps running. The CircuitPython status bar line is switched off for the same reason. Not covered: a maker's own print() in a product script, and the REPL. New host test `tools/test_console_print.py`. Breaking: no.
- DEV-179 - bench switch for the radio-off A/B: the app's `reboot` op takes `radio_off` (default true; `false` = plain reset with the radio still up, never sent by the app) and replies with the value used; `nk.hard_reset(radio_off=True)`. `tools/bench/bench_dev172_reset_loop.py` gets `DEV172_RADIO=off|on|alt` (alternates per cycle) and reads the sudo password from `BENCH_SUDO_PW` instead of the file. Breaking: no.
- DEV-172 - after a restart the brain sometimes did not start at all (no light, no app, only unplugging helped): on the bench 3 of 26 restarts made while the WiFi was busy, 0 of 25 made with the WiFi already off. Every restart the brain makes on purpose (app "restart", product switch, end of setup, the restart before the product) now switches the WiFi radio off first. Under test on the bench; the root cause inside CircuitPython is still being traced with a debug probe. Breaking: no.

## noknok_rpc.py 0.6 - 2026-10-29

- DEV-169 - with the app open the LED Button lagged and queued presses: the brain answers the app from inside the same loop that reads the button, and a slow app request (a body arriving late, a client sending slowly) held that loop for as long as it took; sending a reply could also retry without end while the network was busy (measured 29 Oct: up to 22 seconds). Now the brain only picks up what has already arrived from a client (a new connection may wait 50 ms for its data), answers once a request is complete, drops a slow or broken connection after 2 seconds, and gives a reply at most 0.5 seconds to go out. Measured on the bench with normal app traffic: the loop is held at most about 0.2 seconds. Known limit: a client that sends its request one byte at a time can still make CircuitPython's network stack pause the brain for up to about 10 seconds (inside CircuitPython, follow-up ticket). New in `status.link`: `poll_max_ms`, `slow_polls`, `cut_replies`. Also: a request that came out "unparseable" was the brain running out of Python stack (the app channel is served from deep inside module reads); the log now names the cause. Host test `tools/test_http_freeze.py`, bench tests `tools/bench/bench_dev169_latency.py`, `bench_dev169_quick.py`, `dev169_catch_stall.py`. Breaking: no.

## noknok_rpc.py 0.5 - 2026-10-29

- DEV-170 - one network connection to the brain that sent only part of a request and then closed (or sent nothing at all) froze the whole product for good: buttons, LEDs and the WiFi reconnect stopped, only a replug helped. The web server library the brain uses waited for the rest of the request forever. The brain now uses its own version of the two waiting steps: it stops as soon as the other side has closed, and gives one request at most 1 second for its headers and body, then drops it. Covers the home network and the setup hotspot (same server). Host test `tools/test_http_freeze.py`. Breaking: no.

## code.py 0.37 + safemode.py (new) - 2026-10-26

- DEV-154 - if CircuitPython itself crashed (seen once after a power dip), the brain came back in "safe mode": the lamp program did not run until someone replugged it. The new `safemode.py` restarts the brain by itself, at most twice in a row, then stays in safe mode so it can still be recovered over USB (no endless restarting). The count goes back to zero when the brain is replugged or after 10 minutes of normal running, and each restart shows up as a `[SAFE]` event in the app's device history. `restore_brain.sh`, `verify_brain.py` and the brain image (DEV-38) include the new file. Also: a watchdog restart is no longer logged twice. Host test `tools/test_safemode.py`, bench script `tools/bench/bench_dev154_safemode.sh`. Breaking: no.

## noknok_rpc.py 0.4 - 2026-10-26

- DEV-110 - a request from the phone could arrive without its body ("short body: 0 of 39 bytes" -> "bad json"; seen twice on 10 Oct, not since). When the body was still on its way, the brain stopped waiting at the first "not there yet" from the network instead of using its full 1 s grace. It now keeps waiting for the whole second and only stops early when the connection is closed; the log line says how long it waited and why it stopped. Host test `tools/test_rpc_body.py`. Breaking: no.

## noknok.py 1.23 - 2026-10-26

- DEV-109 - the app (or anything else on the home network) could store settings the product never declared, e.g. `"turbo": true`: they were saved and passed to the product. `settings.set` now only accepts the settings the product declares; anything else comes back as `rejected: {"turbo": "unknown setting"}` and is not stored. Host test `tools/test_settings_unknown.py`. Breaking: no (the app only sends declared settings).

## tools/soak - 2026-10-26

- DEV-165 / DEV-166 - the soak probe now captures what the bus looks like when a baselined module is missing or reports a version other than its baseline: raw scan, the 0x7F hand-out and 0x7E bootloader addresses, the raw bytes at the module's own address, then a second enumeration 20 s later (and the PicoHub reset cause once it answers); a module vanishing during an idle_hold is counted. The orchestrator passes the baseline to the probe, the report prints the captures. Host dry run: `tools/test_soak_probe.py`. Bench tooling only. Breaking: no.

## tools/soak - 2026-10-25

- DEV-67 - soak rig brought up to date with the current brain (bench tooling only, no brain or module firmware change): the probe also reads the MOD-0011 PicoHub (GET_STATUS, read-only) and enumerates LEDs 16x, records the Pico's uptime, and the run fails an iteration whose power cut did not restart the Pico's clock; `--hub` picks the hub to switch (2 = Pi 4B USB 3 hub); the report follows the real bus names A/B. Breaking: no.

## noknok.py 1.22 - 2026-10-25

- DEV-155 - a module with the old (legacy) bootloader, such as a Knob with app 2.1.0, was taken for a module whose newer bootloader just could not state its flash layout: when asked for its version, the legacy bootloader does not stay silent as assumed, it answers its status bytes padded with zeros (0,0,0,0,0). The brain then refused that module's app updates with the wrong reason and raised a daily "stage-1 refused" alert. Now only a real stage-1 reply (protocol byte 0x01, major 1 or higher) counts; anything else means legacy (needs a one-time SWD reflash), also for a value an older brain already remembered. `module_flasher.py` changes in the same commit (`get_version()` returns None for such a reply). New host test `tools/test_legacy_bl.py` (21 checks) and bench probe `tools/bench/dev155_legacy_bl.py`. Breaking: no.

## Docs + tools: watchdog decision - 2026-10-26 (no component version bumped)

- DEV-93 - shipped brains keep the hardware watchdog switched off (ADR-006, proposed): in about 40 hours of unattended bench running and 58 power cuts the brain never froze in a way a watchdog would fix. New bench script `tools/bench/bench_dev93_wdt_rejoin.sh`: after a watchdog reset the brain came back on the home WiFi by itself 3 of 3 times (29-52 s); the README no longer says it would not. Breaking: no.

## code.py 0.36 + noknok_rpc.py comment - 2026-10-26

- DEV-70 - the brain now announces itself on the home network as `noknok-XXXX.local` (mDNS) by default. It had been switched off since one unexplained freeze on 17 Sep; three full nights on the bench with it on (12 h, 8 h and 12 h, 22-26 Oct) showed no freeze and no restart. `NOKNOK_MDNS = 0` in settings.toml switches it off; the repo settings.toml now says `NOKNOK_MDNS = 1`. The app still finds brains by scanning the network (using the name is a separate app change). Host test `tools/test_mdns_default.py`. Breaking: no.

## Tools: brain image - 2026-10-25 (no component version bumped)

- DEV-38 - new `tools/image/build_brain_uf2.py`: builds the one-file brain image `noknok-brain-<version>-cp<CircuitPython>.uf2` (CircuitPython 10.3.1 + the complete noknok filesystem: boot.py, code.py, settings.toml, the four libraries as .mpy, lib/). Hold BOOTSEL, drag the one file, the brain is back. Pinned and checksum-verified CircuitPython, reproducible (the same commit gives the same bytes), a manifest with every checksum; the noknok Store in the Pico's nvm is kept unless `--wipe-store`. Host test `tools/test_brain_uf2.py`; build notes and the hardware test plan in `tools/image/README.md`. Not yet tried on a Pico. Breaking: no.

## Tools: bench - 2026-10-25 (no component version bumped)

- DEV-105 - `software/bench_dev65.py` reported a false FAIL ("installed versions unchanged") on a brain with a USB module: the check after the run compared all modules, and the USB module only appears in the second report. It now compares only the modules from the first report and names any that went missing or changed version. Bench only, nothing ships to a brain. Breaking: no.

## Tools: tests - 2026-10-23 (no component version bumped)

- DEV-151 - new host test `tools/test_maxi_toggle.py`: runs the real Smart Lamp Maxi script (poc repo) against a fake LED Button + LEDs 16x and a fake clock, and checks what quick on/off toggles send to the LEDs. Breaking: no.

## code.py 0.35 - 2026-10-23

- DEV-150 - first-time setup could refuse the home WiFi as "not visible" on every try, until the brain was replugged: the brain looks for networks once before it opens its setup hotspot, and that one look sometimes missed a network that was there. Now it looks twice and combines the results, and if you ask for a network it did not see, the second request for the same name is tried for real (a mistyped name then fails with the usual "can't see" message). Nothing changes in how the app talks to the brain. `tools/test_setup_join.py` +9 checks. Breaking: no.

## Tools: bench - 2026-10-23 (no component version bumped)

- DEV-107 - new `tools/bench/dev107_store_cuts.sh`: hands-free power cuts during a Store write (or `HAND=1` for a person pulling the cable), every next boot probed, and on a dead console the state recorded automatically (app channel, host USB log, console after a Ctrl-C, data-only port reset). Bench only, nothing ships to a brain. Breaking: no.

## noknok.py 1.21 - 2026-10-23

- DEV-119 - a Qwiic / Stemma QT board plugged into a noknok bus could be given trouble: the brain handed noknok modules addresses without checking whether something already answered there (an OLED at 0x3C, a light sensor at 0x10, ...), so two chips shared one address. And if a remembered module was gone and a foreign board now sat on its old address, the brain treated that board as the module. Now each bus is scanned once at start-up and any address where something answers is skipped (`[enum] device at 0x.. (bus A) is not a known noknok module - address skipped`), and a remembered module is only restored if it answers the noknok version command (0xB1) like a noknok module (3 tries, so a busy module is not lost). That restore check is an interim one: a full identity check (0xB4 GET_ID, ADR-005) follows with DEV-21. New host test `tools/test_foreign_device.py` (20 checks). Breaking: no.

## noknok.py 1.20 + code.py 0.34 - 2026-10-23

- DEV-106 - after a successful stage-1 (bootloader) update through `Conductor.stage1_update()` the brain kept remembering the OLD bootloader version, so a module whose old stage-1 could not state its layout stayed blocked from every later app update. `stage1_update()` now remembers the version it read back after the install (module, Conductor and saved state), for every caller; `code.py` no longer does it on its own. New host test `tools/test_stage1_bl.py`. Breaking: no (code.py 0.34 needs noknok.py 1.20; they ship together).
- DEV-147 - reading a module's bootloader version sometimes failed on a healthy module ("bootloader did not appear at 0x7E"), right after an update or on a due boot, so its stage-1 state was not refreshed that day. The brain now asks a second time after 200 ms; a second miss is still logged as before and the module always goes back to its app. Breaking: no.

## Tests documentation - 2026-10-23

- DEV-76 - new `TESTS.md`: how to run the host tests and the three DEV-18 power-loss bench scripts (`bench_fs_policy.py`, `bench_store.py`, `bench_yank.py` + cleanup), expected output, pass criteria, when each is required, and the gotchas from 15 Sep. The two Pi4-side helper scripts named in the ticket are already in `tools/restore/` since DEV-84. No shipped component changed. Breaking: no.

## noknok_rpc.py 0.3 - 2026-10-23

- DEV-79 - bench result: on the Pico 2 W a join that is only started (0.5 s) finishes by itself about 3 s later (5 of 5 tries). So the brain no longer makes a full 5 s join attempt every third try while it is offline: the product never pauses for more than half a second. Breaking: no.

## code.py 0.33 - 2026-10-23

- DEV-113 - the new join log line was empty on the Pico 2 W ("link details unavailable"): CircuitPython does not offer the access point details (`wifi.radio.ap_info`) on this board. The gateway and DNS server are now always logged; the access point only where available. Breaking: no.

## code.py 0.32 - 2026-10-22

- DEV-113 - after a restore a brain joined the home WiFi but got the address 192.168.4.16 with no DNS: no clock, no updates, not reachable from the app. That address is the first one handed out by the setup-hotspot DHCP server built into CircuitPython, which answers on every network interface, so any device whose hotspot DHCP server is still running can hand out such addresses on the home network. Every WiFi join now logs the gateway, DNS server and access point (BSSID, channel, signal); a 192.168.4.x address from gateway 192.168.4.1 is treated as a stray hotspot lease and the brain joins again (up to 3 times, then keeps it and records a `[WIFI]` event); and the brain stops its own hotspot together with that DHCP server. New bench tools `tools/bench/dhcp_offers.py` (who answers DHCP on this network) and `bench_dev113_rogue_dhcp.py`; `tools/test_setup_join.py` +6 checks. Breaking: no.

## code.py 0.31 + noknok_rpc.py 0.2 - 2026-10-22

- DEV-79 - a brain that started while the router was down stayed offline in practice until it was unplugged: the background rejoin froze the product for up to 5 s on every attempt, and the work that normally follows a join (clock, mDNS) never ran. Now most attempts only start the join (0.5 s) and the radio finishes it in the background; every third attempt is a full one as a safety net. Attempts are spaced 30 s up to 5 min, so the brain is online within 15 min of the network coming back. Once online, the app channel comes up, the clock is synced (2 s limit) and mDNS starts when enabled. Module updates still wait for the next boot that is due. An offline start no longer counts as a "link drop" in `status.link`. New host test `tools/test_wifi_rejoin.py`, bench script `tools/bench/bench_dev79_kick.py`. Breaking: no.

## noknok.py 1.19 - 2026-10-22

- DEV-108 - a landscape product (Smart Lamp Maxi) could crash at boot with "region 'bell' is off the panel" when the display missed one reply on a disturbed bus: the driver then assumed an 80x160 portrait panel. It now asks the display up to 3 times, and if there is still no answer it assumes the display's own start-up geometry, 160x80 landscape (or the orientation the product last set), logs `[display] ... no answer to GET_INFO` once, and waits 2 s before asking again. New host test `tools/test_display_fallback.py` (9 checks). Breaking: no (a product that relied on the old 80x160 fallback with a silent display now gets 160x80, which matches the real module).

## Tools: restore ends running - 2026-10-22 (no component version bumped)

- DEV-114 - after `RESTORE OK` the brain sat idle at the REPL (lamp dark, no setup hotspot) until someone replugged it, because the verify steps run through `pico.py`, which stops `code.py`. `restore_brain.sh` now ends with a hard reset (also after a failed verify) and says so, so the brain starts its product or the noknok-setup WiFi by itself. Breaking: no.

## code.py 0.30 - 2026-10-22

- DEV-141 - setup with the right WiFi password could end with "Something went wrong talking to the device" in the app although the device joined and saved: the reply to `provision` was still on its way when the setup hotspot closed 1 s later, and the restart after the join lost it. The hotspot now stays up until the app confirms the reply (`hello` with `ack`) or 5 s pass. `provision` accepts an optional app-chosen `join_id`, and `hello.setup.received` names the last accepted one, so an app can still follow a join whose reply was lost. `tools/test_setup_join.py` +16 checks. Breaking: no (additive; older apps get the 5 s wait).

## code.py 0.29 - 2026-10-20

- DEV-139 - after a successful setup the product could fail to download on every boot ("memory allocation failed, allocating 36027 bytes"): the device was set up but never started its product. The download now goes straight to a temporary file in small pieces instead of being held in memory twice, is checked for completeness against its announced size, then replaces `product.py`. The compile check before replacing stays; when memory is too tight for it, it is skipped and logged, and the product start judges the file (three-strikes crash recovery). New host test `tools/test_download_stream.py`. Breaking: no.

## code.py 0.28 - 2026-10-20

- DEV-136 - after a wrong WiFi password the setup hotspot could fail to come back: the network scan the brain did right before restarting it hung after the router rejected the password (2 of 2). The brain now scans for networks once per boot, before the hotspot first starts, and reuses that list whenever the hotspot restarts after a failed join. Host test `tools/test_setup_join.py` extended. Breaking: no (a network that appears after the brain started setup is not in the list; type its name).

## noknok.py 1.18 + noknok_usb.py 1.2 + code.py 0.27 - 2026-10-20

- DEV-133 / DEV-134 - **USB module updates and rescue now go around a hard reset of the brain.** The Pico's USB host does not see a USB module re-connect within one session (DEV-45; a fresh host always does). So the LEDs 16x update 2.2.0 -> 2.2.1 failed and left the module in its bootloader (the product then crashed 3 times and parked), and after the PicoHub's power manager (X035) was updated or rescued, which switches the USB host port off while it is in its bootloader, the USB module was missing until a hard reset. Now: a USB update only asks the module into its bootloader (`[FW] ... PENDING`) and the brain hard-resets; on the next boot the new `Conductor.usb_fw_pass()` flashes every USB module it finds in its bootloader (PID 4E42) from the on-device cache, the brain hard-resets once more, and the boot after that checks the version (`[USBFW] ... flashed` / `verified`). The same pass is the first **USB rescue**: a module left in its bootloader for any reason is flashed again (its type is remembered by USB serial in the Store, key `usb`). Limits: 2 flashes and 2 bootloader requests per module, then `gave_up` and the buzzer/LED alert. After an X035 update or rescue on a brain with USB host pins, the brain hard-resets before the product instead of the DEV-132 soft reload. Each hard reset costs one boot (~25 s), only on a day an update or rescue happens. `noknok_usb`: `discover()` notes modules seen in their bootloader (`last_bootloaders`), new `UsbModuleFlasher.request_bootloader()`. `Conductor.USB_UPDATE_VIA_RESET = False` gives the old in-session flash (bench scripts). New host test `tools/test_usb_fw_pass.py`; `tools/usb_sim.py` extended; bench scripts `tools/bench/bench_dev133_*.py`, `bench_dev134_park_x035.py`. Bench-proven 20 Oct 2026 on MOD-0011 (Smart Lamp Maxi): rescue 2.2.0, OTA update 2.2.0 -> 2.2.1 (PENDING, flashed, verified, product up in 1:45 min), X035 rescue without lost USB module. Breaking: no.

## code.py 0.26 - 2026-10-20

- DEV-132 - a large product (Smart Lamp Maxi) could crash with `MemoryError` a few seconds after it started, on the boot where the daily module update check ran (5 of 6 such boots, crash strike 1 of 3). The check's internet work leaves the memory fragmented. The brain now restarts its software once after that check, before the product, so the product always starts on clean memory; the restarted run skips the check (a marker byte in `nvm[5]`), so it cannot loop when the update server is unreachable. Costs a few seconds once a day. New host test `tools/test_post_ota_reload.py`. Breaking: no.

## code.py 0.25 - 2026-10-20

- DEV-130 - setup could freeze for good: a WiFi scan while the setup hotspot runs can block forever inside CircuitPython 10.3.1 on the Pico 2 W (seen 1 in 4 setups), and the web server stopped answering until a power cycle. The brain now never scans with the hotspot up: it scans once right before the hotspot starts (at boot and before every restart after a failed join) and keeps that list. `wifi.scan` returns it with `live: false` and `age_s` while the hotspot runs (a fresh scan only on home WiFi, `live: true`); the `provision` check for an unknown network uses the same list. A scan also stops collecting after 10 s. Bench script `tools/bench/bench_dev130_scan_then_ap.py`; host test `tools/test_setup_join.py` extended. Breaking: no (the app's "search again" shows the same list until the hotspot restarts).

## noknok.py 1.17 + code.py 0.24 - 2026-10-19

- DEV-124 - firmware update for the PicoHub's power manager (module type `0x07`, CH32X035, bootloader flash layout 3). `noknok.py`: `picohub` joins the firmware groups (`firmware_report()`, `update_all()`) and the parked-module rescue map; `module_flasher`: plain message for the X035 bootloader's new error 9 (image not built for this chip) and a 10 s erase timeout (the X035 erases 57 KB). `code.py`: the board the brain sits on is always part of the daily OTA pass (`CARRIER_FIRMWARE`), whatever the product lists; the stage-1 pass skips the X035 (`STAGE1_OWN_LINE`), whose stage-1 has its own version line, instead of raising a daily alert. Host tests: `tools/test_picohub.py` (PicoHub now in the firmware report), `tools/test_rescue_paths.py` (carrier always resolved, stage-1 pass skips it). Bench: module repo `firmware/test/bl_x035_bench.py`. Breaking: no.

## noknok.py 1.16 + code.py 0.23 - 2026-10-19

- DEV-123 - new driver `NoknokPicoHub` for the noknok PicoHub's power manager (module type `0x07`), available as `c.picohub` (`None` without one): `status()`, `source_caps()`, `set_rail()`, `cycle_rail()`, `reset_pico()`, `set_min_input_voltage()`, `clear_faults()`. Replies are CRC-checked with one retry, then `noknok.PicoHubError`; steering calls return the board's result code. The `status` op of `/rpc` carries the power status as `power`, and no longer lists modules without a driver. Modules without a driver now keep their address reserved in the saved state, so after a brain reboot a new module can no longer be given an address that is still in use. The PicoHub gets no firmware update from the brain yet. New host test `tools/test_picohub.py`; `tools/test_registry_complete.py` knows types listed in the registry that are deliberately not updated yet. Breaking: no.

## code.py 0.22 - 2026-10-18

- DEV-100 - setup now tells the app when the WiFi join fails. New op `wifi.scan` lists the networks the device can see. `provision` (and the `/connect` form) refuse a network that is not visible (`reason: network_not_found`, hotspot kept; `force` for a hidden network) and answer with a `join_id`. A failed join is remembered in RAM and shown in `hello` as `setup.last_join` (`auth` / `not_found` / `timeout` / `other` / `not_saved`) once the hotspot is back; a wrong password stops retrying at once; the device plays its alert and blinks its own LED. The browser page says "Connecting...", not "Connected!". Nothing new is written to the filesystem. New host test `tools/test_setup_join.py`. Breaking: no (app 1.5.3 and older keep working, without the feedback).

## noknok.py 1.15 + code.py 0.21 - 2026-10-18

- DEV-74 - **two I2C buses and no hard-coded pins.** The brain takes I2C bus A (`NOKNOK_I2C_SDA` / `_SCL`), the new optional bus B (`NOKNOK_I2C_B_SDA` / `_B_SCL`) and the USB host pins (`NOKNOK_USB_DP` / `_DM`) only from `settings.toml`; there is no default in the code any more (it used to fall back to GP8/GP9 and GP16/GP17). A missing or misspelled pin group is off and reported: console, a `[CFG]` event (only when the problem changes), the Pico's own LED blinking at boot, and a new `config` block in the `hello` op. A complete set is kept in the Store; if `settings.toml` loses all its pins the brain uses that last-known-good copy and says so. Both buses are enumerated in one ~3 s sweep into one registry with one address space (a module moved between buses keeps its address); modules know their bus (`i2c_bus`), the saved state and `firmware_report()` record it, the parked-module rescue probes both buses, `Conductor.deinit()` releases both, and `status` lists each module's bus. The repo `settings.toml` now carries the noknok PicoHub pins (bus A GP10/GP11, bus B GP20/GP21, USB GP0/GP1). Bench scripts read the pins from `settings.toml` too (`noknok.i2c_bus_pins()`). New host test `tools/test_two_bus.py`. **Breaking:** a brain whose `settings.toml` has no pin keys and that never booted with them (no last-known-good copy) reaches no module until the file is installed; a brain that relied on the GP8/GP9 default needs `NOKNOK_I2C_SDA = "GP8"` / `NOKNOK_I2C_SCL = "GP9"` in its file.

## Tools: registry check - 2026-10-18 (no component version bumped)

- DEV-98 - `tools/test_registry_complete.py` (host, tier S): fails when a module type the brain knows (I2C and USB type tables in `noknok.py` / `noknok_usb.py`) has no entry in the Ecosystem module registry `modules.json`, or the other way round; `--online` also fetches every index and image anonymously and checks size + crc32. Nothing ships to a brain. Breaking: no.

## code.py 0.20 - 2026-10-18

- DEV-97 - no boot that starts a product skips the parked-module rescue any more. A connected boot whose daily update check was due used to skip it completely when the product has no `module_firmware`, the HTTPS session failed or nothing resolved (GitHub unreachable); those boots now rescue from the on-device firmware cache like offline boots do. A module that stays parked is reported loudly: a `MODULE STILL PARKED` log line, the `[RESCUE]` event in the history the app reads, and the buzzer/LED alert; every later boot retries. New host test `tools/test_rescue_paths.py`. Breaking: no.

## code.py 0.19 - 2026-10-18

- DEV-99 - removed the setup-time `POST /firmware/check` route and the `firmware.check` op. On the setup hotspot the brain has no internet and manifests carry only minimum versions, so it could only ever answer "no update"; the app banner it fed never appeared. Module updates happen silently in the post-WiFi OTA pass (unchanged). Breaking: no (an older app calling the route gets 404 and shows nothing, as before).

## noknok.py 1.14 - 2026-10-18

- DEV-101 - the runtime Store looks for an I2C FRAM at 0x50 only when `settings.toml` says `NOKNOK_FRAM = 1`. Before, it probed unless the setting was `0`, so an unrelated EEPROM/FRAM a maker wired to 0x50 could silently become the Store; without the setting the Store now never touches the I2C bus. New host test `tools/test_store_fram_optin.py`. Breaking: only for a brain that relied on an FRAM without setting `NOKNOK_FRAM = 1` (no noknok board fits one); add the setting to keep using it.

## Tools: bench - 2026-10-10 (no component version bumped)

- `tools/bench/`: test helpers from the Sprint 1 QA run - boot capture from replug, listen-only console reader, hands-free power-pull loop for `bench_yank.py` (incl. runtime-only mode), `/rpc` failure-mode script, offline `wifi.json` helper, read-only bench inventory, Display rotation check, deliberately crashing product. Bench only, nothing ships to a brain. Breaking: no.

## Tools: restore fix - 2026-10-17 (no component version bumped)

- DEV-84 / DEV-111 - `restore_brain.sh` no longer leaves a non-working brain (found by Bob on a real restore: `RESTORE OK` but no I2C modules and `MemoryError`). With `--data` it restores the backup's `settings.toml` (the maker's pins) instead of the repo default (`--settings FILE` overrides); the libraries are installed as `.mpy` (`--mpy DIR`, `mpy-cross` on the host, or the backup's own), never as `.py` sources, and the script stops BEFORE the erase when no `.mpy` exists (`--allow-source` to override); the crash-strike counter in nvm is cleared (`clear_strikes.py`); `verify_brain.py` now also compiles the installed product, enumerates the I2C modules on the configured pins against the modules the brain remembers, and checks the strike counter. New `--dry-run`. Breaking: no (a restore without a source of `.mpy` now refuses instead of installing sources).

## Docs: stale public statements - 2026-10-10 (no component version bumped)

- DEV-87 - README, `tools/soak/README.md`, `soak_run.py` header, `code.py` and `noknok.py` comments/docstrings no longer say what is not true: per-port `uhubctl` does not cut VBUS (ganged does, verify per host); `noknok_events.txt` / `noknok_state.json` are gone (the Store holds the event history and module state); no FRAM on any noknok board; Display firmware 0.7.0 is current and `bench_dev41.py` has 8 steps; the display examples now fit the 80 px panel (size 16, 5 characters; size 32 = 2). Removed the dead `software/flip_v_once.py` (rev 1.0 rework-board probe). Comments and docs only; no code behaviour changed. Breaking: no.

## Tools: restore - 2026-10-10 (no component version bumped)

- DEV-84 - `tools/restore/`: `restore_brain.sh` (backup, reformat, restore from this checkout, hard reset, verify; `--data` puts a backup's setup data back), `backup_brain.sh`, and the Pico-side `erase_fs.py`, `hard_reset.py`, `verify_brain.py`. Replaces the one-off scripts that lived only on the bench Pi4 (and had gone stale: no `noknok_rpc.py`); no password in any file (`PICO_SUDO_PASS` env var or a terminal prompt), no WiFi credentials in git. Bench-proven on a deliberately wiped Pico (70 s, `RESTORE OK`). Also `.gitattributes`: `*.sh` always LF. Breaking: no.

## noknok.py 1.13 - 2026-10-10

- DEV-65 - follow-up found by the first run on 8 real modules. `bootloader_version()` always sends BOOT after entering the bootloader, even when the read fails (a failed read used to leave the module parked at 0x7E, invisible to `enumerate()`); a "layout read, stage-1 too old to say" answer is remembered per UID instead of being re-read (a bootloader round trip plus re-enumeration) on every `firmware_report()` / `update_all()`. New `software/bench_unpark.py` releases modules parked in their bootloader. `tools/bench_update_modules.py` also walks the standard GP8/GP9 bus. Breaking: no.

## noknok.py 1.12 - 2026-10-08

- DEV-65 - flash-layout gate inside the library. `Conductor.update_all()` now refuses (fail closed, nothing written) any I2C module whose bootloader layout is not exactly the manifest entry's `layout`; `firmware_report()` gains `layout_image`, `layout_installed`, `blocked` and optional `read_layout` / `strict_layout`. Before, only the provisioning path in `code.py` was gated; `tools/bench_update_modules.py` and any caller of `update_all()` could hang a layout-1 module with a layout-2 image. `tools/bench_update_modules.py` manifest now carries layouts and current versions; `update_demo.py` documents that it needs them. code.py unchanged (0.18). Breaking: `update_all()` callers whose manifest has no `layout` now get their I2C modules refused (pass `layout` or `check_layout=False`).

## Baseline - 2026-10-02

- Changelog starts here. Current: noknok.py 1.11 (__version__), code.py 0.18 (CODE_VERSION). Track the two versions separately in each entry. Earlier history: git log and the README.

## noknok.py 1.11 - 2026-10-02 (backfilled for DEV-46)

- DEV-46 - read-only `info` settings: `c.settings.info(id, fn)` shows a live value (e.g. the LEDs 16x temperature) on the app's settings page. `settings.get` returns `info{id: value}`, computed on every call and never stored (no `seq` bump, no dirty flag, no flash write); `settings.set` rejects an info id as `read-only`; a provider that raises gives `null` (logged once). `docs/provisioning-http-api.md` updated. Tests: `software/bench_info_settings.py` (real 16x, PASS), `software/bench_lamp16.py` (unmodified product on the Pico, PASS). Breaking: no.

## noknok.py 1.10 / noknok_usb.py 1.1 - 2026-09-29 (backfilled for DEV-46)

- DEV-46 - USB modules are identified by the `0xF0` type byte, not the PID (all noknok USB apps share PID `0x4E4E`): `0x04` = LEDs (8x, `NoknokLEDs`), `0x06` = LEDs 16x (`NoknokLEDs16`); an unknown type is logged once and skipped, no answer is retried next pass. New `NoknokLEDs16`: 16 LEDs, RGBW (every colour call takes `w=`, plus `white(level)`), `status()` from GET_STATUS 0x30 (`temp_c`, `vbus_mv`, `cc1_mv`/`cc2_mv`, `budget_ma`, `led_ma`, thermal/VBUS flags, `limited`), `temperature()`. Conductor: `c.leds16`, manifest type `usb_leds_16x`, included in `firmware_report()` and role assignment. `c.leds` (8x) unchanged. Tests: `tools/usb_sim.py` 39/39, `tools/usb_hw_leds16.py` (real 16x on a fast host, PASS), `software/bench_dev46.py` (8x + 16x + Display behind the Pico, PASS). Breaking: no.
