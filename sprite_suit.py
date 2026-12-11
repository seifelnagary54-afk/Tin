"""Tin's "Suit" look: a sleek dark armour body with the Tin core as its head.

params = (pose, face, color, spin, level, flame, tilt)
  pose  : stand | crouch | jump | fly | point
  face  : line-face expression for the head (see sprite.py), "" for the plain core
  color : glow colour of the head
  spin  : head ring step (0..sprite.SPIN_STEPS-1)
  level : face animation step (talk/listen waves)
  flame : 0..3 boot jet strength (flickers)
  tilt  : degrees, leaning while flying (+ = lean left)
"""
import math

from PIL import Image, ImageDraw

import sprite

SS = 4
W, H = 120, 170
INK = (10, 14, 26)
KEY = (10, 14, 27)  # see-through colour, one step from the outline
ARM = (34, 46, 72)
ARM_HI = (62, 82, 120)
ARM_LO = (24, 32, 52)
JOINT = (18, 24, 40)
CY = (70, 214, 255)
FL1 = (110, 220, 255)
FL2 = (225, 250, 255)
HAND_TIP = (13, 37)  # where the pointing hand ends (design units), used to aim at buttons

CX = 60
POSES = {
    "stand": dict(sh=[(CX - 21, 66), (CX + 21, 66)], el=[(CX - 25, 86), (CX + 25, 86)], ha=[(CX - 26, 104), (CX + 26, 104)],
                  hip=[(CX - 8, 106), (CX + 8, 106)], kn=[(CX - 10, 128), (CX + 10, 128)], ft=[(CX - 11, 150), (CX + 11, 150)]),
    "crouch": dict(sh=[(CX - 21, 72), (CX + 21, 72)], el=[(CX - 29, 88), (CX + 29, 88)], ha=[(CX - 30, 104), (CX + 30, 104)],
                   hip=[(CX - 8, 110), (CX + 8, 110)], kn=[(CX - 18, 128), (CX + 18, 128)], ft=[(CX - 13, 150), (CX + 13, 150)]),
    "jump": dict(sh=[(CX - 21, 66), (CX + 21, 66)], el=[(CX - 32, 54), (CX + 32, 54)], ha=[(CX - 34, 38), (CX + 34, 38)],
                 hip=[(CX - 8, 106), (CX + 8, 106)], kn=[(CX - 14, 124), (CX + 6, 126)], ft=[(CX - 10, 142), (CX + 4, 146)]),
    "fly": dict(sh=[(CX - 21, 66), (CX + 21, 66)], el=[(CX - 32, 80), (CX + 32, 80)], ha=[(CX - 36, 96), (CX + 36, 96)],
                hip=[(CX - 8, 106), (CX + 8, 106)], kn=[(CX - 7, 128), (CX + 9, 127)], ft=[(CX - 5, 150), (CX + 12, 148)]),
    "point": dict(sh=[(CX - 21, 66), (CX + 21, 66)], el=[(CX - 33, 54), (CX + 25, 86)], ha=[(CX - 44, 42), (CX + 26, 104)],
                  hip=[(CX - 8, 106), (CX + 8, 106)], kn=[(CX - 10, 128), (CX + 10, 128)], ft=[(CX - 11, 150), (CX + 11, 150)]),
}


def draw_rgba(params, px_w):
    pose, face, color, spin, level, flame, tilt = params
    G = POSES.get(pose, POSES["stand"])
    im = Image.new("RGBA", (W * SS, H * SS), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)

    def P(x, y):
        return (x * SS, y * SS)

    def poly(pts, fill, ow=2.2):
        if ow:
            d.line([P(*p) for p in pts + [pts[0]]], fill=INK, width=int(ow * 2 * SS), joint="curve")
        d.polygon([P(*p) for p in pts], fill=fill)

    def el(cx, cy, rx, ry, fill, ow=2.2):
        if ow:
            d.ellipse([(cx - rx - ow) * SS, (cy - ry - ow) * SS, (cx + rx + ow) * SS, (cy + ry + ow) * SS], fill=INK)
        d.ellipse([(cx - rx) * SS, (cy - ry) * SS, (cx + rx) * SS, (cy + ry) * SS], fill=fill)

    def seg(x0, y0, x1, y1, w0, w1, fill):
        a = math.atan2(y1 - y0, x1 - x0)
        nx, ny = -math.sin(a), math.cos(a)
        poly([(x0 + nx * w0 / 2, y0 + ny * w0 / 2), (x1 + nx * w1 / 2, y1 + ny * w1 / 2),
              (x1 - nx * w1 / 2, y1 - ny * w1 / 2), (x0 - nx * w0 / 2, y0 - ny * w0 / 2)], fill)
        d.line([P(x0 + (x1 - x0) * 0.2, y0 + (y1 - y0) * 0.2), P(x0 + (x1 - x0) * 0.8, y0 + (y1 - y0) * 0.8)],
               fill=ARM_HI, width=int(1.2 * SS))

    def jet(x, y, length):
        a = math.radians(95)
        dx, dy = math.cos(a), math.sin(a)
        nx, ny = -dy, dx

        def tri(w, l):
            return [P(x + nx * w, y + ny * w), P(x - nx * w, y - ny * w), P(x + dx * l, y + dy * l)]

        d.polygon(tri(5, length + 3), fill=INK)
        d.polygon(tri(3.8, length), fill=FL1)
        d.polygon(tri(1.8, length * 0.55), fill=FL2)

    if flame:
        for fx, fy in G["ft"]:
            jet(fx, fy + 5, 6 + flame * 5)

    for (hx, hy), (kx, ky), (fx, fy) in zip(G["hip"], G["kn"], G["ft"]):
        seg(hx, hy, kx, ky, 11, 9, ARM)
        seg(kx, ky, fx, fy - 3, 9, 8, ARM_LO)
        el(kx, ky, 4.6, 4.6, ARM_HI)
        poly([(fx - 7, fy - 6), (fx + 7, fy - 6), (fx + 9, fy + 4), (fx - 9, fy + 4)], ARM)
        d.line([P(fx - 6, fy + 2), P(fx + 6, fy + 2)], fill=CY, width=int(1.6 * SS))

    poly([(CX - 14, 64), (CX + 14, 64), (CX + 12, 96), (CX - 12, 96)], ARM_LO)  # back unit

    for (sx, sy), (ex, ey), (hx, hy) in zip(G["sh"], G["el"], G["ha"]):
        seg(sx, sy, ex, ey, 10, 8.5, ARM)
        seg(ex, ey, hx, hy, 8.5, 8, ARM_LO)
        el(ex, ey, 3.8, 3.8, JOINT)
        if pose == "point" and hx < CX - 40:  # pointing finger
            seg(hx, hy, hx - 4, hy - 4, 4, 3, ARM_HI)
        poly([(hx - 5, hy - 3), (hx + 5, hy - 3), (hx + 4.5, hy + 6), (hx - 4.5, hy + 6)], ARM)

    poly([(CX - 22, 62), (CX + 22, 62), (CX + 16, 90), (CX + 11, 108), (CX - 11, 108), (CX - 16, 90)], ARM)
    poly([(CX - 18, 65), (CX - 2, 65), (CX - 2, 84), (CX - 13, 88)], ARM_HI, ow=0)
    poly([(CX + 18, 65), (CX + 2, 65), (CX + 2, 84), (CX + 13, 88)], ARM_HI, ow=0)
    for i, y in enumerate((92, 98, 104)):
        w = 12 - i * 1.5
        d.line([P(CX - w, y), P(CX + w, y)], fill=ARM_LO, width=int(1.6 * SS))
    d.line([P(CX - 17, 86), P(CX, 94), P(CX + 17, 86)], fill=color, width=int(1.6 * SS), joint="curve")

    for sx, sy in G["sh"]:
        k = -1 if sx < CX else 1
        poly([(sx - k * 7, sy - 7), (sx + k * 9, sy - 7), (sx + k * 12, sy + 4), (sx + k * 2, sy + 9), (sx - k * 8, sy + 1)], ARM_HI)
        d.line([P(sx - k * 4, sy - 3), P(sx + k * 8, sy - 3)], fill=color, width=int(1.3 * SS))

    poly([(CX - 7, 54), (CX + 7, 54), (CX + 8, 63), (CX - 8, 63)], JOINT)

    hs = 46
    head = sprite.draw_rgba(("idle", color, spin, 2, level, 1.0, 0, face), int(hs * SS))
    im.alpha_composite(head, (int((CX - hs / 2) * SS), int(10 * SS)))

    if tilt:
        im = im.rotate(tilt, resample=Image.BICUBIC, center=(CX * SS, 90 * SS))
    return im.resize((px_w, int(px_w * H / W)), Image.LANCZOS)


def draw(params, px_w):
    small = draw_rgba(params, px_w)
    alpha = small.getchannel("A")
    solid = Image.new("RGB", small.size, INK)
    solid.paste(small, (0, 0), alpha)
    out = Image.new("RGB", small.size, KEY)
    out.paste(solid, (0, 0), alpha.point(lambda v: 255 if v >= 100 else 0))
    return out
