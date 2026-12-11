"""Paper-style painter for the Tin whiteboard.

Turns board elements into a picture: shaded filled shapes (SVG-style paths), clean ink outlines,
smooth curves, circuit symbols, 3D-looking solids and handwritten labels that move out of each
other's way. The whiteboard window and "Save image" both use this, so they look the same.
"""
import math
import re

import numpy as np
from PIL import Image, ImageDraw, ImageFont

PAPER = "#FBFBF8"
GRID = "#EFEFEA"
# ink for lines and text (dark enough to read on white paper)
INK = {
    "black": "#1F2328", "white": "#1F2328", "gray": "#7A808A", "grey": "#7A808A",
    "blue": "#2F6BFF", "cyan": "#1C8FD6", "sky": "#4AA3F0", "navy": "#1E3A8A",
    "red": "#D93A3A", "orange": "#E07B1F", "yellow": "#C99A06", "gold": "#B8860B",
    "green": "#1F9D55", "lime": "#5DA514", "teal": "#0F9488", "purple": "#7C4DFF",
    "pink": "#D6409F", "brown": "#8B5A2B",
}
# fill colours (can be light, since outlines/shading make them readable)
FILL = {
    "white": "#FFFFFF", "black": "#2A2E35", "gray": "#B9BEC6", "grey": "#B9BEC6", "silver": "#D3D7DE",
    "blue": "#3D7BFF", "cyan": "#38B6F0", "sky": "#9FD3FF", "navy": "#26458F",
    "red": "#E5484D", "orange": "#F28C28", "yellow": "#FFD43B", "gold": "#E8B923",
    "green": "#2FB86A", "lime": "#8ED13C", "teal": "#14B8A6", "purple": "#8B5CF6",
    "pink": "#F06BB5", "brown": "#A0703C", "skin": "#F2C7A5", "flame": "#FF8A1F",
}


def ink(name, default="black"):
    if isinstance(name, str) and name.startswith("#") and len(name) == 7:
        try:
            r, g, b = (int(name[i:i + 2], 16) for i in (1, 3, 5))
        except ValueError:
            return INK[default]
        if 0.299 * r + 0.587 * g + 0.114 * b > 200:  # too light to read on white paper
            return INK["black"]
        return name
    key = str(name).lower().replace(" ", "")
    if key in INK:
        return INK[key]
    web = _web_colour(key)
    return ink(web, default) if web else INK[default]


def _web_colour(name):
    """Any web colour name (lightgray, beige, crimson...) as #rrggbb, or None."""
    try:
        from PIL import ImageColor

        return "#%02x%02x%02x" % ImageColor.getrgb(name)[:3]
    except Exception:  # noqa: BLE001
        return None


def fill_col(name):
    if not name or str(name).lower() in ("none", "transparent"):
        return None
    if isinstance(name, str) and name.startswith("#") and len(name) == 7:
        return name
    key = str(name).lower().replace(" ", "")
    return FILL.get(key) or _web_colour(key) or FILL["gray"]


def _rgb(h):
    h = h.lstrip("#")
    return np.array([int(h[i:i + 2], 16) for i in (0, 2, 4)], dtype=np.float32)


def darker(h, f=0.55):
    c = _rgb(h) * f
    return "#%02x%02x%02x" % tuple(int(v) for v in c)


# ------------------------------------------------------------------ SVG path data -> point lists
_TOK = re.compile(r"[MmLlHhVvCcSsQqTtAaZz]|[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?")


def _arc(p0, rx, ry, phi, large, sweep, p1, n=24):
    x1, y1 = p0
    x2, y2 = p1
    if rx == 0 or ry == 0:
        return [p1]
    phi = math.radians(phi)
    cs, sn = math.cos(phi), math.sin(phi)
    dx, dy = (x1 - x2) / 2, (y1 - y2) / 2
    xp, yp = cs * dx + sn * dy, -sn * dx + cs * dy
    rx, ry = abs(rx), abs(ry)
    lam = (xp * xp) / (rx * rx) + (yp * yp) / (ry * ry)
    if lam > 1:
        s = math.sqrt(lam)
        rx, ry = rx * s, ry * s
    num = rx * rx * ry * ry - rx * rx * yp * yp - ry * ry * xp * xp
    den = rx * rx * yp * yp + ry * ry * xp * xp
    co = math.sqrt(max(0.0, num / den)) if den else 0.0
    if large == sweep:
        co = -co
    cxp, cyp = co * rx * yp / ry, -co * ry * xp / rx
    cx = cs * cxp - sn * cyp + (x1 + x2) / 2
    cy = sn * cxp + cs * cyp + (y1 + y2) / 2

    def ang(ux, uy, vx, vy):
        a = math.atan2(ux * vy - uy * vx, ux * vx + uy * vy)
        return a

    t1 = ang(1, 0, (xp - cxp) / rx, (yp - cyp) / ry)
    dt = ang((xp - cxp) / rx, (yp - cyp) / ry, (-xp - cxp) / rx, (-yp - cyp) / ry)
    if not sweep and dt > 0:
        dt -= 2 * math.pi
    elif sweep and dt < 0:
        dt += 2 * math.pi
    out = []
    for i in range(1, n + 1):
        t = t1 + dt * i / n
        x = cx + rx * math.cos(t) * cs - ry * math.sin(t) * sn
        y = cy + rx * math.cos(t) * sn + ry * math.sin(t) * cs
        out.append((x, y))
    return out


def parse_path(d, n=14):
    """SVG path data -> [(points, closed)]. Supports M L H V C S Q T A Z (absolute and relative)."""
    toks = _TOK.findall(d or "")
    subs, pts = [], []
    cur = (0.0, 0.0)
    start = cur
    last_c = None
    cmd = None
    i = 0

    def num():
        nonlocal i
        v = float(toks[i])
        i += 1
        return v

    def finish(closed):
        nonlocal pts
        if len(pts) >= 2:
            subs.append((pts, closed))
        pts = []

    while i < len(toks):
        if re.match(r"[A-Za-z]", toks[i]):
            cmd = toks[i]
            i += 1
            if cmd in "Zz":
                if pts:
                    pts.append(start)
                finish(True)
                cur = start
                last_c = None
                continue
        if cmd is None:
            break
        rel = cmd.islower()
        c = cmd.upper()
        try:
            ox, oy = cur if rel else (0.0, 0.0)
            if c == "M":
                finish(False)
                cur = (ox + num(), oy + num())
                start = cur
                pts = [cur]
                cmd = "l" if rel else "L"
                last_c = None
            elif c == "L":
                cur = (ox + num(), oy + num())
                pts.append(cur)
                last_c = None
            elif c == "H":
                cur = ((cur[0] if rel else 0) + num(), cur[1])
                pts.append(cur)
                last_c = None
            elif c == "V":
                cur = (cur[0], (cur[1] if rel else 0) + num())
                pts.append(cur)
                last_c = None
            elif c in "CS":
                if c == "C":
                    c1 = (ox + num(), oy + num())
                else:
                    c1 = (2 * cur[0] - last_c[0], 2 * cur[1] - last_c[1]) if last_c else cur
                c2 = (ox + num(), oy + num())
                p = (ox + num(), oy + num())
                for k in range(1, n + 1):
                    t = k / n
                    a, b, cc, dd = (1 - t) ** 3, 3 * (1 - t) ** 2 * t, 3 * (1 - t) * t * t, t ** 3
                    pts.append((a * cur[0] + b * c1[0] + cc * c2[0] + dd * p[0],
                                a * cur[1] + b * c1[1] + cc * c2[1] + dd * p[1]))
                last_c, cur = c2, p
            elif c in "QT":
                if c == "Q":
                    c1 = (ox + num(), oy + num())
                else:
                    c1 = (2 * cur[0] - last_c[0], 2 * cur[1] - last_c[1]) if last_c else cur
                p = (ox + num(), oy + num())
                for k in range(1, n + 1):
                    t = k / n
                    pts.append(((1 - t) ** 2 * cur[0] + 2 * (1 - t) * t * c1[0] + t * t * p[0],
                                (1 - t) ** 2 * cur[1] + 2 * (1 - t) * t * c1[1] + t * t * p[1]))
                last_c, cur = c1, p
            elif c == "A":
                rx, ry, phi, large, sweep = num(), num(), num(), num(), num()
                p = (ox + num(), oy + num())
                pts += _arc(cur, rx, ry, phi, int(large), int(sweep), p)
                cur = p
                last_c = None
            else:
                i += 1
        except (IndexError, ValueError):
            break
        if not pts:
            pts = [cur]
    finish(False)
    return subs


def smooth_through(points, n=12):
    """Catmull-Rom curve through the given points."""
    p = [tuple(map(float, q)) for q in points]
    if len(p) < 3:
        return p
    p = [p[0]] + p + [p[-1]]
    out = []
    for i in range(1, len(p) - 2):
        p0, p1, p2, p3 = p[i - 1], p[i], p[i + 1], p[i + 2]
        for k in range(n):
            t = k / n
            t2, t3 = t * t, t * t * t
            out.append(tuple(0.5 * ((2 * p1[j]) + (-p0[j] + p2[j]) * t + (2 * p0[j] - 5 * p1[j] + 4 * p2[j] - p3[j]) * t2
                                    + (-p0[j] + 3 * p1[j] - 3 * p2[j] + p3[j]) * t3) for j in (0, 1)))
    out.append(p[-2])
    return out


# ------------------------------------------------------------------ painting
_FONTS = {}


SKETCH = False  # the hand-drawn look (slightly wobbly double lines, dotted paper, Ink Free writing)


def font(px, bold=False):
    key = (int(px), bold, SKETCH)
    if key not in _FONTS:
        names = (("segoeprb.ttf", "segoepr.ttf") if bold else ("segoepr.ttf",)) + \
            ("segoeui.ttf", "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf")
        if SKETCH:
            names = ("Inkfree.ttf",) + names
        f = None
        for nm in names:
            try:
                f = ImageFont.truetype(nm, max(6, int(px)))
                break
            except Exception:
                continue
        _FONTS[key] = f or ImageFont.load_default()
    return _FONTS[key]


def new_canvas(W, H, K, title=""):
    """A blank sheet of paper, W x H pixels, K pixels per board unit."""
    img = Image.new("RGBA", (W, H), PAPER)
    d = ImageDraw.Draw(img)
    if SKETCH:  # dotted paper
        step = 25 * K
        r = max(1.0, 1.1 * K)
        y = step
        while y < H:
            x = step
            while x < W:
                d.ellipse([x - r, y - r, x + r, y + r], fill="#DEDED6")
                x += step
            y += step
        if title:
            d.text((28 * K, 16 * K), title, fill=INK["navy"], font=font(28 * K, True))
        return img
    step = 50 * K
    x = step
    while x < W:
        d.line([(x, 0), (x, H)], fill=GRID, width=max(1, int(K)))
        x += step
    y = step
    while y < H:
        d.line([(0, y), (W, y)], fill=GRID, width=max(1, int(K)))
        y += step
    if title:
        d.text((28 * K, 16 * K), title, fill=INK["navy"], font=font(28 * K, True))
    return img


def _shade_fill(img, subs, color, K, mode="linear", opacity=1.0):
    """Fill the shape (with holes, even-odd) using a soft light-from-top-left gradient."""
    allpts = [(x * K, y * K) for pts, _c in subs for x, y in pts]
    if not allpts:
        return
    xs, ys = [p[0] for p in allpts], [p[1] for p in allpts]
    x0, y0 = max(0, int(min(xs)) - 2), max(0, int(min(ys)) - 2)
    x1, y1 = min(img.width, int(max(xs)) + 3), min(img.height, int(max(ys)) + 3)
    if x1 - x0 < 1 or y1 - y0 < 1:
        return
    mask = np.zeros((y1 - y0, x1 - x0), dtype=bool)
    for pts, _c in subs:
        if len(pts) < 3:
            continue
        m = Image.new("1", (x1 - x0, y1 - y0), 0)
        ImageDraw.Draw(m).polygon([(x * K - x0, y * K - y0) for x, y in pts], fill=1)
        mask ^= np.asarray(m, dtype=bool)
    if not mask.any():
        return
    base = _rgb(color)
    hgt, wid = mask.shape
    yy, xx = np.mgrid[0:hgt, 0:wid].astype(np.float32)
    if mode == "none" or mode is False:
        t = np.full((hgt, wid), 0.5, dtype=np.float32)
        light = np.zeros_like(t)
    elif mode == "round":  # like a cylinder lit from the left: bright stripe, dark edges - looks 3D
        u = xx / max(wid, 1)
        t = np.clip(np.abs(u - 0.32) / 0.68, 0, 1) ** 1.3
        light = np.exp(-((u - 0.27) / 0.07) ** 2) * 0.45
    elif mode == "radial":
        cx, cy = wid * 0.36, hgt * 0.32
        rr = math.hypot(wid, hgt) * 0.62
        t = np.clip(np.hypot(xx - cx, yy - cy) / rr, 0, 1)
        light = np.clip(1 - np.hypot(xx - cx, yy - cy) / (rr * 0.28), 0, 1) ** 2 * 0.55
    else:  # linear, light from the top-left
        t = np.clip((xx / max(wid, 1)) * 0.35 + (yy / max(hgt, 1)) * 0.65, 0, 1)
        light = np.clip(1 - t * 2.6, 0, 1) ** 2 * 0.18
    top = base + (255 - base) * 0.30
    bot = base * 0.72
    col = top[None, None, :] * (1 - t[..., None]) + bot[None, None, :] * t[..., None]
    col = col + (255 - col) * light[..., None]
    rgba = np.zeros((hgt, wid, 4), dtype=np.uint8)
    rgba[..., :3] = np.clip(col, 0, 255).astype(np.uint8)
    rgba[..., 3] = (mask * 255 * max(0.0, min(1.0, opacity))).astype(np.uint8)
    img.alpha_composite(Image.fromarray(rgba, "RGBA"), (x0, y0))


def _rough(pts, seed, amp=0.9, step=16.0):
    """The same line, re-walked with a gentle hand wobble (in board units)."""
    import random as _r

    rnd = _r.Random(seed)
    out = []
    ph1, ph2 = rnd.uniform(0, 6.3), rnd.uniform(0, 6.3)
    dist = 0.0
    for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
        L = math.hypot(x1 - x0, y1 - y0)
        n = max(1, int(L / step))
        nx, ny = (-(y1 - y0) / L, (x1 - x0) / L) if L > 1e-6 else (0.0, 0.0)
        for i in range(n):
            f = i / n
            w = amp * (math.sin(ph1 + (dist + L * f) / 23.0) * 0.7 + math.sin(ph2 + (dist + L * f) / 9.0) * 0.3)
            out.append((x0 + (x1 - x0) * f + nx * w, y0 + (y1 - y0) * f + ny * w))
        dist += L
    out.append(pts[-1])
    return out


def _poly(d, pts, color, width, K, closed=False):
    if len(pts) < 2:
        return
    if SKETCH and len(pts) <= 400:
        pts = list(pts)
        if closed and pts[0] != pts[-1]:
            pts.append(pts[0])
        seed = hash((round(pts[0][0]), round(pts[0][1]), round(pts[-1][0]), round(pts[-1][1]), len(pts)))
        P2 = [(x * K, y * K) for x, y in _rough(pts, seed + 7, amp=1.4)]
        try:
            from PIL import ImageColor

            r, g, b = ImageColor.getrgb(color)[:3]
            soft = (int(r + (251 - r) * 0.55), int(g + (251 - g) * 0.55), int(b + (248 - b) * 0.55), 255)
            d.line(P2, fill=soft, width=max(1, int(round(width * K * 0.5))), joint="curve")
        except Exception:  # noqa: BLE001
            pass
        pts = _rough(pts, seed)
        closed = False
    P = [(x * K, y * K) for x, y in pts]
    if closed and P[0] != P[-1]:
        P.append(P[0])
    w = max(1, int(round(width * K)))
    d.line(P, fill=color, width=w, joint="curve")
    r = w / 2.0
    for x, y in (P[0], P[-1]):
        d.ellipse([x - r, y - r, x + r, y + r], fill=color)


def _arrowhead(d, a, b, color, K, size=15):
    ang = math.atan2(b[1] - a[1], b[0] - a[0])
    pts = [b, (b[0] - size * math.cos(ang - 0.42), b[1] - size * math.sin(ang - 0.42)),
           (b[0] - size * 0.72 * math.cos(ang), b[1] - size * 0.72 * math.sin(ang)),
           (b[0] - size * math.cos(ang + 0.42), b[1] - size * math.sin(ang + 0.42))]
    d.polygon([(x * K, y * K) for x, y in pts], fill=color)


def _overlaps(box, placed):
    for b in placed:
        if not (box[2] < b[0] or box[0] > b[2] or box[3] < b[1] or box[1] > b[3]):
            return True
    return False


def paint(img, st, K, placed):
    """Paint one element (from element_steps) onto img (RGBA). placed: text boxes already used."""
    d = ImageDraw.Draw(img)
    if st.get("custom"):
        try:
            CUSTOM[st["custom"]["type"]](img, st["custom"], K, placed)
        except Exception:
            pass
        return
    layer = st.get("layer")
    if layer:
        im, left, top = layer
        try:
            img.alpha_composite(im, (max(0, left), max(0, top)), (max(0, -left), max(0, -top)))
        except Exception:
            pass
    sol = None if st.get("in_scene") else st.get("solid")
    if sol:
        from solids import render_solid

        sol = dict(sol)
        if sol.get("type") == "floor":
            sol.setdefault("color", "gray")
        ink_map = {**FILL, "cyan": FILL["cyan"]}
        try:
            im, left, top = render_solid(sol, K, ink_map, down=1)
            img.alpha_composite(im, (max(0, left), max(0, top)))
        except Exception:
            pass
    for subs, fcol, scol, width, shade, opacity in st.get("paths", []):
        if fcol:
            _shade_fill(img, subs, fcol, K, shade, opacity)
        if scol and width > 0:
            for pts, closed in subs:
                _poly(d, pts, scol, width, K, closed)
    for pts in st.get("strokes", []):
        _poly(d, pts, st["color"], st.get("width", 3), K)
    for a, b in st.get("heads", []):
        _arrowhead(d, a, b, st["color"], K, 13 + st.get("width", 3) * 1.4)
    for pts, c in st.get("fills", []):
        if len(pts) >= 3:
            d.polygon([(x * K, y * K) for x, y in pts], fill=c)
    for tx, ty, text, size, anchor, c in st.get("texts", []):
        f = font(size * K, size >= 26)
        a = "mm" if anchor == "center" else "lm"
        for _try in range(6):
            box = d.textbbox((tx * K, ty * K), text, font=f, anchor=a)
            over = box[2] - (img.width - 8 * K)
            if over > 0:  # keep text on the board
                tx -= over / K
                box = d.textbbox((tx * K, ty * K), text, font=f, anchor=a)
            under = 8 * K - box[0]
            if under > 0:
                tx += under / K
                box = d.textbbox((tx * K, ty * K), text, font=f, anchor=a)
            if not _overlaps(box, placed):
                break
            ty += size * 1.1
        pad = 3 * K
        d.rounded_rectangle([box[0] - pad, box[1] - pad, box[2] + pad, box[3] + pad], 4 * K,
                            fill=(251, 251, 248, 215))
        d.text((tx * K, ty * K), text, fill=c, font=f, anchor=a)
        placed.append(box)


def outline_preview(st):
    """The lines to animate (as if being drawn) before an element is painted: [(points, color)]."""
    out = []
    c = st.get("custom")
    if c and c.get("type") in ("chart", "flow"):
        x, y = _num(c.get("x"), 60), _num(c.get("y"), 80)
        w, h = _num(c.get("w"), 400), _num(c.get("h"), 300)
        return [([(x, y + h), (x + w, y + h)], INK["gray"]), ([(x, y + h), (x, y)], INK["gray"])]
    for subs, fcol, scol, width, _sh, _op in st.get("paths", []):
        col = scol or (darker(fcol, 0.7) if fcol else INK["black"])
        for pts, closed in subs:
            out.append((pts + ([pts[0]] if closed else []), col))
    for pts in st.get("strokes", []):
        out.append((pts, st["color"]))
    return out


# ------------------------------------------------------------------ charts, flowcharts, equations
PALETTE = ["blue", "orange", "green", "purple", "red", "teal", "pink", "gold"]


def _num(v, d=0.0):
    try:
        return float(v)
    except (TypeError, ValueError):
        return d


def _nice_step(span, ticks=5):
    """A round step (1, 2, 2.5 or 5 x 10^n) giving about `ticks` gridlines."""
    raw = span / ticks
    mag = 10 ** math.floor(math.log10(raw)) if raw > 0 else 1
    for m in (1, 2, 2.5, 5, 10):
        if raw <= m * mag:
            return m * mag
    return 10 * mag


def _fmt(v):
    if abs(v - round(v)) < 1e-9:
        v = int(round(v))
        return f"{v:,}" if abs(v) >= 10000 else str(v)
    return f"{v:.2f}".rstrip("0").rstrip(".")


def draw_chart(img, el, K, placed):
    d = ImageDraw.Draw(img)
    x, y = _num(el.get("x"), 520), _num(el.get("y"), 120)
    w, h = _num(el.get("w"), 420), _num(el.get("h"), 300)
    kind = str(el.get("kind", "bar")).lower()
    labels = [str(v) for v in (el.get("labels") or [])]
    series = el.get("series") or [{"name": "", "values": el.get("values") or [], "color": el.get("color")}]
    series = [s for s in series if isinstance(s, dict) and s.get("values")]
    if not series:
        return
    n = max(len(s["values"]) for s in series)
    labels += [""] * (n - len(labels))
    f_small = font(13 * K)
    if el.get("title"):
        d.text(((x + w / 2) * K, (y - 12) * K), str(el["title"]), fill=INK["navy"], font=font(17 * K, True),
               anchor="mm")
    if kind == "pie":
        vals = [max(0.0, _num(v)) for v in series[0]["values"]]
        tot = sum(vals) or 1.0
        r = min(w, h) / 2 - 10
        cx, cy = x + r + 10, y + h / 2
        a0 = -90.0
        for i, v in enumerate(vals):
            a1 = a0 + 360 * v / tot
            col = fill_col(PALETTE[i % len(PALETTE)])
            d.pieslice([(cx - r) * K, (cy - r) * K, (cx + r) * K, (cy + r) * K], a0, a1, fill=col,
                       outline=PAPER, width=int(2 * K))
            ly = y + 18 + i * 24
            d.rectangle([(cx + r + 24) * K, (ly - 7) * K, (cx + r + 38) * K, (ly + 7) * K], fill=col)
            d.text(((cx + r + 46) * K, ly * K), f"{labels[i]} ({v / tot * 100:.0f}%)", fill=INK["black"],
                   font=f_small, anchor="lm")
            a0 = a1
        return
    allv = [_num(v) for s in series for v in s["values"]]
    vmax = max(allv + [0.0])
    vmin = min(allv + [0.0])
    step = _nice_step((vmax - vmin) or 1.0)
    vmax = math.ceil(vmax / step - 1e-9) * step
    vmin = math.floor(vmin / step + 1e-9) * step
    span = (vmax - vmin) or 1.0
    nticks = int(round(span / step))
    left, bottom = x + 40, y + h - 26
    pw, ph = w - 50, h - 40

    def Y(v):
        return bottom - (v - vmin) / span * ph

    # axes and gridlines
    for i in range(nticks + 1):
        v = vmin + step * i
        yy = Y(v)
        d.line([(left * K, yy * K), ((left + pw) * K, yy * K)], fill="#E3E4E0", width=max(1, int(K)))
        d.text(((left - 6) * K, yy * K), _fmt(v), fill=INK["gray"], font=f_small, anchor="rm")
    d.line([(left * K, (bottom - ph) * K), (left * K, bottom * K), ((left + pw) * K, bottom * K)],
           fill=INK["black"], width=int(2 * K))
    slot = pw / max(n, 1)
    for i, lab in enumerate(labels[:n]):
        d.text(((left + slot * (i + 0.5)) * K, (bottom + 12) * K), lab[:14], fill=INK["black"], font=f_small,
               anchor="mm")
    for si, s in enumerate(series):
        col = fill_col(s.get("color") or PALETTE[si % len(PALETTE)])
        vals = [_num(v) for v in s["values"]]
        if kind == "line":
            pts = [((left + slot * (i + 0.5)) * K, Y(v) * K) for i, v in enumerate(vals)]
            if len(pts) >= 2:
                d.line(pts, fill=col, width=int(3.5 * K), joint="curve")
            for (px, py), v in zip(pts, vals):
                d.ellipse([px - 5 * K, py - 5 * K, px + 5 * K, py + 5 * K], fill=col, outline=PAPER, width=int(K))
                if len(series) == 1 and n <= 12:
                    d.text((px, py - 10 * K), _fmt(v), fill=darker(col, 0.6), font=f_small, anchor="mb")
        else:
            bw = slot * 0.7 / len(series)
            for i, v in enumerate(vals):
                bx = left + slot * i + slot * 0.15 + bw * si
                top, base = min(Y(v), Y(0)), max(Y(v), Y(0))
                _shade_fill(img, [([(bx, top), (bx + bw, top), (bx + bw, base), (bx, base)], True)], col, K, "round")
                if n * len(series) <= 16:  # the value on each bar
                    ty = top - 5 if v >= 0 else base + 15
                    d.text(((bx + bw / 2) * K, ty * K), _fmt(v), fill=darker(col, 0.6), font=f_small, anchor="mb")
        if s.get("name") and len(series) > 1:
            ly = y + 8 + si * 20
            d.rectangle([(x + w - 120) * K, (ly - 6) * K, (x + w - 108) * K, (ly + 6) * K], fill=col)
            d.text(((x + w - 102) * K, ly * K), str(s["name"])[:16], fill=INK["black"], font=f_small, anchor="lm")
    placed.append(((x - 4) * K, (y - 24) * K, (x + w) * K, (y + h) * K))


def _flow_layout(nodes, edges, direction):
    ids = [n["id"] for n in nodes]
    level = {i: 0 for i in ids}
    for _ in range(len(ids)):
        changed = False
        for a, b in edges:
            if a in level and b in level and level[b] < level[a] + 1 and level[a] + 1 < len(ids):
                level[b] = level[a] + 1
                changed = True
        if not changed:
            break
    rows = {}
    for i in ids:
        rows.setdefault(level[i], []).append(i)
    return rows, level


def draw_flow(img, el, K, placed):
    d = ImageDraw.Draw(img)
    nodes = [n for n in (el.get("nodes") or []) if isinstance(n, dict) and n.get("id")]
    if not nodes:
        return
    edges = []
    for e in el.get("edges") or []:
        if isinstance(e, (list, tuple)) and len(e) >= 2:
            edges.append((str(e[0]), str(e[1]), str(e[2]) if len(e) > 2 else ""))
        elif isinstance(e, dict):
            edges.append((str(e.get("from")), str(e.get("to")), str(e.get("label", ""))))
    for n in nodes:
        n["id"] = str(n["id"])
    x, y = _num(el.get("x"), 60), _num(el.get("y"), 80)
    w, h = _num(el.get("w"), 880), _num(el.get("h"), 480)
    down = str(el.get("direction", "down")).lower() != "right"
    rows, _lv = _flow_layout(nodes, [(a, b) for a, b, _l in edges], "down" if down else "right")
    nlev = max(rows) + 1
    pos = {}
    bw = min(170.0, (w / max(len(r) for r in rows.values()) - 30) if down else w / nlev - 50)
    bh = min(60.0, (h / nlev - 40) if down else h / max(len(r) for r in rows.values()) - 26)
    bw, bh = max(bw, 70), max(bh, 34)
    for lvl, ids in rows.items():
        for j, i in enumerate(ids):
            if down:
                cx = x + w * (j + 0.5) / len(ids)
                cy = y + h * (lvl + 0.5) / nlev
            else:
                cx = x + w * (lvl + 0.5) / nlev
                cy = y + h * (j + 0.5) / len(ids)
            pos[i] = (cx, cy)
    byid = {n["id"]: n for n in nodes}

    def edge_pt(i, tx, ty):
        cx, cy = pos[i]
        shape = byid[i].get("shape", "box")
        dx, dy = tx - cx, ty - cy
        if shape in ("circle", "round") and False:
            pass
        sx = (bw / 2) / abs(dx) if dx else 1e9
        sy = (bh / 2) / abs(dy) if dy else 1e9
        s = min(sx, sy, 1.0)
        return cx + dx * s, cy + dy * s

    def crosses(i, j):
        """Does the straight line from box i to box j pass through another box?"""
        (ax, ay), (bx2, by2) = pos[i], pos[j]
        for k, (cx, cy) in pos.items():
            if k in (i, j):
                continue
            for s in range(1, 20):
                t = s / 20
                px, py = ax + (bx2 - ax) * t, ay + (by2 - ay) * t
                if abs(px - cx) < bw / 2 + 4 and abs(py - cy) < bh / 2 + 4:
                    return True
        return False

    side_used = {}
    for a, b, lab in edges:
        if a not in pos or b not in pos:
            continue
        if crosses(a, b):
            # go out of the side, along past the boxes in between, and back in: like a hand-drawn flowchart
            (ax, ay), (bx2, by2) = pos[a], pos[b]
            n_side = side_used.get("s", 0)
            side_used["s"] = n_side + 1
            if down:
                sgn = 1 if (x + w) - (max(ax, bx2) + bw / 2) > 40 or n_side % 2 == 0 else -1
                lane = (max(ax, bx2) if sgn > 0 else min(ax, bx2)) + sgn * (bw / 2 + 26 + 14 * n_side)
                pts = [(ax + sgn * (bw / 2 + (8 if byid[a].get("shape") == "diamond" else 0)), ay), (lane, ay),
                       (lane, by2), (bx2 + sgn * bw / 2, by2)]
            else:
                lane = max(ay, by2) + bh / 2 + 26 + 14 * n_side
                pts = [(ax, ay + bh / 2), (ax, lane), (bx2, lane), (bx2, by2 + bh / 2)]
            _poly(d, pts, INK["gray"], 2.5, K)
            _arrowhead(d, pts[-2], pts[-1], INK["gray"], K, 13)
            p1, p2 = pts[1], pts[2]
        else:
            p1 = edge_pt(a, *pos[b])
            p2 = edge_pt(b, *pos[a])
            _poly(d, [p1, p2], INK["gray"], 2.5, K)
            _arrowhead(d, p1, p2, INK["gray"], K, 13)
        if lab:
            mx, my = (p1[0] + p2[0]) / 2, (p1[1] + p2[1]) / 2
            box = d.textbbox((mx * K, my * K), lab, font=font(12 * K), anchor="mm")
            d.rounded_rectangle([box[0] - 3 * K, box[1] - 2 * K, box[2] + 3 * K, box[3] + 2 * K], 3 * K, fill=PAPER)
            d.text((mx * K, my * K), lab, fill=INK["gray"], font=font(12 * K), anchor="mm")
    for i, (cx, cy) in pos.items():
        n = byid[i]
        shape = str(n.get("shape", "box")).lower()
        col = fill_col(n.get("color") or ("sky" if shape != "diamond" else "gold"))
        x0, y0, x1, y1 = cx - bw / 2, cy - bh / 2, cx + bw / 2, cy + bh / 2
        if shape == "diamond":
            pts = [(cx, y0 - 6), (x1 + 8, cy), (cx, y1 + 6), (x0 - 8, cy)]
        elif shape in ("circle", "oval", "round", "start", "end"):
            pts = [(cx + (bw / 2) * math.cos(a), cy + (bh / 2) * math.sin(a))
                   for a in [2 * math.pi * k / 40 for k in range(40)]]
        else:
            r = 10
            pts = []
            for ccx, ccy, a0 in ((x1 - r, y0 + r, -90), (x1 - r, y1 - r, 0), (x0 + r, y1 - r, 90), (x0 + r, y0 + r, 180)):
                for kk in range(7):
                    an = math.radians(a0 + 15 * kk)
                    pts.append((ccx + r * math.cos(an), ccy + r * math.sin(an)))
        _shade_fill(img, [(pts, True)], col, K, "linear")
        _poly(d, pts, darker(col, 0.55), 2, K, closed=True)
        text = str(n.get("text", i))
        f = font(14 * K)
        words, lines, cur = text.split(), [], ""
        for wd in words:
            t = (cur + " " + wd).strip()
            if d.textlength(t, font=f) > (bw - 14) * K and cur:
                lines.append(cur)
                cur = wd
            else:
                cur = t
        lines.append(cur)
        lines = lines[:3]
        for li, ln in enumerate(lines):
            d.text((cx * K, (cy + (li - (len(lines) - 1) / 2) * 16) * K), ln, fill=INK["black"], font=f, anchor="mm")
    placed.append((x * K, y * K, (x + w) * K, (y + h) * K))


_SUP = str.maketrans("0123456789+-=()niax", "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁼⁽⁾ⁿⁱᵃˣ")
_SYM = [("<=", "≤"), (">=", "≥"), ("!=", "≠"), ("->", "→"), ("<-", "←"), ("+-", "±"), ("sqrt", "√"),
        ("pi", "π"), ("theta", "θ"), ("alpha", "α"), ("beta", "β"), ("delta", "Δ"), ("lambda", "λ"),
        ("omega", "Ω"), ("mu", "μ"), ("sigma", "σ"), ("inf", "∞"), ("*", "×")]


def draw_equation(img, el, K, placed):
    """Maths with real superscripts / subscripts: x^2, x^{n+1}, H_2O, a_{ij}; frac as a/b."""
    d = ImageDraw.Draw(img)
    text = str(el.get("text", ""))
    for a, b in _SYM:
        text = re.sub(r"(?<![A-Za-z])" + re.escape(a) + r"(?![A-Za-z])", b, text) if a.isalpha() else text.replace(a, b)
    size = {"small": 20, "normal": 28, "big": 40}.get(el.get("size", "normal"), 28)
    col = ink(el.get("color", "black"))
    big, small = font(size * K), font(size * 0.6 * K)
    x, y = _num(el.get("x"), 520) * K, _num(el.get("y"), 300) * K
    tokens = re.findall(r"\^\{[^}]*\}|\^.|_\{[^}]*\}|_.|[^^_]+", text)
    cx = x
    for tk in tokens:
        if tk[0] in "^_" and len(tk) > 1:
            body = tk[2:-1] if tk[1] == "{" else tk[1:]
            dy = -size * 0.42 * K if tk[0] == "^" else size * 0.28 * K
            d.text((cx, y + dy), body, fill=col, font=small, anchor="lm")
            cx += d.textlength(body, font=small) + 1
        else:
            d.text((cx, y), tk, fill=col, font=big, anchor="lm")
            cx += d.textlength(tk, font=big)
    if el.get("box"):
        d.rounded_rectangle([x - 12 * K, y - size * 0.8 * K, cx + 12 * K, y + size * 0.8 * K], 8 * K,
                            outline=col, width=int(2 * K))
    placed.append((x, y - size * 0.7 * K, cx, y + size * 0.7 * K))


CUSTOM = {"chart": draw_chart, "flow": draw_flow, "equation": draw_equation}
