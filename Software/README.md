# What is here
- Circuitpython (file adafruit-circuitpython-raspberry_pi_pico-en_US-10.3.2.uf2)
- Clock firmware source files (inside of RP2040 Files)
- Clock configuration website (RP2040 Files/clock_setup.html)
- Emulator and automated tests (emulator/, tests/): run the firmware on a computer, see emulator/README.md

# To flash the firmware
## Flash this first - Circuitpython
Connect the board to USB and quickly press Reset button twice. The board will appear as RPI-RP2 storage. Copy adafruit-circuitpython-raspberry_pi_pico-en_US-10.3.2.uf2 file there. You need to do this only once. The firmware needs CircuitPython 10.3.0 or newer (settings.toml switches off the start-up wait that made a short power dip leave the clock dark).

## Updating the clock firmware
Before this, you need to have Circuitpython running on the clock board already (see the previous step). To update the clock software, folow these steps:
1. Hold the BOTTOM button (USR1 on the schematic) down and connect the board to USB
1. The board will be mounted as CIRCUITPY storage
1. Copy all the files from RP2040 Files directory to CIRCUITPY storage (clock_setup.html and README.md are not needed)


# Testing on a computer
The firmware can be run and tested without the clock:

```bash
cd Software
python -m pytest
```

See emulator/README.md for details.
