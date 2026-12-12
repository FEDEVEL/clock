# Clock emulator

Runs the **unchanged** clock firmware (`../RP2040 Files/boot.py` and `code.py`) on a
normal computer, with software models of the clock's hardware, on virtual time.
Minutes, days or months of clock time run in seconds, so things that are slow or
hard to test on the real clock can be tested automatically: summer-time changes years ahead,
30+ days without a restart, a broken I2C bus, bad data on the serial port.

Requirements: Python 3.10+, `pytest`, `Pillow` (only for images).
The setup page test also needs Node.js with Playwright and is skipped without them.

## Run the tests

```bash
cd Software
python -m pytest
```

Run the same tests against another firmware folder (e.g. an older version):

```bash
CLOCK_FIRMWARE_DIR=/path/to/RP2040\ Files python -m pytest
```

## Try things from the command line

```bash
cd Software
python -m emulator --time "2026-03-29 01:59:50" --dst eu --run 20 --gif dst.gif
python -m emulator --run 75 --at 1 press UP --at 2 press DOWN --png timer.png --console
```

`python -m emulator --help` lists all options.

## Use it from Python

```python
from datetime import datetime
from emulator import Emulator, save_png

emu = Emulator(rtc_time=datetime(2026, 1, 10, 21, 59, 50))  # RTC holds standard time
emu.run(15)                       # 15 s of clock time
print(emu.display.text)           # '22:00'
print(emu.display.color)          # (255, 0, 0)  night color
emu.press("UP")                   # BOTTOM / UP / DOWN; also hold(), release()
emu.run(1)
emu.send({"command": "get_settings"})   # what clock_setup.html sends
emu.run(0.5)
print(emu.received_json())
save_png(emu.display, "face.png")
```

Useful things on an `Emulator`: `display` (digits, colors, colon, brightness),
`history` (every change of the picture), `beeps()`, `console`, `crashes`, `resets`,
`set_light()`, `i2c_fail()`, `set_rtc()`, `power_cycle()`, `fw("screen_handler")`
(firmware objects listed in `code.py`'s `objects` dict).

## What is modelled

| Part | Model |
|---|---|
| MAX31343 RTC | registers 0x06-0x0C in BCD with century bit, day-of-week counter, 1 Hz SQW on GP9, can be removed or made to fail (OSError) |
| LEDs | both chains (GP18: 28 segments, GP28: colon + spare); decoded back into digits/colors |
| Buttons | GP13-15 active low with external pull-ups, optional contact bounce |
| Light sensor | raw ADC value on GP27 |
| Buzzer | PWM on GP29, every on/off change logged |
| USB | `usb_cdc.data` exists only if boot.py enabled it; the drive is read-only to code when boot.py enables the USB drive |
| Time | `time.monotonic()` rounded like CircuitPython's 30-bit floats; `monotonic_ns()`, `supervisor.ticks_ms()` (wraps 65 s after power-on) |
| Watchdog | `microcontroller.watchdog` resets the board if not fed; stopped when code.py ends |

Every hardware call costs a little virtual time (pin read, I2C bytes at 100 kHz,
LED data, plus `loop_overhead` per `time.sleep()`), so the main loop runs at a
realistic rate and busy-wait loops show up as a frozen display.

## Limits

This is CPython, not CircuitPython. It won't catch:

- a missing CircuitPython function or a different signature
- running out of memory (the RP2040 has 264 KB)
- real CPU speed
- real electrical behaviour

The firmware files are additionally checked with MicroPython's `mpy-cross` compiler for syntax.
The final check is always on the real clock.
