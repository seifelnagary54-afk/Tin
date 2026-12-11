"""Small styled building blocks for the windows."""
import tkinter as tk
from tkinter import ttk

from theme import C, FONT, FONT_B, FONT_S


def setup_ttk(root):
    st = ttk.Style(root)
    try:
        st.theme_use("clam")
    except tk.TclError:
        pass
    st.configure("TCombobox", fieldbackground=C["card2"], background=C["card2"], foreground=C["text"],
                 arrowcolor=C["text"], bordercolor=C["border"], lightcolor=C["card2"], darkcolor=C["card2"])
    st.map("TCombobox", fieldbackground=[("readonly", C["card2"])], foreground=[("readonly", C["text"])],
           selectbackground=[("readonly", C["card2"])], selectforeground=[("readonly", C["text"])])
    root.option_add("*TCombobox*Listbox.background", C["card2"])
    root.option_add("*TCombobox*Listbox.foreground", C["text"])
    root.option_add("*TCombobox*Listbox.selectBackground", C["accent"])
    st.configure("TCombobox", padding=(8, 4), arrowsize=12, bordercolor=C["card2"], arrowcolor=C["muted"])
    st.map("TCombobox", bordercolor=[("focus", C["accent"]), ("hover", C["border"])],
           arrowcolor=[("hover", C["text"])], background=[("hover", C["card2"])])
    # slim scrollbars without arrows (just a thumb that blends into the dark window)
    try:
        st.layout("Vertical.TScrollbar", [("Vertical.Scrollbar.trough", {"sticky": "ns", "children": [
            ("Vertical.Scrollbar.thumb", {"expand": "1", "sticky": "nswe"})]})])
    except tk.TclError:
        pass
    st.configure("Vertical.TScrollbar", background=C["card2"], troughcolor=C["bg"], bordercolor=C["bg"],
                 lightcolor=C["card2"], darkcolor=C["card2"], arrowcolor=C["muted"], gripcount=0, width=8)
    st.map("Vertical.TScrollbar", background=[("active", C["border"]), ("pressed", C["muted"])])


_IMGS = {}


def _smooth(key, w, h, paint):
    """A smooth (anti-aliased) picture: drawn 4x bigger, shrunk, cached (Tk's own shapes are jagged)."""
    from PIL import Image, ImageDraw, ImageTk

    im = _IMGS.get(key)
    if im is None:
        ss = 4
        w, h = max(1, int(w)), max(1, int(h))
        big = Image.new("RGBA", (w * ss, h * ss), (0, 0, 0, 0))
        paint(ImageDraw.Draw(big), ss, w * ss, h * ss)
        im = ImageTk.PhotoImage(big.resize((w, h), Image.LANCZOS))
        _IMGS[key] = im
    return im


def _pill(w, h, fill, r=None):
    rr = h // 2 if r is None else r
    return _smooth(("pill", w, h, fill, rr), w, h,
                   lambda d, ss, W, H: d.rounded_rectangle([0, 0, W - 1, H - 1], rr * ss, fill=fill))


def _parent_bg(master):
    try:
        return master.cget("bg")
    except Exception:  # noqa: BLE001  (ttk widgets have no bg)
        return C["bg"]


class Btn(tk.Label):
    """Flat rounded-looking button made from a Label (looks the same on every Windows version)."""

    KINDS = {
        "primary": (C["accent"], C["ink"], "#4A7FFF"),
        "secondary": (C["card2"], C["text"], C["border"]),
        "danger": (C["red"], C["ink"], "#F06A6E"),
        "ghost": (C["card"], C["muted"], C["card2"]),
    }

    def __init__(self, master, text, command=None, kind="primary", **kw):
        bg, fg, hover = self.KINDS[kind]
        if kind == "ghost":
            bg = _parent_bg(master)
        self._pad = [kw.pop("padx", 14), kw.pop("pady", 7)]
        self._fill = bg
        self._ready = False
        super().__init__(master, text=text, bg=_parent_bg(master), fg=fg, font=FONT_B, compound="center",
                         padx=0, pady=0, bd=0, cursor="hand2", **kw)
        self._ready = True
        self._bg, self._fg, self._hover, self.command = bg, fg, hover, command
        self.enabled = True
        self._paint()
        self.bind("<Enter>", lambda e: self.enabled and self.config(bg=self._hover))
        self.bind("<Leave>", lambda e: self.config(bg=self._bg))
        self.bind("<Button-1>", self._click)

    def _paint(self):
        """A smooth pill behind the text (the label's own background stays the parent's colour)."""
        import tkinter.font as tkfont

        try:
            f = tkfont.Font(font=tk.Label.cget(self, "font"))
            text = tk.Label.cget(self, "text")
            tw = f.measure(text) if text else 0
            w, h = tw + 2 * int(self._pad[0]), f.metrics("linespace") + 2 * int(self._pad[1])
            tk.Label.configure(self, image=_pill(w, h, self._fill, min(h // 2, 10)))
        except Exception:  # noqa: BLE001
            pass

    def configure(self, cnf=None, **kw):
        """bg sets the pill's colour (so older code like .config(bg=...) keeps working)."""
        if cnf:
            kw.update(cnf)
        if not getattr(self, "_ready", False):
            return tk.Label.configure(self, **kw)
        fill = kw.pop("bg", kw.pop("background", None))
        if "padx" in kw:
            self._pad[0] = kw.pop("padx")
        if "pady" in kw:
            self._pad[1] = kw.pop("pady")
        out = tk.Label.configure(self, **kw) if kw else None
        if fill is not None:
            self._fill = fill
        if fill is not None or any(k in kw for k in ("text", "font")) or not kw:
            self._paint()
        return out

    config = configure

    def _click(self, _e):
        if self.enabled and self.command:
            self.command()

    def set_enabled(self, on):
        self.enabled = on
        self.config(fg=self._fg if on else C["muted"], cursor="hand2" if on else "arrow")


def label(master, text, kind="body", **kw):
    fonts = {"body": FONT, "bold": FONT_B, "small": FONT_S}
    fg = kw.pop("fg", C["muted"] if kind == "small" else C["text"])
    bg = kw.pop("bg", master.cget("bg"))
    return tk.Label(master, text=text, font=fonts.get(kind, kind), fg=fg, bg=bg, justify="left", anchor="w", **kw)


def entry(master, width=40, show=None):
    e = tk.Entry(master, width=width, bg=C["card2"], fg=C["text"], insertbackground=C["text"], relief="flat",
                 font=FONT, show=show or "", highlightthickness=1, highlightbackground=C["border"],
                 highlightcolor=C["accent"])
    return e


def card(master, **kw):
    return tk.Frame(master, bg=C["card"], padx=kw.pop("padx", 16), pady=kw.pop("pady", 14),
                    highlightthickness=1, highlightbackground=C["border"], **kw)


class Toggle(tk.Frame):
    """A smooth on/off switch with its text (click either). Works with the same BooleanVar as a checkbox."""
    W, H = 34, 18

    def __init__(self, master, text, var):
        bg = _parent_bg(master)
        super().__init__(master, bg=bg, cursor="hand2")
        self.var = var
        self.pos = 1.0 if var.get() else 0.0
        self.sw = tk.Label(self, bg=bg, bd=0)
        self.sw.pack(side="left", padx=(0, 10), pady=3)
        self.lbl = tk.Label(self, text=text, bg=bg, fg=C["text"], font=FONT, anchor="w", justify="left")
        self.lbl.pack(side="left")
        for w in (self, self.sw, self.lbl):
            w.bind("<Button-1>", lambda e: self.var.set(not self.var.get()))
        try:
            var.trace_add("write", lambda *_: self._animate())
        except Exception:  # noqa: BLE001
            pass
        self._draw()

    def _img(self, pos):
        on_col, off_col = C["accent"], C["border"]
        pos = round(pos * 6) / 6

        def paint(d, ss, W, H):
            t = pos
            a, b = [int(off_col[i:i + 2], 16) for i in (1, 3, 5)], [int(on_col[i:i + 2], 16) for i in (1, 3, 5)]
            track = tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))
            d.rounded_rectangle([0, 0, W - 1, H - 1], H // 2, fill=track)
            r = H / 2 - 2.5 * ss
            cx = H / 2 + (W - H) * t
            d.ellipse([cx - r, H / 2 - r, cx + r, H / 2 + r], fill=(255, 255, 255))
        return _smooth(("tog", pos, on_col, off_col), self.W, self.H, paint)

    def _draw(self):
        self.sw.configure(image=self._img(self.pos))

    def _animate(self):
        want = 1.0 if self.var.get() else 0.0
        if abs(self.pos - want) < 0.01:
            self.pos = want
            self._draw()
            return
        self.pos += (1 / 6) if want > self.pos else -(1 / 6)
        self.pos = max(0.0, min(1.0, self.pos))
        self._draw()
        self.after(16, self._animate)

    def config(self, cnf=None, **kw):  # (text / state like a checkbox)
        if cnf:
            kw.update(cnf)
        if "text" in kw:
            self.lbl.configure(text=kw.pop("text"))
        if kw.get("state") == "disabled":
            self.lbl.configure(fg=C["muted"])
        elif kw.get("state") == "normal":
            self.lbl.configure(fg=C["text"])
        kw.pop("state", None)
        if kw:
            super().configure(**kw)

    configure = config


def check(master, text, var):
    try:
        return Toggle(master, text, var)
    except Exception:  # noqa: BLE001  (never let a nicer switch stop the window from opening)
        return tk.Checkbutton(master, text=text, variable=var, bg=master.cget("bg"), fg=C["text"], font=FONT,
                              selectcolor=C["card2"], activebackground=master.cget("bg"),
                              activeforeground=C["text"], anchor="w", cursor="hand2")


def radio(master, text, var, value):
    return tk.Radiobutton(master, text=text, variable=var, value=value, bg=master.cget("bg"), fg=C["text"],
                          font=FONT, selectcolor=C["card2"], activebackground=master.cget("bg"),
                          activeforeground=C["text"], anchor="w", cursor="hand2")


def combo(master, values, width=36):
    return ttk.Combobox(master, values=values, state="readonly", width=width, font=FONT)


_LOGO_REFS = []


def bit_picture(master, height, mood="idle"):
    """A Label showing the Tin core, drawn smoothly on the window background."""
    from PIL import Image, ImageTk

    import sprite

    p = {
        "idle": sprite.still("idle", face="neutral"),
        "happy": ("idle", sprite.COLORS["done"], 8, 4, 0, 1.0, 0, "happy"),
        "wave": ("idle", sprite.COLORS["idle"], 5, 2, 0, 1.0, 0, "neutral"),
    }[mood]
    img = sprite.draw_rgba(p, height)
    bg = master.cget("bg")
    rgb = tuple(int(bg[i:i + 2], 16) for i in (1, 3, 5)) if bg.startswith("#") else (10, 15, 26)
    flat = Image.new("RGB", img.size, rgb)
    flat.paste(img, (0, 0), img)
    photo = ImageTk.PhotoImage(flat)
    _LOGO_REFS.append(photo)
    return tk.Label(master, image=photo, bg=bg, bd=0)


def bit_head(master, size):
    """Small square Tin head for headers."""
    from PIL import Image, ImageTk

    import sprite

    img = sprite.icon_image(size)
    bg = master.cget("bg")
    rgb = tuple(int(bg[i:i + 2], 16) for i in (1, 3, 5)) if bg.startswith("#") else (23, 21, 31)
    flat = Image.new("RGB", img.size, rgb)
    flat.paste(img, (0, 0), img)
    photo = ImageTk.PhotoImage(flat)
    _LOGO_REFS.append(photo)
    return tk.Label(master, image=photo, bg=bg, bd=0)
