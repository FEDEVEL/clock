from fdvl_time import now_ms
from fdvl_buttons import ButtonEvent, ButtonName, ButtonEventType
from fdvl_display import Display
from fdvl_rtc import RTC
from fdvl_ticker import Ticker
from fdvl_lightsensor import BrightnessMode
from fdvl_buzzer import Buzzer

class Screen:
    """
    Abstract screen class defining four methods:

    - switch_to(): called when this screen is displayed from another screen
    - update(): called all the time, even when screen is in the background. 
                if this function returns true, it indicates to the handler
                that it should focus this screen.
    - render(): called only if this is the current screen
    - handle_button_input(): passed any button events which weren't resolved by screen handler
    """
    NAME = "screen"  # reported by the "status" serial command

    def __init__(self, display: Display):
        self.display = display

    def switch_to(self): pass
    def render(self): pass
    def update(self): pass
    def handle_button_input(self, events: list[ButtonEvent]): pass

class ClockScreen(Screen):
    """
    Default clock screen
    
    If holding the bottom button, it will display a rainbow effect.
    """
    NAME = "clock"  # reported by the "status" serial command

    def __init__(self, display: Display, rtc: RTC):
        super().__init__(display)
        self.rtc = rtc

        self.effect_active = False
    
    def switch_to(self): pass

    def render(self):
        rtc_time = self.rtc.get_adjusted_time()
        if rtc_time is None:
            self.display.show_no_time()
        elif self.effect_active:
            # keep the float small: CircuitPython floats lose precision on big numbers
            effect_time = (now_ms() % 1000000) / 1000
            self.display.show_time_with_effect(rtc_time, effect_time)
        else:
            self.display.show_time(rtc_time)

    def update(self): pass

    def handle_button_input(self, events):
        event = events[0]
        if event == ButtonEvent(ButtonName.BOTTOM, ButtonEventType.HOLD_START):
            self.effect_active = True
        elif event == ButtonEvent(ButtonName.BOTTOM, ButtonEventType.HOLD_END):
            self.effect_active = False

class TimerScreen(Screen):
    """
    Timer screen.

    For every UP button press, 5 seconds are added to the timer.
    For every DOWN button press, 1 minute is added.

    When crossing through zero, the buzzer plays the alarm pattern from the
    settings and the timer screen takes focus (once).

    LONG PRESSING on BOTTOM resets the timer to 5 seconds.
    It also resets automatically if the time is < -600 seconds
    and you are off the screen.
    """
    NAME = "timer"  # reported by the "status" serial command

    def __init__(self, display: Display, ticker: Ticker, buzzer: Buzzer):
        super().__init__(display)
        self.ticker = ticker
        self.buzzer = buzzer

        self.reference_tick = None
        self.alarm_done = False

    def switch_to(self): 
        if (self.reference_tick and self.reference_tick - self.ticker.get_tick() <= -600):
            self.reference_tick = None

        if self.reference_tick == None:
            self.reference_tick = self.ticker.get_tick() + 5

    def render(self):
        timer_seconds = self.reference_tick - self.ticker.get_tick()

        self.display.show_seconds(
            timer_seconds, 
            BrightnessMode.NORMAL, 
            self.display.TIMER_POSITIVE_COLOR if timer_seconds > 0 else self.display.TIMER_NEGATIVE_COLOR,
            True
        )

    def update(self) -> bool:
        if self.reference_tick is None:
            return False
        remaining = self.reference_tick - self.ticker.get_tick()
        if remaining > 0:
            self.alarm_done = False
            return False
        if remaining == 0 and not self.alarm_done:
            self.alarm_done = True
            self.buzzer.alarm()
            return True
        return False

    def handle_button_input(self, events):
        event = events[0]
        if event == ButtonEvent(ButtonName.UP, ButtonEventType.SHORT_PRESS):
            self.reference_tick += 5
        elif event == ButtonEvent(ButtonName.DOWN, ButtonEventType.SHORT_PRESS):
            self.reference_tick += 60
        elif event == ButtonEvent(ButtonName.BOTTOM, ButtonEventType.HOLD_START):
            self.reference_tick = self.ticker.get_tick() + 5

class StopwatchScreen(Screen):
    """
    Stopwatch screen.
    Pressing UP starts the stopwatch.
    DOWN resets the stopwatch, but only if it's paused.
    """
    NAME = "stopwatch"  # reported by the "status" serial command

    def __init__(self, display: Display, ticker: Ticker):
        super().__init__(display)
        self.ticker = ticker
        self.reference_tick = 0
        self.offset = 0
        self.running = True

    def switch_to(self):
        self.offset = 0
        self.reference_tick = self.ticker.get_tick()
        self.running = True

    def render(self):
        display_seconds = self.offset 
        if self.running:
            display_seconds += self.ticker.get_tick() - self.reference_tick
        self.display.show_seconds(display_seconds, BrightnessMode.NORMAL, self.display.STOPWATCH_COLOR, True)
    
    def update(self):
        pass

    def handle_button_input(self, events):
        event = events[0]
        if event == ButtonEvent(ButtonName.UP, ButtonEventType.SHORT_PRESS):
            if self.running:
                self.offset += self.ticker.get_tick() - self.reference_tick
            else:
                self.reference_tick = self.ticker.get_tick()
            self.running = not self.running
        elif event == ButtonEvent(ButtonName.DOWN, ButtonEventType.SHORT_PRESS):
            if self.running:
                return
            self.offset = 0
            self.reference_tick = self.ticker.get_tick()