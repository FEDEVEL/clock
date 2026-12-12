"""
Unfortunately, I don't think micropy has the calendar module so we have to implement 
a lot of this logic ourselves.
"""

import busio # type: ignore
import time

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

    The RTC chip always holds local STANDARD time (the setup page sends standard
    time). get_adjusted_time() adds the daylight saving offset when DST is active.
    """

    RTC_UPDATE_INTERVAL_MS = 500

    def __init__(self, scl_pin, sda_pin):
        self.i2c = busio.I2C(scl_pin, sda_pin)
        self.last_updated = None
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

        # Minutes of DST offset
        self.current_dst_offset = 0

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

    def resolve_dst_offset(self):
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

    def update(self, now_ms: int, force: bool = False):
        """
        Read the RTC at most every RTC_UPDATE_INTERVAL_MS (now_ms from fdvl_time.now_ms()).
        If the read fails, the last known time is kept.
        """
        if not force and self.last_updated is not None and \
                now_ms - self.last_updated < self.RTC_UPDATE_INTERVAL_MS:
            return self.cached_time
        self.last_updated = now_ms
        self._read()
        return self.cached_time

    def update_settings(self, dst_mode):
        self.dst_solving = dst_mode
        self.resolve_dst_offset()

    def set_time(self, time: RTCTime) -> bool:
        """Set RTC time (local standard time). Returns True if it was written."""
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
                # read back so the display and the DST offset use the new time at once
                self._read()
                return True
        return False
