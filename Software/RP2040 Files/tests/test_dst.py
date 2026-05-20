"""
This test tests that daylight savings adjustments are done properly by
simulating the output of the rtc clock. We test that the offset is the
expected offset and that the adjusted time is correct.
"""

import pytest
from fdvl_rtc import RTC, RTCTime


@pytest.fixture
def rtc():
    rtc = RTC.__new__(RTC) # don't do init
    
    rtc.dst_solving = 0
    rtc.current_dst_offset = 0

    rtc.dst_rules = [
        {"from": [2, 0, 2, 3], "to": [1, 0, 2, 11]},
        {"from": [-1, 0, 2, 3], "to": [-1, 0, 2, 10]}
    ]

    return rtc

def test_us_dst_active(rtc):
    rtc.dst_solving = 0

    rtc.cached_time = RTCTime(0, 0, 12, 0, 15, 4, 2025)

    rtc.resolve_dst_offset()
    assert rtc.current_dst_offset == 60

    time = rtc.get_adjusted_time()
    assert time == RTCTime(0, 0, 13, 0, 15, 4, 2025)

def test_us_dst_inactive(rtc):
    rtc.dst_solving = 0

    rtc.cached_time = RTCTime(0, 0, 12, 0, 15, 1, 2025)

    rtc.resolve_dst_offset()
    assert rtc.current_dst_offset == 0

    time = rtc.get_adjusted_time()
    assert time == RTCTime(0, 0, 12, 0, 15, 1, 2025)

def test_eu_dst_borderline(rtc):
    rtc.dst_solving = 1

    rtc.cached_time = RTCTime(59, 59, 1, 0, 29, 3, 2026)

    rtc.resolve_dst_offset()
    assert rtc.current_dst_offset == 0

    time = rtc.get_adjusted_time()
    assert time == RTCTime(59, 59, 1, 0, 29, 3, 2026)

def test_eu_dst_borderline_active(rtc):
    rtc.dst_solving = 1

    rtc.cached_time = RTCTime(0, 0, 2, 0, 29, 3, 2026)

    rtc.resolve_dst_offset()
    assert rtc.current_dst_offset == 60

    time = rtc.get_adjusted_time()
    assert time == RTCTime(0, 0, 3, 0, 29, 3, 2026)

def test_dst_not_active(rtc):
    rtc.dst_solving = -1 # deactivate DST setting

    rtc.cached_time = RTCTime(0, 0, 2, 0, 29, 6, 2026)

    rtc.resolve_dst_offset()
    assert rtc.current_dst_offset == 0

    time = rtc.get_adjusted_time()
    assert time == RTCTime(0, 0, 2, 0, 29, 6, 2026)