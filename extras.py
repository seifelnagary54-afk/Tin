"""Three background helpers:

WatchMe        - records what you do (clicks, typing, keys, which window) so Tin can turn it into a routine.
LiveTranslate  - every few seconds, translates foreign text on your screen into subtitles at the bottom.
WakeWord       - listens for "Hey Tin, ..." so you can talk without holding keys (off by default).
"""
import re
import threading
import time


# ====================================================================== watch me
def _element_under(x, y):
    """Name and type of the button/field under the mouse (Windows UI Automation). '' if unknown."""
    try:
        import comtypes.client
        from ctypes import wintypes

        comtypes.client.GetModule("UIAutomationCore.dll")
        from comtypes.gen.UIAutomationClient import CUIAutomation, IUIAutomation

        ua = comtypes.client.CreateObject(CUIAutomation, interface=IUIAutomation)
        el = ua.ElementFromPoint(wintypes.POINT(int(x), int(y)))
        name = (el.CurrentName or "").strip()
        kind = (el.CurrentLocalizedControlType or "").strip()
        return f"{kind} '{name}'" if name else kind
    except Exception:
        return ""


def _window_title():
    try:
        import pygetwindow as gw

        return (gw.getActiveWindowTitle() or "").strip()
    except Exception:
        return ""


class WatchMe:
    def __init__(self):
        self.recording = False
        self.events = []
        self._typed = ""
        self._mods = set()
        self._ml = self._kl = None
        self._lock = threading.Lock()
        self.started = 0.0

    def start(self):
        from pynput import keyboard, mouse

        self.events, self._typed, self._mods = [], "", set()
        self.recording = True
        self.started = time.time()
        self._ml = mouse.Listener(on_click=self._click, on_scroll=self._scroll)
        self._kl = keyboard.Listener(on_press=self._press, on_release=self._release)
        for lst in (self._ml, self._kl):
            lst.daemon = True
            lst.start()

    def stop(self):
        self.recording = False
        for lst in (self._ml, self._kl):
            try:
                lst.stop()
            except Exception:
                pass
        self._flush()
        return list(self.events)

    def _add(self, text):
        with self._lock:
            if self.events and self.events[-1] == text:
                return
            self.events.append(text)
            del self.events[:-300]

    def _flush(self):
        if self._typed:
            self._add(f'typed "{self._typed}"')
            self._typed = ""

    def _click(self, x, y, button, pressed):
        if not pressed or not self.recording:
            return
        self._flush()
        what = _element_under(x, y)
        win = _window_title()
        side = "right-clicked" if "right" in str(button) else "clicked"
        self._add(f"{side} {what or f'at ({x}, {y})'}" + (f" in window '{win}'" if win else ""))

    def _scroll(self, x, y, dx, dy):
        if self.recording:
            self._flush()
            self._add("scrolled " + ("down" if dy < 0 else "up"))

    def _press(self, key):
        if not self.recording:
            return
        from pynput import keyboard

        k = keyboard.Key
        if key in (k.ctrl_l, k.ctrl_r, k.ctrl):
            self._mods.add("ctrl")
            return
        if key in (k.alt_l, k.alt_r, k.alt, getattr(k, "alt_gr", None)):
            self._mods.add("alt")
            return
        if key in (k.shift, k.shift_l, k.shift_r):
            return
        ch = getattr(key, "char", None)
        if ch and not self._mods:
            self._typed += ch
            return
        if key == k.backspace and self._typed:
            self._typed = self._typed[:-1]
            return
        if key == k.space and not self._mods:
            self._typed += " "
            return
        self._flush()
        name = ch or str(key).replace("Key.", "")
        if "ctrl" in self._mods and "alt" in self._mods:
            return  # Tin's own shortcuts
        self._add("pressed " + "+".join(sorted(self._mods) + [name]))

    def _release(self, key):
        from pynput import keyboard

        k = keyboard.Key
        if key in (k.ctrl_l, k.ctrl_r, k.ctrl):
            self._mods.discard("ctrl")
        elif key in (k.alt_l, k.alt_r, k.alt, getattr(k, "alt_gr", None)):
            self._mods.discard("alt")


# ====================================================================== live translation
class LiveTranslate:
    """Subtitles of the foreign-language text on screen. Stops by itself after a few minutes."""

    INTERVAL = 5.0
    MAX_MINUTES = 5

    def __init__(self, app):
        self.app = app
        self.on = False
        self._win = None
        self._gen = 0

    def toggle(self, target="English"):
        (self.stop if self.on else lambda: self.start(target))()

    def start(self, target="English"):
        self.on = True
        self._gen += 1
        self.target = target
        self._show("Live translation on - looking at your screen…")
        threading.Thread(target=self._loop, args=(self._gen,), daemon=True).start()

    def stop(self):
        self.on = False
        self._gen += 1
        self.app.q.put(("call", self._hide))

    def _loop(self, gen):
        import actions

        end = time.time() + self.MAX_MINUTES * 60
        last_sig = None
        while self.on and gen == self._gen and time.time() < end:
            try:
                img, _origin = actions._grab_monitor()
                sig = img.convert("L").resize((48, 27))
                if last_sig is None or actions.changed(last_sig, sig, 2.0):
                    last_sig = sig
                    text = self._translate(img)
                    if gen != self._gen:
                        return
                    if text and text.strip().upper() != "NONE":
                        self.app.q.put(("call", lambda t=text: self._show(t)))
            except Exception as e:  # noqa: BLE001
                self.app.q.put(("call", lambda e=e: self._show(f"Translation paused: {str(e)[:80]}")))
                time.sleep(8)
            for _ in range(int(self.INTERVAL * 10)):
                if not self.on or gen != self._gen:
                    return
                time.sleep(0.1)
        if gen == self._gen:
            self.stop()

    def _translate(self, img):
        import base64
        import io

        im = img.convert("RGB")
        im.thumbnail((1280, 1280))
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=70)
        agent = self.app.agent
        resp = agent.client().messages.create(
            model=agent.settings.active_model, max_tokens=300,
            system=(f"You translate the screen for the user. Find the main text on the screen that is NOT in "
                    f"{self.target} (a video's subtitles, a message, an article) and translate it into {self.target}. "
                    f"Reply with ONLY the translation, at most 3 short lines. If there is no such text, reply NONE."),
            messages=[{"role": "user", "content": [
                {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                             "data": base64.b64encode(buf.getvalue()).decode("ascii")}},
                {"type": "text", "text": "Translate the foreign text on this screen."}]}])
        return "".join(b.get("text", "") if isinstance(b, dict) else getattr(b, "text", "")
                       for b in resp.content).strip()

    # ----- subtitle bar (UI thread) -----
    def _show(self, text):
        import tkinter as tk

        import winutil

        if not self.on:
            return
        k = winutil.dpi_scale()
        if self._win is None:
            w = self._win = tk.Toplevel(self.app.root)
            w.overrideredirect(True)
            w.attributes("-topmost", True)
            w.attributes("-alpha", 0.92)
            w.configure(bg="#0E0F12")
            self._lbl = tk.Label(w, text="", bg="#0E0F12", fg="#F2F3F5", font=("Segoe UI Semibold", 13),
                                 wraplength=int(900 * k), justify="center", padx=18, pady=10)
            self._lbl.pack()
            tk.Label(w, text="Live translation · Ctrl+Alt+T to stop", bg="#0E0F12", fg="#8B8E96",
                     font=("Segoe UI", 8)).pack(pady=(0, 6))
            w.update_idletasks()
            winutil.make_click_through(w)
            winutil.exclude_from_capture(w)
        self._lbl.config(text=text)
        w = self._win
        w.update_idletasks()
        mx, my = winutil.cursor_pos()
        l, t, r, b = winutil.monitor_rect_at(mx, my)
        ww, wh = w.winfo_reqwidth(), w.winfo_reqheight()
        w.geometry(f"+{l + (r - l - ww) // 2}+{b - wh - int(70 * k)}")
        w.deiconify()

    def _hide(self):
        if self._win is not None:
            try:
                self._win.destroy()
            except Exception:
                pass
            self._win = None


# ====================================================================== wake word
WAKE = re.compile(r"^\W*(?:(?:hey|hi|ok|okay|hello|yo)\W*(?:tin|tim|ten|tinn|teen|tine|tyn|thin)|tin)\b\W*(.*)$",
                  re.I)


class WakeWord:
    """Listens for speech; anything starting with "Hey Tin" (or just "Tin") is sent to Tin.

    Short bursts of sound are checked with Google's free speech service; everything else is ignored and
    nothing is stored. Pauses while Tin itself is speaking or you're holding the talk key."""

    def __init__(self, app):
        self.app = app
        self.on = False
        self._stream = None
        self._gen = 0

    def set(self, on):
        if on and not self.on:
            self.on = True
            self._gen += 1
            threading.Thread(target=self._loop, args=(self._gen,), daemon=True).start()
        elif not on:
            self.on = False
            self._gen += 1

    def _busy(self):
        a = self.app
        try:
            return a.recorder.recording or a.island.state in ("speaking", "listening") or a.agent.busy
        except Exception:
            return False

    def _loop(self, gen):
        import numpy as np
        import sounddevice as sd

        from voice import SAMPLE_RATE

        block = SAMPLE_RATE // 10
        floor = 300.0
        frames, speaking, quiet = [], False, 0
        self._arm_until = 0.0
        try:
            stream = sd.RawInputStream(samplerate=SAMPLE_RATE, channels=1, dtype="int16", blocksize=block)
            stream.start()
        except Exception as e:  # noqa: BLE001
            self.app.q.put(("error", f"Hey Tin couldn't use the microphone: {e}"))
            self.on = False
            return
        try:
            while self.on and gen == self._gen:
                data, _ = stream.read(block)
                data = bytes(data)
                if self._busy():
                    frames, speaking, quiet = [], False, 0
                    continue
                rms = float(np.sqrt(np.mean(np.frombuffer(data, dtype=np.int16).astype(np.float32) ** 2)) or 0)
                if not speaking:
                    floor = floor * 0.97 + min(rms, floor * 3) * 0.03
                    if rms > max(450.0, floor * 3.2):
                        speaking, frames, quiet = True, [data], 0
                    continue
                frames.append(data)
                quiet = quiet + 1 if rms < max(380.0, floor * 2.2) else 0
                if quiet >= 8 or len(frames) >= 70:  # 0.8 s of silence, or 7 s max
                    pcm = b"".join(frames)
                    speaking, frames = False, []
                    if len(pcm) < SAMPLE_RATE * 2 * 0.5:
                        continue
                    armed = time.time() < self._arm_until
                    threading.Thread(target=self._check, args=(pcm, armed), daemon=True).start()
        finally:
            try:
                stream.stop()
                stream.close()
            except Exception:
                pass

    def _check(self, pcm, armed):
        from voice import transcribe

        try:
            text = transcribe(pcm, self.app.settings["voice_lang"])  # free Google service: no AI quota used
        except Exception:
            return
        if not text:
            return
        if armed:
            self._arm_until = 0.0
            self.app.q.put(("call", lambda: self.app.ask(text)))
            return
        m = WAKE.match(text)
        if not m:
            return
        rest = m.group(1).strip()
        if rest:
            self.app.q.put(("call", lambda: self.app.ask(rest)))
        else:  # just "Hey Tin": the next thing you say is the question
            self._arm_until = time.time() + 6
            self.app.q.put(("call", lambda: self.app.bubble.say("Yes? I'm listening…", 5)))
