import analogio # type: ignore
import math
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
    or too bright to measure the change). Above ~60000 (a dark room: the LDR in the megaohms) the ADC
    can't follow the source any more: board 2 in the dark read 63177 / 63973 = ratio 0.65 with 100k."""
    if not 1500 < plain < 60000 or pulled <= plain:
        return None
    ratio = (65535 / pulled - 1) / (65535 / plain - 1)
    return 100 if ratio < 0.6 else 10


def convert_reading(value, from_kohm, to_kohm):
    """The reading the same light (same LDR resistance) gives with another pull-up."""
    value = min(max(value, 1), 65534)
    r = from_kohm * value / (65535 - value)
    return int(65535 * r / (r + to_kohm))


# Automatic brightness: room light (LDR resistance in kOhm, lower = brighter) -> display brightness.
# Picked on board 1: evening room with a lamp (~110 kOhm) = 0.25, which Robert found right; a dark
# room (~3 MOhm, under foil) = 0.01; daylight (~2-20 kOhm) = 0.4-0.6. Between the points
# log(brightness) is linear in log(resistance) (the eye and the LDR both work in ratios); outside
# them it stays at the end value.
AUTO_CURVE = ((2, 0.6), (20, 0.4), (110, 0.25), (500, 0.06), (3000, 0.01))
AUTO_MIN = 0.003      # never darker than this (still visible with the red night color)
AUTO_UP_S = 3         # time constant when the room gets brighter (s)
AUTO_DOWN_S = 30      # ... and darker: slower, because the LDR takes a while to settle in the dark


def auto_target(r_kohm, offset=0.0):
    """Display brightness for a room light given as LDR resistance; offset in doublings
    (+1 = twice as bright everywhere, -1 = half)."""
    pts = AUTO_CURVE
    if r_kohm <= pts[0][0]:
        b = pts[0][1]
    elif r_kohm >= pts[-1][0]:
        b = pts[-1][1]
    else:
        for (r0, b0), (r1, b1) in zip(pts, pts[1:]):
            if r_kohm <= r1:
                f = math.log(r_kohm / r0) / math.log(r1 / r0)
                b = math.exp(math.log(b0) + f * (math.log(b1) - math.log(b0)))
                break
    return min(1.0, max(AUTO_MIN, b * 2 ** offset))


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
        self.remembered_kohm = None      # the last detection from before (stored), for a start in the dark
        self.settings_thresholds = (light_sensor_bright_threshold, light_sensor_dark_threshold)

        # The lower the numbers, the brighter the area
        self.levels = [BrightnessMode.BRIGHT, BrightnessMode.NORMAL, BrightnessMode.DARK]
        self.thresholds = [light_sensor_bright_threshold, light_sensor_dark_threshold]

        self.current_index = len(self.thresholds) // 2

        self.margin = 1000 # Hysteresis margin

        self.auto = False         # automatic (smooth) brightness instead of the three levels
        self.auto_offset = 0.0    # doublings, from the "brighter / darker" setting
        self._auto_b = None       # smoothed brightness
        self._auto_ms = 0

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

    def resistance_kohm(self, value):
        """LDR resistance for a raw reading (the LDR goes to GND, the pull-up to 3.3 V)."""
        value = min(max(value, 1), 65534)
        return self.pullup_kohm * value / (65535 - value)

    def set_offset(self, offset) -> None:
        """The "darker / brighter" setting. A change shows at once (no smoothing): it is
        a choice made on the setup page while looking at the clock, not a change of room light."""
        if self._auto_b is not None and offset != self.auto_offset:
            self._auto_b *= 2 ** (offset - self.auto_offset)
        self.auto_offset = offset

    def auto_brightness(self):
        """Smooth brightness (float) that follows the room light: quick when it gets brighter,
        slow when it gets darker, so a passing shadow does not make the display jump."""
        target = auto_target(self.resistance_kohm(self.read()), self.auto_offset)
        now = time.monotonic_ns() // 1000000
        if self._auto_b is None:
            self._auto_b = target
        else:
            dt = min(max(now - self._auto_ms, 0), 600000) / 1000
            tau = AUTO_UP_S if target > self._auto_b else AUTO_DOWN_S
            k = 1 - math.exp(-dt / tau)
            lb = math.log(self._auto_b)
            self._auto_b = math.exp(lb + (math.log(target) - lb) * k)
        self._auto_ms = now
        return self._auto_b

    def get_brightness(self):
        """
        Get the appropriate brightness of the display under the light conditions picked up
        by the sensor: a BrightnessMode, or a float (0-1) with automatic brightness on.
        """
        if self.auto:
            return self.auto_brightness()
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