"""
Stand-ins for the CircuitPython modules the firmware uses. A fresh set is made
for every (emulated) microcontroller boot by ``make_modules(emu)``.

The fakes try to behave like CircuitPython 9 on the RP2040 where it matters
for finding bugs: pins can only be claimed once, ``usb_cdc.data`` only exists
if boot.py enabled it, neopixel values must be ints 0-255, I2C needs a lock,
the flash is read-only to code while the USB drive is enabled, and
``time.monotonic()`` has CircuitPython's reduced float precision.
"""

import io
import json
import time as _real_time
import types

from . import hardware as hwmod


class Pin:
    def __init__(self, name):
        self.name = name

    def __repr__(self):
        return "board.{}".format(self.name)


def _module(name, **attrs):
    m = types.ModuleType(name)
    m.__dict__.update(attrs)
    return m


def make_modules(emu):
    hw = emu.hw
    claimed = {}  # pin name -> owner description

    def claim(pin, owner):
        if not isinstance(pin, Pin):
            raise TypeError("expected a Pin, got {!r}".format(pin))
        if pin.name in claimed:
            raise ValueError("{} in use".format(pin.name))
        claimed[pin.name] = owner

    def release(pin):
        claimed.pop(pin.name, None)

    # ------------------------------------------------------------ board
    pins = {"GP{}".format(i): Pin("GP{}".format(i)) for i in range(30)}
    board = _module("board", **pins)
    board.A0, board.A1, board.A2, board.A3 = pins["GP26"], pins["GP27"], pins["GP28"], pins["GP29"]
    board.LED = pins["GP25"]
    board.VOLTAGE_MONITOR = pins["GP29"]
    board.SMPS_MODE = pins["GP23"]
    board.VBUS_SENSE = pins["GP24"]

    # ------------------------------------------------------------ microcontroller / watchdog
    class WatchDogMode:
        RAISE = "RAISE"
        RESET = "RESET"

    class WatchDogTimeout(Exception):
        pass

    class WatchDogTimer:
        def __init__(self):
            self._timeout = None
            self._mode = None

        @property
        def timeout(self):
            return self._timeout

        @timeout.setter
        def timeout(self, value):
            if value > 8.388:
                raise ValueError("timeout must be <= 8.388")
            self._timeout = value

        @property
        def mode(self):
            return self._mode

        @mode.setter
        def mode(self, value):
            if self._timeout is None:
                raise ValueError("timeout must be set first")
            self._mode = value
            # CircuitPython 10: mode = None stops the watchdog (deinit() is gone)
            emu.watchdog_deadline = None if value is None else emu.t + self._timeout

        def feed(self):
            if self._mode is not None:  # CircuitPython 10: feeding a stopped watchdog does nothing
                emu.watchdog_deadline = emu.t + self._timeout

    def mc_reset():
        emu.request_reset("microcontroller.reset()")

    class ResetReason:
        POWER_ON = "microcontroller.ResetReason.POWER_ON"
        SOFTWARE = "microcontroller.ResetReason.SOFTWARE"
        WATCHDOG = "microcontroller.ResetReason.WATCHDOG"
        RESET_PIN = "microcontroller.ResetReason.RESET_PIN"

    class _Cpu:
        temperature = 27.0
        frequency = 125_000_000
        voltage = 3.3
        uid = bytearray(b"\xe6\x61\x38\x52\x83\x1a\x2b\x3c")

        @property
        def reset_reason(self):
            return getattr(ResetReason, emu.last_reset_reason)

    microcontroller = _module(
        "microcontroller",
        Pin=Pin,
        watchdog=WatchDogTimer(),
        nvm=emu.nvm,
        reset=mc_reset,
        cpu=_Cpu(),
        ResetReason=ResetReason,
    )
    watchdog = _module("watchdog", WatchDogMode=WatchDogMode, WatchDogTimeout=WatchDogTimeout)

    # ------------------------------------------------------------ digitalio
    class Direction:
        INPUT = "INPUT"
        OUTPUT = "OUTPUT"

    class Pull:
        UP = "UP"
        DOWN = "DOWN"

    class DriveMode:
        PUSH_PULL = "PUSH_PULL"
        OPEN_DRAIN = "OPEN_DRAIN"

    class DigitalInOut:
        def __init__(self, pin):
            claim(pin, "DigitalInOut")
            self._pin = pin
            self._direction = Direction.INPUT
            self._pull = None
            self._out = False
            self._alive = True

        def _check(self):
            if not self._alive:
                raise ValueError("Object has been deinitialized and can no longer be used.")

        def deinit(self):
            if self._alive:
                release(self._pin)
                self._alive = False

        def __enter__(self):
            return self

        def __exit__(self, *a):
            self.deinit()

        def switch_to_input(self, pull=None):
            self._check()
            self._direction = Direction.INPUT
            self._pull = pull

        def switch_to_output(self, value=False, drive_mode=DriveMode.PUSH_PULL):
            self._check()
            self._direction = Direction.OUTPUT
            self._out = value

        @property
        def direction(self):
            return self._direction

        @direction.setter
        def direction(self, d):
            self._check()
            self._direction = d

        @property
        def pull(self):
            return self._pull

        @pull.setter
        def pull(self, p):
            self._check()
            if self._direction != Direction.INPUT:
                raise AttributeError("Pull not used when direction is output.")
            self._pull = p

        @property
        def value(self):
            self._check()
            emu.advance(hwmod.COST_PIN_READ)
            if self._direction == Direction.OUTPUT:
                return self._out
            return hw.read_digital(self._pin.name, self._pull)

        @value.setter
        def value(self, v):
            self._check()
            self._out = bool(v)

    digitalio = _module("digitalio", DigitalInOut=DigitalInOut, Direction=Direction, Pull=Pull, DriveMode=DriveMode)

    # ------------------------------------------------------------ analogio
    class AnalogIn:
        def __init__(self, pin):
            if pin.name not in ("GP26", "GP27", "GP28", "GP29"):
                raise ValueError("Invalid pin")
            claim(pin, "AnalogIn")
            self._pin = pin
            self.reference_voltage = 3.3

        @property
        def value(self):
            emu.advance(hwmod.COST_ADC_READ)
            return hw.read_analog(self._pin.name)

        def deinit(self):
            release(self._pin)

    analogio = _module("analogio", AnalogIn=AnalogIn)

    # ------------------------------------------------------------ pwmio
    class PWMOut:
        def __init__(self, pin, *, duty_cycle=0, frequency=500, variable_frequency=False):
            claim(pin, "PWMOut")
            if not 0 <= duty_cycle <= 65535:
                raise ValueError("duty_cycle must be 0-65535")
            self._pin = pin
            self._frequency = frequency
            self._variable = variable_frequency
            self._duty = duty_cycle
            self._alive = True
            self._log()

        def _log(self):
            if self._pin.name == hwmod.BUZZER_PIN:
                hw.buzzer_log.append((emu.t, self._duty, self._frequency))

        @property
        def duty_cycle(self):
            return self._duty

        @duty_cycle.setter
        def duty_cycle(self, v):
            if not self._alive:
                raise ValueError("Object has been deinitialized and can no longer be used.")
            if not isinstance(v, int) or not 0 <= v <= 65535:
                raise ValueError("duty_cycle must be an int 0-65535")
            if v != self._duty:
                self._duty = v
                self._log()

        @property
        def frequency(self):
            return self._frequency

        @frequency.setter
        def frequency(self, f):
            if not self._variable:
                raise AttributeError("PWM frequency not writable when variable_frequency is False on construction.")
            self._frequency = f
            self._log()

        def deinit(self):
            if self._alive:
                self._alive = False
                if self._duty:
                    self._duty = 0
                    self._log()
                release(self._pin)

    pwmio = _module("pwmio", PWMOut=PWMOut)

    # ------------------------------------------------------------ busio
    class I2C:
        def __init__(self, scl, sda, *, frequency=100000, timeout=255):
            claim(scl, "I2C SCL")
            claim(sda, "I2C SDA")
            self._locked = False
            self._pins = (scl, sda)

        def try_lock(self):
            if self._locked:
                return False
            self._locked = True
            return True

        def unlock(self):
            self._locked = False

        def deinit(self):
            for p in self._pins:
                release(p)

        def _device(self, address, nbytes):
            if not self._locked:
                raise RuntimeError("Function requires lock")
            emu.advance((nbytes + 2) * hwmod.I2C_BYTE_TIME)
            dev = hw.i2c_device(address)
            if dev is None:
                raise OSError(19, "No such device")  # NACK
            if getattr(dev, "fail", False):
                raise OSError(5, "Input/output error")
            return dev

        def scan(self):
            if not self._locked:
                raise RuntimeError("Function requires lock")
            return [hwmod.RTC_ADDRESS] if hw.rtc.present else []

        def writeto(self, address, buffer, *, start=0, end=None):
            data = bytes(buffer[start:end])
            self._device(address, len(data)).i2c_write(data)

        def readfrom_into(self, address, buffer, *, start=0, end=None):
            end = len(buffer) if end is None else end
            dev = self._device(address, end - start)
            buffer[start:end] = dev.i2c_read(end - start)

        def writeto_then_readfrom(self, address, out_buffer, in_buffer, *,
                                  out_start=0, out_end=None, in_start=0, in_end=None):
            data = bytes(out_buffer[out_start:out_end])
            in_end = len(in_buffer) if in_end is None else in_end
            dev = self._device(address, len(data) + in_end - in_start)
            dev.i2c_write(data)
            in_buffer[in_start:in_end] = dev.i2c_read(in_end - in_start)

    busio = _module("busio", I2C=I2C)

    # ------------------------------------------------------------ neopixel
    ORDERS = ("RGB", "RBG", "GRB", "GBR", "BRG", "BGR")

    class NeoPixel:
        def __init__(self, pin, n, *, bpp=3, brightness=1.0, auto_write=True, pixel_order=None):
            if pixel_order is not None and pixel_order not in ORDERS:
                raise ValueError("Invalid pixel_order")
            claim(pin, "NeoPixel")
            self._pin = pin
            self._n = n
            self._buf = [(0, 0, 0)] * n
            self._brightness = min(max(brightness, 0.0), 1.0)
            self.auto_write = auto_write
            strip = hw.strips.get(pin.name)
            if strip is None or strip.n < n:
                hw.strips[pin.name] = hwmod.Strip(pin.name, n)

        def __len__(self):
            return self._n

        @staticmethod
        def _check_color(value):
            if isinstance(value, int):
                if not 0 <= value <= 0xFFFFFF:
                    raise ValueError("color out of range")
                return ((value >> 16) & 0xFF, (value >> 8) & 0xFF, value & 0xFF)
            if not isinstance(value, tuple) or len(value) != 3:
                raise ValueError("Expected tuple of length 3, got {!r}".format(value))
            for c in value:
                if not isinstance(c, int):
                    raise TypeError("can't convert {} to int".format(type(c).__name__))
                if not 0 <= c <= 255:
                    raise ValueError("color component out of range: {!r}".format(value))
            return value

        def __setitem__(self, idx, value):
            if isinstance(idx, slice):
                for i, v in zip(range(*idx.indices(self._n)), value):
                    self._buf[i] = self._check_color(v)
            else:
                if not -self._n <= idx < self._n:
                    raise IndexError("index out of range")
                self._buf[idx] = self._check_color(value)
            if self.auto_write:
                self.show()

        def __getitem__(self, idx):
            return self._buf[idx]

        def fill(self, color):
            c = self._check_color(color)
            self._buf = [c] * self._n
            if self.auto_write:
                self.show()

        @property
        def brightness(self):
            return self._brightness

        @brightness.setter
        def brightness(self, value):
            self._brightness = min(max(float(value), 0.0), 1.0)
            if self.auto_write:
                self.show()

        def show(self):
            emu.advance(self._n * hwmod.COST_PIXEL)
            strip = hw.strips[self._pin.name]
            strip.raw = list(self._buf) + strip.raw[self._n:]
            strip.brightness = self._brightness
            strip.shows += 1
            strip.last_show = emu.t
            if strip.first_show_phase is None:
                strip.first_show_phase = emu.phase
            emu.on_show()

        def deinit(self):
            release(self._pin)

    neopixel = _module("neopixel", NeoPixel=NeoPixel, GRB="GRB", RGB="RGB")

    # ------------------------------------------------------------ neopixel_write (built-in)
    def neopixel_write(dio, buf):
        """Send raw GRB bytes on a DigitalInOut that is an output (as on CircuitPython)."""
        if not isinstance(dio, DigitalInOut):
            raise TypeError("expected DigitalInOut")
        dio._check()
        if dio._direction != Direction.OUTPUT:
            raise ValueError("Pin must be an output")
        data = bytes(buf)
        n = len(data) // 3
        emu.advance(n * hwmod.COST_PIXEL)
        name = dio._pin.name
        strip = hw.strips.get(name)
        if strip is None or strip.n < n:
            strip = hw.strips[name] = hwmod.Strip(name, n)
        pixels = [(data[3 * i + 1], data[3 * i], data[3 * i + 2]) for i in range(n)]
        strip.raw = pixels + strip.raw[n:]
        strip.brightness = 1.0
        strip.shows += 1
        strip.last_show = emu.t
        if strip.first_show_phase is None:
            strip.first_show_phase = emu.phase
        emu.on_show()

    neopixel_write_mod = _module("neopixel_write", neopixel_write=neopixel_write)

    # ------------------------------------------------------------ countio
    class Edge:
        RISE, FALL, RISE_AND_FALL = "RISE", "FALL", "RISE_AND_FALL"

    class Counter:
        """Hardware edge counter. Only the RTC's 1 Hz SQW pin is modelled: its rising edge
        is the RTC's second change, so the count follows the RTC's whole seconds."""
        def __init__(self, pin, *, edge=Edge.FALL, pull=None):
            claim(pin, self)
            self._pin = pin
            self._count = 0
            self._last = self._rtc_second()

        def _rtc_second(self):
            if self._pin.name != hwmod.SQW_PIN or not hw.rtc.present:
                return None
            return int(hw.rtc.sqw_now().timestamp())

        @property
        def count(self):
            emu.advance(hwmod.COST_PIN_READ)
            now = self._rtc_second()
            if now is not None and self._last is not None and now > self._last:
                self._count += now - self._last
            if now is not None:
                self._last = now
            return self._count

        @count.setter
        def count(self, v):
            self._count = v

        def reset(self):
            self._count = 0

        def deinit(self):
            release(self._pin)

    countio = _module("countio", Counter=Counter, Edge=Edge)

    # ------------------------------------------------------------ usb_cdc
    class Serial:
        def __init__(self):
            self.timeout = 1.0
            self.write_timeout = None

        @property
        def connected(self):
            return True

        @property
        def in_waiting(self):
            emu.advance(hwmod.COST_SERIAL_OP)
            return len(hw.serial_rx)

        def read(self, size=1):
            emu.advance(hwmod.COST_SERIAL_OP)
            # with timeout=0 this returns whatever is available (maybe b"")
            if size is None:
                size = len(hw.serial_rx)
            out = bytes(hw.serial_rx[:size])
            del hw.serial_rx[:size]
            return out

        def readline(self, size=-1):
            emu.advance(hwmod.COST_SERIAL_OP)
            i = hw.serial_rx.find(b"\n")
            if i < 0:
                return b""
            out = bytes(hw.serial_rx[: i + 1])
            del hw.serial_rx[: i + 1]
            return out

        def write(self, buf):
            emu.advance(hwmod.COST_SERIAL_OP + len(buf) * 1e-6)
            hw.serial_tx.extend(bytes(buf))
            return len(buf)

        def reset_input_buffer(self):
            hw.serial_rx.clear()

        def flush(self):
            pass

    usb_state = {"console": True, "data": False}
    usb_cdc = _module("usb_cdc", console=Serial(), data=None, Serial=Serial)

    def usb_enable(*, console=True, data=False):
        if emu.phase != "boot":
            raise RuntimeError("Cannot change USB devices now")
        usb_state["console"] = console
        usb_state["data"] = data

    usb_cdc.enable = usb_enable
    usb_cdc._state = usb_state

    # ------------------------------------------------------------ storage
    storage_state = {"usb_drive": True, "remounted_rw": False}

    def enable_usb_drive():
        if emu.phase != "boot":
            raise RuntimeError("Cannot change USB devices now")
        storage_state["usb_drive"] = True

    def disable_usb_drive():
        if emu.phase != "boot":
            raise RuntimeError("Cannot change USB devices now")
        storage_state["usb_drive"] = False

    def remount(path, readonly=False, *, disable_concurrent_write_protection=False):
        storage_state["remounted_rw"] = not readonly

    storage = _module("storage", enable_usb_drive=enable_usb_drive, disable_usb_drive=disable_usb_drive,
                      remount=remount, _state=storage_state)

    # ------------------------------------------------------------ supervisor
    def ticks_ms():
        return (int(emu.uptime() * 1000) + (1 << 29) - 65_000) & ((1 << 29) - 1)

    def reload():
        emu.request_reset("supervisor.reload()")

    usb_id = {}

    def set_usb_identification(manufacturer=None, product=None, vid=None, pid=None):
        if emu.phase != "boot":
            raise RuntimeError("Cannot change USB devices now")
        usb_id.update(manufacturer=manufacturer, product=product)

    supervisor = _module("supervisor", ticks_ms=ticks_ms, reload=reload,
                         set_usb_identification=set_usb_identification, _usb_id=usb_id,
                         runtime=types.SimpleNamespace(serial_connected=True, usb_connected=True,
                                                        run_reason="supervisor.RunReason.STARTUP"))

    # ------------------------------------------------------------ time
    def monotonic():
        return emu.monotonic()

    def monotonic_ns():
        return int(round(emu.uptime() * 1e9))

    def sleep(seconds):
        if seconds < 0:
            raise ValueError("sleep length must be non-negative")
        emu.advance(seconds + emu.loop_overhead)

    time_mod = _module("time", monotonic=monotonic, monotonic_ns=monotonic_ns, sleep=sleep,
                       struct_time=_real_time.struct_time)

    def _time():
        return 946684800 + int(emu.uptime())  # internal RTC starts at 2000-01-01

    time_mod.time = _time
    time_mod.localtime = lambda secs=None: _real_time.gmtime(_time() if secs is None else secs)
    time_mod.mktime = lambda st: int(_real_time.mktime(st))

    # ------------------------------------------------------------ os (minimal, backed by the virtual flash)
    def listdir(path="/"):
        path = emu.fs_path(path).rstrip("/")
        if path and path not in hw.dirs:
            raise OSError(2, "No such file/directory")
        prefix = path + "/"
        names = {p[len(prefix):].split("/")[0] for p in hw.fs if p.startswith(prefix)}
        names |= {d[len(prefix):].split("/")[0] for d in hw.dirs if d.startswith(prefix)}
        return sorted(names)

    def mkdir(path):
        path = emu.fs_path(path).rstrip("/")
        emu.fs_check_writable()
        if path in hw.dirs or path in hw.fs:
            raise OSError(17, "File exists")
        hw.dirs.add(path)

    def statvfs(path="/"):
        # the Pico's CIRCUITPY drive: about 1 MB in 512-byte blocks
        used = sum(len(v) for v in hw.fs.values()) + sum(
            p.stat().st_size for p in emu.firmware_dir.glob("*") if p.is_file())
        blocks = 2000
        free = max(0, blocks - (used + 511) // 512)
        return (512, 512, blocks, free, free, 0, 0, 0, 0, 255)

    def remove(path):
        path = emu.fs_path(path)
        emu.fs_check_writable()
        if path not in hw.fs:
            raise OSError(2, "No such file/directory")
        if emu.open_writers.get(path):
            emu.fs_eio = True
        del hw.fs[path]

    def rename(a, b):
        a, b = emu.fs_path(a), emu.fs_path(b)
        emu.fs_check_writable()
        hw.fs[b] = hw.fs.pop(a)

    def stat(path):
        path = emu.fs_path(path)
        if path not in hw.fs:
            raise OSError(2, "No such file/directory")
        return (0x8000, 0, 0, 0, 0, 0, len(hw.fs[path]), 0, 0, 0)

    os_mod = _module("os", listdir=listdir, mkdir=mkdir, statvfs=statvfs, remove=remove, rename=rename, stat=stat, sync=lambda: None,
                     getenv=lambda k, d=None: d, sep="/",
                     uname=lambda: _Uname("rp2040", "rp2040", "10.3.2", "10.3.2 emulated", "Raspberry Pi Pico with rp2040"))

    import gc as host_gc
    # CircuitPython's gc also reports the heap; the RP2040 has about 190 kB for Python
    gc_mod = _module("gc", collect=host_gc.collect, enable=host_gc.enable, disable=host_gc.disable,
                     mem_free=lambda: 150000, mem_alloc=lambda: 40000)

    return {
        "board": board, "microcontroller": microcontroller, "watchdog": watchdog, "gc": gc_mod,
        "digitalio": digitalio, "analogio": analogio, "pwmio": pwmio, "busio": busio,
        "neopixel": neopixel, "neopixel_write": neopixel_write_mod, "countio": countio, "usb_cdc": usb_cdc, "storage": storage, "supervisor": supervisor,
        "time": time_mod, "os": os_mod, "json": json,
        "_release_all": lambda: claimed.clear(),
    }


import collections
_Uname = collections.namedtuple("uname_result", "sysname nodename release version machine")


class VirtualFile(io.StringIO):
    """A text file on the virtual CIRCUITPY drive; written content is committed on close."""

    def __init__(self, emu, path, mode, initial=""):
        if isinstance(initial, bytes):
            initial = initial.decode("utf-8")
        super().__init__(initial if "w" not in mode else "")
        self._emu = emu
        self._path = path
        self._mode = mode
        self._boot = emu.boots
        if "a" in mode:
            self.seek(0, io.SEEK_END)

    def close(self):
        # A file still open at a power cut or restart is lost with that start: it must not write
        # later (Python closes it when it is collected, at an unpredictable time).
        if not self.closed and any(c in self._mode for c in "wa+") and self._boot == self._emu.boots:
            self._emu.hw.fs[self._path] = self.getvalue()
        super().close()


class VirtualBinaryFile(io.BytesIO):
    """A binary file on the virtual CIRCUITPY drive; written content is committed on close."""

    def __init__(self, emu, path, mode, initial=b""):
        if isinstance(initial, str):
            initial = initial.encode("utf-8")
        super().__init__(initial if "w" not in mode else b"")
        self._emu = emu
        self._path = path
        self._mode = mode
        self._boot = emu.boots
        if "a" in mode:
            self.seek(0, io.SEEK_END)
        self._writer = any(c in mode for c in "wa+")
        if self._writer:
            emu.open_writers[path] = emu.open_writers.get(path, 0) + 1

    def write(self, data):
        if self._emu.fs_eio and self._boot == self._emu.boots:
            raise OSError(5, "Input/output error")
        return super().write(data)

    def close(self):
        # A file still open at a power cut or restart is lost with that start: it must not write
        # later (Python closes it when it is collected, at an unpredictable time).
        if not self.closed and self._writer and self._boot == self._emu.boots:
            n = self._emu.open_writers.get(self._path, 0)
            if n > 1:
                self._emu.open_writers[self._path] = n - 1
            else:
                self._emu.open_writers.pop(self._path, None)
        if not self.closed and any(c in self._mode for c in "wa+") and self._boot == self._emu.boots:
            self._emu.hw.fs[self._path] = self.getvalue()
        super().close()
