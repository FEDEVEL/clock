import digitalio

class Ticker:
    """
    Basic ticker connected to the 1HZ clock.
    Keeps track of it's current tick (seconds
    since initialization).
    """
    def __init__(self, pin: digitalio.DigitalInOut):
        # Initialize SWO (CLK_1HZ)
        self.swo = digitalio.DigitalInOut(pin)  # SWO on GPIO9
        self.swo.direction = digitalio.Direction.INPUT
        self.swo.pull = digitalio.Pull.UP
        self.tick = 0
        self.state = self.swo.value

    def update(self):
        if not self.state and self.state != self.swo.value:
            self.tick += 1
        self.state = self.swo.value

    def get_tick(self):
        return self.tick