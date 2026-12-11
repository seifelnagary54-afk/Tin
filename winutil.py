"""Small Windows helpers (all via ctypes, no extra installs)."""
import ctypes
import os
import sys
from ctypes import wintypes

IS_WIN = sys.platform == "win32"

GWL_EXSTYLE = -20
WS_EX_LAYERED = 0x00080000
WS_EX_TRANSPARENT = 0x00000020
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_NOACTIVATE = 0x08000000
WS_EX_APPWINDOW = 0x00040000
WDA_EXCLUDEFROMCAPTURE = 0x00000011


def set_dpi_aware():
    """Make screen coordinates real pixels so screenshots, clicks and windows line up."""
    if not IS_WIN:
        return
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)  # per-monitor
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def dpi_scale():
    """1.0 at 100% Windows scaling, 1.5 at 150%, etc."""
    if not IS_WIN:
        return 1.0
    try:
        return max(1.0, ctypes.windll.user32.GetDpiForSystem() / 96.0)
    except Exception:
        try:
            hdc = ctypes.windll.user32.GetDC(0)
            dpi = ctypes.windll.gdi32.GetDeviceCaps(hdc, 88)  # LOGPIXELSX
            ctypes.windll.user32.ReleaseDC(0, hdc)
            return max(1.0, dpi / 96.0)
        except Exception:
            return 1.0


def cursor_pos():
    if not IS_WIN:
        return (0, 0)
    pt = wintypes.POINT()
    ctypes.windll.user32.GetCursorPos(ctypes.byref(pt))
    return (pt.x, pt.y)


def screen_size():
    if not IS_WIN:
        return (1920, 1080)
    u = ctypes.windll.user32
    return (u.GetSystemMetrics(0), u.GetSystemMetrics(1))


def hwnd_of(tk_window):
    """Top-level HWND of a Tk Toplevel."""
    if not IS_WIN:
        return 0
    tk_window.update_idletasks()
    hwnd = ctypes.windll.user32.GetParent(tk_window.winfo_id())
    return hwnd or tk_window.winfo_id()


def _set_exstyle(hwnd, add=0, remove=0):
    u = ctypes.windll.user32
    get = getattr(u, "GetWindowLongPtrW", u.GetWindowLongW)
    setf = getattr(u, "SetWindowLongPtrW", u.SetWindowLongW)
    style = get(hwnd, GWL_EXSTYLE)
    style = (style | add) & ~remove
    setf(hwnd, GWL_EXSTYLE, style)


def make_click_through(tk_window):
    """Mouse clicks pass straight through the window (for the buddy)."""
    if not IS_WIN:
        return
    hwnd = hwnd_of(tk_window)
    _set_exstyle(hwnd, add=WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE,
                 remove=WS_EX_APPWINDOW)


def set_click_through(tk_window, enabled):
    """Turn "clicks pass straight through this window" on or off (the window stays visible)."""
    if not IS_WIN:
        return
    hwnd = hwnd_of(tk_window)
    if enabled:
        _set_exstyle(hwnd, add=WS_EX_LAYERED | WS_EX_TRANSPARENT)
    else:
        _set_exstyle(hwnd, remove=WS_EX_TRANSPARENT)


def make_no_activate(tk_window):
    """Window can be clicked but never steals keyboard focus (for the speech bubble)."""
    if not IS_WIN:
        return
    hwnd = hwnd_of(tk_window)
    _set_exstyle(hwnd, add=WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE, remove=WS_EX_APPWINDOW)


def exclude_from_capture(tk_window):
    """Hide Tin's own windows from the screenshots it sends to the AI (Windows 10 2004+)."""
    if not IS_WIN:
        return
    if os.path.exists(os.path.join(os.environ.get("APPDATA", ""), "NixBuddy", "show_in_screenshots")):
        return  # (design work: a flag file lets Tin's windows show up in screenshots)
    try:
        ctypes.windll.user32.SetWindowDisplayAffinity(hwnd_of(tk_window), WDA_EXCLUDEFROMCAPTURE)
    except Exception:
        pass


def foreground_window():
    return ctypes.windll.user32.GetForegroundWindow() if IS_WIN else 0


def window_title(hwnd):
    if not IS_WIN or not hwnd:
        return ""
    try:
        u = ctypes.windll.user32
        n = u.GetWindowTextLengthW(hwnd)
        buf = ctypes.create_unicode_buffer(n + 1)
        u.GetWindowTextW(hwnd, buf, n + 1)
        return buf.value
    except Exception:  # noqa: BLE001
        return ""


def window_pid(hwnd):
    if not IS_WIN or not hwnd:
        return 0
    try:
        from ctypes import wintypes

        pid = wintypes.DWORD()
        ctypes.windll.user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        return int(pid.value)
    except Exception:  # noqa: BLE001
        return 0


def focus_window(hwnd):
    if not IS_WIN or not hwnd:
        return
    u = ctypes.windll.user32
    try:
        # Small trick so Windows allows us to switch focus back.
        u.keybd_event(0x12, 0, 0, 0)  # Alt down
        u.keybd_event(0x12, 0, 2, 0)  # Alt up
        u.SetForegroundWindow(hwnd)
    except Exception:
        pass


def force_focus(tk_window):
    """Really bring a window to the front and give it the keyboard (Windows blocks this by default)."""
    if not IS_WIN:
        return
    u, k = ctypes.windll.user32, ctypes.windll.kernel32
    hwnd = hwnd_of(tk_window)
    try:
        fg = u.GetForegroundWindow()
        fg_thread = u.GetWindowThreadProcessId(fg, None)
        me = k.GetCurrentThreadId()
        attached = fg_thread and fg_thread != me and u.AttachThreadInput(me, fg_thread, True)
        u.keybd_event(0x12, 0, 0, 0)  # tap Alt: lets us take the foreground
        u.keybd_event(0x12, 0, 2, 0)
        u.ShowWindow(hwnd, 5)
        u.BringWindowToTop(hwnd)
        u.SetForegroundWindow(hwnd)
        u.SetActiveWindow(hwnd)
        if attached:
            u.AttachThreadInput(me, fg_thread, False)
    except Exception:
        pass


# ---- hiding the normal mouse pointer (hands-off mode: Tin *is* the pointer) ----
_CURSOR_IDS = [32512, 32513, 32514, 32515, 32516, 32642, 32643, 32644, 32645, 32646, 32648, 32649, 32650]
_cursor_hidden = False


def hide_cursor():
    """Swap every system pointer for a see-through one. restore_cursor() puts them back."""
    global _cursor_hidden
    if not IS_WIN or _cursor_hidden:
        return
    u = ctypes.windll.user32
    u.CreateCursor.restype = wintypes.HANDLE
    and_mask = (ctypes.c_ubyte * 128)(*([0xFF] * 128))
    xor_mask = (ctypes.c_ubyte * 128)(*([0x00] * 128))
    try:
        for cid in _CURSOR_IDS:
            blank = u.CreateCursor(None, 0, 0, 32, 32, and_mask, xor_mask)
            if blank:
                u.SetSystemCursor(wintypes.HANDLE(blank), cid)  # Windows takes ownership of the handle
        _cursor_hidden = True
    except Exception:
        restore_cursor()


def restore_cursor(force=False):
    """Bring back the normal Windows pointers."""
    global _cursor_hidden
    if not IS_WIN or (not _cursor_hidden and not force):
        return
    try:
        ctypes.windll.user32.SystemParametersInfoW(0x57, 0, None, 0)  # SPI_SETCURSORS: reload from settings
    except Exception:
        pass
    _cursor_hidden = False


def startup_script_path():
    appdata = os.environ.get("APPDATA", "")
    return os.path.join(appdata, r"Microsoft\Windows\Start Menu\Programs\Startup", "Tin.bat")


def set_start_with_windows(enabled: bool):
    path = startup_script_path()
    try:  # the app used to be called Nix: remove its old startup entry so it doesn't start twice
        os.remove(os.path.join(os.path.dirname(path), "Nix.bat"))
    except OSError:
        pass
    if enabled:
        pyw = sys.executable
        if pyw.lower().endswith("python.exe"):
            cand = pyw[:-10] + "pythonw.exe"
            if os.path.exists(cand):
                pyw = cand
        main = os.path.join(os.path.dirname(os.path.abspath(__file__)), "main.py")
        with open(path, "w", encoding="utf-8") as f:
            f.write(f'@echo off\r\nstart "" "{pyw}" "{main}"\r\n')
    else:
        try:
            os.remove(path)
        except FileNotFoundError:
            pass


def dark_titlebar(tk_window, color="#0F0F11"):
    """Dark Windows title bar (and matching caption/border colour on Windows 11)."""
    try:
        hwnd = hwnd_of(tk_window)
        dwm = ctypes.windll.dwmapi
        on = ctypes.c_int(1)
        for attr in (20, 19):  # DWMWA_USE_IMMERSIVE_DARK_MODE (new / old Windows 10)
            if dwm.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(on), 4) == 0:
                break
        r, g, b = int(color[1:3], 16), int(color[3:5], 16), int(color[5:7], 16)
        ref = ctypes.c_int(r | (g << 8) | (b << 16))
        dwm.DwmSetWindowAttribute(hwnd, 35, ctypes.byref(ref), 4)  # caption colour (Win 11)
        dwm.DwmSetWindowAttribute(hwnd, 34, ctypes.byref(ref), 4)  # border colour (Win 11)
        corner = ctypes.c_int(2)
        dwm.DwmSetWindowAttribute(hwnd, 33, ctypes.byref(corner), 4)  # rounded corners (Win 11)
    except Exception:
        pass


def round_popup(tk_window, border=None, small=False):
    """Windows 11: native rounded corners (and a coloured 1px edge) for a borderless pop-up. True if it worked
    (Windows 10 keeps square corners - callers then draw their own thin border)."""
    if not IS_WIN:
        return False
    try:
        tk_window.update_idletasks()
        hwnd = hwnd_of(tk_window)
        dwm = ctypes.windll.dwmapi
        corner = ctypes.c_int(3 if small else 2)  # DWMWCP_ROUNDSMALL / DWMWCP_ROUND
        if dwm.DwmSetWindowAttribute(hwnd, 33, ctypes.byref(corner), 4) != 0:
            return False
        if border:
            r, g, b = int(border[1:3], 16), int(border[3:5], 16), int(border[5:7], 16)
            ref = ctypes.c_int(r | (g << 8) | (b << 16))
        else:
            ref = ctypes.c_int(0xFFFFFFFE)  # DWMWA_COLOR_NONE
        dwm.DwmSetWindowAttribute(hwnd, 34, ctypes.byref(ref), 4)
        return True
    except Exception:
        return False


def polish(tk_window, inner, border=None, bg=None):
    """A pop-up drawn as a 1px coloured frame round an inner panel: on Windows 11 make it rounded with the edge
    drawn by Windows (and drop the square frame); Windows 10 keeps the square frame."""
    try:
        from theme import C

        if round_popup(tk_window, border or C["border"]):
            tk_window.configure(bg=bg or C["card"])
            inner.pack_configure(padx=0, pady=0)
    except Exception:
        pass


def fade_in(tk_window, ms=160):
    """Fade a window in smoothly."""
    steps = 8
    try:
        tk_window.attributes("-alpha", 0.0)
    except Exception:
        return

    def step(i):
        try:
            tk_window.attributes("-alpha", min(1.0, i / steps))
            if i < steps:
                tk_window.after(ms // steps, lambda: step(i + 1))
        except Exception:
            pass

    step(1)


def icon_font(root):
    """Windows' built-in icon font (Fluent on Windows 11, MDL2 on Windows 10)."""
    try:
        fams = set(root.tk.splitlist(root.tk.call("font", "families")))
    except Exception:
        fams = set()
    for f in ("Segoe Fluent Icons", "Segoe MDL2 Assets"):
        if f in fams:
            return f
    return "Segoe UI Symbol"


def monitor_rect_at(x, y):
    """(left, top, right, bottom) of the monitor containing the point (whole virtual-desktop pixels)."""
    if not IS_WIN:
        return (0, 0, 1920, 1080)
    try:
        class MONITORINFO(ctypes.Structure):
            _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT), ("rcWork", wintypes.RECT),
                        ("dwFlags", wintypes.DWORD)]

        u = ctypes.windll.user32
        u.MonitorFromPoint.restype = wintypes.HANDLE
        u.MonitorFromPoint.argtypes = [wintypes.POINT, wintypes.DWORD]
        h = u.MonitorFromPoint(wintypes.POINT(int(x), int(y)), 2)  # MONITOR_DEFAULTTONEAREST
        mi = MONITORINFO()
        mi.cbSize = ctypes.sizeof(MONITORINFO)
        if u.GetMonitorInfoW(h, ctypes.byref(mi)):
            r = mi.rcMonitor
            return (r.left, r.top, r.right, r.bottom)
    except Exception:
        pass
    w, h = screen_size()
    return (0, 0, w, h)


def foreground_rect():
    """(hwnd, (left, top, right, bottom)) of the window you're using now."""
    if not IS_WIN:
        return 0, (0, 0, 0, 0)
    u = ctypes.windll.user32
    hwnd = u.GetForegroundWindow()
    r = wintypes.RECT()
    u.GetWindowRect(hwnd, ctypes.byref(r))
    return hwnd, (r.left, r.top, r.right, r.bottom)


def _cur_bytes(img, hotspot=(0, 0)):
    """Build a Windows .cur file (bytes) from a 32x32 RGBA image."""
    import struct

    w, h = img.size
    px = img.load()
    xor = bytearray()
    for y in range(h - 1, -1, -1):
        for x in range(w):
            r, g, b, a = px[x, y]
            xor += bytes((b, g, r, a))
    rowbytes = ((w + 31) // 32) * 4
    andm = bytearray()
    for y in range(h - 1, -1, -1):
        bits = bytearray(rowbytes)
        for x in range(w):
            if px[x, y][3] == 0:
                bits[x // 8] |= 0x80 >> (x % 8)
        andm += bits
    bmp = struct.pack("<IiiHHIIiiII", 40, w, h * 2, 1, 32, 0, len(xor) + len(andm), 0, 0, 0, 0)
    data = bmp + bytes(xor) + bytes(andm)
    entry = struct.pack("<BBBBHHII", w, h, 0, 0, hotspot[0], hotspot[1], len(data), 22)
    return struct.pack("<HHH", 0, 2, 1) + entry + data


_cursor_changed = False


def set_accent_cursor(hexcol="#2F6BFF"):
    """Replace the normal arrow pointer with a coloured one (used by the discreet 'School mode')."""
    global _cursor_changed
    if not IS_WIN:
        return
    try:
        import os
        import tempfile

        from PIL import Image, ImageDraw

        r, g, b = int(hexcol[1:3], 16), int(hexcol[3:5], 16), int(hexcol[5:7], 16)
        img = Image.new("RGBA", (32, 32), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        arrow = [(1, 1), (1, 23), (6, 18), (10, 27), (14, 25), (10, 17), (17, 17)]
        d.polygon(arrow, fill=(r, g, b, 255), outline=(255, 255, 255, 255))
        d.line(arrow + [arrow[0]], fill=(255, 255, 255, 255), width=1)
        path = os.path.join(tempfile.gettempdir(), "tin_cursor.cur")
        with open(path, "wb") as f:
            f.write(_cur_bytes(img, (1, 1)))
        u = ctypes.windll.user32
        h = u.LoadImageW(None, path, 2, 0, 0, 0x0010)  # IMAGE_CURSOR, LR_LOADFROMFILE
        if h:
            u.SetSystemCursor(h, 32512)  # OCR_NORMAL (the arrow)
            _cursor_changed = True
    except Exception:
        pass


def restore_cursors():
    """Put the normal Windows cursors back."""
    global _cursor_changed
    if not IS_WIN or not _cursor_changed:
        return
    try:
        ctypes.windll.user32.SystemParametersInfoW(0x0057, 0, None, 0)  # SPI_SETCURSORS
    except Exception:
        pass
    _cursor_changed = False


def assert_topmost(tk_window):
    """Push a window back to the very top (so the orb stays above Chrome and other windows)."""
    if not IS_WIN:
        return
    try:
        hwnd = hwnd_of(tk_window)
        # SWP_NOMOVE|SWP_NOSIZE|SWP_NOACTIVATE
        ctypes.windll.user32.SetWindowPos(hwnd, -1, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010)
    except Exception:
        pass
