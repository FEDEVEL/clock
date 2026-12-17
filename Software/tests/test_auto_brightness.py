"""Automatic brightness: follows the room light smoothly instead of three fixed levels."""
import pytest

from .conftest import DT, settings
from .test_lightsensor_pullup import lightsensor, reading


def auto_settings(**kw):
    kw.setdefault("auto_brightness", True)
    kw.setdefault("hw_ldr_pullup_kohm", 100)
    kw.setdefault("keep_color_when_dim", False)
    return settings(**kw)


@pytest.mark.parametrize("r, b", [(2, 0.6), (20, 0.4), (110, 0.25), (500, 0.06), (3000, 0.01),
                                  (0.5, 0.6), (20000, 0.01)])
def test_curve_points_and_ends(r, b):
    assert lightsensor().auto_target(r) == pytest.approx(b)


def test_curve_is_smooth_and_monotonic():
    m = lightsensor()
    rs = [1.5 * 1.1 ** i for i in range(80)]   # 1.5 kOhm ... ~3 MOhm
    bs = [m.auto_target(r) for r in rs]
    assert all(a >= b for a, b in zip(bs, bs[1:]))
    assert max(a / b for a, b in zip(bs, bs[1:])) < 1.25   # no steps


def test_offset_doubles_and_clamps():
    m = lightsensor()
    assert m.auto_target(110, 1) == pytest.approx(0.5)
    assert m.auto_target(110, -1) == pytest.approx(0.125)
    assert m.auto_target(2, 4) == 1.0
    assert m.auto_target(3000, -4) == pytest.approx(m.AUTO_MIN)


def run(make_emu, ldr_k, seconds=2, **kw):
    emu = make_emu(rtc_time=DT(2026, 1, 10, 12, 0), settings=auto_settings(**kw),
                   light=reading(100, ldr_k))
    emu.run(seconds)
    return emu


@pytest.mark.parametrize("ldr_k, b", [(110, 0.25), (500, 0.06), (20, 0.4)])
def test_display_follows_room(make_emu, ldr_k, b):
    assert run(make_emu, ldr_k).display.brightness == pytest.approx(b, rel=0.03)


def test_offset_setting(make_emu):
    assert run(make_emu, 110, brightness_offset=-1).display.brightness == pytest.approx(0.125, rel=0.03)


def test_off_by_default_uses_levels(make_emu):
    emu = make_emu(rtc_time=DT(2026, 1, 10, 12, 0), settings=settings(keep_color_when_dim=False), light=40000)
    emu.run(1)
    assert emu.display.brightness == pytest.approx(0.05)


def test_brighter_quickly_darker_slowly(make_emu):
    emu = run(make_emu, 500)                       # dim room: 0.06
    emu.set_light(reading(100, 110))               # lamp on: 0.25 within seconds
    emu.run(10)
    assert emu.display.brightness == pytest.approx(0.25, rel=0.05)
    emu.set_light(reading(100, 500))               # lamp off: goes down slowly
    emu.run(5)
    assert emu.display.brightness > 0.15
    emu.run(150)
    assert emu.display.brightness == pytest.approx(0.06, rel=0.05)


def test_short_shadow_barely_changes_it(make_emu):
    emu = run(make_emu, 110)
    emu.set_light(reading(100, 3000))              # hand over the sensor for 2 s
    emu.run(2)
    emu.set_light(reading(100, 110))
    emu.run(1)
    assert emu.display.brightness > 0.2


def test_settings_round_trip(make_emu):
    emu = run(make_emu, 110, brightness_offset=0.5)
    emu.received_json()
    emu.send({"command": "get_settings"})
    emu.run(0.3)
    got = [r for r in emu.received_json() if "settings" in r][-1]["settings"]
    assert got["auto_brightness"] is True and got["brightness_offset"] == 0.5


@pytest.mark.parametrize("ldr_k, b", [(500, 0.06), (20, 0.4)])
def test_timer_and_stopwatch_follow_the_room_too(make_emu, ldr_k, b):
    """They used the fixed 'normal' level: bright in a dark bedroom, dim in daylight."""
    from .test_control import cmd
    emu = run(make_emu, ldr_k)
    cmd(emu, {"command": "timer", "action": "start", "seconds": 300})
    emu.run(2)
    assert emu.display.brightness == pytest.approx(b, rel=0.03)
    cmd(emu, {"command": "stopwatch", "action": "start"})
    emu.run(2)
    assert emu.display.brightness == pytest.approx(b, rel=0.03)


def emu_store_module():
    import importlib.util, os
    spec = importlib.util.spec_from_file_location("fdvl_store_b", os.path.join(os.path.dirname(__file__), "..", "RP2040 Files", "fdvl_store.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_dark_start_uses_the_remembered_pullup(make_emu):
    """2026-12-17: board 1 (100k) restarted in a dark room, could not detect its pull-up, took 10k
    and was 10x too bright. Now the pull-up detected at an earlier start is used."""
    from tests.conftest import DT
    emu = make_emu(rtc_time=DT(2026, 12, 17, 20, 0, 0), light=61000)   # the emulator never detects
    emu.run(2)
    assert cmd_info(emu)["hw"]["ldr_pullup_used_kohm"] == 10
    st = emu_store_module().Store(emu.nvm)
    st.set_hw("ldr_kohm", 100)            # as if detected at an earlier start
    emu.power_cycle()
    emu.run(3)
    hw = cmd_info(emu)["hw"]
    assert hw["ldr_pullup_detected_kohm"] is None
    assert hw["ldr_pullup_remembered_kohm"] == 100 and hw["ldr_pullup_used_kohm"] == 100


def cmd_info(emu):
    import json
    emu.hw.serial_tx.clear()
    emu.send(b'{"command": "get_info"}\n')
    emu.run(0.5)
    for line in bytes(emu.hw.serial_tx).decode().splitlines():
        if line.startswith("{") and '"hw"' in line:
            return json.loads(line)
    raise AssertionError("no get_info reply")
