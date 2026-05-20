import time
import digitalio # type: ignore
import microcontroller

class ButtonName:
    BOTTOM = 0,
    UP = 1,
    DOWN = 2

class ButtonEventType:
    SHORT_PRESS = 0,
    HOLD_START = 1,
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
    """
    def __init__(self, name: ButtonName, pin: digitalio.DigitalInOut, pressed: bool, 
                 pressed_changed_at: float | None, pressed_stable_since: float | None):
        self.name = name
        self.pin = pin
        self.pressed = pressed
        self.pressed_changed_at = pressed_changed_at
        self.pressed_stable_since = pressed_stable_since
        self.hold_confirmed = False

class ButtonHandler:
    """
    Takes care of handling button events from the provided array of buttons.
    When an event is detected, the callback function is called and is passed
    a list of ButtonEvents which happened.
    """

    # stabilize pull ups globally

    DEBOUNCE_TIME = 0.05  # 50ms
    MAX_PRESS_TIME = 0.3  # Max time for short press
    MIN_HOLD_TIME = 0.5  # Min time for long press
    DIAG_LOG_TIME = 0.0  # Disable diagnostic logs

    def __init__(self, buttons: list[Button], callback):
        self.callback = callback #  would be Callable[[list[ButtonEvent]]]
        self.buttons = [] # map of buttonName -> ButtonState object

        # register buttons
        for b in buttons:
            btn_io = digitalio.DigitalInOut(b.pin)
            btn_io.direction = digitalio.Direction.INPUT
            btn_io.pull = digitalio.Pull.UP

            self.buttons.append(ButtonState(b.name, btn_io, False, time.monotonic(), time.monotonic()))

    def send_events(self, e: list[ButtonEvent]):
        """
        Calls the callback function and passed in a list of button
        events which were detected.
        """
        self.callback(e)

    def update(self):
        events = []
        current_time = time.monotonic()
        for b in self.buttons:
            last_state = b.pressed
            current_state = not b.pin.value

            if (current_state == last_state):
                if current_time - b.pressed_changed_at > self.DEBOUNCE_TIME:
                    b.pressed_stable_since = b.pressed_changed_at

            # pressed or released button, or debounce
            if (current_state != last_state):
                # button was released and was stable
                if not current_state and b.pressed_stable_since:
                    press_duration = current_time - b.pressed_stable_since
                    if press_duration < self.MAX_PRESS_TIME:
                        events.append(ButtonEvent(b.name, ButtonEventType.SHORT_PRESS))
                    elif press_duration > self.MIN_HOLD_TIME:
                        events.append(ButtonEvent(b.name, ButtonEventType.HOLD_END))
                b.pressed_changed_at = current_time
                b.pressed_stable_since = None
                b.pressed = current_state
                b.hold_confirmed = False
            else:
                if current_state and b.pressed_stable_since:
                    press_duration = current_time - b.pressed_stable_since
                    if press_duration > self.MIN_HOLD_TIME and not b.hold_confirmed:
                        events.append(ButtonEvent(b.name, ButtonEventType.HOLD_START))
                        b.hold_confirmed = True

        if len(events) > 0:
            print(events[0].button, events[0].event_type)
            self.send_events(events)
