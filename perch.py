"""Tin standing on an app: find an app's window (or its taskbar button when it isn't open) WITHOUT opening or
clicking anything, and keep track of where that window is while Tin stands on it."""
import ctypes
import os
import re

IS_WIN = os.name == "nt"

# what people say -> words in the window title / program name
APP_WORDS = {"chrome": ["chrome"], "google chrome": ["chrome"], "edge": ["edge", "msedge"], "firefox": ["firefox"],
             "word": ["word", "winword"], "excel": ["excel"], "powerpoint": ["powerpoint", "powerpnt"],
             "outlook": ["outlook"], "spotify": ["spotify"], "explorer": ["file explorer", "explorer"],
             "file explorer": ["file explorer", "explorer"], "files": ["file explorer", "explorer"],
             "notepad": ["notepad"], "teams": ["teams"], "whatsapp": ["whatsapp"], "discord": ["discord"],
             "vs code": ["visual studio code", "code"], "vscode": ["visual studio code", "code"],
             "code": ["visual studio code", "code"], "youtube": ["youtube"], "steam": ["steam"],
             "calculator": ["calculator", "calculatorapp"], "settings": ["settings", "systemsettings"],
             "كروم": ["chrome"], "جوجل كروم": ["chrome"], "اكسل": ["excel"], "إكسل": ["excel"], "ورد": ["word", "winword"],
             "اوتلوك": ["outlook"], "سبوتيفاي": ["spotify"], "واتساب": ["whatsapp"], "باوربوينت": ["powerpoint", "powerpnt"],
             "this": [], "this app": [], "this window": [], "here": [], "ده": [], "هنا": []}

_TIN_TITLES = ("Tin", "Tin settings", "Tin Whiteboard")

# "stand on chrome", "go sit on excel", "land on the word window", "اقف على كروم"
_STAND = re.compile(r"^\W*(?:tin[, ]+)?(?:please\s+|can you\s+|go\s+(?:and\s+)?)?"
                    r"(?:stand|sit|land|perch|hop|jump|climb|get|go stand|go sit)\s+(?:up\s+)?(?:on top of|onto|on)\s+"
                    r"(?:the\s+|my\s+)?(.+?)(?:\s+(?:window|app|icon))?\s*[.!?]*$|"
                    r"^\W*(?:اقف|اقعد|نط)\s+(?:على|فوق)\s+(.+?)\s*[.!?]*$", re.I)
_BACK = re.compile(r"^\W*(?:tin[, ]+)?(?:come back|come here|follow me|get off(?: it| that| there)?|get down|"
                   r"back to me|stop standing|ارجع|تعالى|انزل)\s*[.!?]*$", re.I)


def parse(text):
    """('stand', 'chrome') / ('back', None) / None."""
    t = (text or "").strip()
    if len(t) > 60:
        return None
    if _BACK.match(t):
        return ("back", None)
    m = _STAND.match(t)
    if m:
        name = (m.group(1) or m.group(2) or "").strip().lower()
        if name and len(name) <= 30:
            return ("stand", name)
    return None


def _u():
    return ctypes.windll.user32


def _pid(h):
    from ctypes import wintypes

    p = wintypes.DWORD()
    _u().GetWindowThreadProcessId(h, ctypes.byref(p))
    return p.value


def _title(h):
    n = _u().GetWindowTextLengthW(h)
    buf = ctypes.create_unicode_buffer(n + 1)
    _u().GetWindowTextW(h, buf, n + 1)
    return buf.value


def _exe(h):
    try:
        k = ctypes.windll.kernel32
        hp = k.OpenProcess(0x1000, False, _pid(h))  # PROCESS_QUERY_LIMITED_INFORMATION
        if not hp:
            return ""
        try:
            buf = ctypes.create_unicode_buffer(520)
            size = ctypes.c_ulong(520)
            if k.QueryFullProcessImageNameW(hp, 0, buf, ctypes.byref(size)):
                return os.path.basename(buf.value).lower().rsplit(".", 1)[0]
        finally:
            k.CloseHandle(hp)
    except Exception:  # noqa: BLE001
        pass
    return ""


def rect(h):
    """The window's VISIBLE edges (Windows 10/11 add invisible resize borders round GetWindowRect)."""
    from ctypes import wintypes

    r = wintypes.RECT()
    try:
        if ctypes.windll.dwmapi.DwmGetWindowAttribute(h, 9, ctypes.byref(r), ctypes.sizeof(r)) == 0 \
                and r.right > r.left:  # DWMWA_EXTENDED_FRAME_BOUNDS
            return (r.left, r.top, r.right, r.bottom)
    except Exception:  # noqa: BLE001
        pass
    if not _u().GetWindowRect(h, ctypes.byref(r)):
        return None
    return (r.left, r.top, r.right, r.bottom)


def alive(h):
    """Still there and on screen (not closed, not minimised)."""
    try:
        u = _u()
        return bool(u.IsWindow(h) and u.IsWindowVisible(h) and not u.IsIconic(h))
    except Exception:  # noqa: BLE001
        return False


def is_front(h):
    try:
        return _u().GetForegroundWindow() == h
    except Exception:  # noqa: BLE001
        return False


def front_app():
    """The app window you're using now (never one of Tin's own)."""
    if not IS_WIN:
        return None
    h = _u().GetForegroundWindow()
    if h and _pid(h) != os.getpid() and alive(h) and _title(h).strip() not in _TIN_TITLES:
        r = rect(h)
        if r and r[2] - r[0] > 200 and r[3] - r[1] > 120:
            return h
    return None


def find_window(name):
    """(hwnd, label) of the open app window you mean - nothing is opened or clicked."""
    if not IS_WIN:
        return None
    name = (name or "").strip().lower()
    want = APP_WORDS.get(name)
    if want == []:
        h = front_app()
        return (h, _title(h).split(" - ")[-1][:30]) if h else None
    words = want or [name]
    me = os.getpid()
    found = []
    WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

    def cb(h, _lp):
        try:
            if not alive(h) or _pid(h) == me:
                return True
            t = _title(h).strip()
            if not t or t in _TIN_TITLES:
                return True
            r = rect(h)
            if not r or r[2] - r[0] < 200 or r[3] - r[1] < 120:
                return True
            tl, ex = t.lower(), _exe(h)
            if any(w in tl or w == ex for w in words):
                found.append((h, t))
        except Exception:  # noqa: BLE001
            pass
        return True
    _u().EnumWindows(WNDENUMPROC(cb), 0)  # (top window first)
    if not found:
        return None
    h, t = found[0]
    return h, (t.split(" - ")[-1].strip() or t)[:30]


def taskbar_button(name):
    """The rect of the app's taskbar button (for apps that aren't open) - found by name, not clicked."""
    try:
        import screenfind
        import winutil

        w, hgt = winutil.screen_size()
        for hint in ((w // 2, hgt - 6), (w // 2, hgt - 20)):
            res = screenfind.find(name, hint)
            if res and res.get("how") in ("exact", "text"):
                r = screenfind.union(res["rects"])
                if r[1] > hgt * 0.8:  # really down on the taskbar
                    return r
    except Exception:  # noqa: BLE001
        pass
    return None
