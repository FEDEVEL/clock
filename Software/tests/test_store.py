"""Power-safe store (fdvl_store): settings, time zone and events in the nvm sector, never in files.

2026-12-13, PPK2 test: cutting the power while settings.txt was being saved destroyed the whole
CIRCUITPY file system (code.py included) in 2 of 8 cuts. These tests check that the store survives
a power cut at ANY byte of ANY write, and that the firmware never writes the file system any more.
"""
import datetime
import importlib.util
import json
import os
import random

import pytest

from .conftest import DT, assert_alive, settings

HERE = os.path.dirname(__file__)


def store_module():
    spec = importlib.util.spec_from_file_location("fdvl_store_t", os.path.join(HERE, "..", "RP2040 Files", "fdvl_store.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


fs = store_module()


class PowerCut(Exception):
    pass


class Flash:
    """microcontroller.nvm on the RP2040 (CircuitPython 9): a write that only clears bits is
    programmed directly; anything else erases the whole 4 KB sector and programs it again.
    cut_at: the power fails at that step (one step per byte erased or programmed) and leaves
    the byte being worked on half done, like real flash."""

    def __init__(self, size=4096, cut_at=None, rng=None):
        self.mem = bytearray(b"\xff" * size)
        self.cut_at = cut_at
        self.steps = 0
        self.cut_in = None
        self.erases = 0
        self.rng = rng or random.Random(1)

    def __len__(self):
        return len(self.mem)

    def __getitem__(self, key):
        return bytes(self.mem[key])

    def _step(self, phase):
        self.steps += 1
        if self.cut_at is not None and self.steps >= self.cut_at:
            self.cut_in = phase
            self.cut_at = None
            raise PowerCut()

    def _program(self, start, data, phase):
        for i, b in enumerate(data):
            try:
                self._step(phase)
            except PowerCut:
                self.mem[start + i] &= b | self.rng.randrange(256)  # half programmed: some bits cleared
                raise
            self.mem[start + i] &= b

    def __setitem__(self, key, data):
        start = key.start or 0
        data = bytes(data)
        old = self.mem[start:start + len(data)]
        if all((~o & n) & 0xFF == 0 for o, n in zip(old, data)):
            self._program(start, data, "append")
            return
        image = bytearray(self.mem)
        image[start:start + len(data)] = data
        self.erases += 1
        for i in range(len(self.mem)):
            try:
                self._step("rewrite")
            except PowerCut:
                for j in range(i, len(self.mem)):  # the rest: anything between old and erased
                    self.mem[j] |= self.rng.randrange(256) if j < i + 64 else 0
                raise
            self.mem[i] = 0xFF
        self._program(0, image, "rewrite")


def tz_text(n):
    return json.dumps({"name": "Zone/X", "offset": 60, "changes": [[14325180 + i * 300000, 60 + 60 * (i % 2)] for i in range(n)]})


def boot_event(i):
    return json.dumps({"gap_s": i, "run": "STARTUP", "osf": False, "up": 2, "reset": "RESET_PIN",
                       "t": "2026-12-13 12:{:02d}:00".format(i % 60), "pfail": True, "last_ma": 190,
                       "event": "boot", "guess": "power dip while running", "last_brightness": 0.5})


def random_op(rng, i):
    k = rng.random()
    if k < 0.45:
        return ("event", boot_event(i))
    if k < 0.75:
        return ("settings", {"normal_brightness": round(rng.random(), 3), "wake_hour": rng.randrange(24),
                             "display_default_color": "{},{},{}".format(i % 256, 2, 3)})
    if k < 0.9:
        return ("tz", rng.choice(["", tz_text(40), tz_text(rng.randrange(1, 100))]))
    return ("clear", None)


def apply(store, op):
    kind, value = op
    if kind == "event":
        store.add_event(value)
    elif kind == "settings":
        store.set_settings(value)
    elif kind == "tz":
        store.set_tz(value)
    else:
        store.clear_events()


def snapshot(store):
    return store.settings, store.tz, list(store.events)


def test_values_survive_a_restart_and_the_log_rewrites_itself():
    f = Flash()
    s = fs.Store(f)
    assert not s.valid
    s.rewrite()
    s.set_settings({"wake_hour": 6})
    s.set_tz(tz_text(40))
    for i in range(200):
        s.add_event(boot_event(i))
    s.set_settings({"wake_hour": 7})
    again = fs.Store(f)
    assert again.valid and again.damaged == 0
    assert again.settings == {"wake_hour": 7}
    assert again.tz == tz_text(40)
    assert again.events and again.events == s.events[-len(again.events):]
    assert json.loads(again.events[-1])["gap_s"] == 199
    assert 5 <= len(again.events) <= fs.MAX_EVENTS
    # appends need no erase: 200 events + 3 values cost only a few dozen sector erases
    assert f.erases < 60


@pytest.mark.parametrize("seed", range(40))
def test_a_power_cut_at_any_byte_keeps_the_old_or_the_new_values(seed):
    """Run random writes, cut the power at a random byte, restart: the store must load without an
    error and hold the values from just before or just after the interrupted write. Only a cut
    while the whole sector is rewritten (erase) may lose them (then settings.txt / defaults)."""
    rng = random.Random(seed)
    cuts = {"append": 0, "rewrite": 0, None: 0}
    for trial in range(25):
        f = Flash(rng=rng)
        s = fs.Store(f)
        s.rewrite()
        ops = [random_op(rng, i) for i in range(rng.randrange(1, 40))]
        for op in ops[:-1]:
            apply(s, op)
        before = snapshot(s)
        dry = Flash()  # how many steps does the last write take?
        dry.mem[:] = f.mem
        apply(fs.Store(dry), ops[-1])
        f.cut_at = f.steps + 1 + rng.randrange(dry.steps)
        try:
            apply(s, ops[-1])
        except PowerCut:
            pass
        f.cut_at = None  # the write may have finished before the cut point
        after = snapshot(s)
        cut_in = f.cut_in
        cuts[cut_in] += 1
        loaded = fs.Store(f)  # must never raise
        got = snapshot(loaded)
        if cut_in is None:  # the write finished before the cut
            assert got[0] == after[0] and got[1] == after[1]
        elif cut_in == "append":
            assert got[0] in (before[0], after[0]), (got[0], before[0], after[0])
            assert got[1] in (before[1], after[1])
        else:  # during the sector rewrite: a value is right or missing, never wrong
            assert not loaded.valid or got[0] in (before[0], after[0], None)
            assert not loaded.valid or got[1] in (before[1], after[1], None)
        for e in got[2]:
            assert e in before[2] + after[2]
        # and it keeps working afterwards
        loaded.set_settings({"wake_hour": 5})
        loaded.add_event(boot_event(999))
        final = fs.Store(f)
        assert final.valid and final.damaged == 0
        assert final.settings == {"wake_hour": 5}
        assert json.loads(final.events[-1])["gap_s"] == 999
    assert cuts[None] == 0 and cuts["append"] >= 5, cuts  # every cut really hit a write


@pytest.mark.parametrize("seed", range(20))
def test_any_garbage_in_the_nvm_is_survived(seed):
    rng = random.Random(seed)
    f = Flash()
    s = fs.Store(f)
    s.rewrite()
    for i in range(30):
        apply(s, random_op(rng, i))
    for _ in range(rng.randrange(1, 40)):  # flip random bits
        f.mem[rng.randrange(len(f.mem))] ^= 1 << rng.randrange(8)
    if seed % 4 == 0:
        f.mem[:] = bytes(rng.randrange(256) for _ in range(len(f.mem)))
    loaded = fs.Store(f)  # never raises
    loaded.set_settings({"wake_hour": 4})
    assert fs.Store(f).settings == {"wake_hour": 4}


def test_too_large_values_are_refused_and_change_nothing():
    f = Flash()
    s = fs.Store(f)
    s.rewrite()
    s.set_settings({"wake_hour": 6})
    with pytest.raises(ValueError):
        s.set_tz(tz_text(300))
    assert fs.Store(f).tz is None and fs.Store(f).settings == {"wake_hour": 6}


# ---------------------------------------------------------------- firmware (emulator)
def fs_snapshot(emu):
    return dict(emu.hw.fs)


def test_old_files_are_taken_over_on_the_first_start(make_emu):
    tz = {"name": "Europe/Bratislava", "offset": 60, "changes": [[14325180, 120], [14637660, 60]]}
    emu = make_emu(rtc_time=DT(2026, 1, 10, 11, 0), settings=settings(display_default_color="1,2,3"), start=False)
    emu.hw.fs["/timezone.json"] = json.dumps(tz)
    emu.hw.fs["/events.txt"] = "\n".join(boot_event(i) for i in range(3)) + "\n"
    emu._start_firmware()
    emu.run(2)
    assert_alive(emu)
    st = emu.stored()
    assert json.loads(st.tz) == tz
    assert [e["gap_s"] for e in emu.stored_events()[:3]] == [0, 1, 2]
    assert emu.stored_events()[-1]["event"] == "boot"
    assert emu.stored_settings()["display_default_color"] == "1,2,3"
    assert emu.display.digits_str == "1200"  # UTC 11:00 + 1 h from the table


def test_firmware_never_writes_the_file_system(make_emu):
    """Boot, save settings, sync time with a zone, go back to legacy time, log and clear events,
    restart: the file system must not change at all (only the nvm store may)."""
    emu = make_emu(rtc_time=DT(2026, 1, 10, 11, 0), settings=settings(display_default_color="1,2,3"))
    emu.run(2)
    files_before = fs_snapshot(emu)
    nvm_after_boot = bytes(emu.nvm)
    assert emu.stored_settings()["display_default_color"] == "1,2,3"  # taken over from settings.txt
    assert emu.fw("store").migrated
    emu.send(dict(settings(display_default_color="10,20,30"), command="set_settings"))
    emu.run(0.5)
    emu.send({"command": "set_timezone", "name": "Europe/Bratislava", "offset": 60,
              "changes": [[14325180, 120], [14637660, 60]],
              "tm_year": 2026, "tm_mon": 1, "tm_mday": 10, "tm_hour": 10, "tm_min": 0, "tm_sec": 0, "tm_wday": 6})
    emu.run(1.5)
    emu.send({"command": "set_time", "tm_year": 2026, "tm_mon": 1, "tm_mday": 10, "tm_hour": 11,
              "tm_min": 0, "tm_sec": 0, "tm_wday": 6})
    emu.run(1.5)
    emu.send({"command": "clear_events"})
    emu.run(0.5)
    emu.power_cycle(1.0, "RESET_PIN")
    emu.run(11)  # the boot event is stored 10 s after the start
    assert_alive(emu)
    assert fs_snapshot(emu) == files_before
    assert bytes(emu.nvm) != nvm_after_boot
    assert emu.stored_settings()["display_default_color"] == "10,20,30"
    assert not emu.fw("store").migrated  # read from the store this time, not the files
    assert [e["event"] for e in emu.stored_events()] == ["boot"]  # cleared, then this start


def test_lost_store_falls_back_to_settings_txt(make_emu):
    emu = make_emu(rtc_time=DT(2026, 1, 10, 11, 0), settings=settings(display_default_color="1,2,3"))
    emu.run(2)
    emu.send(dict(settings(display_default_color="10,20,30"), command="set_settings"))
    emu.run(0.5)
    emu.nvm[0:4096] = bytes(random.Random(3).randrange(256) for _ in range(4096))  # cut during a rewrite
    emu.power_cycle(1.0, "RESET_PIN")
    emu.run(2)
    assert_alive(emu)
    assert emu.display.color == (1, 2, 3)  # the file from before, not a crash and not garbage
    assert emu.fw("store").migrated


def test_rewrite_reuses_one_buffer_and_stays_readable():
    """2026-12-19: "memory allocation failed, allocating 4097 bytes" on a save after hours of running
    (fragmented RAM). A rewrite now builds the image in the 4 KB buffer kept from the start."""
    Store = store_module().Store
    nvm = bytearray(b"\xff" * 4096)
    st = Store(nvm)
    buf = st.buf
    st.set_settings({"clock_name": "Day", "alarms": [{"time": "07:00"}] * 8})
    st.set_tz(json.dumps({"name": "Asia/Shanghai", "offset": 480, "changes": []}))
    st.set_hw("ldr_kohm", 100)
    for i in range(300):
        st.add_event(json.dumps({"n": i, "pad": "x" * 50}))
    assert st.rewrites >= 5
    assert st.buf is buf and len(buf) == 4096
    again = Store(nvm)
    assert again.settings["clock_name"] == "Day" and again.hw == {"ldr_kohm": 100}
    assert json.loads(again.tz)["name"] == "Asia/Shanghai"
    assert json.loads(again.events[-1])["n"] == 299 and again.damaged == 0
    assert all(b == 0xFF for b in nvm[again.end:])  # the free space is erased flash
