"""Tin on screen: the AI core next to your mouse, its message bubble, and the quick typing box."""
import math
import random
import re
import time
import tkinter as tk
import tkinter.font  # noqa: F401  (pill buttons measure their text)

import winutil
from theme import C, FONT, FONT_B

import sprite
import sprite_suit

SIZES = {"small": 0.75, "medium": 1.0, "large": 1.3, "xl": 1.6}   # companion size (Settings)
GAPS = {"close": 0.3, "normal": 1.0, "far": 2.6}                    # how far it sits from the mouse pointer
BASE_W = 80  # core look: full ("open") size in pixels at 100% scaling; closed is 60% of this
SUIT_W = 84  # suit look: width in pixels at 100% scaling
CLOSED = 0.72
OPEN_SPEED = 5.0
CACHE_MAX = 1600
MODE = {"idle": "idle", "listening": "listen", "thinking": "think", "acting": "act",
        "waiting": "wait", "error": "error"}
FACE_FOR = {"listen": "listen", "think": "think", "wait": "wait", "act": "act", "error": "sad", "talk": "talk"}
SLEEPY_AFTER = 120  # seconds with nothing to do before Tin gets sleepy


def _hex(rgb):
    return "#%02x%02x%02x" % rgb


PETS = ("blob", "robot", "ghost")  # the extra looks (sprite_pets.py)


def _with_shadow(rgba, p):
    """A soft shadow under Tin (only possible with the smooth window: it has real transparency)."""
    try:
        from PIL import Image, ImageDraw, ImageFilter

        w, h = rgba.size
        kind = p[1] if p[0] == "pet" else p[0]
        bottom = {"blob": 0.9, "robot": 0.88, "ghost": 0.9, "suit": 0.96}.get(kind, 0.75)
        cy = min(h - 3, h * bottom + h * 0.035)
        sh = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        rx, ry = w * 0.26, max(2.0, h * 0.035)
        alpha = 70 if kind != "ghost" else 45  # (the ghost floats: a fainter shadow)
        ImageDraw.Draw(sh).ellipse([w / 2 - rx, cy - ry, w / 2 + rx, cy + ry], fill=(0, 0, 20, alpha))
        sh = sh.filter(ImageFilter.GaussianBlur(max(1.5, w * 0.03)))
        sh.alpha_composite(rgba)
        return sh
    except Exception:  # noqa: BLE001
        return rgba


class Buddy:
    """Tin on screen. Two looks: "core" (glowing orb that opens into a face) and "suit" (armoured body).

    Hands-off mode: Tin becomes the mouse pointer - its pointer tip sits exactly on the cursor.

    Speed tricks: each frame is drawn once and cached; the picture only changes when the frame
    actually differs (about 33 per second max); the window only moves when its position changes.
    """

    def __init__(self, root, skin="core"):
        from PIL import ImageTk

        self._ImageTk = ImageTk
        self.root = root
        self.k = winutil.dpi_scale()
        try:
            from theme import C as _C

            h = _C["accent"].lstrip("#")
            self._accent_rgb = tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))
        except Exception:
            self._accent_rgb = None
        self.win = tk.Toplevel(root)
        self.win.overrideredirect(True)
        self.win.attributes("-topmost", True)
        self.cv = tk.Canvas(self.win, highlightthickness=0, bd=0)
        self.cv.pack()
        self.item = self.cv.create_image(0, 0, anchor="nw")

        self.cache = {}
        self.cur_params = None
        self.state = "idle"
        self.x, self.y = 100.0, 100.0
        self.vx = 0.0
        self.last_geo = None
        self.visible = True
        self.hands_off = False
        self.t0 = time.time()
        self.point_target, self.point_until = None, 0.0
        self.pop_start = -10.0
        self.talk_until = 0.0
        self.shake_until = 0.0
        self.error_until = 0.0
        self.boot_until = 0.0
        self.open = 0.0
        self.next_blink = self.t0 + 3
        self.blink_until = 0.0
        self.last_active = self.t0
        self.listen_since = 0.0
        self.glance, self.glance_until = "", 0.0
        self.next_glance = self.t0 + 8
        self._last_t = self.t0
        self.skin = None
        self.set_skin(skin)
        self.win.update_idletasks()
        winutil.make_click_through(self.win)
        winutil.exclude_from_capture(self.win)
        self.lw = None
        try:  # smooth edges on any background: a real see-through window (per-pixel transparency)
            import os as _os

            import layered

            flag = _os.path.join(_os.environ.get("APPDATA", ""), "NixBuddy", "show_in_screenshots")
            self.lw = layered.LayeredWindow(self.w, self.h, capture=_os.path.exists(flag))
            self.win.withdraw()
            self.lw.show(True)
        except Exception:  # noqa: BLE001
            self.lw = None  # (the old window still works)
        self._move()
        self._animate()
        self._warm()

    # ---------- public ----------
    def set_skin(self, skin):
        if skin not in PETS:
            skin = "core"  # (the armoured "suit" look was retired)
        if skin == self.skin:
            return
        self.skin = skin
        self._apply_window()

    def _active_skin(self):
        return "core" if self.hands_off else self.skin  # as the pointer, Tin is always the compact core

    def _apply_window(self):
        skin = self._active_skin()
        if skin == "suit":
            self.w = int(SUIT_W * self.k)
            self.h = int(self.w * sprite_suit.H / sprite_suit.W)
            key = _hex(sprite_suit.KEY)
        else:
            self.w = self.h = int(BASE_W * self.k * SIZES.get(getattr(self, "size_name", "medium"), 1.0))
            key = _hex(sprite.KEY)
        self.key = key
        self.win.configure(bg=key)
        try:
            self.win.attributes("-transparentcolor", key)
        except tk.TclError:
            pass
        self.cv.config(width=self.w, height=self.h, bg=key)
        self.win.geometry(f"{self.w}x{self.h}+{int(self.x)}+{int(self.y)}")
        self.cache.clear()
        self.cur_params = None
        self._prewarm = self._prewarm_list()

    def set_size(self, name, gap="normal"):
        """Companion size (small / medium / large / xl) and distance from the pointer (close / normal / far)."""
        self.gap_factor = GAPS.get(gap, 1.0)
        if name not in SIZES:
            name = "medium"
        if name != getattr(self, "size_name", "medium"):
            self.size_name = name
            self._apply_window()

    def set_hands_off(self, on):
        if bool(on) == self.hands_off:
            return
        self.hands_off = bool(on)
        if self.skin == "suit":
            self._apply_window()

    def set_state(self, state):
        now = time.time()
        if state == "error":
            self.shake_until = now + 0.4
            self.error_until = now + 2.0
            state = "idle"  # shows red for a moment, then settles by itself
        if state == "listen" and self.state != "listen":
            self.pop_start = now  # a little pop when it starts hearing you
        self.state = state

    def point(self, sx, sy, seconds=4.0):
        self.point_target = (sx, sy)
        self.point_until = time.time() + seconds

    def celebrate(self):
        self.pop_start = time.time()

    def hello(self):
        self.boot_until = time.time() + 1.2
        self.pop_start = time.time() + 0.6

    def talk(self, seconds):
        self.talk_until = time.time() + seconds

    def show(self, visible=True):
        self.visible = visible
        if getattr(self, "lw", None) is not None:
            self.lw.show(visible)
            if visible:
                self.lw.raise_top()
            return
        if visible:
            self.win.deiconify()
            self.win.attributes("-topmost", True)
        else:
            self.win.withdraw()

    def _scale(self):
        if self._active_skin() in PETS:
            return 0.86
        return CLOSED + (1 - CLOSED) * self.open

    def anchor(self):
        """Where the message bubble attaches (just right of Tin)."""
        if self._active_skin() == "suit":
            return int(self.x + self.w * 0.78), int(self.y + self.h * 0.05)
        r = self.w * self._scale() / 2
        return int(self.x + self.w / 2 + r + 2), int(self.y + self.w / 2 - r)

    # ---------- where the pointer tip / hand is inside the window ----------
    def _tip(self):
        if self._active_skin() == "suit":
            return (sprite_suit.HAND_TIP[0] / sprite_suit.W * self.w, sprite_suit.HAND_TIP[1] / sprite_suit.H * self.h)
        t = self.w / 2 - 0.43 * self.w * self._scale()
        return t, t

    # ---------- movement (60 per second, very cheap) ----------
    def _move(self):
        try:
            now = time.time()
            cx, cy = winutil.cursor_pos()
            if self.hands_off:
                tx_, ty_ = self._tip()
                tx, ty, speed = cx - tx_, cy - ty_, 1.0  # glued to the pointer
            elif self.point_target and now < self.point_until:
                tx_, ty_ = self._tip()
                tx, ty = self.point_target[0] - tx_, self.point_target[1] - ty_
                speed = 0.16 if self._active_skin() == "suit" else 0.2
            elif getattr(self, "perch", None) and self._perch_xy() is not None:
                self.point_target = None
                tx, ty = self._perch_xy()
                speed = 0.1  # fly over, then stand still on the window
            else:
                self.point_target = None
                gap = int(10 * self.k * getattr(self, "gap_factor", 1.0))
                if self._active_skin() == "suit":
                    tx, ty = cx + gap + int(6 * self.k), cy + gap - int(10 * self.k)
                    speed = 0.12
                else:
                    r = self.w * self._scale() / 2
                    tx, ty = cx + gap + r - self.w / 2, cy + gap + r - self.w / 2
                    speed = 0.22
                tx, ty, speed = self._play(now, cx, cy, tx, ty, speed)
            # time-based easing: the same smooth glide whatever the frame rate (Windows timers jitter)
            dt = min(0.1, max(0.001, now - getattr(self, "_mv_t", now - 0.016)))
            self._mv_t = now
            a = 1.0 if speed >= 1.0 else 1 - (1 - speed) ** (dt / 0.022)
            nx = self.x + (tx - self.x) * a
            ny = self.y + (ty - self.y) * a
            self.vx = self.vx * 0.7 + (nx - self.x) * 0.3 * (0.022 / dt)
            self.vy = getattr(self, "vy", 0.0) * 0.7 + (ny - self.y) * 0.3 * (0.022 / dt)
            self.x, self.y = nx, ny
            t = now - self.t0
            dy = 0.0  # calm: no constant bobbing (the eyes do the expressing)
            u = now - self.pop_start
            skin_now = self._active_skin()
            if skin_now in ("suit",) + PETS and 0.12 <= u < 0.7:
                dy -= math.sin(math.pi * (u - 0.12) / 0.58) * 26 * self.k  # jump arc
            if skin_now == "ghost":
                dy += math.sin(now * 2.2) * 3 * self.k  # always floating a little
            elif skin_now == "blob" and abs(self.vx) + abs(getattr(self, "vy", 0)) > 1.5 * self.k:
                dy -= abs(math.sin(now * 10)) * 7 * self.k  # hops along after you
            elif skin_now == "robot" and self.state in ("thinking", "acting"):
                dy += math.sin(now * 3) * 1.5 * self.k  # hovering on its jets
            dx = 0  # (no shaking on errors - it turns red and looks unhappy instead)
            geo = (int(self.x + dx), int(self.y + dy))
            if self.visible and geo != self.last_geo:
                self.last_geo = geo
                if getattr(self, "lw", None) is not None:
                    self.lw.move(*geo)
                else:
                    self.win.geometry(f"+{geo[0]}+{geo[1]}")
            self._topcount = getattr(self, "_topcount", 0) + 1
            if self.visible and self._topcount % 90 == 0:  # every ~2 s, keep it above Chrome etc.
                if getattr(self, "lw", None) is not None:
                    self.lw.raise_top()
                else:
                    winutil.assert_topmost(self.win)
                self._self_heal(cx, cy)
        finally:
            self.root.after(40 if getattr(self, "saver", False) else 15, self._move)

    # ---------- playing: poke Tin with the mouse and it dodges; leave the mouse still and it wanders ----------
    def _play(self, now, cx, cy, tx, ty, speed):
        """Like a pet: when you stop, Tin sits where it is (it doesn't chase every small move); poke it with the
        pointer and it hops away - try to catch it; leave the mouse alone and it wanders about."""
        last = getattr(self, "_last_mouse", None)
        if last != (cx, cy):
            self._last_mouse, self._mouse_t = (cx, cy), now
        still = now - getattr(self, "_mouse_t", now)
        busy = self.state not in ("idle",)
        mx, my = self.x + self.w / 2, self.y + self.h / 2
        dist = math.hypot(cx - mx, cy - my)
        if busy or getattr(self, "perch", None):
            self._sitting = None
            return tx, ty, speed
        # dodging after a poke
        if now < getattr(self, "poke_until", 0):
            return self._sit_x + self._dodge[0], self._sit_y + self._dodge[1], 0.3
        if getattr(self, "_dodged", False):  # landed: sit at the new spot
            self._dodged = False
            self._sitting = (self.x, self.y)
        # (no wandering about on its own any more - it stays where it sat until you move)
        if False:
            self._sitting = None
            if now > getattr(self, "_wander_next", 0):
                ang = random.uniform(0, 2 * math.pi)
                d = random.uniform(70, 150) * self.k
                self._wander = (math.cos(ang) * d, math.sin(ang) * d * 0.6)
                self._wander_next = now + random.uniform(3.5, 7)
                self.glance = "look_l" if self._wander[0] < 0 else "look_r"
                self.glance_until = now + 1.0
            wx, wy = self._wander
            return cx + wx - self.w / 2, cy + wy - self.h / 2, 0.035
        self._wander_next = 0
        settled = math.hypot(tx - self.x, ty - self.y) < 14 * self.k
        if getattr(self, "_sitting", None) is None:
            if still > 1.2 and settled:
                self._sitting = (self.x, self.y)  # you stopped: sit down here
            return tx, ty, speed
        # sitting: stay put while the pointer is near; poke it and it hops away
        if dist > self.w * 2.6:
            self._sitting = None  # you went off: follow again
            return tx, ty, speed
        if False:  # (no hopping away when the pointer touches it - it just sits still)
            ang = math.atan2(my - cy, mx - cx) + random.uniform(-0.6, 0.6)
            dx, dy = math.cos(ang) * 75 * self.k, math.sin(ang) * 60 * self.k
            try:  # stay on the screen: bounce off its edges
                ml, mt, mr, mb = winutil.monitor_rect_at(int(mx), int(my))
                if not ml + 4 <= self.x + dx <= mr - self.w - 4:
                    dx = -dx
                if not mt + 4 <= self.y + dy <= mb - self.h - 40:
                    dy = -dy
            except Exception:  # noqa: BLE001
                pass
            self._dodge = (dx, dy)
            self._sit_x, self._sit_y = self.x, self.y
            self.poke_until = now + 0.7
            self._dodged = True
            self.pop_start = now
            self._pokes = [p for p in getattr(self, "_pokes", []) if now - p < 6] + [now]
            if len(self._pokes) >= 4:  # caught it a few times: a happy little celebration
                self._pokes = []
                self.celebrate()
                self.poke_until = now + 1.4
            return self._sit_x + self._dodge[0], self._sit_y + self._dodge[1], 0.3
        return self._sitting[0], self._sitting[1], 0.2

    # ---------- standing on an app window (or a taskbar button) - nothing is opened or clicked ----------
    def perch_on(self, hwnd=None, rect=None, auto=False):
        self.perch = {"hwnd": hwnd, "rect": rect, "auto": auto, "frac": 0.72 if hwnd else 0.5}
        self.pop_start = time.time()  # a little hop as it sets off

    def unperch(self, auto_only=False):
        p = getattr(self, "perch", None)
        if p and (not auto_only or p.get("auto")):
            self.perch = None
            return True
        return False

    def _perch_xy(self):
        """Where Tin's window goes so its feet stand on the top edge of the window it's on."""
        p = self.perch
        try:
            import perch as _p

            if p.get("hwnd"):
                if not _p.alive(p["hwnd"]):
                    self.perch = None  # closed or minimised: back to the mouse
                    return None
                r = _p.rect(p["hwnd"])
            else:
                r = p.get("rect")
            if not r:
                self.perch = None
                return None
            l, t, rr, b = r
            ml, mt, mr, mb = winutil.monitor_rect_at((l + rr) // 2, max(t, 0) + 8)
            sx = l + (rr - l) * p.get("frac", 0.5)
            if self._active_skin() == "suit":
                x, y = sx - self.w * 0.5, t - self.h * 0.93
            else:
                rad = self.w * self._scale() / 2
                x, y = sx - self.w / 2, t - rad - self.w / 2 + 2 * self.k
            if y < mt:  # full-screen / maximised window: no room above it - stand on its title bar instead
                y = mt
            x = max(ml, min(mr - self.w, x))
            return x, y
        except Exception:  # noqa: BLE001
            self.perch = None
            return None

    def _self_heal(self, cx, cy):
        """Tin should be showing but isn't (hidden by Windows, a full-screen app, a display change, stuck far
        from the mouse, or frozen frames)? Put it back."""
        try:
            if getattr(self, "lw", None) is not None:
                if self.visible and not self.lw.is_visible():
                    self.lw.show(True)
            elif self.win.state() != "normal":
                self.win.deiconify()
                self.win.attributes("-topmost", True)
            if abs(self.x - cx) > 3000 or abs(self.y - cy) > 3000:
                self.x, self.y = cx + 20, cy + 20  # (after a monitor was unplugged)
            if getattr(self, "paused", False) and time.time() - getattr(self, "_paused_since", time.time()) > 30:
                self.paused = False  # a whiteboard that never said "done" shouldn't freeze Tin for ever
            if not getattr(self, "paused", False):
                self._paused_since = time.time()
            if getattr(self, "lw", None) is None and self.cur_params is not None \
                    and self.cv.itemcget(self.item, "image") == "":
                self.cur_params = None  # lost its picture: draw it again
        except Exception:
            pass

    # ---------- frames (about 33 per second, cached) ----------
    def _animate(self):
        try:
            if getattr(self, "paused", False) or not getattr(self, "visible", True):
                return  # nothing to animate (hidden, or the whiteboard is busy drawing)
            p = self._params(time.time())
            if p != self.cur_params:
                self.cur_params = p
                if getattr(self, "lw", None) is not None:
                    self.lw.set_frame(self._image(p))
                else:
                    self.cv.itemconfigure(self.item, image=self._image(p))
        finally:
            idle = getattr(self, "state", "idle") == "idle"
            moving = 0.0 < getattr(self, "open", 0.0) < 1.0 or time.time() < getattr(self, "pop_start", 0) + 0.8 \
                or (getattr(self, "skin", "") in PETS and abs(getattr(self, "vx", 0)) > 1.0)
            d = 90 if getattr(self, "paused", False) else (16 if moving else 45 if idle else 24)
            self.root.after(d * 2 if getattr(self, "saver", False) else d, self._animate)  # (battery saver)

    def _image(self, p):
        img = self.cache.get(p)
        if img is None:
            if len(self.cache) > CACHE_MAX:
                for key in list(self.cache)[: CACHE_MAX // 4]:
                    if key != self.cur_params:
                        del self.cache[key]
            if getattr(self, "lw", None) is not None:  # smooth: the real transparent picture
                import layered

                if p[0] == "suit":
                    rgba = sprite_suit.draw_rgba(p[1:], self.w)
                elif p[0] == "pet":
                    import sprite_pets

                    rgba = sprite_pets.draw_rgba(p[1:], self.w)
                else:
                    rgba = sprite.draw_rgba(p[1:], self.w)
                img = layered.frame(_with_shadow(rgba, p))
            elif p[0] == "suit":
                img = self._ImageTk.PhotoImage(sprite_suit.draw(p[1:], self.w))
            elif p[0] == "pet":
                import sprite_pets

                img = self._ImageTk.PhotoImage(sprite_pets.draw(p[1:], self.w))
            else:
                img = self._ImageTk.PhotoImage(sprite.draw(p[1:], self.w))
            self.cache[p] = img
        return img

    def _wants_open(self, now, mode):
        if self.hands_off:
            return False  # as the pointer Tin stays compact
        return (mode != "idle" or now < self.pop_start + 1.6 or now < self.boot_until + 1.2
                or self.point_target is not None)

    def _mood(self, now):
        mode = MODE.get(self.state, "idle")
        if mode == "idle" and now < self.error_until:
            mode = "error"
        if mode == "idle" and now < self.talk_until:
            mode = "talk"
        return mode

    def _mode_color(self, mode):
        """The orb's colour for a state - the user's accent for the calm states, keeping orange/purple/red "
        for working/thinking/error so they stay recognisable."""
        acc = getattr(self, "_accent_rgb", None)
        if acc and mode in ("idle", "talk"):
            return acc
        return sprite.COLORS.get(mode, sprite.COLORS["idle"])

    def _face(self, now, mode):
        """Pick the expression - and with it the disc's colour."""
        face = FACE_FOR.get(mode, "neutral")
        color = self._mode_color(mode)
        pk = getattr(self, "poke_until", 0)
        if mode == "idle" and now < pk:  # poked: "oh!" then a giggle
            self.last_active = now
            return ("surprised", self._mode_color("surprised")) if now < pk - 0.45 else ("happy", self._mode_color("done"))
        if mode != "idle":
            self.last_active = now
        if mode == "listen":
            if not self.listen_since:
                self.listen_since = now
            if now - self.listen_since < 0.5:  # "oh, you're talking to me"
                return "surprised", self._mode_color("surprised")
        else:
            self.listen_since = 0.0
        if mode == "idle" and 0 <= now - self.pop_start < 1.6:  # finished / said hello
            self.last_active = now
            return ("wink" if int(self.pop_start * 10) % 4 == 0 else "happy"), self._mode_color("done")
        if mode == "error":
            return "sad", color
        if mode == "idle":
            if now - self.last_active > SLEEPY_AFTER:
                return "sleepy", self._mode_color("sleepy")
            if abs(getattr(self, "vx", 0)) > 3 * self.k:  # following your cursor: the eyes look where it's going
                self._look = "look_r" if self.vx > 0 else "look_l"
                self._look_until = now + 0.45
            if now < getattr(self, "_look_until", 0):
                return self._look, color
            if now > self.next_glance:  # now and then, a look around
                self.glance = random.choice(("look_l", "look_r"))
                self.glance_until = now + 1.1
                self.next_glance = now + random.uniform(9, 18)
            if now < self.glance_until:
                return self.glance, color
        if face in ("neutral", "listen"):
            if now > self.next_blink:
                self.blink_until = now + 0.12
                self.next_blink = now + random.uniform(2.5, 6)
            if now < self.blink_until:
                face = "blink"
        return face, color

    def _params(self, now):
        t = now - self.t0
        dt = min(0.2, now - self._last_t)
        self._last_t = now
        mode = self._mood(now)

        rps = {"idle": 6, "listen": 12, "think": 20, "act": 24, "wait": 8, "error": 4, "talk": 12}[mode]
        if now < self.boot_until:
            rps = 60
        spin = int(t * rps) % sprite.SPIN_STEPS
        if mode in ("listen", "talk", "error"):
            level = int(t * 10) % 5
        elif mode == "think":
            level = int(t * 4) % 3
        else:
            level = 0

        if self._active_skin() == "suit":
            return self._suit_params(now, t, mode, spin, level)
        if self._active_skin() in PETS:
            return self._pet_params(now, t, mode, level)
        if mode != "think":
            spin = 0  # only the "thinking" ring turns; every other frame is the same picture (cached once)

        # core look: open up into the bigger face, or settle back to the small core
        target = 1.0 if self._wants_open(now, mode) else 0.0
        step = OPEN_SPEED * dt
        self.open = min(target, self.open + step) if target > self.open else max(target, self.open - step)
        eased = self.open * self.open * (3 - 2 * self.open)
        open_q = round(eased * 28) / 28  # finer steps = a smoother open/close (each frame is cached once)
        scale = round(CLOSED + (1 - CLOSED) * open_q, 3)
        color = self._mode_color(mode)
        if mode in ("idle", "think", "act"):
            pulse = (spin * 2) % sprite.PULSE_STEPS
        else:
            pulse_hz = {"talk": 3.0, "listen": 2.0, "wait": 1.5, "error": 4.0}.get(mode, 0.7)
            pulse = int(t * pulse_hz * sprite.PULSE_STEPS) % sprite.PULSE_STEPS
        face, color = self._face(now, mode)  # small or open, Tin always has its face
        marker = 1 if (self.hands_off or (self.point_target and open_q >= 0.9)) else 0
        return ("core", mode, color, spin, pulse, level, scale, marker, face)

    def _pet_params(self, now, t, mode, level):
        import sprite_pets

        skin = self._active_skin()
        face, color = self._face(now, mode)
        pk = getattr(self, "poke_until", 0)
        if now < pk:
            face = "surprised" if now < pk - 0.45 else "happy"
        busy = mode in ("think", "act", "talk", "listen")
        rate = {"blob": 5, "robot": 4, "ghost": 7}.get(skin, 5) * (2 if busy else 1)
        phase = int(t * rate) % sprite_pets.PHASES
        if skin == "robot" and not busy:
            phase -= phase % 2  # (half the frames when calm)
        tilt = 0 if skin == "blob" else max(-2, min(2, int(round(self.vx / (5 * self.k)))))
        sq = 0
        u = now - self.pop_start
        if 0 <= u < 0.12:
            sq = 2      # crouch before the jump
        elif 0.12 <= u < 0.6:
            sq = -1     # stretched in the air
        elif 0.6 <= u < 0.75:
            sq = 1      # landing squish
        elif skin == "blob" and abs(self.vx) + abs(getattr(self, "vy", 0)) > 1.5 * self.k:
            sq = -1 if abs(math.sin(now * 10)) > 0.5 else 1  # hop: stretch up, squash down
        marker = 1 if self.point_target else 0
        return ("pet", skin, mode, color, face, level, phase, sq, tilt, marker)

    def _suit_params(self, now, t, mode, spin, level):
        face, color = self._face(now, mode)
        spin = spin - spin % 3  # coarser ring steps on the small head = far fewer frames
        u = now - self.pop_start
        speed = abs(self.vx)
        tilt = 0
        if self.point_target:
            pose, flame = "point", 1 + int(t * 12) % 2
        elif 0 <= u < 0.12:
            pose, flame = "crouch", 0
        elif 0.12 <= u < 0.7:
            pose, flame = "jump", 2 + int(t * 12) % 2
        elif speed > 1.2 * self.k:
            pose, flame = "fly", 2 + int(t * 12) % 2
            tilt = -int(max(-14, min(14, self.vx / self.k * 1.6)) / 4) * 4
        else:
            pose, flame = "stand", 0
        if mode in ("act", "think") and pose == "stand":
            flame = 1 + int(t * 12) % 2  # hover gently while busy
        return ("suit", pose, face, color, spin, level, flame, tilt)

    # ---------- pre-draw the idle loop in quiet moments ----------
    def _prewarm_list(self):
        c = self._mode_color("idle")
        if self._active_skin() == "suit":
            return [("suit", "stand", f, c, s, 0, 0, 0) for s in range(0, sprite.SPIN_STEPS, 3) for f in ("neutral", "blink")]
        if self._active_skin() in PETS:
            return [("pet", self._active_skin(), "idle", c, f, 0, ph, 0, 0, 0) for ph in range(12)
                    for f in ("neutral", "blink")]
        return [("core", "idle", c, 0, 0, 0, CLOSED, 0, "")]

    def _warm(self):
        if self._prewarm:
            p = self._prewarm.pop(0)
            if p not in self.cache:
                self._image(p)
        self.root.after(25, self._warm)


class AppAura:
    """A soft Tin-blue glow round the app Tin is working in or standing on - the app sits in Tin's bubble.
    Click-through, never in Tin's screenshots, shown only while that app is in front."""
    KEY = "#010203"

    def __init__(self, root, buddy=None):
        self.root, self.buddy = root, buddy
        self.k = winutil.dpi_scale()
        self.hwnd, self.auto, self.win, self.geo, self._n = None, False, None, None, 0
        try:
            from theme import C as _C

            self.color = _C["accent"]
        except Exception:  # noqa: BLE001
            self.color = "#3B76FF"
        h = self.color.lstrip("#")
        rgb = [int(h[i:i + 2], 16) for i in (0, 2, 4)]
        self.soft = "#%02x%02x%02x" % tuple(int(c + (255 - c) * 0.55) for c in rgb)

    def _make(self):
        w = tk.Toplevel(self.root)
        w.overrideredirect(True)
        w.attributes("-topmost", True)
        w.configure(bg=self.KEY)
        try:
            w.attributes("-transparentcolor", self.KEY)
        except tk.TclError:
            pass
        self.cv = tk.Canvas(w, bg=self.KEY, highlightthickness=0, bd=0)
        self.cv.pack(fill="both", expand=True)
        w.withdraw()
        w.update_idletasks()
        winutil.make_click_through(w)
        winutil.exclude_from_capture(w)
        self.win = w

    def show(self, hwnd, auto=False):
        if not hwnd:
            return self.hide()
        if self.win is None:
            self._make()
        first = self.hwnd is None
        self.hwnd, self.auto, self.geo = hwnd, auto, None
        if first:
            self._tick()

    def hide(self):
        self.hwnd = None
        if self.win is not None:
            try:
                self.win.withdraw()
            except tk.TclError:
                pass

    def _draw(self, W, H, pad):
        cv = self.cv
        cv.delete("all")
        rad = 12 * self.k

        def rr(x0, y0, x1, y1, r, **kw):
            pts = [x0 + r, y0, x1 - r, y0, x1, y0, x1, y0 + r, x1, y1 - r, x1, y1, x1 - r, y1, x0 + r, y1,
                   x0, y1, x0, y1 - r, x0, y0 + r, x0, y0]
            return cv.create_polygon(pts, smooth=True, fill="", **kw)
        rr(1, 1, W - 1, H - 1, rad + pad, outline=self.soft, width=max(1, int(1.5 * self.k)), tags="o")
        rr(pad - 2, pad - 2, W - pad + 2, H - pad + 2, rad, outline=self.color, width=max(2, int(3 * self.k)), tags="m")

    def _tick(self):
        if self.hwnd is None:
            return
        try:
            import perch as _p

            if self.auto:  # while working: follow the app Tin is working in
                h = _p.front_app()
                if h and h != self.hwnd:
                    self.hwnd, self.geo = h, None
                    if self.buddy is not None and getattr(self.buddy, "perch", None):
                        self.buddy.perch["hwnd"] = h
            if not _p.alive(self.hwnd):
                self.win.withdraw()
                if not self.auto and (self.buddy is None or not getattr(self.buddy, "perch", None)):
                    self.hwnd = None
                    return
            elif not _p.is_front(self.hwnd) and _p.front_app() is not None:
                self.win.withdraw()  # another app is in front: don't glow over it
                self.geo = None
            else:
                l, t, r, b = _p.rect(self.hwnd)
                pad = int(7 * self.k)
                geo = (l - pad, t - pad, r - l + 2 * pad, b - t + 2 * pad)
                if geo != self.geo:
                    self.geo = geo
                    self.win.geometry(f"{geo[2]}x{geo[3]}+{geo[0]}+{geo[1]}")
                    self._draw(geo[2], geo[3], pad)
                    self.win.deiconify()
                    winutil.assert_topmost(self.win)
                self._n += 1  # gentle breathing
                self.cv.itemconfigure("o", outline=self.soft if (self._n // 6) % 2 else self.color)
        except Exception:  # noqa: BLE001
            pass
        self.root.after(120, self._tick)


UI_FONT = ("Segoe UI Variable Text", 10)
UI_FONT_B = ("Segoe UI Variable Text Semibold", 10)
UI_SMALL = ("Segoe UI Variable Small", 8)


_AA = {}


def aa_image(key, w, h, paint):
    """A smooth (anti-aliased) picture: drawn 4x bigger with PIL, shrunk, cached. Tk's own shapes are jagged."""
    from PIL import Image, ImageDraw, ImageTk

    im = _AA.get(key)
    if im is None:
        ss = 4
        w, h = max(1, int(round(w))), max(1, int(round(h)))
        big = Image.new("RGBA", (w * ss, h * ss), (0, 0, 0, 0))
        paint(ImageDraw.Draw(big), ss, w * ss, h * ss)
        im = ImageTk.PhotoImage(big.resize((w, h), Image.LANCZOS))
        if len(_AA) > 300:
            _AA.clear()
        _AA[key] = im
    return im


def aa_pill(w, h, fill):
    return aa_image(("pill", w, h, fill), w, h, lambda d, ss, W, H: d.rounded_rectangle([0, 0, W - 1, H - 1], H // 2,
                                                                                      fill=fill))


def aa_circle(d_, fill):
    return aa_image(("circ", d_, fill), d_, d_, lambda d, ss, W, H: d.ellipse([0, 0, W - 1, H - 1], fill=fill))


def pill_button(parent, text, command, primary=True, bg=None):
    """A rounded pill button (Tk's own buttons are square and dated)."""
    bg = bg or C["card"]
    fill = C["accent"] if primary else C["card2"]
    hover = C["accent2"] if primary else C["border"]
    fg = C["ink"] if primary else C["text"]
    f = tk.font.Font(family=UI_FONT_B[0], size=UI_FONT_B[1]) if hasattr(tk, "font") else None
    w = (f.measure(text) if f else 8 * len(text)) + 28
    h = 30
    cv = tk.Canvas(parent, width=w, height=h, bg=bg, highlightthickness=0, bd=0, cursor="hand2")

    def draw(col):
        cv.delete("all")
        cv.create_image(0, 0, image=aa_pill(w, h, col), anchor="nw")
        cv.create_text(w / 2, h / 2, text=text, fill=fg, font=UI_FONT_B)
    draw(fill)
    cv.bind("<Enter>", lambda e: draw(hover))
    cv.bind("<Leave>", lambda e: draw(fill))
    cv.bind("<Button-1>", lambda e: command())
    return cv


class RichLabel(tk.Text):
    """Shows Tin's answers with simple formatting - **bold**, `code`, # headings and - bullet lists - and works
    like the old Label (config(text=..., wraplength=...)), sizing itself to the text."""

    def __init__(self, parent, bg, fg, font, wraplength=330):
        super().__init__(parent, bg=bg, fg=fg, font=font, wrap="word", bd=0, highlightthickness=0, padx=0, pady=0,
                         height=1, width=40, cursor="hand2", spacing1=1, spacing3=3, takefocus=0)
        import tkinter.font as tkfont

        self._font = tkfont.Font(font=font)
        self._bold = tkfont.Font(family=UI_FONT_B[0], size=font[1] if isinstance(font, tuple) else 10)
        self._code = tkfont.Font(family="Cascadia Mono", size=9)
        self.tag_configure("b", font=self._bold)
        self.tag_configure("h", font=self._bold, spacing1=4)
        self.tag_configure("code", font=self._code, background=C["card2"], foreground=C["accent2"])
        self.tag_configure("li", lmargin1=2, lmargin2=16)
        self._wrap = wraplength
        self.plain = ""
        self.configure(state="disabled")

    def _inline(self, text, extra=()):
        for part in re.split(r"(\*\*[^*]+\*\*|`[^`]+`)", text):
            if not part:
                continue
            if part.startswith("**") and part.endswith("**") and len(part) > 4:
                self.insert("end", part[2:-2], ("b",) + tuple(extra))
            elif part.startswith("`") and part.endswith("`") and len(part) > 2:
                self.insert("end", part[1:-1], ("code",) + tuple(extra))
            else:
                self.insert("end", part, tuple(extra))

    def _lines_needed(self, width_px):
        """How many lines the text takes at this width (measured, so the bubble fits exactly)."""
        total = 0
        space = self._font.measure(" ")
        for para in self.get("1.0", "end-1c").split("\n"):
            x, n = 0, 1
            for w in para.split(" "):
                ww = self._font.measure(w) * 1.04
                if x and x + space + ww > width_px:
                    n += 1
                    x = ww
                else:
                    x += (space if x else 0) + ww
            total += n
        return max(1, total)

    def config(self, cnf=None, **kw):
        if cnf:
            kw.update(cnf)
        text = kw.pop("text", None)
        if "wraplength" in kw:
            self._wrap = kw.pop("wraplength")
        if kw:
            super().configure(**kw)
        if text is None:
            return
        self.plain = text
        super().configure(state="normal")
        self.delete("1.0", "end")
        try:
            self._render(text)
        except Exception:  # noqa: BLE001  (never lose an answer over formatting)
            self.delete("1.0", "end")
            self.insert("end", text)
            super().configure(width=max(10, int(self._wrap / max(1, self._font.measure("0")))),
                              height=max(1, len(text) // 45 + text.count("\n") + 1))
        super().configure(state="disabled")

    def _render(self, text):
        lines = text.split("\n")
        for i, line in enumerate(lines):
            st = line.strip()
            m = re.match(r"^(?:[-*\u2022]\s+|(\d+)[.)]\s+)(.*)$", st)
            if st.startswith("#"):
                self._inline(st.lstrip("#").strip(), ("h",))
            elif m:
                self.insert("end", (m.group(1) + ". ") if m.group(1) else "\u2022  ", ("li",))
                self._inline(m.group(2), ("li",))
            else:
                self._inline(line)
            if i < len(lines) - 1:
                self.insert("end", "\n")
        chars = max(10, int(self._wrap / max(1, self._font.measure("0"))))
        longest = max((self._font.measure(ln) for ln in self.get("1.0", "end-1c").split("\n")), default=0)
        width_px = min(self._wrap, longest + 6)
        super().configure(width=max(4, int(width_px / max(1, self._font.measure("0"))) + 1) if longest < self._wrap
                          else chars, height=self._lines_needed(min(self._wrap, width_px)))

    configure = config


class Bubble:
    """Speech bubble next to Tin. Also used for 'Allow this action?' questions."""

    def __init__(self, root, buddy, on_open_app):
        self.root = root
        self.buddy = buddy
        self.on_open_app = on_open_app
        self.win = tk.Toplevel(root)
        self.win.overrideredirect(True)
        self.win.attributes("-topmost", True)
        self.win.configure(bg=C["border"])
        self.frame = tk.Frame(self.win, bg=C["card"], padx=16, pady=12)
        self.frame.pack(padx=1, pady=1)
        try:
            self.label = RichLabel(self.frame, C["card"], C["text"], UI_FONT, 330)
        except Exception:  # noqa: BLE001  (plain text if the rich view can't be made)
            self.label = tk.Label(self.frame, text="", bg=C["card"], fg=C["text"], font=UI_FONT,
                                  wraplength=330, justify="left", anchor="w", cursor="hand2")
        self.label.pack(fill="x")
        self.label.bind("<Button-1>", lambda e: self._clicked())
        self._full = ""
        self._text = ""
        self.btns = tk.Frame(self.frame, bg=C["card"])
        self.foot = tk.Frame(self.frame, bg=C["card"])  # "Copy" under longer answers
        self.copy_lbl = tk.Label(self.foot, text="\u29C9  Copy", bg=C["card"], fg=C["muted"], font=UI_SMALL,
                                 cursor="hand2")
        self.copy_lbl.pack(side="right")
        self.copy_lbl.bind("<Button-1>", lambda e: self._copy())
        self.copy_lbl.bind("<Enter>", lambda e: self.copy_lbl.config(fg=C["accent2"]))
        self.copy_lbl.bind("<Leave>", lambda e: self.copy_lbl.config(fg=C["muted"]))
        self.win.withdraw()
        self.win.update_idletasks()
        if winutil.round_popup(self.win, C["border"]):  # Windows 11: rounded, the edge drawn by Windows
            self.win.configure(bg=C["card"])
            self.frame.pack_configure(padx=0, pady=0)
        winutil.make_no_activate(self.win)
        winutil.exclude_from_capture(self.win)
        self._hide_job = None
        self._follow_job = None
        self._answer = None

    def _copy(self):
        try:
            self.root.clipboard_clear()
            self.root.clipboard_append(self._text)
            self.copy_lbl.config(text="\u2713  Copied")
            self.root.after(1500, lambda: self.copy_lbl.config(text="\u29C9  Copy"))
        except Exception:  # noqa: BLE001
            pass

    def say(self, text, seconds=None):
        self._clear_buttons()
        self._text = text
        if len(text) > 40:
            self.foot.pack(fill="x", pady=(6, 0))
        else:
            self.foot.pack_forget()
        self._full = text if len(text) >= 400 else ""
        self.label.config(text=text if len(text) < 400 else text[:400] + "…  (click to read all)", wraplength=330)
        if seconds is None:
            seconds = min(20, 4 + len(text) / 18)
        self._show()
        self._schedule_hide(seconds)

    def ask(self, question, on_answer):
        """Show Allow / Don't buttons. on_answer(bool) is called once."""
        self._clear_buttons()
        self.foot.pack_forget()
        self.label.config(text=question)
        self._answer = on_answer
        self.btns.pack(fill="x", pady=(12, 0))
        pill_button(self.btns, "Allow", lambda: self._answered(True), True, C["card"]).pack(side="left")
        pill_button(self.btns, "Don't", lambda: self._answered(False), False, C["card"]).pack(side="left", padx=8)
        tk.Label(self.btns, text="Esc stops everything", bg=C["card"], fg=C["muted"],
                 font=UI_SMALL).pack(side="right", padx=(12, 0))
        self._show()  # placed once next to Tin, then it stays still until you answer
        self._cancel_hide()
        self._hide_job = self.root.after(90_000, lambda: self._answered(False))

    def cancel(self):
        if self._answer:
            self._answered(False)
        else:
            self.hide()

    def hide(self):
        self._cancel_hide()
        if self._follow_job:
            self.root.after_cancel(self._follow_job)
            self._follow_job = None
        self.win.withdraw()

    def _clicked(self):
        """Click a long answer to read all of it right here; click again (or any short one) to close it."""
        if self._answer:
            return
        if self._full:
            full, self._full = self._full, ""
            self.label.config(text=full[:3000] + ("…" if len(full) > 3000 else ""), wraplength=460)
            self._show()
            self._schedule_hide(min(90, 10 + len(full) / 15))
        else:
            self.hide()

    # ----- internals -----
    def _answered(self, ok):
        cb, self._answer = self._answer, None
        self.hide()
        if cb:
            cb(ok)

    def _clear_buttons(self):
        for w in self.btns.winfo_children():
            w.destroy()
        self.btns.pack_forget()
        if self._answer:  # an open question got replaced: treat as "no"
            cb, self._answer = self._answer, None
            cb(False)

    def _show(self):
        was_hidden = self.win.state() != "normal"
        self.win.deiconify()
        self.win.attributes("-topmost", True)
        self._place()
        if was_hidden:
            winutil.fade_in(self.win, 120)  # appear gently
        if not self._follow_job:
            self._follow()

    def _follow(self):
        # Stay put while a question is waiting for your click, or when your mouse is heading for the bubble -
        # otherwise the buttons would run away from the pointer.
        if not self._answer and not self._mouse_near():
            self._place()
        self._follow_job = self.root.after(50, self._follow)

    def _mouse_near(self, pad=60):
        try:
            mx, my = winutil.cursor_pos()
            x, y = self.win.winfo_rootx(), self.win.winfo_rooty()
            w, h = self.win.winfo_width(), self.win.winfo_height()
            return x - pad <= mx <= x + w + pad and y - pad <= my <= y + h + pad
        except Exception:  # noqa: BLE001
            return False

    def _place(self):
        self.win.update_idletasks()
        w, h = self.win.winfo_reqwidth(), self.win.winfo_reqheight()
        sw, sh = winutil.screen_size()
        ax, ay = self.buddy.anchor()
        x, y = ax + 4, ay - 4
        if x + w > sw - 8:
            x = int(self.buddy.x) - w - 6
        if y + h > sh - 48:
            y = sh - 48 - h
        self.win.geometry(f"+{max(4, x)}+{max(4, y)}")

    def _schedule_hide(self, seconds):
        self._cancel_hide()
        self._hide_job = self.root.after(int(seconds * 1000), self.hide)

    def _cancel_hide(self):
        if self._hide_job:
            self.root.after_cancel(self._hide_job)
            self._hide_job = None


class QuickBox:
    """The small typing bar right next to your mouse (Ctrl+Alt+Space). Enter asks Tin, Esc or clicking away closes.
    Tap Space again straight away (Ctrl+Alt+Space, Space) for the big command bar with your history instead."""

    HINT = "Ask Tin anything…"

    def __init__(self, root, buddy, on_submit):
        self.root = root
        self.buddy = buddy
        self.on_submit = on_submit
        self.win = None
        self.prev_hwnd = 0
        self._hint = False

    def open(self):
        if self.win:
            self._focus()
            return
        self.prev_hwnd = winutil.foreground_window()
        w = self.win = tk.Toplevel(self.root)
        w.overrideredirect(True)  # just the bar: no title bar
        w.attributes("-topmost", True)
        w.configure(bg=C["accent"])
        inner = tk.Frame(w, bg=C["card"], padx=12, pady=8)
        inner.pack(padx=1, pady=1)
        dot = tk.Canvas(inner, width=18, height=18, bg=C["card"], highlightthickness=0, bd=0)

        def face(d, ss, W, H, col=C["accent"]):  # Tin's little face: a blue dot with two white eyes
            d.ellipse([0, 0, W - 1, H - 1], fill=col)
            for ex in (0.36, 0.64):
                d.rounded_rectangle([W * ex - W * 0.07, H * 0.32, W * ex + W * 0.07, H * 0.62], W, fill="#FFFFFF")
        dot.create_image(9, 9, image=aa_image(("tinface", C["accent"]), 16, 16, face), anchor="center")
        dot.pack(side="left", padx=(0, 10))
        self.entry = tk.Entry(inner, width=36, bg=C["card"], fg=C["muted"], insertbackground=C["accent2"],
                              relief="flat", font=("Segoe UI Variable Text", 11), bd=0)
        self.entry.pack(side="left", ipady=4)
        self._show_hint()
        send = tk.Canvas(inner, width=28, height=28, bg=C["card"], highlightthickness=0, bd=0, cursor="hand2")
        send.create_image(14, 14, image=aa_circle(26, C["accent"]), anchor="center", tags="b")
        send.create_text(14, 14, text="\u2191", fill=C["ink"], font=("Segoe UI Semibold", 11))
        send.bind("<Enter>", lambda e: send.itemconfigure("b", image=aa_circle(26, C["accent2"])))
        send.bind("<Leave>", lambda e: send.itemconfigure("b", image=aa_circle(26, C["accent"])))
        send.pack(side="left", padx=(10, 0))
        send.bind("<Button-1>", self._submit)
        if winutil.round_popup(w, C["accent"]):  # Windows 11: rounded, with a blue edge
            w.configure(bg=C["card"])
            inner.pack_configure(padx=0, pady=0)
        self.entry.bind("<Return>", self._submit)
        self.entry.bind("<KP_Enter>", self._submit)
        self.entry.bind("<Key>", self._typing, add="+")
        w.bind("<Escape>", lambda e: self.close(restore=True))
        w.bind("<FocusOut>", lambda e: self.root.after(150, self._maybe_close))
        mx, my = winutil.cursor_pos()  # right next to the mouse
        sw, sh = winutil.screen_size()
        w.update_idletasks()
        x = min(mx + 18, sw - w.winfo_reqwidth() - 10)
        y = min(my + 14, sh - w.winfo_reqheight() - 60)
        w.geometry(f"+{max(0, x)}+{max(0, y)}")
        winutil.exclude_from_capture(w)
        self._focus()
        self.root.after(120, self._focus)  # second try once Windows has drawn it

    def _show_hint(self):
        self.entry.delete(0, "end")
        self.entry.insert(0, self.HINT)
        self.entry.config(fg=C["muted"])
        self.entry.icursor(0)
        self._hint = True

    def _typing(self, e):
        if self._hint and (e.char and e.char.isprintable() or e.keysym in ("BackSpace", "Delete")):
            self.entry.delete(0, "end")
            self.entry.config(fg=C["text"])
            self._hint = False

    def _maybe_close(self):
        if not self.win:
            return
        try:
            f = self.win.focus_get()
        except Exception:  # noqa: BLE001
            f = None
        if f is None:  # you clicked somewhere else
            self.close()

    def _focus(self):
        if not self.win:
            return
        self.win.deiconify()
        self.win.lift()
        winutil.force_focus(self.win)
        self.win.focus_force()
        self.entry.focus_set()
        if self._hint:
            self.entry.icursor(0)

    def _submit(self, _e=None):
        text = "" if self._hint else self.entry.get().strip()
        if not text:
            return "break"
        self.close(restore=True)
        # give focus back to the app you were in, so Tin's actions land there
        self.root.after(200, lambda: self.on_submit(text))
        return "break"

    def close(self, restore=False):
        if self.win:
            self.win.destroy()
            self.win = None
            if restore:
                winutil.focus_window(self.prev_hwnd)


# ---------- live pen drawing (used by Tin's on-screen sketches and the Pen) ----------
INK = "#1B1F2A"  # Tin's default pen colour: near-black ink, with a thin light edge so it shows on dark screens too
STEP_MS = 16


def sketch_ms(shape):
    n = sum(max(1, len(p["pts"]) // 3) for p in shape.get("paths", []))
    return min(9000, n * STEP_MS + len(shape.get("paths", [])) * 60)


def _colour(cv, c, default):
    try:
        cv.winfo_rgb(c)
        return c
    except Exception:
        return default


def draw_paths(cv, root, paths, k=1.0, alive=lambda: True, on_item=None):
    """Animate pen paths onto a canvas. on_item(item) is told about every item made (for undo)."""
    queue = list(paths)

    def made(it):
        if on_item:
            on_item(it)
        return it

    def next_path():
        if not queue or not alive():
            return
        p = queue.pop(0)
        pts = list(p["pts"])
        col = _colour(cv, p.get("color") or INK, INK) if p.get("color") else INK
        w = max(1.0, float(p.get("width", 4))) * k
        if p.get("closed") and len(pts) > 2:
            pts = pts + [pts[0]]
        if len(pts) == 1:
            x, y = pts[0]
            r = w * 1.5
            made(cv.create_oval(x - r, y - r, x + r, y + r, fill=_colour(cv, p.get("fill") or col, col), outline=""))
            root.after(40, next_path)
            return
        fill = p.get("fill")
        poly = None
        if fill and len(pts) > 2:  # fill first, faintly growing in, then ink the outline over it
            poly = made(cv.create_polygon(*[c for q in pts for c in q], fill=_colour(cv, fill, ""), outline="",
                                          smooth=bool(p.get("smooth", True))))
        halo = made(cv.create_line(pts[0][0], pts[0][1], pts[0][0] + 0.1, pts[0][1], fill="#F4F6FB",
                                   width=w + 2.5 * k, capstyle="round", joinstyle="round",
                                   smooth=bool(p.get("smooth", True)))) if col == INK else None
        line = made(cv.create_line(pts[0][0], pts[0][1], pts[0][0] + 0.1, pts[0][1], fill=col, width=w,
                                   capstyle="round", joinstyle="round", smooth=bool(p.get("smooth", True))))
        if poly is not None:
            cv.tag_lower(poly, halo or line)

        def grow(n=2):
            if not alive():
                return
            n = min(len(pts), n)
            flat = [c for q in pts[:n] for c in q]
            if n < 2:
                flat += [flat[0] + 0.1, flat[1]]
            try:
                if halo is not None:
                    cv.coords(halo, *flat)
                cv.coords(line, *flat)
            except Exception:
                return
            if n < len(pts):
                root.after(STEP_MS, lambda: grow(n + 3))
            else:
                root.after(60, next_path)
        grow()
    next_path()


class Board:
    """Tin's whiteboard: draws arrows, circles, boxes, underlines and notes right on top of your screen.

    The drawing window covers the main screen, lets every click pass through, and is hidden from
    Tin's own screenshots. Drawings appear one by one, then fade away on their own.
    """

    KEY = "#010203"
    COLORS = {"cyan": "#4C8DFF", "blue": "#4C8DFF", "yellow": "#E3B341", "green": "#4C8DFF", "red": "#E5484D", "white": "#F2F3F5"}
    MARKER = {"yellow": "#FFE14D", "cyan": "#5FD4FF", "blue": "#5FD4FF", "green": "#7CF29A", "red": "#FF7A85",
              "white": "#FFFFFF"}  # highlighter pens

    def __init__(self, root):
        self.root = root
        self.k = winutil.dpi_scale()
        self.win = tk.Toplevel(root)
        self.win.overrideredirect(True)
        self.win.attributes("-topmost", True)
        self.win.configure(bg=self.KEY)
        try:
            self.win.attributes("-transparentcolor", self.KEY)
        except tk.TclError:
            pass
        sw, sh = winutil.screen_size()
        self.cv = tk.Canvas(self.win, width=sw, height=sh, bg=self.KEY, highlightthickness=0, bd=0)
        self.cv.pack()
        self.win.geometry(f"{sw}x{sh}+0+0")
        self.win.update_idletasks()
        winutil.make_click_through(self.win)
        winutil.exclude_from_capture(self.win)
        self.win.withdraw()
        self._jobs = []
        self._marks = []  # highlighter strips: [window, x, y, w, h]
        self._gen = 0

    def clear(self):
        self._gen += 1
        for j in self._jobs:
            try:
                self.root.after_cancel(j)
            except Exception:
                pass
        self._jobs = []
        if getattr(self, "_follow_job", None):
            try:
                self.root.after_cancel(self._follow_job)
            except Exception:
                pass
            self._follow_job = None
        self.cv.delete("all")
        for hw in getattr(self, "_marks", []):
            try:
                hw[0].destroy()
            except Exception:
                pass
        self._marks = []
        self.win.withdraw()
        self.visible = False
        self._snap = None
        try:
            import wb_live

            wb_live.pill_for(self.root).hide("screen")  # the Clear pill is only there while something is drawn
        except Exception:
            pass

    def replay(self):
        """Draw the last on-screen drawing again."""
        hist = getattr(self, "history", [])
        if hist:
            self.draw(hist[-1], remember=False)

    def draw(self, shapes, seconds=14, remember=True):
        """shapes: list of dicts in real screen pixels (see agent.py 'draw' tool)."""
        self.clear()
        if not shapes:
            return
        if remember:
            self.history = (getattr(self, "history", []) + [shapes])[-10:]
        try:
            import wb_live

            wb_live.pill_for(self.root).show("screen", self.clear, self.replay)
        except Exception:
            pass
        gen = self._gen
        # cover the monitor the drawing is on
        l, t, r, b = winutil.monitor_rect_at(shapes[0].get("x", 0), shapes[0].get("y", 0))
        self.win.geometry(f"{r - l}x{b - t}+{l}+{t}")
        self.cv.config(width=r - l, height=b - t)
        self._origin = (l, t)
        moved = []
        for sh in shapes:
            sh = dict(sh)
            for kx in ("x", "x2"):
                if kx in sh:
                    sh[kx] = sh[kx] - l
            for ky in ("y", "y2"):
                if ky in sh:
                    sh[ky] = sh[ky] - t
            if sh.get("rect"):
                a, b2, c, d = sh["rect"]
                sh["rect"] = (a - l, b2 - t, c - l, d - t)
            if sh.get("rects"):
                sh["rects"] = [(a - l, b2 - t, c - l, d - t) for a, b2, c, d in sh["rects"]]
            if sh.get("paths"):
                sh["paths"] = [dict(p, pts=[(px - l, py - t) for px, py in p["pts"]]) for p in sh["paths"]]
            moved.append(sh)
        shapes = moved
        self.win.deiconify()
        self.win.attributes("-topmost", True)
        self.visible = True
        # stick to the window it was drawn on: follow it when it moves, hide when you switch away
        self._anchor = winutil.foreground_rect()
        self._follow(gen)
        delay = 0
        for s in shapes[:12]:
            self._jobs.append(self.root.after(delay, lambda s=s: gen == self._gen and self._shape(s)))
            delay += sketch_ms(s) + 280 if s.get("type") == "sketch" else 280
        if any(s.get("type") == "sketch" for s in shapes):
            seconds = max(seconds, 45)  # a drawing stays up longer (say "clear" to remove it)
        self._jobs.append(self.root.after(int(delay + seconds * 1000), lambda: gen == self._gen and self.clear()))
        self._jobs.append(self.root.after(250, lambda: gen == self._gen and self._take_snap()))

    def _follow(self, gen):
        if gen != self._gen:
            return
        try:
            hwnd, rect = winutil.foreground_rect()
            ahwnd, arect = self._anchor
            if hwnd == ahwnd:
                dx, dy = rect[0] - arect[0], rect[1] - arect[1]
                if dx or dy:
                    self.cv.move("all", dx, dy)
                    self._anchor = (hwnd, rect)
                    for m in self._marks:
                        m[1] += dx
                        m[2] += dy
                        m[0].geometry(f"{m[3]}x{m[4]}+{m[1]}+{m[2]}")
                if not self.visible and not getattr(self, "_scrolling", False):
                    self.win.deiconify()
                    for m in self._marks:
                        m[0].deiconify()
                    self.visible = True
            elif hwnd and self.visible and not self._is_mine(hwnd):
                self.win.withdraw()
                for m in self._marks:
                    m[0].withdraw()
                self.visible = False
        except Exception:
            pass
        self._follow_job = self.root.after(120, lambda: self._follow(gen))

    def _is_mine(self, hwnd):
        """True for Tin's own windows (the bubble, a highlight) - clicking them shouldn't hide the drawing."""
        try:
            import ctypes
            import os
            from ctypes import wintypes

            p = wintypes.DWORD()
            ctypes.windll.user32.GetWindowThreadProcessId(hwnd, ctypes.byref(p))
            return p.value == os.getpid()
        except Exception:
            return False

    # ----- drawings stay on what they point at when the page scrolls -----
    def _grab_gray(self, rect):
        from PIL import ImageGrab

        import numpy as np

        l, t, r, b = rect
        img = ImageGrab.grab(bbox=(l, t, r, b), all_screens=True).convert("L")
        f = 240.0 / max(1, img.width)
        small = img.resize((240, max(8, int(img.height * f))))
        return np.asarray(small, dtype=np.float32), f

    def _take_snap(self):
        """What the window under the drawing looks like (the drawing itself is never in screenshots)."""
        try:
            hwnd, rect = winutil.foreground_rect()
            if rect[2] - rect[0] < 80 or rect[3] - rect[1] < 80:
                return
            arr, f = self._grab_gray(rect)
            self._snap = (hwnd, rect, arr, f)
        except Exception:
            self._snap = None

    def on_scroll(self):
        """The page scrolled: hide the drawing while it moves, then put it back where its things went."""
        if not getattr(self, "visible", False) and not getattr(self, "_scrolling", False):
            return
        if getattr(self, "_snap", None) is None:
            self.clear()
            return
        self._scrolling = True
        self.win.withdraw()
        for m in self._marks:
            m[0].withdraw()
        if getattr(self, "_settle_job", None):
            self.root.after_cancel(self._settle_job)
        gen = self._gen
        self._settle_job = self.root.after(260, lambda: gen == self._gen and self._settle())

    def _settle(self):
        """Find how far the page moved by matching the window before/after, and move the drawing the same way."""
        import numpy as np

        self._settle_job = None
        self._scrolling = False
        try:
            hwnd, rect, before, f = self._snap
            now_hwnd, now_rect = winutil.foreground_rect()
            if now_hwnd != hwnd or now_rect != rect:
                self.clear()
                return
            after, _f = self._grab_gray(rect)
            H = min(len(before), len(after))
            best, best_dy = None, 0
            lim = int(H * 0.85)
            for dy in range(-lim, lim + 1):  # the page moved up by dy (small pixels)
                if dy >= 0:
                    a, b = before[dy:H], after[0:H - dy]
                else:
                    a, b = before[0:H + dy], after[-dy:H]
                if len(a) < max(8, H * 0.15):
                    continue
                err = float(np.mean(np.abs(a - b)))
                if best is None or err < best:
                    best, best_dy = err, dy
            if best is None or best > 14.0:  # the page changed too much to tell: remove the drawing
                self.clear()
                return
            shift = -best_dy / f  # screen pixels: content moved up by best_dy
            if abs(shift) >= 1:
                self.cv.move("all", 0, shift)
                for m in self._marks:
                    m[2] += int(shift)
                    m[0].geometry(f"{m[3]}x{m[4]}+{m[1]}+{m[2]}")
            self.win.deiconify()
            self.win.attributes("-topmost", True)
            for m in self._marks:
                m[0].deiconify()
            self.visible = True
            self._snap = (hwnd, rect, after, f)
        except Exception:
            self.clear()

    # ----- drawing helpers (slightly hand-drawn look) -----
    def _wobbly(self, pts, color, width, steps=10, arrow=False):
        rnd = random.Random(hash(tuple(pts)))
        out = []
        for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
            for i in range(steps):
                t = i / steps
                out += [x0 + (x1 - x0) * t + rnd.uniform(-1.2, 1.2) * self.k,
                        y0 + (y1 - y0) * t + rnd.uniform(-1.2, 1.2) * self.k]
        out += list(pts[-1])
        kw = {"arrow": "last", "arrowshape": (16 * self.k, 20 * self.k, 7 * self.k)} if arrow else {}
        self.cv.create_line(*out, fill=color, width=width, capstyle="round", joinstyle="round", smooth=True, **kw)

    def _label(self, x, y, text, color, avoid=None):
        """A note on a dark tag. Kept fully on screen, and moved off 'avoid' (the thing it's about)."""
        if not text:
            return
        f = ("Segoe UI Semibold", max(10, int(11 * self.k / 1.0)))
        t = self.cv.create_text(x, y, text=text, fill=color, font=f, anchor="nw", width=int(320 * self.k))
        x0, y0, x1, y1 = self.cv.bbox(t)
        pad = int(6 * self.k)
        W, H = int(self.cv.cget("width")), int(self.cv.cget("height"))
        dx = min(0, W - pad - 4 - x1) + max(0, pad + 4 - x0)
        dy = min(0, H - pad - 4 - y1) + max(0, pad + 4 - y0)
        if avoid:  # still covering the target? put it above or below instead
            a0, b0, a1, b1 = avoid
            if x0 + dx < a1 and x1 + dx > a0 and y0 + dy < b1 + pad and y1 + dy > b0 - pad:
                hgt = y1 - y0
                dy = (b1 + 2 * pad - y0) if b1 + 2 * pad + hgt < H else (b0 - 2 * pad - hgt - y0)
        if dx or dy:
            self.cv.move(t, dx, dy)
            x0, y0, x1, y1 = x0 + dx, y0 + dy, x1 + dx, y1 + dy
        r = self.cv.create_rectangle(x0 - pad, y0 - pad, x1 + pad, y1 + pad, fill="#141518", outline=color, width=2)
        self.cv.tag_lower(r, t)

    def _mark(self, rect, color):
        """A see-through highlighter strip over rect (a little window on top, clicks pass through)."""
        l, t, r, b = rect
        ox, oy = getattr(self, "_origin", (0, 0))
        pad = max(1, int(2 * self.k))
        x, y, w, h = int(l + ox - pad), int(t + oy - pad), int(r - l + 2 * pad), int(b - t + 2 * pad)
        if w < 3 or h < 3:
            return
        m = tk.Toplevel(self.root)
        m.overrideredirect(True)
        m.configure(bg=self.MARKER.get(color, self.MARKER["yellow"]))
        m.attributes("-topmost", True)
        m.attributes("-alpha", 0.0)
        m.geometry(f"{w}x{h}+{x}+{y}")
        m.update_idletasks()
        winutil.make_click_through(m)
        winutil.exclude_from_capture(m)
        self._marks.append([m, x, y, w, h])
        steps = [0.12, 0.22, 0.32, 0.38]  # fade in, like a pen stroke going down

        def fade(i=0):
            try:
                m.attributes("-alpha", steps[i])
            except Exception:
                return
            if i + 1 < len(steps):
                self.root.after(30, lambda: fade(i + 1))
        fade()

    def _sketch(self, s, gen):
        """Draw a picture stroke by stroke, a few points at a time, like a pen moving."""
        draw_paths(self.cv, self.root, s["paths"], self.k, alive=lambda: gen == self._gen)
        if s.get("label") and s.get("rect"):
            l, t, r, b = s["rect"]
            self._jobs.append(self.root.after(sketch_ms(s), lambda: gen == self._gen and self._label(
                l, b + 8 * self.k, s["label"], self.COLORS["white"], avoid=s["rect"])))

    def _crisp(self, pts, color, width, arrow=False, smooth=False):
        kw = {"arrow": "last", "arrowshape": (14 * self.k, 18 * self.k, 6 * self.k)} if arrow else {}
        self.cv.create_line(*[c for p in pts for c in p], fill=color, width=width, capstyle="round",
                            joinstyle="round", smooth=smooth, **kw)

    def _shape(self, s):
        color = self.COLORS.get(s.get("color", "cyan"), self.COLORS["cyan"])
        w = int(4 * self.k)
        kind = s.get("type")
        x, y = s.get("x", 0), s.get("y", 0)
        label = s.get("label", "")
        rect = s.get("rect")
        if kind == "sketch":
            self._sketch(s, self._gen)
            return
        if kind == "highlight":
            rects = s.get("rects") or ([rect] if rect else [(min(x, s.get("x2", x + 120)), min(y, s.get("y2", y + 24)),
                                                             max(x, s.get("x2", x + 120)), max(y, s.get("y2", y + 24)))])
            for rc in rects[:12]:
                self._mark(rc, s.get("color") if s.get("color") in self.MARKER else "yellow")
            u = rect or rects[0]
            self._label(u[2] + 10 * self.k, u[1] - 4 * self.k, label, self.COLORS["yellow"], avoid=u)
            return
        if rect:  # exact position known: fit the shape to it, crisply
            l, t, r, b = rect
            p = 5 * self.k
            if kind == "box":
                self._crisp([(l - p, t - p), (r + p, t - p), (r + p, b + p), (l - p, b + p), (l - p, t - p)], color, w)
                self._label(l - p, b + p + 8 * self.k, label, color, avoid=rect)
                return
            if kind == "circle":
                cx, cy = (l + r) / 2, (b + t) / 2
                rx = (r - l) / 2 + max(9 * self.k, 0.16 * (r - l))
                ry = (b - t) / 2 + max(9 * self.k, 0.35 * (b - t))
                pts = [(cx + rx * math.cos(a / 36 * math.pi * 2 - 0.4), cy + ry * math.sin(a / 36 * math.pi * 2 - 0.4))
                       for a in range(39)]  # a little past the start, like a real pen loop
                self._crisp(pts, color, w, smooth=True)
                self._label(cx + rx + 8 * self.k, cy - ry, label, color, avoid=rect)
                return
            if kind == "underline":
                rows = s.get("rects") or [rect]
                for rl, rt, rr, rb in rows[:12]:
                    self._crisp([(rl, rb + 3 * self.k), (rr, rb + 3 * self.k)], color, w)
                self._label(l, b + 12 * self.k, label, color, avoid=rect)
                return
            if kind == "arrow":
                import screenfind

                W, H = int(self.cv.cget("width")), int(self.cv.cget("height"))
                start = (x, y)
                inside = l - 20 <= x <= r + 20 and t - 20 <= y <= b + 20
                if s.get("auto_start") or inside:
                    start = screenfind.arrow_start(rect, (0, 0, W, H))
                end = screenfind.edge_point(rect, start, pad=6 * self.k)
                mx, my = (start[0] + end[0]) / 2, (start[1] + end[1]) / 2
                nx, ny = -(end[1] - start[1]) * 0.12, (end[0] - start[0]) * 0.12  # a gentle curve
                self._crisp([start, (mx + nx, my + ny), end], color, w, arrow=True, smooth=True)
                self._label(start[0] - 6 * self.k, start[1] + (8 if end[1] < start[1] else -30) * self.k, label, color,
                            avoid=rect)
                return
        if kind == "arrow":
            x2, y2 = s.get("x2", x), s.get("y2", y)
            self._wobbly([(x, y), (x2, y2)], color, w, arrow=True)
            self._label(x + 6 * self.k, y + 6 * self.k, label, color)
        elif kind == "circle":
            r = max(12 * self.k, s.get("r", 40))
            pts = [(x + r * 1.08 * math.cos(a / 18 * math.pi * 2 + 0.3), y + r * 0.92 * math.sin(a / 18 * math.pi * 2 + 0.3))
                   for a in range(20)]
            self._wobbly(pts, color, w, steps=2)
            self._label(x + r + 10 * self.k, y - 10 * self.k, label, color)
        elif kind == "box":
            x2, y2 = s.get("x2", x + 80), s.get("y2", y + 40)
            self._wobbly([(x, y), (x2, y), (x2, y2), (x, y2), (x, y)], color, w, steps=4)
            self._label(x, y2 + 10 * self.k, label, color)
        elif kind == "underline":
            x2 = s.get("x2", x + 100)
            self._wobbly([(x, y), (x2, y)], color, w)
            self._label(x, y + 12 * self.k, label, color)
        elif kind == "note":
            self._label(x, y, label or s.get("text", ""), color)


class Sticker:
    """A picture popped onto the screen (cut out, no background). Clicks pass through it; it fades after a while."""
    KEY = "#010203"

    def __init__(self, root, img, x, y, seconds=45):
        from PIL import Image, ImageTk

        self.root = root
        k = winutil.dpi_scale()
        target = int(260 * k)
        sc = target / max(img.width, img.height)
        base = img.resize((max(1, int(img.width * sc)), max(1, int(img.height * sc))), Image.LANCZOS)

        def flat(im):
            # see-through colour key: blend soft edges onto white first (stickers have a white outline)
            bg = Image.new("RGBA", im.size, (255, 255, 255, 0))
            a = im.getchannel("A")
            white = Image.new("RGB", im.size, (255, 255, 255))
            white.paste(im.convert("RGB"), (0, 0), a)
            out = Image.new("RGB", im.size, (1, 2, 3))
            out.paste(white, (0, 0), a.point(lambda v: 255 if v > 90 else 0))
            del bg
            return ImageTk.PhotoImage(out)
        self.frames = []
        for f in (0.55, 0.8, 0.98, 1.06, 1.0):  # a little pop
            im = base.resize((max(1, int(base.width * f)), max(1, int(base.height * f))), Image.LANCZOS)
            self.frames.append((flat(im), im.size))
        w = self.win = tk.Toplevel(root)
        w.overrideredirect(True)
        w.attributes("-topmost", True)
        w.configure(bg=self.KEY)
        try:
            w.attributes("-transparentcolor", self.KEY)
        except tk.TclError:
            pass
        self.lbl = tk.Label(w, bg=self.KEY, bd=0)
        self.lbl.pack()
        l, t, r, b = winutil.monitor_rect_at(x, y)
        self.cx = min(max(x + int(40 * k) + base.width // 2, l + base.width // 2), r - base.width // 2)
        self.cy = min(max(y - base.height // 2, t + base.height // 2), b - base.height // 2)
        w.update_idletasks()
        winutil.make_click_through(w)
        self._frame(0)
        root.after(int(seconds * 1000), self.close)

    def _frame(self, i):
        if i >= len(self.frames):
            return
        photo, (fw, fh) = self.frames[i]
        try:
            self.lbl.config(image=photo)
            self.win.geometry(f"{fw}x{fh}+{self.cx - fw // 2}+{self.cy - fh // 2}")
        except tk.TclError:
            return
        self.root.after(35, lambda: self._frame(i + 1))

    def close(self):
        try:
            self.win.destroy()
        except Exception:
            pass
