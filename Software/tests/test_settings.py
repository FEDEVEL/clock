"""The serial protocol used by clock_setup.html, and settings storage on the flash."""

import json

from .conftest import DT, assert_alive, settings

DEFAULT = (50, 100, 25)


def boot(make_emu, **kw):
    kw.setdefault("rtc_time", DT(2026, 1, 10, 12, 0))
    kw.setdefault("settings", settings())
    emu = make_emu(**kw)
    emu.run(1)
    return emu


def get_settings(emu):
    emu.received_lines()
    emu.send({"command": "get_settings"})
    emu.run(0.5)
    replies = [r["settings"] for r in emu.received_json() if "settings" in r]
    assert replies, "no reply to get_settings"
    return replies[-1]


def test_get_settings_returns_what_is_stored(make_emu):
    emu = boot(make_emu, settings=settings(display_default_color="1,2,3", dst_mode=1))
    got = get_settings(emu)
    assert got["display_default_color"] == "1,2,3"
    assert got["dst_mode"] == 1


def test_set_settings_applies_saves_and_survives_power_cycle(make_emu):
    emu = boot(make_emu)
    new = settings(display_default_color="10,20,30")
    emu.send(dict(new, command="set_settings"))
    emu.run(0.5)
    assert emu.display.color == (10, 20, 30)
    stored = emu.stored_settings()
    assert stored["display_default_color"] == "10,20,30"
    assert "command" not in stored
    emu.power_cycle()
    emu.run(1)
    assert emu.display.color == (10, 20, 30)
    assert_alive(emu)


def test_partial_set_settings_keeps_the_other_values(make_emu):
    # 2026-12-13: sending only hw_ldr_pullup_kohm reset the user's brightness levels to defaults
    emu = boot(make_emu, settings=settings(normal_brightness=0.5, display_default_color="1,2,3"))
    emu.send({"command": "set_settings", "hw_ldr_pullup_kohm": 100})
    emu.run(0.5)
    got = get_settings(emu)
    assert got["hw_ldr_pullup_kohm"] == 100
    assert got["normal_brightness"] == 0.5 and got["display_default_color"] == "1,2,3"
    stored = emu.stored_settings()
    assert stored["normal_brightness"] == 0.5 and "command" not in stored
    assert_alive(emu)


def test_invalid_settings_are_rejected_and_old_ones_kept(make_emu):
    emu = boot(make_emu)
    before = bytes(emu.nvm)
    emu.send(dict(settings(display_default_color="red"), command="set_settings"))
    emu.run(0.5)
    assert_alive(emu)
    assert emu.display.color == DEFAULT
    assert bytes(emu.nvm) == before
    replies = emu.received_json()
    assert any(r.get("ok") is False for r in replies), replies
    emu.power_cycle()
    emu.run(1)
    assert emu.display.color == DEFAULT


def test_set_settings_is_acknowledged(make_emu):
    emu = boot(make_emu)
    emu.received_lines()
    emu.send(dict(settings(), command="set_settings"))
    emu.run(0.5)
    assert any(r.get("ok") is True for r in emu.received_json())


def test_missing_settings_file_uses_defaults(make_emu):
    emu = boot(make_emu, settings=None)
    assert_alive(emu)
    assert emu.display.digits_str == "1200"


def test_corrupt_settings_file_uses_defaults(make_emu):
    emu = boot(make_emu, settings='{"display_default_color": "1,2"')
    assert_alive(emu)
    assert emu.display.digits_str == "1200"


def test_saving_works_in_usb_drive_mode(make_emu):
    """With BOTTOM held at power-on the file system belongs to the computer, but the settings
    live in the power-safe store (nvm), which the code can always write."""
    emu = make_emu(rtc_time=DT(2026, 1, 10, 12, 0), settings=settings(), hold_at_boot=("BOTTOM",))
    emu.run(0.5)
    emu.release("BOTTOM")
    emu.run(1)
    emu.received_lines()
    emu.send(dict(settings(display_default_color="10,20,30"), command="set_settings"))
    emu.run(0.5)
    assert_alive(emu)
    replies = emu.received_json()
    assert any(r.get("ok") is True for r in replies), replies
    assert emu.stored_settings()["display_default_color"] == "10,20,30"


def test_set_time_from_setup_page(make_emu):
    """The page sends local standard time; tm_wday is JavaScript's getDay() (Sunday = 0)."""
    emu = boot(make_emu, rtc_time=DT(2026, 1, 10, 8, 0), settings=settings(dst_mode=0))
    emu.send({"command": "set_time", "tm_year": 2026, "tm_mon": 7, "tm_mday": 4, "tm_hour": 12,
              "tm_min": 30, "tm_sec": 0, "tm_wday": 6})
    sent_at = emu.t
    emu.run(2)
    drift = emu.hw.rtc.now() - DT(2026, 7, 4, 12, 30, 0)
    assert abs(drift.total_seconds() - (emu.t - sent_at)) < 0.5
    assert emu.hw.rtc.dow() == 7  # Saturday stored as 7 (Sunday = 1)
    assert emu.display.digits_str == "1330"  # July: US daylight time is on
    assert_alive(emu)


def test_set_time_is_acknowledged(make_emu):
    emu = boot(make_emu)
    emu.received_lines()
    emu.send({"command": "set_time", "tm_year": 2026, "tm_mon": 1, "tm_mday": 4, "tm_hour": 12,
              "tm_min": 30, "tm_sec": 0, "tm_wday": 0})
    emu.run(0.5)
    assert any(r.get("ok") is True for r in emu.received_json())


def test_buzzer_test_tone_plays_and_ends_by_itself(make_emu):
    emu = boot(make_emu)
    log = emu.hw.buzzer_log
    n = len(log)
    emu.send({"command": "test_buzzer", "frequency": 1000, "duty": 0.25, "seconds": 9})  # 9 s is too long
    emu.run(0.3)
    assert any(r.get("ok") is False for r in emu.received_json())
    emu.send({"command": "test_buzzer", "frequency": 1000, "duty": 0.25, "seconds": 2})
    emu.run(0.5)
    on = [e for e in log[n:] if e[1] > 0]
    assert on and on[0][2] == 1000 and on[0][1] == int(0.25 * 65535)
    emu.run(2.0)
    assert log[-1][1] == 0 and log[-1][2] == 2300  # silent again, normal frequency back
    assert_alive(emu)
