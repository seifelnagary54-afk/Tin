"""Safe mode after repeated crashes at startup.

Every start writes down that it began. A start that stays up for a minute, or quits normally,
wipes that note again. So two notes left behind mean two starts in a row that died early - most
likely because of something Tin switches on at startup on this PC (the "Hey Tin" listener, the
always-ready mic, the daily brief...).

The third start then runs in safe mode: those extras stay off for that run only (nothing is saved,
so your settings are untouched) and Tin says so. Talking, typing and Settings work as usual.
"""
import json
import os
import time

OK_AFTER_S = 60
SAFE_AFTER = 2  # this many early deaths in a row -> next start is safe mode
# Things switched off in safe mode (read through Settings, never written to disk).
SAFE_OFF = {"wake_word": False, "instant_mic": False, "daily_brief": False, "start_hidden": False}


class StartupGuard:
    def __init__(self, folder):
        self.path = os.path.join(folder, "startup_notes.json")
        self.safe_mode = False

    def _read(self):
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                notes = json.load(f)
            return [n for n in notes if isinstance(n, (int, float))]
        except Exception:  # noqa: BLE001
            return []

    def _write(self, notes):
        try:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            with open(self.path, "w", encoding="utf-8") as f:
                json.dump(notes[-5:], f)
        except Exception:  # noqa: BLE001
            pass

    def begin(self):
        """Call first thing. Returns True when this run should be safe mode."""
        notes = self._read()
        self.safe_mode = len(notes) >= SAFE_AFTER
        self._write(notes + [time.time()])
        return self.safe_mode

    def ok(self):
        """This run is fine (up for a minute, or quitting normally): clear the notes."""
        try:
            os.remove(self.path)
        except OSError:
            pass
