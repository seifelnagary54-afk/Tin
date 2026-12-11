"""The command bar (Ctrl+Alt+Space, Space) and the little answer cards.

Command bar: a search-style bar in the middle of the screen. As you type it suggests commands and your
recent requests; arrow keys pick one, Enter runs it, Esc closes.

Card: a small rounded card (weather, prayer times, timers...) that pops up in the corner for a few seconds.
"""
import tkinter as tk

import winutil
from theme import C

COMMANDS = [
    ("", "What time is it?"),
    ("", "What's the weather?"),
    ("", "When is the next prayer?"),
    ("", "Set a timer for 10 minutes"),
    ("", "Remind me in 30 minutes to "),
    ("", "Open "),
    ("", "Draw and explain how  works"),
    ("", "Draw a chart of "),
    ("", "Summarise the PDF "),
    ("", "What's new in my inbox?"),
    ("", "Draft a reply to email 1 saying "),
    ("", "Find the file "),
    ("", "Start live translation"),
    ("", "Record a routine (watch me)"),
    ("", "Pause the music"),
    ("", "Take a screenshot"),
    ("", "Remember that "),
    ("", "Stop"),
]


def _icon_font(root):
    return winutil.icon_font(root)


class CommandBar:
    def _paste_file(self, e=None):
        """Ctrl+V with a PDF / picture copied in File Explorer: solve it (normal text pastes as usual)."""
        try:
            import os

            import pdffill
            files = [p for p in pdffill.clipboard_files() if os.path.splitext(p)[1].lower() in pdffill.SOLVABLE]
        except Exception:  # noqa: BLE001
            return None
        if not files:
            return None
        extra = self.var.get().strip()
        self.close()
        pdffill.run(self.app, files[0], extra)
        return "break"

    def __init__(self, app):
        self.app = app
        self.root = app.root
        self.win = None
        self.prev_hwnd = 0
        self.sel = 0
        self.items = []

    # ----- data -----
    def _recent(self):
        seen, out = set(), []
        hist = getattr(self.app.window, "_history", [])
        for who, text in reversed(hist):
            t = text.split("\n")[0].strip()
            if who == "you" and t and t.lower() not in seen and len(t) < 90:
                seen.add(t.lower())
                out.append(("", t))
            if len(out) >= 6:
                break
        return out

    def _routines(self):
        try:
            import tools_extra

            return [("", f"Run my {n} routine") for n in list(tools_extra.routines())[:5]]
        except Exception:
            return []

    def _filter(self, q):
        q = (q or "").strip().lower()
        pool = self._recent() + self._routines() + COMMANDS
        if not q:
            return pool[:8]
        words = q.split()
        hits = [(i, t) for i, t in pool if all(w in t.lower() for w in words)]
        out = [("", f"Ask Tin: {q}")] if q else []
        seen = set()
        for i, t in hits:
            if t.lower() not in seen:
                seen.add(t.lower())
                out.append((i, t))
        return out[:8]

    # ----- window -----
    def open(self):
        from theme import FONT

        if self.win is not None and self.win.winfo_exists():
            self._focus()
            return
        self.prev_hwnd = winutil.foreground_window()
        k = winutil.dpi_scale()
        self.k = k
        w = self.win = tk.Toplevel(self.root)
        w.overrideredirect(True)
        w.attributes("-topmost", True)
        w.configure(bg=C["border"])
        inner = tk.Frame(w, bg=C["card"], padx=int(16 * k), pady=int(12 * k))
        inner.pack(padx=1, pady=1)
        row = tk.Frame(inner, bg=C["card"])
        row.pack(fill="x")
        tk.Label(row, text="", bg=C["card"], fg=C["accent2"], font=(_icon_font(self.root), 14)).pack(side="left")
        self.var = tk.StringVar()
        self.entry = tk.Entry(row, textvariable=self.var, width=52, bg=C["card"], fg=C["text"], relief="flat",
                              insertbackground=C["accent2"], font=("Segoe UI Variable Display", 15))
        self.entry.pack(side="left", padx=(10, 0), ipady=4)
        tk.Label(row, text="Esc", bg=C["card"], fg=C["muted"], font=("Segoe UI", 8)).pack(side="right")
        tk.Frame(inner, bg=C["border"], height=1).pack(fill="x", pady=(8, 4))
        self.list = tk.Frame(inner, bg=C["card"])
        self.list.pack(fill="x")
        self.hint = tk.Label(inner, text="↑ ↓ choose · Enter run · Tab fill in", bg=C["card"], fg=C["muted"],
                             font=("Segoe UI", 8))
        self.hint.pack(anchor="e", pady=(4, 0))
        self.var.trace_add("write", lambda *_: (setattr(self, "sel", 0), self._refresh()))
        self.entry.bind("<Return>", self._run)
        self.entry.bind("<Escape>", lambda e: self.close(restore=True))
        self.entry.bind("<Down>", lambda e: self._move(1))
        self.entry.bind("<Up>", lambda e: self._move(-1))
        self.entry.bind("<Tab>", self._fill)
        self.entry.bind("<Control-v>", self._paste_file)
        w.bind("<FocusOut>", lambda e: self.root.after(150, self._maybe_close))
        self._refresh()
        w.update_idletasks()
        winutil.polish(w, inner, C["accent"])
        mx, my = winutil.cursor_pos()
        l, t, r, b = winutil.monitor_rect_at(mx, my)
        ww = w.winfo_reqwidth()
        w.geometry(f"+{l + (r - l - ww) // 2}+{t + int((b - t) * 0.22)}")
        winutil.exclude_from_capture(w)
        winutil.fade_in(w, 120)
        self._focus()
        self.root.after(120, self._focus)

    def _focus(self):
        try:
            winutil.force_focus(self.win)
            self.win.focus_force()
            self.entry.focus_set()
        except Exception:
            pass

    def _maybe_close(self):
        try:
            if self.win is not None and self.win.focus_get() is None:
                self.close()
        except Exception:
            self.close()

    def close(self, restore=False):
        if self.win is not None:
            try:
                self.win.destroy()
            except Exception:
                pass
        self.win = None
        if restore and self.prev_hwnd:
            winutil.focus_window(self.prev_hwnd)

    def _refresh(self):
        for c in self.list.winfo_children():
            c.destroy()
        self.items = self._filter(self.var.get())
        self.sel = min(self.sel, max(0, len(self.items) - 1))
        ifont = _icon_font(self.root)
        self.rows = []
        for n, (icon, text) in enumerate(self.items):
            on = n == self.sel
            bg = C["card2"] if on else C["card"]
            r = tk.Frame(self.list, bg=bg, padx=8, pady=5, cursor="hand2")
            r.pack(fill="x")
            tk.Label(r, text=icon, bg=bg, fg=C["accent2"] if on else C["muted"], font=(ifont, 11),
                     width=2).pack(side="left")
            tk.Label(r, text=text, bg=bg, fg=C["text"], font=("Segoe UI", 10), anchor="w").pack(side="left", padx=6)
            for wdg in (r,) + tuple(r.winfo_children()):
                wdg.bind("<Button-1>", lambda e, i=n: (self._set(i), self._run()))
            self.rows.append(r)

    def _set(self, i):
        self.sel = i
        self._refresh()

    def _move(self, d):
        if self.items:
            self.sel = (self.sel + d) % len(self.items)
            self._refresh()
        return "break"

    def _fill(self, _e=None):
        if self.items:
            t = self.items[self.sel][1]
            if t.startswith("Ask Tin: "):
                t = t[9:]
            self.var.set(t)
            self.entry.icursor("end")
            if "  " in t:  # "Draw and explain how  works": put the cursor in the gap
                self.entry.icursor(t.index("  ") + 1)
        return "break"

    def _run(self, _e=None):
        typed = (self.var.get() or "").strip()
        if not self.items:
            text = typed
        else:
            pick = self.items[self.sel][1]
            if pick.startswith("Ask Tin: "):
                text = typed
            elif pick.endswith(" ") or "  " in pick:  # a template like "Open ": fill it in first
                self._fill()
                return "break"
            else:
                text = pick
        if not text:
            return "break"
        self.close(restore=True)
        low = text.lower()
        if low.startswith("record a routine"):
            self.app.toggle_watch()
        elif low.startswith("start live translation"):
            self.app.toggle_live()
        elif low.startswith("ask about part of the screen"):
            self.root.after(250, self.app.area.start)
        elif low.startswith("smart reply"):
            self.app.smart_reply()
        elif low == "daily brief":
            self.app.daily_brief(force=True)
        elif low.startswith("school mode"):
            self.app.toggle_stealth()
        elif low == "stop":
            self.app.stop()
        else:
            self.root.after(150, lambda: self.app.ask(text))
        return "break"


class Card:
    """A small answer card in the corner of the screen (weather, prayer times, timers...)."""

    def __init__(self, root):
        self.root = root
        self.win = None
        self._job = None

    def show(self, icon, title, lines, seconds=12, highlight=None):
        if self.win is not None:
            try:
                self.win.destroy()
            except Exception:
                pass
        k = winutil.dpi_scale()
        w = self.win = tk.Toplevel(self.root)
        w.overrideredirect(True)
        w.attributes("-topmost", True)
        w.configure(bg=C["border"])
        inner = tk.Frame(w, bg=C["card"], padx=int(16 * k), pady=int(12 * k))
        inner.pack(padx=1, pady=1)
        top = tk.Frame(inner, bg=C["card"])
        top.pack(fill="x")
        tk.Label(top, text=icon, bg=C["card"], fg=C["accent2"], font=(winutil.icon_font(self.root), 18)).pack(side="left")
        tk.Label(top, text=title, bg=C["card"], fg=C["text"], font=("Segoe UI Semibold", 11)).pack(side="left", padx=8)
        x = tk.Label(top, text="✕", bg=C["card"], fg=C["muted"], font=("Segoe UI", 9), cursor="hand2")
        x.pack(side="right")
        x.bind("<Button-1>", lambda e: self.close())
        for ln in lines[:8]:
            hot = highlight and highlight in ln
            tk.Label(inner, text=ln, bg=C["card"], fg=C["accent2"] if hot else C["text"],
                     font=("Segoe UI Semibold" if hot else "Segoe UI", 10), anchor="w", justify="left",
                     wraplength=int(300 * k)).pack(fill="x", pady=1)
        w.update_idletasks()
        winutil.polish(w, inner)
        mx, my = winutil.cursor_pos()
        l, t, r, b = winutil.monitor_rect_at(mx, my)
        ww, wh = w.winfo_reqwidth(), w.winfo_reqheight()
        w.geometry(f"+{r - ww - int(20 * k)}+{b - wh - int(70 * k)}")
        winutil.make_no_activate(w)
        winutil.exclude_from_capture(w)
        winutil.fade_in(w, 140)
        if self._job:
            try:
                self.root.after_cancel(self._job)
            except Exception:
                pass
        self._job = self.root.after(int(seconds * 1000), self.close)

    def close(self):
        if self.win is not None:
            try:
                self.win.destroy()
            except Exception:
                pass
        self.win = None
