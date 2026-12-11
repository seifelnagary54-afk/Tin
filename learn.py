"""Tin learns your habits - and always asks before using what it learned.

1. App & file habits: every 20 s Tin notes which app (and Office file) is in front - nothing else, no keystrokes,
   no screenshots. From that it learns:
     - your "start of the day" apps  -> "Good morning - open your usual: Outlook, Excel, Chrome?"
     - apps you open together         -> "You usually open Excel after Outlook - open it?"
2. Your corrections: "no, I meant ...", "always ...", "don't ..." -> "Remember this for next time?"
3. Words you use: names/terms you keep saying (INSPERA, ADES...) -> "Add INSPERA to my word list?" - then speech-
   to-text is told about them, so they're heard and spelled right.
Everything is stored in %APPDATA%\\NixBuddy (habits.json, vocab.json) and can be cleared by deleting those files.
"""
import ctypes
import json
import os
import re
import threading
import time
from ctypes import wintypes

POLL_S = 20
KEEP_DAYS = 21


def _dir():
    return os.path.join(os.environ.get("APPDATA") or os.path.expanduser("~"), "NixBuddy")


def _load(name, default):
    try:
        with open(os.path.join(_dir(), name), encoding="utf-8") as f:
            return json.load(f)
    except Exception:  # noqa: BLE001
        return default


def _store(name, data):
    try:
        os.makedirs(_dir(), exist_ok=True)
        tmp = os.path.join(_dir(), name + ".tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
        os.replace(tmp, os.path.join(_dir(), name))
    except Exception:  # noqa: BLE001
        pass


# ---------------- what's in front ----------------
_SKIP_EXE = {"explorer.exe", "pythonw.exe", "python.exe", "searchhost.exe", "shellexperiencehost.exe",
             "startmenuexperiencehost.exe", "lockapp.exe", "applicationframehost.exe", "textinputhost.exe",
             "systemsettings.exe", "taskmgr.exe", "searchapp.exe", "searchui.exe"}
_OFFICE = {"excel.exe": "Excel", "winword.exe": "Word", "powerpnt.exe": "PowerPoint", "acrord32.exe": "Acrobat",
           "acrobat.exe": "Acrobat"}


def foreground():
    """(exe path, exe name, window title) of the window in front, or None."""
    u, k = ctypes.windll.user32, ctypes.windll.kernel32
    h = u.GetForegroundWindow()
    if not h:
        return None
    pid = wintypes.DWORD()
    u.GetWindowThreadProcessId(h, ctypes.byref(pid))
    if pid.value == os.getpid():
        return None
    hp = k.OpenProcess(0x1000, False, pid.value)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not hp:
        return None
    try:
        buf = ctypes.create_unicode_buffer(520)
        n = wintypes.DWORD(520)
        if not k.QueryFullProcessImageNameW(hp, 0, buf, ctypes.byref(n)):
            return None
        path = buf.value
    finally:
        k.CloseHandle(hp)
    tl = u.GetWindowTextLengthW(h)
    tb = ctypes.create_unicode_buffer(tl + 1)
    u.GetWindowTextW(h, tb, tl + 1)
    return path, os.path.basename(path).lower(), tb.value


def _office_file(exe, title):
    """'Tender list.xlsx - Excel' -> 'Tender list.xlsx' (Office / Acrobat windows only)."""
    if exe not in _OFFICE:
        return None
    t = re.sub(r"\s*[-–]\s*(Microsoft\s+)?(Excel|Word|PowerPoint|Adobe Acrobat.*|Acrobat.*)\s*$", "", title or "", flags=re.I)
    t = re.sub(r"\s*\[(Compatibility Mode|Read-Only|وضع التوافق)\]|\s*-\s*(Saved|Saving|AutoRecovered).*$", "", t, flags=re.I)
    return t.strip() if t.strip() and not t.lower().startswith(("book1", "document1", "presentation1")) else None


def recent_file_path(name):
    """Full path of a recently opened file, from Windows' Recent list (for reopening it)."""
    rec = os.path.join(os.environ.get("APPDATA", ""), r"Microsoft\Windows\Recent")
    lnk = os.path.join(rec, name + ".lnk")
    if not os.path.exists(lnk):
        base = os.path.splitext(name)[0].lower()
        try:
            hits = [f for f in os.listdir(rec) if f.lower().startswith(base) and f.lower().endswith(".lnk")]
        except OSError:
            hits = []
        if not hits:
            return None
        lnk = os.path.join(rec, hits[0])
    try:
        import comtypes.client

        sh = comtypes.client.CreateObject("WScript.Shell", dynamic=True)
        p = sh.CreateShortcut(lnk).TargetPath
        return p if p and os.path.exists(p) else None
    except Exception:  # noqa: BLE001
        return None


# ---------------- 1. app & file habits ----------------
class Habits:
    """Notes what's in front every 20 s; suggests your usual apps (with your OK)."""

    def __init__(self, app, enabled=lambda: True):
        self.app, self.enabled = app, enabled
        self.data = _load("habits.json", {"days": {}, "names": {}, "asked": {}, "never": []})
        self._last = None
        self._day_started = None
        self._q = []
        threading.Thread(target=self._loop, daemon=True).start()
        self._pump()

    # data: days[YYYY-MM-DD] = [[minute, key], ...] first time each key was used that day (in order)
    #       names[key] = {"label", "path"}   key = exe name, or "file:<name>"
    def _note(self, key, label, path):
        today = time.strftime("%Y-%m-%d")
        mins = int(time.strftime("%H")) * 60 + int(time.strftime("%M"))
        day = self.data["days"].setdefault(today, [])
        if key not in (k for _m, k in day):
            day.append([mins, key])
            self.data["names"][key] = {"label": label, "path": path}
            return True
        return False

    def _loop(self):
        n = 0
        while True:
            time.sleep(POLL_S)
            if not self.enabled():
                continue
            try:
                fg = foreground()
            except Exception:  # noqa: BLE001
                fg = None
            if not fg:
                continue
            path, exe, title = fg
            if exe in _SKIP_EXE:
                continue
            changed = False
            label = _OFFICE.get(exe) or os.path.splitext(os.path.basename(path))[0].replace("_", " ").title()
            if self._note(exe, label, path):
                changed = True
                self._q.append(("first", exe))
            f = _office_file(exe, title)
            if f and self._note("file:" + f, f, ""):
                changed = True
            n += 1
            if changed or n % 15 == 0:
                cutoff = time.strftime("%Y-%m-%d", time.localtime(time.time() - KEEP_DAYS * 86400))
                self.data["days"] = {d: v for d, v in self.data["days"].items() if d >= cutoff}
                _store("habits.json", self.data)

    def _pump(self):
        try:
            while self._q:
                kind, key = self._q.pop(0)
                if kind == "first":
                    self._on_first_use(key)
        except Exception:  # noqa: BLE001
            pass
        self.app.root.after(1000, self._pump)

    # ---- what the habits say ----
    def _past_days(self):
        today = time.strftime("%Y-%m-%d")
        return [v for d, v in sorted(self.data["days"].items()) if d != today][-7:]

    def morning_set(self):
        """Apps/files you use in the first 45 minutes of most days (3 of the last 7 active days)."""
        days = self._past_days()
        if len(days) < 3:
            return []
        counts = {}
        for day in days:
            if not day:
                continue
            start = day[0][0]
            for m, k in day:
                if m - start <= 45:
                    counts[k] = counts.get(k, 0) + 1
        need = max(3, int(len(days) * 0.6))
        return [k for k, c in sorted(counts.items(), key=lambda x: -x[1]) if c >= need][:5]

    def follows(self, key):
        """Things you open within 15 minutes after `key` on most days it's used (4+ times)."""
        days = self._past_days()
        after, seen = {}, 0
        for day in days:
            t0 = next((m for m, k in day if k == key), None)
            if t0 is None:
                continue
            seen += 1
            for m, k in day:
                if k != key and 0 < m - t0 <= 15:
                    after[k] = after.get(k, 0) + 1
        if seen < 4:
            return []
        return [k for k, c in after.items() if c / seen >= 0.7][:2]

    def _on_first_use(self, key):
        today = time.strftime("%Y-%m-%d")
        asked = self.data.setdefault("asked", {})
        if asked.get("_morning") != today and len(self.data["days"].get(today, [])) <= 2:
            asked["_morning"] = today
            ms = [k for k in self.morning_set() if k != key and k not in self.data.get("never", [])]
            if len(ms) >= 2:
                self._suggest_open(ms, "Good morning - open your usual?", "_morning")
                return
        for k in self.follows(key):
            tag = f"{key}>{k}"
            if asked.get(tag) == today or tag in self.data.get("never", []):
                continue
            if any(kk == k for _m, kk in self.data["days"].get(today, [])):
                continue  # already open today
            asked[tag] = today
            a = self.data["names"].get(key, {}).get("label", key)
            self._suggest_open([k], f"You usually open {self._label(k)} after {a}. Open it now?", tag)
            return

    def _label(self, k):
        return self.data["names"].get(k, {}).get("label") or k

    def _suggest_open(self, keys, question, tag):
        labels = ", ".join(self._label(k) for k in keys)

        def yes():
            threading.Thread(target=lambda: [self._open(k) for k in keys], daemon=True).start()

        def never():
            self.data.setdefault("never", []).append(tag)
            _store("habits.json", self.data)
        SuggestCard(self.app, question if len(keys) == 1 else f"{question}\n{labels}",
                    [("Open", yes, True), ("Not now", None, False), ("Don't ask again", never, False)])

    def _open(self, k):
        info = self.data["names"].get(k, {})
        try:
            if k.startswith("file:"):
                p = recent_file_path(k[5:])
                if p:
                    os.startfile(p)
            elif info.get("path") and os.path.exists(info["path"]):
                os.startfile(info["path"])
            time.sleep(0.6)
        except Exception:  # noqa: BLE001
            pass


# ---------------- 2. your corrections ----------------
_CORRECTION = re.compile(
    r"^\W*(?:no+[,.!\s]+|nope[,.!\s]+|wrong[,.!\s]+)?(?:that'?s (?:wrong|not (?:it|right|what i (?:meant|asked|said)))|"
    r"not like that|i meant|i said|i didn'?t (?:say|mean|ask)|don'?t (?:ever |do that|say|use|open|write|add)|"
    r"do not|stop (?:doing|saying|using)|always |never |next time|from now on|in future|please (?:always|never|don'?t)|"
    r"i (?:prefer|like it when|want you to always)|لا[،,\s]+|مش كده|قصدي|متعملش|ما تعملش|دايما|دايمًا|ابدا|أبدا|بعد كده)",
    re.I)


def is_correction(text):
    return bool(_CORRECTION.search(text or "")) and len(text) < 300


def offer_remember(app, text, last_request):
    import tools_extra

    def yes():
        fact = f"User preference: {text.strip()}"
        if last_request:
            fact += f" (said about: \"{last_request[:80]}\")"
        tools_extra.remember(fact)
        app.bubble.say("Got it - I'll remember that.", 3)
    SuggestCard(app, f"Remember this for next time?\n\"{text.strip()[:120]}\"",
                [("Remember", yes, True), ("No", None, False)], seconds=15)


# ---------------- 3. words you use ----------------
_STOP = set("""I I'm I'll I've Tin The A An And Or But So If When What Who Why How Where Which Is Are Was Were Be Can Could
Should Would Will Do Does Did Please Thanks Thank Okay OK Yes No Hey Hi Hello This That These Those It Its My Me You Your We
Our They Their Monday Tuesday Wednesday Thursday Friday Saturday Sunday January February March April May June July August
September October November December Google Chrome Excel Word Outlook Windows Microsoft English Arabic PDF AM PM OK TV""".split())


def words_in(text):
    """Names / terms worth knowing: ACRONYMS, Capitalised names (not first word), CamelCase."""
    out = []
    toks = re.findall(r"[A-Za-z][A-Za-z0-9&-]{1,30}", text or "")
    for i, w in enumerate(toks):
        if w in _STOP or w.capitalize() in _STOP:
            continue
        if (w.isupper() and len(w) >= 3) or re.search(r"[a-z][A-Z]", w) or (i > 0 and w[0].isupper() and len(w) >= 4):
            out.append(w)
    return out


def vocab():
    return _load("vocab.json", {"words": [], "seen": {}, "no": []})


def vocab_words():
    return vocab()["words"]


def note_words(app, text):
    """Count terms you use; after the 3rd time, offer to add one to the word list."""
    v = vocab()
    new = None
    for w in set(words_in(text)):
        if w in v["words"] or w in v["no"]:
            continue
        v["seen"][w] = v["seen"].get(w, 0) + 1
        if v["seen"][w] >= 3 and new is None:
            new = w
    if len(v["seen"]) > 400:
        v["seen"] = dict(sorted(v["seen"].items(), key=lambda x: -x[1])[:250])
    _store("vocab.json", v)
    if new:
        def yes(w=new):
            vv = vocab()
            if w not in vv["words"]:
                vv["words"].append(w)
            _store("vocab.json", vv)
            app.bubble.say(f"Added {w} - I'll listen for it and spell it right.", 3)

        def no(w=new):
            vv = vocab()
            vv["no"].append(w)
            _store("vocab.json", vv)
        app.root.after(2500, lambda: SuggestCard(app, f"You often say \"{new}\". Add it to my word list so I always "
                                                      "hear and spell it right?",
                                                 [("Add", yes, True), ("No", no, False)], seconds=15))


# ---------------- the little suggestion card ----------------
class SuggestCard:
    """A small card under the bar at the top: a question and a few buttons. Disappears by itself."""
    _current = None

    def __init__(self, app, text, buttons, seconds=25):
        import tkinter as tk

        import winutil
        from theme import C, FONT, FONT_B

        if SuggestCard._current is not None:
            try:
                SuggestCard._current.destroy()
            except Exception:  # noqa: BLE001
                pass
        k = winutil.dpi_scale()
        w = self.win = tk.Toplevel(app.root)
        SuggestCard._current = w
        w.overrideredirect(True)
        w.attributes("-topmost", True)
        w.configure(bg=C["border"])
        box = tk.Frame(w, bg=C["card"], padx=int(14 * k), pady=int(10 * k))
        box.pack(padx=1, pady=1)
        tk.Label(box, text="💡 " + text, bg=C["card"], fg=C["text"], font=FONT, justify="left",
                 wraplength=int(340 * k)).pack(anchor="w")
        row = tk.Frame(box, bg=C["card"])
        row.pack(anchor="w", pady=(8, 0))
        for label, fn, primary in buttons:
            b = tk.Label(row, text=label, bg=C["accent"] if primary else C["card2"], fg=C["ink"] if primary else C["text"],
                         font=FONT_B if primary else FONT, padx=int(10 * k), pady=int(4 * k), cursor="hand2")
            b.pack(side="left", padx=(0, 6))
            b.bind("<Button-1>", lambda e, f=fn: self._click(f))
        w.update_idletasks()
        winutil.polish(w, box)
        sw = w.winfo_screenwidth()
        w.geometry(f"+{(sw - w.winfo_reqwidth()) // 2}+{int(46 * k)}")
        try:
            winutil.make_no_activate(w)  # doesn't steal focus from what you're doing
            winutil.exclude_from_capture(w)
        except Exception:  # noqa: BLE001
            pass
        w.after(int(seconds * 1000), self.close)

    def _click(self, fn):
        self.close()
        if fn:
            try:
                fn()
            except Exception:  # noqa: BLE001
                pass

    def close(self):
        try:
            self.win.destroy()
        except Exception:  # noqa: BLE001
            pass
