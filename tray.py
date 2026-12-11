"""Tin's icon in the Windows notification area (the "hidden icons" ^ next to the clock).

Built on plain Win32 calls (no extra packages). It runs its own little message loop in a
background thread; every menu choice is handed to `post(fn)`, which runs it on the UI thread.

Left-click the icon  -> open Tin
Right-click the icon -> menu (Open, Talk tip, Hands-off, Clear drawings, Settings, Quit)
"""
import ctypes
import threading
from ctypes import wintypes

CLASS_NAME = "TinTrayWnd"
WM_TRAY = 0x0400 + 20          # WM_USER + 20: icon events
WM_SHOW_TIN = 0x8000 + 1       # WM_APP + 1: "please show yourself" (sent by a second Tin start)
WM_CLOSE, WM_DESTROY, WM_NULL = 0x0010, 0x0002, 0x0000
WM_LBUTTONUP, WM_LBUTTONDBLCLK, WM_RBUTTONUP, WM_CONTEXTMENU = 0x0202, 0x0203, 0x0205, 0x007B
NIM_ADD, NIM_MODIFY, NIM_DELETE = 0, 1, 2
NIF_MESSAGE, NIF_ICON, NIF_TIP, NIF_INFO = 0x1, 0x2, 0x4, 0x10
NIIF_INFO, NIIF_NOSOUND = 0x1, 0x10
MF_STRING, MF_SEPARATOR, MF_CHECKED, MF_GRAYED = 0x0, 0x800, 0x8, 0x1
TPM_RIGHTBUTTON, TPM_RETURNCMD, TPM_NONOTIFY = 0x2, 0x100, 0x80

LRESULT = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)


class GUID(ctypes.Structure):
    _fields_ = [("a", ctypes.c_ulong), ("b", ctypes.c_ushort), ("c", ctypes.c_ushort), ("d", ctypes.c_ubyte * 8)]


class NOTIFYICONDATAW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD), ("hWnd", wintypes.HWND), ("uID", wintypes.UINT),
        ("uFlags", wintypes.UINT), ("uCallbackMessage", wintypes.UINT), ("hIcon", wintypes.HICON),
        ("szTip", wintypes.WCHAR * 128), ("dwState", wintypes.DWORD), ("dwStateMask", wintypes.DWORD),
        ("szInfo", wintypes.WCHAR * 256), ("uVersion", wintypes.UINT), ("szInfoTitle", wintypes.WCHAR * 64),
        ("dwInfoFlags", wintypes.DWORD), ("guidItem", GUID), ("hBalloonIcon", wintypes.HICON),
    ]


class WNDCLASSW(ctypes.Structure):
    _fields_ = [
        ("style", wintypes.UINT), ("lpfnWndProc", WNDPROC), ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int), ("hInstance", wintypes.HINSTANCE), ("hIcon", wintypes.HICON),
        ("hCursor", wintypes.HANDLE), ("hbrBackground", wintypes.HBRUSH), ("lpszMenuName", wintypes.LPCWSTR),
        ("lpszClassName", wintypes.LPCWSTR),
    ]


def _api():
    u, s, k = ctypes.windll.user32, ctypes.windll.shell32, ctypes.windll.kernel32
    u.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    u.DefWindowProcW.restype = LRESULT
    u.CreateWindowExW.argtypes = [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
                                  ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                  wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID]
    u.CreateWindowExW.restype = wintypes.HWND
    u.LoadImageW.argtypes = [wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT, ctypes.c_int, ctypes.c_int,
                             wintypes.UINT]
    u.LoadImageW.restype = wintypes.HANDLE
    u.TrackPopupMenu.argtypes = [wintypes.HMENU, wintypes.UINT, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                 wintypes.HWND, wintypes.LPVOID]
    u.AppendMenuW.argtypes = [wintypes.HMENU, wintypes.UINT, ctypes.c_size_t, wintypes.LPCWSTR]
    u.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    u.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
    u.FindWindowW.restype = wintypes.HWND
    s.Shell_NotifyIconW.argtypes = [wintypes.DWORD, ctypes.POINTER(NOTIFYICONDATAW)]
    k.GetModuleHandleW.restype = wintypes.HMODULE
    return u, s, k


def ask_running_tin_to_show():
    """Called by a second copy of Tin: tell the running one to open its window. True if it answered."""
    try:
        u, _, _ = _api()
        hwnd = u.FindWindowW(CLASS_NAME, None)
        if hwnd:
            u.PostMessageW(hwnd, WM_SHOW_TIN, 0, 0)
            return True
    except Exception:
        pass
    return False


class Tray:
    def __init__(self, icon_path, post, on_open, menu):
        """menu: list of (label, fn, is_checked_fn_or_None); None = separator. fn runs via post()."""
        self.icon_path = icon_path
        self.post = post
        self.on_open = on_open
        self.menu = menu
        self.hwnd = None
        self.ok = False
        self._nid = None
        self._ready = threading.Event()
        threading.Thread(target=self._thread, daemon=True, name="nix-tray").start()
        self._ready.wait(3)

    # ----- public (any thread) -----
    def notify(self, title, text):
        if not self.ok:
            return
        try:
            nid = self._nid
            nid.uFlags = NIF_INFO
            nid.szInfoTitle = title[:63]
            nid.szInfo = text[:255]
            nid.dwInfoFlags = NIIF_INFO | NIIF_NOSOUND
            ctypes.windll.shell32.Shell_NotifyIconW(NIM_MODIFY, ctypes.byref(nid))
        except Exception:
            pass

    def set_tip(self, text):
        if not self.ok:
            return
        try:
            nid = self._nid
            nid.uFlags = NIF_TIP
            nid.szTip = text[:127]
            ctypes.windll.shell32.Shell_NotifyIconW(NIM_MODIFY, ctypes.byref(nid))
        except Exception:
            pass

    def close(self):
        if self.hwnd:
            try:
                ctypes.windll.user32.PostMessageW(self.hwnd, WM_CLOSE, 0, 0)
            except Exception:
                pass

    # ----- tray thread -----
    def _thread(self):
        try:
            u, s, k = _api()
            self._u, self._s = u, s
            hinst = k.GetModuleHandleW(None)
            self._proc = WNDPROC(self._wndproc)  # keep a reference or Python frees it
            wc = WNDCLASSW()
            wc.lpfnWndProc = self._proc
            wc.hInstance = hinst
            wc.lpszClassName = CLASS_NAME
            u.RegisterClassW(ctypes.byref(wc))
            self._taskbar_created = u.RegisterWindowMessageW("TaskbarCreated")
            self.hwnd = u.CreateWindowExW(0, CLASS_NAME, "Tin tray", 0, 0, 0, 0, 0, None, None, hinst, None)
            size = u.GetSystemMetrics(49) or 16  # SM_CXSMICON
            hicon = u.LoadImageW(None, self.icon_path, 1, size, size, 0x10)  # IMAGE_ICON, LR_LOADFROMFILE
            if not hicon:
                hicon = u.LoadIconW(None, ctypes.c_void_p(32512))  # IDI_APPLICATION
            nid = NOTIFYICONDATAW()
            nid.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
            nid.hWnd = self.hwnd
            nid.uID = 1
            nid.uCallbackMessage = WM_TRAY
            nid.hIcon = hicon
            nid.szTip = "Tin - Ctrl+Alt+V to talk"
            self._nid = nid
            self._add()
        except Exception:
            self._ready.set()
            return
        self._ready.set()
        msg = wintypes.MSG()
        while u.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            u.TranslateMessage(ctypes.byref(msg))
            u.DispatchMessageW(ctypes.byref(msg))

    def _add(self):
        nid = self._nid
        nid.uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP
        self.ok = bool(self._s.Shell_NotifyIconW(NIM_ADD, ctypes.byref(nid)))

    def _wndproc(self, hwnd, msg, wp, lp):
        try:
            if msg == WM_TRAY:
                ev = lp & 0xFFFF
                if ev in (WM_LBUTTONUP, WM_LBUTTONDBLCLK):
                    self.post(self.on_open)
                elif ev in (WM_RBUTTONUP, WM_CONTEXTMENU):
                    self._show_menu()
                return 0
            if msg == WM_SHOW_TIN:
                self.post(self.on_open)
                return 0
            if msg == self._taskbar_created:  # Explorer restarted: put the icon back
                self._add()
                return 0
            if msg == WM_CLOSE:
                try:
                    self._s.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(self._nid))
                finally:
                    self._u.DestroyWindow(hwnd)
                return 0
            if msg == WM_DESTROY:
                self.ok = False
                self._u.PostQuitMessage(0)
                return 0
        except Exception:
            pass
        return self._u.DefWindowProcW(hwnd, msg, wp, lp)

    def _show_menu(self):
        u = self._u
        hmenu = u.CreatePopupMenu()
        actions = {}
        try:
            menu = self.menu() if callable(self.menu) else self.menu
        except Exception:
            menu = []
        for i, item in enumerate(menu, start=1):
            if item is None:
                u.AppendMenuW(hmenu, MF_SEPARATOR, 0, None)
                continue
            label, fn, checked = item
            flags = MF_STRING
            if fn is None:
                flags |= MF_GRAYED
            try:
                if checked and checked():
                    flags |= MF_CHECKED
            except Exception:
                pass
            u.AppendMenuW(hmenu, flags, i, label)
            actions[i] = fn
        pt = wintypes.POINT()
        u.GetCursorPos(ctypes.byref(pt))
        u.SetForegroundWindow(self.hwnd)  # so the menu closes when you click elsewhere
        cmd = u.TrackPopupMenu(hmenu, TPM_RIGHTBUTTON | TPM_RETURNCMD | TPM_NONOTIFY, pt.x, pt.y, 0, self.hwnd, None)
        u.PostMessageW(self.hwnd, WM_NULL, 0, 0)
        u.DestroyMenu(hmenu)
        fn = actions.get(cmd)
        if fn:
            self.post(fn)
