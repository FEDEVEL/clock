"""Room temperature from the clock's own sensors, and a "colder / warmer" tint for the day color.

The RTC sits on the PCB and is warmed by the board itself and by the LEDs, the left two digits (next
to it) more than the right two. Model (fitted on board 1, 13 Dec calibration; checked on 14 Dec
morning and evening, private repo tools/tempmodel2.py):
    sensor - room = cB * lag(P_base) + cL * lag(P_left) + cR * lag(P_right)
P = power in W: the clock itself (P_base, 94 mA x 5 V) and the LEDs of the left / right two digits
(the colon counts half to each); lag = first-order filter, 12 min. All lags start at 0 at power-on,
like a cold board, so after the clock was off for a while the estimate is right from the start.
The RP2040's sensor is only a fallback: its estimate was 0.4-0.8 °C too warm on the days the model
was not fitted on, the RTC's 0.2-0.35 °C (rms 0.35-0.6 °C).
"""
import math

TAU_S = 720
BASE_W = 0.4675
# A restart of a WARM clock would look like a cold start to the model (estimate too warm for a while).
# The state is kept in the RTC's battery-backed RAM (restore()), so normally it continues; only
# without a saved state (new RTC battery) the color waits until the filter caught up (45 min = 98 %).
SETTLE_MS = 45 * 60 * 1000
RTC_COEF = (9.66, 9.42, 3.57)   # cB, cL, cR  (°C per W)
CPU_COEF = (5.86, 7.65, 5.26)


class RoomTemp:
    def __init__(self):
        self.base_w = 0.0   # lagged powers: the board starts cold
        self.left_w = 0.0
        self.right_w = 0.0
        self._ms = None
        self.restored = False

    def restore(self, powers, off_s):
        """Continue from the state saved before a restart: the board cooled for off_s seconds since."""
        if off_s < 0 or off_s > 7 * 86400:
            return False  # the time was changed in between, or a very old state: start cold
        k = math.exp(-off_s / TAU_S)
        self.base_w, self.left_w, self.right_w = (min(max(w, 0.0), 5.0) * k for w in powers)
        self.restored = True
        return True

    def state(self):
        return self.base_w, self.left_w, self.right_w

    def update(self, left_w, right_w, now_ms):
        """Feed the LED power (W) of the last few seconds; the clock's own power is added here."""
        if self._ms is not None:
            dt = min(max(now_ms - self._ms, 0), 3600000) / 1000
            k = 1 - math.exp(-dt / TAU_S)
            self.base_w += (BASE_W - self.base_w) * k
            self.left_w += (left_w - self.left_w) * k
            self.right_w += (right_w - self.right_w) * k
        self._ms = now_ms

    def estimate(self, rtc_c, cpu_c):
        """Room temperature in °C from the RTC (the RP2040 only if the RTC can't be read), or None."""
        for value, (cb, cl, cr) in ((rtc_c, RTC_COEF), (cpu_c, CPU_COEF)):
            if value is not None:
                return value - (cb * self.base_w + cl * self.left_w + cr * self.right_w)
        return None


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


KEEP_AWAY = 35.0   # the tinted clock color never comes closer than this (degrees of hue) to a reserved color


def hue_of(rgb):
    """Hue in degrees of a colored LED color, None for white/grey/off (no hue)."""
    h, s, v = rgb_to_hsv(*rgb)
    return h if s > 0.25 and v > 0 else None


def _gap(a, b):
    d = abs(a - b) % 360
    return min(d, 360 - d)


def tint(rgb, room_c, neutral_c=22.0, span_c=2.0, avoid=()):
    """The day color moved towards blue when the room is colder than neutral_c and towards
    orange-red when warmer; fully at span_c degrees away. Brightness and saturation stay.
    avoid: hues (degrees) of the timer/stopwatch colors. The move stops before the clock
    color comes within KEEP_AWAY of one of them, so the clock never looks like the timer."""
    if room_c is None:
        return rgb
    t = max(-1.0, min(1.0, (room_c - neutral_c) / span_c))
    h, s, v = rgb_to_hsv(*rgb)
    if s == 0 or t == 0:
        return rgb  # white/grey has no hue to move
    target = WARM_HUE if t > 0 else COLD_HUE
    diff = (target - h + 180) % 360 - 180   # shortest way round the color wheel
    shift = diff * abs(t) * MAX_SHIFT
    step = 1.0 if shift > 0 else -1.0
    moved = 0.0
    while abs(moved) < abs(shift):  # walk 1 degree at a time; stop at a reserved color
        nxt = moved + step if abs(moved + step) <= abs(shift) else shift
        if any(_gap(h + nxt, a) < KEEP_AWAY and _gap(h + nxt, a) < _gap(h + moved, a) for a in avoid):
            break
        moved = nxt
    return hsv_to_rgb(h + moved, s, v)
