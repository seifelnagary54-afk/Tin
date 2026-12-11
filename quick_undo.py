"""Undo for a few seconds: after an action that can be put back, Tin keeps one way back.

Only the latest action counts, and only for FRESH_S seconds. Say "undo that" (or "undo") soon
after, and Tin reverses it. Anything else that changes the PC drops the old way back, so "undo"
never reverses something older than you expect.
"""
import threading
import time

FRESH_S = 30


class QuickUndo:
    def __init__(self):
        self._lock = threading.Lock()
        self._last = None  # (when, label, fn)

    def note(self, label, fn):
        """Remember how to reverse the action that just worked."""
        with self._lock:
            self._last = (time.time(), label, fn)

    def drop(self):
        """Something else changed the PC: the old way back no longer applies."""
        with self._lock:
            self._last = None

    def available(self):
        with self._lock:
            return bool(self._last and time.time() - self._last[0] <= FRESH_S)

    def take(self):
        """The way back, once: (label, fn), or None when there is none or it's too old."""
        with self._lock:
            last, self._last = self._last, None
        if not last or time.time() - last[0] > FRESH_S:
            return None
        return last[1], last[2]


UNDO = QuickUndo()


def recipe(name, inp, before_hwnd=None):
    """How to reverse tool `name` with input `inp`, or None if it can't be safely put back."""
    if name == "type_text" and inp.get("text"):
        def undo_typing():
            import actions
            import winutil

            if before_hwnd and winutil.foreground_window() != before_hwnd:
                return "The window you typed in isn't in front any more, so I left it alone."
            actions.press_keys(["ctrl", "z"])
            return "Undid the typing."
        return "typing", undo_typing
    if name == "media":
        action = inp.get("action")
        flip = {"volume_up": "volume_down", "volume_down": "volume_up", "mute": "mute"}.get(action)
        if flip:
            def undo_media():
                import tools_extra

                tools_extra.media(flip, inp.get("times"))
                return "Put the volume back."
            return "volume", undo_media
    if name in ("draw", "whiteboard", "pin_note"):
        return None  # display only: nothing on the PC changed
    return None
