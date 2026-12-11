"""First-run tutorial: add your free AI keys (Gemini + Groq), learn the controls, pick a voice."""
import tkinter as tk
import webbrowser

import config
import winutil


def config_cf_models():
    from providers import CF_MODELS

    return CF_MODELS
from theme import C, FONT, FONT_H1, FONT_H2, FONT_S
from widgets import Btn, bit_picture, card, check, combo, entry, label, radio

CONSOLE_KEYS_URL = "https://console.anthropic.com/settings/keys"
CONSOLE_BILLING_URL = "https://console.anthropic.com/settings/billing"
OPENROUTER_KEYS_URL = "https://openrouter.ai/settings/keys"
OPENROUTER_CREDITS_URL = "https://openrouter.ai/settings/credits"
CLOUDFLARE_AI_URL = "https://dash.cloudflare.com/?to=/:account/ai/workers-ai"


class Tutorial:
    def __init__(self, app, on_done=None):
        self.app = app
        self.s = app.settings
        self.on_done = on_done
        self.win = tk.Toplevel(app.root)
        self.win.title("Welcome to Tin")
        self.win.configure(bg=C["bg"])
        k = winutil.dpi_scale()
        self.win.geometry(f"{int(720 * k)}x{int(740 * k)}")
        self.win.resizable(False, False)
        self.win.protocol("WM_DELETE_WINDOW", self.finish)
        try:
            self.win.iconbitmap(app.icon_path)
        except Exception:
            pass

        self.body = tk.Frame(self.win, bg=C["bg"], padx=28, pady=22)
        self.body.pack(fill="both", expand=True)
        nav = tk.Frame(self.win, bg=C["bg"], padx=28, pady=16)
        nav.pack(fill="x", side="bottom")
        self.dots = tk.Frame(nav, bg=C["bg"])
        self.dots.pack(side="left")
        self.next_btn = Btn(nav, "Next  →", self.next)
        self.next_btn.pack(side="right")
        self.back_btn = Btn(nav, "←  Back", self.back, kind="ghost")
        self.back_btn.pack(side="right", padx=8)

        self.key_ok = self.s.has_key
        self.pages = [self.p_welcome, self.p_get_key, self.p_paste_key, self.p_groq, self.p_controls,
                      self.p_safety, self.p_voice, self.p_done]
        self.i = 0
        self.show()
        self.win.lift()
        self.win.focus_force()

    # ----- navigation -----
    def show(self):
        for w in self.body.winfo_children():
            w.destroy()
        for w in self.dots.winfo_children():
            w.destroy()
        for j in range(len(self.pages)):
            tk.Label(self.dots, text="●", fg=C["accent"] if j == self.i else C["border"], bg=C["bg"],
                     font=("Segoe UI", 9)).pack(side="left", padx=2)
        self.back_btn.pack_forget() if self.i == 0 else self.back_btn.pack(side="right", padx=8)
        self.next_btn.config(text="Start using Tin  ✓" if self.i == len(self.pages) - 1 else "Next  →")
        self.pages[self.i]()

    def next(self):
        if self.pages[self.i] == self.p_paste_key and not self.key_ok:
            self.status.config(text="Paste your key and press 'Test key' first (or Skip for now).", fg=C["yellow"])
            return
        self._save_page()
        if self.i == len(self.pages) - 1:
            self.finish()
        else:
            self.i += 1
            self.show()

    def back(self):
        self._save_page()
        if self.i > 0:
            self.i -= 1
            self.show()

    def skip_key(self):
        self._saver = None  # leaving the key page without saving anything
        self.key_ok = True
        self.i += 1
        self.show()

    def finish(self):
        self._save_page()
        self.s["onboarded"] = True
        self.s.save()
        self.win.destroy()
        if self.on_done:
            self.on_done()

    def _save_page(self):
        saver = getattr(self, "_saver", None)
        self._saver = None
        if saver:
            try:
                saver()
            except tk.TclError:
                pass  # that page's widgets are already gone - nothing to save

    # ----- helpers -----
    def h1(self, text, sub=None):
        label(self.body, text, FONT_H1).pack(anchor="w")
        if sub:
            label(self.body, sub, fg=C["muted"], wraplength=610).pack(anchor="w", pady=(4, 14))

    def step(self, parent, n, text, wrap=540):
        row = tk.Frame(parent, bg=parent.cget("bg"))
        row.pack(fill="x", pady=4)
        tk.Label(row, text=str(n), bg=C["accent"], fg=C["ink"], font=("Segoe UI Semibold", 9), width=2).pack(side="left", anchor="n")
        label(row, text, wraplength=wrap).pack(side="left", padx=10)
        return row

    # ----- pages -----
    def p_welcome(self):
        bit_picture(self.body, 130, "wave").pack(pady=(0, 4))
        label(self.body, "Tin", FONT_H1).pack()
        label(self.body, "Your AI assistant. It sits next to your mouse, sees your screen and gets things done.", fg=C["muted"]).pack(pady=(2, 18))
        c = card(self.body)
        c.pack(fill="x")
        for icon, text in [
            ("👀", "I see your screen and answer questions about whatever you're looking at."),
            ("✏️", "I explain things by drawing them on a small whiteboard while I talk."),
            ("🖱️", "I click, type and open apps for you - and ask before anything risky."),
            ("⚡", "Time, weather, prayer times, timers and opening apps are instant."),
            ("🎙️", "Talk to me (hold the left Alt key), or press Ctrl + Alt + Space to type."),
        ]:
            row = tk.Frame(c, bg=C["card"])
            row.pack(fill="x", pady=3)
            tk.Label(row, text=icon, bg=C["card"], font=("Segoe UI Emoji", 13)).pack(side="left")
            label(row, text, wraplength=540).pack(side="left", padx=8)
        label(self.body, "This quick tutorial takes about 3 minutes.", "small").pack(pady=(14, 0))

    def _info(self, p=None):
        import providers

        return providers.INFO[p or self.prov.get()]

    def p_get_key(self):
        import providers

        self.h1("Step 1 - Choose Tin's AI brain",
                "Best free setup: Google Gemini (sees your screen) + Groq (super fast for everything else). "
                "Start with Gemini here - you can add Groq and Cloudflare later in Settings.")
        self.prov = tk.StringVar(value=self.s["provider"])
        cols = tk.Frame(self.body, bg=C["bg"])
        cols.pack(fill="x")
        left = tk.Frame(cols, bg=C["bg"])
        left.pack(side="left", anchor="n")
        holder = tk.Frame(cols, bg=C["bg"])
        holder.pack(side="left", fill="both", expand=True, padx=(16, 0))
        for val in providers.ORDER:
            info = providers.INFO[val]
            radio(left, info["label"].split(" - ")[0] + ("  · FREE" if info["free"] else ""), self.prov, val).pack(
                anchor="w", pady=2)

        def show_guide(*_):
            for w in holder.winfo_children():
                w.destroy()
            info = self._info()
            c = card(holder)
            c.pack(fill="x")
            label(c, info["label"], FONT_H2, bg=C["card"], wraplength=380).pack(anchor="w", pady=(0, 6))
            for i, s in enumerate(info["steps"], 1):
                self.step(c, i, s, wrap=340)
            b = tk.Frame(c, bg=C["card"])
            b.pack(anchor="w", pady=(10, 0))
            Btn(b, "Get Ollama ↗" if info.get("local") else "Get key ↗",
                lambda u=info["key_url"]: webbrowser.open(u)).pack(side="left", padx=(0, 6))
            if info["key_url2"]:
                Btn(b, "Add credit ↗", lambda u=info["key_url2"]: webbrowser.open(u), kind="secondary").pack(side="left")
            label(c, info["note"], "small", bg=C["card"], wraplength=380).pack(anchor="w", pady=(10, 0))

        self.prov.trace_add("write", show_guide)
        show_guide()

        def saver():
            self.s["provider"] = self.prov.get()
            self.s.save()
        self._saver = saver

    def p_paste_key(self):
        self.h1("Step 2 - Paste your key",
                "It's stored encrypted on this PC for your Windows account, and only sent to that AI provider.")
        c = card(self.body)
        c.pack(fill="x")
        self.prov = tk.StringVar(value=self.s["provider"])
        self.prov_lbl = label(c, "", FONT_H2, bg=C["card"])
        self.prov_lbl.pack(anchor="w")

        self.acct_row = tk.Frame(c, bg=C["card"])
        label(self.acct_row, "Cloudflare Account ID", "bold", bg=C["card"]).pack(anchor="w")
        self.acct_entry = entry(self.acct_row, width=48)
        self.acct_entry.pack(anchor="w", ipady=5, pady=(4, 0))
        if self.s["cf_account"]:
            self.acct_entry.insert(0, self.s["cf_account"])
        self.key_lbl = label(c, "API key", "bold", bg=C["card"])
        self.key_lbl.pack(anchor="w", pady=(10, 0))
        row = tk.Frame(c, bg=C["card"])
        row.pack(fill="x", pady=(4, 4))
        self.key_entry = entry(row, width=48, show="•")
        self.key_entry.pack(side="left", ipady=5)
        show = tk.BooleanVar(value=False)
        tk.Checkbutton(row, text="show", variable=show, bg=C["card"], fg=C["muted"], selectcolor=C["card2"],
                       activebackground=C["card"], font=FONT_S,
                       command=lambda: self.key_entry.config(show="" if show.get() else "•")).pack(side="left", padx=6)
        self.key_entry.bind("<KeyRelease>", lambda e: self._key_changed())
        self.key_entry.bind("<<Paste>>", lambda e: self.win.after(10, self._key_changed))

        label(c, "AI model", "bold", bg=C["card"]).pack(anchor="w", pady=(10, 4))
        self.model_box = combo(c, [], width=52)
        self.model_box.pack(anchor="w")
        self.model_hint = label(c, "", "small", bg=C["card"], wraplength=600)
        self.model_hint.pack(anchor="w", pady=(4, 0))

        row2 = tk.Frame(self.body, bg=C["bg"])
        row2.pack(fill="x", pady=12)
        self.test_btn = Btn(row2, "Test key", self.test_key)
        self.test_btn.pack(side="left")
        Btn(row2, "Skip for now", self.skip_key, kind="ghost").pack(side="left", padx=8)
        Btn(row2, "← Choose a different provider", self.back, kind="ghost").pack(side="left")
        self.status = label(self.body, "", fg=C["green"], wraplength=610)
        self.status.pack(anchor="w")
        self.models = []
        self._provider_changed()

        def saver():
            self._store_model()
            self.s.save()
        self._saver = saver

    def _provider_changed(self):
        import providers

        p = self.prov.get()
        info = self._info(p)
        self.prov_lbl.config(text=info["label"])
        self.key_entry.delete(0, "end")
        existing = self.s.key_for(p)
        if existing:
            self.key_entry.insert(0, existing)
        if p == "cloudflare":
            self.acct_row.pack(anchor="w", fill="x", pady=(10, 0), before=self.key_lbl)
            self.key_lbl.config(text="Workers AI API token")
        elif info.get("local"):
            self.acct_row.pack_forget()
            self.key_lbl.config(text="No key needed - Ollama runs on this PC. Press 'Test key' to check it's running.")
        else:
            self.acct_row.pack_forget()
            self.key_lbl.config(text="API key")
        fixed = providers.static_models(p)
        self.models = fixed or []
        cur = self.s.model_for(p)
        if self.models:
            self._fill_models()
            self.model_hint.config(text=info["note"])
        else:
            self.model_box.config(values=[cur] if cur else [])
            self.model_box.set(cur or "")
            self.model_hint.config(text="Press 'Test key' to load the models your key can use.")
        self.key_ok = bool(existing) and bool(cur or self.models) and (p != "cloudflare" or bool(self.s["cf_account"]))
        self.status.config(text="✓ Key saved and working." if self.key_ok else "", fg=C["green"])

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

    def _chosen_model(self):
        i = self.model_box.current()
        if self.models and i >= 0:
            return self.models[i][0]
        return self.model_box.get().strip()

    def _store_model(self):
        p = self.prov.get()
        self.s["provider"] = p
        m = self._chosen_model()
        if m:
            self.s.set_model_for(p, m)
        if p == "cloudflare" and self.acct_entry.get().strip():
            self.s["cf_account"] = self.acct_entry.get().strip()

    def _key_changed(self):
        self.key_ok = False
        self.status.config(text="")

    def test_key(self):
        p = self.prov.get()
        key = self.key_entry.get().strip()
        prefix = self._info(p)["prefix"]
        if not key or (prefix and not key.startswith(prefix)):
            hint = f" (it starts with {prefix})" if prefix else ""
            self.status.config(text=f"Paste your key first{hint}.", fg=C["yellow"])
            return
        account = self.acct_entry.get().strip()
        if p == "cloudflare" and len(account) < 20:
            self.status.config(text="Paste your Cloudflare Account ID too.", fg=C["yellow"])
            return
        model = self._chosen_model()
        self.status.config(text="Testing… one moment", fg=C["muted"])
        self.test_btn.set_enabled(False)

        def done(ok, msg, models=None, used_model=None):
            self.test_btn.set_enabled(True)
            if models:
                self.models = models
                if used_model:
                    self.s.set_model_for(p, used_model)
                self._fill_models()
                self.model_hint.config(text=self._info(p)["note"])
            if ok:
                self.s.set_key_for(p, key)
                if used_model:
                    self.s.set_model_for(p, used_model)
                if p == "cloudflare":
                    self.s["cf_account"] = account
                self._store_model()
                self.s.save()
                self.key_ok = True
                if msg == "BUSY":
                    self.status.config(text="✓ Your key works and is saved. Google's servers are busy this minute - "
                                            "Tin will retry and switch models by itself. Click Next.", fg=C["green"])
                else:
                    self.status.config(text="✓ It works! Your key is saved. Click Next.", fg=C["green"])
            else:
                self.status.config(text="✗ " + msg, fg=C["red"])

        self.app.test_key(p, key, model, done, account)

    def p_groq(self):
        """Second, optional key: Groq makes listening and quick answers much faster (free, no card)."""
        if self.s["provider"] == "groq":
            self.h1("Speed boost - already on", "Your main brain is Groq, so Tin is already as fast as it gets.")
            return
        self.h1("Step 3 - Speed boost (free, 1 minute)",
                "Add a free Groq key too: Tin hears you faster and answers quick questions in under a second. "
                "Optional - but strongly recommended.")
        c = card(self.body)
        c.pack(fill="x")
        for i, t in enumerate(["Click 'Get Groq key' - sign in with Google or GitHub (no card needed).",
                               "Press 'Create API Key', give it any name, then copy it (it starts with gsk_).",
                               "Paste it below and press 'Test'."], 1):
            self.step(c, i, t, wrap=560)
        Btn(c, "Get Groq key ↗", lambda: webbrowser.open("https://console.groq.com/keys")).pack(anchor="w", pady=(10, 4))
        row = tk.Frame(c, bg=C["card"])
        row.pack(fill="x", pady=(6, 0))
        g_entry = entry(row, width=48, show="•")
        g_entry.pack(side="left", ipady=5)
        if self.s.key_for("groq"):
            g_entry.insert(0, self.s.key_for("groq"))
        st = label(self.body, "✓ Groq key saved." if self.s.key_for("groq") else "", fg=C["green"], wraplength=610)

        def test():
            key = g_entry.get().strip()
            if not key.startswith("gsk_"):
                st.config(text="Paste your Groq key first (it starts with gsk_).", fg=C["yellow"])
                return
            st.config(text="Testing… one moment", fg=C["muted"])

            def done(ok, msg, models=None, used_model=None):
                try:
                    if ok:
                        self.s.set_key_for("groq", key)
                        self.s.save()
                        st.config(text="✓ Works! Speed boost is on. Click Next.", fg=C["green"])
                    else:
                        st.config(text="✗ " + str(msg), fg=C["red"])
                except tk.TclError:
                    pass  # (you already went to another page)
            self.app.test_key("groq", key, self.s.model_for("groq"), done)
        Btn(row, "Test", test).pack(side="left", padx=8)
        st.pack(anchor="w", pady=(10, 0))
        label(self.body, "\nNo time now? Click Next - you can add it later in Settings › AI.", "small").pack(anchor="w")

    def p_controls(self):
        self.h1("Step 4 - How to talk to me", "These shortcuts work in any app.")
        c = card(self.body)
        c.pack(fill="x")
        ptt = self.s["ptt_key"].upper()
        for keys, what in [
            (f"Hold {ptt}", "Talk to me. Let go when you're done and I'll answer."),
            ("Ctrl + Alt + Space", "A small bar next to your mouse: type a question, press Enter."),
            ("Ctrl + Alt + Space, Space", "The command bar: suggestions and your recent questions."),
            ("Ctrl + Alt + C", "Rewrite / translate / fix the text you highlighted."),
            ("Ctrl + Alt + S", "Drag a box around part of the screen and ask about it."),
            ("Ctrl + Alt + X  /  Esc", "STOP. Tin drops whatever it's doing right away."),
            ("Right-click tray icon", "Settings, the whiteboard, this tutorial, and Quit."),
        ]:
            row = tk.Frame(c, bg=C["card"])
            row.pack(fill="x", pady=5)
            tk.Label(row, text=keys, bg=C["card2"], fg=C["accent2"], font=("Consolas", 10, "bold"), width=20,
                     pady=3).pack(side="left")
            label(row, what, bg=C["card"], wraplength=380).pack(side="left", padx=12)
        label(self.body, "\nTry asking things like:", "bold").pack(anchor="w")
        for ex in ["\"What does this error mean?\"", "\"Draw how a car engine works.\"",
                   "\"When is Maghrib?\"", "\"Remind me in 20 minutes to call Ahmed.\""]:
            label(self.body, "   " + ex, fg=C["muted"]).pack(anchor="w")
        label(self.body, "\nWhile Tin clicks and types for you, stay in that window - if you switch away it "
                         "pauses until you come back.", "small", wraplength=610).pack(anchor="w")

    def p_safety(self):
        self.h1("Step 5 - You're in control",
                "I can move your mouse and type. Choose when I should ask you first:")
        c = card(self.body)
        c.pack(fill="x")
        var = tk.StringVar(value=self.s["approval"])
        for val, text in config.APPROVAL_MODES:
            radio(c, text, var, val).pack(anchor="w", pady=2)
        label(c, "Recommended to start: ask before every action. You can change this later in Settings.",
              "small", bg=C["card"]).pack(anchor="w", pady=(6, 0))
        c2 = card(self.body)
        c2.pack(fill="x", pady=12)
        label(c2, "Emergency stop", "bold", bg=C["card"]).pack(anchor="w")
        label(c2, "• Press Ctrl + Alt + X or Esc\n• Or slam your mouse into the TOP-LEFT corner of the screen",
              bg=C["card"]).pack(anchor="w", pady=4)
        label(c2, "I will never type passwords or card numbers - I'll ask you to do those parts.", "small",
              bg=C["card"]).pack(anchor="w")

        def saver():
            self.s["approval"] = var.get()
            self.s.save()
        self._saver = saver

    def p_voice(self):
        self.h1("Step 6 - Voice and personality", "Pick how Tin talks and sounds, then try the microphone.")
        c = card(self.body)
        c.pack(fill="x")
        label(c, "I listen in:", "bold", bg=C["card"]).pack(anchor="w")
        langs = config.VOICE_LANGUAGES
        lang_box = combo(c, [l[1] for l in langs], width=30)
        codes = [l[0] for l in langs]
        lang_box.current(codes.index(self.s["voice_lang"]) if self.s["voice_lang"] in codes else 0)
        lang_box.pack(anchor="w", pady=(4, 10))
        prow = tk.Frame(c, bg=C["card"])
        prow.pack(anchor="w", pady=(0, 8))
        label(prow, "Personality:", bg=C["card"]).pack(side="left")
        pers = config.PERSONALITIES
        pers_box = combo(prow, [p[1] for p in pers], width=50)
        pids = [p[0] for p in pers]
        pers_box.current(pids.index(self.s["personality"]) if self.s["personality"] in pids else 0)
        pers_box.pack(side="left", padx=8)
        speak = tk.BooleanVar(value=self.s["speak_answers"])
        check(c, "Tin speaks its answers out loud", speak).pack(anchor="w")
        from voice import NATURAL_VOICES

        erow = tk.Frame(c, bg=C["card"])
        erow.pack(anchor="w", pady=(8, 0))
        label(erow, "Voice type:", bg=C["card"]).pack(side="left")
        eids = [e[0] for e in config.VOICE_ENGINES]
        engine_box = combo(erow, [e[1] for e in config.VOICE_ENGINES], width=48)
        engine_box.current(eids.index(self.s["voice_engine"]) if self.s["voice_engine"] in eids else 0)
        engine_box.pack(side="left", padx=8)
        nrow = tk.Frame(c, bg=C["card"])
        nrow.pack(anchor="w", pady=(8, 0))
        label(nrow, "Natural voice:", bg=C["card"]).pack(side="left")
        nat_ids = [v[0] for v in NATURAL_VOICES]
        nat_box = combo(nrow, [v[1] for v in NATURAL_VOICES], width=34)
        nat_box.current(nat_ids.index(self.s["natural_voice"]) if self.s["natural_voice"] in nat_ids else 0)
        nat_box.pack(side="left", padx=8)
        vrow = tk.Frame(c, bg=C["card"])
        vrow.pack(anchor="w", pady=(8, 0))
        label(vrow, "Windows voice:", bg=C["card"]).pack(side="left")
        voices = ["Automatic - calm female voice", "Automatic - calm male voice"] + self.app.speaker.voices()
        voice_ids = ["auto-female", "auto-male"] + self.app.speaker.voices()
        voice_box = combo(vrow, voices, width=40)
        voice_box.current(voice_ids.index(self.s["voice_name"]) if self.s["voice_name"] in voice_ids else 0)
        voice_box.pack(side="left", padx=8)
        rrow = tk.Frame(c, bg=C["card"])
        rrow.pack(anchor="w", pady=(8, 0))
        label(rrow, "Speed:", bg=C["card"]).pack(side="left")
        rates = list(range(-4, 5))
        rate_box = combo(rrow, [("Normal" if r == 0 else f"{r:+d}") for r in rates], width=8)
        rate_box.current(rates.index(self.s["voice_rate"]) if self.s["voice_rate"] in rates else 4)
        rate_box.pack(side="left", padx=8)

        def chosen_voice():
            return voice_ids[max(0, voice_box.current())]

        row = tk.Frame(c, bg=C["card"])
        row.pack(anchor="w", pady=(8, 0))
        label(row, "Push-to-talk key:", bg=C["card"]).pack(side="left")
        ptt_box = combo(row, [k.upper() for k in config.PTT_KEYS], width=12)
        ptt_box.current(config.PTT_KEYS.index(self.s["ptt_key"]) if self.s["ptt_key"] in config.PTT_KEYS else 0)
        ptt_box.pack(side="left", padx=8)

        row2 = tk.Frame(self.body, bg=C["bg"])
        row2.pack(anchor="w", pady=14)
        res = label(self.body, "", wraplength=610)

        def do_test():
            res.config(text="🎙️  Listening for 4 seconds… say something!", fg=C["green"])
            mic_btn.set_enabled(False)

            def got(text, err):
                mic_btn.set_enabled(True)
                if err:
                    res.config(text="✗ " + err, fg=C["red"])
                elif text:
                    res.config(text=f'✓ I heard: "{text}"', fg=C["green"])
                else:
                    res.config(text="I didn't catch anything. Check your microphone and try again.", fg=C["yellow"])

            self.app.mic_test(codes[lang_box.current()], got)

        mic_btn = Btn(row2, "Test microphone", do_test)
        mic_btn.pack(side="left")
        Btn(row2, "Test Tin's voice", lambda: self.app.speak_answer(
            "Tin online. All systems ready. How can I help?", engine=eids[max(0, engine_box.current())],
            natural_voice=nat_ids[max(0, nat_box.current())], win_voice=chosen_voice(),
            rate=rates[rate_box.current()]), kind="secondary").pack(side="left", padx=8)
        res.pack(anchor="w")
        if codes[lang_box.current()].startswith("ar") and not self.app.speaker.has_voice_for("ar"):
            label(self.body, "Tip: to hear answers in Arabic, add an Arabic voice in Windows Settings → "
                             "Time & language → Speech.", "small", wraplength=610).pack(anchor="w", pady=(8, 0))

        def saver():
            self.s["voice_lang"] = codes[lang_box.current()]
            self.s["speak_answers"] = bool(speak.get())
            self.s["ptt_key"] = config.PTT_KEYS[ptt_box.current()]
            self.s["voice_name"] = chosen_voice()
            self.s["personality"] = pids[pers_box.current()]
            self.s["voice_rate"] = rates[rate_box.current()]
            self.s["voice_engine"] = eids[max(0, engine_box.current())]
            self.s["natural_voice"] = nat_ids[max(0, nat_box.current())]
            self.s.save()
            self.app.apply_settings()
        self._saver = saver

    def p_done(self):
        bit_picture(self.body, 130, "happy").pack(pady=(0, 4))
        label(self.body, "Setup complete", FONT_H1).pack()
        label(self.body, "The glowing core next to your mouse is Tin.", fg=C["muted"]).pack(pady=(2, 16))
        c = card(self.body)
        c.pack(fill="x")
        ptt = self.s["ptt_key"].upper()
        label(c, f"Try it now: hold {ptt} and say \"What's on my screen?\"", FONT_H2, bg=C["card"],
              wraplength=580).pack(anchor="w")
        label(c, "Run this again any time: right-click Tin's tray icon › How to use Tin, or just say \"tutorial\".",
              "small",
              bg=C["card"]).pack(anchor="w", pady=(8, 0))
        if not self.s.has_key:
            label(self.body, "\n⚠ You skipped the key - Tin can't think until you add one in Settings.",
                  fg=C["yellow"]).pack(anchor="w")
