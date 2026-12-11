"""Quick extras - every one runs only when you ask (nothing in the background):

  85 Folder tidy       "tidy my downloads" / "clean my desktop" -> sorts loose files into folders (asks first; undo)
  87 Dictation         "start dictation" -> types everything you say until you say "stop dictation"
  89 Voice shortcuts   "Tin screenshot", "mute" / "unmute", "volume up/down", "lock my PC"
  92 Whisper mode      "whisper mode" / "text only" -> answers in text, no voice ("voice on" to undo)
  95 Zoom lens         "zoom here" / "magnifier" -> a magnifier that follows the mouse (Esc to close)
  96 Colour picker     "what colour is this?" -> the colour under the mouse, copied as #hex
 103 Currency          "100 dollars in pounds", "50 euro to EGP", "كام دولار في 1000 جنيه"
 108 Usage             "show my usage" -> today's and all-time numbers, and time saved
"""
import json
import os
import re
import shutil
import threading
import time

# =============================================================== 85 folder tidy
GROUPS = {
    "Documents": (".pdf", ".doc", ".docx", ".txt", ".rtf", ".odt", ".md"),
    "Spreadsheets": (".xls", ".xlsx", ".xlsm", ".csv", ".ods"),
    "Presentations": (".ppt", ".pptx", ".odp"),
    "Images": (".jpg", ".jpeg", ".png", ".gif", ".bmp", ".webp", ".heic", ".svg", ".tif", ".tiff"),
    "Videos": (".mp4", ".mov", ".avi", ".mkv", ".wmv", ".webm"),
    "Audio": (".mp3", ".wav", ".m4a", ".aac", ".ogg", ".flac", ".opus"),
    "Archives": (".zip", ".rar", ".7z", ".tar", ".gz"),
    "Installers": (".exe", ".msi", ".msix", ".appx"),
    "Drawings": (".dwg", ".dxf", ".dwf"),
}
_TIDY = re.compile(r"\b(tidy|clean ?up|clean|organi[sz]e|sort)\s+(?:up\s+)?(?:my\s+|the\s+)?(downloads?|desktop|documents)\b"
                   r"|(?:رتب|نظف)\s+(?:ال)?(داونلودز|التنزيلات|الديسكتوب|سطح المكتب)", re.I)
_UNDO_TIDY = re.compile(r"\bundo (the )?(tidy|clean ?up|sorting)\b", re.I)


def _folder(word):
    w = (word or "").lower()
    name = "Desktop" if ("desk" in w or "سطح" in w or "ديسك" in w) else "Documents" if "doc" in w else "Downloads"
    home = os.path.expanduser("~")
    for p in (os.path.join(home, name), os.path.join(home, "OneDrive", name)):
        if os.path.isdir(p):
            return p
    return None


def tidy_plan(folder):
    """{group: [file paths]} for loose files in the folder (not subfolders, not shortcuts, not files in use)."""
    plan = {}
    for f in os.listdir(folder):
        p = os.path.join(folder, f)
        if not os.path.isfile(p) or f.lower().endswith((".lnk", ".url", ".ini", ".crdownload", ".part", ".tmp")) \
                or f.startswith(("~$", ".")):
            continue
        ext = os.path.splitext(f)[1].lower()
        group = next((g for g, exts in GROUPS.items() if ext in exts), "Other files")
        plan.setdefault(group, []).append(p)
    return plan


def _undo_path():
    return os.path.join(os.environ.get("APPDATA") or os.path.expanduser("~"), "NixBuddy", "last_tidy.json")


def do_tidy(folder, plan):
    moved = []
    for group, files in plan.items():
        dest = os.path.join(folder, group)
        os.makedirs(dest, exist_ok=True)
        for p in files:
            target = os.path.join(dest, os.path.basename(p))
            base, ext = os.path.splitext(target)
            n = 2
            while os.path.exists(target):
                target = f"{base} ({n}){ext}"
                n += 1
            try:
                shutil.move(p, target)
                moved.append([p, target])
            except OSError:
                continue
    with open(_undo_path(), "w", encoding="utf-8") as f:
        json.dump(moved, f, ensure_ascii=False)
    return len(moved)


def undo_tidy():
    try:
        with open(_undo_path(), encoding="utf-8") as f:
            moved = json.load(f)
    except Exception:  # noqa: BLE001
        return 0
    n = 0
    for orig, now in moved:
        if os.path.exists(now) and not os.path.exists(orig):
            try:
                shutil.move(now, orig)
                n += 1
            except OSError:
                pass
    os.remove(_undo_path())
    for _orig, now in moved:  # remove the folders the tidy made, if they're empty again
        try:
            os.rmdir(os.path.dirname(now))
        except OSError:
            pass
    return n


def tidy_cmd(app, text):
    from learn import SuggestCard

    if _UNDO_TIDY.search(text):
        n = undo_tidy()
        app.bubble.say(f"Put {n} files back where they were." if n else "There's no tidy to undo.", 4)
        return True
    m = _TIDY.search(text)
    if not m:
        return False
    folder = _folder(m.group(2) or m.group(3) or "")
    if not folder:
        app.bubble.say("I couldn't find that folder.", 4)
        return True
    plan = tidy_plan(folder)
    total = sum(len(v) for v in plan.values())
    if not total:
        app.bubble.say(f"{os.path.basename(folder)} is already tidy.", 4)
        return True
    parts = ", ".join(f"{g} {len(v)}" for g, v in sorted(plan.items(), key=lambda x: -len(x[1])))

    def go():
        def work():
            n = do_tidy(folder, plan)
            app.q.put(("call", lambda: app.bubble.say(f"Done - {n} files sorted into folders in "
                                                      f"{os.path.basename(folder)}. Say \"undo the tidy\" to put "
                                                      "them back.", 6)))
        threading.Thread(target=work, daemon=True).start()
    SuggestCard(app, f"Sort {total} loose files in {os.path.basename(folder)} into folders?\n{parts}\n"
                     "(Nothing is deleted - files are only moved.)",
                [("Tidy it", go, True), ("Cancel", None, False)], seconds=40)
    return True


# =============================================================== 89 voice shortcuts / 92 whisper mode
def _key(vk):
    import ctypes

    u = ctypes.windll.user32
    u.keybd_event(vk, 0, 0, 0)
    u.keybd_event(vk, 0, 2, 0)


def shortcut_cmd(app, text):
    low = re.sub(r"^\W*(?:hey\s+)?tin[,\s]+", "", text.lower()).strip(" .!?")
    if re.fullmatch(r"(take a |save a )?screenshot|screen ?shot( this)?|صور(ة)? الشاشة", low):
        import tools_extra

        msg = tools_extra.save_screenshot()
        app.bubble.say(msg, 4)
        return True
    if re.fullmatch(r"(mute|unmute)( the)?( sound| volume| pc| computer)?|(كتم|اكتم) الصوت", low):
        _key(0xAD)  # VK_VOLUME_MUTE (toggles)
        app.bubble.say("Muted." if low.startswith(("mute", "كتم", "اكتم")) else "Sound on.", 2)
        return True
    m = re.fullmatch(r"(?:turn (?:the )?)?volume (up|down)(?: a lot)?|(louder|quieter|softer)", low)
    if m:
        up = (m.group(1) == "up") or m.group(2) == "louder"
        for _ in range(10 if "a lot" in low else 5):
            _key(0xAF if up else 0xAE)  # VK_VOLUME_UP / DOWN (2% each)
        app.bubble.say("Louder." if up else "Quieter.", 2)
        return True
    if re.fullmatch(r"lock (my |the )?(pc|computer|laptop|screen)|اقفل (الجهاز|الشاشة)", low):
        import ctypes

        app.bubble.say("Locking.", 1)
        app.root.after(600, ctypes.windll.user32.LockWorkStation)
        return True
    if re.fullmatch(r"(whisper|quiet|silent|text only|text-only|no voice)( mode)?( on)?|"
                    r"(stop|don'?t) (talking|speaking)( out loud)?|اسكت|بدون صوت", low):
        app.settings["speak_answers"] = False
        app.settings["whisper_mode"] = True
        app.settings.save()
        app.stop_speaking()
        app.bubble.say("Whisper mode - I'll answer in text only. Say \"voice on\" to hear me again.", 5)
        return True
    if re.fullmatch(r"(voice|sound|talking|speaking)( mode)? (on|back)|(whisper|quiet|silent)( mode)? off|"
                    r"talk (to me )?again|speak again|اتكلم تاني", low):
        app.settings["speak_answers"] = True
        app.settings["whisper_mode"] = False
        app.settings.save()
        app.bubble.say("Voice on.", 2)
        return True
    return False


# =============================================================== 96 colour picker
COLOR_NAMES = {
    "black": (0, 0, 0), "white": (255, 255, 255), "grey": (128, 128, 128), "light grey": (200, 200, 200),
    "dark grey": (64, 64, 64), "red": (220, 40, 40), "dark red": (128, 0, 0), "pink": (255, 150, 190),
    "orange": (255, 140, 0), "brown": (140, 80, 30), "beige": (230, 215, 180), "yellow": (250, 220, 40),
    "gold": (212, 175, 55), "olive": (128, 128, 0), "lime": (160, 230, 50), "green": (40, 160, 70),
    "dark green": (0, 90, 40), "teal": (0, 128, 128), "cyan": (0, 200, 230), "sky blue": (120, 190, 240),
    "blue": (40, 90, 230), "navy": (20, 30, 90), "purple": (128, 60, 180), "violet": (180, 120, 230),
    "magenta": (220, 40, 200),
}


def colour_cmd(app, text):
    if not re.search(r"\b(what colou?r is (this|that|it|here)|pick (this |the )?colou?r|colou?r picker|"
                     r"colou?r (code|hex) (of|for) (this|that))\b|ايه اللون ده|لون ايه ده", text, re.I):
        return False
    import winutil
    from PIL import ImageGrab

    x, y = winutil.cursor_pos()
    try:
        r, g, b = ImageGrab.grab(bbox=(x, y, x + 1, y + 1), all_screens=True).convert("RGB").getpixel((0, 0))
    except Exception:  # noqa: BLE001
        r, g, b = ImageGrab.grab(bbox=(x, y, x + 1, y + 1)).convert("RGB").getpixel((0, 0))
    hx = f"#{r:02X}{g:02X}{b:02X}"
    name = min(COLOR_NAMES, key=lambda n: sum((a - c) ** 2 for a, c in zip(COLOR_NAMES[n], (r, g, b))))
    import actions

    actions.set_clipboard_text(hx)
    app.window.add("pip", f"{hx}  (RGB {r}, {g}, {b}) - {name}. Copied.")
    app.bubble.say(f"■ {hx} - {name} (RGB {r}, {g}, {b}). Copied.", 6)
    return True


# =============================================================== 95 zoom lens
class ZoomLens:
    """A magnifier window that follows the mouse (only while it's open). Esc, a click or 'stop zoom' closes it."""

    def __init__(self, root, factor=2.5):
        import tkinter as tk

        import winutil

        self.root, self.factor = root, factor
        k = winutil.dpi_scale()
        self.W, self.H = int(340 * k), int(220 * k)
        w = self.win = tk.Toplevel(root)
        w.overrideredirect(True)
        w.attributes("-topmost", True)
        w.configure(bg="#3B76FF")
        self.lbl = tk.Label(w, bd=0, bg="#000000")
        self.lbl.pack(padx=2, pady=2)
        w.update_idletasks()
        winutil.exclude_from_capture(w)  # (so it doesn't magnify itself)
        winutil.make_click_through(w)
        self.alive = True
        self.root.bind_all("<Escape>", lambda e: self.close(), add="+")
        self._tick()
        self.root.after(90_000, self.close)  # closes itself after 1.5 minutes

    def _tick(self):
        if not self.alive:
            return
        try:
            from PIL import Image, ImageGrab, ImageTk

            import winutil

            x, y = winutil.cursor_pos()
            sw, sh = int(self.W / self.factor), int(self.H / self.factor)
            img = ImageGrab.grab(bbox=(x - sw // 2, y - sh // 2, x + sw // 2, y + sh // 2), all_screens=True)
            img = img.resize((self.W, self.H), Image.LANCZOS)
            self.photo = ImageTk.PhotoImage(img)
            self.lbl.config(image=self.photo)
            l, t, r, b = winutil.monitor_rect_at(x, y)
            gx = x + 30 if x + 30 + self.W < r else x - 30 - self.W
            gy = y + 30 if y + 30 + self.H < b else y - 30 - self.H
            self.win.geometry(f"+{gx}+{gy}")
        except Exception:  # noqa: BLE001
            pass
        self.root.after(60, self._tick)  # ~16 frames a second, only while it's open

    def close(self):
        self.alive = False
        try:
            self.win.destroy()
        except Exception:  # noqa: BLE001
            pass


_zoom = None


def zoom_cmd(app, text):
    global _zoom
    low = text.lower().strip(" .!?")
    if re.search(r"\b(stop|close|hide|end)\s+(the\s+)?(zoom|magnifier|lens)\b|\bzoom off\b", low):
        if _zoom:
            _zoom.close()
            _zoom = None
        return True
    if re.search(r"\b(zoom (in )?(here|on (this|that))|magnif(y|ier)( this| here)?|zoom lens)\b|كبّر هنا|كبر هنا", low):
        if _zoom and _zoom.alive:
            _zoom.close()
        _zoom = ZoomLens(app.root)
        app.bubble.say("Magnifier on - it follows your mouse. Esc or \"stop zoom\" to close.", 4)
        return True
    return False


# =============================================================== 103 currency
CUR = {
    "usd": ["usd", "dollar", "dollars", "bucks", "\\$", "دولار", "دولارات"],
    "egp": ["egp", "pound", "pounds", "le", "l.e", "egyptian pound", "egyptian pounds", "جنيه", "جنية", "جنيهات"],
    "eur": ["eur", "euro", "euros", "€", "يورو"],
    "gbp": ["gbp", "sterling", "british pound", "british pounds", "£", "استرليني", "إسترليني"],
    "sar": ["sar", "riyal", "riyals", "saudi riyal", "ريال", "ريالات"],
    "aed": ["aed", "dirham", "dirhams", "درهم", "دراهم"],
    "kwd": ["kwd", "kuwaiti dinar", "dinar", "دينار"],
    "qar": ["qar", "qatari riyal"],
    "try": ["try", "lira", "turkish lira", "ليرة"],
    "cny": ["cny", "yuan", "rmb"],
    "jpy": ["jpy", "yen"],
    "inr": ["inr", "rupee", "rupees"],
}
_rates = {"t": 0, "r": None}


def _which(word):
    w = (word or "").lower().strip(" .")
    for code, names in CUR.items():
        if w in [n.replace("\\", "") for n in names]:
            return code
    return None


_CUR_RE = None


def _cur_re():
    global _CUR_RE
    if _CUR_RE is None:
        names = sorted({n for ns in CUR.values() for n in ns}, key=len, reverse=True)
        alt = "|".join(names)
        num = r"(\d[\d,]*(?:\.\d+)?)\s*(k|thousand|million|m|الف|ألف|مليون)?"
        _CUR_RE = re.compile(rf"{num}\s*({alt})\s*(?:in|to|into|=|as|بال|ب|كام|كم)?\s*({alt})\b|"
                             rf"(?:كام|كم)\s+({alt})\s+(?:في|فى|ب)\s+{num}\s*({alt})", re.I)
    return _CUR_RE


def _rates_now():
    if _rates["r"] and time.time() - _rates["t"] < 3600:
        return _rates["r"]
    import httpx

    r = httpx.get("https://open.er-api.com/v6/latest/USD", timeout=8).json()
    rates = {k.lower(): float(v) for k, v in (r.get("rates") or {}).items()}
    if not rates:
        raise RuntimeError("no rates")
    _rates.update(t=time.time(), r=rates)
    return rates


def currency_job(text):
    """A fast-path job for '100 dollars in pounds', or None."""
    m = _cur_re().search(text or "")
    if not m:
        return None
    if m.group(1):
        amount, mult, a, b = m.group(1), m.group(2), m.group(3), m.group(4)
    else:
        b, amount, mult, a = m.group(5), m.group(6), m.group(7), m.group(8)
    src, dst = _which(a), _which(b)
    if not src or not dst or src == dst:
        return None
    val = float(amount.replace(",", ""))
    mult = (mult or "").lower()
    val *= 1000 if mult in ("k", "thousand", "الف", "ألف") else 1_000_000 if mult in ("m", "million", "مليون") else 1

    def job():
        rates = _rates_now()
        out = val / rates[src] * rates[dst]
        one = rates[dst] / rates[src]
        fmt = (lambda v: f"{v:,.2f}" if v < 100 else f"{v:,.0f}")
        return (f"{fmt(val)} {src.upper()} = {fmt(out)} {dst.upper()}  (1 {src.upper()} = {one:,.4g} {dst.upper()}, "
                "today's rate)")
    return job


# =============================================================== 108 usage
def usage_card(app):
    import tkinter as tk

    import usage
    import winutil
    from theme import C, FONT, FONT_B, FONT_S

    d = usage.today()
    tot = usage.totals() if hasattr(usage, "totals") else {}
    q, v, li = d.get("ai", 0), d.get("voice", 0), d.get("listen", 0)
    saved = q * 1.5 + li * 0.2  # rough: ~1.5 min saved per question, a little per spoken request
    k = winutil.dpi_scale()
    w = tk.Toplevel(app.root)
    w.title("Your Tin")
    w.attributes("-topmost", True)
    w.configure(bg=C["bg"])
    w.resizable(False, False)
    box = tk.Frame(w, bg=C["bg"], padx=int(20 * k), pady=int(14 * k))
    box.pack()
    tk.Label(box, text="Your Tin today", bg=C["bg"], fg=C["text"], font=("Segoe UI Semibold", 14)).pack(anchor="w")
    grid = tk.Frame(box, bg=C["bg"])
    grid.pack(anchor="w", pady=(10, 6))
    rows = [("Questions & jobs", q), ("Spoken answers", v), ("Times I listened", li),
            ("Time saved (rough)", f"{int(saved)} min")]
    if tot:
        rows += [("", ""), ("All time - questions", tot.get("ai", 0)), ("All time - days used", tot.get("days", 0))]
    for i, (a, b) in enumerate(rows):
        tk.Label(grid, text=a, bg=C["bg"], fg=C["muted"], font=FONT).grid(row=i, column=0, sticky="w", padx=(0, 24))
        tk.Label(grid, text=str(b), bg=C["bg"], fg=C["text"], font=FONT_B).grid(row=i, column=1, sticky="e")
    tk.Label(box, text="Free AI limits reset every day. If answers slow down, a backup AI takes over.", bg=C["bg"],
             fg=C["muted"], font=FONT_S, wraplength=int(300 * k), justify="left").pack(anchor="w", pady=(6, 8))
    b = tk.Label(box, text="Close", bg=C["accent"], fg=C["ink"], font=FONT_B, padx=14, pady=5, cursor="hand2")
    b.pack(anchor="e")
    b.bind("<Button-1>", lambda e: w.destroy())
    w.bind("<Escape>", lambda e: w.destroy())
    w.update_idletasks()
    x, y = winutil.cursor_pos()
    w.geometry(f"+{max(0, x - w.winfo_reqwidth() // 2)}+{max(0, y - w.winfo_reqheight() - 20)}")


def usage_cmd(app, text):
    if re.fullmatch(r"\W*(?:show|see|open)?\s*(?:me\s+)?(?:my |tin'?s |your )?(?:usage|stats|statistics)(?: page| today)?\W*|"
                    r"\W*how much (?:have i|did i) used? (?:tin|you)(?: today)?\W*", text, re.I):
        usage_card(app)
        return True
    return False


# =============================================================== 87 dictation
class Dictation:
    """Types everything you say, sentence by sentence, until you say "stop dictation" (or press Esc / talk key)."""
    STOP = re.compile(r"^\W*(stop|end|finish|exit|done with)( the)? dictation\W*$|^\W*(stop|that'?s all)\W*$|"
                      r"^\W*(خلاص|وقف)\W*$", re.I)

    def __init__(self, app):
        self.app = app
        self.on = False
        self.gen = 0

    def start(self):
        if self.on:
            return
        self.on = True
        self.gen += 1
        self.app.island.set_detail("Dictating")
        self.app.bubble.say("Dictation on - just talk; I'll type it where your cursor is. Say \"stop dictation\" "
                            "to finish.", 5)
        threading.Thread(target=self._loop, args=(self.gen,), daemon=True).start()

    def stop(self, say=True):
        if not self.on:
            return
        self.on = False
        self.gen += 1
        try:
            if self.app.recorder.recording:
                self.app.recorder.stop()
        except Exception:  # noqa: BLE001
            pass
        self.app.q.put(("state", "idle"))
        if say:
            self.app.q.put(("call", lambda: self.app.bubble.say("Dictation off.", 2)))

    def _loop(self, gen):
        import voice

        rec = self.app.recorder
        while self.on and gen == self.gen:
            try:
                rec.start()
            except Exception:  # noqa: BLE001
                self.app.q.put(("error", "I couldn't open the microphone for dictation."))
                self.stop(False)
                return
            self.app.q.put(("state", "listening"))
            t0 = time.time()
            noise, talked, quiet_since = [], False, None
            while self.on and gen == self.gen:  # wait for a sentence and the pause after it
                lv = float(getattr(rec, "level", 0.0))
                el = time.time() - t0
                if el < 0.4:
                    noise.append(lv)
                else:
                    floor = sorted(noise)[len(noise) // 2] if noise else 0.02
                    if lv >= max(0.10, floor * 3):
                        talked, quiet_since = True, None
                    elif talked:
                        quiet_since = quiet_since or time.time()
                        if time.time() - quiet_since > 0.8:
                            break
                    if el > 30:  # a long monologue: send what we have
                        break
                    if not talked and el > 60:
                        t0, noise = time.time(), []  # nothing said for a minute - keep waiting quietly
                time.sleep(0.05)
            if not (self.on and gen == self.gen):
                return
            pcm = rec.stop()
            if not talked:
                continue
            threading.Thread(target=self._type, args=(pcm, gen), daemon=True).start()

    def _type(self, pcm, gen):
        import actions
        import voice

        s = self.app.settings
        try:
            text = voice.transcribe(voice.trim_silence(pcm) or pcm, s["voice_lang"],
                                    s.key_for("gemini") if s["stt_engine"] == "gemini" else None,
                                    [s.model_for("gemini"), "gemini-3.8-flash", "gemini-3.5-flash"],
                                    groq_key=s.key_for("groq") or None)
        except Exception:  # noqa: BLE001
            return
        text = (text or "").strip()
        if not text or gen != self.gen:
            return
        if self.STOP.search(text):
            self.stop()
            return
        try:
            actions.type_text(text + " ")
        except Exception as e:  # noqa: BLE001
            self.app.q.put(("error", f"Couldn't type: {e}"))


_DICT_ON = re.compile(r"^\W*(?:start|begin|turn on)\s+(?:the\s+)?dictation\b|^\W*dictation (?:mode )?on\b|"
                      r"^\W*(?:ابدأ|ابدا) (?:ال)?(?:إملاء|املاء)", re.I)
