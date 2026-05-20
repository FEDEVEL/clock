"""
This script runs upon booting of device. It checks the state of the USR1 button.
If it is pressed, it connects in USB drive mode, which allows the uploading of files.
If the button is not pressed, the device will connect normally, which allows the user
to connect to it via the clock_setup.html page (which they most open on their device
and connect to the clock through).
"""

import digitalio
import storage
import usb_cdc

from fdvl_config import BTN_BOTTOM_PIN

# Set up the button pin
button = digitalio.DigitalInOut(BTN_BOTTOM_PIN)
button.switch_to_input(pull=digitalio.Pull.UP)

# Enable serial always
usb_cdc.enable(console=True, data=True)

# If the button is pressed at boot, enable USB drive
if not button.value:  # Button pulled low (pressed)
    storage.enable_usb_drive()
else:
    storage.disable_usb_drive()