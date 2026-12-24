import json
import time
import usb_cdc

from fdvl_rtc import RTC, RTCTime, seconds_since_2000
from fdvl_buzzer import Buzzer
from fdvl_alarms import check_alarms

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


def _flag(json, key, default):
    value = json.get(key, default)
    if not isinstance(value, bool):
        raise ValueError("{} must be true or false".format(key))
    return value


IDLE_SCREENS = ("time", "calendar", "thermometer", "off")
CALENDAR_WEEKDAYS = ("number", "ring")   # "19 d6", or seven segments in a ring with today bright
CLOCK_FEATURES = ("timer", "stopwatch")


def _choice(json, key, default, choices):
    value = json.get(key, default)
    if value not in choices:
        raise ValueError("{} must be one of: {}".format(key, ", ".join(choices)))
    return value


def _text(json, key, default, longest):
    value = json.get(key, default)
    if not isinstance(value, str) or len(value) > longest:
        raise ValueError("{} must be text of at most {} characters".format(key, longest))
    return value


def _features(json, key):
    value = json.get(key, [])
    if not isinstance(value, list) or any(f not in CLOCK_FEATURES for f in value):
        raise ValueError("{} must be a list of: {}".format(key, ", ".join(CLOCK_FEATURES)))
    return [f for f in CLOCK_FEATURES if f in value]  # each once, in a fixed order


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

        # Feature colors are the same in every theme: timer green, stopwatch blue, overtime red (blinking).
        # The clock's own color (Azure = sky blue by default) keeps away from them.
        self.display_default_color = _color(json, "display_default_color", "0,190,255")
        self.display_positive_color = _color(json, "display_positive_color", "0,120,40")
        self.display_negative_color = _color(json, "display_negative_color", "255,15,10")
        self.display_stopwatch_color = _color(json, "display_stopwatch_color", "0,40,255")
        self.display_night_color = _color(json, "display_night_color", "255,0,0")

        self.night_color_hours_start = _number(json, "night_color_hours_start", 22, 0, 23, True)
        self.night_color_minutes_start = _number(json, "night_color_minutes_start", 0, 0, 59, True)
        self.night_color_hours_end = _number(json, "night_color_hours_end", 5, 0, 23, True)
        self.night_color_minutes_end = _number(json, "night_color_minutes_end", 0, 0, 59, True)

        self.dots_always_on = bool(json.get("dots_always_on", False))
        # "05:57" (True) or " 5:57" (False, default): the first hour digit stays dark for hours 0-9
        self.hour_leading_zero = _flag(json, "hour_leading_zero", False)

        self.dst_mode = _number(json, "dst_mode", 0, -1, 1, True)

        # Brightness floor and LED current limit (see fdvl_display.Display._show)
        self.min_brightness = _number(json, "min_brightness", 0, 0, 1)
        # ... during the night hours; settings from before it existed keep their one minimum
        self.min_brightness_night = _number(json, "min_brightness_night", self.min_brightness, 0, 1)
        self.keep_color_when_dim = _flag(json, "keep_color_when_dim", True)
        # Automatic brightness: follows the room light smoothly (fdvl_lightsensor.AUTO_CURVE) instead of
        # the three levels; brightness_offset shifts it in doublings (+1 = twice as bright)
        self.auto_brightness = _flag(json, "auto_brightness", True)  # on by default since 2026-12-19
        self.brightness_offset = _number(json, "brightness_offset", 0, -4, 4)
        # Whole-clock current limits (mA); the firmware never goes above 500 / 1500 anyway
        self.current_limit_pc_ma = _number(json, "current_limit_pc_ma", 500, 150, 500, True)
        self.current_limit_charger_ma = _number(json, "current_limit_charger_ma", 1500, 150, 1500, True)

        # Wake-up progress: during the last wake_window_minutes before the wake time the lit
        # segments fill with wake_color (in reading order), then all stay wake_color for wake_hold_minutes.
        self.wake_enabled = _flag(json, "wake_enabled", False)
        self.wake_hour = _number(json, "wake_hour", 6, 0, 23, True)
        self.wake_minute = _number(json, "wake_minute", 0, 0, 59, True)
        self.wake_window_minutes = _number(json, "wake_window_minutes", 60, 5, 240, True)
        self.wake_hold_minutes = _number(json, "wake_hold_minutes", 30, 0, 240, True)
        self.wake_color = _color(json, "wake_color", "0,255,0")
        # Bedtime: during the last bedtime_window_minutes before the night color starts the lit
        # segments fill with the night color, so a short look tells how long until bedtime.
        self.bedtime_enabled = _flag(json, "bedtime_enabled", False)
        self.bedtime_window_minutes = _number(json, "bedtime_window_minutes", 60, 5, 240, True)
        # Day color a little colder (bluer) / warmer (redder) with the estimated room temperature
        # (fdvl_roomtemp): neutral at temp_color_neutral, fully tinted temp_color_span degrees away
        self.temp_color_enabled = _flag(json, "temp_color_enabled", False)
        self.temp_color_neutral = _number(json, "temp_color_neutral", 22, 10, 30)
        self.temp_fahrenheit = _flag(json, "temp_fahrenheit", False)  # only for the setup page: it shows °F
        self.temp_color_span = _number(json, "temp_color_span", 2, 1, 10)
        # Quiet chimes (fdvl_chime): when the wake bar is full / when the bedtime bar starts; volume 1-10
        self.chime_wake = _flag(json, "chime_wake", False)
        self.chime_bedtime = _flag(json, "chime_bedtime", False)
        self.chime_volume = _number(json, "chime_volume", 3, 1, 10, True)

        # Several clocks on one PC (setup page): a name, what the clock shows when none of its features
        # runs (time / calendar "19 d6" / thermometer / off = dark), and the features the page sends to it
        # No timer beeps during the night color hours (the overtime still blinks); chimes have their own switches
        self.buzzer_night_mute = _flag(json, "buzzer_night_mute", False)
        self.clock_name = _text(json, "clock_name", "", 20)
        # Time zone the setup page uses for this clock (IANA name, e.g. "Asia/Shanghai"); "" = the computer's.
        # The page sends the table of offsets for it (set_timezone); the clock itself only keeps the choice.
        self.time_zone = _text(json, "time_zone", "", 40)
        self.idle_screen = _choice(json, "idle_screen", "time", IDLE_SCREENS)
        self.calendar_weekday = _choice(json, "calendar_weekday", "number", CALENDAR_WEEKDAYS)
        self.clock_features = _features(json, "clock_features")
        # Alarms and reminders (fdvl_alarms): [{"time": "07:00", "days": "1111100", "kind": "alarm", "label": "UP", "on": true}]
        self.alarms = check_alarms(json.get("alarms", []))

        # Used by the setup page / logs only
        self.auto_time_sync = _flag(json, "auto_time_sync", True)
        self.logging_enabled = _flag(json, "logging_enabled", False)
        # Light sensor pull-up fitted on this board: 0 = detect it at start-up (10 or 100 kOhm)
        self.hw_ldr_pullup_kohm = _number(json, "hw_ldr_pullup_kohm", 0, 0, 1000, True)
        # Developer option: the USB serial console (REPL) as a second port. Off: only the clock's
        # own port shows, so the setup page has one port to pick. Read by boot.py; a change restarts the clock.
        self.developer_mode = _flag(json, "developer_mode", False)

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
            "hour_leading_zero": self.hour_leading_zero,

            "dst_mode": self.dst_mode,

            "min_brightness": self.min_brightness,
            "min_brightness_night": self.min_brightness_night,
            "keep_color_when_dim": self.keep_color_when_dim,
            "auto_brightness": self.auto_brightness,
            "brightness_offset": self.brightness_offset,
            "current_limit_pc_ma": self.current_limit_pc_ma,
            "current_limit_charger_ma": self.current_limit_charger_ma,

            "wake_enabled": self.wake_enabled,
            "wake_hour": self.wake_hour,
            "wake_minute": self.wake_minute,
            "wake_window_minutes": self.wake_window_minutes,
            "wake_hold_minutes": self.wake_hold_minutes,
            "wake_color": self.wake_color.to_string(),
            "bedtime_enabled": self.bedtime_enabled,
            "bedtime_window_minutes": self.bedtime_window_minutes,
            "temp_color_enabled": self.temp_color_enabled,
            "temp_color_neutral": self.temp_color_neutral,
            "temp_fahrenheit": self.temp_fahrenheit,
            "temp_color_span": self.temp_color_span,
            "chime_wake": self.chime_wake,
            "chime_bedtime": self.chime_bedtime,
            "chime_volume": self.chime_volume,

            "buzzer_night_mute": self.buzzer_night_mute,
            "alarms": [dict(a) for a in self.alarms],
            "clock_name": self.clock_name,
            "time_zone": self.time_zone,
            "idle_screen": self.idle_screen,
            "calendar_weekday": self.calendar_weekday,
            "clock_features": self.clock_features,

            "auto_time_sync": self.auto_time_sync,
            "logging_enabled": self.logging_enabled,
            "hw_ldr_pullup_kohm": self.hw_ldr_pullup_kohm,
            "developer_mode": self.developer_mode,
        }

    def to_json(self):
        return json.dumps(self.to_dict())

class SettingsManager:
    """
    Deals with loading and storing settings, and with the commands sent by
    clock_setup.html over the USB data serial port (one JSON object per line).

    Commands: get_settings, set_settings, set_time, plus any added with add_command()
    (code.py adds "button" and "status" for remote testing). Everything except
    get_settings is answered with {"ok": true/false, "command": ..., "error": ...}.
    """

    MAX_LINE_LENGTH = 4096
    READ_MORE_MS = 20

    def __init__(self, rtc: RTC, display: "Display", buzzer: Buzzer, light_sensor: "LightSensor"):
        self.store = None  # fdvl_store.Store, set by code.py before load_settings()
        self.data_serial = usb_cdc.data  # None if boot.py did not enable the data port
        if self.data_serial is not None:
            self.data_serial.timeout = 0  # Non-blocking reads
        self.rx_buffer = b""

        self.rtc = rtc
        self.events = None  # fdvl_events.EventLog, set by code.py
        self.display = display
        self.buzzer = buzzer
        self.light_sensor = light_sensor

        self.loaded_settings = Settings({})
        self.defaults = self.loaded_settings.to_dict()
        self.extra_commands = {}  # name -> function(data dict) returning a dict for the reply
        self.chimes = None  # fdvl_chime.Chimes, set by code.py
        self.alarms = None  # fdvl_alarms.Alarms, set by code.py
        self.restart_requested = False  # set when a setting needs a restart (code.py restarts the clock)

    def add_command(self, name: str, handler):
        self.extra_commands[name] = handler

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
        # A long line (an update chunk, ~2.7 kB) is bigger than the USB receive buffer: keep reading
        # while the rest arrives (at most READ_MORE_MS), instead of one buffer per 60 Hz loop pass.
        until = time.monotonic() + self.READ_MORE_MS / 1000
        while b"\n" not in self.rx_buffer and len(self.rx_buffer) <= self.MAX_LINE_LENGTH \
                and time.monotonic() < until:
            waiting = self.data_serial.in_waiting
            if waiting:
                self.rx_buffer += self.data_serial.read(waiting)
        while b"\n" in self.rx_buffer:
            line, self.rx_buffer = self.rx_buffer.split(b"\n", 1)
            self.handle_command(line)
        if len(self.rx_buffer) > self.MAX_LINE_LENGTH:
            print("Serial line too long, dropped")
            self.rx_buffer = b""

    def load_settings(self):
        """
        Load the stored settings (fdvl_store) into this manager. Falls back to defaults
        if nothing is stored or it is invalid.
        """
        try:
            data = None if self.store is None else self.store.settings
            self.loaded_settings = Settings(data or {})
        except Exception as e:
            print("Stored settings invalid, using defaults:", e)
            self.loaded_settings = Settings({})
        self.apply_settings()

    def save_settings(self, settings: Settings):
        """Store the settings that differ from the defaults (power-safe, see fdvl_store)."""
        if self.store is None:
            raise OSError("no storage")
        d = self.defaults
        self.store.set_settings({k: v for k, v in settings.to_dict().items() if d.get(k) != v})

    def alarm_once_done(self, index):
        """A "once" alarm rang: switch it off, or delete it if it says so, and save (the page shows it)."""
        d = self.loaded_settings.to_dict()
        if index < len(d["alarms"]):
            delete = d["alarms"][index]["delete"]
            if delete:
                d["alarms"].pop(index)
            else:
                d["alarms"][index]["on"] = False
            self.loaded_settings = Settings(d)
            if self.alarms is not None:
                if delete:
                    self.alarms.removed(index, self.loaded_settings.alarms)
                else:
                    self.alarms.alarms = self.loaded_settings.alarms  # keep rang_on: no second ring today
            try:
                self.save_settings(self.loaded_settings)
            except Exception as e:
                print("alarm switched off but not saved:", e)

    def apply_settings(self):
        """
        Distribute the setting changes to all relevant objects.
        """
        s = self.loaded_settings
        self.buzzer.set_frequency(s.buzzer_frequency)
        self.buzzer.set_alarm_pattern(s.buzzer_beep_duration, s.buzzer_stop_duration, s.buzzer_max_cycles)
        self.buzzer.night_mute = s.buzzer_night_mute
        ls = self.light_sensor
        # a start in a dark room can't detect it: then the value detected at an earlier start
        ls.pullup_kohm = s.hw_ldr_pullup_kohm or ls.detected_kohm or ls.remembered_kohm or 10
        ls.update_thresholds(s.light_sensor_bright_threshold, s.light_sensor_dark_threshold)
        ls.auto = s.auto_brightness
        ls.set_offset(s.brightness_offset)
        self.display.update_settings(s)
        self.rtc.update_settings(s.dst_mode)
        if self.chimes is not None:
            self.chimes.apply(s)
        if self.alarms is not None:
            self.alarms.apply(s.alarms)

    @staticmethod
    def _time_from(data):
        t = RTCTime(int(data['tm_sec']), int(data['tm_min']), int(data['tm_hour']),
                    int(data['tm_wday']), int(data['tm_mday']), int(data['tm_mon']),
                    int(data['tm_year']))
        if not (2000 <= t.year <= 2099 and 1 <= t.mon <= 12 and 1 <= t.mday <= 31
                and 0 <= t.hour < 24 and 0 <= t.min < 60 and 0 <= t.sec < 60 and 0 <= t.wday <= 6):
            raise ValueError("time out of range")
        return t

    def _local_seconds(self):
        """Displayed (local) time in seconds since 2000, freshly read, or None."""
        from fdvl_time import now_ms
        self.rtc.update(now_ms(), force=True)
        t = self.rtc.get_adjusted_time()
        return None if t is None else seconds_since_2000(t)

    def _log_time_set(self, before, mode):
        """Log how far off the clock was (= drift data). Returns {"diff_s": ...} for the reply."""
        after = self._local_seconds()
        diff = None if before is None or after is None else before - after  # + = clock was ahead
        if self.events is not None:
            # 0 s = nothing to correct: not logged, so frequent auto syncs don't fill the log
            if diff is None or diff != 0:
                self.events.add("time_set", diff_s=diff, mode=mode)
        return {"diff_s": diff}

    def timezone_info(self):
        """Time zone state for the page: name, offset now, next change (UTC minute since 2000)."""
        rtc = self.rtc
        if rtc.tz is None:
            return {"mode": "legacy", "dst_mode": self.loaded_settings.dst_mode, "offset_now": rtc.current_dst_offset}
        nxt = rtc.next_tz_change()
        return {"mode": "table", "name": rtc.tz["name"], "offset_now": rtc.current_dst_offset,
                "next_change": None if nxt is None else {"at": nxt[0], "offset": nxt[1]},
                "changes": len(rtc.tz["changes"]),
                "last_change": rtc.tz["changes"][-1][0] if rtc.tz["changes"] else None}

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
                # legacy: local standard time + the dst_mode rule (old setup pages)
                new_time = self._time_from(data)
                before = self._local_seconds()
                self.rtc.clear_timezone()
                if not self.rtc.set_time(new_time):
                    raise OSError("could not write to the RTC")
                print("RTC time updated via serial command.")
                reply = {"ok": True, "command": cmd}
                reply.update(self._log_time_set(before, "legacy"))
                self.reply(reply)

            elif cmd == "set_timezone":
                # current UTC time + the time zone table computed by the page
                utc = self._time_from(data)
                before = self._local_seconds()
                old_name = None if self.rtc.tz is None else self.rtc.tz["name"]
                tz = {"name": data.get("name", ""), "offset": data.get("offset"), "changes": data.get("changes", [])}
                try:
                    ok = self.rtc.set_timezone(tz, utc)
                except OSError as e:
                    raise OSError("time set, but time zone not saved ({})".format(e))
                if not ok:
                    raise OSError("could not write to the RTC")
                print("Time zone set:", tz["name"])
                reply = {"ok": True, "command": cmd}
                reply.update(self.timezone_info())
                if self.events is not None and old_name != tz["name"]:
                    self.events.add("timezone", name=tz["name"], old=old_name)
                reply.update(self._log_time_set(before, "table"))
                self.reply(reply)

            elif cmd == "get_timezone":
                reply = {"ok": True, "command": cmd}
                reply.update(self.timezone_info())
                self.reply(reply)

            elif cmd == "get_settings":
                print("Get settings received")
                # Send current settings back to serial as JSON
                self.reply({"settings": self.loaded_settings.to_dict()})

            elif cmd == "set_settings":
                # Keys left out keep their current value (a partial update must not reset the rest)
                merged = self.loaded_settings.to_dict()
                merged.update(data)
                new_settings = Settings(merged)  # raises ValueError if anything is invalid
                # the USB ports are set up by boot.py, so this one needs a restart
                restart = new_settings.developer_mode != self.loaded_settings.developer_mode
                self.display.preview_minimum(None)
                self.loaded_settings = new_settings
                self.apply_settings()
                try:
                    self.save_settings(new_settings)
                except Exception as e:
                    raise OSError("settings applied but not saved ({})".format(e))
                print("Settings updated and saved.")
                if self.events is not None:
                    self.events.add("settings")
                if restart:
                    self.restart_requested = True
                    self.reply({"ok": True, "command": cmd, "restart": True})
                else:
                    self.reply({"ok": True, "command": cmd})

            elif cmd == "preview_settings":
                # Try settings without saving them (the setup page while a slider moves):
                # {"command": "preview_settings", "brightness_offset": 1} or {"command": "preview_settings", "end": true}
                # "show_minimum": "day" / "night" shows that minimum brightness itself
                which = data.get("show_minimum")
                if which not in (None, "day", "night"):
                    raise ValueError("show_minimum must be day or night")
                if data.get("end"):
                    self.apply_settings()  # back to the saved settings
                else:
                    merged = self.loaded_settings.to_dict()
                    merged.update(data)
                    preview = Settings(merged)  # raises ValueError if anything is invalid
                    saved = self.loaded_settings
                    self.loaded_settings = preview
                    try:
                        self.apply_settings()
                    finally:
                        self.loaded_settings = saved
                self.display.preview_minimum(None if data.get("end") else which)
                self.reply({"ok": True, "command": cmd})

            elif cmd in self.extra_commands:
                reply = {"ok": True, "command": cmd}
                reply.update(self.extra_commands[cmd](data) or {})
                self.reply(reply)

            else:
                raise ValueError("unknown command {}".format(cmd))

        except Exception as e:
            print("Command failed:", e)
            self.reply({"ok": False, "command": cmd, "error": str(e)})
