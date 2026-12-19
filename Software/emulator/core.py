"""
The emulator: runs the unmodified firmware (boot.py, then code.py) from
``Software/RP2040 Files`` against the fake CircuitPython modules, on virtual time.

The firmware runs in its own thread. It only ever runs while the controlling
script is waiting in ``run()``; every hardware call or ``time.sleep()`` advances
virtual time, and when the requested time is reached control returns to the
script. So a test can press buttons, change the light level, send serial
commands or break the I2C bus between steps, and days of clock time take
seconds.

Typical use::

    emu = Emulator(rtc_time=datetime(2026, 3, 29, 1, 59, 30), settings={"dst_mode": 1})
    emu.run(60)
    assert emu.display.text == "03:00"
    emu.press("UP")
    emu.run(1)
"""

import builtins
import datetime
import os
import heapq
import json
import pathlib
import threading
import traceback

from . import fakes
from . import hardware as hwmod
from .display import DisplayState

DEFAULT_FIRMWARE_DIR = pathlib.Path(__file__).resolve().parent.parent / "RP2040 Files"
FIRMWARE_FILES = ("boot.py", "code.py")


class FirmwareHang(RuntimeError):
    """The firmware ran for too long in real time without touching any hardware."""


class _Stop(BaseException):
    """Used to unwind the firmware thread when the emulator is closed."""


class _Reset(BaseException):
    """Used to unwind the firmware thread on a watchdog / software reset."""

    def __init__(self, reason):
        super().__init__(reason)
        self.reason = reason


class Emulator:
    def __init__(self, rtc_time=datetime.datetime(2025, 6, 15, 12, 0, 0), *, settings="repo",
                 light=40000, uptime=5.0, precision="circuitpython", loop_overhead=0.004,
                 rtc_present=True, hold_at_boot=(), firmware_dir=None, echo=False,
                 hang_timeout=20.0, start=True):
        """
        rtc_time      datetime held by the RTC at start (standard time), or None for a
                      dead backup battery (registers at power-on reset values)
        settings      "repo": copy settings.txt from the firmware folder, None: no file,
                      dict: written as JSON, str: written as-is
        light         raw ADC value of the light sensor (lower = brighter)
        uptime        seconds since power-on when the emulation starts (time.monotonic)
        precision     "circuitpython" (30-bit floats) or "exact" for time.monotonic()
        loop_overhead virtual seconds of CPU time added to every time.sleep() call
        hold_at_boot  buttons held down when the clock is powered (e.g. ("BOTTOM",))
        """
        self.firmware_dir = pathlib.Path(firmware_dir or os.environ.get("CLOCK_FIRMWARE_DIR") or DEFAULT_FIRMWARE_DIR)
        self.t = 0.0
        self.last_reset_reason = "POWER_ON"  # microcontroller.cpu.reset_reason after the next start
        self.precision = precision
        self.loop_overhead = loop_overhead
        self.echo = echo
        self.hang_timeout = hang_timeout
        self.hw = hwmod.Hardware(self, rtc_time, light, rtc_present)
        self.nvm = bytearray(b"\xff" * 4096)  # erased flash, like a new RP2040
        self.watchdog_deadline = None
        self.phase = "off"
        self.boots = 0  # firmware starts so far: a file left open by an earlier start never writes
        # Like the clock's drive: a file deleted while still open for writing breaks later writes
        # (EIO) until the next start (seen 2026-12-19 on a retried update).
        self.open_writers = {}
        self.fs_eio = False
        self.history = []  # (t, DisplayState) whenever the shown picture changes
        self.notes = []
        self.crashes = []  # (t, formatted traceback) for every unhandled firmware exception
        self.resets = []  # (t, reason)
        self.code_globals = None
        self.modules = {}

        self._uptime0 = uptime
        self._power_on_t = 0.0
        self._events = []
        self._seq = 0
        self._target = 0.0
        self._fw_sem = threading.Semaphore(0)
        self._ctl_sem = threading.Semaphore(0)
        self._thread = None
        self._alive = False
        self._exit = None
        self._stopping = False
        self._pending_reset = None
        self._last_key = None

        src = self.firmware_dir / "settings.txt"
        if settings == "repo" and src.exists():
            self.hw.fs["/settings.txt"] = src.read_text()
        elif isinstance(settings, dict):
            self.hw.fs["/settings.txt"] = json.dumps(settings)
        elif isinstance(settings, str) and settings != "repo":
            self.hw.fs["/settings.txt"] = settings
        for name in hold_at_boot:
            self.hw.buttons[name] = True
        if start:
            self._start_firmware()
            self.run(0)

    # ================================================================ time
    def uptime(self):
        """Seconds since the microcontroller was last reset (what monotonic() counts)."""
        return self._uptime0 + (self.t - self._power_on_t)

    def monotonic(self):
        u = self.uptime()
        return hwmod.cp_float(u) if self.precision == "circuitpython" else u

    def schedule(self, at, fn):
        """Call fn() when virtual time reaches ``at``."""
        self._seq += 1
        heapq.heappush(self._events, (at, self._seq, fn))

    def _process_events(self):
        while self._events and self._events[0][0] <= self.t:
            _, _, fn = heapq.heappop(self._events)
            fn()

    def advance(self, dt):
        """Called from the firmware thread by every fake hardware operation."""
        if threading.current_thread() is not self._thread:
            raise RuntimeError("hardware used outside the firmware thread")
        self.t += dt
        self._process_events()
        if self.watchdog_deadline is not None and self.t >= self.watchdog_deadline:
            raise _Reset("watchdog")
        if self.t >= self._target:
            self._ctl_sem.release()
            self._fw_sem.acquire()
            if self._stopping:
                raise _Stop()
            if self._pending_reset:
                reason, self._pending_reset = self._pending_reset, None
                raise _Reset(reason)

    def request_reset(self, reason):
        if threading.current_thread() is self._thread:
            raise _Reset(reason)
        self._pending_reset = reason

    # ================================================================ running
    def run(self, seconds):
        """Let the clock run for ``seconds`` of virtual time."""
        self.run_until(self.t + seconds)
        return self

    def run_until(self, target):
        while True:
            if self._alive:
                self._target = target
                self._fw_sem.release()
                if not self._ctl_sem.acquire(timeout=self.hang_timeout):
                    self._alive = False
                    raise FirmwareHang("firmware did not yield for {}s of real time at t={:.3f}".format(
                        self.hang_timeout, self.t))
                if self._alive:
                    return
                kind, info = self._exit
                if kind == "reset":
                    self._reset_mcu(info)
                    continue
                # crashed / finished: CircuitPython sits in "code done running"
            if self.watchdog_deadline is not None and self.watchdog_deadline <= target:
                self._idle_until(self.watchdog_deadline)
                self._reset_mcu("watchdog")
                continue
            if self._pending_reset:
                reason, self._pending_reset = self._pending_reset, None
                self._reset_mcu(reason)
                continue
            self._idle_until(target)
            return

    def _idle_until(self, target):
        while self._events and self._events[0][0] <= target:
            at, _, fn = heapq.heappop(self._events)
            self.t = max(self.t, at)
            fn()
        self.t = max(self.t, target)

    def run_until_condition(self, cond, timeout, step=0.05):
        """Run in small steps until cond(emu) is true; returns True if it happened."""
        end = self.t + timeout
        while self.t < end:
            if cond(self):
                return True
            self.run(step)
        return cond(self)

    def close(self):
        if self._alive and self._thread is not None:
            self._stopping = True
            self._fw_sem.release()
            self._thread.join(timeout=5)
        self._alive = False

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()

    # ================================================================ firmware thread
    def _start_firmware(self):
        self.boots += 1
        self.open_writers = {}
        self.fs_eio = False
        # Fresh hand-over signals: a stopped thread releases _ctl_sem once more on its way out,
        # which made the next run() return without advancing time after a power cycle.
        self._fw_sem = threading.Semaphore(0)
        self._ctl_sem = threading.Semaphore(0)
        self._stopping = False
        self._exit = None
        self._alive = True
        self._thread = threading.Thread(target=self._firmware_main, daemon=True, name="firmware")
        self._thread.start()

    def _reset_mcu(self, reason):
        self.resets.append((self.t, reason))
        self.last_reset_reason = "WATCHDOG" if reason == "watchdog" else "SOFTWARE"
        self.note("MCU reset: {}".format(reason))
        self.watchdog_deadline = None
        self._uptime0 = 0.0
        self._power_on_t = self.t
        log = self.hw.buzzer_log
        if log and log[-1][1]:
            log.append((self.t, 0, log[-1][2]))  # PWM pin returns to its reset state
        self.hw.serial_rx.clear()
        self._start_firmware()

    def power_cycle(self, off_seconds=1.0, reset_reason="POWER_ON"):
        """Unplug USB for a while and plug it back in (the RTC keeps time on its battery).
        reset_reason: what the RP2040 reports afterwards (the real clock says RESET_PIN)."""
        self.close()
        log = self.hw.buzzer_log
        if log and log[-1][1]:
            log.append((self.t, 0, log[-1][2]))
        for strip in self.hw.strips.values():
            strip.raw = [(0, 0, 0)] * strip.n
        self._idle_until(self.t + off_seconds)
        self.last_reset_reason = reset_reason
        self.hw.rtc.regs[0x00] |= 0x20  # supply dropped below the RTC's power-fail threshold
        self.watchdog_deadline = None
        self._uptime0 = 0.0
        self._power_on_t = self.t
        self.hw.serial_rx.clear()
        self._start_firmware()
        self.run(0)

    def _firmware_main(self):
        try:
            self._fw_sem.acquire()
            if self._stopping:
                raise _Stop()
            self._boot_firmware()
            self._exit = ("done", None)
            self.note("code.py finished")
        except _Reset as r:
            self._exit = ("reset", r.reason)
        except _Stop:
            self._exit = ("stopped", None)
        except BaseException:  # noqa: B036 - an unhandled exception stops code.py on the device
            tb = traceback.format_exc()
            self.crashes.append((self.t, tb))
            self.hw.console.append((self.t, tb))
            if self.echo:
                print("[{:10.3f}] FIRMWARE CRASH\n{}".format(self.t, tb))
            self._exit = ("crash", tb)
        finally:
            if self._exit and self._exit[0] in ("crash", "done"):
                # CircuitPython stops the watchdog when code.py ends (crash or normal end)
                self.watchdog_deadline = None
            self.phase = "off"
            self._alive = False
            self._ctl_sem.release()

    def _setup_runtime(self):
        self.modules = {}
        self.fake = fakes.make_modules(self)
        self._new_sys()
        b = dict(vars(builtins))
        b["__import__"] = self._import
        b["print"] = self._print
        b["open"] = self._open
        self._builtins = b

    def load_module(self, name):
        """
        Import one firmware module (e.g. 'fdvl_rtc') for unit tests, without booting.
        Use with Emulator(start=False); calls that touch hardware will not work.
        """
        if not hasattr(self, "fake"):
            self._setup_runtime()
        return self._import(name)

    def _boot_firmware(self):
        self._setup_runtime()
        boot = self.firmware_dir / "boot.py"
        if boot.exists():
            self.phase = "boot"
            self._exec_file(boot, {})
        # CircuitPython resets the pins (and forgets module objects) between boot.py and code.py
        self.fake["_release_all"]()
        self.modules = {}
        self._new_sys()
        self.phase = "code"
        usb = self.fake["usb_cdc"]
        usb.data = usb.Serial() if usb._state["data"] else None
        usb.console = usb.Serial() if usb._state["console"] else None
        self.code_globals = {}
        self._exec_file(self.firmware_dir / "code.py", self.code_globals)

    def _exec_file(self, path, g):
        g.update({"__name__": "__main__", "__file__": "/" + path.name, "__builtins__": self._builtins})
        exec(compile(path.read_text(), str(path), "exec"), g)

    def _new_sys(self):
        """CircuitPython's sys: the import path and the loaded firmware modules (code.py changes both)."""
        self.fake["sys"] = fakes._module("sys", path=["", "/", ".frozen", "/lib"], modules=self.modules)

    def _find_source(self, name):
        """(source text, file name) of a firmware module, searched along sys.path like CircuitPython.
        The top level of the drive is the firmware folder; other folders (fw_a/ ...) are on the
        virtual flash."""
        for entry in self.fake["sys"].path:
            if entry in ("", "/"):
                path = self.firmware_dir / (name + ".py")
                if path.exists():
                    return path.read_text(), str(path), "/" + path.name
            elif entry.startswith("/") and entry != "/lib":
                p = entry.rstrip("/") + "/" + name + ".py"
                if p in self.hw.fs:
                    text = self.hw.fs[p]
                    return (text.decode("utf-8") if isinstance(text, bytes) else text), p, p
        return None

    def _import(self, name, globals=None, locals=None, fromlist=(), level=0):
        if name in self.fake and not name.startswith("_"):
            return self.fake[name]
        if name in self.modules:
            return self.modules[name]
        found = self._find_source(name) if level == 0 else None
        if found is not None:
            import types
            text, filename, shown = found
            mod = types.ModuleType(name)
            mod.__file__ = shown
            mod.__dict__["__builtins__"] = self._builtins
            self.modules[name] = mod
            try:
                exec(compile(text, filename, "exec"), mod.__dict__)
            except BaseException:
                self.modules.pop(name, None)
                raise
            return mod
        if name.split(".")[0] in ("subprocess", "socket", "shutil", "pathlib"):
            raise ImportError("no module named '{}' (not allowed in the emulator)".format(name))
        return builtins.__import__(name, globals, locals, fromlist, level)

    def _print(self, *args, sep=" ", end="\n", file=None, flush=False):
        text = sep.join(str(a) for a in args)
        self.hw.console.append((self.t, text))
        if self.echo:
            print("[{:10.3f}] {}".format(self.t, text))
        if threading.current_thread() is self._thread:
            self.advance(hwmod.COST_PRINT)

    # ---------------------------------------------------------------- virtual flash
    def fs_path(self, path):
        path = str(path)
        return path if path.startswith("/") else "/" + path

    def fs_writable(self):
        st = self.fake["storage"]._state if hasattr(self, "fake") else {"usb_drive": True, "remounted_rw": False}
        return (not st["usb_drive"]) or st["remounted_rw"]

    def fs_check_writable(self):
        if not self.fs_writable():
            raise OSError(30, "Read-only filesystem")

    def _open(self, path, mode="r", *a, **kw):
        p = self.fs_path(path)
        cls = fakes.VirtualBinaryFile if "b" in mode else fakes.VirtualFile
        if any(c in mode for c in "wa+"):
            self.fs_check_writable()
            folder = p.rsplit("/", 1)[0]
            if folder and folder not in self.hw.dirs:
                raise OSError(2, "No such file/directory: '{}'".format(path))
            return cls(self, p, mode, self.hw.fs.get(p, b"" if "b" in mode else ""))
        if p not in self.hw.fs:
            raise OSError(2, "No such file/directory: '{}'".format(path))
        return cls(self, p, mode, self.hw.fs[p])

    # ================================================================ observing
    def on_show(self):
        st = self._make_state()
        key = st.key()
        if key != self._last_key:
            self._last_key = key
            self.history.append((self.t, st))

    def _make_state(self):
        d = self.hw.strips[hwmod.DIGITS_PIN]
        p = self.hw.strips[hwmod.DOTS_PIN]
        return DisplayState(d.raw, p.raw, d.brightness, p.brightness)

    @property
    def display(self):
        """What the clock face shows right now."""
        return self._make_state()

    def display_at(self, t):
        """What the clock face showed at virtual time t (from the recorded history)."""
        state = None
        for ht, st in self.history:
            if ht > t:
                break
            state = st
        return state

    def last_refresh_age(self):
        """Seconds since the firmware last pushed data to the digit LEDs."""
        last = self.hw.strips[hwmod.DIGITS_PIN].last_show
        return None if last is None else self.t - last

    @property
    def console(self):
        return "\n".join(text for _, text in self.hw.console)

    def console_since(self, t):
        return "\n".join(text for ct, text in self.hw.console if ct >= t)

    def note(self, text):
        self.notes.append((self.t, text))
        if self.echo:
            print("[{:10.3f}] # {}".format(self.t, text))

    def fw(self, name):
        """
        A firmware object from code.py, e.g. emu.fw('screen_handler'): looked up in
        code.py's ``objects`` dict if it has one, otherwise in its globals.
        """
        g = self.code_globals or {}
        objects = g.get("objects")
        if isinstance(objects, dict) and name in objects:
            return objects[name]
        return g[name]

    @property
    def crashed(self):
        return bool(self.crashes)

    def beeps(self, since=0.0):
        """List of (start, end, frequency) for each time the buzzer was on."""
        out = []
        on = None
        for t, duty, freq in self.hw.buzzer_log:
            if duty and on is None:
                on = (t, freq)
            elif not duty and on is not None:
                if on[0] >= since:
                    out.append((on[0], t, on[1]))
                on = None
        if on is not None and on[0] >= since:
            out.append((on[0], None, on[1]))
        return out

    # ================================================================ acting
    def press(self, button, duration=0.12, at=None, bounce=False):
        """Press and release a button (BOTTOM, UP or DOWN)."""
        start = self.t if at is None else at
        self._set_button(button, True, start, bounce)
        self._set_button(button, False, start + duration, bounce)
        return self

    def hold(self, button, at=None):
        self._set_button(button, True, self.t if at is None else at, False)
        return self

    def release(self, button, at=None):
        self._set_button(button, False, self.t if at is None else at, False)
        return self

    def _set_button(self, button, pressed, at, bounce):
        if button not in self.hw.buttons:
            raise KeyError("unknown button {!r}, use BOTTOM/UP/DOWN".format(button))

        def setter(v):
            return lambda: self.hw.buttons.__setitem__(button, v)
        if bounce:
            for i in range(4):
                self.schedule(at + i * 0.0015, setter(pressed if i % 2 == 0 else not pressed))
        self.schedule(at + (0.006 if bounce else 0), setter(pressed))

    def set_light(self, value, at=None):
        self.schedule(self.t if at is None else at, lambda: setattr(self.hw, "light", value))
        return self

    def set_rtc(self, dt):
        """Change the time held by the RTC directly (like a host tool would)."""
        self.hw.rtc.set_datetime(dt)
        return self

    def i2c_fail(self, start=None, duration=None):
        """Make every I2C transfer to the RTC fail (OSError EIO) for a while."""
        start = self.t if start is None else start
        self.schedule(start, lambda: setattr(self.hw.rtc, "fail", True))
        if duration is not None:
            self.schedule(start + duration, lambda: setattr(self.hw.rtc, "fail", False))
        return self

    # ---------------------------------------------------------------- serial (host side)
    def send(self, data, at=None):
        """Send to the clock's data serial port: dict -> JSON line, str/bytes as-is."""
        if isinstance(data, dict):
            data = json.dumps(data) + "\n"
        if isinstance(data, str):
            data = data.encode()
        self.schedule(self.t if at is None else at, lambda: self.hw.serial_rx.extend(data))
        return self

    def received_lines(self):
        """Complete lines the clock wrote to the data port since the last call."""
        buf = self.hw.serial_tx
        i = buf.rfind(b"\n")
        if i < 0:
            return []
        lines = bytes(buf[:i]).decode(errors="replace").split("\n")
        del buf[: i + 1]
        return [l for l in lines if l.strip()]

    def received_json(self):
        out = []
        for line in self.received_lines():
            try:
                out.append(json.loads(line))
            except ValueError:
                out.append({"_raw": line})
        return out

    def read_file(self, path="/settings.txt"):
        return self.hw.fs.get(self.fs_path(path))

    def stored(self):
        """The firmware's power-safe store (fdvl_store.Store) read from the emulated nvm."""
        import importlib.util
        spec = importlib.util.spec_from_file_location("_emu_fdvl_store", str(self.firmware_dir / "fdvl_store.py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod.Store(bytearray(self.nvm))

    def stored_settings(self):
        """All settings as the clock would load them after a restart (stored values over defaults)."""
        sm = self.fw("settings_manager")
        out = dict(sm.defaults)
        out.update(self.stored().settings or {})
        return out

    def stored_events(self):
        return [json.loads(l) for l in self.stored().events]
