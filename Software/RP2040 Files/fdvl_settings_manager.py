import json
import usb_cdc

from fdvl_rtc import RTC, RTCTime
from fdvl_buzzer import Buzzer

class ColorSettings:
    def __init__(self, r: int = 0, g: int = 0, b: int = 0, color_string: str = ""):
        if len(color_string) == 0:
            self.r = r
            self.g = g
            self.b = b
        else:
            parts = color_string.split(",")
            if len(parts) != 3:
                raise ValueError("color must be 'r,g,b'")
            self.r, self.g, self.b = map(int, parts)
        for c in (self.r, self.g, self.b):
            if c < 0 or c > 255:
                raise ValueError("color values must be 0-255")

    def to_tuple(self):
        return (self.r, self.g, self.b)

    def to_string(self):
        return f"{self.r},{self.g},{self.b}"


def _number(json, key, default, low, high, integer=False):
    """Read a number from the settings dict and check its range (raises ValueError)."""
    value = json.get(key, default)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError("{} must be a number".format(key))
    if integer:
        if value != int(value):
            raise ValueError("{} must be a whole number".format(key))
        value = int(value)
    if value < low or value > high:
        raise ValueError("{} must be between {} and {}".format(key, low, high))
    return value


def _color(json, key, default):
    value = json.get(key, default)
    if not isinstance(value, str):
        raise ValueError("{} must be a string 'r,g,b'".format(key))
    try:
        return ColorSettings(color_string = value)
    except ValueError:
        raise ValueError("{} must be 'r,g,b' with values 0-255".format(key))


class Settings:
    """
    All user settings. Creating a Settings object validates the values and raises
    ValueError with a readable message if something is wrong.
    """
    def __init__(self, json: dict):
        self.buzzer_frequency = _number(json, "buzzer_frequency", 2300, 100, 10000, True)
        self.buzzer_beep_duration = _number(json, "buzzer_beep_duration", 0.1, 0.01, 5)
        self.buzzer_stop_duration = _number(json, "buzzer_stop_duration", 0.2, 0, 5)
        self.buzzer_max_cycles = _number(json, "buzzer_max_cycles", 3, 0, 50, True)
        self.light_sensor_bright_threshold = _number(json, "light_sensor_bright_threshold", 30000, 0, 65535, True)
        self.light_sensor_dark_threshold = _number(json, "light_sensor_dark_threshold", 49000, 0, 65535, True)
        if self.light_sensor_bright_threshold >= self.light_sensor_dark_threshold:
            raise ValueError("bright threshold must be lower than dark threshold (lower value = brighter room)")
        self.bright_brightness = _number(json, "bright_brightness", 0.1, 0, 1)
        self.normal_brightness = _number(json, "normal_brightness", 0.05, 0, 1)
        self.dark_brightness = _number(json, "dark_brightness", 0.02, 0, 1)
        self.off_brightness = _number(json, "off_brightness", 0.01, 0, 1)

        self.display_default_color = _color(json, "display_default_color", "50,100,25")
        self.display_positive_color = _color(json, "display_positive_color", "0,255,0")
        self.display_negative_color = _color(json, "display_negative_color", "255,0,0")
        self.display_stopwatch_color = _color(json, "display_stopwatch_color", "0,0,255")
        self.display_night_color = _color(json, "display_night_color", "255,0,0")

        self.night_color_hours_start = _number(json, "night_color_hours_start", 22, 0, 23, True)
        self.night_color_minutes_start = _number(json, "night_color_minutes_start", 0, 0, 59, True)
        self.night_color_hours_end = _number(json, "night_color_hours_end", 5, 0, 23, True)
        self.night_color_minutes_end = _number(json, "night_color_minutes_end", 0, 0, 59, True)

        self.dots_always_on = bool(json.get("dots_always_on", False))

        self.dst_mode = _number(json, "dst_mode", 0, -1, 1, True)

    def to_dict(self):
        return {
            "buzzer_frequency": self.buzzer_frequency,
            "buzzer_beep_duration": self.buzzer_beep_duration,
            "buzzer_stop_duration": self.buzzer_stop_duration,
            "buzzer_max_cycles": self.buzzer_max_cycles,

            "light_sensor_bright_threshold": self.light_sensor_bright_threshold,
            "light_sensor_dark_threshold": self.light_sensor_dark_threshold,

            "bright_brightness": self.bright_brightness,
            "normal_brightness": self.normal_brightness,
            "dark_brightness": self.dark_brightness,
            "off_brightness": self.off_brightness,

            "display_default_color": self.display_default_color.to_string(),
            "display_positive_color": self.display_positive_color.to_string(),
            "display_negative_color": self.display_negative_color.to_string(),
            "display_stopwatch_color": self.display_stopwatch_color.to_string(),
            "display_night_color": self.display_night_color.to_string(),

            "night_color_hours_start": self.night_color_hours_start,
            "night_color_minutes_start": self.night_color_minutes_start,
            "night_color_hours_end": self.night_color_hours_end,
            "night_color_minutes_end": self.night_color_minutes_end,

            "dots_always_on": self.dots_always_on,

            "dst_mode": self.dst_mode,
        }

    def to_json(self):
        return json.dumps(self.to_dict())

class SettingsManager:
    """
    Deals with loading and storing settings, and with the commands sent by
    clock_setup.html over the USB data serial port (one JSON object per line).

    Commands: get_settings, set_settings, set_time. set_settings and set_time are
    answered with {"ok": true/false, "command": ..., "error": ...}.
    """

    MAX_LINE_LENGTH = 4096

    def __init__(self, rtc: RTC, display: "Display", buzzer: Buzzer, light_sensor: "LightSensor"):
        self.SETTINGS_FILE = "/settings.txt"
        self.data_serial = usb_cdc.data  # None if boot.py did not enable the data port
        if self.data_serial is not None:
            self.data_serial.timeout = 0  # Non-blocking reads
        self.rx_buffer = b""

        self.rtc = rtc
        self.display = display
        self.buzzer = buzzer
        self.light_sensor = light_sensor

        self.loaded_settings = Settings({})

    def update(self):
        """
        Check for commands from serial. Never waits: partial lines are kept
        until the rest arrives.
        """
        if self.data_serial is None:
            return
        waiting = self.data_serial.in_waiting
        if waiting == 0:
            return
        self.rx_buffer += self.data_serial.read(waiting)
        while b"\n" in self.rx_buffer:
            line, self.rx_buffer = self.rx_buffer.split(b"\n", 1)
            self.handle_command(line)
        if len(self.rx_buffer) > self.MAX_LINE_LENGTH:
            print("Serial line too long, dropped")
            self.rx_buffer = b""

    def load_settings(self):
        """
        Load settings from file into this manager. Falls back to defaults if the
        file is missing or invalid.
        """
        try:
            with open(self.SETTINGS_FILE, "r") as f:
                data = json.load(f)
            self.loaded_settings = Settings(data)
        except Exception as e:
            print("Failed to load settings.txt, using defaults:", e)
            self.loaded_settings = Settings({})
        self.apply_settings()

    def save_settings(self, settings: Settings):
        """Write settings to the flash. Raises OSError if that is not possible."""
        with open(self.SETTINGS_FILE, "w") as f:
            f.write(settings.to_json())

    def apply_settings(self):
        """
        Distribute the setting changes to all relevant objects.
        """
        s = self.loaded_settings
        self.buzzer.set_frequency(s.buzzer_frequency)
        self.buzzer.set_alarm_pattern(s.buzzer_beep_duration, s.buzzer_stop_duration, s.buzzer_max_cycles)
        self.light_sensor.update_thresholds(s.light_sensor_bright_threshold, s.light_sensor_dark_threshold)
        self.display.update_settings(s)
        self.rtc.update_settings(s.dst_mode)

    def reply(self, data: dict):
        if self.data_serial is not None:
            self.data_serial.write((json.dumps(data) + "\n").encode("utf-8"))

    def handle_command(self, line: bytes):
        cmd = None
        try:
            text = line.decode("utf-8").strip()
            if not text:
                return
            data = json.loads(text)
            if not isinstance(data, dict):
                raise ValueError("expected a JSON object")

            cmd = data.get("command")

            if cmd == "set_time":
                new_time = RTCTime(int(data['tm_sec']), int(data['tm_min']), int(data['tm_hour']),
                                   int(data['tm_wday']), int(data['tm_mday']), int(data['tm_mon']),
                                   int(data['tm_year']))
                if not (2000 <= new_time.year <= 2099 and 1 <= new_time.mon <= 12 and 1 <= new_time.mday <= 31
                        and 0 <= new_time.hour < 24 and 0 <= new_time.min < 60 and 0 <= new_time.sec < 60
                        and 0 <= new_time.wday <= 6):
                    raise ValueError("time out of range")
                if not self.rtc.set_time(new_time):
                    raise OSError("could not write to the RTC")
                print("RTC time updated via serial command.")
                self.reply({"ok": True, "command": cmd})

            elif cmd == "get_settings":
                print("Get settings received")
                # Send current settings back to serial as JSON
                self.reply({"settings": self.loaded_settings.to_dict()})

            elif cmd == "set_settings":
                new_settings = Settings(data)  # raises ValueError if anything is invalid
                self.loaded_settings = new_settings
                self.apply_settings()
                try:
                    self.save_settings(new_settings)
                except OSError as e:
                    # e.g. the flash is read-only because the clock was started in USB drive mode
                    raise OSError("settings applied but not saved ({})".format(e))
                print("Settings updated and saved.")
                self.reply({"ok": True, "command": cmd})

            else:
                raise ValueError("unknown command {}".format(cmd))

        except Exception as e:
            print("Command failed:", e)
            self.reply({"ok": False, "command": cmd, "error": str(e)})
