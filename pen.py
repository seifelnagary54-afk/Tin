"""Pen: draw on your screen yourself - pen, highlighter, arrows and boxes - with a small toolbar.

Open it with the Pen button, the tray, or by saying "pen" / "let me draw on the screen".
  P pen · H highlighter · A arrow · B box · 1-5 colours · Ctrl+Z undo · C clear · M mouse (click your apps) · Esc close
The highlighter snaps to the exact words you drag over (in web pages, Word, PDFs...), and straightens itself
elsewhere. Tin can see what you draw, so you can circle something and ask "what's this?".

How it works: a nearly invisible window catches the mouse; the ink is drawn on two click-through windows above
it (one solid, one see-through for the highlighter). Esc or ✕ removes everything.
"""
import math
import threading
import tkinter as tk

import winutil
from theme import C, FONT_B, FONT_S

KEY = "#010203"
COLOURS = [("Red", "#FF3B4A"), ("Yellow", "#FFD60A"), ("Blue", "#3B8BFF"), ("Green", "#2FD27A"), ("White", "#FFFFFF")]
TOOLS = [("pen", "", "Pen (P)"), ("marker", "", "Highlighter (H)"), ("arrow", "", "Arrow (A)"),
         ("box", "", "Box (B)")]


def _layer(root, geo, alpha=None):
    w = tk.Toplevel(root)
    w.overrideredirect(True)
    w.attributes("-topmost", True)
    w.configure(bg=KEY)
    try:
        w.attributes("-transparentcolor", KEY)
    except tk.TclError:
        pass
    if alpha is not None:
        w.attributes("-alpha", alpha)
    w.geometry(geo)
    cv = tk.Canvas(w, bg=KEY, highlightthickness=0, bd=0)
    cv.pack(fill="both", expand=True)
    w.update_idletasks()
    winutil.make_click_through(w)
    return w, cv


class Pen:
    def __init__(self, root, on_close=None):
        self.root, self.on_close = root, on_close
        self.win = None
        self.tool, self.colour = "pen", COLOURS[0][1]
        self.strokes = []  # each: list of (canvas, item)
        self.mouse_mode = False

    @property
    def active(self):
        return self.win is not None

    # ---------- open / close ----------
    def open(self):
        if self.win is not None:
            self.set_mouse_mode(False)
            return
        k = self.k = winutil.dpi_scale()
        mx, my = winutil.cursor_pos()
        l, t, r, b = winutil.monitor_rect_at(mx, my)
        self.origin = (l, t)
        self.size = (r - l, b - t)
        geo = f"{r - l}x{b - t}+{l}+{t}"
        # 1) catches the mouse: almost invisible (1% black), hidden from screenshots
        self.win = tk.Toplevel(self.root)
        self.win.overrideredirect(True)
        self.win.attributes("-topmost", True)
        self.win.configure(bg="#000000", cursor="pencil")
        self.win.attributes("-alpha", 0.01)
        self.win.geometry(geo)
        self.win.update_idletasks()
        winutil.exclude_from_capture(self.win)
        # 2) see-through highlighter ink, 3) solid ink (both visible to Tin's screenshots on purpose)
        self.mwin, self.mcv = _layer(self.root, geo, alpha=0.42)
        self.iwin, self.icv = _layer(self.root, geo)
        self._toolbar()
        for w in (self.win, self.mwin, self.iwin, self.bar):
            w.lift()
        for w in (self.win, self.bar):
            w.bind("<Escape>", lambda e: self.close())
            w.bind("<Control-z>", lambda e: self.undo())
            w.bind("<Control-Z>", lambda e: self.undo())
            for key, tool in (("p", "pen"), ("h", "marker"), ("a", "arrow"), ("b", "box")):
                w.bind(key, lambda e, tool=tool: self.set_tool(tool))
            w.bind("c", lambda e: self.clear())
            w.bind("m", lambda e: self.set_mouse_mode(not self.mouse_mode))
            for n in range(len(COLOURS)):
                w.bind(str(n + 1), lambda e, n=n: self.set_colour(COLOURS[n][1]))
        self.win.bind("<ButtonPress-1>", self._down)
        self.win.bind("<B1-Motion>", self._move)
        self.win.bind("<ButtonRelease-1>", self._up)
        self.win.bind("<Button-3>", lambda e: self.undo())  # right-click = undo
        self._keep_on_top()
        try:
            winutil.force_focus(self.win)
        except Exception:  # noqa: BLE001
            self.win.focus_force()

    def close(self):
        for w in ("win", "mwin", "iwin", "bar"):
            try:
                getattr(self, w).destroy()
            except Exception:  # noqa: BLE001
                pass
        self.win = None
        self.strokes = []
        self.mouse_mode = False
        if self.on_close:
            self.on_close()

    def _keep_on_top(self):
        if self.win is None:
            return
        try:  # (other topmost windows - Tin's bubble, popups - shouldn't end up above the pen)
            if not self.mouse_mode:
                self.win.attributes("-topmost", True)
            for w in (self.mwin, self.iwin, self.bar):
                w.attributes("-topmost", True)
            self.bar.lift()
        except Exception:  # noqa: BLE001
            return
        self.root.after(1500, self._keep_on_top)

    # ---------- toolbar ----------
    def _toolbar(self):
        k = self.k
        b = self.bar = tk.Toplevel(self.root)
        b.overrideredirect(True)
        b.attributes("-topmost", True)
        b.configure(bg=C["border"])
        inner = tk.Frame(b, bg=C["card"], padx=int(6 * k), pady=int(5 * k))
        inner.pack(padx=1, pady=1)
        icon = ("Segoe MDL2 Assets", 13)
        self.tool_btns, self.col_btns = {}, {}

        def btn(parent, text, cmd, tip, font=icon, fg=None):
            x = tk.Label(parent, text=text, bg=C["card"], fg=fg or C["text"], font=font, padx=int(7 * k),
                         pady=int(3 * k), cursor="hand2")
            x.pack(side="left", padx=1)
            x.bind("<Button-1>", lambda e: cmd())
            x.bind("<Enter>", lambda e: (x.config(bg=C["card2"]) if x.cget("bg") == C["card"] else None,
                                         self._tip(tip)))
            x.bind("<Leave>", lambda e: (x.config(bg=C["card"]) if x.cget("bg") == C["card2"] else None,
                                         self._tip("")))
            return x

        grip = tk.Label(inner, text="", bg=C["card"], fg=C["muted"], font=icon, cursor="fleur")
        grip.pack(side="left", padx=(0, 4))
        grip.bind("<ButtonPress-1>", self._grab)
        grip.bind("<B1-Motion>", self._drag_bar)
        for name, glyph, tip in TOOLS:
            self.tool_btns[name] = btn(inner, glyph, lambda n=name: self.set_tool(n), tip)
        tk.Frame(inner, bg=C["border"], width=1).pack(side="left", fill="y", padx=5)
        for n, (cname, hexc) in enumerate(COLOURS):
            x = tk.Label(inner, text="●", bg=C["card"], fg=hexc, font=("Segoe UI", 15), padx=2, cursor="hand2")
            x.pack(side="left")
            x.bind("<Button-1>", lambda e, h=hexc: self.set_colour(h))
            x.bind("<Enter>", lambda e, t=f"{cname} ({n + 1})": self._tip(t))
            x.bind("<Leave>", lambda e: self._tip(""))
            self.col_btns[hexc] = x
        tk.Frame(inner, bg=C["border"], width=1).pack(side="left", fill="y", padx=5)
        btn(inner, "", self.undo, "Undo (Ctrl+Z / right-click)")
        btn(inner, "", self.clear, "Clear all (C)")
        self.mouse_btn = btn(inner, "", lambda: self.set_mouse_mode(not self.mouse_mode),
                             "Mouse: click your apps, drawings stay (M)")
        btn(inner, "", self.close, "Close and remove drawings (Esc)", fg=C["red"])
        self.tipl = tk.Label(b, text="", bg=C["card"], fg=C["muted"], font=FONT_S)
        b.update_idletasks()
        w = b.winfo_reqwidth()
        x = self.origin[0] + (self.size[0] - w) // 2
        b.geometry(f"+{x}+{self.origin[1] + int(14 * k)}")
        winutil.exclude_from_capture(b)
        try:
            winutil.make_no_activate(b)
        except Exception:  # noqa: BLE001
            pass
        self._refresh()

    def _tip(self, text):
        try:
            if text:
                self.tipl.config(text=text)
                self.tipl.pack(fill="x")
            else:
                self.tipl.pack_forget()
        except Exception:  # noqa: BLE001
            pass

    def _grab(self, e):
        self._gx, self._gy = e.x_root - self.bar.winfo_x(), e.y_root - self.bar.winfo_y()

    def _drag_bar(self, e):
        self.bar.geometry(f"+{e.x_root - self._gx}+{e.y_root - self._gy}")

    def _refresh(self):
        for n, x in self.tool_btns.items():
            on = n == self.tool and not self.mouse_mode
            x.config(bg=C["accent"] if on else C["card"], fg=C["ink"] if on else C["text"])
        for h, x in self.col_btns.items():
            x.config(text="⬤" if h == self.colour else "●")
        self.mouse_btn.config(bg=C["accent"] if self.mouse_mode else C["card"],
                              fg=C["ink"] if self.mouse_mode else C["text"])

    def set_tool(self, name):
        self.tool = name
        if name == "marker" and self.colour in ("#FF3B4A", "#FFFFFF"):
            self.colour = "#FFD60A"  # a highlighter is yellow unless you pick another colour
        self.set_mouse_mode(False)

    def set_colour(self, hexc):
        self.colour = hexc
        self._refresh()

    def set_mouse_mode(self, on):
        """On: the drawings stay but clicks go to your apps. Off: draw again."""
        self.mouse_mode = on
        if self.win is not None:
            if on:
                self.win.withdraw()
            else:
                self.win.deiconify()
                self.win.attributes("-topmost", True)
                for w in (self.mwin, self.iwin, self.bar):
                    w.lift()
                try:
                    winutil.force_focus(self.win)
                except Exception:  # noqa: BLE001
                    pass
        self._refresh()

    # ---------- drawing ----------
    def _w(self):
        return {"pen": 4, "arrow": 5, "box": 4, "marker": 20}[self.tool] * self.k

    def _down(self, e):
        self.p0 = (e.x, e.y)
        self.pts = [e.x, e.y]
        self.cur = []
        w = self._w()
        if self.tool == "marker":
            it = self.mcv.create_line(e.x, e.y, e.x + 1, e.y, fill=self.colour, width=w, capstyle="butt")
            self.cur = [(self.mcv, it)]
        elif self.tool == "pen":
            it = self.icv.create_line(e.x, e.y, e.x + 1, e.y + 1, fill=self.colour, width=w, capstyle="round",
                                      joinstyle="round", smooth=True)
            self.cur = [(self.icv, it)]
        elif self.tool == "arrow":
            it = self.icv.create_line(e.x, e.y, e.x, e.y, fill=self.colour, width=w, capstyle="round", arrow="last",
                                      arrowshape=(16 * self.k, 20 * self.k, 7 * self.k))
            self.cur = [(self.icv, it)]
        elif self.tool == "box":
            it = self.icv.create_rectangle(e.x, e.y, e.x, e.y, outline=self.colour, width=w)
            self.cur = [(self.icv, it)]

    def _move(self, e):
        if not getattr(self, "cur", None):
            return
        cv, it = self.cur[0]
        if self.tool in ("pen", "marker"):
            lx, ly = self.pts[-2], self.pts[-1]
            if (e.x - lx) ** 2 + (e.y - ly) ** 2 < 4:
                return
            self.pts += [e.x, e.y]
            cv.coords(it, *self.pts)
        elif self.tool == "arrow":
            cv.coords(it, self.p0[0], self.p0[1], e.x, e.y)
        elif self.tool == "box":
            cv.coords(it, self.p0[0], self.p0[1], e.x, e.y)

    def _up(self, e):
        if not getattr(self, "cur", None):
            return
        stroke, self.cur = self.cur, []
        p0, p1 = self.p0, (e.x, e.y)
        moved = math.hypot(p1[0] - p0[0], p1[1] - p0[1])
        if self.tool in ("arrow", "box") and moved < 6:
            for cv, it in stroke:
                cv.delete(it)
            return
        self.strokes.append(stroke)
        if self.tool == "marker":
            self._tidy_marker(stroke)

    def _tidy_marker(self, stroke):
        """Make a highlighter stroke neat: snap to the exact words under it if it can, else straighten it."""
        cv, it = stroke[0]
        xs, ys = self.pts[0::2], self.pts[1::2]
        x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
        if x1 - x0 < 8 or (y1 - y0) > 0.35 * (x1 - x0) + 12:
            return  # not a sideways stroke: leave it as drawn
        ymid = sum(ys) / len(ys)
        cv.coords(it, x0, ymid, x1, ymid)  # straight right away
        ox, oy = self.origin
        a, b = (xs[0] + ox, ys[0] + oy), (xs[-1] + ox, ys[-1] + oy)
        box = {}

        def find():
            try:
                import screenfind

                box["r"] = screenfind.text_span(a, b)
            except Exception:  # noqa: BLE001
                box["r"] = None
            box["done"] = True
        threading.Thread(target=find, daemon=True).start()
        colour = self.colour

        def apply(tries=0):
            if self.win is None or stroke not in self.strokes:
                return
            if not box.get("done"):
                if tries < 30:
                    self.root.after(50, lambda: apply(tries + 1))
                return
            rects = box.get("r")
            if not rects:
                return
            cv.delete(it)
            stroke.clear()
            pad = 1 * self.k
            for l, t, r, bt in rects[:20]:
                stroke.append((self.mcv, self.mcv.create_rectangle(l - ox - pad, t - oy - pad, r - ox + pad,
                                                                    bt - oy + pad, fill=colour, outline="")))
        apply()

    def add_sketch(self, shape):
        """Tin draws a picture into your pen drawing (so you can undo it or draw on it)."""
        if self.win is None:
            return False
        import overlay

        ox, oy = self.origin
        paths = [dict(p, pts=[(x - ox, y - oy) for x, y in p["pts"]]) for p in shape.get("paths", [])]
        stroke = []
        self.strokes.append(stroke)
        overlay.draw_paths(self.icv, self.root, paths, self.k, alive=lambda: self.win is not None,
                           on_item=lambda it: stroke.append((self.icv, it)))
        return True

    def undo(self):
        if self.strokes:
            for cv, it in self.strokes.pop():
                cv.delete(it)

    def clear(self):
        while self.strokes:
            self.undo()
