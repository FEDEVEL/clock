import digitalio # type: ignore
import microcontroller

from fdvl_time import now_ms

class ButtonName:
    BOTTOM = 0
    UP = 1
    DOWN = 2

class ButtonEventType:
    SHORT_PRESS = 0
    HOLD_START = 1
    HOLD_END = 2

class Button:
    """
    Object which is passed into the constructor of the ButtonHandler.
    Contains the ButtonName and pin on which the button is.
    """
    def __init__(self, name: ButtonName, pin: microcontroller.Pin):
        self.name = name
        self.pin = pin

class ButtonEvent:
    """
    Event returned to the callback function specified in the ButtonHandler 
    when an event is detected.
    """
    def __init__(self, button: ButtonName, event_type: ButtonEventType):
        self.button = button
        self.event_type = event_type
        
    # dataclass needs custom equality check
    def __eq__(self, other):
        return self.button == other.button and self.event_type == other.event_type
    
    # and hash capabilities since it's used in dicts
    def __key(self):
        return (self.button, self.event_type)

    def __hash__(self):
        return hash(self.__key())

class ButtonState:
    """
    Internal button representation used by the ButtonHandler.
    Times are integer milliseconds from fdvl_time.now_ms().
    """
    def __init__(self, name: ButtonName, pin: digitalio.DigitalInOut, pressed: bool,
                 pressed_changed_at: int, pressed_stable_since):
        self.name = name
        self.pin = pin
        self.pressed = pressed
        self.pressed_changed_at = pressed_changed_at
        self.pressed_stable_since = pressed_stable_since
        self.hold_confirmed = False
        # Simulated press (serial "button" command): held down until virtual_until (ms),
        # or until released if virtual_until is None.
        self.virtual_down = False
        self.virtual_until = None

class ButtonHandler:
    """
    Takes care of handling button events from the provided array of buttons.
    When an event is detected, the callback function is called and is passed
    a list of ButtonEvents which happened.
    """

    DEBOUNCE_MS = 50
    MAX_PRESS_MS = 300  # Max time for short press
    MIN_HOLD_MS = 500  # Min time for long press

    def __init__(self, buttons: list[Button], callback):
        self.callback = callback #  would be Callable[[list[ButtonEvent]]]
        self.buttons = [] # list of ButtonState objects

        # register buttons
        now = now_ms()
        for b in buttons:
            btn_io = digitalio.DigitalInOut(b.pin)
            btn_io.direction = digitalio.Direction.INPUT
            btn_io.pull = digitalio.Pull.UP

            self.buttons.append(ButtonState(b.name, btn_io, False, now, now))

    NAMES = {"BOTTOM": ButtonName.BOTTOM, "UP": ButtonName.UP, "DOWN": ButtonName.DOWN}

    def simulate(self, name: str, action: str, ms=None):
        """
        Press a button from software, for remote testing. It goes through the same
        debounce/short press/hold logic as a real press.
        action: "press" (down for ms, default 100), "hold" (down for ms, default 1000),
        "down" (until "up"), "up".
        """
        button = self.NAMES.get(str(name).upper())
        state = None
        for b in self.buttons:
            if b.name == button:
                state = b
        if state is None:
            raise ValueError("unknown button {}".format(name))
        now = now_ms()
        if action in ("press", "hold"):
            duration = int(ms) if ms is not None else (100 if action == "press" else 1000)
            if not 0 < duration <= 60000:
                raise ValueError("ms out of range")
            state.virtual_down = True
            state.virtual_until = now + duration
        elif action == "down":
            state.virtual_down = True
            state.virtual_until = None
        elif action == "up":
            state.virtual_down = False
            state.virtual_until = None
        else:
            raise ValueError("unknown action {}".format(action))

    def send_events(self, e: list[ButtonEvent]):
        """
        Calls the callback function and passed in a list of button
        events which were detected.
        """
        self.callback(e)

    def update(self):
        events = []
        current_time = now_ms()
        for b in self.buttons:
            last_state = b.pressed
            if b.virtual_until is not None and current_time >= b.virtual_until:
                b.virtual_down = False
                b.virtual_until = None
            current_state = (not b.pin.value) or b.virtual_down

            if (current_state == last_state):
                if current_time - b.pressed_changed_at > self.DEBOUNCE_MS:
                    b.pressed_stable_since = b.pressed_changed_at

            # pressed or released button, or debounce
            if (current_state != last_state):
                # button was released and was stable
                if not current_state and b.pressed_stable_since is not None:
                    press_duration = current_time - b.pressed_stable_since
                    if press_duration < self.MAX_PRESS_MS:
                        events.append(ButtonEvent(b.name, ButtonEventType.SHORT_PRESS))
                    elif press_duration > self.MIN_HOLD_MS:
                        events.append(ButtonEvent(b.name, ButtonEventType.HOLD_END))
                b.pressed_changed_at = current_time
                b.pressed_stable_since = None
                b.pressed = current_state
                b.hold_confirmed = False
            else:
                if current_state and b.pressed_stable_since is not None:
                    press_duration = current_time - b.pressed_stable_since
                    if press_duration > self.MIN_HOLD_MS and not b.hold_confirmed:
                        events.append(ButtonEvent(b.name, ButtonEventType.HOLD_START))
                        b.hold_confirmed = True

        if len(events) > 0:
            for e in events:
                print("button", e.button, "event", e.event_type)
            self.send_events(events)
