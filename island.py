"""The Tin island at the top-centre of the screen - out of the way until it's needed.

Idle, it's only a thin line. While Tin is busy (or a timer runs, or it's waiting for your OK) it's a
small pill with the status and a softly pulsing light. Rest the pointer on it and it grows into a
panel with four buttons: Chat, Stop, Settings, Quit. The rules live in notch_fsm.py.
"""
import tkinter as tk

from PIL import Image, ImageDraw, ImageTk

import winutil

KEY = "#0A0C18"           # see-through colour (very dark navy, so smoothed edges blend in)
KEY_RGB = (10, 12, 24)
BG_TOP = (24, 34, 70)     # navy, to match the app icon
BG_BOT = (15, 22, 50)
EDGE = (52, 70, 130)
TEXT = "#EEF2FF"
SUB = "#8F9BC6"
STATUS = {
    "idle": ("Ready", "#4C8DFF"),
    "listening": ("Listening…", "#6E9BFF"),
    "thinking": ("Thinking…", "#8FA9FF"),
    "waiting": ("Needs your OK", "#E3B341"),
    "acting": ("Working…", "#E3B341"),
    "speaking": ("Speaking…", "#7FA2FF"),
    "error": ("Problem", "#E5484D"),
    "handsoff": ("Hands-off", "#E3B341"),
    "recording": ("Recording", "#E5484D"),
    "drawing": ("Drawing…", "#7FA2FF"),
}
BUSY = {"listening", "thinking", "acting", "speaking", "waiting", "drawing"}
# (label, action, Segoe icon glyph)
# Kept to the essentials; the rest (whiteboard, record, explain/translate/summary...) is in the tray
# menu, the shortcuts, or just ask Tin.
BUTTONS = [("Chat", "chat", "\uE8BD"), ("Explain", "explain", "\uE7B3"), ("Pen", "pen", "\uE76D"), ("Stop", "stop", "\uE71A"), ("Settings", "settings", "\uE713"),
           ("Quit", "quit", "\uE7E8")]


def _hex(rgb):
    return "#%02x%02x%02x" % tuple(int(max(0, min(255, c))) for c in rgb)


def _rgb(h):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def _mix(a, b, t):
    return tuple(a[i] + (b[i] - a[i]) * t for i in range(3))


class Island:
    def __init__(self, root, actions):
        """actions: dict name -> callable for 'chat', 'board', 'hands', 'clear', 'stop', 'settings'."""
        global BG_TOP, BG_BOT, EDGE
        try:  # the bar takes the theme's colours
            import theme as _th

            BG_TOP, BG_BOT, EDGE = _th.PANELS.get(_th.CURRENT, (BG_TOP, BG_BOT, EDGE))
        except Exception:
            pass
        self.root = root
        self.actions = actions
        self.k = k = winutil.dpi_scale()
        global TEXT, SUB
        self.quiet = False
        try:
            import theme as _th2
            from theme import C

            STATUS["idle"] = ("Ready", C["accent2"])
            if _th2.CURRENT in getattr(_th2, "QUIET_STATUS", ()):
                # clean look: white/grey, one accent colour only where it means something
                self.quiet = True
                TEXT, SUB = "#F5F5F7", "#8E8E93"
                STATUS.update({"idle": ("Ready", "#8E8E93"), "listening": ("Listening", "#FFFFFF"),
                               "thinking": ("Thinking", C["accent"]), "acting": ("Working", C["accent"]),
                               "speaking": ("Speaking", "#FFFFFF"), "drawing": ("Drawing", C["accent"]),
                               "waiting": ("Needs your OK", "#FFB340"), "error": ("Problem", "#FF453A"),
                               "handsoff": ("Hands-off", "#FFB340"), "recording": ("Recording", "#FF453A")})
        except Exception:
            pass
        self.small = (int(112 * k), int(20 * k))
        self.big = (int(300 * k), int(76 * k))
        self.line = (int(56 * k), max(3, int(4 * k)))  # what's left on screen when idle
        import time as _t

        from notch_fsm import NotchFSM

        self.fsm = NotchFSM(_t.time())
        self.state = "idle"
        self.hands_on = False
        self.recording = False
        self.expanded = False
        self.cur = list(self.small)       # animated size
        self.target = self.small
        self.detail = ""
        self._text_end = None
        self.stealth = False
        self.busy_since = 0.0
        self._last_sec = -1
        self._leave_ticks = 0
        self._hover_btn = None
        self._phase = 0.0
        self._bg_cache = {}
        self.visible = True
        try:
            fams = set(root.tk.splitlist(root.tk.call("font", "families")))
        except Exception:
            fams = set()
        self.icon_font = next((f for f in ("Segoe Fluent Icons", "Segoe MDL2 Assets") if f in fams), None)

        w = self.win = tk.Toplevel(root)
        w.overrideredirect(True)
        w.attributes("-topmost", True)
        w.configure(bg=KEY)
        try:
            w.attributes("-transparentcolor", KEY)
        except tk.TclError:
            pass
        self.cv = tk.Canvas(w, bg=KEY, highlightthickness=0, bd=0)
        self.cv.pack()
        self.cv.bind("<Motion>", self._motion)
        self.cv.bind("<Leave>", lambda e: self._set_hover(None))
        self.cv.bind("<ButtonPress-1>", self._press)
        self.cv.bind("<B1-Motion>", self._drag)
        self.cv.bind("<ButtonRelease-1>", self._release)
        self.cv.bind("<Double-Button-1>", self._double)
        self.cv.bind("<ButtonRelease-3>", self._right)  # right-click = paste a copied PDF / picture to solve
        self._place()
        w.update_idletasks()
        winutil.make_no_activate(w)
        winutil.exclude_from_capture(w)
        winutil.set_click_through(w, True)   # while collapsed, clicks (e.g. on browser tabs) pass straight through
        self._dwell = 0
        self._draw()
        self._tick()

    # ----- public -----
    def set_state(self, state):
        if state != self.state:
            import time as _t

            if state in BUSY and self.state not in BUSY:
                self.busy_since = _t.time()
            if state == "idle":
                self.detail = ""
            self.state = state
            self._draw()

    # ----- captions: the words Tin heard, and the words it's saying (karaoke style) -----
    CAPTION_CHARS = 46

    def caption_heard(self, text, secs=4.0):
        """Show what you said, in quotes, while Tin works on it."""
        import time as _t

        t = " ".join((text or "").split())
        if not t:
            return
        self._cap = {"kind": "heard", "text": t, "until": _t.time() + secs}
        self._draw()

    def caption_live(self, text):
        """Your words appearing WHILE you talk (replaced as more is heard)."""
        import time as _t

        t = " ".join((text or "").split())
        if t:
            self._cap = {"kind": "live", "text": t, "until": _t.time() + 6}
            self._draw()

    def caption_speak(self, text, secs, words=None, start=None):
        """Show Tin's answer word by word as it's spoken. words: [(start_seconds, word)] if the voice gave them;
        start: the moment the sound really began (so each word appears exactly when it's said)."""
        import re
        import time as _t

        t = " ".join(re.sub(r"[*_`#>]+", "", text or "").split())  # (no markdown symbols)
        if not t:
            return
        secs = max(0.8, float(secs or 0))
        t0 = start if start and abs(_t.time() - start) < 5 else _t.time()
        self._cap = {"kind": "speak", "text": t, "start": t0, "secs": secs, "words": words or None,
                     "until": t0 + secs + 1.2}
        self._cap_job_fast = True
        self._draw()

    def caption_clear(self):
        if getattr(self, "_cap", None):
            self._cap = None
            self._draw()

    def _caption(self):
        """The caption to show now, or None."""
        import time as _t

        cap = getattr(self, "_cap", None)
        if not cap:
            return None
        now = _t.time()
        if now > cap["until"] and cap["kind"] == "speak" and callable(cap.get("words")):
            ws = cap["words"]() or []
            if ws and cap["start"] + ws[-1][0] + 1.2 > now:  # still talking (longer than guessed)
                cap["until"] = cap["start"] + ws[-1][0] + 1.6
        if now > cap["until"]:
            self._cap = None
            return None
        n = self.CAPTION_CHARS
        if cap["kind"] in ("heard", "live"):
            t = cap["text"]
            return "\u201c" + (t if len(t) <= n - 2 else "…" + t[-(n - 3):]) + "\u201d"
        el = now - cap["start"]
        words = cap["words"]() if callable(cap["words"]) else cap["words"]  # (can grow while Tin talks)
        if words:
            said = " ".join(w for st, w in words if st <= el)
        else:  # no timings: reveal in proportion to the time (by letters, which follows speech well)
            cut = int(len(cap["text"]) * min(1.0, el / cap["secs"]))
            said = cap["text"][:cut]
            if cut < len(cap["text"]) and " " in said:
                said = said[:said.rfind(" ")]
        said = said.strip()
        if not said:
            return "…"
        return said if len(said) <= n else "…" + said[-(n - 1):].lstrip()

    def set_detail(self, text):
        """What Tin is doing right now (shown in the pill while busy)."""
        self.detail = (text or "").replace("→", "").strip()[:38]
        self._draw()

    def _pill_text(self):
        import time as _t

        state, (text, col) = self._status()
        cap = self._caption()
        if cap and (state != "listening" or self._cap["kind"] == "live"):
            return cap, TEXT if self._cap["kind"] in ("speak", "live") else ("#C7C7CC" if self.quiet else "#BFD0FF")
        if state == "listening":
            return "Listening" + "." * (1 + int(_t.time() * 2) % 3), col
        if state in ("thinking", "acting", "waiting", "drawing"):
            secs = int(_t.time() - getattr(self, "busy_since", _t.time()))
            base = self.detail or text.rstrip("…")
            tail = f" · {secs}s" if secs >= 1 else ""
            return f"{base}{tail}", col
        try:
            meet = (self.actions.get("meeting") or (lambda: None))()
        except Exception:
            meet = None
        if meet and state in ("idle", "speaking"):  # 📅 a meeting / 🕌 a prayer in the next 5 minutes
            secs, title = meet[0], meet[1]
            icon = meet[2] if len(meet) > 2 else "📅"
            if secs <= 0:
                return f"{icon} {title[:22]} · now", "#FF8A5B"
            m, sec = divmod(int(secs), 60)
            return f"{icon} {title[:22]} · {m}:{sec:02d}", "#7CC4FF"
        left = None
        try:
            left = (self.actions.get("timer_left") or (lambda: None))()
        except Exception:
            left = None
        if left is not None and state in ("idle", "speaking"):
            m, sec = divmod(int(left), 60)
            h, m = divmod(m, 60)
            return (f"⏱ {h}:{m:02d}:{sec:02d}" if h else f"⏱ {m}:{sec:02d}"), "#E3B341"
        return text, col

    def _small_size(self):
        if getattr(self, "stealth", False):
            d = int(20 * self.k)
            return (d, d)
        text, _c = self._pill_text()
        w = 112 if len(text) <= 13 else min(320 if getattr(self, "_cap", None) else 260, 60 + len(text) * 5.4)
        if self.state == "listening":
            w = max(w, 150)
        if w > 112:
            w = min(320, -(-w // 24) * 24)  # in steps of 24: the pill doesn't wobble with every letter
        sticky = bool(getattr(self, "_cap", None)) or self.state in BUSY
        if sticky:  # while words keep changing, only grow - shrink once it's over
            w = max(w, getattr(self, "_sticky_w", 0))
            self._sticky_w = w
        else:
            self._sticky_w = 0
        return (int(w * self.k), self.small[1])

    def set_stealth(self, on):
        """School mode: the island becomes a tiny dot in the corner that you click to open."""
        self.stealth = bool(on)
        self.expanded = False
        self.cur = list(self._small_size())
        self.target = self._small_size()
        self._place()
        self._draw()

    def set_recording(self, on):
        self.recording = bool(on)
        self._draw()

    def set_hands_off(self, on):
        self.hands_on = bool(on)
        self._draw()

    def reposition(self):
        self._place()

    def show(self, visible):
        self.visible = visible
        (self.win.deiconify if visible else self.win.withdraw)()

    # ----- drawing -----
    def _place(self):
        sw, sh = winutil.screen_size()
        w, h = int(self.cur[0]), int(self.cur[1])
        if getattr(self, "stealth", False):
            m = int(14 * self.k)
            self.x, self.y = sw - w - m, sh - h - m  # bottom-right corner
            self.win.geometry(f"{w}x{h}+{self.x}+{self.y}")
            self.cv.config(width=w, height=h)
            return
        pos = "center"
        try:
            pos = (self.actions.get("pos") or (lambda: "center"))()
        except Exception:
            pass
        xy = None
        try:
            xy = (self.actions.get("xy") or (lambda: None))()
        except Exception:
            xy = None
        if xy and pos == "custom":  # where you dragged it (kept centred on that spot as it grows)
            self.x, self.y = int(xy[0] - w / 2), int(xy[1])
            self._set_geo(w, h)
            return
        if pos == "right":
            self.x = max(0, sw - w - int(190 * self.k))   # leaves the window buttons clear
        elif pos == "left":
            self.x = int(190 * self.k)
        else:
            self.x = (sw - w) // 2
        self.y = int(1 * self.k)
        self._set_geo(w, h)

    def _set_geo(self, w, h):
        """While it opens/closes, the window stays at its full size (resizing a see-through window every frame is
        what made it jerky) and the panel is drawn inside it; afterwards it's trimmed to the panel."""
        if getattr(self, "_animating", False):
            ww = max(self.big[0], int(330 * self.k), w)
            wh = max(self.big[1], h)
            wx = int(self.x + w / 2 - ww / 2)
            old = getattr(self, "_geo", None)
            if old and old[0] == ww and abs(old[2] - wx) <= 1 and old[3] == self.y:
                wx = old[2]  # (no 1-pixel wobble from rounding)
            ox = self.x - wx
            geo = (ww, wh, wx, self.y)
            if geo != getattr(self, "_geo", None):
                self._geo = geo
                self.win.geometry(f"{ww}x{wh}+{wx}+{self.y}")
                self.cv.config(width=ww, height=wh)
            self.cv.config(scrollregion=(-ox, 0, ww - ox, wh))
        else:
            geo = (w, h, self.x, self.y)
            if geo != getattr(self, "_geo", None):
                self._geo = geo
                self.win.geometry(f"{w}x{h}+{self.x}+{self.y}")
                self.cv.config(width=w, height=h)
            self.cv.config(scrollregion=(0, 0, w, h))
        self.cv.xview_moveto(0)
        self.cv.yview_moveto(0)

    def _bg(self, w, h):
        """Smooth, anti-aliased rounded panel with a soft gradient and a thin bright edge."""
        w, h = max(4, w - w % 2), max(4, h - h % 2)  # (even sizes: half as many pictures to make)
        key = (w, h)
        img = self._bg_cache.get(key)
        if img is not None:
            return img
        ss = 3  # (drawn 3x and shrunk: smooth corners, still quick while the island grows)
        W, H = w * ss, h * ss
        r = int(min(17 * self.k, h / 2) * ss)
        mask = Image.new("L", (W, H), 0)
        ImageDraw.Draw(mask).rounded_rectangle([0, 0, W - 1, H - 1], r, fill=255)
        grad = Image.new("RGB", (1, 2))
        grad.putpixel((0, 0), tuple(int(c) for c in BG_TOP))
        grad.putpixel((0, 1), tuple(int(c) for c in BG_BOT))
        grad = grad.resize((W, H), Image.BILINEAR)
        edge = Image.new("RGB", (W, H), EDGE)
        inner = Image.new("L", (W, H), 0)
        ImageDraw.Draw(inner).rounded_rectangle([ss, ss, W - 1 - ss, H - 1 - ss], max(1, r - ss), fill=255)
        panel = Image.composite(grad, edge, inner)
        if h > 10 * self.k:  # a soft highlight along the top inside edge (a little glassy)
            hi = Image.new("L", (W, H), 0)
            ImageDraw.Draw(hi).rounded_rectangle([ss * 2, ss * 2, W - 1 - ss * 2, H - 1 - ss * 2], max(1, r - ss * 2),
                                                 outline=70, width=ss)
            fade = Image.linear_gradient("L").resize((W, H)).point(lambda v: max(0, 255 - v * 3))
            from PIL import ImageChops

            hi = ImageChops.multiply(hi, fade)
            panel = Image.composite(Image.new("RGB", (W, H), (255, 255, 255)), panel, hi)
        out = Image.composite(panel, Image.new("RGB", (W, H), KEY_RGB), mask).resize((w, h), Image.LANCZOS)
        img = ImageTk.PhotoImage(out)
        if len(self._bg_cache) > 400:
            self._bg_cache.clear()
        self._bg_cache[key] = img
        return img

    def _status(self):
        state = self.state
        if self.state == "idle" and self.recording:
            state = "recording"
        elif self.state == "idle" and self.hands_on:
            state = "handsoff"
        return state, STATUS.get(state, STATUS["idle"])

    def _draw(self):
        cv, k = self.cv, self.k
        try:
            cv.delete("all")
        except tk.TclError:
            return  # (Tin is closing)
        if getattr(self, "stealth", False) and not self.expanded:
            w, h = int(self.cur[0]), int(self.cur[1])
            _state, (_t, col) = self._status()
            cv.create_image(w / 2, h / 2, image=self._disc(w / 2 - 1, _hex(BG_BOT)), anchor="center")
            cv.create_image(w / 2, h / 2, image=self._disc(w / 2 - 1, col, 1.6 * k), anchor="center")
            if self.state in BUSY:
                cv.create_image(w / 2, h / 2, image=self._disc(3 * k, col), anchor="center")
            return
        w, h = int(self.cur[0]), int(self.cur[1])
        if self.fsm.state == "hidden" and h <= self.line[1] + 2:
            cv.create_image(0, 0, image=self._img(("line", w, h, _hex(EDGE)), w, h, lambda d, ss, W, H:
                            d.rounded_rectangle([0, 0, W - 1, H - 1], H // 2, fill=_hex(EDGE))), anchor="nw")
            return
        cv.create_image(0, 0, image=self._bg(w, h), anchor="nw")
        state, (text, col) = self._status()
        cy = int(10 * k)
        dx = int(12 * k)
        cv.create_image(dx, cy, image=self._disc(3 * k, col, 1.0), anchor="center", tags=("glow",), state="hidden")
        cv.create_image(dx, cy, image=self._disc(3 * k, col), anchor="center", tags=("dot",))
        cv.create_text(22 * k, cy, text="Tin", fill=TEXT, font=("Segoe UI Variable Display Semibold", 8), anchor="w")
        text, col2 = self._pill_text()
        tid = cv.create_text(42 * k, cy, text=text, fill=col2, font=("Segoe UI Variable Text", 7), anchor="w",
                             tags=("stxt",))
        try:
            self._text_end = cv.bbox(tid)[2]
        except Exception:
            self._text_end = None
        self._pulse()
        if self.state in ("thinking", "acting", "drawing"):
            self._think()
        # contents of the open panel appear as it grows (they're simply cut off while it's small)
        if w < self.big[0] * 0.55:
            return
        right = None
        self._cancel_box = None
        try:
            left = (self.actions.get("timer_left") or (lambda: None))()
        except Exception:
            left = None
        if left is not None:
            t = cv.create_text(w - 16 * k, cy, text="✕ cancel timer", fill="#F07A7E", font=("Segoe UI Semibold", 7),
                               anchor="e")
            self._cancel_box = cv.bbox(t)
            right = None
        if right:
            cv.create_text(w - 16 * k, cy, text=right, fill=SUB, font=("Segoe UI", 7), anchor="e")
        n = len(BUTTONS)
        gap, x0, y0, y1 = 5 * k, 8 * k, 24 * k, self.big[1] - 8 * k
        bw = (self.big[0] - 2 * x0 - gap * (n - 1)) / n
        x0 += (w - self.big[0]) / 2  # stays centred while animating
        self._btn_boxes = []
        for i, (label, name, glyph) in enumerate(BUTTONS):
            x = x0 + i * (bw + gap)
            box = (x, y0, x + bw, y1)
            self._btn_boxes.append((box, name))
            hover = self._hover_btn == name
            on = (name == "hands" and self.hands_on) or (name == "record" and self.recording)
            armed = name == "quit" and __import__("time").time() - getattr(self, "_quit_armed", 0) <= 3.0
            if armed:  # "click again to quit"
                fill, fg = "#B4282E", "#FFFFFF"
                label, glyph = "Sure?", "\uE7E8"
            elif name == "stop":
                fill, fg = (("#3A1E21" if hover else "#24181A"), "#F07A7E") if not self.quiet else \
                    (("#3A2422" if hover else "#1C1C1E"), "#FF6961")
            else:
                if self.quiet:
                    fill = "#2C2C2E" if hover else ("#3A3A3C" if on else "#1C1C1E")
                    fg = TEXT
                else:
                    fill = "#2A3A72" if hover else ("#2D4FB0" if on else "#1C2753")
                    fg = "#8FB0FF" if on else TEXT
            edge = _hex(_mix(_rgb(fill), (255, 255, 255), 0.10 if not hover else 0.18))
            cv.create_image(box[0], box[1], image=self._rr(box[2] - box[0], box[3] - box[1], 9 * k, fill, edge),
                            anchor="nw")
            mid = (box[0] + box[2]) / 2
            if self.icon_font:
                cv.create_text(mid, y0 + (y1 - y0) * 0.38, text=glyph, fill=fg, font=(self.icon_font, 11))
                cv.create_text(mid, y0 + (y1 - y0) * 0.76, text=label + (" ✓" if on else ""), fill=fg,
                               font=("Segoe UI Variable Text Semibold", 7))
            else:
                cv.create_text(mid, (y0 + y1) / 2, text=label + (" ✓" if on else ""), fill=fg,
                               font=("Segoe UI Semibold", 9))

    # ----- smooth (anti-aliased) shapes: drawn 4x bigger with PIL, shrunk, cached - Tk's own are jagged -----
    def _img(self, key, w, h, paint):
        c = self.__dict__.setdefault("_aa_cache", {})
        im = c.get(key)
        if im is None:
            ss = 4
            w, h = max(1, int(round(w))), max(1, int(round(h)))
            big = Image.new("RGBA", (w * ss, h * ss), (0, 0, 0, 0))
            paint(ImageDraw.Draw(big), ss, w * ss, h * ss)
            im = ImageTk.PhotoImage(big.resize((w, h), Image.LANCZOS))
            if len(c) > 500:
                c.clear()
            c[key] = im
        return im

    def _rr(self, w, h, r, fill, edge=None):
        """A smooth rounded rectangle (optionally with a 1px lighter top edge for a soft 3D feel)."""
        def paint(d, ss, W, H):
            d.rounded_rectangle([0, 0, W - 1, H - 1], int(r * ss), fill=fill)
            if edge:
                d.rounded_rectangle([0, 0, W - 1, H - 1], int(r * ss), outline=edge, width=ss)
        return self._img(("rr", int(w), int(h), int(r), fill, edge), w, h, paint)

    def _disc(self, r, fill, ring=0.0):
        """A smooth dot (or a ring of width 'ring') of radius r; place it with anchor='center'."""
        r = round(r * 2) / 2
        d_ = 2 * r + 2

        def paint(d, ss, W, H):
            box = [ss, ss, W - 1 - ss, H - 1 - ss]
            if ring:
                d.ellipse(box, outline=fill, width=max(1, int(ring * ss)))
            else:
                d.ellipse(box, fill=fill)
        return self._img(("c", r, fill, round(ring, 1)), d_, d_, paint)

    def _bar(self, w, h, fill):
        """A smooth capsule (sound bars, the idle line)."""
        h = max(w, round(h * 2) / 2)
        return self._img(("bar", round(w, 1), h, fill), w, h,
                         lambda d, ss, W, H: d.rounded_rectangle([0, 0, W - 1, H - 1], W // 2, fill=fill))

    @staticmethod
    def _q(t, n=8):
        return round(max(0.0, min(1.0, t)) * n) / n  # (few colour steps = few cached pictures)

    @staticmethod
    def _round(cv, x0, y0, x1, y1, r, fill):
        cv.create_rectangle(x0 + r, y0, x1 - r, y1, fill=fill, outline=fill)
        cv.create_rectangle(x0, y0 + r, x1, y1 - r, fill=fill, outline=fill)
        for cx, cy in ((x0, y0), (x1 - 2 * r, y0), (x0, y1 - 2 * r), (x1 - 2 * r, y1 - 2 * r)):
            cv.create_oval(cx, cy, cx + 2 * r, cy + 2 * r, fill=fill, outline=fill)

    def _pulse(self):
        """Breathing light while Tin is busy; calm steady dot when ready."""
        import math

        state, (_t, col) = self._status()
        k, cv = self.k, self.cv
        dx, cy = 12 * k, 10 * k
        if state in BUSY:
            t = self._q((math.sin(self._phase) + 1) / 2)
            r = (3 + 3 * t) * k
            ring = _hex(_mix(_rgb(col), BG_TOP, 0.25 + 0.6 * t))
            cv.itemconfig("glow", image=self._disc(r, ring, 1.1 * k), state="normal")
            cv.itemconfig("dot", image=self._disc(3 * k, _hex(_mix(_rgb(col), (255, 255, 255), 0.25 * (1 - t)))))
        else:
            cv.itemconfig("glow", state="hidden")

    # ----- hover / clicks -----
    def _motion(self, e):
        name = None
        for (x0, y0, x1, y1), n in getattr(self, "_btn_boxes", []):
            if x0 <= self.cv.canvasx(e.x) <= x1 and y0 <= self.cv.canvasy(e.y) <= y1:
                name = n
                break
        self._set_hover(name)

    def _set_hover(self, name):
        if name != self._hover_btn:
            self._hover_btn = name
            self.cv.config(cursor="hand2" if name else "")
            if self.expanded:
                self._draw()

    # ----- drag the island anywhere (grab its top strip), double-click it to talk -----
    def _press(self, e):
        self._drag_from = (e.x_root, e.y_root, self.x, self.y, e.y < 22 * self.k)
        self._dragged = False

    def _drag(self, e):
        d = getattr(self, "_drag_from", None)
        if not d or not d[4]:
            return
        dx, dy = e.x_root - d[0], e.y_root - d[1]
        if not self._dragged and abs(dx) + abs(dy) < 6:
            return
        self._dragged = True
        w = int(self.cur[0])
        self.x, self.y = d[2] + dx, max(0, d[3] + dy)
        self._geo = None  # (moved by hand)
        self.win.geometry(f"+{self.x}+{self.y}")
        self._custom = (self.x + w / 2, self.y)

    def _release(self, e):
        if getattr(self, "_dragged", False):
            self._dragged = False
            fn = self.actions.get("set_xy")
            if fn and getattr(self, "_custom", None):
                fn(self._custom)
            return
        if self.stealth and not self.expanded:
            self._set_expanded(True)
            return
        self._click_at(self.cv.canvasx(e.x), self.cv.canvasy(e.y))

    def _right(self, e):
        fn = self.actions.get("paste")
        if fn:
            try:
                fn()
            except Exception:  # noqa: BLE001
                pass

    def _double(self, e):
        if e.y < 22 * self.k:
            fn = self.actions.get("talk")
            if fn:
                fn()

    def _think(self):
        """Thinking: three dots bouncing in a wave, a little spark circling the light, and a soft shimmer
        running through the words."""
        import math
        import time as _t

        if self.state not in ("thinking", "acting", "drawing") or (getattr(self, "_cap", None) and self._caption()) \
                or (getattr(self, "stealth", False) and not self.expanded) or self.fsm.state == "hidden":
            self.cv.delete("think")
            return
        cv, k = self.cv, self.k
        cv.delete("think")
        _st, (_tx, col) = self._status()
        now = _t.time()
        cy = 10 * k
        x0 = (self._text_end or 100 * k) + 7 * k
        for i in range(3):  # bouncing dots
            ph = now * 7.5 - i * 0.75
            up = max(0.0, math.sin(ph)) * 2.6 * k
            br = 0.35 + 0.65 * max(0.0, math.sin(ph))
            c = _hex(_mix(_rgb(col), (255, 255, 255), 0.45 * self._q(br, 6)))
            x = x0 + i * 5 * k
            cv.create_image(x, cy - up, image=self._disc(1.6 * k, c), anchor="center", tags=("think",))
        dx = 12 * k  # a spark orbiting the status light
        a = now * 5.2
        for j, (lag, rr) in enumerate(((0, 1.4), (0.35, 1.0), (0.7, 0.7))):
            sx, sy = dx + math.cos(a - lag) * 6 * k, cy + math.sin(a - lag) * 6 * k
            c = _hex(_mix(_rgb(col), BG_TOP, 0.2 + 0.25 * j))
            cv.create_image(sx, sy, image=self._disc(rr * k, c), anchor="center", tags=("think",))
        sh = (math.sin(now * 3.0) + 1) / 2  # shimmer in the words
        try:
            cv.itemconfig("stxt", fill=_hex(_mix(_rgb(col), (255, 255, 255), 0.15 + 0.45 * sh)))
        except Exception:  # noqa: BLE001
            pass

    def _wave(self):
        """Little sound bars in the pill while you're talking."""
        import math
        import time as _t

        try:
            level = float((self.actions.get("mic_level") or (lambda: 0.0))())
        except Exception:
            level = 0.0
        cv, k = self.cv, self.k
        cv.delete("wave")
        cy = 10 * k
        x0 = (self._text_end or 100 * k) + 8 * k
        ph = _t.time() * 9
        for i in range(7):
            amp = (0.25 + 0.75 * level) * (0.45 + 0.55 * abs(math.sin(ph + i * 0.9)))
            hh = max(1.5, 7 * k * amp)
            x = x0 + i * 4 * k
            bw = max(2.0, 2.2 * k)
            cv.create_image(x, cy, image=self._bar(bw, 2 * hh, "#FFFFFF" if self.quiet else "#6E9BFF"),
                            anchor="center", tags=("wave",))

    def _click_at(self, x, y):
        cb = getattr(self, "_cancel_box", None)
        if cb and cb[0] - 4 <= x <= cb[2] + 4 and cb[1] - 4 <= y <= cb[3] + 4:
            fn = self.actions.get("cancel_timer")
            if fn:
                fn()
            self._draw()
            return
        import time as _t

        now = _t.time()
        if now - getattr(self, "_opened_at", 0) < 0.45:
            return  # it only just opened under the mouse: this click was meant for what's below (e.g. a tab)
        for (x0, y0, x1, y1), n in getattr(self, "_btn_boxes", []):
            if x0 <= x <= x1 and y0 <= y <= y1:
                if n == "quit" and now - getattr(self, "_quit_armed", 0) > 3.0:
                    self._quit_armed = now  # first click only asks "Quit?" - a second click within 3 s quits
                    self._draw()
                    self.root.after(3100, self._draw)
                    return
                fn = self.actions.get(n)
                if fn:
                    fn()
                try:
                    self._draw()
                except Exception:
                    pass
                return

    # ----- one timer: hover check + grow/shrink animation + pulse (about 60 fps while moving) -----
    def _tick(self):
        delay = 90
        try:
            if not self.win.winfo_exists():
                return  # (the island was closed/rebuilt: stop this timer)
        except Exception:  # noqa: BLE001
            return
        try:
            if self.visible:
                import time as _t

                mx, my = winutil.cursor_pos()
                w, h = int(self.cur[0]), int(self.cur[1])
                pad = int(6 * self.k)
                # the thin line is easy to reach: anywhere just below it, or pushing against the screen top
                below = int(10 * self.k) if self.fsm.state == "hidden" else pad
                inside = self.x - pad <= mx <= self.x + w + pad and self.y - pad <= my <= self.y + h + below
                if self.stealth:
                    if not inside and self.expanded:
                        self._leave_ticks += 1
                        if self._leave_ticks > 7:
                            self._set_expanded(False)
                    else:
                        self._leave_ticks = 0
                else:
                    before = self.fsm.state
                    now_state = self.fsm.update(_t.time(), inside, self._active())
                    if now_state != before:
                        if (now_state == "open") != self.expanded:
                            self._set_expanded(now_state == "open")
                        self._draw()
                # animate size
                if not self.expanded:
                    self.target = self.line if (self.fsm.state == "hidden" and not self.stealth) \
                        else self._small_size()
                tick3 = int(_t.time() * (14 if getattr(self, "_cap", None) else 3))  # captions move faster
                if tick3 != getattr(self, "_last_tick3", -1):
                    self._last_tick3 = tick3
                    if (self.state in BUSY or self.expanded or getattr(self, "_cap", None)
                            or self._pill_text()[0].startswith(("⏱", "📅", "🕌"))):
                        self._draw()
                tw, th = self.target
                if abs(self.cur[0] - tw) > 0.5 or abs(self.cur[1] - th) > 0.5:
                    now = _t.time()
                    if getattr(self, "_anim_to", None) != (tw, th):  # a new size to go to: start a fresh ease
                        self._anim_to = (tw, th)
                        self._anim_from = (self.cur[0], self.cur[1])
                        self._anim_t0 = now
                        self._animating = True  # (the window holds still; only the panel moves)
                    big_move = abs(tw - self._anim_from[0]) > 30 or abs(th - self._anim_from[1]) > 12
                    dur = 0.22 if big_move else 0.14
                    p = min(1.0, (now - self._anim_t0) / dur)
                    e = 1 - (1 - p) ** 3  # ease-out: quick start, gentle landing
                    fx, fy = self._anim_from
                    self.cur = [fx + (tw - fx) * e, fy + (th - fy) * e]
                    if p >= 1.0:
                        self.cur = [tw, th]
                        self._animating = False
                    self._place()
                    self._draw()
                    delay = 15
                elif getattr(self, "_animating", False):  # landed: trim the window to the panel again
                    self.cur = [tw, th]
                    self._animating = False
                    self._anim_to = None
                    self._place()
                    self._draw()
                elif self.state in BUSY:
                    self._phase += 0.35
                    self._pulse()
                    if self.state == "listening":
                        self._wave()
                    else:
                        self._think()
                    delay = 40
                elif self.expanded:
                    delay = 50
                if getattr(self, "_cap", None) and self._cap.get("kind") == "speak":
                    delay = min(delay, 35)  # captions: each word shows the moment it's said
        finally:
            self.root.after(delay, self._tick)

    def _active(self):
        """Busy, or something pinned that should stay in view (never folds to the thin line)."""
        if self.state in BUSY or self.recording or self.hands_on or getattr(self, "_cap", None):
            return True
        try:
            if (self.actions.get("meeting") or (lambda: None))():
                return True
        except Exception:
            pass
        try:
            return (self.actions.get("timer_left") or (lambda: None))() is not None
        except Exception:
            return False

    def _set_expanded(self, on):
        if on and not self.expanded:
            import time as _t

            self._opened_at = _t.time()
        self.expanded = on
        self._leave_ticks = 0
        self._dwell = 0
        try:
            winutil.set_click_through(self.win, not on)
        except Exception:
            pass
        self.target = self.big if on else self._small_size()
        if not on:
            self._hover_btn = None

