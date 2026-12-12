# FDVL Clock

This folder contains the software implementation for the clock.

## Running on your device

You must upload the necessary files to your device. To do this:
1. Connect the device while holding down the `BOTTOM` button. This will connect the device as a storage device. You may then upload files to it. You must upload the following from this folder:
    - `/lib`: Contains the neopixel library for controlling pixels.
    - `/*.py`: All python source files from this folder. 
    - `settings.txt`: Contains the default settings for the clock. Should theoretically not be necessary, but it will be created regardless when changing settings.

    You do **not** have to include the `clock_setup.html` or `README.md` files.
2. The clock should start running automatically, if it doesn't, you may try reseting using the `RST` button. 
3. If you want to change any settings, disconnect the clock and connect it **without** holding the `BOTTOM` button. You may then open `clock_setup.html`, select your board's data port (on my device it's the COM port with the higher number), and change any settings. Remember to send them to the device via the button at the bottom of the page. The page tells you whether the clock saved them or why it refused them.

    Settings can only be saved when the clock was started **without** holding `BOTTOM`: in USB drive mode the flash belongs to the computer.

## Usage

The clock comes with 3 screens:

- **TIME**: Displays the current time. It will adjust brightness based on the surrounding light level, and will automatically adjust it's time based on daylight savings, if configured to do so on the settings page.
    - The RTC holds local *standard* time (the setup page sends standard time) and one hour is added while DST is active. The US rule is US-wide; the EU rule switches at 02:00 standard time, which is right for Central European Time.
    - The night color is used from the start time (inclusive) until the end time (exclusive), e.g. 22:00 to 05:00. Start = end turns it off.
    - Holding `BOTTOM` shows a rainbow effect.
    - Without a working RTC the clock shows `--:--`.
- **TIMER**: Can be accessed by pressing the `UP` button while in the TIME screen. You may then do the following:
    - Press `UP` to add 5 seconds to the timer.
    - Press `DOWN` to add 1 minute to the timer.
    - Press `BOTTOM` to return back to the TIME screen.
    
    The timer will automatically beep when reaching zero, even if it's in the background. The beep pattern (beep length, pause, number of beeps) and frequency come from the settings. The timer will also continue into negative numbers, but will reset if it reaches more than 10 minutes. You can also reset the timer by hodling the `BOTTOM` button.
- **STOPWATCH**: Can be accessed by pressing the `DOWN` button while in the TIME screen. The actions are then:
    - Press `UP` to pause and resume the stopwatch.
    - Press `DOWN` to reset the stopwatch. This only works if it is currently paused.
    - Press `BOTTOM` to return back to the TIME screen.

## Structure

Most of the code is documented in the relevant files.
However, keep in mind that upon starting, the `boot.py` script is run, and then `code.py`. These must be named according to that format.

- Times for buttons, buzzer and effects use integer milliseconds from `fdvl_time.now_ms()`: `time.monotonic()` loses precision after a few days of uptime.
- The main loop keeps running if one iteration fails (the error is printed on the console); if errors keep coming, or something fails at start-up, the board restarts. A watchdog restarts the board if the loop hangs for 8 s.

## Serial protocol (data port)

One JSON object per line, used by `clock_setup.html`:

| Command | Reply |
|---|---|
| `{"command": "get_settings"}` | `{"settings": {...}}` |
| `{"command": "set_settings", ...all settings...}` | `{"ok": true, "command": "set_settings"}` or `{"ok": false, ..., "error": "..."}` |
| `{"command": "set_time", "tm_year", "tm_mon", "tm_mday", "tm_hour", "tm_min", "tm_sec", "tm_wday"}` (local standard time, Sunday = 0) | `{"ok": true/false, ...}` |

## Tests

The tests and the emulator are in the `Software` folder (one level up), so they are never copied to the clock:

```bash
cd ..
python -m pytest
```
