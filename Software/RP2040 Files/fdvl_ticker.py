import digitalio
from fdvl_time import now_ms

try:
    import countio
except ImportError:  # not every CircuitPython build has it
    countio = None


class Ticker:
    """
    Counts the RTC's 1 Hz square wave (SQW on GPIO9). Its rising edge is the
    moment the RTC's seconds change. The timer and stopwatch use this count,
    and the clock display refreshes on it.

    The edges are counted in hardware (countio), so no second is lost when the
    main loop is busy (an overnight test of the old pin polling lost ~1 tick per
    25 min). If countio is not available, the pin is polled as before.
    """
    def __init__(self, pin):
        self.tick = 0
        # tick + phase is even when the RTC's second is even (set by the main loop from the RTC), so
        # every connected clock blinks its colon / dots together (their RTCs are set from one computer)
        self.phase = 0
        self.last_edge_ms = None  # now_ms() when a new tick was seen (for timing/drift checks)
        self.counter = None
        if countio is not None:
            try:
                self.counter = countio.Counter(pin, edge=countio.Edge.RISE, pull=digitalio.Pull.UP)
            except Exception as e:
                print("countio not usable, polling the 1 Hz pin:", e)
        if self.counter is None:
            self.swo = digitalio.DigitalInOut(pin)
            self.swo.direction = digitalio.Direction.INPUT
            self.swo.pull = digitalio.Pull.UP
            self.state = self.swo.value
        self._last_count = 0
        self._last_poll_ms = None

    def update(self):
        """Returns True if at least one new tick arrived since the last call."""
        if self.counter is not None:
            count = self.counter.count
            now = now_ms()
            last_poll, self._last_poll_ms = self._last_poll_ms, now
            if count == self._last_count:
                return False
            new = count - self._last_count
            self._last_count = count
            if new > 1 and last_poll is not None and now - last_poll < 500:
                # Two 1 Hz edges can't arrive within 0.5 s: this is the double pulse the RTC gives
                # when its time is written (measured: 2 ms apart). Count it once.
                new = 1
            self.tick += new
        else:
            value = self.swo.value
            new = not self.state and value
            self.state = value
            if not new:
                return False
            self.tick += 1
        self.last_edge_ms = now_ms()
        return True

    def get_tick(self):
        return self.tick

    def blink(self):
        """True during even seconds of the RTC: the "on" half of every 1 Hz blink."""
        return (self.tick + self.phase) % 2 == 0

    def sync_phase(self, rtc_sec):
        """Call with the RTC's second right after it changed (the tick that belongs to it)."""
        self.phase = (rtc_sec - self.tick) % 2
