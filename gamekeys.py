"""Keys and mouse that GAMES notice.

Most games read the keyboard as hardware scan codes (DirectInput / raw input) and turn the camera from RELATIVE
mouse movement, so the usual "press a virtual key" and "move the pointer to x,y" often do nothing in a game.
This sends real scan codes and relative mouse moves with Windows' SendInput - no extra packages.

Two users:
- hold(): the AI in game mode walks / turns / jumps in short bursts ("hold W for 1.2 s while turning right").
- Controller: voice game controls - "forward", "jump", "turn left", "stop" pressed instantly (no AI, no waiting).
"""
import ctypes
import os
import re
import threading
import time

IS_WIN = os.name == "nt"

# scan codes (set 1); True = extended key
SC = {
    "esc": (0x01, False), "1": (0x02, False), "2": (0x03, False), "3": (0x04, False), "4": (0x05, False),
    "5": (0x06, False), "6": (0x07, False), "7": (0x08, False), "8": (0x09, False), "9": (0x0A, False),
    "0": (0x0B, False), "tab": (0x0F, False), "q": (0x10, False), "w": (0x11, False), "e": (0x12, False),
    "r": (0x13, False), "t": (0x14, False), "y": (0x15, False), "u": (0x16, False), "i": (0x17, False),
    "o": (0x18, False), "p": (0x19, False), "enter": (0x1C, False), "ctrl": (0x1D, False), "a": (0x1E, False),
    "s": (0x1F, False), "d": (0x20, False), "f": (0x21, False), "g": (0x22, False), "h": (0x23, False),
    "j": (0x24, False), "k": (0x25, False), "l": (0x26, False), "shift": (0x2A, False), "z": (0x2C, False),
    "x": (0x2D, False), "c": (0x2E, False), "v": (0x2F, False), "b": (0x30, False), "n": (0x31, False),
    "m": (0x32, False), "alt": (0x38, False), "space": (0x39, False), "f1": (0x3B, False), "f2": (0x3C, False),
    "f3": (0x3D, False), "f4": (0x3E, False), "f5": (0x3F, False), "up": (0x48, True), "left": (0x4B, True),
    "right": (0x4D, True), "down": (0x50, True),
}
ALIASES = {"spacebar": "space", "control": "ctrl", "lshift": "shift", "escape": "esc", "return": "enter",
           "arrowup": "up", "arrowdown": "down", "arrowleft": "left", "arrowright": "right"}

_KEYUP, _SCANCODE, _EXT = 0x0002, 0x0008, 0x0001
_MOVE, _LDOWN, _LUP, _RDOWN, _RUP = 0x0001, 0x0002, 0x0004, 0x0008, 0x0010

if IS_WIN:
    from ctypes import wintypes

    ULONG_PTR = ctypes.c_size_t

    class _KI(ctypes.Structure):
        _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                    ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]

    class _MI(ctypes.Structure):
        _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                    ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]

    class _HI(ctypes.Structure):
        _fields_ = [("uMsg", wintypes.DWORD), ("wParamL", wintypes.WORD), ("wParamH", wintypes.WORD)]

    class _U(ctypes.Union):
        _fields_ = [("ki", _KI), ("mi", _MI), ("hi", _HI)]

    class _INPUT(ctypes.Structure):
        _fields_ = [("type", wintypes.DWORD), ("u", _U)]

    _send = ctypes.windll.user32.SendInput
    _send.argtypes = [wintypes.UINT, ctypes.POINTER(_INPUT), ctypes.c_int]


def _norm(k):
    k = str(k).lower().strip().replace(" ", "")
    return ALIASES.get(k, k)


def _key(k, up):
    if not IS_WIN:
        return
    sc, ext = SC.get(_norm(k), (None, False))
    if sc is None:
        return
    i = _INPUT(type=1)
    i.u.ki = _KI(0, sc, _SCANCODE | (_KEYUP if up else 0) | (_EXT if ext else 0), 0, 0)
    _send(1, ctypes.byref(i), ctypes.sizeof(_INPUT))


def _mouse(flags, dx=0, dy=0):
    if not IS_WIN:
        return
    i = _INPUT(type=0)
    i.u.mi = _MI(int(dx), int(dy), 0, flags, 0, 0)
    _send(1, ctypes.byref(i), ctypes.sizeof(_INPUT))


def down(k):
    _key(k, False)


def up(k):
    _key(k, True)


def tap(k, secs=0.06):
    down(k)
    time.sleep(secs)
    up(k)


def look(dx, dy=0, secs=0.18):
    """Turn the camera: relative mouse movement, spread over a moment so the game sees a smooth turn."""
    steps = max(1, int(secs / 0.01))
    sx, sy = dx / steps, dy / steps
    ax = ay = 0.0
    for _ in range(steps):
        ax += sx
        ay += sy
        mx, my = int(ax), int(ay)
        ax -= mx
        ay -= my
        if mx or my:
            _mouse(_MOVE, mx, my)
        time.sleep(secs / steps)


def click(button="left", secs=0.05):
    d, u = (_LDOWN, _LUP) if button != "right" else (_RDOWN, _RUP)
    _mouse(d)
    time.sleep(secs)
    _mouse(u)


def hold(keys, seconds=0.6, look_x=0, look_y=0, click_btn="", stop=None):
    """Hold keys together for a while (walk, sprint, strafe), turning the camera meanwhile. Always lets go."""
    keys = [_norm(k) for k in (keys or []) if _norm(k) in SC][:4]
    seconds = max(0.05, min(float(seconds or 0.6), 4.0))
    for k in keys:
        down(k)
    try:
        t0 = time.time()
        steps = max(1, int(seconds / 0.02))
        done_x = done_y = 0
        for n in range(1, steps + 1):
            if stop is not None and stop():
                break
            want_x, want_y = int(look_x * n / steps), int(look_y * n / steps)
            if want_x != done_x or want_y != done_y:
                _mouse(_MOVE, want_x - done_x, want_y - done_y)
                done_x, done_y = want_x, want_y
            if click_btn and n == 1:
                click(click_btn)
            time.sleep(max(0.0, t0 + seconds * n / steps - time.time()))
    finally:
        for k in reversed(keys):
            up(k)


# ---------------------------------------------------------------- voice game controls
class Controller:
    """'game controls on' -> short spoken commands are pressed straight away: forward / back / left / right
    (held until 'stop'), run, jump, crouch, turn left / right / around, look up / down, attack, aim, use, reload,
    inventory, 'press <key>'. 'game controls off' ends it and lets go of everything."""

    def __init__(self):
        self.on = False
        self.held = set()
        self.lock = threading.Lock()

    def _hold(self, keys):
        with self.lock:
            for k in list(self.held):
                if k not in keys:
                    up(k)
            for k in keys:
                if k not in self.held:
                    down(k)
            self.held = set(keys)

    def release(self):
        with self.lock:
            for k in list(self.held):
                up(k)
            self.held = set()

    def set_on(self, on):
        self.on = bool(on)
        if not on:
            self.release()

    MOVES = [
        (r"(?:run|sprint)(?: forward)?", ["shift", "w"], "Running."),
        (r"(?:go |walk |move )?(?:forward|ahead|straight)|go|walk|امشي|قدام", ["w"], "Forward."),
        (r"(?:go |walk |move )?(?:back|backwards?|backward)|ورا", ["s"], "Back."),
        (r"(?:go |walk |move |strafe )?left|شمال", ["a"], "Left."),
        (r"(?:go |walk |move |strafe )?right|يمين", ["d"], "Right."),
        (r"forward left", ["w", "a"], "Forward left."),
        (r"forward right", ["w", "d"], "Forward right."),
    ]
    TAPS = [
        (r"jump|اقفز|نط", lambda: tap("space"), "Jump!"),
        (r"crouch|duck|sneak", lambda: tap("ctrl"), "Crouch."),
        (r"turn left", lambda: look(-420), "Turning."),
        (r"turn right", lambda: look(420), "Turning."),
        (r"turn around|look behind( me)?", lambda: look(1200, 0, 0.3), "Turning around."),
        (r"look up", lambda: look(0, -250), "Up."),
        (r"look down", lambda: look(0, 250), "Down."),
        (r"attack|shoot|fire|hit|swing|punch", lambda: click("left"), "Attack!"),
        (r"aim|block", lambda: click("right", 0.4), "Aim."),
        (r"use|interact|open( it)?|pick (it )?up", lambda: tap("e"), "Using it."),
        (r"reload", lambda: tap("r"), "Reload."),
        (r"inventory|bag", lambda: tap("tab"), "Inventory."),
        (r"pause|menu", lambda: tap("esc"), "Paused."),
    ]

    def handle(self, text):
        """The reply text if this was a game command, else None."""
        t = re.sub(r"[^\w\s؀-ۿ]", "", (text or "").lower()).strip()
        t = re.sub(r"^(tin|please|now)\s+", "", t)
        if not t or len(t) > 40:
            return None
        if re.fullmatch(r"stop|halt|wait|freeze|stand still|وقف|استنى", t):
            self.release()
            return "Stopped."
        m = re.fullmatch(r"press ([a-z0-9]+)(?: key)?", t)
        if m and _norm(m.group(1)) in SC:
            threading.Thread(target=tap, args=(m.group(1),), daemon=True).start()
            return f"{m.group(1).upper()}."
        for pat, keys, reply in self.MOVES:
            if re.fullmatch(pat, t):
                self._hold(keys)
                return reply
        for pat, fn, reply in self.TAPS:
            if re.fullmatch(pat, t):
                threading.Thread(target=fn, daemon=True).start()
                return reply
        return None


CONTROLLER = Controller()
