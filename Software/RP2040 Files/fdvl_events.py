# fdvl_events.py
"""
Small event log kept on the clock: restarts (with the reason found), time corrections,
time zone and settings changes. Written to the flash only when an event happens (rare, so
no wear). Kept in fdvl_store (power-safe memory, not a file): the newest events that fit,
one JSON object each. The setup page reads it with {"command": "get_events"}.
"""
import json
import time


class EventLog:
    # The boot event is written only after this many seconds of running. A power dip in the first
    # seconds (wobbly plug) could otherwise cut a store rewrite short and lose the settings
    # (seen 2026-12-16: 27 quick restarts with dips, the settings went back to the defaults once).
    BOOT_WRITE_AFTER_S = 10

    def __init__(self, rtc, store):
        self.rtc = rtc
        self.store = store
        self.saved = True  # False if the last write failed
        self.pending = []  # events kept in RAM until it is safe to write them

    def add(self, kind, hold=False, **data):
        """hold: keep it in RAM until update() finds the start-up over (for the boot event)."""
        t = self.rtc.get_adjusted_time()
        entry = {"t": None if t is None else "{:04d}-{:02d}-{:02d} {:02d}:{:02d}:{:02d}".format(
                     t.year, t.mon, t.mday, t.hour, t.min, t.sec),
                 "up": int(time.monotonic()), "event": kind}
        entry.update(data)
        line = json.dumps(entry)
        print("event:", line)
        if hold:
            self.pending.append(line)
            return
        self._write(line)

    def update(self):
        """Call regularly: writes the held events once the clock has run long enough."""
        if self.pending and time.monotonic() >= self.BOOT_WRITE_AFTER_S:
            lines, self.pending = self.pending, []
            for line in lines:
                self._write(line)

    def _write(self, line):
        try:
            self.store.add_event(line)
            self.saved = True
        except Exception as e:
            print("event not stored:", e)
            self.saved = False

    def events(self):
        out = []
        for line in self.store.events + self.pending:
            try:
                out.append(json.loads(line))
            except ValueError:
                pass
        return out

    def clear(self):
        self.pending = []
        try:
            self.store.clear_events()
        except Exception as e:
            print("events not cleared:", e)


def _name(value):
    """'microcontroller.ResetReason.POWER_ON' -> 'POWER_ON'"""
    s = str(value)
    return s[s.rfind(".") + 1:]


def log_boot(log, rtc, microcontroller, supervisor):
    """Record why the clock (re)started. Call once at start-up, after the first RTC read."""
    reason = _name(microcontroller.cpu.reset_reason)
    run = _name(supervisor.runtime.run_reason) if supervisor is not None else "?"
    status = rtc.read_status()
    data = {"reset": reason, "run": run}
    if status is not None:
        data["pfail"] = bool(status & rtc.STATUS_PFAIL)
        data["osf"] = bool(status & rtc.STATUS_OSF)
    hb = rtc.read_heartbeat()
    now = rtc.cached_time
    if hb is not None and now is not None:
        from fdvl_rtc import seconds_since_2000
        data["gap_s"] = seconds_since_2000(now) - hb[0]  # since the last heartbeat (written every 5 s)
        data["last_ma"] = hb[1]
        data["last_brightness"] = round(hb[2], 3)
    # A best guess, the raw facts are logged as well
    if reason == "WATCHDOG":
        guess = "freeze"
    elif run in ("AUTO_RELOAD", "SUPERVISOR_RELOAD", "REPL_RELOAD"):
        guess = "reload"
    elif reason == "SOFTWARE":
        guess = "software reset"
    elif reason in ("POWER_ON", "BROWNOUT") or data.get("pfail"):
        # The RP2040 may report an unplug as RESET_PIN; the RTC's power-fail flag tells the truth
        gap = data.get("gap_s")
        if gap is not None and gap <= 15:
            guess = "power dip while running"  # restarted within seconds: supply problem, not an unplug
        else:
            guess = "power on"
    else:
        guess = "restart"
    data["guess"] = guess
    log.add("boot", hold=True, **data)
