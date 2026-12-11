"""Draws Tin: two expressive white eyes in a small dark pill whose outline shows the mood.
(The old blue disc is kept for the app icon.)

Frames are drawn at 4x and shrunk (smooth edges). The caller caches frames by
their parameter tuple, so each pose is drawn only once.

params = (mode, color, spin, pulse, level, scale, marker, face)
  mode   : "idle" | "listen" | "think" | "act" | "wait" | "error" | "talk"
  color  : RGB tuple of the glow colour
  spin   : 0..SPIN_STEPS-1   ring rotation step
  pulse  : 0..PULSE_STEPS-1  core breathing step
  level  : 0..4  extra animation step (voice bars, flicker)
  scale  : e.g. 1.0 / 1.1   pop when an answer arrives
  marker : 0 or 1  pointer notch toward the top-left (when pointing)
  face   : "" for the plain glowing core, or an expression drawn in simple lines:
           neutral, blink, listen, think, wait, act, happy, talk, error
"""
import math

from PIL import Image, ImageDraw

SS = 4
W = H = 100  # design units
SPIN_STEPS = 72
PULSE_STEPS = 8

BACK = (15, 15, 17)  # the dark disc behind the rings
EDGE = (44, 46, 52)
KEY = (15, 15, 18)  # transparent colour, one step from the disc colour so edges blend
OUTLINE = BACK

COLORS = {  # Tin's moods: the whole disc takes this colour
    "idle": (59, 118, 255),      # calm blue (the app icon)
    "listen": (30, 160, 255),    # sky blue - all ears
    "think": (124, 77, 255),     # purple - thinking
    "act": (16, 170, 120),       # green - doing it
    "wait": (240, 160, 30),      # amber - needs your OK
    "error": (229, 72, 77),      # red - something went wrong
    "talk": (59, 118, 255),
    "done": (236, 72, 153),      # pink - happy, finished
    "surprised": (255, 128, 40), # orange - oh!
    "sleepy": (52, 70, 150),     # dim navy - nothing to do for a while
}


def _mix(a, b, t):
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


class _Pen:
    def __init__(self, img):
        self.d = ImageDraw.Draw(img)

    @staticmethod
    def p(x, y):
        return (x * SS, y * SS)

    def circle(self, cx, cy, r, fill=None):
        self.d.ellipse([(cx - r) * SS, (cy - r) * SS, (cx + r) * SS, (cy + r) * SS], fill=fill)

    def arc(self, cx, cy, r, start, end, fill, width):
        box = [(cx - r) * SS, (cy - r) * SS, (cx + r) * SS, (cy + r) * SS]
        self.d.arc(box, start, end, fill=fill, width=max(1, int(width * SS)))

    def earc(self, cx, cy, rx, ry, start, end, fill, width):
        box = [(cx - rx) * SS, (cy - ry) * SS, (cx + rx) * SS, (cy + ry) * SS]
        self.d.arc(box, start, end, fill=fill, width=max(1, int(width * SS)))

    def line(self, x0, y0, x1, y1, fill, width):
        self.d.line([self.p(x0, y0), self.p(x1, y1)], fill=fill, width=max(1, int(width * SS)))

    def rect(self, x0, y0, x1, y1, fill, r=0):
        self.d.rounded_rectangle([x0 * SS, y0 * SS, x1 * SS, y1 * SS], radius=r * SS, fill=fill)

    def poly(self, pts, fill):
        self.d.polygon([self.p(x, y) for x, y in pts], fill=fill)


WHITE = (255, 255, 255)
TOP = (78, 140, 255)    # same blues as the app icon
BOT = (31, 82, 230)


def _eye(pen, x, y, w, h, col):
    """A soft rounded eye (a pill), centred on x, y."""
    pen.rect(x - w / 2, y - h / 2, x + w / 2, y + h / 2, col, r=min(w, h) / 2)


def _face(pen, face, color, level, pulse):
    """Two calm eyes (and a small mouth only while talking). Nothing else."""
    cx, ey = 50, 47
    lx, rx = 38, 62
    eye = WHITE
    soft = _mix(color, WHITE, 0.6)
    if face == "surprised":  # round eyes, little "o"
        pen.circle(lx, ey - 1, 6.5, fill=eye)
        pen.circle(rx, ey - 1, 6.5, fill=eye)
        pen.circle(cx, 66, 4.2, fill=_mix(color, WHITE, 0.85))
        return
    if face == "sleepy":  # heavy eyelids
        _eye(pen, lx, ey + 3, 11, 3.4, soft)
        _eye(pen, rx, ey + 3, 11, 3.4, soft)
        return
    if face in ("look_l", "look_r"):  # glancing around
        dx = -5 if face == "look_l" else 5
        _eye(pen, lx + dx, ey, 9.5, 17, eye)
        _eye(pen, rx + dx, ey, 9.5, 17, eye)
        return
    if face == "wink":
        _eye(pen, lx, ey, 9.5, 17, eye)
        pen.earc(rx, ey + 4, 6, 5, 200, 340, eye, 4)
        return
    if face == "sad":  # eyes tilted down at the sides
        pen.line(lx - 5, ey + 2, lx + 5, ey - 2, eye, 4)
        pen.line(rx - 5, ey - 2, rx + 5, ey + 2, eye, 4)
        pen.earc(cx, 72, 8, 5, 200, 340, _mix(color, WHITE, 0.85), 3)
        return
    if face == "blink":
        _eye(pen, lx, ey + 1, 11, 3.2, soft)
        _eye(pen, rx, ey + 1, 11, 3.2, soft)
    elif face == "happy":
        pen.earc(lx, ey + 4, 6.5, 6, 200, 340, eye, 4)
        pen.earc(rx, ey + 4, 6.5, 6, 200, 340, eye, 4)
    elif face == "think":  # glancing up and to the side
        _eye(pen, lx + 3, ey - 3, 9, 15, eye)
        _eye(pen, rx + 3, ey - 3, 9, 15, eye)
    elif face == "act":  # focused
        _eye(pen, lx, ey, 11, 8, eye)
        _eye(pen, rx, ey, 11, 8, eye)
    elif face == "wait":  # a little unsure: one eye smaller
        _eye(pen, lx, ey, 9, 17, eye)
        _eye(pen, rx, ey + 1, 9, 12, eye)
    elif face == "error":
        pen.line(lx - 5, ey - 2.5, lx + 5, ey + 2.5, eye, 4)
        pen.line(rx - 5, ey + 2.5, rx + 5, ey - 2.5, eye, 4)
    else:  # neutral, listen, talk
        h = 19 if face == "listen" else 17
        _eye(pen, lx, ey, 9.5, h, eye)
        _eye(pen, rx, ey, 9.5, h, eye)
    if face == "talk":
        oh = (3, 5.5, 7.5, 4.5, 6.5)[level % 5]
        _eye(pen, cx, 66, 11, oh, _mix(color, WHITE, 0.85))


def _ring(pen, mode, color, a, breathe, level):
    """A thin white ring while Tin is busy (the disc's colour already shows the mood)."""
    cx = cy = 50
    white = (255, 255, 255)
    faint = _mix(color, white, 0.35)
    if mode == "think":  # a short arc running round
        pen.arc(cx, cy, 44, 0, 360, faint, 2.0)
        pen.arc(cx, cy, 44, a * 2, a * 2 + 100, white, 3.4)
    elif mode in ("listen", "talk"):  # breathes with the voice
        pen.arc(cx, cy, 44, 0, 360, _mix(faint, white, breathe), 2.2 + 1.4 * breathe)
    elif mode == "error":
        pen.arc(cx, cy, 44, 0, 360, white if level % 2 == 0 else faint, 3.0)
    elif mode in ("act", "wait"):
        pen.arc(cx, cy, 44, 0, 360, _mix(faint, white, 0.6), 2.6)


_DISC = {}


def _disc(color=None):
    """The disc in the mood colour: lighter at the top, deeper at the bottom (cached per colour)."""
    key = tuple(color) if color else None
    if key not in _DISC:
        top = _mix(color, WHITE, 0.22) if color else TOP
        bot = _mix(color, (0, 0, 30), 0.18) if color else BOT
        g = Image.new("RGB", (1, H * SS))
        for y in range(H * SS):
            t = min(1.0, max(0.0, (y - 3 * SS) / (94 * SS)))
            g.putpixel((0, y), _mix(top, bot, t))
        if len(_DISC) > 40:
            _DISC.clear()
        _DISC[key] = g.resize((W * SS, H * SS)).convert("RGBA")
    return _DISC[key]


_MASK = {}


def _disc_mask():
    if "mask" not in _MASK:
        m = Image.new("L", (W * SS, H * SS), 0)
        ImageDraw.Draw(m).ellipse([3 * SS, 3 * SS, 97 * SS, 97 * SS], fill=255)
        _MASK["mask"] = m
    return _MASK["mask"]


# ---------------- the companion: "just eyes" - two expressive eyes in a small dark pill ----------------
PILL = (6, 27, 94, 73)           # x0, y0, x1, y1 in design units
PILL_BG = (16, 20, 34)
LX, RX, EY = 37, 63, 50


def _pill_face(pen, face, color, level):
    """Only eyes - every feeling is in their shape."""
    e = WHITE
    soft = _mix(color, WHITE, 0.55)
    if face == "surprised":
        pen.circle(LX, EY, 8.5, fill=e)
        pen.circle(RX, EY, 8.5, fill=e)
    elif face == "sleepy":
        _eye(pen, LX, EY + 3, 13, 3.6, soft)
        _eye(pen, RX, EY + 3, 13, 3.6, soft)
    elif face in ("look_l", "look_r"):
        dx = -10 if face == "look_l" else 10
        _eye(pen, LX + dx, EY, 11.5, 21, e)
        _eye(pen, RX + dx, EY, 11.5, 21, e)
    elif face == "wink":
        _eye(pen, LX, EY, 11.5, 22, e)
        pen.earc(RX, EY + 5, 7, 6, 200, 340, e, 4.2)
    elif face == "sad":  # eyes with drooping lids
        _eye(pen, LX, EY + 2, 11.5, 17, e)
        _eye(pen, RX, EY + 2, 11.5, 17, e)
        pen.poly([(LX - 8, EY - 4), (LX + 8, EY - 11), (LX + 8, EY - 16), (LX - 8, EY - 16)], PILL_BG)
        pen.poly([(RX - 8, EY - 11), (RX + 8, EY - 4), (RX + 8, EY - 16), (RX - 8, EY - 16)], PILL_BG)
    elif face == "blink":
        _eye(pen, LX, EY + 1, 13, 3.4, soft)
        _eye(pen, RX, EY + 1, 13, 3.4, soft)
    elif face == "happy":
        pen.earc(LX, EY + 5, 7.5, 7, 200, 340, e, 4.4)
        pen.earc(RX, EY + 5, 7.5, 7, 200, 340, e, 4.4)
    elif face == "think":  # looking up and to the side, a little squint
        _eye(pen, LX + 5, EY - 4, 11.5, 15, e)
        _eye(pen, RX + 5, EY - 4, 11.5, 15, e)
    elif face == "act":  # focused
        _eye(pen, LX, EY, 13, 8.5, e)
        _eye(pen, RX, EY, 13, 8.5, e)
    elif face == "wait":  # unsure: one eye smaller
        _eye(pen, LX, EY, 11.5, 22, e)
        _eye(pen, RX, EY + 2, 11.5, 13, e)
    elif face == "error":  # > <
        pen.line(LX - 5, EY - 5, LX + 4, EY, e, 4)
        pen.line(LX + 4, EY, LX - 5, EY + 5, e, 4)
        pen.line(RX + 5, EY - 5, RX - 4, EY, e, 4)
        pen.line(RX - 4, EY, RX + 5, EY + 5, e, 4)
    elif face == "talk":  # the eyes bounce gently with the voice
        h = (21, 17, 23, 19, 22)[level % 5]
        _eye(pen, LX, EY, 11.5, h, e)
        _eye(pen, RX, EY, 11.5, h, e)
    else:  # neutral, listen
        h = 24 if face == "listen" else 22
        _eye(pen, LX, EY, 11.5, h, e)
        _eye(pen, RX, EY, 11.5, h, e)


def draw_rgba(params, px):
    """Tin on screen: a small dark pill with two white eyes; the outline takes the mood colour."""
    mode, color, spin, pulse, level, scale, marker, face = params
    img = Image.new("RGBA", (W * SS, H * SS), (0, 0, 0, 0))
    pen = _Pen(img)
    x0, y0, x1, y1 = PILL
    r = (y1 - y0) / 2
    breathe = 0.5 + 0.5 * math.sin(pulse / PULSE_STEPS * 2 * math.pi)
    edge = _mix(color, WHITE, 0.15 + 0.25 * breathe) if mode in ("listen", "talk") else color
    ow = 3.2 if mode in ("act", "wait", "error", "listen") else 2.6
    pen.rect(x0, y0, x1, y1, edge, r=r)                                    # mood-coloured outline
    pen.rect(x0 + ow, y0 + ow, x1 - ow, y1 - ow, PILL_BG, r=r - ow)        # dark glass
    pen.rect(x0 + r * 0.6, y0 + ow + 1.6, x1 - r * 0.6, y0 + ow + 3.2, _mix(PILL_BG, WHITE, 0.10), r=0.8)  # sheen
    if mode == "think":  # a small light running around the outline
        t = (spin % SPIN_STEPS) / SPIN_STEPS
        per = 2 * (x1 - x0 - 2 * r) + 2 * math.pi * r
        d = t * per
        straight = x1 - x0 - 2 * r
        if d < straight:
            px_, py_ = x0 + r + d, y0 + ow / 2
        elif d < straight + math.pi * r:
            a = (d - straight) / r - math.pi / 2
            px_, py_ = x1 - r + (r - ow / 2) * math.cos(a), y0 + r + (r - ow / 2) * math.sin(a)
        elif d < 2 * straight + math.pi * r:
            px_, py_ = x1 - r - (d - straight - math.pi * r), y1 - ow / 2
        else:
            a = (d - 2 * straight - math.pi * r) / r + math.pi / 2
            px_, py_ = x0 + r + (r - ow / 2) * math.cos(a), y0 + r + (r - ow / 2) * math.sin(a)
        pen.circle(px_, py_, 3.4, fill=WHITE)
    _pill_face(pen, face or ("listen" if mode == "listen" else "think" if mode == "think" else "neutral"),
               color, level)
    if mode == "listen":  # sound bars under the pill
        hs = [(2, 4, 6, 4, 2), (3, 6, 4, 6, 3), (2, 5, 7, 3, 2), (4, 3, 6, 5, 3), (3, 6, 5, 4, 2)][level % 5]
        for i, hgt in enumerate(hs):
            bx = 50 + (i - 2) * 7
            pen.rect(bx - 2, 86 - hgt, bx + 2, 86 + hgt, color, r=2)
    if marker:  # pointer notch toward the top-left
        pen.poly([(4, 16), (17, 22), (11, 30)], color)
    if scale != 1:
        n = int(img.width * scale)
        big = img.resize((n, n), Image.BICUBIC)
        off = (img.width - n) // 2
        if off >= 0:
            canvas = Image.new("RGBA", img.size, (0, 0, 0, 0))
            canvas.alpha_composite(big, (off, off))
        else:
            canvas = big.crop((-off, -off, -off + img.width, -off + img.width))
        img = canvas
    return img.resize((px, px), Image.LANCZOS)


def _disc_rgba(params, px):
    """The old blue disc - still used for the app icon (taskbar, tray)."""
    mode, color, spin, pulse, level, scale, marker, face = params
    img = Image.new("RGBA", (W * SS, H * SS), (0, 0, 0, 0))
    pen = _Pen(img)
    cx = cy = 50
    a = spin * (360 / SPIN_STEPS)
    breathe = 0.5 + 0.5 * math.sin(pulse / PULSE_STEPS * 2 * math.pi)

    # the blue disc: light at the top, deep at the bottom, like the app icon
    img.paste(_disc(color), (0, 0), _disc_mask())
    pen = _Pen(img)
    _ring(pen, mode, color, a, breathe, level)

    if face:
        _face(pen, face, color, level, pulse)
    elif mode == "listen":  # three soft bars
        hs = [(6, 11, 7), (9, 6, 12), (5, 12, 8), (11, 7, 6), (7, 10, 11)][level % 5]
        for i, h in enumerate(hs):
            x = cx - 9 + i * 9
            pen.rect(x - 2.6, cy - h, x + 2.6, cy + h, WHITE, r=2.6)
    else:  # two small eyes, even when closed
        h = 13 if mode != "think" else 11
        _eye(pen, 40, 50, 9, h, WHITE)
        _eye(pen, 60, 50, 9, h, WHITE)

    if marker:  # pointer notch toward the top-left
        pen.poly([(7, 7), (21, 12), (12, 21)], _mix(color, (0, 0, 30), 0.2))

    if scale != 1:
        n = int(img.width * scale)
        big = img.resize((n, n), Image.BICUBIC)
        off = (img.width - n) // 2
        if off >= 0:
            canvas = Image.new("RGBA", img.size, (0, 0, 0, 0))
            canvas.alpha_composite(big, (off, off))
        else:
            canvas = big.crop((-off, -off, -off + img.width, -off + img.width))
        img = canvas

    return img.resize((px, px), Image.LANCZOS)


def draw(params, px):
    """On-screen frame: RGB flattened onto KEY (the see-through colour)."""
    small = draw_rgba(params, px)
    alpha = small.getchannel("A")
    solid = Image.new("RGB", small.size, params[1])  # soft edges blend into the mood-coloured outline
    solid.paste(small, (0, 0), alpha)
    out = Image.new("RGB", small.size, KEY)
    out.paste(solid, (0, 0), alpha.point(lambda v: 255 if v >= 100 else 0))
    return out


def still(mode="idle", spin=3, pulse=2, face=""):
    return (mode, COLORS[mode], spin, pulse, 0, 1.0, 0, face)


def tile_icon(size=256):
    """The app icon: a dark rounded tile with Tin's eyes pill (blue outline, dark glass, white eyes) - the same
    look as Tin on screen. Small sizes get a bolder outline and bigger eyes so they stay readable."""
    S = 1024
    small = size <= 32
    t = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    g = Image.new("RGB", (1, S))
    top, bot = (22, 28, 48), (10, 13, 24)
    for y in range(S):
        k = y / S
        g.putpixel((0, y), tuple(int(top[i] * (1 - k) + bot[i] * k) for i in range(3)))
    m = Image.new("L", (S, S), 0)
    ImageDraw.Draw(m).rounded_rectangle((0, 0, S - 1, S - 1), radius=int(S * 0.23), fill=255)
    t.paste(g.resize((S, S)), (0, 0), m)
    d = ImageDraw.Draw(t)
    w = S * (0.84 if small else 0.78)
    h = w * (0.56 if small else 0.52)
    x0, y0 = (S - w) / 2, (S - h) / 2
    r, ow = h / 2, S * (0.06 if small else 0.035)
    d.rounded_rectangle((x0, y0, x0 + w, y0 + h), radius=r, fill=(59, 118, 255))
    d.rounded_rectangle((x0 + ow, y0 + ow, x0 + w - ow, y0 + h - ow), radius=r - ow, fill=PILL_BG)
    ew, eh = w * (0.16 if small else 0.13), h * (0.52 if small else 0.46)
    for sx in (-1, 1):
        cx = S / 2 + sx * w * 0.15
        d.rounded_rectangle((cx - ew / 2, S / 2 - eh / 2, cx + ew / 2, S / 2 + eh / 2), radius=ew / 2, fill=WHITE)
    return t.resize((size, size), Image.LANCZOS)


def icon_image(size=256):
    return tile_icon(size)


TILE_BG = (17, 17, 20)


def app_tile(size=256):
    """Pinnable app icon: the Tin core on a dark rounded tile."""
    big = 512
    t = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    d = ImageDraw.Draw(t)
    d.rounded_rectangle([0, 0, big - 1, big - 1], int(big * 0.23), fill=TILE_BG + (255,))
    return tile_icon(size)
