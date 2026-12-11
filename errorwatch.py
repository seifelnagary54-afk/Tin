"""Explain this error: when an error message pops up in any app, a small "Explain?" button appears next to it.
Click it and Tin explains what went wrong and how to fix it, step by step.

A background thread looks at the window in front about once a second (cheap: a few Windows calls). It reacts to
dialog boxes whose title or text sounds like an error, and never to Tin's own windows.
"""
import os
import re
import threading
import time
import tkinter as tk

ERROR_WORDS = re.compile(
    r"\b(error|errors|failed|failure|fatal|exception|crash(ed)?|cannot|can't|couldn't|could not|unable|"
    r"not responding|denied|invalid|corrupt(ed)?|missing|not found|problem|stopped working|went wrong|"
    r"0x[0-9a-f]{6,})\b|خطأ|فشل|تعذر|لا يمكن|مشكلة", re.I)
POLL_S = 0.9


def _win_text(u, hwnd):
    import ctypes

    n = u.GetWindowTextLengthW(hwnd)
    buf = ctypes.create_unicode_buffer(n + 1)
    u.GetWindowTextW(hwnd, buf, n + 1)
    return buf.value


def _class(u, hwnd):
    import ctypes

    buf = ctypes.create_unicode_buffer(256)
    u.GetClassNameW(hwnd, buf, 256)
    return buf.value


def dialog_text(hwnd):
    """The title and message of a dialog box (its child labels), or of a modern one via UI Automation."""
    import ctypes
    from ctypes import wintypes

    u = ctypes.windll.user32
    parts = []
    proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def each(h, _l):
        try:
            if u.IsWindowVisible(h) and _class(u, h) in ("Static", "Edit", "RichEdit20W", "RICHEDIT50W"):
                t = _win_text(u, h).strip()
                if t and len(t) > 2:
                    parts.append(t)
        except Exception:  # noqa: BLE001
            pass
        return True
    u.EnumChildWindows(hwnd, proc(each), 0)
    if not parts:  # newer dialogs (DirectUI) don't have labels: ask UI Automation for the visible text
        try:
            import screenfind

            def work(uia, UIA):
                root = uia.ElementFromHandle(hwnd)
                arr = root.FindAll(UIA.TreeScope_Descendants, uia.CreatePropertyCondition(30003, 50020))  # Text
                return [arr.GetElement(i).CurrentName for i in range(min(arr.Length, 20))]
            parts = [t for t in (screenfind._run(work, 1.2) or []) if t and len(t) > 2]
        except Exception:  # noqa: BLE001
            parts = []
    return "\n".join(dict.fromkeys(parts))[:3000]


class ErrorWatch:
    def __init__(self, root, on_explain, enabled=lambda: True):
        self.root, self.on_explain, self.enabled = root, on_explain, enabled
        self.chip = None
        self.for_hwnd = None
        self.ignored = set()  # dialogs you closed the chip on
        self._q = []
        threading.Thread(target=self._loop, daemon=True).start()
        self._pump()

    # ---------- background: look at the window in front ----------
    def _loop(self):
        import ctypes
        from ctypes import wintypes

        u = ctypes.windll.user32
        me = os.getpid()
        while True:
            time.sleep(POLL_S)
            try:
                if not self.enabled():
                    if self.for_hwnd:
                        self._q.append(("hide",))
                    continue
                h = u.GetForegroundWindow()
                if self.for_hwnd and (not u.IsWindow(self.for_hwnd) or not u.IsWindowVisible(self.for_hwnd)):
                    self._q.append(("hide",))  # the error was closed
                if not h or h == self.for_hwnd or h in self.ignored:
                    continue
                pid = wintypes.DWORD()
                u.GetWindowThreadProcessId(h, ctypes.byref(pid))
                if pid.value == me:
                    continue
                cls = _class(u, h)
                title = _win_text(u, h)
                r = wintypes.RECT()
                u.GetWindowRect(h, ctypes.byref(r))
                w, hh = r.right - r.left, r.bottom - r.top
                small = w < 900 and hh < 650  # a pop-up, not a whole app window
                if not small or cls not in ("#32770", "NUIDialog", "Windows.UI.Core.CoreWindow") and \
                        not ERROR_WORDS.search(title):
                    continue
                text = dialog_text(h) if cls == "#32770" or ERROR_WORDS.search(title) else ""
                if not ERROR_WORDS.search(title + "\n" + text):
                    continue
                self._q.append(("show", h, (r.left, r.top, r.right, r.bottom), title, text))
            except Exception:  # noqa: BLE001
                continue

    # ---------- UI thread ----------
    def _pump(self):
        try:
            while self._q:
                msg = self._q.pop(0)
                if msg[0] == "hide":
                    self.hide()
                else:
                    self.show(*msg[1:])
        except Exception:  # noqa: BLE001
            pass
        self.root.after(150, self._pump)

    def show(self, hwnd, rect, title, text):
        import winutil
        from theme import C

        self.hide()
        self.for_hwnd = hwnd
        c = self.chip = tk.Toplevel(self.root)
        c.overrideredirect(True)
        c.attributes("-topmost", True)
        c.configure(bg=C["accent"])
        k = winutil.dpi_scale()
        b = tk.Label(c, text="  ✨ Explain this error  ", bg=C["accent"], fg="#FFFFFF",
                     font=("Segoe UI Semibold", 9), cursor="hand2", pady=int(3 * k))
        b.pack(side="left")
        x = tk.Label(c, text=" ✕ ", bg=C["accent"], fg="#DDE6FF", font=("Segoe UI", 9), cursor="hand2")
        x.pack(side="left")
        b.bind("<Button-1>", lambda e: self._explain(title, text))
        x.bind("<Button-1>", lambda e: (self.ignored.add(hwnd), self.hide()))
        c.update_idletasks()
        cw = c.winfo_reqwidth()
        gx = max(0, rect[2] - cw)
        gy = rect[1] - c.winfo_reqheight() - int(4 * k)
        if gy < 0:
            gy = rect[3] + int(4 * k)
        c.geometry(f"+{gx}+{gy}")
        try:
            winutil.make_no_activate(c)  # clicking it doesn't take focus away from the error
            winutil.exclude_from_capture(c)
        except Exception:  # noqa: BLE001
            pass

    def hide(self):
        if self.chip is not None:
            try:
                self.chip.destroy()
            except Exception:  # noqa: BLE001
                pass
        self.chip = None
        self.for_hwnd = None

    def _explain(self, title, text):
        hw = self.for_hwnd
        self.hide()
        if hw:
            self.ignored.add(hw)
        msg = (title.strip() + "\n" + text.strip()).strip()
        if msg:
            q = ("Explain this error message in simple words: what went wrong, and exactly how to fix it, step by "
                 "step (if it's a known Windows or app error, say the usual fix). Keep it short.\n\n"
                 f"\"\"\"\n{msg}\n\"\"\"")
        else:
            q = "Explain the error message on my screen: what went wrong and exactly how to fix it, step by step."
        self.on_explain(q)
