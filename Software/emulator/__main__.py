"""
Run the clock firmware in the emulator from the command line.

Examples (run from the Software folder):

  # what does the clock show at the EU spring change?
  python -m emulator --time "2026-03-29 01:59:50" --dst eu --run 20 --gif dst.gif

  # timer: press UP at 1 s, DOWN at 2 s, then watch it for 70 s
  python -m emulator --run 75 --at 1 press UP --at 2 press DOWN --png timer.png --console

Actions for --at T: press BUTTON, hold BUTTON, release BUTTON, light VALUE,
i2c-fail SECONDS, send JSON.
"""

import argparse
import datetime
import json

from .core import Emulator
from .display import save_gif, save_png


def main(argv=None):
    p = argparse.ArgumentParser(prog="python -m emulator", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--time", default=None, help='RTC time (standard time), "YYYY-MM-DD HH:MM[:SS]"; default now')
    p.add_argument("--dst", choices=["none", "us", "eu"], default=None, help="override dst_mode setting")
    p.add_argument("--settings", default=None, help="JSON file with settings (default: settings.txt from the firmware)")
    p.add_argument("--light", type=int, default=40000, help="light sensor ADC value (lower = brighter)")
    p.add_argument("--uptime-days", type=float, default=0.0, help="pretend the clock has been running this long")
    p.add_argument("--run", type=float, default=10.0, help="seconds of clock time to run")
    p.add_argument("--at", nargs=3, action="append", default=[], metavar=("T", "ACTION", "ARG"),
                   help="do ACTION at T seconds (can be repeated)")
    p.add_argument("--gif", help="save an animated GIF (one frame every --frame seconds)")
    p.add_argument("--frame", type=float, default=0.5, help="seconds between GIF frames")
    p.add_argument("--png", help="save the final display as PNG")
    p.add_argument("--console", action="store_true", help="print the firmware's console output")
    a = p.parse_args(argv)

    if a.time:
        fmt = "%Y-%m-%d %H:%M:%S" if a.time.count(":") == 2 else "%Y-%m-%d %H:%M"
        rtc_time = datetime.datetime.strptime(a.time, fmt)
    else:
        rtc_time = datetime.datetime.now().replace(microsecond=0)

    settings = "repo"
    if a.settings:
        with open(a.settings) as f:
            settings = json.load(f)
    if a.dst:
        if settings == "repo":
            from .core import DEFAULT_FIRMWARE_DIR
            settings = json.loads((DEFAULT_FIRMWARE_DIR / "settings.txt").read_text())
        settings["dst_mode"] = {"none": -1, "us": 0, "eu": 1}[a.dst]

    emu = Emulator(rtc_time=rtc_time, settings=settings, light=a.light,
                   uptime=5 + a.uptime_days * 86400, echo=a.console)
    for t, action, arg in a.at:
        t = float(t)
        if action == "press":
            emu.press(arg, at=t)
        elif action == "hold":
            emu.hold(arg, at=t)
        elif action == "release":
            emu.release(arg, at=t)
        elif action == "light":
            emu.set_light(int(arg), at=t)
        elif action == "i2c-fail":
            emu.i2c_fail(start=t, duration=float(arg))
        elif action == "send":
            emu.send(json.loads(arg), at=t)
        else:
            p.error("unknown action {}".format(action))

    frames = []
    while emu.t < a.run:
        step = min(a.frame, a.run - emu.t)
        emu.run(step)
        rtc = emu.hw.rtc.now()
        frames.append(("t={:5.1f}s  RTC {}".format(emu.t, rtc.strftime("%H:%M:%S")), emu.display))
    emu.close()

    print("final display: {}  color={}  brightness={}".format(emu.display.text, emu.display.color,
                                                             emu.display.brightness))
    if emu.crashes:
        print("FIRMWARE CRASHED:\n" + emu.crashes[-1][1])
    for t, reason in emu.resets:
        print("reset at {:.1f}s: {}".format(t, reason))
    for b in emu.beeps():
        print("beep {:.2f}s - {}  ({} Hz)".format(b[0], "{:.2f}s".format(b[1]) if b[1] else "...", b[2]))
    if a.gif and frames:
        save_gif(frames, a.gif, frame_ms=int(a.frame * 1000))
        print("saved", a.gif)
    if a.png:
        save_png(emu.display, a.png, label="t={:.1f}s".format(emu.t))
        print("saved", a.png)


if __name__ == "__main__":
    main()
