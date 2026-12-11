"""Screen capture and mouse/keyboard control."""
import base64
import io
import os
import time
import webbrowser

from PIL import Image, ImageDraw, ImageGrab

import winutil

try:
    import pyautogui

    pyautogui.FAILSAFE = True  # slam the mouse into the top-left corner to abort
    pyautogui.PAUSE = 0.05
except Exception:  # pragma: no cover - only missing on non-Windows test machines
    pyautogui = None

MAX_W = 1280  # screenshots are shrunk to this width before going to the AI

# Set while Tin itself is pressing keys, so the hotkey listener ignores them.
injecting = False


GRID = 1000  # the AI gives positions on a 0..1000 grid (0,0 = top-left, 1000,1000 = bottom-right)


class Shot:
    """A screenshot, plus how to turn the AI's 0..1000 grid positions into real screen pixels.

    Vision models are far more accurate with a fixed grid than with raw pixels (they resize the
    picture internally and lose track of its pixel size), so everything the AI says is on that grid.
    """

    def __init__(self, image: Image.Image, scale: float, screen=None, origin=(0, 0)):
        self.image = image
        self.scale = scale  # image_px = screen_px * scale
        self.screen = screen or (int(round(image.width / scale)), int(round(image.height / scale)))
        self.origin = origin  # top-left of the monitor this picture shows (multi-monitor)

    @property
    def size(self):
        return self.image.size

    def to_screen(self, gx, gy):
        """AI grid position -> real screen pixel (clamped to the screen)."""
        w, h = self.screen
        x = int(round(float(gx) / GRID * w))
        y = int(round(float(gy) / GRID * h))
        return self.origin[0] + max(0, min(w - 1, x)), self.origin[1] + max(0, min(h - 1, y))

    def len_to_screen(self, g):
        """A length on the grid (e.g. a circle radius, measured across the screen width) -> screen pixels."""
        return max(1, int(round(float(g) / GRID * self.screen[0])))

    def to_grid(self, sx, sy):
        w, h = self.screen
        sx, sy = sx - self.origin[0], sy - self.origin[1]
        return int(round(sx / float(w) * GRID)), int(round(sy / float(h) * GRID))

    def to_image(self, x, y):
        return int(round((x - self.origin[0]) * self.scale)), int(round((y - self.origin[1]) * self.scale))

    def b64_jpeg(self):
        buf = io.BytesIO()
        self.image.convert("RGB").save(buf, "JPEG", quality=84)  # (sharper text and icons for the AI)
        return base64.b64encode(buf.getvalue()).decode("ascii")


def _grid_overlay(img):
    """Faint labelled grid (every 100 units) so the AI can read positions off the picture."""
    w, h = img.size
    over = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(over)
    try:
        from PIL import ImageFont

        font = ImageFont.truetype("segoeui.ttf", max(10, w // 110))
    except Exception:
        font = None
    for i in range(1, 10):
        gx = int(w * i / 10.0)
        gy = int(h * i / 10.0)
        d.line([(gx, 0), (gx, h)], fill=(255, 40, 120, 70), width=1)
        d.line([(0, gy), (w, gy)], fill=(255, 40, 120, 70), width=1)
        label = str(i * 100)
        for pos in ((gx + 2, 1), (gx + 2, h - 14)):
            d.text(pos, label, fill=(255, 255, 255, 235), font=font, stroke_width=2, stroke_fill=(190, 0, 80, 255))
        for pos in ((1, gy + 1), (w - 28, gy + 1)):
            d.text(pos, label, fill=(255, 255, 255, 235), font=font, stroke_width=2, stroke_fill=(190, 0, 80, 255))
    return Image.alpha_composite(img.convert("RGBA"), over).convert("RGB")


def _grab_monitor():
    """Picture of the monitor the mouse is on, plus its top-left corner."""
    mx, my = winutil.cursor_pos()
    left, top, right, bottom = winutil.monitor_rect_at(mx, my)
    try:
        img = ImageGrab.grab(bbox=(left, top, right, bottom), all_screens=True)
    except Exception:
        img = ImageGrab.grab()
        left, top = 0, 0
    return img, (left, top)


def capture() -> Shot:
    img, origin = _grab_monitor()
    w, h = img.size
    scale = min(1.0, MAX_W / float(w))
    if scale < 1.0:
        img = img.resize((int(w * scale), int(h * scale)), Image.BILINEAR)
    img = _grid_overlay(img)
    shot = Shot(img, scale, screen=(w, h), origin=origin)
    try:  # which window (and tab - browsers put it in the title) this picture shows, so Tin notices if you switch
        fg = winutil.foreground_window()
        if winutil.window_pid(fg) == os.getpid():
            fg = 0  # one of Tin's own pop-ups is in front: unknown, don't guard this picture
        shot.fg, shot.fg_title = fg, (winutil.window_title(fg) if fg else "")
    except Exception:  # noqa: BLE001
        shot.fg, shot.fg_title = 0, ""
    # Mark where the user's mouse is, so "this" / "here" questions make sense.
    cx, cy = shot.to_image(*winutil.cursor_pos())
    shot.mouse_img = (cx, cy)
    d = ImageDraw.Draw(shot.image)
    r = 9
    d.ellipse([cx - r, cy - r, cx + r, cy + r], outline=(255, 0, 140), width=3)
    return shot


def sharp_crop(shot, w_px=1100, h_px=620):
    """When the screen picture had to be shrunk: the area round the mouse at FULL sharpness, with grid numbers
    (same 0-1000 grid), so small text, icons and menus are readable. Returns (image, (gx0, gy0, gx1, gy1)) or None."""
    if shot.scale >= 0.85:
        return None
    W, H = shot.screen
    ox, oy = shot.origin
    mx, my = winutil.cursor_pos()
    w_px, h_px = min(w_px, W), min(h_px, H)
    left = int(max(ox, min(mx - w_px // 2, ox + W - w_px)))
    top = int(max(oy, min(my - h_px // 2, oy + H - h_px)))
    try:
        crop = ImageGrab.grab(bbox=(left, top, left + w_px, top + h_px), all_screens=True).convert("RGB")
    except Exception:
        return None
    g = lambda px, base, size: (px - base) / float(size) * 1000.0  # noqa: E731
    gx0, gy0 = g(left, ox, W), g(top, oy, H)
    gx1, gy1 = g(left + w_px, ox, W), g(top + h_px, oy, H)
    d = ImageDraw.Draw(crop, "RGBA")
    try:
        from PIL import ImageFont

        font = ImageFont.truetype("segoeui.ttf", 13)
    except Exception:
        font = None
    for v in range(int(gx0 // 50 + 1) * 50, int(gx1) + 1, 50):
        x = (v - gx0) / (gx1 - gx0) * w_px
        d.line([(x, 0), (x, h_px)], fill=(255, 40, 120, 60), width=1)
        d.text((x + 2, 1), str(v), fill="white", font=font, stroke_width=2, stroke_fill=(190, 0, 80))
    for v in range(int(gy0 // 50 + 1) * 50, int(gy1) + 1, 50):
        y = (v - gy0) / (gy1 - gy0) * h_px
        d.line([(0, y), (w_px, y)], fill=(255, 40, 120, 60), width=1)
        d.text((1, y + 1), str(v), fill="white", font=font, stroke_width=2, stroke_fill=(190, 0, 80))
    cx, cy = mx - left, my - top
    d.ellipse([cx - 9, cy - 9, cx + 9, cy + 9], outline=(255, 0, 140), width=3)
    return crop, (int(gx0), int(gy0), int(gx1), int(gy1))


def zoom(shot, gx, gy, span=160):
    """Close-up (full resolution, enlarged) of the area around grid point gx, gy, with a fine grid labelled in
    the SAME 0-1000 grid numbers, so the AI can pick an exact spot. Returns a PIL image."""
    span = max(60, min(int(span or 160), 400))
    w, h = shot.screen
    ox, oy = shot.origin
    gx0, gy0 = max(0, gx - span / 2), max(0, gy - span / 2)
    gx1, gy1 = min(1000, gx0 + span), min(1000, gy0 + span)
    gx0, gy0 = max(0, gx1 - span), max(0, gy1 - span)
    box = (int(ox + gx0 / 1000 * w), int(oy + gy0 / 1000 * h), int(ox + gx1 / 1000 * w), int(oy + gy1 / 1000 * h))
    try:
        crop = ImageGrab.grab(bbox=box, all_screens=True)
    except Exception:
        crop = ImageGrab.grab(bbox=box)
    f = 1100.0 / max(1, crop.width)
    crop = crop.resize((int(crop.width * f), int(crop.height * f)), Image.LANCZOS).convert("RGB")
    d = ImageDraw.Draw(crop)
    try:
        from PIL import ImageFont

        font = ImageFont.truetype("segoeui.ttf", 15)
    except Exception:
        font = None
    step = 10 if span <= 200 else 20
    cw, ch = crop.size
    for v in range(int(gx0 // step + 1) * step, int(gx1), step):
        x = (v - gx0) / (gx1 - gx0) * cw
        d.line([(x, 0), (x, ch)], fill=(255, 40, 120), width=1)
        d.text((x + 2, 2), str(v), fill="white", font=font, stroke_width=2, stroke_fill=(190, 0, 80))
    for v in range(int(gy0 // step + 1) * step, int(gy1), step):
        y = (v - gy0) / (gy1 - gy0) * ch
        d.line([(0, y), (cw, y)], fill=(255, 40, 120), width=1)
        d.text((2, y + 2), str(v), fill="white", font=font, stroke_width=2, stroke_fill=(190, 0, 80))
    return crop


def screen_signature(x, y, radius=220):
    """Small grey picture around a point - to tell whether a click changed anything."""
    try:
        img = ImageGrab.grab(bbox=(x - radius, y - radius, x + radius, y + radius), all_screens=True)
    except Exception:
        return None
    return img.convert("L").resize((64, 64))


def changed(a, b, threshold=1.2):
    if a is None or b is None:
        return True
    from PIL import ImageChops, ImageStat

    return ImageStat.Stat(ImageChops.difference(a, b)).mean[0] > threshold


def _need():
    if pyautogui is None:
        raise RuntimeError("pyautogui is not installed")


GLIDE = 0.25  # seconds per move; hands-off mode uses a slower, smooth glide


def _ease(t):
    return t * t * (3 - 2 * t)


def glide(x, y, seconds=None):
    _need()
    pyautogui.moveTo(x, y, duration=GLIDE if seconds is None else seconds, tween=_ease)


def click(x, y, button="left", double=False):
    _need()
    glide(x, y)
    pyautogui.click(x, y, clicks=2 if double else 1, interval=0.08, button=button)


def drag(x, y, x2, y2):
    """Press at x, y, move smoothly to x2, y2 and let go (game pieces, cards, sliders). Games often ignore an
    instant jump, so the move is slow enough for them to see it."""
    _need()
    glide(x, y)
    pyautogui.mouseDown(x, y, button="left")
    try:
        import time as _t

        _t.sleep(0.08)
        pyautogui.moveTo(x + (x2 - x) * 0.15, y + (y2 - y) * 0.15, duration=0.08)  # start the drag clearly
        pyautogui.moveTo(x2, y2, duration=0.35, tween=_ease)
        _t.sleep(0.08)
    finally:
        pyautogui.mouseUp(x2, y2, button="left")


PASTE_OVER = 24  # longer text is pasted in one go instead of typed letter by letter


def _foreground_class():
    import ctypes

    u = ctypes.windll.user32
    buf = ctypes.create_unicode_buffer(256)
    u.GetClassNameW(u.GetForegroundWindow(), buf, 256)
    return buf.value


def type_text(text):
    """Type text where the cursor is, word by word, like a person (any language - Arabic too).
    Only a very long text (a whole page) is pasted, so it doesn't take minutes."""
    _need()
    global injecting
    injecting = True
    try:
        if len(text) > TYPE_MAX:
            _paste(text)
            return
        try:
            _type_words(text)
        except _WindowChanged:
            raise RuntimeError("you switched windows while I was typing, so I stopped")
        except OSError:  # SendInput refused before typing anything (e.g. an admin window): another way
            plain = all(32 <= ord(c) < 127 or c in "\n\t" for c in text)
            if plain:
                pyautogui.write(text, interval=0.01)
            else:
                _paste(text)
    finally:
        injecting = False


TYPE_MAX = 2500       # longer than this is pasted
WORD_PAUSE_S = 0.028  # between words: you can watch it type, and it's still quick


class _WindowChanged(Exception):
    pass


def _type_words(text):
    """Send the text as real key presses (Unicode), one word at a time, into the window in front."""
    import ctypes
    import re
    from ctypes import wintypes

    ULONG_PTR = ctypes.c_size_t

    class KEYBDINPUT(ctypes.Structure):
        _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                    ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]

    class MOUSEINPUT(ctypes.Structure):
        _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                    ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]

    class _U(ctypes.Union):
        _fields_ = [("ki", KEYBDINPUT), ("mi", MOUSEINPUT)]

    class INPUT(ctypes.Structure):
        _fields_ = [("type", wintypes.DWORD), ("u", _U)]

    KEYUP, UNICODE = 0x0002, 0x0004
    u32 = ctypes.windll.user32
    u32.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int]

    def key(vk=0, scan=0, flags=0):
        i = INPUT(type=1)
        i.u.ki = KEYBDINPUT(vk, scan, flags, 0, 0)
        return i

    def send(events):
        arr = (INPUT * len(events))(*events)
        if u32.SendInput(len(events), arr, ctypes.sizeof(INPUT)) != len(events):
            raise OSError("SendInput was blocked")

    target = winutil.foreground_window()
    first = True
    for chunk in re.findall(r"\S+\s*|\s+", text.replace("\r\n", "\n")):
        if winutil.foreground_window() != target:
            raise _WindowChanged()
        ev = []
        for ch in chunk:
            if ch == "\n":
                ev += [key(0x0D), key(0x0D, flags=KEYUP)]  # Enter
            elif ch == "\t":
                ev += [key(0x09), key(0x09, flags=KEYUP)]  # Tab
            else:
                for unit in _utf16(ch):  # (emoji etc. are two units)
                    ev += [key(0, unit, UNICODE), key(0, unit, UNICODE | KEYUP)]
        try:
            send(ev)
        except OSError:
            if first:
                raise  # nothing typed yet: let the caller use another way
            raise RuntimeError("Windows stopped me typing part-way")
        first = False
        time.sleep(WORD_PAUSE_S if chunk.strip() else 0.004)


def _utf16(ch):
    b = ch.encode("utf-16-le")
    return [int.from_bytes(b[i:i + 2], "little") for i in range(0, len(b), 2)]


def _paste(text):
    """Paste through the clipboard + Ctrl+V, into the window that was in front when we started.

    Your clipboard is put back afterwards - but only if you haven't copied something new in the
    meantime, so Tin never throws away what you just copied."""
    import ctypes

    u = ctypes.windll.user32
    target = winutil.foreground_window()
    old = get_clipboard_text()
    set_clipboard_text(text)
    ours = u.GetClipboardSequenceNumber()
    if winutil.foreground_window() != target:
        if old is not None and u.GetClipboardSequenceNumber() == ours:
            set_clipboard_text(old)
        raise RuntimeError("the window changed before I could paste, so I didn't")
    pyautogui.hotkey("ctrl", "v")
    time.sleep(0.25)  # let the app read the clipboard before it's put back
    if old is not None and u.GetClipboardSequenceNumber() == ours:
        set_clipboard_text(old)


KEY_ALIASES = {
    "control": "ctrl", "cmd": "win", "windows": "win", "super": "win", "return": "enter",
    "escape": "esc", "del": "delete", "pgup": "pageup", "pgdn": "pagedown",
    "arrowup": "up", "arrowdown": "down", "arrowleft": "left", "arrowright": "right",
}


def press_keys(keys):
    _need()
    global injecting
    keys = [KEY_ALIASES.get(k.lower().strip(), k.lower().strip()) for k in keys if k.strip()]
    injecting = True
    try:
        if len(keys) == 1:
            pyautogui.press(keys[0])
        else:
            pyautogui.hotkey(*keys)
    finally:
        injecting = False


def scroll(x, y, amount):
    _need()
    glide(x, y)
    pyautogui.scroll(int(amount) * 120)


APP_ALIASES = {
    "notepad": "notepad.exe", "calculator": "calc.exe", "calc": "calc.exe", "paint": "mspaint.exe",
    "cmd": "cmd.exe", "command prompt": "cmd.exe", "terminal": "wt.exe", "powershell": "powershell.exe",
    "file explorer": "explorer.exe", "explorer": "explorer.exe", "files": "explorer.exe",
    "task manager": "taskmgr.exe", "snipping tool": "snippingtool.exe", "settings": "ms-settings:",
    "control panel": "control.exe", "word": "winword.exe", "excel": "excel.exe",
    "powerpoint": "powerpnt.exe", "outlook": "outlook.exe", "chrome": "chrome.exe",
    "google chrome": "chrome.exe", "edge": "msedge.exe", "microsoft edge": "msedge.exe",
    "firefox": "firefox.exe", "vscode": "code", "vs code": "code", "visual studio code": "code",
    "camera": "microsoft.windows.camera:", "clock": "ms-clock:", "photos": "ms-photos:",
    "store": "ms-windows-store:", "microsoft store": "ms-windows-store:",
}


def _start_menu_find(name):
    """Look for an installed app by name in the Start Menu shortcuts. Returns a path or None."""
    want = name.lower().strip()
    if not want:
        return None
    roots = [os.path.join(os.environ.get("ProgramData", ""), "Microsoft", "Windows", "Start Menu", "Programs"),
             os.path.join(os.environ.get("APPDATA", ""), "Microsoft", "Windows", "Start Menu", "Programs")]
    best = None
    for root in roots:
        for dirpath, _dirs, files in os.walk(root):
            for f in files:
                if not f.lower().endswith(".lnk"):
                    continue
                base = f[:-4].lower()
                if "uninstall" in base:
                    continue
                if want == base:
                    return os.path.join(dirpath, f)
                if want in base or base in want:
                    if best is None or len(base) < len(best[0]):
                        best = (base, os.path.join(dirpath, f))
    return best[1] if best else None


def _search_start_menu(name):
    """Last resort: do what a person would - press Win, type the name, press Enter."""
    _need()
    pyautogui.press("win")
    time.sleep(0.7)
    type_text(name)
    time.sleep(1.0)
    pyautogui.press("enter")


# sites Tin opened in the browser this session, so "close the tabs you opened" knows which ones
OPENED_SITES = []  # [(time, word in the tab's title)]


def remember_opened(url):
    """instagram.com -> 'instagram', translate.google.com -> 'translate', youtube.com/... -> 'youtube'."""
    try:
        from urllib.parse import urlparse

        host = urlparse(url if "://" in url else "https://" + url).hostname or ""
        parts = [p for p in host.lower().split(".") if p not in ("www", "m", "web", "app")]
        if len(parts) >= 2 and parts[-2] in ("co", "com", "gov", "org", "edu") and len(parts) >= 3:
            parts = parts[:-1]
        word = parts[0] if parts else ""  # (mail.google.com -> 'mail' matches "Gmail"; docs -> "Google Docs")
        if word:
            OPENED_SITES.append((time.time(), word))
            del OPENED_SITES[:-30]
    except Exception:  # noqa: BLE001
        pass


# app windows Tin opened this session
OPENED_WINDOWS = []  # [(time, hwnd, label)]


def top_windows():
    """Handles of the visible main windows right now."""
    if os.name != "nt":
        return set()
    import ctypes

    u = ctypes.windll.user32
    out, h = set(), u.GetTopWindow(None)
    while h:
        if u.IsWindowVisible(h) and not u.GetWindow(h, 4) and u.GetWindowTextLengthW(h) > 0:
            out.add(h)
        h = u.GetWindow(h, 2)
    return out


def track_new_windows(before, label, wait=8.0):
    """In the background: the main windows that appear after Tin launched something are 'Tin's'."""
    if os.name != "nt":
        return
    import threading

    def watch():
        import ctypes
        from ctypes import wintypes

        u = ctypes.windll.user32
        me = os.getpid()
        end, found_at = time.time() + wait, None
        while time.time() < end and (found_at is None or time.time() - found_at < 1.5):
            time.sleep(0.4)
            for h in top_windows() - before:
                pid = wintypes.DWORD()
                u.GetWindowThreadProcessId(h, ctypes.byref(pid))
                if pid.value == me or any(h == x[1] for x in OPENED_WINDOWS):
                    continue
                OPENED_WINDOWS.append((time.time(), h, label))
                found_at = found_at or time.time()
        del OPENED_WINDOWS[:-30]
    threading.Thread(target=watch, daemon=True).start()


def close_opened_windows(minutes=90):
    """Close (like clicking X - apps still ask to save) the app windows Tin opened. Returns their labels."""
    if os.name != "nt":
        return []
    import ctypes

    u = ctypes.windll.user32
    now, done = time.time(), []
    for t, h, label in list(OPENED_WINDOWS):
        if now - t < minutes * 60 and u.IsWindow(h):
            u.PostMessageW(h, 0x0010, 0, 0)  # WM_CLOSE
            done.append(label)
    OPENED_WINDOWS.clear()
    return list(dict.fromkeys(done))


def opened_recently(minutes=90):
    now = time.time()
    return list(dict.fromkeys(w for t, w in OPENED_SITES if now - t < minutes * 60))


def open_target(target: str, fallback=True) -> str:
    """Open something, and if it's an app, note the windows it opens (so "close what you opened" can close
    exactly those - never windows you opened yourself)."""
    before = top_windows()
    note = _open_target(target, fallback)
    if not note.startswith(("NOT_FOUND", "Opened the website", "Searched the Start menu")):
        track_new_windows(before, target)
    return note


def _open_target(target: str, fallback=True) -> str:
    """Open a website, a file/folder, or an app by name. Returns a short note about what happened.
    fallback=False: return "NOT_FOUND" instead of typing the name into the Start menu."""
    t = target.strip()
    low = t.lower()
    try:  # an app you taught Tin
        import applearn

        lt = applearn.learned().get(applearn._key(t))
        if lt:
            applearn.launch(lt)
            return f"Opened {t}."
    except Exception:  # noqa: BLE001
        pass
    if low.startswith(("http://", "https://", "www.")):
        webbrowser.open(t if "://" in t else "https://" + t)
        remember_opened(t)
        return "Opened the website."
    if os.path.exists(t):
        os.startfile(t)
        return "Opened it."
    if low.endswith(".exe") is False and low in APP_ALIASES:
        low_cmd = APP_ALIASES[low]
    else:
        low_cmd = None
    if low_cmd:
        try:
            os.startfile(low_cmd)
            return f"Opened {t}."
        except OSError:
            pass
    lnk = _start_menu_find(t)
    if lnk:
        try:
            os.startfile(lnk)
            return f"Opened {os.path.basename(lnk)[:-4]}."
        except OSError:
            pass
    try:
        import shutil

        exe = shutil.which(t) or shutil.which(t + ".exe")
        if exe:
            os.startfile(exe)
            return f"Opened {t}."
    except Exception:
        pass
    try:  # a wider search (every shortcut, Store apps, Program Files) - and remember what it finds
        import applearn

        ok, msg = applearn.open_app(t)
        if ok:
            return msg
    except Exception:  # noqa: BLE001
        pass
    if not fallback:
        return "NOT_FOUND"
    _search_start_menu(t)
    return f"Searched the Start menu for '{t}'. Check the screenshot to see if it opened."


# ---------------- highlighted text (for "explain this") ----------------
def _clip_api():
    import ctypes
    from ctypes import wintypes

    u, k = ctypes.windll.user32, ctypes.windll.kernel32
    u.GetClipboardData.restype = wintypes.HANDLE
    u.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
    k.GlobalLock.restype = ctypes.c_void_p
    k.GlobalLock.argtypes = [wintypes.HGLOBAL]
    k.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
    k.GlobalAlloc.restype = wintypes.HGLOBAL
    return ctypes, u, k


def _open_clipboard(u, tries=10):
    for _ in range(tries):
        if u.OpenClipboard(None):
            return True
        time.sleep(0.03)
    return False


def get_clipboard_text():
    ctypes, u, k = _clip_api()
    if not _open_clipboard(u):
        return None
    try:
        h = u.GetClipboardData(13)  # CF_UNICODETEXT
        if not h:
            return None
        p = k.GlobalLock(h)
        try:
            return ctypes.wstring_at(p) if p else None
        finally:
            k.GlobalUnlock(h)
    finally:
        u.CloseClipboard()


def set_clipboard_text(text):
    ctypes, u, k = _clip_api()
    if not _open_clipboard(u):
        return
    try:
        u.EmptyClipboard()
        if text is None:
            return
        data = ctypes.create_unicode_buffer(text)
        size = ctypes.sizeof(data)
        h = k.GlobalAlloc(0x0002, size)  # GMEM_MOVEABLE
        p = k.GlobalLock(h)
        ctypes.memmove(p, data, size)
        k.GlobalUnlock(h)
        u.SetClipboardData(13, h)
    finally:
        u.CloseClipboard()


_CONSOLES = ("ConsoleWindowClass", "CASCADIA_HOSTING_WINDOW_CLASS", "mintty", "PuTTY")


def copy_selection(timeout=0.6):
    """Return the text currently highlighted in the active app ("" if none). Puts the clipboard back afterwards."""
    global injecting
    import ctypes

    _need()
    u = ctypes.windll.user32
    buf = ctypes.create_unicode_buffer(256)
    u.GetClassNameW(u.GetForegroundWindow(), buf, 256)
    if buf.value in _CONSOLES:
        return ""  # Ctrl+C would stop whatever is running in a terminal
    pid = ctypes.c_ulong(0)
    u.GetWindowThreadProcessId(u.GetForegroundWindow(), ctypes.byref(pid))
    if pid.value == os.getpid():
        return ""  # Tin's own window (e.g. Settings) is in front: nothing of yours is highlighted
    before = u.GetClipboardSequenceNumber()
    old = get_clipboard_text()
    injecting = True
    try:
        pyautogui.hotkey("ctrl", "c")
    finally:
        injecting = False
    end = time.time() + timeout
    while time.time() < end and u.GetClipboardSequenceNumber() == before:
        time.sleep(0.03)
    if u.GetClipboardSequenceNumber() == before:
        return ""  # nothing was highlighted
    time.sleep(0.05)
    sel = get_clipboard_text() or ""
    try:
        set_clipboard_text(old)  # leave your clipboard as it was
    except Exception:
        pass
    return sel.strip()
