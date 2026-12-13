"""Time zone table mode: the page sends UTC + every switch moment, the clock needs no DST rules."""
import datetime
import json
from zoneinfo import ZoneInfo

import pytest

from .conftest import DT, assert_alive, settings

EPOCH2000 = datetime.datetime(2000, 1, 1, tzinfo=datetime.timezone.utc)


def offset_min(zone, utc):
    return int(utc.astimezone(zone).utcoffset().total_seconds() // 60)


def table(name, start, years=30):
    """Same algorithm as clock_setup.html: scan days, then find the exact minute of each change."""
    zone = ZoneInfo(name)
    t = start.replace(tzinfo=datetime.timezone.utc)
    base = offset_min(zone, t)
    changes, cur = [], base
    end = t + datetime.timedelta(days=365 * years)
    day = datetime.timedelta(days=1)
    while t < end:
        nxt = t + day
        o = offset_min(zone, nxt)
        if o != cur:
            lo, hi = t, nxt  # offset(lo) == cur, offset(hi) == o
            while hi - lo > datetime.timedelta(minutes=1):
                mid = lo + (hi - lo) / 2
                mid = mid.replace(second=0, microsecond=0)
                if mid <= lo:
                    mid = lo + datetime.timedelta(minutes=1)
                if offset_min(zone, mid) == cur:
                    lo = mid
                else:
                    hi = mid
            changes.append([int((hi - EPOCH2000).total_seconds() // 60), o])
            cur = o
        t = nxt
    return {"name": name, "offset": base, "changes": changes}


def tm(utc):
    return {"tm_year": utc.year, "tm_mon": utc.month, "tm_mday": utc.day, "tm_hour": utc.hour,
            "tm_min": utc.minute, "tm_sec": utc.second, "tm_wday": (utc.weekday() + 1) % 7}


def send(emu, data):
    emu.received_json()
    emu.send(data)
    emu.run(0.3)
    replies = [r for r in emu.received_json() if r.get("command") == data["command"]]
    assert replies, data["command"]
    return replies[-1]


def setup(make_emu, name, utc):
    emu = make_emu(rtc_time=DT(2026, 1, 1, 0, 0), settings=settings(dst_mode=1))
    emu.run(1)
    tz = table(name, utc - datetime.timedelta(days=1))
    reply = send(emu, dict(tz, command="set_timezone", **tm(utc)))
    assert reply["ok"] is True, reply
    return emu, reply


@pytest.mark.parametrize("name, utc, before, after", [
    # UK: 01:00 UTC -> BST. The old EU rule switched at 01:00 UK time instead (1 h late).
    ("Europe/London", datetime.datetime(2027, 3, 28, 0, 59, 50), "0059", "0200"),
    # Central Europe, autumn: 03:00 CEST -> 02:00 CET (01:00 UTC)
    ("Europe/Bratislava", datetime.datetime(2027, 10, 31, 0, 59, 50), "0259", "0200"),
    # Finland (EET): 01:00 UTC -> 04:00 EEST
    ("Europe/Helsinki", datetime.datetime(2027, 3, 28, 0, 59, 50), "0259", "0400"),
    # Southern hemisphere: Sydney goes to daylight time in October (16:00 UTC Sat = 02:00 Sun local)
    ("Australia/Sydney", datetime.datetime(2027, 10, 2, 15, 59, 50), "0159", "0300"),
    # US: 2nd Sunday of March, 02:00 EST -> 03:00 EDT (07:00 UTC)
    ("America/New_York", datetime.datetime(2027, 3, 14, 6, 59, 50), "0159", "0300"),
])
def test_clock_switches_at_the_right_moment(make_emu, name, utc, before, after):
    emu, reply = setup(make_emu, name, utc)
    assert reply["mode"] == "table" and reply["name"] == name
    emu.run(1)
    assert emu.display.digits_str == before
    emu.run(10)
    assert emu.display.digits_str == after
    assert_alive(emu)


def test_half_hour_and_45_min_zones(make_emu):
    emu, _ = setup(make_emu, "Asia/Kathmandu", datetime.datetime(2027, 6, 1, 6, 0, 0))  # UTC+5:45
    emu.run(1)
    assert emu.display.digits_str == "1145"
    emu, _ = setup(make_emu, "Asia/Kolkata", datetime.datetime(2027, 6, 1, 6, 0, 0))  # UTC+5:30
    emu.run(1)
    assert emu.display.digits_str == "1130"


def test_table_survives_a_restart_and_reports_next_change(make_emu):
    emu, reply = setup(make_emu, "Europe/Bratislava", datetime.datetime(2027, 1, 10, 11, 0, 0))
    assert reply["offset_now"] == 60
    nxt = reply["next_change"]
    assert nxt["offset"] == 120
    assert EPOCH2000 + datetime.timedelta(minutes=nxt["at"]) == datetime.datetime(2027, 3, 28, 1, 0, tzinfo=datetime.timezone.utc)
    assert emu.stored().tz
    emu.power_cycle(0.5)
    emu.run(2)
    assert emu.display.digits_str == "1200"
    # (the emulator's data port does not answer after a power cycle, so check the display and the store)
    assert json.loads(emu.stored().tz)["name"] == "Europe/Bratislava"


def test_legacy_set_time_goes_back_to_rule_mode(make_emu):
    emu, _ = setup(make_emu, "Europe/Bratislava", datetime.datetime(2027, 1, 10, 11, 0, 0))
    r = send(emu, dict(command="set_time", **tm(datetime.datetime(2027, 1, 10, 15, 30, 0))))
    assert r["ok"] is True
    assert not emu.stored().tz
    assert send(emu, {"command": "get_timezone"})["mode"] == "legacy"
    emu.run(1)
    assert emu.display.digits_str == "1530"


@pytest.mark.parametrize("bad", [
    {"offset": 5000, "changes": []},
    {"offset": 60, "changes": [[100, 60], [50, 120]]},  # not in order
    {"offset": 60, "changes": [[100, "x"]]},
    {"offset": 60, "changes": [[i, 60] for i in range(300)]},
    {"offset": True, "changes": []},
])
def test_bad_tables_are_rejected_and_nothing_changes(make_emu, bad):
    emu = make_emu(rtc_time=DT(2026, 1, 10, 12, 0), settings=settings(dst_mode=-1))
    emu.run(1)
    r = send(emu, dict(bad, name="x", command="set_timezone", **tm(datetime.datetime(2026, 1, 10, 5, 0, 0))))
    assert r["ok"] is False
    assert not emu.stored().tz
    emu.run(1)
    assert emu.display.digits_str == "1200"
    assert_alive(emu)


def test_switch_from_legacy_never_shows_a_wrong_hour(make_emu):
    """Real-clock bug (2026-12-13): the RTC returns the old time for ~1 s after a write, so reading back
    right away gave old local time + new UTC offset = one hour ahead (and a sync diff of -3600 s)."""
    emu = make_emu(rtc_time=DT(2026, 12, 13, 7, 7, 0), settings=settings(dst_mode=1))  # legacy: local winter time
    emu.run(1.2)
    tz = table("Europe/Bratislava", datetime.datetime(2026, 12, 12))
    emu.received_json()
    emu.send(dict(tz, command="set_timezone", **tm(datetime.datetime(2026, 12, 13, 6, 7, 1))))
    shown = set()
    for _ in range(40):
        emu.run(0.05)
        shown.add(emu.display.digits_str)
    assert shown == {"0707"}
    r = [r for r in emu.received_json() if r.get("command") == "set_timezone"][-1]
    assert r["diff_s"] == 0
    assert_alive(emu)
