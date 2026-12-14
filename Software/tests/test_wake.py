"""Wake-up progress: the lit segments fill with the wake color during the hour before the wake time."""
import pytest

from .conftest import DT, assert_alive, settings

SLEEP = (255, 0, 0)
WAKE = (0, 255, 0)
ORDER = "feagdbc"  # fill order inside a digit: left column, middle, right column


def wake_settings(**kw):
    kw.setdefault("wake_enabled", True)
    return settings(display_night_color="255,0,0", wake_color="0,255,0", **kw)


def filled_order(display):
    """Colors of the lit segments in fill order (digit by digit)."""
    out = []
    for lit in display.segments:
        out += [lit[s] for s in ORDER if s in lit]
    return out


def run_at(make_emu, h, m, s=0, **kw):
    emu = make_emu(rtc_time=DT(2026, 1, 10, h, m, s), settings=wake_settings(**kw))
    emu.run(0.6)
    return emu


def test_off_by_default(make_emu):
    emu = make_emu(rtc_time=DT(2026, 1, 10, 5, 30), settings=settings(display_night_color="255,0,0"))
    emu.run(0.6)
    assert emu.display.color == (50, 100, 25)  # after the night window (22-5): default color


def test_half_way_is_half_filled_in_reading_order(make_emu):
    emu = run_at(make_emu, 5, 30)  # "05:30": 6+5+5+6 = 22 lit segments, half = 11
    d = emu.display
    assert d.digits_str == "0530"
    colors = filled_order(d)
    assert len(colors) == 22
    assert colors == [WAKE] * 11 + [SLEEP] * 11
    # "0" (6) and the whole "5" (5) are wake color: the left half of the clock
    assert d.digit_colors[:2] == [WAKE, WAKE] and d.digit_colors[2:] == [SLEEP, SLEEP]
    assert emu.fw("display").shown()["wake"] == [11, 22]
    assert_alive(emu)


@pytest.mark.parametrize("h, m, expected", [
    (4, 59, None),     # before the window: normal night color
    (5, 0, 0),         # window starts: nothing filled yet
    (5, 45, 0.75),
    (5, 59, 59 / 60),
    (6, 0, 1.0),       # wake time: everything wake color
    (6, 29, 1.0),      # still held
    (6, 30, None),     # hold over: normal
])
def test_progress_over_the_hour(make_emu, h, m, expected):
    emu = run_at(make_emu, h, m)
    d = emu.display
    colors = filled_order(d)
    if expected is None:
        assert set(colors) == ({SLEEP} if h < 5 else {(50, 100, 25)})
        return
    assert colors[:int(expected * len(colors))] == [WAKE] * int(expected * len(colors))
    assert colors.count(WAKE) == int(expected * len(colors)) or expected == 1.0
    if expected == 1.0:
        assert d.color == WAKE  # colon too


def test_window_crossing_midnight(make_emu):
    emu = run_at(make_emu, 23, 50, wake_hour=0, wake_minute=20, wake_window_minutes=60)
    colors = filled_order(emu.display)  # 30 of 60 minutes passed
    assert colors.count(WAKE) == len(colors) // 2


def test_fill_advances_by_itself(make_emu):
    emu = run_at(make_emu, 5, 58, 0)
    before = filled_order(emu.display).count(WAKE)
    emu.run(125)  # -> 06:00:05
    assert emu.display.digits_str == "0600"
    assert emu.display.color == WAKE
    assert before < len(filled_order(emu.display))
    assert_alive(emu)


def test_bad_wake_settings_rejected(make_emu):
    emu = make_emu(rtc_time=DT(2026, 1, 10, 12, 0), settings=settings())
    emu.run(1)
    emu.received_json()
    emu.send(dict(settings(wake_hour=25), command="set_settings"))
    emu.run(0.5)
    assert any(r.get("ok") is False for r in emu.received_json())
    emu.send(dict(settings(wake_enabled="yes"), command="set_settings"))
    emu.run(0.5)
    assert any(r.get("ok") is False for r in emu.received_json())
    assert_alive(emu)


@pytest.mark.parametrize("h, m, colon", [
    (5, 0, SLEEP),    # nothing filled
    (5, 25, SLEEP),   # 9 of 22 filled: the hours "05" (11 segments) are not full yet
    (5, 30, WAKE),    # 11 of 22: hours full -> the colon joins the bar
    (5, 50, WAKE),    # almost all wake color: the colon must not stay red (seen on the clock)
    (6, 0, WAKE),
])
def test_colon_is_part_of_the_bar(make_emu, h, m, colon):
    emu = run_at(make_emu, h, m, dots_always_on=True)
    d = emu.display
    assert d.colon_on
    assert d.dots_raw[0] == colon and d.dots_raw[1] == colon
