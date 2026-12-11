"""Tin's main window: Chat, Settings and Help."""
import os
import re
import tkinter as tk
import webbrowser
from tkinter import ttk

import config
import winutil
from theme import C, FONT, FONT_B, FONT_H2, FONT_S
from widgets import Btn, bit_head, card, check, combo, entry, label, radio

STATE_TEXT = {
    "idle": ("Ready", C["green"]),
    "listening": ("Listening…", C["green"]),
    "thinking": ("Thinking…", C["purple"]),
    "waiting": ("Waiting for your OK", C["yellow"]),
    "acting": ("Working on your PC…", C["blue"]),
    "error": ("Problem", C["red"]),
}


def _mixc(a, b, t):
    a, b = a.lstrip("#"), b.lstrip("#")
    ca = [int(a[i:i + 2], 16) for i in (0, 2, 4)]
    cb = [int(b[i:i + 2], 16) for i in (0, 2, 4)]
    return "#%02x%02x%02x" % tuple(int(ca[i] + (cb[i] - ca[i]) * t) for i in range(3))


class MainWindow:
    def __init__(self, app):
        self.app = app
        self.s = app.settings
        root = self.root = app.root
        root.title("Tin settings")
        root.configure(bg=C["bg"])
        k = winutil.dpi_scale()
        root.geometry(f"{int(520 * k)}x{int(600 * k)}")
        root.minsize(int(440 * k), int(420 * k))
        root.protocol("WM_DELETE_WINDOW", app.hide_window)  # closing hides Tin in the tray; Quit exits
        try:
            root.iconbitmap(app.icon_path)
        except Exception:
            pass

        # header
        head = tk.Frame(root, bg=C["bg"], padx=16, pady=12)
        head.pack(fill="x")
        bit_head(head, int(40 * winutil.dpi_scale())).pack(side="left")
        tk.Label(head, text="Tin", bg=C["bg"], fg=C["text"], font=("Segoe UI Semibold", 16)).pack(side="left", padx=8)
        self.status = tk.Label(head, text="●  Ready", bg=C["card2"], fg=C["green"], font=FONT_S, padx=10, pady=3)
        self.status.pack(side="left", padx=6)
        Btn(head, "Quit", app.quit, kind="ghost").pack(side="right")  # closing the window just hides Tin

        # tabs
        tabs = tk.Frame(root, bg=C["bg"], padx=16)
        tabs.pack(fill="x")
        self.tab_btns = {}
        self.tab_bars = {}
        for name in ("Settings", "Help"):  # no chat page: answers come in pop-ups by your mouse
            cell = tk.Frame(tabs, bg=C["bg"])
            cell.pack(side="left", padx=(0, 4))
            b = tk.Label(cell, text=name, bg=C["bg"], fg=C["muted"], font=FONT_B, padx=12, pady=6, cursor="hand2")
            b.pack()
            bar = tk.Frame(cell, bg=C["bg"], height=2)
            bar.pack(fill="x", padx=10)
            b.bind("<Button-1>", lambda e, n=name: self.show_tab(n))
            b.bind("<Enter>", lambda e, w=b: w.cget("fg") != C["accent"] and w.config(fg=C["text"]))
            b.bind("<Leave>", lambda e, w=b: w.cget("fg") != C["accent"] and w.config(fg=C["muted"]))
            self.tab_btns[name] = b
            self.tab_bars[name] = bar
        tk.Frame(root, bg=C["border"], height=1).pack(fill="x", padx=16)

        self.pages = tk.Frame(root, bg=C["bg"])
        self.pages.pack(fill="both", expand=True)
        self.page = {
            "Chat": self._build_chat(),
            "Settings": self._build_settings(),
            "Help": self._build_help(),
        }
        self.show_tab("Settings")
        root.update_idletasks()
        winutil.exclude_from_capture(root)
        winutil.dark_titlebar(root, C["bg"])

    # ---------- tabs ----------
    def show_tab(self, name):
        if name not in self.tab_btns:
            name = "Settings"
        for n, f in self.page.items():
            f.pack_forget()
            if n in self.tab_btns:
                self.tab_btns[n].config(fg=C["muted"])
                self.tab_bars[n].config(bg=C["bg"])
        self.page[name].pack(fill="both", expand=True)
        self.tab_btns[name].config(fg=C["accent"])
        self.tab_bars[name].config(bg=C["accent"])
        if name == "Settings":
            self._load_settings()

    def set_state(self, state):
        text, col = STATE_TEXT.get(state, STATE_TEXT["idle"])
        self.status.config(text="●  " + text, fg=col)
        self.stop_btn.set_enabled(state not in ("idle", "error"))

    # ---------- chat ----------
    def _build_chat(self):
        f = tk.Frame(self.pages, bg=C["bg"], padx=16, pady=12)
        wrap = tk.Frame(f, bg=C["card"], highlightthickness=1, highlightbackground=C["border"])
        wrap.pack(fill="both", expand=True)
        self.log_box = tk.Text(wrap, bg=C["card"], fg=C["text"], font=FONT, wrap="word", relief="flat",
                               padx=12, pady=10, state="disabled", cursor="arrow", spacing1=2, spacing3=6)
        sb = ttk.Scrollbar(wrap, orient="vertical", command=self.log_box.yview)
        self.log_box.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.log_box.pack(side="left", fill="both", expand=True)
        self.log_box.tag_config("you_h", foreground=C["accent2"], font=FONT_B)
        self.log_box.tag_config("pip_h", foreground=C["green"], font=FONT_B)
        self.log_box.tag_config("action", foreground=C["blue"], font=FONT_S)
        self.log_box.tag_config("error", foreground=C["red"])
        self.log_box.tag_config("muted", foreground=C["muted"], font=FONT_S)
        # chat-style layout: your messages indented to the right on a lighter strip, Tin's on the left
        self.log_box.tag_config("you_h", justify="right", rmargin=10, spacing1=10)
        self.log_box.tag_config("you_t", justify="right", lmargin1=70, lmargin2=70, rmargin=10,
                                background=C["card2"], spacing3=4)
        self.log_box.tag_config("pip_h", spacing1=10, lmargin1=10)
        self.log_box.tag_config("pip_t", lmargin1=10, lmargin2=10, rmargin=60, spacing3=2,
                                background=_mixc(C["card"], C["accent"], 0.10))
        self.log_box.tag_config("error", lmargin1=10, lmargin2=10, rmargin=60)
        self.log_box.tag_config("muted", lmargin1=10, lmargin2=10, justify="center")

        bar = tk.Frame(f, bg=C["bg"], pady=10)
        bar.pack(fill="x")
        self.input = entry(bar, width=30)
        self.input.pack(side="left", fill="x", expand=True, ipady=7)
        self.input.bind("<Return>", lambda e: self._send())
        self.mic_btn = Btn(bar, "\uE720", self.app.toggle_mic, kind="secondary")
        self.mic_btn.config(font=(winutil.icon_font(self.root), 11), padx=10)
        self.mic_btn.pack(side="left", padx=(8, 0))
        Btn(bar, "Send", self._send).pack(side="left", padx=(8, 0))
        self.hands_btn = Btn(bar, "Hands-off", lambda: self.app.set_hands_off(not self.app.hands_off), kind="secondary")
        # (not shown: hands-off lives on the island and Ctrl+Alt+H)
        self.stop_btn = Btn(bar, "Stop", self.app.stop, kind="danger")
        self.stop_btn.pack(side="left", padx=(8, 0))
        self.stop_btn.set_enabled(False)

        ptt = self.s["ptt_key"].upper()
        self.hint = label(f, "", "small")
        self.hint.pack(anchor="w")
        self._update_hint()
        row = tk.Frame(f, bg=C["bg"])
        row.pack(fill="x", pady=(4, 0))
        tk.Label(row, text="New conversation", bg=C["bg"], fg=C["muted"], font=FONT_S, cursor="hand2").pack(side="left")
        row.winfo_children()[0].bind("<Button-1>", lambda e: self.app.new_conversation())
        self._history = []
        self._restore_chat()
        menu = tk.Menu(self.root, tearoff=0, bg=C["card2"], fg=C["text"], activebackground=C["accent"],
                       activeforeground=C["ink"], bd=0, font=FONT)
        menu.add_command(label="Copy", command=self._copy_sel)
        menu.add_command(label="Copy Tin's last answer", command=self._copy_last)
        menu.add_command(label="Copy whole chat", command=self._copy_all)
        menu.add_separator()
        menu.add_command(label="Clear chat", command=self._clear_chat)
        self.log_box.bind("<Button-3>", lambda e: menu.tk_popup(e.x_root, e.y_root))
        self.log_box.bind("<Control-c>", lambda e: (self._copy_sel(), "break")[1])
        return f

    # ---------- chat history (kept between runs) ----------
    def _chat_file(self):
        return os.path.join(config.APP_DIR, "chat.json")

    def _restore_chat(self):
        import json

        try:
            with open(self._chat_file(), encoding="utf-8") as fh:
                items = json.load(fh)[-60:]
        except Exception:
            return
        if not items:
            return
        for who, text in items:
            self.add(who, text, save=False)
            self._history.append([who, text])
        self.add("muted", "— earlier chats above —", save=False)

    def _save_chat_later(self):
        if getattr(self, "_save_job", None):
            return
        self._save_job = self.root.after(1500, self._save_chat)

    def _save_chat(self):
        import json

        self._save_job = None
        try:
            os.makedirs(config.APP_DIR, exist_ok=True)
            with open(self._chat_file(), "w", encoding="utf-8") as fh:
                json.dump(self._history[-150:], fh, ensure_ascii=False)
        except Exception:
            pass

    def _clip(self, text):
        if text:
            self.root.clipboard_clear()
            self.root.clipboard_append(text)

    def _copy_sel(self):
        try:
            self._clip(self.log_box.get("sel.first", "sel.last"))
        except tk.TclError:
            pass

    def _copy_last(self):
        for who, text in reversed(self._history):
            if who == "pip":
                self._clip(text)
                return

    def _copy_all(self):
        self._clip("\n\n".join(("You: " if w == "you" else "Tin: ") + t
                                 for w, t in self._history if w in ("you", "pip")))

    def _clear_chat(self):
        self.log_box.config(state="normal")
        self.log_box.delete("1.0", "end")
        self.log_box.config(state="disabled")
        self._history = []
        self._save_chat()

    def _update_hint(self):
        ptt = self.s["ptt_key"].upper()
        self.hint.config(text=f"Hold {ptt} to talk  •  Ctrl+Alt+Space type  •  Ctrl+Alt+Space, Space history  •  Ctrl+Alt+X stop")

    def _send(self):
        text = self.input.get().strip()
        if not text:
            return
        self.input.delete(0, "end")
        self.root.iconify()  # get out of the way so Tin can see/use the screen
        self.root.after(350, lambda: self.app.ask(text))

    def add(self, who, text, save=True):
        if save and who in ("you", "pip", "error") and hasattr(self, "_history"):
            self._history.append([who, text])
            self._save_chat_later()
        b = self.log_box
        b.config(state="normal")
        if who == "you":
            b.insert("end", "You\n", "you_h")
            b.insert("end", " " + text + " \n", "you_t")
        elif who == "pip":
            b.insert("end", "Tin\n", "pip_h")
            b.insert("end", " " + text + " \n", "pip_t")
            if save:
                self._answer_tools(text)
        elif who == "action":
            b.insert("end", "   ›  " + text + "\n", "action")
        elif who == "error":
            b.insert("end", "Tin\n", "pip_h")
            b.insert("end", text + "\n", "error")
        else:
            b.insert("end", text + "\n", "muted")
        b.config(state="disabled")
        b.see("end")

    def _answer_tools(self, answer):
        """Small Copy / Redo / Shorter links under each answer."""
        b = self.log_box
        question = next((t for w, t in reversed(self._history[:-1]) if w == "you"), None) \
            if hasattr(self, "_history") else None
        row = tk.Frame(b, bg=C["card"])
        for name, fn in (("Copy", lambda: self._clip(answer)),
                         ("Redo", (lambda: self.app.ask(question.split("\n")[0])) if question else None),
                         ("Shorter", lambda: self._shorter(answer))):
            if fn is None:
                continue
            lb = tk.Label(row, text=name, bg=C["card"], fg=C["muted"], font=("Segoe UI", 8), cursor="hand2", padx=5)
            lb.pack(side="left")
            lb.bind("<Button-1>", lambda e, f=fn, w=lb: (f(), w.config(fg=C["accent2"])))
            lb.bind("<Enter>", lambda e, w=lb: w.config(fg=C["text"]))
            lb.bind("<Leave>", lambda e, w=lb: w.config(fg=C["muted"]))
        b.insert("end", "  ")
        b.window_create("end", window=row)
        b.insert("end", "\n")

    def _shorter(self, answer):
        self.add("muted", "Making it shorter…", save=False)

        def done(res, err):
            def ui():
                if res:
                    self.add("pip", res)
                    if self.s["speak_answers"]:
                        self.app.speak_answer(res)
                else:
                    self.add("error", err or "Couldn't shorten it.")
            self.app.q.put(("call", ui))

        self.app.agent.quick_text("Say this more briefly, in 1-2 short sentences, same language.", answer, done)

    def set_hands_off(self, on):
        self.hands_btn._bg = C["accent"] if on else C["card2"]
        self.hands_btn._fg = C["ink"] if on else C["text"]
        self.hands_btn.config(bg=self.hands_btn._bg, fg=self.hands_btn._fg,
                              text="Hands-off: ON" if on else "Hands-off")

    def set_mic(self, on):
        self.mic_btn.config(bg=C["green"] if on else C["card2"])
        self.mic_btn._bg = C["green"] if on else C["card2"]

    # ---------- settings ----------
    def _build_settings(self):
        outer = tk.Frame(self.pages, bg=C["bg"])
        canvas = tk.Canvas(outer, bg=C["bg"], highlightthickness=0)
        sb = ttk.Scrollbar(outer, orient="vertical", command=canvas.yview)
        f = tk.Frame(canvas, bg=C["bg"], padx=16, pady=12)
        f.bind("<Configure>", lambda e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.create_window((0, 0), window=f, anchor="nw")
        canvas.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        canvas.pack(side="left", fill="both", expand=True)
        self._scrollers = getattr(self, "_scrollers", {})
        self._scrollers["Settings"] = canvas
        canvas.bind_all("<MouseWheel>", self._wheel)

        # AI provider, key and model
        import providers

        c = card(f)
        c.pack(fill="x", pady=(0, 10))
        label(c, "AI brain", FONT_H2, bg=C["card"]).pack(anchor="w")
        self.prov = tk.StringVar()
        prow = tk.Frame(c, bg=C["card"])
        prow.pack(anchor="w", pady=(6, 0))
        label(prow, "Provider:", bg=C["card"]).pack(side="left")
        self.prov_box = combo(prow, [providers.INFO[p]["label"] for p in providers.ORDER], width=46)
        self.prov_box.pack(side="left", padx=8)
        self.prov_box.bind("<<ComboboxSelected>>",
                           lambda e: self.prov.set(providers.ORDER[max(0, self.prov_box.current())]))
        self.prov.trace_add("write", lambda *a: self._prov_changed())
        self.key_state = label(c, "", bg=C["card"])
        self.key_state.pack(anchor="w", pady=(8, 4))
        self.acct_row = tk.Frame(c, bg=C["card"])
        label(self.acct_row, "Account ID:", bg=C["card"]).pack(side="left")
        self.acct_entry = entry(self.acct_row, width=34)
        self.acct_entry.pack(side="left", padx=6, ipady=3)
        self.key_row = row = tk.Frame(c, bg=C["card"])
        row.pack(fill="x")
        self.key_entry = entry(row, width=36, show="•")
        self.key_entry.pack(side="left", ipady=4)
        self.key_test = Btn(row, "Save & test", self._save_key)
        self.key_test.pack(side="left", padx=8)
        label(c, "Model", "bold", bg=C["card"]).pack(anchor="w", pady=(10, 4))
        mrow = tk.Frame(c, bg=C["card"])
        mrow.pack(fill="x")
        self.model_box = combo(mrow, [], width=44)
        self.model_box.pack(side="left")
        self.refresh_btn = Btn(mrow, "Load models", self._load_models, kind="secondary")
        self.models = []
        self.prov_note = label(c, "", "small", bg=C["card"], wraplength=460)
        self.prov_note.pack(anchor="w", pady=(6, 0))
        row2 = tk.Frame(c, bg=C["card"])
        row2.pack(fill="x", pady=(8, 0))
        get_link = tk.Label(row2, text="Get a key ↗", bg=C["card"], fg=C["accent2"], font=FONT_S, cursor="hand2")
        get_link.pack(side="left")
        get_link.bind("<Button-1>", lambda e: webbrowser.open(self._info()["key_url"]))
        rm = tk.Label(row2, text="Remove key", bg=C["card"], fg=C["red"], font=FONT_S, cursor="hand2")
        rm.pack(side="right")
        rm.bind("<Button-1>", lambda e: self._remove_key())

        # Control
        c = card(f)
        c.pack(fill="x", pady=(0, 10))
        label(c, "When I control your PC", FONT_H2, bg=C["card"]).pack(anchor="w")
        self.approval = tk.StringVar()
        for val, text in config.APPROVAL_MODES:
            radio(c, text, self.approval, val).pack(anchor="w")

        # Voice - the essentials only; the fine-tuning is under "More settings"
        c = card(f)
        c.pack(fill="x", pady=(0, 10))
        label(c, "Voice", FONT_H2, bg=C["card"]).pack(anchor="w")

        def line(parent, text):
            row = tk.Frame(parent, bg=C["card"])
            row.pack(anchor="w", pady=(6, 0))
            label(row, text, bg=C["card"], fg=C["muted"], width=16).pack(side="left")
            return row

        self.ptt_box = combo(line(c, "Talk key"), [k.upper() for k in config.PTT_KEYS], width=12)
        self.ptt_box.pack(side="left")
        self.lang_box = combo(line(c, "I listen in"), [l[1] for l in config.VOICE_LANGUAGES], width=20)
        self.lang_box.pack(side="left")
        try:
            from voice import Recorder

            self.mic_names = [""] + Recorder.microphones()
        except Exception:  # noqa: BLE001
            self.mic_names = [""]
        self.mic_box = combo(line(c, "Microphone"), ["Windows default"] + self.mic_names[1:], width=34)
        self.mic_box.pack(side="left")
        self.pers_box = combo(line(c, "Personality"), [p[1].split(" - ")[0] for p in config.PERSONALITIES], width=20)
        self.pers_box.pack(side="left")
        row = line(c, "Voice")
        self.engine_box = combo(row, [e[1] for e in config.VOICE_ENGINES], width=34)
        self.engine_box.pack(side="left")
        Btn(row, "Test", self._test_voice, kind="secondary").pack(side="left", padx=8)
        self.speak_var = tk.BooleanVar()
        check(c, "Speak answers out loud", self.speak_var).pack(anchor="w", pady=(8, 0))

        # Look
        c = card(f)
        c.pack(fill="x", pady=(0, 10))
        label(c, "Look", FONT_H2, bg=C["card"]).pack(anchor="w")
        import theme as _theme

        self.accent_value = _theme.resolve(self.s["accent"])[0]
        row = line(c, "Colour")
        self._swatches = {}
        for name, (hx, _light) in _theme.ACCENTS.items():
            sw = tk.Canvas(row, width=26, height=26, bg=C["card"], highlightthickness=0, cursor="hand2")
            sw.create_oval(4, 4, 22, 22, fill=hx, outline=C["card"], width=2, tags="dot")
            sw.pack(side="left", padx=1)
            sw.bind("<Button-1>", lambda e, h=hx: self._pick_accent(h))
            self._swatches[hx.lower()] = sw
        self.light_var = tk.BooleanVar()
        check(c, "Light mode (applies after a restart)", self.light_var).pack(anchor="w", pady=(8, 0))
        self.buddy_var = tk.BooleanVar()
        check(c, "Show Tin next to my mouse", self.buddy_var).pack(anchor="w")
        self.island_var = tk.BooleanVar()
        check(c, "Show the island at the top of the screen", self.island_var).pack(anchor="w")

        # Startup
        c = card(f)
        c.pack(fill="x", pady=(0, 10))
        label(c, "Startup", FONT_H2, bg=C["card"]).pack(anchor="w")
        self.startup_var = tk.BooleanVar()
        check(c, "Start Tin when Windows starts", self.startup_var).pack(anchor="w", pady=(6, 0))
        self.hidden_var = tk.BooleanVar()
        check(c, "Start hidden in the tray", self.hidden_var).pack(anchor="w")

        # More settings (folded away)
        more = card(f)
        more.pack(fill="x", pady=(0, 10))
        head = tk.Label(more, text="More settings  \u203a", bg=C["card"], fg=C["text"], font=FONT_H2,
                        cursor="hand2", anchor="w")
        head.pack(fill="x")
        body = tk.Frame(more, bg=C["card"])

        def toggle(_e=None):
            if body.winfo_manager():
                body.pack_forget()
                head.config(text="More settings  \u203a")
            else:
                body.pack(fill="x", pady=(4, 0))
                head.config(text="More settings  \u2039")
        head.bind("<Button-1>", toggle)

        def sub(title):
            label(body, title, "bold", bg=C["card"]).pack(anchor="w", pady=(12, 0))

        sub("Voices")
        import voice as _voice
        from voice import NATURAL_VOICES

        self.edge_ids = list(_voice.EDGE_VOICES.keys())
        edge_labels = {"warm": "Ava - warm US female", "guy": "Andrew - calm US male",
                       "aria": "Aria - clear US female", "jenny": "Jenny - assistant US female",
                       "sonia": "Sonia - British female", "ryan": "Ryan - British male",
                       "ar": "Salma - Egyptian Arabic", "ar-male": "Shakir - Egyptian Arabic male"}
        self.edge_box = combo(line(body, "Neural voice"), [edge_labels.get(k, k) for k in self.edge_ids], width=30)
        self.edge_box.pack(side="left")
        self.nat_ids = [v[0] for v in NATURAL_VOICES]
        self.nat_box = combo(line(body, "Natural voice"), [v[1] for v in NATURAL_VOICES], width=30)
        self.nat_box.pack(side="left")
        self.voices = ["Automatic - calm female voice", "Automatic - calm male voice"] + self.app.speaker.voices()
        self.voice_ids = ["auto-female", "auto-male"] + self.app.speaker.voices()
        self.voice_box = combo(line(body, "Windows voice"), self.voices, width=30)
        self.voice_box.pack(side="left")
        self.rates = list(range(-4, 5))
        self.rate_box = combo(line(body, "Speed"), [("Normal" if r == 0 else f"{r:+d}") for r in self.rates], width=8)
        self.rate_box.pack(side="left")

        sub("Listening")
        self.stt_box = combo(line(body, "Voice to text"), ["Gemini - most accurate", "Google basic - free, simpler"],
                             width=30)
        self.stt_box.pack(side="left")
        self.mic_var = tk.BooleanVar()
        check(body, "Keep the mic ready so first words aren't cut off", self.mic_var).pack(anchor="w", pady=(6, 0))
        self.wake_var = tk.BooleanVar()
        check(body, "\"Hey Tin\" - talk without holding a key", self.wake_var).pack(anchor="w")
        self.follow_var = tk.BooleanVar()
        check(body, "Keep listening for a few seconds after answering, for follow-ups", self.follow_var).pack(anchor="w")
        self.errhelp_var = tk.BooleanVar()
        check(body, "Show \"Explain this error\" next to error pop-ups", self.errhelp_var).pack(anchor="w")
        self.power_var = tk.BooleanVar()
        check(body, "Battery and Wi-Fi heads-ups (saves battery when it's low)", self.power_var).pack(anchor="w")
        self.learn_var = tk.BooleanVar()
        check(body, "Learn my usual apps, words and corrections (always asks first)", self.learn_var).pack(anchor="w")
        self.tips_var = tk.BooleanVar()
        check(body, "Tips for a faster way (when I copy-paste or switch windows a lot)", self.tips_var).pack(anchor="w")
        self.prayer_var = tk.BooleanVar()
        check(body, "Prayer time countdown on the bar (5 minutes before)", self.prayer_var).pack(anchor="w")

        sub("Extras")
        self.narrate_var = tk.BooleanVar()
        check(body, "Say what Tin is doing during longer tasks", self.narrate_var).pack(anchor="w", pady=(4, 0))
        self.brief_var = tk.BooleanVar()
        check(body, "Daily brief when I start my PC", self.brief_var).pack(anchor="w")
        self.mini_var = tk.BooleanVar()
        check(body, "Only show Tin by the mouse while it's busy", self.mini_var).pack(anchor="w")
        self.stealth_var = tk.BooleanVar()
        check(body, "School mode - a tiny silent dot in the corner", self.stealth_var).pack(anchor="w")
        self.ipos_box = combo(line(body, "Island position"), ["Top centre", "Top right", "Top left", "Where I dragged it"],
                              width=18)
        self.ipos_box.pack(side="left")
        self.skin_box = combo(line(body, "Avatar"), ["Tin (classic)", "Blob", "Mini robot", "Ghost"], width=18)
        self.skin_box.pack(side="left")
        self.bsize_box = combo(line(body, "Companion size"), ["Small", "Medium", "Large", "Extra large"], width=18)
        self.bsize_box.pack(side="left")
        self.bgap_box = combo(line(body, "Distance from mouse"), ["Close", "Normal", "Far"], width=18)
        self.bgap_box.pack(side="left")
        self.theme_box = combo(line(body, "Theme (after restart)"), ["Onyx (clean black)", "Navy", "Midnight", "Ocean", "Graphite", "Plum"],
                               width=18)
        self.theme_box.pack(side="left")
        row = line(body, "City / country")
        self.city_entry = tk.Entry(row, width=14, bg=C["card2"], fg=C["text"], insertbackground=C["text"],
                                   relief="flat", font=FONT)
        self.city_entry.pack(side="left", ipady=3)
        self.country_entry = tk.Entry(row, width=12, bg=C["card2"], fg=C["text"], insertbackground=C["text"],
                                      relief="flat", font=FONT)
        self.country_entry.pack(side="left", padx=6, ipady=3)
        if not self.app.edge.available:
            label(body, "Tip: run  pip install edge-tts  for the neural voice.", "small", bg=C["card"],
                  fg=C["muted"]).pack(anchor="w", pady=(8, 0))

        row = tk.Frame(f, bg=C["bg"])
        row.pack(fill="x", pady=6)
        self._save_row = row
        Btn(row, "Save", self._save_settings).pack(side="left")
        self.saved_lbl = label(row, "", fg=C["green"])
        self.saved_lbl.pack(side="left", padx=10)
        return outer

    def _load_settings(self):
        s = self.s
        self.prov.set(s["provider"])  # also refreshes the key/model widgets
        self._prov_changed()
        self.approval.set(s["approval"])
        codes = [l[0] for l in config.VOICE_LANGUAGES]
        self.lang_box.current(codes.index(s["voice_lang"]) if s["voice_lang"] in codes else 0)
        if s["mic_device"] and s["mic_device"] not in self.mic_names:
            self.mic_names.append(s["mic_device"])  # (chosen before, not plugged in right now)
            self.mic_box["values"] = ["Windows default"] + self.mic_names[1:]
        self.mic_box.current(self.mic_names.index(s["mic_device"]) if s["mic_device"] in self.mic_names else 0)
        self.ptt_box.current(config.PTT_KEYS.index(s["ptt_key"]) if s["ptt_key"] in config.PTT_KEYS else 0)
        self.speak_var.set(bool(s["speak_answers"]))
        pids = [p[0] for p in config.PERSONALITIES]
        self.pers_box.current(pids.index(s["personality"]) if s["personality"] in pids else 0)
        self.voice_box.current(self.voice_ids.index(s["voice_name"]) if s["voice_name"] in self.voice_ids else 0)
        self.rate_box.current(self.rates.index(s["voice_rate"]) if s["voice_rate"] in self.rates else 4)
        eids = [e[0] for e in config.VOICE_ENGINES]
        self.engine_box.current(eids.index(s["voice_engine"]) if s["voice_engine"] in eids else 0)
        self.nat_box.current(self.nat_ids.index(s["natural_voice"]) if s["natural_voice"] in self.nat_ids else 0)
        _ev = s.get("edge_voice", "warm")
        self.edge_box.current(self.edge_ids.index(_ev) if _ev in self.edge_ids else 0)
        self.buddy_var.set(bool(s["buddy_visible"]))
        self.island_var.set(bool(s["show_island"]))
        import theme as _theme

        self._pick_accent(_theme.resolve(s["accent"])[0])
        self.light_var.set(bool(s["light_mode"]))
        self.narrate_var.set(bool(s["narrate"]))
        self.mini_var.set(bool(s["mini_mode"]))
        self.stealth_var.set(bool(s["stealth_mode"]))
        self.brief_var.set(bool(s["daily_brief"]))
        self.stt_box.current(0 if s["stt_engine"] == "gemini" else 1)
        self.wake_var.set(bool(s["wake_word"]))
        self.follow_var.set(bool(s["keep_listening"]))
        self.errhelp_var.set(bool(s["error_helper"]))
        self.power_var.set(bool(s["power_tips"]))
        self.learn_var.set(bool(s["learn_habits"]))
        self.tips_var.set(bool(s["tips"]))
        self.prayer_var.set(bool(s["prayer_nudges"]))
        self.city_entry.delete(0, "end")
        self.city_entry.insert(0, s["city"] or "")
        self.country_entry.delete(0, "end")
        self.country_entry.insert(0, s["country"] or "")
        self.ipos_box.current({"center": 0, "right": 1, "left": 2, "custom": 3}.get(s["island_pos"], 0))
        self.bsize_box.current({"small": 0, "medium": 1, "large": 2, "xl": 3}.get(s["buddy_size"], 1))
        self.skin_box.current({"blob": 1, "robot": 2, "ghost": 3}.get(s["skin"], 0))
        self.bgap_box.current({"close": 0, "normal": 1, "far": 2}.get(s["buddy_gap"], 1))
        self.theme_box.current(["onyx", "navy", "midnight", "ocean", "graphite", "plum"].index(s["theme"])
                               if s["theme"] in ("onyx", "navy", "midnight", "ocean", "graphite", "plum") else 0)
        self.mic_var.set(bool(s["instant_mic"]))
        self.startup_var.set(bool(s["start_with_windows"]))
        self.hidden_var.set(bool(s["start_hidden"]))
        self.saved_lbl.config(text="")

    def _save_settings(self):
        s = self.s
        self._store_model()
        s["approval"] = self.approval.get()
        s["voice_name"] = self.voice_ids[max(0, self.voice_box.current())]
        s["voice_rate"] = self.rates[self.rate_box.current()]
        s["voice_engine"] = config.VOICE_ENGINES[max(0, self.engine_box.current())][0]
        s["natural_voice"] = self.nat_ids[max(0, self.nat_box.current())]
        s["edge_voice"] = self.edge_ids[max(0, self.edge_box.current())]
        s["personality"] = config.PERSONALITIES[max(0, self.pers_box.current())][0]
        s["voice_lang"] = config.VOICE_LANGUAGES[self.lang_box.current()][0]
        s["mic_device"] = self.mic_names[max(0, self.mic_box.current())]
        s["ptt_key"] = config.PTT_KEYS[self.ptt_box.current()]
        s["speak_answers"] = bool(self.speak_var.get())
        s["buddy_visible"] = bool(self.buddy_var.get())
        s["show_island"] = bool(self.island_var.get())
        s["accent"] = self.accent_value
        s["light_mode"] = bool(self.light_var.get())
        s["narrate"] = bool(self.narrate_var.get())
        s["mini_mode"] = bool(self.mini_var.get())
        s["stealth_mode"] = bool(self.stealth_var.get())
        s["daily_brief"] = bool(self.brief_var.get())
        s["stt_engine"] = "gemini" if self.stt_box.current() <= 0 else "google"
        s["wake_word"] = bool(self.wake_var.get())
        s["keep_listening"] = bool(self.follow_var.get())
        s["error_helper"] = bool(self.errhelp_var.get())
        s["power_tips"] = bool(self.power_var.get())
        s["learn_habits"] = bool(self.learn_var.get())
        s["tips"] = bool(self.tips_var.get())
        s["prayer_nudges"] = bool(self.prayer_var.get())
        s["city"] = self.city_entry.get().strip() or "Cairo"
        s["country"] = self.country_entry.get().strip() or "Egypt"
        s["island_pos"] = ("center", "right", "left", "custom")[max(0, self.ipos_box.current())]
        s["buddy_size"] = ("small", "medium", "large", "xl")[max(0, self.bsize_box.current())]
        s["buddy_gap"] = ("close", "normal", "far")[max(0, self.bgap_box.current())]
        s["theme"] = ("onyx", "navy", "midnight", "ocean", "graphite", "plum")[max(0, self.theme_box.current())]
        s["instant_mic"] = bool(self.mic_var.get())
        s["skin"] = ("core", "blob", "robot", "ghost")[max(0, self.skin_box.current())]
        s["start_with_windows"] = bool(self.startup_var.get())
        s["start_hidden"] = bool(self.hidden_var.get())
        s.save()
        try:
            winutil.set_start_with_windows(s["start_with_windows"])
        except Exception as e:  # noqa: BLE001
            self.app.log_exc(e)
        self.app.apply_settings()
        self._update_hint()
        self.saved_lbl.config(text="✓ Saved")
        self.root.after(2500, lambda: self.saved_lbl.config(text=""))

    def _info(self, p=None):
        import providers

        return providers.INFO[p or self.prov.get() or "gemini"]

    def _prov_changed(self):
        import providers

        s, p = self.s, self.prov.get()
        if p in providers.ORDER:
            self.prov_box.current(providers.ORDER.index(p))
        has = bool(s.key_for(p))
        self.key_entry.delete(0, "end")
        local = bool(self._info(p).get("local"))
        if local:  # Ollama: nothing to paste, just check it's running
            self.key_entry.pack_forget()
            self.key_test.config(text="Check Ollama")
            self.key_state.config(text="No key needed - this runs on your PC. Press the button to check Ollama.",
                                  fg=C["muted"])
        else:
            self.key_test.config(text="Save & test")
            if not self.key_entry.winfo_manager():
                self.key_entry.pack(side="left", ipady=4, before=self.key_test)
            self.key_state.config(text="✓ A key is saved." if has else "No key yet - paste one below.",
                                  fg=C["green"] if has else C["yellow"])
        self.prov_note.config(text=self._info(p)["note"])
        if p == "cloudflare":
            self.acct_row.pack(anchor="w", pady=(0, 6), before=self.key_row)
            self.acct_entry.delete(0, "end")
            self.acct_entry.insert(0, s["cf_account"])
        else:
            self.acct_row.pack_forget()
        fixed = providers.static_models(p)
        if fixed:
            self.refresh_btn.pack_forget()
            self.models = fixed
            self._fill_models()
        else:
            self.refresh_btn.pack(side="left", padx=8)
            self.models = []
            cur = s.model_for(p)
            self.model_box.config(values=[cur] if cur else [])
            self.model_box.set(cur or "Press 'Load models'")

    def _fill_models(self):
        import providers

        p = self.prov.get()
        self.model_box.config(values=[lbl for _, lbl in self.models])
        ids = [mid for mid, _ in self.models]
        cur = self.s.model_for(p)
        if cur not in ids:
            cur = providers.pick_default_for(p, self.models)
        if cur in ids:
            self.model_box.current(ids.index(cur))

    def _store_model(self):
        p = self.prov.get()
        self.s["provider"] = p
        i = self.model_box.current()
        if self.models and i >= 0:
            self.s.set_model_for(p, self.models[i][0])
        acct = self.acct_entry.get().strip()
        if p == "cloudflare" and re.fullmatch(r"[0-9a-fA-F]{32}", acct):
            self.s["cf_account"] = acct

    def _load_models(self):
        p = self.prov.get()
        key = self.key_entry.get().strip() or self.s.key_for(p)
        if not key:
            self.key_state.config(text="Paste your key first.", fg=C["yellow"])
            return
        self.key_state.config(text="Loading models…", fg=C["muted"])

        def work():
            try:
                import providers

                models = providers.fetch_models(p, key)

                def ok():
                    self.models = models
                    self._fill_models()
                    self.key_state.config(text=f"✓ {len(models)} models available.", fg=C["green"])
                self.app.q.put(("call", ok))
            except Exception as e:  # noqa: BLE001
                from agent import friendly_error

                msg = friendly_error(e)
                self.app.q.put(("call", lambda: self.key_state.config(text="✗ " + msg, fg=C["red"])))

        import threading

        threading.Thread(target=work, daemon=True).start()

    def _save_key(self):
        p = self.prov.get()
        key = self.key_entry.get().strip() or self.s.key_for(p)
        prefix = self._info(p)["prefix"]
        if not key or (prefix and not key.startswith(prefix)):
            hint = f" (it starts with {prefix})" if prefix else ""
            self.key_state.config(text=f"Paste your key first{hint}.", fg=C["yellow"])
            return
        account = self.acct_entry.get().strip()
        if p == "cloudflare" and not account:
            self.key_state.config(text="Paste your Cloudflare Account ID too.", fg=C["yellow"])
            return
        if p == "cloudflare" and not re.fullmatch(r"[0-9a-fA-F]{32}", account):
            self.acct_entry.delete(0, "end")
            self.key_state.config(text="That isn't an Account ID - it's 32 letters/numbers (the code in the Cloudflare "
                                       "address bar). The token goes in the key box above.", fg=C["red"])
            return
        self._store_model()
        model = self.s.model_for(p)
        self.key_state.config(text="Testing…", fg=C["muted"])
        self.key_test.set_enabled(False)

        def done(ok, msg, models=None, used_model=None):
            self.key_test.set_enabled(True)
            if models:
                self.models = models
            if used_model:
                self.s.set_model_for(p, used_model)
            if models:
                self._fill_models()
            if ok:
                self.s.set_key_for(p, key)
                if p == "cloudflare":
                    self.s["cf_account"] = account
                self.s["provider"] = p
                self.s.save()
                self.key_entry.delete(0, "end")
                if self._info(p).get("local"):
                    self.key_state.config(text="✓ Ollama is running - Tin now works offline, free and unlimited.",
                                          fg=C["green"])
                    return
                self.key_state.config(text="✓ Key saved. The servers are busy right now - Tin will retry by itself."
                                      if msg == "BUSY" else "✓ Key saved and working.", fg=C["green"])
            else:
                self.key_state.config(text="✗ " + msg, fg=C["red"])

        self.app.test_key(p, key, model, done, account)

    def _remove_key(self):
        self.s.set_key_for(self.prov.get(), "")
        self.s.save()
        self._load_settings()

    def _test_voice(self):
        name = self.voice_ids[max(0, self.voice_box.current())]
        lang = config.VOICE_LANGUAGES[max(0, self.lang_box.current())][0]
        engine = config.VOICE_ENGINES[max(0, self.engine_box.current())][0]
        if engine == "natural" and not self.s.key_for("gemini"):
            self.saved_lbl.config(text="The natural voice needs a Gemini key (AI brain section).", fg=C["yellow"])
        if engine == "edge" and not self.app.edge.available:
            self.saved_lbl.config(text="Neural voice needs edge-tts: run  pip install edge-tts  (using Windows voice for now).",
                                  fg=C["yellow"])
        self.app.speak_answer("Tin online. All systems ready. How can I help?", engine=engine,
                              natural_voice=self.nat_ids[max(0, self.nat_box.current())], win_voice=name,
                              rate=self.rates[self.rate_box.current()])

    # ---------- help ----------
    def _wheel(self, e):
        for name, cv in getattr(self, "_scrollers", {}).items():
            pg = self.page.get(name) if hasattr(self, "page") else None
            if pg is not None and pg.winfo_ismapped():
                cv.yview_scroll(int(-e.delta / 120), "units")

    def _build_help(self):
        outer = tk.Frame(self.pages, bg=C["bg"])
        canvas = tk.Canvas(outer, bg=C["bg"], highlightthickness=0)
        sb = ttk.Scrollbar(outer, orient="vertical", command=canvas.yview)
        f = tk.Frame(canvas, bg=C["bg"], padx=16, pady=12)
        f.bind("<Configure>", lambda e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.create_window((0, 0), window=f, anchor="nw")
        canvas.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        canvas.pack(side="left", fill="both", expand=True)
        self._scrollers = getattr(self, "_scrollers", {})
        self._scrollers["Help"] = canvas

        def section(title, lines, first=False):
            c = card(f)
            c.pack(fill="x", pady=(0 if first else 10, 0))
            label(c, title, FONT_H2, bg=C["card"]).pack(anchor="w", pady=(0, 6))
            out = []
            for t in lines:
                lb = label(c, ("• " + t) if t else "", bg=C["card"], wraplength=480)
                lb.pack(anchor="w", pady=1)
                out.append(lb)
            return out

        self.help_ptt = section("Shortcuts", [
            "", "Ctrl + Alt + Space - a small bar by your mouse to type a question",
            "Ctrl + Alt + Space, Space - the command bar with suggestions and your recent questions",
            "Ctrl + Alt + C - rewrite / shorten / fix / translate / reply to highlighted or copied text",
            "Ctrl + Alt + R - start/stop \"watch me\" (Tin records what you do and makes a routine)",
            "Ctrl + Alt + T - live screen translation on/off",
            "Ctrl + Alt + X  or  Esc - stop Tin right now",
            "Mouse into the top-left corner - emergency stop while Tin is clicking"], first=True)[0]
        section("Explain and teach", [
            "Ask how anything works - Tin draws it on a small whiteboard and talks you through it",
            "Charts (\"chart our incidents by quarter\"), flowcharts (\"draw the permit-to-work process\") and maths",
            "Highlight text + Ctrl+Alt+V, or use Explain / Translate / Summary on the island",
            "Whiteboard buttons: replay, earlier boards, Copy (paste anywhere), Save image, PDF"])
        section("Do things on your PC", [
            "\"Open Excel\", \"open YouTube\", \"switch to Outlook\", click, type and fill forms (asks before risky steps)",
            "Routines: \"save a routine called morning: open Outlook and Excel\", \"run my morning routine\", "
            "or press Ctrl+Alt+R and just do it once while Tin watches",
            "Files: \"find the PDF I downloaded yesterday\", \"move it to Documents\", \"rename it to…\"",
            "Music and volume, timers and reminders, notes, screenshots, clipboard"])
        section("Your information", [
            "Documents: \"summarise this PDF\", \"what's in Budget.xlsx?\" (PDF, Word, Excel, PowerPoint, text)",
            "Outlook (classic app): \"what's new in my inbox?\", \"read email 2\", \"draft a reply\" - Tin only makes "
            "drafts, you send them",
            "\"What's the weather?\", \"when is Maghrib?\" (set your city in Settings → Features)",
            "\"Remember that…\" / \"forget that\" - Tin remembers between chats"])
        section("Good to know", [
            "Tin sees the screen your mouse is on; its own windows are hidden from its screenshots.",
            "Each question sends a screenshot to the AI service you picked (free with Gemini).",
            "If one model is busy or out of free requests, Tin switches to another one by itself."])
        row = tk.Frame(f, bg=C["bg"])
        row.pack(fill="x", pady=10)
        Btn(row, "Run the tutorial again", self.app.open_tutorial).pack(side="left")
        Btn(row, "Open my notes", self._open_notes, kind="secondary").pack(side="left", padx=(8, 0))
        Btn(row, "Open log folder", lambda: os.startfile(config.APP_DIR) if os.path.isdir(config.APP_DIR) else None,
            kind="secondary").pack(side="left", padx=8)
        self.root.after(100, self._refresh_help)
        return outer

    def _pick_accent(self, value):
        import theme as _theme

        value = (value or "").strip()
        if not value.startswith("#"):
            value = "#" + value
        try:
            if len(value) != 7:
                raise ValueError
            int(value[1:], 16)
        except ValueError:
            return
        self.accent_value = value
        for hx, sw in self._swatches.items():
            on = hx == value.lower()
            sw.itemconfig("dot", outline=(C["text"] if on else C["card"]), width=2)

    def _open_notes(self):
        import tools_extra

        if not os.path.exists(tools_extra.NOTES_PATH):
            tools_extra.save_note("Tin notes start here.")
        os.startfile(tools_extra.NOTES_PATH)

    def _refresh_help(self):
        self.help_ptt.config(text=f"• Hold {self.s['ptt_key'].upper()} - talk to Tin (let go to send)")

    def apply_settings(self):
        self._update_hint()
        self._refresh_help()
