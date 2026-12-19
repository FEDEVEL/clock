"""Room temperature estimate and the colder / warmer day color."""
import importlib.util, json, os

import pytest

from .conftest import DT, settings

HERE = os.path.dirname(__file__)


def rt():
    spec = importlib.util.spec_from_file_location(
        "fdvl_roomtemp_t", os.path.join(HERE, "..", "RP2040 Files", "fdvl_roomtemp.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_cold_board_reads_the_room():
    m = rt()
    r = m.RoomTemp()
    assert r.estimate(24.0, 26.0) == 24.0          # just powered on: nothing to subtract, RTC first
    assert r.estimate(None, 26.0) == 26.0          # RP2040 only when the RTC can't be read
    assert r.estimate(None, None) is None


def test_heat_builds_up_over_minutes():
    m = rt()
    r = m.RoomTemp()
    r.update(1.0, 0.0, 0)
    r.update(1.0, 0.0, 720_000)            # one time constant: 63 %
    assert r.left_w == pytest.approx(0.632, abs=0.01)
    assert r.base_w == pytest.approx(0.632 * m.BASE_W, abs=0.01)
    r.update(1.0, 0.0, 720_000 * 6)
    # steady: the board's own heat (~4.5 degrees) plus 1 W on the left (~9.4 degrees) are subtracted
    assert r.estimate(40.0, None) == pytest.approx(40 - 9.66 * m.BASE_W - 9.42, abs=0.05)


def hue(m, rgb):
    return m.rgb_to_hsv(*rgb)[0]


@pytest.mark.parametrize("rgb", [(120, 0, 210), (50, 100, 25), (0, 50, 255), (255, 80, 25)])
def test_tint_direction(rgb):
    m = rt()
    assert m.tint(rgb, 21, 21, 4) == rgb
    cold, warm = m.tint(rgb, 16, 21, 4), m.tint(rgb, 26, 21, 4)
    assert cold != rgb or hue(m, rgb) == pytest.approx(m.COLD_HUE, abs=5)
    # colder = closer to blue, warmer = closer to orange-red (on the color wheel)
    dist = lambda h, t: abs((t - h + 180) % 360 - 180)
    assert dist(hue(m, cold), m.COLD_HUE) <= dist(hue(m, rgb), m.COLD_HUE) + 1
    assert dist(hue(m, warm), m.WARM_HUE) <= dist(hue(m, rgb), m.WARM_HUE) + 1
    assert max(cold) == max(rgb) and max(warm) == max(rgb)   # same brightness


def test_tint_is_limited_and_grey_stays():
    m = rt()
    assert m.tint((120, 0, 210), 40, 21, 4) == m.tint((120, 0, 210), 25, 21, 4)
    assert m.tint((200, 200, 200), 15, 21, 4) == (200, 200, 200)
    assert m.tint((120, 0, 210), None) == (120, 0, 210)


def test_defaults_fit_a_real_room():
    # A heated room moves about 1-2 °C a day (logs 2026-12-14..16: 23.0-24.9 °C): full change at ±2 °C
    # around 22 °C, so a normal day's swing is visible.
    m = rt()
    rgb = (50, 100, 25)
    assert m.tint(rgb, 22) == rgb
    assert m.tint(rgb, 24) == m.tint(rgb, 30)            # full change 2 °C away
    assert m.tint(rgb, 23) not in (rgb, m.tint(rgb, 24))  # half-way at 1 °C


def test_violet_examples():
    m = rt()
    cold, warm = m.tint((120, 0, 210), 17, 21, 4), m.tint((120, 0, 210), 25, 21, 4)
    assert cold[2] == 210 and cold[0] < 60      # bluer
    assert warm[0] == 210 and warm[2] < 120     # pinker


def status(emu):
    emu.received_json()
    emu.send({"command": "status"})
    emu.run(0.3)
    return [r for r in emu.received_json() if "rtc_temp" in r][-1]


@pytest.mark.parametrize("rtc_c, colder", [(15, True), (30, False)])
def test_clock_tints_day_color(make_emu, rtc_c, colder):
    emu = make_emu(rtc_time=DT(2026, 1, 10, 12, 0, 0), uptime=3600,
                   settings=settings(temp_color_enabled=True, display_default_color="120,0,210",
                                     display_stopwatch_color="255,110,10"))  # blue would stop the cold tint
    emu.hw.rtc.regs[0x1A], emu.hw.rtc.regs[0x1B] = rtc_c, 0
    emu.run(2)
    assert emu.display.color == (120, 0, 210)      # no estimate yet
    emu.run(35)
    st = status(emu)
    assert st["room_temp"] is not None
    r, g, b = emu.display.color
    if colder:
        assert st["room_temp"] < 19 and r < 120 and b == 210
    else:
        assert st["room_temp"] > 23 and r == 210 and b < 210


def test_off_by_default(make_emu):
    emu = make_emu(rtc_time=DT(2026, 1, 10, 12, 0, 0), settings=settings(display_default_color="120,0,210",
                                     display_stopwatch_color="255,110,10"))  # blue would stop the cold tint
    emu.hw.rtc.regs[0x1A] = 15
    emu.run(35)
    assert emu.display.color == (120, 0, 210)
    assert status(emu)["room_temp"] is not None     # the estimate runs anyway (shown in status)


def test_night_color_is_not_tinted(make_emu):
    emu = make_emu(rtc_time=DT(2026, 1, 10, 23, 0, 0), uptime=3600, settings=settings(temp_color_enabled=True))
    emu.hw.rtc.regs[0x1A] = 15
    emu.run(35)
    assert emu.display.color == (255, 0, 0)


def test_color_waits_until_the_estimate_settled(make_emu):
    emu = make_emu(rtc_time=DT(2026, 1, 10, 12, 0, 0),
                   settings=settings(temp_color_enabled=True, display_default_color="120,0,210",
                                     display_stopwatch_color="255,110,10"))  # blue would stop the cold tint
    emu.hw.rtc.regs[0x1A] = 15
    emu.run(35)
    assert status(emu)["room_temp"] is not None
    assert emu.display.color == (120, 0, 210)      # just started: estimate shown, color not changed yet


def test_tint_keeps_away_from_timer_and_stopwatch_colors():
    """Lagoon teal in a warm room goes towards red the short way, through green: it stops before the
    timer green. Lavender in a cold room stops before the stopwatch blue. Without them it goes on."""
    m = rt()
    green, blue = m.hue_of((0, 120, 40)), m.hue_of((0, 40, 255))
    gap = lambda a, b: min(abs(a - b) % 360, 360 - abs(a - b) % 360)
    for day, room in (((0, 120, 140), 30), ((150, 0, 255), 10), ((0, 190, 255), 10), ((0, 190, 255), 30)):
        h = m.hue_of(m.tint(day, room, 22, 2, (green, blue)))
        assert gap(h, green) >= m.KEEP_AWAY - 1 and gap(h, blue) >= m.KEEP_AWAY - 1, (day, room, h)
    assert m.tint((0, 120, 140), 30, 22, 2, (green, blue)) != (0, 120, 140)  # it still moves
    stopped = m.hue_of(m.tint((0, 120, 140), 30, 22, 2, (green, blue)))
    free = m.hue_of(m.tint((0, 120, 140), 30, 22, 2))
    assert free < green < stopped                                             # without: it goes past green


def test_restore_continues_warm_and_cools_while_off():
    m = rt()
    r = m.RoomTemp()
    assert r.restore((0.4675, 0.6, 0.3), 0) and r.restored
    warm = r.estimate(30.0, None)
    assert warm < 30.0 - 10                                   # the board's own heat is subtracted at once
    r2 = m.RoomTemp()
    r2.restore((0.4675, 0.6, 0.3), m.TAU_S)                   # off for one time constant: 37 % left
    assert abs((30.0 - r2.estimate(30.0, None)) - 0.368 * (30.0 - warm)) < 0.05
    for bad in (-5, 8 * 86400):                               # time changed / very old: cold start
        r3 = m.RoomTemp()
        assert not r3.restore((0.4675, 0.6, 0.3), bad) and not r3.restored
        assert r3.estimate(30.0, None) == 30.0


def _warm_clock(make_emu):
    emu = make_emu(rtc_time=DT(2026, 1, 10, 12, 0, 0),
                   settings=settings(temp_color_enabled=True, display_default_color="120,0,210",
                                     display_stopwatch_color="255,110,10"))  # blue would stop the cold tint
    emu.hw.rtc.regs[0x1A], emu.hw.rtc.regs[0x1B] = 15, 0
    for _ in range(6):                                        # 1 h in steps (FirmwareHang guard)
        emu.run(600)
    return emu


def test_restart_continues_the_estimate(make_emu):
    """2026-12-19: after a firmware update the estimate read ~30 °C (board warm, model cold)."""
    emu = _warm_clock(make_emu)
    before = status(emu)["room_temp"]
    assert before < 15 - 5                                    # an hour of heat subtracted
    emu.power_cycle(off_seconds=5)
    emu.run(35)
    after = status(emu)["room_temp"]
    assert abs(after - before) < 0.3                          # continued, not a cold start (would be 15)
    assert emu.display.color != (120, 0, 210)                 # and the tint needs no 45 min wait


def test_long_off_restarts_cool(make_emu):
    emu = _warm_clock(make_emu)
    before = status(emu)["room_temp"]
    emu.power_cycle(off_seconds=3 * 3600)                     # the board cooled down meanwhile
    emu.run(35)
    after = status(emu)["room_temp"]
    assert 15 - after < 0.02 * (15 - before)


def test_temperature_screen_shows_the_estimate_right_after_a_cold_start(make_emu):
    """2026-12-19: "Default use: Temperature" showed --°C for 45 min after a cold start."""
    emu = make_emu(rtc_time=DT(2026, 1, 10, 12, 0, 0), settings=settings(idle_screen="thermometer"))
    emu.hw.rtc.regs[0x1A], emu.hw.rtc.regs[0x1B] = 24, 0
    emu.run(5)
    assert "--" in emu.display.text                           # nothing measured yet
    emu.run(35)
    assert emu.display.text.replace(" ", "").startswith("24")  # cold board: the sensor's value
