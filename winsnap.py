"""Arrange windows by voice: "put Chrome left and Word right", "make this full screen", "minimise Spotify".

parse(text) -> a job (a function that does it and returns what Tin says), or None when it isn't a window request.
"""
import re

SIDES = {"left": "left", "right": "right", "top": "top", "bottom": "bottom", "يمين": "right", "شمال": "left",
         "يسار": "left", "فوق": "top", "تحت": "bottom"}
THIS = {"this", "it", "that", "this window", "the window", "current window", "ده", "دي", "النافذة"}
APP_WORDS = {"chrome": "chrome", "google chrome": "chrome", "edge": "edge", "firefox": "firefox", "word": "word",
             "excel": "excel", "powerpoint": "powerpoint", "outlook": "outlook", "spotify": "spotify",
             "explorer": "file explorer", "file explorer": "file explorer", "files": "file explorer",
             "notepad": "notepad", "teams": "teams", "whatsapp": "whatsapp", "vs code": "visual studio code",
             "vscode": "visual studio code", "code": "visual studio code", "youtube": "youtube", "discord": "discord",
             "steam": "steam", "calculator": "calculator", "settings": "settings"}

_PAIR = re.compile(r"^(?:put|move|snap|place|send|حط)\s+(.+?)\s+(?:on\s+|to\s+)?(?:the\s+)?(left|right|top|bottom|يمين|شمال|يسار)"
                   r"(?:\s+side)?(?:\s*(?:,|and|&|و)\s*(.+?)\s+(?:on\s+|to\s+)?(?:the\s+)?(left|right|top|bottom|يمين|شمال|يسار)"
                   r"(?:\s+side)?)?$", re.I)
_SIDE_BY_SIDE = re.compile(r"^(?:put\s+|show\s+)?(.+?)\s+and\s+(.+?)\s+side by side$", re.I)
_FULL = re.compile(r"^(?:make|put)\s+(.+?)\s+(?:full ?screen|bigger|big|maximi[sz]ed)$|^maximi[sz]e\s+(.+)$", re.I)
_MIN = re.compile(r"^(?:minimi[sz]e|hide)\s+(.+)$", re.I)
_RESTORE = re.compile(r"^(?:restore|unmaximi[sz]e|make\s+(.+?)\s+(?:normal|smaller))(?:\s+(.+))?$", re.I)


def _win_api():
    import pygetwindow as gw

    return gw


def _work_area():
    import ctypes
    from ctypes import wintypes

    r = wintypes.RECT()
    ctypes.windll.user32.SystemParametersInfoW(48, 0, ctypes.byref(r), 0)  # SPI_GETWORKAREA (no taskbar)
    return r.left, r.top, r.right, r.bottom


def _find(name):
    """The window you mean: 'this' = the one in front; otherwise the first whose title contains the name."""
    gw = _win_api()
    name = (name or "").strip().lower()
    if name in THIS or not name:
        w = gw.getActiveWindow()
        return w if w and w.title.strip() else None
    want = APP_WORDS.get(name, name)
    wins = [w for w in gw.getAllWindows() if w.title.strip() and w.width > 80 and w.height > 60
            and w.title not in ("Tin", "Tin settings", "Tin Whiteboard")]
    for w in wins:
        t = w.title.lower()
        if want in t or name in t:
            return w
    return None


def _place(w, side):
    l, t, r, b = _work_area()
    W, H = r - l, b - t
    try:
        if w.isMinimized or w.isMaximized:
            w.restore()
    except Exception:  # noqa: BLE001
        pass
    box = {"left": (l, t, W // 2, H), "right": (l + W // 2, t, W - W // 2, H),
           "top": (l, t, W, H // 2), "bottom": (l, t + H // 2, W, H - H // 2)}[side]
    w.moveTo(box[0], box[1])
    w.resizeTo(box[2], box[3])


def _name(w):
    t = w.title.split(" - ")[-1].strip() or w.title
    return t[:30]


def parse(text):
    t = re.sub(r"[.!?]+$", "", (text or "").strip().lower())
    t = re.sub(r"^(?:please|can you|could you|tin,?)\s+", "", t)

    m = _SIDE_BY_SIDE.match(t)
    if m:
        pairs = [(m.group(1), "left"), (m.group(2), "right")]
    else:
        m = _PAIR.match(t)
        pairs = []
        if m:
            pairs.append((m.group(1), SIDES[m.group(2)]))
            if m.group(3):
                pairs.append((m.group(3), SIDES[m.group(4)]))
            elif SIDES[m.group(2)] in ("left", "right") and " and " in m.group(1):
                a, b2 = m.group(1).split(" and ", 1)  # "put chrome and word side by side left" style
                pairs = [(a, "left"), (b2, "right")]
    if pairs:
        def job(pairs=pairs):
            done, missing = [], []
            for name, side in pairs:
                w = _find(name)
                if not w:
                    missing.append(name)
                    continue
                _place(w, side)
                done.append(f"{_name(w)} {side}")
            if missing and not done:
                return f"I couldn't find an open window for {', '.join(missing)}."
            msg = "Done: " + ", ".join(done) + "."
            return msg + (f" (I couldn't find {', '.join(missing)}.)" if missing else "")
        return job

    m = _FULL.match(t)
    if m:
        name = m.group(1) or m.group(2)

        def full(name=name):
            w = _find(name)
            if not w:
                return f"I couldn't find an open window for {name}."
            w.maximize()
            return f"{_name(w)} is full screen."
        return full

    m = _MIN.match(t)
    if m and (m.group(1) in THIS or m.group(1) in APP_WORDS or len(m.group(1).split()) <= 3):
        name = m.group(1)

        def mini(name=name):
            w = _find(name)
            if not w:
                return f"I couldn't find an open window for {name}."
            w.minimize()
            return f"Minimised {_name(w)}."
        return mini
    return None
