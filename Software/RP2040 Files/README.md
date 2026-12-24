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
3. If you want to change any settings, disconnect the clock and connect it **without** holding the `BOTTOM` button. You may then open the setup page, https://fedevel.github.io/clock/ (or `clock_setup.html` from this folder) in Chrome or Edge, press Connect and change any settings. Changes are saved on the clock automatically; the page shows "saved", or why the clock refused a value.

    Settings are saved in the power-safe store, so this works in USB drive mode too.

## Usage

The clock comes with 3 screens:

- **TIME**: Displays the current time. It will adjust brightness based on the surrounding light level, and changes between summer and winter time by itself.
    - **Time zones:** "Sync Time" on the setup page (or automatically on connect) sends the time in UTC plus a table of every UTC offset change of the computer's time zone for the next 20 years (kept in the power-safe store). So any place on Earth works, including half-hour zones and the southern hemisphere, with no rules in the firmware. Sync again within 20 years, or when a country changes its rules.
    - Old way (still supported, e.g. for an old setup page): `set_time` with local *standard* time, plus the `dst_mode` rule (US or EU, EU switching at 02:00 standard time = right only for Central Europe). Sending `set_time` deletes the time zone table.
    - The display reads the RTC on its 1 Hz edge, so the minute changes within one loop pass (~17 ms) of the RTC.
    - **Wake-up display** (setting `wake_enabled`, default 06:00): during `wake_window_minutes` before the wake time the lit segments change from the night color to `wake_color`, from left to right (inside a digit: left side, middle bars, right side). At the wake time the whole display is `wake_color` for `wake_hold_minutes`.
    - **Light sensor pull-up:** boards have 10 kΩ or 100 kΩ. At start-up the firmware switches the RP2040's internal pull-up on for a moment: how much the reading moves tells which one is fitted, whatever the light (`hw_ldr_pullup_kohm` 0 = use this; a number overrides it). The threshold settings are readings for 10 kΩ and are converted to the fitted resistor.
- **Brightness:** `min_brightness` is a floor the user sets, `min_brightness_night` the one during the night hours (default: the same). Below both, a lit color is never dimmed to black. `keep_color_when_dim` keeps every used color channel at least 1 (otherwise e.g. the default color turns green when dim). The current of the whole clock is estimated from a model measured with a Joulescope (55 mA + 11.13·S mA, S = sum of channel values/255 × brightness; within 5 mA up to all LEDs white, plus a 5 % + 10 mA margin). The limit is on the continuous current; the LEDs' own PWM adds short peaks of a few hundred mA on top (up to ~0.9 A at 500 mA). A frame that would need more than `current_limit_pc_ma` (computer connected: USB 2.0, max and default 500) or `current_limit_charger_ma` (max and default 1500; the clock draws at most ~1.1 A) is dimmed. These maximums are fixed in the firmware: no setting or test command can go above them.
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

- **Default use** (`idle_screen`): what the clock shows when nothing runs: `time`, `calendar` ("19 d6": day of the month and ISO weekday, 1 = Monday; with `calendar_weekday` = `ring` the weekday is one of seven segments around the last two digits, clockwise from the lower left, today bright), `thermometer` (room temperature) or `off`. `clock_features` (timer, stopwatch) says which uses the page may give it when several clocks are connected.
- **Time zone per clock** (`time_zone`, IANA name, "" = the computer's): the page computes that zone's offset table and sends it with `set_timezone`; the clock only stores the choice.
- **Alarms and reminders** (`alarms`, up to 8): `{"time": "07:00", "days": "1111100" (Monday first, "0000000" = once), "kind": "alarm"|"reminder", "label": "" (up to 4 characters the display can draw), "on": true, "delete": false}`. An alarm rings up to 60 s (beeps, breathing amber at 1-3x the room brightness); short press = snooze 5 min, hold 2 s = stop. A reminder gives 2 beeps and 3 breaths. A once-entry switches itself off afterwards, or deletes itself with `"delete": true`. Each entry rings at most once a day (also on the repeated hour when the clocks go back). Serial command `alarm`: `stop`, `snooze`, `status`, `try`.
- **Room temperature** (`fdvl_roomtemp.py`): the RTC's sensor minus a model of the board's own heat (the clock itself and the LEDs, left and right digits, 12 min lag). The model's state is kept in the RTC's battery-backed RAM every 10 s, so a restart or update continues warm instead of reading too high. Checked against a thermometer on 19-20 Dec 2026: within ±0.15 °C per hour overnight on a clock in its box (a bare PCB without the box reads ~1.3 °C low).
- **Automatic brightness** (`auto_brightness`, default on) follows the light sensor; `buzzer_night_mute` mutes the timer during the night hours (alarms still ring).

## Structure

Most of the code is documented in the relevant files.
However, keep in mind that upon starting, the `boot.py` script is run, and then `code.py`. These must be named according to that format.

- Times for buttons, buzzer and effects use integer milliseconds from `fdvl_time.now_ms()`: `time.monotonic()` loses precision after a few days of uptime.
- The 1 Hz square wave from the RTC (GP9) is counted in hardware (`countio`), so no second is lost when the loop is slow. Writing the time restarts the RTC's second; the MAX31343 returns the old time for ~1 s after a write, so the firmware uses the written time until then.
- **Event log** (power-safe store, the newest ~6-15 events): restarts with reset reason and a guess (power on, power dip while running, freeze, reload), time corrections with the difference, time zone and settings changes, error restarts. Every 5 s a heartbeat (RTC time, LED current, brightness) goes into the RTC's battery-backed RAM; after a restart its age tells a quick power dip from an unplug.
- **Power-safe storage** (`fdvl_store.py`): settings, the time zone table and the event log live in the RP2040's 4 KB `microcontroller.nvm`, a flash sector of its own, **not in files**. Writing a file rewrites the file system's tables, and a power cut during that (tested with a PPK2, 2026-12-13: 2 of 8 cuts during a settings save) destroyed the whole CIRCUITPY drive including `code.py`. In the store, new values are appended (no erase; a cut loses at most the value being written, the old one stays) and the sector is rewritten only when full (every ~5-10 writes; a cut then can lose the stored values - the clock falls back to `settings.txt` / defaults - but never the program). On the first start with this firmware the old `settings.txt`, `timezone.json` and `events.txt` are taken over. `get_info` reports `store` (bytes used, events, damaged records, rewrites, migrated).
