# fdvl_alarms.py
"""
Alarms and reminders, set on the setup page and kept in the settings (setting "alarms"), so they
work without a computer and survive a power cut.

Each entry: {"time": "07:00", "days": "1111100" (Monday..Sunday; "0000000" = once),
             "kind": "alarm" | "reminder", "label": "UP" (0-4 characters), "on": true,
             "delete": false (a "once" entry: deleted after it rang instead of switched off)}

- A reminder beeps once and its label breathes 3 times (~6 s), then the clock goes back.
- An alarm beeps and breathes until it is stopped or snoozed, at most RING_S seconds.
  On the clock: a short press (any button) snoozes for SNOOZE_S, holding a button for 2 s stops it;
  during a snooze any press stops it. The page can stop or snooze it too.
- The label shows in amber (the same in every theme), breathing from the clock's own brightness
  (light sensor) up to 3x of it, so it is never a bright flash in a dark room. The current limit
  applies as always. No label: the alarm time is shown.
- The night mute (timer) does not apply: an alarm is set on purpose.
- An alarm missed while the clock was off does not ring late. A "once" entry switches itself off
  after it rang, or is deleted ("delete": true), so one-off reminders don't pile up. Each entry rings at most once per day (a summer/winter time change can repeat an hour).
"""
import math

from fdvl_time import now_ms

MAX_ALARMS = 8
KINDS = ("alarm", "reminder")
RING_S = 60          # an alarm nobody stops ends after a minute
SNOOZE_S = 5 * 60
BREATH_MS = 2000     # one breath: up and down
REMINDER_BREATHS = 3
BOOST = 3.0          # the brightest point of a breath, times the clock's own brightness
HOLD_TO_STOP_MS = 2000
BEEP_EVERY_MS = 1200  # alarm sound: a group of 4 short beeps every 1.2 s


def check_alarms(value):
    """Validate the "alarms" setting; returns a clean copy (raises ValueError)."""
    if not isinstance(value, list) or len(value) > MAX_ALARMS:
        raise ValueError("alarms must be a list of at most {} entries".format(MAX_ALARMS))
    out = []
    for n, a in enumerate(value):
        where = "alarm {}: ".format(n + 1)
        if not isinstance(a, dict):
            raise ValueError(where + "must be an object")
        t = a.get("time")
        ok = isinstance(t, str) and len(t) == 5 and t[2] == ":" and t[:2].isdigit() and t[3:].isdigit()
        if not ok or int(t[:2]) > 23 or int(t[3:]) > 59:
            raise ValueError(where + "time must be HH:MM")
        days = a.get("days", "1111111")
        if not isinstance(days, str) or len(days) != 7 or any(c not in "01" for c in days):
            raise ValueError(where + "days must be 7 characters of 0/1 (Monday first)")
        kind = a.get("kind", "alarm")
        if kind not in KINDS:
            raise ValueError(where + "kind must be alarm or reminder")
        label = a.get("label", "")
        if not isinstance(label, str) or len(label) > 4 or ":" in label:
            raise ValueError(where + "label: at most 4 characters")
        on = a.get("on", True)
        if not isinstance(on, bool):
            raise ValueError(where + "on must be true or false")
        delete = a.get("delete", False)  # a "once" entry: deleted after it rang (else switched off)
        if not isinstance(delete, bool):
            raise ValueError(where + "delete must be true or false")
        out.append({"time": t, "days": days, "kind": kind, "label": label, "on": on, "delete": delete})
    return out


def _weekday(t):
    """0 = Monday ... 6 = Sunday."""
    from fdvl_display import iso_weekday
    return iso_weekday(t.year, t.mon, t.mday) - 1


class Alarms:
    def __init__(self, buzzer, display):
        self.buzzer = buzzer
        self.display = display
        self.alarms = []
        self.on_once_done = None   # function(index): switch a "once" entry off in the settings
        self.state = "off"         # "off" | "ringing" | "snoozed"
        self.index = None
        self.kind = None
        self.label = ""
        self.dots = False
        self.started = 0           # ms: ringing started (or the snooze ended)
        self.snooze_until = 0
        self.next_beep = 0
        self.hold_since = None
        self.last_minute = None
        self.rang_on = {}          # index -> (year, month, day) it last rang

    def apply(self, alarms):
        self.alarms = alarms
        self.rang_on = {}

    def removed(self, index, alarms):
        """Entry 'index' was deleted from the settings: the later ones move up one place."""
        self.alarms = alarms
        self.rang_on = {(i - 1 if i > index else i): d for i, d in self.rang_on.items() if i != index}
        if self.index is not None and self.index > index:
            self.index -= 1

    # ------------------------------------------------------------ time
    def update(self, t):
        """Call often; t = local time (or None)."""
        now = now_ms()
        if self.state == "snoozed" and now - self.snooze_until >= 0:
            self._ring(now)
        elif self.state == "ringing":
            if self.hold_since is not None and now - self.hold_since >= HOLD_TO_STOP_MS - 500:
                self.stop()     # HOLD_START comes 0.5 s after the press
            elif self.kind == "reminder" and now - self.started >= REMINDER_BREATHS * BREATH_MS:
                self.stop()
            elif now - self.started >= RING_S * 1000:
                self.stop()
            elif self.kind == "alarm" and now - self.next_beep >= 0:
                self.buzzer.buzz(4, [0.08, 0.08])
                self.next_beep = now + BEEP_EVERY_MS
        if t is None:
            return
        minute = (t.year, t.mon, t.mday, t.hour, t.min)
        if minute == self.last_minute:
            return
        self.last_minute = minute
        hhmm = "{:02d}:{:02d}".format(t.hour, t.min)
        day = minute[:3]
        done = []  # "once" entries that rang: handled after the loop (deleting one moves the later ones)
        for i, a in enumerate(self.alarms):
            if not a["on"] or a["time"] != hhmm or self.rang_on.get(i) == day:
                continue
            once = a["days"] == "0000000"
            if not once and a["days"][_weekday(t)] != "1":
                continue
            self.rang_on[i] = day
            if self.state == "off":   # one at a time; another one in the same minute is skipped
                self.start(i)
            if once:
                done.append(i)
        if self.on_once_done is not None:
            for i in reversed(done):
                self.on_once_done(i)

    def start(self, index, entry=None):
        """Ring entry 'index' now (also the page's "try it")."""
        a = entry or self.alarms[index]
        self.index = index
        self.kind = a["kind"]
        self.label = a["label"] or a["time"].replace(":", "")
        self.dots = not a["label"]  # no label: the alarm time, with its colon
        self.hold_since = None
        self._ring(now_ms())

    def _ring(self, now):
        self.state = "ringing"
        self.started = now
        self.next_beep = now
        if self.kind == "reminder":
            self.buzzer.buzz(2, [0.15, 0.15])

    def snooze(self):
        if self.state == "ringing" and self.kind == "alarm":
            self.state = "snoozed"
            self.snooze_until = now_ms() + SNOOZE_S * 1000
            self.hold_since = None
            self._quiet()
        else:
            self.stop()

    def stop(self):
        if self.state != "off":
            self._quiet()
        self.state = "off"
        self.hold_since = None

    def _quiet(self):
        self.buzzer.buzzing = False
        self.buzzer.buzzer.duty_cycle = 0

    # ------------------------------------------------------------ buttons
    def handle_buttons(self, events):
        """True if the alarm took the button events (while it rings or is snoozed)."""
        if self.state == "off":
            return False
        from fdvl_buttons import ButtonEventType
        for e in events:
            if self.state == "snoozed":
                if e.event_type in (ButtonEventType.SHORT_PRESS, ButtonEventType.HOLD_START):
                    self.stop()
            elif e.event_type == ButtonEventType.SHORT_PRESS:
                self.snooze()
            elif e.event_type == ButtonEventType.HOLD_START:
                self.hold_since = now_ms() - 500
            elif e.event_type == ButtonEventType.HOLD_END:
                if self.hold_since is not None:
                    self.snooze()   # let go before 2 s: snooze
        return True

    # ------------------------------------------------------------ display
    def showing(self):
        return self.state != "off"

    def render(self):
        d = self.display
        if self.state == "snoozed":
            d.show_text(self.label, d.ALARM_COLOR, self.dots, 1.0)
            return
        phase = ((now_ms() - self.started) % BREATH_MS) / BREATH_MS
        boost = 1 + (BOOST - 1) * (0.5 - 0.5 * math.cos(2 * math.pi * phase))
        d.show_text(self.label, d.ALARM_COLOR, self.dots, boost)

    def status(self):
        s = {"state": self.state}
        if self.state != "off":
            s.update(index=self.index, kind=self.kind,
                     label=self.label[:2] + ":" + self.label[2:] if self.dots else self.label)
            if self.state == "snoozed":
                s["seconds"] = max(0, (self.snooze_until - now_ms()) // 1000)
        return s
