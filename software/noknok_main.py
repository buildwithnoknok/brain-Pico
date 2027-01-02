# noknok_main.py — noknok Pico W provisioning + launcher (the body of code.py)
# Version: 0.78 (code.py is a stub; this file ships precompiled as noknok_main.mpy — DEV-283)
#
# v0.144 (Sue): DEV-512 - a product folder damaged by a power cut no longer blocks every later product switch (noknok_install 1.8.0).
# v0.143 (Sam): DEV-507 - Pico 2 W: the setup code has a third copy in a flash sector of its own (noknok_secret 1.1.0). It survives
#   the -wipe file and a lost Store; every cold start completes the copies before a hotspot can open.
# v0.142 (Sue): DEV-59 - an update that starts on software without the signature check (before 0.140) gets through: the saved release
#   record has no signature, so the new software downloads it once more (noknok_update 1.3.1).
# v0.141 (Sue): DEV-505 - a module that cannot be updated no longer keeps the brain on its old software (noknok_update 1.3.0). The release
#   number is not stored then; `updates.get` names the module (`behind`), `report` has each module's bootloader (`bl`), and the
#   module check is due at once when that module was flashed or replaced.
# v0.140 (Sue): DEV-59 - an image with the noknok program inside takes only products and releases signed by noknok; off with
#   NOKNOK_ALLOW_UNSIGNED = 1. A brain on no release takes module firmware from the signed release its image was built for,
#   never from index.json on main, and stores that number once every part matches.
# v0.139 (Sam): DEV-466 - a product that froze restarts by itself after 8 s (noknok_guard, the chip's own watchdog). Counts as
#   a strike; event E30, park reason "hang". Off during long steps of the brain (noknok.long_step()) and for scripts that wait.
# v0.137 (Sam): DEV-473 - a power cut that empties the Store no longer costs the product: the slot folder has its own copy of the record.
# v0.134 (Sue): DEV-489 - Pico: after a failed setup join the radio leaves that WiFi before the hotspot comes back; it kept on trying
#   and held the hotspot on the router's channel, slow or silent. DEV-490 - Pico: a join right after a soft reload could lose its
#   link at once and nobody noticed: the first join waits, and one that does not hold is repeated. DEV-491 - hello names CircuitPython "11.0.0".
# v0.133 (Sue): DEV-402 - noknok_rpc 0.10.2: a broken request is no longer shown in `status` and the log, very long id / op not echoed.
# v0.132 (Sue): DEV-484 - op `report` with part = "hardware": power, USB port and devices, expected, missing and silent
#   modules, the last restart of the chip.
# v0.131 (Sue): DEV-479 - a wiped brain with modules that are still powered repairs their addresses (and restarts, if a PicoHub
#   is there) BEFORE the setup hotspot opens; setup data once accepted is never lost to a restart of our own.
# v0.130 (Sue): test candidate - 0.129 plus the three public signing keys (DEV-422, noknok_signed 1.0.3). Checking stays off.
# v0.129 (Sue): test candidate - DEV-465, DEV-384, DEV-470 (both packages), DEV-462. DEV-470: the old setup calls /roles/detect and
#   /roles/save are gone (the app uses /roles/assign); more parts of CircuitPython no noknok brain uses are out of the image.
# v0.128 (Sue): DEV-470 - Pico 2 W image about 190 KB smaller: parts of CircuitPython no noknok brain uses are out. No change in this file.
# v0.126 (Sue): DEV-465 - the product no longer stands still (27 s) while the brain looks for internet time: noknok_ntp asks
#   in small steps (ntp_start / _ntp_tick), again every 5 min until it has the time. The boot waits 6 s at most.
# v0.125 (Sue): test candidate - 0.113 to 0.124 together on main; no other change.
# v0.124 (Sam): DEV-458 - brain update: a download that breaks off goes on in the same start, up to 3 tries, with a new WiFi
#   join when the router is silent; the reason in words (noknok_image_step 1.2.0).
# v0.123.1 (Sue): DEV-457 review - the copy of the paired phones is made before the start markers are written.
# v0.123 (Sue): DEV-457 - the paired phones have a second, encrypted copy in wifi.json: a power cut that empties the Store no longer unpairs them.
# v0.122 (Sue): DEV-454 - no product and three failed joins, but the saved WiFi is in range: up to 5 more joins before the hotspot opens.
# v0.121 (Sue): DEV-210 - lost settings stay lost until a restore or a reset; a restore leaves keys touched since alone (`kept`).
# v0.120 (Sue): review DEV-210 - a restore before the product declared its settings is "rejected" (try again), not "not_lost".
# v0.119 (Sue): DEV-210 / DEV-217 - settings.get / set / reset also reply origin, epoch, gen; settings.set `restore: true`
#   is applied only while the settings are lost.
# v0.118 (Sue): DEV-359 - a read-protected module that needs a newer bootloader raises alert E11 (once per version).
# v0.117 (Sue): DEV-359 - a bootloader (stage-1) update goes only to a module whose app says that its flash is
#   not read-protected (0xB5, noknok 1.60). Protected or unknown = not sent; app updates as before.
# v0.116 (Sue): DEV-452 - the crash record names missing third-party boards too, and a type once per missing piece.
# v0.115 (Sue): DEV-210 - `settings` {origin, epoch, gen, seq} in hello and status: the app sees when a power cut during a
#   save wiped the settings (noknok 1.59).
# v0.114 (Sue): DEV-453 - ESP32-S3: after a failed setup try the hotspot gives the phone an address again (_stop_ap() stops
#   the address service by hand only on the Pico).
# v0.113 (Sue): DEV-387 review (Bob) - an NTP answer counts as a working link (rpc.link_alive), so do the product's fetches
#   (noknok_feeds 0.3.2); a router that does not answer pings costs no lost work after a join and no endless rejoins.
# v0.112 (Sue): DEV-387 / DEV-238 - a WiFi link that says "connected" but passes no traffic is noticed by the router pings,
#   left and joined again (noknok_rpc 0.10.0 _check_deaf); a [WIFI] event says so, `link.dead` counts it.
# v0.112 (Sam): DEV-447 - ESP32-S3 image: a wrong WiFi password is reported as such again when the join's time limit ends
#   during a retry (patch espressif/0001); no change in this file.
# v0.111 (Sam): DEV-448 - Pico 2 W image: CircuitPython's own fix for joins that fail after a wrong password (patches
#   raspberrypi/0003 and 0004, official and unmodified); no change in this file.
# v0.110 (Sam): DEV-447 - ESP32-S3 image: a corrected WiFi password is used at the next try also inside CircuitPython
#   (patch espressif/0001); no change in this file.
# v0.109 (Sam): DEV-415 (D-059) - images: CircuitPython's own option CIRCUITPY_SKIP_SAFE_MODE_WAIT instead of our patch 0005.
#   The BOOT button opens no safe mode any more; noknok 1.58.4 keeps listening for late modules although the start is faster.
# v0.108 (Sam): DEV-445 - ESP32-S3 image: a power cut during a save no longer loses the settings (CircuitPython 11.0.1 and
#   Espressif's NVS fix); nk.nvm_ready() keeps the way back to an older image safe.
# v0.107 (Sam): DEV-443 - images: a drive with damaged tables is found by reading all of it (only while the product is
#   missing) and made new; own lines in settings.toml survive that.
# v0.106 (Sam): DEV-415 - images: a second reset or a power dip in the first second no longer opens safe mode (CircuitPython
#   patch, no change here)
# v0.105 (Sam): DEV-428 - Pico image: the protected setup hotspot announces WPA2 only (WiFi driver patch, no change here)
# v0.104 (Sam): DEV-437 - after a power cut damaged the drive: product files checked at every start and downloaded again,
#   a broken drive made new once, a brain without its product tries the saved WiFi again by itself.
# v0.100 (Sam): DEV-223 - Pico 2 W image with two slots (the brain can replace its own software, as on the ESP32-S3)
# v0.99.2 (Sam): DEV-436 - new brain software that cannot read the saved WiFi data falls back (noknok_image_step 1.0.1)
# v0.99.1 (Sam): DEV-418 - ESP32-S3: a corrected WiFi password works, in the first setup and in the new-WiFi hotspot
#   (noknok_rpc 0.9.1 fresh_join(): the radio kept trying the wrong one until a restart).
# v0.99 (Sam): DEV-226 - new brain software as the last part of a release (noknok_image_step): into the spare slot, checked,
#   switched, self-tested, confirmed, or back to the old one. hello.image.
# v0.98 (Sam): DEV-421 - the filesystem is read-only again before anything runs (nk.lock_fs(); on the ESP32-S3 with
#   USB host CircuitPython opened it after boot.py). DEV-225 - ESP32-S3 image: this program is part of the image and the
#   drive may be empty (boot.py writes lost default settings back). noknok 1.58, noknok_install 1.5.1.
# v0.97 (Sam): DEV-418 (D-049) - new WiFi without a button: not on the WiFi for 3 minutes since the plug-in -> the
#   protected hotspot opens for 10 minutes beside the running product, once per plug-in, for changing the WiFi only
#   (noknok_rewifi.py, loaded only then; op wifi.change; hello.setup.wifi_change). DEV-427 (D-052) - a Pico restarts
#   itself once when it is back on WiFi after that hotspot, its internet is dead until then. Marker nvm[27].
#   noknok 1.57 (before_reset), noknok_rpc 0.9.0 (link_hook, kick()).
#   DEV-429 - a release order gives the TLS block back before its downloads (noknok_update 1.0.1: unlisted I2C modules).
# v0.96 (Sam): DEV-399 (T10) - date on every brain: NTP marks it valid (nk.set_time_source), new op time.set
#   (the app's time when there is no internet time; internet time wins; its optional utc_offset is saved for the
#   night window when it changed, also without app controls), hello.time; update orders look at the
#   time whenever it is valid, not only after NTP. H6: newcomers (modules that are not part of the product) are
#   reported once ever (event + hello.newcomers, Store key "newcomers"). noknok_rpc 0.8.1: first rejoin after
#   5 s instead of 30 s; an NTP timeout after the join no longer marks the update check due (the next boot was
#   the slow full path). DEV-407 (noknok 1.56): no hard reset after an address repair unless the PicoHub restarted.
# v0.95 (Sam): DEV-396 - one way to install (noknok_update): 3 counted attempts for a first install (then the hotspot,
#   hello.setup.last_install says why) and for a product switch (then the old product). Every download has a time limit.
#   Release orders work: get all parts, restart, install from the cache, release number last. A product whose `noknok`
#   field asks for a newer release brings that release first. A brain on a release takes module firmware from it.
# v0.94 (Sue): DEV-398 - setup security. The setup hotspot has a password (WPA2) and the setup Bluetooth the same code
#   when the brain has a setup code (NOKNOK_SETUP_CODE, noknok_secret.py; without one the hotspot stays open, as
#   before; hello.setup.protected says which). The saved WiFi password is encrypted with a key from the chip ID;
#   an existing one is converted at the first start. Module search as soon as setup mode is up (hello.setup.search),
#   again with the op `setup.search`, so the app can check the modules before the WiFi step.
# v0.93 (Sam): DEV-409 - when an update is installed (noknok_orders): the app orders a product update for now or a later
#   time (ops updates.get / updates.set), missed orders run once the date is known, 3 attempts. The automatic-updates
#   switch: off also stops the daily module update. Automatic orders and the 6-month check run at night and only on a
#   brain with its software in the image (D-050, no such brain yet). NOKNOK_SWITCH_RESETS = 1: a product switch is a
#   factory reset (default 0 until the app says so, DEV-400); `hello.switch_resets` tells the app.
# v0.92 (Sam): DEV-397 - a paired phone may approve one unsigned product for a product switch on the home WiFi
#   (signed `provision` with `approve_unsigned`). It counts for that switch and replaces the old approval only once the
#   new product is installed. An unpaired brain still takes approvals only during setup.
# v0.91 (Sue): DEV-35 - pairing: `pair` (setup mode only) gives each phone its own secret (noknok_pair.py);
#   a paired brain on the home WiFi accepts only signed requests (hello and pair stay open) and refuses the old
#   form endpoints. hello.auth = {v, boot, paired}. App controls are on for a paired brain without
#   NOKNOK_APP_CONTROLS. An unpaired brain (set up before this) stays open as before. Factory reset forgets phones.
# v0.90 (Sam): DEV-397 - signed products and releases (ADR-018), switched by NOKNOK_REQUIRE_SIGNED in settings.toml,
#   default 0 = as before. With 1: a product installs only with a good signature (noknok_signed), an older version of
#   it is refused, module firmware comes only from a signed release record, and the customer may approve one unsigned
#   product during setup (`provision` `approve_unsigned`). `hello` has `signed_only`.
# v0.89 (Sam): DEV-395 - noknok releases: `hello` has `release` (the number stored by noknok_release.finish(), or
#   "unknown"). A product manifest may name the release it needs (`noknok`): on an older or unknown brain, or one of
#   another major, the install is refused with the reason; `provision` refuses at once when the app sends `noknok`.
# v0.88 (Sam): DEV-408 - a brain whose saves are refused although its drive is hidden (boot.py did not hide it at
#   the last hard reset) restarts itself once per power-on (nvm[26]) and carries on with the pending switch,
#   update check or download; still refused = alert E5. Tested at every start with an empty write window.
# v0.87 (Sue): DEV-365 - a product installs only from its manifest, and every files[] entry needs size and sha256
#   (ADR-015, level I2). `provision` and /connect without `manifest_url` answer `manifest_required`; the single-file
#   download, the built-in fallback SCRIPT_URL and the WiFi form of the setup page are gone. A brain set up long ago
#   with a script_url only keeps running its /data/product.py, but is never re-fetched.
# v0.86 (Sue): DEV-412 - `status {"live": true}`: `modules` lists only the modules that answer NOW (one I2C scan
#   per bus; a USB module that has gone is left out) and the reply carries `live: true`. The list without it is the
#   one from the last start or search, so a module pulled out since was still listed and the app let a product switch
#   go through that then parked. The app asks with `live` right before a switch; older brains ignore the argument.
# v0.81 (Sue): DEV-356 - app controls behind settings.toml NOKNOK_APP_CONTROLS (default 0 = off, because /rpc has no
#   authentication): `factory_reset`, the product switch (`provision` on the home WiFi), and with noknok_controls
#   `modules.search` + `log.get`. Off: the ops are not registered and the switch answers "controls off".
#   hello.controls says which. With controls on, the RAM log ring also keeps noknok.py's own console lines.
# v0.78 (Sue, Explorer): DEV-295 - `status {"full": true}` fits one TCP segment too (STATUS_BUDGET): events are
#   dropped first (pageable with `since`), then `link` (also in `mem`) and `last_bad_request` if still too big; rows and
#   `power` always stay. A 2009-byte full reply stalled the brain's network whenever a second client was connected
#   (Sam, rig3 14 Dec: 4/4 runs 15-37 % ping loss, also kept-alive); single-segment replies were clean (14/14).
# v0.77 (Sue, Explorer): DEV-377 (docs-vs-code review) - a module firmware index without size or crc32 is skipped
#   (was: logged, then installed unchecked although the README promises the check). Test tools/test_index_integrity.py.
# v0.76 (Sue, Explorer): DEV-344 - more heap for the product. Right before product.py starts, the libraries only
#   the boot needs (BOOT_ONLY_MODULES: NTP, module flasher, product installer, firmware fetch, traceback) are
#   dropped from sys.modules and collected, so their code no longer sits in the product's heap. A later use
#   (NTP after a rejoin, an OTA pass) simply imports again. New log line "[mem] product start" with the free
#   heap before / after and what is still loaded (gc numbers only: no trial allocation, which could grow the
#   heap into the WiFi chip's memory, DEV-335).
# v0.75 (Sam, Explorer): DEV-243 item 1.3 - a product download that cannot be written was always logged as
#   "filesystem read-only", whatever the real OSError was (a full drive, a missing folder). _stream_to_tmp() now
#   says "readonly" only for EROFS (30); any other open/write error is logged with its errno and the download
#   stops (no pointless network retry). The rename into place logs its real error too.
# v0.74 (Sue, Explorer): DEV-282 - crash strikes decay. A product that has run CRASH_STABLE_S (10 min) since
#   its last crash sets the strike count back to 0 (one nvm write + one [CRASH] event), like the DEV-154
#   safe-mode count. Three transient faults hours apart (a USB module dropping out, DEV-303) no longer
#   add up to a parked lamp; a fault that repeats within minutes still parks after CRASH_MAX.
# v0.73 (Sam): DEV-338 - boot-path guard. An exception outside the product (switch, install, OTA,
#   enumeration) ended code.py: the brain sat at "Code done running", off the network until a power cut
#   (S3 DevKitC, 0.68 switch hit the DEV-336 hashlib error). main() now counts it as a strike and
#   hard-resets (past CRASH_MAX: a soft reload every 60 s, no nvm writes). The body is _main().
# v0.72 (Sue, Explorer): DEV-296 redo - hooks for noknok_clock (its own module, imported only by products that
#   use the clock; DEV-337: in noknok.py it made the brain deaf). sync_time_ntp() gains force= and returns True/False
#   and records _rtc_synced_at (seeds the clock); _service() runs service_tasks (noknok_clock's re-sync check).
# v0.71 (Sam): DEV-324 - setup route is the customer's choice on the ESP32-S3. `hello.setup.routes`
#   says which routes this brain offers ("hotspot", "ble"): in setup mode exactly the ones running
#   now, otherwise the ones a setup mode would start (board profile + settings), so the app never
#   guesses by board. New test switch NOKNOK_HOTSPOT = 0 (setup over BLE only); it only takes effect
#   when the BLE carrier really started, so a brain is never left with no route.
# v0.70 (Sue): DEV-337 - reverted DEV-296 (0.68: c.clock + periodic NTP re-sync): with it the brain went deaf on the
#   network after every power-up (Pi4RFID, 5 of 5). Back to the 0.67 clock handling; DEV-296 is reopened.
# v0.69 (Sue): DEV-336 - a multi-file product switch crashed every real Pico: noknok_install called
#   hashlib.sha256(), which CircuitPython's hashlib lacks (only new()), and the exception ended code.py
#   (REPL, no /rpc). noknok_install 1.0.1 uses hashlib.new("sha256"); install_product() now catches any
#   installer exception, logs it and keeps the old product.
# v0.67 (Sue): DEV-335 / DEV-334 - the DEV-331 64 KB TLS block is held only in a "TLS run" (nvm[25]):
#   a boot that finds TLS work (module update check due, product switch, product missing) reloads into
#   one, does the work there and reloads before the product. Holding the block in the product's VM
#   (CircuitPython adds a new 64 KB heap area for it) left the brain deaf on the network ~1 s after
#   the product started, every boot (DEV-335), and is the VM where the product hit MemoryError after
#   the PicoHub hard reset (DEV-334). CODE_VERSION now matches the header (was left at 0.65).
# v0.66 (Sue): DEV-303 - a product that dies with a USB error (usb.core.USBError, or "No USB ... found") is
#   restarted by a HARD reset (strikes kept through nvm[24]), not a soft reload: on the rev 1.0 PicoHub
#   (RP2350-E9, no D+/D- pull-downs) a soft reload leaves the PIO-USB host blind, so the modules were
#   never found again and the brain parked after 3 strikes (DEV-190). A brain with no USB host keeps the
#   soft reload. The strike count still reaches 3, so a USB fault that really persists still parks.
#   noknok_usb 1.8 retries a failed write once (DEV-303).
# v0.65 (Sue): DEV-120 - multi-file products. provision / /connect accept manifest_url (new apps);
#   the brain then reads the product's manifest itself and installs EVERY files[] entry (helpers,
#   drivers, data) via noknok_install: into the free slot folder /data/p0 or /data/p1, each file
#   checked (size, sha256, compile / .mpy header), and only then the Store key "pslot" flips to
#   it - after a power cut the old product or the complete new one runs, never a mix. Sources
#   are limited to the reviewed poc repo (NOKNOK_DEV_SOURCES in settings.toml adds a maker's own);
#   provision refuses others with reason source_not_allowed. hello.capabilities gains "files".
#   Apps that send only script_url keep the old single-file path unchanged.
#
# v0.64 (Sue): DEV-199 - a parked brain's re-fetch saved product.py to flash on every parked
#   boot and then ran out of memory reading both copies for the comparison, so a fixed
#   script never un-parked it. It now compares the published script with the file on disk
#   in 1 KB pieces (noknok_fetch.same_as_file) and downloads and saves only if they differ.
#
# v0.63 (Sue): DEV-331 - the daily module OTA pass failed on the Pico 2 W with "module registry
#   unavailable (MemoryError())" on every boot. TLS (mbedtls) takes its record buffers from the
#   Python heap and needs one free block of ~17 KB plus room for the handshake. The Store's first
#   load (JSON parse of the nvm record, early in main) leaves its objects spread through the one
#   big free block (bench: largest block 135 KB -> 19 KB), and DEV-320's extra code tipped it
#   below what TLS needs. main() now holds a 64 KB block (_hold_tls_room) BEFORE the Store's
#   first use and frees it right before the boot's TLS work (OTA pass, product download) and
#   before the product / setup hotspot / safe idle start. RP2 brains only: on the ESP32-S3,
#   mbedtls allocates from the ESP-IDF heap, so nothing changes there.
#
# v0.62 (Sam): DEV-305 (was 0.60 on the Explorer branch, merged after DEV-320's 0.61) - any PicoHub bootloader visit in the OTA pass (stage-1 version read,
#   stage-1 update, the layout gate's first read) takes J2's power, and the USB host does not
#   see the modules there again until a hard reset (DEV-45). These now ask for the hard reset
#   (_hub_bl_visit), as a PicoHub app update already did.
#
# v0.61 (Sam): DEV-320 (0.60 = DEV-305, Explorer branch) - brain-agnostic board profile (noknok_board). The boot log names the
#   board ("[boot] board ..."), `hello` carries `board` (id, family, usb_host, setup routes,
#   console, heap) and `status` carries `board` (the id). capabilities' usb_host and the BLE
#   setup carrier ask the profile (BLE only where the profile lists it: the S3, not the Pico,
#   which no longer even imports noknok_ble). Wire format: two new keys, nothing changed.
# v0.57 (Sue): DEV-209 - the parked-module rescue (_cached_image), USB app images
#   (_cached_usb_image) and the OTA pass's USB get_image read the cached image page by page
#   (_cache_open -> noknok_fetch.CachedImage) instead of fh.read() of the whole file, which
#   needed one free block of the image size (MemoryError at ~16 KB on a fragmented heap).
#   Needs noknok_usb 1.5 (crc32 takes the already-checked known_crc32).
#   DEV-289 - the online OTA pass streams a cached .bin against its sidecar before it skips the
#   download (_cache_damage); a damaged/truncated/missing .bin is fetched again (self-heal).
#
# v0.56 (Sam): DEV-316 - _stage1_pass() puts the module's "i2c_bus" into the entry it hands to
#   bootloader_version() / stage1_update(). Without it _entry_bus() fell back to bus A, so every
#   bus-B module got its 0xB0 on the wrong bus and failed "bootloader did not appear at 0x7E"
#   (v1.5.0 gate, 2 Dec 2026: Buzzer, Knob, LED Button on bus B). Needs noknok.py 1.34.
#
# v0.55 (Sue): DEV-302 — the product starts by IMPORT from its folder (_start_product), not
#   exec(open().read()): exec needed the whole 37 KB Smart Lamp Maxi source as one string and
#   failed with MemoryError (26-35 KB) on fragmented boots, 3x = parked. Runs as module "product".
#   Needs noknok.py 1.33 (Store writes without record-sized allocations).
#
# v0.54 (Sue): DEV-298 — the daily update pass installs a newer CH32V203 USB stage-1
#   (bootloader 2.0.0, layout 4). _usb_stage1_plan() schedules bootloader visits (one
#   version read per module lifetime unless an app update reads it anyway; a stage-1
#   visit when the module's own layout has a newer published stage-1 in the cache);
#   usb_fw_pass() carries them out after the hard reset with _cached_usb_stage1().
#   A 1.x USB bootloader is never offered a stage-1; LEDs apps need no `layout`.
#   _resolve_stage1() keeps the chip name per entry. Needs noknok.py 1.32, noknok_usb 1.4.
#
# v0.53 (Explorer Sue): DEV-286 — `status` fits in one TCP segment by default (STATUS_BUDGET 1100
#   bytes): third-party rows leave `modules` (count in `thirdparty_total`) and events are dropped
#   until it fits (events_since / events_total page as before). A 2.4-2.9 KB status reply while a
#   second client was connected stalled the brain's network path (84 % ping loss). `link` and
#   `last_bad_request` leave the default reply too (`link` is also in `mem`); with `since` the
#   reply is an event page without `modules` / `power` (so the page is never empty). `status
#   {"full": true}` returns the old reply (all rows, up to rpc.MAX_REPLY). _fit_status no longer
#   re-serialises the whole reply per dropped event.
#
# v0.52 (Explorer Sue): DEV-283 — code.py is now a 1 KB stub that imports this module and calls
#   main(). CircuitPython compiles code.py from SOURCE at every boot; at ~170 KB that compile left
#   the brain on WiFi but deaf (no ARP / ping / HTTP after the join, 4/4 boots at 173.9 KB, 1 of 2
#   at 169.8 KB). As noknok_main.mpy (tools/build_mpy.ps1) the brain loads ready bytecode and the
#   on-device compile is gone, so this file can grow again. A maker brain may still run it as .py
#   (same behaviour as the old big code.py). CODE_VERSION stays the version `hello` reports as "code".
#
# v0.51 (Sue): DEV-283 — the thirdparty.* ops live in noknok_tp_rpc.mpy. With them inside, code.py
#   was 173.9 KB and the brain joined WiFi but then answered no ARP/ping/HTTP (4/4 boots; 0.49 at
#   167.5 KB fine 3/3; the ops unregistered but present also failed): the on-device compile of a
#   ~170 KB code.py is the limit. Keep code.py small; new code goes into .mpy modules.
#
# v0.50 (Sue): DEV-249 — `status.modules` also lists third-party boards (rows cached by
#   noknok_thirdparty.attach(), `thirdparty: true`); new ops thirdparty.assign / .set / .forget /
#   .check (naming + OLED height saved in the Store, never the FAT; pull-up check with warnings).
#   code.py never imports the library: the ops answer "no library" unless the product loaded it.
#   With third-party rows, status drops events (never rows) to stay under rpc.MAX_REPLY.
#
# v0.49 (Sue): DEV-268 — `hello` returns `capabilities` (i2c, i2c_b, usb_host from the pins in
#   settings.toml and the build) and `provision` takes an optional `requires` list (the
#   product manifest's needs): a brain that lacks one answers accepted:false, reason
#   brain_lacks, missing[] and changes nothing. Replaces the manifest field brain_type.
#
# v0.48 (Sue): DEV-265 — the fallback SCRIPT_URL (used only when the saved credentials carry no script_url) pointed
#   at poc/trio_demo.py in buildwithnoknok.github.io, removed on 24 Jun 2026: HTTP 404 on every boot, then the setup
#   hotspot again ("setup did not work"). It now points at the public poc product Button Light (scripts/button_light.py,
#   runs on any single LED Button). tools/test_fallback_url.py fetches it and fails when it is not HTTP 200.
#
# v0.47 (tiny `mem` op for watchers — DEV-187)
#
# v0.47 (Sue): DEV-187 — new /rpc op `mem`: {"ok", "mem_free", "mem_alloc", "uptime", "strikes"}, a reply of
#   about 100 bytes. `status` is 1.9-2.3 KB and, under concurrent hello/settings.get traffic, its send stalled
#   ~10 s in lwIP (DEV-175) and the client got a cut reply (65 % of the bench watcher's reads, DEV-181).
#   Bench watchers (memory / soak) read `mem` instead; `status` is unchanged.
#
# v0.46 (setup-mode WiFi scan: 4 passes — DEV-272)
#
# v0.46 (Sue): DEV-272 — the ONE boot scan that serves a whole setup session (DEV-130/136: never scan with
#   the hotspot up or after a failed join) now takes SCAN_PASSES = 4 passes, 1 s apart, merged (strongest
#   reading per name), instead of 2. Bench 19 Nov: one boot listed 2 of 5 networks and kept them for 30+ min
#   (a power cycle fixed it). More passes lower the odds of a missed beacon; they cost about +6 s before the
#   hotspot starts. The typed-name refusal already lets a second request through (DEV-150).
#
# v0.44 (Sue): DEV-128 — the stage-1 pass rolls out one bootloader PER CHIP FAMILY. Registry 2.0.0
#   lists `bootloader.stage1.<CHIP>` (CH32V003, CH32X035); _resolve_stage1() returns {layout: index},
#   the image cache has one slot per layout (fw_stage1_<layout>), and _stage1_pass() gives each module
#   the stage-1 whose layout equals the layout the module reports itself (no match = silently skipped,
#   never cross-family). STAGE1_OWN_LINE is gone: the PicoHub X035 (layout 3) is updated and its
#   cached app restored like any module. The 1.x registry shape (one {repo,index}) still works.
#
# v0.41 (Sue): DEV-200 — safe_idle() starts the app channel FIRST and serves only the app for
# PARK_REFETCH_AFTER_S (60 s) before the product.py re-fetch (a stalled download blocked
# hello for 71 s). The re-fetch is skipped if an app request created a Conductor meanwhile
# (DEV-32 rule). The DEV-189 network fallback (_park_offline) is unchanged.
#
# v0.40 (Sue): DEV-189 — a parked brain (3 crash strikes) stays reachable (join WiFi, /rpc
# hello/status/reboot/factory_reset/provision) - verified on the bench, that already worked.
# New: the parked loop's network side is guarded - if it throws, the brain parks OFFLINE
# (radio down, knob factory-reset still works) instead of ending code.py at a dead REPL.
# Soft reload while parked: strikes kept (nvm), parks again WITH network; `reboot` / power-on
# clear the strikes.
#
# v0.39: status sends at most 10 events per reply — DEV-169
#
# v0.39 also (Sue): DEV-181 — the RAM log ring keeps at most LOG_RING_CHARS (120) of
#   each line: with the Maxi, long "[rpc] poll error" lines (~280 B, the raw request
#   included) slowly replaced the short boot lines, so the 80-line ring grew to ~22 KB
#   - what looked like a memory leak (bench, Pi4RFID SWD heap dumps, 1 Nov).
# v0.39 changes (Sue): DEV-169 — `status` returns at most STATUS_EVENTS (10) events
#   per reply: the newest 10 without `since`, ev[since:since+10] with it; the app
#   pages with `since` and `events_total`. The full history made the reply ~3.7 KB,
#   and with code.py loaded CircuitPython could not send that: the reply stopped
#   after its header and the brain's network stopped for ~6 s (no ping), and under
#   noknok_rpc 0.6 it stayed broken (bench, Pi4RFID, 30 Oct). (0.38 = DEV-178/DEV-172.)
#
# v0.38 changes (Sue): DEV-178 — log(), event() and crash tracebacks go through
#   nk._print() (usb_cdc console write, never waits) instead of print()/sys.stdout,
#   and the CircuitPython status bar is off: a console the host does not read, or
#   that TinyUSB lost (DEV-172), no longer hangs the product.
# v0.38 changes (Sue): DEV-172 — the app's reboot, a product switch, the end of
#   setup and the hard reset before the product all go through nk.hard_reset():
#   WiFi radio off, then microcontroller.reset(). Bench 29 Oct: resets with the
#   radio busy hung the next boot (USB back, console silent) in 3 of 26 cases.
# v0.37 changes (Sue): DEV-154 — new safemode.py: when CircuitPython starts in
#   safe mode after a core crash (hard fault, brownout, ...), code.py never runs
#   and the lamp stayed dark until a replug. safemode.py now restarts the brain,
#   at most 2 times in a row (count in nvm[6], reason in nvm[7:23]); then it stays
#   in safe mode (USB recovery possible, no reboot loop). code.py records each such
#   restart as a [SAFE] event and resets the count after a real power-on or 10 min
#   of the product running. Also: the [WDT] event is no longer logged a second time
#   on the reload after an update pass (ADR-006 note).
#
# v0.36 changes (Sue): DEV-70 — mDNS (noknok-XXXX.local) is ON by default: a
#   missing NOKNOK_MDNS key now means on, NOKNOK_MDNS = 0 switches it off. The
#   one idle hang seen with mDNS on (17 Sep 2026) never came back in three full
#   bench nights with it on (12 h + 8 h + 12 h, 22-26 Oct, no hang, no reset).
#
# v0.35 changes (Sue): DEV-150 — setup refused the home WiFi ("not visible")
#   on every try when the one scan before the hotspot had missed it, until a
#   reboot (1 of 2 boots on the bench). Now the scan before the hotspot makes
#   SCAN_PASSES (2) passes and merges them, and a name refused as not visible
#   is tried for real when it is asked for again in the same boot (a typo then
#   fails as not_found, the normal DEV-100 path). No scan with the hotspot up
#   (DEV-130) and none after a failed join (DEV-136), as before. Messages
#   between app and brain unchanged.
#
# v0.34 changes (Sue): DEV-106 — _stage1_pass() no longer sets m.bootloader +
#   saves the state itself after stage1_update(): noknok.py 1.20 does that inside
#   stage1_update() for every caller. Needs noknok.py >= 1.20 (shipped together).
#
# v0.33 changes (Sue): DEV-113 bench fix — wifi.radio.ap_info raises
#   NotImplementedError on the Pico 2 W, which swallowed the whole join log line
#   ("link details unavailable"). Gateway + DNS are now always logged, the access
#   point details only where CircuitPython has them.
#
# v0.32 changes (Sue): DEV-113 — a brain joined the home WiFi but got 192.168.4.16
#   with no DNS (no NTP, no OTA, unreachable). 192.168.4.16 is the first lease of
#   the CircuitPython/MicroPython setup-hotspot DHCP server, which listens on every
#   interface: a device whose hotspot DHCP server outlives its hotspot answers DHCP
#   on the home network too. Now: every join logs gateway, DNS and the access point
#   (BSSID, channel, RSSI); a 192.168.4.x lease with gateway 192.168.4.1 is rejoined
#   up to ROGUE_LEASE_TRIES times, then kept with a [WIFI] event; and the brain's own
#   hotspot is stopped together with its DHCP server (_stop_ap, stop_dhcp_ap() where
#   CircuitPython has it), so a brain cannot be the one handing those leases out.
#
# v0.31 changes (Sue): DEV-79 — a brain that booted while the router was down
#   stayed offline until a power cycle in practice: the rejoin in noknok_rpc's
#   servicing slot existed, but each attempt froze the product for 5 s and the
#   post-join work never ran. With noknok_rpc 0.2 most attempts only start the
#   join (0.5 s) and the link is picked up in the background; once online,
#   _after_join() syncs the clock (NTP, 2 s budget) and starts mDNS when
#   NOKNOK_MDNS = 1. The /rpc carrier comes up as before. The module firmware
#   check stays a boot-time check (next due boot), as on a brain that booted
#   online.
#
# v0.30 changes (Sue): DEV-141 — with the RIGHT password the app showed
#   "Something went wrong" although the brain joined and saved: the provision
#   reply was still in flight when the hotspot dropped 1 s later (one lost frame,
#   lwIP retransmits after ~3 s), and the reset after the join lost it for good.
#   Now the hotspot stays up until the app acks the reply (hello args.ack) or
#   REPLY_GRACE_S (5 s) passes; provision takes an app-chosen join_id, and
#   hello.setup.received names the last accepted one, so the app can follow a
#   join even when the reply is lost.
#
# v0.29 changes (Sue): DEV-139 — download_and_save_script() used response.text,
#   which needs the whole product twice in one block each (bytes + str: 2 x 36 KB
#   for Smart Lamp Maxi). After setup the heap is fragmented and the download
#   failed on EVERY boot ("allocating 36027 bytes"): provisioned, no product.
#   Now the body is streamed to product.py.tmp in 1 KB pieces, checked against
#   Content-Length (truncated -> retry), compile-checked from the file (a
#   MemoryError there is logged and skipped; a SyntaxError still refuses) and
#   renamed over product.py.
#
# v0.28 changes (Sue): DEV-136 — 0.25 scanned in station mode before EVERY
#   start_ap(); right after a router "Authentication failure" that scan hung
#   for good (2 of 2), so noknok-setup never came back. Now the brain scans
#   ONCE per boot, before the first start_ap() on a fresh radio; a hotspot
#   restart after a failed join reuses that list (_scan_before_ap()).
#
# v0.27 changes (Sam): DEV-133 / DEV-134 — the Pico PIO-USB host does not see a
#   USB module re-enumerate within one host session (DEV-45); a fresh host
#   always does. A LEDs 16x update (0xB0, then waiting for PID 4E42) therefore
#   failed and left the module in its bootloader, and after a PicoHub X035
#   flash or rescue (J2 VBUS off while it is in its bootloader) the USB module
#   was gone until a hard reset. Now: a USB update only asks the module into
#   its bootloader ("PENDING", noknok.py 1.18); every boot that rescues runs
#   Conductor.usb_fw_pass() after enumeration, which flashes any module found
#   at PID 4E42 from the cache (= USB rescue) and verifies the version one boot
#   later; and the brain HARD-resets instead of the DEV-132 soft reload before
#   the product whenever a USB module was asked/flashed or the X035 was flashed
#   or rescued on a brain with USB host pins. The nvm[5] marker still skips the
#   pass after a reset that followed an online pass. Each hard reset costs one
#   boot (~25 s), only on a day an update or rescue happens.
#
# v0.26 changes (Sue): DEV-132 — after a boot whose daily OTA check was due
#   (TLS session, registry/index fetches, downloads, flashing) a large product
#   (Smart Lamp Maxi, 36 KB) failed with MemoryError seconds after it started
#   (strike 1/3, 5 of 6 such boots): the heap was fragmented, ~35 KB free vs
#   75-100 KB. Now, once the pass went online, the brain plays any alert and
#   then reloads once (fresh VM) before the product; a marker byte in nvm[5]
#   makes that run skip the pass (cache rescue only), so it can never loop.
#
# v0.25 changes (Sue): DEV-130 — a WiFi scan with the setup hotspot up could
#   block forever inside CircuitPython's scan iterator and freeze the web server
#   (setup dead until a power cycle). The brain now scans ONCE in station mode
#   right before each start_ap() (boot and every hotspot restart after a failed
#   join) and keeps that list: wifi.scan and the provision pre-check read it
#   while the AP runs (wifi.scan adds live:false + age_s); _scan_networks()
#   refuses outright with the AP up and stops collecting after 10 s.
#
# v0.24 changes (Sam): DEV-124 — the carrier's own firmware joins the module OTA
#   pass. Products never list the board they sit on, so check_and_flash_modules()
#   always adds CARRIER_FIRMWARE ("picohub", no floor) to the manifest's types:
#   its index.json is resolved, the image cached, and the power manager updated
#   (and rescued when parked) like any module. A brain without a PicoHub only
#   pays one cached download per published version. (Its stage-1 was skipped here
#   until v0.44, DEV-128: now one stage-1 per layout, see above.)
#
# v0.23 changes (Sue): DEV-123 — the status op carries `power`: the noknok
#   PicoHub's status (charger contract, input, 5 V rail, temperature, rails,
#   faults, warnings) when the brain sits on one, else null. One I2C read per
#   status call, nothing polled in the background. Modules without a driver
#   are left out of `modules` (they used to show as "nonetype").
#
# v0.22 changes (Sue): DEV-100 — /connect and the provision op used to answer
#   "accepted" at once and the app showed Done even when the join then failed.
#   Now: (1) new wifi.scan op lists the networks the device can see; (2) provision
#   refuses a network that is not visible (reason network_not_found, hotspot
#   kept; force=true for a hidden network); (3) it answers with a join_id, and a
#   failed join is remembered in RAM as setup.last_join {join_id, ok, reason:
#   auth / not_found / timeout / other / not_saved} in hello once the hotspot is
#   back; (4) a wrong password stops retrying at once; (5) a failed join plays
#   the module alert and blinks the Pico's LED. The browser page says
#   "Connecting...", not "Connected!".
#
# v0.21 changes (Sue): DEV-74 — no hard-coded GPIOs. noknok.py 1.15 takes the
#   I2C bus A / bus B / USB host pins only from settings.toml (with a last-known-
#   good copy in the Store). At boot the brain logs the pins in use and reports
#   every problem: console, a [CFG] event (only when the problem changes), the
#   Pico's own LED, and a new `config` block in the hello op. A configured bus
#   that does not come up is reported the same way. _release_conductor() and the
#   boot-hold reset now release BOTH buses (Conductor.deinit()).
#
# v0.20 changes (Sue): DEV-97 — a WiFi boot whose daily OTA check is due used
#   to return early with NO parked-module rescue when the manifest has no
#   module_firmware, the HTTPS session failed or nothing resolved (GitHub
#   unreachable). Those paths now run the same cache rescue as offline and
#   "not due" boots (_rescue_from_cache). A module that stays parked is
#   reported loudly: a "MODULE STILL PARKED" log line, the [RESCUE] event in
#   the Store history (status op), and the buzzer/LED alert; every later boot
#   retries. No new cache: the OTA-time cache from 0.14 is the image source.
#
# v0.19 changes (Sue): DEV-99 — removed POST /firmware/check and the
#   firmware.check op. At AP time the brain has no internet and manifests carry
#   only floors ({"min"}), so it could never answer anything but
#   update_needed:false and the app's "update available" banner never showed
#   (the app 1.5.3 no longer calls it; an older app gets 404 and shows nothing,
#   as before). Module updates happen silently in the post-WiFi OTA pass
#   (check_and_flash_modules), which is unchanged.
#
# v0.18 changes (Sue): factory reset by BOOT-HOLD.
#   - Hold any LED Button or Knob button while plugging in the power and keep
#     holding: once the modules are found (~5 s) every LED Button lights white
#     and a buzzer (if any) clicks — "I see you"; hold 3 s more and the LEDs
#     flash 3x and go DARK, the buzzer plays two rising notes, and the brain
#     wipes + reboots into the setup AP. Dark = accepted, let go. Release
#     earlier and the boot carries on untouched.
#   - Runs ONLY on the power-on run (the one the cold-boot workaround reloads
#     anyway) and BEFORE the reload, so the Conductor it needs never exists in
#     the process that later downloads — the DEV-32 rule holds. Costs ~3-4 s
#     per power-on, and nothing on a device with no credentials and no product
#     (nothing to reset, so the check is skipped).
#   - Why: products no longer have to reserve a gesture for the reset. The
#     Smart Lamp Mini has one button and both of its gestures are taken; the
#     runtime knob-hold (Conductor.check_factory_reset) stays available for
#     products that still want it. A product with nothing pressable resets
#     from the app (the factory_reset op).
#
# v0.17 changes (Sue): DEV-34 phase 1, the protocol dispatcher.
#   - One message protocol (noknok_rpc.py, Confluence 113868802 §2): every
#     handler is an op on a transport-agnostic Dispatcher — hello, status,
#     roles.assign, firmware.check, provision, reboot, factory_reset (the
#     settings.* ops arrive with c.settings). The HTTP routes the app uses
#     today (/connect, /roles/assign, /firmware/check) are thin adapters over
#     the same functions; behaviour unchanged.
#   - POST /rpc served on the setup AP AND on home WiFi for the product's whole
#     lifetime, advertised as noknok-XXXX.local (mDNS). The app can finally
#     reach a provisioned brain: hello answers with state/product/versions,
#     status with the event history and crash strikes. Servicing is implicit —
#     noknok.py's drivers pump the channel between module transactions
#     (noknok.set_service_hook), so product.py needs no change; the parked
#     safe_idle loop pumps it too. Soak-proven 17 Sep 2026 (DEV-34 comment
#     10829): ~1 ms idle, no hang after a Conductor exists.
#   - provision over home WiFi = product switch: save the new script_url
#     (+ product_id), drop product.py and hard-reset; the normal boot path
#     downloads the new product BEFORE any Conductor exists (the DEV-32 rule).
#     No download ever happens from a handler.
#   - /connect and provision accept an optional product_id (the manifest id),
#     kept in wifi.json — the app needs it to fetch the right config_schema.
#
# v0.16 changes (Sue): DEV-18. Bench-proven 15 Sep 2026 that on RP2 flash NO
#   FAT write can be made power-safe: the driver rewrites whole 4 KB blocks in
#   place, so a cut during any write can wipe the directory (3 pulls, 3
#   losses, one total). Unplugging is how a product is switched off, and loose
#   cables do the same. So the brain no longer writes the filesystem while a
#   product runs — at all:
#   - Runtime data lives in the Store (noknok.store(): microcontroller.nvm,
#     self-healing; an I2C FRAM at 0x50 is an optional backend that no
#     noknok board fits - DEV-40 was cancelled): module state, roles, event
#     history, a credentials copy, and product settings (DEV-34).
#     noknok_events.txt is gone; event() appends to the Store ring,
#     events() reads it.
#   - Filesystem writes happen only at setup and OTA — wifi.json, product.py,
#     the firmware cache — into /data, whose directory block is not the one
#     naming code.py / noknok.py / lib. Legacy root files are still read.
#   - wifi.json is restored from the Store copy if a setup-time cut took it.
#   - Enumeration keeps a known module's previous address (noknok.py), so the
#     state no longer changes — and is no longer written — on every power-on.
#   Earlier in v0.16, still true:
#   - boot.py hides the drive from PCs (settings.toml NOKNOK_USB_DRIVE = 0)
#     and remounts the filesystem READ-ONLY to the program. Any stray write
#     raises OSError — the OS enforces the policy. Fail open: a brain whose
#     code.py / noknok.py / settings.toml are missing shows the drive again.
#   - Every write goes through noknok.writable() (short remount-rw window,
#     synced and closed) and noknok.write_atomic() (temp file + rename, the
#     old file survives a power cut mid-write): wifi.json, product.py, the
#     firmware cache, roles, state. Orphan .tmp files are cleaned at boot.
#   - product.py is compiled BEFORE it replaces the running copy, so a
#     truncated download can never take a working product down.
#   - Windows exist only during provisioning, OTA, roles and factory reset —
#     the first seconds after boot — never while product.py runs.
#   - Pins and drive visibility come from settings.toml (makers' file):
#     NOKNOK_I2C_SDA/SCL/FREQ, NOKNOK_USB_DP/DM, NOKNOK_USB_DRIVE.
#
# v0.15 changes (Sue): the field-update path for the BOOTLOADER itself.
#   Until now Conductor.stage1_update() existed and was bench-proven, but
#   nothing in the field could trigger it: no brain knew what the current
#   stage-1 was, and code.py never called it. Now the registry names the
#   stage-1 index (module-I2C-bootloader/firmware/index.json), the OTA pass
#   caches the stage-1 image like any other, and _stage1_pass() brings every
#   I2C module up to it BEFORE the app pass — same-layout only (a cross-layout
#   stage-1 is refused by the module, error 8, so it is refused here first),
#   restoring the module's current app from the cache in the same transaction.
#   Each module's stage-1 version is read once (a bootloader round-trip) and
#   remembered in noknok_state.json ("bl"), so later checks are a free compare.
#   Legacy monolithic bootloaders cannot self-update and are logged once.
#
# v0.14 changes (Sue): DEV-32 pass 2.
#   - The OTA pass asks GitHub at most once per 24 h (last-check time in
#     microcontroller.nvm, no filesystem write, survives power cycles). Other
#     boots make no round-trips; the parked-module rescue still runs, from the
#     on-device cache. (On a connected boot whose check IS due, the rescue is
#     skipped if the manifest has no module_firmware, the HTTPS session fails
#     or nothing resolves; see check_and_flash_modules.) The first connected boot after provisioning also warms
#     that cache for every I2C type the product uses, so any module is
#     rescuable offline from day one — not only the ones updated that day.
#   - The layout gate refuses per MODULE, not per type: one older spare no
#     longer blocks the rest of its type. update_all() takes exclude_uids.
#   - Registry and index carry an optional "format"; a newer format than this
#     brain understands is skipped (fail closed).
#   - The customer hears about it: any refused/failed update or failed rescue
#     plays the buzzer error motif and flashes the LED Buttons red before the
#     product starts. Interim until the app can show device status over the
#     home network (DEV-32 E10 / DEV-27).
#
# v0.13 changes (Sue): the four failure modes from the 12 Sep field review
#   that turn "works on the bench" into "keeps working at home".
#   - WiFi credentials are never deleted by a failed join. A router hiccup used
#     to wipe wifi.json after three attempts and drop into AP mode, forcing a
#     full re-setup — and the product would not run until then. Now: offline,
#     the product runs anyway (no OTA, no NTP); credentials are retried on the
#     next boot; only the factory-reset gesture deletes them. Boot-time budget
#     on the OTA pass (registry 6 s, index 8 s): a slow uplink costs seconds,
#     not the sum of every timeout, and the product starts either way.
#   - product.py crash recovery, three strikes. It used to run bare: an
#     exception ended code.py at CircuitPython's "Code done running" prompt —
#     dead until a power cycle, deterministic crash = dead forever, and the
#     factory-reset gesture unreachable (DEV-7). Now: reload with backoff,
#     strike count in microcontroller.nvm (not the FAT filesystem), cleared on
#     a power-on start (supervisor.runtime.run_reason); on the third strike a
#     clean boot parks in a safe idle that still answers the knob-hold reset and
#     tries a freshly published product.py once if online.
#   - Flash writes cut to what earns them. log() used to append to log.txt on
#     every line — "waiting for setup" every 5 s — the single largest write load
#     on an unjournaled FAT filesystem that corrupts on power loss (DEV-18).
#     Now: RAM ring + serial; log.txt only with the bench marker /debug_log
#     present, or one flush on a crash. _save_state() (noknok.py) skips the
#     write when nothing changed. Events file unchanged (rare, audit).
#   - Downloaded images are integrity-checked against index.json size + crc32
#     before touching a module. The bootloader's own CRC cannot catch a short
#     download — it is computed over whatever we send. Checked if present in
#     the index; warned about if absent.
#   - Fetched images are kept as an on-device cache (/fw_<type>.bin + .json
#     sidecar with version/layout/size/crc32; moved to /data/fw_<type>.* by
#     DEV-18 / ADR-003) instead of deleted, so a module
#     parked after a power cut is rescued with no internet, from the Pico
#     itself. Same layout check; sidecar integrity re-checked on read.
#
# v0.12 changes (Sue): DEV-31 app-side hardening.
#   - Firmware resolution via the module registry. Manifests no longer pin a
#     version + .bin URL; they declare a floor ({"buzzer": {"min": "3.3.1"}}).
#     _resolve_module_firmware() fetches Ecosystem/software/modules.json to map
#     each module type to its repo, then that module's firmware/index.json for
#     the current {version, url, layout}. Firmware is backwards
#     compatible, so we install what is current rather than what the product was
#     written against; the floor only catches a product published against an
#     unreleased firmware. The version lives in the same commit as the binary,
#     which is what stops the two drifting apart (they did — see DEV-31).
#     Every failure path is a safe no-op: an unresolvable type is left out, so
#     firmware_report() sees no required version and flashes nothing.
#   - _bootloader_gate() refuses an image the module cannot run. Backwards
#     compatibility is a promise about the PROTOCOL, not about installability:
#     the Sep 2026 relink to app base 0x1400 is wire-compatible and still
#     hard-faults a module whose bootloader writes apps at 0x1000, and nothing
#     downstream would catch it (the flasher writes at an offset the bootloader
#     picks, and the CRC is over image bytes, not the link address). The index
#     declares a numeric flash `layout` and the match is EXACT, via
#     Conductor.bootloader_layout() (0 = legacy, 1 = stage-1 1.0.x @0x1000,
#     2 = stage-1 1.1.x @0x1400). A first version of this gate only told legacy
#     from stage-1; both layouts answer 0xB1, so it passed a layout-2 image to a
#     layout-1 buzzer on the bench (12 Sep) and hung it. Fails closed on a
#     missing layout or an unknown stage-1 version. The rescue path applies the
#     same check before pushing an image onto a parked module.
#   - POST /firmware/check now reports resolved:false. It runs at AP time with
#     no internet, so it cannot reach the registry and can only say what is
#     installed. The real check is the headless post-WiFi pass.
#   - Parked-module rescue (Sam's hardening D). A module stuck in its bootloader
#     at 0x7E does not answer the enumeration sweep, so before this it was simply
#     invisible: the product started with a module missing and nothing said why.
#     get_conductor() now takes an optional rescue_get_image and runs
#     Conductor.rescue_parked_module() between Conductor() and enumerate_all() —
#     the order Sam specifies, because a rescue after enumeration would be too
#     late to put the module back in the registry. Outcomes go to the durable
#     audit log as [RESCUE]. The AP-time role endpoints pass no image source and
#     skip it; only the post-WiFi path can actually fetch an image.
#   - check_and_flash_modules() reordered into decide / fetch / flash:
#       1. version check only — no network, no filesystem writes. The common
#          boot ("all modules up to date") now ends here having touched nothing.
#          It previously downloaded every manifest image on EVERY boot and wrote
#          them to flash before asking whether anything was out of date, which
#          is the per-boot-write pattern behind the FS corruption in DEV-18.
#       2. release the Conductor, then fetch every needed image to the FS.
#       3. flash from those files, then delete them.
#     The point of fetching everything first is atomicity: once the first module
#     is erased no later step needs the radio, so a WiFi drop mid-run can no
#     longer leave one module half-written and the rest untouched. Releasing the
#     Conductor first also means the downloads run with RAM and the I2C bus free.
#
# v0.11 changes (Sue): DEV-12 — wire update_all() into provisioning, both buses.
#   - get_conductor() now calls enumerate_all() (I2C + USB) instead of enumerate()
#     (I2C-only). Without this, a USB-only product's module (e.g. the desk lamp's
#     USB LEDs) never had a firmware_report() entry at all — its OTA was silently
#     skipped both at /firmware/check and at the headless flash below.
#   - check_and_flash_modules() no longer talks to module_flasher.ModuleFlasher
#     directly (I2C-only). It now calls Conductor.update_all(manifest_fw, get_image,
#     progress, logfn) from noknok.py — the bus-aware dispatcher Sam shipped
#     (commit 774c115) that routes each outdated module to the right flasher
#     (I2C ModuleFlasher / USB UsbModuleFlasher) and re-enumerates afterwards.
#     get_image() is the one piece deliberately left WiFi-specific here — it
#     downloads entry['url'] over the existing radio session — everything else
#     lives in noknok.py so it stays bench-testable (see update_demo.py).
#   - Progress is log-only for this pass (log.txt via the progress callback) —
#     there's no live channel back to the phone during the headless flash (it's
#     already off the noknok-setup AP by then). A future GET /status + mDNS
#     endpoint (see poc-private/docs/firmware-change-for-sam.md) would be a
#     separate task if live in-app progress is wanted later.
#   - Outcomes logged to log.txt (verbose, bench) + the Store event history (durable audit).
#
# v0.10 changes (Sue): module-firmware version check + OTA (DEV-1 / PoC v2 Step 5).
#   - POST /firmware/check (AP time): the app sends the manifest's module_firmware{};
#     the Pico enumerates, reads each module's installed version (GET_VERSION 0xB1
#     via noknok.py) and returns {update_needed, modules[]} so the app can show a
#     "firmware update available" notice before /connect. No flashing here.
#   - /connect now also accepts module_firmware (JSON) and persists it in wifi.json.
#
# v0.8 changes (Sam): app-driven role assignment ("PoC v1 Step 3"). Two new
#   routes on the AP HTTP server let the noknok app assign roles to physical
#   modules while the phone is still on the noknok-setup AP (before /connect):
#     POST /roles/detect  — ask the customer to interact with a module type and
#                           return the UID of the one they touched (or timeout).
#     POST /roles/save    — persist a role_id -> UID mapping to noknok_roles.json.
#   A Conductor (from noknok.py) is created + enumerated lazily on the first
#   /roles/detect call and cached, so the ~3 s enumeration happens only once.
#   The handlers are transport-agnostic (no AP-specific logic) so they could be
#   served on home WiFi later unchanged. /connect and the provisioning flow are
#   unchanged — the app calls the role endpoints BEFORE /connect.
#
# v0.5 changes (Sam):
#   - log() now timestamps every line with monotonic uptime [  12.34], and
#     after a successful WiFi connect does a one-time NTP sync so lines also
#     carry wall-clock HH:MM:SS. NTP is wrapped in try/except — never crashes boot.
#   - Instrumented + hardened the normal (STA) boot download path so we can SEE
#     where it fails: explicit branch logging, script_url source logging, and
#     2-3 retries on the direct-boot WiFi join before falling back to AP.
#   - NOTE: NTP needs adafruit_ntp.mpy in /lib. If absent, logging still works
#     (uptime only) — wall-clock is simply skipped.
#
# Boot logic (summary; the full flow incl. OTA, crash recovery and factory
# reset is drawn in the architecture repo, flows/provisioning.md):
#   1. Credentials found (/data/wifi.json, legacy root wifi.json, else the
#      Store copy) -> join home WiFi (3 tries)
#        - Joined, no product.py yet -> download script_url, compile-check,
#          write /data/product.py atomically, reload
#        - Joined, product.py present -> module OTA pass if due, run product.py
#        - Join failed -> credentials are NEVER deleted (since 0.13): with
#          product.py present the product runs offline; without it the setup
#          AP is offered, credentials kept
#   2. No credentials -> AP provisioning:
#        - Start hotspot "noknok-setup-xxxx" (open network, xxxx = short id, DEV-260)
#        - Serve the setup form, the form routes (/connect, /roles/*)
#          and POST /rpc at 192.168.4.1 via adafruit_httpserver
#        - Captive-portal probe paths serve the setup page so the OS shows "Sign in"
#        - On /connect -> reply "Connected!" at once (before the join or any
#          save, DEV-100) -> stop AP -> try home WiFi -> on success save creds +
#          settings defaults and hard-reset (the download happens on the next
#          boot, step 1)
#        - On WiFi failure -> restart AP so the user can retry (the app is not
#          told, DEV-47)
#
# IMPORTANT (development): the CYW43 radio is NOT reset by a soft reboot
# (Ctrl+D / supervisor.reload). AP mode only works reliably after a full
# POWER CYCLE. Always unplug/replug the Pico when testing AP provisioning.
#
# Required libraries in /lib:
#   adafruit_httpserver/   (folder)
#   adafruit_requests.mpy
#   adafruit_connection_manager.mpy

# noknok FIRST, while the heap is still empty and unfragmented: compiling a
# large .py (noknok.py is ~190 KB of source) needs big contiguous blocks for the
# parse tree. Imported after the network libraries it hit a MemoryError at boot
# with 325 KB free (2 Oct 2026) — the brain never reached its WiFi. Shipping
# precompiled .mpy (tools/build_mpy.ps1, DEV-38) avoids the on-device compile.
import noknok as nk          # filesystem policy helpers (DEV-18) + settings.toml
import noknok_rpc as rpc     # Device Protocol v1: dispatcher + /rpc carrier (DEV-34)
import noknok_secret as sec   # WiFi password at rest + setup code (DEV-398)
import gc
import json
import os
import sys
import time
import supervisor
import microcontroller
try:
    # The status bar (the "Wi-Fi: ... | code.py" title line) is written through the
    # same blocking path as print(); a jammed console hung the brain there too
    # (DEV-172/178). Off for the whole run.
    supervisor.status_bar.console = False
except Exception:
    pass
import wifi
import socketpool
import ssl
import adafruit_requests
import adafruit_connection_manager
from adafruit_httpserver import Server, Request, Response, POST

CODE_VERSION = "0.144"
_vm_start = time.monotonic()    # DEV-418: runs on over a soft reload, starts at 0 after a hard reset

LOG_FILE    = nk.DATA_DIR + "/log.txt"        # bench only (marker), see below
EVENTS_KEY  = "events"     # audit history ([FW]/[CRASH]/[ROLE]/[RESET]...) lives in the
EVENTS_MAX  = 40           # Store (FRAM / nvm), never on the FAT — DEV-18. Last N lines.

# Wall-clock availability. The Pico 2W has no battery-backed RTC, so on every
# boot we only know uptime (time.monotonic). After a successful WiFi connect we
# try a one-time NTP sync; if it works, _rtc_synced flips True and log lines
# additionally carry HH:MM:SS. Until then (and if NTP fails) we log uptime only.
_rtc_synced = False
_rtc_synced_at = None   # DEV-296: time.monotonic() of the last good sync (seeds noknok_clock)

def _timestamp():
    """Build the log-line prefix.
    Always: monotonic uptime, e.g. '[  12.34]'.
    After NTP sync: also wall-clock, e.g. '[  12.34 14:03:09]'.
    Must never raise — logging has to survive any clock state."""
    try:
        up = time.monotonic()
        prefix = "[%8.2f" % up
        if _rtc_synced:
            try:
                t = time.localtime()
                prefix += " %02d:%02d:%02d" % (t.tm_hour, t.tm_min, t.tm_sec)
            except Exception:
                pass
        return prefix + "] "
    except Exception:
        return "[ ?.??] "

# Flash-write policy for the verbose log. CircuitPython's FAT filesystem is not
# journaled; a power cut during a write can corrupt it, and a corrupt filesystem
# means the customer's Pico needs a USB reflash (DEV-18). The verbose log used to
# append to flash on EVERY line — including "waiting for setup" every 5 s — which
# made it the single largest write load on the device. Now: every line goes to
# the serial console and a RAM ring; it reaches log.txt only if the bench has
# created the marker file below (and then also gets a ring flush on a crash, so
# the last lines before a failure survive a power cycle). The event history
# (rare, audit) lives in the Store, not in a file.
DEBUG_LOG_MARKER = "/debug_log"        # bench: `pico.py put` an empty file of this name
LOG_RING_LINES   = 80
LOG_RING_CHARS   = 120     # DEV-181: the RAM copy of a line is cut here (the console gets
                            # it whole). 80 full-length lines of ~280 B were ~22 KB of RAM.
_log_ring        = []
_log_total       = 0                   # DEV-356: lines ever added this boot (log.get pages by it)
_log_to_flash    = None                # decided on first log() call

def _flash_logging_enabled():
    global _log_to_flash
    if _log_to_flash is None:
        try:
            os.stat(DEBUG_LOG_MARKER)
            _log_to_flash = True
        except OSError:
            _log_to_flash = False
    return _log_to_flash

def log(msg):
    """Print to the serial console and keep the last LOG_RING_LINES lines in
    RAM. Appends to log.txt on the Pico only when the bench debug marker exists
    (see above). Every line is timestamped (uptime, plus wall-clock once NTP
    has synced)."""
    line = _timestamp() + str(msg)
    nk._print(line)                        # console output, never blocks (DEV-178)
    if not _ring_tee:                      # with the tee, nk._print has kept it already
        _ring_add(line)
    if _flash_logging_enabled():
        nk.append_line(LOG_FILE, line)         # bench only; best-effort

def _ring_add(line):
    """Keep one console line in RAM (cut, DEV-181)."""
    global _log_total
    _log_ring.append(line[:LOG_RING_CHARS])
    _log_total += 1
    if len(_log_ring) > LOG_RING_LINES:
        del _log_ring[0]

def _controls_on():
    """DEV-356: the app controls (factory reset, product switch, module search, console log).
    DEV-35: ON on a paired brain (only signed requests of a paired phone reach them on the home
    WiFi). An unpaired brain (set up before DEV-35, or by an older app) has an open /rpc, so
    there they stay OFF unless settings.toml says NOKNOK_APP_CONTROLS = 1 (bench)."""
    if _pair_paired():
        return True
    return str(nk.env("NOKNOK_APP_CONTROLS", "0")).strip() == "1"

def _pair():
    """noknok_pair (DEV-35), or None on a brain whose image lacks it (then /rpc stays open)."""
    try:
        import noknok_pair
        return noknok_pair
    except ImportError:
        return None

def _pair_paired():
    p = _pair()
    try:
        return bool(p and p.paired())
    except Exception:
        return False

def _in_setup():
    """Setup mode: the hotspot runs, or (DEV-324) setup mode with Bluetooth only. The hotspot
    beside a running product (DEV-418) is NOT setup mode: it only takes a new WiFi."""
    if _hotspot_up is not None:
        return True
    return bool(wifi.radio.ap_active) and not _rewifi_open()

_ring_tee = False

def _start_ring_tee():
    """Controls on: keep noknok.py's own console lines (module search, Store, resets) in the
    ring too, so log.get shows what the serial console shows. A product's plain print() is not
    in it. Text without a line end (tracebacks) is collected until the line is complete."""
    global _ring_tee
    if _ring_tee:
        return
    _ring_tee = True
    out = nk._print
    rest = [""]
    def _tee(*args, sep=" ", end="\n"):
        out(*args, sep=sep, end=end)
        try:
            parts = (rest[0] + sep.join([str(a) for a in args]) + end).split("\n")
            rest[0] = parts.pop()[-LOG_RING_CHARS:]     # a part line can never grow without end
            for p in parts:
                if p.strip():
                    _ring_add(p)
        except Exception:
            pass                           # output must never break the product
    nk._print = _tee

if _controls_on():
    _start_ring_tee()

def flush_log_ring(reason):
    """One-shot: write the RAM ring to log.txt. Used on a crash so the lines
    leading up to it survive the reload — one write, not one per line."""
    try:
        with nk.writable():
            with open(LOG_FILE, "a") as f:
                f.write("\n" + _timestamp() + "===== RING FLUSH (%s) =====\n" % reason)
                for line in _log_ring:
                    f.write(line + "\n")
    except Exception:
        pass

def event(msg):
    """Append a categorized line to the durable event/audit log.
    Separate from the verbose boot log.txt — this is the permanent record of
    significant events (firmware updates [FW], config changes [CFG], role
    assignments [ROLE], factory resets [RESET], ...), so a single module's
    history is easy to find. Best-effort; never raises."""
    line = _timestamp() + str(msg)
    nk._print(line)                        # never blocks (DEV-178)
    nk.store().append(EVENTS_KEY, line, EVENTS_MAX)   # Store, never the FAT (DEV-18)

def events():
    """The audit history, oldest first (what DEV-36 shows the customer)."""
    return list(nk.store().get(EVENTS_KEY) or [])

def _ntp_lookup():
    import noknok_ntp
    return noknok_ntp.Lookup(socketpool.SocketPool(wifi.radio), wifi.radio.ipv4_dns)

def _ntp_result(utc, look):
    """Set the RTC from a finished lookup (`utc` False = no time). Returns True when it is set."""
    global _rtc_synced, _rtc_synced_at
    sys.modules.pop("noknok_ntp", None)      # ADR-016: loaded only while it is used
    if not utc:
        log("[ntp] sync skipped (%s) — keeping the clock as it is" % (look.why if look else "no lookup"))
        return False
    import rtc
    rtc.RTC().datetime = time.localtime(utc)     # UTC; uptime gives relative timing
    _rtc_synced_at = time.monotonic()
    rpc.link_alive()                 # DEV-387
    nk.set_time_source("ntp")        # DEV-399: the date is valid on every brain
    if not _rtc_synced:
        log("[ntp] RTC synced (UTC) — wall-clock timestamps now enabled")
    _rtc_synced = True
    return True

def sync_time_ntp(timeout=6):
    """Internet time, waiting for it: only for the boot, while no product runs. Best-effort: at most
    `timeout` seconds, any failure keeps uptime-only logging. Returns True when the RTC is set."""
    if _rtc_synced:
        return True
    look, utc = None, None
    try:
        look = _ntp_lookup()
        end = time.monotonic() + timeout
        while utc is None and time.monotonic() < end:
            utc = look.step()
            time.sleep(0.02)
        look.close()
        return _ntp_result(utc, look)
    except Exception as e:
        log(f"[ntp] sync skipped ({e!r}) — keeping the clock as it is")
        return False

NTP_RETRY_S = 300       # a running product without the time: ask again this often while the WiFi is up
_ntp_job = None         # [lookup, [done, ...]] while one runs
_ntp_retry_at = None

def ntp_start(done, force=False):
    """DEV-465: internet time while a product runs. Returns at once; _service() does the steps and
    calls done(True / False) at the end. `force` asks again although the clock is set (noknok_clock)."""
    global _ntp_job
    if _rtc_synced and not force:
        done(True)
    elif _ntp_job is not None:
        _ntp_job[1].append(done)
    else:
        _ntp_job = [_ntp_lookup(), [done]]

def _ntp_tick():
    """One step of a running lookup, or the next one when its time has come. Never waits."""
    global _ntp_job, _ntp_retry_at
    if _ntp_job is None:
        if _ntp_retry_at is not None and time.monotonic() >= _ntp_retry_at:
            _ntp_retry_at = None
            if wifi.radio.connected:         # else _after_join() asks at the next join
                ntp_start(_after_ntp)
        return
    look, dones = _ntp_job
    utc = look.step()
    if utc is None:
        return
    _ntp_job = None
    ok = _ntp_result(utc, look)
    for done in dones:
        done(ok)

LOG_MAX_BYTES = 32000  # cap so the log can't fill the Pico flash (~32 KB)

def log_new_boot():
    """Append a boot separator to the log (history accumulates across boots).
    If the file has grown past LOG_MAX_BYTES, clear it first so it stays bounded.
    Only touches flash when flash logging is enabled (bench marker present)."""
    _ring_add(_timestamp() + "===== BOOT =====")
    if not _flash_logging_enabled():
        return
    try:
        nk.ensure_dir(LOG_FILE)
        with nk.writable():
            try:
                if os.stat(LOG_FILE)[6] > LOG_MAX_BYTES:   # index 6 = file size
                    with open(LOG_FILE, "w") as f:
                        f.write("(log trimmed — exceeded size cap)\n")
            except OSError:
                pass  # file doesn't exist yet
            with open(LOG_FILE, "a") as f:
                f.write("\n" + _timestamp() + "===== BOOT =====\n")
    except Exception:
        pass

# ── Constants ─────────────────────────────────────────────────────────────────

# DEV-260: the hotspot carries this brain's short id, the same 4 hex digits as its
# network name (noknok-a324 -> "noknok-setup-a324"), so with two brains in setup
# mode at once the phone, the customer and the bench scripts join the right one.
# Older brains still broadcast plain "noknok-setup"; the app accepts both.
AP_SSID_PREFIX = "noknok-setup"
AP_SSID     = AP_SSID_PREFIX + "-" + rpc.device_name()[len("noknok-"):]

_code = False                    # DEV-398: the setup code, read once per start (False = not read yet)

def _setup_code():
    """This brain's setup code or None: hotspot password (WPA2) and Bluetooth code."""
    global _code
    if _code is False:
        _code = sec.setup_code(nk.env, nk.store(), event)
    return _code

# Field-written files live in /data (DEV-18): their directory entries share a
# block with each other, not with code.py / noknok.py / lib. Brains provisioned
# before /data existed still have them in the root — read as a fallback, never
# migrated (a migration would be one more setup-class write for no gain).
WIFI_CREDENTIALS_FILE = nk.DATA_DIR + "/wifi.json"
PRODUCT_SCRIPT_FILE   = nk.DATA_DIR + "/product.py"
_LEGACY_WIFI_FILE     = "wifi.json"
_LEGACY_PRODUCT_FILE  = "product.py"
WIFI_STORE_KEY        = "wifi"       # recovery copy in the Store (FRAM / nvm)
SWITCH_STORE_KEY      = "switch"     # pending product switch {"script_url"} (DEV-34)
PRODUCT_SLOT_KEY      = "pslot"      # DEV-120: active product slot {"n", "src", "fp"} (noknok_install)
WIFI_TIMEOUT_S        = 15

# Shared state: the /connect handler fills this, the main loop acts on it.
pending = {"ssid": None, "password": None, "script_url": None, "manifest_url": None,
           "module_firmware": None, "product_id": None, "config_defaults": None,
           "ready": False}

# ── Role assignment: lazily-created, cached Conductor ───────────────────────────
# ── Pin configuration report (DEV-74) ──────────────────────────────────────────
# No GPIO is hard-coded: settings.toml is the only source of the I2C bus A/B and
# USB host pins (noknok.pin_config(), with a last-known-good copy in the Store).
# When it cannot give them, the brain says so everywhere it can: the console, a
# [CFG] event in the history the app reads (written only when the problem is
# new or changed, so no Store write per boot), the Pico's own LED (no module can
# signal it - they sit on the missing bus) and the `config` block of hello.
PIN_PROBLEMS_KEY = "pins_problems"
BUS_PROBLEMS_KEY = "bus_problems"
_bus_problems = []          # buses that are configured but did not come up, this boot

def _note_problems(key, problems):
    """[CFG] events for a problem list that differs from the last one recorded
    under `key` in the Store; one Store write per change, none per boot."""
    try:
        st = nk.store()
        before = st.get(key) or []
        if problems == before:
            return
        for p in problems:
            if p not in before:
                event("[CFG] " + p)
        if before and not problems:
            event("[CFG] resolved: " + "; ".join(before))
        if problems:
            st.set(key, problems)
        else:
            st.delete(key)
    except Exception as e:
        log(f"[cfg] could not record the problem ({e!r})")

def _blink_onboard_led():
    """A problem at start-up on the brain's own LED: the family's fast "fault" blink for 1.4 s
    (noknok_signal, DEV-390). Works when no module can be reached. Best-effort."""
    try:
        import noknok_signal
        noknok_signal.burst()
    except Exception as e:
        log(f"[cfg] onboard LED unavailable ({e!r})")

def _report_pin_config():
    """Log the pins in use and report every problem pin_config() found."""
    try:
        cfg = nk.pin_config()
    except Exception as e:
        log(f"[cfg] pin check failed: {e!r}")
        return
    log("[cfg] pins (%s): %s" % (cfg.get("source"), nk._pins_text(cfg)))
    problems = list(cfg.get("problems") or [])
    for p in problems:
        log("[cfg] PROBLEM: " + p)
    _note_problems(PIN_PROBLEMS_KEY, problems)
    if problems:
        _blink_onboard_led()

def _report_bus_problems(c):
    """A configured bus that did not come up (no pull-ups, both buses on one
    I2C peripheral): same treatment as a pin problem."""
    global _bus_problems
    _bus_problems = list(getattr(c, "bus_problems", None) or [])
    for p in _bus_problems:
        log("[cfg] PROBLEM: " + p)
    _note_problems(BUS_PROBLEMS_KEY, _bus_problems)

def _config_status():
    """The `config` block of hello: pins in use, where they came from, problems."""
    try:
        cfg = nk.pin_config()
    except Exception as e:
        return {"error": repr(e)}
    return {"pins": {g: (list(cfg[g]) if cfg.get(g) else None)
                     for g in ("i2c_a", "i2c_b", "usb")},
            "source": cfg.get("source"),
            "problems": list(cfg.get("problems") or []) + list(_bus_problems)}

def _board_info():
    """DEV-320: the board profile summary for `hello` (None without noknok_board)."""
    return nk._board.summary() if nk._board is not None else None

def _board_line():
    return nk._board.describe() if nk._board is not None else "unknown (no noknok_board)"

def _capabilities():
    """DEV-268: what this brain can drive, so the app (and provision below) only installs
    products that fit, instead of a board name in the manifest. "i2c" always (missing bus A
    pins show up in config.problems); "i2c_b" when bus B pins are set; "usb_host" when the
    USB host pins are set AND the board profile has a USB host backend (DEV-320: PIO on the
    Pico 2 W, native on our ESP32-S3 image; None on a build without usb_host)."""
    caps = ["i2c"]
    try:
        cfg = nk.pin_config()
    except Exception:
        return caps + ["files"]
    if cfg.get("i2c_b"):
        caps.append("i2c_b")
    if cfg.get("usb"):
        if nk._board is not None:                # DEV-320: the profile knows the backend
            if nk._board.profile()["usb_host"]:
                caps.append("usb_host")
        else:
            try:
                import usb_host      # noqa: F401 - only asks whether the build has it
                caps.append("usb_host")
            except ImportError:
                pass
    caps.append("files")     # DEV-120: installs every manifest files[] entry (manifest_url)
    return caps

def _missing_caps(requires):
    """DEV-268: the capabilities in `requires` (from the app, the product's manifest) that
    this brain lacks. Anything not a list (an older app sends nothing) = no check."""
    if not isinstance(requires, list):
        return []
    have = _capabilities()
    return [str(c) for c in requires if str(c) not in have]

# The role endpoints need a Conductor to talk to the I2C modules. Enumeration
# takes a few seconds, so we create + enumerate it once on first use and reuse it.
_conductor = None

def get_conductor(rescue_get_image=None, own_search=False):
    """Return a cached, enumerated Conductor, creating it on first use.
    The Conductor (noknok.py) self-configures its own I2C bus on the noknok
    standard pins, so no pins are passed here. Uses enumerate_all() (I2C + USB)
    rather than enumerate() so USB-only products (e.g. the desk lamp's USB LEDs
    module) are actually found for role detection AND firmware checks — with
    I2C-only, a USB module's firmware_report() entry never existed, so its OTA
    was silently skipped. enumerate_usb() no-ops cleanly if there's no USB host
    support on the build, so this is a no-op cost for I2C-only products. Returns
    None if noknok.py is missing or the I2C bus can't be brought up — callers
    degrade gracefully.

    `rescue_get_image(entry) -> bytes`, when given, enables the DEV-31 parked-
    module rescue below. It is optional because only the post-WiFi boot path can
    actually fetch an image; the AP-time role endpoints call this with no network
    to GitHub and simply skip the rescue."""
    global _conductor
    if _search == "searching" and not own_search:
        return None                         # DEV-398: asked from inside the setup search
    if _conductor is None:
        try:
            from noknok import Conductor
            log("[roles] Creating Conductor + enumerating modules (first use)...")
            c = Conductor()                 # pins from settings.toml (DEV-74), 100 kHz
            _report_bus_problems(c)
            if rescue_get_image is not None:
                _rescue_parked(c, rescue_get_image)
            found = c.enumerate_all()       # ~3 s — discovers I2C + USB modules
            log(f"[roles] Enumeration done — {found} module(s) found")
            if rescue_get_image is not None:
                _usb_fw(c)                  # DEV-133: pending USB updates + USB rescue
            _conductor = c
        except Exception as e:
            log(f"[roles] Conductor init failed: {e}")
            return None
    return _conductor


def _rescue_parked(c, get_image):
    """DEV-31 hardening D — recover a module stuck in its bootloader at 0x7E.

    Must run BEFORE enumerate(): a parked module never answers the enumeration
    sweep, so if we skip this nothing downstream can see it and the module looks
    simply absent. Two things park one — an update that lost power part-way, or
    stage-1 refusing an app that crashed three times running (error 7).

    Best-effort by design: a module we cannot identify is logged for a human and
    the boot continues. Never let this stop a product from starting."""
    try:
        res = c.rescue_parked_module(get_image, logfn=log)
    except Exception as e:
        log(f"[rescue] check failed (ignored): {e!r}")
        return
    if not res:
        return                                  # nothing parked — the normal case
    event(f"[RESCUE] uid={res.get('uid')} type={res.get('type')} "
          f"reason={res.get('reason')} action={res.get('action')} "
          f"detail={res.get('detail')}")
    if res.get("type") == "picohub" and res.get("action") == "reflashed":
        _need_hard_reset_for_usb("the PicoHub power manager was rescued (J2 was off)")
    if res.get("action") != "reflashed":
        # Report it loudly (DEV-97): the product starts a module short, so say
        # so plainly in the log, in the event history the app reads (above),
        # and with the buzzer/LED alert. Retried on every later boot.
        log(f"[rescue] MODULE STILL PARKED: type={res.get('type')} uid={res.get('uid')} "
            f"({res.get('detail')}) - if the product needs it, it does not start; "
            f"retried on the next boot")
        _field_alerts.append("rescue %s %s" % (res.get("action"), res.get("uid")))
        global _parked_module
        _parked_module = res             # DEV-389: noknok_fit halts if the product needs it
        _stuck_modules.append(res)


# ── USB modules: everything around a hard reset (DEV-133 / DEV-134) ────────────
# This host session will not see a USB module come back once it re-enumerated
# or lost VBUS (DEV-45). A hard reset gives a fresh host (the cold-boot reload in
# main() runs before any USB host exists), which always finds it. So every step
# that makes a USB module re-enumerate only asks for a hard reset here, and
# main() does it before the product starts instead of the DEV-132 soft reload.
_hard_reset_why = None

def _usb_configured():
    try:
        return nk.pins("usb") is not None
    except Exception:
        return False

def _need_hard_reset_for_usb(why):
    """Ask main() for a hard reset before the product - only if this brain has a
    USB host at all (an I2C-only brain loses nothing to a soft reload)."""
    global _hard_reset_why
    if _usb_configured() and _hard_reset_why is None:
        _hard_reset_why = why
        log(f"[usb] hard reset before the product: {why}")

def _hub_bl_visit(mf_key):
    """Call BEFORE anything that puts a module into its bootloader. For the PicoHub
    that switches J2 off, and a USB module there stays invisible until a hard reset
    (DEV-305). Asked up front, so a read that fails half-way is covered too."""
    if mf_key == "picohub":
        _need_hard_reset_for_usb("the PicoHub went into its bootloader (J2 was off)")

def _cached_usb_image(entry):
    """Image for a USB module from the on-device cache (size/crc32-checked). USB
    images carry no flash layout (the V203 bootloader has one fixed layout).
    Hands the version back so usb_fw_pass() can check it one boot later."""
    image, meta = _cache_open(entry["type"])       # page by page, not one block (DEV-209)
    entry["version"] = meta.get("version")
    log(f"[usb] using cached {entry['type']} {meta.get('version')} ({len(image)} B)")
    return image

def _cached_usb_stage1(layout, version):
    """Stage-1 image for a USB bootloader visit (DEV-298): the cache slot of that
    layout, only if it holds exactly the version the visit was scheduled for
    (size/crc32-checked). Anything else raises: the stage-1 is never guessed."""
    image, meta = _cache_read(_s1_slot(layout))
    if meta.get("version") != version or meta.get("layout") != layout:
        raise ValueError("cache holds stage-1 %s (layout %s), visit wants %s (layout %s)"
                         % (meta.get("version"), meta.get("layout"), version, layout))
    log(f"[usb] using cached stage-1 {version} (layout {layout}, {len(image)} B)")
    return image

def _usb_fw(c):
    """Conductor.usb_fw_pass() with the cache as image source, results to the
    event log, problems to the customer alert, a hard reset when it moved a
    module. Best-effort: never stops the boot."""
    try:
        results = c.usb_fw_pass(_cached_usb_image, logfn=log,
                                get_stage1=_cached_usb_stage1)
    except Exception as e:
        log(f"[usb] firmware pass failed (ignored): {e!r}")
        return
    for r in results:
        event(f"[USBFW] {r.get('type')} uid={r.get('uid')} action={r.get('action')} "
              f"detail={r.get('detail')}")
        if r.get("action") in ("failed", "gave_up", "unknown", "stage1_failed"):
            _field_alerts.append("usb %s %s" % (r.get("action"), r.get("uid")))
            if r["action"] != "stage1_failed":       # then its firmware runs
                _stuck_modules.append(r)
    if getattr(c, "usb_needs_reset", False):
        _need_hard_reset_for_usb("a USB module was flashed or asked into its bootloader")

def _hard_reset_if_needed():
    """Hard reset if a USB step asked for one. After an online pass the nvm[5]
    marker is set first, so the run after the reset skips the pass (DEV-132)."""
    if _hard_reset_why is None:
        return
    if _ota_went_online or _tls_run:
        try:
            microcontroller.nvm[POST_OTA_NVM_INDEX] = POST_OTA_MAGIC
        except Exception:
            pass
    _release_conductor()
    event(f"[BOOT] hard reset before the product: {_hard_reset_why}")
    time.sleep(0.5)
    nk.hard_reset()                      # radio off first (DEV-172)

def _rescue_from_cache(why):
    """Parked-module rescue with the on-device cache as the only image source.
    Every connected boot that does NOT reach the online OTA pass calls this, so
    no WiFi boot ever skips the rescue (DEV-97). Before 0.20 the due-boot early
    returns below (no module_firmware, HTTPS setup failed, nothing resolved)
    ran no rescue at all: a parked module stayed parked, silently. No network,
    no filesystem write: one I2C read when nothing is parked."""
    log(f"[fw] {why} — rescue from cache only")
    get_conductor(rescue_get_image=_cached_image)

# ── HTML pages ─────────────────────────────────────────────────────────────────

HTML_SETUP = """\
<!DOCTYPE html><html><head>
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>noknok setup</title>
<style>
body{font-family:sans-serif;max-width:360px;margin:48px auto;padding:24px;color:#222}
</style></head><body>
<h1>noknok setup</h1>
<p>Open the noknok app to set up this device: choose a product there and follow the steps.</p>
</body></html>"""

HTML_SUCCESS = """\
<!DOCTYPE html><html><head>
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>noknok setup</title>
<style>body{font-family:sans-serif;max-width:360px;margin:48px auto;padding:24px;color:#222}
h1{color:#00aa44}</style></head><body>
<h1>Connecting...</h1>
<p>Your noknok device is now trying your network. If it works, it downloads its
software and starts on its own.</p>
<p>If the network "%s" appears again within a minute, the connection did
not work (usually a wrong password): join it again and retry.</p>
</body></html>"""

# ── Filesystem helpers ─────────────────────────────────────────────────────────

def load_wifi_credentials():
    """Saved {"ssid", "password", "script_url", "module_firmware"} or None.
    Three homes, first intact one wins: /data/wifi.json, the legacy root
    wifi.json, and the Store copy (FRAM: power-safe; nvm: usually there).
    If only the Store copy survived a bad power cut, the file is rewritten
    from it so the next boot is normal — a setup-class write, once.
    DEV-398: saved with the password encrypted (noknok_secret), returned readable. A plain
    one (older brain software) is converted here.
    DEV-457: the file also holds a copy of the paired phones, see _pair_back()."""
    global _seal_tried, _legacy_checked
    if not _legacy_checked:                  # a power cut between saving and the delete below
        _legacy_checked = True
        new = nk.read_json(WIFI_CREDENTIALS_FILE)
        if isinstance(new, dict) and new.get("ssid") and nk.read_json(_LEGACY_WIFI_FILE):
            nk.remove(_LEGACY_WIFI_FILE)
    _pair_back()
    for path in (WIFI_CREDENTIALS_FILE, _LEGACY_WIFI_FILE, None):
        saved = nk.read_json(path) if path else nk.store().get(WIFI_STORE_KEY)
        if not isinstance(saved, dict) or not saved.get("ssid"):
            continue
        saved = dict(saved)
        saved.pop(PAIR_FIELD, None)          # stays in the file, see _pair_back()
        creds = sec.opened(saved)
        if creds is None:
            log("[storage] saved WiFi password is damaged or from another brain - not used")
            continue
        if sec.is_plain(saved):
            if not _seal_tried:              # once per start: a read-only drive refuses every time
                _seal_tried = True
                _save_sealed(creds)
        elif path is None:
            log("[storage] wifi.json missing — restored from the Store copy")
            _write_creds(saved)
        else:                                # DEV-196: back-fill a missing copy (no-op if equal)
            _store_creds(saved)
        return creds
    return None

_seal_tried = _legacy_checked = _pair_checked = False

# DEV-457: the paired phones live in the Store, and on a Pico a power cut during any save empties the
# whole Store. So wifi.json carries a second copy, encrypted like the password. In the SAME file on
# purpose: the WiFi data and the phones then stay together or go together (a factory reset deletes the
# file), and a brain that is back on the WiFi always knows its phones. The Store wins when both exist.
PAIR_STORE_KEY = "pair"                      # = noknok_pair.STORE_KEY
PAIR_FIELD     = "phones"                    # in wifi.json only, never in the Store's WiFi copy

def _open_phones(sealed):
    """The paired phones from the file's copy, or None (no copy, damaged, from another brain)."""
    if not sealed:
        return None
    try:
        rec = json.loads(sec.unseal(sealed))
        return rec if isinstance(rec, dict) and rec.get("p") else None
    except (ValueError, TypeError):
        return None

def _write_creds(saved):
    """wifi.json: the WiFi data plus the phones the Store has now."""
    out = dict(saved)
    out.pop(PAIR_FIELD, None)
    rec = nk.store().get(PAIR_STORE_KEY)
    if rec:
        out[PAIR_FIELD] = sec.seal(json.dumps(rec))
    if not nk.write_json_atomic(WIFI_CREDENTIALS_FILE, out):
        return False
    nk.remove(_LEGACY_WIFI_FILE)             # it may still hold the password in plain text
    return True

def _pair_back():
    """Once per start, before anything asks "is this brain paired?" and before any other write:
    phones only in wifi.json = the Store was lost, put them back; phones only (or newer) in the Store
    = a brain set up before DEV-457, make the copy. File first, then the Store may be written: a
    power cut in either write leaves the other copy."""
    global _pair_checked
    if _pair_checked:
        return
    _pair_checked = True
    saved = nk.read_json(WIFI_CREDENTIALS_FILE) or nk.read_json(_LEGACY_WIFI_FILE)
    if not isinstance(saved, dict) or not saved.get("ssid"):
        return
    phones = _open_phones(saved.get(PAIR_FIELD))
    now = nk.store().get(PAIR_STORE_KEY)
    if now:
        if now != phones:
            _write_creds(saved)              # refused (drive read-only): again at the next start
    elif phones:
        nk.store().set(PAIR_STORE_KEY, phones)   # refused by the flash: valid until the next start
        event("[PAIR] the saved phones were lost - restored from wifi.json (%d)" % len(phones["p"]))

def _pair_saved():
    """A phone was paired (setup mode). A brain that already has WiFi data gets the copy now, a new
    one with its first save_wifi_credentials()."""
    saved = nk.read_json(WIFI_CREDENTIALS_FILE)
    if isinstance(saved, dict) and saved.get("ssid"):
        _write_creds(saved)

def _store_creds(saved):
    """The Store copy. Replacing a plain one also clears what is left of it behind the record."""
    st = nk.store()
    was_plain = sec.is_plain(st.get(WIFI_STORE_KEY))
    ok = st.set(WIFI_STORE_KEY, saved)
    if ok and was_plain and hasattr(st, "scrub"):
        st.scrub()
    return ok

def _save_sealed(creds):
    """Save with the password encrypted: Store copy first, then the file. A power cut in between
    leaves one plain and one encrypted copy, both readable; the next start finishes."""
    st = nk.store().get(WIFI_STORE_KEY)
    # An encrypted copy of the same data is used again: no new write at every start of a brain
    # whose drive is read-only.
    same = isinstance(st, dict) and not sec.is_plain(st) and sec.opened(st) == creds
    saved = st if same else sec.sealed(creds)
    in_store = _store_creds(saved)
    return in_store, _write_creds(saved)

def save_wifi_credentials(ssid, password, script_url=None, module_firmware=None,
                          product_id=None, manifest_url=None):
    """Store copy first (power-safe on FRAM), then the file (atomic write into
    /data). Returns False only when NEITHER took it — e.g. the CIRCUITPY drive
    is visible to a PC (settings.toml NOKNOK_USB_DRIVE = 1) and there is no
    FRAM; the caller must not pretend provisioning worked.
    product_id (the manifest id, optional — older apps don't send it) rides
    along so the app can identify the installed product later (DEV-34)."""
    creds = {"ssid": ssid, "password": password, "script_url": script_url,
             "module_firmware": module_firmware, "product_id": product_id}
    if manifest_url:                         # DEV-120: the product installs from its manifest
        creds["manifest_url"] = manifest_url
    in_store, in_file = _save_sealed(creds)      # DEV-398: password encrypted
    log("[storage] credentials saved (store=%s file=%s)" % (in_store, in_file)
        if (in_store or in_file) else
        "[storage] CANNOT save credentials — filesystem read-only and no Store "
        "(drive visible to a PC? set NOKNOK_USB_DRIVE = 0 in settings.toml)")
    return in_store or in_file

def _url_decode(s):
    """Percent-decode an application/x-www-form-urlencoded value.
    '+' -> space, %XX -> byte. Robust: leaves malformed sequences as-is."""
    if not s:
        return s
    s = s.replace("+", " ")
    out = bytearray()
    i, n = 0, len(s)
    while i < n:
        c = s[i]
        if c == "%" and i + 2 < n:
            try:
                out.append(int(s[i + 1:i + 3], 16))
                i += 3
                continue
            except ValueError:
                pass
        out.append(ord(c))
        i += 1
    try:
        return out.decode("utf-8")
    except Exception:
        return out.decode("latin-1")

def product_script_path(creds=None):
    """Where the product script is. DEV-120: a product set up with a manifest_url runs from
    its slot (/data/p0 or /data/p1, Store "pslot"), and only if that slot holds THIS product
    (a slot of another product is never run). Else /data/product.py, or the legacy root
    product.py on a brain provisioned before /data existed. None if absent."""
    if creds is None:
        creds = load_wifi_credentials() or {}
    murl = creds.get("manifest_url")
    if murl:
        rec = nk.store().get(PRODUCT_SLOT_KEY) or _slot_back(murl)
        if isinstance(rec, dict) and rec.get("n") in (0, 1) and rec.get("src") == murl:
            path = "%s/p%d/product.py" % (nk.DATA_DIR, rec["n"])
            if _slot_damaged(rec):
                return None
            try:
                os.stat(path)
                return path
            except OSError:
                pass
        return None
    for path in (PRODUCT_SCRIPT_FILE, _LEGACY_PRODUCT_FILE):
        try:
            os.stat(path)
            return path
        except OSError:
            pass
    return None

def _ask_install(name, *args):
    """Call one function of noknok_install without keeping the module in memory."""
    loaded = "noknok_install" in sys.modules
    import noknok_install as ni
    try:
        return getattr(ni, name)(*args)
    finally:
        if not loaded:
            sys.modules.pop("noknok_install", None)

_slot_asked = None                   # DEV-473: the product this start already looked for on the drive

def _slot_back(murl):
    """DEV-473: a product is set up, but the Store does not know its folder: a power cut during a save
    emptied the Store (Pico). The folder itself says what was installed in it; put that back, so the
    product runs without internet. None on a new brain, or when a file is damaged (then: download)."""
    global _slot_asked
    if _slot_asked == murl:
        return None
    _slot_asked = murl
    rec = _ask_install("kept", murl)
    if rec:
        nk.store().set(PRODUCT_SLOT_KEY, rec)    # refused by the flash: valid until the next start
        event("[CFG] the record of the installed product was lost - restored from the drive")
    return rec

_slot_seen = None                    # DEV-437: (slot, checksum, damaged) of this start's check

def _slot_damaged(rec):
    """DEV-437: True when the installed product files changed on the drive. CircuitPython rewrites
    4 KB at a time, so a power cut during any write can damage files next to it. The product then
    counts as missing and the brain downloads it again. Only where the brain software itself is in
    the image, and not while a PC can edit the files (drive visible, or NOKNOK_SLOT_CHECK = 0)."""
    global _slot_seen
    key = (rec["n"], str(rec.get("crc") or ""))
    if _slot_seen is None or _slot_seen[:2] != key:
        why = None
        if key[1] and nk.own_image() and not nk.usb_drive_visible() and str(nk.env("NOKNOK_SLOT_CHECK", "1")).strip() != "0":
            why = _ask_install("damaged", rec)
        _slot_seen = key + (why is not None,)
        if why:
            log("[boot] product: %s - it is downloaded again" % why)
    return _slot_seen[2]

def product_script_exists():
    return product_script_path() is not None

# ── WiFi ──────────────────────────────────────────────────────────────────────

def connect_wifi(ssid, password):
    """Join a WiFi network. Returns True on success.

    gc.collect() first — NOT optional. Bench-proven 17 Sep 2026 (CircuitPython
    10.3.0, Pico 2 W): right after a cold boot the compile of code.py +
    noknok.py leaves the heap full of uncollected garbage (~180 KB free,
    fragmented), the WiFi driver's allocation fails silently and every join
    times out with "Unknown failure 1" — retries, radio power-cycling and
    waiting do not help because nothing allocates while a join waits, so the
    automatic GC never runs. One collect (→ ~360 KB free) and the join takes
    3.6 s. Without this every power-on of a shipped brain came up offline."""
    import gc
    gc.collect()
    log(f"[wifi] Connecting to '{ssid}'...")
    global _wifi_error
    _wifi_error = None
    try:
        rpc.fresh_join(ssid, password)       # DEV-418: a corrected password on the ESP32-S3
        for lease in range(1, ROGUE_LEASE_TRIES + 1):
            _join_holding(ssid, password)
            log(f"[wifi] Connected — IP: {wifi.radio.ipv4_address}")
            _log_link()
            if not _rogue_lease():
                break
            # DEV-113: a 192.168.4.x address with gateway 192.168.4.1 is a lease
            # from a noknok/CircuitPython setup hotspot whose DHCP server also
            # answers on its home-WiFi side: no internet, no DNS, unreachable.
            log("[wifi] address came from a setup hotspot's DHCP server on this "
                f"network (another brain in setup?) — rejoining ({lease}/{ROGUE_LEASE_TRIES})")
            if lease == ROGUE_LEASE_TRIES:
                event("[WIFI] got a 192.168.4.x address from a setup hotspot on the "
                      "home network: no internet until that device leaves setup")
                break
            wifi.radio.stop_station()
            time.sleep(2)
        return True
    except Exception as e:
        _wifi_error = "%s: %s" % (type(e).__name__, e)
        log(f"[wifi] Failed: {e}")
        return False

_wifi_error = None          # text of the last failed join (connect_wifi)
JOIN_QUIET_S = 1.5          # DEV-490: no join before this age of the VM (Pico)
JOIN_HOLD_S  = 0.3          # ... and how long a new link is watched
JOIN_LOST    = 2            # joins again when the link was lost at once

def _join_holding(ssid, password):
    """radio.connect(), and the link must still be there a moment later. DEV-490, bench 31 Dec 2026, Pico 2 W:
    a soft reload leaves the WiFi, and the radio reports that about 1 s late. A join made in that time says
    "connected" and is gone 5 to 60 ms later (5 of 9), or times out; it does not come back by itself, so every
    download of that start failed ("no DNS server", OSError 118). Raises like connect()."""
    pico = _is_pico()
    if pico:
        time.sleep(max(0, _vm_start + JOIN_QUIET_S - time.monotonic()))
    for again in range(JOIN_LOST + 1):
        wifi.radio.connect(ssid, password, timeout=WIFI_TIMEOUT_S)
        if not pico:
            return
        end = time.monotonic() + JOIN_HOLD_S
        while wifi.radio.connected:
            if time.monotonic() >= end:
                return
            time.sleep(0.02)
        log("[wifi] the link was lost right after the join")
    raise ConnectionError("link lost right after the join")

ROGUE_LEASE_TRIES = 3       # joins in a row before a setup-hotspot lease is accepted

def _log_link():
    """DEV-113: which access point and DHCP answer did this join get?
    wifi.radio.ap_info raises NotImplementedError on the Pico 2 W (CircuitPython
    10.3.1, bench 23 Oct), so the AP part is optional; gateway + DNS always."""
    try:
        line = f"[wifi] gateway {wifi.radio.ipv4_gateway}  DNS {wifi.radio.ipv4_dns}"
    except Exception as e:
        line = f"[wifi] gateway/DNS unavailable ({e!r})"
    try:
        ap = wifi.radio.ap_info
        if ap:
            line += "  AP %s ch %s rssi %s" % (
                ":".join("%02X" % b for b in ap.bssid), ap.channel, ap.rssi)
    except Exception:
        pass                                  # not on this port
    log(line)

def _rogue_lease():
    """True when the station got its address from a setup hotspot's DHCP server
    (CircuitPython/MicroPython dhcpserver: 192.168.4.16.., gateway = itself)."""
    try:
        ip, gw = str(wifi.radio.ipv4_address), str(wifi.radio.ipv4_gateway)
        return (ip.startswith("192.168.4.") and gw == "192.168.4.1"
                and not wifi.radio.ap_active)
    except Exception:
        return False

def _stop_ap():
    """Stop the setup hotspot AND its DHCP server. DEV-113: CircuitPython's
    hotspot DHCP server listens on every interface; if it outlives the hotspot,
    the brain hands 192.168.4.x addresses to devices on the home network.
    DEV-453: Pico only. On the ESP32-S3 the server ends with the hotspot by itself, and one stopped by hand stays
    off: the next hotspot of this start gave the phone no address."""
    wifi.radio.stop_ap()
    stop = getattr(wifi.radio, "stop_dhcp_ap", None)
    if stop is not None and _is_pico():
        try:
            stop()
        except Exception as e:
            log(f"[ap] stop_dhcp_ap: {e!r}")

def _leave_failed_wifi():
    """DEV-489: before the hotspot comes back after a failed join. A join goes on in the radio after connect() gave
    up, and hotspot and WiFi share one radio: the hotspot moved to the router's channel (20 dB weaker on the bench)
    and answered after up to 20 s or not at all. Pico only: the ESP32-S3 needs its station for the next join."""
    if _is_pico():
        try:
            wifi.radio.stop_station()
        except Exception as e:
            log(f"[wifi] leaving the network: {e!r}")

def _join_reason(err):
    """Classify a CircuitPython join error for the app (DEV-100): 'auth' (wrong
    password), 'not_found' (no such network in range), 'timeout' or 'other'."""
    e = (err or "").lower()
    if "auth" in e or "password" in e:
        return "auth"
    if "no network" in e or "not found" in e:
        return "not_found"
    if "timeout" in e or "timed out" in e or e.endswith("unknown failure 1"):
        # DEV-411: "Unknown failure 1" = CircuitPython's join deadline ran out
        # (WIFI_RADIO_ERROR_UNSPECIFIED). The Pico 2 W radio reports a wrong
        # password this way: it never says "Authentication failure".
        return "timeout"
    return "other"

# DEV-411: weakest signal (dBm) at which a join that only times out is taken as
# a wrong password. Below it, a weak link is as likely as a typo.
AUTH_GUESS_RSSI = -75

JOIN_AGAIN = 5              # DEV-454: more joins without a product, before the hotspot opens

def _join_again(creds):
    """DEV-454: no product to run and the first joins failed. At a weak signal every third join fails
    ("Unknown failure 205", 35 starts at -70 dBm), so three in a row happen while the WiFi is there, and the
    hotspot then costs the customer 5 minutes. So look (the scan the hotspot needs anyway) and, if the saved
    network is in range, try on. A wrong password (auth; on the Pico only time-outs, DEV-411) goes to the
    hotspot at once. True = joined."""
    def no_use():
        return _join_reason(_wifi_error) in ("auth", "timeout")
    if no_use():
        return False
    _scan_before_ap()
    if not any(n["ssid"] == creds["ssid"] for n in _scan_cache or ()):
        return False
    for attempt in range(1, JOIN_AGAIN + 1):
        log(f"[boot] the saved WiFi is in range - join attempt {attempt}/{JOIN_AGAIN} before the hotspot")
        if connect_wifi(creds["ssid"], creds["password"]):
            return True
        if no_use():
            break
        if attempt < JOIN_AGAIN:
            time.sleep(3)
    return False

def _timeout_means_auth(ssid, reasons):
    """DEV-411: True when every join attempt timed out on a network the boot
    scan saw with a good signal. On the Pico 2 W that is how a wrong password
    shows (the ESP32-S3 says "Authentication failure" itself). A network the
    scan did not see (hidden, forced) or a weak one keeps the reason timeout."""
    if not reasons or any(r != "timeout" for r in reasons):
        return False
    for n in _scan_cache or ():
        if n.get("ssid") == ssid:
            return n.get("rssi", -127) >= AUTH_GUESS_RSSI
    return False

# ── Product install ────────────────────────────────────────────────────────────

def _session():
    pool    = adafruit_connection_manager.get_radio_socketpool(wifi.radio)
    context = adafruit_connection_manager.get_radio_ssl_context(wifi.radio)
    return adafruit_requests.Session(pool, context), pool

_install_why = ("", None, None)          # DEV-396: (text, code, need) of the last failed install
_last_install = None                     # DEV-396: {"ok", "reason", "attempts"} for hello.setup

def _set_install_why(e, need=None, code=None):
    """With a code the product is refused: trying again does not help. Without one it may be a
    network fault (also "manifest HTTP 503", or a login page instead of the manifest)."""
    global _install_why
    _install_why = (str(e), getattr(e, "code", None) or code, need)

def _read_manifest(ni, session, manifest_url, approve=None, limit=None):
    """The product manifest; None = not reachable, False = refused (both logged). Retries network
    errors, not refusals."""
    for attempt in range(1, 4):
        try:
            gc.collect()
            return ni.fetch_manifest(session, manifest_url, approve=approve)
        except ni.InstallError as e:
            log(f"[install] manifest refused: {e}")
            event(f"[CFG] install REFUSED - {e}")
            _set_install_why(e)
            return False
        except Exception as e:
            log(f"[install] manifest attempt {attempt}: {e!r}")
            if ni.late(limit):           # DEV-396
                break
            time.sleep(2)
    return None

def install_product(manifest_url, approve=None):
    """DEV-120: install the product. Every files[] entry of the manifest goes into the free
    slot and the slot flips only when all required files are in and checked against the
    manifest's size and sha256 (noknok_install). DEV-365: there is no other way in; a product
    known only by its script_url cannot be checked and is not installed. True on success.
    `approve`: sha256 of an unsigned manifest approved for this install only (DEV-397)."""
    _free_tls_room()                     # DEV-331: TLS / install get the block
    if not manifest_url:
        event("[CFG] install REFUSED - no manifest_url (set the product up again with the app)")
        _set_install_why("the product was set up without a manifest", code="no_manifest")
        return False
    import noknok_install as ni          # setup / switch boots only
    log(f"[install] manifest {manifest_url}")
    limit = ni.deadline()                # DEV-396
    time.sleep(2)                        # let DNS settle after the join
    session, _pool = _session()
    _set_install_why("manifest unavailable")
    m = _read_manifest(ni, session, manifest_url, approve, limit)
    if m is None:
        event("[CFG] %s install FAILED - manifest unavailable" % _download_code())
        return False
    if m is False:
        return False
    try:
        plan = ni.plan_manifest(m, manifest_url)
    except ni.InstallError as e:
        _set_install_why(e, m.get("noknok") if isinstance(m, dict) else None, "refused")
        log(f"[install] REFUSED: {e}")
        event(f"[CFG] install REFUSED - {e}")
        return False
    del m
    gc.collect()
    try:
        ok, why = ni.install(session, plan, manifest_url, log, limit)
    except Exception as e:               # DEV-336: an installer bug must never end code.py
        ok, why = False, "install error %r" % (e,)
        log(f"[install] FAILED with an error: {e!r} - the old product stays")
    if not ok:
        _set_install_why(why)
        event(f"[CFG] install FAILED - {why}")
    return ok

def _attempt_install(url, approve=None):
    """DEV-396: one counted attempt. True = installed, None = restart and try again, False = given
    up after 3 (or refused): noknok_update.attempt."""
    import noknok_update as nu
    return nu.attempt(globals(), url, approve)

def _again(why):
    log(f"[install] {why} — trying again after a restart")
    time.sleep(5)
    _release_conductor()
    supervisor.reload()

def _bad_source(*urls):
    """DEV-120 (D1): the first given URL that is not a reviewed source, else None."""
    import noknok_install as ni
    for u in urls:
        if u and not ni.url_ok(u):
            return u
    return None

# ── HTTP routes ────────────────────────────────────────────────────────────────

# ── Message handlers — the ops (DEV-34) ───────────────────────────────────────
# Each takes plain Python values and returns the reply dict; the HTTP routes
# below and the /rpc dispatcher both call them, so the app gets the same
# answer whichever door it uses. None of them touches the network as a client
# (the DEV-32 rule: no download after a Conductor has existed).

def _device_state():
    if not load_wifi_credentials():
        return "unprovisioned"
    if product_script_exists() and _crash_count() >= CRASH_MAX:
        return "parked"
    if _fit.get("halt"):
        return "halted"                  # DEV-389: a needed module cannot run the product
    return "provisioned"

def _settings_state():
    """DEV-210 (ADR-008 D4): where the product's settings come from, so the app can put lost ones back."""
    if not load_wifi_credentials() or not product_script_exists():
        return {"origin": "none", "epoch": None, "gen": 0, "seq": 0}
    return nk.settings().state()

def _release():
    """DEV-395: the noknok release this brain was brought to, "unknown" before the first one.
    Key and writer: noknok_release (not imported here, ADR-016)."""
    v = nk.store().get("release")
    return v if isinstance(v, str) and v else "unknown"

def _signed_only():
    """DEV-397: does this brain refuse unsigned products and releases?"""
    return nk.signed_only()

def _h_hello(args, msg):
    """Who am I, what am I running, can you reach me later. Open op.
    DEV-141: args.ack = the join_id the app just got back from provision ->
    the reply arrived, the setup loop may drop the hotspot now."""
    ack = args.get("ack") if isinstance(args, dict) else None
    if ack and pending.get("ready") and ack == pending.get("join_id"):
        pending["acked"] = True
    creds = load_wifi_credentials() or {}
    url = creds.get("script_url") or ""
    try:
        import noknok_usb
        usb_v = getattr(noknok_usb, "__version__", None)
    except Exception:
        usb_v = None
    return {
        "device": "".join("%02x" % b for b in microcontroller.cpu.uid),
        "name": rpc.device_name(),
        "state": _device_state(),
        "settings": _settings_state(),    # DEV-210: origin, epoch, gen, seq
        "product": {"id": creds.get("product_id"),
                    "script": url.rsplit("/", 1)[-1] if url else None,
                    "script_url": url or None,
                    "manifest_url": creds.get("manifest_url")},
        "versions": {"code": CODE_VERSION,
                     "noknok": getattr(nk, "__version__", None),
                     "noknok_usb": usb_v,
                     "rpc": rpc.__version__,
                     "circuitpython": "%d.%d.%d" % tuple(sys.implementation.version[:3])},
        "release": _release(),            # DEV-395
        "image": _image_info(),           # DEV-226: slot, version, how the last new one ended
        "online": bool(wifi.radio.connected),
        "ap": bool(wifi.radio.ap_active),
        "config": _config_status(),     # DEV-74: pins in use + problems (app: "setup incomplete")
        "capabilities": _capabilities(),  # DEV-268: i2c, i2c_b, usb_host (manifest `requires`)
        "board": _board_info(),           # DEV-320: which brain board, detected at boot
        # DEV-100: why the last setup join failed (RAM). DEV-141: received = the
        # join_id of the last accepted provision (app: "did it get my request?").
        "setup": {"last_join": _last_join, "received": _received_join,
                  "last_install": _last_install,   # DEV-396: why the first install was given up
                  "routes": _setup_routes(),    # DEV-324: ["hotspot"] / ["hotspot", "ble"] / ["ble"]
                  # DEV-398: a setup code is needed; module search null / searching / done / failed
                  "protected": _setup_code() is not None, "search": _search,
                  # DEV-418: {"left_s"} while the hotspot for a new WiFi is open beside the product
                  "wifi_change": sys.modules["noknok_rewifi"].info() if _rewifi_open() else None},
        "carrier": "wifi",
        "signed_only": _signed_only(),    # DEV-397: unsigned products are refused
        "switch_resets": _switch_resets(),   # DEV-409: a product switch deletes WiFi and settings
        "controls": _controls_on(),       # DEV-356: reset / switch / search / log offered
        "auth": _pair().hello_info() if _pair() else None,   # DEV-35: boot value + paired
        "alerts": [r["code"] for r in _alert_rows()],   # DEV-212: codes, [] = nothing to report
        "boot": {"reason": _boot_reason()},
        "time": _time_info(),             # DEV-399: date valid? "ntp" / "app" / null
        "newcomers": _newcomers_here(),   # DEV-399 H6: modules not part of the product
        "uptime": round(time.monotonic(), 1),
        "ops": rpc.dispatcher().ops(),
    }

STATUS_EVENTS = 10      # events per `status` reply (keeps it under rpc.MAX_REPLY)

def _h_mem(args, msg):
    """DEV-187: a reply far below one TCP segment (~450 bytes) for bench watchers: heap in use /
    free, uptime, crash strikes, link counters (code.py 0.53, DEV-286). No events, no module list, no I2C read: nothing here can block."""
    import gc
    return {"mem_free": gc.mem_free(), "mem_alloc": gc.mem_alloc(),
            "uptime": int(time.monotonic()), "strikes": _crash_count(),
            "guard": rpc.guard.report() if rpc.guard is not None else None,      # DEV-466
            "link": rpc.link_stats()}           # DEV-286: moved out of the default `status`

def _answering(c):
    """DEV-412: {bus name: set of I2C addresses that ACK now}, one scan per bus (about 20 ms).
    Runs inside the radio service, i.e. outside every driver's bus lock."""
    out = {}
    for name, bus in c._buses():
        try:
            out[name] = set(c._scan(bus))
        except Exception:
            out[name] = None             # cannot tell: keep that bus's modules
    return out

def _is_here(m, here):
    """DEV-412: is module `m` there now? I2C: its address answered the scan. USB: the
    driver has not marked it gone (noknok_usb `present`)."""
    addr = getattr(m, "address", None)
    if addr is None:
        return getattr(m, "present", True) is not False
    got = here.get(getattr(m, "i2c_bus", None) or "A")
    return got is None or addr in got

def _h_status(args, msg):
    """Phase-1 subset of `status` (DEV-36 adds per-module firmware state):
    event history, crash strikes, storage mode, memory. At most STATUS_EVENTS
    events per reply (DEV-169: a bigger reply did not get out): without `since`
    the newest ones, with `since` (int) ev[since:since+STATUS_EVENTS] so the app
    can page; `events_total` says how many there are.
    DEV-286: by default the reply stays under STATUS_BUDGET (one TCP segment): no third-party
    rows (their count is `thirdparty_total`), no `link` / `last_bad_request` (diagnostics: `full`,
    `link` also in `mem`), fewer events if needed (often none with a PicoHub and many modules:
    `events_total` > 0 with an empty list means "page with since"). With `since` the compact
    reply is an event page: no `modules` / `power`, so up to STATUS_EVENTS events fit. args.full = true gives every
    row (third-party boards too) plus `link` / `last_bad_request`; since 0.78 (DEV-295) it also fits STATUS_BUDGET:
    events go first, then `link` and `last_bad_request` if still too big. Rows and `power` are never dropped."""
    import gc
    ev = events()
    if args.get("since") is None:
        since = max(0, len(ev) - STATUS_EVENTS)
    else:
        since = max(0, int(args.get("since") or 0))
    full = args.get("full") is True      # DEV-286: the pre-0.53 reply, up to rpc.MAX_REPLY
    tp_total = 0
    c = nk.conductor()
    modules = []
    power = None
    live = args.get("live") is True      # DEV-412: only what answers now
    if c is not None:
        here = _answering(c) if live else None
        for m in c._registry.values():
            if m is None:
                continue                 # a module type without a driver
            if here is not None and not _is_here(m, here):
                continue
            modules.append({"type": type(m).__name__.replace("Noknok", "").lower(),
                            "uid": getattr(m, "_uid_hex", None) or getattr(m, "serial", None),
                            "fw": getattr(m, "firmware_version", None),
                            "bus": getattr(m, "i2c_bus", None) or "usb"})   # "A"/"B"/"usb" (DEV-74)
        # DEV-249: third-party boards, rows cached by tp.attach()/assign() ([] without the
        # library). Never tp.describe() here: it imports a helper on every poll.
        # DEV-286: only in the full reply; the compact one carries `thirdparty_total`.
        tp_rows = getattr(c, "thirdparty_rows", None) or []
        if full:
            modules.extend(tp_rows)
        else:
            tp_total = len(tp_rows)
        hub = getattr(c, "picohub", None)
        if hub is not None:              # DEV-123: the PicoHub's power manager, one I2C read
            try:
                power = hub.status()
            except Exception as e:
                power = {"error": str(e)}
    out = {
        "state": _device_state(),
        "strikes": _crash_count(),
        "store": nk.store().backend,
        "board": nk._board.profile()["board"] if nk._board is not None else None,   # DEV-320
        "drive_visible": nk.usb_drive_visible(),
        "mem_free": gc.mem_free(),
        "mem_alloc": gc.mem_alloc(),     # DEV-181: in use; free + in use = heap size
        "ip": str(wifi.radio.ipv4_address) if wifi.radio.connected else None,
        "modules": modules,
        "power": power,                  # PicoHub power status or null (DEV-123)
        "events": ev[since:since + STATUS_EVENTS],
        "events_since": since,
        "events_total": len(ev),
    }
    if live:
        out["live"] = True               # DEV-412: the app knows `modules` is the live list
    if args.get("since") is None:
        if not full:                     # the full reply needs its room for the diagnostics; hello has it too
            out["settings"] = _settings_state()      # DEV-210
        # DEV-389: only when there is something to say, so a healthy reply stays as it was
        if _fit.get("missing"):
            out["modules_missing"] = [{"type": t, "count": n}
                                      for t, n in sorted(_fit["missing"].items())]
        if _fit.get("optional_old"):
            out["modules_outdated"] = _fit["optional_old"]
        if _fit.get("boards"):
            out["boards_missing"] = _fit["boards"]
        guess = nk.unconfirmed_modules()
        if guess:
            out["modules_unconfirmed"] = [{"uid": u, "replaces": v[0]} for u, v in guess.items()]
        if _fit.get("halt"):
            out["halt"] = {"reason": _fit["reason"], "modules": _fit["too_old"] + _fit["stuck"]}
        rows = _alert_rows()             # DEV-212, only when there is something to say
        if rows:
            out["alerts"] = rows
        if out["state"] == "parked":
            out["park"] = {"reason": _park_reason(), "healed": bool(_park_byte() & PARK_HEALED)}
    if full:
        out["link"] = rpc.link_stats()          # diagnostics: only in the full reply (DEV-286)
        al = sys.modules.get("noknok_alerts")
        if al is not None and al.rssi() is not None:
            out["link"]["rssi"] = al.rssi()     # DEV-212
        out["last_bad_request"] = rpc._last_bad
        # DEV-295: the full reply must fit ONE TCP segment too. At 2009 bytes it stalled the brain's
        # network whenever a second client was connected (rig3, 14 Dec: 4/4 runs, 15-37 % ping loss),
        # also over one kept-alive connection. Same budget as the default reply; what goes first:
        # events (pageable with `since`), then the diagnostics `link` (also in `mem`) and
        # `last_bad_request`. Rows and `power` always stay, so a brain with many third-party boards
        # can still send more than one segment (the app asks for `full` once, never in a loop).
        _fit_status(out, args.get("since") is None, STATUS_BUDGET)
        for k in ("link", "last_bad_request"):
            if len(json.dumps(out)) <= STATUS_BUDGET:
                break
            del out[k]
    elif args.get("since") is not None:
        # DEV-286: an event page (history screen) carries no modules / power, so its events fit;
        # power + 7 module rows alone fill most of the budget and the page would stay empty.
        del out["modules"], out["power"]
        _fit_status(out, False, STATUS_BUDGET)
    else:
        out["thirdparty_total"] = tp_total
        _fit_status(out, True, STATUS_BUDGET)
    return out

# DEV-286: the default `status` reply stays inside one TCP segment (MSS 1460; the HTTP
# headers go in their own send). A multi-segment status reply while a second client is
# connected stalled the brain's network path (84 % ping loss on Pi4RFID, 25 Nov 2026).
# Bench 25 Nov: 1157 bytes 0 % ping loss, 1459 and 2920 bytes 85-90 % (with or without the PicoHub
# I2C read): the size is the trigger. 1100 leaves room for the envelope (id, ok).
STATUS_BUDGET = 1100

def _fit_status(out, newest, limit):
    """Drop events, never module rows, until `out` serialises to <= limit bytes. Without
    `since` the oldest of the page go (events_since moves up), with `since` the page gets
    shorter at its end, so the app's paging stays correct. Serialises once, then subtracts
    each dropped event's own size (DEV-286: no full re-dump per dropped event), and checks
    once more at the end."""
    page = out["events"]
    size = len(json.dumps(out))
    while page and size > limit:
        while page and size > limit:
            e = page.pop(0) if newest else page.pop()
            if newest:
                out["events_since"] += 1
            size -= len(json.dumps(e)) + 2      # the item and its ", " separator
        size = len(json.dumps(out))             # exact again (events_since may have grown)

REPORT_EVENTS = 6
REPORT_USB = 6          # USB devices per report: the reply stays inside one TCP segment

def _report_hardware():
    """DEV-484: `report` with part = "hardware": is the charger too weak, is a USB module not detected, or detected but
    silent? Its own reply, because it does not fit beside the versions, the crash and the log lines (STATUS_BUDGET).
    Never raises: what cannot be read is null."""
    c = nk.conductor()
    power = None
    silent = {}                                  # found at the start, do not answer now
    if c is not None:
        here = _answering(c)
        for m in c._registry.values():
            if m is not None and not _is_here(m, here):
                t = type(m).__name__.replace("Noknok", "").lower()
                silent[t] = silent.get(t, 0) + 1
        hub = getattr(c, "picohub", None)
        if hub is not None:
            try:
                power = hub.status()
            except Exception as e:
                power = {"error": str(e)}
    nu = sys.modules.get("noknok_usb")           # not loaded = no USB module in this product
    devs = None
    try:
        devs = nu.raw_devices(REPORT_USB) if nu is not None else None
    except Exception as e:
        log(f"[report] USB list failed: {e!r}")
    if power and "rails" in power:
        usb = {"powered": power["rails"]["usb"], "detected": power["inputs"]["usb_device"]}
    else:
        usb = {"powered": None, "detected": None}    # no PicoHub: nobody measures it
    usb["devices"] = devs
    usb["bootloader"] = [d["serial"] for d in devs or [] if d["pid"] == "4e42" and d["vid"] == "1209"]
    creds = load_wifi_credentials() or {}
    mf = creds.get("module_firmware")
    want = None                                  # in setup only the app knows the product
    if isinstance(mf, dict):
        slot = nk.store().get("pslot")
        opt = (slot.get("opt") if isinstance(slot, dict) else None) or ()
        want = sorted(t for t in mf if t != "picohub" and t not in opt)
    fit = _fit
    if c is not None and want is not None:       # compared again: a parked brain has not done it at this start
        try:
            loaded = "noknok_fit" in sys.modules
            import noknok_fit
            fit = noknok_fit.check({"nk": nk}, c, creds, _parked_module)
            if not loaded:
                del sys.modules["noknok_fit"]    # boot-only, see BOOT_ONLY_MODULES
        except Exception as e:
            log(f"[report] module check failed: {e!r}")
    out = {"part": "hardware", "state": _device_state(), "uptime": int(time.monotonic()),
            "boot": {"reason": _boot_reason(), "reset": _reset_name()},
            "power": power, "usb": usb, "expected": want,
            "silent": [{"type": t, "count": n} for t, n in sorted(silent.items())],
            "missing": [{"type": t, "count": n} for t, n in sorted((fit.get("missing") or {}).items())],
            "boards_missing": fit.get("boards") or []}
    while devs and len(json.dumps(out)) > STATUS_BUDGET:
        devs.pop()                               # a hub full of other devices: say that the list is cut
        usb["more"] = True
    return out

def _h_report(args, msg):
    """What the app can share when a product stopped (DEV-212, lifecycle P6): no WiFi name,
    password, address, setup code or module ID in it. Log lines only with the app controls on
    (same rule as log.get). Fits STATUS_BUDGET: the oldest lines go first.
    args.part = "hardware" (DEV-484) gives power, USB and missing modules instead, see _report_hardware()."""
    if isinstance(args, dict) and args.get("part") == "hardware":
        return _report_hardware()
    import noknok_alerts as al
    creds = load_wifi_credentials() or {}
    secrets = _log_secrets() + [creds.get("password"), creds.get("ssid"), pending.get("ssid")]
    hello = _h_hello({}, {})
    c = nk.conductor()
    crash = nk.store().get(CRASH_KEY)
    if crash:
        crash = dict(crash)
        crash["message"] = al.clean(crash.get("message") or "", secrets)
    out = {"state": hello["state"], "strikes": _crash_count(), "alerts": hello["alerts"],
           "boot": {"reason": _boot_reason(), "reset": _reset_name()},
           "uptime": hello["uptime"], "versions": hello["versions"],
           "board": hello["board"], "product": hello["product"]["id"], "crash": crash or None,
           "modules": [{"type": type(m).__name__.replace("Noknok", "").lower(),
                        "fw": getattr(m, "firmware_version", None),
                        "bl": c.bootloader_state(m)}              # DEV-505
                       for m in (c._registry.values() if c is not None else ()) if m is not None],
           "mem_free": gc.mem_free(), "events": [], "log": []}
    if out["state"] == "parked":
        out["park"] = _park_reason()
    lines = [("events", l) for l in reversed(events()[-REPORT_EVENTS:])]
    if _controls_on():
        lines += [("log", l) for l in reversed(list(_log_ring)[-20:])]
    size = len(json.dumps(out))
    for key, l in lines:                 # newest first until the reply is full
        l = al.clean(l, secrets)
        size += len(json.dumps(l)) + 2
        if size > STATUS_BUDGET:
            break
        out[key].insert(0, l)
    return out

def _h_reboot(args, msg):
    """Reply first, reset after the response has gone out (deferred).
    args.radio_off (bool, default true): false = plain reset with the radio
    still up - only for the DEV-179 bench A/B, the app never sends it."""
    if _in_setup() and pending["ready"]:     # DEV-479: the accepted data is not saved yet
        return {"ok": False, "error": "setup_running", "detail": "WiFi data accepted, the join comes first"}
    radio_off = args.get("radio_off", True) is not False
    log("[rpc] reboot requested by the app" + ("" if radio_off else " (radio left on)"))
    def _reboot():
        if _device_state() == "parked":
            _set_crash_count(0)          # DEV-212: asked for by the customer = three new tries
        nk.flush_settings()              # the last few seconds of changes
        time.sleep(0.5)                  # let the reply leave the radio first
        nk.hard_reset(radio_off)         # radio off first (DEV-172)
    rpc.defer(_reboot)
    return {"rebooting": True, "radio_off": radio_off}

def _h_factory_reset(args, msg):
    """Same wipe as the knob-hold gesture (noknok.factory_reset), deferred so
    the app gets its reply before the brain drops off the network."""
    log("[rpc] factory reset requested by the app")
    event("[RESET] factory reset via app")
    rpc.defer(lambda: nk.factory_reset(delay=0.5))
    return {"resetting": True}

def _h_updates_get(args, msg):
    """DEV-409: the update orders and the automatic-updates switch (noknok_orders.report)."""
    import noknok_orders as no
    return no.report()

def _h_updates_set(args, msg):
    """DEV-409: order, cancel or time an update; switch automatic updates on or off."""
    global _orders_next
    import noknok_orders as no
    bad, now_due = no.change(args)
    if bad:
        raise rpc.RpcError(bad)
    _orders_next = 0.0
    out = no.report()
    if now_due:
        event("[FW] update ordered by the app - restarting")
        rpc.defer(_orders_restart)
        out["rebooting"] = True
    return out

def _do_roles_assign(role_id, module_type, exclude):
    """Detect which module the customer touches and (if role_id) save the
    role in one go. Blocks up to ~20 s. Returns the reply dict."""
    log(f"[roles] assign role_id='{role_id}' type='{module_type}' "
        f"exclude={len(exclude)} module(s)")
    c = get_conductor()
    if c is None:                       # no bus / noknok.py — degrade, never 500
        return {"timeout": True}
    try:
        uid = c.detect_interaction(module_type, timeout=20, exclude=exclude)
    except Exception as e:
        log(f"[roles] detect_interaction error: {e}")
        uid = None
    if not uid:
        log(f"[roles] assign timed out for type='{module_type}'")
        return {"timeout": True}
    saved = False
    if role_id:
        try:
            saved = bool(c.append_role(role_id, uid))
        except Exception as e:
            log(f"[roles] append_role error: {e}")
    log(f"[roles] assigned role_id='{role_id}' uid={uid} saved={saved}")
    return {"uid": uid, "type": module_type, "saved": saved}

def _settings_for(args):
    scope = args.get("scope") or "product"
    if scope not in ("product", "device"):
        raise rpc.RpcError("bad scope", scope)
    return scope, nk.settings(scope)

def _with_origin(scope, out):
    """DEV-217: origin / epoch / gen next to `seq`, so a client that only polls the settings sees a loss."""
    if scope == "product":
        st = _settings_state()
        for k in ("origin", "epoch", "gen"):
            out[k] = st[k]
    return out

def _h_settings_get(args, msg):
    """Current values (+ defaults + seq) — the app calls this before rendering
    its page and polls it to pick up knob-driven changes (compare `seq`)."""
    scope, s = _settings_for(args)
    out = s.snapshot()
    out["scope"] = scope
    return _with_origin(scope, out)

def _h_settings_set(args, msg):
    """Merge values from the app. The product's on_change callback runs at
    its next module read; the Store write follows after 5 s of quiet."""
    scope, s = _settings_for(args)
    values = args.get("values")
    if not isinstance(values, dict):
        raise rpc.RpcError("values must be an object")
    restore = bool(args.get("restore"))
    if restore and (scope != "product" or (s.all() and _settings_state()["origin"] != "lost")):
        # DEV-217: another phone was first, or nothing was lost: nothing is overwritten
        return _with_origin(scope, {"ok": False, "error": "not_lost", "scope": scope, "changed": {},
                                    "rejected": {}, "values": s.all(), "seq": s.seq})
    kept = [k for k in s.touched() if k in values] if restore else []
    changed, rejected = s.apply_remote(values, restore)
    if len(rejected) > 32 or any(len(k) > 64 for k in rejected):     # DEV-493: a product has 32 settings at most
        rejected = {k[:64]: rejected[k] for k in list(rejected)[:32]}
    log("[rpc] settings.set %s: changed=%s rejected=%s" % (scope, changed, rejected))
    out = {"scope": scope, "changed": changed, "rejected": rejected,
           "values": s.all(), "seq": s.seq}
    if restore:
        out["kept"] = kept                  # touched since the loss, not put back
    if rejected and not changed and not (restore and s.state()["origin"] == "stored"):
        out["ok"] = False
        out["error"] = "rejected"
    return _with_origin(scope, out)

def _h_settings_reset(args, msg):
    scope, s = _settings_for(args)
    values = s.reset()                  # queues the differences for on_change
    log("[rpc] settings.reset %s" % scope)
    return _with_origin(scope, {"scope": scope, "values": values, "seq": s.seq})

# Third-party board ops (DEV-249): in noknok_tp_rpc.mpy, NOT here - code.py is compiled on the
# Pico at every boot and at ~170 KB the brain went deaf on WiFi (DEV-283). Keep code.py small.

# ── Setup join feedback (DEV-100) ──────────────────────────────────────────────
# The phone loses the hotspot while the brain tries the home WiFi, so the brain
# cannot answer "it worked". What it can do: say up front when the network is
# not even visible (scan pre-check), and remember why a join failed, so that
# when the hotspot comes back, hello -> setup.last_join tells the app. RAM only
# (ADR-003): a power cut mid-join forgets it, and the app then says "restarted".
# join_id ties a report to the request that caused it, so the app never takes
# the seconds before the join (hotspot still up) for a failure.
_JOIN_BOOT = "%04x" % (int.from_bytes(os.urandom(2), "little"),)
_join_seq  = 0
_last_join = None           # {"join_id", "ssid", "ok", "reason", "attempts", "detail"}
_received_join = None       # DEV-141: join_id of the last provision this boot accepted

# DEV-141: the provision reply must reach the phone BEFORE the hotspot drops.
# The old fixed 1 s was too short: one lost radio frame and lwIP retransmits
# only after ~3 s, by which time the AP is gone. On a successful join the brain
# then resets and the reply is lost for good (app: "Something went wrong").
# So the brain keeps serving for up to REPLY_GRACE_S and stops early once the
# app proves it has the reply (hello with args.ack = that join_id).
REPLY_GRACE_S = 5

def _clean_join_id(v):
    """An app-chosen join_id (DEV-141), or None if absent/unsafe. Letters,
    digits and '-', at most 32 chars: it is echoed in hello and logs."""
    if not isinstance(v, str) or not 0 < len(v) <= 32:
        return None
    for ch in v:
        if not (ch.isalpha() or ch.isdigit() or ch == "-"):
            return None
    return v

# DEV-130: NEVER scan while the hotspot runs. On CircuitPython 10.3.1 / Pico 2 W
# a scan with the AP up can block forever INSIDE one next() of the scan iterator
# (C code waits while the radio says "scan active"), which froze the whole web
# server. No Python time limit can break that, so the rule is structural: the
# brain scans once right BEFORE each start_ap() (plain station mode, the normal
# path) and wifi.scan / the provision pre-check read that list while the AP runs.
_scan_cache = None          # list from _scan_networks(), or None (no scan / failed)
_scan_at    = None          # time.monotonic() of that scan

SCAN_BUDGET_S = 10          # stop collecting after this long (results that trickle)
SCAN_PASSES   = 4           # DEV-150: one pass missed a strong home network (1 of 2 boots); DEV-272: 2 passes still left
                            # one boot with 2 of 5 networks, and that one list serves the whole setup session
SCAN_GAP_S    = 1           # DEV-272: pause between passes (a pass right after the last one hears the same beacons)
_refused_once = set()       # DEV-150: names refused as not visible, this boot (RAM only)

def _scan_networks():
    """Networks the radio can see: [{"ssid", "rssi", "open"}], strongest first,
    without our own hotspot, at most 25. None if scanning is not possible right
    now - callers then skip the check instead of refusing anything. Refuses
    outright while the hotspot runs (DEV-130)."""
    if wifi.radio.ap_active:
        log("[ap] WiFi scan refused while the hotspot runs (DEV-130)")
        return None
    nets = {}
    deadline = time.monotonic() + SCAN_BUDGET_S
    try:
        for n in wifi.radio.start_scanning_networks():
            if time.monotonic() > deadline:
                log("[ap] WiFi scan took too long - using what was found so far")
                break
            name = n.ssid
            # DEV-260: no brain hotspot in the list (own or another brain's).
            if not name or name.startswith(AP_SSID_PREFIX):
                continue
            if name not in nets or n.rssi > nets[name]["rssi"]:
                try:
                    is_open = wifi.AuthMode.OPEN in n.authmode
                except Exception:
                    is_open = False
                nets[name] = {"ssid": name, "rssi": n.rssi, "open": bool(is_open)}
    except Exception as e:
        log(f"[ap] WiFi scan not possible now ({e!r}) - skipping the check")
        nets = None
    finally:
        try:
            wifi.radio.stop_scanning_networks()
        except Exception:
            pass
    if nets is None:
        return None
    return sorted(nets.values(), key=lambda x: -x["rssi"])[:25]

def _refresh_scan_cache():
    """Scan now (hotspot must be down) and keep the result for the AP session.
    DEV-150: SCAN_PASSES passes, merged (strongest reading per name): a single
    pass can miss a network whose beacon it did not catch, and this list is all
    the setup session gets (no scan with the AP up, DEV-130)."""
    global _scan_cache, _scan_at
    merged = None
    for i in range(SCAN_PASSES):
        if i:
            time.sleep(SCAN_GAP_S)
        nets = _scan_networks()
        if nets is None:
            continue
        merged = merged or {}
        for n in nets:
            if n["ssid"] not in merged or n["rssi"] > merged[n["ssid"]]["rssi"]:
                merged[n["ssid"]] = n
    _scan_cache = None if merged is None else         sorted(merged.values(), key=lambda x: -x["rssi"])[:25]
    _scan_at = time.monotonic()
    if _scan_cache is not None:
        log(f"[ap] {len(_scan_cache)} WiFi network(s) visible before the hotspot starts "
            f"({SCAN_PASSES} scans)")

def _scan_before_ap():
    """Called before every start_ap(). DEV-130: never scan with the AP up.
    DEV-136: and never right after a failed join either - that station-mode
    scan hung for good after a router "Authentication failure" (2 of 2). So:
    ONE scan per boot, on a fresh radio before the first start_ap(); every
    restart of the hotspot reuses that list."""
    if _scan_at is None:
        _refresh_scan_cache()
    else:
        log("[ap] reusing the network list from boot (no scan after a failed join, DEV-136)")

def _visible_networks():
    """(networks or None, live). With the hotspot up: the list scanned before it
    started (live False). Without it (home WiFi): a fresh scan (live True)."""
    # DEV-324: in setup mode without the hotspot (BLE only) the boot list too: a live
    # scan right after a failed join can hang the radio (DEV-136).
    if wifi.radio.ap_active or _hotspot_up is not None:
        return _scan_cache, False
    return _scan_networks(), True

def _h_wifi_scan(args, msg):
    """wifi.scan op (DEV-100): the networks the device itself can see, so the
    app offers a list instead of a typed name. On the hotspot this is the list
    from just before the hotspot started (DEV-130): live false + age_s, so the
    app knows that "search again" cannot bring a newer one."""
    nets, live = _visible_networks()
    if nets is None:
        return {"available": False, "networks": [], "live": live}
    r = {"available": True, "networks": nets, "live": live}
    if not live and _scan_at is not None:
        r["age_s"] = int(time.monotonic() - _scan_at)
    return r

def _switch_resets():
    """DEV-409: is a product switch a factory reset (decided, ADR-019 C8)? Off by default until the
    app warns that WiFi and settings are deleted (DEV-400)."""
    return str(nk.env("NOKNOK_SWITCH_RESETS", "0")).strip() == "1"

def _bad_value(ssid, password, script_url, module_firmware, product_id, config_defaults):
    """DEV-493: name of the first setup value of a wrong type or length, else None. Left out = fine."""
    for name, v, most in (("ssid", ssid, 32), ("password", password, 64), ("script_url", script_url, 512),
                          ("product_id", product_id, 64)):
        if v is not None and (not isinstance(v, str) or len(v.encode()) > most):
            return name
    if module_firmware and not (isinstance(module_firmware, dict)
                                and all(isinstance(x, dict) for x in module_firmware.values())):
        return "module_firmware"
    if config_defaults and not isinstance(config_defaults, dict):
        return "config_defaults"
    return None

def _do_provision(ssid, password, script_url, module_firmware, product_id,
                  config_defaults=None, force=False, join_id=None, requires=None,
                  manifest_url=None, noknok=None, approve_unsigned=None):
    """Two situations, one op:
    - On the setup AP: hand the credentials to run_ap_provisioning()'s loop,
      which stops the AP, verifies the join, saves and hard-resets (as today).
    - On home WiFi (product running): a product switch. ssid/password may be
      omitted to keep the current network. Save, drop product.py, hard-reset;
      the boot path downloads the new script before any Conductor exists.
    DEV-268: `requires` (the manifest's brain capabilities, sent by the app) is
    checked first in both cases; a brain that lacks one refuses with reason
    brain_lacks + missing[] and changes nothing (no join, no switch)."""
    global _join_seq, _received_join
    bad = _bad_value(ssid, password, script_url, module_firmware, product_id, config_defaults)
    if bad:
        log(f"[cfg] setup refused: bad {bad}")
        return {"ok": False, "accepted": False, "error": "bad " + bad}
    missing = [rpc.short(x) for x in _missing_caps(requires)[:10]]
    if missing:
        log(f"[cfg] product {product_id or '?'} needs {missing}: this brain lacks it - refused")
        return {"accepted": False, "reason": "brain_lacks", "missing": missing,
                "capabilities": _capabilities()}
    if not manifest_url or not isinstance(manifest_url, str):
        # DEV-365: size and sha256 of every file come from the manifest; without it the
        # product cannot be checked. Apps before 1.16.0 send only script_url.
        log(f"[cfg] product {product_id or '?'} without manifest_url - refused")
        return {"accepted": False, "reason": "manifest_required"}
    bad = _bad_source(script_url, manifest_url)      # DEV-120 (D1): reviewed sources only
    if bad:
        bad = rpc.short(bad, 200)
        log(f"[cfg] product source not allowed: {bad}")
        return {"accepted": False, "reason": "source_not_allowed", "url": bad}
    in_setup = _in_setup()
    if approve_unsigned is not None:
        # DEV-397 (ADR-018 U): sha256 of the one manifest the customer accepts without a signature.
        # In setup mode, or from a paired phone: a paired brain lets only signed requests get here
        # on the home WiFi (noknok_pair.authorize). An unpaired brain cannot tell who asks.
        why = (None if in_setup or _pair_paired() else "approval_not_allowed") if (
            isinstance(approve_unsigned, str) and len(approve_unsigned) == 64) else "approval_bad"
        if why:
            log(f"[cfg] approval of an unsigned product refused: {why}")
            return {"accepted": False, "reason": why}
    if noknok is not None:                           # DEV-395; the install checks it again
        import noknok_install as ni
        why = ni.release_problem(noknok, manifest_url)
        if why and why[0] not in ("release_unknown", "release_too_old"):    # DEV-396 brings that release
            log(f"[cfg] product {product_id or '?'} refused: {why[1]}")
            return {"accepted": False, "reason": why[0], "needs": rpc.short(noknok),
                    "release": _release(), "detail": rpc.short(why[1], 160)}
    # Setup mode = hotspot up, or (DEV-324) setup mode with BLE only (NOKNOK_HOTSPOT = 0).
    if in_setup:
        if not ssid:
            return {"ok": False, "error": "ssid required"}
        # DEV-100: refuse at once, hotspot kept, when the network is not even
        # visible (typo, out of range). force=True skips it (hidden network).
        # DEV-150: the list is one boot-time scan and can miss a network that
        # IS there, and it cannot be refreshed with the hotspot up (DEV-130).
        # So only the FIRST request for a name is refused; the same name asked
        # again in this boot is tried for real (a typo then fails as not_found).
        if not force:
            nets = _scan_cache          # never a live scan with the AP up (DEV-130)
            if nets is not None and ssid not in [n["ssid"] for n in nets]:
                if ssid not in _refused_once:
                    _refused_once.add(ssid)
                    log(f"[ap] '{ssid}' is not visible from here - not trying it "
                        f"(asking again tries it anyway)")
                    return {"accepted": False, "reason": "network_not_found", "networks": nets}
                log(f"[ap] '{ssid}' asked again - trying it although the scan did not "
                    f"see it (DEV-150)")
        # DEV-141: the app may choose the join_id, so it can still follow the
        # join when this reply is lost on the way back.
        join_id = _clean_join_id(join_id)
        if join_id is None:
            _join_seq += 1
            join_id = "%s-%d" % (_JOIN_BOOT, _join_seq)
        _received_join = join_id
        # DEV-397: every setup starts without an approval, so an old one never outlives it.
        ok = approve_unsigned.lower() if approve_unsigned else None
        if nk.store().get("unsigned_ok") != ok:      # key: noknok_signed.APPROVED
            nk.store().set("unsigned_ok", ok)
        pending["acked"]           = False
        pending["join_id"]         = join_id
        pending["ssid"]            = ssid
        pending["password"]        = password or ""
        pending["script_url"]      = script_url or ""
        pending["manifest_url"]    = manifest_url
        pending["module_firmware"] = module_firmware
        pending["product_id"]      = product_id
        pending["config_defaults"] = config_defaults
        pending["ready"]           = True
        log(f"[ap] Credentials received for '{ssid}' "
            f"(module_firmware: {'yes' if module_firmware else 'none'}, "
            f"product_id: {product_id or 'none'})")
        return {"accepted": True, "mode": "setup", "join_id": join_id,
                "uptime": round(time.monotonic(), 1)}
    if not _controls_on():               # DEV-356: anyone on the home network could send this
        log("[cfg] product switch refused: app controls are off (NOKNOK_APP_CONTROLS)")
        return {"ok": False, "accepted": False, "error": "controls off",
                "detail": "set NOKNOK_APP_CONTROLS = 1 in the brain's settings.toml"}
    if _switch_resets():                 # DEV-409: the app sets the new product up afterwards
        event("[RESET] product switch -> %s: factory reset" % (product_id or "?"))
        rpc.defer(lambda: nk.factory_reset(delay=0.5))
        return {"accepted": True, "mode": "reset", "resetting": True}
    creds = load_wifi_credentials() or {}
    if ssid and ssid != creds.get("ssid"):
        return {"ok": False, "error": "network change needs setup mode",
                "detail": "a product switch keeps the current WiFi; use the setup AP to change it"}
    if not script_url or not str(script_url).startswith("http"):
        return {"ok": False, "error": "script_url required"}
    # Nothing is saved yet. The request is parked in the Store; the boot path
    # downloads + compiles the new script BEFORE any Conductor exists (DEV-32
    # rule) and only on success replaces product.py, saves the new product
    # in the credentials and installs its defaults. A bad URL or a dead uplink
    # leaves the customer with the product, settings and firmware they had.
    req = {"script_url": script_url, "module_firmware": module_firmware,
           "product_id": product_id, "config_defaults": config_defaults,
           "manifest_url": manifest_url}
    if approve_unsigned:
        req["approve"] = approve_unsigned.lower()    # DEV-397: for this switch, see _install_switch()
    if not nk.store().set(SWITCH_STORE_KEY, req):
        return {"ok": False, "error": "cannot save (store write failed)"}
    event(f"[CFG] product switch requested -> {product_id or script_url.rsplit('/', 1)[-1]}")
    def _switch():
        nk.flush_settings()
        time.sleep(0.5)                  # let the reply leave the radio first
        _set_crash_count(0)
        nk.hard_reset()                  # radio off first (DEV-172)
    rpc.defer(_switch)
    return {"accepted": True, "mode": "switch", "rebooting": True}

def _install_switch(switch):
    """Install the product of a pending switch. DEV-397: an approval sent with it counts for this
    install and takes the place of the old one only on success: until then the old product stays
    and may still need its own approval for a repair."""
    done = _attempt_install(switch.get("manifest_url"), switch.get("approve"))
    if not done:
        return done                                  # None = try again after a restart
    rec = nk.store().get("orders")                   # DEV-409: the order was for the old product
    if isinstance(rec, dict) and rec.get("product"):
        nk.store().set("orders", {k: v for k, v in rec.items() if k != "product"})
    if nk.store().get("unsigned_ok") != switch.get("approve"):      # key: noknok_signed.APPROVED
        nk.store().set("unsigned_ok", switch.get("approve"))
    return True

def _install_settings(config_defaults):
    """After the credentials are saved: write the product's defaults so device
    and app agree from first boot (same product keeps values, a different one
    starts fresh). Best-effort; an older app sends none and the product's own
    c.settings.defaults() fills in."""
    try:
        ok = nk.install_defaults(nk.product_tag(), config_defaults or {})
        log("[settings] defaults installed for %s (%d key(s), ok=%s)"
            % (nk.product_tag(), len(config_defaults or {}), ok))
    except Exception as e:
        log(f"[settings] install failed (ignored): {e!r}")

def _log_secrets():
    """DEV-356: what log.get must never send, wherever it might turn up in a line."""
    creds = load_wifi_credentials() or {}
    p = _pair()
    return [creds.get("password"), pending.get("password"), _setup_code(),
            nk.env("NOKNOK_BLE_POP"), nk.env("CIRCUITPY_WIFI_PASSWORD"),
            nk.env("CIRCUITPY_WEB_API_PASSWORD")] + (p.secrets() if p else [])   # DEV-35 keys

def register_ops():
    """Register every op on the brain's dispatcher (idempotent)."""
    d = rpc.dispatcher()
    p = _pair()                                    # DEV-35: `pair` + signed requests, first,
    if p is not None:                              # so _controls_on() below can see "paired"
        _pair_back()                               # DEV-457
        p.install(d, nk.store(), _in_setup, log, _pair_saved)
    d.register("hello", _h_hello)
    d.register("status", _h_status)
    d.register("setup.search", _h_setup_search)    # DEV-398
    d.register("report", _h_report)                # DEV-212
    d.register("mem", _h_mem)                      # DEV-187
    d.register("reboot", _h_reboot)
    d.register("time.set", _h_time_set)            # DEV-399: date on every brain
    if _controls_on():                             # DEV-356: off = these ops do not exist
        d.register("factory_reset", _h_factory_reset)
        d.register("updates.get", _h_updates_get)  # DEV-409
        d.register("updates.set", _h_updates_set)
        import noknok_controls                     # modules.search, log.get
        noknok_controls.register(d, nk, rpc, log, event, lambda: (_log_ring, _log_total),
                                 _log_secrets, _JOIN_BOOT, LOG_RING_CHARS)
    d.register("settings.get", _h_settings_get)
    d.register("settings.set", _h_settings_set)
    d.register("settings.reset", _h_settings_reset)
    d.register("roles.assign", lambda a, m: _do_roles_assign(
        a.get("role_id"), a.get("module_type") or "", list(a.get("exclude") or [])))
    d.register("provision", lambda a, m: _do_provision(
        a.get("ssid"), a.get("password"), a.get("script_url"),
        a.get("module_firmware"), a.get("product_id"), a.get("config_defaults"),
        bool(a.get("force")), a.get("join_id"), a.get("requires"), a.get("manifest_url"),
        a.get("noknok"), a.get("approve_unsigned")))
    d.register("wifi.scan", _h_wifi_scan)          # DEV-100
    import noknok_tp_rpc                          # DEV-249/283: thirdparty.* ops (.mpy)
    noknok_tp_rpc.register(d, nk, rpc, log, event)

def _json(request, obj):
    return Response(request, json.dumps(obj), content_type="application/json")


def _legacy_refused(request):
    """DEV-35: the old form endpoints cannot be signed, so a paired brain refuses them on the
    home WiFi (setup mode keeps them: the setup code protects that link). None = go ahead.
    DEV-493: nor does a web page get through, except the brain's own setup page in setup mode."""
    if rpc.from_web_page(request, own=_in_setup()):
        log(f"[http] {request.path} refused: sent by a web page")
        return Response(request, '{"ok": false, "error": "web page refused"}',
                        content_type="application/json", status=(403, "Forbidden"))
    if _pair_paired() and not _in_setup():
        log(f"[http] {request.path} refused: the device is paired (signed /rpc only)")
        return Response(request, json.dumps({"ok": False, "error": "unauthorized",
                                             "reason": "not_signed"}),
                        content_type="application/json", status=(401, "Unauthorized"))
    return None

def register_routes(server):
    """Attach the legacy HTTP routes to the given adafruit_httpserver Server.
    They are adapters: form fields in, the same handler functions as /rpc."""

    @server.route("/")
    def _root(request: Request):
        log("[http] GET / — serving setup page")
        return Response(request, HTML_SETUP, content_type="text/html")

    @server.route("/connect", POST)
    def _connect(request: Request):
        no = _legacy_refused(request)
        if no:
            return no
        form = request.form_data
        ssid = _url_decode(form.get("ssid") or "").strip() if form else ""
        pw   = _url_decode(form.get("password") or "") if form else ""
        url  = _url_decode(form.get("script_url") or "").strip() if form else ""
        mf_raw = (_url_decode(form.get("module_firmware") or "").strip()
                  if form else "")
        pid  = _url_decode(form.get("product_id") or "").strip() if form else ""
        murl = _url_decode(form.get("manifest_url") or "").strip() if form else ""
        cd_raw = (_url_decode(form.get("config_defaults") or "").strip()
                  if form else "")

        if not ssid:
            # No network name: not a request of the app
            return Response(request, HTML_SETUP, content_type="text/html")

        # Optional: the manifest's module_firmware{} block (JSON string). Persisted
        # so the post-WiFi boot can compare installed vs required and flash any
        # outdated module headless. Absent (older app) -> OTA simply skipped.
        module_firmware = None
        if mf_raw:
            try:
                module_firmware = json.loads(mf_raw)
            except Exception as e:
                log(f"[ap] module_firmware parse failed ({e}) — ignoring")

        config_defaults = None
        if cd_raw:
            try:
                config_defaults = json.loads(cd_raw)
            except Exception as e:
                log(f"[ap] config_defaults parse failed ({e}) — ignoring")

        # Hand over to the provisioning loop (adapter over the `provision` op);
        # it acts after the page has been delivered to the browser. A network
        # the device cannot see is refused at once, hotspot kept (DEV-100);
        # "force" (any value) skips that check for a hidden network.
        res = _do_provision(ssid, pw, url, module_firmware, pid or None, config_defaults,
                            bool(form.get("force")) if form else False,
                            manifest_url=murl or None)
        msg = {"source_not_allowed": "This product comes from a source the device does not trust.",
               "manifest_required": "This version of the app is too old for the device. Update the "
                                    "noknok app, then try again. (manifest_required)",
               }.get(res.get("reason"))
        if (res.get("error") or "").startswith("bad "):        # DEV-493
            msg = "The device did not accept this setup (%s)." % res["error"]
        if msg:
            return Response(request, HTML_SETUP.replace("<p>", '<p style="color:#c00">%s</p><p>' % msg, 1),
                            content_type="text/html")
        if res.get("accepted") is False:
            msg = ('<p style="color:#c00">Your device cannot see the network "%s". '
                   'Check the name, or move the device closer to the router.</p>'
                   % ssid.replace("<", "&lt;"))
            return Response(request, HTML_SETUP.replace("<p>", msg + "<p>", 1),
                            content_type="text/html")
        return Response(request, HTML_SUCCESS % AP_SSID, content_type="text/html")

    # ── Role assignment endpoints (v0.8) ─────────────────────────────────────
    # Called by the noknok app BEFORE /connect, while the phone is on the
    # noknok-setup AP. Transport-agnostic: no AP-specific logic lives here.

    @server.route("/roles/assign", POST)
    def _roles_assign(request: Request):
        """Detect which module the customer touches AND save the role in ONE
        round-trip. Avoids a fragile second request (the old /roles/save, gone since 0.129) right
        after the long blocking detect, which could fail against a single-client
        server that just came out of a multi-second block.
        Form fields:
          role_id     : role to assign (e.g. "ok_button")
          module_type : "knob", "led_button", or "buzzer"
          exclude     : optional comma-separated uid_hex of already-assigned modules
        Response JSON: {"uid": "<hex>", "saved": true} on success,
                       {"uid": "<hex>", "saved": false} if detected but write failed,
                       or {"timeout": true} if nobody interacted in time."""
        no = _legacy_refused(request)
        if no:
            return no
        form = request.form_data
        role_id = (_url_decode(form.get("role_id") or "").strip()
                   if form else "")
        module_type = (_url_decode(form.get("module_type") or "").strip()
                       if form else "")
        exclude_raw = (_url_decode(form.get("exclude") or "").strip()
                       if form else "")
        exclude = [u.strip() for u in exclude_raw.split(",") if u.strip()] \
            if exclude_raw else []

        return _json(request, _do_roles_assign(role_id, module_type, exclude))

    # Captive-portal probe paths: serving the setup page (instead of the
    # expected 204/empty) makes iOS/Android/Windows show a "Sign in to
    # network" prompt that opens our page automatically.
    @server.route("/hotspot-detect.html")        # iOS / macOS
    @server.route("/library/test/success.html")  # iOS fallback
    @server.route("/generate_204")               # Android
    @server.route("/gen_204")                    # Android
    @server.route("/ncsi.txt")                   # Windows
    @server.route("/connecttest.txt")            # Windows
    @server.route("/canonical.html")             # Firefox
    @server.route("/redirect")                   # generic
    def _captive(request: Request):
        log(f"[http] captive probe {request.path} — serving setup page")
        return Response(request, HTML_SETUP, content_type="text/html")

# ── AP provisioning ────────────────────────────────────────────────────────────

def _join_failed(ssid, reason, attempts, detail):
    """Remember a failed setup join for hello (RAM only) and tell the customer
    on the device itself: buzzer/LED Buttons if present, and the Pico's own LED
    (DEV-100). The hotspot comes back right after."""
    global _last_join
    _last_join = {"join_id": pending.get("join_id"), "ssid": ssid, "ok": False,
                  "reason": reason, "attempts": attempts, "detail": detail}
    _field_alerts.append("wifi join failed: %s" % reason)
    _ble_event("failed", reason=reason, attempts=attempts)
    alert_customer()
    _blink_onboard_led()

# ── BLE setup carrier (DEV-274; ESP32-S3 brains only) ──────────────────────────
# Boards whose CircuitPython has native BLE (ESP32-S3; NOT the Pico W / Pico 2 W)
# also offer setup over Bluetooth LE: the same Dispatcher ops as POST /rpc, carried
# over the Nordic UART Service and encrypted (noknok_ble_session: X25519 + setup code
# (PoP), AES-CTR + HMAC). Only `hello` is answered on a plaintext link. The phone never
# has to leave its own WiFi. Advertised name = the hotspot name.
# Started ONLY in setup mode (inside run_ap_provisioning), and setup mode is only ever
# left through nk.hard_reset(): no supervisor.reload() is reachable after the start,
# and the adapter is never disabled (both hard-fault on CircuitPython with BLE up).
# settings.toml: NOKNOK_BLE = 0 turns it off; NOKNOK_BLE_POP = "<code>" sets the setup
# code (default BLE_POP_DEFAULT until per-device label codes exist, decision 19 Nov 2026).
BLE_POP_DEFAULT = "4242"
BLE_DEAD_RESET_S = 30    # BLE stack errors for this long -> reset the brain
_ble = None
_hotspot_up = None       # DEV-324: None = not in setup mode; True/False = setup mode with/without hotspot

# ── Setup routes (DEV-324) ──────────────────────────────────────────────────────
# The customer picks the route in the app; the brain only says which ones it has.
# Both run together in setup mode (S3-Zero soak 25 Nov 2026: 24 h hotspot + BLE,
# 1440/1440 sessions), so there is no mode switch. NOKNOK_HOTSPOT = 0 is a TEST switch
# (BLE only); the hotspot still starts when BLE is unavailable or failed to start.

def _hotspot_wanted():
    return str(nk.env("NOKNOK_HOTSPOT", "1")).strip() != "0"

def _ble_wanted():
    """BLE allowed by the board profile and settings (not: started)."""
    if str(nk.env("NOKNOK_BLE", "1")).strip() == "0":
        return False
    return nk._board is None or "ble" in nk._board.profile()["setup"]

def _setup_routes():
    """`hello.setup.routes`. In setup mode: the routes running now. Otherwise: the
    routes a setup mode on this brain would offer. Never empty (hotspot fallback)."""
    if _hotspot_up is not None:
        r = ["hotspot"] if _hotspot_up else []
        if _ble is not None:
            r.append("ble")
        return r
    ble = _ble_wanted() and nk._board is not None
    r = ["hotspot"] if (_hotspot_wanted() or not ble) else []
    if ble:
        r.append("ble")
    return r
_ble_err_next = 0
_ble_err_since = None    # monotonic time of the first BluetoothError in a row

def _start_ble_setup():
    global _ble
    if _ble is not None or not _ble_wanted():
        return                                       # DEV-320: Pico: no BLE, hotspot only
    try:
        import noknok_ble
        if not noknok_ble.available():
            return                                   # Pico: no native BLE, hotspot only
        pop = _setup_code() or str(nk.env("NOKNOK_BLE_POP", "") or "").strip() or BLE_POP_DEFAULT
        _ble = noknok_ble.BleCarrier(rpc.dispatcher(), AP_SSID, log, pop=pop.encode())
        _ble.start()
        log("[ble] setup over Bluetooth LE as '%s' (noknok_ble %s, code %s)"
            % (AP_SSID, noknok_ble.__version__,
               "default" if pop == BLE_POP_DEFAULT else "set"))
    except Exception as e:
        _ble = None
        log(f"[ble] setup carrier not started ({e!r}) - hotspot only")

# DEV-398: the module search of setup mode. The first one starts as soon as the setup pages are up,
# while the customer still joins the hotspot; the app asks for another one with `setup.search`.
_search = None                   # None = not started, "searching", "done", "failed"
_search_due = True

def _repair_before_setup():
    """DEV-479: a wiped brain whose modules kept their addresses has to restart them, and itself
    when a PicoHub is among them. Do it before the hotspot opens: a phone that joined at once was
    thrown off. Nothing to repair (the usual case) = one quick look. Never stops the setup."""
    c = None
    try:
        c = nk.Conductor()
        if c.orphans():
            log("[ap] modules from before the wipe: repairing their addresses before the hotspot opens")
            c.enumerate()                # with a PicoHub this ends in a hard reset
    except Exception as e:
        log(f"[ap] address check skipped ({e!r})")
    if c is not None:
        try:
            c.deinit()
        except Exception:
            pass

def _setup_search():
    global _search, _search_due
    _search_due, _search = False, "searching"
    nk.clear_active_set()                    # a full search, not only for the modules seen before
    _release_conductor()
    nk.search_hook = _serve_setup
    nk.may_reset = lambda: not pending["ready"]      # DEV-479: accepted data must not get lost
    try:
        c = get_conductor(own_search=True)
    finally:
        nk.search_hook = nk.may_reset = None
    _search = "failed" if c is None else "done"

def _h_setup_search(args, msg):
    """Search the modules again in setup mode, without a restart. The reply comes at once; the
    result is `hello.setup.search`, then `status.modules`."""
    global _search, _search_due
    if not _in_setup():
        raise rpc.RpcError("setup mode only")
    if _search != "searching":
        _search_due, _search = True, "searching"
    return {"search": _search}

def _serve_setup():
    """One service pass in setup mode: the HTTP /rpc carrier (+ deferred work)
    and, where present, the BLE carrier."""
    rpc.service(force=True)
    _poll_ble()
    signal_tick()

def _poll_ble():
    global _ble_err_next, _ble_err_since
    if _ble is None:
        return
    try:
        _ble.poll()
        _ble_err_since = None
    except Exception as e:
        now = time.monotonic()
        if now >= _ble_err_next:                     # one line per 10 s at most
            _ble_err_next = now + 10
            log(f"[ble] poll error: {e!r}")
        # Exploration soak (Nov 2026): a dead BLE stack (BluetoothError, e.g. 0x0207)
        # never recovers by itself; only a reset frees it. Without this the brain
        # would sit in setup mode with BLE dead forever.
        if type(e).__name__ == "BluetoothError":
            if _ble_err_since is None:
                _ble_err_since = now
            elif now - _ble_err_since > BLE_DEAD_RESET_S and not pending["ready"]:   # DEV-479
                event("[BLE] stack dead for %d s - reset" % BLE_DEAD_RESET_S)
                nk.hard_reset()

def _ble_event(state, **extra):
    """Push the setup join state to a BLE app with an encrypted session (no-op
    otherwise): {"event": "join", "state": joining|connected|failed, "join_id", ...}.
    The HTTP app cannot get these (its hotspot is down during the join); a BLE link
    survives the join, so the app sees "connected" before the brain resets."""
    if _ble is None:
        return
    msg = {"event": "join", "state": state, "join_id": pending.get("join_id")}
    msg.update(extra)
    if _ble.push(msg):
        log(f"[ble] pushed join state '{state}'")

SETUP_RETRY_OFFLINE_S = 300          # DEV-437: the router is often later than the brain after a power cut
SETUP_RETRY_FAILED_S  = 3600         # online, but the download failed: 1 h, 2 h, 4 h ... at most 1 day
ROUNDS_NVM_INDEX = 29                # one byte: failed rounds in a row (each one writes the Store)

def _setup_rounds(n=None):
    """Read, or set, the number of failed rounds (0..5; anything else counts as 0)."""
    try:
        have = microcontroller.nvm[ROUNDS_NVM_INDEX]
        have = have if have <= 5 else 0
        if n is not None and n != have:
            microcontroller.nvm[ROUNDS_NVM_INDEX] = have = n
        return have
    except Exception:
        return 0

def _failed_wait_s():
    n = _setup_rounds()
    _setup_rounds(min(n + 1, 5))
    return min(SETUP_RETRY_FAILED_S << n, 86400)

def run_ap_provisioning(retry_s=None):
    """
    Start a WiFi hotspot + HTTP server and wait for credentials.
    Retries (restarts the AP) if the WiFi join fails.
    retry_s (DEV-437): a set-up brain without its product restarts to try again after so many
    seconds without an app request.
    """
    _free_tls_room()                     # DEV-331: TLS / product get the block
    _rewifi_off()                        # DEV-418: this is the real setup
    _repair_before_setup()               # DEV-479: its restart comes before the hotspot
    global _hotspot_up                   # DEV-324 (after the line above: test_dev331 checks it is first)
    while True:  # outer loop lets us rebuild the AP after a failed WiFi attempt
        _scan_before_ap()
        register_ops()
        set_signal("waiting")            # DEV-390: moved on by _serve_setup()
        # DEV-324: NOKNOK_HOTSPOT = 0 (test switch) -> BLE only, but only when BLE is up.
        if not _hotspot_wanted():
            _start_ble_setup()
            if _ble is None:
                log("[ap] NOKNOK_HOTSPOT = 0 ignored: Bluetooth LE setup is not running")
        _hotspot_up = _hotspot_wanted() or _ble is None
        if _hotspot_up:
            code = _setup_code()
            if code:                         # DEV-398: WPA2 only (the S3 would also offer WPA)
                wifi.radio.start_ap(ssid=AP_SSID, password=code,
                                    authmode=(wifi.AuthMode.WPA2, wifi.AuthMode.PSK))
            else:
                wifi.radio.start_ap(ssid=AP_SSID)
            ap_ip = str(wifi.radio.ipv4_address_ap)
            log(f"[ap] Hotspot started: '{AP_SSID}' ({'setup code needed' if code else 'open'}) — http://{ap_ip}")

            pool   = socketpool.SocketPool(wifi.radio)
            # One listener on port 80 (plain http://192.168.4.1 must work): the
            # /rpc carrier plus the legacy routes and captive-portal pages on the
            # same adafruit_httpserver Server.
            server = rpc.start_http(pool, port=80, logfn=log).server
            register_routes(server)
            log(f"[ap] HTTP server listening — open http://{ap_ip}  (/rpc + legacy routes)")
        else:
            log("[ap] No hotspot (NOKNOK_HOTSPOT = 0) — setup over Bluetooth LE only")
        _start_ble_setup()                   # DEV-274: ESP32-S3 only; once, stays up across AP rebuilds
        log("[ap] setup routes: %s" % "+".join(_setup_routes()))

        # Reset state and serve requests until credentials arrive
        pending["ready"] = False
        last_beat = opened = time.monotonic()
        while not pending["ready"]:
            _serve_setup()                   # poll + deferred work (reboot etc.), HTTP + BLE
            if _search_due:
                _setup_search()              # DEV-398: pages and Bluetooth are served meanwhile
            now = time.monotonic()
            if now - last_beat > 5:
                log("[ap] waiting for setup… (server alive)")
                last_beat = now
            if retry_s and not pending["ready"] and now - max(opened, rpc.last_request()) > retry_s \
                    and not wifi.radio.stations_ap:
                log("[ap] nobody is setting up - restarting to try the saved WiFi again")
                nk.hard_reset()
            time.sleep(0.01)

        # Credentials received. DEV-141: keep the hotspot and the server up
        # until the app acks the reply (hello args.ack) or REPLY_GRACE_S runs
        # out (browser form, older app), so a lost frame can be retransmitted.
        end = time.monotonic() + REPLY_GRACE_S
        while time.monotonic() < end and not pending.get("acked"):
            _serve_setup()
            time.sleep(0.01)
        if pending.get("acked"):
            log("[ap] App confirmed the reply — dropping the hotspot")
            for _ in range(20):              # ~0.2 s: let the ack's own reply leave
                _serve_setup()
                time.sleep(0.01)
        else:
            log(f"[ap] No ack from the app within {REPLY_GRACE_S} s — continuing")
        ssid = pending["ssid"]
        pw   = pending["password"]
        su   = pending["script_url"]
        mf   = pending["module_firmware"]
        pid  = pending["product_id"]

        rpc.stop_http()                          # listener dies with the AP
        if _hotspot_up:
            _stop_ap()
            log("[ap] Hotspot stopped — attempting WiFi join")
        else:
            log("[ap] attempting WiFi join")
        _ble_event("joining", ssid=ssid)     # DEV-274: BLE is not served during the join

        # The Pico W radio often fails the FIRST join right after AP mode with
        # "Unknown failure 205", then succeeds on a retry. Try a few times
        # before giving up — otherwise a transient blip kicks the user back to
        # re-entering credentials in the app.
        joined = False
        reason = None
        reasons = []
        detail = None
        attempts = 0
        for attempt in range(1, 4):
            attempts = attempt
            log(f"[ap] WiFi join attempt {attempt}/3")
            set_signal("busy")           # DEV-390: the join blocks; "waiting" again if it fails
            if connect_wifi(ssid, pw):
                joined = True
                break
            reason = _join_reason(_wifi_error)
            detail = _wifi_error
            reasons.append(reason)
            if reason == "auth":
                break               # a wrong password does not get better (DEV-100)
            if attempt >= 2 and _timeout_means_auth(ssid, reasons):
                reason = "auth"     # DEV-411: Pico 2 W wrong password = time-outs only
                detail = "%s (timed out twice on a strong network: wrong password?)" % detail
                break
            if attempt < 3:
                time.sleep(3)

        if joined:
            # Credentials verified. Save them, then do a FULL hardware reset.
            # We do NOT download here: this radio was just in AP mode, and the
            # AP->STA transition (without a chip reset) leaves DNS broken.
            # A hardware reset brings the radio up clean in STA-only mode, and
            # main() will then connect + download on the fresh boot.
            if save_wifi_credentials(ssid, pw, su, mf, pid, pending.get("manifest_url")):
                _install_settings(pending["config_defaults"])
                if _search is not None:      # DEV-398: a module plugged in after the setup search
                    nk.clear_active_set()    # is found by a full search at the product's first start
                log("[boot] Credentials saved — hardware reset into WiFi mode")
                _ble_event("connected", ip=str(wifi.radio.ipv4_address),
                           device=rpc.device_name())
                end = time.monotonic() + 2   # let the success page / BLE event flush
                while time.monotonic() < end:
                    _poll_ble()
                    time.sleep(0.05)
                nk.hard_reset()               # radio off first (DEV-172)
                return
            # Filesystem read-only (drive visible to a PC): the app already saw
            # the success page, so say it loudly here and offer setup again
            # rather than reboot into a brain that has nothing saved.
            event("[CFG] E5 provisioning NOT saved — filesystem read-only "
                  "(settings.toml NOKNOK_USB_DRIVE = 1?)")
            _join_failed(ssid, "not_saved", attempts, "filesystem read-only")
            pending["ready"] = False
            time.sleep(1)
            # loop back to top -> start_ap again
        else:
            # WiFi join failed after all retries — restart the AP so the user
            # can retry. We do NOT supervisor.reload() here: a soft reload leaves
            # the CYW43 radio in a state where AP mode no longer works.
            log(f"[ap] WiFi join failed ({reason}, {attempts} attempt(s)) — "
                "restarting hotspot for retry")
            _leave_failed_wifi()
            _join_failed(ssid, reason, attempts, detail)
            pending["ready"] = False
            time.sleep(1)
            # loop back to top -> start_ap again

# ── Module firmware OTA (v0.10) ─────────────────────────────────────────────────

def _release_conductor():
    """Free the cached Conductor's I2C buses (A and B) so product.py can create
    its own. busio.I2C can only own the pins once per process — without this, the
    product script's Conductor() would collide with the one code.py created here."""
    global _conductor
    if _conductor is not None:
        try:
            _conductor.deinit()
        except Exception:
            pass
        _conductor = None

# ── Room for the boot's TLS work (DEV-331) ──────────────────────────────────────
# On the Pico, mbedtls (HTTPS) allocates its record buffers from the Python heap: one
# free block of ~17 KB plus room for the handshake. The Store's first load (a JSON parse
# of the ~4 KB nvm record) spreads its objects through the one big free block the heap
# has after the imports (bench, Pico 2 W, code.py 0.62: largest block 135 KB before the
# load, 19 KB after it and still 19 KB at the registry fetch -> "module registry
# unavailable (MemoryError())" on every boot). gc.collect() cannot move live objects.
# So main() takes one block BEFORE the Store is first used; the Store's objects then
# land elsewhere, and the block is freed, as one hole, right before the TLS work.
# Size: the open connection holds ~40 KB and grows by ~15 KB at its first reuse (the
# index fetches); with 48 KB the reuse found no room and adafruit_requests' send loop
# spun forever on EAGAIN (bench: hang at the 2nd-4th index). 64 KB ran all 9 fetches.
# Freed at the latest when the product, the setup hotspot or safe idle starts.
# ESP32-S3: mbedtls uses the ESP-IDF heap, not the Python heap: no block taken there.
TLS_ROOM_BYTES = 64 * 1024
_tls_room = None

def _hold_tls_room():
    """Take the TLS block (RP2 brains only). Call before the Store's first use."""
    global _tls_room
    try:
        if nk._board is not None:
            rp2 = str(nk._board.profile()["family"]).startswith("rp2")
        else:
            rp2 = sys.platform.startswith("RP2")   # RP2040, RP2350
        if rp2 and _tls_room is None:
            _tls_room = bytearray(TLS_ROOM_BYTES)
    except MemoryError:
        _tls_room = None                       # no room even now: boot as before

def _free_tls_room():
    """Give the TLS block back as one free hole (idempotent)."""
    global _tls_room
    if _tls_room is not None:
        _tls_room = None
        gc.collect()

# ── TLS runs (DEV-335 / DEV-334) ────────────────────────────────────────────────
# The 64 KB block above must NEVER be taken in a VM that then runs the product.
# Bench, Pi4RFID, code.py 0.66, Smart Lamp Maxi + LEDs 16x (4 Dec 2026): taking it, even
# only over the Store load and freed again before the WiFi join, left the brain deaf on
# every boot ~1 s after the product started (no ARP answer, no ping, no /rpc, while
# wifi.radio.connected stayed True and the product ran). Without the block: reachable
# for the whole run (125/125 pings). The block does not come from the existing Python
# heap: CircuitPython adds a NEW 64 KB heap area for it (gc total 278 KB -> 344 KB),
# taken from the memory the WiFi stack and the USB host share; once the USB host has
# come up in the boot Conductor that VM's network stack no longer receives. The same
# VM is where the product crashed with MemoryError (3112 / 2207 bytes) after the PicoHub
# hard reset (DEV-334). gc.collect() cannot undo it; a fresh VM does.
# So the block is held only in a "TLS run": a boot that finds TLS work to do (the daily
# module update check, a product switch, a missing product) sets nvm[25] and reloads;
# the next run takes the block before the Store, does the TLS work, and then always
# reloads (or hard-resets) before the product, with the post-OTA marker set so the pass
# is not repeated. Costs one reload (~5 s) only on those boots; every other boot, and
# every product, runs in a VM that never held the block.
TLS_RUN_NVM_INDEX = 25               # one byte; free (0 crash, 1-4 OTA time, 5 post-OTA, 6-22 safe mode, 24 USB crash)
TLS_RUN_MAGIC     = 0x5A
_tls_run          = False            # this run IS a TLS run (block held, no product here)

def _take_tls_run_marker():
    """True (and clears it) when the previous run asked for a TLS run."""
    try:
        if microcontroller.nvm[TLS_RUN_NVM_INDEX] == TLS_RUN_MAGIC:
            microcontroller.nvm[TLS_RUN_NVM_INDEX] = 0
            return True
    except Exception:
        pass
    return False

def _need_tls_run(why):
    """Called where TLS work starts. In a TLS run: return (the block is ready). Else ask
    for one and reload (never returns); if the marker cannot be written, carry on here
    without the block (the pre-0.63 behaviour) rather than loop."""
    if _tls_run:
        return
    try:
        microcontroller.nvm[TLS_RUN_NVM_INDEX] = TLS_RUN_MAGIC
    except Exception as e:
        log(f"[boot] cannot set the TLS-run marker ({e!r}) — {why} without the TLS room")
        return
    _release_conductor()
    log(f"[boot] {why} — reloading into a TLS run (DEV-335)")
    supervisor.reload()

# Official module registry: module type -> where that module publishes its
# firmware index. One fetch, and the only place a module repo's location is
# written down — adding a module type is a line in that file, not a Pico update.
MODULE_REGISTRY_URL = ("https://raw.githubusercontent.com/buildwithnoknok/"
                       "Ecosystem/main/software/modules.json")


def _download_json(session, url, timeout=20):
    """Fetch and parse a small JSON document. Raises on anything unexpected."""
    resp = session.get(url, timeout=timeout)
    try:
        if resp.status_code != 200:
            raise ValueError("HTTP %d" % resp.status_code)
        return resp.json()
    finally:
        resp.close()


_image_record = None     # DEV-59: the record of the release to reach: the image's, or the one a module stayed behind (DEV-505)

def _firmware_from_release(session, module_firmware):
    """DEV-397: what _resolve_module_firmware() answers on a brain that takes only signed parts:
    the module firmware and bootloaders of the INSTALLED release, from its signed record. DEV-59: on no
    release (flashed by cable) those of the release the image was built for. Without a number, a
    record or a good signature nothing is updated."""
    global _image_record
    _image_record = None
    behind = nk.release_behind()         # DEV-505: a module stayed behind: that release is the one to reach
    fresh = behind or _release() == "unknown"
    number = behind["to"] if behind else nk.image_release() if fresh else _release()
    if not number:
        log("[fw] signed parts only, and no release installed yet — no firmware will be installed")
        return {}, None
    import noknok_release as nr
    if behind and (nr.vtuple(nk.image_release(), 3) or ()) > (nr.vtuple(number, 3) or ()):
        number = nk.image_release()      # a newer image was put on by cable since
    try:
        rec = nr.fetch(session, number)
        if _signed_only() and not rec["signed"]:
            raise nr.ReleaseError("not signed")
    except Exception as e:
        log(f"[fw] release record not used ({e!r}) — no firmware will be installed")
        return {}, None
    if fresh:
        _image_record = rec
    specs = nr.module_specs(rec)
    return {t: specs[t] for t in module_firmware or {} if t in specs}, nr.stage1_specs(rec)

def _store_image_release():
    """DEV-59: after the module check of a brain on no release: when every part is at the release of its image, store
    the number. Otherwise it stays "unknown", the modules are noted (DEV-505) and the next check tries again.
    The same for a release that a module stayed behind. Never raises."""
    global _image_record
    rec, _image_record = _image_record, None
    if rec is None or _hard_reset_why:           # a USB module is not done yet: the next check looks again
        return
    try:
        import noknok_release as nr
        import noknok_update as nu
        c = get_conductor()
        if c is None:
            return
        rows = nr.collect(c, rec)
        left = nr.settle(rec, rows, nu.brain_now(globals()), nu._lost(globals(), (), rows))
        if left:
            log("[fw] not on release %s yet: %s" % (rec["noknok"], ", ".join(str(r["name"]) for r in left)))
        else:
            event("[FW] this brain is on noknok %s" % rec["noknok"])
    except Exception as e:
        log(f"[fw] release number not stored ({e!r})")


def _resolve_module_firmware(session, module_firmware):
    """Turn the manifest's floors into concrete firmware to install.

    In:  {"buzzer": {"min": "3.3.1"}}                    (the product manifest)
    Out: {"buzzer": {"version": "3.5.0", "url": "...", "layout": 2}}
                                                          (what to actually flash)

    Module firmware is backwards compatible, so a product does not pin a version
    — it states the oldest it works against and takes whatever the module
    currently publishes. The current version lives in the module's own repo next
    to the binary (firmware/index.json), which is what stops the version and the
    bytes drifting apart. See Ecosystem/software/firmware-index.md.

    Every failure here is a safe no-op: a type we cannot resolve is simply left
    out, so firmware_report() sees no required version and flashes nothing."""
    if _signed_only() or _release() != "unknown" or nk.release_behind():    # DEV-397: index.json on main is not signed.
        # DEV-396: a brain on a release repairs to that release, never to something newer
        return _firmware_from_release(session, module_firmware)
    # Boot-time budget. This runs on every connected boot, before the product
    # starts, so a slow or absent uplink must cost seconds, not the sum of every
    # timeout. If the registry itself is not reachable quickly, the whole pass is
    # skipped and the product starts; the next boot tries again.
    try:
        registry_doc = _download_json(session, MODULE_REGISTRY_URL,
                                      timeout=REGISTRY_TIMEOUT_S) or {}
    except Exception as e:
        log(f"[fw] module registry unavailable ({e!r}) — no firmware will be installed")
        return {}, None
    if int(registry_doc.get("format", 1)) > INDEX_FORMAT:
        log(f"[fw] registry format {registry_doc.get('format')} is newer than this brain "
            f"understands ({INDEX_FORMAT}) — no firmware will be installed")
        return {}, None
    registry = registry_doc.get("modules", {})
    stage1   = _resolve_stage1(session, registry_doc)

    resolved = {}
    for mtype, spec in (module_firmware or {}).items():
        minimum = spec.get("min") if isinstance(spec, dict) else None
        entry   = registry.get(mtype)
        if not entry or not entry.get("index"):
            log(f"[fw] {mtype}: not in the module registry — skipping")
            continue
        try:
            index = _download_json(session, entry["index"], timeout=INDEX_TIMEOUT_S) or {}
        except Exception as e:
            log(f"[fw] {mtype}: index fetch failed ({e!r}) — skipping")
            continue

        if int(index.get("format", 1)) > INDEX_FORMAT:
            log(f"[fw] {mtype}: index format {index.get('format')} is newer than this "
                f"brain understands — skipping")
            continue
        version = index.get("version")
        url     = index.get("url")
        if not version or not url:
            log(f"[fw] {mtype}: index is missing version/url — skipping")
            continue

        # The floor guards one case: a product published against a firmware
        # feature that has not actually shipped. It should never fire.
        if minimum and _semver_lt(version, minimum):
            log(f"[fw] {mtype}: published {version} is older than the product's "
                f"minimum {minimum} — skipping")
            continue

        # No image without its checksum (code.py 0.77): the download check and the cache
        # sidecar skip a value that is None, so an index without size/crc32 used to put an
        # unchecked image on the module. Every published index has both (13 Dec 2026).
        if index.get("size") is None or index.get("crc32") is None:
            log(f"[fw] {mtype}: index has no size/crc32 — skipping (an image is never "
                f"installed unchecked; add them to firmware/index.json)")
            continue
        resolved[mtype] = {"version": version, "url": url,
                           "layout": index.get("layout"),
                           "size":   index.get("size"),
                           "crc32":  index.get("crc32")}
        log(f"[fw] {mtype}: current is {version} (min {minimum or 'none'}, "
            f"layout {index.get('layout', '-')})")
    return resolved, stage1


def _resolve_stage1(session, registry_doc):
    """The current stage-1 bootloaders, from the registry's `bootloader.stage1`:
    {layout: {version, url, layout, size, crc32}}, empty if none usable.

    Registry 2.0.0 (DEV-128) lists one stage-1 per chip family:
    `{"CH32V003": {repo, index}, "CH32X035": {repo, index}}`. The brain matches
    them to a module BY LAYOUT (the module's own reported layout), never by name
    or module type. The 1.x shape (one `{repo, index}`) is still read, as one
    entry. All five index fields are required — a bootloader update destroys
    the app region and there is no rollback, so nothing about it is guessed.
    One family failing to resolve skips only that family."""
    st = (registry_doc.get("bootloader") or {}).get("stage1")
    if not isinstance(st, dict) or not st:
        return {}
    entries = [("stage1", st)] if "index" in st else list(st.items())
    out = {}
    for chip, entry in entries:
        if not isinstance(entry, dict) or not entry.get("index"):
            continue
        try:
            idx = _download_json(session, entry["index"], timeout=INDEX_TIMEOUT_S) or {}
        except Exception as e:
            log(f"[bl] {chip} stage-1 index fetch failed ({e!r}) — skipped")
            continue
        if int(idx.get("format", 1)) > INDEX_FORMAT:
            log(f"[bl] {chip} stage-1 index format is newer than this brain understands — skipped")
            continue
        missing = [k for k in ("version", "url", "layout", "size", "crc32") if idx.get(k) is None]
        if missing:
            log(f"[bl] {chip} stage-1 index is missing {missing[0]} — skipped")
            continue
        lay = int(idx["layout"])
        if lay in out:
            log(f"[bl] {chip} stage-1: layout {lay} already listed — ignored")
            continue
        log(f"[bl] current {chip} stage-1 is {idx['version']} (layout {lay})")
        out[lay] = {"version": idx["version"], "url": idx["url"], "layout": lay,
                    "size": idx["size"], "crc32": idx["crc32"], "chip": chip}
    return out


def _semver3(s):
    try:
        return tuple(int(x) for x in str(s).split("."))[:3]
    except (ValueError, AttributeError):
        return None


def _s1_slot(layout):
    """Cache slot of the stage-1 for a layout: one per chip family (DEV-128)."""
    return "stage1_%d" % layout


def _last_fw_line(uid):
    """The newest [FW] event of a module: the one that decides its alert (noknok_alerts)."""
    for l in reversed(events()):
        if "[FW]" in l and "uid=" + uid in l:
            return l
    return ""


def _stage1_allowed(c, entry, have, version):
    """DEV-359: True only when the module says that its flash is NOT read-protected.

    On a protected chip a new stage-1 leaves the module dead until it gets a clamp.
    Unknown (module firmware too old to say) counts as protected.
    Protected = alert E11 in the app, and buzzer / red flash once per published version.
    Unknown = log only: every module is unknown until its firmware answers 0xB5, and
    nobody at home could do anything about it."""
    mtype, uid = entry["type"], entry["uid"]
    state = c.flash_protection(entry)
    if state == "off":
        return True
    if state != "on":
        log(f"[bl] {mtype} {uid}: stage-1 {'.'.join(map(str, have))} -> {version} NOT SENT "
            f"(read protection unknown)")
        return False
    line = f"[FW] E11 {mtype:<11} uid={uid} refused: bootloader {version}, flash is read-protected"
    if not any(line in l for l in events()):
        _field_alerts.append("read-protected %s" % uid)
    if line not in _last_fw_line(uid):       # an app update since then took the alert away
        event(line)
    return False


def _stage1_current(mtype, uid, have):
    """The module has the published stage-1: take an E11 for its read protection back."""
    if uid and "flash is read-protected" in _last_fw_line(uid):
        event(f"[FW]    {mtype:<11} uid={uid}  bootloader {'.'.join(map(str, have))} is current")


def _stage1_pass(c, s1_by_layout):
    """Bring every I2C module's stage-1 bootloader up to the published version.

    This is what makes DEV-31's promise real in the field: a bootloader bug
    found after the batch ships is fixed over the air, not with a clamp.

    `s1_by_layout` = {layout: published stage-1} (one per chip family, DEV-128).
    Each module gets the stage-1 whose layout EQUALS the layout it reports
    itself; no match -> skipped silently (another chip family, or an older
    registry). A V003 module can therefore never receive the X035 image or the
    other way round.

    Rules, all from the runbook (Ecosystem/software/bootloader-update.md):
      - same transfer as an app update, then the app is pushed back — so the
        module's CURRENT app image must be in the cache, for the SAME layout;
      - a cross-layout stage-1 is refused by the module itself (error 8), so
        it is never offered here;
      - a legacy monolithic bootloader (no 0xB1) cannot self-update — SWD only;
      - only a module that says its flash is not read-protected (DEV-359).
    Reading a module's stage-1 version costs a bootloader round-trip and a
    re-enumeration, so it is done once per module and remembered as "bl" in
    the Conductor's saved state (the Store, not a file); after that a newer
    published stage-1 is a free compare."""
    if not s1_by_layout:
        return
    s1_cache = {}                 # layout -> (image, meta) or None, read lazily

    def s1_for(layout):
        if layout not in s1_cache:
            s1 = s1_by_layout[layout]
            try:
                img, meta = _cache_read(_s1_slot(layout))
                if meta.get("version") != s1["version"]:
                    log(f"[bl] cache holds stage-1 (layout {layout}) {meta.get('version')}, "
                        f"current is {s1['version']} (fetch failed?) — skipped")
                    s1_cache[layout] = None
                else:
                    s1_cache[layout] = (img, meta)
            except ValueError as e:
                log(f"[bl] no usable stage-1 image (layout {layout}) in the cache ({e}) — skipped")
                s1_cache[layout] = None
        return s1_cache[layout]

    targets = []
    for list_attr, mf_key in c._FW_GROUPS:
        for m in getattr(c, list_attr, []):
            targets.append((mf_key, getattr(m, "_uid_hex", None)))

    for mf_key, uid in targets:
        m = c.by_uid(uid) if uid else None
        if m is None:
            continue
        entry = {"bus": "i2c", "address": m.address, "uid": uid, "type": mf_key,
                 "i2c_bus": getattr(m, "i2c_bus", "A")}      # DEV-316: bus B modules
        if not hasattr(m, "bootloader"):
            log(f"[bl] {mf_key} {uid}: reading stage-1 version (once)")
            _hub_bl_visit(mf_key)
            try:
                c.bootloader_version(entry)         # sets m.bootloader, saves state
            except Exception as e:
                log(f"[bl] {mf_key} {uid}: could not read bootloader ({e!r})")
                continue
            m = c.by_uid(uid)
            if m is None:
                continue
        bl = getattr(m, "bootloader", None)
        if bl is None:
            log(f"[bl] {mf_key} {uid}: legacy monolithic bootloader — cannot self-update (SWD)")
            continue
        have = (bl[1], bl[2], bl[3])
        layout = bl[4] if len(bl) > 4 and bl[4] else None
        s1 = s1_by_layout.get(layout)
        if s1 is None:
            continue              # no published stage-1 for this layout: not ours
        want = _semver3(s1["version"])
        if want is None:
            continue
        if have >= want:
            _stage1_current(mf_key, uid, have)
            continue
        got = s1_for(layout)
        if got is None:
            continue
        s1_image, s1_meta = got
        try:
            # DEV-205: the app is read from its cache FILE page by page (a 14 KB PicoHub
            # app as one bytes object is a MemoryError on a booted brain, seen in the
            # DEV-128 bench run). The stage-1 image itself is ~3 KB and stays in RAM.
            from noknok_fetch import open_cached
            app_meta = _cache_meta(mf_key) or {}
            app_image = open_cached(_cache_paths(mf_key)[0], app_meta)
        except ValueError as e:
            log(f"[bl] {mf_key} {uid}: no cached app to restore after the update ({e}) — skipped")
            _field_alerts.append("stage-1 no app %s" % uid)
            continue
        if app_meta.get("layout") != s1["layout"]:
            log(f"[bl] {mf_key} {uid}: cached app is layout {app_meta.get('layout')}, "
                f"stage-1 is layout {s1['layout']} — skipped")
            continue

        m = c.by_uid(uid)
        entry = {"bus": "i2c", "address": m.address, "uid": uid, "type": mf_key,
                 "i2c_bus": getattr(m, "i2c_bus", "A")}      # DEV-316: bus B modules
        if not _stage1_allowed(c, entry, have, s1["version"]):
            continue
        log(f"[bl] {mf_key} {uid}: stage-1 {'.'.join(map(str, have))} -> {s1['version']}, "
            f"then restoring app {app_meta.get('version')}")
        try:
            _hub_bl_visit(mf_key)
            res = c.stage1_update(entry, s1_image, app_image)
            after = res.get("after")
            ok = bool(after) and (after[1], after[2], after[3]) == want and res.get("app_restored")
        except Exception as e:
            after, ok = None, False
            log(f"[bl] {mf_key} {uid}: stage-1 update FAILED ({e!r})")
        # stage1_update() itself remembers the new "bl" since noknok.py 1.20 (DEV-106).
        if ok:
            event(f"[BL]    {mf_key:<11} uid={uid}  stage-1 {'.'.join(map(str, have))} -> "
                  f"{s1['version']}  OK (app {app_meta.get('version')} restored)")
        else:
            event(f"[BL]    {mf_key:<11} uid={uid}  stage-1 {'.'.join(map(str, have))} -> "
                  f"{s1['version']}  FAIL (after={after})")
            _field_alerts.append("stage-1 update failed %s" % uid)


# Chip families whose stage-1 goes over USB (DEV-298); everything else in the
# registry's bootloader.stage1 is I2C (_stage1_pass).
USB_STAGE1_CHIPS = ("CH32V203",)

def _usb_stage1_plan(c, s1_by_layout, report):
    """Schedule USB bootloader visits for the daily pass (DEV-298, option (a)).

    A USB module answers 0xB1 only in its bootloader, and each visit costs a
    brain hard reset (DEV-45), so nothing here talks to a bootloader: it only
    records a visit and sends 0xB0 (Conductor.usb_schedule_visit()); the visit
    itself runs in usb_fw_pass() after the reset, from the cache.
      - version never read, and no app update due (that visit reads it for
        free) -> one "read" visit, once per module lifetime;
      - 1.x bootloader (no 0xB1) -> never offered a stage-1;
      - stage-1 older than the published one for ITS layout, the image and the
        module's app in the cache, and the module says that its flash is not
        read-protected (DEV-359) -> a stage-1 visit (it pushes the app back).
    Only while the registry publishes a USB stage-1 at all; an I2C-only brain
    or an older registry costs nothing."""
    usb_s1 = {lay: s1 for lay, s1 in (s1_by_layout or {}).items()
              if s1.get("chip") in USB_STAGE1_CHIPS}
    if not usb_s1:
        return
    app_due = set(r.get("uid") for r in report
                  if r.get("bus") == "usb" and r.get("needs_update"))
    asked = 0
    for list_attr, mf_key in c._USB_FW_GROUPS:
        for m in list(getattr(c, list_attr, [])):
            serial = getattr(m, "_uid_hex", None)
            if not serial:
                continue
            app_v = getattr(m, "firmware_version", None)
            known, bl = c.usb_bootloader(serial, app_v)
            if not known:
                if serial in app_due:
                    log(f"[bl] {mf_key} {serial}: bootloader version unknown - read "
                        f"during today's app update")
                    continue
                purpose = "read"
                log(f"[bl] {mf_key} {serial}: reading the bootloader version (once per app "
                    f"version this brain did not install)")
            elif bl is None:
                continue                    # 1.x: no self-update, never offered
            else:
                lay = c.layout_of(bl)
                s1 = usb_s1.get(lay)
                want = _semver3(s1["version"]) if s1 else None
                if want is None:
                    continue
                if (bl[1], bl[2], bl[3]) >= want:
                    _stage1_current(mf_key, serial, bl[1:4])
                    continue
                meta = _cache_meta(_s1_slot(lay)) or {}
                if meta.get("version") != s1["version"]:
                    log(f"[bl] {mf_key} {serial}: stage-1 {s1['version']} not in the cache "
                        f"(fetch failed?) - skipped")
                    continue
                if not (_cache_meta(mf_key) or {}).get("version"):
                    log(f"[bl] {mf_key} {serial}: no cached app to restore after the "
                        f"stage-1 update - skipped")
                    _field_alerts.append("stage-1 no app %s" % serial)
                    continue
                purpose = s1["version"]
                if not _stage1_allowed(c, {"bus": "usb", "uid": serial, "type": mf_key},
                                       bl[1:4], purpose):
                    continue
                log(f"[bl] {mf_key} {serial}: stage-1 {bl[1]}.{bl[2]}.{bl[3]} -> "
                    f"{purpose} - asking it into its bootloader")
            try:
                ok, why = c.usb_schedule_visit(serial, purpose, mf_key, app_v)
            except Exception as e:
                ok, why = False, repr(e)
            if ok:
                asked += 1
                event(f"[BL]    {mf_key:<11} uid={serial}  bootloader visit scheduled "
                      f"({'version read' if purpose == 'read' else 'stage-1 ' + purpose})")
            else:
                log(f"[bl] {mf_key} {serial}: no bootloader visit ({why})")
                if purpose != "read" and "failed" in why:
                    _field_alerts.append("stage-1 gave up %s" % serial)
    if asked:
        _need_hard_reset_for_usb("%d USB bootloader visit(s) scheduled" % asked)


def _semver_lt(a, b):
    """True if semver string `a` is older than `b`. Unparseable sorts as older,
    which keeps the caller on the cautious side."""
    def parts(s):
        try:
            return tuple(int(x) for x in str(s).split("."))
        except (ValueError, AttributeError):
            return None
    pa, pb = parts(a), parts(b)
    if pa is None:
        return True
    if pb is None:
        return False
    return pa < pb


def _bootloader_gate(c, entries, layout):
    """DEV-31: refuse an image the module's bootloader cannot actually run.

    Backwards compatibility is a promise about the PROTOCOL, not about
    installability. An app image is linked for one flash layout (where the app
    base is); the bootloader writes at the base IT knows; the CRC is over image
    bytes, not the link address — so a wrong-layout image passes every check
    and then hangs the module. Nothing downstream would catch it.

    The match is EXACT. "Newer bootloader" is not "compatible": layout 1 and
    layout 2 both answer 0xB1 and are mutually unrunnable. That coarser
    legacy-vs-stage-1 check is exactly what hung the bench buzzer on 12 Sep.

    Fails closed: an index with no layout, or a stage-1 version this library
    does not know, is refused for I2C modules rather than guessed at. USB
    modules are skipped (no stage-0 port yet, V203 pending).

    Gates PER MODULE. Returns a list of (uid, reason) for the modules that
    must not receive this image; the rest of the type still updates. A first
    version refused the whole type if any one module disagreed — which meant
    one older spare LED Button would have blocked nine good ones for ever."""
    refused = []
    for e in entries:
        if e.get("bus") != "i2c":
            continue
        uid = e.get("uid")
        if layout is None:
            refused.append((uid, "index declares no layout for an I2C module"))
            continue
        try:
            m = c.by_uid(uid) if uid else None
            if m is not None and hasattr(m, "bootloader"):
                actual = c.layout_of(m.bootloader)     # remembered — no round-trip
            else:
                _hub_bl_visit(e.get("type"))
                actual = c.bootloader_layout(e)        # first time: read and remember
        except Exception as ex:
            refused.append((uid, "could not read bootloader: %r" % (ex,)))
            continue
        if actual is None:
            refused.append((uid, "runs a stage-1 this Conductor does not know"))
        elif actual != layout:
            refused.append((uid, "is flash layout %d, image is layout %d" % (actual, layout)))
    return refused


# Boot-time budget for the OTA pass (see _resolve_module_firmware). The registry
# is the first fetch: if it is not back in this many seconds the uplink is not
# usable for updates right now and the product should just start.
REGISTRY_TIMEOUT_S = 6
INDEX_TIMEOUT_S    = 8

# Index / registry format the resolver understands. A file declaring a higher
# format is skipped (fail closed) so a future schema change cannot be
# misread by an older brain; absent = 1.
INDEX_FORMAT = 1

# ── How often the OTA pass actually asks GitHub ────────────────────────────────
# Resolving means registry + one index per module type — N+1 round-trips before
# the product starts. Doing that on every boot is wasteful and, on a slow
# uplink, slow. So: at most once per OTA_CHECK_INTERVAL_S, with the time of the
# last completed check kept in microcontroller.nvm (no filesystem write, and it
# survives a power cycle). Needs a synced clock; without NTP the check simply
# runs, which is the safe direction. The very first connected boot after
# provisioning is always due — and it also warms the rescue cache for every
# type the product uses, so a module parked later is rescuable from day one
# without the internet, not only the types that happened to need an update.
OTA_CHECK_INTERVAL_S = 24 * 3600
OTA_NVM_INDEX        = 1               # 4 bytes, little-endian unix time

def _last_ota_check():
    try:
        b = microcontroller.nvm[OTA_NVM_INDEX:OTA_NVM_INDEX + 4]
        t = int.from_bytes(bytes(b), "little")
        return t if 1_600_000_000 < t < 4_000_000_000 else None
    except Exception:
        return None

def _mark_ota_checked():
    if not _rtc_synced:
        return
    try:
        microcontroller.nvm[OTA_NVM_INDEX:OTA_NVM_INDEX + 4] = \
            int(time.time()).to_bytes(4, "little")
    except Exception:
        pass

def _ota_check_due():
    """True unless a completed check is on record less than the interval ago."""
    last = _last_ota_check()
    if last is not None and nk.store().get("auto_update") == 0:
        return False                     # DEV-409: switched off. None = after setup or asked for
    if not _rtc_synced:
        return True
    # DEV-471: a time later than now was saved while the clock was wrong: no check on record.
    return last is None or not 0 <= time.time() - last < OTA_CHECK_INTERVAL_S

# ── A clean heap for the product after an online OTA pass (DEV-132) ────────────
# The online pass (TLS session, registry/index fetches, downloads, flash
# buffers) leaves the heap fragmented: the 36 KB Smart Lamp Maxi then failed
# 9-20 s after it started with "MemoryError ... allocating 17920 bytes" on 5 of
# 6 boots whose check was due (0 of ~15 quiet boots); free memory 35 KB vs
# 75-100 KB. gc.collect() cannot defragment, so after a pass that went online
# the brain reloads once (fresh VM, same WiFi) and the product starts on the
# quiet path. A marker byte in nvm makes that reloaded run skip the pass, so a
# check that stays due (GitHub unreachable) can never loop.
POST_OTA_NVM_INDEX = 5               # one byte; nvm[0]=crash, [1:5]=OTA time, [64:]=Store
POST_OTA_MAGIC     = 0xA5
_ota_went_online   = False           # check_and_flash_modules() passed the due check
_skip_ota_once     = False           # this run IS the reload after a pass

def _take_post_ota_marker():
    """True (and clears it) when the previous run reloaded after its OTA pass."""
    try:
        if microcontroller.nvm[POST_OTA_NVM_INDEX] == POST_OTA_MAGIC:
            microcontroller.nvm[POST_OTA_NVM_INDEX] = 0
            return True
    except Exception:
        pass
    return False

def _reload_for_clean_heap():
    """After an online OTA pass, or at the end of any TLS run (DEV-335): set the marker and
    reload. No marker, no reload."""
    if not (_ota_went_online or _tls_run):
        return
    try:
        microcontroller.nvm[POST_OTA_NVM_INDEX] = POST_OTA_MAGIC
    except Exception as e:
        log(f"[boot] cannot set the post-OTA marker ({e!r}) — starting without the reload")
        return
    log("[boot] OTA pass done — reloading once for a clean heap before the product (DEV-132)")
    supervisor.reload()

# ── Telling the customer something went wrong ──────────────────────────────────
# Every OTA / rescue outcome is otherwise log-only, and a customer never reads
# a log. Until the app can show device status over the home network, the
# modules themselves are the only channel we have: on any refused or failed
# update or rescue, the buzzer plays its error motif and the LED Buttons flash
# red for a moment, before the product starts. Best-effort, offline-capable,
# unmistakable next to the product's own startup sounds.
_field_alerts = []

def alert_customer(release=True):
    """release=False (DEV-388 fast path): keep the Conductor for the hand-over."""
    if not _field_alerts:
        return
    log(f"[alert] {len(_field_alerts)} problem(s) this boot: {_field_alerts}")
    try:
        c = get_conductor()
        if c is None:
            return
        if getattr(c, "buzzer", []):
            try:
                c.buzzer[0].tune(4)          # BEEP_ERROR
            except Exception:
                pass
        import noknok_signal                 # DEV-390: one long red blink, brain + LED modules
        noknok_signal.once(c)
    except Exception as e:
        log(f"[alert] cue failed (ignored): {e!r}")
    finally:
        if release:
            _release_conductor()

# ── On-device firmware cache ────────────────────────────────────────────────────
# Every image the OTA pass downloads is kept (one per module type, overwritten
# by the next fetch of that type) with a sidecar describing it. That is the
# rescue source when there is no internet: a module parked after a power cut
# gets its last-known-good app back from the Pico itself. Costs nothing extra —
# the fetch already wrote the file; we just stop deleting it. The sidecar's own
# size/crc32 are re-checked on read, so a cache file left half-written by a
# power cut during the fetch is rejected rather than flashed.

def _cache_paths(mtype):
    return "%s/fw_%s.bin" % (nk.DATA_DIR, mtype), "%s/fw_%s.json" % (nk.DATA_DIR, mtype)

def _cache_meta(mtype):
    """The sidecar for a type, or None. Cheap: no image read."""
    _, meta_path = _cache_paths(mtype)
    try:
        with open(meta_path, "r") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return None

def _cache_read(mtype):
    """(image, meta) from the cache, integrity-checked against the sidecar's
    own size/crc32 — so a file left half-written by a power cut during the
    fetch is rejected, never flashed. Raises with a clear reason."""
    bin_path, meta_path = _cache_paths(mtype)
    try:
        with open(meta_path, "r") as fh:
            meta = json.load(fh)
        with open(bin_path, "rb") as fh:
            image = fh.read()
    except (OSError, ValueError):
        raise ValueError("no cached image for %r" % mtype)
    _verify_image(image, meta.get("size"), meta.get("crc32"))
    return image, meta

def _cache_open(mtype):
    """(image, meta) like _cache_read(), but the image is a file-backed
    noknok_fetch.CachedImage: len(), slices and known_crc32, read from the file
    page by page (DEV-209). _cache_read()'s fh.read() needs ONE free block of the
    image size, which a fragmented heap often lacks (MemoryError at ~16 KB).
    Same integrity rule: size and crc32 are streamed and checked against the
    sidecar before anything is returned. Raises ValueError with the reason.
    noknok_fetch is imported here, so only a boot that really flashes loads it."""
    meta = _cache_meta(mtype)
    if not meta:
        raise ValueError("no cached image for %r" % mtype)
    from noknok_fetch import open_cached
    return open_cached(_cache_paths(mtype)[0], meta), meta

def _cache_damage(mtype, meta):
    """None when the cached .bin matches its sidecar (size + crc32, streamed in
    1 KB chunks, read-only), else the reason as a short string (DEV-289). Used by
    the online OTA pass only, which imports noknok_fetch anyway."""
    from noknok_fetch import open_cached
    try:
        open_cached(_cache_paths(mtype)[0], meta).close()
        return None
    except ValueError as e:
        return str(e)

def _cached_image(entry):
    """Rescue image for a parked module: the cache for entry['type'], layout-
    checked against the module's own bootloader layout. A wrong-layout image
    would just hang it again."""
    image, meta = _cache_open(entry["type"])       # page by page, not one block (DEV-209)
    have, need = entry.get("bootloader_layout"), meta.get("layout")
    if need is None or have is None or have != need:
        raise ValueError("cached image layout %s != module layout %s" % (need, have))
    log(f"[rescue] using cached {entry['type']} {meta.get('version')} ({len(image)} B)")
    return image

def rescue_offline():
    """Recover a parked module with no internet: run the rescue with the cache
    as the only image source. Used on the offline boot path (A1). Releases the
    Conductor afterwards so product.py can create its own."""
    _free_tls_room()                     # DEV-331: TLS / product get the block
    try:
        get_conductor(rescue_get_image=_cached_image)
    except Exception as e:
        log(f"[rescue] offline rescue error (ignored): {e!r}")
    _release_conductor()


# ── Product crash recovery ──────────────────────────────────────────────────────
# Three strikes, mirroring stage-1's rule for a module app. A crashing
# product.py is restarted by a soft reload (which also releases the I2C pins it
# held); the strike count lives in microcontroller.nvm — a tiny flash region
# separate from the FAT filesystem, so it involves none of the DEV-18 risk —
# and it is cleared on a power-on / hard reset, so a power cycle always grants
# a fresh three tries. On the third strike the device reloads once more and
# the clean boot goes straight to a safe idle that still answers the factory-
# reset gesture (DEV-7), rather than a dead "Code done running" prompt the
# customer cannot see.
# The count decays (DEV-282): once the product has run CRASH_STABLE_S since its
# last crash, the count goes back to 0, so three unrelated faults hours or days
# apart (a USB module dropping out, a cable) never add up to a parked lamp. A
# fault that repeats within minutes still parks after CRASH_MAX.
CRASH_NVM_INDEX  = 0            # one byte
CRASH_MAX        = 3
CRASH_MAGIC      = 0xC0         # high bits mark "this byte is ours"
CRASH_STABLE_S   = 600          # DEV-282: product run that clears the strikes
_crash_clear_at  = None         # monotonic time to clear the strikes while the product runs

def _crash_count():
    try:
        b = microcontroller.nvm[CRASH_NVM_INDEX]
        return (b & 0x0F) if (b & 0xF0) == CRASH_MAGIC else 0
    except Exception:
        return 0

def _set_crash_count(n):
    """0 also forgets the park reason and the self-heal. Writes only what changes."""
    try:
        nvm = microcontroller.nvm
        if n == 0 and nvm[PARK_NVM_INDEX] & 0xE0 == PARK_MAGIC:
            b = bytearray(nvm[0:PARK_NVM_INDEX + 1])      # one write for both bytes
            b[CRASH_NVM_INDEX], b[PARK_NVM_INDEX] = CRASH_MAGIC, 0
            nvm[0:PARK_NVM_INDEX + 1] = bytes(b)
        elif nvm[CRASH_NVM_INDEX] != CRASH_MAGIC | (n & 0x0F):
            nvm[CRASH_NVM_INDEX] = CRASH_MAGIC | (n & 0x0F)
    except Exception:
        pass

# DEV-212: why the brain is parked, nvm[23]: 101 p h rrr = magic, self-heal pending,
# self-heal used, reason. Written in the same nvm write as the 3rd strike (ADR-008).
PARK_NVM_INDEX = 23
PARK_MAGIC     = 0xA0
PARK_PENDING   = 0x10
PARK_HEALED    = 0x08
PARK_REASONS   = {1: "power", 2: "module_missing", 3: "script", 4: "start",
                  5: "hang"}     # 1 = DEV-211, 5 = DEV-466

def _park_byte():
    try:
        b = microcontroller.nvm[PARK_NVM_INDEX]
        return b if b & 0xE0 == PARK_MAGIC else 0
    except Exception:
        return 0

def _park_reason():
    return PARK_REASONS.get(_park_byte() & 0x07, "script")

def _add_strike(n, reason, usb):
    """Strike n in ONE nvm write: the count, on the last strike the park reason (a self-heal
    already used stays used), and with `usb` the marker that lets it survive a hard reset."""
    try:
        end = USBCRASH_NVM_INDEX + 1
        b = bytearray(microcontroller.nvm[0:end])
        b[CRASH_NVM_INDEX] = CRASH_MAGIC | (n & 0x0F)
        if n >= CRASH_MAX:
            b[PARK_NVM_INDEX] = PARK_MAGIC | (_park_byte() & PARK_HEALED) | reason
        if usb:
            b[USBCRASH_NVM_INDEX] = USBCRASH_MAGIC
        microcontroller.nvm[0:end] = bytes(b)
    except Exception:
        pass

CRASH_KEY = "crash"             # Store: the last crash, for the app's report

def _missing_parts():
    """DEV-452: every part of the product that was not there at this start, a type once per missing piece: noknok
    modules first, then third-party boards. ["knob", "knob", "msa311"]"""
    return [t for t, n in sorted((_fit.get("missing") or {}).items()) for _ in range(n)] \
        + sorted(b["type"] for b in _fit.get("boards") or [])

class Hang(Exception):
    """The product stopped answering and the watchdog restarted the brain (DEV-466)."""

def _product_key():
    """Names the installed version of the product, for noknok_guard."""
    rec = nk.store().get(PRODUCT_SLOT_KEY)
    try:
        size = os.stat(product_script_path())[6]     # a maker who edits the script gets the guard back
    except Exception:
        size = 0
    return "%s:%s:%d" % (rec.get("n"), rec.get("fp"), size) if isinstance(rec, dict) else str(size)

def _hang_check(plugged_in):
    """First thing at a start of the chip: was it noknok_guard? Then it counts as a strike, like a crash, and is
    recorded as one. The run that hung is over, so the record has no uptime and no memory figure."""
    _keep_reset_name()
    try:
        import noknok_guard as guard
        if plugged_in:
            guard.plugged_in(nk.store(), _product_key())
        if _reset_now() != "watchdog" or str(nk.env("NOKNOK_WATCHDOG", "1")).strip() == "off":
            return
        step = _image_step()
        if (step is not None and step.on_trial()) or not product_script_exists():
            return
        n = guard.note_restart(nk.store(), _product_key())
        strikes = min(_crash_count() + 1, CRASH_MAX)
        _add_strike(strikes, 5, False)
        nk.store().stage(CRASH_KEY, {
            "stage": "product", "type": "Hang", "message": "no answer for %d s" % guard.LIMIT_S, "at": "",
            "count": strikes, "boot": "watchdog"})
        event("[WDT] E30 the product hung and was restarted (%d since the plug-in)  strike %d/%d" % (n, strikes, CRASH_MAX))
    except Exception as e:
        log(f"[guard] check skipped: {e!r}")

def _guard_on():
    """DEV-466: the product starts. NOKNOK_WATCHDOG = "off" in settings.toml = no guard."""
    def waits():
        _set_crash_count(0)
        event("[WDT] the product waits longer than 8 s on purpose - not restarted for that any more")
    try:
        if str(nk.env("NOKNOK_WATCHDOG", "1")).strip() == "off":
            return
        import noknok_guard as guard
        guard.start(nk.store(), _product_key(), log, waits)
        rpc.guard, nk.long_hook = guard, guard.hold
    except Exception as e:
        log(f"[guard] not started: {e!r}")

def _guard_off():
    guard, rpc.guard, nk.long_hook = getattr(rpc, "guard", None), None, None
    if guard is not None:
        guard.stop()

def _crash_event(stage, e, n, folder):
    """The [CRASH] event with file:line, and the crash record, in one Store write."""
    at = ""
    try:
        import noknok_alerts
        at = noknok_alerts.where(e, folder)
    except Exception:
        pass
    try:
        nk.store().stage(CRASH_KEY, {
            "stage": stage, "type": type(e).__name__, "message": str(e)[:100], "at": at,
            "count": n, "uptime": int(time.monotonic()), "mem_free": gc.mem_free(),
            "missing": _missing_parts(), "boot": _boot_reason()})
    except Exception:
        pass
    event("[CRASH] E32 %s %s: %s  strike %d/%d" % (
        at or ("product.py" if stage == "product" else "boot path"),
        type(e).__name__, str(e)[:120], min(n, CRASH_MAX), CRASH_MAX))

_was_safemode = False

def _boot_reason():
    """Why this run started: power_on, brownout, reset, watchdog, safemode or reload."""
    if _was_safemode:
        return "safemode"
    if not _is_fresh_start():
        return "reload"
    return _reset_name()

RESET_NAMES = ("unknown", "power_on", "brownout", "watchdog", "reset")

def _reset_name():
    """The last restart of the chip itself: power_on, brownout, reset, watchdog. Unlike _boot_reason() it survives the
    reloads the brain makes on its way to the product. A Pico on a PicoHub reports a power cut as "reset".
    DEV-466: switching the watchdog on makes a Pico say "watchdog" for a start that was none, so _hang_check() keeps the
    first answer in the sleep memory: no flash write, and it survives a reload."""
    try:
        import alarm
        kept = alarm.sleep_memory[len(alarm.sleep_memory) - 1]
        if kept & 0xF8 == 0xA8:
            return RESET_NAMES[kept & 7]
    except Exception:
        pass
    return _reset_now()

def _reset_now():
    try:
        name = str(microcontroller.cpu.reset_reason).rsplit(".", 1)[-1]
    except Exception:
        return "unknown"
    return {"POWER_ON": "power_on", "BROWNOUT": "brownout", "WATCHDOG": "watchdog",
            "SOFTWARE": "reset", "RESET_PIN": "reset"}.get(name, "unknown")

def _keep_reset_name():
    """At a start of the chip, before the watchdog is switched on."""
    try:
        import alarm
        alarm.sleep_memory[len(alarm.sleep_memory) - 1] = 0xA8 | RESET_NAMES.index(_reset_now())
    except Exception:
        pass

def _software_reset():
    """True when the brain restarted itself. Such a restart keeps the strikes; unplugging or
    the reset button gives three new tries."""
    try:
        return microcontroller.cpu.reset_reason in (microcontroller.ResetReason.SOFTWARE,
                                                    microcontroller.ResetReason.WATCHDOG)
    except Exception:
        return False

# ── New WiFi without a button (DEV-418, D-049) and the restart after it (DEV-427, D-052) ──
# Not on the WiFi for REWIFI_AFTER_S since the plug-in: noknok_rewifi opens the hotspot beside the
# product, once per plug-in. A plug-in = a hard start we did not make ourselves (a Pico on a PicoHub
# reports RESET_PIN after a power cut, so POWER_ON alone is not enough). nvm[27] is written only
# around an opened hotspot, or when our own hard reset comes before those 3 minutes are over:
#   ARMED  our own reset, the plug-in still has its hotspot to come    NEED  opened; Pico: restart when online
#   DONE   opened on this plug-in, nothing left to do                  other values: nothing happened yet
REWIFI_NVM_INDEX = 27
REWIFI_ARMED, REWIFI_NEED, REWIFI_DONE = 0xD1, 0xD2, 0xD3
REWIFI_AFTER_S = 180
REWIFI_LEAD_S  = 10                  # the network list is read first
REWIFI_VM_S    = 600                 # a soft reload later than this after the plug-in: no hotspot
_rewifi_armed  = False
_rewifi_next   = 0.0

def _rewifi_mark(v=None):
    """Read (no argument) or write the marker. A write that did not take returns False."""
    try:
        if v is not None:
            if microcontroller.nvm[REWIFI_NVM_INDEX] != v:
                microcontroller.nvm[REWIFI_NVM_INDEX] = v
            return microcontroller.nvm[REWIFI_NVM_INDEX] == v
        return microcontroller.nvm[REWIFI_NVM_INDEX]
    except Exception:
        return False if v is not None else 0

def _rewifi_boot(fresh):
    """At every start: does this plug-in still have its hotspot to come?"""
    global _rewifi_armed
    b, own = _rewifi_mark(), _software_reset()
    if fresh and not own:                # plugged in
        if b in (REWIFI_ARMED, REWIFI_NEED, REWIFI_DONE):
            _rewifi_mark(0)
        _rewifi_armed = True
    elif fresh and b == REWIFI_NEED:     # any hard reset cures the radio
        _rewifi_mark(REWIFI_DONE)
        _rewifi_armed = False
    else:
        _rewifi_armed = _vm_start < REWIFI_VM_S and (
            b == REWIFI_ARMED or (not own and b not in (REWIFI_NEED, REWIFI_DONE)))
    nk.before_reset = _rewifi_keep

def _rewifi_keep():
    if _rewifi_armed:
        _rewifi_mark(REWIFI_ARMED)

def _rewifi_off():
    """On the WiFi, or in setup mode: no hotspot any more on this plug-in's run."""
    global _rewifi_armed
    _rewifi_armed = False
    if _rewifi_mark() == REWIFI_ARMED:
        _rewifi_mark(0)

def _rewifi_open():
    w = sys.modules.get("noknok_rewifi")
    return w is not None and w.is_open()

def _wifi_window_opened():
    global _rewifi_armed
    _rewifi_armed = False
    _rewifi_mark(REWIFI_NEED if _is_pico() else REWIFI_DONE)

def _is_pico():
    try:
        return str(nk._board.profile()["family"]).startswith("rp2")
    except Exception:
        return sys.platform.startswith("RP2")   # RP2040, RP2350

def _wifi_restart_due():
    return _rewifi_mark() == REWIFI_NEED

def _restart_after_hotspot():
    """D-052: the Pico's internet stays dead after a hotspot until a hard restart. Once: the marker
    goes first, and without it there is no restart. No-op on the ESP32-S3."""
    if not _wifi_restart_due():
        return
    if not _rewifi_mark(REWIFI_DONE):
        log("[wifi] restart after the hotspot skipped: the marker was not saved")
        return
    event("[WIFI] back on the WiFi after the hotspot - restarting once")
    nk.flush_settings()                  # the last few seconds of changes
    time.sleep(0.5)
    nk.hard_reset()                      # radio off first (DEV-172)

def _rewifi_tick():
    """rpc.link_hook: waits for the 3 minutes, then hands over to noknok_rewifi. False = done."""
    global _rewifi_next
    now = time.monotonic()
    if now < _rewifi_next:
        return True
    _rewifi_next = now + 1
    if rpc._radio_up():
        _rewifi_off()
        _restart_after_hotspot()         # soft reload since the hotspot: still due
        return False
    if not _rewifi_armed:
        return _wifi_restart_due()
    if now - _vm_start < float(nk.env("NOKNOK_BENCH_WIFI_WAIT_S", REWIFI_AFTER_S)) - REWIFI_LEAD_S:
        return True
    try:
        gc.collect()
        import noknok_rewifi as w
    except (ImportError, MemoryError) as e:
        log(f"[rewifi] not loaded ({e!r}) - no hotspot")
        return False
    if not w.begin(globals()):
        return False
    rpc.link_hook = w.tick
    return True

# ── Writes refused although the drive is hidden (DEV-408) ─────────────────────
# Only boot.py can hide the CIRCUITPY drive, and it runs only after a HARD reset. If it did
# not run or stopped early at the last one (safe mode, a file or setting that came later), a
# USB host may own the drive: every save is refused until the next hard reset, also after soft
# reloads. So the brain makes that reset itself, ONCE per power-on: the marker stays set until
# a real power-on, because the USB host can take the drive again after a check that was fine.
WFIX_NVM_INDEX = 26                  # one byte: 0x5C = restarted for it, 0x5D = also reported
WFIX_DONE      = 0x5C
WFIX_REPORTED  = 0x5D
_fs_fault = None                     # why saving is impossible (alert E5), None = fine

def _wfix_clear():
    try:
        if microcontroller.nvm[WFIX_NVM_INDEX] in (WFIX_DONE, WFIX_REPORTED):
            microcontroller.nvm[WFIX_NVM_INDEX] = 0
    except Exception:
        pass

def _heal_writes(probe=False, before=None):
    """Restart once if the last save was refused. probe=True: open and close an empty write
    window first (nothing is written). before(): runs right before the restart, to keep a
    pending job. Returns True when saving works or the drive is visible on purpose."""
    global _fs_fault
    if nk.usb_drive_visible():           # maker mode: the PC owns the drive
        return True
    if probe:
        with nk.writable():
            pass
    _fs_fault = nk.fs_refused
    if _fs_fault is None:
        return True
    try:
        mark = microcontroller.nvm[WFIX_NVM_INDEX]
        if mark not in (WFIX_DONE, WFIX_REPORTED):
            microcontroller.nvm[WFIX_NVM_INDEX] = WFIX_DONE
            if microcontroller.nvm[WFIX_NVM_INDEX] == WFIX_DONE:     # no marker, no restart
                if before is not None:
                    before()
                event("[FS] saving refused (%s) - restarting once" % _fs_fault)
                _release_conductor()
                time.sleep(0.5)
                nk.hard_reset()          # radio off first (DEV-172)
        elif mark == WFIX_DONE:
            microcontroller.nvm[WFIX_NVM_INDEX] = WFIX_REPORTED
            event("[FS] E5 saving still refused after a restart (%s)" % _fs_fault)
    except Exception as e:
        log(f"[fs] self-heal skipped ({e!r})")
    return False

# ── A broken drive (DEV-437) ──────────────────────────────────────────────────
# A power cut can also damage the drive's own tables: files lie on top of each other, or it is
# "full" for ever. With the brain software in the image nothing on the drive is unique, so it is made new:
#   - never while the installed product is in order (then an update fails, but the product runs)
#   - only when the fault is seen again after a restart
#   - once, until an install succeeds or the customer resets the brain (no loop on worn-out flash)
DRIVE_NVM_INDEX = 28                 # one byte; anything but these = nothing
DRIVE_SEEN      = 0x5D               # fault seen, not made new yet
DRIVE_FORMAT    = 0x5C               # format started
DRIVE_SEEN_2    = 0x5B               # it had no effect (power cut, or worn-out flash): one more try
DRIVE_FORMAT_2  = 0x5A               # second format started
DRIVE_RENEWED   = 0x5E               # made new, no install succeeded since
_drive_seen_now = False

def _drive_mark(value=None):
    """Read the byte, or set it (written only when it changes). None = it does not work."""
    try:
        have = microcontroller.nvm[DRIVE_NVM_INDEX]
        if value is not None and value != have:
            microcontroller.nvm[DRIVE_NVM_INDEX] = value
            have = microcontroller.nvm[DRIVE_NVM_INDEX]
        return have
    except Exception:
        return None

def _drive_boot():
    """At every start: did a started format happen? A new drive has no /data. A power cut before it
    does not use up the one try, but two formats without effect are the end (no loop on worn-out flash).
    DEV-443: a cut DURING it can also leave no /data, but then the new drive is not clean."""
    if _drive_mark() == DRIVE_FORMAT_2:
        _drive_mark(DRIVE_RENEWED)
    elif _drive_mark() == DRIVE_FORMAT:
        try:
            os.stat(nk.DATA_DIR)
            new = False
        except OSError:
            new = not _ask_install("drive_damaged")
        _drive_mark(DRIVE_RENEWED if new else DRIVE_SEEN_2)

def _drive_ok():
    """An install succeeded: forget the fault and the waiting time."""
    _drive_mark(0)
    _setup_rounds(0)

OWN_SETTINGS_MAX = 1024

def _own_settings():
    """The lines of settings.toml without comments, "" when they are the image's default (or unreadable)."""
    import noknok_image as im
    def lines(text):
        return "\n".join(x.strip() for x in text.split("\n") if x.strip() and x.strip()[0] != "#")
    try:
        with open("settings.toml", "rb") as fh:
            data = fh.read()
    except OSError:
        return ""
    text = lines(str(data, "utf-8"))              # UnicodeError (a ValueError): the caller decides
    return "" if text == lines(im.SETTINGS) else text

def _keep_settings():
    """Before the drive is made new: a maker's own settings go to the Store. False = they cannot be kept."""
    try:
        text = _own_settings()
    except ValueError:
        return False
    if not text:                                  # a copy of an earlier try stays
        return True
    if len(text) <= OWN_SETTINGS_MAX and nk.store().set(nk.OWN_SETTINGS_KEY, text):
        return True
    nk.store().delete(nk.OWN_SETTINGS_KEY)
    return False

def _settings_back():
    """After that: write them back and restart (boot.py reads them). The copy may hold a password, so it
    is deleted as soon as the file is right. On a drive that is still damaged nothing is written."""
    text = nk.store().get(nk.OWN_SETTINGS_KEY)
    if not text or not nk.own_image() or nk.usb_drive_visible():
        return
    try:
        fresh = bool(text.strip()) and not _own_settings()
        if fresh:
            if _ask_install("drive_damaged"):
                return
            nk.write_atomic("settings.toml", text + "\n")
            if _own_settings() != text:
                return
        # Blank it in place first: a shorter record would leave its end readable behind it until scrub().
        nk.store().set(nk.OWN_SETTINGS_KEY, " " * len(json.dumps(text).encode()))
        if not nk.store().delete(nk.OWN_SETTINGS_KEY):
            return
        nk.store().scrub()
    except (OSError, ValueError) as e:
        log(f"[fs] own settings not written back: {e!r}")
        return
    if fresh:
        event("[FS] own settings written back - restarting")
        _release_conductor()
        nk.hard_reset()

def _check_damage():
    """DEV-443: online, and there is no product to run: is it the drive? The download could succeed on a
    damaged drive and leave it like that for good. Restarts when it is (first look), or makes it new."""
    if not nk.own_image() or nk.usb_drive_visible() or product_script_exists() or _drive_mark() == DRIVE_RENEWED:
        return
    why = _ask_install("drive_damaged")
    if why:
        log("[fs] the drive is damaged: %s" % why)
        _renew_drive("drive damaged, " + why)
        if _drive_seen_now:
            _release_conductor()
            time.sleep(0.5)
            nk.hard_reset()

def _renew_drive(why, before=None):
    """The drive is broken. Format it and restart (before() runs right before it), or return False when
    that is not allowed: see above, or brain software on the drive, drive open to a PC, no copy of
    the WiFi data in the Store, or a maker's own settings that do not fit there."""
    global _drive_seen_now
    if not nk.own_image() or nk.usb_drive_visible() or product_script_exists():
        return False
    saved = nk.store().get(WIFI_STORE_KEY)
    if not isinstance(saved, dict) or not saved.get("ssid") or sec.opened(saved) is None:
        return False
    mark = _drive_mark()
    if mark not in (DRIVE_SEEN, DRIVE_SEEN_2):       # an unused byte is 0 or 0xFF
        if mark is not None and mark != DRIVE_RENEWED and _drive_mark(DRIVE_SEEN) == DRIVE_SEEN:
            _drive_seen_now = True
            event("[FS] %s - looking again after a restart" % why)
        return False
    if _drive_seen_now:                  # still the start that saw it first
        return False
    if not _keep_settings():
        log("[fs] drive not made new: the own lines in settings.toml cannot be kept")
        return False
    if before is not None:
        before()
    event("[FS] drive made new (%s)" % why)
    started = DRIVE_FORMAT if mark == DRIVE_SEEN else DRIVE_FORMAT_2
    if _drive_mark(started) != started:
        return False
    _release_conductor()
    try:
        wifi.radio.enabled = False   # DEV-172: radio off before a hard reset
    except Exception:
        pass
    import storage
    storage.erase_filesystem()       # restarts the brain
    return True

def _check_drive(what):
    """After something else than a product could not be saved: is it the drive? Then make it new."""
    if not nk.own_image():
        return
    import noknok_install as ni
    why = ni.drive_broken()
    if why:
        _renew_drive("drive fault, %s: %s" % (what, why))

def _ota_check_again():
    """Forget today's update check: its downloads could not be saved (DEV-408)."""
    microcontroller.nvm[OTA_NVM_INDEX:OTA_NVM_INDEX + 4] = bytes(4)

def _download_code():
    """After a failed download: E5 when it could not be saved, E3 when the internet cannot
    be reached, else E4."""
    if nk.fs_refused:
        return "E5"
    try:
        socketpool.SocketPool(wifi.radio).getaddrinfo("raw.githubusercontent.com", 443)
        return "E4"
    except Exception:
        return "E3"

def _alert_rows():
    """The conditions that are true now, as rows of noknok_alerts."""
    import noknok_alerts as al
    want = {}
    if _device_state() == "parked":
        want["E6"] = _park_reason()
    missing = sorted(_fit.get("missing") or {}) + [b["type"] for b in _fit.get("boards") or []]
    if missing:
        want["E10"] = ",".join(missing)
    if _fit.get("halt"):
        import noknok_fit
        want[noknok_fit.HALT_CODES[_fit["reason"]]] = ",".join(
            r["type"] for r in _fit["too_old"] + _fit["stuck"])
    if _fs_fault:
        want["E5"] = _fs_fault           # DEV-408
    if _last_join and not _last_join.get("ok"):
        want[al.join_code(_last_join.get("reason"))] = _last_join.get("reason") or ""
    problems = (_config_status() or {}).get("problems")
    if problems:
        want["E50"] = problems[0]
    for code in ("E1", "E2", "E5", "E6", "E7", "E10", "E12", "E13", "E15", "E50"):
        if code in want:
            al.put(code, want[code])
        else:
            al.drop(code)
    return al.rows(events())

_link_next = 0.0
LINK_ALERT_S = 30

def _link_alerts():
    """WiFi strength and stability, looked at every LINK_ALERT_S while the link is up."""
    global _link_next
    now = time.monotonic()
    if now < _link_next:
        return
    _link_next = now + LINK_ALERT_S
    try:
        rssi = wifi.radio.ap_info.rssi if wifi.radio.connected else None
    except Exception:                    # not implemented on every port (Pico 2 W, CP 10.3)
        rssi = None
    import noknok_alerts
    noknok_alerts.link_check(rpc._link["drops"], rssi)

# DEV-303: a product that died of a USB error is restarted by a hard reset, which
# is a "fresh start" and would clear the strike count. This marker (nvm[24]) tells
# the next start that the reset was ours, so the strikes survive it.
USBCRASH_NVM_INDEX = 24
USBCRASH_MAGIC     = 0x5B

def _is_usb_error(e):
    """True for a failure of the USB host side: a USBError (any subclass by name,
    so no import of usb.core on a brain without USB) or a product's own
    'No USB ... module found'."""
    try:                                 # no type.__mro__ in CircuitPython (bench 4 Dec)
        if type(e).__name__ in ("USBError", "USBTimeoutError"):
            return True
        uc = sys.modules.get("usb.core")
        if uc is not None and isinstance(e, uc.USBError):
            return True
        return "no usb" in str(e).lower()
    except Exception:
        return False

def _take_usbcrash_marker():
    """True once after a USB-crash hard reset; clears the marker."""
    try:
        hit = microcontroller.nvm[USBCRASH_NVM_INDEX] == USBCRASH_MAGIC
        if hit:
            microcontroller.nvm[USBCRASH_NVM_INDEX] = 0
        return hit
    except Exception:
        return False

# ── Parked brain: network fallback (DEV-189) ──────────────────────────────────
# A parked brain stays reachable (safe_idle joins WiFi and serves /rpc). If the network
# side itself throws there, the exception must not end code.py (main() runs bare: an
# uncaught exception leaves a dead brain at the REPL - not even the knob reset works).
# _park_offline() logs it, puts the radio down and safe_idle carries on knob-only.

def _park_offline(e):
    """Network part of the parked loop failed: go offline, keep the knob. Returns False."""
    log(f"[crash] parked: network side failed ({type(e).__name__}: {str(e)[:60]}) - "
        f"staying parked OFFLINE until the next power-on or reset")
    event(f"[CRASH] parked offline: network failed ({type(e).__name__})")
    nk.set_service_hook(None)            # the knob driver must not pump (and rejoin) the radio
    try:
        rpc.stop_http()
    except Exception:
        pass
    try:
        wifi.radio.enabled = False
    except Exception:
        pass
    return False

# ── Safe-mode restarts (DEV-154) ───────────────────────────────────────────────
# safemode.py (see that file) restarts a brain that CircuitPython put into safe
# mode, at most SM_MAX times in a row, counting in nvm[6] and leaving the reason in
# nvm[7:23]. code.py turns the reason into a [SAFE] event (once) and sets the count
# back to 0 after a real power-on (someone replugged it) or after SM_STABLE_S of the
# product running - so rare faults months apart never add up to a dark lamp.
SM_NVM_INDEX  = 6
SM_MAGIC      = 0xA0
SM_MAX        = 2
SM_REASON_LEN = 16
SM_STABLE_S   = 600
_sm_clear_at  = None            # monotonic time to clear the count while the product runs

def _sm_count():
    try:
        b = microcontroller.nvm[SM_NVM_INDEX]
        return (b & 0x0F) if (b & 0xF0) == SM_MAGIC else 0
    except Exception:
        return 0

def _sm_clear():
    """Count back to 0 (one nvm write, only when it is not 0 already)."""
    try:
        if microcontroller.nvm[SM_NVM_INDEX] != SM_MAGIC:
            microcontroller.nvm[SM_NVM_INDEX] = SM_MAGIC
    except Exception:
        pass

def _sm_report():
    """[SAFE] event for a restart safemode.py made, then forget the reason."""
    try:
        lo = SM_NVM_INDEX + 1
        raw = bytes(microcontroller.nvm[lo:lo + SM_REASON_LEN])
        if raw == bytes(SM_REASON_LEN) or raw == b"\xff" * SM_REASON_LEN:
            return
        global _was_safemode
        _was_safemode = True
        reason = raw.rstrip(b"\x00").decode("ascii", "replace")
        microcontroller.nvm[lo:lo + SM_REASON_LEN] = bytes(SM_REASON_LEN)
        event("[SAFE] E31 CircuitPython safe mode (%s) - restarted by safemode.py, %d of %d in a row"
              % (reason, _sm_count(), SM_MAX))
    except Exception as e:
        log(f"[safe] report skipped ({e!r})")

# -- Update orders (DEV-409, noknok_orders.py) ------------------------------------------------
_orders_next = 0.0                       # monotonic time of the next look
_orders_pick = os.urandom(1)[0]          # this start's random minute of the night

def _orders_due():
    rec = nk.store().get("orders")
    return isinstance(rec, dict) and any(
        isinstance(rec.get(k), dict) and rec[k].get("due") for k in ("release", "product"))

def _orders_tick():
    """Has the time of an update order come? Then restart: the boot installs it. Never raises."""
    global _orders_next
    if time.monotonic() < _orders_next:
        return
    _orders_next = time.monotonic() + 60
    if not _time_valid():                # DEV-399: internet time, or the app's
        return
    try:
        rec = nk.store().get("orders")
        if not (isinstance(rec, dict) and (rec.get("release") or rec.get("product"))) and not nk.own_image():
            _orders_next += 6 * 3600     # nothing ordered, and nothing automatic on this brain
            return
        import noknok_orders as no
        busy = nk.in_use() or (rpc.last_request() and time.monotonic() - rpc.last_request() < 600)
        restart, wait = no.tick(int(time.time()), busy, _orders_pick)
        _orders_next = time.monotonic() + wait
        if restart:
            log("[fw] an update order is due - restarting to install it")
            rpc.defer(_orders_restart)
    except Exception as e:
        log(f"[fw] update orders skipped: {e!r}")
    finally:
        sys.modules.pop("noknok_orders", None)

def _orders_restart():
    nk.flush_settings()
    _release_conductor()
    supervisor.reload()

def _update_product(creds, to):
    """Install the published version of the installed product. (ok, reason, creds). Settings, roles
    and WiFi stay. `to`: the version ordered, None = the newest."""
    import noknok_install as ni
    import noknok_orders as no
    url = creds.get("manifest_url")
    if not url:
        return False, "the product was set up without a manifest", creds
    time.sleep(2)                        # let DNS settle after the join
    session, _pool = _session()
    limit = ni.deadline()
    m = _read_manifest(ni, session, url, limit=limit)
    if not m:
        return False, "the manifest was refused or not reachable", creds
    try:
        plan = ni.plan_manifest(m, url)
    except ni.InstallError as e:
        if e.code in ("release_unknown", "release_too_old"):     # DEV-396: that release first
            import noknok_update as nu
            rec = nu._rec(url)
            if nu.bring(globals(), m.get("noknok"), rec):
                nk.store().set(nu.KEY, rec)
                return None, str(e), creds
        return False, str(e), creds
    ver, pid, floors = m.get("version"), m.get("id"), m.get("module_firmware")
    del m
    if creds.get("product_id") and pid != creds["product_id"]:
        return False, "the manifest is for another product (%s)" % pid, creds
    if to and (no.version(ver) or ()) < no.version(to):
        return False, "version %s is not published yet (found %s)" % (to, ver), creds
    rec = ni.record() or {}
    if rec.get("src") == url and rec.get("fp") == ni.fingerprint(plan):
        return True, "version %s was already installed" % ver, creds
    ok, why = ni.install(session, plan, url, log, limit)
    if not ok:
        return False, why, creds
    if floors != creds.get("module_firmware"):       # the new version may need newer modules
        save_wifi_credentials(creds["ssid"], creds.get("password") or "", creds.get("script_url"),
                              floors, creds.get("product_id"), url)
        creds = load_wifi_credentials() or creds
    _ota_check_again()                   # so this boot looks at the modules, whatever the switch says
    _set_crash_count(0)
    return True, "version %s" % ver, creds

def _release_waits():
    """DEV-396: a release a product needs is ordered: that goes before the product."""
    rec = nk.store().get("orders")
    o = rec.get("release") if isinstance(rec, dict) else None
    return isinstance(o, dict) and bool(o.get("due") and o.get("fast"))

def _release_got():
    """All parts of an ordered release are in the cache, only the install is left."""
    rec = nk.store().get("orders")
    o = rec.get("release") if isinstance(rec, dict) else None
    return isinstance(o, dict) and bool(o.get("due") and o.get("got"))

def _order_over(what, ok, why, now):
    import noknok_orders as no
    res = no.end(what, ok, why, now)
    event("[FW] %s update %s: %s" % (what, res, why))
    if res == "dropped":
        _field_alerts.append("update failed")
    if what == "product" and res != "retry":
        nk.store().delete("inst")        # noknok_update.KEY
    return res

def _install_release():
    """DEV-396, step 2 of a release: install from the cache. No network needed. Ends in a restart."""
    import noknok_orders as no
    import noknok_update as nu
    n, now = no.step("release")
    try:
        if n > nu.MAX_STEPS:
            ok, why = False, "interrupted %d times" % nu.MAX_STEPS
        else:
            ok, why = nu.install(globals(), no.load()["release"]["to"])
    except Exception as e:               # a bug here must never end code.py
        ok, why = False, "update error %r" % (e,)
    if ok is not None:
        _order_over("release", ok, why, now)
        if ok:                           # also "partial"
            _set_crash_count(0)
    _release_conductor()
    time.sleep(0.5)
    if _usb_configured():
        nk.hard_reset()                  # a USB module is only found again after one (DEV-133)
    else:
        supervisor.reload()

def _run_orders(creds):
    """The boot with a due order, online: get a release (installed after a restart, _install_release)
    or install a product update. Returns the (maybe changed) credentials."""
    if not _orders_due():
        return creds
    _need_tls_run("update ordered")
    _free_tls_room()                     # DEV-429: HTTPS gets the block; held, a handshake took 19 s
    import noknok_orders as no
    import noknok_update as nu
    now = int(time.time()) if nk.time_valid() else 0
    for what in no.due():
        o = no.begin(what, now)
        if o is None:
            event("[FW] %s update order dropped" % what)
            _field_alerts.append("update failed")
            continue
        fast = o.get("fast")
        try:
            if what == "product":
                ok, why, creds = _update_product(creds, o["to"])
            else:
                ok, why = nu.get(globals(), o["to"])
        except Exception as e:           # a bug here must never end code.py
            ok, why = False, "update error %r" % (e,)
        if ok is None:                   # the product waits for a release, see noknok_update.bring
            no.hold(what)
            _again("release for the product")
            return creds
        if ok and what == "release":
            log("[fw] %s, installing after a restart" % why)
            no.step(what, now)
            _again("release parts are here")
            return creds
        if _order_over(what, ok, why, now) == "retry" and fast:
            _again("release for the product")
            return creds
    return creds

service_tasks = []   # DEV-296: cheap checks a library adds (noknok_clock appends its re-sync tick)

# ── H6: newcomers, once per start (DEV-399, architecture flows/lifecycle-target.md) ──
H6_AFTER_S = 3.5        # a module knocks within 2.8 s of getting power
_h6_done = False

def _h6_newcomers():
    """Report modules that are not part of the product, each only once ever (Store key
    "newcomers"): an event line the app reads in `status`, and hello.newcomers. Does not
    touch the running product. Never raises."""
    global _h6_done
    _h6_done = True
    try:
        c = nk.conductor()
        if c is None:
            return
        for uid, t in nk.report_newcomers(c):
            event("[MODULE] new module %s (type %s) - not part of your product" % (uid, t))
    except Exception as e:
        log(f"[h6] newcomer report skipped: {e!r}")

def _newcomers_here():
    """hello.newcomers: reported newcomers that are present in this start."""
    try:
        seen = nk.store().get(nk.NEWCOMERS_KEY)
        c = nk.conductor()
        if not isinstance(seen, dict) or c is None:
            return []
        return [{"uid": u, "type": t} for u, t in nk.newcomers(c) if u in seen]
    except Exception:
        return []

def _h_time_set(args, msg):
    """DEV-399: the app's time when the brain has no internet time. {"utc": epoch s}.
    Internet time wins: then nothing changes (applied false). RAM only (lost on a power cut)."""
    global _orders_next
    utc = args.get("utc") if isinstance(args, dict) else None
    if not isinstance(utc, int) or isinstance(utc, bool) or not 1672531200 <= utc <= 4102444800:
        raise rpc.RpcError("bad time")
    off = args.get("utc_offset")
    if off is not None and (not isinstance(off, int) or isinstance(off, bool) or not -720 <= off <= 840):
        raise rpc.RpcError("bad utc_offset")
    if off is not None:
        _save_utc_offset(off)            # the night window of automatic updates (DEV-409)
    applied = nk.time_source() != "ntp"
    if applied:
        import rtc
        rtc.RTC().datetime = time.localtime(utc)
        nk.set_time_source("app")
        _orders_next = 0.0               # look at the update orders at once
        log("[time] date from the app (no internet time)")
    return {"applied": applied, "time": _time_info()}

def _save_utc_offset(off):
    """DEV-399: the app's offset (minutes from UTC) for the night window, also on a brain without
    app controls (no updates.set). One Store write, only when it changed (summer time: twice a year)."""
    try:
        import noknok_orders as no
        if no.load().get("tz") != off:
            no.change({"utc_offset": off})
    except Exception as e:
        log(f"[time] utc_offset not saved: {e!r}")
    finally:
        sys.modules.pop("noknok_orders", None)

def _time_valid():
    try:
        return nk.time_valid()
    except Exception:                    # a noknok.py older than 1.56
        return _rtc_synced

def _time_info():
    return {"valid": nk.time_valid(), "source": nk.time_source(),
            "utc": int(time.time()) if nk.time_valid() else None}

def _service():
    """The drivers' servicing slot (noknok.set_service_hook): the app channel, and
    once SM_STABLE_S after the product started, the safe-mode count back to 0,
    and once CRASH_STABLE_S after it started, the crash strikes (DEV-282)."""
    global _sm_clear_at, _crash_clear_at
    rpc.service()
    try:
        _link_alerts()                   # DEV-212
    except Exception:
        pass
    if _sm_clear_at is not None and time.monotonic() >= _sm_clear_at:
        _sm_clear_at = None
        _sm_clear()
        log("[safe] product ran %d s - safe-mode restart count back to 0" % SM_STABLE_S)
    if _crash_clear_at is not None and time.monotonic() >= _crash_clear_at:
        _crash_clear_at = None           # DEV-282: a stable run forgives earlier strikes
        n = _crash_count()
        if n:
            _set_crash_count(0)
            event("[CRASH] product ran %d s - strike count %d back to 0" % (CRASH_STABLE_S, n))
    _orders_tick()                       # DEV-409
    try:
        _ntp_tick()                      # DEV-465
    except Exception as e:
        log(f"[ntp] step failed ({e!r})")
    if not _h6_done and time.monotonic() >= H6_AFTER_S:
        _h6_newcomers()                  # DEV-399
    for f in service_tasks:              # DEV-296: library checks (noknok_clock's re-sync), last
        f()

def _is_fresh_start():
    """True on a power-on / hard reset, False after supervisor.reload().
    supervisor.runtime.run_reason is the right signal: microcontroller.cpu.
    reset_reason does not change across a VM reload, so keying on it would clear
    the strike count on every restart and the counter would never reach three."""
    try:
        return supervisor.runtime.run_reason == supervisor.RunReason.STARTUP
    except Exception:
        return False


def _verify_image(image, size, crc32):
    """Raise unless `image` matches the declared size and CRC32 (zlib). Either
    may be None (older index.json) — then that check is skipped."""
    if size is not None and len(image) != int(size):
        raise ValueError("image size %d != declared %d" % (len(image), int(size)))
    if crc32 is not None:
        from module_flasher import crc32 as _crc
        got = _crc(image)
        want = int(crc32, 16) if isinstance(crc32, str) else int(crc32)
        if got != want:
            raise ValueError("image crc32 %08x != declared %08x" % (got, want))

# Firmware of the board the brain sits on, resolved and updated on every OTA pass
# whatever the product declares (manifest key -> floor spec, like module_firmware).
CARRIER_FIRMWARE = {"picohub": {}}

def check_and_flash_modules(module_firmware):
    """Bring every connected module (I2C + USB) up to the manifest's
    module_firmware{} versions before product.py runs. Headless (Pico already
    on WiFi). Routes through the Conductor's bus-aware update_all() (noknok.py,
    DEV-12) so both buses go through ONE call — update_module() inside it picks
    module_flasher.ModuleFlasher (I2C) or noknok_usb.UsbModuleFlasher (USB), and
    it re-enumerates afterwards so module instances/addresses are fresh. The only
    WiFi-specific piece is get_image() below, injected per DEV-12's design so the
    dispatcher itself stays network-agnostic and bench-testable (update_demo.py
    injects a local-file get_image instead).

    Runs in three passes — decide, fetch, flash — so that the common boot costs
    nothing and an interrupted one cannot leave the bus half-updated. See the
    comments at each pass for why that order matters.

    Best-effort + crash-safe: any failure is logged and swallowed, and none
    blocks the rest of the boot. A failed I2C flash leaves that module safe in
    its bootloader at 0x7E; the rescue pass (DEV-31) picks it up on the next
    boot, whatever that boot does: offline boots, "not due" boots and the
    due-boot early returns below (no module_firmware, HTTPS setup failed,
    nothing resolved) all run it from the on-device cache (DEV-97); the full
    online pass runs it with a freshly refreshed cache. If it cannot help (no
    cached image, wrong layout, unknown module), _rescue_parked() reports it
    loudly and the next boot tries again. A USB module is updated around a hard
    reset (DEV-133): asked into its bootloader here, flashed from the cache by
    usb_fw_pass() on the next boot (which also rescues any module found at PID
    4E42), verified on the boot after."""
    _free_tls_room()                     # DEV-331: TLS / product get the block
    global _ota_went_online
    if _skip_ota_once:
        # The reload right after today's pass (DEV-132): no network work again.
        _rescue_from_cache("first run after the post-OTA reload")
        return
    # The carrier's firmware is not the product's business: always in (DEV-124).
    module_firmware = dict(module_firmware or {})
    for mtype, spec in CARRIER_FIRMWARE.items():
        module_firmware.setdefault(mtype, spec)
    if not module_firmware:
        # Nothing to update, but a parked module must still be rescued.
        _rescue_from_cache("product declares no module_firmware")
        return

    # HTTPS session (correct DNS/SSL for the radio), used for both the rescue
    # image and the pre-flash fetch below.
    try:
        pool    = adafruit_connection_manager.get_radio_socketpool(wifi.radio)
        context = adafruit_connection_manager.get_radio_ssl_context(wifi.radio)
        session = adafruit_requests.Session(pool, context)
    except Exception as e:
        log(f"[fw] OTA setup failed: {e}")
        _rescue_from_cache("no HTTPS session")
        return

    # Not due yet? Then no GitHub round-trips at all this boot. The parked-
    # module rescue still runs — it is one I2C read — with the on-device cache
    # as its image source, exactly as on an offline boot.
    if not _ota_check_due():
        _rescue_from_cache("update check not due (last < 24 h ago)")
        return
    _need_tls_run("module update check due")   # DEV-335: reloads unless this is the TLS run
    _ota_went_online = True         # from here on the heap gets churned (DEV-132)
    # Resolve the manifest's floors into concrete versions + URLs via the module
    # registry. Two small JSON fetches; everything downstream then works on the
    # {version, url} shape firmware_report() has always taken.
    resolved, stage1 = _resolve_module_firmware(session, module_firmware)
    if not resolved:
        # GitHub unreachable or the registry/index unusable: no update this
        # boot, but the cache can still rescue a parked module.
        _rescue_from_cache("nothing resolved (registry unreachable?)")
        return

    # ── Refresh the on-device cache, BEFORE any Conductor exists ──────────────
    # Every image this product could need, downloaded while no Conductor has
    # ever been created in this process. That is the one condition under which
    # HTTPS downloads on this board have always been reliable; a download made
    # after a Conductor existed — even one that has since been released — can
    # hang without timing out (seen 12 Sep: the boot stopped at the fetch and
    # never reached the product). So all network work happens here, and the
    # flash step later reads from these files and never touches the radio.
    # Cost: one download per type per published firmware version, at most once
    # a day. The first check after provisioning fills the cache for every type,
    # which is also what makes offline rescue work from day one.
    for mtype in _refresh_cache(session, resolved, stage1):
        _field_alerts.append("fetch failed %s" % mtype)
    _flash_from_cache(resolved, stage1)
    _store_image_release()

def _refresh_cache(session, resolved, stage1, limit=None):
    """Download every image that is not in the cache yet (no Conductor may have existed before).
    Returns the names that failed; what is already there stays."""
    failed   = []
    to_cache = list(resolved.items())
    for lay, s1 in (stage1 or {}).items():
        to_cache.append((_s1_slot(lay), s1))    # each stage-1 is cached like any image
    for mtype, spec in to_cache:
        cached = _cache_meta(mtype)
        if cached and cached.get("version") == spec.get("version") \
                  and cached.get("crc32") == spec.get("crc32") \
                  and spec.get("sha256") in (None, cached.get("sha256")):
            # DEV-289: the sidecar says "current", but is the FILE intact? A .bin
            # damaged after its sidecar was written (bit-rot, a bad write) was
            # refused at flash time on every boot and never fetched again, so the
            # module stayed outdated until a new version was published. Stream it
            # once against the sidecar (read-only); a bad one is simply fetched
            # again below, and fetch_to_cache replaces it via tmp + rename.
            bad = _cache_damage(mtype, cached)
            if bad is None:
                continue
            log(f"[fw] cached {mtype} {cached.get('version')} is damaged ({bad}) — fetching it again")
        url = spec.get("url")
        if not url:
            continue
        try:
            from noknok_fetch import fetch_to_cache          # DEV-205: OTA-only import
            n = fetch_to_cache(session, url, *_cache_paths(mtype), spec, limit=limit)
            log(f"[fw] cached {mtype} {spec.get('version')}: {n} bytes")
        except Exception as e:
            log(f"[fw] fetch FAILED {mtype}: {e!r}")
            failed.append(mtype)
            if isinstance(e, OSError) and e.args and e.args[0] in (5, 19, 28):   # not a timeout
                _check_drive("firmware of " + mtype)
    return failed

def _flash_from_cache(resolved, stage1):
    """Bring the connected modules to `resolved` / `stage1` from the cache, no network."""
    def rescue_image(entry):
        """A parked module is already in its bootloader, so its layout is known
        for free; the cache (just refreshed) is layout-checked against it."""
        return _cached_image(entry)

    # ── Pass 1: decide. No image downloads, no filesystem writes. ─────────────
    # The overwhelmingly common boot is "everything already current", and that
    # path must not write to flash at all: per-boot writes against the rw-
    # remounted CircuitPython filesystem are what corrupts it on power loss
    # (DEV-18). So we ask the modules their versions first and, in the normal
    # case, stop right here having written nothing.
    c = get_conductor(rescue_get_image=rescue_image)
    if c is None:
        log("[fw] no Conductor available — skipping firmware check")
        return

    # Bootloader first. A stage-1 update restores the module's current app as
    # part of the same transaction, so a module updated here comes out with
    # both current and drops out of the app pass below.
    try:
        _stage1_pass(c, stage1)
    except Exception as e:
        log(f"[bl] stage-1 pass error (ignored): {e!r}")

    report = c.log_firmware_report(resolved, logfn=log)
    # USB stage-1 (DEV-298): only schedules bootloader visits (0xB0 + Store
    # record); they run after the hard reset, from the cache refreshed above.
    try:
        _usb_stage1_plan(c, stage1, report)
    except Exception as e:
        log(f"[bl] USB stage-1 plan error (ignored): {e!r}")

    todo = [r for r in report if r["needs_update"]]
    if not todo:
        log("[fw] all modules up to date")
        _mark_ota_checked()
        return

    # Gate each outdated MODULE on whether its bootloader can run the new image.
    # Refused UIDs are handed to update_all() as an exclusion list; the type
    # stays resolved so its other modules still update.
    types = []
    for r in todo:
        if r["type"] not in types:
            types.append(r["type"])
    refused_uids = set()
    for mtype in types:
        for uid, why in _bootloader_gate(c, [r for r in todo if r["type"] == mtype],
                                         resolved[mtype].get("layout")):
            log(f"[fw] {mtype} {uid}: REFUSED — {why}")
            event(f"[FW] E11 {mtype:<11} uid={uid} refused: {why}")
            _field_alerts.append("refused %s %s" % (mtype, uid))
            refused_uids.add(uid)

    todo = [r for r in todo if r.get("uid") not in refused_uids]
    if not todo:
        log("[fw] every pending update was refused — nothing flashed")
        _mark_ota_checked()
        return
    log(f"[fw] {len(todo)} module(s) need an update — flashing from the cache")

    # ── Flash from the cache. The radio is not involved from here on. ─────────
    # Every image was fetched and verified before the Conductor existed, so a
    # WiFi drop now cannot leave one module half-written and the rest untouched.
    # The files stay afterwards — they ARE the rescue cache.
    def get_image(entry):
        spec = resolved.get(entry["type"]) or {}
        # flash from the file, page by page: I2C since DEV-205, USB since DEV-209
        image, meta = _cache_open(entry["type"])
        if meta.get("version") != spec.get("version"):
            raise ValueError("cache holds %s, current is %s (fetch failed?)"
                             % (meta.get("version"), spec.get("version")))
        log(f"[fw] {entry['type']}: flashing {len(image)} bytes from the cache")
        return image

    def progress(done, total):
        if total and (done == total or done % 512 == 0):
            log(f"[fw] flashing {done}/{total} ({100 * done // total}%)")

    set_signal("busy", c)                # DEV-390: the LED modules show it too
    results = c.update_all(resolved, get_image, progress=progress, logfn=log,
                           exclude_uids=refused_uids)
    set_signal("busy")                   # modules dark again, the brain LED stays on

    # update_all() already re-enumerated internally (both buses); pull a fresh
    # report to log the DEFINITIVE per-module outcome to the durable audit log —
    # the actually-confirmed installed version, not just "the flash call
    # returned OK" (a flash can succeed but a module can still misreport).
    verify = {v["uid"]: v for v in c.firmware_report(resolved)}
    for r in results:
        v   = verify.get(r["uid"])
        now = v["installed"] if v else None
        if r.get("pending"):
            # USB (DEV-133): asked into its bootloader; flashed after the hard
            # reset by usb_fw_pass(), verified on the boot after that.
            event(f"[FW]    {r['type']:<11} uid={r['uid']} bus={r['bus']}  "
                  f"{r['installed']} -> {r['required']}  PENDING (hard reset, then flash)")
            _need_hard_reset_for_usb("USB update of %s pending" % r["type"])
            continue
        if r["updated"] and r["type"] == "picohub":
            _need_hard_reset_for_usb("the PicoHub power manager was updated (J2 was off)")
        if r["updated"] and now == r["required"]:
            event(f"[FW]    {r['type']:<11} uid={r['uid']} bus={r['bus']}  "
                  f"{r['installed']} -> {r['required']}  OK (verified {now})")
            _set_crash_count(0)          # DEV-212: may be the fix for a parked product
        else:
            reason = r["error"] or ("reports %s" % now)
            event(f"[FW] E12 {r['type']:<11} uid={r['uid']} bus={r['bus']}  "
                  f"{r['installed']} -> {r['required']}  FAIL ({reason})")
            _field_alerts.append("update failed %s %s" % (r["type"], r["uid"]))
    _mark_ota_checked()

# ── Factory reset by boot-hold (v0.18) ────────────────────────────────────────
# "Hold any button while plugging in" — the one reset gesture every product
# shares, so product scripts need not reserve one. It needs enumerated modules
# (a module is not addressable before enumeration), hence a Conductor, and a
# Conductor before a download breaks the DEV-32 rule — so this runs only on
# the power-on run, which reloads into a fresh process right after (see the
# cold-boot workaround in main()). That fresh process has never had a Conductor.
BOOT_HOLD_S      = 3.0          # hold this long AFTER the modules were found
BOOT_HOLD_POLL_S = 0.05

def _boot_hold_reset_check(given=None):
    """Wipe + reboot into the setup AP if a button is held from power-on.
    Best-effort: any error means a normal boot, never a stuck one.
    `given` (DEV-388 fast path): use that already enumerated Conductor and keep it."""
    if not (load_wifi_credentials() or product_script_exists()):
        return                      # factory-fresh: nothing to reset, save the 3 s
    c = given
    try:
        if c is None:
            from noknok import Conductor
            c = Conductor()
            if c.enumerate() == 0:  # I2C only: USB modules have nothing to press
                return
        elif c._i2c_total() == 0:
            return
        pressables = list(c.ledbutton) + list(c.knob)
        if not pressables:
            return

        def held():
            for m in pressables:
                st = m.read()
                if st is not None and st.pressed:
                    return True
            return False

        if not held():
            return                  # the normal power-on

        # Seen: feedback on everything that can give it, then keep watching.
        nk._print("[reset] button held at power-on — keep holding %.0f s to factory-reset"
              % BOOT_HOLD_S)
        for b in c.ledbutton:
            b.set_color(255, 255, 255)
        for z in c.buzzer:
            z.play(880, 60, 60)
        deadline = time.monotonic() + BOOT_HOLD_S
        while time.monotonic() < deadline:
            time.sleep(BOOT_HOLD_POLL_S)
            if not held():
                nk._print("[reset] released — normal boot")
                for b in c.ledbutton:
                    b.led_off()
                return

        # Confirm, then wipe. factory_reset() hard-resets; we never return.
        # The sequence ends DARK on purpose: a reset does not power-cycle the
        # modules, so whatever the LEDs show last is what the customer keeps
        # seeing through the reboot — "went dark" reads as "done, let go",
        # "stayed white" read as "did it take?" (bench, 18 Sep). The three quick flashes come
        # from factory_reset() itself (DEV-390), the same for every way to reset.
        for z in c.buzzer:
            z.play(1320, 120, 80)             # two rising notes = accepted
            time.sleep(0.15)
            z.play(1760, 200, 80)
        event("[RESET] factory reset via boot-hold")
        nk.factory_reset()
    except Exception as e:
        nk._print(f"[reset] boot-hold check skipped: {e!r}")
    finally:
        # Free the pins; the reload that follows starts a fresh VM anyway.
        try:
            if c is not None and given is None:
                c.deinit()
        except Exception:
            pass


# ── Main flow ──────────────────────────────────────────────────────────────────

# DEV-344: libraries the boot path imports but the running product never needs from the brain.
# Only modules WITHOUT module-level state are listed (a re-import must give the same behaviour):
# noknok_ntp (internet time), module_flasher (module OTA), noknok_install (product install / switch),
# noknok_fetch (firmware cache, OTA downloads), traceback (boot-path crash prints). A product that
# imports one of them itself (or a later NTP / OTA step) gets it again from the file.
BOOT_ONLY_MODULES = ("noknok_ntp", "module_flasher", "noknok_install", "noknok_release", "noknok_signed", "noknok_sigverify", "noknok_fetch", "noknok_fit", "noknok_orders", "noknok_update", "noknok_image_step", "traceback")

def _unload_boot_only():
    """Drop BOOT_ONLY_MODULES from sys.modules and collect, then log the heap (DEV-344).
    No trial allocation here: a large bytearray probe can make CircuitPython add a heap area
    from the WiFi chip's memory (DEV-335), so only gc numbers are logged."""
    import sys
    gc.collect()
    before = gc.mem_free()
    dropped = [n for n in BOOT_ONLY_MODULES if sys.modules.pop(n, None) is not None]
    gc.collect()
    after = gc.mem_free()
    log("[mem] product start: free %d -> %d (+%d), in use %d, dropped %s"
        % (before, after, after - before, gc.mem_alloc(), ",".join(dropped) or "-"))
    names = sorted(sys.modules)                  # short lines: a long one is cut on the console
    for i in range(0, len(names), 6):
        log("[mem] loaded: " + ",".join(names[i:i + 6]))


def _start_product(path):
    """Run the product script by IMPORTING it, not exec(open().read()) (DEV-302).
    exec() needs the whole source as ONE string first: the 37 KB Smart Lamp Maxi
    asked for a 26-35 KB block and failed with MemoryError on boots whose heap was
    fragmented (first boots after the module set changed), three times = parked.
    An import compiles straight from the file in small chunks, so no block the
    size of the source is ever needed. The script runs as module "product"
    instead of "__main__" (no product checks __name__); every run is a fresh VM,
    so sys.modules never holds a stale copy."""
    import sys
    folder, _, fname = path.rpartition("/")
    folder = folder or "/"
    name = fname[:-3] if fname.endswith(".py") else fname
    sys.modules.pop(name, None)
    sys.path.insert(0, folder)
    gc.collect()
    try:
        __import__(name)
    finally:
        try:
            sys.path.remove(folder)
        except ValueError:
            pass


def run_product(connected):
    """Run product.py with three-strikes crash recovery (see the crash-recovery
    block above). Never returns on the happy path — a product loops forever."""
    _free_tls_room()                     # DEV-331: TLS / product get the block
    global _sm_clear_at, _crash_clear_at
    strikes = _crash_count()
    if _sm_count():
        _sm_clear_at = time.monotonic() + SM_STABLE_S    # DEV-154: stable run clears it
    if strikes:
        _crash_clear_at = time.monotonic() + CRASH_STABLE_S  # DEV-282: so do the strikes
    log(f"[boot] product.py present — running {product_script_path()}"
        + (f" (strike {strikes}/{CRASH_MAX})" if strikes else ""))
    try:
        _unload_boot_only()              # DEV-344: boot-only libraries out of the product's heap
    except Exception as e:
        log(f"[mem] unload skipped: {e!r}")
    try:
        _guard_on()
        _start_product(product_script_path())
        # A product that returns is a product that stopped: treat like a crash
        # so a script that falls off the end gets the same three tries.
        raise RuntimeError("product.py returned")
    except KeyboardInterrupt:
        _guard_off()
        raise                                   # bench Ctrl-C: not a crash
    except (Exception, SystemExit) as e:
        _guard_off()                     # the pause before the restart can be longer than its limit
        strikes = _crash_count() + 1     # re-read: a stable run may have cleared it (DEV-282)
        usb = _usb_configured() and _is_usb_error(e)
        _add_strike(strikes, 2 if _fit.get("missing") or _fit.get("boards") else 3, usb)
        log(f"[crash] product.py {type(e).__name__}: {e}  (strike {strikes}/{CRASH_MAX})")
        try:
            import traceback
            traceback.print_exception(e, file=nk.console_file)   # never blocks (DEV-178)
        except Exception:
            pass
        _crash_event("product", e, strikes, product_script_path().rsplit("/", 1)[0])
        if _flash_logging_enabled():
            flush_log_ring("product crash")  # bench only: a runtime FAT write (DEV-18)
        nk.flush_settings()                  # keep the customer's last changes
        # Always reload — a clean VM releases the I2C pins the product held. If
        # this was the third strike, main() sees the count and parks instead of
        # running the product again.
        log(f"[crash] restarting in {2 * strikes} s")
        time.sleep(2 * strikes)
        if usb:                          # DEV-303: a soft reload leaves the USB host blind on rev 1.0 (DEV-190)
            event("[CRASH] USB error: hard reset so the USB host comes back")
            _release_conductor()
            nk.hard_reset()              # radio off first (DEV-172)
        supervisor.reload()


def _h_bench_wifi_drop(args, msg):
    """Bench only (NOKNOK_WATCHDOG = 1): power the radio off for a few seconds
    to exercise the link watch + rejoin + carrier restart path."""
    secs = float(args.get("seconds") or 8)
    def _drop():
        log("[bench] dropping the WiFi link for %.0f s" % secs)
        wifi.radio.enabled = False
        end = time.monotonic() + secs
        while time.monotonic() < end:
            time.sleep(0.5)
        wifi.radio.enabled = True
    rpc.defer(_drop)
    return {"dropping": secs}

def _after_join():
    """DEV-79: post-join work when the brain gets online while a product runs
    (it booted offline, or the router came back). Runs from rpc.defer(), outside
    any module transaction. The time comes in the background (DEV-465)."""
    log("[wifi] online while the product runs — post-join work")
    try:
        ntp_start(_after_ntp)
    except Exception as e:
        log(f"[ntp] after join skipped ({e!r})")
    if _mdns_wanted() and getattr(rpc, "_mdns", None) is None:
        rpc.start_mdns(80, log)

def _after_ntp(ok):
    """The lookup after a join has ended: ask again later, or see if the daily update check is due."""
    global _ntp_retry_at
    if not _rtc_synced:
        _ntp_retry_at = time.monotonic() + NTP_RETRY_S
        return
    try:                                 # DEV-388: the daily check runs on the next boot
        # DEV-399: only with the clock from NTP. Without it _ota_check_due() is always True, so one
        # NTP timeout sent the next boot down the full path (S3 bench: 2 of 30 starts 11.5 s, not 3.4 s)
        # although the check was not due; that full path then found "not due" itself.
        if _ota_check_due() and not nk.store().get(OTA_DUE_KEY):
            nk.store().set(OTA_DUE_KEY, 1)
            log("[fw] update check due - the next boot takes the full path (DEV-388)")
    except Exception as e:
        log(f"[fw] ota_due not set ({e!r})")

def _mdns_wanted():
    """DEV-70: mDNS is on unless settings.toml says NOKNOK_MDNS = 0."""
    return str(nk.env("NOKNOK_MDNS", "1")).strip() != "0"

def start_app_channel():
    """Home-WiFi /rpc + mDNS for the product's lifetime (DEV-34). After this,
    noknok.py's drivers pump the channel between module transactions, so the
    product answers the app without a line of its own. Called only once all
    network *client* work (OTA downloads) is over — the DEV-32 rule — and
    never on an offline brain (AP-on-demand is DEV-35). Best-effort."""
    try:
        register_ops()
        creds = load_wifi_credentials() or {}
        if creds.get("ssid"):
            # Lets the servicing slot re-join after a router reboot (and bring
            # the carrier up on a brain that booted offline) — rate-limited,
            # bounded, never inside a module read.
            rpc.set_wifi_credentials(creds["ssid"], creds.get("password") or "", 80,
                                     on_up=_after_join)
            rpc.on_event = event             # DEV-238: a dead link shows in the event history
        if str(nk.env("NOKNOK_WATCHDOG", "0")) == "1":
            rpc.dispatcher().register("bench.wifi_drop", _h_bench_wifi_drop)
        if creds.get("ssid") and (_rewifi_armed or _wifi_restart_due()):
            rpc.link_hook = _rewifi_tick     # DEV-418 / DEV-427
        nk.set_service_hook(_service)    # rpc.service + the DEV-154 stable-run check
        if not wifi.radio.connected:
            log("[rpc] offline — app channel will come up if the network appears")
            return
        rpc.start_http(socketpool.SocketPool(wifi.radio), port=80, logfn=log)
        # mDNS advertises noknok-XXXX.local, on by default since DEV-70 (three
        # clean bench nights; the 17 Sep idle hang never came back).
        # settings.toml NOKNOK_MDNS = 0 switches it off.
        if _mdns_wanted():
            rpc.start_mdns(80, log)
        else:
            log("[mdns] off (NOKNOK_MDNS = 0) — reach the brain by IP")
        log("[rpc] app channel up — http://%s/rpc  (%s)"
            % (wifi.radio.ipv4_address, rpc.device_name()))
    except Exception as e:
        log(f"[rpc] app channel NOT started (ignored): {e!r}")


# DEV-200: a parked brain serves the app FIRST. The product.py re-fetch is a network
# client that can stall for over a minute (seen: 71 s on one read) and nothing pumps
# the app channel while it blocks, so it waits until the app has had this long.
# DEV-212: that download now happens in a restart of its own (the self-heal), so the modules
# can be searched at once and the reset button works from the start.
PARK_SILENCE_S = 600

def _take_heal():
    """True once when a self-heal is pending. Cleared before the attempt: one try per park."""
    b = _park_byte()
    if not b & PARK_PENDING:
        return False
    try:
        microcontroller.nvm[PARK_NVM_INDEX] = b & ~PARK_PENDING
    except Exception:
        pass
    return True

def _self_heal():
    """Restart (strikes kept) to look for a changed product before anything else runs."""
    log("[crash] no app request for %d s - restarting once to look for a changed product"
        % PARK_SILENCE_S)
    try:
        microcontroller.nvm[PARK_NVM_INDEX] = (_park_byte() or PARK_MAGIC | 3) \
            | PARK_PENDING | PARK_HEALED
    except Exception:
        return
    nk.flush_settings()
    _release_conductor()
    supervisor.reload()


def _park_pump(network):
    """One pass of the parked app channel; returns False once it failed (offline)."""
    if network:
        try:
            rpc.service()
        except Exception as e:
            network = _park_offline(e)
        _orders_tick()                   # DEV-409: a parked brain takes its order too
    return network


def _park_refetch(creds):
    """A changed product published upstream? Then install and try it (strikes reset, reload).
    Runs only while no Conductor exists (DEV-32: a download after a Conductor existed can
    hang). DEV-365: a product set up with a script_url only has nothing to check a download
    against, so it stays as it is."""
    if creds.get("manifest_url"):
        _park_refetch_manifest(creds["manifest_url"])
    else:
        log("[crash] product was set up without a manifest - no re-fetch, staying parked")


def _park_refetch_manifest(manifest_url):
    """DEV-120: the parked re-fetch of a manifest product. Reads only the manifest and
    compares its file set (names + sha256, the fingerprint) with the installed slot: an
    unchanged product writes nothing; a changed one is installed into the other slot and
    tried (strikes reset, reload)."""
    try:
        import noknok_install as ni                    # parked boots only
        time.sleep(2)                                  # let DNS settle after the join
        session, _pool = _session()
        m = _read_manifest(ni, session, manifest_url)
        if not m:
            log("[crash] could not read the published manifest — staying parked")
            return
        plan = ni.plan_manifest(m, manifest_url)
        del m
        rec = ni.record() or {}
        if rec.get("src") == manifest_url and rec.get("fp") == ni.fingerprint(plan):
            log("[crash] published product is identical — staying parked")
            return
        ok, why = ni.install(session, plan, manifest_url, log)
        if ok:
            log("[crash] a different product was published — trying it")
            event("[CRASH] fresh product fetched, strikes reset")
            _set_crash_count(0)
            supervisor.reload()
        else:
            log(f"[crash] new product not installed ({why}) — staying parked")
    except Exception as e:
        log(f"[crash] re-fetch skipped: {e!r}")


def safe_idle(connected):
    """Parked after CRASH_MAX crashes. Ways out, none needs a laptop: the reset gesture
    (DEV-7), the app (reboot, product switch, module update), unplugging, and the self-heal:
    after PARK_SILENCE_S without an app request one restart that installs a changed product
    if there is one (DEV-212, once per park). App channel first, then the modules."""
    _free_tls_room()                     # DEV-331: TLS / product get the block
    healed = bool(_park_byte() & PARK_HEALED)
    log(f"[crash] product parked after {CRASH_MAX} crashes ({_park_reason()}) — safe idle. "
        f"Hold the knob to factory-reset.")
    if not healed:                       # once per park, not again after the self-heal restart
        event(f"[CRASH] E6 parked after {CRASH_MAX} crashes ({_park_reason()})")
    set_signal("stopped")                # DEV-390; the LED modules follow once a Conductor exists

    # Parked is exactly when the app must still get through (the "stopped" card,
    # DEV-36). DEV-189: the network side runs guarded - if it throws, park offline.
    network = True
    try:
        if str(nk.env("NOKNOK_BENCH_PARK_NET_FAIL", "0")) == "1":     # bench only (DEV-189 test)
            raise RuntimeError("bench: NOKNOK_BENCH_PARK_NET_FAIL")
        start_app_channel()
    except Exception as e:
        network = _park_offline(e)

    c = get_conductor()
    set_signal("stopped", c)
    knob = c.knob[0] if (c is not None and c.knob) else None
    if knob is None:
        log("[crash] no knob on the bus — power-cycle to retry")
    silence = float(nk.env("NOKNOK_BENCH_PARK_SILENCE_S", PARK_SILENCE_S))     # bench: shorter
    start = time.monotonic()
    while True:
        if knob is not None:
            try:
                c.check_factory_reset(knob.read())
            except Exception:
                pass
        network = _park_pump(network)
        signal_tick()
        if (not healed and not _rewifi_open()        # DEV-418: a reload would close the hotspot
                and time.monotonic() - max(start, rpc.last_request()) >= silence):
            healed = True                # also when the restart does not happen: never twice
            _self_heal()
        time.sleep(0.02)


# ── Boot-path guard (DEV-338) ───────────────────────────────────────────────────
# An exception that escapes the boot path (provisioning, product switch, install, OTA,
# enumeration: everything outside run_product, which has its own three strikes) used to
# END code.py. CircuitPython then waits at "Code done running" forever: no WiFi, no /rpc,
# no product, until someone pulls the plug. Bench, S3 DevKitC, 6 Dec 2026: a product switch
# on code.py 0.68 hit AttributeError (hashlib.sha256, DEV-336) in the installer and the
# brain stayed off the network for 6+ minutes. DEV-336 removed that cause; this guard is
# for the next one. It counts the crash as a strike (same counter as product crashes, so
# a boot that keeps failing parks in safe idle after CRASH_MAX) and hard-resets.
# Not caught, on purpose: KeyboardInterrupt (bench Ctrl-C), SystemExit, and the
# ReloadException that supervisor.reload() raises (all three are BaseException).
BOOT_CRASH_RETRY_S = 60     # past CRASH_MAX: slow soft reloads, no nvm writes (flash wear)

# ── Fast boot (DEV-388, T1 boot core; architecture flows/lifecycle-target.md H0-H3) ──
# A set-up brain with nothing due starts its product straight away: one module search
# that stops once the expected modules (the active set, noknok.py) have answered, the
# search result handed to the product's Conductor, no power-on reload and no WiFi join
# before the product (the app channel's service slot joins in the background, DEV-79).
# Anything due takes the full path below, unchanged: a pending product switch, a
# missing product.py, the daily update check (Store "ota_due", set after a join when
# the check is due), a TLS run, a parked brain (3 strikes). settings.toml
# NOKNOK_FAST_BOOT = 0 switches the fast path off.
OTA_DUE_KEY = "ota_due"

def _image_step():
    """DEV-226: noknok_image_step on a brain that can replace its own software, else None."""
    if not nk.own_image():
        return None
    try:
        import noknok_image_step
        return noknok_image_step
    except ImportError:
        return None

def _image_wanted():
    s = _image_step()
    return s is not None and s.wanted()

_image_told = None

def _image_info():
    """hello.image, read once per start. None on a brain with one slot."""
    global _image_told
    s = _image_step() if _image_told is None else None
    if s is not None:
        try:
            _image_told = s.report()
        except Exception as e:
            log(f"[upd] report skipped ({e!r})")
        sys.modules.pop("noknok_image_step", None)
    return _image_told

def _fast_boot_wanted():
    """H0: True when nothing is due (see above). Reads no marker destructively."""
    try:
        if str(nk.env("NOKNOK_FAST_BOOT", "1")).strip() == "0":
            return False
        if _crash_count() >= CRASH_MAX:
            return False
        if microcontroller.nvm[TLS_RUN_NVM_INDEX] == TLS_RUN_MAGIC:
            return False                 # checked before the Store is touched (DEV-331)
        if not product_script_exists() or not load_wifi_credentials():
            return False
        st = nk.store()
        sw = st.get(SWITCH_STORE_KEY)
        if isinstance(sw, dict) and sw.get("script_url"):
            return False
        if st.get(OTA_DUE_KEY) or _orders_due():
            return False
        return True
    except Exception:
        return False

# DEV-389: what noknok_fit found on this boot (missing / too old / stuck modules), for `status`.
_fit = {}
_parked_module = None           # result of a parked-module rescue that did not work
_stuck_modules = []             # DEV-505: that one and USB modules that stay in their bootloader, rows with uid and type

def set_signal(name, c=None):
    """Light signal on the brain's LED, in red on the LED modules of `c` (noknok_signal):
    "waiting", "busy", "attention", "stopped" or None."""
    try:
        import noknok_signal
        noknok_signal.set(name, c)
        if name:
            log("[signal] %s%s" % (name, " (+ LED modules)" if noknok_signal._mods else ""))
    except Exception as e:
        log(f"[signal] skipped ({e!r})")

def signal_tick():
    sg = sys.modules.get("noknok_signal")
    if sg is not None:
        sg.tick()

def request_update_boot():
    """Restart into the full path with the module update check due now (app: modules.update)."""
    try:
        microcontroller.nvm[OTA_NVM_INDEX:OTA_NVM_INDEX + 4] = bytes(4)
    except Exception:
        pass
    nk.store().set(OTA_DUE_KEY, 1)
    _release_conductor()
    supervisor.reload()

def _back_to_fast_boot():
    """The full path has done its work: let the fast path start the product, so the hardware
    check (noknok_fit) runs before every product start. No-op with NOKNOK_FAST_BOOT = 0."""
    if _fast_boot_wanted():
        _release_conductor()
        log("[boot] full path done - restarting into the fast path")
        supervisor.reload()

def _behind_look(c):
    """DEV-505: a module that stayed behind was flashed or replaced: the daily module check is due now, so
    the brain gets its release number. A module that is only silent changes nothing. Never raises."""
    try:
        b = nk.release_behind()
        if b is None or c is None or _last_ota_check() is None:
            return
        mine = nk.active_set().get("m") or {}
        for uid, e in b["m"].items():
            m = c.by_uid(uid)
            if (m is None and uid not in mine) or (m is not None and e[1] is not None
                                                   and getattr(m, "firmware_version", None) != e[1]):
                log("[fw] %s is not the one that stayed behind - module check due" % e[0])
                _ota_check_again()
                return
    except Exception as e:
        log(f"[fw] look at the modules that stayed behind skipped: {e!r}")

def _fast_boot(creds, fresh):
    """H1-H3 then the product, offline first. Never returns on the happy path."""
    global _conductor
    t0 = time.monotonic()
    log("[boot] fast path (DEV-388): known modules, product before WiFi")
    _free_tls_room()
    if _usb_configured():                # USB devices enumerate while I2C is searched
        try:
            import noknok_usb
            if noknok_usb.available():
                noknok_usb.ensure_host_port()
        except Exception as e:
            log(f"[usb] early host port skipped ({e!r})")
    c = get_conductor(rescue_get_image=_cached_image)   # H2 (+ parked rescue from cache)
    if fresh and c is not None:
        _boot_hold_reset_check(c)        # power-on gesture on the same search result
    import noknok_fit                    # DEV-389: boot-only, unloaded before the product
    _hard_reset_if_needed()              # DEV-133/134: a USB step asked for a fresh host
    res = noknok_fit.run(globals(), c, creds, _parked_module)
    _fit.clear()
    _fit.update(res)
    if res["halt"]:
        alert_customer(release=False)
        noknok_fit.halt(globals(), c, res)       # P7: never returns
    if res["missing"] or res["boards"]:
        _field_alerts.append("missing module: " + ",".join(
            sorted(res["missing"]) + [b["type"] for b in res["boards"]]))
        set_signal("attention")
        service_tasks.append(signal_tick)
    _behind_look(c)
    alert_customer(release=False)
    _hard_reset_if_needed()              # DEV-133/134: a USB step asked for a fresh host
    if c is not None:
        c.hand_over()                    # the product's first enumerate() returns this
    _conductor = None
    log("[boot] fast path ready after %.1f s - product starts, WiFi joins in the background"
        % (time.monotonic() - t0))
    start_app_channel()
    run_product(connected=False)


def main():
    try:
        nk.nvm_ready()               # DEV-445: before the first nvm write
        nk.lock_fs()                 # DEV-421: before anything else runs
        _drive_boot()                # DEV-437: before anything makes /data
        _main()
    except Exception as e:
        _boot_crash(e)


def _boot_crash(e):
    """main() died of an exception: log it, count a strike, restart. Never returns."""
    strikes = _crash_count()
    try:
        log(f"[crash] boot path {type(e).__name__}: {e}  (strike {min(strikes + 1, CRASH_MAX)}/{CRASH_MAX})")
        _crash_event("start", e, strikes + 1, "/")   # in hello.events for the app
    except Exception:
        pass
    try:                             # own try: on the S3 console_file refuses it (OSError, stream op)
        import traceback
        traceback.print_exception(e, file=nk.console_file)   # never blocks (DEV-178)
    except Exception:
        pass
    try:
        nk.flush_settings()
    except Exception:
        pass
    if strikes >= CRASH_MAX:
        # Already parked and still failing before the product: retry slowly with soft
        # reloads. No nvm write per round, so a permanent fault cannot wear the flash.
        log(f"[crash] still failing after {CRASH_MAX} strikes — retry in {BOOT_CRASH_RETRY_S} s")
        time.sleep(BOOT_CRASH_RETRY_S)
        supervisor.reload()
    strikes += 1
    _add_strike(strikes, 4, True)    # our own hard reset keeps the strikes (DEV-303 marker)
    log(f"[crash] hard reset in {2 * strikes} s")
    time.sleep(2 * strikes)
    try:
        _release_conductor()
    except Exception:
        pass
    nk.hard_reset()                  # radio off first (DEV-172); fresh USB host too


def _main():
    # ── Cold-boot WiFi workaround (17 Sep 2026, CircuitPython 10.3.0, Pico 2 W) ──
    # After a POWER-ON or hard reset every WiFi join times out ("Unknown
    # failure 1", never associates), 3/3 attempts, however long the timeout;
    # after a soft reload the same code joins in 3 s. Bench-bisected: a tiny
    # code.py joins fine cold, but a multi-second compile freeze right after the
    # radio's cold init (this file + noknok.py are ~230 KB of source) leaves it
    # wedged, and nothing from Python un-wedges it — not waiting, not
    # radio.enabled off/on, not stop_station(). Only a VM reset does. So on the
    # power-on run we do the fresh-start bookkeeping and reload once; the
    # second run joins. Costs ~3 s per power-on. Real fix = no boot-time
    # compile (precompiled .mpy / frozen modules, DEV-38) — then drop this.
    if _is_fresh_start():                # DEV-457: the start markers below are in the Store's flash sector
        _pair_back()                     # not after a reload: the TLS block comes before the Store (DEV-331)
        _setup_code()                    # DEV-507: its copies are complete before any hotspot, also without one
    _rewifi_boot(_is_fresh_start())      # DEV-418: plugged in? Before the reload below
    if _is_fresh_start():
        # DEV-303 / DEV-212: our own hard reset keeps the strikes
        plugged_in = not _take_usbcrash_marker() and not _software_reset()
        if plugged_in:
            _set_crash_count(0)          # a power cycle always grants three fresh tries
        _hang_check(plugged_in)          # DEV-466
        try:                             # DEV-154: a real replug grants fresh safe-mode restarts
            if microcontroller.cpu.reset_reason == microcontroller.ResetReason.POWER_ON:
                _sm_clear()
                _wfix_clear()            # DEV-408
        except Exception:
            pass
        fast = _fast_boot_wanted()       # DEV-388: no reload on the fast path
        if not fast:
            _boot_hold_reset_check()     # v0.18: button held from power-on? wipe + AP
            nk._print("[boot] power-on — reloading once (cold-boot WiFi workaround, see main())")
            supervisor.reload()
    fresh = _is_fresh_start()
    global _tls_run
    _tls_run = _take_tls_run_marker()    # DEV-335: the block only where no product runs
    if _tls_run or _crash_count() >= CRASH_MAX:   # parked: only re-fetches, then reloads
        _hold_tls_room()                 # DEV-331: before the Store's first use
    log_new_boot()
    if _tls_run:
        log("[boot] TLS run: 64 KB held for HTTPS; reloads before the product (DEV-335)")
    log("[boot] noknok Pico W — starting")
    log("[boot] board " + _board_line())          # DEV-320: detected, never configured
    set_signal(None)                     # DEV-390: a colour LED keeps its last state over a restart
    global _skip_ota_once
    _skip_ota_once = _take_post_ota_marker()     # DEV-132: read + clear every run
    _sm_report()                         # DEV-154: a restart made by safemode.py
    # DEV-18: say which filesystem mode boot.py chose, and sweep any .tmp left
    # by a write that a power cut interrupted (the real file is untouched).
    log("[fs] CIRCUITPY drive %s — filesystem %s — runtime store: %s" % (
        ("VISIBLE to PCs (maker mode: program writes will fail)"
         if nk.usb_drive_visible() else "hidden"),
        "writable in short windows only" if not nk.usb_drive_visible()
        else "owned by the PC",
        nk.store().backend))
    if not _heal_writes(probe=True):     # DEV-408: the line above is the setting, this is the test
        log("[fs] but saving is REFUSED: %s" % _fs_fault)
    nk.clean_tmp()
    if not _tls_run:
        _settings_back()                 # DEV-443: the drive was made new
    _report_pin_config()                 # DEV-74: pins come only from settings.toml

    creds = load_wifi_credentials()
    step = _image_step()
    if step is not None:                 # DEV-226: new brain software on trial, or the old one came back
        step.check(globals(), creds)
    if not creds:
        log("[boot] No credentials — starting AP provisioning")
        _set_crash_count(0)              # DEV-212: a new setup starts without old strikes
        _drive_ok()                      # DEV-437: and with a new try to repair the drive
        run_ap_provisioning()
        return

    log(f"[boot] wifi.json ssid='{creds.get('ssid')}' "
        f"script_url={'present' if creds.get('script_url') else 'MISSING'}")

    if not _tls_run and _fast_boot_wanted():
        _fast_boot(creds, fresh)         # DEV-388: never returns on the happy path
    elif fresh:
        # A power-on run that is not fast after all (cannot normally happen: same test
        # as above): keep the cold-boot WiFi workaround.
        nk._print("[boot] power-on — reloading once (cold-boot WiFi workaround)")
        supervisor.reload()

    if _release_got() and not _image_wanted():   # DEV-396: before the network, it is not needed any more
        set_signal("busy")
        _install_release()
        return

    if (_tls_run or not product_script_exists() or nk.store().get(OTA_DUE_KEY)
            or nk.store().get(SWITCH_STORE_KEY) or _orders_due()):
        set_signal("busy")               # DEV-390: an install or update comes next, do not unplug

    # Direct-boot WiFi join can be flaky right after a hardware reset (the
    # radio/AP may need a moment). Try a few times.
    connected = False
    for attempt in range(1, 4):
        log(f"[boot] WiFi join attempt {attempt}/3")
        if connect_wifi(creds["ssid"], creds["password"]):
            connected = True
            break
        if attempt < 3:
            time.sleep(3)
    if not connected and not product_script_exists():
        connected = _join_again(creds)
    log(f"[boot] connect_wifi result: {'CONNECTED' if connected else 'FAILED'}")
    if connected:
        _rewifi_off()
        _restart_after_hotspot()         # DEV-427: soft reload since the hotspot, no internet yet

    if product_script_exists() and _crash_count() >= CRASH_MAX:
        # DEV-212: a pending product switch or module update goes first, it may be the fix.
        due = connected and (nk.store().get(OTA_DUE_KEY) or nk.store().get(SWITCH_STORE_KEY)
                             or _orders_due())
        heal = _take_heal()
        if not due:
            if heal and connected:
                _free_tls_room()
                set_signal("busy")
                _park_refetch(creds)         # restarts when a changed product was installed
            safe_idle(connected)             # never returns

    # The WiFi credentials are NEVER deleted here. A failed join means the
    # router is down, or out of range, or rebooting — not that the customer
    # wants to set the product up again. This used to wipe wifi.json after three
    # failed attempts and drop into AP mode, so a router hiccup at the wrong
    # moment forced a full re-setup in the app and, worse, the product would not
    # run at all until then. Only the factory-reset gesture deletes credentials.

    if connected:
        try:
            sync_time_ntp()
        except Exception as e:
            log(f"[ntp] setup error (ignored): {e}")

        if not _tls_run:
            _check_damage()              # DEV-443: before anything is downloaded

        if _release_got() and _image_wanted():   # DEV-226: the last part of a release, no Conductor yet
            _need_tls_run("brain software")
            set_signal("busy")
            step.run(globals())              # ends in a restart

        # Pending product switch (provision over home WiFi): fetch + compile the
        # new script BEFORE any Conductor exists (DEV-32 rule) and only then
        # replace the running one. A failure keeps the old product and says so.
        switch = nk.store().get(SWITCH_STORE_KEY)
        if isinstance(switch, dict) and switch.get("script_url") and not _release_waits():
            _need_tls_run("product switch pending")      # DEV-335: download in a TLS run
            done = _install_switch(switch)               # DEV-396: up to 3 counted attempts
            if done is None:
                _again("product switch")
                return
            if done:
                # Only now does the brain "become" the new product.
                save_wifi_credentials(creds["ssid"], creds.get("password") or "",
                                      switch["script_url"], switch.get("module_firmware"),
                                      switch.get("product_id"), switch.get("manifest_url"))
                creds = load_wifi_credentials() or creds
                _install_settings(switch.get("config_defaults"))
                _set_crash_count(0)              # DEV-212: the strikes were the old product's
                event("[CFG] product switched -> %s" % switch["script_url"].rsplit("/", 1)[-1])
            else:
                event("[CFG] %s product switch FAILED (download) — keeping the current product"
                      % _download_code())
                _field_alerts.append("product switch failed")
            nk.store().delete(SWITCH_STORE_KEY)          # last: a power cut before it repeats the switch
        creds = _run_orders(creds)               # DEV-409

        if product_script_exists():
            # Bring connected modules up to current firmware BEFORE handing off
            # to the product (includes the parked-module rescue). Best-effort;
            # the bus is released afterwards so product.py can own it.
            try:
                check_and_flash_modules(creds.get("module_firmware"))
            except Exception as e:
                log(f"[fw] check_and_flash_modules error (ignored): {e!r}")
            _heal_writes(before=_ota_check_again)    # DEV-408: before the due flag goes
            if nk.store().get(OTA_DUE_KEY):
                nk.store().delete(OTA_DUE_KEY)   # DEV-388: this boot's check ran
            _release_conductor()
            alert_customer()
            _hard_reset_if_needed()          # DEV-133/134: USB module moved -> fresh host
            _reload_for_clean_heap()         # DEV-132: only after an online OTA pass
            if _crash_count() >= CRASH_MAX:
                safe_idle(True)              # DEV-212: the pending work did not fix it
            _back_to_fast_boot()             # DEV-389: hardware check before the product
            set_signal(None)
            start_app_channel()              # after the last download, before the product
            run_product(connected=True)
        else:
            log("[boot] product.py missing — will download")
            if creds.get("manifest_url"):
                _need_tls_run("product download")        # DEV-335: download in a TLS run
            done = _attempt_install(creds.get("manifest_url"))
            if done:
                log("[boot] download OK — reloading to run product.py")
                supervisor.reload()
                return
            if done is None:
                _again("first install")
                return
            log("[boot] download failed — no product to run; offering setup "
                "(credentials kept, retried after 1 hour, later once a day)")
            run_ap_provisioning(_failed_wait_s())
    else:
        if product_script_exists():
            # Offline: the product runs anyway. No OTA, no NTP; a module parked
            # after a power cut is still rescued, from the on-device cache.
            log("[boot] offline — running the product without updates")
            if nk.store().get(OTA_DUE_KEY):
                # DEV-405: the check cannot run offline; drop it so the next boots take the
                # fast path. It is set again after the next join when the check is due.
                nk.store().delete(OTA_DUE_KEY)
            if _orders_due():            # DEV-409: try again an hour after the next join
                import noknok_orders
                noknok_orders.later()
            _reload_for_clean_heap()     # DEV-335: a TLS run never runs the product
            _back_to_fast_boot()         # DEV-389: rescue and hardware check happen there
            rescue_offline()
            alert_customer()
            _hard_reset_if_needed()      # DEV-133/134: a USB module was rescued
            set_signal(None)
            start_app_channel()          # hook only; carrier comes up if the network appears
            run_product(connected=False)
        else:
            log("[boot] offline and no product.py — offering setup "
                "(credentials kept, retried every 5 minutes)")
            run_ap_provisioning(SETUP_RETRY_OFFLINE_S)

# No main() call here: code.py (the stub) calls noknok_main.main() (DEV-283).


