"""
Unfortunately, I don't think micropy has the calendar module so we have to implement 
a lot of this logic ourselves.
"""

import busio # type: ignore
import time
import json
from fdvl_time import now_ms

MAX_TZ_CHANGES = 100  # the page sends 20 years (~40); the table must fit the 4 KB store


def days_from_civil(y, m, d):
    """Days since 1970-01-01 (proleptic Gregorian)."""
    y -= 1 if m <= 2 else 0
    era = y // 400
    yoe = y - era * 400
    doy = (153 * (m + (-3 if m > 2 else 9)) + 2) // 5 + d - 1
    doe = yoe * 365 + yoe // 4 - yoe // 100 + doy
    return era * 146097 + doe - 719468


def minutes_since_2000(t):
    """Minutes since 2000-01-01 00:00 for an RTCTime (fits a small int until ~2990)."""
    return (days_from_civil(t.year, t.mon, t.mday) - 10957) * 1440 + t.hour * 60 + t.min


def seconds_since_2000(t):
    return minutes_since_2000(t) * 60 + t.sec


def check_timezone(tz):
    """Validate a time zone table {"name", "offset", "changes": [[minute_since_2000_utc, offset], ...]}."""
    if not isinstance(tz, dict):
        raise ValueError("time zone must be an object")
    name = tz.get("name", "")
    if not isinstance(name, str) or len(name) > 64:
        raise ValueError("time zone name must be a short string")
    offset = tz.get("offset")
    changes = tz.get("changes", [])
    if isinstance(offset, bool) or not isinstance(offset, int) or not -720 <= offset <= 840:
        raise ValueError("offset must be whole minutes between -720 and 840")
    if not isinstance(changes, list) or len(changes) > MAX_TZ_CHANGES:
        raise ValueError("changes must be a list of at most {} entries".format(MAX_TZ_CHANGES))
    last = None
    clean = []
    for c in changes:
        if not isinstance(c, list) or len(c) != 2 or any(isinstance(v, bool) or not isinstance(v, int) for v in c):
            raise ValueError("each change must be [minute, offset] (whole numbers)")
        if not -720 <= c[1] <= 840:
            raise ValueError("change offset out of range")
        if last is not None and c[0] <= last:
            raise ValueError("changes must be in time order")
        last = c[0]
        clean.append([c[0], c[1]])
    return {"name": name, "offset": offset, "changes": clean}

class RTCTime:
    def __init__(self, sec: int, min: int, hour: int, wday: int, mday: int, mon: int, year: int):
        self.sec = sec
        self.min = min
        self.hour = hour
        self.wday = wday
        self.mday = mday
        self.mon = mon
        self.year = year

    def _fix_date(self):
        """
        After date addition, we have to correctly set the date, which is the reponsibility
        of this function.
        """
        days = [31,28,31,30,31,30,31,31,30,31,30,31]

        leap = (self.year % 4 == 0 and (self.year % 100 != 0 or self.year % 400 == 0))
        if leap:
            days[1] = 29

        if self.mday > days[self.mon - 1]:
            self.mday = 1
            self.mon += 1
            if self.mon > 12:
                self.mon = 1
                self.year += 1

        if self.mday < 1:
            self.mon -= 1
            if self.mon < 1:
                self.mon = 12
                self.year -= 1

            self.mday = days[self.mon - 1]

    def add_minutes(self, m) -> "RTCTime":
        """
        Due to the usage of this function, it returns a COPY.
        """
        copy = RTCTime(self.sec, self.min, self.hour, self.wday, self.mday, self.mon, self.year)
        copy.min += m

        while copy.min >= 60:
            copy.min -= 60
            copy.hour += 1

        while copy.min < 0:
            copy.min += 60
            copy.hour -= 1

        while copy.hour >= 24:
            copy.hour -= 24
            copy.mday += 1
            copy.wday = (copy.wday + 1) % 7
            copy._fix_date()

        while copy.hour < 0:
            copy.hour += 24
            copy.mday -= 1
            copy.wday = (copy.wday - 1) % 7
            copy._fix_date()

        return copy

    def _tuple(self):
        return (self.year, self.mon, self.mday,
                self.hour, self.min, self.sec)
    
    def is_before(self, other):
        return self._tuple() < other._tuple()
    
    def is_after(self, other):
        return self._tuple() >= other._tuple()
    
    # custom equals operator for comparisons
    def __eq__(self, other):
        return self.sec == other.sec and self.min == other.min and self.hour == other.hour and \
                self.wday == other.wday and self.mday == other.mday and \
                self.mon == other.mon and self.year == other.year

class RTC:
    """
    MAX31343 real time clock.

    Two modes:
    - Time zone table (sent by the setup page's "set_timezone", kept in fdvl_store):
      the RTC holds UTC, and the table lists every switch moment (UTC) with the new
      offset, computed by the browser from its time zone database. Works for any
      place on Earth, with no rules in the firmware.
    - Legacy (no table): the RTC holds local STANDARD time and get_adjusted_time()
      adds an hour while the built-in US/EU rule (dst_mode) says DST is active.
    """

    RTC_UPDATE_INTERVAL_MS = 500

    def __init__(self, scl_pin, sda_pin, store=None):
        self.store = store  # fdvl_store.Store: where the time zone table is kept
        self.i2c = busio.I2C(scl_pin, sda_pin)
        self.last_updated = None
        # After a time write the MAX31343 keeps returning the old time for ~1 s (measured), so
        # reads are skipped until then and the written time is used.
        self.write_hold_until = None
        self.WRITE_HOLD_MS = 1100
        self.cached_time = None
        self.read_errors = 0  # consecutive failed reads

        self.MAX31343_I2C_ADDRESS = 0x68
        self.MAX31343_R_SECONDS = 0x06

        self.dst_solving = 0 # -1 NONE, 0 US, 1 EU

        """
        Since dst usually starts on the [N]th [W]eekday of some [M]onth at some [H]our,
        the order of the numbers in the "from" and "to" arrays is [N, W, H, M] where
        weekday 0 is Sunday. N can be negative, in that case it means N-th to last.
        Months are indexed from 1. Hours are in local STANDARD time (what the RTC holds):
        - US: 2nd Sunday of March 02:00 -> 1st Sunday of November 02:00 daylight = 01:00 standard
        - EU: last Sunday of March -> last Sunday of October, both at 01:00 UTC,
              which is 02:00 standard time in Central Europe (CET). For the UK use hour 1,
              for Eastern Europe (EET) hour 3.
        """
        self.dst_rules = [
            {"from": [2, 0, 2, 3], "to": [1, 0, 1, 11]},
            {"from": [-1, 0, 2, 3], "to": [-1, 0, 2, 10]}
        ]
        self._dst_cache_key = None
        self._dst_cache = None

        # Minutes added to the RTC time for display (DST hour, or the full UTC offset with a table)
        self.current_dst_offset = 0
        self.tz = self.load_timezone()

        rtc_time = self._read()
        if rtc_time:
            if rtc_time.year < 2025:
                print("Invalid RTC time detected, setting to 2025-05-29 13:21:00")
                self.set_time(RTCTime(0, 21, 13, 4, 29, 5, 2025))
                rtc_time = self.cached_time
            if rtc_time:
                print("Initialization complete. Initial time: {:04d}-{:02d}-{:02d} {:02d}:{:02d}:{:02d}".format(
                    rtc_time.year, rtc_time.mon, rtc_time.mday,
                    rtc_time.hour, rtc_time.min, rtc_time.sec))
        else:
            print("Initialization failed: Could not read RTC")

    def bcd2bin(self, val):
        """Convert BCD to binary."""
        return (val & 0x0F) + ((val >> 4) * 10)

    def bin2bcd(self, val):
        """Convert binary to BCD."""
        return ((val // 10) << 4) | (val % 10)

    def get_adjusted_time(self):
        """
        Public method for getting the real time, adjusted by the DST offset.
        Returns None if the RTC has never been read successfully.
        """
        if self.cached_time is None:
            return None
        return self.cached_time.add_minutes(self.current_dst_offset)


    """
    ----- UTIL FUNCTIONS FOR DST -----
    """

    def is_leap_year(self, year):
        return year % 4 == 0 and (year % 100 != 0 or year % 400 == 0)

    def days_in_month(self, month, year):
        days = [31, 28, 31, 30, 31, 30,
                31, 31, 30, 31, 30, 31]

        if month == 2 and self.is_leap_year(year):
            return 29

        return days[month - 1]

    def weekday(self, day, month, year):
        # Sakamoto's algorithm
        t = [0, 3, 2, 5, 0, 3, 5, 1, 4, 6, 2, 4]

        if month < 3: year -= 1

        w = (year + year // 4 - year // 100 + year // 400 + t[month - 1] + day) % 7

        return w


    def find_nth_wday_of_month(self, number, wanted_day, hour, month, year) -> RTCTime:
        matches = []

        for day in range(1, self.days_in_month(month, year) + 1):
            if self.weekday(day, month, year) == wanted_day:
                matches.append(day)

        if number > 0:
            return RTCTime(0, 0, hour, wanted_day, matches[number - 1], month, year)

        return RTCTime(0, 0, hour, wanted_day, matches[number], month, year)

    def dst_period(self, year):
        """(start, end) of DST in standard time for the current rule, cached per year."""
        key = (self.dst_solving, year)
        if self._dst_cache_key != key:
            data = self.dst_rules[self.dst_solving]
            start = self.find_nth_wday_of_month(data["from"][0], data["from"][1], data["from"][2], data["from"][3], year)
            end = self.find_nth_wday_of_month(data["to"][0], data["to"][1], data["to"][2], data["to"][3], year)
            self._dst_cache = (start, end)
            self._dst_cache_key = key
        return self._dst_cache

    def load_timezone(self):
        text = None if self.store is None else self.store.tz
        if not text:
            return None  # no table: legacy mode
        try:
            return check_timezone(json.loads(text))
        except Exception as e:
            print("stored time zone invalid, ignored:", e)
            return None

    def tz_offset_at(self, minute):
        """UTC offset (minutes) of the time zone table at a UTC minute since 2000."""
        offset = self.tz["offset"]
        for at, o in self.tz["changes"]:
            if at > minute:
                break
            offset = o
        return offset

    def next_tz_change(self):
        """(utc minute since 2000, new offset) of the next switch, or None."""
        if self.tz is None or self.cached_time is None:
            return None
        now = minutes_since_2000(self.cached_time)
        for at, o in self.tz["changes"]:
            if at > now:
                return at, o
        return None

    def set_timezone(self, tz, utc_time: "RTCTime") -> bool:
        """Switch to table mode: store the table (only if it changed) and set the RTC to UTC."""
        tz = check_timezone(tz)
        self.tz = tz
        ok = self.set_time(utc_time)
        if self.store is not None and self.load_timezone() != tz:
            self.store.set_tz(json.dumps(tz))  # only when it changed
        return ok

    def clear_timezone(self):
        """Back to legacy mode (used when an old page sends local standard time)."""
        self.tz = None
        if self.store is not None and self.store.tz:
            self.store.set_tz("")

    def resolve_dst_offset(self):
        if self.tz is not None and self.cached_time is not None:
            self.current_dst_offset = self.tz_offset_at(minutes_since_2000(self.cached_time))
            return
        if self.dst_solving == -1 or self.cached_time is None:
            self.current_dst_offset = 0
            return

        start, end = self.dst_period(self.cached_time.year)

        if self.cached_time.is_after(start) and self.cached_time.is_before(end):
            self.current_dst_offset = 60
        else:
            self.current_dst_offset = 0


    def _read(self):
        """Read time and date from the MAX31343. Returns None if the read failed."""
        for _ in range(2):
            if self.i2c.try_lock():
                try:
                    write_buf = bytearray([self.MAX31343_R_SECONDS])
                    read_buf = bytearray(7)
                    self.i2c.writeto_then_readfrom(self.MAX31343_I2C_ADDRESS, write_buf, read_buf)
                except OSError as e:
                    if self.read_errors == 0:
                        print("RTC read failed:", e)
                    self.read_errors += 1
                    continue
                finally:
                    self.i2c.unlock()

                sec = self.bcd2bin(read_buf[0] & 0x7F)
                min = self.bcd2bin(read_buf[1] & 0x7F)
                hour = self.bcd2bin(read_buf[2] & 0x3F)
                day = self.bcd2bin(read_buf[3] & 0x07) - 1
                date = self.bcd2bin(read_buf[4] & 0x3F)
                month = self.bcd2bin(read_buf[5] & 0x1F)
                century = (read_buf[5] & 0x80) >> 7
                year = self.bcd2bin(read_buf[6])
                base_year = 2000 if century else 1900

                if not (1 <= month <= 12 and 1 <= date <= 31 and hour < 24 and min < 60 and sec < 60):
                    print("RTC returned an invalid time")
                    self.read_errors += 1
                    continue

                if self.read_errors:
                    print("RTC read OK again after", self.read_errors, "errors")
                self.read_errors = 0
                self.cached_time = RTCTime(sec, min, hour, day, date, month, base_year + year)
                self.resolve_dst_offset()
                return self.cached_time
        return None

    def read_temperature(self):
        """Die temperature of the RTC in °C (0.25 °C steps, ±3 °C), or None.
        The chip measures it on its own (AUTOMODE is on after reset) for its oscillator compensation."""
        if not self.i2c.try_lock():
            return None
        try:
            buf = bytearray(2)
            self.i2c.writeto_then_readfrom(self.MAX31343_I2C_ADDRESS, bytearray([0x1A]), buf)
        except OSError:
            return None
        finally:
            self.i2c.unlock()
        raw = (buf[0] << 8 | buf[1]) >> 6  # 10-bit two's complement, 0.25 °C per step
        if raw & 0x200:
            raw -= 0x400
        return raw / 4

    # ----- status flags and battery-backed RAM (for the event log) -----
    STATUS_PSDECT = 0x80  # running on the battery now
    STATUS_OSF = 0x40     # oscillator stopped (time not valid)
    STATUS_PFAIL = 0x20   # supply fell below the power-fail threshold (2.4 V by default)
    RAM_START = 0x22      # 64 bytes, kept while the RTC runs on its battery
    HEARTBEAT_MAGIC = 0xC1
    ROOM_OFFSET = 8       # room-temperature model state after the heartbeat (magic, time, 3 x mW)
    ROOM_MAGIC = 0xC2

    def _read_regs(self, reg, n):
        if not self.i2c.try_lock():
            return None
        try:
            buf = bytearray(n)
            self.i2c.writeto_then_readfrom(self.MAX31343_I2C_ADDRESS, bytearray([reg]), buf)
            return buf
        except OSError:
            return None
        finally:
            self.i2c.unlock()

    def _write_regs(self, reg, data) -> bool:
        if not self.i2c.try_lock():
            return False
        try:
            self.i2c.writeto(self.MAX31343_I2C_ADDRESS, bytes([reg]) + bytes(data))
            return True
        except OSError:
            return False
        finally:
            self.i2c.unlock()

    def read_status(self):
        """Status register (reading it clears the flags), or None."""
        buf = self._read_regs(0x00, 1)
        return None if buf is None else buf[0]

    def write_heartbeat(self, led_ma, brightness) -> bool:
        """RTC RAM: magic, RTC seconds since 2000 (4 bytes), LED current / 4, brightness x 255."""
        if self.cached_time is None:
            return False
        t = seconds_since_2000(self.cached_time)
        data = bytes([self.HEARTBEAT_MAGIC, (t >> 24) & 0xFF, (t >> 16) & 0xFF, (t >> 8) & 0xFF, t & 0xFF,
                      min(255, int(led_ma) // 4), min(255, int(brightness * 255))])
        return self._write_regs(self.RAM_START, data)

    def write_room_state(self, powers) -> bool:
        """The room model's lagged powers (W), so a restart continues warm (fdvl_roomtemp)."""
        if self.cached_time is None:
            return False
        t = seconds_since_2000(self.cached_time)
        data = bytearray([self.ROOM_MAGIC, (t >> 24) & 0xFF, (t >> 16) & 0xFF, (t >> 8) & 0xFF, t & 0xFF])
        for w in powers:
            mw = max(0, min(65535, int(w * 1000 + 0.5)))
            data += bytes([mw >> 8, mw & 0xFF])
        return self._write_regs(self.RAM_START + self.ROOM_OFFSET, data)

    def read_room_state(self):
        """(seconds since it was written, (base, left, right) in W), or None."""
        buf = self._read_regs(self.RAM_START + self.ROOM_OFFSET, 11)
        if buf is None or buf[0] != self.ROOM_MAGIC or self.cached_time is None:
            return None
        t = buf[1] << 24 | buf[2] << 16 | buf[3] << 8 | buf[4]
        powers = tuple((buf[5 + 2 * i] << 8 | buf[6 + 2 * i]) / 1000 for i in range(3))
        return seconds_since_2000(self.cached_time) - t, powers

    def read_heartbeat(self):
        """(rtc seconds since 2000, led_ma, brightness) of the last heartbeat, or None."""
        buf = self._read_regs(self.RAM_START, 7)
        if buf is None or buf[0] != self.HEARTBEAT_MAGIC:
            return None
        t = buf[1] << 24 | buf[2] << 16 | buf[3] << 8 | buf[4]
        return t, buf[5] * 4, buf[6] / 255

    def update(self, now_ms: int, force: bool = False):
        """
        Read the RTC at most every RTC_UPDATE_INTERVAL_MS (now_ms from fdvl_time.now_ms()).
        If the read fails, the last known time is kept.
        """
        if not force and self.last_updated is not None and \
                now_ms - self.last_updated < self.RTC_UPDATE_INTERVAL_MS:
            return self.cached_time
        if self.write_hold_until is not None:
            if now_ms < self.write_hold_until:
                return self.cached_time
            self.write_hold_until = None
        self.last_updated = now_ms
        self._read()
        return self.cached_time

    def update_settings(self, dst_mode):
        self.dst_solving = dst_mode
        self.resolve_dst_offset()

    def set_time(self, time: RTCTime) -> bool:
        """Set RTC time (UTC with a time zone table, else local standard time). True if written."""
        write_buf = bytearray(8)
        write_buf[0] = self.MAX31343_R_SECONDS
        write_buf[1] = self.bin2bcd(time.sec)
        write_buf[2] = self.bin2bcd(time.min)
        write_buf[3] = self.bin2bcd(time.hour)
        write_buf[4] = self.bin2bcd(time.wday + 1)
        write_buf[5] = self.bin2bcd(time.mday)
        write_buf[6] = self.bin2bcd(time.mon)
        if time.year >= 2000:
            write_buf[6] |= 0x80  # Set century bit
            write_buf[7] = self.bin2bcd(time.year - 2000)
        else:
            write_buf[7] = self.bin2bcd(time.year - 1900)

        for _ in range(2):
            if self.i2c.try_lock():
                try:
                    self.i2c.writeto(self.MAX31343_I2C_ADDRESS, write_buf)
                except OSError as e:
                    print("RTC write failed:", e)
                    continue
                finally:
                    self.i2c.unlock()
                # Don't read back: the chip shows the new time only ~1 s later (old time + new
                # offset would show a wrong hour). Use the written time until then.
                self.cached_time = RTCTime(time.sec, time.min, time.hour, time.wday, time.mday,
                                           time.mon, time.year)
                self.resolve_dst_offset()
                self.write_hold_until = now_ms() + self.WRITE_HOLD_MS
                return True
        return False
