"""Buttons, timer and stopwatch, including after a long time without a restart."""

import pytest

from .conftest import DT, assert_alive, screen, settings

DAY = 24 * 3600
GREEN, RED, BLUE = (0, 255, 0), (255, 0, 0), (0, 0, 255)


def boot(make_emu, **kw):
    kw.setdefault("rtc_time", DT(2026, 1, 10, 12, 0))
    kw.setdefault("settings", settings())
    emu = make_emu(**kw)
    emu.run(1)
    return emu


@pytest.mark.parametrize("uptime", [5, DAY, 7 * DAY, 30 * DAY, 200 * DAY], ids=lambda u: "uptime={}d".format(u / DAY))
def test_short_press_works_after_long_uptime(make_emu, uptime):
    emu = boot(make_emu, uptime=uptime)
    emu.press("UP", duration=0.12)
    emu.run(0.5)
    assert screen(emu) == "TimerScreen"
    emu.press("BOTTOM", duration=0.12)
    emu.run(0.5)
    assert screen(emu) == "ClockScreen"
    emu.press("DOWN", duration=0.12)
    emu.run(0.5)
    assert screen(emu) == "StopwatchScreen"


@pytest.mark.parametrize("uptime", [5, 30 * DAY], ids=lambda u: "uptime={}d".format(u / DAY))
def test_hold_works_after_long_uptime(make_emu, uptime):
    emu = boot(make_emu, uptime=uptime)
    emu.hold("BOTTOM")
    emu.run(1.0)
    assert emu.display.color == "mixed"
    emu.release("BOTTOM")
    emu.run(0.5)
    assert emu.display.color != "mixed"
    assert screen(emu) == "ClockScreen"  # a hold is not a short press


@pytest.mark.parametrize("uptime", [64.5, 536935.5], ids=["ticks-wrap-1", "ticks-wrap-2"])
def test_buttons_across_tick_counter_wrap(make_emu, uptime):
    """supervisor.ticks_ms() wraps 65 s after power-on and every 6.2 days after that."""
    emu = boot(make_emu, uptime=uptime)
    for _ in range(3):
        emu.press("UP", duration=0.12)
        emu.run(0.4)
    assert screen(emu) == "TimerScreen"
    assert_alive(emu)


def test_press_with_contact_bounce_counts_once(make_emu):
    emu = boot(make_emu)
    emu.press("UP", duration=0.12, bounce=True)
    emu.run(0.5)
    assert screen(emu) == "TimerScreen"
    emu.press("UP", duration=0.12, bounce=True)  # +5 s
    emu.run(0.5)
    assert emu.display.digits_str in ("0009", "0010")


def test_timer_basic_flow(make_emu):
    emu = boot(make_emu)
    emu.press("UP")
    emu.run(0.5)
    assert screen(emu) == "TimerScreen"
    assert emu.display.digits_str in ("0004", "0005")
    assert emu.display.color == GREEN
    emu.press("DOWN")  # +1 min
    emu.run(0.5)
    assert emu.display.digits_str in ("0104", "0105")
    emu.press("UP")  # +5 s
    emu.run(0.5)
    assert emu.display.digits_str in ("0109", "0110")
    emu.hold("BOTTOM")  # hold = reset to 5 s
    emu.run(1.0)
    emu.release("BOTTOM")
    emu.run(0.2)
    assert emu.display.digits_str in ("0003", "0004", "0005")
    assert screen(emu) == "TimerScreen"


def test_timer_runs_out_beeps_and_goes_negative(make_emu):
    emu = boot(make_emu)
    emu.press("UP")
    emu.run(0.5)
    t0 = emu.t
    emu.run(8)
    assert emu.beeps(since=t0), "no beep when the timer reached zero"
    assert emu.display.color in (RED, (63, 0, 0))   # overtime blinks bright / dim
    assert emu.display.digits_str in ("-002", "-003", "-004")
    assert_alive(emu)


def test_overtime_blinks_only_while_the_alarm_sounds(make_emu):
    emu = boot(make_emu)
    emu.press("UP")
    assert emu.run_until_condition(lambda e: e.display.digits_str == "0000", timeout=8, step=0.05)
    seen = set()
    for _ in range(7):  # the alarm (0.9 s by default) and at least 2 s: one bright, one dim second
        emu.run(0.25)
        seen.add(emu.display.color)
    assert seen == {RED, (63, 0, 0)}
    emu.run(1.5)
    seen = set()
    for _ in range(8):  # then steady: it flashed all night (2026-12-21)
        emu.run(0.5)
        seen.add(emu.display.color)
    assert seen == {RED}


def test_timer_in_background_takes_focus_and_beeps(make_emu):
    emu = boot(make_emu)
    emu.press("UP")
    emu.run(0.5)
    emu.press("BOTTOM")
    emu.run(0.5)
    assert screen(emu) == "ClockScreen"
    emu.run(6)
    assert screen(emu) == "TimerScreen"
    assert emu.beeps()


def test_can_leave_timer_right_after_it_rings(make_emu):
    emu = boot(make_emu)
    emu.press("UP")
    emu.run(0.5)
    emu.press("BOTTOM")
    emu.run(0.5)
    # wait for the moment the timer takes focus
    assert emu.run_until_condition(lambda e: screen(e) == "TimerScreen", timeout=8, step=0.02)
    emu.run(0.1)
    emu.press("BOTTOM", duration=0.1)  # user goes back to the clock straight away
    emu.run(1.5)
    assert screen(emu) == "ClockScreen"


def test_timer_beep_pattern_follows_settings(make_emu):
    emu = boot(make_emu, settings=settings(buzzer_beep_duration=0.1, buzzer_stop_duration=0.2,
                                           buzzer_max_cycles=4, buzzer_frequency=2700))
    emu.press("UP")
    emu.run(0.5)
    t0 = emu.t
    emu.run(9)
    beeps = emu.beeps(since=t0)
    assert len(beeps) == 4, beeps
    for start, end, freq in beeps:
        assert end - start == pytest.approx(0.1, abs=0.04)
        assert freq == 2700
    gaps = [b[0] - a[1] for a, b in zip(beeps, beeps[1:])]
    for g in gaps:
        assert g == pytest.approx(0.2, abs=0.04)


def test_stopwatch_flow(make_emu):
    emu = boot(make_emu)
    emu.press("DOWN")
    emu.run(0.3)
    assert screen(emu) == "StopwatchScreen"
    assert emu.display.color == BLUE
    emu.run(3)
    shown = int(emu.display.digits_str[2:])
    assert 2 <= shown <= 4
    emu.press("DOWN")  # reset ignored while running
    emu.run(0.3)
    assert int(emu.display.digits_str[2:]) >= shown
    emu.press("UP")  # pause
    emu.run(0.3)
    paused = emu.display.digits_str
    emu.run(3)
    assert emu.display.digits_str == paused
    emu.press("DOWN")  # reset while paused
    emu.run(0.3)
    assert emu.display.digits_str == "0000"
    emu.press("UP")  # run again
    emu.run(2.2)
    assert emu.display.digits_str in ("0001", "0002", "0003")
    emu.press("BOTTOM")
    emu.run(0.3)
    assert screen(emu) == "ClockScreen"


@pytest.mark.parametrize("hour, mute, beeps", [(23, True, False), (23, False, True), (12, True, True)])
def test_night_mute(make_emu, hour, mute, beeps):
    """"Mute at night": no timer beeps during the night color hours; the overtime still blinks red."""
    from tests.test_control import cmd
    emu = make_emu(rtc_time=DT(2026, 12, 19, hour - 1, 0, 0), settings=settings(buzzer_night_mute=mute))
    emu.run(2)
    cmd(emu, {"command": "timer", "action": "start", "seconds": 2})
    emu.run(4)
    assert any(duty > 0 for _, duty, _ in emu.hw.buzzer_log) == beeps
