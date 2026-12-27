# software/lib — CircuitPython libraries the brain needs

Pinned copies of the Adafruit CircuitPython Bundle `.mpy` files that `code.py`
imports (MIT, © Adafruit Industries). Kept in the repo so a brain is
reproducible from one commit and so the one-file recovery image (DEV-38) can be
built without fetching a bundle. Copy the whole folder to `/lib` on the Pico.

| File | For |
|------|-----|
| `adafruit_httpserver/` | the setup-AP HTTP server (`/connect`, `/roles/*`, `/rpc`) |
| `adafruit_requests.mpy` + `adafruit_connection_manager.mpy` | HTTPS downloads (product script, firmware index + images) |
| `adafruit_ntp.mpy` | not used by the brain since code.py 0.126 (`noknok_ntp` instead, DEV-465); kept for products that import it |
| `adafruit_ble/` (10.1.5) | BLE setup carrier (`noknok_ble.py`), only used on boards with native BLE (ESP32-S3); unused on the Pico |

From the Adafruit bundle **11.x, 20261215** (DEV-357). CircuitPython 10.3.1 and 11.0.0 both
use mpy v6.3 and the 10.x and 11.x bundle files carry the same header, so this one folder serves
both. Refresh from the matching bundle whenever the mpy version changes (check the first bytes:
`4d 06` = v6). Originally rescued from the bench brain on 15 Sep 2026.
