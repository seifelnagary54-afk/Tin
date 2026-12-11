"""A truly see-through window for Tin's avatar: every pixel has its own transparency (Windows "layered window"
with per-pixel alpha), so the edges are smooth on ANY background - no jagged outline like Tk's single
see-through colour gives.

It is a plain Windows window made with ctypes (no extra packages), created on Tk's thread so Tk's own event loop
runs it. It never takes clicks or focus. Frames are PIL RGBA images; each is turned into Windows' pixel format
once and cached by the caller.
"""
import ctypes
import os
from ctypes import wintypes

IS_WIN = os.name == "nt"

WS_POPUP = 0x80000000
WS_EX_LAYERED, WS_EX_TRANSPARENT, WS_EX_TOPMOST = 0x00080000, 0x00000020, 0x00000008
WS_EX_TOOLWINDOW, WS_EX_NOACTIVATE = 0x00000080, 0x08000000
ULW_ALPHA, AC_SRC_OVER, AC_SRC_ALPHA = 0x2, 0x0, 0x1
SWP_NOSIZE, SWP_NOACTIVATE, SWP_NOMOVE, SWP_SHOWWINDOW = 0x1, 0x10, 0x2, 0x40
HWND_TOPMOST = wintypes.HWND(-1)
WDA_EXCLUDEFROMCAPTURE = 0x11

if IS_WIN:
    LRESULT = ctypes.c_ssize_t
    WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)

    class WNDCLASSEXW(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.UINT), ("style", wintypes.UINT), ("lpfnWndProc", WNDPROC),
                    ("cbClsExtra", ctypes.c_int), ("cbWndExtra", ctypes.c_int), ("hInstance", wintypes.HINSTANCE),
                    ("hIcon", wintypes.HICON), ("hCursor", wintypes.HANDLE), ("hbrBackground", wintypes.HBRUSH),
                    ("lpszMenuName", wintypes.LPCWSTR), ("lpszClassName", wintypes.LPCWSTR), ("hIconSm", wintypes.HICON)]

    class BLENDFUNCTION(ctypes.Structure):
        _fields_ = [("BlendOp", ctypes.c_ubyte), ("BlendFlags", ctypes.c_ubyte),
                    ("SourceConstantAlpha", ctypes.c_ubyte), ("AlphaFormat", ctypes.c_ubyte)]

    class BITMAPINFOHEADER(ctypes.Structure):
        _fields_ = [("biSize", wintypes.DWORD), ("biWidth", ctypes.c_long), ("biHeight", ctypes.c_long),
                    ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
                    ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", ctypes.c_long),
                    ("biYPelsPerMeter", ctypes.c_long), ("biClrUsed", wintypes.DWORD),
                    ("biClrImportant", wintypes.DWORD)]

    class BITMAPINFO(ctypes.Structure):
        _fields_ = [("bmiHeader", BITMAPINFOHEADER), ("bmiColors", wintypes.DWORD * 3)]

    _u = ctypes.windll.user32
    _g = ctypes.windll.gdi32
    _k = ctypes.windll.kernel32
    _k.GetModuleHandleW.restype = wintypes.HMODULE  # (64-bit handle: the default int would cut it in half)
    _k.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
    _u.RegisterClassExW.restype = wintypes.ATOM
    _u.RegisterClassExW.argtypes = [ctypes.POINTER(WNDCLASSEXW)]
    _u.SetWindowDisplayAffinity.argtypes = [wintypes.HWND, wintypes.DWORD]
    _u.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    _u.IsWindowVisible.argtypes = [wintypes.HWND]
    _u.DestroyWindow.argtypes = [wintypes.HWND]
    _u.DefWindowProcW.restype = LRESULT
    _u.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    _u.CreateWindowExW.restype = wintypes.HWND
    _u.CreateWindowExW.argtypes = [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD, ctypes.c_int,
                                   ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.HWND, wintypes.HMENU,
                                   wintypes.HINSTANCE, wintypes.LPVOID]
    _u.UpdateLayeredWindow.argtypes = [wintypes.HWND, wintypes.HDC, ctypes.POINTER(wintypes.POINT),
                                       ctypes.POINTER(wintypes.SIZE), wintypes.HDC, ctypes.POINTER(wintypes.POINT),
                                       wintypes.COLORREF, ctypes.POINTER(BLENDFUNCTION), wintypes.DWORD]
    _u.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                ctypes.c_int, wintypes.UINT]
    _u.GetDC.restype = wintypes.HDC
    _u.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
    _g.CreateCompatibleDC.restype = wintypes.HDC
    _g.CreateCompatibleDC.argtypes = [wintypes.HDC]
    _g.CreateDIBSection.restype = wintypes.HBITMAP
    _g.CreateDIBSection.argtypes = [wintypes.HDC, ctypes.POINTER(BITMAPINFO), wintypes.UINT,
                                    ctypes.POINTER(ctypes.c_void_p), wintypes.HANDLE, wintypes.DWORD]
    _g.SelectObject.restype = wintypes.HGDIOBJ
    _g.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
    _g.DeleteObject.argtypes = [wintypes.HGDIOBJ]
    _g.DeleteDC.argtypes = [wintypes.HDC]

_CLASS = "TinSmoothLayer"
_proc_ref = None


def _register():
    global _proc_ref
    if _proc_ref is not None:
        return True

    def proc(hwnd, msg, wp, lp):
        if msg == 0x0084:  # WM_NCHITTEST: never take the mouse
            return -1        # HTTRANSPARENT
        return _u.DefWindowProcW(hwnd, msg, wp, lp)
    _proc_ref = WNDPROC(proc)
    wc = WNDCLASSEXW()
    wc.cbSize = ctypes.sizeof(WNDCLASSEXW)
    wc.lpfnWndProc = _proc_ref
    wc.hInstance = _k.GetModuleHandleW(None)
    wc.lpszClassName = _CLASS
    if not _u.RegisterClassExW(ctypes.byref(wc)) and _k.GetLastError() != 1410:  # (already registered is fine)
        return False
    return True


def frame(img):
    """PIL RGBA image -> (w, h, bytes) in Windows' premultiplied BGRA (do this once per frame and cache it)."""
    import numpy as np

    a = np.asarray(img.convert("RGBA"), dtype=np.uint16)
    alpha = a[..., 3:4]
    rgb = (a[..., :3] * alpha + 127) // 255
    out = np.empty(a.shape, dtype=np.uint8)
    out[..., 0] = rgb[..., 2]
    out[..., 1] = rgb[..., 1]
    out[..., 2] = rgb[..., 0]
    out[..., 3] = alpha[..., 0]
    return img.width, img.height, out.tobytes()


class LayeredWindow:
    def __init__(self, w, h, capture=False):
        if not IS_WIN or not _register():
            raise OSError("layered windows need Windows")
        ex = WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOPMOST | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE
        self.hwnd = _u.CreateWindowExW(ex, _CLASS, "Tin", WS_POPUP, 0, 0, w, h, None, None,
                                       _k.GetModuleHandleW(None), None)
        if not self.hwnd:
            raise OSError("CreateWindowEx failed")
        if not capture:
            _u.SetWindowDisplayAffinity(self.hwnd, WDA_EXCLUDEFROMCAPTURE)
        self.x = self.y = 0
        self.size = (0, 0)
        self.shown = False
        self._dc = _g.CreateCompatibleDC(None)
        self._bmp = None
        self._bits = ctypes.c_void_p()
        self._old = None

    def _ensure_bitmap(self, w, h):
        if self.size == (w, h) and self._bmp:
            return
        if self._bmp:
            _g.SelectObject(self._dc, self._old)
            _g.DeleteObject(self._bmp)
        bi = BITMAPINFO()
        bi.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        bi.bmiHeader.biWidth, bi.bmiHeader.biHeight = w, -h  # top-down
        bi.bmiHeader.biPlanes, bi.bmiHeader.biBitCount = 1, 32
        self._bmp = _g.CreateDIBSection(self._dc, ctypes.byref(bi), 0, ctypes.byref(self._bits), None, 0)
        self._old = _g.SelectObject(self._dc, self._bmp)
        self.size = (w, h)

    def set_frame(self, fr):
        """Show a frame from frame() at the current position."""
        w, h, data = fr
        self._ensure_bitmap(w, h)
        ctypes.memmove(self._bits.value, data, len(data))
        screen = _u.GetDC(None)
        try:
            blend = BLENDFUNCTION(AC_SRC_OVER, 0, 255, AC_SRC_ALPHA)
            _u.UpdateLayeredWindow(self.hwnd, screen, ctypes.byref(wintypes.POINT(int(self.x), int(self.y))),
                                   ctypes.byref(wintypes.SIZE(w, h)), self._dc, ctypes.byref(wintypes.POINT(0, 0)),
                                   0, ctypes.byref(blend), ULW_ALPHA)
        finally:
            _u.ReleaseDC(None, screen)

    def move(self, x, y):
        self.x, self.y = int(x), int(y)
        _u.SetWindowPos(self.hwnd, HWND_TOPMOST, self.x, self.y, 0, 0, SWP_NOSIZE | SWP_NOACTIVATE)

    def raise_top(self):
        _u.SetWindowPos(self.hwnd, HWND_TOPMOST, 0, 0, 0, 0, SWP_NOSIZE | SWP_NOMOVE | SWP_NOACTIVATE)

    def show(self, on=True):
        _u.ShowWindow(self.hwnd, 4 if on else 0)  # SW_SHOWNOACTIVATE / SW_HIDE
        self.shown = bool(on)

    def is_visible(self):
        return bool(_u.IsWindowVisible(self.hwnd))

    def destroy(self):
        try:
            if self._bmp:
                _g.SelectObject(self._dc, self._old)
                _g.DeleteObject(self._bmp)
            _g.DeleteDC(self._dc)
            _u.DestroyWindow(self.hwnd)
        except Exception:  # noqa: BLE001
            pass
