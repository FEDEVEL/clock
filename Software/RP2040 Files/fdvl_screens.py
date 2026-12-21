from fdvl_time import now_ms
from fdvl_buttons import ButtonEvent, ButtonName, ButtonEventType
from fdvl_display import Display
from fdvl_settings_manager import ColorSettings
from fdvl_rtc import RTC
from fdvl_ticker import Ticker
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
            self.display.show_idle(rtc_time)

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

    The setup page can also start (any time), pause, resume and stop it (see fdvl_control).
    Going back to the clock never stops it.
    """
    MAX_SECONDS = 99 * 3600
    NAME = "timer"  # reported by the "status" serial command

    def __init__(self, display: Display, ticker: Ticker, buzzer: Buzzer):
        super().__init__(display)
        self.ticker = ticker
        self.buzzer = buzzer

        self.reference_tick = None
        self.alarm_done = False
        self.paused = None  # seconds left while paused (None = not paused)

    def start(self, seconds):
        self.reference_tick = self.ticker.get_tick() + seconds
        self.paused = None
        self.alarm_done = False

    def pause(self):
        left = self.remaining()
        if self.paused is None and left is not None and left > 0:
            self.paused = left

    def resume(self):
        if self.paused is not None:
            self.reference_tick = self.ticker.get_tick() + self.paused
            self.paused = None

    def stop(self):
        self.reference_tick = None
        self.paused = None

    def remaining(self):
        if self.paused is not None:
            return self.paused
        if self.reference_tick is None:
            return None
        return self.reference_tick - self.ticker.get_tick()

    def state(self):
        """{"state": "off" | "running" | "paused" | "finished", "seconds": left (negative = since it ran out)}"""
        left = self.remaining()
        if left is None or left <= -600:
            return {"state": "off", "seconds": None}
        if self.paused is not None:
            return {"state": "paused", "seconds": left}
        return {"state": "running" if left > 0 else "finished", "seconds": left}

    def switch_to(self): 
        if (self.reference_tick and self.reference_tick - self.ticker.get_tick() <= -600):
            self.reference_tick = None

        if self.reference_tick == None:
            self.reference_tick = self.ticker.get_tick() + 5

    def render(self):
        timer_seconds = self.reference_tick - self.ticker.get_tick()

        if timer_seconds > 0:
            color = self.display.TIMER_POSITIVE_COLOR
        else:
            # While the alarm sounds, overtime blinks (bright / dim every second): it catches the eye
            # like the alarm. Then it stays steady (Robert, 2026-12-21: it flashed all night).
            color = self.display.TIMER_NEGATIVE_COLOR
            if -timer_seconds < self.buzzer.alarm_seconds() and not self.ticker.blink():  # bright in the "on" half, like every clock's colon
                color = ColorSettings(r=color.r // 4, g=color.g // 4, b=color.b // 4)
        self.display.show_seconds(timer_seconds, None, color, True,  # same brightness as the clock
                                  running=self.paused is None)

    def update(self) -> bool:
        if self.reference_tick is None:
            return False
        if self.paused is not None:  # the end moves along with the time: nothing counts down
            self.reference_tick = self.ticker.get_tick() + self.paused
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
            self._add(5)
        elif event == ButtonEvent(ButtonName.DOWN, ButtonEventType.SHORT_PRESS):
            self._add(60)
        elif event == ButtonEvent(ButtonName.BOTTOM, ButtonEventType.HOLD_START):
            self.start(5)

    def _add(self, seconds):
        if self.paused is not None:
            self.paused += seconds
        self.reference_tick += seconds

class StopwatchScreen(Screen):
    """
    Stopwatch screen.
    The first visit starts it from 0. After that it keeps its state: going back to the clock
    never stops or resets it.
    Pressing UP starts / stops the stopwatch.
    DOWN resets the stopwatch, but only if it's paused.
    """
    NAME = "stopwatch"  # reported by the "status" serial command

    def __init__(self, display: Display, ticker: Ticker):
        super().__init__(display)
        self.ticker = ticker
        self.reference_tick = 0
        self.offset = 0
        self.running = False
        self.started = False  # used since the start-up

    def switch_to(self):
        if not self.started:
            self.start()

    def seconds(self):
        if self.running:
            return self.offset + self.ticker.get_tick() - self.reference_tick
        return self.offset

    def start(self):
        if not self.running:
            self.reference_tick = self.ticker.get_tick()
            self.running = True
        self.started = True

    def stop(self):
        if self.running:
            self.offset += self.ticker.get_tick() - self.reference_tick
            self.running = False

    def reset(self):
        self.stop()
        self.offset = 0
        self.started = True

    def state(self):
        """{"state": "off" | "running" | "stopped", "seconds": shown time}"""
        if not self.started:
            return {"state": "off", "seconds": None}
        return {"state": "running" if self.running else "stopped", "seconds": self.seconds()}

    def render(self):
        self.display.show_seconds(self.seconds(), None, self.display.STOPWATCH_COLOR, True,  # same brightness as the clock
                                  running=self.running)
    
    def update(self):
        pass

    def handle_button_input(self, events):
        event = events[0]
        if event == ButtonEvent(ButtonName.UP, ButtonEventType.SHORT_PRESS):
            if self.running:
                self.stop()
            else:
                self.start()
        elif event == ButtonEvent(ButtonName.DOWN, ButtonEventType.SHORT_PRESS):
            if self.running:
                return
            self.reset()