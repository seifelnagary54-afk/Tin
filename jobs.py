"""Background jobs: longer work that doesn't need the mouse, done while you keep working (like Clicky's agents).

Kinds
  research   look things up on the web -> a clear report (web page + PDF)
  dashboard  files in a folder (receipts, CSVs, PDFs, photos) -> an interactive dashboard page (+ sorted copies)
  app        a small tool you describe -> one web page that works offline (calculator, tracker, timer...)
  document   write something (plan, letter, summary...) -> a page + PDF
  prompt     a ready-to-paste prompt for another AI, from your request and what's on screen -> copied

Light on purpose: no browser automation, no new installs. Two or three calls to Gemini per job (the free key Tin
already has), files saved in Documents\\Tin, PDFs made by Microsoft Edge (already on Windows). Each job is a small
card in the corner with a timer and ✕; when it's done you get a ping and an Open button.
"""
import datetime
import os
import re
import threading
import time

MAX_RUNNING = 3
OUT_ROOT = os.path.join(os.path.expanduser("~"), "Documents", "Tin")
GEMINI = "https://generativelanguage.googleapis.com/v1beta/models/{m}:generateContent"


def _log(msg, e=None):
    try:
        import logging

        logging.getLogger("nix").warning("job: %s%s", msg, f": {e}" if e else "")
    except Exception:  # noqa: BLE001
        pass


def _slug(s):
    s = re.sub(r"[^\w\- ]+", "", str(s or "job")).strip()[:48] or "job"
    return re.sub(r"\s+", " ", s)


def _folder(path):
    """'Desktop\\receipts', '~/Downloads', 'C:\\x' -> a real folder (or None)."""
    if not path:
        return None
    p = os.path.expanduser(str(path).strip().strip('"'))
    if os.path.isabs(p) and os.path.isdir(p):
        return p
    home = os.path.expanduser("~")
    for base in (home, os.path.join(home, "OneDrive")):
        cand = os.path.join(base, p)
        if os.path.isdir(cand):
            return cand
    low = p.lower().replace("/", "\\")
    for name in ("Desktop", "Downloads", "Documents", "Pictures"):
        if low.startswith(name.lower()):
            for base in (home, os.path.join(home, "OneDrive")):
                cand = os.path.join(base, name, p[len(name):].lstrip("\\/"))
                if os.path.isdir(cand):
                    return cand
    return None


def _strip_fence(t):
    t = (t or "").strip()
    m = re.search(r"```(?:html|HTML)?\s*\n(.*?)```", t, re.S)
    if m:
        t = m.group(1).strip()
    i = t.lower().find("<!doctype")
    if i < 0:
        i = t.lower().find("<html")
    return t[i:] if i > 0 else t


def edge_pdf(html_path, pdf_path):
    """Print a page to PDF with Microsoft Edge in the background (nothing extra to install)."""
    import subprocess
    import tempfile

    cands = [os.path.join(os.environ.get(v, ""), r"Microsoft\Edge\Application\msedge.exe")
             for v in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA")]
    edge = next((c for c in cands if os.path.exists(c)), None)
    if not edge:
        return False
    prof = tempfile.mkdtemp(prefix="tin_edge_")
    uri = "file:///" + os.path.abspath(html_path).replace("\\", "/")
    try:
        subprocess.run([edge, "--headless=new", "--disable-gpu", "--no-first-run", f"--user-data-dir={prof}",
                        "--no-pdf-header-footer", "--virtual-time-budget=4000", f"--print-to-pdf={pdf_path}", uri],
                       timeout=90, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception as e:  # noqa: BLE001
        _log("pdf", e)
    return os.path.exists(pdf_path) and os.path.getsize(pdf_path) > 500


class Job:
    def __init__(self, inp):
        self.kind = str(inp.get("kind") or "document").lower()
        self.title = str(inp.get("title") or inp.get("task") or "Job")[:60]
        self.task = str(inp.get("task") or self.title)
        self.folder = inp.get("folder") or ""
        self.pdf = bool(inp.get("pdf", self.kind in ("research", "document")))
        self.start = time.time()
        self.state = "running"   # running | done | failed | cancelled
        self.detail = "starting"
        self.result = None       # path to open
        self.out_dir = None
        self.cancelled = False
        self.screen = inp.get("_screen")  # (prompt jobs) a screenshot


class Jobs:
    """Starts jobs on helper threads and shows their cards. All window work happens on Tk's thread (via app.q)."""

    def __init__(self, app):
        self.app = app
        self.items = []
        self.cards = None

    # ----- starting -----
    def start(self, inp):
        running = [j for j in self.items if j.state == "running"]
        if len(running) >= MAX_RUNNING:
            return f"{MAX_RUNNING} jobs are already running - wait for one to finish."
        job = Job(inp)
        if job.kind == "prompt":
            try:
                import actions

                job.screen = actions.capture().image.convert("RGB")
            except Exception:  # noqa: BLE001
                job.screen = None
        self.items.append(job)
        self._ui(self._draw)
        threading.Thread(target=self._run, args=(job,), daemon=True).start()
        return f"Started '{job.title}' in the background. Keep working - I'll ping you when it's ready."

    def _ui(self, fn):
        try:
            self.app.q.put(("call", fn))
        except Exception:  # noqa: BLE001
            pass

    # ----- the AI calls -----
    def _models(self):
        s = self.app.settings
        mine = s.model_for("gemini") if hasattr(s, "model_for") else ""
        # a full model for jobs (they're worth it), the user's pick as a backup
        return [m for m in dict.fromkeys(["gemini-3.8-flash", "gemini-3.5-flash", "gemini-2.5-flash", mine,
                                          "gemini-3.5-flash-lite"]) if m]

    def _gemini(self, job, parts, system, search=False, max_tokens=8192, temp=0.5):
        import httpx

        key = self.app.settings.key_for("gemini")
        if not key:
            raise RuntimeError("Background jobs use your free Gemini key - add one in Settings → AI brain.")
        body = {"system_instruction": {"parts": [{"text": system}]}, "contents": [{"role": "user", "parts": parts}],
                "generationConfig": {"temperature": temp, "maxOutputTokens": max_tokens}}
        if search:
            body["tools"] = [{"google_search": {}}]
        last = None
        for m in self._models():
            if job.cancelled:
                raise RuntimeError("cancelled")
            try:
                r = httpx.post(GEMINI.format(m=m), headers={"x-goog-api-key": key}, json=body,
                               timeout=httpx.Timeout(150, connect=10))
            except httpx.HTTPError as e:
                last = e
                continue
            if r.status_code != 200:
                last = RuntimeError(f"{r.status_code} {r.text[:160]}")
                continue
            data = r.json()
            cand = (data.get("candidates") or [{}])[0]
            out = "".join(p.get("text", "") for p in ((cand.get("content") or {}).get("parts") or [])
                          if not p.get("thought")).strip()
            if not out:
                last = RuntimeError("empty answer")
                continue
            sources = []
            for ch in ((cand.get("groundingMetadata") or {}).get("groundingChunks") or []):
                w = ch.get("web") or {}
                if w.get("uri"):
                    sources.append((w.get("title") or w["uri"], w["uri"]))
            return out, sources
        raise last or RuntimeError("no model answered")

    # ----- one job -----
    def _run(self, job):
        try:
            os.makedirs(OUT_ROOT, exist_ok=True)
            stamp = datetime.datetime.now().strftime("%Y-%m-%d %H%M")
            job.out_dir = os.path.join(OUT_ROOT, f"{stamp} {_slug(job.title)}")
            os.makedirs(job.out_dir, exist_ok=True)
            if job.kind == "prompt":
                self._prompt(job)
            elif job.kind == "dashboard":
                self._dashboard(job)
            else:
                self._page(job)
            if not job.cancelled:
                job.state = "done"
        except Exception as e:  # noqa: BLE001
            if job.cancelled:
                job.state = "cancelled"
            else:
                job.state = "failed"
                job.detail = str(e)[:120]
                _log(job.title, e)
        self._ui(lambda: self._finished(job))

    def _set(self, job, detail):
        job.detail = detail
        self._ui(self._draw)

    STYLE = ("Make ONE complete, self-contained HTML file: all CSS and JavaScript inline, NO external links, fonts, "
             "CDNs or images from the web (draw charts yourself with inline SVG or <canvas>). Clean modern look: "
             "system-ui font, generous spacing, light background, one blue accent (#2F6BFF), rounded cards, works "
             "well when printed (A4, @media print). Write in the user's language. Return ONLY the HTML.")

    def _page(self, job):
        notes, sources = "", []
        if job.kind in ("research", "document"):
            self._set(job, "researching the web" if job.kind == "research" else "gathering facts")
            notes, sources = self._gemini(job, [{"text": job.task}], (
                "You are a careful researcher. Today is " + time.strftime("%d %B %Y") + ". Research the request "
                "thoroughly with Google Search and write detailed notes: key facts, names, numbers, dates, comparisons, "
                "pros/cons, and where each fact came from. Be specific and correct; say when something is uncertain."),
                search=True, max_tokens=6000, temp=0.3)
        self._set(job, "building the page" if job.kind == "app" else "writing it up")
        if job.kind == "app":
            sys_ = ("You build small, genuinely useful single-page web apps. " + self.STYLE +
                    " The app must work offline when opened from a file; save the user's data in localStorage "
                    "(wrapped in try/catch) when it helps.")
            parts = [{"text": "Build this app: " + job.task}]
        else:
            src = "\n".join(f"- {t}: {u}" for t, u in sources[:20])
            sys_ = ("You turn research notes into a clear, well-structured report a busy professional can scan: a "
                    "title, a 3-5 line summary at the top, sections with headings, comparison tables where useful, "
                    "a simple chart if there are numbers to compare, and a 'Sources' list with clickable links at "
                    "the end. " + self.STYLE)
            parts = [{"text": f"Request: {job.task}\n\nResearch notes:\n{notes}\n\nSources:\n{src}"}]
        html, _s = self._gemini(job, parts, sys_, max_tokens=16000, temp=0.4)
        html = _strip_fence(html)
        path = os.path.join(job.out_dir, "index.html")
        with open(path, "w", encoding="utf-8") as f:
            f.write(html)
        job.result = path
        if job.pdf and job.kind != "app" and not job.cancelled:
            self._set(job, "making the PDF")
            pdf = os.path.join(job.out_dir, _slug(job.title) + ".pdf")
            if edge_pdf(path, pdf):
                job.result = pdf

    def _dashboard(self, job):
        import base64
        import io
        import shutil

        folder = _folder(job.folder)
        if not folder:
            raise RuntimeError(f"I couldn't find the folder '{job.folder}'. Say where it is, e.g. 'Desktop\\receipts'.")
        self._set(job, "reading the files")
        files = []
        for name in sorted(os.listdir(folder))[:200]:
            p = os.path.join(folder, name)
            if os.path.isfile(p):
                files.append(p)
        parts = [{"text": f"Request: {job.task}\nFolder: {folder}\nFiles ({len(files)}): " +
                          ", ".join(os.path.basename(p) for p in files[:200])}]
        budget = 14 * 1024 * 1024
        n_img = n_pdf = 0
        for p in files:
            ext = os.path.splitext(p)[1].lower()
            try:
                if ext in (".csv", ".txt", ".md", ".json", ".tsv", ".log"):
                    with open(p, encoding="utf-8", errors="replace") as f:
                        txt = f.read(20000)
                    parts.append({"text": f"--- {os.path.basename(p)} ---\n{txt}"})
                elif ext in (".png", ".jpg", ".jpeg", ".webp", ".bmp") and n_img < 24 and budget > 0:
                    from PIL import Image

                    im = Image.open(p).convert("RGB")
                    im.thumbnail((1100, 1100))
                    buf = io.BytesIO()
                    im.save(buf, "JPEG", quality=78)
                    data = buf.getvalue()
                    budget -= len(data)
                    n_img += 1
                    parts += [{"text": f"--- picture: {os.path.basename(p)} ---"},
                              {"inline_data": {"mime_type": "image/jpeg", "data": base64.b64encode(data).decode()}}]
                elif ext == ".pdf" and n_pdf < 4 and os.path.getsize(p) < 4 * 1024 * 1024 and budget > 0:
                    with open(p, "rb") as f:
                        data = f.read()
                    budget -= len(data)
                    n_pdf += 1
                    parts += [{"text": f"--- PDF: {os.path.basename(p)} ---"},
                              {"inline_data": {"mime_type": "application/pdf", "data": base64.b64encode(data).decode()}}]
            except Exception as e:  # noqa: BLE001
                _log(f"read {p}", e)
        self._set(job, "pulling out the numbers")
        table, _s = self._gemini(job, parts, (
            "Read every file (receipts, invoices, statements, sheets...). Pull out one row per item/receipt as CSV with "
            "a header: file,date,merchant_or_item,category,amount,currency,notes. Pick short, sensible categories "
            "(e.g. Breakfast, Lunch, Dinner, Travel, Fuel, Office). Return ONLY the CSV."), max_tokens=8000, temp=0.1)
        table = re.sub(r"^```\w*\s*|```\s*$", "", table.strip(), flags=re.M).strip()
        with open(os.path.join(job.out_dir, "data.csv"), "w", encoding="utf-8") as f:
            f.write(table + "\n")
        # sorted COPIES by category (your originals are never moved or changed)
        try:
            import csv

            rows = list(csv.DictReader(io.StringIO(table)))
            for r in rows:
                src = os.path.join(folder, str(r.get("file") or "").strip())
                cat = _slug(r.get("category") or "Other")
                if os.path.isfile(src):
                    dst = os.path.join(job.out_dir, "sorted", cat)
                    os.makedirs(dst, exist_ok=True)
                    if not os.path.exists(os.path.join(dst, os.path.basename(src))):
                        shutil.copy2(src, dst)
        except Exception as e:  # noqa: BLE001
            _log("sort copies", e)
        self._set(job, "building the dashboard")
        html, _s = self._gemini(job, [{"text": f"Request: {job.task}\n\nData (CSV):\n{table}"}], (
            "Build an interactive dashboard page from this data: big totals at the top, spending by category "
            "(bar or donut chart), over time (line chart), a sortable, filterable table of every row, and a short "
            "'what stands out' note. Embed the data in the page. " + self.STYLE), max_tokens=16000, temp=0.3)
        path = os.path.join(job.out_dir, "dashboard.html")
        with open(path, "w", encoding="utf-8") as f:
            f.write(_strip_fence(html))
        job.result = path

    def _prompt(self, job):
        import base64
        import io

        self._set(job, "writing the prompt")
        parts = [{"text": "What I want a prompt for: " + job.task}]
        if job.screen is not None:
            im = job.screen.copy()
            im.thumbnail((1400, 1400))
            buf = io.BytesIO()
            im.save(buf, "JPEG", quality=75)
            parts += [{"text": "My screen right now:"},
                      {"inline_data": {"mime_type": "image/jpeg", "data": base64.b64encode(buf.getvalue()).decode()}}]
        text, _s = self._gemini(job, parts, (
            "Write ONE excellent, ready-to-paste prompt for another AI (like Claude, ChatGPT or Claude Code) that does "
            "what the user wants. Use what's on their screen for concrete details (names, layout, colours, text, "
            "settings, errors). Structure: the goal, the context, exact requirements, what to avoid, and what the "
            "output should look like. Return ONLY the prompt text, no preface."), max_tokens=3000, temp=0.4)
        text = re.sub(r"^```\w*\s*|```\s*$", "", text.strip(), flags=re.M).strip()
        path = os.path.join(job.out_dir, "prompt.txt")
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        job.result = path
        job.copied = text

    # ----- when a job ends -----
    def _finished(self, job):
        if getattr(job, "copied", None):
            try:
                import actions

                actions.set_clipboard_text(job.copied)
            except Exception:  # noqa: BLE001
                pass
        self._draw()
        if job.state == "done":
            try:
                import winsound

                winsound.MessageBeep(0x40)  # a soft ping
            except Exception:  # noqa: BLE001
                pass
            msg = (f"'{job.title}' is ready - the prompt is copied, paste it with Ctrl+V." if job.kind == "prompt"
                   else f"'{job.title}' is ready. Click Open on its card.")
            try:
                self.app.bubble.say(msg, 6)
                self.app.window.add("pip", msg + (f"\n{job.result}" if job.result else ""))
            except Exception:  # noqa: BLE001
                pass
        elif job.state == "failed":
            try:
                self.app.bubble.say(f"'{job.title}' didn't work: {job.detail}", 7)
            except Exception:  # noqa: BLE001
                pass

    def cancel(self, job):
        job.cancelled = True
        if job.state == "running":
            job.state = "cancelled"
        self.items = [j for j in self.items if j is not job]
        self._draw()

    def open(self, job):
        try:
            os.startfile(job.result or job.out_dir)
        except Exception:  # noqa: BLE001
            pass

    def summary(self):
        if not self.items:
            return "No background jobs."
        return "; ".join(f"{j.title}: {j.state}" + (f" ({j.detail})" if j.state == "running" else "")
                         for j in self.items)

    # ----- the cards (bottom-right corner) -----
    def _draw(self):
        import tkinter as tk

        import winutil
        from theme import C

        if self.cards is not None:
            try:
                self.cards.destroy()
            except Exception:  # noqa: BLE001
                pass
            self.cards = None
        shown = [j for j in self.items if j.state in ("running", "done", "failed")][-4:]
        if not shown:
            return
        k = winutil.dpi_scale()
        w = self.cards = tk.Toplevel(self.app.root)
        w.overrideredirect(True)
        w.attributes("-topmost", True)
        w.configure(bg=C["bg"])
        for j in shown:
            card = tk.Frame(w, bg=C["card"], padx=int(10 * k), pady=int(6 * k), highlightthickness=1,
                            highlightbackground=C["border"])
            card.pack(fill="x", pady=(0, int(5 * k)))
            icon = {"running": "⏳", "done": "✓", "failed": "✗"}[j.state]
            col = {"running": C["accent2"], "done": "#4ADE80", "failed": C["red"]}[j.state]
            top = tk.Frame(card, bg=C["card"])
            top.pack(fill="x")
            tk.Label(top, text=icon, bg=C["card"], fg=col, font=("Segoe UI Symbol", 10)).pack(side="left")
            tk.Label(top, text=j.title[:34], bg=C["card"], fg=C["text"], font=("Segoe UI Semibold", 9)).pack(
                side="left", padx=(6, 10))
            x = tk.Label(top, text="✕", bg=C["card"], fg=C["muted"], cursor="hand2", font=("Segoe UI", 9))
            x.pack(side="right")
            x.bind("<Button-1>", lambda e, j=j: self.cancel(j))
            sub = tk.Frame(card, bg=C["card"])
            sub.pack(fill="x")
            if j.state == "running":
                lbl = tk.Label(sub, text="", bg=C["card"], fg=C["muted"], font=("Segoe UI", 8))
                lbl.pack(side="left")
                self._tick(lbl, j)
            elif j.state == "done":
                o = tk.Label(sub, text="Open", bg=C["accent"], fg=C["ink"], cursor="hand2",
                             font=("Segoe UI Semibold", 8), padx=8)
                o.pack(side="left", pady=(3, 0))
                o.bind("<Button-1>", lambda e, j=j: self.open(j))
                f = tk.Label(sub, text="Folder", bg=C["card2"], fg=C["text"], cursor="hand2", font=("Segoe UI", 8),
                             padx=8)
                f.pack(side="left", padx=6, pady=(3, 0))
                f.bind("<Button-1>", lambda e, j=j: os.startfile(j.out_dir) if j.out_dir else None)
            else:
                tk.Label(sub, text=j.detail[:60], bg=C["card"], fg=C["muted"], font=("Segoe UI", 8),
                         wraplength=int(240 * k), justify="left").pack(side="left")
        w.update_idletasks()
        mx, my = winutil.cursor_pos()
        l, t, r, b = winutil.monitor_rect_at(mx, my)
        ww, wh = w.winfo_reqwidth(), w.winfo_reqheight()
        w.geometry(f"+{r - ww - int(16 * k)}+{b - wh - int(64 * k)}")
        try:
            winutil.exclude_from_capture(w)
        except Exception:  # noqa: BLE001
            pass

    def _tick(self, lbl, job):
        if job.state != "running":
            return
        try:
            s = int(time.time() - job.start)
            lbl.config(text=f"{job.detail} · {s // 60}:{s % 60:02d}")
            self.app.root.after(1000, lambda: self._tick(lbl, job))
        except Exception:  # noqa: BLE001
            pass


# ---------------------------------------------------------------- routines on a schedule
DAYS = {"mon": 0, "tue": 1, "wed": 2, "thu": 3, "fri": 4, "sat": 5, "sun": 6}


def parse_when(when):
    """'mon 09:00', 'daily 8:30', 'weekdays 17:00', 'sun,wed 7am' -> (set of weekdays, hour, minute) or None."""
    w = str(when or "").lower().strip()
    m = re.search(r"(\d{1,2})(?::(\d{2}))?\s*(am|pm)?", w)
    if not m:
        return None
    h, mi = int(m.group(1)), int(m.group(2) or 0)
    if m.group(3) == "pm" and h < 12:
        h += 12
    if m.group(3) == "am" and h == 12:
        h = 0
    if h > 23 or mi > 59:
        return None
    days = set()
    if "weekday" in w:
        days |= {0, 1, 2, 3, 6}  # (Sun-Thu: the working week in Egypt)
    if "weekend" in w:
        days |= {4, 5}
    for name, n in DAYS.items():
        if re.search(r"\b" + name, w):
            days.add(n)
    if not days:
        days = set(range(7))  # daily
    return days, h, mi


def due_routines(schedules, now=None):
    """Names of scheduled routines that should run now (within 20 minutes after their time, once per day)."""
    now = now or datetime.datetime.now()
    out = []
    for name, info in schedules.items():
        p = parse_when(info.get("when"))
        if not p:
            continue
        days, h, mi = p
        if now.weekday() not in days:
            continue
        slot = now.replace(hour=h, minute=mi, second=0, microsecond=0)
        if slot <= now < slot + datetime.timedelta(minutes=20) and info.get("last") != slot.strftime("%Y-%m-%d %H:%M"):
            out.append((name, slot.strftime("%Y-%m-%d %H:%M")))
    return out
