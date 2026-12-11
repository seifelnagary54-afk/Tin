"""Shaded 3D-looking objects for the Nix whiteboard.

Every shape is lit from the upper left, with soft shading, a highlight and a soft contact shadow, and is
drawn smooth (rendered large, then shrunk). render_solid() gives back a transparent picture plus where to
put it, in canvas pixels.

Shapes (x, y = the visual CENTRE of the object, sizes in board units):
  sphere    r
  cylinder  w (diameter), h (total height)
  cone      w (base diameter), h
  cube/box  w  (a cube)  or  w, d, h  (width, depth, height)
  pyramid   w (base side), h
  card      w, h   (a soft rounded panel, good for chips, screens, blocks)
  floor     w, h, cells   (a perspective grid to stand objects on)
Options: color, shadow (default true)
"""
import math

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

def _depth(el, w):
    for k in ("d3", "d"):
        try:
            return float(el[k])
        except (KeyError, TypeError, ValueError):
            continue
    return w


SOLID_TYPES = ("sphere", "cylinder", "cone", "cube", "box", "pyramid", "card", "floor", "torus", "capsule", "lathe")

_L = np.array([-0.45, -0.55, 0.70])
_L = _L / np.linalg.norm(_L)
C30, S30 = math.cos(math.radians(30)), math.sin(math.radians(30))


def _rgb(hexcol):
    h = hexcol.lstrip("#")
    return np.array([int(h[i:i + 2], 16) for i in (0, 2, 4)], dtype=np.float32)


def _tone(base, f):
    """Brightness change: f<1 darkens, f>1 lightens toward white."""
    if f <= 1:
        return base * f
    return base + (255 - base) * min(1.0, (f - 1) * 1.6)


def _lit(base, nx, ny, nz, spec=0.5, shine=36):
    """Lambert + soft bounce light + specular highlight. n arrays are unit normals. Returns HxWx3 float."""
    n = np.stack([nx, ny, nz], -1)
    lam = np.clip(n @ _L, 0, 1)
    bounce = np.clip(n @ np.array([0.2, 0.9, 0.35]), 0, 1) * 0.10
    amb = 0.20
    col = base[None, None, :] * (amb + 0.88 * lam[..., None] + bounce[..., None])
    r = 2 * (n @ _L)[..., None] * n - _L
    sp = np.clip(r[..., 2], 0, 1) ** shine * spec * (lam > 0)
    col = col + sp[..., None] * 255.0
    # cool, slightly darker edges give roundness
    rim = (1 - np.clip(nz, 0, 1)) ** 2.4 * 0.18
    col = col * (1 - rim[..., None])
    return np.clip(col, 0, 255)


def _to_img(rgb, mask):
    h, w = mask.shape
    out = np.zeros((h, w, 4), dtype=np.uint8)
    out[..., :3] = rgb.astype(np.uint8)
    out[..., 3] = (mask * 255).astype(np.uint8)
    return Image.fromarray(out, "RGBA")


def _shadow(layer, shape, blur, opacity=120):
    """shape: ('ellipse', box) or ('poly', pts). Draw a soft dark patch under the object."""
    sh = Image.new("L", layer.size, 0)
    d = ImageDraw.Draw(sh)
    if shape[0] == "ellipse":
        d.ellipse(shape[1], fill=opacity)
    else:
        d.polygon(shape[1], fill=opacity)
    sh = sh.filter(ImageFilter.GaussianBlur(blur))
    dark = Image.new("RGBA", layer.size, (0, 0, 0, 0))
    dark.putalpha(sh)
    layer.alpha_composite(dark)


def _grad_face(size, poly, top, bot):
    """A polygon filled with a vertical gradient from colour top to colour bot (float RGB arrays)."""
    w, h = size
    ys = np.linspace(0, 1, h, dtype=np.float32)[:, None, None]
    col = top[None, None, :] * (1 - ys) + bot[None, None, :] * ys
    col = np.broadcast_to(col, (h, w, 3))
    m = Image.new("L", size, 0)
    ImageDraw.Draw(m).polygon(poly, fill=255)
    return _to_img(col, np.asarray(m, dtype=np.float32) / 255.0)


# ------------------------------------------------------------------ shapes (all in supersampled pixels)
def _sphere(el, u, base, shadow):
    r = float(el.get("r", 50))
    bw = bh = 2 * r
    padx, padt, padb = 0.3 * bw, 0.1 * bh, 0.3 * bh
    W, H = int((bw + 2 * padx) * u) + 2, int((bh + padt + padb) * u) + 2
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ox, oy = padx * u, padt * u
    R = r * u
    if shadow:
        _shadow(layer, ("ellipse", (ox + R * 0.15, oy + 2 * R - R * 0.10, ox + R * 1.95, oy + 2 * R + R * 0.34)),
                R * 0.12, 150)
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    nx = (xx - (ox + R)) / R
    ny = (yy - (oy + R)) / R
    d2 = nx ** 2 + ny ** 2
    mask = (d2 <= 1.0).astype(np.float32)
    nz = np.sqrt(np.clip(1 - d2, 0, 1))
    img = _to_img(_lit(base, nx, ny, nz, spec=0.55, shine=44), mask)
    layer.alpha_composite(img)
    return layer, bw, bh, padx, padt


def _cylinder(el, u, base, shadow):
    w, h = float(el.get("w", 90)), float(el.get("h", 130))
    ry = 0.17 * w
    padx, padt, padb = 0.3 * w, 0.1 * h, 0.22 * h
    W, H = int((w + 2 * padx) * u) + 2, int((h + padt + padb) * u) + 2
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ox, oy = padx * u, padt * u
    Rx, Ry, Hh = w / 2 * u, ry * u, h * u
    cx = ox + Rx
    if shadow:
        _shadow(layer, ("ellipse", (ox + Rx * 0.15, oy + Hh - Ry * 1.3, ox + Rx * 2.25, oy + Hh + Ry * 1.2)),
                Rx * 0.12, 150)
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    ux = (xx - cx) / Rx
    ytop = yy - (oy + Ry)                    # relative to top-ellipse centre
    ybot = yy - (oy + Hh - Ry)               # relative to bottom-ellipse centre
    in_body = (np.abs(ux) <= 1) & (ytop >= 0) & (ybot <= 0)
    in_bot = (ux ** 2 + (ybot / Ry) ** 2 <= 1) & (ybot > 0)
    in_top = (ux ** 2 + (ytop / Ry) ** 2 <= 1)
    nz = np.sqrt(np.clip(1 - ux ** 2, 0, 1))
    body = _lit(base, ux, np.zeros_like(ux), nz, spec=0.45, shine=22)
    fade = (1 - 0.18 * np.clip((yy - oy) / Hh, 0, 1))[..., None]   # slightly darker toward the bottom
    body = body * fade
    side = in_body | in_bot
    layer.alpha_composite(_to_img(body, side.astype(np.float32)))
    # top cap: flat, faces up, so it's the brightest part
    capn = _lit(base, np.zeros_like(ux), -np.ones_like(ux) * 0.9, np.ones_like(ux) * 0.45, spec=0.12, shine=12)
    capn = _tone_arr(capn, 1.12)
    layer.alpha_composite(_to_img(capn, in_top.astype(np.float32)))
    d = ImageDraw.Draw(layer)
    d.ellipse((ox, oy, ox + 2 * Rx, oy + 2 * Ry), outline=tuple(int(c) for c in _tone(base, 1.35)) + (170,),
              width=max(1, int(u * 0.9)))
    return layer, w, h, padx, padt


def _tone_arr(a, f):
    return np.clip(a * f if f <= 1 else a + (255 - a) * min(1.0, (f - 1) * 1.6), 0, 255)


def _cone(el, u, base, shadow):
    w, h = float(el.get("w", 100)), float(el.get("h", 140))
    ry = 0.16 * w
    padx, padt, padb = 0.3 * w, 0.08 * h, 0.2 * h
    W, H = int((w + 2 * padx) * u) + 2, int((h + padt + padb) * u) + 2
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ox, oy = padx * u, padt * u
    Rx, Ry, Hh = w / 2 * u, ry * u, h * u
    cx = ox + Rx
    if shadow:
        _shadow(layer, ("ellipse", (ox + Rx * 0.2, oy + Hh - Ry * 1.3, ox + Rx * 2.3, oy + Hh + Ry * 1.2)),
                Rx * 0.12, 150)
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    ybase = oy + Hh - Ry                     # centre line of the base ellipse
    t = np.clip((yy - oy) / (ybase - oy), 0, 1)
    half = Rx * t
    ux = np.where(half > 0.5, (xx - cx) / np.maximum(half, 1e-3), 0)
    in_cone = (np.abs(xx - cx) <= half + 0.6) & (yy >= oy) & (yy <= ybase)
    in_bot = ((xx - cx) ** 2 / Rx ** 2 + (yy - ybase) ** 2 / Ry ** 2 <= 1) & (yy > ybase)
    ux = np.clip(ux, -1, 1)
    nx = ux * 0.86
    ny = -0.32 * np.ones_like(ux)
    nz = np.sqrt(np.clip(1 - ux ** 2, 0, 1)) * 0.86
    nrm = np.sqrt(nx ** 2 + ny ** 2 + nz ** 2) + 1e-6
    body = _lit(base, nx / nrm, ny / nrm, nz / nrm, spec=0.4, shine=18)
    # the base ellipse edge region (below the centre line) continues the same shading
    layer.alpha_composite(_to_img(body, (in_cone | in_bot).astype(np.float32)))
    return layer, w, h, padx, padt


def _box(el, u, base, shadow):
    w = float(el.get("w", el.get("size", 90)) if not isinstance(el.get("size"), str) else el.get("w", 90))
    d, h = _depth(el, w), float(el.get("h", w))
    bw, bh = C30 * (w + d), S30 * (w + d) + h
    padx, padt, padb = 0.28 * bw, 0.1 * bh, 0.28 * bh
    W, H = int((bw + 2 * padx) * u) + 2, int((bh + padt + padb) * u) + 2
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    # origin O = the nearest bottom corner, in layer pixels
    Ox, Oy = (padx + C30 * d) * u, (padt + bh) * u
    a = (C30 * u, -S30 * u)
    b = (-C30 * u, -S30 * u)

    def P(i, j, k):
        return (Ox + a[0] * w * i + b[0] * d * j, Oy + a[1] * w * i + b[1] * d * j - h * u * k)

    if shadow:   # the shadow falls to the right, away from the light
        off = (h * 0.45 * u, h * 0.12 * u)
        pts = [P(0, 0, 0), P(1, 0, 0), P(1, 1, 0), P(0, 1, 0)]
        far = [(x + off[0], y + off[1]) for x, y in [P(1, 0, 0), P(1, 1, 0)]]
        _shadow(layer, ("poly", [pts[0], pts[1], far[0], far[1], pts[3]]), 0.07 * (w + d) * u, 105)
    c_top = _tone(base, 1.18)
    c_left = _tone(base, 0.92)
    c_right = _tone(base, 0.58)
    # With O the nearest corner, the right face runs along "a" (width) and the left along "b" (depth).
    right_face = [P(0, 0, 0), P(1, 0, 0), P(1, 0, 1), P(0, 0, 1)]
    left_face = [P(0, 0, 0), P(0, 1, 0), P(0, 1, 1), P(0, 0, 1)]
    top_face = [P(0, 0, 1), P(1, 0, 1), P(1, 1, 1), P(0, 1, 1)]
    for poly, col in ((left_face, c_left), (right_face, c_right)):
        layer.alpha_composite(_grad_face((W, H), poly, col * 1.0, col * 0.80))
    layer.alpha_composite(_grad_face((W, H), top_face, c_top, _tone(base, 1.02)))
    dr = ImageDraw.Draw(layer)
    lw = max(1, int(u * 0.8))
    hi = tuple(int(c) for c in _tone(base, 1.5)) + (200,)
    dr.line([P(0, 0, 1), P(1, 0, 1), P(1, 1, 1)], fill=hi, width=lw)           # lit top edges
    dr.line([P(0, 0, 1), P(0, 1, 1)], fill=hi, width=lw)
    dk = tuple(int(c) for c in _tone(base, 0.30)) + (190,)
    dr.line([P(0, 0, 0), P(0, 0, 1)], fill=dk, width=lw)                       # the front vertical edge
    return layer, bw, bh, padx, padt


def _pyramid(el, u, base, shadow):
    w, h = float(el.get("w", 110)), float(el.get("h", 120))
    bw, bh = 2 * C30 * w, S30 * w + h
    padx, padt, padb = 0.25 * bw, 0.08 * bh, 0.3 * bh
    W, H = int((bw + 2 * padx) * u) + 2, int((bh + padt + padb) * u) + 2
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    Ox, Oy = (padx + C30 * w) * u, (padt + bh) * u
    O = (Ox, Oy)
    A = (Ox + C30 * w * u, Oy - S30 * w * u)
    B = (Ox - C30 * w * u, Oy - S30 * w * u)
    Cc = (Ox, Oy - 2 * S30 * w * u)
    Pk = (Ox, Oy - S30 * w * u - h * u)
    if shadow:
        _shadow(layer, ("poly", [O, A, (A[0] + h * 0.35 * u, A[1] + h * 0.1 * u), Cc, B]), 0.07 * w * u, 105)
    layer.alpha_composite(_grad_face((W, H), [O, B, Pk], _tone(base, 1.05), _tone(base, 0.82)))
    layer.alpha_composite(_grad_face((W, H), [O, A, Pk], _tone(base, 0.62), _tone(base, 0.46)))
    dr = ImageDraw.Draw(layer)
    dr.line([O, Pk], fill=tuple(int(c) for c in _tone(base, 1.4)) + (190,), width=max(1, int(u * 0.8)))
    return layer, bw, bh, padx, padt


def _card(el, u, base, shadow):
    w, h = float(el.get("w", 160)), float(el.get("h", 90))
    padx, padt, padb = 0.12 * w + 12, 8, 0.25 * h + 14
    W, H = int((w + 2 * padx) * u) + 2, int((h + padt + padb) * u) + 2
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ox, oy = padx * u, padt * u
    rad = 0.16 * min(w, h) * u
    box = (ox, oy, ox + w * u, oy + h * u)
    if shadow:
        sh = Image.new("L", (W, H), 0)
        ImageDraw.Draw(sh).rounded_rectangle((box[0] + 4 * u, box[1] + 10 * u, box[2] + 4 * u, box[3] + 10 * u), rad,
                                             fill=120)
        sh = sh.filter(ImageFilter.GaussianBlur(7 * u))
        dark = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        dark.putalpha(sh)
        layer.alpha_composite(dark)
    m = Image.new("L", (W, H), 0)
    ImageDraw.Draw(m).rounded_rectangle(box, rad, fill=255)
    ys = np.linspace(0, 1, H, dtype=np.float32)[:, None, None]
    top, bot = _tone(base, 1.12), _tone(base, 0.66)
    t = np.clip((ys * H - oy) / (h * u), 0, 1)
    col = np.broadcast_to(top[None, None, :] * (1 - t) + bot[None, None, :] * t, (H, W, 3))
    layer.alpha_composite(_to_img(col, np.asarray(m, dtype=np.float32) / 255.0))
    dr = ImageDraw.Draw(layer)
    dr.rounded_rectangle(box, rad, outline=tuple(int(c) for c in _tone(base, 1.45)) + (150,), width=max(1, int(u * 0.9)))
    return layer, w, h, padx, padt


def _floor(el, u, base, shadow):
    w, h = float(el.get("w", 500)), float(el.get("h", 120))
    cells = max(3, min(int(el.get("cells", 8)), 20))
    padx, padt, padb = 6, 6, 6
    W, H = int((w + 2 * padx) * u) + 2, int((h + padt + padb) * u) + 2
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ox, oy = padx * u, padt * u
    far = 0.5                                  # far edge is half as wide as the near edge
    cxp = ox + w * u / 2

    def edge_x(t, frac):                       # t: 0 = far, 1 = near; frac: -0.5..0.5 across
        wid = w * (far + (1 - far) * t)
        return cxp + frac * wid * u

    def row_y(t):
        return oy + (t ** 1.55) * h * u

    dr = ImageDraw.Draw(layer)
    c = tuple(int(v) for v in base)
    poly = [(edge_x(0, -0.5), row_y(0)), (edge_x(0, 0.5), row_y(0)), (edge_x(1, 0.5), row_y(1)), (edge_x(1, -0.5), row_y(1))]
    fill = Image.new("L", (W, H), 0)
    ImageDraw.Draw(fill).polygon(poly, fill=26)
    tint = Image.new("RGBA", (W, H), c + (0,))
    tint.putalpha(fill)
    layer.alpha_composite(tint)
    lw = max(1, int(u * 1.1))
    for i in range(cells + 1):                 # lines running into the distance
        f = -0.5 + i / cells
        dr.line([(edge_x(0, f), row_y(0)), (edge_x(1, f), row_y(1))], fill=c + (70,), width=lw)
    for j in range(cells + 1):                 # lines across, fading with distance
        t = j / cells
        dr.line([(edge_x(t, -0.5), row_y(t)), (edge_x(t, 0.5), row_y(t))], fill=c + (int(40 + 120 * t),), width=lw)
    return layer, w, h, padx, padt


_BUILD = {"torus": _cylinder, "capsule": _cylinder, "sphere": _sphere, "cylinder": _cylinder, "cone": _cone, "cube": _box, "box": _box, "pyramid": _pyramid,
          "card": _card, "floor": _floor, "lathe": _cylinder}


def solid_bbox(el):
    """(width, height) of the object in board units (used to place its label)."""
    t = el.get("type")
    g = lambda k, d: float(el.get(k, d))  # noqa: E731
    if t == "sphere":
        return 2 * g("r", 50), 2 * g("r", 50)
    if t in ("cube", "box"):
        w = g("w", 90)
        d, h = _depth(el, w), g("h", w)
        return C30 * (w + d), S30 * (w + d) + h
    if t == "pyramid":
        return 2 * C30 * g("w", 110), S30 * g("w", 110) + g("h", 120)
    return g("w", 100), g("h", 100)


def render_solid(el, k, ink, down=3):
    """el: element dict; k: canvas pixels per board unit; ink: {name: '#rrggbb'}.
    Returns (RGBA image, left_px, top_px) in canvas pixels, ready to paste on the board."""
    t = el.get("type")
    base = _rgb(ink.get(el.get("color", "cyan"), ink["cyan"]))
    u = k * down
    layer, bw, bh, padx, padt = _BUILD[t](el, u, base, bool(el.get("shadow", True)) and t != "floor")
    if down > 1:
        layer = layer.resize((max(1, layer.width // down), max(1, layer.height // down)), Image.LANCZOS)
    cx, cy = float(el.get("x", 500)), float(el.get("y", 300))
    left = (cx - bw / 2 - padx) * k
    top = (cy - bh / 2 - padt) * k
    return layer, int(round(left)), int(round(top))
