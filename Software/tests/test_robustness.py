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


def test_shows_dashes_without_rtc(make_emu):
    emu = make_emu(rtc_present=False, settings=settings())
    emu.run(2)
    assert emu.display.digits_str == "----"


def test_rtc_plugged_back_shows_time(make_emu):
    emu = make_emu(rtc_time=DT(2026, 1, 10, 12, 0, 0), rtc_present=False, settings=settings())
    emu.run(2)
    emu.hw.rtc.present = True
    emu.run(2)
    assert emu.display.digits_str == "1200"


def test_repeated_errors_in_loop_restart_the_board(make_emu):
    emu = make_emu(rtc_time=DT(2026, 1, 10, 12, 0, 0), settings=settings())
    emu.run(1)

    def broken(*a, **kw):
        raise RuntimeError("simulated bug")
    emu.fw("display").show_time = broken  # every frame fails from now on
    emu.run(10)
    assert any(reason == "microcontroller.reset()" for _, reason in emu.resets), emu.resets
    assert "simulated bug" in emu.console
    emu.run(3)
    assert_alive(emu)  # after the restart the (unpatched) firmware runs normally
    assert emu.display.digits_str == "1200"


def test_single_error_does_not_stop_the_clock(make_emu):
    emu = make_emu(rtc_time=DT(2026, 1, 10, 12, 0, 0), settings=settings())
    emu.run(1)
    display = emu.fw("display")
    original = display.show_time
    calls = {"n": 0}

    def flaky(*a, **kw):
        calls["n"] += 1
        if calls["n"] == 3:
            raise RuntimeError("one-off glitch")
        return original(*a, **kw)
    display.show_time = flaky
    emu.run(3)
    assert not emu.resets
    assert_alive(emu)


def test_hang_is_caught_by_the_watchdog(make_emu):
    emu = make_emu(rtc_time=DT(2026, 1, 10, 12, 0, 0), settings=settings())
    emu.run(1)
    ticker = emu.fw("ticker")

    def hang():
        while True:  # stuck, but still touching hardware (like waiting for a pin)
            ticker.counter.count
    ticker.update = hang
    emu.run(12)
    assert any(reason == "watchdog" for _, reason in emu.resets), emu.resets
    emu.run(2)
    assert_alive(emu)
    assert emu.display.digits_str == "1200"


def test_startup_failure_restarts_after_delay(make_emu):
    """If something fails before the main loop, code.py waits 10 s and resets the board."""
    emu = make_emu(rtc_time=DT(2026, 1, 10, 12, 0, 0), settings=settings(), start=False)
    real_device = emu.hw.i2c_device
    emu.hw.i2c_device = lambda addr: (_ for _ in ()).throw(RuntimeError("bus stuck"))
    emu._start_firmware()
    emu.run(5)
    assert not emu.resets and "bus stuck" in emu.console
    emu.hw.i2c_device = real_device
    emu.run(8)
    assert emu.resets
    emu.run(2)
    assert_alive(emu)
