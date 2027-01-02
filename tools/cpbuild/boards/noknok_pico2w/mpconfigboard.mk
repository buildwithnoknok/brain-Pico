# noknok brain on a Raspberry Pi Pico 2 W, two slots for the software (DEV-223). pins.c and
# pico-sdk-configboard.h come from upstream's raspberry_pi_pico2_w (build_pico.sh copies them).
# Up to the next comment: upstream's raspberry_pi_pico2_w at 11.0.0, without its _EVE = 1 and WEB_WORKFLOW = 1 (DEV-470).
USB_VID = 0x239A
USB_PID = 0x8162
USB_PRODUCT = "Pico 2 W"
USB_MANUFACTURER = "Raspberry Pi"

CHIP_VARIANT = RP2350
CHIP_PACKAGE = A
CHIP_FAMILY = rp2

EXTERNAL_FLASH_DEVICES = "W25Q32JVxQ"

CIRCUITPY_CYW43 = 1
CIRCUITPY_SSL = 1
CIRCUITPY_HASHLIB = 1
CIRCUITPY_MDNS = 1
CIRCUITPY_SOCKETPOOL = 1
CIRCUITPY_WIFI = 1

CFLAGS += \
    -DCYW43_PIN_WL_DYNAMIC=0 \
	-DCYW43_DEFAULT_PIN_WL_HOST_WAKE=24 \
	-DCYW43_DEFAULT_PIN_WL_REG_ON=23 \
	-DCYW43_DEFAULT_PIN_WL_CLOCK=29 \
	-DCYW43_DEFAULT_PIN_WL_DATA_IN=24 \
	-DCYW43_DEFAULT_PIN_WL_DATA_OUT=24 \
	-DCYW43_DEFAULT_PIN_WL_CS=25 \
	-DCYW43_WL_GPIO_COUNT=3 \
	-DCYW43_WL_GPIO_LED_PIN=0 \
	-DCYW43_PIO_CLOCK_DIV_INT=3

# DEV-470: what has no use on a noknok brain, off (official build options; about 550 KB). The web workflow (files over WiFi: the
# drive is read-only for it), Bluetooth over an extra chip (the Pico 2 W is set up by hotspot, ADR-001), HDMI, game engine, EVE and LED
# matrix displays, camera + QR, USB webcam, USB sound card, floppy drives. Second package (D-065): sound without a module, screens on
# the brain's own pins, ulab, and small parts nothing uses. The pin modules, USB keyboard + MIDI and alarm stay in.
# BITBANGIO and MEMORYMAP must stay: this port's busio.I2C and rp2pio need them.
NOKNOK_OFF = WEB_WORKFLOW BLEIO_HCI PICODVI PICODVI_AUDIOOUT PICOGAME _EVE RGBMATRIX IMAGECAPTURE QRIO USB_VIDEO USB_AUDIO FLOPPYIO \
	AUDIOBUSIO AUDIOBUSIO_I2SOUT AUDIOBUSIO_PDMIN AUDIOCORE AUDIOI2SIN AUDIOMIXER AUDIOMP3 AUDIOPWMIO SYNTHIO AUDIOEFFECTS AUDIOSPEED \
	AUDIOFILEWRITER \
	DISPLAYIO BUSDISPLAY EPAPERDISPLAY FOURWIRE I2CDISPLAYBUS PARALLELDISPLAYBUS VECTORIO TERMINALIO TERMINALIO_VT100 FRAMEBUFFERIO \
	SHARPDISPLAY BITMAPTOOLS BITMAPFILTER GIFIO LVFONTIO FONTIO TILEPALETTEMAPPER PERSIST_USER_DISPLAY JPEGIO BOARD_DISPLAY \
	ULAB AESIO I2CTARGET BITOPS LOAD_NATIVE STORAGE_MAP_FILE MSGPACK CODEOP GETPASS LOCALE ATEXIT WARNINGS
$(foreach m,$(NOKNOK_OFF),$(eval override CIRCUITPY_$(m) = 0))

# The flash layout below is also in tools/image/build_brain_pico_slots.py; its test compares the two.
# The largest image (link.ld has the same number), also the limit of dualbank.flash. A slot has 1856 KB: the last 4 KB
# of slot B, 0x3A1000, belong to the setup code (keep.c, DEV-507). Never raise this number.
CFLAGS += -DCIRCUITPY_FIRMWARE_SIZE='(1852 * 1024)'
SRC_C += boards/$(BOARD)/keep.c
# The Store (nvm), behind both slots; the drive follows it.
CFLAGS += -DCIRCUITPY_INTERNAL_NVM_OFFSET=0x3A2000
CIRCUITPY_DUALBANK = 1
# The drive never grows into the slots.
CIRCUITPY_STORAGE_EXTEND = 0

# No wait for safe mode in the first second of a start (official option, DEV-415 / D-059): a second reset or a short power
# dip there cannot leave the brain dark. BOOT opens no safe mode either; crashes and power dips still do (safemode.py).
CIRCUITPY_SKIP_SAFE_MODE_WAIT = 1

# The noknok program (tools/image/freeze_set.py writes this file, build_pico.sh puts it here).
FROZEN_MANIFEST = $(abspath boards/$(BOARD)/frozen/manifest.py)
