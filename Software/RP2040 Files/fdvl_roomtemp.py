"""Room temperature from the clock's own sensors, and a "colder / warmer" tint for the day color.

The RTC and the RP2040 sit on the PCB and are warmed by the board itself and by the LEDs, the left
two digits (next to them) more than the right two. Model, fitted on board 1 (2026-12-13, 9 h of
calibration against a room thermometer, private repo tools/tempfit.py):
    sensor - room = c0 + cL * lag(P_left) + cR * lag(P_right)
P = LED power in W (left / right two digits; the colon counts half to each), lag = first-order filter
with a 12 min time constant. Error on that board: rms ~0.45 °C (average of both sensors) with a steady
display, up to ~1.5 °C in the first 30 min after a big change. Other boards may need their own numbers.
"""
import math

TAU_S = 720
# The model starts as if the board were at room temperature. After a restart of a warm clock that
# is wrong for a while, so the color waits until the filter has mostly caught up (~2.5 x TAU).
SETTLE_MS = 30 * 60 * 1000
RTC_COEF = (4.49, 9.44, 3.60)   # c0, cL, cR
CPU_COEF = (2.74, 7.65, 5.27)


class RoomTemp:
    def __init__(self):
        # the board starts at room temperature: no LED heat stored yet
        self.left_w = 0.0
        self.right_w = 0.0
        self._ms = None

    def update(self, left_w, right_w, now_ms):
        """Feed the LED power (W) of the last few seconds."""
        if self._ms is not None:
            dt = min(max(now_ms - self._ms, 0), 3600000) / 1000
            k = 1 - math.exp(-dt / TAU_S)
            self.left_w += (left_w - self.left_w) * k
            self.right_w += (right_w - self.right_w) * k
        self._ms = now_ms

    def estimate(self, rtc_c, cpu_c):
        """Room temperature in °C from both sensors (average of the two estimates), or None."""
        out = []
        for value, (c0, cl, cr) in ((rtc_c, RTC_COEF), (cpu_c, CPU_COEF)):
            if value is not None:
                out.append(value - (c0 + cl * self.left_w + cr * self.right_w))
        return sum(out) / len(out) if out else None


# --- colder / warmer day color ----------------------------------------------------------------
COLD_HUE = 220.0   # azure blue
WARM_HUE = 15.0    # orange-red
MAX_SHIFT = 0.6    # at the end of the range the hue moves 60 % of the way to the cold / warm hue


def rgb_to_hsv(r, g, b):
    mx, mn = max(r, g, b), min(r, g, b)
    d = mx - mn
    if d == 0:
        h = 0.0
    elif mx == r:
        h = (60 * (g - b) / d) % 360
    elif mx == g:
        h = 60 * (b - r) / d + 120
    else:
        h = 60 * (r - g) / d + 240
    return h, (0.0 if mx == 0 else d / mx), mx


def hsv_to_rgb(h, s, v):
    h = (h % 360) / 60
    i = int(h)
    f = h - i
    p, q, t = v * (1 - s), v * (1 - s * f), v * (1 - s * (1 - f))
    r, g, b = ((v, t, p), (q, v, p), (p, v, t), (p, q, v), (t, p, v), (v, p, q))[i % 6]
    return int(r + 0.5), int(g + 0.5), int(b + 0.5)


def tint(rgb, room_c, neutral_c=21.0, span_c=4.0):
    """The day color moved towards blue when the room is colder than neutral_c and towards
    orange-red when warmer; fully at span_c degrees away. Brightness and saturation stay."""
    if room_c is None:
        return rgb
    t = max(-1.0, min(1.0, (room_c - neutral_c) / span_c))
    h, s, v = rgb_to_hsv(*rgb)
    if s == 0 or t == 0:
        return rgb  # white/grey has no hue to move
    target = WARM_HUE if t > 0 else COLD_HUE
    diff = (target - h + 180) % 360 - 180   # shortest way round the color wheel
    return hsv_to_rgb(h + diff * abs(t) * MAX_SHIFT, s, v)
