"""Meeting countdown: 5 minutes before a meeting, the island shows "📅 Meeting · 4:59" and counts down.

Meetings come from:
  - you: "I have a meeting at 3", "meeting with Ahmed at 4:30 pm", "عندي اجتماع الساعة 3"
  - Outlook on this PC (only when Outlook is already open - Tin never starts it), checked every 10 minutes
Light on purpose: one small check every 10 minutes on a background thread; the countdown just reads a list.
"""
import json
import os
import re
import threading
import time
from datetime import datetime, timedelta

LEAD_S = 5 * 60        # the countdown starts this long before
AFTER_S = 60           # and shows "now" for this long after the start
OUTLOOK_EVERY_S = 600


def _path():
    base = os.environ.get("APPDATA") or os.path.expanduser("~")
    return os.path.join(base, "NixBuddy", "meetings.json")


# ---------- understanding "I have a meeting at 3" ----------
_MEET = re.compile(r"\b(meeting|call|interview|appointment|zoom|teams call|standup|stand-up)\b|اجتماع|ميتنج|مكالمة|موعد",
                   re.I)
_TELL = re.compile(r"\b(i have|i've got|i got|there'?s|remind me( about| of)?|set|add|schedule|book)\b|عندي|فكرني|ذكرني",
                   re.I)
_AT = re.compile(r"(\bat\b|@|الساعة|الساعه)?\s*(\d{1,2})(?:[:.](\d{2}))?\s*(am|pm|a\.m\.|p\.m\.|ص|م|الصبح|بالليل|"
                 r"العصر|الضهر|المغرب)?(?!\s*(?:min|minute|hour|دقيق|ساع))", re.I)
_IN = re.compile(r"\bin\s+(\d{1,3})\s*(min|minute|minutes|hour|hours|hr|hrs)\b|بعد\s+(\d{1,3})\s*(دقيقة|دقايق|ساعة|ساعات)",
                 re.I)
_WITH = re.compile(r"\b(?:with|about|for)\s+([\w\s'&.-]{2,40}?)(?=\s+(?:at|in|on|tomorrow|today)\b|[.,!?]|$)|"
                   r"مع\s+(\S+?(?:\s+(?!الساعة|الساعه|بكرة|بكره|بعد|النهارده)\S+)?)(?=\s+(?:الساعة|الساعه|بكرة|بكره|بعد)|$)",
                   re.I)


def parse(text, now=None):
    """(title, start datetime) from what you said, or None if it isn't telling Tin about a meeting."""
    t = (text or "").strip()
    if not (_MEET.search(t) and _TELL.search(t)):
        return None
    now = now or datetime.now()
    tomorrow = bool(re.search(r"\btomorrow\b|بكرة|بكره|غدا", t, re.I))
    start = None
    m = _IN.search(t)
    if m:
        n = int(m.group(1) or m.group(3))
        unit = (m.group(2) or m.group(4) or "").lower()
        start = now + (timedelta(hours=n) if unit.startswith(("h", "ساع")) else timedelta(minutes=n))
    else:
        # prefer a time that's clearly a time ("at 3", "4:30", "5 pm") over any other number ("team 2")
        cands = sorted(_AT.finditer(t), key=lambda m: not (m.group(1) or m.group(3) or m.group(4)))
        for m in cands:
            h, mi, ap = int(m.group(2)), int(m.group(3) or 0), (m.group(4) or "").lower()
            if h > 23 or mi > 59:
                continue
            if ap in ("pm", "p.m.", "م", "بالليل", "العصر", "المغرب") and h < 12:
                h += 12
            elif ap in ("am", "a.m.", "ص", "الصبح") and h == 12:
                h = 0
            day = now + timedelta(days=1) if tomorrow else now
            cand = day.replace(hour=h, minute=mi, second=0, microsecond=0)
            if not ap and h <= 6:
                cand += timedelta(hours=12)  # "at 3" means 3 in the afternoon (nobody meets at 3 am)
            if cand <= now and not tomorrow:
                cand += timedelta(days=1)
            start = cand
            break
    if start is None:
        return None
    w = _WITH.search(t)
    who = (w.group(1) or w.group(2) or "").strip() if w else ""
    kind = _MEET.search(t).group(0)
    kind = kind if re.match(r"[a-z]", kind, re.I) else "Meeting"
    title = (f"{kind.capitalize()} with {who}" if who else kind.capitalize())[:40]
    return title, start


class Meetings:
    def __init__(self):
        self.items = []  # {"title", "start" (epoch), "src"}
        self._lock = threading.Lock()
        self._load()
        threading.Thread(target=self._outlook_loop, daemon=True).start()

    # ---------- storage ----------
    def _load(self):
        try:
            with open(_path(), encoding="utf-8") as f:
                data = json.load(f)
            now = time.time()
            self.items = [d for d in data if d.get("src") == "you" and d.get("start", 0) > now - AFTER_S]
        except Exception:  # noqa: BLE001
            self.items = []

    def _save(self):
        try:
            p = _path()
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "w", encoding="utf-8") as f:
                json.dump([d for d in self.items if d.get("src") == "you"], f, ensure_ascii=False)
        except Exception:  # noqa: BLE001
            pass

    def add(self, title, start_dt, src="you"):
        with self._lock:
            ts = start_dt.timestamp()
            self.items = [d for d in self.items if not (abs(d["start"] - ts) < 60 and d["title"] == title)]
            self.items.append({"title": title, "start": ts, "src": src})
            self.items.sort(key=lambda d: d["start"])
        self._save()

    def clear(self):
        with self._lock:
            self.items = [d for d in self.items if d.get("src") != "you"]
        self._save()

    def upcoming(self, hours=24):
        now = time.time()
        return [d for d in self.items if now - AFTER_S < d["start"] < now + hours * 3600]

    # ---------- what the island shows ----------
    def countdown(self):
        """(seconds left - negative = started, title) when a meeting is within 5 minutes, else None."""
        now = time.time()
        soon = [d for d in self.items if -AFTER_S <= d["start"] - now <= LEAD_S]
        if not soon:
            if self.items and self.items[0]["start"] < now - AFTER_S:  # tidy up the past ones
                with self._lock:
                    self.items = [d for d in self.items if d["start"] >= now - AFTER_S]
            return None
        d = min(soon, key=lambda x: x["start"])
        return d["start"] - now, d["title"]

    # ---------- Outlook (only if it's already open) ----------
    def _outlook_loop(self):
        time.sleep(20)  # not during startup
        while True:
            try:
                self._read_outlook()
            except Exception:  # noqa: BLE001
                pass
            time.sleep(OUTLOOK_EVERY_S)

    def _read_outlook(self):
        if os.name != "nt":
            return
        import subprocess

        try:  # is Outlook running? (never start it)
            out = subprocess.run(["tasklist", "/FI", "IMAGENAME eq OUTLOOK.EXE", "/NH"], capture_output=True,
                                 text=True, timeout=5, creationflags=0x08000000).stdout
        except Exception:  # noqa: BLE001
            return
        if "outlook.exe" not in out.lower():
            return
        import comtypes
        import comtypes.client

        try:
            comtypes.CoInitialize()
        except Exception:  # noqa: BLE001
            pass
        app = comtypes.client.GetActiveObject("Outlook.Application", dynamic=True)
        cal = app.GetNamespace("MAPI").GetDefaultFolder(9)  # olFolderCalendar
        items = cal.Items
        items.IncludeRecurrences = True
        items.Sort("[Start]")
        now = datetime.now()
        fmt = "%m/%d/%Y %I:%M %p"
        found = items.Restrict(f"[Start] >= '{(now - timedelta(minutes=2)).strftime(fmt)}' AND "
                               f"[Start] <= '{(now + timedelta(hours=12)).strftime(fmt)}'")
        got = []
        it = found.GetFirst()
        n = 0
        while it is not None and n < 30:
            n += 1
            try:
                if not getattr(it, "AllDayEvent", False):
                    st = it.Start
                    ts = st.timestamp() if hasattr(st, "timestamp") else time.mktime(st.timetuple())
                    got.append({"title": str(it.Subject or "Meeting")[:40], "start": ts, "src": "outlook"})
            except Exception:  # noqa: BLE001
                pass
            it = found.GetNext()
        with self._lock:
            self.items = sorted([d for d in self.items if d.get("src") != "outlook"] + got, key=lambda d: d["start"])
