"""Remote testing over the USB data port ("button" and "status" commands) and the fast start-up."""

from .conftest import DT, assert_alive, screen, settings


def boot(make_emu, **kw):
    kw.setdefault("rtc_time", DT(2026, 1, 10, 12, 34))
    kw.setdefault("settings", settings())
    emu = make_emu(**kw)
    emu.run(1)
    emu.received_json()  # drop anything sent during start-up
    return emu


def command(emu, data, run=0.5):
    emu.send(data)
    emu.run(run)
    replies = [r for r in emu.received_json() if r.get("command") == data.get("command")]
    assert replies, "no reply to {}".format(data)
    return replies[-1]


def test_first_frame_is_shown_immediately(make_emu):
    """The LEDs are dark from power-on until the first frame; the old firmware waited 0.5 s first."""
    emu = make_emu(rtc_time=DT(2026, 1, 10, 12, 34), settings=settings())
    emu.run(1)
    lit = [(t, st) for t, st in emu.history if st.color is not None]
    assert lit, "display never lit"
    t, st = lit[0]
    assert t < 0.1, "first frame only at {:.3f} s".format(t)
    assert st.digits_str == "1234"


def test_first_frame_without_rtc_shows_dashes(make_emu):
    emu = make_emu(rtc_present=False, settings=settings())
    emu.run(1)
    lit = [(t, st) for t, st in emu.history if st.color is not None]
    assert lit and lit[0][0] < 0.1
    assert lit[0][1].digits_str == "----"


def test_button_press_switches_screens(make_emu):
    emu = boot(make_emu)
    assert command(emu, {"command": "button", "button": "UP", "action": "press"})["ok"] is True
    assert screen(emu) == "TimerScreen"
    command(emu, {"command": "button", "button": "bottom"})  # "press" is the default, name case-insensitive
    assert screen(emu) == "ClockScreen"
    command(emu, {"command": "button", "button": "DOWN", "action": "press", "ms": 150})
    assert screen(emu) == "StopwatchScreen"
    assert_alive(emu)


def test_button_hold_starts_and_ends_effect(make_emu):
    emu = boot(make_emu)
    command(emu, {"command": "button", "button": "BOTTOM", "action": "hold", "ms": 1500}, run=1.0)
    assert emu.display.color == "mixed"  # rainbow while held
    emu.run(1.0)
    assert emu.display.color == (50, 100, 25)  # back to the normal color after release


def test_button_down_up(make_emu):
    emu = boot(make_emu)
    command(emu, {"command": "button", "button": "BOTTOM", "action": "down"}, run=1.0)
    assert emu.display.color == "mixed"
    emu.run(3)  # stays down until "up"
    assert emu.display.color == "mixed"
    command(emu, {"command": "button", "button": "BOTTOM", "action": "up"})
    assert emu.display.color == (50, 100, 25)


def test_real_and_simulated_buttons_together(make_emu):
    """A simulated press must not get stuck or block the real button."""
    emu = boot(make_emu)
    command(emu, {"command": "button", "button": "UP", "action": "press"})
    assert screen(emu) == "TimerScreen"
    emu.press("BOTTOM", duration=0.12)
    emu.run(0.5)
    assert screen(emu) == "ClockScreen"


def test_bad_button_commands_are_rejected(make_emu):
    emu = boot(make_emu)
    for data in ({"command": "button", "button": "LEFT"},
                 {"command": "button", "button": "UP", "action": "wiggle"},
                 {"command": "button", "button": "UP", "action": "hold", "ms": 0},
                 {"command": "button", "button": "UP", "action": "hold", "ms": "x"}):
        reply = command(emu, data)
        assert reply["ok"] is False and reply["error"], data
    assert screen(emu) == "ClockScreen"
    assert_alive(emu)


def test_status_reports_what_is_shown(make_emu):
    emu = boot(make_emu)
    reply = command(emu, {"command": "status"})
    assert reply["ok"] is True
    assert reply["screen"] == "clock"
    assert reply["time"].startswith("2026-01-10 12:3")
    assert reply["display"]["text"] == "12:34"  # dots_always_on in these settings
    assert reply["display"]["color"] == [50, 100, 25]
    assert reply["display"]["mode"] == "numbers"
    assert reply["mem_free"] > 0 and reply["uptime_ms"] > 0

    command(emu, {"command": "button", "button": "DOWN"})
    reply = command(emu, {"command": "status"})
    assert reply["screen"] == "stopwatch"
    assert reply["display"]["color"] == [0, 0, 255]


def test_status_matches_the_leds(make_emu):
    """The text in "status" must be what the LEDs really show, also for the timer's minus sign."""
    emu = boot(make_emu, settings=settings(dots_always_on=False))
    command(emu, {"command": "button", "button": "UP"})
    reply = command(emu, {"command": "status"}, run=0.05)
    assert reply["display"]["text"].replace(":", " ") == emu.display.text.replace(":", " ")


def test_boot_py_blanks_the_leds_first(make_emu):
    """The SK6812s glow faintly until their first data, so boot.py sends 'all off' before code.py runs."""
    emu = make_emu(rtc_time=DT(2026, 1, 10, 12, 34), settings=settings())
    emu.run(1)
    for pin in ("GP18", "GP28"):
        strip = emu.hw.strips[pin]
        assert strip.first_show_phase == "boot", pin
    assert emu.display.digits_str == "1234"


def test_status_reports_the_light_sensor(make_emu):
    emu = boot(make_emu, light=40000)
    assert command(emu, {"command": "status"})["light"] == 40000
    emu.set_light(12000)
    emu.run(0.2)
    assert command(emu, {"command": "status"})["light"] == 12000


def test_test_display_overrides_brightness_and_color(make_emu):
    """For measuring the LEDs: test_display forces brightness/color until cleared; nothing is saved."""
    emu = boot(make_emu)
    normal = emu.display.brightness
    reply = command(emu, {"command": "test_display", "brightness": 0.25, "color": "255,255,255"})
    assert reply["ok"] is True and reply["brightness"] == 0.25 and reply["color"] == "255,255,255"
    emu.run(0.5)
    assert emu.display.brightness == 0.25
    assert emu.display.color == (255, 255, 255)
    assert command(emu, {"command": "status"})["display"]["brightness"] == 0.25

    command(emu, {"command": "test_display", "brightness": 0.6})  # color goes back to normal
    emu.run(0.5)
    assert emu.display.brightness == 0.6 and emu.display.color == (50, 100, 25)

    command(emu, {"command": "test_display"})  # all back to normal
    emu.run(0.5)
    assert emu.display.brightness == normal and emu.display.color == (50, 100, 25)

    for bad in ({"brightness": 1.5}, {"brightness": "high"}, {"brightness": True}, {"color": "300,0,0"}, {"color": 5}):
        reply = command(emu, dict(bad, command="test_display"))
        assert reply["ok"] is False, bad
    emu.run(0.5)
    assert emu.display.brightness == normal
    assert_alive(emu)


def test_test_display_all_on_shows_88_88_without_blinking(make_emu):
    """all_on lights every segment and keeps the colon steady, so a light measurement does not flicker."""
    emu = boot(make_emu)
    reply = command(emu, {"command": "test_display", "brightness": 1.0, "all_on": True})
    assert reply["ok"] is True and reply["all_on"] is True
    texts = set()
    for _ in range(6):
        emu.run(0.5)
        texts.add(command(emu, {"command": "status"})["display"]["text"])
    assert texts == {"88:88"}
    assert command(emu, {"command": "test_display", "all_on": 1})["ok"] is False
    command(emu, {"command": "test_display"})
    emu.run(1.0)
    assert command(emu, {"command": "status"})["display"]["text"] != "88:88"
    assert_alive(emu)


def test_status_reports_1hz_tick_timing(make_emu):
    """For measuring RTC drift: status reports the 1 Hz tick count and ms since the last tick."""
    emu = boot(make_emu)
    emu.run(3.3)
    s = command(emu, {"command": "status"})
    assert s["tick"] >= 2
    assert 0 <= s["since_tick_ms"] < 1100
    assert_alive(emu)


def test_status_reports_temperatures(make_emu):
    """status reports the RTC chip's temperature sensor (0.25 °C steps) and the RP2040's."""
    emu = boot(make_emu)
    s = command(emu, {"command": "status"})
    assert s["rtc_temp"] == 22.25
    assert s["cpu_temp"] == 27.0
    emu.hw.rtc.regs[0x1A], emu.hw.rtc.regs[0x1B] = 0xF6, 0x00  # -10.0 °C (two's complement)
    assert command(emu, {"command": "status"})["rtc_temp"] == -10.0
    assert_alive(emu)


def test_ticks_are_not_lost_when_the_loop_stalls(make_emu):
    """The 1 Hz edges are counted in hardware (countio): a 3 s stall of the main loop loses no tick."""
    emu = boot(make_emu)
    ticker = emu.fw("ticker")
    display = emu.fw("display")
    original = display.show_time
    state = {"stalled": False}

    def stall_once(*a, **kw):
        if not state["stalled"]:
            state["stalled"] = True
            emu.advance(3.0)  # the main loop is stuck for 3 s (e.g. a slow flash write)
        return original(*a, **kw)
    emu.run(2.2)
    start_t, before = emu.t, ticker.get_tick()
    display.show_time = stall_once
    emu.run(4.0)
    assert state["stalled"]
    assert ticker.get_tick() - before == round(emu.t - start_t) or ticker.get_tick() - before == int(emu.t - start_t)
    assert_alive(emu)


def test_display_changes_right_after_the_rtc_minute(make_emu):
    """The RTC is read on its 1 Hz edge, so the minute on the display changes within ~2 loop passes
    (the old 500 ms polling could be up to 0.5 s late)."""
    lags = []
    for start_frac in (0.0, 0.13, 0.27, 0.41):
        emu = make_emu(rtc_time=DT(2026, 1, 10, 12, 0, 58), settings=settings())
        emu.run(start_frac)
        rtc = emu.hw.rtc
        minute_at = rtc._base_t + (DT(2026, 1, 10, 12, 1, 0) - rtc._base).total_seconds()
        emu.run_until_condition(lambda e: e.display.digits_str == "1201", timeout=5, step=0.002)
        lags.append(emu.t - minute_at)
    assert max(lags) < 0.05, lags


def test_double_pulse_at_a_time_write_counts_once(make_emu):
    """The real RTC gives two edges 2 ms apart when its time is written: one tick, not two."""
    emu = boot(make_emu)
    ticker = emu.fw("ticker")
    emu.run(0.5)
    before = ticker.get_tick()
    ticker.counter._count += 2  # both edges seen in one loop pass (fake counter internals)
    emu.run(0.05)
    assert ticker.get_tick() - before == 1
