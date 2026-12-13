# FDVL Clock

This folder contains the software implementation for the clock.

## Running on your device

You must upload the necessary files to your device. To do this:
1. Connect the device while holding down the `BOTTOM` button. This will connect the device as a storage device. You may then upload files to it. You must upload the following from this folder:
    - `/lib`: Contains the neopixel library for controlling pixels.
    - `/*.py`: All python source files from this folder. 
    - `settings.txt` (optional): starting settings. The clock reads it only on its first start (or if the stored settings were lost) and never writes it; see "Power-safe storage" below.

    You do **not** have to include the `clock_setup.html` or `README.md` files.
2. The clock should start running automatically, if it doesn't, you may try reseting using the `RST` button. 
3. If you want to change any settings, disconnect the clock and connect it **without** holding the `BOTTOM` button. You may then open `clock_setup.html`, select your board's data port (on my device it's the COM port with the higher number), and change any settings. Remember to send them to the device via the button at the bottom of the page. The page tells you whether the clock saved them or why it refused them.

    Settings are saved in the power-safe store, so this works in USB drive mode too.

## Usage

The clock comes with 3 screens:

- **TIME**: Displays the current time. It will adjust brightness based on the surrounding light level, and changes between summer and winter time by itself.
    - **Time zones:** "Sync Time" on the setup page (or automatically on connect) sends the time in UTC plus a table of every UTC offset change of the computer's time zone for the next 20 years (kept in the power-safe store). So any place on Earth works, including half-hour zones and the southern hemisphere, with no rules in the firmware. Sync again within 20 years, or when a country changes its rules.
    - Old way (still supported, e.g. for an old setup page): `set_time` with local *standard* time, plus the `dst_mode` rule (US or EU, EU switching at 02:00 standard time = right only for Central Europe). Sending `set_time` deletes the time zone table.
    - The display reads the RTC on its 1 Hz edge, so the minute changes within one loop pass (~17 ms) of the RTC.
    - **Wake-up display** (setting `wake_enabled`, default 06:00): during `wake_window_minutes` before the wake time the lit segments change from the night color to `wake_color`, from left to right (inside a digit: left side, middle bars, right side). At the wake time the whole display is `wake_color` for `wake_hold_minutes`.
    - **Light sensor pull-up:** boards have 10 kΩ or 100 kΩ. At start-up the firmware switches the RP2040's internal pull-up on for a moment: how much the reading moves tells which one is fitted, whatever the light (`hw_ldr_pullup_kohm` 0 = use this; a number overrides it). The threshold settings are readings for 10 kΩ and are converted to the fitted resistor.
- **Brightness:** `min_brightness` is a floor. `keep_color_when_dim` keeps every used color channel at least 1 (otherwise e.g. the default color turns green when dim). The current of the whole clock is estimated from a model measured with a PPK2 (93.5 mA + 17.5·S + 0.2285·S² mA, S = sum of channel values/255 × brightness; within −3…+6 %, plus a 5 % + 10 mA margin). A frame that would need more than `current_limit_pc_ma` (computer connected: USB 2.0, max and default 500) or `current_limit_charger_ma` (max and default 1000) is dimmed. These maximums are fixed in the firmware: no setting or test command can go above them.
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
- The 1 Hz square wave from the RTC (GP9) is counted in hardware (`countio`), so no second is lost when the loop is slow. Writing the time restarts the RTC's second; the MAX31343 returns the old time for ~1 s after a write, so the firmware uses the written time until then.
- **Event log** (power-safe store, the newest ~6-15 events): restarts with reset reason and a guess (power on, power dip while running, freeze, reload), time corrections with the difference, time zone and settings changes, error restarts. Every 5 s a heartbeat (RTC time, LED current, brightness) goes into the RTC's battery-backed RAM; after a restart its age tells a quick power dip from an unplug.
- **Power-safe storage** (`fdvl_store.py`): settings, the time zone table and the event log live in the RP2040's 4 KB `microcontroller.nvm`, a flash sector of its own, **not in files**. Writing a file rewrites the file system's tables, and a power cut during that (tested with a PPK2, 2026-12-13: 2 of 8 cuts during a settings save) destroyed the whole CIRCUITPY drive including `code.py`. In the store, new values are appended (no erase; a cut loses at most the value being written, the old one stays) and the sector is rewritten only when full (every ~5-10 writes; a cut then can lose the stored values - the clock falls back to `settings.txt` / defaults - but never the program). On the first start with this firmware the old `settings.txt`, `timezone.json` and `events.txt` are taken over. `get_info` reports `store` (bytes used, events, damaged records, rewrites, migrated).
