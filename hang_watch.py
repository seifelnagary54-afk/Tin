"""Find out why Tin froze, the next time it does.

A timer on the UI thread beats once a second. If the beat stops for HANG_AFTER_S, a background
thread writes one report with every Python thread's stack (so you can see which call the UI thread
is stuck in) into %APPDATA%\\NixBuddy\\hangs. One report per freeze; nothing leaves the PC.
Diagnostics only - it never kills or restarts anything.
"""
import os
import sys
import threading
import time
import traceback

HANG_AFTER_S = 6.0
KEEP_REPORTS = 10


class HangWatch:
    def __init__(self, root, folder, log=None):
        self.root = root
        self.folder = folder
        self.log = log
        self.last_beat = time.monotonic()
        self._reported = False
        self._stop = threading.Event()
        self._ui_thread = threading.get_ident()

    def start(self):
        self._beat()
        threading.Thread(target=self._watch, name="hang-watch", daemon=True).start()

    def stop(self):
        self._stop.set()

    # UI thread
    def _beat(self):
        self.last_beat = time.monotonic()
        if self._reported and self.log:
            self.log.info("UI thread is responsive again")
        self._reported = False
        if not self._stop.is_set():
            self.root.after(1000, self._beat)

    # background thread
    def _watch(self):
        while not self._stop.wait(1.0):
            stuck = time.monotonic() - self.last_beat
            if stuck >= HANG_AFTER_S and not self._reported:
                self._reported = True
                path = self.write_report(stuck)
                if self.log:
                    self.log.warning("UI thread unresponsive for %.1fs - details in %s", stuck, path)

    def write_report(self, stuck):
        try:
            os.makedirs(self.folder, exist_ok=True)
            path = os.path.join(self.folder, time.strftime("hang-%Y%m%d-%H%M%S.txt"))
            names = {t.ident: t.name for t in threading.enumerate()}
            lines = [f"Tin's window stopped responding for {stuck:.1f}s.\n"]
            for ident, frame in sys._current_frames().items():
                tag = " (UI thread)" if ident == self._ui_thread else ""
                lines.append(f"\n--- {names.get(ident, ident)}{tag} ---\n")
                lines.extend(traceback.format_stack(frame))
            with open(path, "w", encoding="utf-8") as f:
                f.writelines(lines)
            old = sorted(n for n in os.listdir(self.folder) if n.startswith("hang-"))
            for n in old[:-KEEP_REPORTS]:
                try:
                    os.remove(os.path.join(self.folder, n))
                except OSError:
                    pass
            return path
        except Exception:  # noqa: BLE001
            return None
