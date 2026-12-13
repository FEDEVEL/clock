import analogio # type: ignore
import time

# The light sensor (LDR to GND) has a pull-up to 3.3 V: 10 kOhm on the first boards, 100 kOhm on newer
# ones. The threshold settings are readings for a 10 kOhm pull-up; they are converted to the fitted one,
# so both versions switch at the same light level.
REFERENCE_PULLUP_KOHM = 10
PADS_BANK0 = 0x4001C000     # RP2040 pad control registers
PAD_PULL_UP = 0x08


def pullup_from_readings(plain, pulled):
    """Which pull-up is fitted (10 or 100 kOhm), from a reading without and with the RP2040's internal
    pull-up (~30-80 kOhm) switched on. (65535/v - 1) is proportional to the total pull-up, so the ratio
    does not depend on the light: ~0.75-0.9 with 10k, ~0.2-0.45 with 100k. None = can't tell (too dark
    or too bright to measure the change)."""
    if not 1500 < plain < 64500 or pulled <= plain:
        return None
    ratio = (65535 / pulled - 1) / (65535 / plain - 1)
    return 100 if ratio < 0.6 else 10


def convert_reading(value, from_kohm, to_kohm):
    """The reading the same light (same LDR resistance) gives with another pull-up."""
    value = min(max(value, 1), 65534)
    r = from_kohm * value / (65535 - value)
    return int(65535 * r / (r + to_kohm))


class BrightnessMode:
    """
    How bright is the display supposed to be. The actual brightness is set 
    in fdvl_display.py based on the user settings.
    """
    OFF = 0
    DARK = 1
    NORMAL = 2
    BRIGHT = 3

class LightSensor:
    def __init__(self, adc_pin, light_sensor_bright_threshold, light_sensor_dark_threshold, pad=27):
        self.adc = analogio.AnalogIn(adc_pin)
        self.pad = pad                   # GPIO number, for the pull-up test
        self.pullup_kohm = REFERENCE_PULLUP_KOHM
        self.detected_kohm = None        # result of detect_pullup()
        self.settings_thresholds = (light_sensor_bright_threshold, light_sensor_dark_threshold)

        # The lower the numbers, the brighter the area
        self.levels = [BrightnessMode.BRIGHT, BrightnessMode.NORMAL, BrightnessMode.DARK]
        self.thresholds = [light_sensor_bright_threshold, light_sensor_dark_threshold]

        self.current_index = len(self.thresholds) // 2

        self.margin = 1000 # Hysteresis margin

    def read(self, samples: int = 16) -> int:
        """Raw sensor value (0-65535, lower = brighter), averaged over a few samples."""
        total = 0
        for _ in range(samples):
            total += self.adc.value
        return total // samples

    def detect_pullup(self):
        """Switch the RP2040's internal pull-up on for a moment and see how much the reading moves.
        Returns 10, 100 or None (can't tell now, or no register access e.g. in the emulator)."""
        try:
            import memorymap  # type: ignore
            regs = memorymap.AddressRange(start=PADS_BANK0, length=0x80)
        except Exception:
            return None
        off = 4 + 4 * self.pad
        reg = int.from_bytes(regs[off:off + 4], "little")
        try:
            plain = self.read(64)
            regs[off:off + 4] = (reg | PAD_PULL_UP).to_bytes(4, "little")
            time.sleep(0.02)
            pulled = self.read(64)
        finally:
            regs[off:off + 4] = reg.to_bytes(4, "little")
        self.detected_kohm = pullup_from_readings(plain, pulled)
        return self.detected_kohm

    def set_pullup(self, kohm) -> None:
        self.pullup_kohm = kohm
        self.update_thresholds(*self.settings_thresholds)

    def update_thresholds(self, bright, dark) -> None:
        """bright/dark are readings for a 10 kOhm pull-up (as in the settings)."""
        self.settings_thresholds = (bright, dark)
        k = self.pullup_kohm
        self.thresholds = [convert_reading(bright, REFERENCE_PULLUP_KOHM, k),
                           convert_reading(dark, REFERENCE_PULLUP_KOHM, k)]

    def get_brightness(self) -> BrightnessMode:
        """
        Get the appropriate brightness mode of the display
        under the light conditions picked up by the sensor.
        """
        value = self.adc.value

        # Going towards lower values, higher brightness
        if self.current_index > 0:
            boundary = self.thresholds[self.current_index - 1]
            # Change state if stepping under margin
            if value < boundary - self.margin:
                self.current_index -= 1

        # Going towards higher values, lower brightness
        if self.current_index < len(self.levels) - 1:
            boundary = self.thresholds[self.current_index]
            # Change state if stepping over margin
            if value > boundary + self.margin:
                self.current_index += 1

        return self.levels[self.current_index]