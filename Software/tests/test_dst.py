"""
Daylight saving time.

The RTC always holds local *standard* time (the setup page sends standard time)
and the firmware adds one hour while DST is active. Reference rules, written in
local standard time:

- EU (Central European Time): last Sunday of March 02:00 -> last Sunday of October 02:00
  (the change happens at 01:00 UTC = 02:00 CET; in October that is 03:00 CEST)
- US: second Sunday of March 02:00 -> first Sunday of November 01:00
  (the change back happens at 02:00 daylight time = 01:00 standard time)
"""

import calendar
import datetime

import pytest

from emulator import Emulator
from .conftest import DT, assert_alive, settings

YEARS = range(2024, 2036)
EU, US, NONE = 1, 0, -1


def nth_sunday(year, month, n):
    days = [d for d in range(1, calendar.monthrange(year, month)[1] + 1)
            if datetime.date(year, month, d).weekday() == 6]
    return days[n - 1] if n > 0 else days[n]


def dst_period(mode, year):
    if mode == EU:
        return DT(year, 3, nth_sunday(year, 3, -1), 2), DT(year, 10, nth_sunday(year, 10, -1), 2)
    return DT(year, 3, nth_sunday(year, 3, 2), 2), DT(year, 11, nth_sunday(year, 11, 1), 1)


def expected_offset(mode, std):
    if mode == NONE:
        return 0
    start, end = dst_period(mode, std.year)
    return 60 if start <= std < end else 0


@pytest.fixture(scope="module")
def rtc_cls():
    emu = Emulator(start=False)
    return emu.load_module("fdvl_rtc")


def make_rtc(rtc_cls, mode, std):
    m = rtc_cls
    rtc = m.RTC.__new__(m.RTC)  # skip __init__ (no I2C)
    rtc.dst_solving = mode
    rtc.current_dst_offset = 0
    rtc.cached_time = m.RTCTime(std.second, std.minute, std.hour, (std.weekday() + 1) % 7,
                                std.day, std.month, std.year)
    # rules exactly as the firmware sets them in RTC.__init__
    src = m.RTC.__init__.__code__
    probe = m.RTC.__new__(m.RTC)
    probe.__dict__.update(_init_rules(m))
    rtc.dst_rules = probe.dst_rules
    return rtc


def _init_rules(m):
    """Run RTC.__init__ with a dummy I2C bus to obtain the configured DST rules."""
    class _Bus:
        def try_lock(self): return False
        def unlock(self): pass
    orig = m.busio.I2C
    try:
        m.busio.I2C = lambda scl, sda: _Bus()
        m.time.sleep = lambda s: None
        rtc = m.RTC(None, None)
    except Exception:
        rtc = None
    finally:
        m.busio.I2C = orig
    return {"dst_rules": rtc.dst_rules}


def sample_times(mode, year):
    start, end = dst_period(mode, year)
    minute = datetime.timedelta(minutes=1)
    return [
        DT(year, 1, 15, 12), DT(year, 7, 1, 12), DT(year, 12, 31, 23, 59),
        start - minute, start, start + minute,
        end - minute, end, end + minute,
        # a few days around the change (catches a wrong Sunday)
        start - datetime.timedelta(days=3), start + datetime.timedelta(days=3),
        end - datetime.timedelta(days=3), end + datetime.timedelta(days=3),
    ]


@pytest.mark.parametrize("mode", [EU, US])
@pytest.mark.parametrize("year", YEARS)
def test_dst_offset_rules(rtc_cls, mode, year):
    wrong = []
    for std in sample_times(mode, year):
        rtc = make_rtc(rtc_cls, mode, std)
        try:
            rtc.resolve_dst_offset()
            got = rtc.current_dst_offset
        except Exception as e:  # noqa: BLE001
            got = repr(e)
        if got != expected_offset(mode, std):
            wrong.append("{}: got {} expected {}".format(std, got, expected_offset(mode, std)))
    assert not wrong, "\n".join(wrong)


def test_dst_none_never_offsets(rtc_cls):
    for std in sample_times(EU, 2026):
        rtc = make_rtc(rtc_cls, NONE, std)
        rtc.resolve_dst_offset()
        assert rtc.current_dst_offset == 0


def test_adjusted_time_rolls_over_midnight_and_month(rtc_cls):
    m = rtc_cls
    t = m.RTCTime(30, 30, 23, 2, 31, 7, 2026).add_minutes(60)
    assert (t.hour, t.min, t.mday, t.mon, t.year) == (0, 30, 1, 8, 2026)
    t = m.RTCTime(0, 30, 23, 4, 31, 12, 2026).add_minutes(60)
    assert (t.hour, t.mday, t.mon, t.year) == (0, 1, 1, 2027)


# ---------------------------------------------------------------- full-clock scenarios

def hhmm(dt):
    return "{:02d}{:02d}".format(dt.hour, dt.minute)


TRANSITIONS = [
    (EU, "start", 2026), (EU, "end", 2026), (EU, "start", 2030), (EU, "end", 2027),
    (US, "start", 2026), (US, "end", 2026),
]


@pytest.mark.parametrize("loop_overhead", [0.003, 0.011])
@pytest.mark.parametrize("mode,which,year", TRANSITIONS)
def test_clock_switches_at_transition(make_emu, mode, which, year, loop_overhead):
    start, end = dst_period(mode, year)
    change = start if which == "start" else end
    emu = make_emu(rtc_time=change - datetime.timedelta(seconds=20),
                   settings=settings(dst_mode=mode), loop_overhead=loop_overhead)
    emu.run(10)
    before = change - datetime.timedelta(seconds=10) + datetime.timedelta(minutes=expected_offset(mode, change - datetime.timedelta(seconds=10)))
    assert emu.display.digits_str == hhmm(before)
    emu.run(15)  # now 5 s after the change
    after = change + datetime.timedelta(seconds=5) + datetime.timedelta(minutes=expected_offset(mode, change))
    assert emu.display.digits_str == hhmm(after), "display did not switch at {} {}".format(which, change)
    assert_alive(emu)


def test_clock_switches_even_with_i2c_glitch_at_the_change(make_emu):
    start, _ = dst_period(EU, 2026)
    emu = make_emu(rtc_time=start - datetime.timedelta(seconds=10), settings=settings(dst_mode=EU))
    emu.i2c_fail(start=9.5, duration=2.0)  # the RTC can't be read around 02:00:00
    emu.run(20)
    assert_alive(emu)
    assert emu.display.digits_str == "0300"


def test_clock_switches_when_powered_on_after_change(make_emu):
    _, end = dst_period(EU, 2027)
    emu = make_emu(rtc_time=end + datetime.timedelta(hours=5), settings=settings(dst_mode=EU))
    emu.run(2)
    assert emu.display.digits_str == hhmm(end + datetime.timedelta(hours=5))
