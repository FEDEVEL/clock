# fdvl_store.py
"""
Power-safe storage for the settings, the time zone table and the event log.

They used to be files (settings.txt, timezone.json, events.txt). Writing a file rewrites the
file system's tables, which share the flash with the program. A power cut during such a write
destroyed the whole CIRCUITPY drive, code.py included, and the clock stayed dark until it was
reflashed (tested 2026-12-13 with the PPK2: 2 of 8 power cuts during a settings save).

Now they live in microcontroller.nvm: 4 KB in a flash sector of its own, outside the file
system, so a power cut there can never touch the program. The data is a log: new records are
added after the last one. Adding only clears bits, so the flash needs no erase and a cut can
damage only the record being written (its CRC then fails and it is ignored: the value from
before stays). When the log is full it is rewritten with only the newest values (one erase,
about every 5-10 writes). A cut during those ~50 ms can lose the stored values - the clock
then starts with settings.txt or the defaults - but never the program.

Layout: MAGIC (4 bytes), then records, each
    length of payload (2 bytes LE) | kind (1) | CRC-32 of payload (4 LE) | payload
    kind S: the settings that differ from the defaults (JSON object)
         Z: time zone table (JSON object); empty payload = no table (legacy mode)
         E: one event (JSON object)
         C: the event log was cleared
         U: firmware update state (JSON object, see fdvl_update); kept by every rewrite
         H: what the clock found out about its own hardware, e.g. {"ldr_kohm": 100}; kept by every rewrite
A length of 0xFFFF (erased flash) is where the free space starts.
The old files are only read: on the first start with this firmware, or if the stored data was lost.
"""
import json
from binascii import crc32

MAGIC = b"FDS1"
HEADER = 7
SETTINGS, TIMEZONE, EVENT, CLEARED, UPDATE, HARDWARE = 83, 90, 69, 67, 85, 72  # "S", "Z", "E", "C", "U", "H"
MAX_EVENTS = 50     # kept in RAM; as many of the newest as fit stay in the flash
KEEP_FREE = 1200    # bytes left free after a rewrite, for the next records
MAX_RECORD = 1800   # settings and time zone tables must stay well below the 4 KB


def _record(kind, text):
    data = text.encode("utf-8")
    n = len(data)
    return bytes((n & 255, n >> 8, kind)) + (crc32(data) & 0xFFFFFFFF).to_bytes(4, "little") + data


class Store:
    def __init__(self, nvm):
        self.nvm = nvm
        self.size = len(nvm)
        self.settings = None    # dict of the stored settings, None = nothing stored
        self.tz = None          # time zone table as JSON text, "" = no table, None = nothing stored
        self.update = None      # firmware update state (dict), None = nothing stored
        self.hw = {}            # hardware found out by the clock (dict)
        self.events = []        # event JSON lines, oldest first
        self.end = None         # where the next record goes; None = rewrite the log first
        self.damaged = 0        # records whose CRC failed (a write cut short)
        self.rewrites = 0       # since start
        self.migrated = False   # filled from the old files at this start
        self.valid = False
        # The 4 KB image for rewrite(), kept from the start: later the RAM is fragmented and a new
        # 4 KB block may not be found ("memory allocation failed, allocating 4097 bytes", 2026-12-19)
        self.buf = bytearray(self.size)
        try:
            self._load()
        except Exception as e:  # never stop the clock because of the stored data
            print("stored data unreadable:", e)
            self.valid = False

    # ------------------------------------------------------------ reading
    def _load(self):
        self.buf[:] = self.nvm[0:self.size]
        data = self.buf  # read only here; rewrite() reuses it
        if data[0:4] != MAGIC:
            return
        self.valid = True
        p = 4
        while p + HEADER <= self.size:
            n = data[p] | data[p + 1] << 8
            if n == 0xFFFF:
                self.end = p
                break
            q = p + HEADER + n
            if q > self.size:
                self.damaged += 1  # the length itself is damaged: nothing after it can be read
                break
            payload = data[p + HEADER:q]
            if crc32(payload) & 0xFFFFFFFF == int.from_bytes(data[p + 3:p + 7], "little"):
                try:
                    self._apply(data[p + 2], payload.decode("utf-8"))
                except Exception:
                    self.damaged += 1
            else:
                self.damaged += 1
            p = q
        if self.damaged:
            self.end = None  # the next write rewrites the log cleanly

    def _apply(self, kind, text):
        if kind == SETTINGS:
            value = json.loads(text)
            if isinstance(value, dict):
                self.settings = value
        elif kind == TIMEZONE:
            self.tz = text
        elif kind == EVENT:
            self.events.append(text)
            if len(self.events) > MAX_EVENTS:
                self.events.pop(0)
        elif kind == CLEARED:
            self.events = []
        elif kind == UPDATE:
            value = json.loads(text)
            if isinstance(value, dict):
                self.update = value
        elif kind == HARDWARE:
            value = json.loads(text)
            if isinstance(value, dict):
                self.hw = value

    # ------------------------------------------------------------ writing
    def set_settings(self, values):
        text = json.dumps(values)
        if len(text) > MAX_RECORD:
            raise ValueError("settings too large to store")
        self.settings = values
        self._add(SETTINGS, text)

    def set_tz(self, text):
        """text: the table as JSON, or "" for no table."""
        if len(text) > MAX_RECORD:
            raise ValueError("time zone table too large to store")
        self.tz = text
        self._add(TIMEZONE, text)

    def set_update(self, values):
        text = json.dumps(values)
        if len(text) > MAX_RECORD:
            raise ValueError("update state too large to store")
        self.update = values
        self._add(UPDATE, text)

    def set_hw(self, key, value):
        """Remember one hardware fact; writes only when it changed (so almost never)."""
        if self.hw.get(key) == value:
            return
        self.hw = dict(self.hw)
        self.hw[key] = value
        self._add(HARDWARE, json.dumps(self.hw))

    def add_event(self, text):
        self.events.append(text)
        if len(self.events) > MAX_EVENTS:
            self.events.pop(0)
        self._add(EVENT, text)

    def clear_events(self):
        self.events = []
        self._add(CLEARED, "")

    def _add(self, kind, text):
        rec = _record(kind, text)
        if self.end is None or self.end + len(rec) > self.size:
            self.rewrite()
        else:
            self.nvm[self.end:self.end + len(rec)] = rec
            self.end += len(rec)

    def rewrite(self):
        """Erase the sector and write only the current values (and as many new events as fit).
        The image is built in self.buf (no new 4 KB block) and written in one go (one erase)."""
        head = [MAGIC]
        if self.settings is not None:
            head.append(_record(SETTINGS, json.dumps(self.settings)))
        if self.tz is not None:
            head.append(_record(TIMEZONE, self.tz))
        if self.update is not None:
            head.append(_record(UPDATE, json.dumps(self.update)))
        if self.hw:
            head.append(_record(HARDWARE, json.dumps(self.hw)))
        room = self.size - KEEP_FREE - sum(len(r) for r in head)
        kept = []
        for text in reversed(self.events):
            rec = _record(EVENT, text)
            if len(rec) > room:
                break
            kept.append(rec)
            room -= len(rec)
        kept.reverse()
        self.events = self.events[len(self.events) - len(kept):] if kept else []
        buf = self.buf
        p = 0
        for rec in head + kept:
            buf[p:p + len(rec)] = rec
            p += len(rec)
        for i in range(p, self.size):
            buf[i] = 0xFF
        self.nvm[0:self.size] = buf
        self.end = p
        self.valid = True
        self.damaged = 0
        self.rewrites += 1

    def info(self):
        return {"used": self.size if self.end is None else self.end, "size": self.size,
                "events": len(self.events), "damaged": self.damaged, "rewrites": self.rewrites,
                "migrated": self.migrated}


def _read(path):
    try:
        with open(path, "r") as f:
            return f.read()
    except OSError:
        return None


def open_store(nvm):
    """The stored data; on the first start (or after it was lost) filled once from the old files."""
    store = Store(nvm)
    if store.valid:
        return store
    text = _read("/settings.txt")
    if text is not None:
        try:
            value = json.loads(text)
            if isinstance(value, dict):
                store.settings = value
        except ValueError:
            print("settings.txt invalid, ignored")
    text = _read("/timezone.json")
    store.tz = "" if text is None or len(text) > MAX_RECORD else text.strip()
    text = _read("/events.txt") or ""
    store.events = [l.strip() for l in text.split("\n") if l.strip()][-MAX_EVENTS:]
    store.migrated = True
    try:
        store.rewrite()
    except Exception as e:
        print("could not store:", e)
    return store
