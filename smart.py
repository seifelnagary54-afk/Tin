"""Smaller smart helpers (all light):

- AppContext: which app you're in (checked every 0.7 s, cheap), so answers fit it: Excel -> formulas and Excel
  steps, Word -> Word steps, Outlook -> email wording...
- TipWatch: spots slow manual work from just two key combinations (Ctrl+V and Alt+Tab - nothing you type is
  recorded) and offers a faster way, with buttons (you approve).
- PrayerNudge: today's prayer times (fetched once a day for your city); 5 minutes before each prayer the bar
  quietly shows "🕌 Asr · 4:59".
"""
import ctypes
import datetime
import os
import re
import threading
import time
from ctypes import wintypes


# ---------------- which app you're in ----------------
APP_HINTS = {
    "excel.exe": ("Excel", "Fit the answer to Excel: give exact formulas (with cell references), Excel menu steps "
                           "(Home / Insert / Data...), and keyboard shortcuts."),
    "winword.exe": ("Word", "Fit the answer to Microsoft Word: Word menu steps (Home / Insert / Layout...), styles "
                            "and formatting tips."),
    "outlook.exe": ("Outlook", "Fit the answer to Outlook / email: wording for emails, Outlook steps (rules, "
                               "folders, calendar)."),
    "olk.exe": ("Outlook", "Fit the answer to Outlook / email."),
    "powerpnt.exe": ("PowerPoint", "Fit the answer to PowerPoint: slide layout, design and PowerPoint steps."),
    "acrord32.exe": ("Acrobat", "The user is reading a PDF in Acrobat."),
    "acrobat.exe": ("Acrobat", "The user is reading a PDF in Acrobat."),
    "chrome.exe": ("Chrome", "The user is in the Chrome web browser."),
    "msedge.exe": ("Edge", "The user is in the Edge web browser."),
    "code.exe": ("VS Code", "The user is in VS Code: give code and editor steps."),
    "acad.exe": ("AutoCAD", "Fit the answer to AutoCAD: commands to type and steps."),
    "teams.exe": ("Teams", "The user is in Microsoft Teams."),
    "ms-teams.exe": ("Teams", "The user is in Microsoft Teams."),
    "whatsapp.exe": ("WhatsApp", "The user is in WhatsApp: short, natural message wording."),
    "explorer.exe": ("File Explorer", "The user is in File Explorer."),
}


class AppContext:
    def __init__(self):
        self.last = None            # (hwnd, exe, title) of the last window in front that isn't Tin's
        self.recent = []            # the last few different windows (hwnds), newest first
        threading.Thread(target=self._loop, daemon=True).start()

    def _loop(self):
        u, k = ctypes.windll.user32, ctypes.windll.kernel32
        me = os.getpid()
        cache = {}
        while True:
            time.sleep(0.7)
            try:
                h = u.GetForegroundWindow()
                if not h or (self.last and self.last[0] == h):
                    continue
                pid = wintypes.DWORD()
                u.GetWindowThreadProcessId(h, ctypes.byref(pid))
                if pid.value == me:
                    continue
                exe = cache.get(pid.value)
                if exe is None:
                    hp = k.OpenProcess(0x1000, False, pid.value)
                    exe = ""
                    if hp:
                        buf = ctypes.create_unicode_buffer(520)
                        n = wintypes.DWORD(520)
                        if k.QueryFullProcessImageNameW(hp, 0, buf, ctypes.byref(n)):
                            exe = os.path.basename(buf.value).lower()
                        k.CloseHandle(hp)
                    if len(cache) > 200:
                        cache.clear()
                    cache[pid.value] = exe
                n = u.GetWindowTextLengthW(h)
                tb = ctypes.create_unicode_buffer(n + 1)
                u.GetWindowTextW(h, tb, n + 1)
                if exe in ("searchhost.exe", "shellexperiencehost.exe", "startmenuexperiencehost.exe") or \
                        not tb.value.strip():
                    continue
                self.last = (h, exe, tb.value)
                self.recent = [h] + [x for x in self.recent if x != h][:4]
            except Exception:  # noqa: BLE001
                continue

    def note(self):
        """A note for the AI about the app you're in, or ''."""
        if not self.last:
            return ""
        _h, exe, title = self.last
        name, hint = APP_HINTS.get(exe, (os.path.splitext(exe)[0].title() if exe else "", ""))
        if not name:
            return ""
        t = re.sub(r"\s+", " ", title)[:80]
        return f"\n\n(The user is in {name} - window \"{t}\". {hint})".replace(" )", ")")


# ---------------- better-way tips ----------------
class TipWatch:
    """Counts Ctrl+V and Alt+Tab only. Lots of either in a short time -> a suggestion card (you approve)."""

    def __init__(self, app, ctx, enabled=lambda: True):
        self.app, self.ctx, self.enabled = app, ctx, enabled
        self.events = {"paste": [], "alttab": []}
        self.cooldown = {"paste": 0.0, "alttab": 0.0}
        self.muted = False

    def on_key(self, kind):
        """Called from the keyboard hook (any thread) - keep it tiny."""
        if self.muted or kind not in self.events:
            return
        now = time.time()
        ev = self.events[kind]
        ev.append(now)
        while ev and now - ev[0] > (180 if kind == "paste" else 120):
            ev.pop(0)
        need = 12 if kind == "paste" else 10
        if len(ev) >= need and now > self.cooldown[kind]:
            self.cooldown[kind] = now + 45 * 60  # at most once every 45 minutes
            ev.clear()
            try:
                self.app.q.put(("call", lambda k=kind: self._suggest(k)))
            except Exception:  # noqa: BLE001
                pass

    def _suggest(self, kind):
        if not self.enabled():
            return
        from learn import SuggestCard

        def mute():
            self.muted = True
        if kind == "paste":
            SuggestCard(self.app, "You're copying and pasting a lot. Tell me what you're moving and where, and I'll do "
                                  "it for you - or copy it all once and say \"paste as a table\".",
                        [("Tell Tin", self.app.show_window, True), ("Not now", None, False), ("No tips", mute, False)])
        else:
            wins = self.ctx.recent[:2]
            if len(wins) < 2:
                return
            SuggestCard(self.app, "You're switching between two windows a lot. Put them side by side?",
                        [("Side by side", lambda w=wins: self._side_by_side(w), True), ("Not now", None, False),
                         ("No tips", mute, False)])

    @staticmethod
    def _side_by_side(hwnds):
        def work():
            try:
                import pygetwindow as gw

                import winsnap

                a, b = gw.Win32Window(hwnds[1]), gw.Win32Window(hwnds[0])
                winsnap._place(a, "left")
                winsnap._place(b, "right")
            except Exception:  # noqa: BLE001
                pass
        threading.Thread(target=work, daemon=True).start()


# ---------------- prayer time nudges ----------------
class PrayerNudge:
    LEAD_S = 5 * 60
    NAMES = ("Fajr", "Dhuhr", "Asr", "Maghrib", "Isha")

    def __init__(self, settings, enabled=lambda: True):
        self.settings, self.enabled = settings, enabled
        self.today = None
        self.times = []   # [(name, epoch)]
        threading.Thread(target=self._loop, daemon=True).start()

    def _loop(self):
        time.sleep(15)
        while True:
            try:
                d = datetime.date.today().isoformat()
                if self.enabled() and (self.today != d or not self.times):
                    self._fetch(d)
            except Exception:  # noqa: BLE001
                pass
            time.sleep(600)

    def _fetch(self, day):
        import tools_more

        city = self.settings["city"] or "Cairo"
        country = self.settings["country"] or "Egypt"
        txt = tools_more._prayer_raw(city, country, day)
        got = []
        for name, hm in re.findall(r"(Fajr|Dhuhr|Asr|Maghrib|Isha) (\d\d:\d\d)", txt):
            hh, mm = map(int, hm.split(":"))
            dt = datetime.datetime.combine(datetime.date.fromisoformat(day), datetime.time(hh, mm))
            got.append((name, dt.timestamp()))
        if got:
            self.times, self.today = got, day

    def countdown(self):
        """(seconds left, title) when a prayer is within 5 minutes, else None."""
        if not self.times or not self.enabled():
            return None
        now = time.time()
        for name, ts in self.times:
            if -60 <= ts - now <= self.LEAD_S:
                return ts - now, name
        return None
