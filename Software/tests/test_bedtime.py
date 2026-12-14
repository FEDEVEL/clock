"""Bedtime: the lit segments fill with the night color during the window before the night starts."""
import pytest

from .conftest import DT, assert_alive, settings
from .test_wake import filled_order

DAY = (50, 100, 25)
NIGHT = (255, 0, 0)


def bed_settings(**kw):
    kw.setdefault("bedtime_enabled", True)
    kw.setdefault("night_color_hours_start", 22)
    kw.setdefault("night_color_minutes_start", 30)
    kw.setdefault("night_color_hours_end", 7)
    return settings(display_night_color="255,0,0", **kw)


def run_at(make_emu, h, m, s=0, **kw):
    emu = make_emu(rtc_time=DT(2026, 1, 10, h, m, s), settings=bed_settings(**kw))
    emu.run(0.6)
    return emu


def test_off_by_default(make_emu):
    emu = make_emu(rtc_time=DT(2026, 1, 10, 22, 0),
                   settings=bed_settings(bedtime_enabled=False))
    emu.run(0.6)
    assert emu.display.color == DAY
    assert emu.fw("display").shown()["mode"] == "numbers"


@pytest.mark.parametrize("h, m, expected", [
    (21, 29, None),     # before the window: day color
    (21, 30, 0),        # window starts: nothing filled yet
    (22, 0, 0.5),
    (22, 15, 0.75),
    (22, 30, None),     # night has started: plain night color
    (23, 0, None),
])
def test_progress_over_the_hour(make_emu, h, m, expected):
    emu = run_at(make_emu, h, m)
    shown = emu.fw("display").shown()
    if expected is None:
        assert shown["wake"] is None
        assert emu.display.color == (NIGHT if (h, m) >= (22, 30) else DAY)
    else:
        assert shown["mode"] == "bedtime"
        filled, lit = shown["wake"]
        assert filled == int(expected * lit)
        colors = filled_order(emu.display)
        assert colors == [NIGHT] * filled + [DAY] * (lit - filled)
    assert_alive(emu)


def test_colon_joins_once_the_hours_are_full(make_emu):
    emu = run_at(make_emu, 22, 15, dots_always_on=True)   # "22:15": 5+5 hour segments, 2+5 minute segments = 17, 75 % = 12
    assert emu.fw("display").shown()["wake"] == [12, 17]
    assert emu.display.dots_raw[0] == NIGHT and emu.display.dots_raw[1] == NIGHT


def test_no_night_window_means_no_bedtime(make_emu):
    emu = run_at(make_emu, 22, 0, night_color_hours_start=0, night_color_minutes_start=0,
                 night_color_hours_end=0)
    assert emu.fw("display").shown()["mode"] == "numbers"


def test_window_length(make_emu):
    emu = run_at(make_emu, 22, 0, bedtime_window_minutes=20)   # bar would start 22:10
    assert emu.fw("display").shown()["mode"] == "numbers"
    emu = run_at(make_emu, 22, 20, bedtime_window_minutes=20)
    assert emu.fw("display").shown()["wake"][0] > 0


def test_daughter_day(make_emu):
    """Wake-up bar 6-7, bedtime bar 21:30-22:30, night 22:30-7:00."""
    kw = dict(wake_enabled=True, wake_hour=7, wake_minute=0, wake_window_minutes=60,
              wake_color="0,255,0")
    assert run_at(make_emu, 5, 59, **kw).display.color == NIGHT
    assert run_at(make_emu, 6, 30, **kw).fw("display").shown()["mode"] == "wake"
    assert run_at(make_emu, 7, 10, **kw).display.color == (0, 255, 0)   # held after 7:00
    assert run_at(make_emu, 12, 0, **kw).display.color == DAY
    assert run_at(make_emu, 21, 45, **kw).fw("display").shown()["mode"] == "bedtime"
    assert run_at(make_emu, 22, 30, **kw).display.color == NIGHT


def test_setting_round_trip(make_emu):
    emu = run_at(make_emu, 12, 0, bedtime_window_minutes=45)
    emu.received_json()
    emu.send({"command": "get_settings"})
    emu.run(0.3)
    got = [r for r in emu.received_json() if "settings" in r][-1]["settings"]
    assert got["bedtime_enabled"] is True and got["bedtime_window_minutes"] == 45
