# fdvl_chime.py
"""
Optional quiet beeps (feature 24), both off by default:
- wake: when the wake-up bar is full (= at the wake time), a short rising chime ("time to get up");
- bedtime: when the bedtime bar starts, a short falling chime ("the sleeping hour starts soon").

A chime sounds only when the clock runs from the minute before into that minute: not after a
restart, not when the time is set or synced into it, and only while its bar is switched on.
So each sounds at most once a day.
"""

# (frequency in Hz or 0 for a pause, ms). Far from the piezo's resonance (~2300 Hz) and at a low duty it is soft.
WAKE_NOTES = ((1568, 140), (0, 90), (2093, 220))      # G6 -> C7, rising
BEDTIME_NOTES = ((2093, 140), (0, 90), (1568, 220))   # C7 -> G6, falling

# chime_volume 1-10 -> PWM duty (the piezo is loudest at 0.5; its loudness grows roughly with the duty)
VOLUME_DUTY = (0.004, 0.008, 0.015, 0.025, 0.04, 0.07, 0.11, 0.18, 0.3, 0.5)


def duty_for(volume):
    v = int(volume)
    return VOLUME_DUTY[max(1, min(10, v)) - 1]


class Chimes:
    def __init__(self, buzzer, display):
        self.buzzer = buzzer
        self.display = display    # its WAKE_* / BEDTIME_* / NIGHT_COLOR_* values are the bar settings
        self.wake_on = False
        self.bedtime_on = False
        self.volume = 3
        self.last_minute = None   # local minute of the day seen last
        self.played = []          # (minute of the day, "wake"/"bedtime") for tests and the log

    def apply(self, settings):
        self.wake_on = settings.chime_wake
        self.bedtime_on = settings.chime_bedtime
        self.volume = settings.chime_volume

    def play(self, which, volume=None):
        self.buzzer.play(WAKE_NOTES if which == "wake" else BEDTIME_NOTES,
                         duty_for(self.volume if volume is None else volume))

    def bedtime_minute(self):
        d = self.display
        start = d.NIGHT_COLOR_HOURS_START * 60 + d.NIGHT_COLOR_MINUTES_START
        end = d.NIGHT_COLOR_HOURS_END * 60 + d.NIGHT_COLOR_MINUTES_END
        if start == end:
            return None  # no night window, so no bedtime bar
        return (start - d.BEDTIME_WINDOW_MINUTES) % 1440

    def update(self, local_time):
        """Call often with the local time (an RTCTime or None)."""
        if local_time is None:
            return None
        m = local_time.hour * 60 + local_time.min
        last, self.last_minute = self.last_minute, m
        if last is None or m == last or (m - last) % 1440 != 1:
            return None  # first look after a start, same minute, or the time jumped
        d = self.display
        which = None
        if self.wake_on and d.WAKE_ENABLED and m == d.WAKE_MINUTE_OF_DAY:
            which = "wake"
        elif self.bedtime_on and d.BEDTIME_ENABLED and m == self.bedtime_minute():
            which = "bedtime"
        if which:
            self.play(which)
            self.played.append((m, which))
        return which
