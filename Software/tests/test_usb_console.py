"""Feature 25: the USB serial console is a developer option (off by default), so a normal user
sees only the clock's own port. Bottom button at start-up = console + USB drive (rescue)."""

from .conftest import DT, assert_alive, settings


def boot(make_emu, **kw):
    kw.setdefault("rtc_time", DT(2026, 1, 10, 12, 34))
    kw.setdefault("settings", settings())
    emu = make_emu(**kw)
    emu.run(1)
    emu.received_json()
    return emu


def usb(emu):
    return emu.fake["usb_cdc"]


def command(emu, data, run=0.5):
    emu.send(data)
    emu.run(run)
    replies = [r for r in emu.received_json() if r.get("command") == data.get("command")]
    assert replies, "no reply to {}".format(data)
    return replies[-1]


def test_console_off_by_default(make_emu):
    emu = boot(make_emu)
    assert usb(emu)._state == {"console": False, "data": True}
    assert emu.fake["storage"]._state["usb_drive"] is False
    assert emu.fake["supervisor"]._usb_id == {"manufacturer": "FEDEVEL", "product": "FDVL Clock"}
    info = command(emu, {"command": "get_info"})
    assert info["usb_console"] is False
    assert_alive(emu)


def test_developer_option_in_settings_file_turns_console_on(make_emu):
    emu = boot(make_emu, settings=settings(developer_mode=True))
    assert usb(emu)._state["console"] is True
    assert command(emu, {"command": "get_info"})["usb_console"] is True


def test_button_at_start_is_the_rescue(make_emu):
    emu = boot(make_emu, hold_at_boot=("BOTTOM",))
    assert usb(emu)._state == {"console": True, "data": True}
    assert emu.fake["storage"]._state["usb_drive"] is True


def test_switching_the_option_restarts_with_the_new_ports(make_emu):
    emu = boot(make_emu)
    r = command(emu, {"command": "set_settings", "developer_mode": True}, run=2)
    assert r["ok"] is True and r.get("restart") is True
    assert [reason for _, reason in emu.resets] == ["microcontroller.reset()"]
    assert usb(emu)._state["console"] is True  # boot.py read the stored setting
    # and back off
    r = command(emu, {"command": "set_settings", "developer_mode": False}, run=2)
    assert r.get("restart") is True
    assert len(emu.resets) == 2 and usb(emu)._state["console"] is False
    assert_alive(emu)


def test_other_settings_do_not_restart(make_emu):
    emu = boot(make_emu)
    r = command(emu, {"command": "set_settings", "normal_brightness": 0.07}, run=2)
    assert r["ok"] is True and "restart" not in r
    assert emu.resets == []


def test_developer_option_must_be_true_or_false(make_emu):
    emu = boot(make_emu)
    r = command(emu, {"command": "set_settings", "developer_mode": "yes"})
    assert r["ok"] is False and "developer_mode" in r["error"]
    assert emu.resets == []
