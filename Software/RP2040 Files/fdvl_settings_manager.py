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
            self.r, self.g, self.b = map(int, color_string.split(","))

    def to_tuple(self):
        return (self.r, self.g, self.b)
    
    def to_string(self):
        return f"{self.r},{self.g},{self.b}"

class Settings:
    def __init__(self, json: dict):
        self.buzzer_frequency = json.get("buzzer_frequency", 2300)
        self.buzzer_beep_duration = json.get("buzzer_beep_duration", 0.1)
        self.buzzer_stop_duration = json.get("buzzer_stop_duration", 0.2)
        self.buzzer_max_cycles = json.get("buzzer_max_cycles",  3)
        self.light_sensor_bright_threshold = json.get("light_sensor_bright_threshold", 49000)
        self.light_sensor_dark_threshold = json.get("light_sensor_dark_threshold", 30000)
        self.bright_brightness = json.get("bright_brightness", 0.1)
        self.normal_brightness = json.get("normal_brightness", 0.05)
        self.dark_brightness = json.get("dark_brightness", 0.02)
        self.off_brightness = json.get("off_brightness", 0.01)

        self.display_default_color = ColorSettings(color_string = json.get("display_default_color", "50,100,25"))
        self.display_positive_color = ColorSettings(color_string = json.get("display_positive_color", "0,255,0"))
        self.display_negative_color = ColorSettings(color_string = json.get("display_negative_color", "255,0,0"))
        self.display_stopwatch_color = ColorSettings(color_string = json.get("display_stopwatch_color", "0,0,255"))
        self.display_night_color = ColorSettings(color_string = json.get("display_night_color", "255,0,0"))

        self.night_color_hours_start = json.get("night_color_hours_start", 22)
        self.night_color_minutes_start = json.get("night_color_minutes_start", 0)
        self.night_color_hours_end = json.get("night_color_hours_end", 5)
        self.night_color_minutes_end = json.get("night_color_minutes_end", 0)

        self.dots_always_on = json.get("dots_always_on", False)

        self.dst_mode = json.get("dst_mode", 0)
    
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
    Deals with loading and storing settings.
    """
    def __init__(self, rtc: RTC, display: "Display", buzzer: Buzzer, light_sensor: "LightSensor"):
        self.SETTINGS_FILE = "/settings.txt"
        self.data_serial = usb_cdc.data
        self.data_serial.timeout = 0  # Non-blocking reads

        self.rtc = rtc
        self.display = display
        self.buzzer = buzzer
        self.light_sensor = light_sensor

        self.loaded_settings = None

    def update(self):
        """
        Check for new settings from serial
        """
        if self.data_serial.in_waiting > 0:
            command = self.read_line()
            self.handle_command(command)

    def load_settings(self):
        """
        Load settings from file into this manager
        """
        try:
            with open(self.SETTINGS_FILE, "r") as f:
                data = json.load(f)
                self.loaded_settings = Settings(data)
                self.apply_settings()
        except Exception as e:
            print("Failed to load settings.txt:", e)
            self.loaded_settings = Settings({})
        
    def save_settings(self, data: dict):
        try:
            with open(self.SETTINGS_FILE, "w") as f:
                json.dump(data, f)
            self.loaded_settings = Settings(data)
            print("Settings saved.")
        except Exception as e:
            print("Failed to save settings:", e)

    def apply_settings(self):
        """
        Distribute the setting changes to all relevant objects.
        """
        self.buzzer.set_frequency(self.loaded_settings.buzzer_frequency)
        self.light_sensor.update_thresholds(self.loaded_settings.light_sensor_bright_threshold, self.loaded_settings.light_sensor_dark_threshold)
        self.display.update_settings(self.loaded_settings)
        self.rtc.update_settings(self.loaded_settings.dst_mode)

    def read_line(self):
        line = b""
        while True:
            if self.data_serial.in_waiting > 0:
                char = self.data_serial.read(1)
                if char == b"\n":
                    return line.decode().strip()
                else:
                    line += char

    def handle_command(self, line):
        try:
            data = json.loads(line)

            cmd = data.get("command")

            if cmd == "set_time":
                self.rtc.set_time(RTCTime(data['tm_sec'], data['tm_min'], data['tm_hour'],
                                          data['tm_wday'], data['tm_mday'], data['tm_mon'], data['tm_year']))
                print("RTC time updated via serial command.")

            elif cmd == "get_settings":
                print("Get settings received")
                # Send current settings back to serial as JSON
                json_data = json.dumps({"settings": self.loaded_settings.to_dict()}) + "\n"
                print(json_data)
                self.data_serial.write(json_data.encode("utf-8"))

            elif cmd == "set_settings":
                self.save_settings(data)
                print("Settings updated:", data)
                self.apply_settings()

        except Exception as e:
            print("JSON parse error:", e)