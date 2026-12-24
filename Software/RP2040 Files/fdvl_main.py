"""
The clock's firmware. code.py (the loader) picks the firmware copy to run - the files on the
drive's top level, or an update in fw_a/ or fw_b/ (see fdvl_update) - and calls run() from there.
"""

import gc
import time
import traceback
import microcontroller
from watchdog import WatchDogMode
from fdvl_time import now_ms
from fdvl_display import Display
from fdvl_rtc import RTC
from fdvl_lightsensor import LightSensor
from fdvl_ticker import Ticker
from fdvl_buzzer import Buzzer
from fdvl_settings_manager import SettingsManager
from fdvl_events import EventLog, log_boot
from fdvl_store import open_store
from fdvl_chime import Chimes
from fdvl_version import VERSION
try:
    import supervisor
except ImportError:
    supervisor = None

from fdvl_config import BTN_BOTTOM_PIN, BTN_UP_PIN, BTN_DOWN_PIN, LIGHT_SENSOR_PIN, RTC_SCL_PIN, RTC_SDA_PIN,\
                   BUZZER_PIN, CLOCK_1HZ_PIN, DISPLAY_PIN_1, DISPLAY_PIN_2

REFRESH_INTERVAL = 1.0 / 60  # 60 Hz
WATCHDOG_TIMEOUT = 8  # Seconds without a loop iteration before the board resets
MAX_CONSECUTIVE_ERRORS = 300  # About 5 s of failing loop iterations -> restart
SECOND_WAIT_MS = 300  # after a 1 Hz edge, re-read the RTC until its second changes (at most this long)
HEARTBEAT_EVERY_S = 5  # RTC RAM heartbeat (for telling a crash from an unplug after a restart)

# The main objects, reachable from outside main() (used by the emulator and tests)
objects = {}

# show_text: what an app or the setup page shows instead of the current screen, until "until" (ms)
text_lease = {"until": None}


def remember_pullup(store, kohm):
    """Store a detected pull-up, so a later start in the dark uses it instead of guessing 10k."""
    if kohm is not None:
        try:
            store.set_hw("ldr_kohm", kohm)
        except Exception as e:
            print("can't store the pull-up:", e)
    return kohm


def print_error(e):
    print("".join(traceback.format_exception(e)))

def circuitpython_version():
    try:
        import os
        return os.uname().release
    except Exception:
        return None

def add_test_commands(settings_manager, button_handler, screen_handler, display, rtc, ticker=None, buzzer=None,
                      updater=None):
    """
    Serial commands for testing the clock remotely (USB data port, one JSON per line):
      {"command": "button", "button": "UP", "action": "press"}   action: press/hold/down/up, optional "ms"
      {"command": "status"}   -> what the display shows, current screen, time, uptime, free memory,
                                 raw light sensor value (0-65535, lower = brighter)
      {"command": "test_display", "brightness": 0.3, "color": "255,255,255", "all_on": true}
                              -> override brightness and/or color (all_on: show 88:88, colon
                                 not blinking) until the next test_display
                                 (a missing or null key goes back to normal); not saved
    """
    from fdvl_settings_manager import ColorSettings
    def button(data):
        button_handler.simulate(data.get("button"), data.get("action", "press"), data.get("ms"))

    def status(data):
        t = rtc.get_adjusted_time()
        gc.collect()
        return {
            "screen": screen_handler.current_screen.NAME,
            "display": display.shown(),
            "time": None if t is None else "{:04d}-{:02d}-{:02d} {:02d}:{:02d}:{:02d}".format(
                t.year, t.mon, t.mday, t.hour, t.min, t.sec),
            "uptime_ms": now_ms(),
            "mem_free": gc.mem_free(),
            "light": display.light_sensor.read(),
            "rtc_temp": rtc.read_temperature(),  # °C, RTC chip on the PCB (warmed by the LEDs)
            "cpu_temp": round(microcontroller.cpu.temperature, 1),  # °C, RP2040 sensor (rough)
            "room_temp": None if display.room_estimate is None else round(display.room_estimate, 1),  # estimate (fdvl_roomtemp)
            # for measuring RTC drift: 1 Hz ticks counted and ms since the last one
            "tick": None if ticker is None else ticker.tick,
            "since_tick_ms": None if ticker is None or ticker.last_edge_ms is None else now_ms() - ticker.last_edge_ms,
            "timer": screen_by_name("timer").state(),          # also while the clock shows the time
            "stopwatch": screen_by_name("stopwatch").state(),
            "alarm": None if settings_manager.alarms is None else settings_manager.alarms.status(),
        }

    def screen_by_name(name):
        for s in screen_handler.screens:
            if s.NAME == name:
                return s

    def test_display(data):
        brightness = data.get("brightness")
        if brightness is not None:
            if isinstance(brightness, bool) or not isinstance(brightness, (int, float)) or not 0 <= brightness <= 1:
                raise ValueError("brightness must be a number between 0 and 1")
            brightness = float(brightness)
        color = data.get("color")
        if color is not None:
            if not isinstance(color, str):
                raise ValueError("color must be a string 'r,g,b'")
            color = ColorSettings(color_string=color)
        all_on = data.get("all_on", False)
        if not isinstance(all_on, bool):
            raise ValueError("all_on must be true or false")
        display.brightness_override = brightness
        display.color_override = color
        display.all_on_override = all_on
        return {"brightness": brightness, "color": None if color is None else color.to_string(), "all_on": all_on}

    def show_text(data):
        """{"text": "17 12", "color": "r,g,b", "dots": false, "seconds": 5} shows 4 characters instead of
        the current screen for a while (a lease: an app that stops sending lets the clock go back by
        itself). A ':' in the text turns the colon on. {"text": null} ends it at once."""
        text = data.get("text")
        if text is None:
            text_lease["until"] = None
            return {"text": None}
        if not isinstance(text, str):
            raise ValueError("text must be a string")
        dots = bool(data.get("dots", False)) or ":" in text
        text = text.replace(":", "")
        if len(text) > 4:
            raise ValueError("text: at most 4 characters (and one ':')")
        seconds = data.get("seconds", 5)
        if isinstance(seconds, bool) or not isinstance(seconds, (int, float)) or not 0 < seconds <= 600:
            raise ValueError("seconds must be 0-600")
        color = data.get("color")
        color = display.day_color if color is None else ColorSettings(color_string=color)
        text_lease.update(text=text, color=color, dots=dots, until=now_ms() + int(seconds * 1000))
        return {"text": text, "dots": dots, "seconds": seconds}

    def test_leds(data):
        """{"leds": [[index 0-30, r, g, b], ...]} lights only these LEDs; {"leds": null} ends it.
        Brightness comes from test_display (default 1.0). The current limit still applies."""
        leds = data.get("leds")
        if leds is None:
            display.pixel_override = None
            return {"leds": None}
        if not isinstance(leds, list) or len(leds) > 31:
            raise ValueError("leds must be a list of [index, r, g, b]")
        frame = []
        for item in leds:
            if (not isinstance(item, list) or len(item) != 4
                    or any(isinstance(v, bool) or not isinstance(v, int) for v in item)
                    or not 0 <= item[0] <= 30 or not all(0 <= v <= 255 for v in item[1:])):
                raise ValueError("bad led entry {}".format(item))
            frame.append((item[0], (item[1], item[2], item[3])))
        display.pixel_override = frame
        return {"leds": len(frame)}

    def test_buzzer(data):
        """{"frequency": 2300, "duty": 0.5, "seconds": 2} plays one tone (ends by itself, at most 5 s);
        {"stop": true} ends it. duty 0-0.5 sets the loudness (0.5 = square wave, loudest)."""
        if buzzer is None:
            raise ValueError("no buzzer")
        if data.get("stop"):
            buzzer.stop_test()
            return {"stop": True}
        f = data.get("frequency", 2300)
        duty = data.get("duty", 0.5)
        sec = data.get("seconds", 1)
        for name, v, lo, hi in (("frequency", f, 100, 20000), ("duty", duty, 0, 0.5), ("seconds", sec, 0, 5)):
            if isinstance(v, bool) or not isinstance(v, (int, float)) or not lo <= v <= hi:
                raise ValueError("{} must be {}-{}".format(name, lo, hi))
        buzzer.test_tone(int(f), float(duty), float(sec))
        return {"frequency": int(f), "duty": duty, "seconds": sec}

    def test_chime(data):
        """{"which": "wake" or "bedtime", "volume": 1-10 (default: the setting)} plays that chime once."""
        which = data.get("which", "wake")
        if which not in ("wake", "bedtime"):
            raise ValueError("which must be wake or bedtime")
        volume = data.get("volume")
        if volume is not None and (isinstance(volume, bool) or not isinstance(volume, int) or not 1 <= volume <= 10):
            raise ValueError("volume must be 1-10")
        settings_manager.chimes.play(which, volume)
        return {"which": which, "volume": volume or settings_manager.chimes.volume}

    def usb_console_on():
        try:
            import usb_cdc
            return usb_cdc.console is not None
        except ImportError:
            return None

    def get_info(data):
        uid = microcontroller.cpu.uid
        s = settings_manager.loaded_settings
        return {
            "id": "".join("{:02x}".format(b) for b in uid),  # unique RP2040 chip ID
            "hw": {"ldr_pullup_kohm": s.hw_ldr_pullup_kohm,          # setting (0 = auto)
                   "ldr_pullup_detected_kohm": display.light_sensor.detected_kohm,
                   "ldr_pullup_remembered_kohm": display.light_sensor.remembered_kohm,
                   "ldr_pullup_used_kohm": display.light_sensor.pullup_kohm,
                   "light_thresholds": display.light_sensor.thresholds},  # raw, for the fitted pull-up
            "usb_connected": None if supervisor is None else supervisor.runtime.usb_connected,
            "current_limit_ma": display.current_limit_ma(),  # whole clock
            "store": None if settings_manager.store is None else settings_manager.store.info(),
            "usb_console": usb_console_on(),  # the REPL port is there (developer option or button at start-up)
            "version": VERSION,
            "circuitpython": circuitpython_version(),
            "firmware": None if updater is None else updater.info(),  # which copy runs, last update
        }

    def get_events(data):
        log = settings_manager.events
        return {"events": [] if log is None else log.events(), "saved": True if log is None else log.saved}

    def clear_events(data):
        if settings_manager.events is not None:
            settings_manager.events.clear()

    settings_manager.add_command("get_info", get_info)
    settings_manager.add_command("test_leds", test_leds)
    settings_manager.add_command("test_buzzer", test_buzzer)
    settings_manager.add_command("test_chime", test_chime)
    settings_manager.add_command("get_events", get_events)
    settings_manager.add_command("clear_events", clear_events)
    settings_manager.add_command("button", button)
    settings_manager.add_command("status", status)
    settings_manager.add_command("test_display", test_display)
    settings_manager.add_command("show_text", show_text)

def main(slot=""):
    # Initialize peripherals
    # Settings, time zone and event log: power-safe memory, never the file system (see fdvl_store)
    store = open_store(microcontroller.nvm)
    rtc = RTC(RTC_SCL_PIN, RTC_SDA_PIN, store)  # SCL=GP11, SDA=GP10
    light_sensor = LightSensor(LIGHT_SENSOR_PIN, 30000, 49000)  # Light sensor on GPIO27 (ADC1)
    light_sensor.remembered_kohm = store.hw.get("ldr_kohm")
    remember_pullup(store, light_sensor.detect_pullup())  # 10k or 100k fitted? used when the setting is 0 (auto)
    buzzer = Buzzer(BUZZER_PIN, 2300)  # Buzzer on GPIO29 (A3)
    ticker = Ticker(CLOCK_1HZ_PIN)
    display = Display(DISPLAY_PIN_1, DISPLAY_PIN_2, ticker, light_sensor)

    def night_now():
        if not getattr(buzzer, "night_mute", False):
            return False
        t = rtc.get_adjusted_time()
        return t is not None and display.is_night(t.hour, t.min)
    buzzer.quiet = night_now

    # Initialize relevant classes
    settings_manager = SettingsManager(rtc, display, buzzer, light_sensor)
    settings_manager.store = store
    chimes = Chimes(buzzer, display)
    settings_manager.chimes = chimes
    from fdvl_alarms import Alarms
    alarms = Alarms(buzzer, display)
    alarms.on_once_done = settings_manager.alarm_once_done
    settings_manager.alarms = alarms

    def alarm_command(data):
        """{"action": "stop" | "snooze" | "status"} for the ringing alarm, or {"action": "try", "index": n}
        (or "entry": {...} not saved yet) rings one now so it can be heard and seen."""
        action = data.get("action", "status")
        if action == "stop":
            alarms.stop()
        elif action == "snooze":
            alarms.snooze()
        elif action == "try":
            from fdvl_alarms import check_alarms
            entry = data.get("entry")
            if entry is not None:
                alarms.start(-1, check_alarms([entry])[0])
            else:
                i = data.get("index")
                if not isinstance(i, int) or isinstance(i, bool) or not 0 <= i < len(alarms.alarms):
                    raise ValueError("index: no such alarm")
                alarms.start(i)
        elif action != "status":
            raise ValueError("action must be stop, snooze, try or status")
        return alarms.status()
    settings_manager.add_command("alarm", alarm_command)
    settings_manager.load_settings()

    # Show the time right away: the LEDs stay dark from power-on until the first
    # frame, so everything that is not needed for it is set up after this.
    rtc.update(now_ms(), force=True)
    first_time = rtc.get_adjusted_time()
    display.night = first_time is not None and display.is_night(first_time.hour, first_time.min)
    if first_time is None:
        display.show_no_time()
    else:
        display.show_time(first_time)

    # Event log: why did the clock start (power-on, freeze, power dip ...)
    events = EventLog(rtc, store)
    settings_manager.events = events
    try:
        log_boot(events, rtc, microcontroller, supervisor)
        # a fresh heartbeat now, so a power cut within the first seconds is measured from this start
        rtc.write_heartbeat(display.current_ma, display.pixels1.brightness)
    except Exception as e:
        print_error(e)

    # Imported here rather than at the top so the first frame comes ~0.2 s sooner
    from fdvl_buttons import ButtonHandler, Button, ButtonEvent, ButtonName, ButtonEventType
    from fdvl_screen_handler import ScreenHandler
    from fdvl_screens import ClockScreen, TimerScreen, StopwatchScreen

    clock_screen = ClockScreen(display, rtc)
    timer_screen = TimerScreen(display, ticker, buzzer)
    stopwatch_screen = StopwatchScreen(display, ticker)
    screen_handler = ScreenHandler(
        [clock_screen, timer_screen, stopwatch_screen], 
        {
            clock_screen: {
                ButtonEvent(ButtonName.UP, ButtonEventType.SHORT_PRESS): timer_screen,
                ButtonEvent(ButtonName.DOWN, ButtonEventType.SHORT_PRESS): stopwatch_screen
            },
            timer_screen: {
                ButtonEvent(ButtonName.BOTTOM, ButtonEventType.SHORT_PRESS): clock_screen
            },
            stopwatch_screen: {
                ButtonEvent(ButtonName.BOTTOM, ButtonEventType.SHORT_PRESS): clock_screen
            }
        }
    )

    button_handler = ButtonHandler([
        Button(ButtonName.BOTTOM, BTN_BOTTOM_PIN),
        Button(ButtonName.UP, BTN_UP_PIN),
        Button(ButtonName.DOWN, BTN_DOWN_PIN)
    ], lambda events: alarms.handle_buttons(events) or screen_handler.handle_button_input(events))

    objects.update(store=store, rtc=rtc, light_sensor=light_sensor, buzzer=buzzer, ticker=ticker, display=display,
                   settings_manager=settings_manager, screen_handler=screen_handler,
                   button_handler=button_handler)

    from fdvl_control import add_control_commands
    add_control_commands(settings_manager, screen_handler, clock_screen, timer_screen, stopwatch_screen)

    from fdvl_update import Updater
    updater = Updater(store, slot, VERSION, events)
    updater.add_commands(settings_manager)
    objects["updater"] = updater
    add_test_commands(settings_manager, button_handler, screen_handler, display, rtc, ticker, buzzer, updater)

    # If the main loop ever hangs (no feed for WATCHDOG_TIMEOUT seconds) the board resets.
    watchdog = microcontroller.watchdog
    watchdog.timeout = WATCHDOG_TIMEOUT
    watchdog.mode = WatchDogMode.RESET

    edge = {"sec": None, "until": None}  # waiting for the RTC's new second after a 1 Hz edge

    from fdvl_roomtemp import RoomTemp, SETTLE_MS
    from fdvl_display import led_heat_ma
    room = RoomTemp()
    try:
        saved = rtc.read_room_state()
        if saved is not None and room.restore(saved[1], saved[0]):
            print("Room model: continued, off {} s".format(saved[0]))
    except Exception as e:
        print_error(e)

    def update_room_temp(now, estimate):
        """LED power into the room-temperature model; every 30 s a new estimate for the display."""
        left, right = display.side_units
        units = left + right
        w = led_heat_ma(units) * 5 / 1000
        room.update(w * left / units if units else 0.0, w * right / units if units else 0.0, now)
        if estimate:
            try:
                cpu = microcontroller.cpu.temperature
            except Exception:
                cpu = None
            est = room.estimate(rtc.read_temperature(), cpu)
            display.room_estimate = est
            display.set_room_temp(est if now >= SETTLE_MS or room.restored else None)  # color once settled
        rtc.write_room_state(room.state())  # every 10 s: a restart continues from here

    def loop_once():
        events.update()  # writes the boot event once the start-up is over
        updater.update()  # a new firmware copy confirms itself after running fine for a while
        settings_manager.update()
        if settings_manager.restart_requested or updater.restart_requested:
            # the developer option changed (boot.py sets up the USB ports again), or a firmware update
            print("Restarting")
            time.sleep(0.5)  # let the reply reach the computer first
            microcontroller.reset()

        # Read the RTC right when its 1 Hz edge arrives (= the moment its seconds change), so the
        # display changes within one loop pass of the true second. The regular poll stays as a fallback.
        # The edge sometimes comes a little before the new second is readable, so after an edge
        # the RTC is read on every pass until the second changes (at most SECOND_WAIT_MS).
        new_second = ticker.update()
        now = now_ms()
        if new_second:
            t = rtc.cached_time
            edge["sec"] = None if t is None else t.sec
            edge["until"] = now + SECOND_WAIT_MS
        if edge["until"] is not None:
            t = rtc.update(now, force=True)
            if t is not None and t.sec != edge["sec"]:
                ticker.sync_phase(t.sec)  # blink on the RTC's even seconds, like every other clock
            if t is None or t.sec != edge["sec"] or now >= edge["until"]:
                edge["until"] = None
        else:
            rtc.update(now)
        if new_second and ticker.tick % HEARTBEAT_EVERY_S == 0:
            # into the RTC's battery-backed RAM: tells after a restart how long ago the clock was running
            rtc.write_heartbeat(display.current_ma, display.pixels1.brightness)
        if new_second and ticker.tick % 10 == 0:
            update_room_temp(now, ticker.tick % 30 == 0)
        if new_second and ticker.tick % 60 == 30 and light_sensor.detected_kohm is None:
            # started in a dark room: the pull-up couldn't be told yet, so try again once a minute
            if remember_pullup(store, light_sensor.detect_pullup()) is not None:
                settings_manager.apply_settings()
        if new_second:
            which = chimes.update(rtc.get_adjusted_time())
            if which:
                events.add("chime", which=which)
        t = rtc.get_adjusted_time()
        display.night = t is not None and display.is_night(t.hour, t.min)  # which minimum brightness counts
        alarms.update(t)
        buzzer.update()
        button_handler.update()

        screen_handler.update()

        if alarms.showing():
            alarms.render()  # an alarm or reminder takes the display while it rings (or is snoozed)
        elif text_lease["until"] is not None and now_ms() < text_lease["until"]:
            display.show_text(text_lease["text"], text_lease["color"], text_lease["dots"])
        else:
            text_lease["until"] = None
            screen_handler.render_current_screen()

    # Main loop. An error in one iteration is printed and the clock keeps running;
    # if errors keep coming, the board restarts.
    errors = 0
    while True:
        watchdog.feed()
        try:
            loop_once()
            errors = 0
        except Exception as e:
            errors += 1
            if errors == 1:
                print_error(e)
            if errors >= MAX_CONSECUTIVE_ERRORS:
                print("Too many errors, restarting")
                try:
                    events.add("error_reset", error=str(e)[:80])
                except Exception:
                    pass
                microcontroller.reset()

        time.sleep(REFRESH_INTERVAL)

def run(slot=""):
    """Called by code.py. slot: the firmware copy that runs ("" = the drive's top level)."""
    try:
        main(slot)
    except KeyboardInterrupt:
        # Ctrl-C on the console (a person, or a tool about to copy files): the program stops and the
        # REPL starts. Stop the watchdog too, or it resets the board ~8 s later, maybe during a file write.
        try:
            microcontroller.watchdog.mode = None   # CircuitPython 10: stops it (deinit() is gone)
        except Exception:
            pass
        raise
    except Exception as e:
        # Something failed during start-up (or the loop gave up): show it on the
        # console, then restart so the clock comes back by itself.
        print_error(e)
        time.sleep(10)
        microcontroller.reset()
