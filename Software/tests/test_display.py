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
    emu = make_emu(rtc_time=DT(2026, 1, 10, 12, 0), settings=settings(), light=adc)
    emu.run(1)
    assert emu.display.brightness == pytest.approx(brightness)


@pytest.mark.parametrize("adc,brightness", [(10000, 0.1), (40000, 0.05), (60000, 0.02)])
def test_brightness_defaults_when_settings_file_lacks_thresholds(make_emu, adc, brightness):
    cfg = settings()
    del cfg["light_sensor_bright_threshold"], cfg["light_sensor_dark_threshold"]
    emu = make_emu(rtc_time=DT(2026, 1, 10, 12, 0), settings=cfg, light=adc)
    emu.run(1)
    assert emu.display.brightness == pytest.approx(brightness)


def test_brightness_has_hysteresis(make_emu):
    emu = make_emu(rtc_time=DT(2026, 1, 10, 12, 0), settings=settings(), light=40000)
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
