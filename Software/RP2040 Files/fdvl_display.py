# fdvl_display.py
import neopixel # type: ignore

from fdvl_settings_manager import Settings, ColorSettings
from fdvl_rtc import RTCTime
from fdvl_ticker import Ticker
from fdvl_lightsensor import LightSensor, BrightnessMode

class Display:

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
        '-': [0, 0, 0, 0, 0, 0, 1]  # Middle bar for negative sign
    }
    SEGMENT_OFFSETS = [3, 4, 6, 0, 1, 2, 5]  # a, b, c, d, e, f, g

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
        self.NIGHT_COLOR = ColorSettings(r = 255, g = 0, b = 0) #RGB NIGHT MODE COLOR
        # Night color is used from START (inclusive) until END (exclusive), and the
        # window may cross midnight, e.g. 22:00 -> 05:00. START == END disables it.
        self.NIGHT_COLOR_HOURS_START = 22
        self.NIGHT_COLOR_MINUTES_START = 0
        self.NIGHT_COLOR_HOURS_END = 5
        self.NIGHT_COLOR_MINUTES_END = 0
        self.OFF = ColorSettings(r = 0, g = 0, b = 0)
        self.DOTS_ALWAYS_ON = False

        self.pixels1 = neopixel.NeoPixel(pin1, self.NUM_LEDS_CHAIN1, pixel_order=self.PIXEL_ORDER, auto_write=False)
        self.pixels2 = neopixel.NeoPixel(pin2, self.NUM_LEDS_CHAIN2, pixel_order=self.PIXEL_ORDER, auto_write=False)
        self.brightness = self.NORMAL_BRIGHTNESS
        self.ticker = ticker
        self.light_sensor = light_sensor


    def set_brightness(self, mode: BrightnessMode):
        if mode == BrightnessMode.BRIGHT: self.brightness = self.BRIGHT_BRIGHTNESS
        elif mode == BrightnessMode.NORMAL: self.brightness = self.NORMAL_BRIGHTNESS
        elif mode == BrightnessMode.DARK: self.brightness = self.DARK_BRIGHTNESS
        elif mode == BrightnessMode.OFF: self.brightness = self.OFF_BRIGHTNESS
        else: self.brightness = self.NORMAL_BRIGHTNESS

        self.pixels1.brightness = self.brightness
        self.pixels2.brightness = self.brightness

    def display_digit(self, pixels, digit, start_idx, color: ColorSettings):
        """Display a digit or symbol on a seven-segment display."""
        pattern = self.DIGIT_PATTERNS.get(digit, [0] * 7)
        for i, on in enumerate(pattern):
            led_idx = start_idx + self.SEGMENT_OFFSETS[i]
            pixels[led_idx] = color.to_tuple() if on else self.OFF.to_tuple()

    def display_numbers(self, big, small, dots_always_on, color, brightness_mode = None, is_negative = False):
        h_tens = big // 10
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
        dot_color = color if dots_always_on else (color if self.ticker.get_tick() % 2 else self.OFF)
        self.pixels2[0] = dot_color.to_tuple()  # LED229
        self.pixels2[1] = dot_color.to_tuple()  # LED230
        self.pixels2[2] = self.OFF.to_tuple()   # LED231
        self.pixels1.show()
        self.pixels2.show()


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

    def show_time(self, rtc_time: RTCTime, brightness_mode: BrightnessMode = None):
        """Display an RTCTime. Optionally provide a BrightnessMode"""
        if not rtc_time:
            return

        hours = rtc_time.hour
        minutes = rtc_time.min

        color = self.NIGHT_COLOR if self.is_night(hours, minutes) else self.DEFAULT_COLOR

        self.display_numbers(hours, minutes, self.DOTS_ALWAYS_ON, color, brightness_mode)

    def is_night(self, hours, minutes):
        """True if hours:minutes is inside the night color window (which may cross midnight)."""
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
        self.pixels1.show()
        self.pixels2.show()

    def show_seconds(self, seconds: int, brightness_mode: BrightnessMode, color: ColorSettings, dots_always_on: False):
        """
        Display a specific amount of seconds (s), appropriately converted. If 0 <= s < 3600 display in a MM:SS format.

        If s >= 3600 display time in HH:MM format. 

        Additionally, negative times are handled as follows:
        If -600 < s < 0, display the time in the format -M:SS. If s <= -600, continue in format MM:SS up to -3600,
        and then switch to HH:MM.

        Dots will flash dependin gon the dots_always_on value. Additionally, you can set the color and the brightness
        mode of the display.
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
            
            self.display_numbers(hours, minutes, dots_always_on, color, brightness_mode)

    def show_time_with_effect(self, rtc_time: RTCTime, effect_time):
        """Display HH:MM with snake rainbow effect. effect_time: seconds (float, kept small)."""
        if not rtc_time:
            return
        hours = rtc_time.hour
        minutes = rtc_time.min
        h_tens = hours // 10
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

        self.set_brightness(BrightnessMode.NORMAL)  # Effect uses normal brightness
        self.pixels1.show()
        self.pixels2.show()