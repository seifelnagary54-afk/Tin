"""Global keyboard shortcuts (work in any app)."""
import sys

from pynput import keyboard

import actions

IS_WIN = sys.platform == "win32"
VK = {"f4": 0x73, "f7": 0x76, "f8": 0x77, "f9": 0x78, "f10": 0x79}
VK_V = 0x56
COMBO_PTT = "ctrl+alt+v"
LALT = "left alt"     # hold the left Alt key on its own to talk
VK_LALT = 0xA4
VK_MASK = 0xE8        # an unused key: tapped while Alt is held so apps don't open their menu bar on release
ALT_HOLD_S = 0.25     # how long Alt must be held alone before it counts as "talk"
WM_KEYDOWN, WM_KEYUP, WM_SYSKEYDOWN, WM_SYSKEYUP = 0x100, 0x101, 0x104, 0x105


class Hotkeys:
    """
    - Hold the push-to-talk key (left Alt by default, or Ctrl+Alt+V / F4 / F7-F10): talk, release to send.
      Left Alt only counts when held on its own, so Alt+Tab, Alt+F4 etc. work as always.
      Tin "swallows" that key so other apps don't react to it.
    - Ctrl+Alt+Space: the small typing bar next to your mouse
    - Ctrl+Alt+Space, Space (tap Space again quickly): the command bar with your history
    - Ctrl+Alt+X: stop Tin immediately
    - Esc: also stops Tin while it is doing something
    """

    def __init__(self, ptt_key, on_ptt_down, on_ptt_up, on_type_box, on_stop, is_busy, on_hands_off=None,
                 on_clip=None, on_watch=None, on_live=None, on_area=None, on_reply=None, on_pin=None, on_quick=None):
        self.on_quick = on_quick or on_type_box
        self._space_ours = False
        self.on_hands_off = on_hands_off or (lambda: None)
        self.on_clip = on_clip
        self.on_watch = on_watch
        self.on_live = on_live
        self.on_area = on_area
        self.on_reply = on_reply
        self.on_pin = on_pin
        self.on_ptt_down = on_ptt_down
        self.on_ptt_up = on_ptt_up
        self.on_type_box = on_type_box
        self.on_stop = on_stop
        self.is_busy = is_busy
        self._ptt_held = False
        self._mods = set()
        self._last_ctrl_space = 0.0
        self._space_held = False
        self._cmd_fired = 0.0
        self._listener = None
        self.set_ptt_key(ptt_key)

    def set_ptt_key(self, name):
        self.lalt = name == LALT
        self._alt_down = False
        self._alt_timer = None
        if self.lalt:
            self.combo_ptt = False
            self.ptt_name, self.ptt_vk, self.ptt_key = LALT, VK_LALT, None
            return
        self.combo_ptt = name == COMBO_PTT or name not in VK
        if self.combo_ptt:
            self.ptt_name, self.ptt_vk, self.ptt_key = COMBO_PTT, VK_V, None
        else:
            self.ptt_name = name
            self.ptt_vk = VK[name]
            self.ptt_key = getattr(keyboard.Key, name, None)

    def _ptt_down(self):
        if not self._ptt_held:
            self._ptt_held = True
            self.on_ptt_down()

    def _ptt_up(self):
        if self._ptt_held:
            self._ptt_held = False
            self.on_ptt_up()

    def start(self):
        kw = {"on_press": self._press, "on_release": self._release}
        if IS_WIN:
            kw["win32_event_filter"] = self._win_filter
        self._listener = keyboard.Listener(**kw)
        self._listener.daemon = True
        self._listener.start()

    def stop(self):
        if self._listener:
            self._listener.stop()

    # ----- left Alt as the talk key -----
    def _arm_alt(self):
        import threading

        self._cancel_alt()
        self._alt_timer = threading.Timer(ALT_HOLD_S, self._alt_fire)
        self._alt_timer.daemon = True
        self._alt_timer.start()

    def _cancel_alt(self):
        t, self._alt_timer = self._alt_timer, None
        if t:
            t.cancel()

    def _alt_fire(self):
        """Alt has been held on its own: start talking (and tell Windows it wasn't a lone Alt press)."""
        self._alt_timer = None
        if not self._alt_down or self._ptt_held:
            return
        try:
            import ctypes

            actions.injecting = True
            ctypes.windll.user32.keybd_event(VK_MASK, 0, 0, 0)
            ctypes.windll.user32.keybd_event(VK_MASK, 0, 2, 0)
        except Exception:  # noqa: BLE001
            pass
        finally:
            actions.injecting = False
        self._ptt_down()

    def _lalt_filter(self, msg, data):
        down = msg in (WM_KEYDOWN, WM_SYSKEYDOWN)
        if data.vkCode == VK_LALT:
            if down:
                if not self._alt_down:  # (Windows repeats the key-down while it's held)
                    self._alt_down = True
                    if "ctrl" not in self._mods:
                        self._arm_alt()
            else:
                self._alt_down = False
                self._cancel_alt()
                if self._ptt_held:
                    self._ptt_up()
            return True  # Alt itself always reaches your apps, so Alt+Tab etc. keep working
        if down and self._alt_down and not self._ptt_held and data.vkCode != VK_MASK:
            self._cancel_alt()  # Alt + another key (Alt+Tab, Alt+F4...): that's a shortcut, not talking
        return None

    # Windows: handle the talk key here so it can be hidden from other apps.
    def _space_filter(self, msg, data):
        """Ctrl+Alt+Space = the small bar next to the mouse; Space again quickly (Ctrl+Alt still held or not)
        = the command bar with your history. Plain Space and Ctrl+Space are left to your apps."""
        import time as _t

        down = msg in (WM_KEYDOWN, WM_SYSKEYDOWN)
        now = _t.time()
        combo = {"ctrl", "alt"} <= self._mods
        recent = self._last_ctrl_space and now - self._last_ctrl_space < 0.45
        quick_second = recent and (combo or not self._mods)
        if down:
            if self._space_ours:
                pass  # held down: Windows repeats the key, ignore
            elif quick_second:
                self._space_ours = True
                self._last_ctrl_space = 0.0
                self.on_type_box()
            elif combo:
                self._space_ours = True
                self._last_ctrl_space = now
                self.on_quick()
            else:
                return True  # an ordinary Space: leave it alone
        else:
            if not self._space_ours:
                return True
            self._space_ours = False
        if self._listener is not None:
            self._listener.suppress_event()  # other apps don't see it (and Alt+Space's window menu doesn't open)
        return False

    def _win_filter(self, msg, data):
        if msg in (WM_KEYDOWN, WM_SYSKEYDOWN) and getattr(self, "on_pattern", None) and not actions.injecting:
            try:  # only these two combinations are counted (for "a faster way" tips) - nothing you type
                if data.vkCode == 0x56 and "ctrl" in self._mods:
                    self.on_pattern("paste")
                elif data.vkCode == 0x09 and "alt" in self._mods:
                    self.on_pattern("alttab")
            except Exception:  # noqa: BLE001
                pass
        if self.lalt and not actions.injecting:
            r = self._lalt_filter(msg, data)
            if r is not None:
                return r
        if data.vkCode == 0x20 and not actions.injecting:
            return self._space_filter(msg, data)
        if data.vkCode != self.ptt_vk or actions.injecting or self.lalt:
            return True
        if self.combo_ptt:
            down = msg in (WM_KEYDOWN, WM_SYSKEYDOWN)
            if down and {"ctrl", "alt"} <= self._mods:
                self._ptt_down()
            elif not down and self._ptt_held:
                self._ptt_up()
            else:
                return True  # a plain V (typing) - leave it alone
            if self._listener is not None:
                self._listener.suppress_event()  # don't let apps see Ctrl+Alt+V (e.g. Office Paste Special)
            return False
        if self._mods & {"alt", "ctrl"} and not self._ptt_held:
            return True  # Alt+F4, Ctrl+F4 etc. keep working normally
        if msg in (WM_KEYDOWN, WM_SYSKEYDOWN):
            if not self._ptt_held:
                self._ptt_held = True
                self.on_ptt_down()
        elif msg in (WM_KEYUP, WM_SYSKEYUP):
            if self._ptt_held:
                self._ptt_held = False
                self.on_ptt_up()
        if self._listener is not None:
            self._listener.suppress_event()
        return False

    @staticmethod
    def _norm(key):
        k = keyboard.Key
        if key in (k.ctrl_l, k.ctrl_r, k.ctrl):
            return "ctrl"
        if key in (k.alt_l, k.alt_r, k.alt, getattr(k, "alt_gr", None)):
            return "alt"
        return None

    @staticmethod
    def _is_char(key, ch, vk):
        if getattr(key, "vk", None) == vk:
            return True
        c = getattr(key, "char", None)
        return bool(c) and c.lower() == ch

    def _press(self, key):
        if actions.injecting:
            return
        m = self._norm(key)
        if m:
            self._mods.add(m)
            return
        combo = {"ctrl", "alt"} <= self._mods
        if not IS_WIN and self.combo_ptt and combo and self._is_char(key, "v", VK_V):
            self._ptt_down()
            return
        if not IS_WIN and not self.combo_ptt and key == self.ptt_key:
            self._ptt_down()
            return
        if key == keyboard.Key.space and combo and not IS_WIN:  # (Windows: done in _space_filter)
            import time as _t

            now = _t.time()
            if now - self._last_ctrl_space < 0.45:  # Ctrl+Alt+Space, Space: the command bar
                self._last_ctrl_space = 0.0
                self.on_type_box()
            else:
                self._last_ctrl_space = now
                self.on_quick()
        elif key == keyboard.Key.space and combo:
            pass
        elif combo and self._is_char(key, "x", 0x58):
            self.on_stop()
        elif combo and self._is_char(key, "c", 0x43) and self.on_clip:
            self.on_clip()
        elif combo and self._is_char(key, "r", 0x52) and self.on_watch:
            self.on_watch()
        elif combo and self._is_char(key, "t", 0x54) and self.on_live:
            self.on_live()
        elif combo and self._is_char(key, "s", 0x53) and self.on_area:
            self.on_area()
        elif combo and self._is_char(key, "e", 0x45) and self.on_reply:
            self.on_reply()
        elif combo and self._is_char(key, "p", 0x50) and self.on_pin:
            self.on_pin()
        elif key == keyboard.Key.esc and self.is_busy() and getattr(self, "esc_stops", lambda: False)():
            self.on_stop()  # Esc only stops Tin in hands-off mode; elsewhere it's left to your apps

    def _release(self, key):
        m = self._norm(key)
        if m:
            self._mods.discard(m)
            if self.lalt:
                return
            if self.combo_ptt and self._ptt_held:
                self._ptt_up()  # let go of Ctrl or Alt = done talking
            return
        if not IS_WIN and self.combo_ptt and self._is_char(key, "v", VK_V):
            self._ptt_up()
        elif not IS_WIN and not self.combo_ptt and key == self.ptt_key:
            self._ptt_up()
