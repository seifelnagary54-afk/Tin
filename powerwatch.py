"""Battery and Wi-Fi saver.

- Battery: a heads-up at 20% and 10% when you're not plugged in. While the battery is low (or Windows'
  battery saver is on) Tin switches to "saver" mode: slower animations and the always-ready mic off, then back to
  normal once you plug in.
- Wi-Fi: a heads-up when the signal is weak (answers will be slow), or when you're offline.

Everything is checked on a background thread every 30-120 s with cheap Windows calls.
"""
import ctypes
import re
import socket
import subprocess
import threading
import time


class _SPS(ctypes.Structure):
    _fields_ = [("ACLineStatus", ctypes.c_ubyte), ("BatteryFlag", ctypes.c_ubyte),
                ("BatteryLifePercent", ctypes.c_ubyte), ("SystemStatusFlag", ctypes.c_ubyte),
                ("BatteryLifeTime", ctypes.c_ulong), ("BatteryFullLifeTime", ctypes.c_ulong)]


def battery():
    """(percent or None, plugged_in, battery_saver_on)."""
    s = _SPS()
    if not ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(s)):
        return None, True, False
    pct = None if s.BatteryLifePercent == 255 or s.BatteryFlag == 128 else int(s.BatteryLifePercent)
    return pct, s.ACLineStatus == 1, bool(s.SystemStatusFlag & 1)


def wifi_signal():
    """Wi-Fi signal in % (None if not on Wi-Fi)."""
    try:
        out = subprocess.run(["netsh", "wlan", "show", "interfaces"], capture_output=True, text=True, timeout=5,
                             creationflags=0x08000000).stdout  # CREATE_NO_WINDOW
    except Exception:  # noqa: BLE001
        return None
    if not re.search(r"\bconnected\b", out, re.I) or re.search(r"disconnected", out, re.I):
        return None
    m = re.search(r"(\d{1,3})\s*%", out)
    return int(m.group(1)) if m else None


def online():
    for host in (("1.1.1.1", 443), ("8.8.8.8", 53)):
        try:
            with socket.create_connection(host, timeout=2.5):
                return True
        except OSError:
            continue
    return False


class PowerWatch:
    def __init__(self, root, say, set_saver, enabled=lambda: True):
        """say(text) shows a message; set_saver(on) turns Tin's power-saving on/off."""
        self.root, self.say, self.set_saver, self.enabled = root, say, set_saver, enabled
        self.saver = False
        self._warned = set()
        self._last_wifi_note = 0.0
        self._was_online = True
        self._q = []
        threading.Thread(target=self._loop, daemon=True).start()
        self._pump()

    def _loop(self):
        n = 0
        while True:
            time.sleep(30)
            n += 1
            try:
                if not self.enabled():
                    if self.saver:
                        self._q.append(("saver", False))
                        self.saver = False
                    continue
                pct, plugged, saver_on = battery()
                if pct is not None:
                    if plugged:
                        self._warned.clear()
                    else:
                        for lvl in (20, 10):
                            if pct <= lvl and lvl not in self._warned:
                                self._warned.add(lvl)
                                self._q.append(("say", f"Battery at {pct}% - plug in soon. I've switched to "
                                                       "battery-saving mode." if lvl == 20 else
                                                       f"Battery very low ({pct}%). Save your work and plug in."))
                    low = (not plugged) and (saver_on or pct <= 20)
                    if low != self.saver:
                        self.saver = low
                        self._q.append(("saver", low))
                if n % 4 == 0:  # every ~2 minutes: the network
                    up = online()
                    if not up and self._was_online:
                        self._q.append(("say", "You're offline - online answers and voices won't work until the "
                                               "internet is back."))
                    elif up and not self._was_online:
                        self._q.append(("say", "Back online."))
                    self._was_online = up
                    sig = wifi_signal() if up else None
                    if sig is not None and sig < 35 and time.time() - self._last_wifi_note > 20 * 60:
                        self._last_wifi_note = time.time()
                        self._q.append(("say", f"Your Wi-Fi is weak ({sig}%) - my answers may be slow. Moving "
                                               "closer to the router helps."))
            except Exception:  # noqa: BLE001
                continue

    def _pump(self):
        try:
            while self._q:
                kind, val = self._q.pop(0)
                if kind == "say":
                    self.say(val)
                else:
                    self.set_saver(val)
        except Exception:  # noqa: BLE001
            pass
        self.root.after(500, self._pump)
