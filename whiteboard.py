"""Tin Whiteboard: a window where Tin draws diagrams step by step, like a teacher at a board.

Tin sends a list of elements (in board units: 1000 wide x 600 tall). Each element turns into
pen strokes and text, which are revealed one after another with a little "being drawn" animation.
Supports plain shapes, arrows, text, wires and common circuit symbols.

Element types
  line, arrow           x, y, x2, y2
  rect, circle, ellipse x, y, x2, y2   (circle: x, y = centre, r)
  text                  x, y, text, size (small|normal|big), color
  wire                  points: [[x, y], ...]
  resistor, capacitor, battery, led, diode, bulb, switch, inductor, fuse, ammeter, voltmeter
                        x, y, x2, y2  (the two connection points)
  ground                x, y
  dot (junction)        x, y
  3D, shaded:  sphere (r) | cylinder, cone, pyramid, card, floor (w, h) | cube/box (w, or w, d, h)
               x, y = the visual centre; options: color, shadow, label.  axes3d: x, y (origin), len
  (circle/rect with "shade": true are drawn as a shaded sphere / card)
Every element may have: color (white, cyan, yellow, green, red, pink), label.
"""
import math
import random

from solids import SOLID_TYPES, solid_bbox, render_solid


BOARD_W, BOARD_H = 1000, 600
C30, S30 = math.cos(math.radians(30)), math.sin(math.radians(30))
from paint import INK, FILL, PAPER as BG, ink as _ink, fill_col, parse_path, smooth_through  # noqa: E402
GRID = "#EFEFEA"


# ---------------------------------------------------------------- geometry
def _seg(p, q, n=8):
    return [(p[0] + (q[0] - p[0]) * i / n, p[1] + (q[1] - p[1]) * i / n) for i in range(n + 1)]


def _frame(x, y, x2, y2):
    """Unit direction (along the part) and normal, length."""
    dx, dy = x2 - x, y2 - y
    L = math.hypot(dx, dy) or 1.0
    return (dx / L, dy / L), (-dy / L, dx / L), L


def _pt(o, u, n, a, b):
    """Point at distance a along u and b along n from origin o."""
    return (o[0] + u[0] * a + n[0] * b, o[1] + u[1] * a + n[1] * b)


def _two_terminal(x, y, x2, y2, body_len):
    """Leads from both ends to a centred body. Returns (strokes, body_start, u, n)."""
    u, n, L = _frame(x, y, x2, y2)
    body_len = min(body_len, L * 0.7)
    a = (L - body_len) / 2
    s = _pt((x, y), u, n, a, 0)
    e = _pt((x, y), u, n, a + body_len, 0)
    return [_seg((x, y), s), _seg(e, (x2, y2))], s, u, n, body_len


def _circle_pts(cx, cy, rx, ry, n=36):
    return [(cx + rx * math.cos(2 * math.pi * i / n), cy + ry * math.sin(2 * math.pi * i / n)) for i in range(n + 1)]


def element_steps(el):
    """One element -> {'strokes': [[(x,y)...]], 'fills': [(pts, color)], 'texts': [...], 'color': hex}."""
    t = el.get("type", "line")
    if el.get("shade") is True and t == "circle" and not el.get("fill"):
        el = {**el, "type": "sphere"}
        t = "sphere"
    elif el.get("shade") is True and t == "rect" and not el.get("fill"):
        x0, y0 = float(el.get("x", 0)), float(el.get("y", 0))
        x1, y1 = float(el.get("x2", x0 + 100)), float(el.get("y2", y0 + 60))
        el = {**el, "type": "card", "x": (x0 + x1) / 2, "y": (y0 + y1) / 2, "w": abs(x1 - x0), "h": abs(y1 - y0)}
        t = "card"
    col = _ink(el.get("color", "black"))
    def g(k, d=0):
        v = el.get(k, d)
        try:
            return float(v)
        except (TypeError, ValueError):
            import re as _re

            m = _re.search(r"-?\d+(?:\.\d+)?", str(v))
            return float(m.group()) if m else float(d)

    x, y = g("x"), g("y")
    x2, y2 = g("x2", x + 100), g("y2", y)
    strokes, fills, texts = [], [], []
    heads = []
    label = el.get("label", "")
    lab_at = None

    width = max(0.5, min(float(el.get("width", 3) or 3), 12))
    stroke = el.get("stroke")
    scol = None if str(stroke).lower() == "none" else _ink(stroke or el.get("color", "black"))
    shade = el.get("shade", "linear")
    if shade is True:
        shade = "linear"
    if shade is False:
        shade = "none"
    opacity = float(el.get("opacity", 1) or 1)

    # ----- detailed illustration parts: SVG-style paths and polygons with shaded fills
    if t in ("path", "polygon", "shape"):
        if t == "path":
            subs = parse_path(el.get("d", ""))
        else:
            pts = [tuple(map(float, q)) for q in el.get("points", []) if len(q) >= 2]
            subs = [(pts, True)] if len(pts) >= 2 else []
        fc = fill_col(el.get("fill"))
        if el.get("stroke") is None and fc:
            scol = _ink("black")
        out = {"strokes": [], "fills": [], "texts": [], "color": col, "width": width,
               "paths": [(subs, fc, scol, width if scol else 0, shade, opacity)]}
        if label and subs:
            xs = [x_ for pts, _c in subs for x_, _y in pts]
            ys = [y_ for pts, _c in subs for _x, y_ in pts]
            out["texts"].append(((min(xs) + max(xs)) / 2, max(ys) + 22, label, 17, "center", col))
        return out
    if t in ("rect", "circle", "ellipse") and el.get("fill"):
        fc = fill_col(el.get("fill"))
        if t == "rect":
            pts = [(x, y), (x2, y), (x2, y2), (x, y2)]
            r = float(el.get("radius", 0) or 0)
            if r > 0:
                r = min(r, abs(x2 - x) / 2, abs(y2 - y) / 2)
                x0_, x1_, y0_, y1_ = min(x, x2), max(x, x2), min(y, y2), max(y, y2)
                pts = []
                for cx_, cy_, a0 in ((x1_ - r, y0_ + r, -90), (x1_ - r, y1_ - r, 0), (x0_ + r, y1_ - r, 90),
                                     (x0_ + r, y0_ + r, 180)):
                    for k_ in range(7):
                        an = math.radians(a0 + 15 * k_)
                        pts.append((cx_ + r * math.cos(an), cy_ + r * math.sin(an)))
            c_ = ((x + x2) / 2, (y + y2) / 2)
        elif t == "circle":
            r = g("r", 40)
            pts = _circle_pts(x, y, r, r, 48)[:-1]
            c_ = (x, y)
        else:
            pts = _circle_pts((x + x2) / 2, (y + y2) / 2, abs(x2 - x) / 2, abs(y2 - y) / 2, 48)[:-1]
            c_ = ((x + x2) / 2, (y + y2) / 2)
        sh = el.get("shade", "radial" if t == "circle" else "linear")
        sh = "linear" if sh is True else ("none" if sh is False else sh)
        out = {"strokes": [], "fills": [], "texts": [], "color": col, "width": width,
               "paths": [([(pts, True)], fc, scol, width if scol else 0, sh, opacity)]}
        if label:
            out["texts"].append((c_[0], c_[1], label, 17, "center", col))
        return out
    if t == "curve":
        pts = smooth_through(el.get("points", []))
        out = {"strokes": [pts] if len(pts) >= 2 else [], "fills": [], "texts": [], "color": col, "width": width}
        if el.get("arrow") and len(pts) >= 2:
            out["heads"] = [(pts[-2], pts[-1])]
        if label and pts:
            mid = pts[len(pts) // 2]
            out["texts"].append((mid[0], mid[1] - 20, label, 17, "center", col))
        return out

    if t in ("chart", "flow", "equation"):
        return {"strokes": [], "fills": [], "texts": [], "color": col, "custom": el}
    if t == "picture":  # a real picture made by an image AI (filled in when it's ready)
        return {"strokes": [], "fills": [], "texts": [], "color": col, "picture": el, "need_picture": True}
    if t in SOLID_TYPES:
        bw, bh = solid_bbox(el)
        out = {"strokes": [], "fills": [], "texts": [], "color": col, "solid": el}
        if label:
            ly = y + bh / 2 + (30 if t != "floor" else 14) if t != "card" else y
            if t not in ("floor", "card"):
                try:
                    import render3d

                    hw, hh = render3d.screen_half(el)
                    if el.get("_stacked") or el.get("lift"):  # part of a stack: label beside it
                        out["texts"].append((x + hw + 14, y, label, 17, "w", col))
                        return out
                    ly = y + hh + 24
                except Exception:
                    pass
            out["texts"].append((x, ly, label, 17, "center", INK["white"] if t == "card" else col))
        return out
    if t == "axes3d":
        L = g("len", 120)
        o = (x, y)
        for dx, dy, name in ((C30, S30, "x"), (-C30, S30, "y"), (0, -1, "z")):
            tip = (x + dx * L, y + dy * L)
            strokes.append(_seg(o, tip, 10))
            u_, n_, _ = _frame(x, y, tip[0], tip[1])
            strokes.append([_pt(tip, u_, n_, -14, 8), tip, _pt(tip, u_, n_, -14, -8)])
            texts.append((tip[0] + dx * 16, tip[1] + dy * 16 + (-4 if name == "z" else 0), name, 18, "center", col))
        return {"strokes": strokes, "fills": [], "texts": texts, "color": col}

    if t in ("line", "arrow"):
        strokes.append(_seg((x, y), (x2, y2), 12))
        heads = [((x, y), (x2, y2))] if t == "arrow" else []
        lab_at = ((x + x2) / 2, (y + y2) / 2 - 22)
    elif t == "rect":
        strokes.append(_seg((x, y), (x2, y)) + _seg((x2, y), (x2, y2))[1:] + _seg((x2, y2), (x, y2))[1:] +
                       _seg((x, y2), (x, y))[1:])
        lab_at = ((x + x2) / 2, (y + y2) / 2)
    elif t in ("circle", "ellipse"):
        if t == "circle":
            r = g("r", 40)
            strokes.append(_circle_pts(x, y, r, r))
            lab_at = (x, y)
        else:
            strokes.append(_circle_pts((x + x2) / 2, (y + y2) / 2, abs(x2 - x) / 2, abs(y2 - y) / 2))
            lab_at = ((x + x2) / 2, (y + y2) / 2)
    elif t == "text":
        size = {"small": 15, "normal": 20, "big": 30}.get(el.get("size", "normal"), 20)
        texts.append((x, y, el.get("text", label), size, "center" if el.get("_center") else "w", col))
        label = ""
    elif t == "wire":
        pts = [tuple(map(float, p)) for p in el.get("points", [])]
        path = []
        for p, q in zip(pts, pts[1:]):
            path += _seg(p, q, 8)[(1 if path else 0):]
        if path:
            strokes.append(path)
    elif t == "dot":
        fills.append((_circle_pts(x, y, 5, 5, 16), col))
    elif t == "ground":
        strokes.append([(x, y), (x, y + 18)])
        for i, w in enumerate((22, 14, 6)):
            strokes.append([(x - w, y + 18 + i * 7), (x + w, y + 18 + i * 7)])
        lab_at = (x + 30, y + 22)
    else:
        # two-terminal circuit parts between (x, y) and (x2, y2)
        body = {"resistor": 70, "inductor": 80, "fuse": 50, "capacitor": 16, "battery": 20,
                "led": 34, "diode": 34, "bulb": 44, "switch": 54, "ammeter": 44, "voltmeter": 44}.get(t, 50)
        leads, s, u, n, bl = _two_terminal(x, y, x2, y2, body)
        strokes += leads
        mid = _pt(s, u, n, bl / 2, 0)
        if t == "resistor":
            zz = [s]
            k = 6
            for i in range(k):
                zz.append(_pt(s, u, n, bl * (i + 0.5) / k, 12 * (1 if i % 2 == 0 else -1)))
            zz.append(_pt(s, u, n, bl, 0))
            strokes.append(zz)
        elif t == "inductor":
            loops = []
            for i in range(4):
                c = _pt(s, u, n, bl * (i + 0.5) / 4, 0)
                r = bl / 8
                for j in range(13):
                    a = math.pi * j / 12
                    loops.append(_pt(c, u, n, -r * math.cos(a), -r * math.sin(a) * 1.4))
            strokes.append([s] + loops + [_pt(s, u, n, bl, 0)])
        elif t == "fuse":
            strokes.append([_pt(s, u, n, 0, -9), _pt(s, u, n, bl, -9), _pt(s, u, n, bl, 9), _pt(s, u, n, 0, 9),
                            _pt(s, u, n, 0, -9)])
            strokes.append(_seg(s, _pt(s, u, n, bl, 0)))
        elif t == "capacitor":
            for a in (0, bl):
                strokes.append([_pt(s, u, n, a, -22), _pt(s, u, n, a, 22)])
        elif t == "battery":
            strokes.append([_pt(s, u, n, 0, -26), _pt(s, u, n, 0, 26)])  # + (long plate)
            strokes.append([_pt(s, u, n, bl, -13), _pt(s, u, n, bl, 13)])  # - (short plate)
            texts.append((*_pt(s, u, n, -12, -34), "+", 18, "center", col))
            texts.append((*_pt(s, u, n, bl + 12, -34), "−", 18, "center", col))
        elif t in ("led", "diode"):
            tri = [_pt(s, u, n, 0, -15), _pt(s, u, n, 0, 15), _pt(s, u, n, bl - 4, 0), _pt(s, u, n, 0, -15)]
            strokes.append(tri)
            strokes.append([_pt(s, u, n, bl - 4, -15), _pt(s, u, n, bl - 4, 15)])
            strokes.append(_seg(s, _pt(s, u, n, bl, 0), 4))
            if t == "led":
                for off in (0, 12):  # light arrows on the opposite side from the label
                    a0 = _pt(s, u, n, bl * 0.4 + off, 20)
                    a1 = _pt(s, u, n, bl * 0.4 + off + 12, 36)
                    strokes.append([a0, a1])
                    strokes.append([_pt(a1, u, n, -7, -2), a1, _pt(a1, u, n, -1, -7)])
        elif t == "bulb":
            r = bl / 2
            strokes.append(_circle_pts(mid[0], mid[1], r, r))
            d = r * 0.7
            strokes.append([_pt(mid, u, n, -d, -d), _pt(mid, u, n, d, d)])
            strokes.append([_pt(mid, u, n, -d, d), _pt(mid, u, n, d, -d)])
        elif t in ("ammeter", "voltmeter"):
            r = bl / 2
            strokes.append(_circle_pts(mid[0], mid[1], r, r))
            texts.append((mid[0], mid[1], "A" if t == "ammeter" else "V", 20, "center", col))
        elif t == "switch":
            fills.append((_circle_pts(*s, 4, 4, 12), col))
            e = _pt(s, u, n, bl, 0)
            fills.append((_circle_pts(*e, 4, 4, 12), col))
            strokes.append([s, _pt(s, u, n, bl * 0.95, -22)])
        else:
            strokes.append(_seg(s, _pt(s, u, n, bl, 0)))
        lab_at = _pt(mid, u, n, 0, -40) if abs(u[0]) >= abs(u[1]) else _pt(mid, u, n, 0, -46)

    if label and lab_at:
        texts.append((lab_at[0], lab_at[1], label, 17, "center", col))
    return {"strokes": strokes, "fills": fills, "texts": texts, "color": col, "width": width,
            "heads": heads}


# ---------------------------------------------------------------- whole-board rendering
SS = 2  # draw at 2x, then shrink, for smooth edges


def render_image(spec, scale=1.0):
    """The finished board as a PIL RGB image (BOARD_W*scale x BOARD_H*scale)."""
    import paint
    from PIL import Image

    import wb_live

    W, H = int(BOARD_W * scale), int(BOARD_H * scale)
    K = scale * SS
    spec = wb_live.resolve_spec(spec)
    img = paint.new_canvas(W * SS, H * SS, K, spec.get("title") or "")
    placed = []
    els, scene = scene_plan(spec)
    steps = []
    for el in els:
        try:
            steps.append(element_steps(el))
        except Exception:
            continue
    if scene:
        layer = render_scene_layer(scene, K)
        if layer:
            mark_scene(steps, layer)
    for st in steps:
        try:
            paint.paint(img, st, K, placed)
        except Exception:
            continue
    return img.resize((W, H), Image.LANCZOS).convert("RGB")


# ---------------------------------------------------------------- real 3D objects on the board
def scene_plan(spec):
    """(elements, scene): the board's elements with 3D objects nudged apart and kept on the board, and the 3D
    objects that the real 3D renderer draws together (one scene, so they shade and shadow each other)."""
    els = [e for e in (spec.get("elements") or [])[:120] if isinstance(e, dict)]
    try:
        import render3d

        els = render3d.expand_models(els)
        if not any(e.get("type") in render3d.SCENE_TYPES for e in els):
            return els, []
        els = render3d.fit_scene(render3d.auto_stack([dict(e) for e in els]))
        return els, [e for e in els if e.get("type") in render3d.SCENE_TYPES]
    except Exception:
        return els, []


def render_scene_layer(scene, K, yaw=0.0, max_scale=1.0):
    """The 3D objects as a transparent layer at canvas scale K (rendered at most 1.0x, then enlarged)."""
    try:
        import render3d
        from PIL import Image

        rs = min(K, max_scale)  # the board window shows 600 px wide at 100%: 1.0 is plenty, and much quicker
        res = render3d.render_paper_layer(scene, scale=rs, ink=render3d.ink_3d(FILL), yaw=yaw)
        if not res:
            return None
        im, left, top = res
        if abs(rs - K) > 1e-3:
            f = K / rs
            im = im.resize((max(1, int(im.width * f)), max(1, int(im.height * f))), Image.LANCZOS)
            left, top = int(round(left * f)), int(round(top * f))
        return im, left, top
    except Exception:
        return None


def mark_scene(steps, layer):
    """The first 3D step shows the whole rendered scene; the 3D steps no longer draw their flat versions."""
    import render3d

    first = True
    for st in steps:
        sol = st.get("solid")
        if sol and (sol.get("type") in render3d.SCENE_TYPES or sol.get("type") == "floor"):
            st["in_scene"] = True
            if first and sol.get("type") != "floor":
                st["layer"] = layer
                first = False


def render_png(spec, path, scale=1.5, scene_img=None):
    img = render_image(spec, scale)
    if path.lower().endswith(".pdf"):
        img.save(path, "PDF", resolution=150)
    else:
        img.save(path)
    return path


def copy_image_to_clipboard(img):
    """Put a picture on the Windows clipboard (paste it into Word, WhatsApp, PowerPoint...)."""
    import ctypes
    import io

    buf = io.BytesIO()
    img.convert("RGB").save(buf, "BMP")
    data = buf.getvalue()[14:]  # CF_DIB = BMP without its file header
    u, k = ctypes.windll.user32, ctypes.windll.kernel32
    k.GlobalAlloc.restype = ctypes.c_void_p
    k.GlobalLock.restype = ctypes.c_void_p
    k.GlobalLock.argtypes = [ctypes.c_void_p]
    k.GlobalUnlock.argtypes = [ctypes.c_void_p]
    u.SetClipboardData.argtypes = [ctypes.c_uint, ctypes.c_void_p]
    if not u.OpenClipboard(None):
        return False
    try:
        u.EmptyClipboard()
        h = k.GlobalAlloc(0x0002, len(data))
        p = k.GlobalLock(h)
        ctypes.memmove(p, data, len(data))
        k.GlobalUnlock(h)
        u.SetClipboardData(8, h)
        return True
    finally:
        u.CloseClipboard()


# ---------------------------------------------------------------- the window
class WhiteboardWindow:
    """A small paper card that pops up next to what you're looking at (HeyClicky style). play(spec) draws it step
    by step. Parts can be clicked to ask about them; sliders, moving examples, quizzes, lesson steps and your own
    pen marks come from wb_live. Several cards can be open side by side; a "Clear" pill closes them all."""

    CARD_BG = "#FBFBF8"
    BORDER = "#D6D6CF"
    MUTED = "#8A8F98"

    def __init__(self, root, on_sound=None, child=False):
        import wb_live

        self.root = root
        self.win = None
        self.spec = None
        self.is_child = child
        self.history = [] if child else self._load_saved()  # boards Tin drew (kept between runs)
        self._gen = 0
        self._view = -1
        self.on_sound = on_sound
        self.on_say = None   # set by the app: speaks a part's explanation while it's drawn
        self.on_progress = None  # set by the app: (part, total) for the island
        self.on_ask = None        # set by the app: ask Tin a question (a part was clicked)
        self.on_ask_image = None  # set by the app: ask about a picture (your pen marks on the board)
        self._photo = None
        self.img = None
        self.peers = []      # the other cards shown with this one
        self.live = wb_live.Live(self)
        self._gate = None
        self._ready = False
        self._full = None

    # ----- saved boards -----
    @staticmethod
    def _saved_path():
        import os

        import config

        return os.path.join(config.APP_DIR, "boards.json")

    def _load_saved(self):
        import json

        try:
            with open(self._saved_path(), encoding="utf-8") as f:
                data = json.load(f)
            return [b for b in data if isinstance(b, dict)][-40:]
        except Exception:
            return []

    def _save_boards(self):
        import json
        import os

        if self.is_child:
            return
        try:
            os.makedirs(os.path.dirname(self._saved_path()), exist_ok=True)
            with open(self._saved_path(), "w", encoding="utf-8") as f:
                json.dump(self.history[-40:], f)
        except Exception:
            pass

    def gallery(self):
        """All saved boards as thumbnails - click one to open it."""
        import tkinter as tk

        from PIL import ImageTk

        import winutil
        from theme import C, FONT_S

        if not self.history:
            self.open_last()
            return
        g = tk.Toplevel(self.root)
        g.title("Whiteboard gallery")
        g.configure(bg=C["bg"], padx=10, pady=10)
        g.attributes("-topmost", True)
        k = winutil.dpi_scale()
        g._thumbs = []
        boards = list(enumerate(self.history))[::-1][:18]
        for n, (idx, spec) in enumerate(boards):
            cell = tk.Frame(g, bg=C["card"], padx=4, pady=4, cursor="hand2")
            cell.grid(row=n // 3, column=n % 3, padx=5, pady=5)
            try:
                import wb_live

                ph = ImageTk.PhotoImage(render_image(wb_live.split_cards(spec)[0], 0.22 * k))
            except Exception:
                continue
            g._thumbs.append(ph)
            img = tk.Label(cell, image=ph, bg=C["card"], cursor="hand2")
            img.pack()
            cap = tk.Label(cell, text=(spec.get("title") or "Board")[:34], bg=C["card"], fg=C["text"], font=FONT_S)
            cap.pack(anchor="w")

            def open_it(e=None, i=idx):
                self._view = i
                self.play(self.history[i], remember=False)

            for wdg in (cell, img, cap):
                wdg.bind("<Button-1>", open_it)

    # ----- the card window -----
    def _sketch_on(self):
        try:
            return bool((getattr(self, "settings", None) or {}).get("board_sketch", True))
        except Exception:
            return True

    def _ensure(self):
        import tkinter as tk

        import paint
        import winutil
        import wb_live

        paint.SKETCH = self._sketch_on()
        if self.win is not None and self.win.winfo_exists():
            return
        k = winutil.dpi_scale()
        self.k = k
        self.scale = 0.6 * k  # internal drawing scale (600 x 360 at 100%); grows when the card is made bigger
        self.ds = self.scale  # display scale (canvas pixels per board unit)
        self.IW, self.IH = int(BOARD_W * self.scale), int(BOARD_H * self.scale)
        w = self.win = tk.Toplevel(self.root)
        w.title("Tin Whiteboard")
        w.overrideredirect(True)
        w.attributes("-topmost", True)
        w.configure(bg=self.BORDER)
        frame = self.frame = tk.Frame(w, bg=self.CARD_BG)
        frame.pack(padx=1, pady=1, fill="both", expand=True)
        head = self.head = tk.Frame(frame, bg=self.CARD_BG, height=int(26 * k))
        head.pack(fill="x")
        head.pack_propagate(False)
        self.title_lbl = tk.Label(head, text="whiteboard", bg=self.CARD_BG, fg=self.MUTED, font=("Segoe UI", 8))
        self.title_lbl.place(relx=0.5, rely=0.5, anchor="center")

        def hbtn(txt, fn, tip=""):
            b = tk.Label(head, text=txt, bg=self.CARD_BG, fg="#5B6472", font=("Segoe UI Symbol", 9), padx=int(5 * k),
                         cursor="hand2")
            b.bind("<Button-1>", lambda e: fn())
            b.bind("<Enter>", lambda e: b.config(fg="#2F6BFF"))
            b.bind("<Leave>", lambda e: b.config(fg="#5B6472" if not getattr(b, "_on", False) else "#2F6BFF"))
            b.pack(side="right")
            return b
        hbtn("✕", self.close)
        hbtn("⋯", self._menu)
        hbtn("⛶", self.toggle_full)
        self.pen_btn = hbtn("✎", self.toggle_pen)
        for wdg in (head, self.title_lbl):
            wdg.bind("<ButtonPress-1>", self._drag_start)
            wdg.bind("<B1-Motion>", self._drag_move)
        self.W, self.H = int(BOARD_W * self.ds), int(BOARD_H * self.ds)
        self.cv = tk.Canvas(frame, width=self.W, height=self.H, bg=BG, highlightthickness=0, bd=0)
        self.cv.pack()
        self.cv.bind("<ButtonPress-1>", self._press)
        self.cv.bind("<B1-Motion>", self._drag)
        self.cv.bind("<ButtonRelease-1>", self._release)
        self.cv.bind("<Motion>", lambda e: self.live.hover(e.x, e.y))
        self.cv.bind("<Leave>", lambda e: self.live.leave())
        self._spin_x = None
        self._spin_job = None
        self._spin_want = None
        self._spin_result = None
        self.ctrl = tk.Frame(frame, bg=self.CARD_BG, padx=int(10 * k), pady=int(4 * k))
        self.nav = tk.Frame(frame, bg=self.CARD_BG, padx=int(10 * k))
        foot = tk.Frame(frame, bg=self.CARD_BG)
        foot.pack(fill="x", side="bottom")
        self.status = tk.Label(foot, text="", bg=self.CARD_BG, fg=self.MUTED, font=("Segoe UI", 8), anchor="w")
        self.status.pack(side="left", padx=int(8 * k), pady=(0, int(3 * k)))
        grip = tk.Label(foot, text="◢", bg=self.CARD_BG, fg="#C3C6CC", font=("Segoe UI Symbol", 8), cursor="bottom_right_corner")
        grip.pack(side="right", padx=2)
        grip.bind("<ButtonPress-1>", self._grip_start)
        grip.bind("<B1-Motion>", self._grip_move)
        grip.bind("<ButtonRelease-1>", lambda e: self._resized_done())
        w.protocol("WM_DELETE_WINDOW", self.close)
        w.bind("<Escape>", lambda e: self.close())
        w.update_idletasks()
        wb_live.round_corners(w)
        try:
            winutil.exclude_from_capture(w)
        except Exception:
            pass

    def _place(self, index=0, count=1):
        """Next to the mouse pointer (what you're looking at), several cards in a row."""
        import winutil

        try:
            self.win.update_idletasks()
            k = self.k
            ww, wh = self.win.winfo_reqwidth(), self.win.winfo_reqheight()
            mx, my = winutil.cursor_pos()
            l, t, r, b = winutil.monitor_rect_at(mx, my)
            gap = int(14 * k)
            row = count * ww + (count - 1) * gap
            x0 = mx + int(48 * k)
            if x0 + row > r - int(12 * k):
                x0 = mx - int(48 * k) - row  # no room on the right: put them on the left
            x0 = max(l + int(12 * k), min(x0, r - row - int(12 * k)))
            y = max(t + int(56 * k), min(my - wh // 2, b - wh - int(56 * k)))
            self.win.geometry(f"+{x0 + index * (ww + gap)}+{y}")
        except Exception:
            pass

    def _drag_start(self, e):
        self._dx, self._dy = e.x_root - self.win.winfo_x(), e.y_root - self.win.winfo_y()

    def _drag_move(self, e):
        self.win.geometry(f"+{e.x_root - self._dx}+{e.y_root - self._dy}")

    def _menu(self):
        import tkinter as tk

        m = tk.Menu(self.win, tearoff=0)
        m.add_command(label="Copy picture", command=self.copy)
        m.add_command(label="Save image", command=self.save)
        m.add_command(label="Save PDF", command=self.save_pdf)
        m.add_separator()
        m.add_command(label="Replay", command=self.replay)
        m.add_command(label="Earlier board", command=self.earlier)
        m.add_command(label="All boards…", command=self.gallery)
        m.add_separator()
        m.add_command(label=("✓ " if self._sketch_on() else "   ") + "Hand-drawn look", command=self.toggle_sketch)
        try:
            m.tk_popup(self.win.winfo_pointerx(), self.win.winfo_pointery())
        finally:
            m.grab_release()

    def toggle_sketch(self):
        import paint

        st = getattr(self, "settings", None)
        on = not self._sketch_on()
        try:
            st["board_sketch"] = on
            st.save()
        except Exception:
            pass
        paint.SKETCH = on
        if self.spec:
            self.play(self._orig or self.spec, remember=False)

    # ----- size: drag the corner, or full screen -----
    def _grip_start(self, e):
        self._g0 = (e.x_root, self.W)

    def _grip_move(self, e):
        x0, w0 = self._g0
        self._set_display(max(260 * self.k, w0 + (e.x_root - x0)) / BOARD_W)

    def _set_display(self, ds):
        """Make the card bigger/smaller (the picture is stretched at once, then redrawn sharp)."""
        import winutil

        l, t, r, b = winutil.monitor_rect_at(self.win.winfo_x() + 10, self.win.winfo_y() + 10)
        ds = max(0.26 * self.k, min(ds, (r - l) * 0.98 / BOARD_W, (b - t) * 0.82 / BOARD_H))
        self.ds = ds
        self.W, self.H = int(BOARD_W * ds), int(BOARD_H * ds)
        self.cv.config(width=self.W, height=self.H)
        if self.img is not None:
            self._show(self.img, fast=True)
        self.live.after_resize()

    def _resized_done(self):
        if getattr(self, "_rs_job", None):
            self.root.after_cancel(self._rs_job)
        self._rs_job = self.root.after(200, self._sharpen)

    def _sharpen(self):
        """After a resize: draw again at the new size so it's crisp (big cards get more detail)."""
        self._rs_job = None
        want = min(max(self.ds, 0.6 * self.k), 1.4 * self.k)
        if not self._ready or abs(want - self.scale) / self.scale < 0.12:
            if self.img is not None:
                self._show(self.img)
            return
        self._rescale(want)

    def toggle_full(self):
        import winutil

        if self._full:
            geo, ds = self._full
            self._full = None
            self._set_display(ds)
            self.win.geometry(geo)
        else:
            self._full = (f"+{self.win.winfo_x()}+{self.win.winfo_y()}", self.ds)
            l, t, r, b = winutil.monitor_rect_at(self.win.winfo_x() + 10, self.win.winfo_y() + 10)
            self._set_display(min((r - l) * 0.96 / BOARD_W, (b - t) * 0.80 / BOARD_H))
            self.win.update_idletasks()
            ww, wh = self.win.winfo_reqwidth(), self.win.winfo_reqheight()
            self.win.geometry(f"+{l + (r - l - ww) // 2}+{t + max(0, (b - t - wh) // 2)}")
        self._resized_done()

    def _rescale(self, new):
        import threading

        from PIL import Image

        f = new / self.scale
        self.scale = new
        self.K = new * SS
        self.IW, self.IH = int(BOARD_W * new), int(BOARD_H * new)
        for st in self._steps:
            lay = st.get("layer")
            if lay and not st.get("in_scene"):
                im, left, top = lay
                st["layer"] = (im.resize((max(1, int(im.width * f)), max(1, int(im.height * f))), Image.LANCZOS),
                               int(left * f), int(top * f))
        self.live.base = None
        if self._scene:
            gen, scene, K, yaw = self._gen, self._scene, self.K, self._yaw
            self.status.config(text="Sharpening…")

            box = {}

            def work():
                box["lay"] = render_scene_layer(scene, K, yaw=yaw)

            def poll():  # (Tk must only be touched from the main thread)
                if gen != self._gen or self.win is None:
                    return
                if "lay" not in box:
                    self.root.after(30, poll)
                    return
                self._recompose(box["lay"])
                self.status.config(text="")
            threading.Thread(target=work, daemon=True).start()
            self.root.after(30, poll)
        else:
            self._recompose(None)
        if self.live.dyn:
            self.live.request(sharp=True)

    # ----- pen: mark something and ask about it -----
    def toggle_pen(self):
        on = not self.live.pen
        self.live.set_pen(on)
        self.pen_btn._on = on
        self.pen_btn.config(fg="#2F6BFF" if on else "#5B6472")
        self._update_nav()

    def ask_marks(self):
        if not self.live.pen_lines:
            self.status.config(text="Draw on the board first (circle or scribble on a part)")
            return
        img = self.live.marked_image()
        self.toggle_pen()
        self.live.clear_pen()
        if self.on_ask_image:
            try:
                self.on_ask_image(img)
            except Exception:
                pass

    # ----- mouse on the board: click a part, drag to turn 3D, or draw with the pen -----
    def _press(self, e):
        self._pxy = (e.x, e.y)
        self._moved = False
        if self.live.pen:
            self.live.pen_down(e.x, e.y)
        else:
            self._spin_start(e)

    def _drag(self, e):
        if abs(e.x - self._pxy[0]) + abs(e.y - self._pxy[1]) > 5:
            self._moved = True
        if self.live.pen:
            self.live.pen_move(e.x, e.y)
        elif self._moved:
            self._spin_move(e)

    def _release(self, e):
        if self.live.pen:
            return
        if self._moved:
            self._spin_end(e)
        else:
            self._spin_x = None
            self.cv.config(cursor="")
            self.live.click(e.x, e.y)

    def _show(self, img, fast=False):
        from PIL import Image, ImageTk

        small = img.resize((self.W, self.H), Image.BILINEAR if fast else Image.LANCZOS)
        self._photo = ImageTk.PhotoImage(small)
        self.cv.itemconfig(self._bg_item, image=self._photo)
        if getattr(getattr(self, "live", None), "_lit", None):
            try:
                self.live.redraw_lights()
            except Exception:  # noqa: BLE001
                pass

    # ----- drawing a board -----
    def play(self, spec, remember=True):
        import wb_live

        if remember:
            import time as _time

            spec.setdefault("_t", _time.time())  # when it was drawn (for "go back to the first one")
            self.history.append(spec)
            self._view = len(self.history) - 1
            self._save_boards()
        cards = wb_live.split_cards(spec) if not self.is_child else [spec]
        env = {}
        for p in self.peers:
            if len(cards) <= 1:
                p.close()
        if len(cards) > 1:
            while len(self.peers) < len(cards) - 1:
                c = WhiteboardWindow(self.root, child=True)
                c.settings = getattr(self, "settings", None)
                c.on_ask, c.on_ask_image = self.on_ask, self.on_ask_image
                self.peers.append(c)
            for c in self.peers[len(cards) - 1:]:
                c.close()
            self.peers = self.peers[:len(cards) - 1]
            for c in self.peers:
                c.peers_owner = self
        else:
            self.peers = []
        self._orig = spec
        self._no_review = not remember  # (old boards opened again aren't re-checked)
        self.live.shared = env
        self._play_one(cards[0])
        self._place(0, len(cards))
        for n, c in enumerate(self.peers):
            c.live.shared = env
            c._play_one(cards[n + 1])
            c._place(n + 1, len(cards))
        if not self.is_child:
            wb_live.pill_for(self.root).show("board", self.close)

    def _play_one(self, spec):
        import paint

        self._ensure()
        paint.SKETCH = self._sketch_on()
        self.slow = bool(getattr(self, "slow_once", False))  # draw-along: a slow pen you can follow
        self.slow_once = False
        self._gen += 1
        gen = self._gen
        rspec = self.live.prepare(spec)   # sliders/clock worked out to numbers for this first drawing
        self.spec = rspec
        self.cv.delete("all")
        self.K = self.scale * SS
        self.img = paint.new_canvas(self.IW * SS, self.IH * SS, self.K, rspec.get("title") or "")
        self._placed = []
        self._bg_item = self.cv.create_image(0, 0, anchor="nw")
        self._show(self.img)
        self.title_lbl.config(text=(spec.get("title") or "whiteboard")[:48])
        self.status.config(text="Drawing…")
        self._gate = None
        self._ready = False
        self.win.deiconify()
        self.win.lift()
        steps = []
        els = [e for e in rspec.get("elements") or [] if isinstance(e, dict) and not e.get("_hidden")]
        self._staged = len({_stage_of(e) for e in els}) > 1
        if self._staged:
            els = sorted(els, key=_stage_of)
        hots = [e for e in els if e.get("type") == "hotspot"]
        els = [e for e in els if e.get("type") != "hotspot"]
        els, scene = scene_plan({**rspec, "elements": els})
        for el in els:
            try:
                st = element_steps(el)
                if el.get("say"):
                    st["say"] = str(el["say"])
                st["_el"] = el  # (kept so a turned 3D drawing can be redrawn)
                steps.append(st)
            except Exception:
                continue
        for h in hots:
            steps.append({"strokes": [], "fills": [], "texts": [], "color": "#000000", "width": 1, "heads": [],
                          "_el": h})
        self._layer = None
        self._steps, self._scene, self._yaw = steps, scene, 0.0
        for st in steps:  # pictures start being made straight away, while the rest is drawn
            if st.get("need_picture"):
                self._make_picture(st, steps, gen)
        if scene:
            import threading

            for st in steps:  # the first 3D object waits for the rendered scene
                sol = st.get("solid")
                if sol and sol.get("type") != "floor":
                    st["need_layer"] = True
                    break

            def work(K=self.K, g=gen):
                lay = render_scene_layer(scene, K)
                if g == self._gen:
                    self._layer = lay or "failed"
            threading.Thread(target=work, daemon=True).start()
        drawable = sum(1 for st in steps if st.get("strokes") or st.get("paths") or st.get("solid")
                       or st.get("custom") or st.get("fills"))
        if not drawable:
            note = (spec.get("title") or "").strip()
            steps.append(element_steps({"type": "text", "x": 120, "y": 300, "size": "big", "color": "blue",
                                        "text": note or "See the explanation"}))
        self._build_ctrl()
        self._next(gen, steps, 0)

    def _build_ctrl(self):
        """Sliders / play button / quiz line, and the lesson + pen buttons, under the board."""
        import tkinter as tk

        has = self.live.build_controls(self.ctrl)
        if has:
            self.ctrl.pack(fill="x", after=self.cv)
        else:
            self.ctrl.pack_forget()
        del tk
        self._update_nav()

    def _update_nav(self):
        import tkinter as tk

        nav = self.nav
        for c in nav.winfo_children():
            c.destroy()
        show = False
        bg, acc = self.CARD_BG, "#2F6BFF"

        def btn(txt, fn, enabled=True):
            b = tk.Label(nav, text=txt, bg=bg, fg=acc if enabled else "#C3C6CC", font=("Segoe UI Semibold", 9),
                         cursor="hand2" if enabled else "arrow", padx=4)
            if enabled:
                b.bind("<Button-1>", lambda e: fn())
            b.pack(side="left")
            return b
        if getattr(self, "_staged", False) and getattr(self, "_steps", None):
            stages = sorted({_stage_of(st.get("_el") or {}) for st in self._steps})
            cur = self._cur_stage()
            n = stages.index(cur) + 1 if cur in stages else 1
            btn("◀ Back", self.back_stage, n > 1)
            tk.Label(nav, text=f"Step {n} of {len(stages)}", bg=bg, fg=self.MUTED,
                     font=("Segoe UI", 8)).pack(side="left", padx=8)
            btn("Next ▶", self.next_stage, self._gate is not None)
            show = True
        if self.live.pen:
            tk.Label(nav, text="Circle or scribble on a part, then", bg=bg, fg=self.MUTED,
                     font=("Segoe UI", 8)).pack(side="left", padx=(8 if show else 0, 4))
            btn("Ask Tin", self.ask_marks)
            btn("Clear marks", self.live.clear_pen)
            show = True
        if show:
            nav.pack(fill="x", after=self.ctrl if self.ctrl.winfo_ismapped() else self.cv, pady=(2, 0))
        else:
            nav.pack_forget()

    def _cur_stage(self):
        steps = getattr(self, "_steps", None) or []
        if self._gate is not None:
            i = self._gate[2]
            return _stage_of((steps[i - 1].get("_el") or {})) if i > 0 else 0
        return max((_stage_of(st.get("_el") or {}) for st in steps), default=0)

    def next_stage(self):
        if self._gate is None:
            return
        gen, steps, i = self._gate
        self._gate = None
        self.live.ready = False
        self._update_nav()
        self._next(gen, steps, i)

    def back_stage(self):
        """Show the board as it was at the end of the step before."""
        import paint

        steps = self._steps
        cs = self._cur_stage()
        j = next((n for n, st in enumerate(steps) if _stage_of(st.get("_el") or {}) >= cs), 0)
        if j <= 0:
            return
        self._gen += 1
        gen = self._gen
        self.cv.delete("pen")
        self.cv.delete("flow")
        img = paint.new_canvas(self.IW * SS, self.IH * SS, self.K, (self.spec or {}).get("title") or "")
        placed = []
        for st in steps[:j]:
            try:
                paint.paint(img, st, self.K, placed)
            except Exception:
                pass
        self.img, self._placed = img, placed
        self._show(img)
        self._ready = False
        self._gate = (gen, steps, j)
        self.live.on_ready(steps[:j])
        self._update_nav()
        self.status.config(text="Next ▶ to go on")

    def _make_picture(self, st, steps, gen):
        """Generate the picture (and find its parts for the labels) on a background thread."""
        import threading

        el = st["picture"]
        K = self.K

        def num(k, d):
            try:
                return float(el.get(k, d))
            except (TypeError, ValueError):
                return float(d)
        x, y, w, h = num("x", 60), num("y", 70), num("w", 440), num("h", 460)
        w, h = max(80, min(w, 900)), max(80, min(h, 560))

        def work():
            try:
                import imagegen

                style = el.get("style") or "illustration"
                img = imagegen.generate(getattr(self, "settings", None), str(el.get("prompt") or el.get("label") or
                                                                              "an object"), style)
                parts = [str(p) for p in (el.get("parts") or [])][:7]
                cut = imagegen.cutout(img) if style != "photo" else img.convert("RGBA")
                # fit it in its box, keeping its shape
                bw, bh = int(w * K), int(h * K)
                sc = min(bw / cut.width, bh / cut.height)
                pic = cut.resize((max(1, int(cut.width * sc)), max(1, int(cut.height * sc))))
                left = int(x * K + (bw - pic.width) / 2)
                top = int(y * K + (bh - pic.height) / 2)
                marks = []
                if parts and getattr(self, "settings", None):
                    from PIL import Image as _I

                    flat = _I.new("RGB", cut.size, (255, 255, 255))
                    flat.paste(cut, (0, 0), cut)
                    for name, (u, v) in imagegen.locate(self.settings, flat, parts).items():
                        marks.append((name, (left + u * pic.width) / K, (top + v * pic.height) / K))
                st["layer"] = (pic, left, top)
                st["_labels"] = marks
            except Exception as e:  # noqa: BLE001
                st["_pic_error"] = str(e)
            st["_pic_ready"] = True
        threading.Thread(target=work, daemon=True).start()

    def _picture_labels(self, steps, i):
        """After a picture: arrows from neat labels on the right side to each part Tin found in it."""
        marks = steps[i].get("_labels") or []
        if not marks:
            return
        stage = (steps[i].get("_el") or {}).get("stage")
        marks.sort(key=lambda m: m[2])
        col_x = 600 if all(fx < 560 for _n, fx, _fy in marks) else 40
        n = len(marks)
        top, bottom = 90, 560
        gap = (bottom - top) / max(1, n)
        new = []
        for k, (name, fx, fy) in enumerate(marks):
            ly = top + gap * (k + 0.5)
            lx = col_x
            tx = lx + 14 if col_x > 500 else lx
            a = element_steps({"type": "arrow", "x": (lx - 6) if col_x > 500 else (lx + 150), "y": ly,
                               "x2": fx, "y2": fy, "color": "navy", "width": 2.5})
            t = element_steps({"type": "text", "x": tx, "y": ly - 10, "text": name[:28], "color": "navy",
                               "size": "normal"})
            t["_hot"] = name  # clicking the label asks about the part too
            for s2 in (a, t):
                s2["_el"] = {"stage": stage} if stage is not None else {}
            new += [a, t]
        steps[i + 1:i + 1] = new

    def _next(self, gen, steps, i):
        import paint

        if gen != self._gen or self.win is None:
            return
        if self.on_progress:
            try:
                self.on_progress(i, len(steps))
            except Exception:
                pass
        if i >= len(steps):
            self._ready = True
            self.live.on_ready(steps)
            self.status.config(text=self._hint())
            self._update_nav()
            if not self.is_child and getattr(self, "on_done", None):
                try:
                    self.on_done()
                except Exception:
                    pass
            return
        st = steps[i]
        lines = paint.outline_preview(st)
        total = sum(len(p) for p, _c in lines)
        if total < 2:
            self._commit(gen, steps, i)
            return
        frames = 40 if getattr(self, "slow", False) else 9 if len(steps) > 25 else 12
        per = max(1, -(-total // frames))
        self._anim(gen, steps, i, lines, per, 0)

    def _hint(self):
        bits = []
        if any((h[4] or {}).get("tap") for h in self.live.hot):
            bits.append("tap it!")
        elif self.live.hot and not self.live.quiz:
            bits.append("click a part to ask")
        if self._scene:
            bits.append("drag to turn")
        if not bits:
            bits.append("✎ to mark and ask")
        return " · ".join(bits)

    def _anim(self, gen, steps, i, lines, per, done):
        """Ink the outline a little at a time (like a pen), then paint the shaded element in."""
        if gen != self._gen or self.win is None:
            return
        s = self.ds
        st = steps[i]
        w = max(1, int(st.get("width", 3) * s))
        budget, pos = done + per, 0
        for pts, col in lines:
            n = len(pts)
            a, b = max(0, done - pos), min(n, budget - pos)
            if b - a >= 1 and b >= 2:
                seg = pts[max(0, a - 1):b]
                if len(seg) >= 2:
                    self.cv.create_line(*[c for p in seg for c in (p[0] * s, p[1] * s)], fill=col, width=w,
                                        capstyle="round", joinstyle="round", smooth=True, tags=("pen",))
            pos += n
        if budget < pos:
            self.root.after(45 if getattr(self, "slow", False) else 16,
                            lambda: self._anim(gen, steps, i, lines, per, budget))
        else:
            self.root.after(10, lambda: self._commit(gen, steps, i))

    def _commit(self, gen, steps, i):
        import paint

        if gen != self._gen or self.win is None:
            return
        st0 = steps[i]
        if st0.get("need_picture") and not st0.get("_pic_ready"):
            st0["_waited"] = st0.get("_waited", 0) + 1
            if st0["_waited"] < 600:  # up to ~50 s
                self.status.config(text="Drawing the picture…")
                self.root.after(80, lambda: self._commit(gen, steps, i))
                return
        if st0.pop("need_picture", False):
            self.status.config(text="Drawing…")
            if st0.get("_pic_error") and self.on_say:
                try:
                    self.on_say("I couldn't make the picture this time: " + st0["_pic_error"])
                except Exception:
                    pass
            self._picture_labels(steps, i)
        if st0.pop("need_layer", False):
            if self._layer is None:  # still rendering: wait a moment
                st0["need_layer"] = True
                self.status.config(text="Rendering 3D…")
                self.root.after(80, lambda: self._commit(gen, steps, i))
                return
            if self._layer != "failed":
                mark_scene(steps, self._layer)
            self.status.config(text="Drawing…")
        before = self.img.copy()
        try:
            paint.paint(self.img, steps[i], self.K, self._placed)
        except Exception:
            pass
        say = steps[i].get("say")
        if say and self.on_say:  # start talking as the part appears
            try:
                self.on_say(say)
            except Exception:
                pass
        if self.on_sound:
            self.on_sound()
        slow = getattr(self, "slow", False)
        text_like = bool(steps[i].get("text")) or (steps[i].get("_el") or {}).get("type") in ("text", "label",
                                                                                               "equation", "note")

        def after_reveal():
            if gen != self._gen or self.win is None:
                return
            self.cv.delete("pen")
            self._wait_voice(gen, steps, i, 2500 if slow else 0)
        self._reveal(gen, before, self.img, "lr" if text_like else "tb", 0.42 if slow else 0.2, after_reveal)

    def _reveal(self, gen, before, after, direction, secs, done):
        """Show the new part filling in with a smooth sweep (left-to-right for writing, top-down otherwise) instead
        of appearing all at once. Timed by the clock, so it's equally smooth on a slow or busy PC."""
        import time as _time

        from PIL import Image, ImageChops, ImageTk

        try:
            a = after.resize((self.W, self.H), Image.BILINEAR)
            b = before.resize((self.W, self.H), Image.BILINEAR)
            box = ImageChops.difference(a.convert("RGB"), b.convert("RGB")).getbbox()
        except Exception:
            box = None
        if not box or secs <= 0:
            self._show(after)
            done()
            return
        x0, y0, x1, y1 = box
        if (x1 - x0) * (y1 - y0) < 900:  # tiny change: no need to animate
            self._show(after)
            done()
            return
        t0 = _time.time()
        feather = 14  # a soft edge on the sweep (looks like ink spreading, not a hard wipe)

        def frame():
            if gen != self._gen or self.win is None:
                return
            p = (_time.time() - t0) / secs
            if p >= 1:
                self._show(after)  # the sharp final picture
                done()
                return
            f = 1 - (1 - p) ** 3  # ease out
            img = b.copy()
            if direction == "lr":
                edge = x0 + int((x1 - x0 + feather) * f)
                if edge - feather > x0:
                    part = (x0, y0, min(x1, edge - feather), y1)
                    img.paste(a.crop(part), part[:2])
                fx0, fx1 = max(x0, edge - feather), min(x1, edge)
                if fx1 > fx0:
                    m = Image.linear_gradient("L").rotate(90).resize((fx1 - fx0, y1 - y0))
                    img.paste(a.crop((fx0, y0, fx1, y1)), (fx0, y0), m)
            else:
                edge = y0 + int((y1 - y0 + feather) * f)
                if edge - feather > y0:
                    part = (x0, y0, x1, min(y1, edge - feather))
                    img.paste(a.crop(part), part[:2])
                fy0, fy1 = max(y0, edge - feather), min(y1, edge)
                if fy1 > fy0:
                    m = Image.linear_gradient("L").transpose(Image.FLIP_TOP_BOTTOM).resize((x1 - x0, fy1 - fy0))
                    img.paste(a.crop((x0, fy0, x1, fy1)), (x0, fy0), m)
            self._photo = ImageTk.PhotoImage(img)
            self.cv.itemconfig(self._bg_item, image=self._photo)
            self.root.after(15, frame)
        frame()

    def _wait_voice(self, gen, steps, i, at_least_ms=0, waited=0):
        """Go on to the next part as soon as Tin has (nearly) finished saying this one - no fixed long pauses.
        In a lesson, stop at the end of each step until you press Next."""
        if gen != self._gen or self.win is None:
            return
        left = 0.0
        try:
            left = float(self.say_left()) if getattr(self, "say_left", None) else 0.0
        except Exception:
            left = 0.0
        if (left > 0.1 or waited < at_least_ms) and waited < 12000:
            self.root.after(60, lambda: self._wait_voice(gen, steps, i, at_least_ms, waited + 60))
            return
        nxt = i + 1
        if getattr(self, "_staged", False) and nxt < len(steps) and \
                _stage_of(steps[nxt].get("_el") or {}) > _stage_of(steps[i].get("_el") or {}):
            self._gate = (gen, steps, nxt)
            self.live.on_ready(steps[:nxt])
            self._update_nav()
            self.status.config(text="Next ▶ to go on")
            return
        self.root.after(20, lambda: self._next(gen, steps, nxt))

    # ----- drag to turn a 3D drawing -----
    def _spin_start(self, e):
        if not getattr(self, "_scene", None) or not getattr(self, "_ready", False):
            return
        self._spin_x, self._spin_base = e.x, self._yaw
        self.cv.config(cursor="fleur")

    def _spin_move(self, e):
        if self._spin_x is None:
            return
        self._yaw = self._spin_base + (e.x - self._spin_x) * 0.6
        self._spin_request(preview=True)

    def _spin_end(self, e):
        if self._spin_x is None:
            return
        self._spin_x = None
        self.cv.config(cursor="")
        self._spin_request(preview=False)

    def _spin_request(self, preview):
        self._spin_want = (self._yaw, preview)
        if self._spin_job is None:
            self._spin_run()

    def _spin_run(self):
        """Render the turned scene on a helper thread (quick and rough while dragging, sharp when you let go)."""
        import threading

        want, self._spin_want = self._spin_want, None
        if want is None:
            self._spin_job = None
            return
        yaw, preview = want
        gen, scene, K = self._gen, self._scene, self.K
        self._spin_result = None

        def work():
            self._spin_result = (gen, render_scene_layer(scene, K, yaw=yaw, max_scale=0.4 if preview else 1.0))
        threading.Thread(target=work, daemon=True).start()
        self._spin_job = self.root.after(16, self._spin_poll)

    def _spin_poll(self):
        if self._spin_result is None:
            self._spin_job = self.root.after(16, self._spin_poll)
            return
        gen, layer = self._spin_result
        if gen == self._gen and layer and self.win is not None:
            self._recompose(layer)
        self._spin_job = None
        if self._spin_want is not None:
            self._spin_run()

    def _recompose(self, layer):
        """Redraw the whole board at once with a new 3D layer (labels and 2D parts stay where they are)."""
        import paint

        img = paint.new_canvas(self.IW * SS, self.IH * SS, self.K, (self.spec or {}).get("title") or "")
        steps = [dict(st) for st in self._steps]
        for st in steps:
            if st.get("in_scene") or st.get("solid"):
                st.pop("layer", None)
            st.pop("need_layer", None)
        if layer:
            mark_scene(steps, layer)
        if abs(self._yaw) > 0.5:  # turned: the 3D objects' name labels would point at the wrong place
            import render3d

            keep = []
            for st in steps:
                el = st.get("_el") or {}
                if el.get("_mlabel"):
                    continue
                if el.get("type") in render3d.SCENE_TYPES:
                    st["texts"] = []
                keep.append(st)
            steps = keep
        placed = []
        for st in steps:
            if (st.get("_el") or {}).get("_i") in self.live.dyn:
                continue  # the moving parts are drawn by the live layer
            try:
                paint.paint(img, st, self.K, placed)
            except Exception:
                continue
        self.img = img
        self.live.base, self.live.base_key, self.live.base_placed = img.copy(), None, placed
        if self.live.dyn and self._ready:
            self.live.base_key = (self.K, self._yaw, paint.SKETCH, id(self.live.steps))
            self.live.request(sharp=True)
        self._show(img)

    def compose_without(self, group, yaw, steps, scene, K, title):
        """The board as it would look without one 3D model (for tap effects: what's behind it). Pure PIL, so it
        can run on a helper thread."""
        import paint

        rest = [e for e in scene if e.get("group") != group]
        layer = render_scene_layer(rest, K, yaw=yaw) if rest else None
        img = paint.new_canvas(int(BOARD_W * K / SS) * SS, int(BOARD_H * K / SS) * SS, K, title)
        steps = [dict(st) for st in steps]
        for st in steps:
            if st.get("in_scene") or st.get("solid"):
                st.pop("layer", None)
            st.pop("need_layer", None)
        if layer:
            mark_scene(steps, layer)
        else:
            for st in steps:
                if st.get("solid"):
                    st["in_scene"] = True
        placed = []
        for st in steps:
            if (st.get("_el") or {}).get("_i") in self.live.dyn:
                continue
            try:
                paint.paint(img, st, K, placed)
            except Exception:
                continue
        return img

    def replay(self):
        if self.spec:
            self.play(getattr(self, "_orig", None) or self.spec, remember=False)

    def earlier(self):
        if not self.history:
            return
        self._view = (self._view - 1) % len(self.history)
        self.play(self.history[self._view], remember=False)

    def go_back(self, which="previous"):
        """Show an earlier board exactly as it was. which: 'previous', or 'first' = the first board of the
        drawings you've been making just now (boards drawn within a few minutes of each other)."""
        if not self.history:
            return False
        cur = self._view if 0 <= self._view < len(self.history) else len(self.history) - 1
        if which == "first":
            i = cur
            while i > 0:
                t1, t0 = self.history[i].get("_t"), self.history[i - 1].get("_t")
                if not t1 or not t0 or t1 - t0 > 600:
                    break
                i -= 1
            idx = i
        else:
            idx = max(0, cur - 1)
        self._view = idx
        self.play(self.history[idx], remember=False)
        return True

    def open_last(self):
        if self.history:
            self._view = len(self.history) - 1
            self.play(self.history[-1], remember=False)
        else:
            self.play({"title": "Tin Whiteboard", "elements": [
                {"type": "text", "x": 230, "y": 290, "size": "big", "color": "blue",
                 "text": "Ask Tin to explain something"}]}, remember=False)

    def close(self):
        self._gen += 1
        self.live.reset()
        for p in list(self.peers):
            p.close()
        self.peers = []
        if self.win is not None:
            try:
                self.win.destroy()
            except Exception:
                pass
        self.win = None
        self._full = None
        if not self.is_child:
            try:
                import wb_live

                wb_live.pill_for(self.root).hide("board")
            except Exception:
                pass

    def _out(self, ext):
        import os
        import time

        folder = os.path.join(os.path.expanduser("~"), "Pictures", "Tin")
        os.makedirs(folder, exist_ok=True)
        return folder, os.path.join(folder, time.strftime("board-%Y%m%d-%H%M%S") + ext)

    def _current(self, scale=1.6):
        """The board as it looks now (sliders and turning included), as a big sharp picture."""
        from PIL import Image

        if self.img is None:
            return render_image(self.spec, scale)
        f = scale / self.scale
        return self.img.resize((int(self.img.width / SS * f), int(self.img.height / SS * f)),
                               Image.LANCZOS).convert("RGB")

    def save(self):
        if not self.spec:
            return
        import os

        folder, path = self._out(".png")
        self._current().save(path)
        self.status.config(text=f"Saved to {path}")
        try:
            os.startfile(folder)
        except Exception:
            pass

    def save_pdf(self):
        if not self.spec:
            return
        import os

        _folder, path = self._out(".pdf")
        self._current().save(path, "PDF", resolution=150)
        self.status.config(text=f"Saved PDF to {path}")
        try:
            os.startfile(path)
        except Exception:
            pass

    def copy(self):
        if not self.spec:
            return
        try:
            copy_image_to_clipboard(self._current(1.4))
            self.status.config(text="Copied - paste it anywhere with Ctrl+V")
        except Exception as e:  # noqa: BLE001
            self.status.config(text=f"Couldn't copy: {e}")


def _stage_of(el):
    try:
        return int(float(el.get("stage") or 0))
    except (TypeError, ValueError):
        return 0
