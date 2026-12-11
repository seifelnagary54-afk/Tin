"""Opening apps Tin doesn't know yet - search quickly, then ask you, and remember.

open_app("autocad"):
  1. something you taught Tin before ("learned_apps.json")
  2. a close match among every Start-menu / desktop shortcut ("acad" -> "AutoCAD 2026")
  3. Microsoft Store apps (WhatsApp, Teams...) from Windows' own app list
  4. a program's .exe in Program Files / AppData
Whatever it finds is remembered, so next time it's instant. If nothing fits, Tin asks how to open it (an app you
pick, a path or a website) and learns your answer.
The installed-app list is read once, in the background, at startup.
"""
import difflib
import json
import os
import re
import subprocess
import threading
import time

_apps_cache = None          # [(name, target)] - shortcuts and Store apps
_cache_lock = threading.Lock()


def _path():
    base = os.environ.get("APPDATA") or os.path.expanduser("~")
    return os.path.join(base, "NixBuddy", "learned_apps.json")


def learned():
    try:
        with open(_path(), encoding="utf-8") as f:
            return json.load(f)
    except Exception:  # noqa: BLE001
        return {}


def learn(name, target):
    d = learned()
    d[_key(name)] = target
    try:
        os.makedirs(os.path.dirname(_path()), exist_ok=True)
        with open(_path(), "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False, indent=1)
    except Exception:  # noqa: BLE001
        pass


def forget(name):
    d = learned()
    if d.pop(_key(name), None) is not None:
        with open(_path(), "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False, indent=1)
        return True
    return False


def _key(name):
    return re.sub(r"\s+", " ", (name or "").lower().strip(" .!?\"'"))


def _norm(s):
    return re.sub(r"[^a-z0-9\u0600-\u06ff]+", "", (s or "").lower())


# ---------------- the list of installed apps (read once) ----------------
def _shortcuts():
    roots = [os.path.join(os.environ.get("APPDATA", ""), r"Microsoft\Windows\Start Menu\Programs"),
             os.path.join(os.environ.get("PROGRAMDATA", r"C:\ProgramData"), r"Microsoft\Windows\Start Menu\Programs"),
             os.path.join(os.path.expanduser("~"), "Desktop"), os.path.join(os.path.expanduser("~"), "OneDrive", "Desktop"),
             os.path.join(os.environ.get("PUBLIC", r"C:\Users\Public"), "Desktop")]
    out = []
    for r in roots:
        if not os.path.isdir(r):
            continue
        for dp, _dirs, files in os.walk(r):
            for f in files:
                if f.lower().endswith((".lnk", ".url", ".appref-ms")):
                    name = os.path.splitext(f)[0]
                    if not re.search(r"uninstall|readme|help|documentation|website|release notes", name, re.I):
                        out.append((name, os.path.join(dp, f)))
    return out


def _store_apps():
    """Windows' own list of Start apps (includes Store apps like WhatsApp, Teams, Calculator)."""
    try:
        cmd = ["powershell", "-NoProfile", "-Command",
               "Get-StartApps | ForEach-Object { $_.Name + '\t' + $_.AppID }"]
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=12, creationflags=0x08000000,
                             encoding="utf-8", errors="ignore").stdout
    except Exception:  # noqa: BLE001
        return []
    apps = []
    for ln in out.splitlines():
        if "\t" in ln:
            name, appid = ln.split("\t", 1)
            if name.strip() and appid.strip():
                apps.append((name.strip(), "shell:AppsFolder\\" + appid.strip()))
    return apps


def warm():
    """Read the app list in the background (call once at startup)."""
    def work():
        global _apps_cache
        apps = _shortcuts() + _store_apps()
        with _cache_lock:
            _apps_cache = apps
    threading.Thread(target=work, daemon=True).start()


def _all_apps(wait=4.0):
    end = time.time() + wait
    while _apps_cache is None and time.time() < end:
        time.sleep(0.05)
    if _apps_cache is None:
        return _shortcuts()
    return _apps_cache


# ---------------- finding ----------------
def _best_match(name, apps):
    q = _norm(name)
    if not q:
        return None
    best, best_score = None, 0.0
    for app_name, target in apps:
        n = _norm(app_name)
        if not n:
            continue
        if n == q:
            score = 1.0
        elif n.startswith(q) or q.startswith(n) and len(n) >= 4:
            score = 0.92 - 0.002 * abs(len(n) - len(q))
        elif q in n:
            score = 0.85 - 0.002 * (len(n) - len(q))
        else:
            words = re.findall(r"[a-z0-9]+", app_name.lower())
            initials = "".join(w[0] for w in words if w)
            short = initials[:-1] + words[-1] if len(words) >= 2 else ""  # "Visual Studio Code" -> "vscode"
            if len(q) >= 2 and (initials == q or short == q):
                score = 0.8
            else:
                score = difflib.SequenceMatcher(None, q, n).ratio() * 0.9
        if score > best_score:
            best, best_score = (app_name, target), score
    return best if best_score >= 0.72 else None


def _exe_search(name, limit_s=2.5):
    q = _norm(name)
    if len(q) < 3:
        return None
    roots = [os.environ.get("PROGRAMFILES", r"C:\Program Files"), os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)"),
             os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs")]
    end = time.time() + limit_s
    best = None
    for r in roots:
        if not r or not os.path.isdir(r):
            continue
        for dp, dirs, files in os.walk(r):
            if time.time() > end:
                return best
            if dp.count(os.sep) - r.count(os.sep) >= 3:
                dirs[:] = []
            for f in files:
                if f.lower().endswith(".exe") and not re.search(r"unins|setup|update|crash|helper|install", f, re.I):
                    n = _norm(f[:-4])
                    if n == q or (len(q) >= 4 and n.startswith(q)):
                        return os.path.join(dp, f)
                    if best is None and len(q) >= 4 and q in _norm(os.path.basename(dp)) and n in q + "exe":
                        best = os.path.join(dp, f)
    return best


def find(name):
    """(label, target) for an app name, or None. Doesn't open anything."""
    k = _key(name)
    t = learned().get(k)
    if t:
        return name, t
    m = _best_match(name, _all_apps())
    if m:
        return m
    exe = _exe_search(name)
    if exe:
        return os.path.splitext(os.path.basename(exe))[0], exe
    return None


def launch(target):
    if target.startswith(("http://", "https://")):
        import webbrowser

        webbrowser.open(target)
        try:
            import actions

            actions.remember_opened(target)  # (so "close the tabs you opened" knows it)
        except Exception:  # noqa: BLE001
            pass
    else:
        try:
            import actions

            before = actions.top_windows()
        except Exception:  # noqa: BLE001
            before = None
        if target.startswith("shell:AppsFolder"):
            subprocess.Popen(["explorer.exe", target], creationflags=0x08000000)
        else:
            os.startfile(target)
        if before is not None:
            try:
                actions.track_new_windows(before, os.path.splitext(os.path.basename(target.rstrip("\\/")))[0])
            except Exception:  # noqa: BLE001
                pass


def open_app(name):
    """(True, message) if it opened, (False, None) if Tin doesn't know how yet."""
    hit = find(name)
    if not hit:
        return False, None
    label, target = hit
    try:
        launch(target)
    except Exception:  # noqa: BLE001
        return False, None
    if _key(name) not in learned():
        learn(name, target)
        if _norm(label) != _norm(name):
            return True, f"Opening {label} (I'll remember that's your \"{name}\")."
    return True, f"Opening {label}."


# ---------------- asking you ----------------
def ask_how(app, name):
    """A small card: 'I couldn't find X - how do I open it?' with Pick the app / a link or path / Search the web."""
    import tkinter as tk
    from tkinter import filedialog

    import winutil
    from theme import C, FONT, FONT_B, FONT_S

    k = winutil.dpi_scale()
    w = tk.Toplevel(app.root)
    w.title("Teach Tin")
    w.attributes("-topmost", True)
    w.configure(bg=C["bg"])
    w.resizable(False, False)
    box = tk.Frame(w, bg=C["bg"], padx=int(16 * k), pady=int(12 * k))
    box.pack()
    tk.Label(box, text=f"I couldn't find \"{name}\" on this PC.", bg=C["bg"], fg=C["text"], font=FONT_B).pack(anchor="w")
    tk.Label(box, text="Show me how to open it once and I'll remember:", bg=C["bg"], fg=C["muted"], font=FONT_S).pack(
        anchor="w", pady=(2, 8))
    entry = tk.Entry(box, bg=C["card2"], fg=C["text"], insertbackground=C["text"], relief="flat", font=FONT, width=46)
    entry.pack(fill="x", ipady=int(5 * k))
    entry.insert(0, "")
    tk.Label(box, text="Paste a website link, a file/app path, or type the app's real name.", bg=C["bg"],
             fg=C["muted"], font=FONT_S).pack(anchor="w", pady=(3, 8))
    row = tk.Frame(box, bg=C["bg"])
    row.pack(fill="x")

    def done(target, label=None):
        try:
            launch(target)
        except Exception:  # noqa: BLE001
            app.bubble.say("That didn't open - try another way.", 4)
            return
        learn(name, target)
        w.destroy()
        msg = f"Got it - from now on \"open {name}\" opens {label or target}."
        app.window.add("pip", msg)
        app.bubble.say(msg, 5)

    def use_text(_e=None):
        t = entry.get().strip().strip('"')
        if not t:
            return
        if re.match(r"^(https?://|www\.)|^[\w-]+\.(com|net|org|io|ai|app|eg|co)(/|$)", t, re.I):
            done(t if "://" in t else "https://" + t, t)
        elif os.path.exists(t):
            done(t, os.path.basename(t))
        else:
            hit = _best_match(t, _all_apps())  # they typed the app's proper name
            if hit:
                done(hit[1], hit[0])
            else:
                app.bubble.say(f"I couldn't find \"{t}\" either - try Pick the app…", 4)

    def pick():
        p = filedialog.askopenfilename(parent=w, title=f"Pick the app for \"{name}\"",
                                       initialdir=os.environ.get("PROGRAMFILES", "C:\\"),
                                       filetypes=[("Apps and shortcuts", "*.exe *.lnk *.url *.bat *.cmd"), ("All files", "*.*")])
        if p:
            done(os.path.normpath(p), os.path.basename(p))

    def web():
        import webbrowser

        webbrowser.open("https://www.google.com/search?q=" + re.sub(r"\s+", "+", name) + "+official+site")
        app.bubble.say("I opened a search. When you find it, paste its link (or the app's path) here.", 6)

    def btn(text, cmd, primary=False):
        b = tk.Label(row, text=text, bg=C["accent"] if primary else C["card2"], fg=C["ink"] if primary else C["text"],
                     font=FONT_B if primary else FONT, padx=int(10 * k), pady=int(5 * k), cursor="hand2")
        b.pack(side="left", padx=(0, 6))
        b.bind("<Button-1>", lambda e: cmd())
    btn("Use this", use_text, True)
    btn("Pick the app…", pick)
    btn("Search the web", web)
    btn("Skip", w.destroy)
    entry.bind("<Return>", use_text)
    w.bind("<Escape>", lambda e: w.destroy())
    w.update_idletasks()
    x, y = winutil.cursor_pos()
    w.geometry(f"+{max(0, x - w.winfo_reqwidth() // 2)}+{max(0, y - w.winfo_reqheight() - 30)}")
    w.lift()
    try:
        winutil.force_focus(w)
    except Exception:  # noqa: BLE001
        pass
    entry.focus_set()
