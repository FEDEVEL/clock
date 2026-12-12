"""The clock must keep running whatever happens on the I2C bus or the serial port."""

from .conftest import DT, assert_alive, settings


def test_survives_i2c_errors_while_running(make_emu):
    emu = make_emu(rtc_time=DT(2026, 1, 10, 12, 0, 0), settings=settings())
    emu.run(2)
    emu.i2c_fail(duration=3)
    emu.run(4)
    assert_alive(emu)
    emu.run(60)
    assert emu.display.digits_str == "1201"


def test_boots_without_rtc(make_emu):
    emu = make_emu(rtc_present=False, settings=settings())
    emu.run(3)
    assert_alive(emu)


def test_boots_with_rtc_failing_then_recovering(make_emu):
    emu = make_emu(rtc_time=DT(2026, 1, 10, 12, 0, 0), settings=settings(), start=False)
    emu.hw.rtc.fail = True
    emu.i2c_fail(start=0, duration=3)
    emu._start_firmware()
    emu.run(5)
    assert_alive(emu)
    emu.run(2)
    assert emu.display.digits_str == "1200"


def test_dead_backup_battery_gives_a_valid_time(make_emu):
    emu = make_emu(rtc_time=None, settings=settings())
    emu.run(2)
    assert_alive(emu)
    assert emu.hw.rtc.now().year >= 2025


def test_partial_serial_line_does_not_freeze_display(make_emu):
    emu = make_emu(rtc_time=DT(2026, 1, 10, 12, 0, 0), settings=settings())
    emu.run(1)
    emu.send('{"command": "get_se')
    for _ in range(10):
        emu.run(0.2)
        assert_alive(emu)
    emu.send('ttings"}\n')
    emu.run(0.5)
    replies = [r for r in emu.received_json() if "settings" in r]
    assert replies


def test_garbage_on_serial_is_ignored(make_emu):
    emu = make_emu(rtc_time=DT(2026, 1, 10, 12, 0, 0), settings=settings())
    emu.run(1)
    emu.send(b"\xff\xfe not json\n{]\n\n")
    emu.send({"command": "unknown"})
    emu.send({"no_command": 1})
    emu.run(2)
    assert_alive(emu)


def test_console_is_not_flooded(make_emu):
    emu = make_emu(rtc_time=DT(2026, 1, 10, 12, 0, 0), settings=settings())
    emu.run(1)
    t0 = emu.t
    emu.run(10)
    lines = emu.console_since(t0).splitlines()
    assert len(lines) < 30, "{} console lines in 10 s".format(len(lines))


def test_runs_for_a_simulated_hour(make_emu):
    emu = make_emu(rtc_time=DT(2026, 1, 10, 11, 30, 0), settings=settings())
    emu.run(3602)
    assert_alive(emu)
    assert emu.display.digits_str == "1230"
