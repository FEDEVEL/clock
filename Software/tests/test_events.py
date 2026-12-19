"""Event log on the clock: restarts with a reason, time corrections; heartbeat in the RTC RAM."""
import datetime
import json

from .conftest import DT, assert_alive, settings


def events(emu):
    return emu.stored_events()


def command(emu, data, run=0.5):
    emu.received_json()
    emu.send(data)
    emu.run(run)
    replies = [r for r in emu.received_json() if r.get("command") == data["command"]]
    assert replies, data
    return replies[-1]


def test_first_power_on_is_logged(make_emu):
    emu = make_emu(rtc_time=DT(2026, 1, 10, 12, 0), settings=settings())
    emu.run(11)  # the boot event is stored 10 s after the start
    ev = events(emu)
    assert len(ev) == 1
    e = ev[0]
    assert e["event"] == "boot" and e["reset"] == "POWER_ON" and e["guess"] == "power on"
    assert e["t"] == "2026-01-10 12:00:00"
    assert "gap_s" not in e  # no heartbeat yet
    r = command(emu, {"command": "get_events"})
    assert r["events"][0]["event"] == "boot"


def test_heartbeat_tells_a_quick_power_dip_from_an_unplug(make_emu):
    emu = make_emu(rtc_time=DT(2026, 1, 10, 12, 0), settings=settings())
    emu.run(12)  # heartbeats at every 5th tick
    emu.power_cycle(off_seconds=0.5)  # supply dropped for a moment
    emu.run(11)
    e = events(emu)[-1]
    assert e["reset"] == "POWER_ON" and e["pfail"] is True
    assert 0 <= e["gap_s"] <= 7
    assert e["guess"] == "power dip while running"
    assert e["last_ma"] > 0
    emu.run(12)
    emu.power_cycle(off_seconds=3600)  # unplugged for an hour
    emu.run(11)
    e = events(emu)[-1]
    assert e["gap_s"] > 3500 and e["guess"] == "power on"
    assert_alive(emu)


def test_unplug_reported_as_reset_pin_is_still_power_on(make_emu):
    # Measured 2026-12-13: after 2.6 h unplugged the RP2040 said RESET_PIN, the RTC said PFAIL
    emu = make_emu(rtc_time=DT(2026, 1, 10, 12, 0), settings=settings())
    emu.run(12)
    emu.power_cycle(off_seconds=9533, reset_reason="RESET_PIN")
    emu.run(11)
    e = events(emu)[-1]
    assert e["reset"] == "RESET_PIN" and e["pfail"] is True
    assert e["gap_s"] > 9500 and e["guess"] == "power on"


def test_freeze_is_logged_after_the_watchdog_reset(make_emu):
    emu = make_emu(rtc_time=DT(2026, 1, 10, 12, 0), settings=settings())
    emu.run(1)
    ticker = emu.fw("ticker")

    def hang():
        while True:
            ticker.counter.count
    ticker.update = hang
    emu.run(12)
    emu.run(11)
    e = events(emu)[-1]
    assert e["reset"] == "WATCHDOG" and e["guess"] == "freeze"


def test_time_correction_is_logged_with_the_difference(make_emu):
    emu = make_emu(rtc_time=DT(2026, 1, 10, 12, 0, 0), settings=settings(dst_mode=-1))
    emu.run(1)
    r = command(emu, {"command": "set_time", "tm_year": 2026, "tm_mon": 1, "tm_mday": 10, "tm_hour": 11,
                      "tm_min": 59, "tm_sec": 58, "tm_wday": 6})
    assert r["ok"] is True
    assert r["diff_s"] in (2, 3)  # the clock was ~3 s ahead
    e = events(emu)[-1]
    assert e["event"] == "time_set" and e["diff_s"] == r["diff_s"]
    # a sync that finds nothing to correct is not logged
    emu.run(1.5)  # the RTC shows a written time only ~1 s later
    n = len(events(emu))
    t = emu.hw.rtc.now()
    command(emu, {"command": "set_time", "tm_year": t.year, "tm_mon": t.month, "tm_mday": t.day,
                  "tm_hour": t.hour, "tm_min": t.minute, "tm_sec": t.second, "tm_wday": 6})
    assert len(events(emu)) == n


def test_log_keeps_the_last_50(make_emu):
    emu = make_emu(rtc_time=DT(2026, 1, 10, 12, 0), settings=settings())
    emu.run(11)
    for i in range(55):
        emu.send(dict(settings(), command="set_settings"))
        emu.run(0.1)
    ev = events(emu)
    # at most 50; how many fit next to the stored settings depends on their size (4 KB store)
    assert 40 <= len(ev) <= 50 and all(e["event"] == "settings" for e in ev)
    assert_alive(emu)


def test_get_info_has_the_unique_id(make_emu):
    emu = make_emu(rtc_time=DT(2026, 1, 10, 12, 0), settings=settings(hw_ldr_pullup_kohm=100))
    emu.run(1)
    r = command(emu, {"command": "get_info"})
    assert r["id"] == "e6613852831a2b3c"
    assert r["hw"]["ldr_pullup_kohm"] == 100 and r["hw"]["ldr_pullup_used_kohm"] == 100
    assert r["hw"]["ldr_pullup_detected_kohm"] is None  # no register access in the emulator
    assert r["current_limit_ma"] == 500


def test_power_cut_soon_after_start_measures_the_gap_from_that_start(make_emu):
    # 2026-12-13: cycles 8 s apart reported gaps of 31, 39, 46 s (no heartbeat yet after a start)
    emu = make_emu(rtc_time=DT(2026, 1, 10, 12, 0), settings=settings())
    emu.run(12)
    emu.power_cycle(off_seconds=1)
    emu.run(2)            # cut again before the first 5-second heartbeat
    emu.power_cycle(off_seconds=1)
    emu.run(11)
    e = events(emu)[-1]   # (the boot event of the start that was cut after 2 s is not stored)
    assert 0 <= e["gap_s"] <= 5 and e["guess"] == "power dip while running"


def test_boot_event_is_written_only_after_the_start_up(make_emu):
    # A power dip in the first seconds must not hit a store write (it could lose the settings)
    emu = make_emu(rtc_time=DT(2026, 1, 10, 12, 0, 0))
    emu.run(4)  # the emulated clock starts at 5 s uptime; written from 10 s (not right at the edge)
    assert not any(e["event"] == "boot" for e in emu.stored_events())
    emu.send({"command": "get_events"})
    emu.run(0.3)
    assert any(e.get("event") == "boot" for r in emu.received_json() for e in r.get("events", []))  # shown already
    emu.run(10)
    assert any(e["event"] == "boot" for e in emu.stored_events())
