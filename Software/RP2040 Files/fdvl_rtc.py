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
    def __init__(self, scl_pin, sda_pin):
        self.i2c = busio.I2C(scl_pin, sda_pin)
        self.last_updated = None
        self.cached_time = None
        
        self.MAX31343_I2C_ADDRESS = 0x68
        self.MAX31343_R_SECONDS = 0x06
        self.RTC_UPDATE_INTERVAL = 1.0

        self.dst_solving = 0 # -1 NONE, 0 US, 1 EU

        """
        Since dst usually starts on the [N]th [W]eekday of some [M]onth at some [H]our, 
        the order of the numbers in the "from" and "to" arrays is [N, W, H, M] where
        weekday 0 is Sunday. N can be negative, in that case it means N-th to last. 
        Months are indexed from 1.
        """
        self.dst_rules = [
            {"from": [2, 0, 2, 3], "to": [1, 0, 2, 11]},
            {"from": [-1, 0, 2, 3], "to": [-1, 0, 2, 10]}
        ]

        # Minutes of DST offset
        self.current_dst_offset = 0

        rtc_time = self._get_time()
        if rtc_time:
            if rtc_time.year < 2025:
                print("Invalid RTC time detected, setting to 2025-05-29 13:21:00")
                self.set_time(RTCTime(0, 21, 13, 4, 29, 5, 2025))
                time.sleep(0.1)  # Brief delay to ensure RTC settles
                rtc_time = self._get_time()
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
    
    def _get_time(self) -> RTCTime:
        """
        Returns time WITHOUT DST OFFSET. Only to be used privately in this class.
        Also returns cached time if it's cached.
        """
        if self.cached_time:
            return self.cached_time
        return self.update(0)
    
    def get_adjusted_time(self):
        """
        Public method for getting the real time, adjusted by the DST offset.
        """
        if self.cached_time:
            return self.cached_time.add_minutes(self.current_dst_offset)
        return self.update(0).add_minutes(self.current_dst_offset)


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

        return days[month]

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

    def resolve_dst_offset(self):
        if self.dst_solving == -1:
            self.current_dst_offset = 0
            return
        
        data = self.dst_rules[self.dst_solving]
        
        start = self.find_nth_wday_of_month(data["from"][0], data["from"][1], data["from"][2], data["from"][3], self.cached_time.year)
        end = self.find_nth_wday_of_month(data["to"][0], data["to"][1], data["to"][2], data["to"][3], self.cached_time.year)

        print(start.mon, start.mday, start.hour)

        if self.cached_time.is_after(start) and self.cached_time.is_before(end):
            self.current_dst_offset = 60
        else:
            self.current_dst_offset = 0


    def update(self, current_time: float):
        """Read time and date from MAX31343, retry once if failed."""

        # keep track of last clock update so we don't constantly read the RTC
        if self.cached_time and current_time - self.last_updated < self.RTC_UPDATE_INTERVAL:
            print(f"{self.cached_time.mday}.{self.cached_time.mon}.{self.cached_time.year}")
            return self.cached_time

        for _ in range(2):
            if self.i2c.try_lock():
                try:
                    write_buf = bytearray([self.MAX31343_R_SECONDS])
                    read_buf = bytearray(7)
                    self.i2c.writeto_then_readfrom(self.MAX31343_I2C_ADDRESS, write_buf, read_buf)
                    
                    sec = self.bcd2bin(read_buf[0] & 0x7F)
                    min = self.bcd2bin(read_buf[1] & 0x7F)
                    hour = self.bcd2bin(read_buf[2] & 0x3F)
                    day = self.bcd2bin(read_buf[3] & 0x07) - 1
                    date = self.bcd2bin(read_buf[4] & 0x3F)
                    month = self.bcd2bin(read_buf[5] & 0x1F)
                    century = (read_buf[5] & 0x80) >> 7
                    year = self.bcd2bin(read_buf[6])
                    base_year = 2000 if century else 1900
                    full_year = base_year + year

                    self.cached_time = RTCTime(sec, min, hour, day, date, month, full_year)
                    self.last_updated = current_time

                    # resolve DST offset when switching between hours
                    # this might theoretically not trigger but
                    # that will have to be resolved later
                    if self.cached_time.min == 0 and self.cached_time.sec == 0:
                        self.resolve_dst_offset()

                    return self.cached_time
                finally:
                    self.i2c.unlock()
            time.sleep(0.1)
        return None
    
    def update_settings(self, dst_mode):
        self.dst_solving = dst_mode
        self.resolve_dst_offset()

    def set_time(self, time: RTCTime):
        """Set RTC time in BCD format."""
        if self.i2c.try_lock():
            try:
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
                self.i2c.writeto(self.MAX31343_I2C_ADDRESS, write_buf)
            finally:
                self.i2c.unlock()
                self.resolve_dst_offset()