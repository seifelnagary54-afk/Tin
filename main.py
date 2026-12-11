"""Tin - an AI assistant that sits next to your mouse.

Run:  pythonw main.py
"""
import datetime
import logging
import os
import queue
import re
import sys
import threading
import time
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import winutil  # noqa: E402

winutil.set_dpi_aware()  # must happen before any window is created

import tkinter as tk  # noqa: E402

import config  # noqa: E402
from agent import Agent, friendly_error  # noqa: E402
from theme import C  # noqa: E402

os.makedirs(config.APP_DIR, exist_ok=True)
logging.basicConfig(filename=config.LOG_PATH, level=logging.INFO,
                    format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("nix")


class _HideSecrets(logging.Filter):
    """Never write API keys or tokens into the log file, even inside error messages."""

    import re as _re

    PAT = _re.compile(r"(?<![A-Za-z])(cfut_|gsk_|sk-ant-|sk-or-|sk-|AIza|AQ\.)[A-Za-z0-9_\-\.]{8,}")

    def filter(self, record):
        try:
            msg = record.getMessage()
            clean = self.PAT.sub(lambda m: m.group(1) + "…(hidden)", msg)
            if clean != msg:
                record.msg, record.args = clean, ()
        except Exception:  # noqa: BLE001
            pass
        return True


for _h in logging.getLogger().handlers:
    _h.addFilter(_HideSecrets())

try:  # if Tin ever crashes hard (inside Windows/sound/graphics code), write where it happened to crash.txt
    import faulthandler

    _crash_file = open(os.path.join(config.APP_DIR, "crash.txt"), "a", encoding="utf-8")
    _crash_file.write(f"\n--- Tin started {datetime.datetime.now():%Y-%m-%d %H:%M:%S} ---\n")
    _crash_file.flush()
    faulthandler.enable(file=_crash_file, all_threads=True)
except Exception:  # noqa: BLE001
    pass


def _thread_error(args):
    log.error("thread crashed: %s", "".join(traceback.format_exception(args.exc_type, args.exc_value,
                                                                         args.exc_traceback)))


threading.excepthook = _thread_error
APP_ID = "NixBuddy.Nix.Assistant"  # unchanged since the rename, so the pinned taskbar icon keeps working


class App:
    def __init__(self):
        from startup_guard import SAFE_OFF, StartupGuard

        self.guard = StartupGuard(config.APP_DIR)
        self.safe_mode = self.guard.begin()
        self.settings = config.Settings()
        if self.safe_mode:
            log.warning("Two starts in a row ended early - running in safe mode")
            self.settings.forced.update(SAFE_OFF)
        if not self.settings.get("left_alt_set"):  # one time: talk with the left Alt key
            self.settings["ptt_key"] = "left alt"
            self.settings["left_alt_set"] = True
            try:
                self.settings.save()
            except Exception:  # noqa: BLE001
                pass
        try:
            import theme as _theme

            _theme.apply_theme(self.settings["theme"])  # colours, before any window is made
        except Exception:  # noqa: BLE001
            pass
        if not self.settings.get("lang_en_default_set"):  # one time: English only - add Arabic yourself in Settings
            if self.settings.get("voice_lang") == "ar-EG":
                self.settings["voice_lang"] = "en-US"
            self.settings["lang_en_default_set"] = True
            try:
                self.settings.save()
            except Exception:  # noqa: BLE001
                pass
        if not self.settings.get("onyx_set"):  # one time: the clean black look (no blue glow)
            if self.settings.get("theme") in ("navy", None, ""):
                self.settings["theme"] = "onyx"
            self.settings["onyx_set"] = True
            try:
                self.settings.save()
            except Exception:  # noqa: BLE001
                pass
        if not self.settings.get("edge_voice_set"):  # one time: the steady natural voice (no daily limit)
            male = self.settings.get("natural_voice", "Kore") in ("Charon", "Orus", "Puck", "Fenrir")
            if self.settings.get("voice_engine") in ("natural", "windows"):
                self.settings["voice_engine"] = "edge"
                self.settings["edge_voice"] = "guy" if male else "warm"
            self.settings["edge_voice_set"] = True
            try:
                self.settings.save()
            except Exception:  # noqa: BLE001
                pass
        if not self.settings.get("icon_blue_set"):  # one time: match the new blue app icon
            self.settings["accent"] = "blue"
            self.settings["icon_blue_set"] = True
            try:
                self.settings.save()
            except Exception:  # noqa: BLE001
                pass
        try:
            import theme

            theme.apply(self.settings["accent"], bool(self.settings["light_mode"]))
        except Exception:  # noqa: BLE001
            pass
        self.root = tk.Tk()
        self.icon_path = os.path.join(HERE, "assets", "tin_dark.ico")
        self.q = queue.Queue()  # messages from background threads to the UI thread
        self.hands_off = False
        self.timers = []
        self._timers_lock = threading.Lock()
        winutil.restore_cursor(force=True)  # in case a previous run ended while the pointer was hidden
        import atexit

        atexit.register(lambda: winutil.restore_cursor(force=True))

        from widgets import setup_ttk

        setup_ttk(self.root)

        from overlay import Bubble, Buddy, QuickBox
        from ui_main import MainWindow
        from voice import Recorder, Speaker

        self.speaker = Speaker()
        from voice import EdgeVoice, NaturalVoice

        self.natural = NaturalVoice()
        self.edge = EdgeVoice()
        try:
            import voice as _voice

            _voice.stream_ok()  # get the smooth streaming player ready (installs a 1 MB part once if missing)
        except Exception:  # noqa: BLE001
            pass
        # One-time: move people already set to the old default over to the nicer neural voice,
        # but only if edge-tts is actually installed so it won't leave them silent.
        if not self.settings.get("edge_default_set"):
            if self.edge.available and self.settings["voice_engine"] in ("natural", "windows") \
                    and not self.settings.key_for("gemini"):
                self.settings["voice_engine"] = "edge"
            self.settings["edge_default_set"] = True
            self.settings.save()
        self.recorder = Recorder(keep_open=bool(self.settings["instant_mic"]), device=self.settings["mic_device"])
        self.window = MainWindow(self)
        self.buddy = Buddy(self.root, self.settings["skin"])
        self.buddy.set_size(self.settings["buddy_size"], self.settings["buddy_gap"])
        self.bubble = Bubble(self.root, self.buddy, self.show_window)
        from overlay import AppAura

        self.aura = AppAura(self.root, self.buddy)  # the glow round the app Tin works in / stands on
        self.quickbox = QuickBox(self.root, self.buddy, self.ask)
        from overlay import Board

        self.board = Board(self.root)
        from island import Island
        from whiteboard import WhiteboardWindow

        self.whiteboard = WhiteboardWindow(self.root)
        self.whiteboard.on_say = self._lesson_say
        self.whiteboard.say_left = self._say_left
        self.whiteboard.settings = self.settings  # (for making pictures)
        self.whiteboard.on_progress = self._board_progress
        import jobs as _jobs

        self.jobs = _jobs.Jobs(self)                           # background jobs (research, dashboards, apps...)
        self.root.after(20000, self._schedule_tick)            # routines that run at set times
        self.whiteboard.on_ask = lambda q: self.ask(q)          # a part on the board was clicked
        self.whiteboard.on_ask_image = self.ask_about_image     # "ask about what I marked" with the pen
        self.whiteboard.on_done = self._review_board            # Tin checks its own 3D drawings once
        from pen import Pen

        self.pen = Pen(self.root)
        try:  # learning your habits (asks before using anything) + dropping files on the bar
            import learn
            import pdfsolve

            self.habits = learn.Habits(self, enabled=lambda: bool(self.settings["learn_habits"]))
            self.root.after(1500, lambda: pdfsolve.accept_drops(self.island.win,
                                                                lambda paths: pdfsolve.on_drop(self, paths)))
        except Exception as e:  # noqa: BLE001
            self.log_exc(e)
        try:
            from meetings import Meetings

            self.meetings = Meetings()  # 📅 countdown on the island 5 minutes before a meeting
        except Exception as e:  # noqa: BLE001
            self.log_exc(e)
        try:
            import smart

            self.ctx = smart.AppContext()  # which app you're in (so answers fit it)
            self.tips = smart.TipWatch(self, self.ctx, enabled=lambda: bool(self.settings["tips"]))
            self.prayers = smart.PrayerNudge(self.settings, enabled=lambda: bool(self.settings["prayer_nudges"]))
        except Exception as e:  # noqa: BLE001
            self.log_exc(e)
        try:
            from errorwatch import ErrorWatch
            from powerwatch import PowerWatch

            self.errorwatch = ErrorWatch(self.root, lambda q: self.ask(q),
                                         enabled=lambda: bool(self.settings["error_helper"])
                                         and not self.settings["stealth_mode"])
            self.powerwatch = PowerWatch(self.root, self._note, self._power_saver,
                                         enabled=lambda: bool(self.settings["power_tips"]))
        except Exception as e:  # noqa: BLE001
            self.log_exc(e)
        self.island = Island(self.root, {
            "chat": self.show_window,
            "pen": self.open_pen,
            "board": self.whiteboard.open_last,
            "clear": self.clear_drawings,
            "stop": self.stop,
            "quit": self.quit,
            "settings": self.open_settings,
            "pos": lambda: self.settings["island_pos"],
            "xy": lambda: self.settings["island_xy"],
            "set_xy": self._island_moved,
            "talk": self.toggle_mic,
            "paste": self._paste_on_bar,
            "mic_level": lambda: getattr(self.recorder, "level", 0.0),
            "explain": lambda: self.quick("explain"),
            "translate": lambda: self.quick("translate"),
            "summary": lambda: self.quick("summary"),
            "record": self.toggle_watch,
            "timer_left": self.timer_left,
            "meeting": self._countdown,
            "explain": self.explain_screen,
            "cancel_timer": lambda: (self.cancel_timers(), self.bubble.say("Timer cancelled.", 3)),
        })
        self.tray = None
        try:
            from tray import Tray

            ptt = lambda: self.settings["ptt_key"].upper()  # noqa: E731
            self.tray = Tray(self.icon_path, post=lambda fn: self.q.put(("call", fn)), on_open=self.show_window,
                             menu=self._tray_menu)
            # Kept short: everything else is a shortcut away, or just ask Tin.
            self.tray_base_menu = [
                ("Ask Tin…", self.show_window, None),
                None,
                ("Pen - draw on screen", self.open_pen, None),
                ("Whiteboard", self.whiteboard.open_last, None),
                ("Settings", self.open_settings, None),
                ("How to use Tin", self.open_tutorial, None),
                None,
                ("Quit Tin", self.quit, None),
            ]
        except Exception as e:  # noqa: BLE001
            self.log_exc(e)
        self.agent = Agent(self.settings, UiBridge(self))
        from commandbar import Card, CommandBar
        from extras import LiveTranslate, WakeWord, WatchMe

        self.cmdbar = CommandBar(self)
        self.card = Card(self.root)
        from features import AreaCapture, Pins

        self.pins = Pins(self.root)
        self.area = AreaCapture(self)

        self.watch = WatchMe()
        self.live = LiveTranslate(self)
        self.wake = WakeWord(self)
        self.hotkeys = None
        self._start_hotkeys()
        self._start_scroll_watch()
        if self.settings["wake_word"]:
            self.wake.set(True)
        self.root.after(4000, self.daily_brief)
        self.apply_settings()

        self.root.report_callback_exception = lambda *a: self.log_exc(a[1])
        self.root.after(30, self._pump)
        self.root.after(self._GUARD_OK_MS, self.guard.ok)  # up for a minute: this start is fine
        try:
            from hang_watch import HangWatch

            self.hang_watch = HangWatch(self.root, os.path.join(config.APP_DIR, "hangs"), log)
            self.hang_watch.start()
        except Exception as e:  # noqa: BLE001
            self.hang_watch = None
            self.log_exc(e)

        # No main window: Tin is the face by your mouse, the island, and pop-ups. (Settings opens on its own.)
        self.root.withdraw()
        if not self.settings["onboarded"]:
            self.root.after(400, self.open_tutorial)
        elif self.safe_mode:
            self.root.after(800, lambda: self.bubble.say(
                "Tin closed unexpectedly twice, so this time it started in safe mode: \"Hey Tin\", the "
                "always-ready mic and the daily brief are off for now. Everything else works.", 9))
        else:
            self.root.after(800, self.buddy.hello)  # a quiet hello - no startup chatter

        def _warm_find():
            try:
                import applearn

                applearn.warm()  # the list of installed apps, for "open ..." (read once, in the background)
            except Exception:  # noqa: BLE001
                pass
            try:
                import screenfind

                screenfind.warm()  # ready to find exact positions on screen (highlights, arrows)
            except Exception:  # noqa: BLE001
                pass
        threading.Thread(target=_warm_find, daemon=True).start()

    _GUARD_OK_MS = 60_000

    # ---------- setup ----------
    def _start_hotkeys(self):
        try:
            from hotkeys import Hotkeys

            self.hotkeys = Hotkeys(
                self.settings["ptt_key"],
                on_ptt_down=lambda: self.q.put(("ptt_down",)),
                on_ptt_up=lambda: self.q.put(("ptt_up",)),
                on_type_box=lambda: self.q.put(("type_box",)),
                on_quick=lambda: self.q.put(("call", self.quickbox.open)),
                on_stop=lambda: self.q.put(("stop",)),
                is_busy=lambda: self.agent.busy,
                on_clip=lambda: self.q.put(("call", self.clip_helper)),
                on_watch=lambda: self.q.put(("call", self.toggle_watch)),
                on_live=lambda: self.q.put(("call", self.toggle_live)),
                on_area=lambda: self.q.put(("call", self.area.start)),
                on_reply=lambda: self.q.put(("call", self.smart_reply)),
                on_pin=lambda: self.q.put(("call", self.pin_selection)),
            )
            self.hotkeys.esc_stops = lambda: self.hands_off
            if hasattr(self, "tips"):
                self.hotkeys.on_pattern = self.tips.on_key
            self.hotkeys.start()
        except Exception as e:  # noqa: BLE001
            self.log_exc(e)
            self.window.add("error", "Keyboard shortcuts couldn't start. You can still use the chat window.")

    def apply_settings(self):
        if self.hotkeys:
            self.hotkeys.set_ptt_key(self.settings["ptt_key"])
        self.buddy.set_skin(self.settings["skin"])
        self.buddy.set_size(self.settings["buddy_size"], self.settings["buddy_gap"])
        self.buddy.show(bool(self.settings["buddy_visible"]) and not self.settings["mini_mode"])
        self.apply_stealth()
        if hasattr(self, "island"):
            self.island.show(bool(self.settings["show_island"]))
            self.island.reposition()
        self.apply_stealth()
        try:
            self.wake.set(bool(self.settings["wake_word"]))
        except Exception as e:  # noqa: BLE001
            self.log_exc(e)
        try:
            self.recorder.set_keep_open(bool(self.settings["instant_mic"]))
            self.recorder.set_device(self.settings["mic_device"])
        except Exception as e:  # noqa: BLE001
            self.log_exc(e)
        self.window.apply_settings()

    # ---------- UI thread pump ----------
    def _pump(self):
        try:
            while True:
                msg = self.q.get_nowait()
                try:
                    self._handle(*msg)
                except Exception as e:  # noqa: BLE001
                    self.log_exc(e)
        except queue.Empty:
            pass
        self.root.after(30, self._pump)

    def _handle(self, kind, *args):
        if kind == "state":
            self._auto_perch(args[0])
            self.buddy.set_state(args[0])
            self._mini_mode(args[0])
            self.window.set_state(args[0])
            self.island.set_state(args[0])
        elif kind == "say":
            text, final = args
            self._said_n = getattr(self, "_said_n", 0) + 1
            self.window.add("pip", text)
            self.bubble.say(text)
            if final:
                self.buddy.celebrate()
            if final and getattr(self, "_voice_turn", False) and self.settings["keep_listening"]:
                self.root.after(600, self._followup_wait)
            if final and (not self.settings["speak_answers"] or self.settings["stealth_mode"]):
                # no voice: show the words now. With a voice, they show word by word once it really starts
                # (starting them early made the caption run ahead of the voice)
                self.island.caption_speak(text, max(2.0, len(text) / 15.0))
            if final and self.settings["speak_answers"]:
                self.speak_answer(text)
            elif not final:
                import re as _re

                filler = _re.match(r"^\W*(ok(ay)?|sure|alright|got it)?[,.! ]*(one|just a|wait (a|one)?|hold on|give me a)?\s*"
                                   r"(sec(ond)?|moment|minute)?[,.!… ]*(let me|i'?ll|i will|i'?m going to|checking|looking|"
                                   r"wait|one sec|on it)\b", text, _re.I)
                if not (filler and len(text) < 90):  # "One sec, let me look..." - not worth saying out loud
                    self.narrate(text, limit=200)
            else:
                self.buddy.talk(min(3.0, 0.6 + len(text) / 40.0))
        elif kind == "error":
            self.window.add("error", args[0])
            self.bubble.say(args[0], 8)
            self.buddy.set_state("error")
        elif kind == "log":
            self.window.add("action", args[0])
            self.island.set_detail(args[0])
            self.narrate(args[0])
        elif kind == "point":
            x, y, lbl = args
            self.buddy.point(x, y)
            if lbl:
                self.bubble.say(lbl, 3)
        elif kind == "confirm":
            desc, holder, ev = args
            self.window.add("action", f"? {desc}")

            def answered(ok):
                holder.append(ok)
                ev.set()
                self.window.add("action", "  ✓ allowed" if ok else "  ✗ not allowed")

            self.bubble.ask(f"Can I do this?\n{desc}", answered)
        elif kind == "ptt_down":
            self.start_listening()
            self.agent.prewarm()
        elif kind == "ptt_up":
            self.stop_listening()
        elif kind == "type_box":
            self.quickbox.close()  # (Ctrl+Alt+Space, Space: the small bar becomes the command bar)
            self.cmdbar.open()
        elif kind == "stop":
            self.stop()
        elif kind == "whiteboard":
            self.whiteboard.play(args[0])
            self.narrate("Drawing it on the whiteboard.")
        elif kind == "draw":
            shapes = args[0]
            if shapes and self.pen.active and any(sh.get("type") == "sketch" for sh in shapes):
                for sh in [x for x in shapes if x.get("type") == "sketch"]:
                    self.pen.add_sketch(sh)  # into your pen drawing: undo / draw over it
                shapes = [x for x in shapes if x.get("type") != "sketch"]
            if shapes:
                self.board.draw(shapes)
            elif not args[0]:  # "clear the drawings"
                self.board.clear()
                if self.pen.active:
                    self.pen.clear()
        elif kind == "call":
            args[0]()

    # ---------- actions ----------
    QUIET = __import__("re").compile(
        r"^\W*(?:(?:ok(?:ay)?|tin|hey tin|please|just)\W+)*(?:shut up|be quiet|quiet|stop talking|stop it|stop|"
        r"enough|that'?s enough|shush|shh+|silence|stop listening|go away|nevermind|never mind|cancel|"
        r"اسكت|بس|خلاص|كفاية)(?:\W+(?:please|tin|now|man|bro|already))*\W*$", __import__("re").I)

    def ask(self, text, selection="", by_voice=False):
        if not selection and self.QUIET.match(text or ""):
            # "shut up" / "stop" / "enough": go quiet right now - no AI, no reply, stop listening for follow-ups
            self.stop()
            self._cancel_followup()
            try:
                self.island.caption_clear()
                self.window.set_state("idle")
                self.buddy.set_state("idle")
            except Exception:  # noqa: BLE001
                pass
            return
        self._voice_turn = by_voice  # (a spoken question gets a few seconds of "keep listening" after the answer)
        if self.settings["learn_habits"] and len(text) < 400 and "\n" not in text:
            try:
                import learn

                learn.note_words(self, text)  # names you keep using -> "add to my word list?"
                last = next((m["content"] for m in reversed(self.agent.history)
                             if m.get("role") == "user" and isinstance(m.get("content"), str)), "")
                if last and learn.is_correction(text):
                    learn.offer_remember(self, text, last)  # "no, I meant..." -> "remember this for next time?"
                    import experience

                    experience.correction(text, last)  # ...and a lesson, so the same mistake isn't made again
            except Exception as e:  # noqa: BLE001
                self.log_exc(e)
        self._cancel_followup()
        self.stop_speaking()
        if by_voice:
            self.island.caption_heard(text)  # the words Tin heard, on the island
        if hasattr(self, "board"):
            self.board.clear()
        if selection:
            import fastpath
            import textops

            if textops.is_fix(text):  # "fix this" with text highlighted: correct it in place
                self._fix_text(selection)
                return
            short = selection if len(selection) < 120 else selection[:117] + "..."
            self.window.add("you", f'{text}\n   (highlighted: "{short}")')
            how = fastpath.AGREE_PROMPT if fastpath.is_agreement(text) else "explain/answer about it directly, in plain words"
            text = (f"{text}\n\nThe user highlighted this text on screen - {how}:\n\"\"\"\n{selection[:20000]}\n\"\"\"")
        else:
            import fastpath

            self.window.add("you", text)
            said = fastpath.dictation(text) if by_voice else None
            if said:  # "type: ..." - your words exactly, where your cursor is
                def typer(said=said):
                    import actions

                    try:
                        actions.type_text(said)
                        self.q.put(("state", "idle"))
                    except Exception as e:  # noqa: BLE001
                        self.q.put(("error", f"Couldn't type it: {e}"))
                self.buddy.set_state("act")
                threading.Thread(target=typer, daemon=True).start()
                self.root.after(900, lambda: self.buddy.set_state("idle"))
                return
            text, note = fastpath.length_hint(text)  # "... short" / "... in detail"
            if self.pen.active and self.pen.strokes and not fastpath.is_pen(text):
                # you drew on the screen and then asked: Tin sees your drawing (and can click your apps)
                self.pen.set_mouse_mode(True)
                note += ("\n\n(The user drew on the screen with a pen - the coloured lines, arrows, boxes and "
                         "highlights are THEIR marks, showing what they mean.)")
            if self._stop_or_undo(text) or self._fast(text):
                return
            if fastpath.is_agreement(text):  # "what am I agreeing to?" - read the whole document first
                self._read_agreement(text + note)
                return
            if fastpath.screen_drawing(text) and self._sticker(text):
                return  # "draw a cat here" -> a real picture popped onto the screen
            extra = fastpath.homework(text) or ""
            extra += fastpath.screen_drawing(text) or ""
            drawn = None if extra else fastpath.draw_along(text)
            if drawn:
                extra += drawn
                self.whiteboard.slow_once = True  # this board is drawn slowly, part by part
            extra += self._board_edit_note(text)  # "make the chimney taller" -> change THIS board, not a new one
            self._last_request = text
            text += note + extra
        self._ack(text)
        try:
            self.agent.app_note = self.ctx.note() if hasattr(self, "ctx") else ""  # Excel -> Excel answers, etc.
            self.agent.app_note += self._situation()
            if self.settings["simple_mode"]:
                self.agent.app_note += ("\n\n(SIMPLE MODE: explain everything like to a 10-year-old - very simple "
                                        "words, short sentences, one fun everyday example.)")
        except Exception:  # noqa: BLE001
            self.agent.app_note = ""
        self.agent.ask(text)

    def _situation(self):
        """SITUATION: what's going on right now, sent with every request so the AI doesn't guess or ask:
        the time, the other open windows, and where Tin's own little body is."""
        bits = [time.strftime("%A %d %B %Y, %H:%M") + " (Cairo)"]
        try:
            import tools_extra

            wins = tools_extra.list_windows()
            if wins.startswith("Open windows: "):
                ts = [t.strip()[:45] for t in wins[14:].split(";") if t.strip()][:12]
                bits.append("open windows: " + "; ".join(ts))
        except Exception:  # noqa: BLE001
            pass
        try:
            import winutil

            sw, sh = winutil.screen_size() if hasattr(winutil, "screen_size") else (self.root.winfo_screenwidth(),
                                                                                   self.root.winfo_screenheight())
            bx, by = self.buddy.x, self.buddy.y
            where = ("top" if by < sh / 3 else "bottom" if by > sh * 2 / 3 else "middle") + "-" + \
                ("left" if bx < sw / 3 else "right" if bx > sw * 2 / 3 else "centre")
            bits.append(f"your little body (the buddy by the mouse) is at the {where} of the screen"
                        + ("" if self.settings["buddy_visible"] else " (hidden)"))
        except Exception:  # noqa: BLE001
            pass
        return "\n\n(SITUATION: " + " | ".join(bits) + ")"

    def _stop_or_undo(self, text):
        """'stop' / 'never mind' and 'undo that' are handled straight away, without the AI."""
        import fastpath
        import quick_undo

        if text.strip(" .!?").lower() in ("settings", "open settings", "tin settings", "show settings"):
            self.open_settings()
            return True
        if fastpath.is_pen(text):
            self.open_pen()
            return True
        if self._look_cmd(text):
            return True
        import more

        if not hasattr(self, "dictation"):
            self.dictation = more.Dictation(self)
        if more._DICT_ON.search(text):
            self.dictation.start()
            return True
        import more2

        checks = [lambda t: more2.command(self, t),  # calculator, dark mode, brightness, sound output, speed test...
                  lambda t: more.shortcut_cmd(self, t), lambda t: more.tidy_cmd(self, t),
                  lambda t: more.colour_cmd(self, t), lambda t: more.zoom_cmd(self, t),
                  lambda t: more.usage_cmd(self, t), self._theme_cmd, self._persona_cmd]
        for check in checks:  # screenshot / mute / lock / whisper mode / tidy / colour / zoom / usage / theme...
            try:
                if check(text):
                    return True
            except Exception as e:  # noqa: BLE001
                self.log_exc(e)
        if hasattr(self, "meetings") and self._meeting_cmd(text):
            return True
        import textops

        spec = textops.smart_paste_spec(text)
        if spec:
            self._smart_paste(*spec)
            return True
        if textops.is_fix(text):
            self._fix_text(None)
            return True
        if textops.is_ocr(text):
            self.area.start(on_box=self._ocr, hint="Drag a box around the text you want to copy  ·  Esc to cancel")
            return True
        if fastpath.is_cards(text):
            self.review_cards()
            return True
        if fastpath.is_quiz(text):
            self.start_quiz()
            return True
        back = fastpath.board_back(text)
        if back and self.whiteboard.history and not self.agent.busy:
            if self.whiteboard.go_back(back):
                self.bubble.say("Here's the first one again." if back == "first" else "Here's the one before.", 3)
                return True
        if fastpath.is_stop(text):
            busy = self.agent.busy
            self.stop()
            if not busy:
                self.bubble.say("Okay.", 2)
            return True
        if fastpath.is_undo(text) and quick_undo.UNDO.available():
            got = quick_undo.UNDO.take()
            if not got:
                return False
            _label, fn = got

            def work():
                try:
                    msg = fn()
                except Exception as e:  # noqa: BLE001
                    self.log_exc(e)
                    msg = "I couldn't undo that."
                self.q.put(("say", msg, True))

            threading.Thread(target=work, daemon=True).start()
            return True
        return False

    def _ack(self, text):
        """No filler before every answer ("one sec..."): the face shows Tin is thinking. Only if a request is
        still going after a few seconds does Tin say one short line, so you know it didn't get stuck."""
        if not (self.settings["speak_answers"] and self.settings["narrate"]):
            return
        self._ack_gen = getattr(self, "_ack_gen", 0) + 1
        gen, said = self._ack_gen, getattr(self, "_said_n", 0)

        def late():
            import random

            if gen != self._ack_gen or not self.agent.busy or getattr(self, "_said_n", 0) != said:
                return  # already answered (or said something on its own)
            self._last_narr = 0
            self.narrate(random.choice(["Still on it.", "Nearly there.", "Working on it."]))
        self.root.after(4500, late)

    # ---------- Tin stands on the app it's working in (and on any app you tell it to) ----------
    def _auto_perch(self, state):
        try:
            b = self.buddy
            if state == "acting":
                mine = getattr(b, "perch", None)
                if mine and not mine.get("auto"):
                    return  # you told it where to stand: it stays there
                import perch

                h = perch.front_app()
                if h:
                    if not mine or mine.get("hwnd") != h:
                        b.perch_on(hwnd=h, auto=True)
                    self.aura.show(h, auto=True)
            elif state in ("idle", "error"):
                if b.unperch(auto_only=True):
                    self.aura.hide()
        except Exception as e:  # noqa: BLE001
            self.log_exc(e)

    def perch_on(self, hwnd=None, rect=None):
        self.buddy.perch_on(hwnd=hwnd, rect=rect)
        if hwnd:
            self.aura.show(hwnd, auto=False)
        else:
            self.aura.hide()

    def unperch(self):
        self.buddy.unperch()
        self.aura.hide()

    def _fast(self, text):
        """Simple requests (time, prayer times, weather, timers, open an app, music...) answered instantly."""
        if self.agent.busy:
            return False
        try:  # learning: feedback on the last task, "what have you learned?", "forget what you learned"
            import experience

            low0 = re.sub(r"^(?:tin[, ]+)", "", text.strip().lower()).rstrip(".!? ")
            if re.fullmatch(r"(?:good job|great job|well done|nice( one| work)?|perfect|that worked|that's right|"
                            r"thats right|exactly|good boy|brilliant|شاطر|برافو|تمام كده)", low0):
                if experience.feedback(True):
                    self.q.put(("say", "Thanks! I'll remember how I did that.", True))
                    return True
            if re.fullmatch(r"(?:that'?s wrong|that was wrong|wrong|you messed up|that didn'?t work|it didn'?t work|"
                            r"not what i (?:asked|wanted)|you did it wrong|غلط)(?:[,:-]? .{0,150})?", low0):
                if experience.feedback(False, text):
                    self.q.put(("say", "Sorry - I've made a note of it so I do it differently next time.", True))
                    return True
            if re.fullmatch(r"(?:what have you learned|what did you learn|how are you doing|how smart are you|"
                            r"show (?:me )?what you(?:'ve)? learned|your stats|how are you improving)", low0):
                rep = experience.report()
                self.q.put(("call", lambda r=rep: self.card.show("\uE8D4", "What I've learned",
                                                                 r.split("\n"), 20)))
                self.q.put(("say", rep.split("\n")[0], True))
                return True
            if re.fullmatch(r"forget (?:everything )?(?:what )?you(?:'ve)? learned|reset (?:your )?learning", low0):
                experience.forget_all()
                self.q.put(("say", "Done - I've cleared my lessons and recipes.", True))
                return True
        except Exception as e:  # noqa: BLE001
            self.log_exc(e)
        try:
            import gamekeys

            low = text.strip().lower().rstrip(".!")
            if re.fullmatch(r"(?:tin[, ]+)?(?:turn on |start |use )?(?:voice )?(?:game ?controls?|controller|gamepad)"
                            r"(?: mode)?(?: on)?", low):
                gamekeys.CONTROLLER.set_on(True)
                self.q.put(("say", "Game controls on. Say forward, back, left, right, run, jump, turn left, "
                                   "attack, use, or stop. Say 'game controls off' when you're done.", True))
                return True
            if re.fullmatch(r"(?:tin[, ]+)?(?:turn off |stop |end )?(?:voice )?(?:game ?controls?|controller|gamepad)"
                            r"(?: mode)? off|(?:stop|end) (?:the )?(?:game ?controls?|controller)", low):
                gamekeys.CONTROLLER.set_on(False)
                self.q.put(("say", "Game controls off.", True))
                return True
            if gamekeys.CONTROLLER.on:
                reply = gamekeys.CONTROLLER.handle(text)
                if reply:  # pressed straight away; just a quick caption, no voice (it would lag behind)
                    self.q.put(("call", lambda r=reply: self.island.caption_heard(r, 1.2)))
                    return True
        except Exception as e:  # noqa: BLE001
            self.log_exc(e)
        try:
            import agent as _agent
            import fastpath

            if _agent.is_game(text):
                return False  # a game: the AI plays it (no quick shortcut)
            job = fastpath.match(text, self)
        except Exception as e:  # noqa: BLE001
            self.log_exc(e)
            return False
        if not job:
            return False
        self.island.set_state("thinking")

        def work():
            try:
                answer = job()
            except Exception as e:  # noqa: BLE001
                self.log_exc(e)
                self.q.put(("call", lambda: self.agent.ask(text)))  # let the AI try instead
                return
            self.q.put(("state", "idle"))
            if isinstance(answer, dict):
                card = answer.get("card")
                if card:
                    self.q.put(("call", lambda: self.card.show(*card)))
                answer = answer.get("text", "")
            self.q.put(("say", answer, True))

        threading.Thread(target=work, daemon=True).start()
        return True

    def stop(self, release_hands_off=False):
        try:
            import gamekeys

            gamekeys.CONTROLLER.release()  # never leave a game key held down
        except Exception:  # noqa: BLE001
            pass
        self.stop_speaking()
        self.board.clear()
        self.buddy.talk(0)
        if self.agent.busy:
            self.agent.stop()
            self.bubble.cancel()  # answers an open "Can I?" with no
            self.window.add("muted", "Stopping…")

    def set_hands_off(self, on):
        self.hands_off = bool(on)
        self.buddy.set_hands_off(self.hands_off)
        if self.hands_off:
            winutil.hide_cursor()
            self.bubble.say("Hands-off mode: I'm your pointer now. Tell me what to do. "
                            "Esc stops me, Ctrl+Alt+H gives you the normal mouse back.", 7)
            self.window.add("muted", "Hands-off mode ON - Tin is the pointer and works without asking each step "
                                     "(still asks before risky actions).")
        else:
            winutil.restore_cursor()
            self.bubble.say("Hands-off mode off. Normal mouse is back.", 3)
            self.window.add("muted", "Hands-off mode OFF.")
        self.window.set_hands_off(self.hands_off)
        self.island.set_hands_off(self.hands_off)

    # ---------- speaking ----------
    def speak_answer(self, text, engine=None, natural_voice=None, win_voice=None, rate=None):
        """Natural Gemini voice when possible, otherwise the Windows voice."""
        if self.settings["stealth_mode"]:
            return  # School mode is silent
        s = self.settings
        engine = engine or s["voice_engine"]
        key = s.key_for("gemini")

        def windows():
            if self.speaker.available:
                self.speaker.speak(text, s["voice_lang"], win_voice if win_voice is not None else s["voice_name"],
                                   s["voice_rate"] if rate is None else rate)
                secs = 0.8 + len(text) / 16.0
                self._speaking_for(min(12.0, secs))
                self.island.caption_speak(text, secs)

        def started(secs, engine_obj=None):
            words = (lambda: list(getattr(engine_obj, "last_words", []) or [])) if engine_obj is not None else None

            t0 = getattr(engine_obj, "started_at", None) if engine_obj is not None else None

            def ui():
                self._speaking_for(secs)
                self.island.caption_speak(text, secs, words, start=t0)  # each word on the island as it's said
            self.q.put(("call", ui))

        # Each voice falls back to the other natural one before the robotic Windows voice.
        def edge(then=windows):
            if not self.edge.available:
                then()
                return
            self.buddy.talk(0.6)
            self.edge.speak(text, s.get("edge_voice", "warm"), s["voice_rate"] if rate is None else rate,
                            on_start=lambda secs: started(secs, self.edge),
                            on_fail=lambda: self.q.put(("call", then)))

        def natural(then=windows):
            if not key:
                then()
                return
            self.buddy.talk(0.6)
            def finish_rest(rest):  # Gemini stopped half-way (daily limit): the Edge voice says the rest
                if self.edge.available:
                    self.q.put(("call", lambda: self.edge.speak(rest, s.get("edge_voice", "warm"),
                                                                 s["voice_rate"] if rate is None else rate)))
            self.natural.speak(text, key, natural_voice or s["natural_voice"],
                               on_start=lambda secs: started(secs, self.natural),
                               on_fail=lambda: self.q.put(("call", then)), on_rest_fail=finish_rest)

        if engine == "edge":
            edge(then=lambda: natural())
        elif engine == "natural":
            natural(then=lambda: edge())
        else:
            windows()

    NARRATE_VERBS = (("click ", "Clicking "), ("double-click ", "Double-clicking "), ("open ", "Opening "),
                     ("type ", "Typing "), ("press ", "Pressing "), ("scroll", "Scrolling"), ("switch", "Switching"),
                     ("find ", "Finding "), ("save ", "Saving "), ("set ", "Setting "), ("read ", "Reading "),
                     ("move ", "Moving "), ("rename ", "Renaming "), ("go to ", "Going to "), ("select ", "Selecting "))

    def narrate(self, text, limit=90):
        if self.settings["stealth_mode"]:
            return
        """Say briefly what Tin is doing during a task (quick Windows voice, so it costs no AI quota)."""
        import time as _t

        s = self.settings
        if not (s["speak_answers"] and s["narrate"] and self.speaker.available):
            return
        t = text.replace("→", "").strip().strip(".")
        if not t or t.startswith(("switched to", "?")) or len(t) > limit:
            return
        low = t.lower()
        for a, b in self.NARRATE_VERBS:
            if low.startswith(a):
                t = b + t[len(a):]
                break
        else:
            t = t[0].upper() + t[1:]
        now = _t.time()
        if now - getattr(self, "_last_narr", 0) < 3.5:
            return  # a short note every few seconds is plenty while Tin works (each one costs time)
        if now - getattr(self.edge, "last_fail", 0) < 90 and s["voice_engine"] != "windows":
            return  # the voice service just failed: stay quiet for a bit instead of waiting on it every click
        self._last_narr = now
        try:
            if s["voice_engine"] != "windows" and self.edge.available:
                # the same natural voice as the answers (not the robotic one); silent if it can't
                self.edge.speak(t, s.get("edge_voice", "warm"), s["voice_rate"],
                                on_start=lambda secs: self.q.put(("call", lambda: self._speaking_for(secs))),
                                quick=True)
                return
            self.speaker.speak(t, s["voice_lang"], s["voice_name"], s["voice_rate"])
            self._speaking_for(min(4.0, 0.6 + len(t) / 15.0))
        except Exception as e:  # noqa: BLE001
            self.log_exc(e)

    def apply_stealth(self):
        """Turn the discreet 'School mode' on or off: tiny corner dot, no floating orb, blue cursor, silent."""
        on = bool(self.settings["stealth_mode"])
        try:
            self.island.set_stealth(on)
            if on:
                self.buddy.show(False)
            else:
                self.buddy.show(bool(self.settings["buddy_visible"]) and not self.settings["mini_mode"])
            if on:
                from theme import C as _C

                winutil.set_accent_cursor(_C["accent"])
            else:
                winutil.restore_cursors()
        except Exception as e:  # noqa: BLE001
            self.log_exc(e)

    def toggle_stealth(self):
        self.settings["stealth_mode"] = not bool(self.settings["stealth_mode"])
        try:
            self.settings.save()
        except Exception as e:  # noqa: BLE001
            self.log_exc(e)
        self.apply_stealth()
        if self.settings["stealth_mode"]:
            self.window.add("muted", "School mode ON - tiny dot in the corner, silent, type only. Click the dot to open.")
        else:
            self.window.add("muted", "School mode off.")

    def _island_moved(self, xy):
        self.settings["island_xy"] = [int(xy[0]), int(xy[1])]
        self.settings["island_pos"] = "custom"
        try:
            self.settings.save()
        except Exception as e:  # noqa: BLE001
            self.log_exc(e)

    def _mini_mode(self, state):
        """Mini mode: the orb by the mouse only appears while Tin is listening, thinking, working or talking."""
        if not self.settings["buddy_visible"] or not self.settings["mini_mode"] or self.hands_off:
            return
        if state != "idle":
            if getattr(self, "_mini_job", None):
                self.root.after_cancel(self._mini_job)
                self._mini_job = None
            if not self.buddy.visible:
                self.buddy.show(True)
        else:
            def hide():
                self._mini_job = None
                if self.island.state in ("idle",) and not self.agent.busy:
                    self.buddy.show(False)
            if getattr(self, "_mini_job", None):
                self.root.after_cancel(self._mini_job)
            self._mini_job = self.root.after(4000, hide)

    def _board_progress(self, i, n):
        self.buddy.paused = i < n
        if i >= n:
            if self.island.state == "drawing":
                self.island.set_state("idle")
            return
        if self.island.state in ("idle", "drawing", "speaking"):
            if self.island.state != "speaking":
                self.island.set_state("drawing")
            self.island.set_detail(f"Drawing {i + 1}/{n}")

    def _lesson_say(self, text):
        """Whiteboard lessons: say each part's sentence as it's drawn, in the natural voice, with captions.
        The board waits for the voice (whiteboard.say_left) instead of guessing a pause."""
        import time as _t

        self.bubble.say(text, max(3, len(text) // 14))
        if self.settings["stealth_mode"] or not self.settings["speak_answers"]:
            self._say_end = _t.time() + min(4.0, 0.5 + len(text) / 30.0)  # time to read it
            return
        s = self.settings
        self._say_end = _t.time() + 1.5 + len(text) / 15.0  # until the voice says how long it really is
        if s["voice_engine"] != "windows" and self.edge.available:
            def started(secs):
                def ui():
                    self._say_end = _t.time() + secs
                    self._speaking_for(secs)
                    self.island.caption_speak(text, secs, lambda: list(self.edge.last_words or []),
                                              start=getattr(self.edge, "started_at", None))
                self.q.put(("call", ui))

            def failed():
                self.q.put(("call", lambda: self._lesson_say_windows(text)))
            self.edge.speak(text, s.get("edge_voice", "warm"), s["voice_rate"], on_start=started, on_fail=failed)
        else:
            self._lesson_say_windows(text)

    def _lesson_say_windows(self, text):
        import time as _t

        if self.speaker.available:
            self.speaker.speak(text, self.settings["voice_lang"], self.settings["voice_name"],
                               self.settings["voice_rate"])
        secs = min(9.0, 0.6 + len(text) / 14.0)
        self._say_end = _t.time() + secs
        self._speaking_for(secs)
        self.island.caption_speak(text, secs)

    def _say_left(self):
        import time as _t

        return max(0.0, getattr(self, "_say_end", 0) - _t.time())

    def stop_speaking(self):
        self._say_end = 0  # (a lesson waiting for the voice can go on)
        try:
            self.island.caption_clear()
        except Exception:  # noqa: BLE001
            pass
        self.speaker.stop()
        self.natural.stop()
        self.edge.stop()
        if hasattr(self, "island") and self.island.state == "speaking":
            self.island.set_state("idle")

    def _speaking_for(self, secs):
        self.buddy.talk(secs)
        if self.island.state in ("idle", "speaking"):
            self.island.set_state("speaking")
            self.root.after(int(secs * 1000) + 200,
                            lambda: self.island.state == "speaking" and self.island.set_state("idle"))

    def clear_drawings(self):
        self.board.clear()
        for st in getattr(self, "stickers", []):
            st.close()
        self.stickers = []

    def new_conversation(self):
        self.agent.reset()
        self.window.add("muted", "— new conversation —")

    def show_window(self):
        """'Open Tin' = the small ask-anything pop-up (there's no big window any more)."""
        self.cmdbar.open()

    def open_settings(self):
        """Settings is the only window Tin still has; it opens on its own and hides when closed."""
        self.window.show_tab("Settings")
        self._show_root()

    def _show_root(self):
        was_hidden = self.root.state() in ("withdrawn", "iconic")
        self.root.deiconify()
        self.root.lift()
        self.root.focus_force()
        if was_hidden:
            winutil.fade_in(self.root)

    # ---------- quick actions, clipboard helper, routines ----------
    QUICK = {
        "explain": "Explain this simply. If a picture helps, draw it on the whiteboard.",
        "translate": "Translate this into English (if it is already English, into Arabic). Reply with the translation.",
        "summary": "Summarise this in a few short points.",
    }
    CLIP_ACTIONS = [
        ("Rewrite it better", "Rewrite this so it reads clearly and professionally. Keep the meaning and language."),
        ("Make it shorter", "Make this shorter and tighter. Keep the meaning and language."),
        ("Fix spelling & grammar", "Fix spelling, grammar and punctuation only. Change nothing else."),
        ("Make it formal", "Rewrite this in a formal, polite business tone. Same language."),
        ("Make it friendly", "Rewrite this in a warm, friendly tone. Same language."),
        ("Translate to English", "Translate this into natural English."),
        ("Translate to Arabic", "Translate this into natural Arabic."),
        ("Turn into bullet points", "Turn this into short, clear bullet points."),
        ("Reply to this", "Write a short, polite reply to this message, in the same language."),
    ]

    def _grab_text(self, then, wait_keys=False):
        """Highlighted text (or the clipboard if nothing is highlighted), found in the background."""
        def work():
            import time as _t

            import actions

            text = ""
            try:
                if wait_keys:
                    end = _t.time() + 1.5
                    while self.hotkeys and self.hotkeys._mods and _t.time() < end:
                        _t.sleep(0.03)
                text = actions.copy_selection() or ""
            except Exception as e:  # noqa: BLE001
                self.log_exc(e)
            self.q.put(("call", lambda: then(text)))

        threading.Thread(target=work, daemon=True).start()

    def quick(self, kind):
        """Island buttons: explain / translate / summarise what's highlighted (or what's on screen)."""
        prompt = self.QUICK[kind]

        def go(sel):
            if sel:
                self.ask(prompt, selection=sel)
            else:
                self.ask(prompt.replace("this", "what's on my screen", 1))

        self._grab_text(go)

    def clip_helper(self):
        """Ctrl+Alt+C: a menu of things to do with the highlighted (or copied) text; the result goes on the clipboard."""
        import tkinter as tk

        import actions
        from theme import C, FONT

        def show(sel):
            text = sel or (actions.get_clipboard_text() or "")
            if not text.strip():
                self.bubble.say("Highlight or copy some text first, then press Ctrl+Alt+C.", 5)
                return
            m = tk.Menu(self.root, tearoff=0, bg=C["card"], fg=C["text"], activebackground=C["accent"],
                        activeforeground=C["ink"], bd=0, font=FONT)
            m.add_command(label=f"Text: {text.strip()[:40]}…" if len(text.strip()) > 40 else f"Text: {text.strip()}",
                          state="disabled")
            m.add_separator()
            for label, instr in self.CLIP_ACTIONS:
                m.add_command(label=label, command=lambda i=instr, lb=label: self._clip_run(lb, i, text))
            x, y = winutil.cursor_pos()
            try:
                m.tk_popup(x, y)
            finally:
                m.grab_release()

        self._grab_text(show, wait_keys=True)

    def _clip_run(self, label, instruction, text):
        import actions

        self.island.set_state("thinking")
        self.buddy.set_state("thinking")
        self.bubble.say(f"{label}…", 3)

        def done(result, err):
            def ui():
                self.island.set_state("idle")
                self.buddy.set_state("idle")
                if err or not result:
                    self.window.add("error", err or "No result came back.")
                    self.bubble.say(err or "That didn't work, try again.", 6)
                    return
                actions.set_clipboard_text(result)
                self.window.add("pip", f"{label} (copied - paste with Ctrl+V):\n{result}")
                self.bubble.say("Done - it's on your clipboard. Paste with Ctrl+V.", 5)

            self.q.put(("call", ui))

        self.agent.quick_text(instruction, text, done)

    # ---------- watch me -> routine ----------
    def toggle_watch(self):
        if not self.watch.recording:
            try:
                self.watch.start()
            except Exception as e:  # noqa: BLE001
                self.log_exc(e)
                self.bubble.say("I couldn't start recording.", 4)
                return
            self.island.set_recording(True)
            self.window.add("muted", "Recording - do the task now, then press Ctrl+Alt+R (or the island's Record).")
            self.bubble.say("Watching. Do the task, then press Ctrl+Alt+R.", 5)
            self.narrate("Watching. Do the task, then press control alt R.", limit=200)
            return
        events = self.watch.stop()
        self.island.set_recording(False)
        if len(events) < 2:
            self.bubble.say("I didn't see enough to make a routine.", 4)
            return
        self.bubble.say("Got it - writing the steps…", 4)
        self.island.set_state("thinking")
        log_text = "\n".join(events)

        def done(steps, err):
            def ui():
                self.island.set_state("idle")
                if err or not steps:
                    self.window.add("error", err or "Couldn't turn that into steps.")
                    return
                self._save_routine_dialog(steps)

            self.q.put(("call", ui))

        self.agent.quick_text(
            "This is a log of what the user just did on their Windows PC. Turn it into a short numbered list of "
            "clear steps someone could repeat (name the apps, buttons and what was typed; merge tiny steps; "
            "skip accidental clicks). Never include anything that looks like a password.", log_text, done)

    def _save_routine_dialog(self, steps):
        import tkinter as tk

        import tools_extra
        from theme import C, FONT, FONT_B
        from widgets import Btn

        w = tk.Toplevel(self.root)
        w.title("Save routine")
        w.configure(bg=C["bg"], padx=14, pady=12)
        w.attributes("-topmost", True)
        tk.Label(w, text="Name this routine:", bg=C["bg"], fg=C["text"], font=FONT_B).pack(anchor="w")
        name = tk.Entry(w, bg=C["card2"], fg=C["text"], insertbackground=C["text"], relief="flat", font=FONT,
                        width=40)
        name.insert(0, "my routine")
        name.pack(fill="x", pady=(4, 10), ipady=4)
        tk.Label(w, text="Steps (you can edit them):", bg=C["bg"], fg=C["muted"], font=FONT).pack(anchor="w")
        box = tk.Text(w, width=60, height=12, bg=C["card"], fg=C["text"], insertbackground=C["text"], relief="flat",
                      font=FONT, wrap="word")
        box.insert("1.0", steps)
        box.pack(fill="both", expand=True, pady=(4, 10))
        row = tk.Frame(w, bg=C["bg"])
        row.pack(fill="x")

        def save():
            n = name.get().strip() or "my routine"
            msg = tools_extra.save_routine(n, box.get("1.0", "end").strip())
            self.window.add("pip", msg)
            self.bubble.say(msg, 5)
            w.destroy()

        Btn(row, "Save routine", save).pack(side="left")
        Btn(row, "Cancel", w.destroy, kind="ghost").pack(side="left", padx=8)
        name.focus_set()
        name.select_range(0, "end")

    # ---------- pins, area capture, smart replies, daily brief ----------
    def pin(self, text):
        self.pins.add(text)
        self.bubble.say("Pinned. Drag it anywhere; ✕ closes it.", 3)

    def pin_selection(self):
        import actions

        def got(sel):
            text = sel or (actions.get_clipboard_text() or "")
            if text.strip():
                self.pin(text.strip())
            else:
                self.bubble.say("Highlight or copy some text first, then press Ctrl+Alt+P.", 4)

        self._grab_text(got, wait_keys=True)

    def _review_board(self):
        """After a 3D or busy board is drawn, Tin looks at the picture once and fixes clear mistakes (in the
        background; the board is replaced only if the check finds a real problem)."""
        wb = self.whiteboard
        spec = getattr(wb, "_orig", None)
        if not spec or spec.get("_reviewed") or getattr(wb, "_no_review", False) or getattr(self.agent, "busy", False):
            return
        els = [e for e in spec.get("elements") or [] if isinstance(e, dict)]
        if not (any(e.get("type") in ("model", "lathe") or e.get("group") for e in els) or len(els) >= 6):
            return
        req = getattr(self, "_last_request", "") or spec.get("title", "")
        spec["_reviewed"] = True
        try:
            img = wb._current(0.9)
        except Exception:  # noqa: BLE001
            return

        def work():
            try:
                fixed = self.agent.review_board(req, spec, img)
                if fixed and wb._orig is spec and not getattr(self.agent, "busy", False):
                    fixed["_reviewed"] = True
                    self.q.put(("call", lambda: (wb.play(fixed), self.bubble.say("Fixed it up a little ✓", 3))))
            except Exception as e:  # noqa: BLE001
                log.info("board check skipped: %s", e)
        threading.Thread(target=work, daemon=True).start()

    _EDIT = None

    def _board_edit_note(self, text):
        """When a board is open and you ask to change something, give the AI that board so it edits it (same
        objects, same places, only what you asked) instead of drawing something new."""
        import json
        import re

        wb = self.whiteboard
        if wb.win is None or not getattr(wb, "_orig", None):
            return ""
        if App._EDIT is None:
            App._EDIT = (re.compile(r"\b(make|change|add|remove|delete|take (off|away)|put|move|replace|swap|turn "
                                    r"(it|the)|recolou?r|paint|bigger|smaller|taller|shorter|wider|thinner|longer|"
                                    r"higher|lower|more|less|another|instead|floor|stor(e)?y|on top|explod\w*|tap)\b",
                                    re.I),
                         re.compile(r"\b(draw|sketch|show me|explain|teach)\s+(me\s+)?(a|an|the|how|what|why)\b", re.I))
        edit, new = App._EDIT
        if not edit.search(text) or new.search(text):
            return ""

        def clean(v):
            if isinstance(v, dict):
                return {k: clean(x) for k, x in v.items() if not str(k).startswith("_")}
            if isinstance(v, list):
                return [clean(x) for x in v]
            return v
        spec = clean(wb._orig)
        js = json.dumps(spec, ensure_ascii=False, separators=(",", ":"))
        if len(js) > 6000:
            return ""
        return ("\n\n(The whiteboard is showing this board right now. If they want it changed, call whiteboard again "
                "with THIS SAME board changed only as asked - keep every other element, position and size. For a part "
                "of a 3D model use edits:[{part,...}] on that model (or floors for a house) - never add a second "
                "object or just scale the whole thing. Current board: " + js + ")")

    def _schedule_tick(self):
        """Every 30 s: run any routine that's due (see schedule_routine). Costs nothing when none are set."""
        try:
            import jobs as _jobs
            import tools_extra

            sch = tools_extra._load("schedules.json", {})
            if sch and not getattr(self.agent, "busy", False):
                for name, slot in _jobs.due_routines(sch):
                    sch[name]["last"] = slot
                    tools_extra._store("schedules.json", sch)
                    self.bubble.say(f"⏰ Running your '{name}' routine", 4)
                    self.ask(f"Run my '{name}' routine now.")
                    break
        except Exception as e:  # noqa: BLE001
            self.log_exc(e)
        self.root.after(30000, self._schedule_tick)

    def ask_about_image(self, img):
        """After an area capture: ask a question about it (Enter with nothing typed = explain it)."""
        import tkinter as tk

        from features import ask_image
        from theme import FONT

        k = winutil.dpi_scale()
        w = tk.Toplevel(self.root)
        w.overrideredirect(True)
        w.attributes("-topmost", True)
        w.configure(bg=C["border"])
        inner = tk.Frame(w, bg=C["card"], padx=10, pady=8)
        inner.pack(padx=1, pady=1)
        tk.Label(inner, text="Ask about this area (Enter = explain it, Esc = cancel)", bg=C["card"], fg=C["muted"],
                 font=("Segoe UI", 8)).pack(anchor="w")
        e = tk.Entry(inner, width=50, bg=C["card"], fg=C["text"], insertbackground=C["text"], relief="flat",
                     font=("Segoe UI", 13))
        e.pack(pady=(4, 0), ipady=3)
        w.update_idletasks()
        winutil.polish(w, inner)
        mx, my = winutil.cursor_pos()
        w.geometry(f"+{max(0, mx - w.winfo_reqwidth() // 2)}+{my + int(20 * k)}")
        winutil.exclude_from_capture(w)
        winutil.force_focus(w)
        w.focus_force()
        e.focus_set()

        def go(_e=None):
            q = e.get().strip() or "Explain what this shows, simply."
            w.destroy()
            self.window.add("you", q + "   (about the area you selected)")
            self.island.set_state("thinking")
            self._ack(q)

            def done(ans, err):
                def ui():
                    self.island.set_state("idle")
                    if err:
                        self._handle("error", err)
                    else:
                        self._handle("say", ans, True)
                self.q.put(("call", ui))

            ask_image(self.agent, img, q, done)

        e.bind("<Return>", go)
        e.bind("<Escape>", lambda _e: w.destroy())

    def smart_reply(self):
        from features import ReplyPicker, open_reply_draft, smart_replies

        self.bubble.say("Reading the selected email…", 4)
        self.island.set_state("thinking")

        def done(options, item, err):
            def ui():
                self.island.set_state("idle")
                if err or not options:
                    self.bubble.say(err or "I couldn't write replies.", 6)
                    self.window.add("error", err or "I couldn't write replies.")
                    return

                def pick(it, text):
                    try:
                        open_reply_draft(it, text)
                        self.bubble.say("Draft opened in Outlook - check it and press Send yourself.", 5)
                    except Exception as e:  # noqa: BLE001
                        self.bubble.say(f"Outlook didn't accept it: {str(e)[:60]}", 6)

                ReplyPicker(self.root, options, item, pick)
            self.q.put(("call", ui))

        smart_replies(self.agent, done)

    def daily_brief(self, force=False):
        from features import brief_due, build_brief

        if not force and not brief_due(self.settings):
            return
        self.settings["last_brief"] = datetime.date.today().isoformat()
        try:
            self.settings.save()
        except Exception as e:  # noqa: BLE001
            self.log_exc(e)

        def work():
            spoken, lines = build_brief(self.settings)

            def ui():
                self.card.show("\uE706", "Your day", lines, 20)
                self.window.add("pip", " · ".join(lines))
                if self.settings["speak_answers"]:
                    self.speak_answer(spoken)
            self.q.put(("call", ui))

        threading.Thread(target=work, daemon=True).start()

    def toggle_live(self, target="English"):
        if self.live.on:
            self.live.stop()
            self.bubble.say("Live translation off.", 3)
        else:
            self.live.start(target)

    def _tray_menu(self):
        """Tray menu, rebuilt each time so it shows your saved routines."""
        import tools_extra

        items = list(getattr(self, "tray_base_menu", []))
        st = self.settings

        def flip(key, after=None):
            def f():
                st[key] = not bool(st[key])
                st.save()
                if after:
                    after()
            return f

        quick = [("Speak answers (off = captions only)", flip("speak_answers"), lambda: bool(st["speak_answers"]))]
        if len(items) >= 2:
            items = items[:-2] + quick + items[-2:]
        return items

    def _start_scroll_watch(self):
        """Scrolling moves the page under the drawings, so they're removed when you scroll."""
        try:
            from pynput import mouse

            def on_scroll(*_a):
                if getattr(self.board, "visible", False):
                    self.q.put(("call", self.board.on_scroll))

            self._mouse = mouse.Listener(on_scroll=on_scroll)
            self._mouse.daemon = True
            self._mouse.start()
        except Exception as e:  # noqa: BLE001
            self.log_exc(e)

    # ---------- timers / reminders ----------
    def add_timer(self, seconds, label):
        """Any thread. Fires on the UI thread: speaks, shows the bubble and a Windows notification."""
        import time as _t

        t = threading.Timer(seconds, lambda: self.q.put(("call", lambda: self._timer_done(t, label))))
        t.daemon = True
        t.due = _t.time() + seconds
        with self._timers_lock:
            self.timers.append(t)
        t.start()

    def timer_left(self):
        """Seconds until the next timer goes off, or None."""
        import time as _t

        with self._timers_lock:
            dues = [getattr(t, "due", 0) for t in self.timers]
        return max(0, min(dues) - _t.time()) if dues else None

    def cancel_timers(self):
        with self._timers_lock:
            n = len(self.timers)
            for t in self.timers:
                t.cancel()
            self.timers = []
        return n

    def _timer_done(self, t, label):
        with self._timers_lock:
            if t in self.timers:
                self.timers.remove(t)
        msg = f"Reminder: {label}" if label and label.lower() != "time's up" else "Time's up!"
        self.window.add("pip", "⏰ " + msg)
        self.buddy.hello()
        self.bubble.say(msg, 10)
        if self.tray:
            self.tray.notify("Tin", msg)
        if self.settings["speak_answers"]:
            self.speak_answer(msg)

    def hide_window(self):
        """Closing the window keeps Tin running in the hidden icons (^) next to the clock."""
        if self.tray is None or not self.tray.ok:
            self.root.iconify()  # no tray icon: just minimise
            return
        self.root.withdraw()
        if not self.settings["tray_tip_shown"]:
            self.settings["tray_tip_shown"] = True
            try:
                self.settings.save()
            except Exception as e:  # noqa: BLE001
                self.log_exc(e)
            self.tray.notify("Tin is still here", "I'm in the hidden icons (^) next to the clock. "
                                                  "Click me to open, right-click to quit.")

    def open_tutorial(self):
        from onboarding import Tutorial

        Tutorial(self, on_done=lambda: (self.buddy.hello(), self.bubble.say("Tin online. I'm next to your mouse when you need me.", 5)))

    # voice
    def start_listening(self):
        if getattr(self, "dictation", None) and self.dictation.on:
            self.dictation.stop()  # the talk key ends dictation
            return
        if self.recorder.recording:
            return
        self.stop_speaking()
        try:
            self.recorder.start()
        except Exception as e:  # noqa: BLE001
            self.log_exc(e)
            self.q.put(("error", "I couldn't open your microphone. Check it's plugged in and allowed in "
                                 "Windows Settings → Privacy → Microphone."))
            return
        self.buddy.set_state("listening")
        self.window.set_state("listening")
        self.window.set_mic(True)
        self._live = {"len": 0, "text": "", "busy": False, "gen": getattr(self, "_live", {}).get("gen", 0) + 1}
        try:  # open the internet lines NOW, while you talk - so the answer doesn't wait for a handshake
            import net

            net.warm("groq", "gemini")
            c = self.agent._client
            if c is not None and hasattr(c, "http") and time.time() - getattr(self, "_ai_warm", 0) > 45:
                self._ai_warm = time.time()
                threading.Thread(target=lambda: c.http.get(c.base + "/models", timeout=6), daemon=True).start()
        except Exception as e:  # noqa: BLE001
            self.log_exc(e)
        if self.settings.key_for("groq"):
            threading.Thread(target=self._live_words, args=(self._live["gen"],), daemon=True).start()

    def _live_words(self, gen):
        """Your words on the island WHILE you talk: every ~1.5 s the speech so far is turned into text
        (Groq Whisper, fast). When you stop, the last of these is usually already the full sentence, so
        Tin can skip waiting for a new one - a faster answer."""
        import voice

        SR2 = 16000 * 2
        done = 0
        last_try = time.time()
        recent = getattr(self, "_live_calls", [])  # Groq's free limit is ~20 a minute: live words use half at most
        while self.recorder.recording and self._live.get("gen") == gen and done < 5:
            time.sleep(0.15)
            pcm = self.recorder.snapshot()
            if len(pcm) - self._live["len"] < SR2 * 1.2 or time.time() - last_try < 1.7:
                continue
            recent = [t for t in recent if time.time() - t < 60]
            self._live_calls = recent
            if len(recent) >= 10:
                continue
            last_try = time.time()
            recent.append(last_try)
            done += 1
            self._live["busy"] = True
            try:
                speech = voice.trim_silence(pcm)
                if len(speech) < SR2 * 0.5:
                    continue
                txt = voice.transcribe_groq(speech, self.settings.key_for("groq"), self.settings["voice_lang"],
                                            live=True)
                if txt and self._live.get("gen") == gen:
                    self._live.update(len=len(pcm), text=txt)
                    if self.recorder.recording:
                        self.q.put(("call", lambda t=txt: self.island.caption_live(t)))
            except Exception:  # noqa: BLE001  (resting / no internet: just no live words)
                break
            finally:
                self._live["busy"] = False

    def _live_final(self, pcm):
        """The live text, if it already covers what you said (only silence came after it)."""
        import voice

        live = getattr(self, "_live", None) or {}
        end = time.time() + 1.6
        while live.get("busy") and time.time() < end:  # one is on its way: wait for it, it's quicker
            time.sleep(0.05)
        n, txt = live.get("len", 0), live.get("text", "")
        live["gen"] = live.get("gen", 0) + 1  # (stop the live loop)
        if not txt or n <= 0:
            return ""
        try:
            if voice.noise_ratio(pcm) > 0.18:
                return ""  # a noisy room: the careful listener (which follows only your voice) does it
        except Exception:  # noqa: BLE001
            pass
        tail = pcm[n:]
        try:
            if len(tail) < 16000 * 2 * 0.4 or not voice.trim_silence(tail):
                return txt
        except Exception:  # noqa: BLE001
            pass
        return ""

    def stop_listening(self):
        if not self.recorder.recording:
            return
        pcm = self.recorder.stop()
        self.window.set_mic(False)
        self.buddy.set_state("thinking")
        self.window.set_state("thinking")
        lang = self.settings["voice_lang"]
        quiet = getattr(self, "_followup_sent", False)
        self._followup_sent = False

        def work():
            import time as _t

            import actions
            from voice import transcribe

            # 1) Whatever you highlighted gets explained. Wait until Ctrl/Alt are let go, then copy it.
            sel = ""
            try:
                if not quiet:  # (a follow-up - you didn't press anything - doesn't grab highlighted text)
                    end = _t.time() + 1.5
                    while self.hotkeys and self.hotkeys._mods and _t.time() < end:
                        _t.sleep(0.03)
                    sel = actions.copy_selection()
            except Exception as e:  # noqa: BLE001
                self.log_exc(e)
            # 2) What you said (a quick tap with nothing said is fine when text is highlighted)
            text = ""
            try:
                from voice import noise_ratio, trim_silence

                # less audio to send = a faster answer (but in a noisy place keep it all: trimming could cut words)
                speech = pcm if noise_ratio(pcm) > 0.25 else trim_silence(pcm)
            except Exception as e:  # noqa: BLE001
                self.log_exc(e)
                speech = pcm
            try:
                text = self._live_final(pcm) if len(speech) > 16000 * 2 * 0.4 else ""
            except Exception as e:  # noqa: BLE001
                self.log_exc(e)
                text = ""
            if text:
                log.info("used the live words (no extra wait): %r", text[:60])
            elif len(speech) > 16000 * 2 * 0.4:
                try:
                    use_g = self.settings["stt_engine"] == "gemini"
                    text = transcribe(speech, lang, self.settings.key_for("gemini") if use_g else None,
                                      [self.settings.model_for("gemini")],
                                      groq_key=self.settings.key_for("groq") or None)
                except Exception as e:  # noqa: BLE001
                    if not sel:
                        self.q.put(("error", str(e)))
            if sel:
                self.q.put(("call", lambda: self.ask(text or "Explain this.", selection=sel)))
            elif text:
                self.q.put(("call", lambda: self.ask(text, by_voice=True)))
            elif quiet:
                self.q.put(("state", "idle"))
            elif self.recorder.dead_count:
                self.q.put(("state", "idle"))
                self.q.put(("call", lambda: self.bubble.say(
                    "Your microphone sent no sound, so I've restarted it - try again. If it keeps happening, pick "
                    "your mic in Settings › Voice.", 7)))
            else:
                self.q.put(("state", "idle"))
                self.q.put(("call", lambda: self.bubble.say(
                    f"I didn't catch that. Hold {self.settings['ptt_key'].upper()} while you talk.", 4)))

        threading.Thread(target=work, daemon=True).start()

    # ---------- keep listening after a spoken answer (no need to hold Alt again) ----------
    FOLLOW_WAIT_S = 3.0     # how long Tin waits for you to start talking
    FOLLOW_MAX_S = 15.0     # longest follow-up it records

    def _cancel_followup(self):
        self._follow_gen = getattr(self, "_follow_gen", 0) + 1

    def _followup_wait(self, tries=0):
        """Wait until Tin has finished speaking (and isn't busy), then open the mic for a few seconds."""
        if self.settings["stealth_mode"] or self.recorder.recording:
            return
        import voice

        busy = (self.agent.busy or self.island.state == "speaking" or getattr(self.bubble, "_answer", None)
                or voice.talking())  # (the answer's voice may still be being made - opening the mic would cut it)
        if busy:
            if tries < 200:  # up to ~40 s
                self.root.after(200, lambda: self._followup_wait(tries + 1))
            return
        self.root.after(450, self._followup_start)  # (a moment for the speakers to fall silent)

    def _followup_start(self):
        import voice

        if voice.talking():  # started talking in the meantime: wait for it to finish
            self._followup_wait()
            return
        if voice.other_audio_playing():  # a video / music is playing: don't listen by itself (it'd hear the video)
            return
        if self.recorder.recording or self.agent.busy or self.island.state == "speaking":
            return
        self._cancel_followup()
        gen = self._follow_gen
        try:  # forget the last moment of sound (it could be the end of Tin's own voice)
            with self.recorder._lock:
                self.recorder._ring.clear()
        except Exception:  # noqa: BLE001
            pass
        self.start_listening()
        if not self.recorder.recording:
            return
        self._following = True

        def watch():
            import time as _t

            t0 = _t.time()
            noise, talked, quiet_since = [], False, None
            last_chk = 0.0
            while gen == self._follow_gen and self.recorder.recording:
                if _t.time() - last_chk > 0.5:  # a video started meanwhile: drop it, don't send the video's sound
                    last_chk = _t.time()
                    try:
                        import voice as _v

                        if _v.other_audio_playing():
                            self.q.put(("call", self._followup_cancel))
                            return
                    except Exception:  # noqa: BLE001
                        pass
                lv = float(getattr(self.recorder, "level", 0.0))
                el = _t.time() - t0
                if el < 0.35:
                    noise.append(lv)
                else:
                    floor = sorted(noise)[len(noise) // 2] if noise else 0.02
                    thr = max(0.12, floor * 3)
                    if lv >= thr:
                        talked, quiet_since = True, None
                    elif talked:
                        quiet_since = quiet_since or _t.time()
                        if _t.time() - quiet_since > 0.9:  # you stopped talking
                            self.q.put(("call", self._followup_done))
                            return
                    if (not talked and el > self.FOLLOW_WAIT_S) or el > self.FOLLOW_MAX_S:
                        self.q.put(("call", self._followup_cancel if not talked else self._followup_done))
                        return
                _t.sleep(0.05)
        threading.Thread(target=watch, daemon=True).start()

    def _followup_done(self):
        self._following = False
        if self.recorder.recording:
            self._followup_sent = True  # (if it was only noise, say nothing)
            self.stop_listening()  # sends what you said, like letting go of the talk key

    def _followup_cancel(self):
        self._following = False
        if self.recorder.recording:
            try:
                self.recorder.stop()
            except Exception:  # noqa: BLE001
                pass
            self.window.set_mic(False)
            self.buddy.set_state("idle")
            self.window.set_state("idle")

    # ---------- quiz me ----------
    def start_quiz(self):
        """A few questions about what Tin just explained (the last answers and the whiteboard)."""
        import quiz

        parts = []
        for m in self.agent.history[-6:]:
            c = m.get("content")
            if isinstance(c, str):
                parts.append(("User: " if m["role"] == "user" else "Tin: ") + c[:1500])
        spec = getattr(self.whiteboard, "spec", None) or {}
        texts = [str(e.get("text") or e.get("label") or "") for e in spec.get("elements", []) if isinstance(e, dict)]
        texts = [t for t in texts if t]
        if spec.get("title") or texts:
            parts.append("Whiteboard: " + str(spec.get("title") or "") + " - " + "; ".join(texts)[:1500])
        if not parts:
            self.bubble.say("Ask me to explain something first, then say \"quiz me\".", 4)
            return
        self.island.set_state("thinking")
        self.bubble.say("Making a quick quiz…", 3)

        def done(qs, err):
            def ui():
                self.island.set_state("idle")
                if not qs:
                    self.bubble.say(err or "I couldn't make a quiz this time.", 5)
                    return
                quiz.QuizCard(self.root, qs, on_right=self.buddy.celebrate,
                              on_wrong=lambda: (self.buddy.set_state("error"),
                                                self.root.after(1200, lambda: self.buddy.set_state("idle"))),
                              on_close=lambda s, n: self.bubble.say(f"Quiz done: {s} out of {n}.", 3))
            self.q.put(("call", ui))
        quiz.make_questions(self.agent, "\n\n".join(parts), done)

    def _meeting_cmd(self, text):
        """'I have a meeting at 3' / 'my meetings' / 'cancel my meeting reminders' - instant, no AI."""
        import re

        import meetings

        low = text.lower().strip(" .!?")
        if re.search(r"\b(cancel|clear|delete|remove|forget)\b.*\b(meeting|meetings|reminders?)\b", low):
            self.meetings.clear()
            self.window.add("pip", "Okay, I cleared the meeting reminders you told me about.")
            self.bubble.say("Okay, I cleared the meeting reminders you told me about.", 4)
            return True
        if re.search(r"^(what are |show |list )?(my|today'?s|upcoming|next) (meetings?|calls?)\b|"
                     r"\b(do i have|any) (a |any )?(meetings?|calls?)\b|اجتماعاتي|عندي اجتماعات", low):
            up = self.meetings.upcoming(24)
            if not up:
                msg = "No meetings coming up that I know of. Tell me \"I have a meeting at 3\" and I'll count down."
            else:
                from datetime import datetime

                msg = "Coming up: " + "; ".join(
                    f"{d['title']} at {datetime.fromtimestamp(d['start']).strftime('%I:%M %p').lstrip('0')}" for d in up[:5])
            self.window.add("pip", msg)
            self.bubble.say(msg, 6)
            return True
        r = meetings.parse(text)
        if not r:
            return False
        title, start = r
        self.meetings.add(title, start)
        from datetime import datetime

        day = "" if start.date() == datetime.now().date() else " tomorrow" if (start.date() - datetime.now().date()).days == 1 \
            else start.strftime(" on %a %d %b")
        msg = f"Got it - {title.lower() if title == 'Meeting' else title}{day} at {start.strftime('%I:%M %p').lstrip('0')}. " \
              "I'll start a countdown on the bar 5 minutes before."
        self.window.add("pip", msg)
        self.bubble.say(msg, 5)
        return True

    # ---------- smart paste / fix what I typed / text from a picture ----------
    def _busy_ui(self, label):
        self.island.set_state("thinking")
        self.island.set_detail(label)
        self.buddy.set_state("thinking")

    def _done_ui(self, msg=None, secs=4):
        def ui():
            self.island.set_state("idle")
            self.buddy.set_state("idle")
            if msg:
                self.bubble.say(msg, secs)
        self.q.put(("call", ui))

    def _smart_paste(self, instruction, kind):
        """'paste as a table / bullets / cleaner / in English...': reshape what you copied, then paste it here."""
        import actions
        import textops

        clip = actions.get_clipboard_text() or ""
        if not clip.strip():
            self.bubble.say("Copy some text first (Ctrl+C), then say \"paste as a table\".", 5)
            return
        target = winutil.foreground_window()
        self._busy_ui("Reshaping your text")

        def done(result, err):
            if err or not result:
                self._done_ui(err or "That didn't work - try again.", 6)
                return
            try:
                plain, rich = textops.to_clipboard_formats(result, kind)
                textops.set_clipboard_rich(plain, rich)
                if winutil.foreground_window() != target:
                    self._done_ui("It's ready on your clipboard - paste with Ctrl+V.", 5)
                    return
                import time as _t

                actions.injecting = True
                try:
                    actions.pyautogui.hotkey("ctrl", "v")
                finally:
                    actions.injecting = False
                _t.sleep(0.5)
                textops.set_clipboard_rich(clip)  # your original copy is back on the clipboard
                self._done_ui()
            except Exception as e:  # noqa: BLE001
                self.log_exc(e)
                self._done_ui("I couldn't paste it here.", 5)
        self.agent.quick_text(instruction, clip, done)

    def _fix_text(self, sel):
        """Correct the highlighted text, or the line you're typing on, and type the fixed version over it."""
        import textops

        self._busy_ui("Fixing your text")

        def work():
            import time as _t

            import actions

            target = winutil.foreground_window()
            text = sel
            try:
                if not text:
                    _t.sleep(0.15)  # (let go of the talk key first)
                    actions.injecting = True
                    try:
                        actions.pyautogui.hotkey("shift", "home")  # select the line you're on
                    finally:
                        actions.injecting = False
                    _t.sleep(0.08)
                    text = actions.copy_selection()
            except Exception as e:  # noqa: BLE001
                self.log_exc(e)
            if not (text or "").strip():
                self._done_ui("Highlight the text you want fixed (or click at the end of the line), then ask again.", 6)
                return

            def done(result, err):
                if err or not result:
                    self._done_ui(err or "That didn't work - try again.", 6)
                    return
                if result.strip() == text.strip():
                    self._done_ui("Looks right already ✓", 3)
                    return
                if winutil.foreground_window() != target:
                    actions.set_clipboard_text(result)
                    self._done_ui("You switched windows, so the fixed text is on your clipboard instead.", 6)
                    return
                try:
                    actions.type_text(result.strip())  # typing over the selection replaces it
                    self._done_ui("Fixed ✓", 2)
                except Exception as e:  # noqa: BLE001
                    actions.set_clipboard_text(result)
                    self._done_ui(f"Couldn't type it ({e}) - the fixed text is on your clipboard.", 6)
            self.agent.quick_text(textops.FIX_PROMPT, text, done)
        threading.Thread(target=work, daemon=True).start()

    def _ocr(self, img):
        """Read the text in a picture (the box you dragged) and put it on the clipboard."""
        import base64
        import io

        import actions
        import textops

        self._busy_ui("Reading the text")

        def work():
            try:
                im = img.convert("RGB")
                if max(im.size) < 900:  # small text reads better a bit bigger
                    f = 900 / max(im.size)
                    im = im.resize((int(im.width * f), int(im.height * f)))
                im.thumbnail((2000, 2000))
                buf = io.BytesIO()
                im.save(buf, "PNG")
                resp = self.agent.client().messages.create(
                    model=self.settings.active_model, max_tokens=3000,
                    system="You copy text out of pictures exactly. Output only the text.",
                    messages=[{"role": "user", "content": [
                        {"type": "image", "source": {"type": "base64", "media_type": "image/png",
                                                     "data": base64.b64encode(buf.getvalue()).decode("ascii")}},
                        {"type": "text", "text": textops.OCR_PROMPT}]}])
                out = "".join(b.get("text", "") if isinstance(b, dict) else getattr(b, "text", "")
                              for b in resp.content).strip().strip("`")
            except Exception as e:  # noqa: BLE001
                self.log_exc(e)
                self._done_ui("I couldn't read that picture - try again.", 5)
                return
            if not out:
                self._done_ui("I didn't find any text in that part.", 4)
                return
            actions.set_clipboard_text(out)
            n = len([ln for ln in out.splitlines() if ln.strip()])
            self.q.put(("call", lambda: self.window.add("pip", f"Text copied:\n{out}")))
            self._done_ui(f"Copied {n} line{'s' if n != 1 else ''} of text - paste with Ctrl+V.", 4)
        threading.Thread(target=work, daemon=True).start()

    def _sticker(self, text):
        """Draw something ON the screen as a cut-out picture next to the mouse. False = let the AI sketch it."""
        import re

        subject = re.sub(r"(?i)\b(please|can you|could you|draw|sketch|doodle|paint|me|a picture of|an image of)\b|"
                         r"\b(on (my |the |this )?screen|here|on this|over (this|it|that)|on top of (this|it|that)?|"
                         r"next to (this|it|my mouse|the mouse)|where my mouse is|on (the |this )?(photo|picture|page|image))\b|"
                         r"ارسم|على الشاشة|هنا", " ", text)
        subject = re.sub(r"\s+", " ", subject).strip(" ,.!?")
        if len(subject) < 2:
            return False
        if re.search(r"(?i)\b(arrow|circle|box|line|underline|highlight)\b", subject):
            return False  # marks on the screen are the AI's job
        x, y = winutil.cursor_pos()
        self.island.set_state("thinking")
        self.island.set_detail("Drawing " + subject[:20])
        self.buddy.set_state("thinking")

        def work():
            try:
                import imagegen

                img = imagegen.generate(self.settings, subject, "sticker")
                cut = imagegen.cutout(img)
            except Exception as e:  # noqa: BLE001
                self.log_exc(e)
                self.q.put(("call", lambda: self._sticker_failed(text)))
                return

            def show():
                from overlay import Sticker

                self.island.set_state("idle")
                self.buddy.set_state("idle")
                self.buddy.celebrate()
                if not hasattr(self, "stickers"):
                    self.stickers = []
                self.stickers.append(Sticker(self.root, cut, x, y))
            self.q.put(("call", show))
        threading.Thread(target=work, daemon=True).start()
        return True

    def _sticker_failed(self, text):
        import fastpath

        self.island.set_state("idle")
        self.agent.ask(text + (fastpath.screen_drawing(text) or ""))  # the AI sketches it with pen strokes instead

    def _read_file_question(self, path):
        """'What am I agreeing to?' for a PDF you dropped on the bar."""
        import fastpath
        import pdfsolve

        self.island.set_state("thinking")
        self.island.set_detail("Reading " + os.path.basename(path)[:24])

        def work():
            try:
                out = pdfsolve._gemini(self.settings, [pdfsolve._file_part(path), {"text": fastpath.AGREE_PROMPT}],
                                       max_tokens=3000)
                self.q.put(("say", out, True))
            except Exception as e:  # noqa: BLE001
                self.q.put(("error", f"I couldn't read it: {e}"))
            self.q.put(("state", "idle"))
        threading.Thread(target=work, daemon=True).start()

    def _read_agreement(self, question):
        """Get the full text of the contract / terms on screen (not just what's visible), then review it."""
        import fastpath

        self.island.set_state("thinking")
        self.island.set_detail("Reading the document")

        def work():
            doc = ""
            try:
                import screenfind

                doc = screenfind.document_text(winutil.cursor_pos())
            except Exception as e:  # noqa: BLE001
                self.log_exc(e)
            if len(doc) > 300:
                q = (f"{question}\n\nThe user highlighted this text on screen - {fastpath.AGREE_PROMPT}\n"
                     f"\"\"\"\n{doc[:50000]}\n\"\"\"")
            else:  # couldn't read it as text (a scanned PDF, a picture): look at the screen instead
                q = (f"{question}\n\n{fastpath.AGREE_PROMPT} Read the document on the screen (scroll down to see "
                     "the rest if needed).")
            self.q.put(("call", lambda: self.agent.ask(q)))
        threading.Thread(target=work, daemon=True).start()

    def _power_saver(self, on):
        """Low battery: slower animations and the always-ready mic off; back to normal when plugged in."""
        self.buddy.saver = on
        try:
            self.recorder.set_keep_open(False if on else bool(self.settings["instant_mic"]))
        except Exception as e:  # noqa: BLE001
            self.log_exc(e)

    def _note(self, text):
        self.window.add("muted", text)
        self.bubble.say(text, 7)

    def _theme_cmd(self, text):
        """'change theme to midnight' / 'ocean theme'."""
        import re

        import theme

        m = re.search(r"\b(onyx|black|navy|midnight|ocean|graphite|plum)\s+theme\b|\btheme\s+(?:to\s+)?(onyx|black|navy|"
                      r"midnight|ocean|graphite|plum)\b", text, re.I)
        if not m:
            return False
        name = (m.group(1) or m.group(2)).lower().replace("black", "onyx")
        self.settings["theme"] = name
        self.settings.save()
        from learn import SuggestCard

        SuggestCard(self, f"Theme set to {name.title()}. Restart Tin now to see it?",
                    [("Restart now", self.restart, True), ("Later", None, False)])
        return True

    def _persona_cmd(self, text):
        """'be a teacher' / 'personality short' / 'be funny'."""
        import re

        import config

        m = re.search(r"\b(?:be (?:a |more )?|personality (?:to )?|switch to |talk like a )(professional|pro|friendly|friend|"
                      r"coach|butler|zen|calm|nerd|hype|gen-?z|teacher|short|brief|funny|roast|savage|swear\w*|rude|unfiltered)\b", text, re.I)
        if not m or len(text) > 45 or re.search(r"\b(email|mail|message|reply|letter|text|this|that|it|post)\b",
                                                  text, re.I):
            return False  # ("be more professional in this email" is about the writing, not about Tin)
        w = m.group(1).lower().replace("-", "")
        pid = {"professional": "pro", "friendly": "friend", "calm": "zen", "brief": "short", "funny": "roast",
               "genz": "genz", "swear": "savage", "swearing": "savage", "swearer": "savage", "rude": "savage",
               "unfiltered": "savage"}.get(w, w)
        ids = [p[0] for p in config.PERSONALITIES] + ["roast"]
        if pid not in ids:
            return False
        self.settings["personality"] = pid
        self.settings.save()
        self.bubble.say(f"Okay - {dict(config.PERSONALITIES).get(pid, pid).split(' - ')[0].lower()} mode.", 3)
        return True

    def restart(self):
        """Start a fresh Tin and close this one (for changes that need a restart, like the theme)."""
        import subprocess
        import sys

        here = os.path.dirname(os.path.abspath(__file__))
        exe = sys.executable.replace("python.exe", "pythonw.exe")
        try:
            subprocess.Popen(f'cmd /c timeout /t 2 /nobreak >nul & start "" "{exe}" "{os.path.join(here, "main.py")}"',
                             shell=True, creationflags=0x08000000)
        except Exception as e:  # noqa: BLE001
            self.log_exc(e)
            return
        self.quit()

    def _countdown(self):
        """What the bar counts down to: a meeting (📅) first, else a prayer (🕌)."""
        try:
            m = self.meetings.countdown() if hasattr(self, "meetings") else None
            if m:
                return m[0], m[1], "📅"
            p = self.prayers.countdown() if hasattr(self, "prayers") else None
            if p:
                return p[0], p[1], "🕌"
        except Exception:  # noqa: BLE001
            pass
        return None

    def explain_screen(self):
        """The bar's Explain button: what's on the screen right now, in plain words."""
        self.ask("Explain what's on my screen right now in simple words: what it is, what matters most, and what I "
                 "can do here. Keep it short.")

    def _look_cmd(self, text):
        """'make Tin bigger/smaller', 'move the bar to the right', 'Tin closer to the mouse' - instant."""
        import re

        low = text.lower().strip(" .!?")
        order = ["small", "medium", "large", "xl"]
        msg = None
        if self._watch_cmd(low):
            return True
        if re.fullmatch(r"(?:tin,? )?(?:hide(?: yourself)?|get out of (?:the|my) way|disappear|go hide|move out of "
                        r"the way|اختفي|استخبى)(?: please)?", low):
            self.settings["buddy_visible"] = False
            self.buddy.show(False)
            self.settings.save()
            self.bubble.say("Hidden - I'm still listening. Say \"come back\" when you want me.", 3)
            return True
        if re.fullmatch(r"(?:tin,? )?(?:come back|show yourself|where are you|appear|unhide|show up|ارجع|انت فين)"
                        r"(?: please)?", low):
            self.settings["buddy_visible"] = True
            self.buddy.show(not self.settings["mini_mode"])
            self.settings.save()
            self.bubble.say("I'm back!", 2)
            return True
        if re.search(r"\b(make )?(tin|the companion|yourself)( a bit| a little)? (bigger|larger)\b|\bbigger tin\b|كبر", low):
            i = order.index(self.settings["buddy_size"]) if self.settings["buddy_size"] in order else 1
            self.settings["buddy_size"] = order[min(len(order) - 1, i + 1)]
            msg = "Bigger." if i + 1 < len(order) else "That's the biggest size."
        elif re.search(r"\b(make )?(tin|the companion|yourself)( a bit| a little)? (smaller|tinier)\b|\bsmaller tin\b|صغر", low):
            i = order.index(self.settings["buddy_size"]) if self.settings["buddy_size"] in order else 1
            self.settings["buddy_size"] = order[max(0, i - 1)]
            msg = "Smaller." if i > 0 else "That's the smallest size."
        elif re.search(r"\b(tin|stay|come|be|sit)\b.*\bcloser\b", low):
            self.settings["buddy_gap"] = "close"
            msg = "I'll stay right next to the pointer."
        elif re.search(r"\b(tin|stay|move|go|sit)\b.*\b(further|farther|away)\b.*\b(mouse|pointer|cursor)\b", low):
            self.settings["buddy_gap"] = "far"
            msg = "I'll keep a bit more distance from the pointer."
        else:
            m = re.search(r"\b(?:move|put)\s+(?:the\s+)?(?:bar|island|top bar)\s+(?:to\s+)?(?:the\s+)?(?:top\s+)?"
                          r"(right|left|cent(?:er|re)|middle)\b", low)
            if not m:
                return False
            side = {"right": "right", "left": "left"}.get(m.group(1), "center")
            self.settings["island_pos"] = side
            self.island._geo = None
            self.island._place()
            msg = f"Moved the bar to the {'centre' if side == 'center' else side}."
        try:
            self.settings.save()
        except Exception as e:  # noqa: BLE001
            self.log_exc(e)
        self.buddy.set_size(self.settings["buddy_size"], self.settings["buddy_gap"])
        self.bubble.say(msg, 3)
        return True

    WATCH = __import__("re").compile(
        r"\b(?:tell|let|ping|call|notify|alert|wake)\s+me\s+(?:know\s+)?when\s+(?P<what>.{1,40}?)\s+"
        r"(?:changes?|finish(?:es|ed)?|is done|'s done|are done|is ready|'s ready|loads?|is loaded|ends?|"
        r"completes?|is complete|updates?|comes? (?:in|up)|appears?|turns?\s+\w+)\b")

    def _watch_cmd(self, low):
        """'Tell me when this download finishes' / 'tell me when it changes': watch the window you're in and
        speak up the moment it changes, without you staring at it (up to 30 minutes)."""
        m = self.WATCH.search(low.replace("'s ", " is "))
        if not m:
            return False
        import winutil

        _h, rect = winutil.foreground_rect()
        if rect[2] - rect[0] < 50 or rect[3] - rect[1] < 50:
            return False
        what = (m.group("what") or "it").strip() or "it"
        self._watch_gen = getattr(self, "_watch_gen", 0) + 1
        gen = self._watch_gen
        self.bubble.say(f"Okay - I'll watch it and tell you when {what} changes.", 3)

        def small(img):
            return img.convert("L").resize((96, 64))

        def work():
            from PIL import ImageChops, ImageGrab, ImageStat

            try:
                base = small(ImageGrab.grab(bbox=rect, all_screens=True))
            except Exception as e:  # noqa: BLE001
                self.log_exc(e)
                return
            t0 = time.time()
            calm = 0
            while gen == self._watch_gen and time.time() - t0 < 30 * 60:
                time.sleep(2)
                try:
                    now = small(ImageGrab.grab(bbox=rect, all_screens=True))
                except Exception:  # noqa: BLE001
                    continue
                diff = ImageStat.Stat(ImageChops.difference(base, now)).mean[0]
                if diff > 6:  # changed - wait until it settles (a progress bar keeps moving)
                    calm = 0
                    base2 = now
                    time.sleep(1.5)
                    try:
                        again = small(ImageGrab.grab(bbox=rect, all_screens=True))
                    except Exception:  # noqa: BLE001
                        continue
                    if ImageStat.Stat(ImageChops.difference(base2, again)).mean[0] < 2.5:
                        msg = f"Heads up - {what} changed!" if what != "it" else "Heads up - it changed!"
                        self.q.put(("call", lambda: (self.bubble.say(msg, 6), self.speak_answer(msg) if self.settings["speak_answers"] else None)))
                        return
                    base = again
                else:
                    calm += 1
            if gen == self._watch_gen:
                self.q.put(("call", lambda: self.bubble.say("I stopped watching - nothing changed in 30 minutes.", 4)))
        threading.Thread(target=work, daemon=True).start()
        return True

    def open_pen(self):
        """Draw on the screen yourself: pen, highlighter, arrows, boxes."""
        try:
            self.island.collapse()
        except Exception:  # noqa: BLE001
            pass
        self.pen.open()

    def review_cards(self):
        """Flashcards: the quiz questions you got wrong, asked again until you get each right twice."""
        import quiz

        qs = quiz.due_cards(5)
        if not qs:
            self.bubble.say("No flashcards yet - they're the quiz questions you get wrong. Say \"quiz me\" after I explain something.", 5)
            return
        left = len(quiz.load_cards())

        def closed(score, n):
            now = len(quiz.load_cards())
            msg = f"Cards: {score} of {n} right."
            msg += f" {left - now} learnt!" if left > now else ""
            msg += f" {now} still to learn." if now else " All cards learnt - nice!"
            self.bubble.say(msg, 4)
        quiz.QuizCard(self.root, qs, on_right=self.buddy.celebrate, on_wrong=lambda: self.buddy.set_state("error"),
                      on_close=closed, title="Flashcards")

    def _paste_on_bar(self):
        """Right-click the bar: solve the PDF / worksheet picture you copied (Ctrl+C in File Explorer)."""
        try:
            import pdffill
            if pdffill.paste(self):
                return
        except Exception as e:  # noqa: BLE001
            self.log_exc(e)
        self.bubble.say("Copy a PDF (Ctrl+C on it in File Explorer) or a screenshot of a worksheet, then "
                        "right-click me - I'll solve it inside the PDF.", 7)

    def toggle_mic(self):
        if self.recorder.recording:
            self.stop_listening()
        else:
            self.root.withdraw()  # (the settings window, if open) out of the way while you talk
            self.start_listening()

    def mic_test(self, lang, cb):
        def work():
            import time

            from voice import Recorder, transcribe

            r = Recorder()
            try:
                r.start()
                time.sleep(4)
                text = transcribe(r.stop(), lang)
                self.q.put(("call", lambda: cb(text, None)))
            except Exception as e:  # noqa: BLE001
                try:
                    r.stop()
                except Exception:
                    pass
                self.log_exc(e)
                msg = f"Microphone problem: {e}"
                self.q.put(("call", lambda: cb("", msg)))

        threading.Thread(target=work, daemon=True).start()

    def test_key(self, provider, key, model, cb, account=""):
        """Check a key in the background. cb(ok, message, models=None, used_model=None) runs on the UI thread."""
        def work():
            models, used = None, model
            try:
                if provider == "anthropic":
                    import anthropic

                    anthropic.Anthropic(api_key=key, max_retries=1, timeout=30).messages.create(
                        model=model, max_tokens=8, messages=[{"role": "user", "content": "Say hi"}])
                else:
                    import providers

                    if provider == "openrouter":
                        providers.check_key(key)
                    models = providers.fetch_models(provider, key) if provider != "cloudflare" else None
                    if models is not None:
                        ids = [x[0] for x in models]
                        if used not in ids:
                            used = providers.pick_default_for(provider, models)
                        if not used:
                            raise RuntimeError("No models that can see the screen and use tools were found for this key.")
                    if models is not None:
                        # Getting the model list already proves the key works - save it right away.
                        self.q.put(("call", lambda: cb(True, "", models, used)))
                        return
                    others = [x[0] for x in (models or []) if x[0] != used][:4]
                    client = providers.make_client(provider, key, account, timeout=60, fallbacks=others)
                    try:
                        client.messages.create(model=used, max_tokens=8,
                                               messages=[{"role": "user", "content": "Say hi"}])
                        used = client.sticky or used
                    except providers.OpenRouterError as busy:
                        if models is None or not str(busy).startswith(("503", "529", "429")):
                            raise
                        # The key is fine (it listed the models) - the models are just busy right now.
                        self.q.put(("call", lambda: cb(True, "BUSY", models, used)))
                        return
                self.q.put(("call", lambda: cb(True, "", models, used)))
            except Exception as e:  # noqa: BLE001
                self.log_exc(e)
                msg = friendly_error(e)
                self.q.put(("call", lambda: cb(False, msg, models, used if models else None)))

        threading.Thread(target=work, daemon=True).start()

    def log_exc(self, e):
        log.error("".join(traceback.format_exception(type(e), e, e.__traceback__)))

    def restart(self):
        """Start a fresh Tin a moment after this one has closed, then close this one."""
        import subprocess

        script = os.path.abspath(sys.argv[0] if sys.argv and sys.argv[0].endswith(".py") else __file__)
        exe = sys.executable.replace("python.exe", "pythonw.exe")
        try:
            subprocess.Popen(f'cmd /c ping -n 4 127.0.0.1 >nul & start "" "{exe}" "{script}"', shell=True,
                             cwd=os.path.dirname(script), creationflags=0x08000000)  # CREATE_NO_WINDOW
        except Exception as e:  # noqa: BLE001
            self.log_exc(e)
            return
        self.root.after(1200, self.quit)

    def quit(self):
        try:
            self.guard.ok()  # a normal quit is not a crash
            if getattr(self, "hang_watch", None):
                self.hang_watch.stop()
        except Exception:  # noqa: BLE001
            pass
        try:
            winutil.restore_cursor(force=True)
            self.agent.stop()
            self.stop_speaking()
            if self.hotkeys:
                self.hotkeys.stop()
            if self.recorder.recording:
                self.recorder.stop()
        finally:
            try:
                winutil.restore_cursors()
            except Exception:
                pass
            if getattr(self, "tray", None):
                self.tray.close()
            self.root.destroy()

    def run(self):
        self.root.mainloop()


class UiBridge:
    """What the agent (background thread) uses to talk to the UI safely."""

    def __init__(self, app):
        self.app = app

    def state(self, s):
        self.app.q.put(("state", s))

    def say(self, text, final=False):
        self.app.q.put(("say", text, final))

    def error(self, text):
        self.app.q.put(("error", text))

    def log(self, text):
        self.app.q.put(("log", text))

    def point(self, x, y, label=""):
        self.app.q.put(("point", x, y, label))

    def draw(self, shapes):
        self.app.q.put(("draw", shapes))

    def whiteboard(self, spec):
        self.app.q.put(("whiteboard", spec))

    def hands_off(self):
        return self.app.hands_off

    def pin(self, text):
        self.app.q.put(("call", lambda: self.app.pin(text)))

    def live_translate(self, on, language="English"):
        self.app.q.put(("call", lambda: (self.app.live.start(language) if on else self.app.live.stop())))

    def start_job(self, inp):
        return self.app.jobs.start(inp)

    def job_status(self):
        return self.app.jobs.summary()

    def timer(self, seconds, label):
        self.app.add_timer(seconds, label)

    def timer_left(self):
        """Seconds until the next timer goes off, or None."""
        import time as _t

        with self.app._timers_lock:
            dues = [getattr(t, "due", 0) for t in self.app.timers]
        return max(0, min(dues) - _t.time()) if dues else None

    def cancel_timers(self):
        return self.app.cancel_timers()

    def confirm(self, desc, timeout=95):
        holder, ev = [], threading.Event()
        self.app.q.put(("confirm", desc, holder, ev))
        while not ev.wait(0.1):
            if self.app.agent.stop_event.is_set():
                return False
            timeout -= 0.1
            if timeout <= 0:
                return False
        return bool(holder and holder[0])


def main():
    if sys.platform != "win32":
        print("Tin is made for Windows.")
    else:
        import ctypes

        # Own taskbar identity, so a pinned Tin icon groups with the running window.
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
        except Exception:
            pass
        # Only one Tin at a time: clicking the icon again just brings the window forward.
        ctypes.windll.kernel32.CreateMutexW(None, False, "NixBuddySingleInstance")
        if ctypes.windll.kernel32.GetLastError() == 183:  # ERROR_ALREADY_EXISTS
            from tray import ask_running_tin_to_show

            if ask_running_tin_to_show():
                return
            hwnd = ctypes.windll.user32.FindWindowW(None, "Tin")
            if hwnd:
                ctypes.windll.user32.ShowWindow(hwnd, 9)  # SW_RESTORE
                ctypes.windll.user32.SetForegroundWindow(hwnd)
            return
    App().run()


if __name__ == "__main__":
    main()
