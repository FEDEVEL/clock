"""Feature 24: optional quiet chimes when the wake bar is full and when the bedtime bar starts."""

from .conftest import DT, assert_alive, settings

WAKE_TONES = [1568, 2093]
BED_TONES = [2093, 1568]


def chime_settings(**kw):
    base = dict(wake_enabled=True, wake_hour=6, wake_minute=30, chime_wake=True,
                bedtime_enabled=True, night_color_hours_start=22, night_color_minutes_start=0,
                night_color_hours_end=6, bedtime_window_minutes=60, chime_bedtime=True)
    base.update(kw)
    return settings(**base)


def start(make_emu, h, m, s, **kw):
    emu = make_emu(rtc_time=DT(2026, 1, 10, h, m, s), settings=chime_settings(**kw))
    emu.run(0.5)
    return emu


def tones(emu, since=0.0):
    return [f for _, _, f in emu.beeps(since)]


def test_wake_chime_once_at_the_wake_time(make_emu):
    emu = start(make_emu, 6, 29, 50)
    emu.run(5)
    assert tones(emu) == []
    emu.run(10)  # 6:30:05
    assert tones(emu) == WAKE_TONES
    b = emu.beeps()
    assert all(end is not None and end - t < 0.3 for t, end, _ in b), "short tones"
    emu.run(120)
    assert tones(emu) == WAKE_TONES, "only once"
    assert [e["which"] for e in emu.fw("settings_manager").events.events() if e.get("event") == "chime"] == ["wake"]
    assert_alive(emu)


def test_bedtime_chime_when_the_bar_starts(make_emu):
    emu = start(make_emu, 20, 59, 55)
    emu.run(10)
    assert tones(emu) == BED_TONES


def test_quiet_by_default_duty(make_emu):
    emu = start(make_emu, 6, 29, 58)
    emu.run(4)
    duties = {d for _, d, _ in emu.hw.buzzer_log if d}
    assert duties and max(duties) <= 0.02 * 65535, duties  # volume 3 = 1.5 % duty


def test_no_chime_when_started_inside_the_minute(make_emu):
    emu = start(make_emu, 6, 30, 10)
    emu.run(60)
    assert tones(emu) == []


def test_no_chime_when_the_time_is_set_into_the_minute(make_emu):
    emu = start(make_emu, 12, 0, 0)
    emu.run(2)
    emu.set_rtc(DT(2026, 1, 10, 6, 30, 1))
    emu.run(70)
    assert tones(emu) == []


def test_off_by_default(make_emu):
    emu = start(make_emu, 6, 29, 55, chime_wake=False, chime_bedtime=False)
    emu.run(10)
    assert tones(emu) == []
    s = settings()
    emu2 = make_emu(rtc_time=DT(2026, 1, 10, 6, 29, 55), settings=dict(s, wake_enabled=True, wake_hour=6, wake_minute=30))
    emu2.run(10)
    assert tones(emu2) == []


def test_no_chime_when_the_bar_is_off(make_emu):
    emu = start(make_emu, 6, 29, 55, wake_enabled=False)
    emu.run(10)
    assert tones(emu) == []


def test_test_chime_command(make_emu):
    emu = start(make_emu, 12, 0, 0)
    emu.received_json()
    emu.send({"command": "test_chime", "which": "bedtime", "volume": 10})
    emu.run(1)
    r = [x for x in emu.received_json() if x.get("command") == "test_chime"][-1]
    assert r["ok"] is True
    assert tones(emu) == BED_TONES
    assert max(d for _, d, _ in emu.hw.buzzer_log) == 32767  # volume 10 = the loudest (50 %)
    emu.send({"command": "test_chime", "which": "x"})
    emu.run(0.5)
    assert [x for x in emu.received_json() if x.get("command") == "test_chime"][-1]["ok"] is False


def test_timer_alarm_wins_over_a_chime(make_emu):
    emu = start(make_emu, 12, 0, 0)
    buzzer = emu.fw("buzzer")
    emu.send({"command": "test_chime", "which": "wake"})
    emu.run(0.05)
    buzzer.alarm()
    emu.run(3)
    freqs = tones(emu)
    assert freqs[-1] == 2300  # the alarm plays at its own frequency
