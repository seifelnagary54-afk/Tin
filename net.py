"""One shared internet connection pool for Tin's quick calls (speech to text, voice, quick answers).

Opening a new secure connection costs ~0.3-0.8 s each time (more from Cairo to US servers). Reusing one pool
means the second call onwards skips that, and warm() opens the line while you're still talking, so by the time
you finish the connection is already there (the "keep the line open" trick).
"""
import threading
import time

_CLIENT = None
_LOCK = threading.Lock()
_WARMED = {}

HOSTS = {
    "groq": "https://api.groq.com/openai/v1/models",
    "gemini": "https://generativelanguage.googleapis.com/v1beta/models?pageSize=1",
}


def client():
    global _CLIENT
    with _LOCK:
        if _CLIENT is None:
            import httpx

            _CLIENT = httpx.Client(timeout=httpx.Timeout(30, connect=8),
                                   limits=httpx.Limits(max_keepalive_connections=12, keepalive_expiry=90))
        return _CLIENT


def post(url, **kw):
    return client().post(url, **kw)


def get(url, **kw):
    return client().get(url, **kw)


def warm(*names, keys=None):
    """Open the connections now, in the background (a tiny request; the answer doesn't matter)."""
    keys = keys or {}

    def go(name):
        url = HOSTS.get(name)
        if not url or time.time() - _WARMED.get(name, 0) < 45:
            return
        _WARMED[name] = time.time()
        try:
            hdr = {}
            if keys.get(name):
                hdr = {"Authorization": f"Bearer {keys[name]}"} if name == "groq" else {"x-goog-api-key": keys[name]}
            client().get(url, headers=hdr, timeout=6)
        except Exception:  # noqa: BLE001
            _WARMED[name] = 0
    for n in names:
        threading.Thread(target=go, args=(n,), daemon=True).start()
