import pwmio
import digitalio

from fdvl_time import now_ms

class Buzzer:
    """
    Class representing the buzzer.

    The alarm pattern (used by the timer) comes from the settings:
    'cycles' beeps of 'beep_duration' seconds, separated by 'stop_duration' seconds.
    """
    def __init__(self, pin: digitalio.DigitalInOut, frequency: int):
        self.pin = pin
        self.buzzer = pwmio.PWMOut(pin, frequency=frequency, duty_cycle=0)

        self.buzzing = False
        self.buzz_start = 0
        self.pattern_ms = []  # [on, off, on, off, ...] in milliseconds

        self.frequency = frequency
        self.test_until = None  # test tone (test_buzzer command): ms when it ends
        self.melody = None      # chime: [(frequency or 0 for a pause, ms), ...] (see play())
        self.melody_duty = 0
        self.melody_index = 0
        self.melody_note_end = 0

        self.alarm_beep_duration = 0.5
        self.alarm_stop_duration = 0.5
        self.alarm_cycles = 3
        self.quiet = None       # function: True while the timer alarm must stay silent (night mute)

    def set_frequency(self, frequency: int):
        self.buzzer.deinit()
        self.buzzer = pwmio.PWMOut(self.pin, frequency=frequency, duty_cycle=0)
        self.frequency = frequency
        self.buzzing = False

    def set_alarm_pattern(self, beep_duration: float, stop_duration: float, cycles: int):
        self.alarm_beep_duration = beep_duration
        self.alarm_stop_duration = stop_duration
        self.alarm_cycles = cycles

    def alarm(self):
        """Play the alarm pattern from the settings (not during the night with "mute at night" on: the
        display still blinks)."""
        if self.quiet is not None and self.quiet():
            return
        self.buzz(self.alarm_cycles, [self.alarm_beep_duration, self.alarm_stop_duration])

    def alarm_seconds(self):
        """How long the timer's overtime flashes: as long as the alarm pattern lasts (also when muted at
        night), in whole seconds and at least 2, so one bright and one dim second always show."""
        s = self.alarm_cycles * (self.alarm_beep_duration + self.alarm_stop_duration)
        return max(2, int(s) + (1 if s > int(s) else 0))

    MAX_TEST_MS = 5000

    def test_tone(self, frequency: int, duty: float, seconds: float):
        """One continuous tone for power measurements; ends by itself (at most 5 s)."""
        normal = self.frequency
        self.set_frequency(frequency)
        self.frequency = normal  # the normal frequency comes back when the test ends
        self.buzzer.duty_cycle = int(duty * 65535)
        self.test_until = now_ms() + min(int(seconds * 1000), self.MAX_TEST_MS)

    def stop_test(self):
        if self.test_until is not None:
            self.test_until = None
            self.set_frequency(self.frequency)

    def play(self, notes, duty):
        """A short melody, e.g. a quiet chime: notes = [(frequency or 0 for a pause, ms), ...], played at
        `duty` (0-0.5: the piezo is loudest at 0.5, much quieter at a few %). Ignored while the alarm or a test sounds."""
        if self.buzzing or self.test_until is not None or not notes:
            return
        self.melody = list(notes)
        self.melody_duty = int(max(0.0, min(0.5, duty)) * 65535)
        self.melody_index = -1
        self.melody_note_end = now_ms()
        self._next_note()

    def _next_note(self):
        self.melody_index += 1
        if self.melody_index >= len(self.melody):
            self.melody = None
            self.set_frequency(self.frequency)  # back to the alarm's frequency, silent
            return
        freq, ms = self.melody[self.melody_index]
        if freq:
            if freq != self.buzzer.frequency:
                normal = self.frequency
                self.set_frequency(freq)
                self.frequency = normal
            self.buzzer.duty_cycle = self.melody_duty
        else:
            self.buzzer.duty_cycle = 0
        self.melody_note_end += ms

    def update(self):
        if self.melody is not None:
            if now_ms() - self.melody_note_end >= 0:
                self._next_note()
            return
        if self.test_until is not None:
            if now_ms() - self.test_until >= 0:
                self.stop_test()
            return
        if not self.buzzing:
            return

        elapsed = now_ms() - self.buzz_start
        on = False
        for i, duration in enumerate(self.pattern_ms):
            if elapsed < duration:
                on = (i % 2 == 0)
                break
            elapsed -= duration
        else:
            # pattern finished
            self.buzzing = False

        self.buzzer.duty_cycle = 32768 if on else 0

    def buzz(self, buzzes: int, interval: list[float]):
        """
        Request a buzz with a specific amount of buzzes and the specified 
        interval in the form [sound_on_duration, sound_off_duration] (seconds)
        which will be repeated 'buzzes' amount of times
        """
        if self.buzzing or buzzes <= 0:
            return
        if self.melody is not None:  # the timer alarm wins over a chime
            self.melody = None
            self.set_frequency(self.frequency)

        self.buzz_start = now_ms()
        self.pattern_ms = [int(d * 1000) for d in interval] * buzzes
        self.buzzing = True
        self.update()
