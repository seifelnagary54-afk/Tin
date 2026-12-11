"""Pinned notes, the area-capture tool, Outlook smart replies and the daily brief."""
import datetime
import json
import os
import threading
import tkinter as tk

import winutil
from theme import C


# ====================================================================== pinned notes
def _pins_path():
    import config

    return os.path.join(config.APP_DIR, "pins.json")


class Pins:
    """Small sticky notes that stay on top of the screen until you close them. Drag them anywhere."""

    COLORS = ["#2A2410", "#10202A", "#1C2A14", "#2A1420"]
    EDGES = ["#E3B341", "#4C8DFF", "#4FBF85", "#E38BC4"]

    def __init__(self, root):
        self.root = root
        self.notes = []  # [{"text", "x", "y"}]
        self.wins = []
        try:
            with open(_pins_path(), encoding="utf-8") as f:
                for n in json.load(f)[:12]:
                    self._open(n)
        except Exception:
            pass

    def _save(self):
        try:
            os.makedirs(os.path.dirname(_pins_path()), exist_ok=True)
            with open(_pins_path(), "w", encoding="utf-8") as f:
                json.dump(self.notes, f, ensure_ascii=False)
        except Exception:
            pass

    def add(self, text):
        text = (text or "").strip()
        if not text:
            return
        k = winutil.dpi_scale()
        mx, my = winutil.cursor_pos()
        l, t, r, b = winutil.monitor_rect_at(mx, my)
        n = {"text": text[:600], "x": r - int(300 * k) - 30 * len(self.notes) % 150,
             "y": t + int(90 * k) + 40 * (len(self.notes) % 6), "c": len(self.notes) % len(self.COLORS)}
        self._open(n)
        self._save()

    def _open(self, n):
        k = winutil.dpi_scale()
        ci = n.get("c", 0) % len(self.COLORS)
        bg, edge = self.COLORS[ci], self.EDGES[ci]
        w = tk.Toplevel(self.root)
        w.overrideredirect(True)
        w.attributes("-topmost", True)
        w.configure(bg=edge)
        inner = tk.Frame(w, bg=bg, padx=int(10 * k), pady=int(6 * k))
        inner.pack(padx=(3, 1), pady=1)
        top = tk.Frame(inner, bg=bg)
        top.pack(fill="x")
        tk.Label(top, text="📌", bg=bg, fg=edge, font=("Segoe UI Emoji", 9)).pack(side="left")
        x = tk.Label(top, text="✕", bg=bg, fg="#9A9DA5", font=("Segoe UI", 9), cursor="hand2")
        x.pack(side="right")
        cp = tk.Label(top, text="copy", bg=bg, fg="#9A9DA5", font=("Segoe UI", 8), cursor="hand2")
        cp.pack(side="right", padx=6)
        body = tk.Label(inner, text=n["text"], bg=bg, fg="#F2F3F5", font=("Segoe UI", 10), justify="left",
                        wraplength=int(240 * k), anchor="w")
        body.pack(fill="x", pady=(2, 2))
        w.geometry(f"+{int(n['x'])}+{int(n['y'])}")
        winutil.make_no_activate(w)
        winutil.exclude_from_capture(w)
        self.notes.append(n)
        self.wins.append(w)

        def close(_e=None):
            if n in self.notes:
                i = self.notes.index(n)
                self.notes.pop(i)
                self.wins.pop(i)
            w.destroy()
            self._save()

        def copy(_e=None):
            self.root.clipboard_clear()
            self.root.clipboard_append(n["text"])
            cp.config(text="copied")

        drag = {}

        def press(e):
            drag["x"], drag["y"] = e.x_root - w.winfo_x(), e.y_root - w.winfo_y()

        def move(e):
            nx, ny = e.x_root - drag.get("x", 0), e.y_root - drag.get("y", 0)
            w.geometry(f"+{nx}+{ny}")
            n["x"], n["y"] = nx, ny

        for wd in (inner, top, body):
            wd.bind("<ButtonPress-1>", press)
            wd.bind("<B1-Motion>", move)
            wd.bind("<ButtonRelease-1>", lambda e: self._save())
        x.bind("<Button-1>", close)
        cp.bind("<Button-1>", copy)


# ====================================================================== area capture
class AreaCapture:
    """Ctrl+Alt+S: drag a box around part of the screen, then ask about just that part."""

    def __init__(self, app):
        self.app = app

    def start(self, on_box=None, hint=None):
        """on_box(image): what to do with the picture (default: ask about it)."""
        self.on_box = on_box
        mx, my = winutil.cursor_pos()
        l, t, r, b = winutil.monitor_rect_at(mx, my)
        self.origin = (l, t)
        w = self.win = tk.Toplevel(self.app.root)
        w.overrideredirect(True)
        w.attributes("-topmost", True)
        w.attributes("-alpha", 0.35)
        w.configure(bg="black", cursor="crosshair")
        w.geometry(f"{r - l}x{b - t}+{l}+{t}")
        cv = self.cv = tk.Canvas(w, bg="black", highlightthickness=0, cursor="crosshair")
        cv.pack(fill="both", expand=True)
        cv.create_text((r - l) // 2, 40, text=hint or "Drag a box around what you want to ask about  ·  Esc to cancel",
                       fill="white", font=("Segoe UI Semibold", 14))
        self.rect = None
        self.start_pt = None
        cv.bind("<ButtonPress-1>", self._down)
        cv.bind("<B1-Motion>", self._drag)
        cv.bind("<ButtonRelease-1>", self._up)
        w.bind("<Escape>", lambda e: w.destroy())
        w.update_idletasks()
        winutil.exclude_from_capture(w)
        winutil.force_focus(w)
        w.focus_force()

    def _down(self, e):
        self.start_pt = (e.x, e.y)
        if self.rect:
            self.cv.delete(self.rect)
        self.rect = self.cv.create_rectangle(e.x, e.y, e.x, e.y, outline="#4C8DFF", width=3, fill="#4C8DFF")

    def _drag(self, e):
        if self.rect and self.start_pt:
            self.cv.coords(self.rect, self.start_pt[0], self.start_pt[1], e.x, e.y)

    def _up(self, e):
        if not self.start_pt:
            return
        x0, y0 = self.start_pt
        x1, y1 = e.x, e.y
        self.win.destroy()
        if abs(x1 - x0) < 12 or abs(y1 - y0) < 12:
            return
        ox, oy = self.origin
        box = (ox + min(x0, x1), oy + min(y0, y1), ox + max(x0, x1), oy + max(y0, y1))
        self.app.root.after(120, lambda: self._grab(box))

    def _grab(self, box):
        from PIL import ImageGrab

        try:
            img = ImageGrab.grab(bbox=box, all_screens=True)
        except Exception:
            img = ImageGrab.grab(bbox=box)
        if getattr(self, "on_box", None):
            self.on_box(img)
        else:
            self.app.ask_about_image(img)


def ask_image(agent, img, question, done):
    """One quick look at a picture (no clicking). done(answer_or_None, error_or_None)."""
    import base64
    import io

    from agent import friendly_error, system_prompt

    def work():
        try:
            im = img.convert("RGB")
            im.thumbnail((1400, 1400))
            buf = io.BytesIO()
            im.save(buf, "JPEG", quality=82)
            resp = agent.client().messages.create(
                model=agent.settings.active_model, max_tokens=900,
                system=system_prompt(agent.settings["personality"]).split("\n\nHow to behave")[0]
                + "\nThe user cut out part of their screen and asks about it. Answer in 1-4 short sentences.",
                messages=[{"role": "user", "content": [
                    {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                                 "data": base64.b64encode(buf.getvalue()).decode("ascii")}},
                    {"type": "text", "text": question}]}])
            out = "".join(b.get("text", "") if isinstance(b, dict) else getattr(b, "text", "")
                          for b in resp.content).strip()
            done(out or "I couldn't tell what that is.", None)
        except Exception as e:  # noqa: BLE001
            done(None, friendly_error(e))

    threading.Thread(target=work, daemon=True).start()


# ====================================================================== Outlook smart replies
def selected_email():
    """The email you have selected (or open) in classic Outlook: (item, summary text)."""
    import comtypes.client

    app = comtypes.client.GetActiveObject("Outlook.Application")
    item = None
    try:
        insp = app.ActiveInspector()
        if insp is not None:
            item = insp.CurrentItem
    except Exception:
        item = None
    if item is None:
        sel = app.ActiveExplorer().Selection
        if sel.Count < 1:
            raise RuntimeError("Select an email in Outlook first.")
        item = sel.Item(1)
    text = f"From: {item.SenderName}\nSubject: {item.Subject}\n\n{(item.Body or '')[:6000]}"
    return item, text


def smart_replies(agent, done):
    """Three short reply drafts for the selected email. done(list_of_3 or None, item, error)."""
    def work():
        try:
            item, text = selected_email()
        except Exception as e:  # noqa: BLE001
            msg = str(e) if "Select an email" in str(e) else \
                "I couldn't reach Outlook. Open the classic Outlook app and select an email."
            done(None, None, msg)
            return
        box = {}

        def got(res, err):
            box["r"], box["e"] = res, err

        agent.quick_text(
            "Write 3 different short replies to this email, in its language, signed off naturally without a name: "
            "1) a quick yes/positive reply, 2) a polite reply asking for more details or time, 3) a polite decline "
            "or 'not now'. Return ONLY JSON: [\"reply1\", \"reply2\", \"reply3\"].", text, got)
        import time

        end = time.time() + 60
        while "r" not in box and time.time() < end:
            time.sleep(0.1)
        if not box.get("r"):
            done(None, None, box.get("e") or "No replies came back.")
            return
        raw = box["r"].strip()
        try:
            raw = raw[raw.index("["): raw.rindex("]") + 1]
            options = [str(x).strip() for x in json.loads(raw)][:3]
        except Exception:
            options = [p.strip() for p in raw.split("\n\n") if p.strip()][:3]
        done(options, item, None)

    threading.Thread(target=work, daemon=True).start()


def open_reply_draft(item, text):
    reply = item.Reply()
    reply.Body = text + "\n\n" + (reply.Body or "")
    reply.Save()
    reply.Display(False)


class ReplyPicker:
    """A small window with three reply options; clicking one opens it as a draft in Outlook."""

    def __init__(self, root, options, item, on_pick):
        from widgets import Btn

        k = winutil.dpi_scale()
        w = tk.Toplevel(root)
        w.title("Smart replies")
        w.configure(bg=C["bg"], padx=12, pady=10)
        w.attributes("-topmost", True)
        tk.Label(w, text="Pick a reply - it opens as a draft in Outlook (nothing is sent)", bg=C["bg"],
                 fg=C["muted"], font=("Segoe UI", 9)).pack(anchor="w", pady=(0, 6))
        for i, opt in enumerate(options):
            card = tk.Frame(w, bg=C["card"], padx=10, pady=8, cursor="hand2")
            card.pack(fill="x", pady=4)
            lbl = tk.Label(card, text=opt, bg=C["card"], fg=C["text"], font=("Segoe UI", 10), justify="left",
                           wraplength=int(460 * k), anchor="w", cursor="hand2")
            lbl.pack(fill="x")
            for wd in (card, lbl):
                wd.bind("<Button-1>", lambda e, o=opt: (on_pick(item, o), w.destroy()))
                wd.bind("<Enter>", lambda e, c=card, l=lbl: (c.config(bg=C["card2"]), l.config(bg=C["card2"])))
                wd.bind("<Leave>", lambda e, c=card, l=lbl: (c.config(bg=C["card"]), l.config(bg=C["card"])))
        Btn(w, "Cancel", w.destroy, kind="ghost").pack(anchor="e", pady=(6, 0))


# ====================================================================== daily brief
def brief_due(settings):
    return bool(settings["daily_brief"]) and settings["last_brief"] != datetime.date.today().isoformat()


def build_brief(settings, timer_count=0):
    """(spoken text, card lines). Each part is skipped if it isn't available."""
    import tools_more

    now = datetime.datetime.now()
    part = "morning" if now.hour < 12 else ("afternoon" if now.hour < 18 else "evening")
    lines, spoken = [now.strftime("%A, %d %B")], [f"Good {part}."]
    try:
        w = tools_more.weather(settings["city"])
        first = w.split(". ")[0]
        if ": now " in first:
            lines.append("Weather: " + first.split(": now ", 1)[1])
            temp = first.split(": now ", 1)[1].split("°C")[0]
            spoken.append(f"It's {temp} degrees in {settings['city']}.")
    except Exception:
        pass
    try:
        p = tools_more.prayer_times(settings["city"], settings["country"])
        import re

        m = re.search(r"Next: (\w+)(?: \(tomorrow\))? at (\d\d:\d\d)", p)
        if m:
            h, mi = map(int, m.group(2).split(":"))
            when = datetime.time(h, mi).strftime("%I:%M %p").lstrip("0")
            lines.append(f"Next prayer: {m.group(1)} at {when}")
            spoken.append(f"{m.group(1)} is at {when}.")
    except Exception:
        pass
    try:
        n = tools_more.outlook_unread_count()
        if n:
            lines.append(f"Unread emails: {n}")
            spoken.append(f"You have {n} unread emails.")
    except Exception:
        pass
    try:
        import tools_extra

        r = tools_extra.routines()
        if r:
            lines.append("Routines: " + ", ".join(list(r)[:4]))
    except Exception:
        pass
    return " ".join(spoken), lines
