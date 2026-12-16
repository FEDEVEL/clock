"""
Runs at every start, before code.py. It sets up USB:

- The clock's own serial port (the one clock_setup.html connects to) is always there.
- The serial console (REPL) is a second port only with the "Developer option" setting on,
  so a normal user sees just one port to pick. A change of that setting restarts the clock.
- Bottom button held at start-up: USB drive (to copy files) AND the console, whatever the
  setting says. This is the rescue if the console is off and something needs fixing.
- The USB device is named "FDVL Clock", so it is easy to find in the browser's port list.

If anything here fails, CircuitPython keeps its defaults (console and drive on).
"""

import digitalio
import microcontroller
import neopixel_write
import storage
import supervisor
import usb_cdc

from fdvl_config import BTN_BOTTOM_PIN, DISPLAY_PIN_1, DISPLAY_PIN_2

# The SK6812 LEDs glow faintly blue from power-on until they receive their first
# data. Send "all off" as early as possible; code.py draws the time shortly after.
for pin, count in ((DISPLAY_PIN_1, 28), (DISPLAY_PIN_2, 3)):
    leds = digitalio.DigitalInOut(pin)
    leds.direction = digitalio.Direction.OUTPUT
    neopixel_write.neopixel_write(leds, bytearray(3 * count))
    leds.deinit()

# Set up the button pin
button = digitalio.DigitalInOut(BTN_BOTTOM_PIN)
button.switch_to_input(pull=digitalio.Pull.UP)

button_held = not button.value  # pulled low = pressed


def developer_mode():
    """The "developer_mode" setting (fdvl_store); off if it can't be read."""
    try:
        from fdvl_store import Store
        stored = Store(microcontroller.nvm).settings
        if stored is None:  # nothing stored yet: the old settings file (first start with this firmware)
            import json
            with open("/settings.txt") as f:
                stored = json.load(f)
        return stored.get("developer_mode") is True
    except Exception as e:
        print("developer_mode unreadable:", e)
        return False


try:
    supervisor.set_usb_identification(manufacturer="FEDEVEL", product="FDVL Clock")
except Exception as e:  # older CircuitPython: keep the default name
    print("USB name not set:", e)

console = button_held or developer_mode()
usb_cdc.enable(console=console, data=True)
print("USB console", "on" if console else "off", "(button)" if button_held else "")

if button_held:
    storage.enable_usb_drive()
else:
    storage.disable_usb_drive()