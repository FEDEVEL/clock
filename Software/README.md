# What is here
- Circuitpython (file adafruit-circuitpython-raspberry_pi_pico-en_US-10.3.2.uf2)
- Clock firmware source files (inside of RP2040 Files)
- Clock configuration website: https://fedevel.github.io/clock/ (source: RP2040 Files/clock_setup.html)
- Emulator and automated tests (emulator/, tests/): run the firmware on a computer, see emulator/README.md

# To flash the firmware
## Flash this first - Circuitpython
Connect the board to USB and quickly press Reset button twice. The board will appear as RPI-RP2 storage. Copy adafruit-circuitpython-raspberry_pi_pico-en_US-10.3.2.uf2 file there. You need to do this only once. The firmware needs CircuitPython 10.3.0 or newer (settings.toml switches off the start-up wait that made a short power dip leave the clock dark).

## Updating the clock firmware
Before this, you need to have Circuitpython running on the clock board already (see the previous step). To update the clock software, folow these steps:
1. Hold the BOTTOM button (USR1 on the schematic) down and connect the board to USB
1. The board will be mounted as CIRCUITPY storage
1. Copy all the files from RP2040 Files directory to CIRCUITPY storage (clock_setup.html and README.md are not needed)

These files on the drive's top level are the clock's base copy of the firmware. Updates from the
setup page (below) never change them.

If the clock runs an update from the setup page (Firmware version on the page is not "dev"), files
copied by hand are not used until the clock is told to run the top-level files again: send
`{"command": "update_reset"}` on the data port (the clock restarts).

## Updates from the setup page (over USB, no button, no drive)
The setup page sends a new copy of the firmware to the clock over the same USB port it uses for
the settings (fdvl_update.py):
- The new copy goes into the folder that is not in use (fw_a/ or fw_b/). The copy that runs is
  never touched, so a cut cable or a power cut during an update changes nothing.
- Every file is read back and checked (CRC-32) before the clock switches. manifest.json is
  written last; a folder without it does not count.
- The clock restarts into the new copy as a "trial". After it has run for a minute it is kept.
  If it crashes, freezes or does not load, code.py gives it 3 starts and then goes back to the
  copy from before (the page then shows "update ... did not start").
- Settings, time zone and the event log stay (they are in the power-safe store, not in files).
- Not updated this way: CircuitPython itself, boot.py, code.py, safemode.py, settings.toml.

## Publishing a release (GitHub Pages)
The setup page is published at https://fedevel.github.io/clock/ together with the newest release
(release/manifest.json and release/files/). The page offers "Update to ..." when the clock runs an
older version. A release is a tag; its message lines are the notes shown next to the button:

```bash
git tag -a fw-2027.01.05 -m "Timer and stopwatch from the page" -m "Pause for the timer"
git push origin fw-2027.01.05
```

The workflow .github/workflows/pages.yml runs the tests, builds the site with tools/make_release.py
and publishes it. One-time setup on GitHub: Settings > Pages > Source: "GitHub Actions".
To try a release locally: `python tools/make_release.py 2027.01.05 /tmp/site`.


# Testing on a computer
The firmware can be run and tested without the clock:

```bash
cd Software
python -m pytest
```

See emulator/README.md for details.
