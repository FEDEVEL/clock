import time
import pwmio
import digitalio

class Buzzer:
    """
    Class representing the buzzer
    """
    def __init__(self, pin: digitalio.DigitalInOut, frequency: int):
        self.pin = pin
        self.buzzer = pwmio.PWMOut(pin, frequency=frequency, duty_cycle=0)

        self.buzzing = False
        self.buzz_start = None
        self.buzzes = 0
        self.goal_buzzes = 0
        self.interval = None

    def set_frequency(self, frequency: int):
        self.buzzer.deinit()
        self.buzzer = pwmio.PWMOut(self.pin, frequency=frequency, duty_cycle=0)

    def update(self):
        if not self.buzzing: return

        multiplied_interval = self.interval * self.goal_buzzes
        accumulator = 0
        iterator = 0
        buzz_on = False
        while accumulator <= time.monotonic() - self.buzz_start and iterator < len(multiplied_interval):
            accumulator += multiplied_interval[iterator]
            iterator += 1
            buzz_on = not buzz_on

        if iterator >= len(multiplied_interval):
            self.buzzing = False
            self.buzzer.duty_cycle = 0
            return

        if buzz_on:
            self.buzzer.duty_cycle = 32768
        else: 
            self.buzzer.duty_cycle = 0
        

    def buzz(self, buzzes: int, interval: list[float]):
        """
        Request a buzz with a specific amount of buzzes and the specified 
        interval in the form [sound_on_duration, sound_off_duration]
        which will be repeated 'buzzes' amount of times
        """
        if self.buzzing:
            return
        
        self.buzz_start = time.monotonic()
        self.buzzes = 0
        self.goal_buzzes = buzzes
        self.interval = interval
        self.buzzing = True