"""Interactive whiteboard: sliders, things that move, dots flowing along wires/pipes, click a part to ask about it,
tap-the-part quizzes, lesson steps (Next/Back), drawing on the board yourself, and the floating "Clear" pill.

Everything here is light: no browser, no new installs. Moving dots are canvas items (almost free); a board with
sliders/animation only redraws its moving parts on top of a cached picture of the still parts.

What Tin can add to a board (all optional):
  controls   [{var, label, min, max, step, value, unit}]  sliders under the board
  vars       {name: number}                              fixed numbers for expressions
  animate    true (loop: seconds)                        runs the clock t (seconds)
  quiz       [{q, answer, explain}]                      "tap the relief valve" questions (answer = a part name)
  card_titles ["...", "..."]                              several cards side by side (elements say card: 0/1/..)
On an element:
  live       [{field: "x", expr: "200+V*20"}]            a field that follows the sliders / the clock
             (any field may also be written directly as "=200+V*20")
  text/label may contain {V} or {V*2:.1f}
  flow       true -> dots flow along a wire/line/arrow/curve;  flow_speed: number or "=expr"
  stage      1, 2, 3...  -> lesson steps
  part / ask a name for the part and the question a click asks
  type "hotspot" (x, y, w, h, part, ask)                  an invisible clickable area
"""
import ast
import math
import re
import time

_GLOW_CACHE = {}


def _glow_image(r, color, cone=False):
    """A soft see-through glow (PIL RGBA -> Tk image); with cone=True also a beam of light shining down."""
    from PIL import Image, ImageColor, ImageTk
    import numpy as np

    r = max(6, min(400, int(r)))
    key = (r, color, cone)
    if key in _GLOW_CACHE:
        return _GLOW_CACHE[key]
    try:
        cr, cg, cb = ImageColor.getrgb(color)[:3]
    except Exception:  # noqa: BLE001
        cr, cg, cb = 255, 233, 168
    if cone:  # lamp light: warm yellow, whatever the bulb's colour
        cr, cg, cb = (int(cr * 0.3 + 255 * 0.7), int(cg * 0.3 + 196 * 0.7), int(cb * 0.3 + 64 * 0.7))
    if not cone:
        yy, xx = np.mgrid[-r:r + 1, -r:r + 1].astype(np.float32)
        d = np.sqrt(xx * xx + yy * yy) / r
        a = np.clip(1 - d, 0, 1) ** 1.6 * 255
    else:  # a warm halo at the top + a widening beam under the bulb
        H, W = int(r * 2.6), r * 2 + 1
        yy, xx = np.mgrid[0:H, -r:r + 1].astype(np.float32)
        d = np.sqrt(xx * xx + yy * yy) / (r * 0.75)
        halo = np.clip(1 - d, 0, 1) ** 1.4 * 255
        spread = 0.35 + yy / H * 0.9
        beam = np.clip(1 - np.abs(xx) / (r * spread + 1), 0, 1) ** 0.7 * np.clip(1 - yy / H, 0, 1) ** 1.1 * 150
        a = np.maximum(halo, beam)
    rgba = np.zeros(a.shape + (4,), np.uint8)
    rgba[..., 0], rgba[..., 1], rgba[..., 2] = cr, cg, cb
    rgba[..., 3] = a.astype(np.uint8)
    im = ImageTk.PhotoImage(Image.fromarray(rgba, "RGBA"))
    if len(_GLOW_CACHE) > 60:
        _GLOW_CACHE.clear()
    _GLOW_CACHE[key] = im
    return im

# ------------------------------------------------------------------ safe maths for expressions


def _ease(x):
    x = max(0.0, min(1.0, float(x)))
    return x * x * (3 - 2 * x)


def _spring(x, bounce=0.35):
    """0 -> 1 with an overshoot that settles (like a spring animation)."""
    x = max(0.0, float(x))
    zeta = max(0.05, min(0.99, 1 - float(bounce)))
    w = 9.0
    wd = w * math.sqrt(1 - zeta * zeta)
    return 1 - math.exp(-zeta * w * x) * (math.cos(wd * x) + zeta * w / wd * math.sin(wd * x))


FUNCS = {
    "sin": math.sin, "cos": math.cos, "tan": math.tan, "asin": lambda v: math.asin(max(-1, min(1, v))),
    "acos": lambda v: math.acos(max(-1, min(1, v))), "atan": math.atan, "atan2": math.atan2,
    "sqrt": lambda v: math.sqrt(max(0.0, v)), "abs": abs, "min": min, "max": max, "round": round,
    "floor": math.floor, "ceil": math.ceil, "exp": lambda v: math.exp(max(-60.0, min(60.0, v))),
    "log": lambda v: math.log(v) if v > 0 else 0.0, "log10": lambda v: math.log10(v) if v > 0 else 0.0,
    "radians": math.radians, "degrees": math.degrees, "hypot": math.hypot,
    "clamp": lambda v, a=0.0, b=1.0: max(a, min(b, v)),
    "lerp": lambda a, b, f: a + (b - a) * f,
    "ease": _ease, "spring": _spring,
    "tri": lambda v: 1 - abs((v % 2) - 1),        # 0..1..0 every 2
    "saw": lambda v: v % 1,                        # 0..1 every 1
    "step": lambda v, edge=0.0: 1.0 if v >= edge else 0.0,
    "sign": lambda v: (v > 0) - (v < 0),
}
CONSTS = {"pi": math.pi, "e": math.e, "tau": math.tau}
_OK_NODES = (ast.Expression, ast.BinOp, ast.UnaryOp, ast.BoolOp, ast.Compare, ast.IfExp, ast.Call, ast.Name,
             ast.Load, ast.Constant, ast.Add, ast.Sub, ast.Mult, ast.Div, ast.FloorDiv, ast.Mod, ast.Pow,
             ast.USub, ast.UAdd, ast.Not, ast.And, ast.Or, ast.Lt, ast.LtE, ast.Gt, ast.GtE, ast.Eq, ast.NotEq)
_CACHE = {}


def compile_expr(src):
    """(code, names) for a maths expression, or None if it isn't plain safe maths."""
    src = str(src).strip().lstrip("=").strip().replace("^", "**")
    if src in _CACHE:
        return _CACHE[src]
    out = None
    try:
        if len(src) <= 300:
            tree = ast.parse(src, mode="eval")
            names = set()
            ok = True
            for n in ast.walk(tree):
                if not isinstance(n, _OK_NODES):
                    ok = False
                    break
                if isinstance(n, ast.Constant) and not isinstance(n.value, (int, float)):
                    ok = False
                    break
                if isinstance(n, ast.Call) and not (isinstance(n.func, ast.Name) and n.func.id in FUNCS):
                    ok = False
                    break
                if isinstance(n, ast.Name) and n.id not in FUNCS:
                    names.add(n.id)
                if isinstance(n, ast.BinOp) and isinstance(n.op, ast.Pow):
                    if isinstance(n.right, ast.Constant) and abs(n.right.value) > 12:
                        ok = False
                        break
            if ok:
                out = (compile(tree, "<board>", "eval"), names - set(CONSTS))
    except Exception:  # noqa: BLE001
        out = None
    _CACHE[src] = out
    return out


def ev(src, env, default=None):
    c = compile_expr(src)
    if not c:
        return default
    try:
        v = eval(c[0], {"__builtins__": {}}, {**FUNCS, **CONSTS, **env})  # noqa: S307 - checked above
        v = float(v)
        if math.isnan(v) or math.isinf(v):
            return default
        return v
    except Exception:  # noqa: BLE001
        return default


def _fmt_num(v):
    if abs(v - round(v)) < 1e-9:
        return str(int(round(v)))
    return f"{v:.2f}".rstrip("0").rstrip(".")


_TPL = re.compile(r"\{([^{}:]+?)(?::([.\d]*[fdg%]))?\}")


def fill_text(s, env):
    """'I = {V/R:.2f} A' -> 'I = 0.50 A'. Unknown things stay as they were."""
    if not isinstance(s, str) or "{" not in s:
        return s

    def rep(m):
        v = ev(m.group(1), env)
        if v is None:
            return m.group(0)
        spec = m.group(2)
        try:
            return format(v, spec) if spec else _fmt_num(v)
        except Exception:  # noqa: BLE001
            return _fmt_num(v)
    return _TPL.sub(rep, s)


TEXT_KEYS = ("text", "label", "title")
NO_EVAL = ("type", "prompt", "style", "name", "d", "say", "ask", "part", "kind", "direction", "material", "color",
           "fill", "stroke", "shade", "tap", "show_if")


def _names_in(v, acc):
    if isinstance(v, str):
        if v.startswith("="):
            c = compile_expr(v)
            if c:
                acc |= c[1]
        elif "{" in v:
            for m in _TPL.finditer(v):
                c = compile_expr(m.group(1))
                if c:
                    acc |= c[1]
    elif isinstance(v, list):
        for x in v:
            _names_in(x, acc)
    elif isinstance(v, dict):
        for k, x in v.items():
            if k not in NO_EVAL:
                _names_in(x, acc)
    return acc


MOVES = ("launch", "takeoff", "blastoff", "fly", "drive", "jump", "bounce", "spin", "flip", "grow")
_MODELS = ("rocket", "house", "tree", "snowman", "table", "robot", "car", "plane", "chair", "atom", "planet",
           "lamp", "cup", "castle", "tank", "boat", "vase", "bottle", "bowl", "pawn", "wine glass")


def fix_type(el):
    """The AI sometimes forgets 'type' or writes it another way ({'arrow': true}, {'kind': 'flow'}, a model with only
    a name...). Work out what it meant, so a tank isn't drawn as a plain line."""
    el = dict(el)
    t = str(el.get("type") or "").lower().strip()
    if t == "line" and el.get("arrow"):
        t = "arrow"
    if not t:
        k = str(el.get("kind") or "").lower()
        if el.get("nodes") or k == "flow":
            t = "flow"
        elif k in ("bar", "line", "pie") and (el.get("values") or el.get("series")):
            t = "chart"
        elif str(el.get("name") or "").lower() in _MODELS or str(el.get("model") or "").lower() in _MODELS \
                or (el.get("name") and isinstance(el.get("build"), list)):
            t = "model"
            el["name"] = str(el.get("name") or el.get("model")).lower()
        elif el.get("prompt"):
            t = "picture"
        elif el.get("profile"):
            t = "lathe"
        elif el.get("points"):
            t = "wire" if el.get("flow") else "curve"
        elif el.get("arrow"):
            t = "arrow"
        elif "x2" in el and "y2" in el:
            t = "line"
        elif "r" in el:
            t = "circle"
        elif el.get("text"):
            t = "text"
        elif el.get("label") and "x" in el:
            t = "text"
            el["text"] = el["label"]
        elif el.get("id") and el.get("text") is not None:
            t = "_node"  # a loose flow-chart box (joined to its flow below)
    if t == "kind":
        t = "flow"
    el["type"] = t or "text"
    return el


def fix_elements(els):
    """fix_type for every element, and loose flow-chart boxes put back into their flow chart."""
    out = [fix_type(e) for e in els if isinstance(e, dict)]
    nodes = [e for e in out if e["type"] == "_node"]
    if nodes:
        flows = [e for e in out if e["type"] == "flow" and not e.get("nodes")]
        if flows:
            flows[0]["nodes"] = [{k: v for k, v in n.items() if k in ("id", "text", "shape", "color")} for n in nodes]
        else:
            for n in nodes:
                n["type"] = "text"
        out = [e for e in out if e["type"] != "_node"]
    return out


def normalise(el):
    """Apply the element's 'live' list ([{field, expr}]) as '=expr' fields."""
    el = dict(el)
    for item in el.pop("live", None) or []:
        if isinstance(item, dict) and item.get("field") and item.get("expr") not in (None, ""):
            el[str(item["field"])] = "=" + str(item["expr"]).lstrip("=")
    if el.get("flow_speed") not in (None, "") and isinstance(el.get("flow_speed"), str) \
            and not el["flow_speed"].startswith("="):
        el["flow_speed"] = "=" + el["flow_speed"]
    if isinstance(el.get("show_if"), str) and el["show_if"].strip() and not el["show_if"].startswith("="):
        el["show_if"] = "=" + el["show_if"].strip()
    return el


def resolve(v, env, key=""):
    if isinstance(v, str):
        if key in NO_EVAL:
            return v
        if v.startswith("="):
            r = ev(v, env)
            return 0.0 if r is None else r
        if key in TEXT_KEYS:
            return fill_text(v, env)
        return v
    if isinstance(v, list):
        return [resolve(x, env, key) for x in v]
    if isinstance(v, dict):
        return {k: (x if k in ("flow_speed",) else resolve(x, env, k)) for k, x in v.items()}
    return v


def dynamic_names(el):
    return _names_in({k: v for k, v in el.items() if k != "flow_speed"}, set())


def resolve_spec(spec, env=None):
    """The spec with every expression worked out (sliders at their start values, t = 0) and no hotspots - for
    pictures, thumbnails and saving."""
    env = dict(env or {})
    for k, v in (spec.get("vars") or {}).items():
        try:
            env.setdefault(str(k), float(v))
        except (TypeError, ValueError):
            pass
    for c in spec.get("controls") or []:
        if isinstance(c, dict) and c.get("var"):
            env.setdefault(str(c["var"]), _num(c.get("value"), _num(c.get("min"), 0)))
    env.setdefault("t", 0.0)
    env.setdefault("tap", 99.0)
    env.setdefault("power", 0.0)
    out = dict(spec)
    els = []
    for e in fix_elements(spec.get("elements") or []):
        e = normalise(e)
        if e.get("type") == "hotspot" or not visible(e, env):
            continue
        els.append(resolve(e, env))
    out["elements"] = els
    return out


def visible(el, env):
    """show_if: an expression like 'tap < 1' - the element is only drawn while it's true."""
    c = el.get("show_if")
    if c in (None, "", True):
        return True
    v = ev(c, env, 1.0)
    return bool(v)


# ------------------------------------------------------------------ where each part is (for clicks)
def _short(s, words=5):
    s = str(s or "").strip()
    return s if s and len(s.split()) <= words and len(s) <= 40 else ""


def part_name(el):
    t = el.get("type")
    if el.get("part"):
        return str(el["part"])
    if el.get("label"):
        return _short(el["label"], 6)
    if t == "text":
        return _short(el.get("text"), 4)
    if t == "model":
        return str(el.get("name") or "")
    if t in ("chart", "flow", "picture", "equation"):
        return _short(el.get("title") or el.get("label") or el.get("text") or "", 6)
    return ""


def _num(v, d=0.0):
    try:
        return float(v)
    except (TypeError, ValueError):
        return float(d)


def element_box(el, st):
    """The part's box on the board (board units) or None."""
    t = el.get("type")
    x, y = _num(el.get("x")), _num(el.get("y"))
    if t in ("chart", "flow", "picture", "hotspot", "card") or (t == "equation" and el.get("w")):
        w, h = _num(el.get("w"), 300), _num(el.get("h"), 200)
        if t == "card":
            return (x - w / 2, y - h / 2, x + w / 2, y + h / 2)
        return (x, y, x + w, y + h)
    if t in ("sphere",) or (t == "circle" and "x2" not in el):
        r = _num(el.get("r"), 40)
        return (x - r, y - r, x + r, y + r)
    if t in ("cube", "box", "cylinder", "cone", "pyramid", "capsule", "torus", "model", "lathe"):
        w = _num(el.get("w"), 120) * _num(el.get("scale"), 1)
        h = _num(el.get("h"), w) * (1 if t != "model" else 1.2)
        return (x - w / 2, y - h / 2, x + w / 2, y + h / 2)
    xs, ys = [], []
    for pts in (st or {}).get("strokes", []) or []:
        for p in pts:
            xs.append(p[0])
            ys.append(p[1])
    for pts, _c in (st or {}).get("fills", []) or []:
        for p in pts:
            xs.append(p[0])
            ys.append(p[1])
    for tx, ty, text, size, anchor, _c in (st or {}).get("texts", []) or []:
        wdt = len(str(text)) * size * 0.52
        x0 = tx - wdt / 2 if anchor == "center" else tx
        xs += [x0, x0 + wdt]
        ys += [ty - size * 0.7, ty + size * 0.7]
    for subs, *_rest in (st or {}).get("paths", []) or []:
        for pts, _closed in subs:
            for p in pts:
                xs.append(p[0])
                ys.append(p[1])
    if not xs:
        return None
    pad = 8
    return (min(xs) - pad, min(ys) - pad, max(xs) + pad, max(ys) + pad)


def flow_node_boxes(el):
    """[(text, box)] for each node of a 'flow' element (same layout as paint.draw_flow)."""
    try:
        import paint

        nodes = [n for n in (el.get("nodes") or []) if isinstance(n, dict) and n.get("id")]
        if not nodes:
            return []
        edges = []
        for e in el.get("edges") or []:
            if isinstance(e, (list, tuple)) and len(e) >= 2:
                edges.append((str(e[0]), str(e[1])))
            elif isinstance(e, dict):
                edges.append((str(e.get("from")), str(e.get("to"))))
        for n in nodes:
            n["id"] = str(n["id"])
        x, y = _num(el.get("x"), 60), _num(el.get("y"), 80)
        w, h = _num(el.get("w"), 880), _num(el.get("h"), 480)
        down = str(el.get("direction", "down")).lower() != "right"
        rows, _lv = paint._flow_layout(nodes, edges, "down" if down else "right")
        nlev = max(rows) + 1
        bw = min(170.0, (w / max(len(r) for r in rows.values()) - 30) if down else w / nlev - 50)
        bh = min(60.0, (h / nlev - 40) if down else h / max(len(r) for r in rows.values()) - 26)
        bw, bh = max(bw, 70), max(bh, 34)
        byid = {n["id"]: n for n in nodes}
        out = []
        for lvl, ids in rows.items():
            for j, i in enumerate(ids):
                if down:
                    cx, cy = x + w * (j + 0.5) / len(ids), y + h * (lvl + 0.5) / nlev
                else:
                    cx, cy = x + w * (lvl + 0.5) / nlev, y + h * (j + 0.5) / len(ids)
                txt = str(byid[i].get("text") or i)
                out.append((txt, (cx - bw / 2, cy - bh / 2, cx + bw / 2, cy + bh / 2)))
        return out
    except Exception:  # noqa: BLE001
        return []


def hotspots(steps, title=""):
    """[(name, ask, box, area)] for every clickable part, smallest first."""
    out = []
    for st in steps:
        el = st.get("_el") or {}
        if st.get("_hot"):  # a label Tin added to a picture
            b = element_box({}, st)
            if b:
                out.append((st["_hot"], "", b, {}))
            continue
        for name, fx, fy in st.get("_labels") or []:  # the parts found in a picture
            out.append((name, "", (fx - 38, fy - 30, fx + 38, fy + 30), {}))
        if el.get("type") == "flow":
            for txt, b in flow_node_boxes(el):
                out.append((_short(txt, 8) or txt[:40], "", b, {}))
        name = part_name(el)
        if not name and el.get("tap"):
            name = str(el.get("_model") or el.get("type") or "part")
        if not name:
            continue
        b = element_box(el, st)
        if b:
            out.append((name, str(el.get("ask") or ""), b, el))
    res = []
    for name, ask, (x0, y0, x1, y1), el in out:
        if x1 - x0 < 24:
            x0, x1 = (x0 + x1) / 2 - 12, (x0 + x1) / 2 + 12
        if y1 - y0 < 24:
            y0, y1 = (y0 + y1) / 2 - 12, (y0 + y1) / 2 + 12
        res.append((name, ask, (x0, y0, x1, y1), (x1 - x0) * (y1 - y0), el))
    res.sort(key=lambda r: r[3])
    return res


def _same(a, b):
    a = re.sub(r"[^a-z0-9 ]", "", str(a).lower()).strip()
    b = re.sub(r"[^a-z0-9 ]", "", str(b).lower()).strip()
    if not a or not b:
        return False
    if a == b or a in b or b in a:
        return True
    wa, wb = set(a.split()) - {"the", "a", "an", "of"}, set(b.split()) - {"the", "a", "an", "of"}
    return bool(wa) and len(wa & wb) >= max(1, min(len(wa), len(wb)) - 0)


# ------------------------------------------------------------------ polyline helpers (flowing dots)
def _polyline(st):
    pts = []
    for s in st.get("strokes") or []:
        if len(s) >= 2:
            if pts and math.hypot(pts[-1][0] - s[0][0], pts[-1][1] - s[0][1]) > 2:
                pts.append(None)  # a gap between pieces
            pts.extend((float(p[0]), float(p[1])) for p in s)
    for subs, *_r in st.get("paths") or []:
        for s, _c in subs:
            if len(s) >= 2:
                if pts:
                    pts.append(None)
                pts.extend((float(p[0]), float(p[1])) for p in s)
    segs, total = [], 0.0
    prev = None
    for p in pts:
        if p is None:
            prev = None
            continue
        if prev is not None:
            L = math.hypot(p[0] - prev[0], p[1] - prev[1])
            if L > 0.01:
                segs.append((prev, p, total, L))
                total += L
        prev = p
    return segs, total


def _at(segs, d):
    for a, b, s0, L in segs:
        if d <= s0 + L:
            f = (d - s0) / L
            return a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f
    a, b, _s0, _L = segs[-1]
    return b


# ------------------------------------------------------------------ Windows 11 rounded corners
def round_corners(tk_window):
    try:
        import ctypes

        import winutil

        hwnd = winutil.hwnd_of(tk_window)
        pref = ctypes.c_int(2)  # DWMWCP_ROUND
        ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 33, ctypes.byref(pref), 4)
    except Exception:  # noqa: BLE001
        pass


# ------------------------------------------------------------------ the floating "Clear" pill
class ClearPill:
    """A small pill near the bottom of the screen that is only there while something is drawn."""

    def __init__(self, root):
        self.root = root
        self.win = None
        self.owners = {}  # name -> (clear_fn, replay_fn or None)

    def show(self, owner, on_clear, on_replay=None):
        self.owners[owner] = (on_clear, on_replay)
        self._build()

    def hide(self, owner):
        self.owners.pop(owner, None)
        if not self.owners and self.win is not None:
            try:
                self.win.destroy()
            except Exception:  # noqa: BLE001
                pass
            self.win = None
        elif self.owners:
            self._build()

    def _clear_all(self):
        for _name, (fn, _r) in list(self.owners.items()):
            try:
                fn()
            except Exception:  # noqa: BLE001
                pass
        self.owners.clear()
        self.hide("")

    def _replay(self):
        for _name, (_fn, r) in list(self.owners.items()):
            if r:
                try:
                    r()
                except Exception:  # noqa: BLE001
                    pass
                return

    def _build(self):
        import tkinter as tk

        import winutil

        k = winutil.dpi_scale()
        if self.win is not None:
            try:
                self.win.destroy()
            except Exception:  # noqa: BLE001
                pass
        w = self.win = tk.Toplevel(self.root)
        w.overrideredirect(True)
        w.attributes("-topmost", True)
        w.configure(bg="#D9D9D4")
        inner = tk.Frame(w, bg="#FFFFFF")
        inner.pack(padx=1, pady=1)

        def pill(text, fn):
            b = tk.Label(inner, text=text, bg="#FFFFFF", fg="#2A2E35", font=("Segoe UI Semibold", 9),
                         padx=int(10 * k), pady=int(3 * k), cursor="hand2")
            b.bind("<Button-1>", lambda e: fn())
            b.bind("<Enter>", lambda e: b.config(bg="#EEF2FF"))
            b.bind("<Leave>", lambda e: b.config(bg="#FFFFFF"))
            b.pack(side="left")
        if any(r for _f, r in self.owners.values()):
            pill("↻", self._replay)
        pill("Clear", self._clear_all)
        w.update_idletasks()
        winutil.polish(w, inner, "#D9D9D4", "#FFFFFF")
        mx, my = winutil.cursor_pos()
        l, t, r, b = winutil.monitor_rect_at(mx, my)
        ww, wh = w.winfo_reqwidth(), w.winfo_reqheight()
        w.geometry(f"+{l + int(18 * k)}+{b - wh - int(64 * k)}")
        round_corners(w)
        try:
            winutil.exclude_from_capture(w)
        except Exception:  # noqa: BLE001
            pass


_PILL = {}


def pill_for(root):
    if root not in _PILL:
        _PILL[root] = ClearPill(root)
    return _PILL[root]


# ------------------------------------------------------------------ the live part of one board window
class Live:
    """Sliders, clock, flowing dots, hover/click on parts, quiz and pen for one WhiteboardWindow."""

    FLOW_GAP = 34  # board units between flowing dots

    def __init__(self, wb):
        self.wb = wb
        self.env = {}
        self.shared = None   # a Deck's env when the board is one of several cards
        self.jobs = []
        self._lit = {}
        self.reset()

    # ----- set up / tear down -----
    def reset(self):
        for j in getattr(self, "jobs", []):
            try:
                self.wb.root.after_cancel(j)
            except Exception:  # noqa: BLE001
                pass
        self.jobs = []
        self.tick_job = None
        self.spec = None
        self.dyn = {}          # element index -> original (unresolved) element
        self.flows = []        # [element index, step]
        self.dots = []         # canvas items per flow
        self.offsets = []
        self.hot = []
        self.ready = False
        self.playing = False
        self.uses_t = False
        self.loop = 0.0
        self.t = 0.0
        self.t_last = None
        self.dirty = False
        self.base = None
        self.base_key = None
        self.quiz = []
        self.quiz_i = 0
        self.score = 0
        self.pen = False
        self.pen_lines = []
        self._hover = None
        self.uses_tap = False
        self.tap_at = None
        self._sprites = {}

    def prepare(self, spec):
        """A copy of spec with every expression worked out (for the first drawing) - and remember what moves."""
        self.reset()
        self.spec = spec
        els = [normalise(e) for e in fix_elements(spec.get("elements") or [])]
        env = self.env if self.shared is None else self.shared
        env.setdefault("tap", 99.0)
        env.setdefault("power", 0.0)  # a switch model turns this 0 <-> 1  # seconds since a part with 'tap' was tapped (99 = not yet)
        for k, v in (spec.get("vars") or {}).items():
            try:
                env.setdefault(str(k), float(v))
            except (TypeError, ValueError):
                pass
        for c in spec.get("controls") or []:
            if isinstance(c, dict) and c.get("var"):
                env.setdefault(str(c["var"]), _num(c.get("value"), _num(c.get("min"), 0)))
        env.setdefault("t", 0.0)
        self.loop = _num(spec.get("loop"), 0)
        out = []
        for i, el in enumerate(els):
            names = dynamic_names(el)
            if el.get("show_if") not in (None, "", True):
                c = compile_expr(el["show_if"])
                names |= (c[1] if c else set()) | {"_show"}
            if names and el.get("type") not in ("picture", "model") and el.get("type") not in _scene_types():
                self.dyn[i] = el
                if "t" in names:
                    self.uses_t = True
                if "tap" in names:
                    self.uses_tap = True
            r = resolve(el, env)
            r["_i"] = i
            if not visible(el, env):
                r["_hidden"] = True
            out.append(r)
        if spec.get("animate") and not self.uses_t:
            self.uses_t = any("t" in str(e.get("flow_speed", "")) for e in els)
        self.playing = bool(spec.get("animate")) or self.uses_t
        self.quiz = [q for q in (spec.get("quiz") or []) if isinstance(q, dict) and q.get("answer")]
        res = dict(spec)
        res["elements"] = out
        return res

    @property
    def vars(self):
        return self.env if self.shared is None else self.shared

    def has_controls(self):
        s = self.spec or {}
        return bool(s.get("controls")) or self.uses_t or bool(self.quiz)

    def build_controls(self, frame):
        """Sliders, play/pause and the quiz line, under the board."""
        import tkinter as tk

        for c in frame.winfo_children():
            c.destroy()
        s = self.spec or {}
        k = self.wb.k
        bg = frame.cget("bg")
        fg, muted, acc = "#2A2E35", "#6B7280", "#2F6BFF"
        any_row = False
        if self.uses_t:
            row = tk.Frame(frame, bg=bg)
            row.pack(fill="x", pady=(0, 2))
            self.play_btn = tk.Label(row, text="⏸" if self.playing else "▶", bg=bg, fg=acc, cursor="hand2",
                                     font=("Segoe UI Symbol", 11))
            self.play_btn.pack(side="left")
            self.play_btn.bind("<Button-1>", lambda e: self.toggle_play())
            tk.Label(row, text="moving example", bg=bg, fg=muted, font=("Segoe UI", 8)).pack(side="left", padx=6)
            any_row = True
        for c in (s.get("controls") or [])[:5]:
            if not isinstance(c, dict) or not c.get("var"):
                continue
            var = str(c["var"])
            lo, hi = _num(c.get("min"), 0), _num(c.get("max"), 10)
            if hi <= lo:
                hi = lo + 1
            stp = _num(c.get("step"), 0) or (hi - lo) / 100
            unit = str(c.get("unit") or "")
            row = tk.Frame(frame, bg=bg)
            row.pack(fill="x")
            tk.Label(row, text=str(c.get("label") or var)[:22], bg=bg, fg=fg, font=("Segoe UI", 9), width=14,
                     anchor="w").pack(side="left")
            val = tk.Label(row, text="", bg=bg, fg=acc, font=("Segoe UI Semibold", 9), width=9, anchor="e")
            dv = tk.DoubleVar(value=self.vars.get(var, lo))

            def changed(_v, var=var, dv=dv, val=val, unit=unit):
                self.vars[var] = float(dv.get())
                val.config(text=_fmt_num(self.vars[var]) + (" " + unit if unit else ""))
                self.request()
            sc = tk.Scale(row, from_=lo, to=hi, resolution=stp, orient="horizontal", variable=dv, showvalue=False,
                          command=changed, bg=bg, troughcolor="#E4E7EE", highlightthickness=0, bd=0,
                          sliderrelief="flat", sliderlength=int(16 * k), width=int(9 * k), activebackground=acc)
            sc.pack(side="left", fill="x", expand=True, padx=6)
            sc.bind("<ButtonRelease-1>", lambda e: self.request(sharp=True))
            val.pack(side="left")
            val.config(text=_fmt_num(self.vars.get(var, lo)) + (" " + unit if unit else ""))
            any_row = True
        if self.quiz:
            self.quiz_lbl = tk.Label(frame, text="", bg=bg, fg=fg, font=("Segoe UI Semibold", 10), anchor="w",
                                     justify="left", wraplength=int(self.wb.W * 0.95))
            self.quiz_lbl.pack(fill="x", pady=(2, 0))
            any_row = True
        return any_row

    # ----- after the board is drawn -----
    def on_ready(self, steps):
        self.ready = True
        self.steps = steps
        title = (self.spec or {}).get("title", "")
        self.title = title
        self.hot = hotspots(steps, title)
        self.flows = []
        for st in steps:
            el = st.get("_el") or {}
            if el.get("flow") not in (None, False, 0, "", "false") and el.get("type") not in ("text",):
                self.flows.append(st)
        self._make_dots()
        self._prepare_without()
        if self.quiz:
            self.quiz_i, self.score = 0, 0
            self._ask_quiz()
        if self.dyn or self.flows or self.uses_t:
            self.t_last = time.time()
            self.request()
            self._loop()

    def _make_dots(self):
        cv = self.wb.cv
        cv.delete("flow")
        self.dots, self.offsets = [], []
        for st in self.flows:
            segs, total = _polyline(st)
            n = int(total // self.FLOW_GAP) if total > 1 else 0
            items = []
            col = (st.get("_el") or {}).get("flow_color") or "#2F6BFF"
            for _ in range(min(n, 80)):
                items.append(cv.create_oval(0, 0, 0, 0, fill=_hexcol(col), outline="", tags=("flow",)))
            self.dots.append((st, segs, total, items))
            self.offsets.append(0.0)
        self._place_dots()

    def _place_dots(self):
        ds = self.wb.ds
        r = max(2.5, 7.0 * ds)
        for (st, segs, total, items), off in zip(self.dots, self.offsets):
            if not segs or not items:
                continue
            gap = total / len(items)
            for j, it in enumerate(items):
                d = (off + j * gap) % total
                x, y = _at(segs, d)
                self.wb.cv.coords(it, x * ds - r, y * ds - r, x * ds + r, y * ds + r)
        self.wb.cv.tag_raise("flow")

    def toggle_play(self):
        self.playing = not self.playing
        self.t_last = time.time()
        try:
            self.play_btn.config(text="⏸" if self.playing else "▶")
        except Exception:  # noqa: BLE001
            pass
        if not self.playing:
            self.request(sharp=True)

    def request(self, sharp=False, _peers=True):
        self.dirty = True
        self.sharp = sharp
        if self.ready and self.tick_job is None:
            self.tick_job = self.wb.root.after(1, self._loop)
        if _peers:  # cards shown together share their sliders
            owner = getattr(self.wb, "peers_owner", None)
            group = ([owner] + list(owner.peers)) if owner is not None else list(self.wb.peers)
            for p in group:
                if p is not self.wb and getattr(p, "live", None) is not None:
                    p.live.request(sharp, _peers=False)

    def after_resize(self):
        """The card changed size: put the moving dots and marks where they belong again."""
        self.leave()
        self.clear_pen()
        self.wb.cv.delete("quizmark")
        if self.dots:
            self._place_dots()

    def _loop(self):
        """About 30 frames a second while something moves; nothing at all when still."""
        self.tick_job = None
        if not self.ready or self.wb.win is None:
            return
        now = time.time()
        dt = min(0.1, now - (self.t_last or now))
        self.t_last = now
        moving = False
        if getattr(self, "tap_at", None) is not None:
            self.vars["tap"] = now - self.tap_at
            if self.uses_tap:  # only redraw if a drawing really follows the tap clock
                self.dirty = True
                moving = True
            if self.vars["tap"] > 6:
                self.tap_at = None
                self.vars["tap"] = 99.0
        if self.playing and self.uses_t:
            self.t += dt
            if self.loop > 0:
                self.t %= self.loop
            self.vars["t"] = self.t
            self.dirty = True
            moving = True
        if self.dots:
            for i, (st, segs, total, items) in enumerate(self.dots):
                if not items:
                    continue
                el = st.get("_el") or {}
                sp = el.get("flow_speed")
                spd = ev(sp, self.vars, 90.0) if isinstance(sp, str) else _num(sp, 90.0) if sp is not None else 90.0
                if el.get("flow") not in (True, 1, "true") and isinstance(el.get("flow"), (int, float)):
                    spd = float(el["flow"])
                if self.playing or not self.uses_t:
                    self.offsets[i] = (self.offsets[i] + spd * dt) % max(total, 1)
                moving = moving or abs(spd) > 0.01
            self._place_dots()
        if self.dirty and self.dyn:
            self.dirty = False
            self._redraw(sharp=getattr(self, "sharp", False) or not self.playing)
            if self.dots:
                self._refresh_dot_paths()
        else:
            self.dirty = False
        if moving:
            self.tick_job = self.wb.root.after(33, self._loop)

    def _refresh_dot_paths(self):
        """A flowing wire that moves with a slider: follow its new shape."""
        new = []
        for (st, segs, total, items) in self.dots:
            i = (st.get("_el") or {}).get("_i")
            if i in self.dyn and getattr(self, "_last_steps", {}).get(i):
                s2 = self._last_steps[i]
                segs, total = _polyline(s2)
            new.append((st, segs, total, items))
        self.dots = new

    def _redraw(self, sharp=False):
        """The still parts come from a cached picture; only the moving parts are painted again."""
        import paint
        from PIL import Image

        import whiteboard as W

        wb = self.wb
        key = (wb.K, getattr(wb, "_yaw", 0.0), paint.SKETCH, id(self.steps))
        if self.base is None or self.base_key != key:
            img = paint.new_canvas(wb.IW * W.SS, wb.IH * W.SS, wb.K, (self.spec or {}).get("title") or "")
            placed = []
            for st in self.steps:
                if (st.get("_el") or {}).get("_i") in self.dyn:
                    continue
                try:
                    paint.paint(img, st, wb.K, placed)
                except Exception:  # noqa: BLE001
                    pass
            self.base, self.base_key, self.base_placed = img, key, placed
        img = self.base.copy()
        placed = list(self.base_placed)
        self._last_steps = {}
        staged = getattr(wb, "_staged", False)
        shown = {(st.get("_el") or {}).get("_i") for st in self.steps}  # (a lesson: only steps reached so far)
        for i, el in self.dyn.items():
            if staged and i not in shown:
                continue
            if not visible(el, self.vars):
                continue
            try:
                r = resolve(el, self.vars)
                r["_i"] = i
                st = W.element_steps(r)
                st["_el"] = r
                self._last_steps[i] = st
                paint.paint(img, st, wb.K, placed)
            except Exception:  # noqa: BLE001
                continue
        wb.img = img
        wb._show(img, fast=not sharp)

    # ----- hover and click -----
    def find(self, bx, by):
        for name, ask, (x0, y0, x1, y1), _a, el in self.hot:
            if x0 <= bx <= x1 and y0 <= by <= y1:
                return name, ask, (x0, y0, x1, y1), el
        return None

    def hover(self, cx, cy):
        cv, ds = self.wb.cv, self.wb.ds
        if self.pen or not self.ready:
            return
        h = self.find(cx / ds, cy / ds)
        key = h[0] if h else None
        if key == self._hover:
            return
        self._hover = key
        cv.delete("hover")
        if not h:
            cv.config(cursor="fleur" if getattr(self.wb, "_scene", None) else "")
            return
        x0, y0, x1, y1 = h[2]
        cv.create_rectangle(x0 * ds, y0 * ds, x1 * ds, y1 * ds, outline="#2F6BFF", width=2, dash=(4, 3),
                            tags=("hover",))
        hint = "tap!" if (h[3] or {}).get("tap") else "click to ask"
        tag = cv.create_text(x0 * ds + 4, y0 * ds - 4, text=f"{h[0]}  ·  {hint}" if not self.quiz else h[0],
                             anchor="sw", fill="#1E3A8A", font=("Segoe UI Semibold", 8), tags=("hover",))
        bb = cv.bbox(tag)
        if bb:
            r = cv.create_rectangle(bb[0] - 4, bb[1] - 2, bb[2] + 4, bb[3] + 2, fill="#FFFFFF", outline="#C9D6FF",
                                    tags=("hover",))
            cv.tag_lower(r, tag)
            if bb[1] < 2:
                cv.move(tag, 0, (y1 - y0) * ds + bb[3] - bb[1] + 6)
                cv.move(r, 0, (y1 - y0) * ds + bb[3] - bb[1] + 6)
        cv.config(cursor="hand2")

    def leave(self):
        self._hover = None
        self.wb.cv.delete("hover")

    def click(self, cx, cy):
        if not self.ready or self.pen:
            return False
        ds = self.wb.ds
        h = self.find(cx / ds, cy / ds)
        if self.quiz and self.quiz_i < len(self.quiz):
            self._answer(h, cx, cy)
            return True
        if not h:
            return False
        name, ask, box, el = h
        if (el or {}).get("tap"):
            self.tap(el, box)
            return True
        self._ring(cx, cy, "#2F6BFF")
        now = time.time()
        if now - getattr(self, "_last_ask", 0) < 4:
            self.wb.status.config(text=f"One at a time - still answering about {getattr(self, '_last_name', name)}…")
            return True  # (clicks while Tin is still answering would interrupt it again and again)
        self._last_ask, self._last_name = now, name
        title = self.title or self.wb.title_lbl.cget("text") or "the board"
        q = ask or (f'On my whiteboard "{title}" I clicked the part "{name}". In 1-3 short sentences: what is '
                    f'it and what does it do here? Say it out loud; only draw again if it really helps.')
        if self.wb.on_ask:
            try:
                self.wb.on_ask(q)
            except Exception:  # noqa: BLE001
                pass
        self.wb.status.config(text=f"Asking about: {name}")
        return True

    # ----- tap a part: something happens (the tank fires, a valve pops...) -----
    def tap(self, el, box):
        """Restart the 'tap' clock (for live/show_if expressions) and play the part's effect.
        Fast tapping is fine: a new tap waits until the last effect is nearly done (no pile-up)."""
        now = time.time()
        if now < getattr(self, "_fx_busy_until", 0):
            return
        self.tap_at = now
        self.vars["tap"] = 0.0
        if self.tick_job is None and self.ready:
            self.t_last = time.time()
            self.tick_job = self.wb.root.after(1, self._loop)
        kind = str(el.get("tap")).lower()
        x0, y0, x1, y1 = box
        fr = el.get("tap_from")
        start = (float(fr[0]), float(fr[1])) if isinstance(fr, (list, tuple)) and len(fr) >= 2 else None
        to = el.get("tap_to")
        end = (float(to[0]), float(to[1])) if isinstance(to, (list, tuple)) and len(to) >= 2 else None
        self._fx_busy_until = now + {"shoot": 0.9, "fire": 0.9, "explode": 2.4, "boom": 2.4, "shatter": 2.4,
                                     "destroy": 2.4, "break": 2.4, "blow up": 2.4, "blowup": 2.4}.get(
            kind, 0.5 if kind not in MOVES else 1.2)
        if kind in ("light", "toggle", "switch", "glow", "on"):
            self._effect_light(el, box)
            return
        if kind == "power":
            self._effect_power(el, box)
            return
        if kind in ("shoot", "fire"):
            sx, sy = start or (x1, (y0 + y1) / 2)
            ex, ey = end or (min(890.0, sx + 420), sy)
            self._effect_shoot(sx, sy, ex, ey)
        elif kind in ("explode", "boom", "blow up", "blowup", "shatter", "destroy", "break"):
            self._effect_explode(el, self._whole_box(el, box))
        elif kind == "burst":
            self._effect_burst(*(start or ((x0 + x1) / 2, (y0 + y1) / 2)))
        elif kind in ("shake", "wobble"):
            self._effect_shake()
        elif kind in MOVES:
            self._tap_group = el.get("group")
            self._effect_move(kind, self._whole_box(el, box), end)
        elif kind not in ("true", "1", "clock"):
            self._effect_pulse(box)

    def _prepare_without(self):
        """For 3D models that react to taps: quietly draw the board without each of them (one helper thread, once),
        so a tap can lift the exact object off the board - white walls included - with the right background."""
        import threading

        wb = self.wb
        groups = []
        for _n, _a, _b, _ar, e in self.hot:
            g = (e or {}).get("group")
            if g and (e or {}).get("tap") and g not in groups and \
                    str((e or {}).get("tap")).lower() not in ("light", "toggle", "switch", "glow", "on", "power"):
                groups.append(g)
        self._without = {}
        if not groups or not getattr(wb, "_scene", None):
            return
        steps, scene, K, yaw = list(wb._steps), list(wb._scene), wb.K, getattr(wb, "_yaw", 0.0)
        title = (wb.spec or {}).get("title") or ""
        gen = wb._gen
        box = self._without

        def work():
            for g in groups[:4]:
                try:
                    img = wb.compose_without(g, yaw, steps, scene, K, title)
                    if gen == wb._gen:
                        box[(g, round(yaw, 1), K)] = img
                except Exception:  # noqa: BLE001
                    pass
        threading.Thread(target=work, daemon=True).start()

    def _whole_box(self, el, box):
        """A 3D model is many parts: tapping one moves the whole model (all parts of its group + its label)."""
        g = el.get("group")
        if not g:
            return box
        boxes = [b for _n, _a, b, _ar, e in self.hot if (e or {}).get("group") == g]
        if not boxes:
            return box
        return (min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes),
                max(b[3] for b in boxes))

    def _sprite(self, box, group=None):
        """Cut the part out of the board picture and cover its spot. With a ready 'board without it' picture the cut
        is exact (white parts too) and the cover is the real background; otherwise paper-coloured pixels are made
        see-through. Returns (sprite RGBA at display size, cover RGBA, board box)."""
        import numpy as np
        from PIL import Image

        import paint

        wb, K, ds = self.wb, self.wb.K, self.wb.ds
        x0, y0, x1, y1 = box
        pad = 18
        wo = getattr(self, "_without", {}).get((group, round(getattr(wb, "_yaw", 0.0), 1), K)) if group else None
        if wo is not None:
            x0, y0, x1, y1 = max(0, x0 - pad * 3), max(0, y0 - pad * 3), min(1000, x1 + pad * 3), min(600, y1 + pad)
        else:
            x0, y0, x1, y1 = max(0, x0 - pad), max(0, y0 - pad), min(1000, x1 + pad), min(600, y1 + 4)
        rect = (int(x0 * K), int(y0 * K), int(x1 * K), int(y1 * K))
        crop = wb.img.crop(rect).convert("RGBA")
        W, H = max(1, int((x1 - x0) * ds)), max(1, int((y1 - y0) * ds))
        crop = crop.resize((W, H), Image.LANCZOS)
        if wo is not None:
            back = wo.crop(rect).convert("RGBA").resize((W, H), Image.LANCZOS)
            a = np.asarray(crop).astype(np.int16)
            b = np.asarray(back).astype(np.int16)
            diff = np.abs(a[..., :3] - b[..., :3]).sum(axis=2)
            rgb = a[..., :3]
            sat = rgb.max(axis=2) - rgb.min(axis=2)
            # its shadow on the floor: greyer and darker than what's behind it - it goes away, but doesn't fly
            shadow = (sat < 10) & (rgb.mean(axis=2) < b[..., :3].mean(axis=2) - 4) & (diff < 140)
            alpha = np.clip((diff - 12) * 9, 0, 255).astype(np.uint8)
            alpha[shadow] = 0
            rgba = np.asarray(crop).copy()
            rgba[..., 3] = alpha
            return Image.fromarray(rgba, "RGBA"), back, (x0, y0, x1, y1)
        a = np.asarray(crop).astype(np.int16)
        paper = np.array([251, 251, 248], dtype=np.int16)
        dist = np.abs(a[..., :3] - paper).sum(axis=2)
        alpha = np.clip((dist - 14) * 10, 0, 255).astype(np.uint8)  # paper and grid dots -> clear
        rgb = a[..., :3]
        sat = rgb.max(axis=2) - rgb.min(axis=2)
        lum = rgb.mean(axis=2)
        shadow = (sat < 9) & (lum > 150) & (lum < 236)  # soft grey floor shadow: it stays on the floor
        alpha[shadow] = 0
        rgba = np.asarray(crop).copy()
        rgba[..., 3] = np.minimum(rgba[..., 3], alpha)
        sprite = Image.fromarray(rgba, "RGBA")
        blank = paint.new_canvas(W, H, ds, "")  # clean paper (same dots) to hide the original while it moves
        step = (25 if paint.SKETCH else 50) * ds  # line the clean paper up with the board's dots / grid
        off = (int(round(x0 * ds)) % max(1, int(round(step))), int(round(y0 * ds)) % max(1, int(round(step))))
        if off != (0, 0):
            big = paint.new_canvas(W + off[0] + 2, H + off[1] + 2, ds, "")
            blank = big.crop((off[0], off[1], off[0] + W, off[1] + H))
        # the clean paper only covers the thing itself (a little wider), not its label or shadow
        from PIL import ImageFilter

        m = Image.fromarray(np.where(np.asarray(sprite)[..., 3] > 40, 255, 0).astype(np.uint8), "L")
        m = m.filter(ImageFilter.MaxFilter(5)).filter(ImageFilter.GaussianBlur(1.2))
        cover = blank.convert("RGBA")
        cover.putalpha(m)
        return sprite, cover, (x0, y0, x1, y1)

    def _pieces(self, el, sprite, x0, y0):
        """Cut the moving copy into its real parts: a 3D model splits along its own parts (roof, walls, door,
        chimney...), anything else into a few shards. Returns [(piece RGBA, left px, top px)]."""
        import random as _r

        import numpy as np
        from PIL import Image

        ds = self.wb.ds
        a = np.asarray(sprite)
        H, W = a.shape[:2]
        solid = a[..., 3] > 30
        lab = np.full((H, W), -1, dtype=np.int16)
        g = (el or {}).get("group")
        boxes = []
        if g:
            boxes = [b for _n, _a, b, _ar, e in self.hot if (e or {}).get("group") == g]
        if len(boxes) >= 2:
            order = sorted(range(len(boxes)), key=lambda k: -(boxes[k][2] - boxes[k][0]) * (boxes[k][3] - boxes[k][1]))
            for k in order:  # big parts first, so each pixel ends up with the smallest part that covers it
                bx0, by0, bx1, by1 = boxes[k]
                c0, r0 = max(0, int((bx0 - x0) * ds)), max(0, int((by0 - y0) * ds))
                c1, r1 = min(W, int((bx1 - x0) * ds) + 1), min(H, int((by1 - y0) * ds) + 1)
                if c1 > c0 and r1 > r0:
                    lab[r0:r1, c0:c1] = k
            lab[(lab < 0) & solid] = len(boxes)  # bits that belong to no part
        else:  # a flat drawing: jagged shards
            rnd = _r.Random(7)
            n = 9
            seeds = [(rnd.uniform(0, W), rnd.uniform(0, H)) for _ in range(n)]
            yy, xx = np.mgrid[0:H, 0:W]
            d = np.stack([(xx - sx) ** 2 + (yy - sy) ** 2 for sx, sy in seeds])
            lab = d.argmin(axis=0).astype(np.int16)
        out = []
        for k in np.unique(lab[solid]):
            m = solid & (lab == k)
            if m.sum() < 30:
                continue
            ys, xs = np.nonzero(m)
            r0, r1, c0, c1 = ys.min(), ys.max() + 1, xs.min(), xs.max() + 1
            piece = a[r0:r1, c0:c1].copy()
            piece[..., 3] = np.where(m[r0:r1, c0:c1], piece[..., 3], 0)
            out.append((Image.fromarray(piece, "RGBA"), int(c0), int(r0)))
        return out[:16]

    def _effect_explode(self, el, box):
        """Blow it apart: a flash, then every part flies off spinning and falling - then it all comes back
        together, so you can blow it up again."""
        import random as _r

        from PIL import Image, ImageTk

        cv, ds = self.wb.cv, self.wb.ds
        g = (el or {}).get("group")
        key = (tuple(round(v) for v in box), round(ds, 3), id(self.wb.img), g, len(getattr(self, "_without", {})))
        try:
            if key not in self._sprites:
                self._sprites = {key: self._sprite(box, g)}
            sprite, cover, (x0, y0, x1, y1) = self._sprites[key]
            pieces = self._pieces(el, sprite, x0, y0)
        except Exception:  # noqa: BLE001
            self._effect_burst((box[0] + box[2]) / 2, (box[1] + box[3]) / 2)
            return
        if not pieces:
            return
        tag = f"fx{time.time()}x"
        keep = []
        cph = ImageTk.PhotoImage(cover)
        keep.append(cph)
        cv.create_image(x0 * ds, y0 * ds, image=cph, anchor="nw", tags=("fx", tag))
        cx, cy = (x0 + x1) / 2 * ds, (y0 + y1) / 2 * ds + (y1 - y0) * ds * 0.15
        rnd = _r.Random()
        parts = []
        for im, left, top in pieces:
            pcx, pcy = x0 * ds + left + im.width / 2, y0 * ds + top + im.height / 2
            dx, dy = pcx - cx, pcy - cy
            L = max(1.0, (dx * dx + dy * dy) ** 0.5)
            sp = rnd.uniform(260, 420) * ds
            vx = dx / L * sp + rnd.uniform(-60, 60) * ds
            vy = dy / L * sp * 0.6 - rnd.uniform(260, 420) * ds  # up and out
            spin = rnd.choice((-1, 1)) * rnd.uniform(180, 520)
            ph = ImageTk.PhotoImage(im)
            keep.append(ph)
            item = cv.create_image(pcx, pcy, image=ph, anchor="center", tags=("fx", tag))
            parts.append({"im": im, "item": item, "home": (pcx, pcy), "v": (vx, vy), "spin": spin, "rot": {},
                          "ph": ph})
        self._keep_fx = keep
        self._effect_burst((x0 + x1) / 2, (y0 + y1) / 2 + (y1 - y0) * 0.15)
        smoke = []
        for i in range(10):
            r = rnd.uniform(14, 30) * ds
            sx, sy = cx + rnd.uniform(-60, 60) * ds, cy + rnd.uniform(-30, 30) * ds
            smoke.append((cv.create_oval(sx - r, sy - r, sx + r, sy + r, fill="#D9DCE2", outline="",
                                         tags=("fx", tag)), sx, sy, r))
        G = 900 * ds
        FLY, HOLD, BACK = 0.85, 0.35, 0.55

        def place(prt, t, f_back=None):
            hx, hy = prt["home"]
            vx, vy = prt["v"]
            tt = min(t, FLY)
            x, y = hx + vx * tt, hy + vy * tt + 0.5 * G * tt * tt
            ang = prt["spin"] * tt
            if f_back is not None:  # flying home again
                e = 1 - (1 - f_back) ** 3
                x, y, ang = x + (hx - x) * e, y + (hy - y) * e, ang * (1 - e)
            k = int(round(ang / 12.0)) % 30
            if k == 0:
                img = prt["ph"]
            else:
                if k not in prt["rot"]:
                    prt["rot"][k] = ImageTk.PhotoImage(prt["im"].rotate(k * 12, resample=Image.BICUBIC, expand=True))
                img = prt["rot"][k]
            cv.itemconfig(prt["item"], image=img)
            cv.coords(prt["item"], x, y)

        def draw(p):
            t = p * (FLY + HOLD + BACK)
            for prt in parts:
                if t <= FLY + HOLD:
                    place(prt, t)
                else:
                    place(prt, FLY, (t - FLY - HOLD) / BACK)
            for it, sx, sy, r in smoke:  # smoke puffs drift up and grow
                g = 1 + min(1.0, t / 1.2) * 1.6
                rise = t * 40 * ds
                cv.coords(it, sx - r * g, sy - r * g - rise, sx + r * g, sy + r * g - rise)
                if t > FLY + HOLD:
                    cv.itemconfig(it, state="hidden")
            cv.tag_raise(tag)
            for prt in parts:
                cv.tag_raise(prt["item"])
        self._anim(FLY + HOLD + BACK, draw, lambda: cv.delete(tag))

    def _effect_move(self, kind, box, end=None):
        """Launch / fly / drive / jump / bounce / spin a part (any drawing - a rocket, car, plane, ball...)."""
        from PIL import Image, ImageTk

        cv, ds = self.wb.cv, self.wb.ds
        g = getattr(self, "_tap_group", None)
        key = (tuple(round(v) for v in box), round(self.wb.ds, 3), id(self.wb.img), g, len(getattr(self, "_without", {})))
        try:
            if key not in self._sprites:
                self._sprites = {key: self._sprite(box, g)}  # (keep just the latest - no memory build-up)
            sprite, blank, (x0, y0, x1, y1) = self._sprites[key]
        except Exception:  # noqa: BLE001
            self._effect_pulse(box)
            return
        tag = f"fx{time.time()}m"
        keep = []
        cover = ImageTk.PhotoImage(blank)
        keep.append(cover)
        cv.create_image(x0 * ds, y0 * ds, image=cover, anchor="nw", tags=("fx", tag))
        img0 = ImageTk.PhotoImage(sprite)
        keep.append(img0)
        item = cv.create_image(x0 * ds, y0 * ds, image=img0, anchor="nw", tags=("fx", tag))
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        w, h = x1 - x0, y1 - y0
        flames = []
        if kind in ("launch", "takeoff", "blastoff", "fly"):
            for c in ("#FF8A1F", "#FFD43B", "#FFF3BF"):
                flames.append(cv.create_oval(0, 0, 0, 0, fill=c, outline="", tags=("fx", tag)))
        smoke = []
        secs = {"launch": 1.6, "takeoff": 1.6, "blastoff": 1.6, "fly": 1.7, "drive": 1.6, "jump": 0.7,
                "bounce": 1.3, "spin": 0.9, "flip": 0.8, "grow": 0.8}.get(kind, 1.2)
        frames = {}

        def pos(p):
            """(dx, dy, angle, scale) of the moving copy at progress p (board units)."""
            if kind in ("launch", "takeoff", "blastoff"):
                e = p ** 2.2  # slow lift-off, then faster and faster
                return 0.0, -e * (y1 + 80), 0.0, 1.0
            if kind == "fly":
                e = p ** 1.6
                tx, ty = end or (1000 + w, -h)
                return (tx - cx) * e, (ty - cy) * e - math.sin(p * math.pi) * 30, -12 * min(1, p * 3), 1.0
            if kind == "drive":
                if p < 0.5:  # drive off to the right ...
                    return (1000 - x0 + 20) * (p / 0.5) ** 1.5, 0.0, 0.0, 1.0
                return -(x1 + 20) * (1 - (p - 0.5) / 0.5) ** 1.5, 0.0, 0.0, 1.0  # ... and back in from the left
            if kind == "jump":
                return 0.0, -math.sin(p * math.pi) * 120, 0.0, 1.0
            if kind == "bounce":
                bounces = abs(math.sin(p * math.pi * 3)) * (1 - p) * 140
                return 0.0, -bounces, 0.0, 1.0
            if kind in ("spin", "flip"):
                return 0.0, 0.0, 360 * (1 - (1 - p) ** 2), 1.0
            if kind == "grow":
                return 0.0, 0.0, 0.0, 1 + math.sin(p * math.pi) * 0.35
            return 0.0, 0.0, 0.0, 1.0

        def draw(p):
            dx, dy, ang, sc = pos(p)
            im = sprite
            if ang or sc != 1.0:
                key = (int(ang) // 6, round(sc, 2))
                if key not in frames:
                    im2 = sprite
                    if sc != 1.0:
                        im2 = im2.resize((max(1, int(im2.width * sc)), max(1, int(im2.height * sc))))
                    if ang:
                        im2 = im2.rotate(key[0] * 6, resample=Image.BICUBIC, expand=True)
                    frames[key] = ImageTk.PhotoImage(im2)
                ph = frames[key]
                cv.itemconfig(item, image=ph, anchor="center")
                cv.coords(item, (cx + dx) * ds, (cy + dy) * ds)
            else:
                cv.itemconfig(item, image=img0, anchor="nw")
                cv.coords(item, (x0 + dx) * ds, (y0 + dy) * ds)
            if flames:  # flame + smoke under the rocket
                fx, fy = (cx + dx) * ds, (y1 + dy - 6) * ds
                flick = 1 + 0.25 * math.sin(time.time() * 40)
                for k, f in enumerate(flames):
                    r = (16 - k * 4) * ds * flick * (0.6 + min(1.0, p * 3))
                    cv.coords(f, fx - r * 0.6, fy - r * 0.3, fx + r * 0.6, fy + r * (1.8 - k * 0.3))
                if len(smoke) < 26 and p < 0.85:
                    r = (8 + len(smoke) % 4 * 3) * ds
                    sx = (cx + dx) * ds + (len(smoke) % 5 - 2) * 6 * ds
                    smoke.append(cv.create_oval(sx - r, fy + r * 0.5, sx + r, fy + r * 2.5, fill="#D9DCE2",
                                                outline="", tags=("fx", tag)))
                    cv.tag_lower(smoke[-1], item)
            cv.tag_raise(tag)
            for sm in smoke:
                cv.tag_lower(sm, item)

        def back():
            # it comes back to its place, so the board is as it was
            cv.delete(tag)
            if kind in ("launch", "takeoff", "blastoff", "fly"):
                self._effect_pulse((x0, y0, x1, y1))
        self._keep_fx = keep + [frames]
        self._anim(secs, draw, back)

    def _anim(self, secs, draw, done=None):
        """Run draw(p) with p going 0 -> 1 over secs (clock-timed, smooth on any PC)."""
        t0 = time.time()

        def frame():
            if self.wb.win is None:
                return
            p = (time.time() - t0) / secs
            if p >= 1:
                draw(1.0)
                if done:
                    done()
                return
            draw(p)
            self.wb.root.after(15, frame)
        frame()

    def _effect_shoot(self, sx, sy, ex, ey):
        cv, ds = self.wb.cv, self.wb.ds
        tag = f"fx{time.time()}"
        flash = cv.create_oval(0, 0, 0, 0, fill="#FFD43B", outline="#F28C28", width=2, tags=("fx", tag))
        shell = cv.create_oval(0, 0, 0, 0, fill="#2A2E35", outline="", tags=("fx", tag))
        trail = cv.create_line(sx * ds, sy * ds, sx * ds, sy * ds, fill="#B9BEC6", width=max(2, int(4 * ds)),
                               capstyle="round", tags=("fx", tag))

        def draw(p):
            fr = max(0.0, 1 - p * 4) * 26 * ds  # muzzle flash, quickly gone
            cv.coords(flash, sx * ds - fr, sy * ds - fr, sx * ds + fr, sy * ds + fr)
            f = 1 - (1 - p) ** 2
            x, y = sx + (ex - sx) * f, sy + (ey - sy) * f - math.sin(p * math.pi) * 40  # a slight arc
            r = 7 * ds
            cv.coords(shell, x * ds - r, y * ds - r * 0.7, x * ds + r, y * ds + r * 0.7)
            tx = sx + (ex - sx) * max(0.0, f - 0.25)
            ty = sy + (ey - sy) * max(0.0, f - 0.25) - math.sin(max(0.0, p - 0.25) * math.pi) * 40
            cv.coords(trail, tx * ds, ty * ds, x * ds, y * ds)
            cv.tag_raise(tag)

        def boom():
            cv.delete(tag)
            self._effect_burst(ex, ey)
        self._anim(0.55, draw, boom)

    def _effect_burst(self, bx, by):
        cv, ds = self.wb.cv, self.wb.ds
        tag = f"fx{time.time()}b"
        rings = [cv.create_oval(0, 0, 0, 0, fill=c, outline="", tags=("fx", tag))
                 for c in ("#F28C28", "#FFD43B", "#FFF3BF")]
        rays = [cv.create_line(0, 0, 0, 0, fill="#E5484D", width=max(2, int(3 * ds)), capstyle="round",
                               tags=("fx", tag)) for _ in range(10)]
        angs = [i * math.tau / 10 + 0.3 for i in range(10)]

        def draw(p):
            e = 1 - (1 - p) ** 3
            for k, it in enumerate(rings):
                r = (18 + 70 * e) * (1 - k * 0.28) * ds * (1 - max(0.0, p - 0.7) / 0.3 * 0.9)
                cv.coords(it, bx * ds - r, by * ds - r, bx * ds + r, by * ds + r)
            for a, it in zip(angs, rays):
                r0, r1 = (30 + 60 * e) * ds, (46 + 90 * e) * ds
                if p > 0.8:
                    r0 = r1
                cv.coords(it, bx * ds + math.cos(a) * r0, by * ds + math.sin(a) * r0,
                          bx * ds + math.cos(a) * r1, by * ds + math.sin(a) * r1)
            cv.tag_raise(tag)
        self._anim(0.6, draw, lambda: cv.delete(tag))

    # ----- light up: a lamp's bulb, a board's LEDs (tap again = off) -----
    def _effect_light(self, el, box):
        g = el.get("group") or id(el)
        lit = getattr(self, "_lit", None)
        if lit is None:
            lit = self._lit = {}
        if g in lit:
            lit.pop(g, None)
        else:
            lit[g] = {"el": el, "box": box}
        self.redraw_lights()

    def _effect_power(self, el, box):
        """A switch: the whole circuit goes on or off - every lamp, bulb and LED on the board, the switch's own
        light, and anything drawn with 'power' in an expression (flowing current: flow_speed:'power*120')."""
        on = 0.0 if _num(self.vars.get("power"), 0) > 0.5 else 1.0
        self.vars["power"] = on
        lit = getattr(self, "_lit", None)
        if lit is None:
            lit = self._lit = {}
        for _n, _a, b, _ar, e in getattr(self, "hot", []):
            e = e or {}
            g = e.get("group")
            if not g or not e.get("glow_at"):
                continue
            if on:
                lit.setdefault(g, {"el": e, "box": b})
            else:
                lit.pop(g, None)
        self.redraw_lights()
        self.dirty = True
        if self.tick_job is None and self.ready:
            self.t_last = time.time()
            self.tick_job = self.wb.root.after(1, self._loop)
        try:
            self.wb.status.config(text="Power ON" if on else "Power OFF")
        except Exception:  # noqa: BLE001
            pass

    def redraw_lights(self):
        """Draw (or redraw after a resize/turn) the glow of every part that is switched on."""
        cv, ds = self.wb.cv, self.wb.ds
        try:
            cv.delete("lit")
        except Exception:  # noqa: BLE001
            return
        lit = getattr(self, "_lit", None) or {}
        self._lit_imgs = []
        for g, info in lit.items():
            el = info["el"]
            for _n, _a, _b, _ar, e in getattr(self, "hot", []):  # the freshest copy (after a turn the points move)
                if (e or {}).get("group") == g and (e or {}).get("glow_at"):
                    el = e
                    break
            pts = el.get("glow_at") or []
            if not pts:
                x0, y0, x1, y1 = info["box"]
                pts = [[(x0 + x1) / 2, (y0 + y1) / 2, "#FFE9A8"]]
            gk = el.get("glow_kind") or ("small" if len(pts) > 1 else "bulb")
            small = gk == "small"  # LEDs: small glows; a bulb: a big warm one; a lamp: glow + a beam
            info["lamp"] = gk == "lamp"
            for p in pts:
                col = p[2] if len(p) > 2 else "#FFE9A8"
                if not small:  # bulbs and lamps: warm light, so it shows on a white board
                    col = "#FFC23D"
                r = (34 if small else 95 if info.get("lamp") else 80) * ds
                im = _glow_image(int(r), col, cone=info.get("lamp") and not small)
                self._lit_imgs.append(im)
                cv.create_image(p[0] * ds, p[1] * ds, image=im, anchor="n" if (info.get("lamp") and not small)
                                else "center", tags=("fx", "lit"))
                if small:  # a lit LED: bright core
                    core = _glow_image(int(9 * ds), "#FFFFFF")
                    self._lit_imgs.append(core)
                    cv.create_image(p[0] * ds, p[1] * ds, image=core, tags=("fx", "lit"))
                if info.get("lamp") and not small:  # the bulb itself, glowing
                    core = _glow_image(int(26 * ds), "#FFFDF0")
                    self._lit_imgs.append(core)
                    cv.create_image(p[0] * ds, p[1] * ds, image=core, tags=("fx", "lit"))
        try:
            cv.tag_raise("lit")
        except Exception:  # noqa: BLE001
            pass

    def _effect_pulse(self, box):
        cv, ds = self.wb.cv, self.wb.ds
        x0, y0, x1, y1 = box
        tag = f"fx{time.time()}p"
        it = cv.create_rectangle(0, 0, 0, 0, outline="#2F6BFF", width=3, tags=("fx", tag))

        def draw(p):
            g = 4 + 16 * p
            cv.coords(it, (x0 - g) * ds, (y0 - g) * ds, (x1 + g) * ds, (y1 + g) * ds)
        self._anim(0.45, draw, lambda: cv.delete(tag))

    def _effect_shake(self):
        cv = self.wb.cv
        item = getattr(self.wb, "_bg_item", None)
        if item is None:
            return
        state = {"x": 0.0}

        def draw(p):
            nx = math.sin(p * 40) * 6 * (1 - p)
            cv.move(item, nx - state["x"], 0)
            state["x"] = nx
        self._anim(0.45, draw, lambda: cv.move(item, -state["x"], 0))

    def _ring(self, cx, cy, col, n=0):
        cv = self.wb.cv
        if n == 0:
            self._ring_item = cv.create_oval(cx, cy, cx, cy, outline=col, width=3, tags=("ring",))
        r = 6 + n * 3.2
        try:
            cv.coords(self._ring_item, cx - r, cy - r, cx + r, cy + r)
        except Exception:  # noqa: BLE001
            return
        if n < 9:
            self.wb.root.after(16, lambda: self._ring(cx, cy, col, n + 1))
        else:
            cv.delete(self._ring_item)

    # ----- quiz -----
    def _ask_quiz(self):
        if self.quiz_i >= len(self.quiz):
            n = len(self.quiz)
            msg = f"Done: {self.score} of {n} right" + (" - perfect!" if self.score == n else "")
            self._quiz_text(msg)
            if self.wb.on_say:
                try:
                    self.wb.on_say(msg)
                except Exception:  # noqa: BLE001
                    pass
            return
        q = self.quiz[self.quiz_i]
        txt = str(q.get("q") or f"Tap the {q.get('answer')}")
        self._quiz_text(f"Q{self.quiz_i + 1}/{len(self.quiz)}  {txt}")
        if self.wb.on_say:
            try:
                self.wb.on_say(txt)
            except Exception:  # noqa: BLE001
                pass

    def _quiz_text(self, s):
        try:
            self.quiz_lbl.config(text=s)
        except Exception:  # noqa: BLE001
            self.wb.status.config(text=s)

    def _answer(self, h, cx, cy):
        q = self.quiz[self.quiz_i]
        ok = bool(h) and _same(h[0], q.get("answer"))
        cv, ds = self.wb.cv, self.wb.ds
        col = "#1F9D55" if ok else "#D93A3A"
        self._ring(cx, cy, col)
        cv.create_text(cx + 14, cy - 14, text="✓" if ok else "✗", fill=col, font=("Segoe UI Symbol", 18, "bold"),
                       tags=("quizmark",))
        if not ok:  # show where it was
            for name, _a, (x0, y0, x1, y1), _ar, _el in self.hot:
                if _same(name, q.get("answer")):
                    cv.create_rectangle(x0 * ds, y0 * ds, x1 * ds, y1 * ds, outline="#1F9D55", width=3,
                                        tags=("quizmark",))
                    break
        self.score += ok
        say = ("Right! " if ok else f"Not quite - that's the {q.get('answer')}. ") + str(q.get("explain") or "")
        self._quiz_text(("✓ " if ok else "✗ ") + say)
        if self.wb.on_say:
            try:
                self.wb.on_say(say)
            except Exception:  # noqa: BLE001
                pass
        self.quiz_i += 1

        def nxt():
            if self.wb.win is None:
                return
            cv.delete("quizmark")
            self._ask_quiz()
        self.wb.root.after(2600 if ok else 4200, nxt)

    # ----- you draw on the board -----
    def set_pen(self, on):
        self.pen = on
        self.leave()
        self.wb.cv.config(cursor="pencil" if on else "")

    def pen_down(self, cx, cy):
        self.pen_lines.append([(cx / self.wb.ds, cy / self.wb.ds)])
        self._pen_item = None

    def pen_move(self, cx, cy):
        if not self.pen_lines:
            return
        ln = self.pen_lines[-1]
        ln.append((cx / self.wb.ds, cy / self.wb.ds))
        ds = self.wb.ds
        flat = [c for p in ln for c in (p[0] * ds, p[1] * ds)]
        if self._pen_item is None:
            self._pen_item = self.wb.cv.create_line(*flat, fill="#E5484D", width=3, capstyle="round",
                                                    joinstyle="round", smooth=True, tags=("mine",))
        else:
            self.wb.cv.coords(self._pen_item, *flat)

    def clear_pen(self):
        self.pen_lines = []
        self.wb.cv.delete("mine")

    def marked_image(self):
        """The board with your pen marks on it (for 'ask about what I marked')."""
        from PIL import ImageDraw

        img = self.wb.img.convert("RGB").copy()
        d = ImageDraw.Draw(img)
        K = self.wb.K
        for ln in self.pen_lines:
            if len(ln) >= 2:
                d.line([(x * K, y * K) for x, y in ln], fill=(229, 72, 77), width=max(3, int(4 * K)), joint="curve")
        return img


def _scene_types():
    try:
        import render3d

        return render3d.SCENE_TYPES
    except Exception:  # noqa: BLE001
        return ()


def _hexcol(c):
    try:
        import paint

        return paint.ink(c, "blue")
    except Exception:  # noqa: BLE001
        return "#2F6BFF"


# ------------------------------------------------------------------ several cards side by side
def split_cards(spec):
    """[(card spec)] - one per card number used by the elements (or just [spec])."""
    els = [e for e in (spec.get("elements") or []) if isinstance(e, dict)]
    ids = sorted({int(_num(e.get("card"), 0)) for e in els})
    if len(ids) <= 1:
        return [spec]
    titles = spec.get("card_titles") or []
    out = []
    for n, cid in enumerate(ids[:3]):
        sub = {k: v for k, v in spec.items() if k not in ("elements", "card_titles")}
        sub["elements"] = [e for e in els if int(_num(e.get("card"), 0)) == cid]
        sub["title"] = str(titles[n]) if n < len(titles) and titles[n] else (spec.get("title") if n == 0 else "")
        if n > 0:
            sub.pop("controls", None)  # the sliders live on the first card (they move every card)
            sub.pop("quiz", None)
        out.append(sub)
    return out
