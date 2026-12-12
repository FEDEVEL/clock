"""
This is the main file which gets called after booting
"""

import time
import traceback
import microcontroller
from watchdog import WatchDogMode
from fdvl_time import now_ms
from fdvl_display import Display
from fdvl_rtc import RTC
from fdvl_buttons import ButtonHandler, Button, ButtonEvent, ButtonName, ButtonEventType
from fdvl_screen_handler import ScreenHandler
from fdvl_screens import ClockScreen, TimerScreen, StopwatchScreen
from fdvl_lightsensor import LightSensor
from fdvl_ticker import Ticker
from fdvl_buzzer import Buzzer
from fdvl_settings_manager import SettingsManager

from fdvl_config import BTN_BOTTOM_PIN, BTN_UP_PIN, BTN_DOWN_PIN, LIGHT_SENSOR_PIN, RTC_SCL_PIN, RTC_SDA_PIN,\
                   BUZZER_PIN, CLOCK_1HZ_PIN, DISPLAY_PIN_1, DISPLAY_PIN_2

REFRESH_INTERVAL = 1.0 / 60  # 60 Hz
SETTLE_PERIOD = 0.5  # Seconds to wait after power up
WATCHDOG_TIMEOUT = 8  # Seconds without a loop iteration before the board resets
MAX_CONSECUTIVE_ERRORS = 300  # About 5 s of failing loop iterations -> restart

# The main objects, reachable from outside main() (used by the emulator and tests)
objects = {}

def print_error(e):
    print("".join(traceback.format_exception(e)))

def main():
    # Initialize peripherals
    rtc = RTC(RTC_SCL_PIN, RTC_SDA_PIN)  # SCL=GP11, SDA=GP10
    light_sensor = LightSensor(LIGHT_SENSOR_PIN, 30000, 49000)  # Light sensor on GPIO27 (ADC1)
    buzzer = Buzzer(BUZZER_PIN, 2300)  # Buzzer on GPIO29 (A3)
    ticker = Ticker(CLOCK_1HZ_PIN)
    display = Display(DISPLAY_PIN_1, DISPLAY_PIN_2, ticker, light_sensor)

    # Initialize relevant classes
    settings_manager = SettingsManager(rtc, display, buzzer, light_sensor)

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
    ], screen_handler.handle_button_input) 

    objects.update(rtc=rtc, light_sensor=light_sensor, buzzer=buzzer, ticker=ticker, display=display,
                   settings_manager=settings_manager, screen_handler=screen_handler,
                   button_handler=button_handler)

    settings_manager.load_settings()

    # Initial clock update and resolving of dst
    rtc.update(now_ms(), force=True)

    # Wait a bit for settling
    time.sleep(SETTLE_PERIOD)

    # If the main loop ever hangs (no feed for WATCHDOG_TIMEOUT seconds) the board resets.
    watchdog = microcontroller.watchdog
    watchdog.timeout = WATCHDOG_TIMEOUT
    watchdog.mode = WatchDogMode.RESET

    def loop_once():
        settings_manager.update()

        rtc.update(now_ms())
        ticker.update()
        buzzer.update()
        button_handler.update()

        screen_handler.update()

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
                microcontroller.reset()

        time.sleep(REFRESH_INTERVAL)

try:
    main()
except Exception as e:
    # Something failed during start-up (or the loop gave up): show it on the
    # console, then restart so the clock comes back by itself.
    print_error(e)
    time.sleep(10)
    microcontroller.reset()
