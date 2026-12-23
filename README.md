# DESIGN AND BUILD THIS CLOCK BY YOURSELF
Watch a full step-by-step tutorial about how you can build this clock by yourself here: https://youtu.be/bcvq30J4SnQ

![Clock](/Assets/clock_picture_4x3.jpg)

# About this Clock Project
I created this clock for everyone who is interested in electronics. Even if you have never designed any electronics before, by following this step-by-step youtube tutorial you will design and manufacture this clock.

Watch and follow the tutorial here: https://youtu.be/bcvq30J4SnQ

# Clock Description
This is a nice clock with big segments and you can set color and intesity of each segment. There are three buttons, buzzer, light sensor and RTC with battery backup. The clock is powered through USB C and has features such current time, timer and stopwatch. Feel free to add your own features!

Why I designed this clock?
- it's a very simple project, so it was fun
- I often need a clock with big display and the right color and intensity when checking time in the middle of the night without my glasses on
- I often need a simple timer or stopwatch for example when cooking

# What is in this github repository
You will find here all the files you need to build this clock, and an emulator with automated tests for the firmware.

| Folder | What is inside |
|---|---|
| [Hardware](Hardware) | Schematic (PDF), EasyEDA source, KiCad import, manufacturing files |
| [Software/RP2040 Files](Software/RP2040%20Files) | Clock firmware (CircuitPython) and `clock_setup.html`, the settings page. Detailed manual: [README](Software/RP2040%20Files/README.md) |
| [Software](Software) | CircuitPython image and how to flash: [README](Software/README.md) |
| [Software/emulator](Software/emulator), [Software/tests](Software/tests) | Runs the firmware on a computer, with automated tests (`cd Software && python -m pytest`) |

# Schematic and PCB
If you just would like to open and have a look at the Schematic and PCB, you can do it directly in your browser, here: https://oshwlab.com/robertferanec/clock/

# User Manual (How to use this clock)
**First time:** flash CircuitPython and copy the firmware to the clock, see [Software/README.md](Software/README.md).

## The setup page: https://fedevel.github.io/clock/
Connect the clock to a computer with a USB cable (without holding `BOTTOM`), open
**https://fedevel.github.io/clock/** in Chrome or Edge and press Connect. Nothing to install; the page
talks to the clock over USB. (The same page is in the repository: `Software/RP2040 Files/clock_setup.html`.)

On the page you can:
- **Control** the clock: start, stop and reset the timer and the stopwatch, show the clock, timer or stopwatch;
- **This clock**: give it a name, choose what it shows when nothing runs (**Default use**: time, calendar
  "19 d6" or with the weekday as a ring of segments, room temperature, or off), and its own **time zone** (e.g. China time on a second clock);
- **Alarms and reminders** (up to 8): every day, on chosen days, or once (then switched off or deleted).
  An alarm beeps and breathes amber for up to a minute: a short press of any button snoozes for 5 minutes,
  a 2 s hold stops it. A reminder beeps twice. A short label (up to 4 characters) can be shown;
- **Time**: the clock gets the computer's time with summer/winter time changes for the next 20 years
  (anywhere in the world), automatically on every connect; the page measures the result, so every clock's
  second starts within a few ms of the computer's and several clocks blink their colons together;
- **Colors, Brightness, Night time, Wake-up, Bedtime**: day and night colors, automatic brightness that
  follows the room light (on by default), a wake-up display (the digits slowly change color before your
  wake-up time) and a bedtime display; optionally a color that turns bluer/redder with the room temperature;
- **Sounds**: beep pattern and pitch; the timer can be muted at night (alarms always ring);
- **Update**: when a newer firmware is released, the page offers "Update to ..." (safe: a cut cable or power
  cut during an update changes nothing);
- **Advanced**: brightness levels, timer/stopwatch colors, "05:57" or " 5:57", the clock's event log.

**Several clocks:** connect more than one and the page shows a list; settings are per clock. A timer or
stopwatch started on the page runs on a clock that is free (**Secondary use as** says which clock may take
it), or on the selected clock with **Run on the selected clock**.

## Buttons (`UP`, `DOWN`, `BOTTOM`)
- **Clock** (start screen): shows its default use (time, calendar, temperature). Hold `BOTTOM` for a rainbow effect.
- **Timer**: press `UP` from the clock. `UP` +5 s, `DOWN` +1 min, hold `BOTTOM` to reset, `BOTTOM` back to the clock. It beeps at zero, even in the background. Above 1 hour it shows h:mm, and the small dot at the bottom right blinks while it runs (dark when paused); the stopwatch does the same.
- **Stopwatch**: press `DOWN` from the clock. `UP` start/pause, `DOWN` reset (when paused), `BOTTOM` back.
- **While an alarm rings**: short press = snooze 5 min, hold 2 s = stop.

## Good to know
- The RTC has a backup battery, so the time is kept without USB power.
- On a computer's USB port the whole clock stays under 500 mA (USB 2.0); on a charger under 1.5 A (all LEDs white at full brightness draw about 1.1 A). Very bright settings are dimmed automatically.
- Settings are stored in a power-safe way: unplugging the clock at any moment cannot damage its program.
- The room temperature is estimated from the sensor in the RTC chip minus the clock's own warmth (within
  about ±0.3 °C on a clock in its box, measured against a thermometer overnight).
- The light sensor's pull-up resistor can be 10 kΩ or 100 kΩ; the firmware detects which one is fitted.

All details, settings and commands: [Software/RP2040 Files/README.md](Software/RP2040%20Files/README.md).

# License
Clock © 2025 by FEDEVEL is licensed under [Creative Commons Attribution-NonCommercial-ShareAlike 4.0 International](https://creativecommons.org/licenses/by-nc-sa/4.0/?ref=chooser-v1). For commercial use, contact me at info@fedevel.com 
