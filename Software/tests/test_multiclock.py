"""Several clocks on one PC: name, idle screen (time / calendar / thermometer / off) and feature list."""
import pytest

from tests.conftest import DT, settings


def cmd(emu, data, wait=0.3):
    emu.received_json()
    emu.send(data)
    emu.run(wait)
    return [r for r in emu.received_json() if r.get("command") == data.get("command") or "settings" in r][-1]


def shown(emu):
    return cmd(emu, {"command": "status"})["display"]


def test_idle_screens(make_emu):
    # Saturday 19 Dec 2026, 10:00 local (RTC holds standard time; the default time zone is UTC+1 here)
    emu = make_emu(rtc_time=DT(2026, 12, 19, 10, 0, 0), settings=settings(idle_screen="calendar"))
    emu.run(3)
    assert shown(emu)["text"] == "19 d6"
    assert cmd(emu, dict(settings(idle_screen="off"), command="set_settings"))["ok"]
    emu.run(1)
    d = shown(emu)
    assert d["mode"] == "off" and d["text"] == ""
    assert cmd(emu, dict(settings(idle_screen="thermometer"), command="set_settings"))["ok"]
    emu.run(1)
    assert shown(emu)["text"][2:] in (" °C",) or shown(emu)["text"] == "-- °C"
    assert cmd(emu, dict(settings(idle_screen="time"), command="set_settings"))["ok"]
    emu.run(1)
    assert shown(emu)["mode"] == "numbers"


def test_a_running_timer_shows_on_an_off_clock(make_emu):
    emu = make_emu(rtc_time=DT(2026, 12, 19, 10, 0, 0), settings=settings(idle_screen="off", clock_features=["timer"]))
    emu.run(2)
    assert shown(emu)["mode"] == "off"
    assert cmd(emu, {"command": "timer", "action": "start", "seconds": 90})["ok"]
    emu.run(1)
    d = shown(emu)
    assert d["mode"] == "numbers" and d["text"].startswith("01:2")
    cmd(emu, {"command": "show", "screen": "clock"})
    emu.run(1)
    assert shown(emu)["mode"] == "off"


def test_settings_are_checked(make_emu):
    emu = make_emu(rtc_time=DT(2026, 12, 19, 10, 0, 0))
    emu.run(2)
    for bad in ({"idle_screen": "disco"}, {"clock_features": ["timer", "alarm"]}, {"clock_name": "x" * 21},
                {"clock_features": "timer"}):
        r = cmd(emu, dict(settings(**bad), command="set_settings"))
        assert not r["ok"], bad
    r = cmd(emu, dict(settings(clock_name="Kitchen", clock_features=["stopwatch", "timer"]), command="set_settings"))
    assert r["ok"]
    got = cmd(emu, {"command": "get_settings"})["settings"]
    assert got["clock_name"] == "Kitchen" and got["clock_features"] == ["timer", "stopwatch"]


def test_iso_weekday():
    import importlib.util, os, sys, types
    sys.modules.setdefault("neopixel", types.SimpleNamespace(NeoPixel=None))
    from datetime import date
    src = open(os.path.join(os.path.dirname(__file__), "..", "RP2040 Files", "fdvl_display.py")).read()
    ns = {}
    exec(src[src.index("def iso_weekday"):], ns)
    for d in (date(2026, 12, 19), date(2000, 2, 29), date(2027, 1, 4), date(2028, 3, 1), date(2026, 12, 20)):
        assert ns["iso_weekday"](d.year, d.month, d.day) == d.isoweekday(), d


def test_time_zone_choice_is_kept(make_emu):
    """The page's time zone choice for this clock ("" = the computer's) is stored on the clock."""
    from .test_alarms import ask
    emu = make_emu(rtc_time=DT(2026, 12, 19, 12, 0, 0), settings=settings())
    emu.run(1)
    assert ask(emu, {"command": "get_settings"}, "settings")["settings"]["time_zone"] == ""
    assert ask(emu, {"command": "set_settings", "time_zone": "Asia/Shanghai"}, "ok")["ok"] is True
    emu.power_cycle()
    emu.run(2)
    assert ask(emu, {"command": "get_settings"}, "settings")["settings"]["time_zone"] == "Asia/Shanghai"
    assert ask(emu, {"command": "set_settings", "time_zone": "x" * 41}, "ok")["ok"] is False


RING = [(2, 0), (3, 0), (3, 1), (3, 2), (3, 3), (2, 3), (2, 4)]   # Monday-Sunday: (digit, segment a-f)
OFFSETS = [3, 4, 6, 0, 1, 2, 5]


@pytest.mark.parametrize("raw, level", [(36000, None), (62600, None), (62600, 0.001)])
def test_week_ring(make_emu, raw, level):
    """One segment per day: today brightest, the others dim but never dark, the eighth dark (2026-12-23)."""
    extra = {} if level is None else dict(auto_brightness=False, bright_brightness=level, normal_brightness=level, dark_brightness=level)
    for mday in range(14, 21):                                 # Monday 14 - Sunday 20 December 2026
        emu = make_emu(rtc_time=DT(2026, 12, mday, 10, 0, 0), light=raw,
                       settings=settings(**dict(dict(idle_screen="calendar", calendar_weekday="ring", hw_ldr_pullup_kohm=100,
                                         auto_brightness=True, display_default_color="255,103,10",
                                         display_stopwatch_color="0,40,255"), **extra)))
        emu.run(2)
        day = mday - 14
        assert shown(emu)["text"] == "%d o%d" % (mday, day + 1)
        k = int(emu.display.brightness * 256)
        px = [tuple(c * k // 256 for c in p) for p in emu.fw("display").pixels1]   # what the LEDs really show
        levels = [max(px[7 * n + OFFSETS[i]]) for n, i in RING]
        assert all(0 < v < levels[day] for d, v in enumerate(levels) if d != day), (mday, levels)
        assert px[7 * 2 + OFFSETS[5]] == (0, 0, 0)              # the start mark
        assert all(px[7 * n + OFFSETS[6]] == (0, 0, 0) for n in (2, 3))
        for d, (n, i) in enumerate(RING):
            r, g, b = px[7 * n + OFFSETS[i]]
            assert (b > r) == (d > 4)                           # the weekend in its own color


def test_week_ring_at_night_has_no_blue(make_emu):
    emu = make_emu(rtc_time=DT(2026, 12, 19, 22, 0, 0), light=62600,   # 23:00, night color
                   settings=settings(idle_screen="calendar", calendar_weekday="ring", display_stopwatch_color="0,40,255"))
    emu.run(2)
    assert all(p[2] == 0 for p in emu.fw("display").pixels1)
    assert cmd(emu, dict(settings(calendar_weekday="disco"), command="set_settings"))["ok"] is False
