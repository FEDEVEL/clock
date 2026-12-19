"""Alarms and reminders (fdvl_alarms): ringing, snooze, stop, repeat days, once, restart, brightness."""

import pytest

from .conftest import DT, settings
from .test_control import cmd

AMBER = (255, 140, 0)


def alarm(time="07:00", days="1111111", kind="alarm", label="", on=True):
    return {"time": time, "days": days, "kind": kind, "label": label, "on": on}


def boot(make_emu, alarms, start=DT(2026, 12, 21, 6, 59, 50), **kw):  # 21 Dec 2026 is a Monday
    s = settings(alarms=alarms, auto_brightness=True, hw_ldr_pullup_kohm=100, **kw)
    emu = make_emu(rtc_time=start, settings=s)
    emu.set_light(41000)  # lamp-lit room
    emu.run(1)
    return emu


def ask(emu, data, key):
    emu.received_json()
    emu.send(data)
    emu.run(0.3)
    return [r for r in emu.received_json() if key in r][-1]


def stored_alarms(emu):
    return ask(emu, {"command": "get_settings"}, "settings")["settings"]["alarms"]


def ringing(emu):
    return cmd(emu, {"command": "status"})["alarm"]["state"]


def test_alarm_rings_at_its_time_shows_amber_and_beeps(make_emu):
    emu = boot(make_emu, [alarm()])
    emu.run(5)
    assert ringing(emu) == "off" and not emu.beeps()
    emu.run(10)  # 07:00:05
    assert ringing(emu) == "ringing"
    assert emu.display.color == AMBER
    assert emu.display.text == "07:00"  # no label: the time, with its colon
    assert len(emu.beeps()) >= 8
    emu.run(70)  # nobody stops it: it ends after a minute
    assert ringing(emu) == "off"
    assert emu.display.color != AMBER
    quiet_since = emu.t
    emu.run(5)
    assert not emu.beeps(since=quiet_since)


def test_breathing_follows_the_room(make_emu):
    emu = boot(make_emu, [alarm()])
    base = emu.display.brightness
    emu.run(10)
    seen = []
    for _ in range(40):
        emu.run(0.05)
        seen.append(emu.display.brightness)
    assert min(seen) == pytest.approx(base, rel=0.15)
    assert max(seen) == pytest.approx(3 * base, rel=0.15)


def test_short_press_snoozes_then_rings_again(make_emu):
    emu = boot(make_emu, [alarm(label="UP")])
    emu.run(12)
    emu.press("UP")
    emu.run(0.5)
    assert ringing(emu) == "snoozed"
    assert emu.display.color == AMBER  # the label stays, steady
    t = emu.t
    emu.run(290)
    assert not emu.beeps(since=t + 1)
    assert ringing(emu) == "snoozed"
    emu.run(15)
    assert ringing(emu) == "ringing"
    # a press during the snooze stops it for good
    emu.press("DOWN")
    emu.run(0.5)
    assert ringing(emu) == "snoozed"
    emu.press("DOWN")
    emu.run(0.5)
    assert ringing(emu) == "off"


def test_holding_a_button_stops_it(make_emu):
    emu = boot(make_emu, [alarm()])
    emu.run(12)
    emu.hold("BOTTOM")
    emu.run(2.3)
    assert ringing(emu) == "off"
    emu.release("BOTTOM")
    emu.run(1)
    assert ringing(emu) == "off"
    assert emu.display.color != "mixed"  # the hold did not start the rainbow


def test_buttons_still_work_normally_when_nothing_rings(make_emu):
    emu = boot(make_emu, [alarm(time="08:00")])
    emu.press("UP")
    emu.run(0.5)
    assert cmd(emu, {"command": "status"})["screen"] == "timer"


def test_reminder_beeps_once_and_ends_by_itself(make_emu):
    emu = boot(make_emu, [alarm(kind="reminder", label="PILL")])
    emu.run(11)
    assert ringing(emu) == "ringing"
    emu.run(8)
    assert ringing(emu) == "off"
    assert len(emu.beeps()) == 2


@pytest.mark.parametrize("days, start, rings", [
    ("1111100", DT(2026, 12, 21, 6, 59, 50), True),   # Monday, workdays
    ("1111100", DT(2026, 12, 26, 6, 59, 50), False),  # Saturday, workdays
    ("0000011", DT(2026, 12, 27, 6, 59, 50), True),   # Sunday, weekend
    ("0000000", DT(2026, 12, 23, 6, 59, 50), True),   # once
])
def test_repeat_days(make_emu, days, start, rings):
    emu = boot(make_emu, [alarm(days=days)], start=start)
    emu.run(15)
    assert (ringing(emu) == "ringing") == rings


def test_switched_off_alarm_does_not_ring(make_emu):
    emu = boot(make_emu, [alarm(on=False)])
    emu.run(15)
    assert ringing(emu) == "off"


def test_once_switches_itself_off_and_is_kept(make_emu):
    emu = boot(make_emu, [alarm(days="0000000"), alarm(time="09:00")])
    emu.run(15)
    assert ringing(emu) == "ringing"
    got = stored_alarms(emu)
    assert [a["on"] for a in got] == [False, True]
    assert [a["on"] for a in emu.stored_settings()["alarms"]] == [False, True]


def test_alarms_survive_a_power_cut_and_a_missed_one_does_not_ring_late(make_emu):
    emu = boot(make_emu, [alarm(time="07:00"), alarm(time="07:05", label="CALL")])
    emu.power_cycle(off_seconds=90)  # off over all of 07:00
    emu.run(3)
    assert ringing(emu) == "off"
    emu.run(240)  # 07:05
    st = cmd(emu, {"command": "status"})["alarm"]
    assert st["state"] == "ringing" and st["label"] == "CALL"


def test_page_can_stop_snooze_and_try(make_emu):
    emu = boot(make_emu, [alarm(time="10:00", label="TEA")])
    r = cmd(emu, {"command": "alarm", "action": "try", "index": 0})
    assert r["state"] == "ringing" and r["label"] == "TEA"
    assert cmd(emu, {"command": "alarm", "action": "snooze"})["state"] == "snoozed"
    assert cmd(emu, {"command": "alarm", "action": "stop"})["state"] == "off"
    r = cmd(emu, {"command": "alarm", "action": "try", "entry": alarm(kind="reminder", label="HI")})
    assert r["state"] == "ringing" and r["kind"] == "reminder"


def test_night_mute_does_not_silence_alarms(make_emu):
    emu = boot(make_emu, [alarm(time="23:30")], start=DT(2026, 12, 21, 23, 29, 50), buzzer_night_mute=True)
    emu.run(15)
    assert ringing(emu) == "ringing" and emu.beeps()


@pytest.mark.parametrize("bad", [
    [alarm(time="7:00")], [alarm(time="24:00")], [alarm(days="11111")], [alarm(kind="loud")],
    [alarm(label="TOOLONG")], [alarm()] * 9, "07:00",
])
def test_bad_alarms_are_refused(make_emu, bad):
    emu = boot(make_emu, [])
    r = ask(emu, {"command": "set_settings", "alarms": bad}, "ok")
    assert r["ok"] is False
    assert stored_alarms(emu) == []


def test_dst_repeat_hour_rings_once(make_emu):
    """Autumn: 02:30 local happens twice; the alarm rings only the first time."""
    emu = boot(make_emu, [alarm(time="02:30")], start=DT(2026, 10, 25, 0, 29, 50))  # UTC, Europe: 02:30 CEST
    for _ in range(3 * 60):
        emu.run(60)
        if ringing(emu) == "ringing":
            break
    first = emu.t
    cmd(emu, {"command": "alarm", "action": "stop"})
    for _ in range(12):  # 2 h in steps: one long run counts as a firmware hang on a slow machine
        emu.run(600)
    assert emu.beeps(since=first + 70) == []


def test_once_with_delete_disappears_after_ringing(make_emu):
    """One-off reminders don't pile up: "delete" removes the entry once it rang; the others stay in order."""
    once = dict(alarm(days="0000000", kind="reminder", label="TEA"), delete=True)
    emu = boot(make_emu, [alarm(time="06:00", label="UP"), once, alarm(time="07:01", label="BUS")])
    emu.run(15)
    st = cmd(emu, {"command": "status"})["alarm"]
    assert st["state"] == "ringing" and st["label"] == "TEA"  # it still rings in full
    assert [a["label"] for a in stored_alarms(emu)] == ["UP", "BUS"]
    assert [a["label"] for a in emu.stored_settings()["alarms"]] == ["UP", "BUS"]
    emu.run(60)  # 07:01: the entry that moved up one place still rings
    st = cmd(emu, {"command": "status"})["alarm"]
    assert st["state"] == "ringing" and st["label"] == "BUS"


def test_two_once_alarms_in_the_same_minute_both_go(make_emu):
    a = dict(alarm(days="0000000", label="TEA"), delete=True)
    b = dict(alarm(days="0000000", label="CALL"), delete=False)
    emu = boot(make_emu, [a, b, alarm(time="09:00")])
    emu.run(15)
    got = stored_alarms(emu)
    assert [(x["label"], x["on"]) for x in got] == [("CALL", False), ("", True)]


def test_delete_must_be_true_or_false(make_emu):
    emu = boot(make_emu, [])
    r = ask(emu, {"command": "set_settings", "alarms": [dict(alarm(), delete="yes")]}, "ok")
    assert r["ok"] is False
