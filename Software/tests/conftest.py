"""
Shared helpers for the emulator-based tests.

Run from the Software folder:   python -m pytest
"""

import datetime

import pytest

from emulator import Emulator

DT = datetime.datetime


@pytest.fixture
def make_emu():
    """Create emulators that are closed automatically at the end of the test."""
    created = []

    def factory(*args, **kwargs):
        emu = Emulator(*args, **kwargs)
        created.append(emu)
        return emu

    yield factory
    for emu in created:
        emu.close()


def screen(emu):
    """Name of the screen in focus: ClockScreen, TimerScreen or StopwatchScreen."""
    return type(emu.fw("screen_handler").current_screen).__name__


def assert_alive(emu):
    """The firmware has not crashed and is still refreshing the display."""
    assert not emu.crashes, "firmware crashed:\n" + emu.crashes[-1][1]
    age = emu.last_refresh_age()
    assert age is not None and age < 0.25, "display not refreshed for {}s".format(age)


def settings(**overrides):
    """A complete settings dict (as the setup web page would save it) with overrides."""
    base = {
        "buzzer_frequency": 2300, "buzzer_beep_duration": 0.1, "buzzer_stop_duration": 0.2,
        "buzzer_max_cycles": 3,
        "auto_brightness": False,  # most tests check the fixed levels; the default is on (test_brightness_everywhere)
        "light_sensor_bright_threshold": 30000, "light_sensor_dark_threshold": 49000,
        "bright_brightness": 0.1, "normal_brightness": 0.05, "dark_brightness": 0.02, "off_brightness": 0.01,
        "display_default_color": "50,100,25", "display_positive_color": "0,255,0",
        "display_negative_color": "255,0,0", "display_stopwatch_color": "0,0,255",
        "display_night_color": "255,0,0",
        "night_color_hours_start": 22, "night_color_minutes_start": 0,
        "night_color_hours_end": 5, "night_color_minutes_end": 0,
        "dots_always_on": True, "dst_mode": -1,
        "hour_leading_zero": True,  # older tests read "05:30"; the default (" 5:30") is tested in test_leading_zero.py
    }
    base.update(overrides)
    return base
