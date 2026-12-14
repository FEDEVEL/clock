"""Hours 0-9: " 5:57" by default (first digit dark), "05:57" with hour_leading_zero."""
import pytest

from .conftest import DT, assert_alive, settings


def show(make_emu, h, m, **kw):
    emu = make_emu(rtc_time=DT(2026, 1, 10, h, m), settings=settings(**kw))
    emu.run(0.6)
    return emu


@pytest.mark.parametrize("h, m, text", [(5, 57, " 557"), (0, 15, " 015"), (9, 59, " 959"), (10, 5, "1005"), (23, 0, "2300")])
def test_default_hides_the_zero(make_emu, h, m, text):
    emu = show(make_emu, h, m, hour_leading_zero=False)
    assert emu.display.digits_str == text
    assert (emu.display.segments[0] == {}) == (h < 10)  # first digit dark only for hours 0-9
    shown = emu.fw("display").shown()["text"]
    assert shown[0] == (" " if h < 10 else str(h // 10)) and shown[1:] == "{}:{:02d}".format(h % 10, m)
    assert_alive(emu)


def test_setting_shows_the_zero(make_emu):
    emu = show(make_emu, 5, 57, hour_leading_zero=True)
    assert emu.display.digits_str == "0557"
    assert emu.fw("display").shown()["text"] == "05:57"


def test_default_when_the_setting_was_never_saved(make_emu):
    s = settings()
    del s["hour_leading_zero"]
    emu = make_emu(rtc_time=DT(2026, 1, 10, 7, 30), settings=s)
    emu.run(0.6)
    assert emu.display.digits_str == " 730"


def test_dark_digit_saves_power(make_emu):
    on = show(make_emu, 5, 57, hour_leading_zero=True).fw("display").shown()["units"]
    off = show(make_emu, 5, 57, hour_leading_zero=False).fw("display").shown()["units"]
    assert off < on


def test_stopwatch_keeps_its_zeros(make_emu):
    emu = show(make_emu, 5, 57, hour_leading_zero=False)
    emu.press("DOWN")  # stopwatch
    emu.run(2.3)
    assert emu.display.digits_str in ("0001", "0002", "0003")  # MM:SS keeps the leading zero


def test_wake_bar_without_the_zero(make_emu):
    # "5:30" = 5+5+6 = 16 lit segments, half way -> 8 filled; the colon joins once "5" (5) is full
    emu = show(make_emu, 5, 30, hour_leading_zero=False, wake_enabled=True,
               display_night_color="255,0,0", wake_color="0,255,0")
    d = emu.display
    assert d.digits_str == " 530" and d.segments[0] == {}
    assert emu.fw("display").shown()["wake"] == [8, 16]
    assert d.dots_raw[0] == (0, 255, 0)


def test_setting_round_trips_through_the_page(make_emu):
    emu = show(make_emu, 12, 0, hour_leading_zero=False)
    emu.send(dict(settings(hour_leading_zero=True), command="set_settings"))
    emu.run(0.6)
    emu.received_json()
    emu.send({"command": "get_settings"})
    emu.run(0.3)
    got = [r for r in emu.received_json() if "settings" in r][-1]["settings"]
    assert got["hour_leading_zero"] is True
