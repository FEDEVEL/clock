"""
Decode the LED chains back into what a person would see on the clock, and
render it as an image.

Physical layout (from the firmware, confirmed working on the real clock):
- chain GP18: 4 digits x 7 LEDs, digit k uses LEDs 7k..7k+6 (leftmost digit first)
- inside a digit, LED offset per segment: d=0 e=1 f=2 a=3 b=4 g=5 c=6
- chain GP28: LED229 + LED230 = colon, LED231 = spare (ext LED header follows it)
"""

SEGMENT_LED = {"a": 3, "b": 4, "c": 6, "d": 0, "e": 1, "f": 2, "g": 5}

_PATTERNS = {
    "0": "abcdef", "1": "bc", "2": "abdeg", "3": "abcdg", "4": "bcfg",
    "5": "acdfg", "6": "acdefg", "7": "abc", "8": "abcdefg", "9": "abcdfg",
    "-": "g", " ": "", "E": "adefg", "r": "eg", "o": "cdeg", "H": "bcefg",
    "L": "def", "P": "abefg", "A": "abcefg", "b": "cdefg", "C": "adef",
    "d": "bcdeg", "F": "aefg", "t": "defg", "U": "bcdef", "n": "ceg",
}
SEGMENTS_TO_CHAR = {frozenset(v): k for k, v in _PATTERNS.items()}
SEGMENTS_TO_CHAR[frozenset("abcfg")] = "9"  # 9 without the bottom segment
SEGMENTS_TO_CHAR[frozenset("abc") | {"f"}] = "7"  # 7 with the top-left segment


class DisplayState:
    """What the clock face shows at one moment."""

    def __init__(self, digits_raw, dots_raw, digits_brightness, dots_brightness):
        self.digits_raw = list(digits_raw)
        self.dots_raw = list(dots_raw)
        self.brightness = digits_brightness
        self.dots_brightness = dots_brightness

        self.digits = []
        self.segments = []
        self.digit_colors = []
        for k in range(4):
            lit = {}
            for seg, off in SEGMENT_LED.items():
                c = self.digits_raw[7 * k + off]
                if c != (0, 0, 0):
                    lit[seg] = c
            self.segments.append(lit)
            self.digits.append(SEGMENTS_TO_CHAR.get(frozenset(lit), "?"))
            colors = set(lit.values())
            self.digit_colors.append(colors.pop() if len(colors) == 1 else (None if not colors else "mixed"))
        self.colon = (self.dots_raw[0] != (0, 0, 0), self.dots_raw[1] != (0, 0, 0))
        self.colon_on = all(self.colon)
        self.aux = self.dots_raw[2]

    @property
    def text(self):
        """e.g. '12:34' (colon lit) or '12 34' (colon dark)."""
        d = self.digits
        sep = ":" if self.colon_on else (" " if not any(self.colon) else ".")
        return "{}{}{}{}{}".format(d[0], d[1], sep, d[2], d[3])

    @property
    def digits_str(self):
        """Just the 4 digit characters, e.g. '1234' (ignores the colon)."""
        return "".join(self.digits)

    @property
    def color(self):
        """The single color of all lit LEDs, or 'mixed', or None if all dark."""
        colors = set()
        for lit in self.segments:
            colors.update(lit.values())
        for i in range(2):
            if self.colon[i]:
                colors.add(self.dots_raw[i])
        if not colors:
            return None
        return colors.pop() if len(colors) == 1 else "mixed"

    def key(self):
        return (tuple(self.digits_raw), tuple(self.dots_raw), self.brightness, self.dots_brightness)

    def __repr__(self):
        return "<Display {!r} color={} brightness={}>".format(self.text, self.color, self.brightness)


# ---------------------------------------------------------------- rendering

def _segment_polys(x, y, w, h, t):
    """Polygons for the 7 segments of a digit with top-left (x, y)."""
    hh = h / 2
    def hseg(cx, cy):
        return [(cx + t / 2, cy), (cx + t, cy - t / 2), (cx + w - t, cy - t / 2), (cx + w - t / 2, cy),
                (cx + w - t, cy + t / 2), (cx + t, cy + t / 2)]
    def vseg(cx, cy):
        return [(cx, cy + t / 2), (cx + t / 2, cy + t), (cx + t / 2, cy + hh - t), (cx, cy + hh - t / 2),
                (cx - t / 2, cy + hh - t), (cx - t / 2, cy + t)]
    return {
        "a": hseg(x, y), "g": hseg(x, y + hh), "d": hseg(x, y + h),
        "f": vseg(x, y), "e": vseg(x, y + hh), "b": vseg(x + w, y), "c": vseg(x + w, y + hh),
    }


def _visible(color, brightness, mode):
    """Color to paint a lit LED. 'true': scaled by brightness, 'boost': readable on screen."""
    if mode == "true":
        return tuple(int(c * brightness) for c in color)
    m = max(color) or 1
    k = 255 / m
    return tuple(int(c * k * 0.9 + 25) for c in color)


def render(state, scale=1.0, mode="boost", label=None):
    """Render a DisplayState to a PIL image."""
    from PIL import Image, ImageDraw

    W, H = int(520 * scale), int(250 * scale)
    img = Image.new("RGB", (W, H), (12, 12, 14))
    dr = ImageDraw.Draw(img)
    dw, dh, t = 70 * scale, 140 * scale, 16 * scale
    xs = [30, 140, 290, 400]
    y0 = 30 * scale
    off = (32, 32, 36)
    for k in range(4):
        polys = _segment_polys(xs[k] * scale, y0, dw, dh, t)
        for seg, poly in polys.items():
            c = state.segments[k].get(seg)
            dr.polygon(poly, fill=_visible(c, state.brightness, mode) if c else off)
    r = 9 * scale
    for i, cy in enumerate((y0 + dh * 0.3, y0 + dh * 0.7)):
        c = state.dots_raw[i]
        cx = 250 * scale
        dr.ellipse((cx - r, cy - r, cx + r, cy + r),
                   fill=_visible(c, state.dots_brightness, mode) if c != (0, 0, 0) else off)
    caption = "brightness {:.2f}".format(state.brightness)
    if label:
        caption = "{}   {}".format(label, caption)
    dr.text((12 * scale, H - 30 * scale), caption, fill=(170, 170, 170))
    return img


def save_png(state, path, **kw):
    render(state, **kw).save(path)


def save_gif(frames, path, frame_ms=250, **kw):
    """frames: list of (label, DisplayState)."""
    imgs = [render(s, label=lbl, **kw) for lbl, s in frames]
    imgs[0].save(path, save_all=True, append_images=imgs[1:], duration=frame_ms, loop=0)
