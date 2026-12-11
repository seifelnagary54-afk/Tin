"""Tin learns from experience - so it gets better on YOUR PC the more you use it.

The AI models themselves can't be retrained, but Tin can remember what happened and bring the useful bits back:
  - every task is logged: what you asked, in which app, the steps, whether it worked, how long it took, which model
  - LESSONS: when a task goes wrong (repeated steps, clicks that did nothing, "that's wrong", "no, I meant...")
    Tin writes itself a one-line lesson ("In Excel, use Ctrl+Shift+L to filter instead of the ribbon")
  - RECIPES: tasks that worked cleanly are kept as the steps that worked
  - before each new request, the most relevant lessons + recipe go into the AI's instructions
  - feedback: "good job" makes a recipe/lesson count more, "that's wrong" turns into a lesson
  - MODEL STATS: which AI model answers fastest and fails least, so routing can prefer it
Everything stays on this PC in %APPDATA%\\NixBuddy (experience.jsonl, lessons.json, recipes.json, models.json).
"""
import json
import os
import re
import threading
import time

_lock = threading.Lock()
CURRENT = None   # the task in progress
LAST = None      # the last finished task (for feedback)

_STOP = set("""the a an and or to of in on for with my me this that it is be do can you your please what how i im i'm
tin hey ok okay now just then there here from at by as are was were will would could should
into out up down all any some get got make let lets go""".split())


def _dir():
    d = os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), "NixBuddy")
    os.makedirs(d, exist_ok=True)
    return d


def _load(name, default):
    try:
        with open(os.path.join(_dir(), name), encoding="utf-8") as f:
            return json.load(f)
    except Exception:  # noqa: BLE001
        return default


def _save(name, data):
    p = os.path.join(_dir(), name)
    try:
        with open(p + ".tmp", "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
        os.replace(p + ".tmp", p)
    except Exception:  # noqa: BLE001
        pass


def words(text):
    t = (text or "").lower()
    return {w for w in re.findall(r"[a-z0-9؀-ۿ]{3,}", t) if w not in _STOP}


def _clean_request(text):
    """The user's own words (without Tin's added notes, e.g. game mode instructions)."""
    t = text or ""
    if "The user asked: " in t:
        t = t.split("The user asked: ", 1)[1]
    return t.strip()[:300]


# ---------------------------------------------------------------- tasks
class Task:
    def __init__(self, request, app):
        self.request = _clean_request(request)
        self.app = (app or "").lower()
        self.t0 = time.time()
        self.steps = []        # labels of actions taken
        self.trouble = 0       # clicks that changed nothing, repeated steps
        self.models = []
        self.outcome = None
        self.answer = ""


def start(request, app=""):
    global CURRENT
    with _lock:
        CURRENT = Task(request, app)
    return CURRENT


def step(label, changed=True, repeated=False):
    t = CURRENT
    if t is None:
        return
    t.steps.append(str(label)[:80])
    if not changed or repeated:
        t.trouble += 1


def model_result(model, ok, secs):
    """How each AI model is doing (for routing)."""
    if CURRENT is not None and model:
        CURRENT.models.append(model)
    with _lock:
        st = _load("models.json", {})
        m = st.setdefault(str(model), {"ok": 0, "fail": 0, "secs": 0.0, "recent": []})
        m["ok" if ok else "fail"] += 1
        if ok:
            m["secs"] = round(m["secs"] * 0.8 + secs * 0.2, 2) if m["secs"] else round(secs, 2)
        m["recent"] = (m.get("recent", []) + [1 if ok else 0])[-12:]
        m["last"] = time.time()
        _save("models.json", st)


def model_ok(model, min_rate=0.5):
    """False when this model has been failing lately (busy / out of free quota) - use another one for a while."""
    m = _load("models.json", {}).get(str(model))
    if not m or len(m.get("recent", [])) < 3:
        return True
    rate = sum(m["recent"][-6:]) / len(m["recent"][-6:])
    if rate >= min_rate:
        return True
    return time.time() - m.get("last", 0) > 15 * 60  # give it another chance after a quarter of an hour


_FAIL_WORDS = re.compile(r"\b(couldn'?t|can'?t|cannot|unable|sorry|failed|didn'?t work|not able|no luck)\b", re.I)


def finish(outcome, answer="", ai=None):
    """outcome: 'ok' / 'fail' / 'stopped' / 'timeout'. ai(prompt) -> text, used (in the background) to write lessons."""
    global CURRENT, LAST
    t = CURRENT
    CURRENT = None
    if t is None:
        return
    t.answer = (answer or "")[:300]
    if outcome == "ok" and _FAIL_WORDS.search(t.answer[:160]):
        outcome = "unsure"
    t.outcome = outcome
    LAST = t
    rec = {"t": round(t.t0), "req": t.request, "app": t.app, "steps": t.steps[-20:], "trouble": t.trouble,
           "outcome": outcome, "secs": round(time.time() - t.t0, 1), "models": sorted(set(t.models))}
    with _lock:
        try:
            p = os.path.join(_dir(), "experience.jsonl")
            with open(p, "a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            if os.path.getsize(p) > 600_000:  # keep the newest ~2000 tasks
                with open(p, encoding="utf-8") as f:
                    lines = f.readlines()[-2000:]
                with open(p, "w", encoding="utf-8") as f:
                    f.writelines(lines)
        except Exception:  # noqa: BLE001
            pass
    if t.steps and outcome == "ok" and t.trouble == 0:
        _save_recipe(t)
    if t.steps and (t.trouble >= 2 or outcome in ("fail", "timeout", "unsure")) and ai is not None:
        threading.Thread(target=_write_lesson, args=(t, ai), daemon=True).start()


# ---------------------------------------------------------------- recipes (what worked)
def _key(request, app):
    return app + "|" + " ".join(sorted(words(request)))[:120]


def _save_recipe(t):
    with _lock:
        rs = _load("recipes.json", {})
        k = _key(t.request, t.app)
        r = rs.get(k, {"request": t.request, "app": t.app, "wins": 0})
        r.update(steps=t.steps[-12:], last=time.time())
        r["wins"] = r.get("wins", 0) + 1
        rs[k] = r
        if len(rs) > 300:  # forget the least used
            for kk, _ in sorted(rs.items(), key=lambda kv: (kv[1].get("wins", 0), kv[1].get("last", 0)))[:50]:
                rs.pop(kk, None)
        _save("recipes.json", rs)


def _drop_recipe(t):
    with _lock:
        rs = _load("recipes.json", {})
        if rs.pop(_key(t.request, t.app), None) is not None:
            _save("recipes.json", rs)


# ---------------------------------------------------------------- lessons (what to do better)
def add_lesson(text, app="", source="self"):
    text = " ".join(str(text or "").split())[:220]
    if len(text) < 8 or text.upper().startswith("NONE"):
        return
    with _lock:
        ls = _load("lessons.json", [])
        new = words(text)
        for lesson in ls:  # already know something very like it: make that one stronger instead
            old = set(lesson.get("w", []))
            if new and len(new & old) / max(1, len(new | old)) > 0.6:
                lesson["score"] = lesson.get("score", 1) + 1
                lesson["t"] = time.time()
                _save("lessons.json", ls)
                return
        ls.append({"text": text, "app": (app or "").lower(), "w": sorted(new), "score": 2 if source == "user" else 1,
                   "src": source, "t": time.time()})
        if len(ls) > 250:
            ls.sort(key=lambda x: (x.get("score", 1), x.get("t", 0)))
            ls = ls[-250:]
        _save("lessons.json", ls)


def _write_lesson(t, ai):
    steps = "\n".join(f"- {s}" for s in t.steps[-14:])
    prompt = (f"A Windows desktop assistant was asked: \"{t.request}\" (app in front: {t.app or 'unknown'}).\n"
              f"Steps it took:\n{steps}\nResult: {t.outcome}; {t.trouble} steps had no effect or were repeated.\n"
              f"Its last words: \"{t.answer[:200]}\"\n\n"
              "Write ONE practical lesson (max 25 words) that would make this go right next time - a better way, "
              "a keyboard shortcut, where the control really is, or what to check first. Start with the app name if "
              "it's about one app. If there's nothing useful to learn, reply NONE.")
    try:
        out = (ai(prompt) or "").strip().strip('"').split("\n")[0]
        add_lesson(out, t.app, "self")
    except Exception:  # noqa: BLE001
        pass


def correction(text, last_request, app=""):
    """'No, I meant...' after a request: that's a lesson straight from the user."""
    if last_request:
        add_lesson(f"When asked \"{_clean_request(last_request)[:90]}\", the user actually wanted: {text.strip()[:110]}",
                   app, "user")


def feedback(good, text=""):
    """'good job' / 'that's wrong' about the last task."""
    t = LAST
    if t is None:
        return False
    if good:
        if t.steps:
            _save_recipe(t)
        with _lock:  # the lessons that were used for it were helpful
            ls = _load("lessons.json", [])
            w = words(t.request)
            for lesson in ls:
                if w & set(lesson.get("w", [])):
                    lesson["score"] = lesson.get("score", 1) + 1
            _save("lessons.json", ls)
    else:
        _drop_recipe(t)
        what = text.strip()
        add_lesson(f"\"{t.request[:90]}\" went wrong" + (f" - the user said: {what[:110]}" if what else
                                                         " - try a different way next time"), t.app, "user")
    return True


# ---------------------------------------------------------------- bringing it back
def context(request, app=""):
    """What Tin learned that's relevant to this request (a few lines for the AI's instructions), or ''."""
    req = _clean_request(request)
    w = words(req)
    if not w:
        return ""
    app = (app or "").lower()
    picks = []
    for lesson in _load("lessons.json", []):
        overlap = len(w & set(lesson.get("w", [])))
        same_app = bool(app and lesson.get("app") == app)
        if overlap >= 2 or (overlap >= 1 and same_app):
            picks.append((overlap + (2 if same_app else 0) + 0.3 * lesson.get("score", 1), lesson["text"]))
    picks.sort(reverse=True)
    out = [p[1] for p in picks[:3]]
    best, best_sc = None, 0
    for r in _load("recipes.json", {}).values():
        rw = words(r.get("request", ""))
        if not rw:
            continue
        sim = len(w & rw) / len(w | rw)
        if r.get("app") == app:
            sim += 0.15
        if sim > best_sc:
            best, best_sc = r, sim
    lines = []
    if out:
        lines.append("Lessons you learned on this PC (follow them):\n- " + "\n- ".join(out))
    if best and best_sc >= 0.55:
        steps = "; ".join(best.get("steps", [])[:10])
        lines.append(f"Last time \"{best['request'][:80]}\" worked with these steps (screen positions may have moved "
                     f"- check, don't click blindly): {steps}")
    return ("\n\n" + "\n".join(lines)) if lines else ""


# ---------------------------------------------------------------- report / reset
def report():
    tasks = []
    try:
        with open(os.path.join(_dir(), "experience.jsonl"), encoding="utf-8") as f:
            for ln in f.readlines()[-300:]:
                try:
                    tasks.append(json.loads(ln))
                except Exception:  # noqa: BLE001
                    pass
    except Exception:  # noqa: BLE001
        pass
    ls, rs, ms = _load("lessons.json", []), _load("recipes.json", {}), _load("models.json", {})
    if not tasks:
        return "I haven't done any tasks yet - I learn as we go."
    done = [t for t in tasks if t.get("outcome") == "ok"]
    recent = tasks[-50:]
    rate = sum(1 for t in recent if t.get("outcome") == "ok") / len(recent)
    secs = sorted(t.get("secs", 0) for t in recent)
    med = secs[len(secs) // 2] if secs else 0
    first, last = tasks[:len(tasks) // 2] or tasks, tasks[len(tasks) // 2:] or tasks
    r1 = sum(1 for t in first if t.get("outcome") == "ok") / len(first)
    r2 = sum(1 for t in last if t.get("outcome") == "ok") / len(last)
    trend = "getting better" if r2 > r1 + 0.05 else ("about the same" if abs(r2 - r1) <= 0.05 else "a bit worse lately")
    fast = sorted(((v.get("secs") or 99, k) for k, v in ms.items() if v.get("ok")), key=lambda x: x[0])[:2]
    lines = [f"{len(tasks)} tasks so far, {len(done)} went fine. Lately {int(rate * 100)}% worked, "
             f"usually in about {med:.0f} s - {trend}.",
             f"I've learned {len(ls)} lessons and {len(rs)} recipes."]
    if fast:
        lines.append("Quickest brains: " + ", ".join(f"{k.split('/')[-1]} ({s:.1f} s)" for s, k in fast) + ".")
    top = sorted(ls, key=lambda x: -x.get("score", 1))[:3]
    if top:
        lines.append("Top lessons:\n- " + "\n- ".join(x["text"] for x in top))
    return "\n".join(lines)


def forget_all():
    for n in ("lessons.json", "recipes.json"):
        _save(n, [] if n == "lessons.json" else {})
