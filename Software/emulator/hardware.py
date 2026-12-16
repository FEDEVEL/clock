"""
Virtual models of the parts on the FDVL clock board (V1I1).

Everything here is driven by the emulator's virtual time (``emu.t``, seconds
since the emulator was created). Nothing here talks to real hardware.

Board facts used by the models (from the schematic):
- MAX31343 RTC on I2C1 (SDA GP10, SCL GP11), address 0x68, SQW -> GP9 (1 Hz)
- 28 segment LEDs on GP18 (via level shifter), 3 more (colon + spare) on GP28
- Buttons BOTTOM/UP/DOWN on GP15/GP14/GP13, active low with external pull-ups
- LDR divider on GP27 (ADC1): lower value = brighter room
- Buzzer driven by a 2N7002 on GP29 (A3)
"""

import datetime
import struct

BUTTON_PINS = {"BOTTOM": "GP15", "UP": "GP14", "DOWN": "GP13"}
SQW_PIN = "GP9"
LIGHT_PIN = "GP27"
BUZZER_PIN = "GP29"
DIGITS_PIN = "GP18"
DOTS_PIN = "GP28"
I2C_SDA_PIN = "GP10"
I2C_SCL_PIN = "GP11"
RTC_ADDRESS = 0x68

# Rough costs (virtual seconds) of hardware operations, so that busy loops
# advance time and the main loop period is realistic.
COST_PIN_READ = 5e-6
COST_ADC_READ = 20e-6
COST_SERIAL_OP = 5e-6
COST_PRINT = 50e-6
COST_PIXEL = 30e-6  # ~24 bits * 1.25 us per pixel
I2C_BYTE_TIME = 9 / 100_000  # 100 kHz bus


def cp_float(x):
    """
    Round a value the way CircuitPython stores floats on the RP2040:
    a 32-bit float with the lowest 2 mantissa bits dropped ("30-bit floats").
    """
    bits = struct.unpack("<I", struct.pack("<f", x))[0] & ~0x3
    return struct.unpack("<f", struct.pack("<I", bits))[0]


def bcd(v):
    return ((v // 10) << 4) | (v % 10)


def unbcd(v):
    return (v >> 4) * 10 + (v & 0x0F)


class MAX31343:
    """
    Register-level model of the MAX31343 RTC. Time registers (0x06-0x0C) are
    computed live from virtual time; other registers are plain storage.
    The SQW output is a 1 Hz square wave, high for the first half of each second.
    """

    POWER_ON_TIME = datetime.datetime(1900, 1, 1)  # all time registers reset to 0/1

    def __init__(self, emu, now=None):
        self.emu = emu
        self.present = True
        self.fail = False  # when True every I2C transfer raises OSError(EIO)
        self.regs = bytearray(0x80)
        self.regs[0x1A], self.regs[0x1B] = 22, 0x40  # temperature sensor: 22.25 °C
        self.pointer = 0
        self.write_log = []  # (t, register, bytes) for every write
        self.set_datetime(now)

    # --- time keeping -------------------------------------------------
    def set_datetime(self, dt, dow=None):
        if dt is None:
            dt = self.POWER_ON_TIME
            dow = 1
        if dow is None:
            dow = (dt.weekday() + 1) % 7 + 1  # 1 = Sunday (firmware convention)
        self._base = dt
        self._base_t = self.emu.t
        self._base_dow = dow
        self._pending = None

    # Measured on the real MAX31343: a time written over I2C is not visible for ~1 s (reads
    # return the old, still running time); then it appears, counted from the moment of the
    # write, and the 1 Hz phase restarts at the write (new seconds at write + 1 s, 2 s, ...).
    WRITE_DELAY = 1.0

    def now(self):
        p = self._pending
        if p is not None and self.emu.t >= p[2] + self.WRITE_DELAY:
            self._pending = None
            self._base, self._base_dow, self._base_t = p[0], p[1], p[2]
        return self._base + datetime.timedelta(seconds=self.emu.t - self._base_t)

    def dow(self):
        days = (self.now().date() - self._base.date()).days
        return (self._base_dow - 1 + days) % 7 + 1

    # On the real chip the 1 Hz edge sometimes comes a little before the new second is readable
    # (40-min check on 2026-12-13: ~6% of reads right after an edge got the old second).
    # Modelled as the edge 20 ms early (worst case, not measured exactly).
    SQW_LEAD = 0.020

    def sqw_now(self):
        return self.now() + datetime.timedelta(seconds=self.SQW_LEAD)

    def sqw(self):
        n = self.sqw_now()
        frac = n.microsecond / 1e6
        return frac < 0.5

    # --- registers ----------------------------------------------------
    def read_register(self, reg):
        n = self.now()
        if reg == 0x06:
            return bcd(n.second)
        if reg == 0x07:
            return bcd(n.minute)
        if reg == 0x08:
            return bcd(n.hour)
        if reg == 0x09:
            return self.dow()
        if reg == 0x0A:
            return bcd(n.day)
        if reg == 0x0B:
            return bcd(n.month) | (0x80 if n.year >= 2000 else 0)
        if reg == 0x0C:
            return bcd(n.year % 100)
        return self.regs[reg & 0x7F]

    def i2c_write(self, data):
        if not data:
            return
        self.pointer = data[0]
        payload = bytes(data[1:])
        if not payload:
            return
        self.write_log.append((self.emu.t, self.pointer, payload))
        time_regs = {r: self.read_register(r) for r in range(0x06, 0x0D)}
        touched_time = False
        for b in payload:
            if 0x06 <= self.pointer <= 0x0C:
                time_regs[self.pointer] = b
                touched_time = True
            else:
                self.regs[self.pointer & 0x7F] = b
            self.pointer = (self.pointer + 1) & 0x7F
        if touched_time:
            century = 2000 if time_regs[0x0B] & 0x80 else 1900
            try:
                dt = datetime.datetime(
                    century + unbcd(time_regs[0x0C]),
                    unbcd(time_regs[0x0B] & 0x1F),
                    unbcd(time_regs[0x0A] & 0x3F),
                    unbcd(time_regs[0x08] & 0x3F),
                    unbcd(time_regs[0x07] & 0x7F),
                    unbcd(time_regs[0x06] & 0x7F),
                )
            except ValueError:
                self.emu.note("RTC: invalid date written {}".format(time_regs))
                return
            self._pending = (dt, time_regs[0x09] & 0x07, self.emu.t)

    def i2c_read(self, n):
        out = bytearray()
        for _ in range(n):
            out.append(self.read_register(self.pointer))
            if self.pointer == 0x00:
                self.regs[0x00] = 0  # status flags: reading clears them
            self.pointer = (self.pointer + 1) & 0x7F
        return out


class Strip:
    """State of one physical chain of addressable LEDs (latched by the LEDs)."""

    def __init__(self, pin, n):
        self.pin = pin
        self.n = n
        self.raw = [(0, 0, 0)] * n
        self.brightness = 1.0
        self.shows = 0
        self.last_show = None
        self.first_show_phase = None  # "boot" or "code": which program sent the first data


class Hardware:
    """All board-level state that survives a microcontroller reset."""

    def __init__(self, emu, rtc_time, light, rtc_present):
        self.emu = emu
        self.rtc = MAX31343(emu, rtc_time)
        self.rtc.present = rtc_present
        self.buttons = {name: False for name in BUTTON_PINS}
        self.light = light  # raw 16-bit ADC reading of the LDR divider
        self.strips = {DIGITS_PIN: Strip(DIGITS_PIN, 28), DOTS_PIN: Strip(DOTS_PIN, 3)}
        self.buzzer_log = []  # (t, duty_cycle, frequency)
        self.fs = {}  # path -> str or bytes, the CIRCUITPY flash
        self.dirs = set()  # folders on it ("/fw_a" ...)
        self.serial_rx = bytearray()  # host -> clock (data port)
        self.serial_tx = bytearray()  # clock -> host (data port)
        self.console = []  # (t, text) printed by the firmware

    def i2c_device(self, address):
        if address == RTC_ADDRESS and self.rtc.present:
            return self.rtc
        return None

    def read_digital(self, pin_name, pull):
        """Logic level seen on a GPIO input."""
        for name, pin in BUTTON_PINS.items():
            if pin == pin_name:
                return not self.buttons[name]  # external 10k pull-up, switch to GND
        if pin_name == SQW_PIN:
            # open-drain output: only high if something pulls it up
            if not self.rtc.present:
                return pull == "UP"
            return self.rtc.sqw() and pull == "UP"
        return pull == "UP"

    def read_analog(self, pin_name):
        if pin_name == LIGHT_PIN:
            return max(0, min(65535, int(self.light)))
        return 0
