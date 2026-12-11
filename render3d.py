"""A small Blender-style 3D renderer for the Tin whiteboard (pure numpy, no GPU).

It ray-marches a scene of smooth, bevelled objects standing on a glossy floor, with a key light, a fill
light and a rim light, soft shadows, ambient occlusion, glossy/metal materials, reflections on the floor
and environment reflections on the objects, plus a filmic tone-map, vignette and fog into the board colour.

The whiteboard still describes objects with simple 2D positions: x, y is where the object appears on the
board (its visual centre). The renderer works out where it stands on the floor from that, so objects lower
on the board are nearer the viewer, exactly as when drawing by hand.

Objects: sphere (r), cylinder / cone / pyramid / capsule (w, h), cube / box (w, d, h), card (w, h),
         torus (w = outer width, size = tube thickness)
Options: color, material (glossy | matte | metal), rot (turn in degrees), lift (float above floor), shadow,
         group (parts with the same group share one depth - build objects from several parts), dz (nudge back)
"""
import math

import numpy as np
from PIL import Image

SCENE_TYPES = ("sphere", "cylinder", "cone", "cube", "box", "pyramid", "card", "torus", "capsule", "lathe")

PITCH = math.radians(31.0)
SP, CP = math.sin(PITCH), math.cos(PITCH)
CY0 = 590.0                       # board y where the floor point (0, 0, 0) appears
LIGHT = np.array([-0.55, 0.80, -0.50], dtype=np.float32)
LIGHT /= np.linalg.norm(LIGHT)
FILL = np.array([0.75, 0.35, -0.55], dtype=np.float32)
FILL /= np.linalg.norm(FILL)
RIM = np.array([0.35, 0.55, 0.75], dtype=np.float32)
RIM /= np.linalg.norm(RIM)
F32 = np.float32


def _lin(hexcol):
    h = hexcol.lstrip("#")
    return (np.array([int(h[i:i + 2], 16) for i in (0, 2, 4)], dtype=F32) / 255.0) ** 2.2


# ----------------------------------------------------------------- distance functions (local coordinates)
def _sd_sphere(x, y, z, r):
    return np.sqrt(x * x + y * y + z * z) - r


def _sd_box(x, y, z, hx, hy, hz, rb):
    qx, qy, qz = np.abs(x) - (hx - rb), np.abs(y) - (hy - rb), np.abs(z) - (hz - rb)
    out = np.sqrt(np.maximum(qx, 0) ** 2 + np.maximum(qy, 0) ** 2 + np.maximum(qz, 0) ** 2)
    return out + np.minimum(np.maximum(qx, np.maximum(qy, qz)), 0) - rb


def _sd_cyl(x, y, z, r, hh, rb):
    dx = np.sqrt(x * x + z * z) - (r - rb)
    dy = np.abs(y) - (hh - rb)
    return np.minimum(np.maximum(dx, dy), 0) + np.hypot(np.maximum(dx, 0), np.maximum(dy, 0)) - rb


def _sd_cone(x, y, z, R, hh, rb):
    r1, r2, hh = R - rb, 0.02, hh - rb
    qx, qy = np.sqrt(x * x + z * z), y
    k1x, k1y = r2, hh
    k2x, k2y = r2 - r1, 2 * hh
    cax = qx - np.minimum(qx, np.where(qy < 0, r1, r2))
    cay = np.abs(qy) - hh
    t = np.clip(((k1x - qx) * k2x + (k1y - qy) * k2y) / (k2x * k2x + k2y * k2y), 0, 1)
    cbx, cby = qx - k1x + k2x * t, qy - k1y + k2y * t
    s = np.where((cbx < 0) & (cay < 0), -1.0, 1.0)
    return s * np.sqrt(np.minimum(cax * cax + cay * cay, cbx * cbx + cby * cby)) - rb


def _sd_torus(x, y, z, R, r):
    qx = np.sqrt(x * x + z * z) - R
    return np.sqrt(qx * qx + y * y) - r


def _sd_capsule(x, y, z, hh, r):
    y2 = y - np.clip(y, -hh, hh)
    return np.sqrt(x * x + y2 * y2 + z * z) - r


def lathe_profile(el):
    """A 'lathe' (spun) shape's side profile as smooth [(radius, height)] points from the bottom up, and its
    (width, height). Like a potter's wheel: vases, bottles, cups, bowls, lamps, chess pieces."""
    pts = []
    for p in el.get("profile") or []:
        try:
            r, y = float(p[0]), float(p[1])
        except (TypeError, ValueError, IndexError):
            continue
        pts.append((max(0.0, r), y))
    if len(pts) < 2:
        pts = [(30.0, 0.0), (40.0, 60.0), (20.0, 120.0)]
    pts.sort(key=lambda q: q[1])
    y0 = pts[0][1]
    pts = [(r, y - y0) for r, y in pts]
    # smooth it (Catmull-Rom), so a few points make a nice curved silhouette
    sm = []
    P = [pts[0]] + pts + [pts[-1]]
    for i in range(1, len(P) - 2):
        p0, p1, p2, p3 = P[i - 1], P[i], P[i + 1], P[i + 2]
        for k in range(6):
            t = k / 6.0
            t2, t3 = t * t, t * t * t
            sm.append(tuple(0.5 * ((2 * p1[j]) + (-p0[j] + p2[j]) * t + (2 * p0[j] - 5 * p1[j] + 4 * p2[j] - p3[j]) * t2
                                   + (-p0[j] + 3 * p1[j] - 3 * p2[j] + p3[j]) * t3) for j in (0, 1)))
    sm.append(pts[-1])
    sm = [(max(0.0, r), y) for r, y in sm]
    w = 2 * max(r for r, _y in sm)
    h = max(1.0, sm[-1][1])
    return sm, w, h


def _sd_lathe(x, y, z, poly):
    """Distance to the shape made by spinning a 2D outline (radius, height) round the vertical axis."""
    q = np.sqrt(x * x + z * z)
    vx, vy = poly
    d = (q - vx[0]) ** 2 + (y - vy[0]) ** 2
    s = np.ones_like(q)
    n = len(vx)
    j = n - 1
    for i in range(n):
        ex, ey = vx[j] - vx[i], vy[j] - vy[i]
        wx, wy = q - vx[i], y - vy[i]
        ee = ex * ex + ey * ey
        if ee > 1e-9:
            t = np.clip((wx * ex + wy * ey) / ee, 0.0, 1.0)
            bx, by = wx - ex * t, wy - ey * t
            d = np.minimum(d, bx * bx + by * by)
        c1 = y >= vy[i]
        c2 = y < vy[j]
        c3 = ex * wy > ey * wx
        flip = (c1 & c2 & c3) | (~c1 & ~c2 & ~c3)
        s = np.where(flip, -s, s)
        j = i
    return s * np.sqrt(d)


def _sd_pyramid(x, y, z, w, h, rb):
    s = 1.0 / w
    px, py, pz = np.abs(x) * s, (y + h / 2) * s, np.abs(z) * s
    hh = h * s
    sw = pz > px
    px, pz = np.where(sw, pz, px), np.where(sw, px, pz)
    px, pz = px - 0.5, pz - 0.5
    m2 = hh * hh + 0.25
    qx, qy, qz = pz, hh * py - 0.5 * px, hh * px + 0.5 * py
    s_ = np.maximum(-qx, 0)
    t = np.clip((qy - 0.5 * pz) / (m2 + 0.25), 0, 1)
    a = m2 * (qx + s_) ** 2 + qy * qy
    b = m2 * (qx + 0.5 * t) ** 2 + (qy - m2 * t) ** 2
    d2 = np.where(np.minimum(qy, -qx * m2 - qy * 0.5) > 0, 0, np.minimum(a, b))
    d = np.sqrt((d2 + qz * qz) / m2) * np.sign(np.maximum(qz, -py))
    return d * w - rb


# ----------------------------------------------------------------- scene objects
class _Obj:
    pass


def _dep(el, w):
    """Box depth: 'depth' (or 'd3', or a numeric 'd' - 'd' is also used for SVG paths)."""
    for k in ("depth", "d3", "d"):
        try:
            return float(el[k])
        except (KeyError, TypeError, ValueError):
            continue
    return w


def _build(el, ink):
    t = el.get("type")
    g = lambda k, d: float(el.get(k, d))  # noqa: E731
    o = _Obj()
    o.kind = t
    o.rot = math.radians(g("rot", 28 if t in ("cube", "box", "pyramid") else (0 if t in ("card",) else 0)))
    o.cs, o.sn = math.cos(o.rot), math.sin(o.rot)
    o.tilt = math.radians(g("tilt", 0))
    o.ct, o.st = math.cos(o.tilt), math.sin(o.tilt)
    if t == "sphere":
        r = g("r", 50)
        o.hv = 2 * r
        o.fn = lambda x, y, z, r=r: _sd_sphere(x, y, z, r)
    elif t in ("cube", "box"):
        w = g("w", 90)
        d, h = _dep(el, w), g("h", w)
        rb = min(w, d, h) * 0.07
        o.hv = h
        o.fn = lambda x, y, z, a=(w / 2, h / 2, d / 2), rb=rb: _sd_box(x, y, z, a[0], a[1], a[2], rb)
    elif t == "cylinder":
        w, h = g("w", 90), g("h", 130)
        o.hv = h
        o.fn = lambda x, y, z, r=w / 2, hh=h / 2, rb=min(w, h) * 0.05: _sd_cyl(x, y, z, r, hh, rb)
    elif t == "cone":
        w, h = g("w", 100), g("h", 140)
        o.hv = h
        o.fn = lambda x, y, z, r=w / 2, hh=h / 2, rb=min(w, h) * 0.04: _sd_cone(x, y, z, r, hh, rb)
    elif t == "pyramid":
        w, h = g("w", 110), g("h", 120)
        o.hv = h
        o.fn = lambda x, y, z, w=w, h=h: _sd_pyramid(x, y, z, w, h, 2.0)
    elif t == "capsule":
        w, h = g("w", 70), g("h", 150)
        r = w / 2
        o.hv = h
        o.fn = lambda x, y, z, hh=max(0.1, h / 2 - r), r=r: _sd_capsule(x, y, z, hh, r)
    elif t == "torus":
        w = g("w", 140)
        r = g("tube", g("size", w * 0.16)) if not isinstance(el.get("size"), str) else w * 0.16
        R = max(1.0, w / 2 - r)
        o.hv = 2 * r
        o.fn = lambda x, y, z, R=R, r=r: _sd_torus(x, y, z, R, r)
    elif t == "card":
        w, h = g("w", 160), g("h", 100)
        o.hv = h
        o.fn = lambda x, y, z, a=(w / 2, h / 2, 6.0): _sd_box(x, y, z, a[0], a[1], a[2], 5.0)
    elif t == "lathe":
        sm, w, h = lathe_profile(el)
        sc = 1.0
        if el.get("w"):  # (the AI may give a size: the profile is scaled to it)
            try:
                sc = float(el["w"]) / w
            except (TypeError, ValueError, ZeroDivisionError):
                sc = 1.0
        sm = [(r * sc, y * sc) for r, y in sm]
        w, h = w * sc, h * sc
        el["w"], el["h"] = w, h
        outline = [(0.0, 0.0)] + sm + [(0.0, h)]
        vx = np.array([p[0] for p in outline], dtype=F32)
        vy = np.array([p[1] - h / 2 for p in outline], dtype=F32)
        o.hv = h
        o.fn = lambda x, y, z, poly=(vx, vy): _sd_lathe(x, y, z, poly)
    else:
        raise ValueError(t)
    o.bw = el.get("w", 0)
    if o.tilt and t != "sphere":  # leaning: its height changes (a cylinder on its side is only as tall as it's wide)
        wd = float(el.get("w", 90))
        if t == "torus":
            wd = float(el.get("w", 140))
        o.hv = abs(o.hv * o.ct) + abs(wd * o.st)
    # radius of a ball that surely contains the part (lets the renderer skip far-away parts quickly)
    _w = float(el.get("w", 2 * float(el.get("r", 50))))
    _h = float(el.get("h", o.hv)) if t not in ("sphere", "torus") else o.hv  # real length, even when leaning
    _d = _dep(el, _w) if t in ("cube", "box") else _w
    o.br = 0.5 * math.sqrt(_w * _w + _h * _h + _d * _d) + 4.0
    if t == "sphere":
        o.br = float(el.get("r", 50)) + 2.0
    if t == "lathe":
        o.br = math.sqrt((el["w"] / 2) ** 2 + (el["h"] / 2) ** 2) + 3.0
    cname = str(el.get("color") or el.get("fill") or "cyan").strip()  # (the AI sometimes says "fill")
    col = cname if (cname.startswith("#") and len(cname) == 7) else ink.get(cname.lower())
    if col is None:
        try:
            from PIL import ImageColor

            col = "#%02x%02x%02x" % ImageColor.getrgb(cname.replace(" ", ""))[:3]
        except Exception:  # noqa: BLE001
            col = ink["cyan"]
    o.albedo = _lin(col)
    o.mat = el.get("material", "glossy")
    o.pattern = PATTERNS.get(str(el.get("pattern") or "").lower(), 0)
    if o.mat == "glass":
        o.pattern = PATTERNS["glass"]
    o.lift = g("lift", 0)
    o.shadow = bool(el.get("shadow", True))
    sx, sy = g("x", 500), g("y", 300)
    yc = o.hv / 2 + o.lift
    o.cx = sx - 500.0
    o.cy = yc
    o.cz = (CY0 - sy - yc * CP) / SP
    return o


def _scene_sd(x, y, z, objs, want_idx=False, cut=6.0):
    best = None
    idx = None
    for i, o in enumerate(objs):
        lx, ly, lz = x - o.cx, y - o.cy, z - o.cz
        # far from this part: the distance to its bounding ball is a safe (smaller) answer - much faster
        d = (np.sqrt(lx * lx + ly * ly + lz * lz) - o.br).astype(F32, copy=False)
        near = d < cut
        if near.any():
            nx_, ny_, nz_ = lx[near], ly[near], lz[near]
            if o.rot:
                nx_, nz_ = o.cs * nx_ - o.sn * nz_, o.sn * nx_ + o.cs * nz_
            if o.tilt:  # lean sideways (as seen from the front), e.g. a bond between two atoms
                nx_, ny_ = o.ct * nx_ + o.st * ny_, -o.st * nx_ + o.ct * ny_
            d = d.copy()
            d[near] = o.fn(nx_, ny_, nz_).astype(F32, copy=False)
        if best is None:
            best = d
            if want_idx:
                idx = np.zeros(d.shape, dtype=np.int16)
        else:
            if want_idx:
                m = d < best
                idx = np.where(m, i, idx)
                best = np.where(m, d, best)
            else:
                best = np.minimum(best, d)
    return (best, idx) if want_idx else best


def _normal(x, y, z, objs, e=0.6):
    return _normal_exact(x, y, z, objs, e)


def _sd_exact(x, y, z, objs):
    return _scene_sd(x, y, z, objs, cut=1e9)


def _normal_exact(x, y, z, objs, e=0.6):
    k = ((1, -1, -1), (-1, -1, 1), (-1, 1, -1), (1, 1, 1))
    nx = ny = nz = 0
    for kx, ky, kz in k:
        d = _scene_sd(x + kx * e, y + ky * e, z + kz * e, objs, cut=40.0)
        nx = nx + kx * d
        ny = ny + ky * d
        nz = nz + kz * d
    ln = np.sqrt(nx * nx + ny * ny + nz * nz) + 1e-8
    return nx / ln, ny / ln, nz / ln


def _soft_shadow(px, py, pz, objs, ymax, L=LIGHT, steps=26, k=8.0):
    n = px.size
    res = np.ones(n, dtype=F32)
    tt = np.full(n, 2.0, dtype=F32)
    act = np.arange(n)
    for _ in range(steps):
        if act.size == 0:
            break
        t = tt[act]
        d = _scene_sd(px[act] + L[0] * t, py[act] + L[1] * t, pz[act] + L[2] * t, objs, cut=1e9 if len(objs) <= 12 else 240.0)  # exact (no faint rings) unless the scene is big
        res[act] = np.minimum(res[act], k * d / t)
        tt[act] = t + np.clip(d, 1.2, 45.0)
        alive = (res[act] > 0.01) & (py[act] + L[1] * tt[act] < ymax + 4)
        act = act[alive]
    res = np.clip(res, 0, 1)
    return res * res * (3 - 2 * res)


def _ao(px, py, pz, nx, ny, nz, objs):
    occ = np.zeros(px.size, dtype=F32)
    for i, wgt in enumerate((0.40, 0.30, 0.22, 0.16, 0.12)):
        h = 3.0 + 9.0 * i
        d = _scene_sd(px + nx * h, py + ny * h, pz + nz * h, objs, cut=60.0)
        occ += wgt * np.clip((h - d) / h, 0, 1)
    return np.clip(1 - 0.95 * occ, 0.0, 1.0)


def _env(rx, ry, rz):
    """Studio environment seen in a reflection: dark gradient, a big soft box and a rim strip."""
    up = np.clip(ry * 0.5 + 0.5, 0, 1)
    sky = np.stack([0.015 + 0.12 * up ** 1.6, 0.017 + 0.15 * up ** 1.6, 0.025 + 0.22 * up ** 1.6], -1)
    dl = np.clip(rx * LIGHT[0] + ry * LIGHT[1] + rz * LIGHT[2], 0, 1)
    soft = (np.exp(-(1 - dl) * 11.0) * 2.4)[..., None] * np.array([1.0, 0.97, 0.92], dtype=F32)
    dr = np.clip(rx * RIM[0] + ry * RIM[1] + rz * RIM[2], 0, 1)
    rim = (np.exp(-(1 - dr) * 26.0) * 1.8)[..., None] * np.array([0.55, 0.7, 1.0], dtype=F32)
    return sky + soft + rim


PATTERNS = {"": 0, "none": 0, "bricks": 1, "brick": 1, "tiles": 2, "roof": 2, "wood": 3, "planks": 3,
            "panels": 4, "metal": 4, "glass": 5, "stone": 6, "grain": 7, "pcb": 8, "circuit": 8, "holes": 9}


def _hash(a, b, c=0.0):
    """A cheap repeatable 0..1 random number per (integer) cell."""
    v = np.sin(a * 127.1 + b * 311.7 + c * 74.7) * 43758.5453
    return v - np.floor(v)


def _surface(objs, ids, px, py, pz, nx, ny, nz):
    """Per-pixel detail for each object's material: bricks, roof tiles, wood grain, panel seams, stone, and a fine
    grain on everything - multiplied into the colour like a texture in Blender. Returns (tint, glass mask)."""
    n = px.size
    pat = np.array([getattr(o, "pattern", 0) for o in objs], dtype=np.int16)[ids]
    cx = np.array([o.cx for o in objs], dtype=F32)[ids]
    cy = np.array([o.cy for o in objs], dtype=F32)[ids]
    cz = np.array([o.cz for o in objs], dtype=F32)[ids]
    cs = np.array([o.cs for o in objs], dtype=F32)[ids]
    sn = np.array([o.sn for o in objs], dtype=F32)[ids]
    lx, ly, lz = px - cx, py - cy, pz - cz
    lx, lz = cs * lx - sn * lz, sn * lx + cs * lz          # into the object's own (turned) frame
    nlx = np.abs(cs * nx - sn * nz)
    u = np.where(nlx > 0.6, lz, lx)                          # across the face we're looking at
    v = ly
    tint = np.ones(n, dtype=F32)
    matte = np.array([1.0 if o.mat == "matte" else 0.0 for o in objs], dtype=F32)[ids]
    # a fine grain on everything (much stronger on matte things) - breaks up the flat "plastic" look
    g = _hash(np.floor(px / 2.2), np.floor(py / 2.2), np.floor(pz / 2.2))
    tint *= 1 + (g - 0.5) * (0.018 + 0.05 * matte)
    if not (pat > 0).any():
        return tint, np.zeros(n, dtype=bool)
    m = pat == 1                                             # bricks
    if m.any():
        row = np.floor(v[m] / 9.0)
        uu = u[m] + (row % 2) * 11.0
        fu, fv = (uu % 22.0) / 22.0, (v[m] % 9.0) / 9.0
        mortar = (fu < 0.06) | (fv < 0.12)
        tint[m] *= np.where(mortar, 0.78, 0.92 + 0.14 * _hash(np.floor(uu / 22.0), row))
    m = pat == 2                                             # roof tiles: rows that overlap, each a bit shaded
    if m.any():
        vv = py[m] - cy[m]
        row = np.floor(vv / 10.0)
        fv = (vv % 10.0) / 10.0
        uu = lx[m] + lz[m] * 0.6 + (row % 2) * 9.0
        gap = ((uu % 18.0) / 18.0) < 0.07
        tint[m] *= (0.80 + 0.26 * fv) * np.where(gap, 0.84, 1.0) * (0.95 + 0.1 * _hash(np.floor(uu / 18.0), row))
    m = pat == 3                                             # wood: grain + planks
    if m.any():
        grain = np.sin(u[m] * 0.45 + 3.2 * np.sin(v[m] * 0.06 + u[m] * 0.01)) * 0.5 + 0.5
        plank = ((v[m] % 16.0) / 16.0) < 0.06
        tint[m] *= (0.86 + 0.16 * grain) * np.where(plank, 0.74, 1.0)
    m = pat == 4                                             # metal panels: thin seams + a few rivets
    if m.any():
        fu, fv = (u[m] % 62.0) / 62.0, (v[m] % 44.0) / 44.0
        seam = (fu < 0.02) | (fv < 0.03)
        riv = ((np.abs(fu - 0.08) < 0.018) & (np.abs(fv - 0.14) < 0.03))
        tint[m] *= np.where(seam, 0.84, 1.0) * np.where(riv, 1.1, 1.0) * (0.97 + 0.05 * _hash(np.floor(u[m] / 62.0),
                                                                                               np.floor(v[m] / 44.0)))
    m = pat == 6                                             # stone blocks
    if m.any():
        row = np.floor(v[m] / 16.0)
        uu = u[m] + (row % 2) * 14.0
        fu, fv = (uu % 28.0) / 28.0, (v[m] % 16.0) / 16.0
        joint = (fu < 0.05) | (fv < 0.08)
        tint[m] *= np.where(joint, 0.72, 0.85 + 0.25 * _hash(np.floor(uu / 28.0), row))
    m = pat == 9                                             # breadboard: rows of little holes
    if m.any():
        uu, vv = lx[m], lz[m]
        hole = (np.abs((uu % 9.0) - 4.5) < 1.6) & (np.abs((vv % 9.0) - 4.5) < 1.6) & \
            (np.abs(vv) > 6) & (np.abs(np.abs(vv) - 40) > 4)
        tint[m] *= np.where(hole, 0.35, 1.0)
    m = pat == 8                                             # circuit board: copper tracks, pads and vias
    if m.any():
        uu, vv = lx[m], lz[m]                                # (the board's top face)
        tx = np.abs(((uu + 7.0 * np.floor(vv / 23.0)) % 23.0) - 11.5) < 0.9     # tracks one way...
        tz = np.abs(((vv + 5.0 * np.floor(uu / 31.0)) % 19.0) - 9.5) < 0.8      # ...and the other
        cut = _hash(np.floor(uu / 23.0), np.floor(vv / 19.0)) > 0.45             # (not everywhere)
        pad = (np.abs((uu % 23.0) - 11.5) < 2.6) & (np.abs((vv % 19.0) - 9.5) < 2.6) & \
            (_hash(np.floor(uu / 23.0) + 3, np.floor(vv / 19.0)) > 0.7)
        trace = ((tx | tz) & cut) | pad
        tint[m] *= np.where(trace, 1.45, 1.0) * np.where(pad, 1.2, 1.0)
    return tint, pat == 5


def _smooth(a, b, x):
    t = np.clip((x - a) / (b - a), 0, 1)
    return t * t * (3 - 2 * t)


def render_scene(els, W=1000, H=600, scale=0.55, ink=None, bg=(18, 18, 20), floor_el=None, stop=None):
    """els: solid elements; returns a PIL RGB image of size (W*scale, H*scale)."""
    ink = ink or {"cyan": "#5B8CFF"}
    objs, groups = [], {}
    for e in [e for e in els if e.get("type") in SCENE_TYPES][:24]:
        o = _build(e, ink)
        g = str(e.get("group") or "")
        if g:   # parts of one object share the depth of the group's first part, then stack with lift
            if g in groups:
                o.cz = groups[g]
            else:
                groups[g] = o.cz
        o.cz += float(e.get("dz", 0) or 0)
        objs.append(o)
    w, h = int(W * scale), int(H * scale)
    sxs = (np.arange(w, dtype=F32) + 0.5) / scale
    sys_ = (np.arange(h, dtype=F32) + 0.5) / scale
    SX, SY = np.meshgrid(sxs, sys_)
    SX, SY = SX.ravel(), SY.ravel()
    N = SX.size
    Ox = SX - 500.0
    up = CY0 - SY
    Oy = up * CP + 3000.0 * SP
    Oz = up * SP - 3000.0 * CP
    Dy, Dz = -SP, CP
    tfloor = Oy / SP                      # when the ray reaches y = 0
    ymax = max([o.cy + o.hv / 2 + 20 for o in objs] + [40.0])
    t0 = np.maximum((Oy - ymax) / SP, 0).astype(F32)

    # ---------- primary march against the objects
    t = t0.copy()
    hit = np.full(N, -1, dtype=np.int16)
    act = np.arange(N)
    for _ in range(72):
        if act.size == 0:
            break
        if stop and stop():
            break
        ta = t[act]
        d, ix = _scene_sd(Ox[act], Oy[act] + Dy * ta, Oz[act] + Dz * ta, objs, want_idx=True)
        hm = d < 0.3
        hit[act[hm]] = ix[hm]
        t[act] = ta + np.maximum(d, 0.05)
        alive = (~hm) & (t[act] < tfloor[act])
        act = act[alive]
    is_obj = hit >= 0
    col = np.zeros((N, 3), dtype=F32)

    # ---------- floor
    fl = np.where(~is_obj)[0]
    fx = Ox[fl]
    fz = Oz[fl] + Dz * tfloor[fl]
    fy = np.zeros(fl.size, dtype=F32)
    ny0 = np.ones(fl.size, dtype=F32)
    z0 = np.zeros(fl.size, dtype=F32)
    sh = _soft_shadow(fx, fy + 0.8, fz, objs, ymax)
    ao = _ao(fx, fy + 0.8, fz, z0, ny0, z0, objs)
    spacing = 100.0
    glow = 0.0
    if floor_el:
        spacing = max(30.0, float(floor_el.get("w", 900)) / max(3, int(floor_el.get("cells", 9))))
        glow = 0.4
    px_w = 1.0 / scale
    gx = np.abs((fx + spacing / 2) % spacing - spacing / 2)
    gz = np.abs((fz + spacing / 2) % spacing - spacing / 2)
    line = np.maximum(1 - np.clip(gx / (1.3 * px_w), 0, 1), 1 - np.clip(gz / (1.3 * px_w / SP), 0, 1))
    fog = _smooth(0.0, 0.62, SY[fl] / H).astype(F32)            # floor melts into the background at the top
    base = np.array([0.008, 0.0085, 0.0105], dtype=F32)
    alb = base[None, :] + (line * (0.018 + 0.03 * glow) * fog)[:, None]
    lam = max(LIGHT[1], 0.0)
    diff = (0.20 + 2.4 * lam * sh)[:, None] * alb * ao[:, None]
    # reflections of the objects in the floor
    Rd = (0.0, SP, CP)
    rt = np.full(fl.size, 2.0, dtype=F32)
    rhit = np.full(fl.size, -1, dtype=np.int16)
    ra = np.arange(fl.size)
    for _ in range(40):
        if ra.size == 0:
            break
        tr = rt[ra]
        d, ix = _scene_sd(fx[ra], fy[ra] + 1.0 + Rd[1] * tr, fz[ra] + Rd[2] * tr, objs, want_idx=True)
        hm = d < 0.5
        rhit[ra[hm]] = ix[hm]
        rt[ra] = tr + np.clip(d, 0.4, 60)
        alive = (~hm) & (fy[ra] + 1.0 + Rd[1] * rt[ra] < ymax + 5) & (rt[ra] < 1800)
        ra = ra[alive]
    refl = _env(np.zeros_like(fx), np.full_like(fx, Rd[1]), np.full_like(fx, Rd[2])) * 0.18
    rm = rhit >= 0
    if rm.any():
        ri = np.where(rm)[0]
        rx, ry, rz = fx[ri], 1.0 + Rd[1] * rt[ri], fz[ri] + Rd[2] * rt[ri]
        nx, ny, nz = _normal(rx, ry, rz, objs)
        lam2 = np.clip(nx * LIGHT[0] + ny * LIGHT[1] + nz * LIGHT[2], 0, 1)
        albs = np.stack([objs[i].albedo for i in rhit[ri]])
        rc = albs * (0.12 + 2.0 * lam2)[:, None] + 0.04
        fade = np.clip(1 - rt[ri] / 700.0, 0.0, 1.0)[:, None]
        refl[ri] = rc * (0.42 * fade) + refl[ri] * (1 - fade)
    fres = 0.10 + 0.9 * (1 - np.clip(-(Dy), 0, 1)) ** 5
    fcol = diff + refl * (0.26 + fres)[..., None] * fog[:, None]
    bgl = (np.array(bg, dtype=F32) / 255.0) ** 2.2
    fcol = fcol * fog[:, None] + bgl[None, :] * (1 - fog[:, None])
    col[fl] = fcol

    # ---------- objects
    oi = np.where(is_obj)[0]
    if oi.size:
        px_ = Ox[oi]
        py_ = Oy[oi] + Dy * t[oi]
        pz_ = Oz[oi] + Dz * t[oi]
        nx, ny, nz = _normal(px_, py_, pz_, objs)
        sh = _soft_shadow(px_ + nx * 1.2, py_ + ny * 1.2, pz_ + nz * 1.2, objs, ymax)
        ao = _ao(px_, py_, pz_, nx, ny, nz, objs)
        ids = hit[oi]
        alb = np.stack([objs[i].albedo for i in range(len(objs))])[ids]
        metal = np.array([1.0 if objs[i].mat == "metal" else 0.0 for i in range(len(objs))], dtype=F32)[ids]
        matte = np.array([1.0 if objs[i].mat == "matte" else 0.0 for i in range(len(objs))], dtype=F32)[ids]
        vx, vy, vz = 0.0, SP, -CP                              # towards the viewer
        ndl = np.clip(nx * LIGHT[0] + ny * LIGHT[1] + nz * LIGHT[2], 0, 1)
        ndf = np.clip(nx * FILL[0] + ny * FILL[1] + nz * FILL[2], 0, 1)
        nv = np.clip(nx * vx + ny * vy + nz * vz, 0, 1)
        diffuse = alb * ((1.9 * ndl * sh)[:, None] * np.array([1.0, 0.96, 0.9], dtype=F32)
                         + (0.38 * ndf)[:, None] * np.array([0.6, 0.75, 1.0], dtype=F32)
                         + (0.10 + 0.08 * (ny * 0.5 + 0.5))[:, None] * ao[:, None])
        diffuse = diffuse * (1 - 0.8 * metal)[:, None]
        # reflection direction
        dn = nx * 0 + (Dy * ny + Dz * nz)
        rx, ry, rz = 0 - 2 * dn * nx, Dy - 2 * dn * ny, Dz - 2 * dn * nz
        hx, hy, hz = LIGHT[0] + vx, LIGHT[1] + vy, LIGHT[2] + vz
        hn = math.sqrt(hx * hx + hy * hy + hz * hz)
        ndh = np.clip((nx * hx + ny * hy + nz * hz) / hn, 0, 1)
        shin = np.where(matte > 0, 10.0, 110.0)
        spec = (ndh ** shin) * (0.9 + 0.5 * (shin / 110.0)) * sh * (1 - 0.8 * matte)
        f0 = np.where(metal[:, None] > 0, alb, 0.045)
        fres = f0 + (1 - f0) * ((1 - nv) ** 5)[:, None]
        e = _env(rx, ry, rz)
        e = e * (1 - 0.75 * matte)[:, None] * (0.35 + 0.65 * ao)[:, None]
        # the floor reflected in the lower half of the object
        floor_col = np.array([0.03, 0.032, 0.04], dtype=F32)
        under = _smooth(0.0, -0.25, ry)[:, None]
        e = e * (1 - under) + floor_col * under * 0.7
        c = diffuse + spec[:, None] * np.array([1.0, 0.98, 0.95], dtype=F32) + e * fres * 1.0
        # rim light on the back edges
        rimk = np.clip(1 - nv, 0, 1) ** 3 * np.clip(nx * RIM[0] + ny * RIM[1] + nz * RIM[2] + 0.2, 0, 1)
        c = c + (rimk * 0.35)[:, None] * np.array([0.5, 0.65, 1.0], dtype=F32)
        col[oi] = c

    # ---------- film: tone-map, vignette, dither
    col = np.maximum(col, 0)
    col = col * (2.51 * col + 0.03) / (col * (2.43 * col + 0.59) + 0.14)
    col = np.clip(col, 0, 1) ** (1 / 2.2)
    vx = (SX - 500) / 500.0
    vy = (SY - 300) / 300.0
    vig = 1 - 0.28 * np.clip(vx * vx * 0.6 + vy * vy * 0.5, 0, 1.5)
    col = col * vig[:, None]
    rng = np.random.default_rng(3)
    col = col + (rng.random(col.shape, dtype=F32) - 0.5) / 255.0
    img = (np.clip(col, 0, 1) * 255).astype(np.uint8).reshape(h, w, 3)
    return Image.fromarray(img, "RGB")


# ====================================================================== paper (whiteboard) mode
# The whiteboard is white paper, so here the objects are rendered as a transparent layer: real shading,
# highlights and reflections on the objects, and their soft shadows falling on the paper - no dark floor.
# Only the area around the objects is rendered, which keeps it quick on a laptop.

def screen_half(el):
    """Half width and half height (board units) of how big the object looks on the board."""
    hw, hh = _screen_half(el)
    try:
        tl = math.radians(float(el.get("tilt", 0) or 0))
    except (TypeError, ValueError):
        tl = 0.0
    if tl:
        c, s = abs(math.cos(tl)), abs(math.sin(tl))
        return hw * c + hh * s, hw * s + hh * c
    return hw, hh


def _screen_half(el):
    t = el.get("type")
    _lathe_size(el)

    def g(k, d):
        try:
            return float(el.get(k, d))
        except (TypeError, ValueError):
            return d
    rot = math.radians(g("rot", 28 if t in ("cube", "box", "pyramid") else 0))
    c, s = abs(math.cos(rot)), abs(math.sin(rot))
    if t == "sphere":
        r = g("r", 50)
        return r, r
    if t in ("cube", "box"):
        w = g("w", 90)
        d, h = _dep(el, w), g("h", w)
        return (w * c + d * s) / 2, (h * CP + (w * s + d * c) * SP) / 2
    if t == "pyramid":
        w, h = g("w", 110), g("h", 120)
        return w * (c + s) / 2, (h * CP + w * (c + s) * SP) / 2
    if t == "torus":
        w = g("w", 140)
        r = w * 0.16 if isinstance(el.get("size"), str) else g("tube", g("size", w * 0.16))
        return w / 2, (2 * r * CP + w * SP) / 2
    if t == "card":
        w, h = g("w", 160), g("h", 100)
        return w / 2, (h * CP + 12 * SP) / 2
    defaults = {"cylinder": (90, 130), "cone": (100, 140), "capsule": (70, 150), "lathe": (90, 150)}
    dw, dh = defaults.get(t, (90, 120))
    w, h = g("w", dw), g("h", dh)
    return w / 2, (h * CP + w * SP) / 2


_SIZE_KEYS = ("r", "w", "h", "depth", "d3", "size", "tube")


def fit_scene(els, board_w=1000, board_h=600, top=56, gap=22):
    """Nudge 3D objects so they don't overlap each other or run off the board (labels move with them).
    Objects that are parts of one build (same 'group', or 'lift'ed onto another) are left alone."""
    out = [dict(e) for e in els]
    free = [e for e in out if e.get("type") in SCENE_TYPES and not e.get("group") and not e.get("lift")]
    if not free:
        return out

    def box(e):
        hw, hh = screen_half(e)
        x, y = float(e.get("x", 500)), float(e.get("y", 300))
        return x - hw, y - hh, x + hw, y + hh

    # 1) too big for the board? shrink sizes (keep the picture's proportions)
    total = sum(2 * screen_half(e)[0] for e in free) + gap * (len(free) - 1)
    rows_overlap = len(free) > 1 and all(abs(float(a.get("y", 300)) - float(free[0].get("y", 300))) < 120
                                         for a in free)
    if rows_overlap and total > board_w - 60:
        f = (board_w - 60) / total
        for e in free:
            for k in _SIZE_KEYS:
                if isinstance(e.get(k), (int, float)):
                    e[k] = e[k] * f
    # 2) push apart, left to right
    free.sort(key=lambda e: float(e.get("x", 500)))
    for i, e in enumerate(free):
        for o in free[:i]:
            a, b = box(o), box(e)
            if a[3] > b[1] and b[3] > a[1] and a[2] + gap > b[0]:  # overlapping (vertically) and too close
                e["x"] = float(e.get("x", 500)) + (a[2] + gap - b[0])
    # 3) keep everything on the board
    lo = min(box(e)[0] for e in free)
    hi = max(box(e)[2] for e in free)
    shift = 0.0
    if hi > board_w - 24:
        shift = (board_w - 24) - hi
    if lo + shift < 24:
        shift = 24 - lo
    for e in free:
        e["x"] = float(e.get("x", 500)) + shift
        x0, y0, x1, y1 = box(e)
        if y0 < top:
            e["y"] = float(e.get("y", 300)) + (top - y0)
        elif y1 > board_h - 30:
            e["y"] = float(e.get("y", 300)) - (y1 - (board_h - 30))
    return out


def render_paper_layer(els, scale=1.0, ink=None, ss=1, stop=None, yaw=0.0):
    """Render the 3D objects in `els` for white paper.
    Returns (RGBA image, left, top) in pixels at `scale` (1 = 1000x600 board), or None if there's nothing."""
    ink = ink or {"cyan": "#5B8CFF"}
    objs, groups, shown = [], {}, []
    for e in [e for e in els if e.get("type") in SCENE_TYPES][:64]:
        o = _build(e, ink)
        g = str(e.get("group") or "")
        if g:
            if g in groups:
                o.cz = groups[g]
            else:
                groups[g] = o.cz
        o.cz += float(e.get("dz", 0) or 0)
        objs.append(o)
        shown.append(e)
    if not objs:
        return None
    if yaw:  # turn the whole scene round its middle (you dragged it on the whiteboard)
        a = math.radians(yaw)
        ca, sa = math.cos(a), math.sin(a)
        mx = sum(o.cx for o in objs) / len(objs)
        mz = sum(o.cz for o in objs) / len(objs)
        for o in objs:
            dx, dz = o.cx - mx, o.cz - mz
            o.cx, o.cz = mx + ca * dx - sa * dz, mz + sa * dx + ca * dz
            o.rot -= a
            o.cs, o.sn = math.cos(o.rot), math.sin(o.rot)
    # the part of the board to render: each part where it now appears, plus room for its shadow
    # (shadows fall to the right and back, i.e. up the board)
    x0 = y0 = 1e9
    x1 = y1 = -1e9
    for o in objs:
        sx = o.cx + 500.0
        sy = CY0 - o.cy * CP - o.cz * SP
        rr = o.br
        x0, x1 = min(x0, sx - rr - 40), max(x1, sx + rr + 50 + 1.05 * (o.hv + o.lift))
        y0, y1 = min(y0, sy - rr - 50 - 0.75 * (o.hv + o.lift)), max(y1, sy + rr + 40)
    x0, y0 = max(0.0, x0), max(0.0, y0)
    x1, y1 = min(1000.0, x1), min(600.0, y1)
    if x1 <= x0 or y1 <= y0:
        return None
    r = scale * ss
    w, h = max(1, int((x1 - x0) * r)), max(1, int((y1 - y0) * r))
    SX, SY = np.meshgrid(x0 + (np.arange(w, dtype=F32) + 0.5) / r, y0 + (np.arange(h, dtype=F32) + 0.5) / r)
    SX, SY = SX.ravel(), SY.ravel()
    N = SX.size
    Ox = SX - 500.0
    up = CY0 - SY
    Oy = up * CP + 3000.0 * SP
    Oz = up * SP - 3000.0 * CP
    Dy, Dz = -SP, CP
    tfloor = Oy / SP
    ymax = max([o.cy + o.hv / 2 + 20 for o in objs] + [40.0])
    t = np.maximum((Oy - ymax) / SP, 0).astype(F32)
    hit = np.full(N, -1, dtype=np.int16)
    act = np.arange(N)
    for _ in range(80):
        if act.size == 0 or (stop and stop()):
            break
        ta = t[act]
        d, ix = _scene_sd(Ox[act], Oy[act] + Dy * ta, Oz[act] + Dz * ta, objs, want_idx=True)
        hm = d < 0.25
        hit[act[hm]] = ix[hm]
        t[act] = ta + np.maximum(d, 0.05)
        act = act[(~hm) & (t[act] < tfloor[act])]
    is_obj = hit >= 0
    rgb = np.zeros((N, 3), dtype=F32)
    alpha = np.zeros(N, dtype=F32)

    # shadows on the paper: darker where the light is blocked, plus a soft contact shadow under each object
    fl = np.where(~is_obj)[0]
    if fl.size:
        fx = Ox[fl]
        fz = Oz[fl] + Dz * tfloor[fl]
        fy = np.zeros(fl.size, dtype=F32)
        z0 = np.zeros(fl.size, dtype=F32)
        sh = _soft_shadow(fx, fy + 0.8, fz, objs, ymax)
        ao = _ao(fx, fy + 0.8, fz, z0, np.ones(fl.size, dtype=F32), z0, objs)
        alpha[fl] = np.clip(0.20 * (1 - sh) + 0.85 * (1 - ao), 0, 0.5)
        rgb[fl] = np.array([0.12, 0.13, 0.17], dtype=F32)

    oi = np.where(is_obj)[0]
    if oi.size:
        px_, py_, pz_ = Ox[oi], Oy[oi] + Dy * t[oi], Oz[oi] + Dz * t[oi]
        nx, ny, nz = _normal(px_, py_, pz_, objs)
        sh = _soft_shadow(px_ + nx * 1.2, py_ + ny * 1.2, pz_ + nz * 1.2, objs, ymax)
        ao = _ao(px_, py_, pz_, nx, ny, nz, objs)
        ids = hit[oi]
        alb = np.stack([o.albedo for o in objs])[ids]
        metal = np.array([1.0 if o.mat == "metal" else 0.0 for o in objs], dtype=F32)[ids]
        matte = np.array([1.0 if o.mat == "matte" else 0.0 for o in objs], dtype=F32)[ids]
        tint, glass = _surface(objs, ids, px_, py_, pz_, nx, ny, nz)     # bricks, tiles, wood, panels, grain...
        alb = alb * tint[:, None]
        vx, vy, vz = 0.0, SP, -CP
        ndl = np.clip(nx * LIGHT[0] + ny * LIGHT[1] + nz * LIGHT[2], 0, 1)
        ndf = np.clip(nx * FILL[0] + ny * FILL[1] + nz * FILL[2], 0, 1)
        nv = np.clip(nx * vx + ny * vy + nz * vz, 0, 1)
        # Blender-like lighting: a warm sun, a cool sky from above, white paper bouncing light back up, and
        # ambient occlusion darkening creases and corners
        sky = np.clip(ny * 0.5 + 0.5, 0, 1)
        bounce = np.clip(-ny, 0, 1) * 0.38
        aoc = ao ** 1.35
        diffuse = alb * ((1.85 * ndl * sh)[:, None] * np.array([1.0, 0.93, 0.82], dtype=F32)
                         + (0.42 * ndf)[:, None] * np.array([0.72, 0.84, 1.0], dtype=F32)
                         + ((0.20 + 0.22 * sky) * aoc)[:, None] * np.array([0.78, 0.86, 1.0], dtype=F32)
                         + (bounce * aoc)[:, None] * np.array([1.0, 0.96, 0.9], dtype=F32))
        diffuse = diffuse * (1 - 0.8 * metal)[:, None] * np.where(glass, 0.25, 1.0)[:, None]
        dn = Dy * ny + Dz * nz
        rx, ry, rz = -2 * dn * nx, Dy - 2 * dn * ny, Dz - 2 * dn * nz
        hx, hy, hz = LIGHT[0] + vx, LIGHT[1] + vy, LIGHT[2] + vz
        hn = math.sqrt(hx * hx + hy * hy + hz * hz)
        ndh = np.clip((nx * hx + ny * hy + nz * hz) / hn, 0, 1)
        shin = np.where(matte > 0, 10.0, np.where(glass, 260.0, 110.0))
        spec = (ndh ** shin) * (0.9 + 0.5 * (shin / 110.0)) * sh * (1 - 0.8 * matte) * np.where(glass, 1.6, 1.0)
        f0 = np.where(metal[:, None] > 0, alb, np.where(glass[:, None], 0.10, 0.045))
        fres = f0 + (1 - f0) * ((1 - nv) ** 5)[:, None]
        fres = np.where(glass[:, None], np.maximum(fres, 0.32), fres)  # glass: mostly reflections
        env = _env(rx, ry, rz) + 0.10                                   # lighter surroundings
        env = env * (1 - 0.75 * matte)[:, None] * (0.35 + 0.65 * ao)[:, None]
        under = _smooth(0.0, -0.25, ry)[:, None]
        env = env * (1 - under) + np.array([0.55, 0.55, 0.53], dtype=F32) * under * 0.5   # paper below
        c = diffuse + spec[:, None] * np.array([1.0, 0.98, 0.95], dtype=F32) + env * fres
        c = np.maximum(c, 0)
        c = c * (2.51 * c + 0.03) / (c * (2.43 * c + 0.59) + 0.14)          # filmic tone-map
        rgb[oi] = np.clip(c, 0, 1) ** (1 / 2.2)
        alpha[oi] = 1.0
    arr = np.concatenate([rgb, alpha[:, None]], axis=1)
    img = Image.fromarray((np.clip(arr, 0, 1) * 255).astype(np.uint8).reshape(h, w, 4), "RGBA")
    if ss > 1:
        img = img.resize((max(1, w // ss), max(1, h // ss)), Image.LANCZOS)
    return img, int(round(x0 * scale)), int(round(y0 * scale))


# Vivid colours for real 3D objects (the board's fill colours are pale on purpose, for flat drawings).
COLORS_3D = {
    "black": "#2A2E35", "white": "#F4F5F7", "gray": "#9AA0AA", "grey": "#9AA0AA", "silver": "#C9CED6",
    "blue": "#2F6BFF", "sky": "#4AA3F0", "cyan": "#1CB5E0", "navy": "#1E3A8A", "teal": "#0F9488",
    "red": "#E5484D", "orange": "#F07A1A", "yellow": "#F2C230", "gold": "#E3B341", "green": "#1F9D55",
    "lime": "#7CC42C", "purple": "#7C4DFF", "pink": "#E0559F", "brown": "#8B5A2B", "skin": "#E8B48F",
    "flame": "#FF8A1F",
}


def ink_3d(extra=None):
    m = dict(extra or {})
    m.update(COLORS_3D)
    return m


# ====================================================================== ready-made models and stacking
def _lathe_size(e):
    if e.get("type") == "lathe" and ("w" not in e or "h" not in e):
        _sm, w, h = lathe_profile(e)
        e.setdefault("w", w)
        e.setdefault("h", h)


def _height(e):
    """Real height (board units) of a 3D part."""
    t = e.get("type")
    _lathe_size(e)

    def g(k, d):
        try:
            return float(e.get(k, d))
        except (TypeError, ValueError):
            return d
    if t == "sphere":
        return 2 * g("r", 50)
    if t == "torus":
        w = g("w", 140)
        return 2 * (w * 0.16 if isinstance(e.get("size"), str) else g("tube", g("size", w * 0.16)))
    if t in ("cube", "box"):
        h = g("h", g("w", 90))
    else:
        h = g("h", {"cylinder": 130, "cone": 140, "pyramid": 120, "capsule": 150, "card": 100}.get(t, 100))
    tl = math.radians(g("tilt", 0))
    if tl:
        return abs(h * math.cos(tl)) + abs(g("w", 90) * math.sin(tl))
    return h


_LASTKEY = [""]


def _P(t, lift=0.0, dx=0.0, dz=0.0, mid=None, **kw):
    """One part: lift = height of its bottom (or mid = height of its centre), dx/dz = offset from the spot.
    Each part is named after its colour key (walls, roof, chimney...), so it can be edited on its own."""
    kw.setdefault("pname", _LASTKEY[0])
    return dict(type=t, _lift=lift, _mid=mid, _dx=dx, _dz=dz, **kw)


def _lathe_part(lift, profile, s, dx=0.0, dz=0.0, **kw):
    pts = [(r * s, y * s) for r, y in profile]
    _sm, w, h = lathe_profile({"profile": pts})
    return _P("lathe", lift, dx, dz, profile=pts, w=w, h=h, **kw)


TURN = {"house": 20, "home": 20, "tank": 25, "boat": 25, "ship": 25, "plane": 35, "airplane": 35, "aeroplane": 35, "jet": 35, "car": 25, "auto": 25, "chair": 30, "table": 20,
        "robot": 15}  # models that look best turned a little


MODEL_PARTS = {
    "house": "base, walls, trim, roof, chimney, step, door, knob, frames, window",
    "tank": "tracks, wheels, body, turret, barrel, hatch, antenna",
    "car": "wheels, hubs, body, cabin (windows), bumpers, lights, taillights",
    "rocket": "flame, nozzle, fins, body, stripe, window, nose",
    "tree": "trunk, leaves", "vase": "body, neck, opening", "bottle": "body, cap", "bowl": "body, inside",
    "pawn": "base, body, head", "plane": "body, wings, tail, engines, window", "robot": "legs, body, head, eyes, antenna",
    "battery": "body, band, plus", "switch": "base, plate, lever, led", "bulb": "holder, screw, bulb",
    "led": "legs, led", "resistor": "legs, body, bands", "motor": "body, cap, shaft", "breadboard": "board, rails",
    "pcb": "board, chip, pins, resistors, capacitors, leds, connector, header, button", "lamp": "base, pole, bulb, shade",
}


def _prefab(name, s, col, opts=None):
    """Parts of a ready-made model, sizes scaled by s. Each part: type, _lift (height of its bottom), _dx, _dz."""
    opts = opts or {}

    def c(k, d):
        _LASTKEY[0] = k  # the next part is named after this colour key
        return col.get(k, d)
    if name in ("rocket", "spaceship", "missile"):
        body_h, body_w = 190 * s, 64 * s
        return [
            _P("cone", 0, 0, 0, w=44 * s, h=34 * s, color=c("flame", "orange"), tilt=180, material="glossy"),
            _P("cylinder", 30 * s, 0, 0, w=40 * s, h=26 * s, color=c("nozzle", "gray"), material="metal"),
            _P("box", 50 * s, 0, 0, w=128 * s, depth=8 * s, h=62 * s, rot=45, color=c("fins", "red")),
            _P("box", 50 * s, 0, 0, w=128 * s, depth=8 * s, h=62 * s, rot=135, color=c("fins", "red")),
            _P("cylinder", 52 * s, 0, 0, w=body_w, h=body_h, color=c("body", "white"), pattern="panels"),
            _P("cylinder", 52 * s + body_h * 0.62, 0, -2 * s, w=body_w + 2 * s, h=12 * s, color=c("stripe", "blue")),
            _P("sphere", 52 * s + body_h * 0.42, 0, -body_w * 0.42, r=14 * s, color=c("window", "#7FB6E8"),
               material="glass"),
            _P("cone", 52 * s + body_h, 0, 0, w=body_w, h=78 * s, color=c("nose", "red")),
        ]
    if name in ("house", "home"):
        W, D = 170 * s, 140 * s
        fz = -D / 2   # the front wall
        wm = 8 * s + 62 * s  # window height (middle)
        try:
            floors = max(1, min(4, int(opts.get("floors") or 1)))
        except (TypeError, ValueError):
            floors = 1
        up = 104 * s * (floors - 1)  # everything above the walls goes up by the extra floors
        extra = []
        for f in range(1, floors):  # windows on the upper floors
            fm = wm + 104 * s * f
            extra += [
                _P("box", mid=fm, dx=-32 * s, dz=fz - 1 * s, w=40 * s, depth=3 * s, h=38 * s, rot=0,
                   color=c("frames", "white"), material="matte"),
                _P("box", mid=fm, dx=-32 * s, dz=fz - 2.8 * s, w=30 * s, depth=2 * s, h=28 * s, rot=0,
                   color=c("window", "#7FB6E8"), material="glass"),
                _P("box", mid=fm, dx=38 * s, dz=fz - 1 * s, w=44 * s, depth=3 * s, h=38 * s, rot=0,
                   color=c("frames", "white"), material="matte"),
                _P("box", mid=fm, dx=38 * s, dz=fz - 2.8 * s, w=34 * s, depth=2 * s, h=28 * s, rot=0,
                   color=c("window", "#7FB6E8"), material="glass"),
                _P("box", mid=104 * s * f + 8 * s, w=W + 6 * s, depth=D + 6 * s, h=4 * s, rot=0,
                   color=c("trim", "white"), material="matte"),
            ]
        return extra + [
            _P("box", 0, 0, 0, w=W + 10 * s, depth=D + 10 * s, h=8 * s, rot=0, color=c("base", "#A7A39A"),
               material="matte", pattern="stone"),
            _P("box", 8 * s, 0, 0, w=W, depth=D, h=104 * s + up, rot=0, color=c("walls", "#E9D9BD"), material="matte",
               pattern="bricks"),
            _P("box", 112 * s + up, 0, 0, w=W + 14 * s, depth=D + 14 * s, h=6 * s, rot=0, color=c("trim", "white"),
               material="matte"),
            _P("pyramid", 118 * s + up, 0, 0, w=W + 26 * s, h=82 * s, rot=0, color=c("roof", "#C8473F"),
               material="matte", pattern="tiles"),
            _P("box", 122 * s + up, 48 * s, 22 * s, w=22 * s, depth=22 * s, h=66 * s, rot=0,
               color=c("chimney", "#9C5B3F"), material="matte", pattern="bricks"),
            _P("box", 188 * s + up, 48 * s, 22 * s, w=28 * s, depth=28 * s, h=5 * s, rot=0, color=c("chimney", "#6B6F76"),
               material="matte", pname="chimney cap"),
            _P("box", 0, -32 * s, fz - 9 * s, w=48 * s, depth=16 * s, h=6 * s, rot=0, color=c("base", "#A7A39A"),
               material="matte", pattern="stone"),
            _P("box", 8 * s, -32 * s, fz - 1.5 * s, w=34 * s, depth=4 * s, h=60 * s, rot=0, color=c("door", "#8B5A2B"),
               material="matte", pattern="wood"),
            _P("sphere", mid=8 * s + 30 * s, dx=-21 * s, dz=fz - 4.5 * s, r=2.8 * s, color=c("knob", "gold"),
               material="metal"),
            _P("box", mid=wm, dx=38 * s, dz=fz - 1 * s, w=44 * s, depth=3 * s, h=38 * s, rot=0, color=c("frames", "white"),
               material="matte"),
            _P("box", mid=wm, dx=38 * s, dz=fz - 2.8 * s, w=34 * s, depth=2 * s, h=28 * s, rot=0,
               color=c("window", "#7FB6E8"), material="glass"),
            _P("box", mid=wm, dx=W / 2 + 1 * s, dz=-10 * s, w=3 * s, depth=44 * s, h=38 * s, rot=0,
               color=c("frames", "white"), material="matte"),
            _P("box", mid=wm, dx=W / 2 + 2.8 * s, dz=-10 * s, w=2 * s, depth=34 * s, h=28 * s, rot=0,
               color=c("window", "#7FB6E8"), material="glass"),
        ]
    if name in ("tree", "pine"):
        return [
            _P("cylinder", 0, 0, 0, w=30 * s, h=60 * s, color=c("trunk", "brown"), material="matte", pattern="wood"),
            _P("cone", 45 * s, 0, 0, w=150 * s, h=100 * s, color=c("leaves", "green"), material="matte"),
            _P("cone", 105 * s, 0, 0, w=115 * s, h=85 * s, color=c("leaves", "green"), material="matte"),
            _P("cone", 155 * s, 0, 0, w=80 * s, h=70 * s, color=c("leaves", "green"), material="matte"),
        ]
    if name == "snowman":
        return [
            _P("sphere", 0, 0, 0, r=62 * s, color=c("snow", "white"), material="matte"),
            _P("sphere", 110 * s, 0, 0, r=46 * s, color=c("snow", "white"), material="matte"),
            _P("sphere", 190 * s, 0, 0, r=34 * s, color=c("snow", "white"), material="matte"),
            _P("cylinder", 250 * s, 0, 0, w=56 * s, h=8 * s, color=c("hat", "black")),
            _P("cylinder", 256 * s, 0, 0, w=38 * s, h=42 * s, color=c("hat", "black")),
            _P("sphere", 210 * s, 0, -32 * s, r=7 * s, color=c("nose", "orange")),
        ]
    if name == "table":
        legs = [(-70, -40), (70, -40), (-70, 40), (70, 40)]
        return [_P("cylinder", 0, dx * s, dz * s, w=14 * s, h=90 * s, color=c("legs", "brown")) for dx, dz in legs] + [
            _P("box", 90 * s, 0, 0, w=180 * s, depth=110 * s, h=12 * s, rot=0, color=c("top", "brown"))]
    if name == "robot":
        return [
            _P("box", 0, -24 * s, 0, w=26 * s, depth=26 * s, h=60 * s, rot=0, color=c("legs", "gray"), material="metal"),
            _P("box", 0, 24 * s, 0, w=26 * s, depth=26 * s, h=60 * s, rot=0, color=c("legs", "gray"), material="metal"),
            _P("box", 60 * s, 0, 0, w=100 * s, depth=60 * s, h=90 * s, rot=0, color=c("body", "blue")),
            _P("box", 155 * s, 0, 0, w=70 * s, depth=56 * s, h=60 * s, rot=0, color=c("head", "silver"), material="metal"),
            _P("sphere", 180 * s, -15 * s, -29 * s, r=8 * s, color=c("eyes", "cyan")),
            _P("sphere", 180 * s, 15 * s, -29 * s, r=8 * s, color=c("eyes", "cyan")),
            _P("cylinder", 215 * s, 0, 0, w=6 * s, h=22 * s, color=c("antenna", "gray")),
            _P("sphere", 237 * s, 0, 0, r=8 * s, color=c("antenna_tip", "red")),
        ]
    if name in ("car", "auto"):
        wheels = [(-48, -34), (48, -34), (-48, 34), (48, 34)]
        return [_P("cylinder", 0, dx * s, dz * s, w=34 * s, h=14 * s, tilt=90, rot=90, color=c("wheels", "#1F2125"),
                   material="matte") for dx, dz in wheels] + [
            _P("cylinder", mid=17 * s, dx=dx * s, dz=(dz - 7.5 if dz < 0 else dz + 7.5) * s, w=16 * s, h=2 * s, tilt=90,
               rot=90, color=c("hubs", "silver"), material="metal") for dx, dz in wheels[:2]] + [
            _P("box", 10 * s, 0, 0, w=150 * s, depth=66 * s, h=34 * s, rot=0, color=c("body", "red")),
            _P("box", 44 * s, -6 * s, 0, w=80 * s, depth=58 * s, h=30 * s, rot=0, color=c("cabin", "#9CC9EE"),
               material="glass"),
            _P("box", 72 * s, -6 * s, 0, w=84 * s, depth=60 * s, h=4 * s, rot=0, color=c("body", "red")),
            _P("box", 10 * s, 77 * s, 0, w=6 * s, depth=64 * s, h=10 * s, rot=0, color=c("bumpers", "#6B6F76"),
               material="metal"),
            _P("box", 10 * s, -77 * s, 0, w=6 * s, depth=64 * s, h=10 * s, rot=0, color=c("bumpers", "#6B6F76"),
               material="metal"),
            _P("sphere", 30 * s, 76 * s, -22 * s, r=6 * s, color=c("lights", "#FFF6C8")),
            _P("sphere", 30 * s, 76 * s, 22 * s, r=6 * s, color=c("lights", "#FFF6C8")),
            _P("box", mid=34 * s, dx=-76 * s, dz=-24 * s, w=3 * s, depth=12 * s, h=6 * s, rot=0,
               color=c("taillights", "red")),
            _P("box", mid=34 * s, dx=-76 * s, dz=24 * s, w=3 * s, depth=12 * s, h=6 * s, rot=0,
               color=c("taillights", "red")),
        ]
    if name in ("plane", "airplane", "aeroplane", "jet"):
        m = 70 * s  # height of the body's centre line
        return [
            _P("capsule", mid=m, w=38 * s, h=210 * s, tilt=90, color=c("body", "white")),
            _P("box", mid=m - 4 * s, dx=6 * s, w=46 * s, depth=220 * s, h=6 * s, rot=0, color=c("wings", "blue")),
            _P("box", mid=m, dx=-88 * s, w=26 * s, depth=84 * s, h=5 * s, rot=0, color=c("wings", "blue")),
            _P("box", mid=m + 24 * s, dx=-90 * s, w=34 * s, depth=5 * s, h=44 * s, rot=0, color=c("tail", "red")),
            _P("capsule", mid=m - 16 * s, dx=16 * s, dz=-60 * s, w=16 * s, h=42 * s, tilt=90, color=c("engines", "gray"),
               material="metal"),
            _P("capsule", mid=m - 16 * s, dx=16 * s, dz=60 * s, w=16 * s, h=42 * s, tilt=90, color=c("engines", "gray"),
               material="metal"),
            _P("sphere", mid=m + 6 * s, dx=82 * s, r=12 * s, color=c("window", "sky")),
        ]
    if name == "chair":
        legs = [(-30, -30), (30, -30), (-30, 30), (30, 30)]
        return [_P("cylinder", 0, dx * s, dz * s, w=9 * s, h=70 * s, color=c("legs", "brown")) for dx, dz in legs] + [
            _P("box", 70 * s, 0, 0, w=78 * s, depth=78 * s, h=10 * s, rot=0, color=c("seat", "brown")),
            _P("box", 80 * s, 0, 34 * s, w=78 * s, depth=9 * s, h=80 * s, rot=0, color=c("back", "brown")),
        ]
    if name == "atom":
        m = 110 * s  # height of the nucleus centre
        return [
            _P("sphere", mid=m, dx=-9 * s, r=14 * s, color=c("protons", "red")),
            _P("sphere", mid=m, dx=9 * s, r=14 * s, color=c("neutrons", "gray")),
            _P("sphere", mid=m + 13 * s, dz=-4 * s, r=14 * s, color=c("neutrons", "gray")),
            _P("sphere", mid=m - 12 * s, dz=4 * s, r=14 * s, color=c("protons", "red")),
            _P("torus", mid=m, w=210 * s, tube=2.5 * s, tilt=62, color=c("orbits", "blue")),
            _P("torus", mid=m, w=210 * s, tube=2.5 * s, tilt=-62, color=c("orbits", "blue")),
            _P("torus", mid=m, w=210 * s, tube=2.5 * s, tilt=0, color=c("orbits", "blue")),
            _P("sphere", mid=m, dx=103 * s, r=9 * s, color=c("electrons", "cyan")),
            _P("sphere", mid=m + 86 * s, dx=46 * s, r=9 * s, color=c("electrons", "cyan")),
            _P("sphere", mid=m - 60 * s, dx=-32 * s, r=9 * s, color=c("electrons", "cyan")),
        ]
    if name in ("planet", "saturn"):
        return [
            _P("sphere", 50 * s, 0, 0, r=70 * s, color=c("body", "gold")),
            _P("torus", 112 * s, 0, 0, w=240 * s, tube=7 * s, tilt=18, color=c("rings", "#D9C7A0"), material="matte"),
        ]
    if name == "lamp":
        return [
            _P("cylinder", 0, 0, 0, w=80 * s, h=12 * s, color=c("base", "black")),
            _P("cylinder", 12 * s, 0, 0, w=8 * s, h=118 * s, color=c("pole", "silver"), material="metal"),
            _P("sphere", 124 * s, 0, 0, r=15 * s, color=c("bulb", "#FFF3B0"), material="glossy"),
            _lathe_part(146 * s, [(62, 0), (56, 12), (42, 46), (32, 62)], s, color=c("shade", "orange"),
                        material="matte"),
        ]
    if name in ("cup", "mug"):
        return [
            _P("cylinder", 0, 0, 0, w=90 * s, h=100 * s, color=c("body", "white")),
            _P("torus", mid=50 * s, dx=50 * s, w=56 * s, tube=8 * s, tilt=90, rot=0, color=c("handle", "white")),
            _P("cylinder", 84 * s, 0, 0, w=78 * s, h=10 * s, color=c("coffee", "brown"), material="matte"),
        ]
    if name in ("castle", "tower"):
        crenels = [(-40, -40), (40, -40), (-40, 40), (40, 40), (0, -52), (0, 52), (-52, 0), (52, 0)]
        return [_P("cylinder", 0, 0, 0, w=120 * s, h=200 * s, color=c("walls", "#C9C2B4"), material="matte")] + [
            _P("box", 200 * s, dx * s, dz * s, w=22 * s, depth=22 * s, h=24 * s, rot=0, color=c("walls", "#C9C2B4"),
               material="matte") for dx, dz in crenels] + [
            _P("box", 30 * s, 0, -60 * s, w=34 * s, depth=6 * s, h=54 * s, rot=0, color=c("door", "brown")),
            _P("cylinder", 200 * s, 0, 0, w=4 * s, h=90 * s, color=c("pole", "gray")),
            _P("box", 262 * s, 22 * s, 0, w=40 * s, depth=3 * s, h=26 * s, rot=0, color=c("flag", "red")),
        ]
    if name in ("tank", "army tank"):
        m = 46 * s
        wheels = [_P("cylinder", mid=17 * s, dx=dx * s, dz=-59 * s, w=22 * s, h=6 * s, tilt=90, rot=90,
                     color=c("wheels", "#4A4F45"), material="metal") for dx in (-66, -22, 22, 66)]
        return [
            _P("capsule", mid=16 * s, dz=-42 * s, w=32 * s, h=190 * s, tilt=90, color=c("tracks", "#2E2E2E"),
               material="matte", pattern="panels"),
            _P("capsule", mid=16 * s, dz=42 * s, w=32 * s, h=190 * s, tilt=90, color=c("tracks", "#2E2E2E"),
               material="matte", pattern="panels"),
        ] + wheels + [
            _P("box", 18 * s, 0, 0, w=180 * s, depth=96 * s, h=36 * s, rot=0, color=c("body", "#5B6B3A"),
               material="matte", pattern="panels"),
            _P("cylinder", 54 * s, -8 * s, 0, w=84 * s, h=30 * s, color=c("turret", "#4E5D31"), material="matte",
               pattern="panels"),
            _P("capsule", mid=m + 24 * s, dx=60 * s, w=12 * s, h=120 * s, tilt=90, color=c("barrel", "#3F4A28"),
               material="metal"),
            _P("cylinder", mid=m + 24 * s, dx=118 * s, w=17 * s, h=14 * s, tilt=90, rot=0, color=c("barrel", "#3F4A28"),
               material="metal"),
            _P("cylinder", 84 * s, -22 * s, 12 * s, w=18 * s, h=10 * s, color=c("hatch", "#3F4A28"), material="metal"),
            _P("cylinder", 84 * s, -30 * s, -24 * s, w=3 * s, h=60 * s, color=c("antenna", "#2E2E2E"), material="metal"),
        ]
    if name in ("pcb", "circuit board", "circuit", "arduino", "motherboard", "electronics"):
        board = "#1E6FB8" if name == "arduino" else "#1E7B45"
        B = 3.0
        parts = [
            _P("box", 0, 0, 0, w=300 * s, depth=200 * s, h=6 * s, rot=0, color=c("board", board), material="glossy",
               pattern="pcb"),
            _P("box", B * s + 3 * s, -20 * s, 10 * s, w=64 * s, depth=64 * s, h=9 * s, rot=0, color=c("chip", "#1A1C20"),
               material="matte", pattern="grain"),
        ]
        for dz in (-35, 35):  # the chip's two rows of pins
            parts.append(_P("box", 6 * s, -20 * s, (10 + dz) * s, w=60 * s, depth=6 * s, h=4 * s, rot=0,
                            color=c("pins", "silver"), material="metal"))
        for dx, dz in ((70, -55), (70, -25), (70, 5)):  # resistors (beige, with a coloured band)
            parts.append(_P("capsule", mid=(6 + 6) * s, dx=dx * s, dz=dz * s, w=11 * s, h=40 * s, tilt=90, rot=0,
                            color=c("resistors", "#D8B98A"), material="glossy"))
            parts.append(_P("cylinder", mid=12 * s, dx=dx * s, dz=dz * s, w=12 * s, h=5 * s, tilt=90, rot=0,
                            color=c("resistors", "#B5482F"), material="glossy", pname="resistors"))
        for dx, dz in ((-100, -60), (-100, 55)):  # capacitors
            parts.append(_P("cylinder", 6 * s, dx * s, dz * s, w=22 * s, h=30 * s, color=c("capacitors", "#2F4FA8"),
                            material="glossy"))
            parts.append(_P("cylinder", 36 * s, dx * s, dz * s, w=18 * s, h=2 * s, color=c("capacitors", "silver"),
                            material="metal", pname="capacitors"))
        for dx, dz, col_ in ((60, 70, "#E5484D"), (90, 70, "#2FB86A"), (120, 70, "#F2C230")):  # LEDs
            parts.append(_P("cylinder", 6 * s, dx * s, dz * s, w=12 * s, h=8 * s, color=c("leds", col_), material="glass"))
            parts.append(_P("sphere", 10 * s, dx * s, dz * s, r=6 * s, color=c("leds", col_), material="glass"))
        parts += [
            _P("box", 6 * s, -128 * s, -10 * s, w=36 * s, depth=44 * s, h=22 * s, rot=0, color=c("connector", "silver"),
               material="metal"),
            _P("box", 6 * s, 20 * s, -82 * s, w=130 * s, depth=12 * s, h=14 * s, rot=0, color=c("header", "#1A1C20"),
               material="matte"),
            _P("cylinder", 6 * s, -60 * s, 70 * s, w=26 * s, h=8 * s, color=c("button", "#2A2E35"), material="glossy"),
            _P("box", 6 * s, -60 * s, 70 * s, w=34 * s, depth=34 * s, h=4 * s, rot=0, color=c("button", "silver"),
               material="metal", pname="button"),
        ]
        return parts
    if name in ("battery", "cell"):
        return [
            _P("cylinder", mid=26 * s, w=52 * s, h=110 * s, tilt=90, rot=0, color=c("body", "#1F2125"), material="glossy"),
            _P("cylinder", mid=26 * s, dx=-22 * s, w=53 * s, h=40 * s, tilt=90, rot=0, color=c("band", "#C8862F"),
               material="metal"),
            _P("cylinder", mid=26 * s, dx=58 * s, w=16 * s, h=8 * s, tilt=90, rot=0, color=c("plus", "silver"),
               material="metal"),
        ]
    if name in ("switch", "light switch", "toggle switch"):
        return [
            _P("box", 0, 0, 0, w=110 * s, depth=60 * s, h=24 * s, rot=0, color=c("base", "#2A2E35"), material="glossy"),
            _P("box", 24 * s, 0, 0, w=56 * s, depth=34 * s, h=10 * s, rot=0, color=c("plate", "silver"),
               material="metal"),
            _P("capsule", mid=50 * s, dx=10 * s, w=12 * s, h=52 * s, tilt=30, rot=0, color=c("lever", "#E5484D"),
               material="glossy"),
            _P("sphere", 30 * s, -42 * s, 0, r=6 * s, color=c("led", "#2FB86A"), material="glass"),
        ]
    if name in ("bulb", "light bulb", "lightbulb"):
        return [
            _P("cylinder", 0, 0, 0, w=70 * s, h=14 * s, color=c("holder", "#2A2E35"), material="glossy"),
            _P("cylinder", 14 * s, 0, 0, w=34 * s, h=30 * s, color=c("screw", "silver"), material="metal",
               pattern="panels"),
            _P("sphere", 72 * s, 0, 0, r=36 * s, color=c("bulb", "#FFF6CC"), material="glass"),
        ]
    if name in ("led", "light emitting diode"):
        return [
            _P("cylinder", 0, -6 * s, 0, w=3 * s, h=40 * s, color=c("legs", "silver"), material="metal"),
            _P("cylinder", 0, 6 * s, 0, w=3 * s, h=46 * s, color=c("legs", "silver"), material="metal"),
            _P("cylinder", 40 * s, 0, 0, w=26 * s, h=22 * s, color=c("led", "#E5484D"), material="glass"),
            _P("sphere", 62 * s, 0, 0, r=13 * s, color=c("led", "#E5484D"), material="glass"),
        ]
    if name in ("resistor",):
        return [
            _P("cylinder", mid=12 * s, w=4 * s, h=150 * s, tilt=90, rot=0, color=c("legs", "silver"), material="metal"),
            _P("capsule", mid=12 * s, w=24 * s, h=70 * s, tilt=90, rot=0, color=c("body", "#D8B98A"), material="glossy"),
            _P("cylinder", mid=12 * s, dx=-18 * s, w=25 * s, h=6 * s, tilt=90, rot=0, color=c("bands", "#7A3B1E"),
               material="glossy"),
            _P("cylinder", mid=12 * s, dx=-4 * s, w=25 * s, h=6 * s, tilt=90, rot=0, color=c("bands", "#1A1C20"),
               material="glossy"),
            _P("cylinder", mid=12 * s, dx=10 * s, w=25 * s, h=6 * s, tilt=90, rot=0, color=c("bands", "#E5484D"),
               material="glossy"),
        ]
    if name in ("motor", "dc motor", "fan"):
        parts = [
            _P("cylinder", mid=40 * s, w=80 * s, h=110 * s, tilt=90, rot=0, color=c("body", "silver"), material="metal"),
            _P("cylinder", mid=40 * s, dx=-58 * s, w=70 * s, h=8 * s, tilt=90, rot=0, color=c("cap", "#2A2E35"),
               material="glossy"),
            _P("cylinder", mid=40 * s, dx=72 * s, w=8 * s, h=36 * s, tilt=90, rot=0, color=c("shaft", "#C8862F"),
               material="metal"),
        ]
        if name == "fan":
            parts.append(_P("box", 0, 92 * s, 0, w=6 * s, depth=24 * s, h=150 * s, rot=0, color=c("blades", "#2F6BFF"),
                            material="glossy"))
        return parts
    if name in ("breadboard",):
        return [
            _P("box", 0, 0, 0, w=320 * s, depth=110 * s, h=16 * s, rot=0, color=c("board", "#F2F0EA"), material="matte",
               pattern="holes"),
            _P("box", 16 * s, 0, 46 * s, w=300 * s, depth=3 * s, h=1 * s, rot=0, color=c("rails", "#E5484D")),
            _P("box", 16 * s, 0, -46 * s, w=300 * s, depth=3 * s, h=1 * s, rot=0, color=c("rails", "#2F6BFF")),
        ]
    if name in ("vase", "pot", "urn"):
        prof = [(16, 0), (30, 6), (46, 40), (50, 70), (42, 104), (24, 132), (19, 148), (25, 160), (27, 165)]
        return [
            _lathe_part(0, prof, s, color=c("body", "#2F6BFF"), material="glossy"),
            _P("cylinder", 163 * s, 0, 0, w=36 * s, h=3 * s, color=c("opening", "#14161A"), material="matte"),
        ]
    if name in ("bottle",):
        prof = [(24, 0), (27, 4), (27, 108), (22, 124), (10, 142), (9, 168), (11, 172)]
        return [
            _lathe_part(0, prof, s, color=c("body", "#2E8B57"), material="glass"),
            _P("cylinder", 170 * s, 0, 0, w=24 * s, h=12 * s, color=c("cap", "gold"), material="metal"),
        ]
    if name in ("bowl",):
        prof = [(22, 0), (34, 6), (52, 22), (62, 42), (64, 48)]
        return [
            _lathe_part(0, prof, s, color=c("body", "white"), material="glossy"),
            _P("cylinder", 46 * s, 0, 0, w=118 * s, h=2.5 * s, color=c("inside", "#DADDE3"), material="matte"),
        ]
    if name in ("pawn", "chess", "chess piece"):
        prof = [(34, 0), (34, 9), (26, 14), (24, 20), (15, 40), (10, 70), (17, 76), (17, 80), (9, 84)]
        return [
            _lathe_part(0, prof, s, color=c("body", "#2A2E35"), material="glossy"),
            _P("sphere", 84 * s, 0, 0, r=19 * s, color=c("head", "#2A2E35"), material="glossy"),
        ]
    if name in ("wine glass", "glass", "goblet"):
        prof = [(30, 0), (30, 3), (6, 8), (4, 60), (12, 72), (30, 92), (34, 120), (33, 132)]
        return [_lathe_part(0, prof, s, color=c("glass", "#CFE6F7"), material="glass")]
    if name in ("boat", "ship", "sailboat"):
        return [
            _P("capsule", mid=20 * s, w=60 * s, h=200 * s, tilt=90, color=c("hull", "white")),
            _P("box", 44 * s, -10 * s, 0, w=150 * s, depth=46 * s, h=8 * s, rot=0, color=c("deck", "brown"), material="matte"),
            _P("cylinder", 50 * s, 0, 0, w=7 * s, h=170 * s, color=c("mast", "brown")),
            _P("box", 70 * s, 34 * s, 0, w=66 * s, depth=3 * s, h=120 * s, rot=0, color=c("sail", "#EAF2FF"), material="matte"),
            _P("box", 206 * s, 12 * s, 0, w=26 * s, depth=2 * s, h=16 * s, rot=0, color=c("flag", "red")),
        ]
    return None


MODELS = ("rocket", "house", "tree", "snowman", "table", "robot", "car", "plane", "chair", "atom", "planet",
          "lamp", "cup", "castle", "tank", "boat", "vase", "bottle", "bowl", "pawn", "wine glass", "pcb",
          "circuit board", "arduino", "battery", "switch", "bulb", "led", "resistor", "motor", "fan", "breadboard")


def _match(pname, want):
    a, b = str(pname or "").lower().strip(), str(want or "").lower().strip()
    if not a or not b:
        return False
    if a == b or a.rstrip("s") == b.rstrip("s"):
        return True
    return b in a or a in b


def apply_edits(parts, edits):
    """Change single parts of a model: [{part:'chimney', taller:2, wider:1, bigger:1, remove:false, color:'blue',
    raise:20}]. A part that gets taller pushes up whatever sits on top of it (taller walls lift the roof)."""
    if not isinstance(edits, list):
        edits = [edits]
    for ed in edits:
        if not isinstance(ed, dict) or not ed.get("part"):
            continue
        want = ed["part"]
        w0 = str(want).lower().strip()
        hits = [p for p in parts if str(p.get("pname") or "").lower().rstrip("s") == w0.rstrip("s")]
        if not hits:  # no exact name: the closest names ("window" -> "side window")
            hits = [p for p in parts if _match(p.get("pname"), want)]
        if not hits:
            continue
        if ed.get("remove") in (True, "true", 1):
            parts = [p for p in parts if p not in hits]
            continue

        def num(k, d=1.0):
            try:
                return float(ed.get(k, d))
            except (TypeError, ValueError):
                return d
        tall = num("taller") * num("bigger")
        wide = num("wider") * num("bigger")
        lift_add = num("raise", 0.0)
        for p in hits:
            if ed.get("color"):
                p["color"] = ed["color"]
            if ed.get("material"):
                p["material"] = ed["material"]
            if tall != 1.0 or wide != 1.0:
                old_top = (p["_lift"] if p.get("_mid") is None else p["_mid"]) + _height(p) * (
                    1 if p.get("_mid") is None else 0.5)
                if p.get("type") == "sphere":
                    p["r"] = float(p.get("r", 20)) * max(tall, wide)
                else:
                    if "h" in p:
                        p["h"] = float(p["h"]) * tall
                    for k in ("w", "depth"):
                        if k in p:
                            p[k] = float(p[k]) * wide
                    if p.get("type") == "lathe":
                        p["profile"] = [(r * wide, y * tall) for r, y in p["profile"]]
                        p.pop("w", None)
                        p.pop("h", None)
                new_top = (p["_lift"] if p.get("_mid") is None else p["_mid"]) + _height(p) * (
                    1 if p.get("_mid") is None else 0.5)
                delta = new_top - old_top
                if delta and p.get("_mid") is None:
                    for o in parts:  # things standing on it go up (or down) with it
                        if o is not p and o not in hits and (o.get("_lift") or 0) >= old_top - 1.0 and o.get("_mid") is None:
                            o["_lift"] = o["_lift"] + delta
            if lift_add:
                if p.get("_mid") is None:
                    p["_lift"] = p["_lift"] + lift_add
                else:
                    p["_mid"] = p["_mid"] + lift_add
    return parts


# ---------------------------------------------------------------- models the AI builds itself
# Anything that isn't a ready-made model (a drone, a guitar, a bike...) the AI can build from parts, in the same
# coordinates the ready-made ones use. Tin keeps each one, so asking for it again draws it without rebuilding.
_BUILD_TYPES = ("sphere", "cube", "box", "cylinder", "cone", "pyramid", "capsule", "torus", "lathe")


def _models_path():
    import os

    return os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), "NixBuddy", "models.json")


def load_custom(name):
    import json

    try:
        with open(_models_path(), encoding="utf-8") as f:
            return (json.load(f) or {}).get(str(name).lower().strip())
    except Exception:  # noqa: BLE001
        return None


def save_custom(name, build):
    import json
    import os

    name = str(name).lower().strip()
    if not name or not isinstance(build, list) or not build:
        return
    try:
        try:
            with open(_models_path(), encoding="utf-8") as f:
                lib = json.load(f) or {}
        except Exception:  # noqa: BLE001
            lib = {}
        lib[name] = build[:40]
        if len(lib) > 200:  # keep the newest 200
            lib = dict(list(lib.items())[-200:])
        os.makedirs(os.path.dirname(_models_path()), exist_ok=True)
        tmp = _models_path() + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(lib, f, ensure_ascii=False)
        os.replace(tmp, _models_path())
    except Exception:  # noqa: BLE001
        pass


def custom_parts(build, s, col):
    """build: [{part, type, w, h, depth, r, lift | mid, dx, dz, tilt, rot, color, material, pattern, profile}]."""
    out = []

    def num(p, k, d=0.0):
        try:
            return float(p.get(k, d) or 0)
        except (TypeError, ValueError):
            return d
    for p in build[:40]:
        if not isinstance(p, dict):
            continue
        t = str(p.get("type") or "box").lower().strip()
        if t not in _BUILD_TYPES:
            t = "box"
        name = str(p.get("part") or p.get("name") or t).strip()
        kw = {"pname": name, "color": col.get(name, p.get("color") or "#8A94A6"),
              "material": p.get("material") or "glossy", "rot": num(p, "rot"), "tilt": num(p, "tilt")}
        if p.get("pattern"):
            kw["pattern"] = p["pattern"]
        mid = num(p, "mid") * s if p.get("mid") not in (None, "") else None
        lift, dx, dz = num(p, "lift") * s, num(p, "dx") * s, num(p, "dz") * s
        if t == "lathe" and isinstance(p.get("profile"), list) and len(p["profile"]) >= 2:
            try:
                out.append(_lathe_part(lift, [(float(a), float(b)) for a, b in p["profile"]], s, dx, dz, **kw))
            except (TypeError, ValueError):
                pass
            continue
        for k in ("w", "h", "r", "depth", "tube"):
            if p.get(k) not in (None, ""):
                kw[k] = max(0.5, num(p, k)) * s
        if t == "sphere" and "r" not in kw:
            kw["r"] = kw.get("w", 40 * s) / 2
        out.append(_P(t, lift, dx, dz, mid=mid, **kw))
    return out


def expand_models(els):
    """'model' elements (a ready-made rocket, house, tree...) become their 3D parts, built on one spot.
    x, y = where the model stands on the board (its foot); size = 1 is normal; colours can be overridden."""
    out, n = [], 0
    for e in els:
        if e.get("type") != "model":
            out.append(e)
            continue
        name = str(e.get("name", "")).lower().strip()
        try:
            s = max(0.3, min(float(e.get("scale", e.get("size", 1)) or 1), 2.5))
        except (TypeError, ValueError):
            s = 1.0
        col = dict(e.get("colors") or {})
        if e.get("color"):
            col.setdefault("body", e["color"])
        build = e.get("build")
        if isinstance(build, list) and build:  # the AI built it: draw it, and keep it for next time
            parts = custom_parts(build, s, col)
            if parts and name and _prefab(name, 1.0, {}) is None:
                save_custom(name, build)
        else:
            parts = _prefab(name, s, col, {"floors": e.get("floors")})
            if not parts:
                saved = load_custom(name)  # built before
                parts = custom_parts(saved, s, col) if saved else None
        if not parts:
            # never draw nothing: an image AI makes a 3D-style picture of it instead
            if name:
                fx, fy = float(e.get("x", 500) or 500), float(e.get("y", 470) or 470)
                w, h = 420 * s, 380 * s
                out.append({"type": "picture", "prompt": f"a {name}, clean 3D render, plain light background",
                            "style": "3d", "x": max(10.0, min(990.0 - w, fx - w / 2)),
                            "y": max(50.0, min(590.0 - h, fy - h)), "w": w, "h": h})
                if e.get("label"):
                    out.append({"type": "text", "x": fx, "y": min(585.0, fy + 20), "text": str(e["label"]),
                                "size": "normal", "color": e.get("label_color", "black"), "_center": True})
            continue
        if not e.get("tap") and name in ("lamp", "pcb", "circuit board", "circuit", "arduino", "electronics",
                                          "motherboard", "bulb", "light bulb", "lightbulb", "led"):
            e = dict(e, tap="light")  # tap a lamp or a circuit board: it lights up
        if not e.get("tap") and name in ("switch", "light switch", "toggle switch"):
            e = dict(e, tap="power")  # a switch turns the whole circuit on / off
        parts = apply_edits(parts, e.get("edits") or e.get("edit") or [])
        n += 1
        gid = f"_m{n}"
        fx, fy = float(e.get("x", 500) or 500), float(e.get("y", 470) or 470)
        try:
            turn = float(e.get("rot", TURN.get(name, 0)) or 0)
        except (TypeError, ValueError):
            turn = 0.0
        ca, sa = math.cos(math.radians(turn)), math.sin(math.radians(turn))
        top = 0.0
        for p in parts:
            q = {k: v for k, v in p.items() if not k.startswith("_")}
            h = _height(q)
            lift = p["_lift"] if p.get("_mid") is None else p["_mid"] - h / 2
            dx, dz = p["_dx"] * ca + p["_dz"] * sa, -p["_dx"] * sa + p["_dz"] * ca  # turn the whole model
            if turn and q.get("type") != "sphere":
                q["rot"] = float(q.get("rot", 28 if q.get("type") in ("cube", "box", "pyramid") else 0)) + turn
            q.update(group=gid, lift=lift, dz=dz, x=fx + dx, y=fy - (h / 2 + lift) * CP)
            for key in ("part", "ask", "tap", "tap_from", "tap_to"):  # the whole model is one clickable thing
                if e.get(key) not in (None, ""):
                    q[key] = e[key]
            q["_model"] = e.get("label") or name
            pn = str(p.get("pname") or "").strip()
            q.pop("pname", None)
            q["part"] = pn if pn and pn not in ("body",) else str(e.get("part") or e.get("label") or name)
            if e.get("tap") and not e.get("tap_from") and name in ("tank", "army tank") and q.get("type") == "capsule" \
                    and abs(p["_dx"]) > 1:  # the tank's barrel: shells come out of its tip
                L = 60 * s
                mx, my = fx + dx + L * ca, fy - (h / 2 + lift) * CP + L * sa * SP
                q["tap_from"] = [mx, my]
                if not e.get("tap_to"):  # the shell flies the way the barrel points, and lands on the board
                    q["tap_to"] = [max(70.0, min(900.0, mx + 330 * ca)), max(90.0, min(540.0, my + 330 * sa * SP))]
            top = max(top, lift + h)
            out.append(q)
        if str(e.get("tap") or "").lower() in ("light", "toggle", "switch", "glow", "on", "power"):
            pts = [[q["x"], q["y"] - float(q.get("dz") or 0) * SP] for q in out if q.get("group") == gid and
                   str(q.get("part") or "").lower() in ("bulb", "lights", "leds", "led", "flame", "window", "lamp")
                   and q.get("type") in ("sphere", "box", "cylinder", "cone", "lathe")]
            sph = [i for i, q in enumerate([q for q in out if q.get("group") == gid and
                   str(q.get("part") or "").lower() in ("bulb", "lights", "leds", "led", "flame", "window", "lamp")
                   and q.get("type") in ("sphere", "box", "cylinder", "cone", "lathe")]) if q.get("type") == "sphere"]
            if not pts:
                pts = [[q["x"], q["y"]] for q in out if q.get("group") == gid][:1]
            cols = [str(q.get("color") or "#FFE9A8") for q in out if q.get("group") == gid and
                    str(q.get("part") or "").lower() in ("bulb", "lights", "leds", "led", "flame", "window", "lamp")
                    and q.get("type") in ("sphere", "box", "cylinder", "cone", "lathe")]
            pts = [p_ + [cols[i] if i < len(cols) else "#FFE9A8"] for i, p_ in enumerate(pts)]
            if sph and len(sph) < len(pts):  # LEDs / bulbs: glow at the round lens, once each
                pts = [pts[i] for i in sph if i < len(pts)]
            pts = pts[:8]
            kind = "lamp" if name == "lamp" else "bulb" if name in ("bulb", "light bulb", "lightbulb") else \
                ("small" if len(pts) > 1 or name in ("led", "switch", "light switch", "toggle switch") else "bulb")
            for q in out:
                if q.get("group") == gid:
                    q["glow_at"] = pts
                    q["glow_kind"] = kind
        bq = next((q for q in out if q.get("group") == gid and q.get("tap_from")), None)
        muzzle = bq.get("tap_from") if bq else None
        if bq:  # tapping any part of the tank fires from the barrel
            for q in out:
                if q.get("group") == gid:
                    q["tap_from"] = muzzle
                    if bq.get("tap_to"):
                        q["tap_to"] = bq["tap_to"]
        if e.get("label"):
            lab = {"type": "text", "x": fx, "y": fy + 34, "text": str(e["label"]), "size": "normal",
                   "color": e.get("label_color", "black"), "_center": True, "_mlabel": True}
            for key in ("tap", "ask"):
                if e.get(key):
                    lab[key] = e[key]
            if muzzle:
                lab["tap_from"] = muzzle
                if bq.get("tap_to"):
                    lab["tap_to"] = bq["tap_to"]
            out.append(lab)
    return out


def _fit_stack(st, top=64, bottom=575):
    base = st[0]
    floor_y = float(base.get("y", 300)) + (_height(base) / 2) * CP
    total = sum(_height(p) for p in st)
    if total * CP > bottom - top:  # taller than the board: shrink every part
        f = (bottom - top) / (total * CP)
        for p in st:
            for k in _SIZE_KEYS:
                if isinstance(p.get(k), (int, float)):
                    p[k] = p[k] * f
        total *= f
    floor_y = min(max(floor_y, top + total * CP), bottom)
    lift = 0.0
    for i, p in enumerate(st):
        h = _height(p)
        if i:
            p["lift"] = lift
        p["y"] = floor_y - (h / 2 + lift) * CP
        lift += h


def auto_stack(els):
    """Objects drawn straight above another one (same x, higher on the board) are stacked on top of it,
    instead of being pushed further back - "put 3 cubes on top of each other" just works."""
    free = [e for e in els if e.get("type") in SCENE_TYPES and not e.get("group") and not e.get("lift")]
    if len(free) < 2:
        return els
    free.sort(key=lambda e: -float(e.get("y", 300)))   # nearest / lowest on the board first
    stacks = []                                            # [base, top_part]
    n = 0
    for e in free:
        hw, hh = screen_half(e)
        x, y = float(e.get("x", 500)), float(e.get("y", 300))
        best = None
        for st in stacks:
            top = st[-1]
            thw, thh = screen_half(top)
            tx, ty = float(top.get("x", 500)), float(top.get("y", 300))
            if abs(tx - x) < 0.6 * max(hw, thw) and ty - y > 0.25 * (hh + thh) and ty - y < 2.2 * (hh + thh) + 60:
                best = st
                break
        if best is None:
            stacks.append([e])
            continue
        base, top = best[0], best[-1]
        if not base.get("group"):
            n += 1
            base["group"] = f"_s{n}"
        floor_y = float(base.get("y", 300)) + (_height(base) / 2) * CP
        lift = float(top.get("lift", 0) or 0) + _height(top)
        e["group"], e["lift"], e["x"] = base["group"], lift, base.get("x", x)
        e["y"] = floor_y - (_height(e) / 2 + lift) * CP
        e["_stacked"] = True
        best.append(e)
    for st in stacks:  # a tall stack is moved down (and shrunk if it must) so it stays on the board
        if len(st) > 1:
            _fit_stack(st)
    # parts of one stack must come base first (the base decides where the stack stands)
    order = {id(p): i for st in stacks for i, p in enumerate(st)}
    scene = sorted([e for e in els if id(e) in order], key=lambda e: order[id(e)])
    it = iter(scene)
    return [next(it) if id(e) in order else e for e in els]
