# fdvl_display.py
import time
import neopixel # type: ignore

try:
    import supervisor # type: ignore
except ImportError:
    supervisor = None


# Power model of the whole clock at the 5 V USB input, measured with a Joulescope JS320 and checked
# against a USB power meter (2026-12-21, board 1; the earlier PPK2 model read ~1.7x too high):
#   I = BASE_MA + LED_A * S
#   S = sum over all LEDs and channels of value / 255 * brightness (one full channel = 1)
# Each channel costs 11.13 mA at 255, the same for red, green and blue, linear in the value
# (21 frames up to S = 17.4 and 93 lit channels: error under 1.5 mA). MCU spikes add ~+35 mA for
# microseconds. Peaks: each LED runs its own ~1 kHz PWM, unsynchronized, so the short-time current
# is the mean plus random overlaps, far below "every lit channel on at once".
BASE_MA = 55.0
LED_A = 11.13
# The limiter is stricter than the estimate: model x 1.05 + 10 mA (MCU peaks, model error)
LIMIT_SCALE = 1.05
LIMIT_EXTRA_MA = 10
# Hard ceilings for the whole clock. Settings and test commands can only go lower, never higher.
HARD_LIMIT_USB_HOST_MA = 500   # a computer's USB 2.0 port
HARD_LIMIT_MA = 1500           # a charger (the whole clock draws at most ~1.11 A: all white + buzzer)


def led_ma(units):
    """Estimated LED current (mA) for S channel units."""
    return LED_A * units


def max_units(limit_ma):
    """Largest S the limiter allows for a whole-clock limit (with its safety margin)."""
    budget = (limit_ma - LIMIT_EXTRA_MA) / LIMIT_SCALE - BASE_MA
    if budget <= 0:
        return 0.0
    return budget / LED_A


def led_heat_ma(units):
    """LED current as the room-temperature model was calibrated (the 2026-12-13 PPK2 model, ~1.7x the
    real current). fdvl_roomtemp's degrees-per-watt coefficients were fitted to this, so it stays."""
    return 17.5 * units + 0.2285 * units * units


from fdvl_settings_manager import Settings, ColorSettings
from fdvl_rtc import RTCTime
from fdvl_ticker import Ticker
from fdvl_lightsensor import LightSensor, BrightnessMode

MINIMUM_PREVIEW_S = 130   # the page ends its preview after 120 s


class Display:
    IDLE_SCREEN = "time"   # until the settings are applied
    CALENDAR_WEEKDAY = "number"
    FAHRENHEIT = False

    def update_settings(self, settings: Settings):
        # Update brightness levels
        self.BRIGHT_BRIGHTNESS = settings.bright_brightness
        self.NORMAL_BRIGHTNESS = settings.normal_brightness
        self.DARK_BRIGHTNESS = settings.dark_brightness
        self.OFF_BRIGHTNESS = settings.off_brightness

        # Update colors
        self.DEFAULT_COLOR = settings.display_default_color
        self.TIMER_POSITIVE_COLOR = settings.display_positive_color
        self.TIMER_NEGATIVE_COLOR = settings.display_negative_color
        self.STOPWATCH_COLOR = settings.display_stopwatch_color
        self.NIGHT_COLOR = settings.display_night_color

        # Night mode time
        self.NIGHT_COLOR_HOURS_START = settings.night_color_hours_start
        self.NIGHT_COLOR_MINUTES_START = settings.night_color_minutes_start
        self.NIGHT_COLOR_HOURS_END = settings.night_color_hours_end
        self.NIGHT_COLOR_MINUTES_END = settings.night_color_minutes_end

        # Dots always on
        self.DOTS_ALWAYS_ON = settings.dots_always_on
        self.HOUR_LEADING_ZERO = settings.hour_leading_zero

        self.MIN_BRIGHTNESS = settings.min_brightness
        self.MIN_BRIGHTNESS_NIGHT = settings.min_brightness_night
        self.KEEP_COLOR_WHEN_DIM = settings.keep_color_when_dim
        self.CURRENT_LIMIT_PC_MA = settings.current_limit_pc_ma
        self.CURRENT_LIMIT_CHARGER_MA = settings.current_limit_charger_ma

        self.WAKE_ENABLED = settings.wake_enabled
        self.WAKE_MINUTE_OF_DAY = settings.wake_hour * 60 + settings.wake_minute
        self.WAKE_WINDOW_MINUTES = settings.wake_window_minutes
        self.WAKE_HOLD_MINUTES = settings.wake_hold_minutes
        self.WAKE_COLOR = settings.wake_color
        self.BEDTIME_ENABLED = settings.bedtime_enabled
        self.BEDTIME_WINDOW_MINUTES = settings.bedtime_window_minutes
        self.TEMP_COLOR = settings.temp_color_enabled
        self.TEMP_NEUTRAL_C = settings.temp_color_neutral
        self.TEMP_SPAN_C = settings.temp_color_span
        self.IDLE_SCREEN = settings.idle_screen
        self.CALENDAR_WEEKDAY = settings.calendar_weekday
        self.FAHRENHEIT = settings.temp_fahrenheit
        self.set_room_temp(self.room_c)

    # Seven-segment patterns (a, b, c, d, e, f, g)
    DIGIT_PATTERNS = {
        0: [1, 1, 1, 1, 1, 1, 0],
        1: [0, 1, 1, 0, 0, 0, 0],
        2: [1, 1, 0, 1, 1, 0, 1],
        3: [1, 1, 1, 1, 0, 0, 1],
        4: [0, 1, 1, 0, 0, 1, 1],
        5: [1, 0, 1, 1, 0, 1, 1],
        6: [1, 0, 1, 1, 1, 1, 1],
        7: [1, 1, 1, 0, 0, 0, 0],
        8: [1, 1, 1, 1, 1, 1, 1],
        9: [1, 1, 1, 1, 0, 1, 1],
        '-': [0, 0, 0, 0, 0, 0, 1],  # Middle bar for negative sign
        ' ': [0, 0, 0, 0, 0, 0, 0],  # dark (hour without leading zero)
    }
    # Letters a 7-segment digit can draw (show_text). M and W are the usual stand-ins (top bar over two
    # legs, and the zigzag); no K, V, X: they show as blank.
    LETTER_PATTERNS = {
        'A': [1, 1, 1, 0, 1, 1, 1], 'b': [0, 0, 1, 1, 1, 1, 1], 'C': [1, 0, 0, 1, 1, 1, 0],
        'c': [0, 0, 0, 1, 1, 0, 1], 'd': [0, 1, 1, 1, 1, 0, 1], 'E': [1, 0, 0, 1, 1, 1, 1],
        'F': [1, 0, 0, 0, 1, 1, 1], 'G': [1, 0, 1, 1, 1, 1, 0], 'H': [0, 1, 1, 0, 1, 1, 1],
        'h': [0, 0, 1, 0, 1, 1, 1], 'I': [0, 0, 0, 0, 1, 1, 0], 'i': [0, 0, 1, 0, 0, 0, 0],
        'J': [0, 1, 1, 1, 1, 0, 0], 'L': [0, 0, 0, 1, 1, 1, 0], 'n': [0, 0, 1, 0, 1, 0, 1],
        'o': [0, 0, 1, 1, 1, 0, 1], 'P': [1, 1, 0, 0, 1, 1, 1], 'q': [1, 1, 1, 0, 0, 1, 1],
        'r': [0, 0, 0, 0, 1, 0, 1], 'S': [1, 0, 1, 1, 0, 1, 1], 't': [0, 0, 0, 1, 1, 1, 1],
        'U': [0, 1, 1, 1, 1, 1, 0], 'u': [0, 0, 1, 1, 1, 0, 0], 'y': [0, 1, 1, 1, 0, 1, 1],
        'M': [1, 0, 1, 0, 1, 0, 0], 'W': [0, 1, 0, 1, 0, 1, 0],
        '°': [1, 1, 0, 0, 0, 1, 1], '_': [0, 0, 0, 1, 0, 0, 0],
    }

    def text_pattern(self, ch):
        """Segments for one character of show_text: a digit, '-', ' ', or a letter (upper or lower
        case is used when only one of them can be drawn)."""
        if ch.isdigit():
            return self.DIGIT_PATTERNS[int(ch)]
        for c in (ch, ch.upper(), ch.lower()):
            if c in self.DIGIT_PATTERNS:
                return self.DIGIT_PATTERNS[c]
            if c in self.LETTER_PATTERNS:
                return self.LETTER_PATTERNS[c]
        return [0] * 7

    def show_text(self, text, color: ColorSettings, dots=False, boost=1.0):
        """Four characters (e.g. "17 12", "21°C", "Po17"), with the colon on or off. The brightness
        is the clock's own (light sensor) times 'boost' (alarms breathe up to 3x), and the current
        limit applies as always."""
        text = (text + "    ")[:4]
        self.set_brightness(self.light_sensor.get_brightness())  # a level (fixed levels) or a float (automatic)
        if self.brightness_override is None:
            self.brightness = min(1.0, self.brightness * boost)
        for n, ch in enumerate(text):
            for i, on in enumerate(self.text_pattern(ch)):
                self.pixels1[7 * n + self.SEGMENT_OFFSETS[i]] = color.to_tuple() if on else self.OFF.to_tuple()
        dot = color if dots else self.OFF
        self.pixels2[0] = dot.to_tuple()
        self.pixels2[1] = dot.to_tuple()
        self.pixels2[2] = self.OFF.to_tuple()
        self._show(color)
        self._remember("text", 0, 0, False, dots, color)
        self._shown_text = text[:2] + (":" if dots else " ") + text[2:]
    SEGMENT_OFFSETS = [3, 4, 6, 0, 1, 2, 5]  # a, b, c, d, e, f, g

    # The outline of the last two digits, clockwise from the lower left, like a speedometer: (digit, segment).
    # Monday-Sunday are the first seven; the eighth (bottom left) stays dark and marks where the week starts.
    WEEK_RING = ((2, 4), (2, 5), (2, 0), (3, 0), (3, 1), (3, 2), (3, 3))
    RING_DIM = 0.2     # the other days, next to today at full color

    def show_week_ring(self, rtc_time, color: ColorSettings):
        """Calendar with the weekday as a ring (Robert, 2026-12-23): the day of the month, then seven
        segments, one per day, today bright. Saturday and Sunday in the stopwatch color (each theme picks
        it to stand apart from the day color); at night everything in the night color."""
        today = iso_weekday(rtc_time.year, rtc_time.mon, rtc_time.mday) - 1
        weekend = color if self.is_night(rtc_time.hour, rtc_time.min) else self.STOPWATCH_COLOR
        self.set_brightness(self.light_sensor.get_brightness())
        if self.brightness_override is None:
            # today needs two steps of the LEDs, so the other days can still show at one
            top = min(max(c.r, c.g, c.b) for c in (color, weekend)) or 255
            self.brightness = min(1.0, max(self._at_least_minimum(self.brightness), self._floor(color), -(-512 // top) / 256))
        steps = max(1, int(self.brightness * 256))
        self.pixels1.fill((0, 0, 0))
        self.pixels2.fill((0, 0, 0))
        text = "%2d" % rtc_time.mday
        for n, ch in enumerate(text):
            for i, on in enumerate(self.text_pattern(ch)):
                if on:
                    self.pixels1[7 * n + self.SEGMENT_OFFSETS[i]] = color.to_tuple()
        for day, (n, i) in enumerate(self.WEEK_RING):
            rgb = (weekend if day > 4 else color).to_tuple()
            if day != today:
                top = max(rgb) or 1
                f = min(1.0, max(self.RING_DIM, -(-256 // steps) / top))  # never rounded down to dark
                rgb = tuple(int(c * f + 0.999) if c == top else int(c * f) for c in rgb)
            self.pixels1[7 * n + self.SEGMENT_OFFSETS[i]] = rgb
        self._show(color)
        self._remember("text", 0, 0, False, False, color)
        self._shown_text = text + " o%d" % (today + 1)

    def __init__(self, pin1, pin2, ticker: Ticker, light_sensor: LightSensor):    
        # Brightness settings
        self.BRIGHT_BRIGHTNESS = 0.1
        self.NORMAL_BRIGHTNESS = 0.05
        self.DARK_BRIGHTNESS = 0.02
        self.OFF_BRIGHTNESS = 0.01

        # LED Configuration
        self.NUM_LEDS_CHAIN1 = 28  # LED201-LED228
        self.NUM_LEDS_CHAIN2 = 3   # LED229-LED231
        self.PIXEL_ORDER = "GRB"
        self.DEFAULT_COLOR = ColorSettings(r = 50, g = 100, b = 25)
        self.TIMER_POSITIVE_COLOR = ColorSettings(r = 0, g = 255, b = 0)
        self.TIMER_NEGATIVE_COLOR = ColorSettings(r = 255, g = 0, b = 0)
        self.STOPWATCH_COLOR = ColorSettings(r = 0, g = 0, b = 255)
        self.ALARM_COLOR = ColorSettings(r = 255, g = 140, b = 0)  # amber in every theme (fdvl_alarms)
        self.NIGHT_COLOR = ColorSettings(r = 255, g = 0, b = 0) #RGB NIGHT MODE COLOR
        # Night color is used from START (inclusive) until END (exclusive), and the
        # window may cross midnight, e.g. 22:00 -> 05:00. START == END disables it.
        self.NIGHT_COLOR_HOURS_START = 22
        self.NIGHT_COLOR_MINUTES_START = 0
        self.NIGHT_COLOR_HOURS_END = 5
        self.NIGHT_COLOR_MINUTES_END = 0
        self.OFF = ColorSettings(r = 0, g = 0, b = 0)
        self.DOTS_ALWAYS_ON = False
        self.MIN_BRIGHTNESS = 0
        self.MIN_BRIGHTNESS_NIGHT = 0
        self.night = False            # inside the night hours (set by the main loop)
        self.minimum_preview = None   # "day" / "night": show that minimum now (see preview_minimum)
        self.minimum_preview_end = 0
        self.KEEP_COLOR_WHEN_DIM = True
        self.CURRENT_LIMIT_PC_MA = 400
        self.CURRENT_LIMIT_CHARGER_MA = 900
        self.WAKE_ENABLED = False
        self.WAKE_MINUTE_OF_DAY = 6 * 60
        self.WAKE_WINDOW_MINUTES = 60
        self.WAKE_HOLD_MINUTES = 30
        self.WAKE_COLOR = ColorSettings(r = 0, g = 255, b = 0)
        self.BEDTIME_ENABLED = False
        self.BEDTIME_WINDOW_MINUTES = 60
        self.TEMP_COLOR = False      # day color a little colder / warmer with the room temperature
        self.TEMP_NEUTRAL_C = 22.0
        self.TEMP_SPAN_C = 2.0
        self.room_estimate = None    # latest room temperature estimate (status), even while settling
        self.room_c = None           # estimated room temperature (fdvl_roomtemp), None = not known yet
        self.day_color = self.DEFAULT_COLOR  # DEFAULT_COLOR, tinted if TEMP_COLOR
        self.side_units = (0.0, 0.0)  # S of the left / right two digits (colon half each), for fdvl_roomtemp
        self.current_ma = 0      # estimated LED current of the last frame
        self.limited = False     # True if the last frame was dimmed to stay under the limit
        self.units = 0.0         # S of the power model for the last frame
        self.wake_filled = (0, 0)  # (filled, lit) segments of the last wake-up frame

        self.pixels1 = neopixel.NeoPixel(pin1, self.NUM_LEDS_CHAIN1, pixel_order=self.PIXEL_ORDER, auto_write=False)
        self.pixels2 = neopixel.NeoPixel(pin2, self.NUM_LEDS_CHAIN2, pixel_order=self.PIXEL_ORDER, auto_write=False)
        self.brightness = self.NORMAL_BRIGHTNESS
        self.ticker = ticker
        self.light_sensor = light_sensor

        # Set only by the "test_display" serial command (for measuring the LEDs); None = normal
        self.brightness_override = None
        self.color_override = None
        self.all_on_override = False  # show 88:88 with a steady colon (no blinking)
        self.pixel_override = None    # test: [(led index 0-30, (r, g, b)), ...], every other LED off

        # What was drawn last, for the "status" serial command. Plain attributes
        # (no new objects per frame), turned into text only when asked: see shown().
        self._shown_mode = "off"  # "off", "numbers", "no_time" or "effect"
        self._shown_big = 0
        self._shown_small = 0
        self._shown_negative = False
        self._shown_dots = False
        self._shown_pm_dot = False
        self._shown_blank = False  # first digit dark (hour without leading zero)
        self._shown_color = self.OFF

    def shown(self):
        """What the display shows now, e.g. {"text": "16:51", "color": [50, 100, 25], ...}"""
        if self._shown_mode == "no_time":
            text = "--:--"
        elif self._shown_mode == "text":
            text = self._shown_text
        elif self._shown_mode == "off":
            text = ""
        else:
            big, small = self._shown_big, self._shown_small
            tens = "-" if self._shown_negative and big < 10 else (" " if self._shown_blank else str(big // 10))
            text = "{}{}{}{:02d}".format(tens, big % 10, ":" if self._shown_dots else " ", small)
        return {
            "text": text,
            "mode": self._shown_mode,
            "color": "rainbow" if self._shown_mode == "effect" else list(self._shown_color.to_tuple()),
            "wake": list(self.wake_filled) if self._shown_mode in ("wake", "bedtime") else None,
            "brightness": self.pixels1.brightness,
            "led_ma": round(self.current_ma),
            "total_ma": round(BASE_MA + self.current_ma),  # estimate for the whole clock
            "units": round(self.units, 3),                 # S of the power model
            "limited": self.limited,
            "pm_dot": self._shown_mode == "numbers" and self._shown_pm_dot,
        }

    def _remember(self, mode, big=0, small=0, negative=False, dots=False, color=None):
        self._shown_mode = mode
        self._shown_big = big
        self._shown_small = small
        self._shown_negative = negative
        self._shown_dots = dots
        self._shown_pm_dot = False
        self._shown_color = color if color is not None else self.OFF
        self._shown_blank = False


    def set_room_temp(self, room_c):
        """New room temperature estimate (°C or None): recompute the day color."""
        self.room_c = room_c
        if self.TEMP_COLOR and room_c is not None:
            from fdvl_roomtemp import tint, hue_of
            avoid = []
            for c in (self.TIMER_POSITIVE_COLOR, self.STOPWATCH_COLOR):  # the clock must not look like these
                h = hue_of((c.r, c.g, c.b))
                if h is not None:
                    avoid.append(h)
            r, g, b = tint((self.DEFAULT_COLOR.r, self.DEFAULT_COLOR.g, self.DEFAULT_COLOR.b),
                           room_c, self.TEMP_NEUTRAL_C, self.TEMP_SPAN_C, avoid)
            self.day_color = ColorSettings(r=r, g=g, b=b)
        else:
            self.day_color = self.DEFAULT_COLOR

    def set_brightness(self, mode: BrightnessMode):
        if isinstance(mode, float): self.brightness = mode  # automatic brightness
        elif mode == BrightnessMode.BRIGHT: self.brightness = self.BRIGHT_BRIGHTNESS
        elif mode == BrightnessMode.NORMAL: self.brightness = self.NORMAL_BRIGHTNESS
        elif mode == BrightnessMode.DARK: self.brightness = self.DARK_BRIGHTNESS
        elif mode == BrightnessMode.OFF: self.brightness = self.OFF_BRIGHTNESS
        else: self.brightness = self.NORMAL_BRIGHTNESS
        if self.brightness_override is not None:
            self.brightness = self.brightness_override

    def current_limit_ma(self):
        """Budget for the whole clock: USB 2.0 (500 mA) while a computer is connected, else at most 1.5 A."""
        if supervisor is not None and supervisor.runtime.usb_connected:
            return min(self.CURRENT_LIMIT_PC_MA, HARD_LIMIT_USB_HOST_MA)
        return min(self.CURRENT_LIMIT_CHARGER_MA, HARD_LIMIT_MA)

    def preview_minimum(self, which):
        """The setup page while a minimum brightness slider moves: show the "day" or "night" minimum
        itself (the night one in the night color), whatever the room light and the hour. None ends it;
        it also ends by itself, in case the page disappears."""
        self.minimum_preview = which
        self.minimum_preview_end = time.monotonic() + MINIMUM_PREVIEW_S

    def _at_least_minimum(self, b):
        """The user's minimum brightness: one for the day, one for the night hours."""
        if self.minimum_preview is not None:
            if time.monotonic() < self.minimum_preview_end:
                return self.MIN_BRIGHTNESS_NIGHT if self.minimum_preview == "night" else self.MIN_BRIGHTNESS
            self.minimum_preview = None
        return max(b, self.MIN_BRIGHTNESS_NIGHT if self.night else self.MIN_BRIGHTNESS)

    def _floor(self, color, color2=None):
        """Lowest brightness that still shows these colors. The NeoPixel library works in 256 steps and
        rounds down: a channel lights only if value * int(brightness * 256) >= 256 (measured 2026-12-23:
        below 2/256 even 255 is off). The strongest channel must always light, or the display goes black.
        With KEEP_COLOR_WHEN_DIM the others too (else the color changes, e.g. to pure green), except a
        trace under 1/16 of the strongest: Candle's blue of 10 held the display at 0.1 in a dark room."""
        low = 255
        for col in (color, color2):
            if col is None:
                continue
            top = max(col.r, col.g, col.b)
            for c in (col.r, col.g, col.b):
                if 0 < c < low and (c == top or (self.KEEP_COLOR_WHEN_DIM and c >= top / 16)):
                    low = c
        return min(1.0, -(-256 // low) / 256)

    def _show(self, color, color2=None):
        """Apply the brightness floor and the current limit, then send the frame to the LEDs."""
        b = self.brightness
        if self.pixel_override is not None:
            # test frame: only the given LEDs; the current limit below still applies
            self.pixels1.fill((0, 0, 0))
            self.pixels2.fill((0, 0, 0))
            for i, rgb in self.pixel_override:
                if i < self.NUM_LEDS_CHAIN1:
                    self.pixels1[i] = rgb
                else:
                    self.pixels2[i - self.NUM_LEDS_CHAIN1] = rgb
            b = 1.0 if self.brightness_override is None else self.brightness_override
        elif self.brightness_override is None:
            b = self._at_least_minimum(b)
            if color is not None and b > 0:
                b = max(b, self._floor(color, color2))
        left = right = 0
        for i in range(len(self.pixels1)):
            r, g, bl = self.pixels1[i]
            if i < 14:
                left += r + g + bl
            else:
                right += r + g + bl
        for i in range(len(self.pixels2)):
            r, g, bl = self.pixels2[i]
            left += (r + g + bl) / 2
            right += (r + g + bl) / 2
        total = left + right
        units = total * b / 255
        allowed = max_units(self.current_limit_ma())
        self.limited = units > allowed
        if self.limited:
            b = b * allowed / units
            units = allowed
        self.units = units
        self.side_units = (units * left / total, units * right / total) if total else (0.0, 0.0)
        self.current_ma = led_ma(units)
        self.pixels1.brightness = b
        self.pixels2.brightness = b
        self.pixels1.show()
        self.pixels2.show()

    def display_digit(self, pixels, digit, start_idx, color: ColorSettings):
        """Display a digit or symbol on a seven-segment display."""
        pattern = self.DIGIT_PATTERNS.get(digit, [0] * 7)
        for i, on in enumerate(pattern):
            led_idx = start_idx + self.SEGMENT_OFFSETS[i]
            pixels[led_idx] = color.to_tuple() if on else self.OFF.to_tuple()

    def hour_tens(self, hours):
        """First digit of the time: ' ' (dark) for hours 0-9 unless the leading zero is wanted."""
        return hours // 10 if hours >= 10 or self.HOUR_LEADING_ZERO else ' '

    def display_numbers(self, big, small, dots_always_on, color, brightness_mode = None, is_negative = False,
                        is_time = False, pm_dot = False):
        """pm_dot: light LED231 (the dot otherwise meant for PM), e.g. "running" for a timer in h:mm."""
        if self.color_override is not None:
            color = self.color_override
        if self.all_on_override:
            big, small, dots_always_on, is_negative, is_time = 88, 88, True, False, False
        h_tens = self.hour_tens(big) if is_time else big // 10
        h_units = big % 10
        m_tens = small // 10
        m_units = small % 10
        
        if brightness_mode is not None:
            self.set_brightness(brightness_mode)
        else:
            self.set_brightness(self.light_sensor.get_brightness())

        if is_negative and big < 10:
            self.display_digit(self.pixels1, '-', 0, color)  # Negative sign
        else:
            self.display_digit(self.pixels1, h_tens, 0, color)

        self.display_digit(self.pixels1, h_units, 7, color)
        self.display_digit(self.pixels1, m_tens, 14, color)
        self.display_digit(self.pixels1, m_units, 21, color)
        dot_color = color if dots_always_on or self.ticker.blink() else self.OFF
        self.pixels2[0] = dot_color.to_tuple()  # LED229
        self.pixels2[1] = dot_color.to_tuple()  # LED230
        self.pixels2[2] = (color if pm_dot else self.OFF).to_tuple()   # LED231
        self._show(color)
        self._remember("numbers", big, small, is_negative, dot_color is not self.OFF, color)
        self._shown_pm_dot = bool(pm_dot)
        self._shown_blank = h_tens == ' '


    def hsv_to_rgb(self, h, s=1.0, v=1.0) -> ColorSettings:
        """Convert HSV to RGB (0-255 range)."""
        if s == 0.0:
            return ColorSettings(r = int(v * 255), g = int(v * 255), b = int(v * 255))
        i = int(h * 6.0)
        f = (h * 6.0) - i
        p = v * (1.0 - s)
        q = v * (1.0 - s * f)
        t = v * (1.0 - s * (1.0 - f))
        i = i % 6
        if i == 0:
            return ColorSettings(r = int(v * 255), g = int(t * 255), b = int(p * 255))
        if i == 1:
            return ColorSettings(r = int(q * 255), g = int(v * 255), b = int(p * 255))
        if i == 2:
            return ColorSettings(r = int(p * 255), g = int(v * 255), b = int(t * 255))
        if i == 3:
            return ColorSettings(r = int(p * 255), g = int(q * 255), b = int(v * 255))
        if i == 4:
            return ColorSettings(r = int(t * 255), g = int(p * 255), b = int(v * 255))
        if i == 5:
            return ColorSettings(r = int(v * 255), g = int(p * 255), b = int(q * 255))
        return ColorSettings(r = 0, g = 0, b = 0)

    def show_idle(self, rtc_time: RTCTime):
        """The clock screen with the idle setting (several clocks on one PC): the time, the calendar
        ("19 d6": day of the month, weekday with Monday = 1), the room temperature, or dark."""
        mode = self.IDLE_SCREEN
        if mode == "time" or rtc_time is None:
            self.show_time(rtc_time)
            return
        if mode == "off":
            self.show_text("    ", self.day_color)
            self._remember("off")
            return
        color = self.NIGHT_COLOR if self.is_night(rtc_time.hour, rtc_time.min) else self.day_color
        if mode == "calendar" and self.CALENDAR_WEEKDAY == "ring":
            self.show_week_ring(rtc_time, color)
        elif mode == "calendar":
            self.show_text("%2dd%d" % (rtc_time.mday, iso_weekday(rtc_time.year, rtc_time.mon, rtc_time.mday)), color)
        else:
            # the latest estimate, also while it settles (only the color tint waits for that)
            t = self.room_estimate
            if t is not None and self.FAHRENHEIT:
                t = t * 9 / 5 + 32
            unit = "F" if self.FAHRENHEIT else "C"
            self.show_text("--°" + unit if t is None else "%2d°%s" % (round(t), unit) if -9 < t < 100 else "%3d%s" % (round(t), unit), color)

    def show_time(self, rtc_time: RTCTime, brightness_mode: BrightnessMode = None):
        """Display an RTCTime. Optionally provide a BrightnessMode"""
        if not rtc_time:
            return

        hours = rtc_time.hour
        minutes = rtc_time.min

        if self.WAKE_ENABLED and self.color_override is None and not self.all_on_override:
            progress = self.wake_progress(hours, minutes, rtc_time.sec)
            if progress is not None:
                self.show_wake(hours, minutes, progress, brightness_mode)
                return

        if self.BEDTIME_ENABLED and self.color_override is None and not self.all_on_override:
            progress = self.bedtime_progress(hours, minutes, rtc_time.sec)
            if progress is not None:
                self.show_bar(hours, minutes, progress, self.day_color, self.NIGHT_COLOR, "bedtime", brightness_mode)
                return

        color = self.NIGHT_COLOR if self.is_night(hours, minutes) else self.day_color

        self.display_numbers(hours, minutes, self.DOTS_ALWAYS_ON, color, brightness_mode, is_time=True)

    # Wake-up fill order inside one digit: left column (f, e), middle (a, g, d), right column (b, c),
    # so over the 4 digits the color sweeps from top-left to bottom-right.
    WAKE_SEGMENT_ORDER = (5, 4, 0, 6, 3, 1, 2)

    def wake_progress(self, hours, minutes, sec=0):
        """0.0-1.0 inside the wake window, 1.0 during the hold after the wake time, else None."""
        now = hours * 60 + minutes
        before = (self.WAKE_MINUTE_OF_DAY - now) % 1440  # minutes until the wake time
        if 0 < before <= self.WAKE_WINDOW_MINUTES:
            elapsed = (self.WAKE_WINDOW_MINUTES - before) * 60 + sec
            return elapsed / (self.WAKE_WINDOW_MINUTES * 60)
        if (now - self.WAKE_MINUTE_OF_DAY) % 1440 < self.WAKE_HOLD_MINUTES:
            return 1.0
        return None

    def bedtime_progress(self, hours, minutes, sec=0):
        """0.0-1.0 inside the bedtime window that ends when the night color starts, else None."""
        start = self.NIGHT_COLOR_HOURS_START * 60 + self.NIGHT_COLOR_MINUTES_START
        end = self.NIGHT_COLOR_HOURS_END * 60 + self.NIGHT_COLOR_MINUTES_END
        if start == end:
            return None  # no night window, so no bedtime
        before = (start - (hours * 60 + minutes)) % 1440  # minutes until the night starts
        if 0 < before <= self.BEDTIME_WINDOW_MINUTES:
            elapsed = (self.BEDTIME_WINDOW_MINUTES - before) * 60 + sec
            return elapsed / (self.BEDTIME_WINDOW_MINUTES * 60)
        return None

    def show_wake(self, hours, minutes, progress, brightness_mode=None):
        """HH:MM where the first `progress` part of the lit segments is WAKE_COLOR, the rest NIGHT_COLOR."""
        self.show_bar(hours, minutes, progress, self.NIGHT_COLOR, self.WAKE_COLOR, "wake", brightness_mode)

    def show_bar(self, hours, minutes, progress, sleep, wake, mode, brightness_mode=None):
        """HH:MM where the first `progress` part of the lit segments (and the colon once the hours
        are full) has the color `wake`, the rest the color `sleep`. Used for wake-up and bedtime."""
        if brightness_mode is not None:
            self.set_brightness(brightness_mode)
        else:
            self.set_brightness(self.light_sensor.get_brightness())
        digits = (self.hour_tens(hours), hours % 10, minutes // 10, minutes % 10)
        lit = 0
        for d in digits:
            for on in self.DIGIT_PATTERNS[d]:
                lit += on
        filled = lit if progress >= 1.0 else int(progress * lit)
        left = sum(self.DIGIT_PATTERNS[digits[0]]) + sum(self.DIGIT_PATTERNS[digits[1]])
        n = 0
        for pos, d in enumerate(digits):
            pattern = self.DIGIT_PATTERNS[d]
            start = pos * 7
            for seg in self.WAKE_SEGMENT_ORDER:
                idx = start + self.SEGMENT_OFFSETS[seg]
                if pattern[seg]:
                    self.pixels1[idx] = (wake if n < filled else sleep).to_tuple()
                    n += 1
                else:
                    self.pixels1[idx] = self.OFF.to_tuple()
        colon = wake if filled >= left else sleep  # the colon is part of the bar: wake color once the hours are full
        dot_color = colon if self.DOTS_ALWAYS_ON or self.ticker.blink() else self.OFF
        self.pixels2[0] = dot_color.to_tuple()
        self.pixels2[1] = dot_color.to_tuple()
        self.pixels2[2] = self.OFF.to_tuple()
        self._show(sleep, wake)
        self._remember(mode, hours, minutes, False, dot_color is not self.OFF, wake if filled else sleep)
        self.wake_filled = (filled, lit)
        self._shown_blank = digits[0] == ' '

    def is_night(self, hours, minutes):
        """True if hours:minutes is inside the night color window (which may cross midnight)."""
        if self.minimum_preview is not None:
            return self.minimum_preview == "night"
        now = hours * 60 + minutes
        start = self.NIGHT_COLOR_HOURS_START * 60 + self.NIGHT_COLOR_MINUTES_START
        end = self.NIGHT_COLOR_HOURS_END * 60 + self.NIGHT_COLOR_MINUTES_END
        if start == end:
            return False
        if start < end:
            return start <= now < end
        return now >= start or now < end

    def show_no_time(self):
        """Shown while the RTC has never been read successfully: --:--"""
        self.set_brightness(self.light_sensor.get_brightness())
        for start_idx in (0, 7, 14, 21):
            self.display_digit(self.pixels1, '-', start_idx, self.DEFAULT_COLOR)
        self.pixels2[0] = self.OFF.to_tuple()
        self.pixels2[1] = self.OFF.to_tuple()
        self.pixels2[2] = self.OFF.to_tuple()
        self._show(self.DEFAULT_COLOR)
        self._remember("no_time", color=self.DEFAULT_COLOR)

    def show_seconds(self, seconds: int, brightness_mode: BrightnessMode, color: ColorSettings, dots_always_on: False,
                     running=False):
        """
        Display a specific amount of seconds (s), appropriately converted. If 0 <= s < 3600 display in a MM:SS format.

        If s >= 3600 display time in HH:MM format. 

        Additionally, negative times are handled as follows:
        If -600 < s < 0, display the time in the format -M:SS. If s <= -600, continue in format MM:SS up to -3600,
        and then switch to HH:MM.

        Dots will flash dependin gon the dots_always_on value. Additionally, you can set the color and the brightness
        mode of the display.

        running: in HH:MM nothing changes for a minute, so the dot otherwise meant for PM (LED231) blinks
        once a second while it runs (Robert, 2026-12-20). The colon stays steady: a blinking colon would
        look like the clock. In MM:SS the seconds show it already.
        """
        abs_seconds = abs(seconds)
        is_negative = seconds < 0

        if abs_seconds <= 3599:  # MM:SS (up to 59:59)
            minutes = abs_seconds // 60
            secs = abs_seconds % 60
            
            self.display_numbers(minutes, secs, dots_always_on, color, brightness_mode, is_negative)
        else:  # HH:MM (after 59:59)
            hours = abs_seconds // 3600
            minutes = (abs_seconds % 3600) // 60
            
            self.display_numbers(hours, minutes, dots_always_on, color, brightness_mode,
                                 pm_dot=running and self.ticker.blink())  # with the clocks' colons

    def show_time_with_effect(self, rtc_time: RTCTime, effect_time):
        """Display HH:MM with snake rainbow effect. effect_time: seconds (float, kept small)."""
        if not rtc_time:
            return
        hours = rtc_time.hour
        minutes = rtc_time.min
        h_tens = self.hour_tens(hours)
        h_units = hours % 10
        m_tens = minutes // 10
        m_units = minutes % 10

        # Get active LEDs
        active_leds = []
        patterns = [
            self.DIGIT_PATTERNS.get(h_tens, [0] * 7),
            self.DIGIT_PATTERNS.get(h_units, [0] * 7),
            self.DIGIT_PATTERNS.get(m_tens, [0] * 7),
            self.DIGIT_PATTERNS.get(m_units, [0] * 7)
        ]

        # Display 1: LED201-LED207 (0-6)
        for i, on in enumerate(patterns[0]):
            if on:
                active_leds.append((1, self.SEGMENT_OFFSETS[i]))
        # Display 2: LED208-LED214 (7-13)
        for i, on in enumerate(patterns[1]):
            if on:
                active_leds.append((1, 7 + self.SEGMENT_OFFSETS[i]))

        active_leds.append((2, 0))
        active_leds.append((2, 1))
        
        # Display 3: LED215-LED221 (14-20)
        for i, on in enumerate(patterns[2]):
            if on:
                active_leds.append((1, 14 + self.SEGMENT_OFFSETS[i]))
        # Display 4: LED222-LED228 (21-27)
        for i, on in enumerate(patterns[3]):
            if on:
                active_leds.append((1, 21 + self.SEGMENT_OFFSETS[i]))

        # Generate rainbow colors
        num_leds = len(active_leds)
        if num_leds == 0:
            return
        colors = []
        for i in range(num_leds):
            hue = (i / (num_leds * 2.0) + effect_time) % 1.0
            colors.append(self.hsv_to_rgb(hue))

        # Order: D4 -> D3 -> LED230 -> LED229 -> D2 -> D1 -> LED231
        display_order = [3, 2, -2, -1, 1, 0, -3]  # -1=LED229, -2=LED230, -3=LED231
        segment_order = [2, 1, 3, 6, 0, 5, 4]
        led_map = []
        for disp_idx in display_order:
            if disp_idx >= 0:  # Display
                start_idx = disp_idx * 7
                pattern = patterns[disp_idx]
                for seg_idx in segment_order:
                    if pattern[seg_idx]:
                        led_map.append((1, start_idx + self.SEGMENT_OFFSETS[seg_idx]))
            else:  # Dots
                if disp_idx == -1:
                    led_map.append((2, 0))  # LED229
                elif disp_idx == -2:
                    led_map.append((2, 1))  # LED230
                elif disp_idx == -3:
                    pass  # LED231 not used

        # Apply colors with shift
        for i, (chain, idx) in enumerate(led_map):
            color_idx = i % num_leds
            if chain == 1:
                self.pixels1[idx] = colors[color_idx].to_tuple()
            else:
                self.pixels2[idx] = colors[color_idx].to_tuple()

        # Clear unused LEDs
        for i in range(self.NUM_LEDS_CHAIN1):
            if (1, i) not in led_map:
                self.pixels1[i] = self.OFF.to_tuple()
        for i in range(self.NUM_LEDS_CHAIN2):
            if (2, i) not in led_map:
                self.pixels2[i] = self.OFF.to_tuple()

        self.set_brightness(self.light_sensor.get_brightness())  # as bright as the clock (was 'normal': far too bright at night)
        self._show(None)
        self._remember("effect", hours, minutes, dots=True)
        self._shown_blank = h_tens == ' '


def iso_weekday(year, month, day):
    """1 = Monday ... 7 = Sunday (Sakamoto's method)."""
    t = (0, 3, 2, 5, 0, 3, 5, 1, 4, 6, 2, 4)
    if month < 3:
        year -= 1
    w = (year + year // 4 - year // 100 + year // 400 + t[month - 1] + day) % 7  # 0 = Sunday
    return 7 if w == 0 else w
