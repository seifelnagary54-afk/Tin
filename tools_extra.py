"""Built-in abilities that work reliably without clicking around the screen:
timers, notes, clipboard, music/volume keys, system info, switching windows and saving screenshots."""
import ctypes
import datetime
import os
import time

HOME = os.path.expanduser("~")
NOTES_PATH = os.path.join(HOME, "Documents", "Tin Notes.txt")
SHOTS_DIR = os.path.join(HOME, "Pictures", "Tin")
try:  # keep notes written when the app was still called Nix
    _old = os.path.join(HOME, "Documents", "Nix Notes.txt")
    if os.path.exists(_old) and not os.path.exists(NOTES_PATH):
        os.replace(_old, NOTES_PATH)
except OSError:
    pass

TOOLS = [
    {
        "name": "set_timer",
        "description": "Set a timer or reminder. Tin will speak and show a notification when it's due. "
                       "Use for 'remind me in 10 minutes to...', 'set a 5 minute timer'.",
        "input_schema": {"type": "object", "properties": {
            "minutes": {"type": "number", "description": "How many minutes from now (can be decimal, e.g. 0.5)"},
            "label": {"type": "string", "description": "What to remind about, short"}},
            "required": ["minutes"]},
    },
    {
        "name": "cancel_timers",
        "description": "Cancel all timers/reminders that haven't gone off yet.",
        "input_schema": {"type": "object", "properties": {}},
    },
    {
        "name": "save_note",
        "description": "Save a note for the user (to 'Tin Notes.txt' in Documents). Use for 'note this', 'remember that...'.",
        "input_schema": {"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]},
    },
    {
        "name": "read_notes",
        "description": "Read the user's saved Tin notes (newest last).",
        "input_schema": {"type": "object", "properties": {}},
    },
    {
        "name": "read_clipboard",
        "description": "Get the text currently copied to the clipboard.",
        "input_schema": {"type": "object", "properties": {}},
    },
    {
        "name": "copy_to_clipboard",
        "description": "Put text on the clipboard so the user can paste it (e.g. a rewritten email, a formula, a translation).",
        "input_schema": {"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]},
    },
    {
        "name": "media",
        "description": "Control music/video and volume: play_pause, next, previous, volume_up, volume_down, mute.",
        "input_schema": {"type": "object", "properties": {
            "action": {"type": "string", "enum": ["play_pause", "next", "previous", "volume_up", "volume_down", "mute"]},
            "times": {"type": "integer", "description": "Repeat count for volume up/down (each step is 2%). Default 5."}},
            "required": ["action"]},
    },
    {
        "name": "system_info",
        "description": "Current time, date, day, battery level/charging, and screen size.",
        "input_schema": {"type": "object", "properties": {}},
    },
    {
        "name": "list_windows",
        "description": "List the titles of open windows.",
        "input_schema": {"type": "object", "properties": {}},
    },
    {
        "name": "switch_window",
        "description": "Bring an open window to the front by (part of) its title, e.g. 'Excel', 'Chrome', 'report.docx'.",
        "input_schema": {"type": "object", "properties": {"title": {"type": "string"}}, "required": ["title"]},
    },
    {
        "name": "save_screenshot",
        "description": "Save a full-quality screenshot of the screen to Pictures\\Tin and say where it is.",
        "input_schema": {"type": "object", "properties": {}},
    },
]
TOOLS += [
    {
        "name": "remember",
        "description": "Remember a fact about the user for future chats (name, job, projects, preferred apps, "
                       "how they like answers). Use when they say 'remember...' or share something clearly useful later.",
        "input_schema": {"type": "object", "properties": {"fact": {"type": "string"}}, "required": ["fact"]},
    },
    {
        "name": "forget",
        "description": "Forget remembered facts that contain the given words.",
        "input_schema": {"type": "object", "properties": {"words": {"type": "string"}}, "required": ["words"]},
    },
    {
        "name": "save_routine",
        "description": "Save a routine: a named list of steps the user can run later by saying 'run my <name> routine' "
                       "(e.g. 'morning': open Outlook, open Excel, play music).",
        "input_schema": {"type": "object", "properties": {
            "name": {"type": "string"}, "steps": {"type": "string", "description": "What to do, in plain words"}},
            "required": ["name", "steps"]},
    },
    {
        "name": "run_routine",
        "description": "Get the steps of a saved routine so you can carry them out now.",
        "input_schema": {"type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"]},
    },
    {
        "name": "list_routines",
        "description": "List saved routines.",
        "input_schema": {"type": "object", "properties": {}},
    },
    {
        "name": "delete_routine",
        "description": "Delete a saved routine.",
        "input_schema": {"type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"]},
    },
    {
        "name": "find_files",
        "description": "Search the user's Desktop, Downloads, Documents, Pictures, Videos and Music for files. "
                       "Newest first. Use for 'find the invoice I downloaded yesterday', 'where is my CV'.",
        "input_schema": {"type": "object", "properties": {
            "name_contains": {"type": "string", "description": "part of the file name (optional)"},
            "extensions": {"type": "array", "items": {"type": "string"}, "description": "e.g. ['pdf','docx']"},
            "days": {"type": "number", "description": "only files changed in the last N days"},
            "folder": {"type": "string", "description": "limit to one: desktop, downloads, documents, pictures, "
                                                        "videos, music, or a full path"}}},
    },
    {
        "name": "open_path",
        "description": "Open a file or folder (full path) with its normal app.",
        "input_schema": {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]},
    },
    {
        "name": "rename_file",
        "description": "Rename a file or folder (full path) to a new name in the same place. Asks the user first.",
        "input_schema": {"type": "object", "properties": {"path": {"type": "string"}, "new_name": {"type": "string"}},
                         "required": ["path", "new_name"]},
    },
    {
        "name": "move_file",
        "description": "Move a file or folder (full path) into another folder (full path or desktop/downloads/"
                       "documents/...). Asks the user first.",
        "input_schema": {"type": "object", "properties": {"path": {"type": "string"}, "to_folder": {"type": "string"}},
                         "required": ["path", "to_folder"]},
    },
    {
        "name": "start_job",
        "description": "Start a BACKGROUND JOB for longer work that doesn't need the screen, so the user can keep "
                       "working (they get a card in the corner and a ping when it's done). Use it for: research -> "
                       "report/PDF ('find my competitors and make a PDF'), dashboard from a folder of files "
                       "('organize my receipts on the Desktop and make a spending dashboard'), app (build a small tool "
                       "as one web page: tracker, calculator, recorder...), document (write a plan/letter/summary as a "
                       "page + PDF), prompt (write a ready-to-paste prompt for another AI from the request + what's on "
                       "screen; it's copied). Several can run at once. Say one short line after starting it.",
        "input_schema": {"type": "object", "properties": {
            "kind": {"type": "string", "enum": ["research", "dashboard", "app", "document", "prompt"]},
            "title": {"type": "string", "description": "short name for the card, e.g. 'Competitor research'"},
            "task": {"type": "string", "description": "everything the job needs to know, in full sentences"},
            "folder": {"type": "string", "description": "dashboard: the folder, e.g. 'Desktop\\receipts'"},
            "pdf": {"type": "boolean", "description": "also make a PDF (default yes for research/document)"}},
            "required": ["kind", "title", "task"]},
    },
    {
        "name": "job_status",
        "description": "How the background jobs are going.",
        "input_schema": {"type": "object", "properties": {}},
    },
    {
        "name": "schedule_routine",
        "description": "Run a saved routine automatically at a time: when = 'daily 08:30', 'mon 09:00', "
                       "'weekdays 17:00' (Sun-Thu), 'fri,sat 10am'. Save the routine first with save_routine.",
        "input_schema": {"type": "object", "properties": {
            "name": {"type": "string"}, "when": {"type": "string"}}, "required": ["name", "when"]},
    },
    {
        "name": "unschedule_routine",
        "description": "Stop running a routine automatically.",
        "input_schema": {"type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"]},
    },
]
NAMES = {t["name"] for t in TOOLS}


# ---------- notes ----------
def save_note(text):
    os.makedirs(os.path.dirname(NOTES_PATH), exist_ok=True)
    stamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
    with open(NOTES_PATH, "a", encoding="utf-8") as f:
        f.write(f"[{stamp}] {text.strip()}\n")
    return f"Saved to {NOTES_PATH}."


def read_notes(limit=3000):
    if not os.path.exists(NOTES_PATH):
        return "No notes saved yet."
    with open(NOTES_PATH, encoding="utf-8") as f:
        data = f.read()
    return data[-limit:] or "No notes saved yet."


# ---------- media ----------
MEDIA_KEYS = {"play_pause": "playpause", "next": "nexttrack", "previous": "prevtrack",
              "volume_up": "volumeup", "volume_down": "volumedown", "mute": "volumemute"}


def media(action, times=None):
    import pyautogui

    key = MEDIA_KEYS.get(action)
    if not key:
        return f"Unknown media action {action}."
    n = 1
    if action in ("volume_up", "volume_down"):
        n = max(1, min(int(times or 5), 50))
    for _ in range(n):
        pyautogui.press(key)
        time.sleep(0.02)
    return "Done."


# ---------- system ----------
class _Power(ctypes.Structure):
    _fields_ = [("ACLineStatus", ctypes.c_ubyte), ("BatteryFlag", ctypes.c_ubyte),
                ("BatteryLifePercent", ctypes.c_ubyte), ("SystemStatusFlag", ctypes.c_ubyte),
                ("BatteryLifeTime", ctypes.c_ulong), ("BatteryFullLifeTime", ctypes.c_ulong)]


def system_info():
    now = datetime.datetime.now()
    parts = [now.strftime("Time %H:%M, %A %d %B %Y")]
    try:
        p = _Power()
        if ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(p)):
            if p.BatteryFlag == 128 or p.BatteryLifePercent == 255:
                parts.append("No battery (desktop PC)")
            else:
                plug = "charging" if p.ACLineStatus == 1 else "on battery"
                parts.append(f"Battery {p.BatteryLifePercent}% ({plug})")
    except Exception:
        pass
    try:
        import winutil

        w, h = winutil.screen_size()
        parts.append(f"Screen {w}x{h}")
    except Exception:
        pass
    return ". ".join(parts) + "."


# ---------- windows ----------
def _windows():
    import pygetwindow as gw

    return [w for w in gw.getAllWindows() if w.title.strip() and w.title not in ("Tin", "Tin tray")
            and w.width > 50 and w.height > 50]


def list_windows():
    titles = []
    for w in _windows():
        if w.title not in titles:
            titles.append(w.title)
    return "Open windows: " + "; ".join(titles[:40]) if titles else "No open windows found."


def switch_window(title):
    want = title.lower().strip()
    for w in _windows():
        if want and want in w.title.lower():
            try:
                if w.isMinimized:
                    w.restore()
                w.activate()
            except Exception:
                try:
                    import winutil

                    winutil.focus_window(w._hWnd)
                except Exception as e:  # noqa: BLE001
                    return f"Found '{w.title}' but couldn't bring it forward: {e}"
            return f"Switched to '{w.title}'."
    return f"No open window matches '{title}'. " + list_windows()


# ---------- screenshots ----------
def save_screenshot():
    from PIL import ImageGrab

    os.makedirs(SHOTS_DIR, exist_ok=True)
    path = os.path.join(SHOTS_DIR, datetime.datetime.now().strftime("screenshot-%Y%m%d-%H%M%S.png"))
    ImageGrab.grab().save(path)
    return f"Saved to {path}."


# ---------- memory and routines (small JSON files next to the settings) ----------
def _data_path(name):
    import config

    os.makedirs(config.APP_DIR, exist_ok=True)
    return os.path.join(config.APP_DIR, name)


def _load(name, default):
    import json

    try:
        with open(_data_path(name), encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def _store(name, data):
    import json

    tmp = _data_path(name) + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    os.replace(tmp, _data_path(name))


def memories():
    return _load("memory.json", [])


def remember(fact):
    m = memories()
    fact = fact.strip()
    if fact and fact not in m:
        m.append(fact)
        _store("memory.json", m[-80:])
    return "Remembered."


def forget(words):
    w = words.lower().strip()
    m = memories()
    keep = [f for f in m if w not in f.lower()]
    _store("memory.json", keep)
    return f"Forgot {len(m) - len(keep)} thing(s)."


def routines():
    return _load("routines.json", {})


def save_routine(name, steps):
    r = routines()
    r[name.strip().lower()] = steps.strip()
    _store("routines.json", r)
    return f"Saved the '{name}' routine. Say 'run my {name} routine' any time."


def get_routine(name):
    r = routines()
    key = name.strip().lower()
    if key not in r:
        for k in r:
            if key in k or k in key:
                key = k
                break
    if key not in r:
        return None, None
    return key, r[key]


# ---------- files ----------
FOLDERS = {k: os.path.join(HOME, v) for k, v in (("desktop", "Desktop"), ("downloads", "Downloads"),
                                                   ("documents", "Documents"), ("pictures", "Pictures"),
                                                   ("videos", "Videos"), ("music", "Music"))}


def _folder(name):
    if not name:
        return None
    return FOLDERS.get(name.strip().lower(), os.path.expanduser(name))


def find_files(name_contains="", extensions=None, days=None, folder=None, limit=25):
    roots = [_folder(folder)] if folder else list(FOLDERS.values())
    want = (name_contains or "").lower().strip()
    exts = {("." + e.lower().lstrip(".")) for e in (extensions or []) if e}
    cutoff = time.time() - float(days) * 86400 if days else None
    found, seen = [], 0
    for root in roots:
        if not root or not os.path.isdir(root):
            continue
        for dirpath, dirs, files in os.walk(root):
            dirs[:] = [d for d in dirs if not d.startswith((".", "$")) and d not in ("node_modules", "AppData")]
            if dirpath.count(os.sep) - root.count(os.sep) > 4:
                dirs[:] = []
            for f in files:
                seen += 1
                if seen > 60000:
                    break
                if want and want not in f.lower():
                    continue
                if exts and os.path.splitext(f)[1].lower() not in exts:
                    continue
                p = os.path.join(dirpath, f)
                try:
                    mt = os.path.getmtime(p)
                except OSError:
                    continue
                if cutoff and mt < cutoff:
                    continue
                found.append((mt, p))
    found.sort(reverse=True)
    if not found:
        return "No matching files found."
    lines = [f"{datetime.datetime.fromtimestamp(mt).strftime('%Y-%m-%d %H:%M')}  {p}" for mt, p in found[:limit]]
    return f"{len(found)} found (newest first):\n" + "\n".join(lines)


def run(name, inp, ui):
    """Run one of these tools. Returns the text result for the AI."""
    import actions

    if name == "set_timer":
        mins = max(0.05, min(float(inp.get("minutes", 1)), 24 * 60))
        label = (inp.get("label") or "Time's up").strip()
        ui.timer(mins * 60, label)
        due = (datetime.datetime.now() + datetime.timedelta(minutes=mins)).strftime("%H:%M")
        return f"Timer set for {mins:g} min (at {due}): {label}."
    if name == "cancel_timers":
        n = ui.cancel_timers()
        return f"Cancelled {n} timer(s)."
    if name == "save_note":
        return save_note(inp.get("text", ""))
    if name == "read_notes":
        return read_notes()
    if name == "read_clipboard":
        t = actions.get_clipboard_text()
        return ("Clipboard: " + t[:4000]) if t else "The clipboard has no text."
    if name == "copy_to_clipboard":
        actions.set_clipboard_text(inp.get("text", ""))
        return "Copied. The user can paste it with Ctrl+V."
    if name == "media":
        return media(inp.get("action", ""), inp.get("times"))
    if name == "system_info":
        return system_info()
    if name == "list_windows":
        return list_windows()
    if name == "switch_window":
        return switch_window(inp.get("title", ""))
    if name == "save_screenshot":
        return save_screenshot()
    if name == "remember":
        return remember(inp.get("fact", ""))
    if name == "forget":
        return forget(inp.get("words", ""))
    if name == "save_routine":
        return save_routine(inp.get("name", "routine"), inp.get("steps", ""))
    if name == "list_routines":
        r = routines()
        sch = _load("schedules.json", {})
        return ("Routines: " + "; ".join(f"{k}: {v}" + (f" [runs {sch[k]['when']}]" if k in sch else "")
                                         for k, v in r.items())) if r else "No routines saved yet."
    if name == "start_job":
        return ui.start_job(inp)
    if name == "job_status":
        return ui.job_status()
    if name == "schedule_routine":
        import jobs

        key, steps = get_routine(inp.get("name", ""))
        if not steps:
            return "Save the routine first (save_routine), then schedule it."
        when = str(inp.get("when", "")).strip()
        if not jobs.parse_when(when):
            return "I couldn't read that time. Say e.g. 'daily 08:30' or 'mon 09:00'."
        sch = _load("schedules.json", {})
        sch[key] = {"when": when, "last": ""}
        _store("schedules.json", sch)
        return f"'{key}' will run {when} while Tin is running."
    if name == "unschedule_routine":
        key, _ = get_routine(inp.get("name", ""))
        sch = _load("schedules.json", {})
        if not key or key not in sch:
            return "That routine isn't scheduled."
        sch.pop(key, None)
        _store("schedules.json", sch)
        return f"'{key}' won't run automatically any more."
    if name == "run_routine":
        key, steps = get_routine(inp.get("name", ""))
        if not steps:
            return "No routine with that name. " + (", ".join(routines()) or "None saved yet.")
        return f"Routine '{key}'. Do these steps now, one by one: {steps}"
    if name == "delete_routine":
        key, _ = get_routine(inp.get("name", ""))
        if not key:
            return "No routine with that name."
        r = routines()
        r.pop(key, None)
        _store("routines.json", r)
        return f"Deleted '{key}'."
    if name == "find_files":
        return find_files(inp.get("name_contains", ""), inp.get("extensions"), inp.get("days"), inp.get("folder"))
    if name == "open_path":
        p = os.path.expanduser(inp.get("path", ""))
        if not os.path.exists(p):
            return "That path doesn't exist."
        os.startfile(p)
        return "Opened."
    if name in ("rename_file", "move_file"):
        import shutil

        p = os.path.expanduser(inp.get("path", ""))
        if not os.path.exists(p):
            return "That path doesn't exist."
        if name == "rename_file":
            new = inp.get("new_name", "").strip()
            if not new or any(c in new for c in '\\/:*?"<>|'):
                return "That isn't a valid file name."
            dest = os.path.join(os.path.dirname(p), new)
            desc = f"Rename '{os.path.basename(p)}' to '{new}'"
        else:
            folder = _folder(inp.get("to_folder", ""))
            if not folder or not os.path.isdir(folder):
                return "That folder doesn't exist."
            dest = os.path.join(folder, os.path.basename(p))
            desc = f"Move '{os.path.basename(p)}' to {folder}"
        if os.path.exists(dest):
            return "Something with that name is already there - nothing changed."
        if not ui.confirm(desc):
            return "The user said no. Nothing changed."
        shutil.move(p, dest)
        return f"Done: {dest}"
    return f"Unknown tool {name}."
