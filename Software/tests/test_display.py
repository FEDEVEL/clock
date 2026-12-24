"""Clock face: colors, night color window, brightness from the light sensor, colon."""

import pytest

from .conftest import DT, assert_alive, settings

DEFAULT = (50, 100, 25)
NIGHT = (255, 0, 0)


@pytest.mark.parametrize("now,night", [
    ((21, 59), False),
    ((22, 0), True),    # window start is inclusive
    ((23, 30), True),
    ((0, 0), True),
    ((3, 0), True),
    ((4, 59), True),
    ((5, 0), False),    # window end is exclusive: at 05:00 the normal color is back
    ((12, 0), False),
])
def test_night_color_window_over_midnight(make_emu, now, night):
    emu = make_emu(rtc_time=DT(2026, 1, 10, *now, 20), settings=settings())
    emu.run(1.5)
    assert emu.display.digits_str == "{:02d}{:02d}".format(*now)
    assert emu.display.color == (NIGHT if night else DEFAULT)


@pytest.mark.parametrize("now,night", [((1, 29), False), ((1, 30), True), ((3, 45), True),
                                       ((6, 14), True), ((6, 15), False), ((6, 30), False)])
def test_night_color_window_with_minutes(make_emu, now, night):
    cfg = settings(night_color_hours_start=1, night_color_minutes_start=30,
                   night_color_hours_end=6, night_color_minutes_end=15)
    emu = make_emu(rtc_time=DT(2026, 1, 10, *now, 20), settings=cfg)
    emu.run(1.5)
    assert emu.display.color == (NIGHT if night else DEFAULT)


def test_night_color_switches_while_running(make_emu):
    emu = make_emu(rtc_time=DT(2026, 1, 10, 21, 59, 50), settings=settings())
    emu.run(5)
    assert emu.display.color == DEFAULT
    emu.run(10)
    assert emu.display.digits_str == "2200"
    assert emu.display.color == NIGHT


@pytest.mark.parametrize("adc,brightness", [(10000, 0.1), (40000, 0.05), (60000, 0.02)])
def test_brightness_follows_light_sensor(make_emu, adc, brightness):
    # (keep_color_when_dim off: this test checks the light sensor levels only)
    emu = make_emu(rtc_time=DT(2026, 1, 10, 12, 0), settings=settings(keep_color_when_dim=False), light=adc)
    emu.run(1)
    assert emu.display.brightness == pytest.approx(brightness)


@pytest.mark.parametrize("adc,brightness", [(10000, 0.1), (40000, 0.05), (60000, 0.02)])
def test_brightness_defaults_when_settings_file_lacks_thresholds(make_emu, adc, brightness):
    cfg = settings(keep_color_when_dim=False)
    del cfg["light_sensor_bright_threshold"], cfg["light_sensor_dark_threshold"]
    emu = make_emu(rtc_time=DT(2026, 1, 10, 12, 0), settings=cfg, light=adc)
    emu.run(1)
    assert emu.display.brightness == pytest.approx(brightness)


def test_brightness_has_hysteresis(make_emu):
    emu = make_emu(rtc_time=DT(2026, 1, 10, 12, 0), settings=settings(keep_color_when_dim=False), light=40000)
    emu.run(1)
    emu.set_light(49500)  # just over the dark threshold, inside the margin
    emu.run(1)
    assert emu.display.brightness == pytest.approx(0.05)
    emu.set_light(52000)
    emu.run(1)
    assert emu.display.brightness == pytest.approx(0.02)
    emu.set_light(48500)  # back under the threshold but inside the margin
    emu.run(1)
    assert emu.display.brightness == pytest.approx(0.02)


def test_colon_blinks_when_not_always_on(make_emu):
    emu = make_emu(rtc_time=DT(2026, 1, 10, 12, 0), settings=settings(dots_always_on=False))
    emu.run(1)
    seen = set()
    for _ in range(12):
        emu.run(0.25)
        seen.add(emu.display.colon_on)
    assert seen == {True, False}
    assert_alive(emu)


def test_colon_always_on(make_emu):
    emu = make_emu(rtc_time=DT(2026, 1, 10, 12, 0), settings=settings(dots_always_on=True))
    emu.run(1)
    for _ in range(12):
        emu.run(0.25)
        assert emu.display.colon_on


def test_rainbow_while_bottom_held(make_emu):
    emu = make_emu(rtc_time=DT(2026, 1, 10, 12, 34), settings=settings())
    emu.run(1)
    emu.hold("BOTTOM")
    emu.run(1.5)
    assert emu.display.color == "mixed"
    assert emu.display.digits_str == "1234"
    emu.release("BOTTOM")
    emu.run(0.5)
    assert emu.display.color == DEFAULT
    assert_alive(emu)


def test_spare_led_stays_off(make_emu):
    emu = make_emu(rtc_time=DT(2026, 1, 10, 12, 34), settings=settings())
    emu.run(2)
    assert emu.display.aux == (0, 0, 0)


def test_dim_default_color_keeps_its_blue(make_emu):
    """(50,100,25) at 0.02 would show (1,2,0): blue lost, color turns green. The floor keeps blue >= 1."""
    emu = make_emu(rtc_time=DT(2026, 1, 10, 12, 0), settings=settings(), light=60000)
    emu.run(1)
    assert emu.display.brightness == pytest.approx(11 / 256)   # 25 * 11 >= 256: one step of the LEDs
    assert int(25 * emu.display.brightness + 1e-9) >= 1


def test_minimum_brightness(make_emu):
    emu = make_emu(rtc_time=DT(2026, 1, 10, 12, 0), settings=settings(min_brightness=0.07), light=60000)
    emu.run(1)
    assert emu.display.brightness == pytest.approx(0.07)


@pytest.mark.parametrize("usb", [True, False])
def test_current_limit_dims_only_heavy_frames(make_emu, usb):
    # white "08:08" at full brightness: S = 28 LEDs x 3 = 84 channel units, ~990 mA
    emu = make_emu(rtc_time=DT(2026, 1, 10, 8, 8), light=10000,
                   settings=settings(bright_brightness=1.0, display_default_color="255,255,255", dots_always_on=True))
    emu.fake["supervisor"].runtime.usb_connected = usb
    emu.run(1)
    st = emu.fw("display").shown()
    lit = 6 + 7 + 2 + 6 + 7  # "08:08": 0, 8, colon, 0, 8
    if usb:
        # on a computer it is dimmed: the limiter keeps (model x 1.05 + 10 mA) at 500 mA
        assert st["limited"] is True
        assert st["total_ma"] * 1.05 + 10 == pytest.approx(500, abs=2)
        assert emu.display.brightness == pytest.approx(st["units"] / (lit * 3), rel=1e-3)
    else:
        # a charger (1.5 A) allows it at full brightness
        assert st["limited"] is False and emu.display.brightness == pytest.approx(1.0)
        assert st["units"] == pytest.approx(lit * 3, rel=1e-3)
    # a dim frame is not touched
    emu2 = make_emu(rtc_time=DT(2026, 1, 10, 12, 0), settings=settings(bright_brightness=0.1), light=10000)
    emu2.run(1)
    assert emu2.fw("display").shown()["limited"] is False
    assert emu2.display.brightness == pytest.approx(0.1)


@pytest.mark.parametrize("usb, cap", [(True, 500), (False, 1500)])
def test_no_setting_or_test_command_can_exceed_the_hard_current_caps(make_emu, usb, cap):
    import json as _json
    from .test_settings import get_settings
    emu = make_emu(rtc_time=DT(2026, 1, 10, 12, 0), light=10000, settings=settings())
    emu.fake["supervisor"].runtime.usb_connected = usb
    emu.run(1)
    # settings above the caps are refused and the old ones are kept
    for key, value in (("current_limit_pc_ma", 501), ("current_limit_charger_ma", 1501)):
        emu.received_json()
        emu.send({"command": "set_settings", key: value})
        emu.run(0.5)
        assert any(r.get("ok") is False for r in emu.received_json())
    got = get_settings(emu)
    assert got["current_limit_pc_ma"] == 500 and got["current_limit_charger_ma"] == 1500
    # the test command at full white, all segments on, is still held at the cap
    emu.send({"command": "test_display", "brightness": 1.0, "color": "255,255,255", "all_on": True})
    emu.run(0.5)
    st = emu.fw("display").shown()
    # on a computer it is held at 500 mA; on a charger all white (~1.1 A) is already under 1.5 A
    assert st["limited"] is usb and st["total_ma"] * 1.05 + 10 <= cap + 1
    # even a settings file edited by hand cannot raise the cap
    disp = emu.fw("display")
    disp.CURRENT_LIMIT_PC_MA = disp.CURRENT_LIMIT_CHARGER_MA = 3000
    assert disp.current_limit_ma() == cap


def test_single_led_test_command_lights_only_those_leds_and_keeps_the_cap(make_emu):
    emu = make_emu(rtc_time=DT(2026, 1, 10, 12, 0), settings=settings())
    emu.run(1)
    emu.received_json()
    emu.send({"command": "test_leds", "leds": [[0, 255, 0, 0], [30, 0, 0, 7]]})
    emu.run(0.3)
    disp = emu.fw("display")
    assert [tuple(p) for p in disp.pixels1][0] == (255, 0, 0)
    assert sum(sum(p) for p in list(disp.pixels1)[1:]) == 0
    assert tuple(disp.pixels2[2]) == (0, 0, 7)
    assert disp.pixels1.brightness == pytest.approx(1.0)
    # all 31 LEDs white is still held under the cap
    emu.send({"command": "test_leds", "leds": [[i, 255, 255, 255] for i in range(31)]})
    emu.run(0.3)
    st = disp.shown()
    assert st["limited"] is True and st["total_ma"] <= 500
    # bad entries are refused, null ends the test
    emu.received_json()
    emu.send({"command": "test_leds", "leds": [[31, 1, 1, 1]]})
    emu.run(0.3)
    assert any(r.get("ok") is False for r in emu.received_json())
    emu.send({"command": "test_leds", "leds": None})
    emu.run(1.5)
    assert disp.pixel_override is None and sum(sum(p) for p in disp.pixels1) > 0


def test_power_model_matches_the_joulescope_measurements(make_emu):
    import types
    emu = make_emu(rtc_time=DT(2026, 1, 10, 12, 0), settings=settings())
    emu.run(0.5)
    disp_mod = types.SimpleNamespace(**type(emu.fw("display"))._show.__globals__)  # firmware module
    # measured on the real clock with the Joulescope (2026-12-21, whole clock): black 54.8 mA,
    # 1 red at 255 = 65.9, 16 red at 255 = 234.2, 24 red at 100 = 160.2, 10 white at 40 = 107.5
    for units, ma in ((0, 54.8), (1, 65.9), (16, 234.2), (24 * 100 / 255, 160.2), (30 * 40 / 255, 107.5)):
        assert disp_mod.BASE_MA + disp_mod.led_ma(units) == pytest.approx(ma, abs=1.5)
    # the limiter's allowance is safe: estimate x 1.05 + 10 stays at or under the limit
    for limit in (150, 500, 1000, 1500):
        u = disp_mod.max_units(limit)
        assert (disp_mod.BASE_MA + disp_mod.led_ma(u)) * 1.05 + 10 <= limit + 1e-6
    assert disp_mod.max_units(50) == 0
    # the room-temperature model keeps the current it was calibrated with
    assert disp_mod.led_heat_ma(1.0) == pytest.approx(17.7, abs=0.1)


@pytest.mark.parametrize("screen", ["time", "calendar", "thermometer"])
def test_brightness_settings_work_on_every_idle_screen(make_emu, screen):
    # the text screens ignored the fixed levels and ran at full brightness (Robert, 2026-12-23)
    emu = make_emu(rtc_time=DT(2026, 1, 10, 12, 0), light=30000,
                   settings=settings(idle_screen=screen, auto_brightness=False))
    emu.run(1)
    for b in (0.3, 0.06):
        emu.send({"command": "preview_settings", "bright_brightness": b, "normal_brightness": b, "dark_brightness": b})
        emu.run(1)
        assert emu.display.brightness == pytest.approx(b, abs=1e-3)
    # automatic: one step darker = half as bright
    emu.send({"command": "preview_settings", "auto_brightness": True, "brightness_offset": 0})
    emu.run(1)
    before = emu.display.brightness
    emu.send({"command": "preview_settings", "auto_brightness": True, "brightness_offset": -1})
    emu.run(1)
    assert emu.display.brightness == pytest.approx(before / 2, rel=0.05)


@pytest.mark.parametrize("color, floor", [("255,103,10", 3 / 256), ("50,100,25", 11 / 256), ("255,25,0", 11 / 256)])
def test_a_trace_of_color_does_not_block_dimming(make_emu, color, floor):
    # Candle (blue 10) stayed at 0.1 in a dark room, whatever the slider said (Robert, 2026-12-23)
    emu = make_emu(rtc_time=DT(2026, 1, 10, 12, 0), light=62300,
                   settings=settings(display_default_color=color, auto_brightness=False, idle_screen="calendar",
                                     bright_brightness=0.001, normal_brightness=0.001, dark_brightness=0.001))
    emu.run(1)
    assert emu.display.brightness == pytest.approx(floor, rel=1e-3)


def test_no_color_goes_black_when_dim(make_emu):
    # the LED library rounds down in 256 steps: 0.0067 was black on the real clock (measured 2026-12-23)
    for color in ("255,103,10", "0,120,40", "20,0,0"):
        for keep in (True, False):
            emu = make_emu(rtc_time=DT(2026, 1, 10, 12, 0), light=62300,
                           settings=settings(display_default_color=color, auto_brightness=False, keep_color_when_dim=keep,
                                             bright_brightness=0.001, normal_brightness=0.001, dark_brightness=0.001))
            emu.run(1)
            top = max(int(c) for c in color.split(","))
            assert top * int(emu.display.brightness * 256) >= 256, (color, keep, emu.display.brightness)


def test_minimum_brightness_day_and_night(make_emu):
    """Never darker than the user's minimum; the night hours have their own (Robert, 2026-12-24)."""
    dark = dict(min_brightness=0.1, min_brightness_night=0.02, auto_brightness=True, brightness_offset=-3,
                night_color_hours_start=22, night_color_minutes_start=0, night_color_hours_end=5, night_color_minutes_end=0)
    for screen in ("time", "calendar", "thermometer"):
        for utc, want in ((12, 0.1), (22, 0.02)):            # local time = one hour later
            emu = make_emu(rtc_time=DT(2026, 1, 10, utc, 30), settings=settings(idle_screen=screen, **dark), light=63300)
            emu.run(2)
            assert emu.display.brightness == pytest.approx(want), (screen, utc)
    emu.send({"command": "preview_settings", "min_brightness_night": 0.3})
    emu.run(1)
    assert emu.display.brightness == pytest.approx(0.3)


def test_minimum_at_night_defaults_to_the_minimum(make_emu):
    old = settings(min_brightness=0.07)
    old.pop("min_brightness_night", None)
    emu = make_emu(rtc_time=DT(2026, 1, 10, 22, 30), settings=old, light=63300)
    emu.run(1)
    assert emu.display.brightness == pytest.approx(0.07)


def test_minimum_preview_shows_it_in_daylight(make_emu):
    emu = make_emu(rtc_time=DT(2026, 1, 10, 12, 0), light=2000,
                   settings=settings(auto_brightness=True, display_night_color="255,0,0", display_default_color="0,120,40"))
    emu.run(2)
    before = emu.display.brightness
    assert before > 0.2
    emu.send({"command": "preview_settings", "min_brightness_night": 0.02, "show_minimum": "night"})
    emu.run(1)
    assert emu.display.brightness == pytest.approx(0.02) and emu.display.color == (255, 0, 0)
    emu.send({"command": "preview_settings", "min_brightness": 0.05, "show_minimum": "day"})
    emu.run(1)
    assert emu.display.brightness == pytest.approx(0.05) and emu.display.color == (0, 120, 40)
    emu.send({"command": "preview_settings", "end": True})
    emu.run(1)
    assert emu.display.brightness == pytest.approx(before, rel=0.1)
    emu.send({"command": "preview_settings", "show_minimum": "night"})   # the page disappears: ends by itself
    emu.run(135)
    assert emu.display.color == (0, 120, 40) and emu.display.brightness == pytest.approx(before, rel=0.1)
