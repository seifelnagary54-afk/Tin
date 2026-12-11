"""Counts how many AI requests Tin made today (chat, voice, speech-to-text), so you can see it in the island."""
import datetime
import json
import os
import threading

_lock = threading.Lock()
_data = None


def _path():
    import config

    return os.path.join(config.APP_DIR, "usage.json")


def _load():
    global _data
    if _data is None:
        try:
            with open(_path(), encoding="utf-8") as f:
                _data = json.load(f)
        except Exception:
            _data = {}
    today = datetime.date.today().isoformat()
    if _data.get("day") != today:
        _data = {"day": today, "ai": 0, "voice": 0, "listen": 0}
    return _data


def _total_path():
    import config

    return os.path.join(config.APP_DIR, "usage_total.json")


def totals():
    """All-time counts, and how many days Tin was used."""
    try:
        with open(_total_path(), encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def _bump_total(kind):
    t = totals()
    t[kind] = t.get(kind, 0) + 1
    today = datetime.date.today().isoformat()
    if t.get("last_day") != today:
        t["last_day"] = today
        t["days"] = t.get("days", 0) + 1
    try:
        with open(_total_path(), "w", encoding="utf-8") as f:
            json.dump(t, f)
    except Exception:
        pass


def bump(kind="ai"):
    with _lock:
        _bump_total(kind)
        d = _load()
        d[kind] = d.get(kind, 0) + 1
        try:
            os.makedirs(os.path.dirname(_path()), exist_ok=True)
            with open(_path(), "w", encoding="utf-8") as f:
                json.dump(d, f)
        except Exception:
            pass


def today():
    with _lock:
        d = dict(_load())
    return d


def summary():
    d = today()
    return f"AI {d.get('ai', 0)} · voice {d.get('voice', 0)} · listening {d.get('listen', 0)} today"
