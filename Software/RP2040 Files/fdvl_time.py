"""
Time helpers.

time.monotonic() returns a float, and CircuitPython floats on the RP2040 have
only ~22 bits of precision. After a few days of uptime monotonic() can no
longer resolve milliseconds, and after ~3 weeks it only changes once per
second. Everything that measures short intervals (buttons, buzzer, effects)
must therefore use integer milliseconds from now_ms().
"""

import time


def now_ms():
    """Milliseconds since power-on as an int (never loses precision, never wraps)."""
    return time.monotonic_ns() // 1000000
