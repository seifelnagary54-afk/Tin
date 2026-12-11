"""Find exactly where things are on screen, so Tin's highlights, circles and arrows land right on them.

Instead of guessing from a screenshot, this asks Windows itself (UI Automation - the same thing screen
readers use) for the real position of a button, link, tab, menu item or word:
  find("Save", hint=(x, y))  -> {"rects": [(l, t, r, b), ...], "how": "exact" | "text" | "near"} or None
  element_at(x, y)           -> (l, t, r, b) of the small thing under that point, or None
  refine(shape)              -> the 'draw' shape with exact "rect"/"rects" added when it can find them

Everything is in real screen pixels. Every call has a time limit and returns None rather than hang.
"""
import os
import re
import threading

IS_WIN = os.name == "nt"
TIME_LIMIT_S = 2.5

_gen_lock = threading.Lock()
_ready = None  # the UI Automation module once loaded (False if it can't be)
_local = threading.local()

# control types that are "things you'd point at"
_POINTY = {50000, 50002, 50003, 50004, 50005, 50007, 50011, 50013, 50019, 50020, 50031, 50024, 50026}
_P_NAME, _P_RECT, _P_TYPE, _P_OFF, _P_PID = 30005, 30001, 30003, 30022, 30002
_P_HAS_TEXT = 30040  # IsTextPatternAvailable
_TEXT_PATTERN = 10014


def _mod():
    global _ready
    if _ready is not None:
        return _ready
    with _gen_lock:
        if _ready is None:
            try:
                import comtypes.client

                comtypes.client.GetModule("UIAutomationCore.dll")
                from comtypes.gen import UIAutomationClient as UIA  # noqa: N812

                _ready = UIA
            except Exception:  # noqa: BLE001
                _ready = False
    return _ready


def warm():
    """Load UI Automation in the background at startup (the first load takes a second or two)."""
    if IS_WIN:
        _run(lambda u, m: True)


def _uia():
    UIA = _mod()
    if not UIA:
        return None, None
    u = getattr(_local, "uia", None)
    if u is None:
        import comtypes
        import comtypes.client

        try:
            comtypes.CoInitializeEx(comtypes.COINIT_MULTITHREADED)
        except Exception:  # noqa: BLE001
            pass
        u = comtypes.client.CreateObject(UIA.CUIAutomation, interface=UIA.IUIAutomation)
        _local.uia = u
    return u, UIA


def _run(fn, limit=TIME_LIMIT_S):
    """Run fn(uia, module) on its own thread with a time limit (some apps have huge UI trees)."""
    if not IS_WIN:
        return None
    box = {}

    def work():
        try:
            u, m = _uia()
            if u is not None:
                box["r"] = fn(u, m)
        except Exception as e:  # noqa: BLE001
            box["e"] = e
    th = threading.Thread(target=work, daemon=True)
    th.start()
    th.join(limit)
    return box.get("r")


# ---------- which window to search ----------
def _window_for(hint):
    """The app window at the hint point (or the one you're using), never Tin's own windows."""
    import ctypes
    from ctypes import wintypes

    u = ctypes.windll.user32
    me = os.getpid()

    def pid(h):
        p = wintypes.DWORD()
        u.GetWindowThreadProcessId(h, ctypes.byref(p))
        return p.value

    cands = []
    if hint:
        u.WindowFromPoint.restype = wintypes.HWND
        u.WindowFromPoint.argtypes = [wintypes.POINT]
        h = u.WindowFromPoint(wintypes.POINT(int(hint[0]), int(hint[1])))
        if h:
            cands.append(u.GetAncestor(h, 2))  # GA_ROOT
    cands.append(u.GetForegroundWindow())
    for h in cands:
        if h and pid(h) != me and u.IsWindowVisible(h):
            return h
    # walk the windows from the top until one isn't Tin's
    h = u.GetTopWindow(None)
    while h:
        if u.IsWindowVisible(h) and pid(h) != me:
            r = wintypes.RECT()
            u.GetWindowRect(h, ctypes.byref(r))
            inside = not hint or (r.left <= hint[0] < r.right and r.top <= hint[1] < r.bottom)
            if r.right - r.left > 200 and r.bottom - r.top > 150 and inside:
                return h
        h = u.GetWindow(h, 2)  # GW_HWNDNEXT
    return None


# ---------- matching ----------
def _norm(s):
    s = (s or "").replace("&", "").replace("‏", "").replace("‎", "")
    s = re.sub(r"\s+", " ", s).strip().lower()
    return s.strip(" \"'“”‘’.,:;!?()[]")


def _score(name, target):
    n = _norm(name)
    if not n:
        return 0
    if n == target:
        return 100
    if n.startswith(target) and (len(n) == len(target) or not n[len(target)].isalnum()):
        return 85
    if re.search(r"(?<!\w)" + re.escape(target) + r"(?!\w)", n):
        return 65 if len(n) <= 3 * len(target) + 15 else 30
    if len(n) >= 3 and n in target and len(n) * 2 >= len(target):
        return 45
    return 0


def _dist2(rect, hint):
    if not hint:
        return 0
    cx, cy = (rect[0] + rect[2]) / 2, (rect[1] + rect[3]) / 2
    # distance to the rect (0 when the hint is inside it), so big targets aren't punished
    dx = max(rect[0] - hint[0], 0, hint[0] - rect[2])
    dy = max(rect[1] - hint[1], 0, hint[1] - rect[3])
    return dx * dx + dy * dy + 0.01 * ((cx - hint[0]) ** 2 + (cy - hint[1]) ** 2)


def _on_screen(rect, win):
    l, t, r, b = rect
    return r - l >= 2 and b - t >= 2 and r > win[0] and b > win[1] and l < win[2] and t < win[3]


def _rect(r):
    return int(r.left), int(r.top), int(r.right), int(r.bottom)


def _elements(u, UIA, root):
    """(name, rect, control type) of every visible named thing in the window, in one fast cached call."""
    cache = u.CreateCacheRequest()
    for p in (_P_NAME, _P_RECT, _P_TYPE):
        cache.AddProperty(p)
    cond = u.CreateAndCondition(u.CreatePropertyCondition(_P_OFF, False),
                                u.CreateNotCondition(u.CreatePropertyCondition(_P_NAME, "")))
    arr = root.FindAllBuildCache(UIA.TreeScope_Descendants, cond, cache)
    out = []
    for i in range(min(arr.Length, 6000)):
        e = arr.GetElement(i)
        try:
            out.append((e.CachedName, _rect(e.CachedBoundingRectangle), e.CachedControlType))
        except Exception:  # noqa: BLE001
            continue
    return out


def _text_hits(u, UIA, root, target, win, limit=30):
    """Exact rectangles of the words themselves inside documents and web pages (one rect per line)."""
    hits = []
    try:
        docs = root.FindAll(UIA.TreeScope_Subtree, u.CreatePropertyCondition(_P_HAS_TEXT, True))
    except Exception:  # noqa: BLE001
        return hits
    for i in range(min(docs.Length, 8)):
        try:
            tp = docs.GetElement(i).GetCurrentPattern(_TEXT_PATTERN).QueryInterface(UIA.IUIAutomationTextPattern)
            vis = tp.GetVisibleRanges()
        except Exception:  # noqa: BLE001
            continue
        for j in range(min(vis.Length, 20)):
            rng = vis.GetElement(j).Clone()
            for _ in range(limit):
                try:
                    found = rng.FindText(target, False, True)
                except Exception:  # noqa: BLE001
                    break
                if not found:
                    break
                try:
                    nums = list(found.GetBoundingRectangles() or [])
                except Exception:  # noqa: BLE001
                    nums = []
                rects = []
                for k in range(0, len(nums) - 3, 4):
                    l, t, w, h = nums[k:k + 4]
                    rc = (int(l), int(t), int(l + w), int(t + h))
                    if _on_screen(rc, win):
                        rects.append(rc)
                if rects:
                    hits.append(rects)
                if len(hits) >= limit:
                    return hits
                try:  # look again after this one
                    rng.MoveEndpointByRange(0, found, 1)  # Start <- found.End
                except Exception:  # noqa: BLE001
                    break
    return hits


def union(rects):
    return (min(r[0] for r in rects), min(r[1] for r in rects), max(r[2] for r in rects), max(r[3] for r in rects))


def find(target, hint=None, words=False):
    """Where 'target' (a button label, link, tab, menu item or words on the page) is on screen right now.
    words=True (highlight/underline): prefer the exact words over the whole line they sit in."""
    target = _norm(target)
    if not target or not IS_WIN:
        return None

    def work(u, UIA):
        import ctypes
        from ctypes import wintypes

        hwnd = _window_for(hint)
        if not hwnd:
            return None
        wr = wintypes.RECT()
        ctypes.windll.user32.GetWindowRect(hwnd, ctypes.byref(wr))
        win = _rect(wr)
        root = u.ElementFromHandle(hwnd)
        best, best_key = None, None
        for name, rc, ctype in _elements(u, UIA, root):
            sc = _score(name, target)
            if not sc or not _on_screen(rc, win):
                continue
            area = (rc[2] - rc[0]) * (rc[3] - rc[1])
            key = (-(sc + (8 if ctype in _POINTY else 0)), _dist2(rc, hint), area)
            if best_key is None or key < best_key:
                best, best_key = (sc, rc), key
        if best and (best[0] >= 85 or (best[0] >= 60 and not words)):
            return {"rects": [best[1]], "how": "exact"}
        hits = _text_hits(u, UIA, root, target, win)  # the words inside a page or document
        if hits:
            hits.sort(key=lambda rs: _dist2(union(rs), hint) if hint else (union(rs)[1], union(rs)[0]))
            return {"rects": hits[0], "how": "text"}
        if best and best[0] >= 60:
            return {"rects": [best[1]], "how": "exact"}
        if best:
            return {"rects": [best[1]], "how": "near"}
        return None

    r = _run(work)
    if r is None:  # Chrome builds its accessibility tree on the first request: one more try
        r = _run(work, 1.5)
    return r


def element_at(x, y, max_w=700, max_h=220):
    """The small thing (button, link, field, line of text) right under a point, or None."""
    def work(u, UIA):
        e = u.ElementFromPoint(UIA.tagPOINT(int(x), int(y)))
        if not e or e.CurrentProcessId == os.getpid():
            return None
        rc = _rect(e.CurrentBoundingRectangle)
        w, h = rc[2] - rc[0], rc[3] - rc[1]
        if w < 4 or h < 4 or w > max_w or h > max_h:
            return None
        if not (rc[0] - 2 <= x <= rc[2] + 2 and rc[1] - 2 <= y <= rc[3] + 2):
            return None
        return rc
    return _run(work, 1.0)


def refine(shape):
    """Make a 'draw' shape (screen pixels) exact: find its target, or snap to what's under its point.
    Returns how it was placed: 'exact', 'text', 'near', 'snapped' or ''."""
    kind = shape.get("type")
    x, y = shape.get("x"), shape.get("y")
    hint = (x, y) if x is not None and y is not None else None
    target = (shape.get("target") or "").strip()
    if kind == "arrow" and "x2" in shape:
        hint = (shape["x2"], shape["y2"])  # an arrow's target is where it ends
    if target:
        res = find(target, hint, words=kind in ("highlight", "underline"))
        if res:
            shape["rects"] = res["rects"]
            shape["rect"] = union(res["rects"])
            return res["how"]
    if kind in ("circle", "highlight", "underline", "box") and hint and not (kind == "box" and "x2" in shape):
        rc = element_at(*hint)
        if rc:
            shape["rect"] = rc
            shape["rects"] = [rc]
            return "snapped"
    if kind == "arrow" and hint:
        rc = element_at(*hint)
        if rc:
            shape["rect"] = rc
            return "snapped"
    return ""


# ---------- geometry helpers for drawing ----------
def edge_point(rect, toward, pad=6):
    """Where a line from 'toward' to the middle of rect meets rect's edge (plus a small gap)."""
    l, t, r, b = rect
    cx, cy = (l + r) / 2, (t + b) / 2
    hw, hh = (r - l) / 2 + pad, (b - t) / 2 + pad
    dx, dy = toward[0] - cx, toward[1] - cy
    if abs(dx) < 1e-6 and abs(dy) < 1e-6:
        return cx, t - pad
    k = min(hw / abs(dx) if dx else 1e9, hh / abs(dy) if dy else 1e9)
    return cx + dx * k, cy + dy * k


def arrow_start(rect, screen, length=150):
    """A good place for an arrow to start: off toward the middle of the screen, away from the edges."""
    l, t, r, b = rect
    cx, cy = (l + r) / 2, (t + b) / 2
    sx, sy = (screen[0] + screen[2]) / 2, (screen[1] + screen[3]) / 2
    dx, dy = sx - cx, sy - cy
    n = max(1.0, (dx * dx + dy * dy) ** 0.5)
    dx, dy = dx / n, dy / n
    if abs(dx) < 0.3:  # mostly vertical: lean it a little, arrows read better slanted
        dx = 0.45 if dx >= 0 else -0.45
    ex, ey = edge_point(rect, (cx + dx * 1000, cy + dy * 1000))
    x0 = min(max(ex + dx * length, screen[0] + 30), screen[2] - 30)
    y0 = min(max(ey + dy * length, screen[1] + 30), screen[3] - 30)
    return x0, y0


def text_span(p1, p2, limit=1.2):
    """Exact rectangles of the words between two points (for the pen's highlighter), one per line, or None.
    Works in web pages, PDFs in the browser, Word, Notepad... - anything Windows can read as text."""
    if not IS_WIN:
        return None

    def work(u, UIA):
        hwnd = _window_for(p1)
        if not hwnd:
            return None
        root = u.ElementFromHandle(hwnd)
        docs = root.FindAll(UIA.TreeScope_Subtree, u.CreatePropertyCondition(_P_HAS_TEXT, True))
        for i in range(min(docs.Length, 8)):
            d = docs.GetElement(i)
            try:
                dr = _rect(d.CurrentBoundingRectangle)
                if not (dr[0] <= p1[0] <= dr[2] and dr[1] <= p1[1] <= dr[3]):
                    continue
                tp = d.GetCurrentPattern(_TEXT_PATTERN).QueryInterface(UIA.IUIAutomationTextPattern)
                a = tp.RangeFromPoint(UIA.tagPOINT(int(p1[0]), int(p1[1])))
                b = tp.RangeFromPoint(UIA.tagPOINT(int(p2[0]), int(p2[1])))
                a.ExpandToEnclosingUnit(2)  # TextUnit_Word
                b.ExpandToEnclosingUnit(2)
                if a.CompareEndpoints(0, b, 0) > 0:  # dragged right-to-left
                    a, b = b, a
                a.MoveEndpointByRange(1, b, 1)  # a.End <- b.End
                txt = (a.GetText(400) or "").strip()
                nums = list(a.GetBoundingRectangles() or [])
            except Exception:  # noqa: BLE001
                continue
            rects = []
            for k in range(0, len(nums) - 3, 4):
                l, t, w, h = nums[k:k + 4]
                if w >= 2 and 4 <= h <= 90:
                    rects.append((int(l), int(t), int(l + w), int(t + h)))
            if not rects or not txt:
                continue
            # sanity: the words must be where you dragged (not a whole page somewhere else)
            top, bot = min(r[1] for r in rects), max(r[3] for r in rects)
            lo, hi = min(p1[1], p2[1]), max(p1[1], p2[1])
            if top > lo + 30 or bot < hi - 30 or (bot - top) > (hi - lo) + 120:
                continue
            return rects
        return None
    return _run(work, limit)


def document_text(hint=None, limit_chars=60000):
    """All the text of the document / web page / PDF in the window under the mouse (or in front), or ""."""
    if not IS_WIN:
        return ""

    def work(u, UIA):
        hwnd = _window_for(hint)
        if not hwnd:
            return ""
        root = u.ElementFromHandle(hwnd)
        docs = root.FindAll(UIA.TreeScope_Subtree, u.CreatePropertyCondition(_P_HAS_TEXT, True))
        best, best_len = "", 0
        for i in range(min(docs.Length, 10)):
            try:
                d = docs.GetElement(i)
                tp = d.GetCurrentPattern(_TEXT_PATTERN).QueryInterface(UIA.IUIAutomationTextPattern)
                t = tp.DocumentRange.GetText(limit_chars) or ""
            except Exception:  # noqa: BLE001
                continue
            if len(t.strip()) > best_len:
                best, best_len = t, len(t.strip())
        return best.strip()
    return _run(work, 4.0) or ""


# ---------- a list of what's on screen, for the AI ----------
_KIND = {50000: "button", 50002: "checkbox", 50003: "dropdown", 50004: "text box", 50005: "link", 50007: "list item",
         50011: "menu item", 50013: "radio", 50015: "slider", 50019: "tab", 50020: "text", 50024: "tree item",
         50026: "group", 50031: "split button", 50010: "menu bar", 50009: "menu", 50018: "tab bar", 50021: "toolbar"}
_CLICKY = {50000, 50002, 50003, 50004, 50005, 50007, 50011, 50013, 50015, 50019, 50024, 50031}


def ui_map(limit=70, time_limit=1.2):
    """[(kind, name, (l, t, r, b))] of the buttons, menus, links, tabs and fields in the window you're using - asked
    from Windows itself (UI Automation), so names and positions are exact. Light: one cached call, a time limit."""
    def work(u, UIA):
        hwnd = _window_for(None)
        if not hwnd:
            return []
        import ctypes
        from ctypes import wintypes

        wr = wintypes.RECT()
        ctypes.windll.user32.GetWindowRect(hwnd, ctypes.byref(wr))
        win = (wr.left, wr.top, wr.right, wr.bottom)
        root = u.ElementFromHandle(hwnd)
        out, seen = [], set()
        for name, rect, ctype in _elements(u, UIA, root):
            if ctype not in _CLICKY and not (ctype == 50020 and len(name) <= 24):
                continue
            l, t, r, b = rect
            if r - l < 4 or b - t < 4 or r - l > 900 or b - t > 300 or not _on_screen(rect, win):
                continue
            nm = " ".join(str(name).split())[:48]
            key = (nm.lower(), l // 6, t // 6)
            if not nm or key in seen:
                continue
            seen.add(key)
            out.append((_KIND.get(ctype, "item"), nm, rect))
        out.sort(key=lambda e: (e[2][1] // 12, e[2][0]))
        clicky = [e for e in out if e[0] != "text"]
        texts = [e for e in out if e[0] == "text"]
        return (clicky + texts)[:limit]
    return _run(work, time_limit) or []


# ---------- browser tabs: find and close them by name (no screenshot, no AI) ----------
_BROWSERS = ("chrome.exe", "msedge.exe", "brave.exe", "firefox.exe", "opera.exe", "vivaldi.exe")


def _exe_of(hwnd):
    import ctypes
    from ctypes import wintypes

    k, u = ctypes.windll.kernel32, ctypes.windll.user32
    pid = wintypes.DWORD()
    u.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    h = k.OpenProcess(0x1000, False, pid.value)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(520)
        n = wintypes.DWORD(520)
        if k.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(n)):
            return os.path.basename(buf.value).lower()
        return ""
    finally:
        k.CloseHandle(h)


def browser_windows():
    """Visible top-level browser windows, front-most first."""
    import ctypes

    u = ctypes.windll.user32
    out = []
    h = u.GetTopWindow(None)
    while h:
        if u.IsWindowVisible(h) and not u.GetWindow(h, 4):  # (no owner: a real main window)
            if _exe_of(h) in _BROWSERS:
                out.append(h)
        h = u.GetWindow(h, 2)  # GW_HWNDNEXT
    return out


def _close_one_tab(u, UIA, tab, hwnd):
    """Press the tab's own little x (works in the background). Fallback: select it and press Ctrl+W."""
    try:
        btns = tab.FindAll(UIA.TreeScope_Descendants, u.CreatePropertyCondition(_P_TYPE, 50000))
        for i in range(btns.Length):
            b = btns.GetElement(i)
            if "close" in (b.CurrentName or "").lower() or "إغلاق" in (b.CurrentName or ""):
                b.GetCurrentPattern(10000).QueryInterface(UIA.IUIAutomationInvokePattern).Invoke()
                return True
    except Exception:  # noqa: BLE001
        pass
    try:  # no close button found: pick the tab, then Ctrl+W in that window
        tab.GetCurrentPattern(10010).QueryInterface(UIA.IUIAutomationSelectionItemPattern).Select()
        import time as _t

        import actions
        import winutil

        winutil.focus_window(hwnd)
        _t.sleep(0.2)
        actions.press_keys(["ctrl", "w"])
        return True
    except Exception:  # noqa: BLE001
        return False


def tabs(word=""):
    """[(window, tab name)] of browser tabs whose title contains word (all tabs if word is empty)."""
    word = _norm(word)

    def work(u, UIA):
        found = []
        cond = u.CreatePropertyCondition(_P_TYPE, 50019)  # TabItem
        for hwnd in browser_windows():
            arr = u.ElementFromHandle(hwnd).FindAll(UIA.TreeScope_Descendants, cond)
            for i in range(arr.Length):
                n = arr.GetElement(i).CurrentName or ""
                if not word or word in _norm(n):
                    found.append((hwnd, n))
        return found
    return _run(work, 4.0) or []


def close_tabs(word, most=30):
    """Close every browser tab whose title contains word. Returns the names of the tabs closed."""
    import time as _t

    word = _norm(word)
    if not word:
        return []

    def work(u, UIA):
        closed = []
        cond = u.CreatePropertyCondition(_P_TYPE, 50019)  # TabItem
        for hwnd in browser_windows():
            for _ in range(most):
                arr = u.ElementFromHandle(hwnd).FindAll(UIA.TreeScope_Descendants, cond)
                hit = None
                for i in range(arr.Length - 1, -1, -1):  # from the right, so the others don't shift
                    e = arr.GetElement(i)
                    if word in _norm(e.CurrentName or ""):
                        hit = e
                        break
                if hit is None:
                    break
                name = hit.CurrentName or ""
                if not _close_one_tab(u, UIA, hit, hwnd):
                    break
                closed.append(name)
                _t.sleep(0.3)
                if len(closed) >= most:
                    return closed
        return closed
    return _run(work, 12.0) or []
