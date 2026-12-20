"""
Timer and stopwatch from the setup page's Control section (fdvl_control), and the rule that
going back to the clock never stops either of them (also with the clock's own buttons).
"""
import pytest

from tests.conftest import DT, assert_alive, screen, settings


def boot(make_emu):
    emu = make_emu(settings=settings())
    emu.run(2)
    return emu


def cmd(emu, data, wait=0.2):
    emu.received_json()
    emu.send(data)
    emu.run(wait)
    replies = [r for r in emu.received_json() if r.get("command") == data["command"]]
    assert replies, "no reply to {}".format(data["command"])
    return replies[-1]


def status(emu):
    return cmd(emu, {"command": "status"})


def test_start_a_timer_from_the_page(make_emu):
    emu = boot(make_emu)
    r = cmd(emu, {"command": "timer", "action": "start", "seconds": 25 * 60})
    assert r["ok"] and r["screen"] == "timer" and r["timer"]["state"] == "running"
    assert screen(emu) == "TimerScreen"
    emu.run(3)
    st = status(emu)["timer"]
    assert st["state"] == "running" and 25 * 60 - 5 <= st["seconds"] <= 25 * 60 - 2
    assert emu.display.digits_str in ("2457", "2456", "2455")


def test_back_to_the_clock_keeps_the_timer_and_it_still_rings(make_emu):
    emu = boot(make_emu)
    cmd(emu, {"command": "timer", "action": "start", "seconds": 10})
    r = cmd(emu, {"command": "show", "screen": "clock"})
    assert r["screen"] == "clock" and r["timer"]["state"] == "running"
    t0 = emu.t
    emu.run(11)
    assert screen(emu) == "TimerScreen"  # takes the display when it runs out, as before
    assert emu.beeps(since=t0)
    assert status(emu)["timer"]["state"] == "finished"


def test_pause_resume_and_stop(make_emu):
    emu = boot(make_emu)
    cmd(emu, {"command": "timer", "action": "start", "seconds": 60})
    emu.run(5)
    r = cmd(emu, {"command": "timer", "action": "pause"})
    left = r["timer"]["seconds"]
    assert r["timer"]["state"] == "paused"
    shown = emu.display.digits_str
    emu.run(10)
    assert status(emu)["timer"] == {"state": "paused", "seconds": left}
    assert emu.display.digits_str == shown
    r = cmd(emu, {"command": "timer", "action": "resume"})
    assert r["timer"]["state"] == "running"
    emu.run(3)
    assert left - 4 <= status(emu)["timer"]["seconds"] <= left - 2
    r = cmd(emu, {"command": "timer", "action": "stop"})
    assert r["timer"]["state"] == "off" and r["screen"] == "clock"
    t0 = emu.t
    emu.run(70)
    assert not emu.beeps(since=t0)
    assert_alive(emu)


def test_a_paused_timer_never_rings(make_emu):
    emu = boot(make_emu)
    cmd(emu, {"command": "timer", "action": "start", "seconds": 5})
    cmd(emu, {"command": "timer", "action": "pause"})
    cmd(emu, {"command": "show", "screen": "clock"})
    t0 = emu.t
    emu.run(20)
    assert not emu.beeps(since=t0) and screen(emu) == "ClockScreen"


def test_stopwatch_from_the_page_keeps_running_behind_the_clock(make_emu):
    emu = boot(make_emu)
    assert status(emu)["stopwatch"]["state"] == "off"
    r = cmd(emu, {"command": "stopwatch", "action": "start"})
    assert r["screen"] == "stopwatch" and r["stopwatch"]["state"] == "running"
    cmd(emu, {"command": "show", "screen": "clock"})
    emu.run(10)
    sw = status(emu)["stopwatch"]
    assert sw["state"] == "running" and 9 <= sw["seconds"] <= 11
    r = cmd(emu, {"command": "stopwatch", "action": "stop"})
    stopped = r["stopwatch"]["seconds"]
    emu.run(5)
    assert status(emu)["stopwatch"] == {"state": "stopped", "seconds": stopped}
    r = cmd(emu, {"command": "stopwatch", "action": "reset"})
    assert r["stopwatch"] == {"state": "stopped", "seconds": 0}
    assert emu.display.digits_str == "0000"


def test_the_clock_buttons_keep_the_stopwatch_too(make_emu):
    emu = boot(make_emu)
    emu.press("DOWN")       # stopwatch: the first visit starts it from 0
    emu.run(5)
    emu.press("BOTTOM")     # back to the clock
    emu.run(5)
    assert screen(emu) == "ClockScreen"
    emu.press("DOWN")       # back to the stopwatch: still running, not reset
    emu.run(0.3)
    assert screen(emu) == "StopwatchScreen"
    assert 9 <= int(emu.display.digits_str[2:]) <= 11


@pytest.mark.parametrize("data", [
    {"command": "timer", "action": "start", "seconds": 0},
    {"command": "timer", "action": "start", "seconds": "25"},
    {"command": "timer", "action": "start", "seconds": 100 * 3600},
    {"command": "timer", "action": "explode"},
    {"command": "stopwatch", "action": "lap"},
    {"command": "show", "screen": "menu"},
    {"command": "show", "screen": "timer"},   # no timer set
])
def test_bad_requests_are_refused_and_change_nothing(make_emu, data):
    emu = boot(make_emu)
    r = cmd(emu, data)
    assert not r["ok"] and r["error"]
    assert screen(emu) == "ClockScreen"
    assert_alive(emu)


def test_preview_settings_changes_brightness_without_saving(make_emu):
    emu = make_emu(settings=settings(auto_brightness=True))
    emu.set_light(52000)  # a dim room: automatic brightness is low
    emu.run(20)
    before = emu.display.brightness
    stored = emu.stored_settings()
    r = cmd(emu, {"command": "preview_settings", "brightness_offset": 2})
    assert r["ok"]
    emu.run(1)    # at once, not smoothed
    brighter = emu.display.brightness
    assert brighter > before * 2.5
    assert emu.stored_settings() == stored           # nothing saved
    assert cmd(emu, {"command": "preview_settings", "end": True})["ok"]
    emu.run(1)
    assert emu.display.brightness == pytest.approx(before, rel=0.1)
    r = cmd(emu, {"command": "preview_settings", "brightness_offset": 99})
    assert not r["ok"]


def test_temp_fahrenheit_is_kept(make_emu):
    from tests.test_settings import get_settings
    emu = boot(make_emu)
    s = get_settings(emu)
    assert s["temp_fahrenheit"] is False
    s.update(command="set_settings", temp_fahrenheit=True)
    emu.send(s)
    emu.run(0.5)
    assert get_settings(emu)["temp_fahrenheit"] is True
    assert emu.stored_settings()["temp_fahrenheit"] is True


def test_show_text_lease(make_emu):
    """show_text shows 4 characters (letters too) instead of the clock, and goes back by itself."""
    emu = make_emu(rtc_time=DT(2026, 1, 10, 12, 0, 0))
    emu.run(2)
    r = cmd(emu, {"command": "show_text", "text": "21°C", "color": "0,0,255", "seconds": 3})
    assert r["ok"], r
    emu.run(0.5)
    st = status(emu)
    assert st["display"]["mode"] == "text" and st["display"]["text"] == "21 °C"
    assert st["display"]["color"] == [0, 0, 255]
    assert cmd(emu, {"command": "show_text", "text": "17:12"})["ok"]
    emu.run(0.5)
    assert status(emu)["display"]["text"] == "17:12"
    emu.run(6)
    assert status(emu)["display"]["mode"] == "numbers"           # lease over: the clock again
    assert not cmd(emu, {"command": "show_text", "text": "toolong"})["ok"]
    cmd(emu, {"command": "show_text", "text": "PILL", "seconds": 60})
    emu.run(0.5)
    cmd(emu, {"command": "show_text", "text": None})
    emu.run(0.5)
    assert status(emu)["display"]["mode"] == "numbers"


def _pm_dots(emu, seconds=6):
    """pm_dot of the display, sampled every 0.5 s."""
    seen = []
    for _ in range(seconds * 2):
        emu.run(0.5)
        seen.append(status(emu)["display"]["pm_dot"])
    return seen


def test_running_timer_in_hours_blinks_the_pm_dot(make_emu):
    """2026-12-20: in h:mm nothing changes for a minute; the PM dot blinks while it runs."""
    emu = boot(make_emu)
    cmd(emu, {"command": "timer", "action": "start", "seconds": 2 * 3600})
    seen = _pm_dots(emu)
    assert True in seen and False in seen                     # blinks
    assert status(emu)["display"]["text"][2] == ":"           # the colon stays steady
    cmd(emu, {"command": "timer", "action": "pause"})
    assert not any(_pm_dots(emu, 3))                          # paused: dark
    cmd(emu, {"command": "timer", "action": "start", "seconds": 25 * 60})
    assert not any(_pm_dots(emu, 3))                          # mm:ss: the seconds show it


def test_running_stopwatch_past_an_hour_blinks_the_pm_dot(make_emu):
    emu = boot(make_emu)
    cmd(emu, {"command": "stopwatch", "action": "start"})
    assert not any(_pm_dots(emu, 3))                          # mm:ss
    for _ in range(4):
        emu.run(900)                                          # past 1 h, in steps (FirmwareHang guard)
    seen = _pm_dots(emu)
    assert True in seen and False in seen
    cmd(emu, {"command": "stopwatch", "action": "stop"})
    assert not any(_pm_dots(emu, 3))


def test_clock_never_lights_the_pm_dot(make_emu):
    emu = boot(make_emu)
    assert not any(_pm_dots(emu, 3))


@pytest.mark.parametrize("start_sec", [0, 1, 37])
def test_colon_and_pm_dot_blink_with_the_rtc_seconds(make_emu, start_sec):
    """2026-12-20: two clocks blinked in opposite phases (the colon of one, the timer dot of the other).
    Now every blink is "on" during the RTC's even seconds, whenever the clock started."""
    emu = make_emu(rtc_time=DT(2026, 1, 10, 12, 0, start_sec), settings=settings(dots_always_on=False))
    emu.run(2.3)
    for _ in range(8):
        emu.run(0.5)
        st = status(emu)
        sec = int(st["time"][-2:])
        if st["since_tick_ms"] < 150:
            continue                                          # right at the edge: either is fine
        assert (st["display"]["text"][2] == ":") == (sec % 2 == 0), (st["time"], st["display"]["text"])
    cmd(emu, {"command": "timer", "action": "start", "seconds": 2 * 3600})
    for _ in range(8):
        emu.run(0.5)
        st = status(emu)
        sec = int(st["time"][-2:])
        if st["since_tick_ms"] < 150:
            continue
        assert st["display"]["pm_dot"] == (sec % 2 == 0), (st["time"], st["display"])
