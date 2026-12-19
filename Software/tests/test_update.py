"""
Firmware updates over the data port (fdvl_update) and the loader that picks the copy to run (code.py).

The copy that runs is never touched: a new copy goes into fw_a/ or fw_b/, runs as a "trial", and
is kept only after it has run for a minute. A copy that crashes, freezes or does not load is
dropped and the clock goes back to the copy from before.
"""
import base64
import zlib

import pytest

from emulator.core import DEFAULT_FIRMWARE_DIR
from tests.conftest import assert_alive, settings

NOT_IN_A_COPY = ("boot.py", "code.py", "safemode.py")


def release(version, patch=None):
    """The files of a firmware copy, as a release would contain them."""
    files = {}
    for p in sorted(DEFAULT_FIRMWARE_DIR.glob("*.py")):
        if p.name in NOT_IN_A_COPY:
            continue
        text = p.read_text()
        if p.name == "fdvl_version.py":
            text = 'VERSION = "{}"\n'.format(version)
        files[p.name] = text
    if patch:
        patch(files)
    return {n: t.encode() for n, t in files.items()}


def cmd(emu, data, wait=0.1):
    emu.received_json()
    emu.send(data)
    emu.run(wait)
    replies = [r for r in emu.received_json() if r.get("command") == data["command"]]
    assert replies, "no reply to {}".format(data["command"])
    return replies[-1]


def begin(emu, files, version):
    return cmd(emu, {"command": "update_begin", "version": version,
                     "files": [{"name": n, "size": len(b), "crc": zlib.crc32(b)} for n, b in files.items()]})


def write_all(emu, files, chunk=2048):
    for name, data in files.items():
        for off in range(0, len(data), chunk):
            c = data[off:off + chunk]
            r = cmd(emu, {"command": "update_write", "name": name, "offset": off,
                          "data": base64.b64encode(c).decode(), "crc": zlib.crc32(c)}, wait=0.02)
            assert r["ok"] and r["written"] == off + len(c), r


def upload(emu, files, version):
    r = begin(emu, files, version)
    assert r["ok"], r
    write_all(emu, files)
    return cmd(emu, {"command": "update_finish"}, wait=0.3)


def info(emu):
    return cmd(emu, {"command": "get_info"})


def update_and_restart(emu, version, patch=None):
    r = upload(emu, release(version, patch), version)
    assert r["ok"] and r["restart"], r
    emu.run(2)  # restarts into the new copy


def boot(make_emu):
    emu = make_emu(settings=settings())
    emu.run(2)
    return emu


def event_kinds(emu):
    return [e.get("kind") or e.get("event") for e in emu.stored_events()]


# ------------------------------------------------------------------ the normal way

def test_update_runs_the_new_copy_and_keeps_it_after_a_minute(make_emu):
    emu = boot(make_emu)
    assert info(emu)["version"] == "dev"
    cmd(emu, dict(settings(display_default_color="10,20,30"), command="set_settings"))

    update_and_restart(emu, "2027.01.01")
    i = info(emu)
    assert i["version"] == "2027.01.01"
    assert i["firmware"]["slot"] == "fw_a" and i["firmware"]["trial"] is True
    assert emu.stored().update["trial"] == "fw_a"

    emu.run(62)
    assert_alive(emu)
    i = info(emu)
    assert i["firmware"]["trial"] is False
    st = emu.stored().update
    assert st["active"] == "fw_a" and not st["trial"]
    assert "update" in event_kinds(emu)
    # settings are kept
    assert emu.stored_settings()["display_default_color"] == "10,20,30"


def test_the_next_update_goes_to_the_other_folder(make_emu):
    emu = boot(make_emu)
    update_and_restart(emu, "v2")
    emu.run(62)
    r = begin(emu, release("v3"), "v3")
    assert r["ok"] and r["folder"] == "fw_b", r   # fw_a runs now: it stays as the fallback
    write_all(emu, release("v3"))
    assert cmd(emu, {"command": "update_finish"}, wait=0.3)["ok"]
    emu.run(2)
    assert info(emu)["version"] == "v3"
    emu.run(62)
    assert emu.stored().update["active"] == "fw_b"
    # and after a power cut it still runs v3
    emu.power_cycle()
    emu.run(3)
    assert info(emu)["version"] == "v3"
    assert_alive(emu)


def test_no_new_update_while_the_last_one_is_on_trial(make_emu):
    emu = boot(make_emu)
    update_and_restart(emu, "v2")
    r = begin(emu, release("v3"), "v3")
    assert not r["ok"] and "tried" in r["error"]


# ------------------------------------------------------------------ a bad new copy

def _crash_at_start(files):
    files["fdvl_main.py"] = files["fdvl_main.py"].replace(
        'def main(slot=""):\n', 'def main(slot=""):\n    raise RuntimeError("broken release")\n', 1)


def _freeze_in_loop(files):
    files["fdvl_main.py"] = files["fdvl_main.py"].replace(
        "        updater.update()", "        while updater.is_trial():\n            time.sleep(1)\n"
        "        updater.update()", 1)


def _does_not_load(files):
    files["fdvl_main.py"] = files["fdvl_main.py"] + "\nthis is not python\n"


@pytest.mark.parametrize("patch", [_crash_at_start, _freeze_in_loop, _does_not_load],
                         ids=["crashes", "freezes", "does-not-load"])
def test_a_bad_copy_is_dropped_and_the_old_one_runs(make_emu, patch):
    emu = boot(make_emu)
    update_and_restart(emu, "bad-1", patch)
    emu.run(90)  # tries, restarts (watchdog 8 s / error restart 10 s), gives up
    assert info(emu)["version"] == "dev"
    assert_alive(emu)
    st = emu.stored().update
    assert not st.get("trial") and st["failed"] == "bad-1"
    assert info(emu)["firmware"]["failed"] == "bad-1"
    emu.run(20)
    assert "update_failed" in event_kinds(emu)
    # a later good update still works
    update_and_restart(emu, "good-2")
    assert info(emu)["version"] == "good-2"


def test_a_bad_copy_after_a_good_one_goes_back_to_the_good_one(make_emu):
    emu = boot(make_emu)
    update_and_restart(emu, "v2")
    emu.run(62)
    update_and_restart(emu, "bad-3", _crash_at_start)
    emu.run(90)
    assert info(emu)["version"] == "v2"
    assert emu.stored().update["active"] == "fw_a"


# ------------------------------------------------------------------ cut transfers, damaged data

def test_a_power_cut_during_the_transfer_changes_nothing(make_emu):
    emu = boot(make_emu)
    files = release("v2")
    assert begin(emu, files, "v2")["ok"]
    name = "fdvl_main.py"
    c = files[name][:2048]
    cmd(emu, {"command": "update_write", "name": name, "offset": 0,
              "data": base64.b64encode(c).decode(), "crc": zlib.crc32(c)})
    emu.power_cycle()
    emu.run(3)
    assert info(emu)["version"] == "dev"
    assert_alive(emu)
    # the half copy has no manifest, and the next update starts cleanly in the same folder
    assert "/fw_a/manifest.json" not in emu.hw.fs
    assert upload(emu, files, "v2")["ok"]
    emu.run(2)
    assert info(emu)["version"] == "v2"


def test_a_damaged_chunk_or_a_wrong_offset_is_asked_again(make_emu):
    emu = boot(make_emu)
    files = release("v2")
    assert begin(emu, files, "v2")["ok"]
    c = files["fdvl_main.py"][:100]
    r = cmd(emu, {"command": "update_write", "name": "fdvl_main.py", "offset": 0,
                  "data": base64.b64encode(c).decode(), "crc": zlib.crc32(c) ^ 1})
    assert r["ok"] and r["resend"] and r["written"] == 0
    r = cmd(emu, {"command": "update_write", "name": "fdvl_main.py", "offset": 50,
                  "data": base64.b64encode(c).decode(), "crc": zlib.crc32(c)})
    assert r["resend"] and r["written"] == 0


def test_a_file_damaged_in_the_flash_is_caught_before_the_switch(make_emu):
    emu = boot(make_emu)
    files = release("v2")
    assert begin(emu, files, "v2")["ok"]
    write_all(emu, files)
    emu.hw.fs["/fw_a/fdvl_rtc.py"] = emu.hw.fs["/fw_a/fdvl_rtc.py"][:-1] + b"#"
    r = cmd(emu, {"command": "update_finish"}, wait=0.3)
    assert not r["ok"] and "damaged" in r["error"]
    assert "/fw_a/manifest.json" not in emu.hw.fs
    assert not (emu.stored().update or {}).get("trial")
    emu.power_cycle()
    emu.run(3)
    assert info(emu)["version"] == "dev"


def test_an_incomplete_copy_is_not_switched_to(make_emu):
    emu = boot(make_emu)
    files = release("v2")
    assert begin(emu, files, "v2")["ok"]
    r = cmd(emu, {"command": "update_finish"})
    assert not r["ok"] and "incomplete" in r["error"]


@pytest.mark.parametrize("name", ["../boot.py", "fw_b/x.py", "manifest.json", "notes.txt", ""])
def test_strange_file_names_are_refused(make_emu, name):
    emu = boot(make_emu)
    r = cmd(emu, {"command": "update_begin", "version": "v2",
                  "files": [{"name": "fdvl_main.py", "size": 1, "crc": 0}, {"name": name, "size": 1, "crc": 0}]})
    assert not r["ok"]


def test_no_update_while_the_drive_is_open_on_the_computer(make_emu):
    emu = make_emu(settings=settings(), hold_at_boot=("BOTTOM",))
    emu.run(2)
    r = begin(emu, release("v2"), "v2")
    assert not r["ok"] and "drive" in r["error"]


def test_update_reset_runs_the_top_level_files_again(make_emu):
    emu = boot(make_emu)
    update_and_restart(emu, "v2")
    emu.run(62)
    assert cmd(emu, {"command": "update_reset"})["ok"]
    emu.run(2)
    assert info(emu)["version"] == "dev"


def test_the_update_state_survives_a_store_rewrite():
    from tests.test_store import store_module
    mod = store_module()
    nvm = bytearray(b"\xff" * 4096)
    s = mod.Store(nvm)
    s.rewrite()
    s.set_update({"active": "fw_b", "trial": None})
    for i in range(200):  # many events: the log rewrites itself several times
        s.add_event('{"kind": "x", "i": %d}' % i)
    assert s.rewrites > 1
    assert mod.Store(nvm).update == {"active": "fw_b", "trial": None}


def test_an_update_cut_off_mid_file_can_be_started_again(make_emu):
    """2026-12-19: an update cut off after its first chunk left that file open; the retry deleted the
    folder under it and every write failed with EIO until the clock restarted."""
    emu = boot(make_emu)
    files = release("v2")
    assert begin(emu, files, "v2")["ok"]
    c = files["fdvl_main.py"][:2048]
    r = cmd(emu, {"command": "update_write", "name": "fdvl_main.py", "offset": 0,
                  "data": base64.b64encode(c).decode(), "crc": zlib.crc32(c)})
    assert r["ok"] and r["written"] == len(c)
    r = upload(emu, files, "v2")                 # the tool gave up and starts over
    assert r["ok"] and r["restart"], r
