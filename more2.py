"""More voice helpers - each runs only when you ask:

 123 calculator      "15% of 2,400", "350 times 12", "square root of 81", "2400 / 3 + 15"
 129 dark mode       "dark mode on" / "light mode"
 130 close all but   "close everything except Chrome" (asks first; apps still ask to save your work)
 135 last download   "open my last download"
 136 duplicates      "find duplicates in Downloads" -> extra copies go to the Recycle Bin (asks first)
 138 speed test      "speed test" (about 10 s)
 139 startup apps    "startup apps" -> pick which apps start with Windows
 141 sound output    "switch sound to headphones / speakers", "connect my headphones"
 142 brightness      "brighter", "dimmer", "brightness 40"
 143 simple mode     "explain like I'm 10" on/off
 144 video summary   "summarise this video" (the YouTube video open in your browser)
"""
import ast
import ctypes
import hashlib
import math
import operator
import os
import re
import subprocess
import threading
import time

NO_WINDOW = 0x08000000


def _ps(cmd, timeout=15):
    return subprocess.run(["powershell", "-NoProfile", "-Command", cmd], capture_output=True, text=True,
                          timeout=timeout, creationflags=NO_WINDOW, encoding="utf-8", errors="ignore").stdout


# ======================================================= 123 calculator
_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
        ast.Pow: operator.pow, ast.Mod: operator.mod, ast.USub: operator.neg, ast.UAdd: operator.pos}
_FUNCS = {"sqrt": math.sqrt, "sin": lambda x: math.sin(math.radians(x)), "cos": lambda x: math.cos(math.radians(x)),
          "tan": lambda x: math.tan(math.radians(x)), "log": math.log10, "ln": math.log, "abs": abs, "round": round}


def _eval(node):
    if isinstance(node, ast.Expression):
        return _eval(node.body)
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return node.value
    if isinstance(node, ast.BinOp) and type(node.op) in _OPS:
        a, b = _eval(node.left), _eval(node.right)
        if isinstance(node.op, ast.Pow) and abs(b) > 100:
            raise ValueError("too big")
        return _OPS[type(node.op)](a, b)
    if isinstance(node, ast.UnaryOp) and type(node.op) in _OPS:
        return _OPS[type(node.op)](_eval(node.operand))
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in _FUNCS and len(node.args) == 1:
        return _FUNCS[node.func.id](_eval(node.args[0]))
    if isinstance(node, ast.Name) and node.id in ("pi", "e"):
        return math.pi if node.id == "pi" else math.e
    raise ValueError("not maths")


_WORDS = [(r"\bwhat(?:'s| is)\b|\bhow much is\b|\bcalculate\b|\bequals?\b|\?|كام|احسب", " "),
          (r"(\d)\s*,\s*(\d{3})", r"\1\2"), (r"(\d),(\d{3})", r"\1\2"),
          (r"\bsquare root of\b|\broot of\b|جذر", " sqrt "), (r"\b(\d+(?:\.\d+)?)\s*squared\b", r"(\1)**2"),
          (r"\b(\d+(?:\.\d+)?)\s*cubed\b", r"(\1)**3"), (r"\bto the power of\b|\^", "**"),
          (r"(\d+(?:\.\d+)?)\s*%\s*of\s*", r"\1/100*"), (r"\b(\d+(?:\.\d+)?)\s*percent of\s*", r"\1/100*"),
          (r"\bplus\b|زائد|\+", "+"), (r"\bminus\b|ناقص", "-"), (r"\btimes\b|\bmultiplied by\b|(?<=\d)\s*x\s*(?=\d)|\bx\b|×|في", "*"),
          (r"\bdivided by\b|\bover\b|÷|على", "/"), (r"\bmod(?:ulo)?\b", "%"),
          (r"\bk\b", "*1000"), (r"\bthousand\b", "*1000"), (r"\bmillion\b", "*1000000"), (r"\bpi\b", "pi")]


def calc(text):
    """The answer to a maths question, as text - or None if it isn't one."""
    t = (text or "").strip().lower()
    if not re.search(r"\d", t) or len(t) > 120:
        return None
    if not re.search(r"[+\-*/×÷%^]|\d\s*x\s*\d|\b(plus|minus|times|multiplied|divided|over|percent|squared|cubed|"
                     r"root|power|sqrt|mod)\b|زائد|ناقص|على|جذر", t):
        return None
    for a, b in _WORDS:
        t = re.sub(a, b, t)
    t = re.sub(r"\b(sqrt|sin|cos|tan|log|ln|abs)\s+(\d+(?:\.\d+)?)", r"\1(\2)", t)
    t = re.sub(r"[^\d+\-*/().%a-z\s]", " ", t).strip()
    if re.search(r"[a-z]", re.sub(r"\b(sqrt|sin|cos|tan|log|ln|abs|round|pi)\b", "", t)):
        return None  # other words left over: not plain maths
    try:
        v = _eval(ast.parse(t, mode="eval"))
    except Exception:  # noqa: BLE001
        return None
    if isinstance(v, float):
        if v.is_integer() and abs(v) < 1e15:
            v = int(v)
        else:
            v = round(v, 6)
    return f"{v:,}" if isinstance(v, int) else f"{v:,.6g}" if abs(v) >= 1e6 else f"{v:,}".rstrip("0").rstrip(".")


# ======================================================= 129 dark mode
def set_dark(on):
    import winreg

    k = winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize", 0,
                       winreg.KEY_SET_VALUE)
    for name in ("AppsUseLightTheme", "SystemUsesLightTheme"):
        winreg.SetValueEx(k, name, 0, winreg.REG_DWORD, 0 if on else 1)
    winreg.CloseKey(k)
    res = ctypes.c_ulong()  # tell open apps
    ctypes.windll.user32.SendMessageTimeoutW(0xFFFF, 0x001A, 0, "ImmersiveColorSet", 2, 3000, ctypes.byref(res))


# ======================================================= 130 close all but
def _windows():
    """[(hwnd, title, exe)] of normal app windows on the taskbar (not Tin, not Explorer's desktop/taskbar)."""
    from ctypes import wintypes

    u, k = ctypes.windll.user32, ctypes.windll.kernel32
    me = os.getpid()
    out = []
    proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def each(h, _l):
        if not u.IsWindowVisible(h) or u.GetWindow(h, 4):  # visible, no owner
            return True
        if u.GetWindowLongW(h, -20) & 0x80:  # WS_EX_TOOLWINDOW
            return True
        n = u.GetWindowTextLengthW(h)
        if not n:
            return True
        tb = ctypes.create_unicode_buffer(n + 1)
        u.GetWindowTextW(h, tb, n + 1)
        pid = wintypes.DWORD()
        u.GetWindowThreadProcessId(h, ctypes.byref(pid))
        if pid.value == me:
            return True
        exe = ""
        hp = k.OpenProcess(0x1000, False, pid.value)
        if hp:
            buf = ctypes.create_unicode_buffer(520)
            sz = wintypes.DWORD(520)
            if k.QueryFullProcessImageNameW(hp, 0, buf, ctypes.byref(sz)):
                exe = os.path.basename(buf.value).lower()
            k.CloseHandle(hp)
        if exe in ("textinputhost.exe", "shellexperiencehost.exe", "searchhost.exe", "applicationframehost.exe") \
                and not tb.value.strip():
            return True
        if tb.value in ("Program Manager",):
            return True
        out.append((h, tb.value, exe))
        return True
    u.EnumWindows(proc(each), 0)
    return out


def close_all_but(app, keep_words):
    from learn import SuggestCard

    keep = [w.strip().lower() for w in re.split(r",| and |&", keep_words) if w.strip()]
    wins = _windows()
    close = [(h, t, e) for h, t, e in wins if not any(k in t.lower() or k in e for k in keep)]
    if not close:
        app.bubble.say("Nothing else is open.", 3)
        return
    names = sorted({(t.split(" - ")[-1] or t)[:24] for _h, t, _e in close})

    def go():
        for h, _t, _e in close:
            ctypes.windll.user32.PostMessageW(h, 0x0010, 0, 0)  # WM_CLOSE: like clicking X (apps ask to save)
        app.bubble.say(f"Closing {len(close)} windows. Apps with unsaved work will ask you first.", 4)
    SuggestCard(app, f"Close {len(close)} windows ({', '.join(names[:6])}{'…' if len(names) > 6 else ''}) and keep "
                     f"{keep_words}?", [("Close them", go, True), ("Cancel", None, False)], seconds=30)


# ======================================================= 135 last download
def downloads_dir():
    home = os.path.expanduser("~")
    for p in (os.path.join(home, "Downloads"), os.path.join(home, "OneDrive", "Downloads")):
        if os.path.isdir(p):
            return p
    return home


def last_download():
    d = downloads_dir()
    files = [os.path.join(d, f) for f in os.listdir(d)]
    files = [p for p in files if os.path.isfile(p) and not p.lower().endswith((".crdownload", ".part", ".tmp", ".ini"))]
    return max(files, key=os.path.getmtime) if files else None


# ======================================================= 136 duplicates
def find_duplicates(folder, limit_s=20):
    """[[paths of identical files, oldest first], ...] (same size, then same content)."""
    by_size = {}
    end = time.time() + limit_s
    for dp, dirs, files in os.walk(folder):
        dirs[:] = [x for x in dirs if not x.startswith(".")]
        for f in files:
            p = os.path.join(dp, f)
            try:
                sz = os.path.getsize(p)
            except OSError:
                continue
            if sz > 1024:
                by_size.setdefault(sz, []).append(p)
        if time.time() > end:
            break
    groups = []
    for sz, paths in by_size.items():
        if len(paths) < 2:
            continue
        by_hash = {}
        for p in paths:
            try:
                h = hashlib.md5()
                with open(p, "rb") as fh:
                    for chunk in iter(lambda: fh.read(1 << 20), b""):
                        h.update(chunk)
                by_hash.setdefault(h.hexdigest(), []).append(p)
            except OSError:
                continue
        for same in by_hash.values():
            if len(same) > 1:
                groups.append(sorted(same, key=os.path.getmtime))
        if time.time() > end + 20:
            break
    return groups


def recycle(paths):
    """Send files to the Recycle Bin (you can restore them)."""
    from ctypes import wintypes

    class SHFILEOPSTRUCTW(ctypes.Structure):
        _fields_ = [("hwnd", wintypes.HWND), ("wFunc", wintypes.UINT), ("pFrom", wintypes.LPCWSTR),
                    ("pTo", wintypes.LPCWSTR), ("fFlags", ctypes.c_ushort), ("fAnyOperationsAborted", wintypes.BOOL),
                    ("hNameMappings", ctypes.c_void_p), ("lpszProgressTitle", wintypes.LPCWSTR)]
    op = SHFILEOPSTRUCTW()
    op.wFunc = 3  # FO_DELETE
    op.pFrom = "\0".join(paths) + "\0\0"
    op.fFlags = 0x0040 | 0x0010 | 0x0004 | 0x0400  # ALLOWUNDO | NOCONFIRMATION | SILENT | NOERRORUI
    return ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op)) == 0


def duplicates_cmd(app):
    from learn import SuggestCard

    folder = downloads_dir()
    app.island.set_detail("Looking for duplicates")

    def work():
        groups = find_duplicates(folder)
        extra = [p for g in groups for p in g[1:]]
        size = sum(os.path.getsize(p) for p in extra if os.path.exists(p)) / 1e6

        def ui():
            app.island.set_state("idle")
            if not extra:
                app.bubble.say("No duplicate files in Downloads.", 4)
                return
            sample = ", ".join(os.path.basename(g[1]) for g in groups[:3])

            def go():
                ok = recycle(extra)
                app.bubble.say(f"Moved {len(extra)} extra copies to the Recycle Bin ({size:.0f} MB freed)." if ok
                               else "Windows wouldn't move some of them.", 5)
            SuggestCard(app, f"Found {len(extra)} extra copies ({size:.0f} MB) in Downloads - e.g. {sample}.\n"
                             "Move the extra copies to the Recycle Bin? (The oldest copy of each stays; you can "
                             "restore them from the Recycle Bin.)",
                        [("Move to Recycle Bin", go, True), ("Show me", lambda: os.startfile(folder), False),
                         ("Cancel", None, False)], seconds=60)
        app.q.put(("call", ui))
    app.island.set_state("thinking")
    threading.Thread(target=work, daemon=True).start()


# ======================================================= 138 speed test
def speed_test():
    import httpx

    t0 = time.time()
    with httpx.Client(timeout=20) as c:
        pings = []
        for _ in range(3):
            a = time.time()
            c.get("https://speed.cloudflare.com/__down?bytes=0")
            pings.append((time.time() - a) * 1000)
        size = 15_000_000
        a = time.time()
        got = 0
        with c.stream("GET", f"https://speed.cloudflare.com/__down?bytes={size}") as r:
            for chunk in r.iter_bytes():
                got += len(chunk)
                if time.time() - a > 12:
                    break
        down = got * 8 / (time.time() - a) / 1e6
        data = b"0" * 4_000_000
        a = time.time()
        c.post("https://speed.cloudflare.com/__up", content=data)
        up = len(data) * 8 / (time.time() - a) / 1e6
    ping = sorted(pings)[1]
    verdict = "great" if down > 50 else "good" if down > 15 else "OK" if down > 5 else "slow"
    return f"Internet: {down:.0f} Mbps down, {up:.0f} Mbps up, {ping:.0f} ms ping - {verdict}."


# ======================================================= 139 startup apps
def startup_items():
    """[(name, kind, detail, enabled)] for apps that start with Windows (your user)."""
    import winreg

    items = []
    approved = {}
    for kind, sub in (("run", r"Run"), ("folder", r"StartupFolder")):
        try:
            k = winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                               r"Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\\" + sub)
            i = 0
            while True:
                try:
                    n, v, _t = winreg.EnumValue(k, i)
                except OSError:
                    break
                approved[(kind, n)] = not (isinstance(v, bytes) and v[:1] in (b"\x03", b"\x01"))
                i += 1
        except OSError:
            pass
    try:
        k = winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run")
        i = 0
        while True:
            try:
                n, v, _t = winreg.EnumValue(k, i)
            except OSError:
                break
            items.append((n, "run", str(v), approved.get(("run", n), True)))
            i += 1
    except OSError:
        pass
    folder = os.path.join(os.environ.get("APPDATA", ""), r"Microsoft\Windows\Start Menu\Programs\Startup")
    if os.path.isdir(folder):
        for f in os.listdir(folder):
            if f.lower() != "desktop.ini":
                items.append((f, "folder", os.path.join(folder, f), approved.get(("folder", f), True)))
    return items


def set_startup(name, kind, enabled):
    """Turn a startup app on/off the same way Task Manager does (nothing is deleted)."""
    import winreg

    sub = "Run" if kind == "run" else "StartupFolder"
    k = winreg.CreateKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\\"
                         + sub)
    winreg.SetValueEx(k, name, 0, winreg.REG_BINARY, (b"\x02" if enabled else b"\x03") + b"\x00" * 11)
    winreg.CloseKey(k)


def startup_window(app):
    import tkinter as tk

    import winutil
    from theme import C, FONT, FONT_B, FONT_S

    items = startup_items()
    k = winutil.dpi_scale()
    w = tk.Toplevel(app.root)
    w.title("Apps that start with Windows")
    w.attributes("-topmost", True)
    w.configure(bg=C["bg"])
    box = tk.Frame(w, bg=C["bg"], padx=int(18 * k), pady=int(14 * k))
    box.pack(fill="both")
    tk.Label(box, text="Apps that start with Windows", bg=C["bg"], fg=C["text"], font=("Segoe UI Semibold", 13)).pack(
        anchor="w")
    tk.Label(box, text="Untick the ones you don't need at startup - Windows starts faster. Nothing is uninstalled.",
             bg=C["bg"], fg=C["muted"], font=FONT_S, wraplength=int(380 * k), justify="left").pack(anchor="w",
                                                                                                 pady=(2, 10))
    if not items:
        tk.Label(box, text="No startup apps for your user.", bg=C["bg"], fg=C["text"], font=FONT).pack(anchor="w")
    for name, kind, detail, on in items:
        var = tk.BooleanVar(value=on)
        label = os.path.splitext(name)[0] if kind == "folder" else name

        def changed(n=name, kd=kind, v=var):
            try:
                set_startup(n, kd, v.get())
            except Exception:  # noqa: BLE001
                app.bubble.say("Windows didn't let me change that one.", 3)
        cb = tk.Checkbutton(box, text=label, variable=var, command=changed, bg=C["bg"], fg=C["text"],
                            selectcolor=C["card2"], activebackground=C["bg"], activeforeground=C["text"], font=FONT,
                            anchor="w")
        cb.pack(fill="x", anchor="w")
    b = tk.Label(box, text="Done", bg=C["accent"], fg=C["ink"], font=FONT_B, padx=14, pady=5, cursor="hand2")
    b.pack(anchor="e", pady=(10, 0))
    b.bind("<Button-1>", lambda e: w.destroy())
    w.bind("<Escape>", lambda e: w.destroy())


# ======================================================= 141 sound output (headphones / speakers)
def _audio_devices():
    """[(id, name)] of the playback devices, and the switcher (Windows' own default-device setter)."""
    import comtypes
    from comtypes import GUID, HRESULT, COMMETHOD, IUnknown
    from ctypes import POINTER, c_uint, c_void_p, c_wchar_p
    from ctypes.wintypes import DWORD, LPCWSTR

    class PROPERTYKEY(ctypes.Structure):
        _fields_ = [("fmtid", GUID), ("pid", DWORD)]

    class PROPVARIANT(ctypes.Structure):
        _fields_ = [("vt", ctypes.c_ushort), ("r1", ctypes.c_ushort), ("r2", ctypes.c_ushort), ("r3", ctypes.c_ushort),
                    ("val", c_void_p), ("pad", c_void_p)]

    class IPropertyStore(IUnknown):
        _iid_ = GUID("{886d8eeb-8cf2-4446-8d02-cdba1dbdcf99}")
        _methods_ = [COMMETHOD([], HRESULT, "GetCount", (["out"], POINTER(DWORD))),
                     COMMETHOD([], HRESULT, "GetAt", (["in"], DWORD), (["out"], POINTER(PROPERTYKEY))),
                     COMMETHOD([], HRESULT, "GetValue", (["in"], POINTER(PROPERTYKEY)), (["out"], POINTER(PROPVARIANT)))]

    class IMMDevice(IUnknown):
        _iid_ = GUID("{D666063F-1587-4E43-81F1-B948E807363F}")
        _methods_ = [COMMETHOD([], HRESULT, "Activate", (["in"], POINTER(GUID)), (["in"], DWORD), (["in"], c_void_p),
                               (["out"], POINTER(c_void_p))),
                     COMMETHOD([], HRESULT, "OpenPropertyStore", (["in"], DWORD), (["out"], POINTER(POINTER(IPropertyStore)))),
                     COMMETHOD([], HRESULT, "GetId", (["out"], POINTER(c_wchar_p))),
                     COMMETHOD([], HRESULT, "GetState", (["out"], POINTER(DWORD)))]

    class IMMDeviceCollection(IUnknown):
        _iid_ = GUID("{0BD7A1BE-7A1A-44DB-8397-CC5392387B5E}")
        _methods_ = [COMMETHOD([], HRESULT, "GetCount", (["out"], POINTER(c_uint))),
                     COMMETHOD([], HRESULT, "Item", (["in"], c_uint), (["out"], POINTER(POINTER(IMMDevice))))]

    class IMMDeviceEnumerator(IUnknown):
        _iid_ = GUID("{A95664D2-9614-4F35-A746-DE8DB63617E6}")
        _methods_ = [COMMETHOD([], HRESULT, "EnumAudioEndpoints", (["in"], DWORD), (["in"], DWORD),
                               (["out"], POINTER(POINTER(IMMDeviceCollection))))]

    class IPolicyConfig(IUnknown):  # Windows' own (undocumented, stable since Windows 7) default-device setter
        _iid_ = GUID("{f8679f50-850a-41cf-9c72-430f290290c8}")
        _methods_ = [COMMETHOD([], HRESULT, "GetMixFormat"), COMMETHOD([], HRESULT, "GetDeviceFormat"),
                     COMMETHOD([], HRESULT, "ResetDeviceFormat"), COMMETHOD([], HRESULT, "SetDeviceFormat"),
                     COMMETHOD([], HRESULT, "GetProcessingPeriod"), COMMETHOD([], HRESULT, "SetProcessingPeriod"),
                     COMMETHOD([], HRESULT, "GetShareMode"), COMMETHOD([], HRESULT, "SetShareMode"),
                     COMMETHOD([], HRESULT, "GetPropertyValue"), COMMETHOD([], HRESULT, "SetPropertyValue"),
                     COMMETHOD([], HRESULT, "SetDefaultEndpoint", (["in"], LPCWSTR), (["in"], DWORD)),
                     COMMETHOD([], HRESULT, "SetEndpointVisibility")]

    comtypes.CoInitialize()
    en = comtypes.CoCreateInstance(GUID("{BCDE0395-E52F-467C-8E3D-C4579291692E}"), IMMDeviceEnumerator,
                                   comtypes.CLSCTX_ALL)
    col = en.EnumAudioEndpoints(0, 1)  # eRender, DEVICE_STATE_ACTIVE
    key = PROPERTYKEY(GUID("{a45c254e-df1c-4efd-8020-67d146a850e0}"), 14)  # PKEY_Device_FriendlyName
    out = []
    for i in range(col.GetCount()):
        dev = col.Item(i)
        store = dev.OpenPropertyStore(0)
        pv = store.GetValue(ctypes.byref(key))
        name = ctypes.wstring_at(pv.val) if pv.val else "?"
        out.append((dev.GetId(), name))
    pol = comtypes.CoCreateInstance(GUID("{870af99c-171d-4f9e-af0d-e63df40c2bc9}"), IPolicyConfig, comtypes.CLSCTX_ALL)
    return out, pol


def switch_output(word):
    """Make the playback device whose name matches 'word' (headphones, speakers, a brand...) the default."""
    devices, pol = _audio_devices()
    w = word.lower()
    alias = {"headphones": ("headphone", "headset", "earbud", "buds", "airpods", "bluetooth", "hands-free"),
             "headset": ("headset", "headphone", "hands-free"), "speakers": ("speaker",), "speaker": ("speaker",),
             "tv": ("hdmi", "tv", "display"), "monitor": ("hdmi", "display", "monitor")}
    wants = alias.get(w, (w,))
    hit = next(((i, n) for i, n in devices if any(x in n.lower() for x in wants)), None)
    if not hit:
        return None, [n for _i, n in devices]
    for role in (0, 1, 2):  # console, multimedia, communications
        pol.SetDefaultEndpoint(hit[0], role)
    return hit[1], [n for _i, n in devices]


# ======================================================= 142 brightness
def brightness(change=None, level=None):
    cur = _ps("(Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightness -EA 0 | Select -First 1)."
              "CurrentBrightness").strip()
    if not cur.isdigit():
        raise RuntimeError("This screen's brightness can't be changed from Windows (an external monitor?).")
    new = level if level is not None else max(0, min(100, int(cur) + (change or 0)))
    _ps(f"(Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightnessMethods | Select -First 1) | "
        f"Invoke-CimMethod -MethodName WmiSetBrightness -Arguments @{{Timeout=1; Brightness={int(new)}}}")
    return int(new)


# ======================================================= 144 video summary
def browser_url():
    """The address of the page open in Chrome/Edge (in front), read from the address bar."""
    import screenfind

    def work(u, UIA):
        hwnd = ctypes.windll.user32.GetForegroundWindow()
        root = u.ElementFromHandle(hwnd)
        cond = u.CreatePropertyCondition(30003, 50004)  # Edit controls
        arr = root.FindAll(UIA.TreeScope_Descendants, cond)
        for i in range(min(arr.Length, 6)):
            e = arr.GetElement(i)
            try:
                vp = e.GetCurrentPattern(10002).QueryInterface(UIA.IUIAutomationValuePattern)
                v = vp.CurrentValue or ""
            except Exception:  # noqa: BLE001
                continue
            if re.search(r"(youtube\.com/watch|youtu\.be/|youtube\.com/shorts)", v):
                return v if v.startswith("http") else "https://" + v
        return None
    return screenfind._run(work, 3.0)


def summarise_video(settings, url):
    import httpx

    key = settings.key_for("gemini")
    if not key:
        raise RuntimeError("This needs a Gemini key (Settings).")
    body = {"contents": [{"parts": [{"file_data": {"file_uri": url}},
                                    {"text": "Summarise this video for me: one line on what it is, then the 5 key "
                                             "points as short bullets, then any useful takeaway. Keep it short."}]}],
            "generationConfig": {"maxOutputTokens": 1200}}
    last = ""
    for m in [m for m in dict.fromkeys([settings.model_for("gemini"), "gemini-3.8-flash", "gemini-3.5-flash",
                                        "gemini-2.5-flash"]) if m][:3]:
        r = httpx.post(f"https://generativelanguage.googleapis.com/v1beta/models/{m}:generateContent",
                       headers={"x-goog-api-key": key}, json=body, timeout=httpx.Timeout(120, connect=10))
        if r.status_code == 200:
            ps = (((r.json().get("candidates") or [{}])[0].get("content") or {}).get("parts") or [])
            out = "".join(p.get("text", "") for p in ps if not p.get("thought")).strip()
            if out:
                return out
        last = str(r.status_code)
    raise RuntimeError(f"Gemini couldn't watch it right now ({last}).")


# ======================================================= the commands
def command(app, text):
    """Handle one of the helpers above. True = done (no AI needed)."""
    low = re.sub(r"^\W*(?:hey\s+)?tin[,\s]+", "", (text or "").lower()).strip(" .!?")

    ans = calc(low)
    if ans is not None:
        app.window.add("pip", f"{text.strip()} = {ans}")
        app.bubble.say(f"= {ans}", 6)
        try:
            import actions

            actions.set_clipboard_text(ans.replace(",", ""))
        except Exception:  # noqa: BLE001
            pass
        return True

    m = re.fullmatch(r"(?:turn |switch )?(dark|light) (?:mode|theme)(?: on)?|(dark|light) mode off|الوضع (الداكن|الفاتح)", low)
    if m:
        dark = (m.group(1) == "dark") if m.group(1) else (m.group(2) == "light") if m.group(2) else m.group(3) == "الداكن"
        set_dark(dark)
        app.bubble.say("Dark mode on." if dark else "Light mode on.", 3)
        return True

    m = re.fullmatch(r"close (?:everything|all(?: windows| apps)?|all the (?:windows|apps)) (?:except|but|apart from) (.+)", low)
    if m:
        close_all_but(app, m.group(1))
        return True

    if re.fullmatch(r"open (?:my |the )?(?:last|latest|newest|most recent) download(?:ed file)?|افتح (?:آخر|اخر) (?:حاجة|ملف) نزل", low):
        p = last_download()
        if p:
            os.startfile(p)
            app.bubble.say(f"Opening {os.path.basename(p)}.", 3)
        else:
            app.bubble.say("Your Downloads folder is empty.", 3)
        return True

    if re.fullmatch(r"(?:find|show|clean|remove) (?:the )?duplicates?(?: files)?(?: in (?:my )?downloads)?|duplicate files", low):
        duplicates_cmd(app)
        return True

    if re.fullmatch(r"(?:run a |do a |internet |wifi |wi-fi )?speed ?test|how fast is my (?:internet|wifi|wi-fi)|"
                    r"test (?:my )?(?:internet|wifi|wi-fi) speed", low):
        app.island.set_state("thinking")
        app.island.set_detail("Testing your internet")

        def work():
            try:
                msg = speed_test()
            except Exception as e:  # noqa: BLE001
                msg = f"The speed test didn't work: {e}"
            app.q.put(("say", msg, True))
            app.q.put(("state", "idle"))
        threading.Thread(target=work, daemon=True).start()
        return True

    if re.fullmatch(r"(?:show |manage |edit )?(?:my )?startup (?:apps|programs)|apps that start with windows|"
                    r"what starts with windows", low):
        startup_window(app)
        return True

    m = re.fullmatch(r"(?:switch|change|move|play)(?: the)? (?:sound|audio|output)(?: output)? to (?:my |the )?(.+)|"
                     r"(?:use|connect)(?: to)? (?:my |the )?(headphones|headset|speakers|speaker|earbuds|airpods)", low)
    if m:
        word = (m.group(1) or m.group(2)).strip()

        def work():
            try:
                name, all_names = switch_output(word)
            except Exception:  # noqa: BLE001
                name, all_names = None, None
            if name:
                app.q.put(("call", lambda: app.bubble.say(f"Sound now plays on {name}.", 3)))
            else:
                hint = (" I can see: " + ", ".join(all_names[:4]) + ".") if all_names else ""
                app.q.put(("call", lambda: (app.bubble.say(f"I couldn't find \"{word}\" - is it connected (Bluetooth "
                                                           f"on)?{hint}", 7),
                                            subprocess.Popen(["explorer.exe", "ms-settings:bluetooth"]))))
        threading.Thread(target=work, daemon=True).start()
        return True

    m = re.fullmatch(r"(?:make (?:the )?screen |screen )?(brighter|dimmer|darker)|(?:turn )?brightness (up|down)|"
                     r"(?:set )?brightness (?:to )?(\d{1,3})(?: ?%| percent)?|(?:زود|قلل) الإضاءة", low)
    if m:
        up = m.group(1) == "brighter" or m.group(2) == "up" or low.startswith("زود")
        level = int(m.group(3)) if m.group(3) else None

        def work():
            try:
                v = brightness(change=(20 if up else -20), level=level)
                app.q.put(("call", lambda: app.bubble.say(f"Brightness {v}%.", 2)))
            except Exception as e:  # noqa: BLE001
                msg = str(e)
                app.q.put(("call", lambda: app.bubble.say(msg, 5)))
        threading.Thread(target=work, daemon=True).start()
        return True
    if re.fullmatch(r"night ?light(?: on| off)?|(?:turn (?:on|off) )?night ?light", low):
        subprocess.Popen(["explorer.exe", "ms-settings:nightlight"])
        app.bubble.say("Here's Night light - flip the switch.", 3)
        return True

    m = re.fullmatch(r"(?:explain (?:it |things )?like i'?m (?:10|ten|a kid|five|5)|simple mode|kid mode)(?: (on|off))?|"
                     r"(?:stop explaining like i'?m (?:10|ten|a kid)|simple mode off|normal mode)", low)
    if m:
        on = not (m.group(1) == "off" or low.startswith("stop") or low in ("simple mode off", "normal mode"))
        app.settings["simple_mode"] = on
        app.settings.save()
        app.bubble.say("Simple mode on - I'll explain everything like you're 10." if on else "Normal explanations again.", 4)
        return True

    if re.fullmatch(r"(?:summari[sz]e|sum up|tl;?dr|what'?s|explain)(?: this| the)? (?:youtube )?video(?: about)?|"
                    r"لخص(?:لي)? الفيديو(?: ده)?", low):
        app.island.set_state("thinking")
        app.island.set_detail("Watching the video")

        def work():
            try:
                url = browser_url()
                if not url:
                    raise RuntimeError("open the YouTube video in Chrome or Edge first (and click on the page)")
                out = summarise_video(app.settings, url)
                app.q.put(("say", out, True))
            except Exception as e:  # noqa: BLE001
                app.q.put(("say", f"I couldn't summarise it: {e}", True))
            app.q.put(("state", "idle"))
        threading.Thread(target=work, daemon=True).start()
        return True
    return False
