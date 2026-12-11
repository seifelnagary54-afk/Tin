"""Tin's extra looks: Blob (a squishy jelly), Robot (a small bot with a screen face) and Ghost (a floaty ghost).

Same idea as sprite.py: drawn at 4x in simple shapes, shrunk smooth, flattened onto KEY (see-through), and the
caller caches every frame by its parameters - so each pose is drawn once and moving costs nothing.

params = (kind, mode, color, face, level, phase, squash, tilt, marker)
  kind   : "blob" | "robot" | "ghost"
  mode   : idle / listen / think / act / wait / error / talk
  color  : RGB mood colour (blue when calm)
  face   : the expression (same names as sprite.py)
  level  : 0..4 voice / flicker step
  phase  : 0..PHASES-1 the body's own little loop (wobble, wavy tail, antenna sway)
  squash : -2..2  squashed (+) / stretched (-)  - jumping, landing, hopping along
  tilt   : -2..2  leaning into the way it's moving
  marker : 1 = a small pointer notch (when pointing at something)
"""
import math

from PIL import Image

import sprite
from sprite import KEY, PILL_BG, SS, WHITE, _eye, _mix, _Pen

KINDS = ("blob", "robot", "ghost")
PHASES = 12
NAMES = {"blob": "Blob - a squishy jelly", "robot": "Mini robot - screen face and antenna",
         "ghost": "Ghost - floaty with a wavy tail"}

DARK_EYE = (22, 28, 52)


def _dark_face(pen, face, cx, ey, col, level, s=1.0):
    """Dark eyes for the pale ghost (white eyes would vanish on it)."""
    e = DARK_EYE
    lx, rx = cx - 11 * s, cx + 11 * s
    w, h = 9 * s, 14 * s
    if face == "blink" or face == "sleepy":
        _eye(pen, lx, ey + 2, w + 2, 3, e)
        _eye(pen, rx, ey + 2, w + 2, 3, e)
    elif face in ("happy", "wink"):
        pen.earc(lx, ey + 3, 5.5 * s, 5 * s, 200, 340, e, 3.4)
        if face == "wink":
            _eye(pen, rx, ey, w, h, e)
        else:
            pen.earc(rx, ey + 3, 5.5 * s, 5 * s, 200, 340, e, 3.4)
    elif face == "surprised":
        pen.circle(lx, ey, 6 * s, fill=e)
        pen.circle(rx, ey, 6 * s, fill=e)
        pen.circle(cx, ey + 14 * s, 3.4 * s, fill=e)
    elif face in ("look_l", "look_r"):
        dx = (-4 if face == "look_l" else 4) * s
        _eye(pen, lx + dx, ey, w, h, e)
        _eye(pen, rx + dx, ey, w, h, e)
    elif face in ("sad", "error"):
        pen.line(lx - 4, ey + 2, lx + 4, ey - 2, e, 3.4)
        pen.line(rx - 4, ey - 2, rx + 4, ey + 2, e, 3.4)
        pen.earc(cx, ey + 16 * s, 6 * s, 4 * s, 200, 340, e, 3)
    elif face == "think":
        _eye(pen, lx + 3, ey - 3, w, h - 2, e)
        _eye(pen, rx + 3, ey - 3, w, h - 2, e)
    elif face == "act":
        _eye(pen, lx, ey, w + 2, h * 0.55, e)
        _eye(pen, rx, ey, w + 2, h * 0.55, e)
    else:
        _eye(pen, lx, ey, w, h + (2 if face == "listen" else 0), e)
        _eye(pen, rx, ey, w, h + (2 if face == "listen" else 0), e)
    if face == "talk":
        oh = (2.5, 4.5, 6, 3.5, 5)[level % 5]
        _eye(pen, cx, ey + 15 * s, 8 * s, oh, e)


def _light_face(pen, face, cx, ey, col, level, s=1.0):
    """White eyes on a blue body (like the app icon) - sprite.py's disc face, moved to cx, ey."""
    off = Image.new("RGBA", (100 * SS, 100 * SS), (0, 0, 0, 0))
    p2 = _Pen(off)
    sprite._face(p2, face, col, level, 0)
    if s != 1.0:
        n = int(off.width * s)
        off = off.resize((n, n), Image.BICUBIC)
    return off, (int((cx - 50 * s) * SS), int((ey - 47 * s) * SS))


def _blob(img, pen, mode, col, face, level, phase, squash):
    a = phase / PHASES * 2 * math.pi
    sq = squash * 0.09
    rx = 37 * (1 + sq) + 1.2 * math.sin(a)
    ry = 30 * (1 - sq) + 1.2 * math.cos(a)
    base = 90
    cy = base - ry
    dark = _mix(col, (0, 0, 40), 0.25)
    pen.d.ellipse([(50 - rx) * SS, (cy - ry) * SS, (50 + rx) * SS, (base) * SS], fill=dark)
    pen.d.ellipse([(50 - rx + 2.5) * SS, (cy - ry + 1) * SS, (50 + rx - 2.5) * SS, (base - 3) * SS], fill=col)
    # a little droplet on top that sways
    tx = 50 + 3 * math.sin(a)
    pen.circle(tx, cy - ry + 2, 6.5, fill=col)
    # shine
    pen.d.ellipse([(50 - rx * 0.62) * SS, (cy - ry * 0.72) * SS, (50 - rx * 0.22) * SS, (cy - ry * 0.38) * SS],
                  fill=_mix(col, WHITE, 0.55))
    layer, at = _light_face(pen, face, 50, cy + 2 - squash * 1.5, col, level, 0.9)
    _paste(img, layer, at)


def _paste(img, layer, at):
    x, y = at
    crop = layer.crop((max(0, -x), max(0, -y), layer.width, layer.height))
    img.alpha_composite(crop, (max(0, x), max(0, y)))


def _robot(img, pen, mode, col, face, level, phase, squash):
    a = phase / PHASES * 2 * math.pi
    metal, metal_d = (214, 220, 232), (150, 158, 176)
    sway = 4 * math.sin(a)
    # antenna
    pen.line(50, 22, 50 + sway, 9, metal_d, 2.6)
    tip = col if mode not in ("think", "act") or phase % 2 == 0 else _mix(col, WHITE, 0.6)
    pen.circle(50 + sway, 8, 4.6, fill=tip)
    # ear bolts
    pen.rect(7, 40, 15, 58, metal_d, r=3)
    pen.rect(85, 40, 93, 58, metal_d, r=3)
    # head
    pen.rect(12, 20, 88, 80, col, r=16)                 # mood-coloured rim
    pen.rect(15, 23, 85, 77, metal, r=14)
    pen.rect(15, 23, 85, 32, _mix(metal, WHITE, 0.5), r=10)  # top shine
    # screen with the usual eyes
    pen.rect(21, 30, 79, 72, PILL_BG, r=11)
    face_img = Image.new("RGBA", img.size, (0, 0, 0, 0))
    fp = _Pen(face_img)
    sprite._pill_face(fp, face or "neutral", col, level)
    # the pill face is laid out for 0-100 x 27-73: squeeze it into the screen
    box = face_img.crop((10 * SS, 27 * SS, 90 * SS, 73 * SS)).resize((int(56 * SS), int(40 * SS)), Image.LANCZOS)
    img.alpha_composite(box, (int(22 * SS), int(31 * SS)))
    if mode == "talk":
        h = (2, 4, 6, 3, 5)[level % 5]
        pen.rect(43, 68 - h / 2, 57, 68 + h / 2, col, r=1.5)
    # little feet / jets
    pen.rect(30, 81, 42, 87, metal_d, r=3)
    pen.rect(58, 81, 70, 87, metal_d, r=3)
    if mode in ("act", "think") or squash < 0:
        f = 4 + 3 * (phase % 2)
        pen.poly([(32, 87), (40, 87), (36, 87 + f)], (255, 170, 60))
        pen.poly([(60, 87), (68, 87), (64, 87 + f)], (255, 170, 60))


def _ghost(img, pen, mode, col, face, level, phase, squash):
    a = phase / PHASES * 2 * math.pi
    body = _mix(col, WHITE, 0.72)
    rim = _mix(col, WHITE, 0.25)
    top, r = 42, 31
    bottom = 82 - squash * 2
    pts = []
    for i in range(0, 181, 12):  # head (half circle)
        t = math.radians(180 + i)
        pts.append((50 + r * math.cos(t), top + r * math.sin(t)))
    pts.append((50 + r, bottom - 6))
    n = 4  # wavy tail, moving with phase
    for i in range(n * 4 + 1):
        x = 50 + r - (2 * r) * i / (n * 4)
        y = bottom + 5 * math.sin(i / 4 * 2 * math.pi + a)
        pts.append((x, y))
    pts.append((50 - r, bottom - 6))
    outline = [(x + (1.6 if x > 50 else -1.6), y + 1.2) for x, y in pts]
    pen.poly(outline, rim)
    pen.poly(pts, body)
    pen.d.ellipse([(50 - r * 0.7) * SS, (top - r * 0.75) * SS, (50 - r * 0.25) * SS, (top - r * 0.35) * SS],
                  fill=_mix(body, WHITE, 0.6))
    # little arms
    wave = 3 * math.sin(a * 2)
    pen.d.ellipse([(16) * SS, (56 + wave) * SS, (26) * SS, (66 + wave) * SS], fill=body)
    pen.d.ellipse([(74) * SS, (56 - wave) * SS, (84) * SS, (66 - wave) * SS], fill=body)
    # cheeks
    blush = _mix(col, (255, 140, 170), 0.6)
    pen.circle(33, 54, 3.2, fill=_mix(body, blush, 0.5))
    pen.circle(67, 54, 3.2, fill=_mix(body, blush, 0.5))
    _dark_face(pen, face or "neutral", 50, 44, col, level)


def draw_rgba(params, px):
    kind, mode, color, face, level, phase, squash, tilt, marker = params
    img = Image.new("RGBA", (100 * SS, 100 * SS), (0, 0, 0, 0))
    pen = _Pen(img)
    face = face or ("listen" if mode == "listen" else "think" if mode == "think" else "neutral")
    {"blob": _blob, "robot": _robot, "ghost": _ghost}.get(kind, _blob)(img, pen, mode, color, face, level, phase,
                                                                         squash)
    if kind != "blob" and squash:  # stretch / squash the whole body (the blob does it itself)
        w, h = img.size
        nh = int(h * (1 - squash * 0.07))
        nw = int(w * (1 + squash * 0.05))
        st = img.resize((nw, nh), Image.BICUBIC)
        img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        img.alpha_composite(st.crop((max(0, (nw - w) // 2), 0, max(0, (nw - w) // 2) + min(w, nw), nh)),
                            (max(0, (w - nw) // 2), h - nh))
    if marker:
        pen = _Pen(img)
        pen.poly([(4, 16), (17, 22), (11, 30)], color)
    if tilt:
        img = img.rotate(-tilt * 7, resample=Image.BICUBIC, center=(img.width / 2, img.height * 0.8))
    return img.resize((px, px), Image.LANCZOS)


def draw(params, px):
    """On-screen frame: flattened onto KEY like sprite.draw (soft edges blend into a body colour)."""
    small = draw_rgba(params, px)
    alpha = small.getchannel("A")
    kind, color = params[0], params[2]
    edge = {"ghost": _mix(color, WHITE, 0.25), "robot": color}.get(kind, _mix(color, (0, 0, 40), 0.25))
    solid = Image.new("RGB", small.size, edge)
    solid.paste(small, (0, 0), alpha)
    out = Image.new("RGB", small.size, KEY)
    out.paste(solid, (0, 0), alpha.point(lambda v: 255 if v >= 100 else 0))
    return out
