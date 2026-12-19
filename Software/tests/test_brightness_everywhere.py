"""Brightness on every screen, in every light, with sensor noise and restarts (asked 2026-12-19:
"sometimes there is a problem with brightness"). Automatic brightness is the default.

Light levels are those logged on boards 1 and 2 (100 kOhm pull-up), data/twoclock_*.csv:
dark bedroom 62000-63300, lamp ~41000, daylight by the window ~36000.
"""
import random

import pytest

from .conftest import DT, settings
from .test_control import cmd
from .test_lightsensor_pullup import lightsensor

ROOMS = {"dark": 62600, "lamp": 41000, "day": 36000}


def target(raw):
    """What automatic brightness should settle at for a raw reading (100 kOhm pull-up)."""
    m = lightsensor()
    return m.auto_target(100 * raw / (65535 - raw))


def make(make_emu, raw, at=DT(2026, 12, 19, 10, 0, 0), **kw):
    kw.setdefault("hw_ldr_pullup_kohm", 100)
    kw.setdefault("keep_color_when_dim", False)
    kw.setdefault("auto_brightness", True)
    emu = make_emu(rtc_time=at, settings=settings(**kw), light=raw)
    emu.run(3)
    return emu


def b(emu):
    return emu.display.brightness


SCREENS = ["time", "calendar", "thermometer", "timer", "overtime", "stopwatch", "text", "night", "wake bar",
           "bedtime bar", "rainbow"]


def setup_screen(make_emu, raw, screen):
    if screen in ("calendar", "thermometer"):
        return make(make_emu, raw, idle_screen=screen)
    if screen == "night":   # 23:00 local = 22:00 standard time in the RTC
        return make(make_emu, raw, at=DT(2026, 12, 19, 22, 0, 0))
    if screen == "wake bar":
        return make(make_emu, raw, wake_enabled=True, wake_hour=11, wake_minute=10, wake_window_minutes=30)
    if screen == "bedtime bar":
        return make(make_emu, raw, at=DT(2026, 12, 19, 20, 40, 0), bedtime_enabled=True, bedtime_window_minutes=60)
    emu = make(make_emu, raw)
    if screen == "timer":
        cmd(emu, {"command": "timer", "action": "start", "seconds": 600})
    elif screen == "overtime":
        cmd(emu, {"command": "timer", "action": "start", "seconds": 2})
        emu.run(4)
    elif screen == "stopwatch":
        cmd(emu, {"command": "stopwatch", "action": "start"})
    elif screen == "text":
        cmd(emu, {"command": "show_text", "text": "Hi", "seconds": 30})
    elif screen == "rainbow":
        emu.hold("BOTTOM")
    return emu


@pytest.mark.parametrize("room", list(ROOMS))
@pytest.mark.parametrize("screen", SCREENS)
def test_every_screen_follows_the_room(make_emu, screen, room):
    """Same brightness for the same room on every screen: nothing jumps when the clock changes what it shows."""
    raw = ROOMS[room]
    emu = setup_screen(make_emu, raw, screen)
    seen = []
    for _ in range(4):           # over both phases of anything that blinks
        emu.run(0.5)
        seen.append(b(emu))
    for x in seen:
        assert x == pytest.approx(target(raw), rel=0.05), (screen, room, seen)


@pytest.mark.parametrize("room, center, spread", [("dark", 62600, 700), ("lamp", 41000, 1500)])
def test_sensor_noise_does_not_make_it_flicker(make_emu, room, center, spread):
    """The ADC reading jumps around (board 1 in the dark: 62015-63211 within minutes). The display must
    stay steady: no visible pumping (within 25 %), above all no short bright flashes."""
    emu = make(make_emu, center)
    rnd = random.Random(7)
    for i in range(1200):        # a new random reading every 0.1 s for 2 min
        emu.set_light(center + rnd.randint(-spread, spread), at=emu.t + i * 0.1)
    seen = []
    for _ in range(120):
        emu.run(1)
        seen.append(b(emu))
    assert max(seen) / min(seen) < 1.25, (room, min(seen), max(seen))
    assert max(seen) < target(center) * 1.3


def test_light_switched_on_and_off(make_emu):
    """Lamp on: bright within ~15 s. Lamp off: back to the dark level within ~2.5 min, with no overshoot."""
    emu = make(make_emu, ROOMS["dark"])
    dark, lamp = target(ROOMS["dark"]), target(ROOMS["lamp"])
    emu.set_light(ROOMS["lamp"])
    emu.run(15)
    assert b(emu) == pytest.approx(lamp, rel=0.05)
    emu.set_light(ROOMS["dark"])
    seen = []
    for _ in range(150):
        emu.run(1)
        seen.append(b(emu))
    assert all(x >= y for x, y in zip(seen, seen[1:]))      # only down, never up again
    assert seen[-1] == pytest.approx(dark, rel=0.1)


def test_restart_in_the_dark_starts_at_the_dark_level(make_emu):
    """A restart (update, power dip) in a dark bedroom must not flash bright."""
    emu = make(make_emu, ROOMS["dark"])
    emu.power_cycle()
    for _ in range(6):
        emu.run(0.5)
        assert b(emu) < target(ROOMS["dark"]) * 1.3


def test_automatic_is_the_default(make_emu):
    emu = make_emu(rtc_time=DT(2026, 12, 19, 10, 0, 0), light=ROOMS["dark"])
    emu.run(1)
    emu.received_json()
    emu.send({"command": "get_settings"})
    emu.run(0.3)
    got = [r for r in emu.received_json() if "settings" in r][-1]["settings"]
    assert got["auto_brightness"] is True


@pytest.mark.parametrize("raw, level", [(62600, "dark_brightness"), (36000, "dark_brightness"),
                                        (10000, "normal_brightness"), (3000, "bright_brightness")])
def test_fixed_levels_with_the_100k_pullup(make_emu, raw, level):
    """Fixed levels (automatic off): the thresholds follow the pull-up. They were set for daylight, so with
    the 100k pull-up a lamp-lit evening room (36000-41000) still counts as 'dark'."""
    s = settings()
    emu = make(make_emu, raw, auto_brightness=False)
    emu.run(3)
    assert b(emu) == pytest.approx(s[level])
