"""
End-to-end: the real clock_setup.html in headless Chromium, talking over a fake
Web Serial port to the emulated clock. Skipped if Node.js + Playwright are missing.
"""

import datetime
import json
import pathlib
import shutil
import subprocess

import pytest

from .conftest import DT, assert_alive, settings

HERE = pathlib.Path(__file__).resolve().parent
PAGE = HERE.parent / "RP2040 Files" / "clock_setup.html"


def _node_playwright():
    if not shutil.which("node"):
        return False
    r = subprocess.run(["node", "-e", "require('playwright')"], capture_output=True)
    return r.returncode == 0


@pytest.mark.skipif(not _node_playwright(), reason="needs Node.js with Playwright")
def test_setup_page_with_emulated_clock(make_emu):
    emu = make_emu(rtc_time=DT(2026, 1, 10, 12, 0), settings=settings(dst_mode=1))
    emu.run(1)
    proc = subprocess.Popen(["node", str(HERE / "webserial_bridge.js"), str(PAGE)], stdin=subprocess.PIPE,
                            stdout=subprocess.PIPE, text=True, bufsize=1)
    dialogs, form, sync_sent_utc = [], None, None
    try:
        for line in proc.stdout:
            msg = json.loads(line)
            reply = {}
            if msg["op"] == "write":
                data = bytes(msg["data"])
                if b"set_time" in data:
                    sync_sent_utc = datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)
                    sent_at = emu.t
                emu.send(data)
            elif msg["op"] == "read":
                emu.run(0.05)
                reply = {"data": list(bytes(emu.hw.serial_tx))}
                emu.hw.serial_tx.clear()
            elif msg["op"] == "dialog":
                dialogs.append(msg["message"])
            elif msg["op"] == "form":
                form = msg["form"]
            elif msg["op"] == "error":
                pytest.fail("browser script failed:\n" + msg["message"])
            elif msg["op"] == "done":
                proc.stdin.write("{}\n")
                proc.stdin.flush()
                break
            proc.stdin.write(json.dumps(reply) + "\n")
            proc.stdin.flush()
    finally:
        proc.wait(timeout=30)

    # the page was filled from the clock
    assert form == {"color": "#326419", "dst": "1"}
    # 1) saving worked and the clock shows the new color
    assert dialogs[0] == "Settings saved on the clock."
    stored = json.loads(emu.read_file())
    assert stored["display_default_color"] == "10,20,30"
    # 2) the bad hour was refused with a readable message, settings unchanged
    assert dialogs[1].startswith("The clock reported a problem: night_color_hours_start")
    assert json.loads(emu.read_file())["night_color_hours_start"] == 22
    # 3) time sync: browser in Europe/Bratislava -> RTC holds CET (UTC+1) even in summer
    assert dialogs[2] == "Time synchronized."
    expected = sync_sent_utc + datetime.timedelta(hours=1) + datetime.timedelta(seconds=emu.t - sent_at)
    assert abs((emu.hw.rtc.now() - expected).total_seconds()) < 3
    emu.run(1)
    assert emu.display.color in ((10, 20, 30), (255, 0, 0))  # default or night color
    assert_alive(emu)
