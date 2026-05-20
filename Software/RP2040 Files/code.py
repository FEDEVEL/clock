"""
This is the main file which gets called after booting
"""

import time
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

start_time = time.monotonic()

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

settings_manager.load_settings()

# Initial clock update and resolving of dst
rtc.update(0)
rtc.resolve_dst_offset()

# Wait a bit for settling
time.sleep(SETTLE_PERIOD)

# Main loop
while True:
    current_time = time.monotonic()

    settings_manager.update()

    rtc.update(current_time)
    ticker.update()
    buzzer.update()
    button_handler.update()
    
    screen_handler.update()
    
    screen_handler.render_current_screen()

    time.sleep(REFRESH_INTERVAL)