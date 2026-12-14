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

**Buttons** (`UP`, `DOWN`, `BOTTOM`):
- **Clock** (start screen): shows the time; brightness follows the room light. Hold `BOTTOM` for a rainbow effect.
- **Timer**: press `UP` from the clock. `UP` +5 s, `DOWN` +1 min, hold `BOTTOM` to reset, `BOTTOM` back to the clock. It beeps at zero, even in the background.
- **Stopwatch**: press `DOWN` from the clock. `UP` start/pause, `DOWN` reset (when paused), `BOTTOM` back.

**Settings and time:** connect the clock to a computer (without holding `BOTTOM`) and open
`Software/RP2040 Files/clock_setup.html` in Chrome or Edge. Choose the clock's port (the second one),
then you can:
- set the time: the clock gets the computer's time and time zone, including summer/winter time changes for the next 20 years (anywhere in the world), and can sync automatically on every connect;
- set colors, brightness for bright/normal/dark rooms, a night color, and a wake-up display (the digits and the colon slowly change color before your wake-up time) and a bedtime display (the same, from the day color to the night color, in the hour before the night starts);
- choose " 5:57" (default) or "05:57" for the hours 0-9 (Misc → Leading zero for hours);
- see the clock's event log (restarts, power cuts, time corrections).

**Good to know:**
- The RTC has a backup battery, so the time is kept without USB power.
- On a computer's USB port the whole clock stays under 500 mA (USB 2.0); on a charger under 1 A. Very bright settings are dimmed automatically.
- Settings are stored in a power-safe way: unplugging the clock at any moment cannot damage its program.
- The light sensor's pull-up resistor can be 10 kΩ or 100 kΩ; the firmware detects which one is fitted.

All details, settings and commands: [Software/RP2040 Files/README.md](Software/RP2040%20Files/README.md).

# License
Clock © 2025 by FEDEVEL is licensed under [Creative Commons Attribution-NonCommercial-ShareAlike 4.0 International](https://creativecommons.org/licenses/by-nc-sa/4.0/?ref=chooser-v1). For commercial use, contact me at info@fedevel.com 
