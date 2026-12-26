# noknok brain on a Waveshare ESP32-S3-Zero (DEV-224 / DEV-225). pins.c and board.c come from
# upstream's waveshare_esp32_s3_zero (build_s3.sh copies them).
USB_VID = 0x303a
USB_PID = 0x81B4
USB_PRODUCT = "noknok brain S3-Zero"
USB_MANUFACTURER = "noknok"

IDF_TARGET = esp32s3

CIRCUITPY_ESP_FLASH_MODE = qio
CIRCUITPY_ESP_FLASH_FREQ = 80m
CIRCUITPY_ESP_FLASH_SIZE = 4MB
CIRCUITPY_ESP_PSRAM_SIZE = 2MB
CIRCUITPY_ESP_PSRAM_MODE = qio
CIRCUITPY_ESP_PSRAM_FREQ = 80m

CIRCUITPY_USB_HOST = 1
CIRCUITPY_MAX3421E = 0

# override: mpconfigport.mk sets 0 for every 4 MB board (its own table has one slot, ours has two).
override CIRCUITPY_DUALBANK = 1
# The drive never grows into the second slot.
override CIRCUITPY_STORAGE_EXTEND = 0

# D-045: what a noknok brain does not use, off.
NOKNOK_OFF = DISPLAYIO BUSDISPLAY EPAPERDISPLAY FOURWIRE I2CDISPLAYBUS PARALLELDISPLAYBUS VECTORIO \
	TERMINALIO TERMINALIO_VT100 FRAMEBUFFERIO RGBMATRIX SHARPDISPLAY BITMAPTOOLS BITMAPFILTER GIFIO \
	LVFONTIO FONTIO TILEPALETTEMAPPER _EVE PERSIST_USER_DISPLAY JPEGIO JPEGIO_FAST QRIO \
	WEB_WORKFLOW BLE_FILE_SERVICE BLE_SERIAL_SERVICE ESPCAMERA AUDIOBUSIO AUDIOBUSIO_I2SOUT \
	AUDIOBUSIO_PDMIN AUDIOCORE AUDIOI2SIN AUDIOMIXER AUDIOMP3 AUDIOPWMIO SYNTHIO USB_AUDIO USB_MIDI \
	ULAB CANIO ESPULP PS2IO ONEWIREIO SDCARDIO SDIOIO TOUCHIO COUNTIO ROTARYIO FREQUENCYIO PULSEIO \
	ANALOGBUFIO BITBANGIO KEYPAD KEYPAD_DEMUX KEYPAD_KEYMATRIX KEYPAD_KEYS KEYPAD_SHIFTREGISTERKEYS \
	PIXELMAP RAINBOWIO MSGPACK USB_HID
$(foreach m,$(NOKNOK_OFF),$(eval override CIRCUITPY_$(m) = 0))

# No wait for safe mode in the first second of a start (official option, DEV-415 / D-059): a second reset or a short power
# dip there cannot leave the brain dark. BOOT opens no safe mode either; crashes and power dips still do (safemode.py).
CIRCUITPY_SKIP_SAFE_MODE_WAIT = 1

# The noknok program (tools/image/freeze_set.py writes this file, build_s3.sh puts it here).
FROZEN_MANIFEST = $(abspath boards/$(BOARD)/frozen/manifest.py)
