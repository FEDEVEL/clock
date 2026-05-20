# FDVL Clock

This folder contains the software implementation for the clock.

## Running on your device

You must upload the necessary files to your device. To do this:
1. Connect the device while holding down the `BOTTOM` button. This will connect the device as a storage device. You may then upload files to it. You must upload the following from this folder:
    - `/lib`: Contains the neopixel library for controlling pixels.
    - `/*.py`: All python source files from this folder. 
    - `settings.txt`: Contains the default settings for the clock. Should theoretically not be necessary, but it will be created regardless when changing settings.

    You do **not** have to include the `/tests`, `clock_setup.html` or `README.md` files.
2. The clock should start running automatically, if it doesn't, you may try reseting using the `RST` button. 
3. If you want to change any settings, disconnect the clock and connect it **without** holding the `BOTTOM` button. You may then open `clock_setup.html`, select your board's data port (on my device it's the COM port with the higher number), and change any settings. Remember to send them to the device via the button at the bottom of the page.

## Usage

The clock comes with 3 screens:

- **TIME**: Displays the current time. It will adjust brightness based on the surrounding light level, and will automatically adjust it's time based on daylight savings, if configured to do so on the settings page. 
- **TIMER**: Can be accessed by pressing the `UP` button while in the TIME screen. You may then do the following:
    - Press `UP` to add 5 seconds to the timer.
    - Press `DOWN` to add 1 minute to the timer.
    - Press `BOTTOM` to return back to the TIME screen.
    
    The timer will automatically beep when reaching zero, even if it's in the background. The timer will also continue into negative numbers, but will reset if it reaches more than 10 minutes. You can also reset the timer by hodling the `BOTTOM` button.
- **STOPWATCH**: Can be accessed by pressing the `DOWN` button while in the TIME screen. The actions are then:
    - Press `UP` to pause and resume the stopwatch.
    - Press `DOWN` to reset the stopwatch. This only works if it is currently paused.
    - Press `BOTTOM` to return back to the TIME screen.

## Structure

Most of the code is documented in the relevant files.
However, keep in mind that upon starting, the `boot.py` script is run, and then `code.py`. These must be named according to that format. 

The `/tests` folder contains some automated tests which can be run using:

```bash
pytest .
# or (depending on how you install python)
py -m pytest .
```

Currently we only test that the DST offsetting works correctly. 