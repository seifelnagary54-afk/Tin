"""'Quiz me': a small card with a few multiple-choice questions about what Tin just explained.

make_questions(agent, context, done) asks the AI for the questions (in the background);
QuizCard(root, questions, ...) shows them one at a time with answer buttons, the reason, and a score at the end.
"""
import json
import os
import random
import re
import time
import tkinter as tk

import winutil
from theme import C, FONT, FONT_B, FONT_H2, FONT_S

PROMPT = ("Make exactly 3 multiple-choice questions that check whether the user understood the explanation below. "
          "Each has 3 or 4 short options and exactly one right answer. Use the same language as the explanation, "
          "keep questions short and simple. Reply with ONLY JSON, no other text: "
          '[{"q": "question", "options": ["a", "b", "c"], "answer": 0, "why": "one short sentence"}] '
          "(answer = the index of the right option).")


def parse(text):
    """The questions from the AI's reply, or [] if it didn't give usable ones."""
    m = re.search(r"\[.*\]", text or "", re.S)
    if not m:
        return []
    try:
        data = json.loads(m.group())
    except Exception:  # noqa: BLE001
        return []
    out = []
    for q in data if isinstance(data, list) else []:
        try:
            opts = [str(o) for o in q.get("options", [])][:4]
            a = int(q.get("answer", -1))
            if str(q.get("q", "")).strip() and 2 <= len(opts) and 0 <= a < len(opts):
                out.append({"q": str(q["q"]), "options": opts, "answer": a, "why": str(q.get("why", ""))})
        except Exception:  # noqa: BLE001
            continue
    return out[:5]


def make_questions(agent, context, done):
    """done(questions_or_None, error_or_None) - called on a background thread."""
    def finish(text, err):
        if err or not text:
            done(None, err or "No questions came back.")
            return
        qs = parse(text)
        done(qs or None, None if qs else "I couldn't make a quiz from that - ask me to explain something first.")
    agent.quick_text(PROMPT, context, finish)


# ---------- flashcards: questions you got wrong, asked again later ("review my cards") ----------
DONE_AFTER = 2  # a card is learnt (and removed) after this many right answers in a row


def _cards_path():
    base = os.environ.get("APPDATA") or os.path.expanduser("~")
    return os.path.join(base, "NixBuddy", "cards.json")


def load_cards():
    try:
        with open(_cards_path(), encoding="utf-8") as f:
            data = json.load(f)
        return [c for c in data if isinstance(c, dict) and c.get("q") and c.get("options")]
    except Exception:  # noqa: BLE001
        return []


def save_cards(cards):
    p = _cards_path()
    try:
        os.makedirs(os.path.dirname(p), exist_ok=True)
        tmp = p + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(cards[-300:], f, ensure_ascii=False, indent=1)
        os.replace(tmp, p)
    except Exception:  # noqa: BLE001
        pass


def record(q, right):
    """Remember how you did: wrong -> it becomes a card (or starts over); right on a card -> one step closer to learnt."""
    cards = load_cards()
    key = q["q"].strip().lower()
    card = next((c for c in cards if c["q"].strip().lower() == key), None)
    if card is None:
        if right:
            return
        card = {"q": q["q"], "options": q["options"], "answer": q["answer"], "why": q.get("why", ""),
                "added": time.time(), "streak": 0}
        cards.append(card)
    if right:
        card["streak"] = card.get("streak", 0) + 1
        if card["streak"] >= DONE_AFTER:
            cards.remove(card)
    else:
        card["streak"] = 0
    card["seen"] = time.time()
    save_cards(cards)


def due_cards(n=5):
    """Up to n cards, the ones you've seen least recently first, with their answers shuffled."""
    cards = sorted(load_cards(), key=lambda c: c.get("seen", 0))[:n]
    out = []
    for c in cards:
        opts = list(c["options"])
        right = opts[int(c["answer"])]
        random.shuffle(opts)
        out.append({"q": c["q"], "options": opts, "answer": opts.index(right), "why": c.get("why", "")})
    return out


class QuizCard:
    def __init__(self, root, questions, on_right=None, on_wrong=None, on_close=None, title="Quick quiz"):
        self.root, self.qs, self.title = root, questions, title
        self.on_right, self.on_wrong, self.on_close = on_right, on_wrong, on_close
        self.i, self.score, self.answered = 0, 0, False
        k = winutil.dpi_scale()
        w = self.win = tk.Toplevel(root)
        w.title(title)
        w.attributes("-topmost", True)
        try:
            w.attributes("-toolwindow", True)
        except tk.TclError:
            pass
        w.resizable(False, False)
        w.configure(bg=C["bg"])
        w.protocol("WM_DELETE_WINDOW", self.close)
        w.bind("<Escape>", lambda e: self.close())
        self.box = tk.Frame(w, bg=C["bg"], padx=int(18 * k), pady=int(14 * k))
        self.box.pack(fill="both", expand=True)
        self.width = int(420 * k)
        sw, sh = winutil.screen_size()
        w.geometry(f"+{sw - self.width - int(60 * k)}+{int(120 * k)}")
        winutil.exclude_from_capture(w)
        self._show()
        w.lift()
        w.focus_force()

    def _clear(self):
        for c in self.box.winfo_children():
            c.destroy()

    def _show(self):
        self._clear()
        self.answered = False
        q = self.qs[self.i]
        tk.Label(self.box, text=f"{self.title}  ·  {self.i + 1} of {len(self.qs)}", bg=C["bg"], fg=C["muted"],
                 font=FONT_S).pack(anchor="w")
        tk.Label(self.box, text=q["q"], bg=C["bg"], fg=C["text"], font=FONT_H2, wraplength=self.width,
                 justify="left").pack(anchor="w", pady=(6, 10))
        self.btns = []
        for n, opt in enumerate(q["options"]):
            b = tk.Label(self.box, text=f"  {'ABCD'[n]}   {opt}", bg=C["card2"], fg=C["text"], font=FONT, anchor="w",
                         padx=10, pady=8, cursor="hand2", wraplength=self.width - 20, justify="left")
            b.pack(fill="x", pady=3)
            b.bind("<Button-1>", lambda e, n=n: self._pick(n))
            b.bind("<Enter>", lambda e, b=b: not self.answered and b.config(bg=C["border"]))
            b.bind("<Leave>", lambda e, b=b: not self.answered and b.config(bg=C["card2"]))
            self.btns.append(b)
        self.fb = tk.Label(self.box, text="", bg=C["bg"], fg=C["muted"], font=FONT, wraplength=self.width,
                           justify="left")
        self.fb.pack(anchor="w", pady=(10, 0))
        self.next = tk.Label(self.box, text="", bg=C["bg"], fg=C["accent2"], font=FONT_B, cursor="hand2")
        self.next.pack(anchor="e", pady=(8, 0))
        self.next.bind("<Button-1>", lambda e: self._advance())
        for n in range(len(q["options"])):
            self.win.bind(str(n + 1), lambda e, n=n: self._pick(n))
            self.win.bind("abcd"[n], lambda e, n=n: self._pick(n))

    def _pick(self, n):
        if self.answered:
            return
        self.answered = True
        q = self.qs[self.i]
        right = n == q["answer"]
        self.score += right
        for j, b in enumerate(self.btns):
            b.config(cursor="arrow")
            if j == q["answer"]:
                b.config(bg="#1F7A4D", fg="#FFFFFF")
            elif j == n:
                b.config(bg="#8E2B30", fg="#FFFFFF")
        self.fb.config(text=("✓ Right! " if right else "✗ Not quite. ") + q.get("why", ""),
                       fg="#3FBF7F" if right else C["red"])
        try:
            record(q, right)  # wrong answers become flashcards
        except Exception:  # noqa: BLE001
            pass
        cb = self.on_right if right else self.on_wrong
        if cb:
            cb()
        self.next.config(text="Next →" if self.i + 1 < len(self.qs) else "See my score →")
        self.win.bind("<Return>", lambda e: self._advance())

    def _advance(self):
        if not self.answered:
            return
        self.i += 1
        if self.i < len(self.qs):
            self._show()
            return
        self._clear()
        n = len(self.qs)
        msg = {n: "Perfect - you've got it!", 0: "Let's go over it again - ask me to explain it differently."}.get(
            self.score, "Nice - nearly there!" if self.score >= n - 1 else "Good start - want me to explain the tricky part again?")
        tk.Label(self.box, text=f"{self.score} / {n}", bg=C["bg"], fg=C["accent2"], font=("Segoe UI Semibold", 26)).pack()
        tk.Label(self.box, text=msg, bg=C["bg"], fg=C["text"], font=FONT, wraplength=self.width).pack(pady=(4, 10))
        b = tk.Label(self.box, text="Close", bg=C["accent"], fg=C["ink"], font=FONT_B, padx=16, pady=6, cursor="hand2")
        b.pack()
        b.bind("<Button-1>", lambda e: self.close())
        self.win.bind("<Return>", lambda e: self.close())

    def close(self):
        try:
            self.win.destroy()
        except Exception:  # noqa: BLE001
            pass
        if self.on_close:
            self.on_close(self.score, len(self.qs))
