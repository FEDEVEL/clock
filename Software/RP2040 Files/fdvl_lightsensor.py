import analogio # type: ignore

class BrightnessMode:
    """
    How bright is the display supposed to be. The actual brightness is set 
    in fdvl_display.py based on the user settings.
    """
    OFF = 0,
    DARK = 1,
    NORMAL = 2,
    BRIGHT = 3

class LightSensor:
    def __init__(self, adc_pin, light_sensor_bright_threshold, light_sensor_dark_threshold):
        self.adc = analogio.AnalogIn(adc_pin)

        # The lower the numbers, the brighter the area
        self.levels = [BrightnessMode.BRIGHT, BrightnessMode.NORMAL, BrightnessMode.DARK]
        self.thresholds = [light_sensor_bright_threshold, light_sensor_dark_threshold]

        self.current_index = len(self.thresholds) // 2

        self.margin = 1000 # Hysteresis margin

    def update_thresholds(self, bright, dark) -> None:
        self.thresholds = [bright, dark]

    def get_brightness(self) -> BrightnessMode:
        """
        Get the appropriate brightness mode of the display
        under the light conditions picked up by the sensor.
        """
        value = self.adc.value

        # Going towards lower values, higher brightness
        if self.current_index > 0:
            boundary = self.thresholds[self.current_index - 1]
            # Change state if stepping under margin
            if value < boundary - self.margin:
                self.current_index -= 1

        # Going towards higher values, lower brightness
        if self.current_index < len(self.levels) - 1:
            boundary = self.thresholds[self.current_index]
            # Change state if stepping over margin
            if value > boundary + self.margin:
                self.current_index += 1

        return self.levels[self.current_index]