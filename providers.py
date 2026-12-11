"""OpenRouter and Cloudflare Workers AI support.

Both speak the OpenAI chat format. This adapter lets the agent keep using the
Claude-style message format: it converts requests going out and responses coming back,
so `client.messages.create(...)` behaves like the Anthropic client.
"""
import json
import time

import logging

import httpx

BASE = "https://openrouter.ai/api/v1"
HEADERS = {"HTTP-Referer": "https://github.com/nix-assistant", "X-Title": "Tin"}

# Preferred defaults, best first (matched by prefix against what your account can use)
PREFERRED = ["anthropic/claude-sonnet", "anthropic/claude-opus", "openai/gpt-5", "google/gemini-2.5-pro",
             "openai/gpt-4.1", "google/gemini", "anthropic/claude", "openai/gpt-4o"]


class OpenRouterError(Exception):
    pass


def _raise_for(resp):
    if resp.status_code < 400:
        return
    try:
        j = resp.json()
        err = j.get("error") or (j.get("errors") or [{}])[0]
        detail = err.get("message", "") if isinstance(err, dict) else str(err)
    except Exception:
        detail = resp.text[:200]
    raise OpenRouterError(f"{resp.status_code} {detail}")


def list_models(key, timeout=30):
    """Models on OpenRouter that can both see images and use tools (needed by Tin).
    Returns [(id, label)], newest first."""
    r = httpx.get(f"{BASE}/models", headers={"Authorization": f"Bearer {key}", **HEADERS}, timeout=timeout)
    _raise_for(r)
    out = []
    for m in r.json().get("data", []):
        arch = m.get("architecture") or {}
        inputs = arch.get("input_modalities") or []
        params = m.get("supported_parameters") or []
        if "image" in inputs and "tools" in params:
            price = (m.get("pricing") or {}).get("prompt")
            try:
                per_m = float(price) * 1_000_000
                tag = "free" if per_m == 0 else f"${per_m:.2f}/M in"
            except Exception:
                tag = ""
            out.append((m.get("created", 0), m["id"], f"{m.get('name', m['id'])}  ({tag})" if tag else m.get("name", m["id"])))
    out.sort(reverse=True)
    return [(mid, label) for _, mid, label in out]


def pick_default(models):
    ids = [m[0] for m in models]
    for pref in PREFERRED:
        for mid in ids:
            if mid.startswith(pref) and ":free" not in mid:
                return mid
    return ids[0] if ids else ""


def check_key(key, timeout=30):
    """Raises if the key is invalid. Returns remaining credit info text (may be empty)."""
    r = httpx.get(f"{BASE}/key", headers={"Authorization": f"Bearer {key}", **HEADERS}, timeout=timeout)
    _raise_for(r)
    return r.json().get("data", {})


# ---------------- format conversion ----------------
def _tools_to_openai(tools):
    return [{"type": "function", "function": {"name": t["name"], "description": t.get("description", ""),
                                               "parameters": t["input_schema"]}} for t in tools]


def _image_part(block):
    src = block["source"]
    return {"type": "image_url", "image_url": {"url": f"data:{src['media_type']};base64,{src['data']}"}}


def _messages_to_openai(system, messages):
    out = [{"role": "system", "content": system}] if system else []
    for m in messages:
        role, content = m["role"], m["content"]
        if isinstance(content, str):
            out.append({"role": role, "content": content})
            continue
        if role == "assistant":
            text = "".join(b.get("text", "") for b in content if b.get("type") == "text")
            # send back each tool call exactly as the provider sent it (keeps e.g. Gemini's thought signatures)
            calls = [b.get("_oa") or {"id": b["id"], "type": "function",
                                       "function": {"name": b["name"], "arguments": json.dumps(b.get("input") or {})}}
                     for b in content if b.get("type") == "tool_use"]
            msg = {"role": "assistant", "content": text or None}
            if calls:
                msg["tool_calls"] = calls
            out.append(msg)
            continue
        # user turn: may hold text, images and tool results
        parts, extra_images = [], []
        for b in content:
            t = b.get("type")
            if t == "text":
                parts.append({"type": "text", "text": b["text"]})
            elif t == "image":
                parts.append(_image_part(b))
            elif t == "tool_result":
                inner = b.get("content")
                texts = []
                if isinstance(inner, str):
                    texts.append(inner)
                else:
                    for ib in inner or []:
                        if ib.get("type") == "text":
                            texts.append(ib["text"])
                        elif ib.get("type") == "image":
                            extra_images.append(_image_part(ib))  # tool messages can't carry images
                out.append({"role": "tool", "tool_call_id": b["tool_use_id"], "content": "\n".join(texts) or "ok"})
        if extra_images:
            parts = [{"type": "text", "text": "Screenshot after those actions:"}] + extra_images + parts
        if parts:
            out.append({"role": "user", "content": parts})
    return out


class _Block(dict):
    def model_dump(self, **_):
        return dict(self)


class _Response:
    def __init__(self, content, stop_reason):
        self.content = content
        self.stop_reason = stop_reason


def _mistral_ids(msgs):
    """Mistral needs tool-call ids of exactly 9 letters/digits; turn any other id into one (same id -> same)."""
    import hashlib
    import re as _re

    def fix(i):
        i = str(i or "")
        return i if _re.fullmatch(r"[A-Za-z0-9]{9}", i) else hashlib.md5(i.encode()).hexdigest()[:9]
    for m in msgs:
        for c in m.get("tool_calls") or []:
            c["id"] = fix(c.get("id"))
        if m.get("role") == "tool":
            m["tool_call_id"] = fix(m.get("tool_call_id"))


class _Messages:
    def __init__(self, client):
        self.c = client

    def create(self, model, max_tokens, messages, system=None, tools=None, **_):
        body = {"max_tokens": max_tokens, "messages": _messages_to_openai(system, messages)}
        if self.c.base == MISTRAL_BASE:
            _mistral_ids(body["messages"])
        if tools:
            body["tools"] = _tools_to_openai(tools)
        body.update(self.c.extra)
        # If a model is overloaded ("high demand"), wait a moment, then try the next model.
        order = [m for m in [self.c.sticky or model, model] + list(self.c.fallbacks) if m]
        order = list(dict.fromkeys(order))
        last = None
        last_err = None
        for m in order:
            for attempt in range(2):
                b = dict(body, model=ollama_ctx_model(m) if self.c.local else m)
                if "cloudflare.com" in self.c.base and "qwen" in m:
                    b["reasoning_effort"] = "low"  # Qwen thinks before answering; keep it short = faster
                if self.c.base == GEMINI_BASE:
                    # as little "thinking" as each model allows - it's the main cause of slow replies
                    if "-2." in m and "pro" not in m:
                        eff = "none"
                    else:
                        eff = self.c.effort.get(m, "minimal")
                    b["reasoning_effort"] = eff
                try:
                    _t0 = time.time()
                    r = self.c.http.post(f"{self.c.base}/chat/completions", json=b)
                    try:  # how long each AI answer takes, and why a refusal happened (to find what's slow)
                        logging.getLogger("nix").info(
                            "AI %s %s -> %s in %.1fs%s", self.c.base.split("/")[2], m, r.status_code,
                            time.time() - _t0, "" if r.status_code == 200 else " | " + r.text[:160].replace("\n", " "))
                    except Exception:  # noqa: BLE001
                        pass
                except httpx.ConnectError:
                    if self.c.local:
                        raise OpenRouterError("OLLAMA_DOWN")
                    raise
                except httpx.TimeoutException:
                    last = None  # this model isn't answering - try the next one straight away
                    last_err = OpenRouterError("504 The AI model took too long to answer (its servers are busy).")
                    break
                if r.status_code == 400 and self.c.base == GROQ_BASE and "reasoning" in r.text.lower() \
                        and "reasoning_effort" in b:
                    b.pop("reasoning_effort")
                    self.c.extra = {k: v for k, v in self.c.extra.items() if k != "reasoning_effort"}
                    r = self.c.http.post(f"{self.c.base}/chat/completions", json=b)
                if (r.status_code == 400 and self.c.base == GEMINI_BASE and b.get("reasoning_effort") == "minimal"
                        and ("reason" in r.text.lower() or "thinking" in r.text.lower())):
                    self.c.effort[m] = "low"  # this model doesn't accept "minimal": use "low" from now on
                    b["reasoning_effort"] = "low"
                    r = self.c.http.post(f"{self.c.base}/chat/completions", json=b)
                if r.status_code == 400 and "tool call validation failed" in r.text.lower() and attempt == 0:
                    last = r  # the model asked for a tool it wasn't given - a fluke: one quick retry (~0.5 s)
                    continue
                if r.status_code in (404, 400, 403) and any(w in r.text.lower() for w in (
                        "not found", "not supported", "is not available", "not available on the workers",
                        "unsupported", "does not exist", "upgrade to access")):
                    last = r  # this model isn't available (e.g. a paid-only model) - try the next one
                    break
                if r.status_code == 429 and "demand" not in r.text.lower():
                    last = r  # this model's free quota is used up - go straight to the next model
                    break
                if r.status_code in (503, 529) or (r.status_code == 429 and "demand" in r.text.lower()):
                    last = r
                    if attempt == 0:
                        time.sleep(1.5)
                    continue
                _raise_for(r)
                if m != model:
                    self.c.sticky = m  # keep using the one that works
                try:
                    import usage

                    usage.bump("ai")
                except Exception:  # noqa: BLE001
                    pass
                return self._parse(r)
        if last is not None:
            _raise_for(last)
        raise last_err or OpenRouterError("503 The AI model is busy right now.")

    def _parse(self, r):
        data = r.json()
        if data.get("error"):
            raise OpenRouterError(str(data["error"].get("message", data["error"])))
        msg = (data.get("choices") or [{}])[0].get("message") or {}
        blocks = []
        if msg.get("content"):
            text = msg["content"] if isinstance(msg["content"], str) else \
                "".join(p.get("text", "") for p in msg["content"] if isinstance(p, dict))
            if text.strip():
                blocks.append(_Block(type="text", text=text))
        for i, call in enumerate(msg.get("tool_calls") or []):
            fn = call.get("function") or {}
            try:
                args = json.loads(fn.get("arguments") or "{}")
            except json.JSONDecodeError:
                args = {}
            raw = dict(call)
            raw.setdefault("id", f"call_{i}")
            raw.setdefault("type", "function")
            blocks.append(_Block(type="tool_use", id=raw["id"], name=fn.get("name", ""), input=args, _oa=raw))
        stop = "tool_use" if any(b["type"] == "tool_use" for b in blocks) else "end_turn"
        return _Response(blocks, stop)


class OpenAICompatClient:
    def __init__(self, base, key, headers=None, timeout=90, extra=None, fallbacks=None, local=False):
        self.base = base
        self.extra = extra or {}
        self.fallbacks = list(fallbacks or [])
        self.sticky = None
        self.effort = {}  # per-model thinking setting that the API accepted
        self.local = local  # Ollama on this PC: no quota, but a slow PC may need minutes per answer
        # Give up on a silent online model after ~35 s instead of hanging (then the next model is tried).
        read = timeout if local else min(timeout, 35)
        t = httpx.Timeout(connect=5 if local else 10, read=read, write=30, pool=10)
        self.http = httpx.Client(headers={"Authorization": f"Bearer {key}", **(headers or {})}, timeout=t)
        self.messages = _Messages(self)


def OpenRouterClient(key, timeout=90, fallbacks=None):  # noqa: N802
    return OpenAICompatClient(BASE, key, HEADERS, timeout, fallbacks=fallbacks)


# ---------------- Cloudflare Workers AI ----------------
CF_MODELS = [
    ("@cf/qwen/qwen3.8-27b", "Qwen 3.8 27B - sees the screen + tools (recommended)"),
    ("@cf/google/gemma-4-26b-a4b-it", "Gemma 4 26B - works on the free plan"),
    ("@cf/moonshotai/kimi-k2.6", "Kimi K2.6 - smarter, paid Workers plan only"),
]


def cf_base(account_id):
    return f"https://api.cloudflare.com/client/v4/accounts/{account_id.strip()}/ai/v1"


CF_FREE = ["@cf/qwen/qwen3.8-27b", "@cf/google/gemma-4-26b-a4b-it"]


def CloudflareClient(account_id, token, timeout=90, fallbacks=None):  # noqa: N802
    fb = fallbacks if fallbacks is not None else CF_FREE
    return OpenAICompatClient(cf_base(account_id), token, None, timeout, fallbacks=fb)


# ---------------- free options: Google Gemini and Groq ----------------
GEMINI_BASE = "https://generativelanguage.googleapis.com/v1beta/openai"
MISTRAL_BASE = "https://api.mistral.ai/v1"
MISTRAL_MODELS = [
    ("mistral-small-latest", "Mistral Small - sees the screen (free plan)"),
    ("mistral-medium-latest", "Mistral Medium - smarter, sees the screen"),
]
GROQ_BASE = "https://api.groq.com/openai/v1"
GROQ_MODELS = [
    ("qwen/qwen3.8-27b", "Qwen 3.8 27B - sees the screen, very fast (recommended)"),
    ("qwen/qwen3.6-27b", "Qwen 3.6 27B - sees the screen, very fast"),
    ("openai/gpt-oss-120b", "GPT-OSS 120B - very fast (can't see the screen)"),
    ("openai/gpt-oss-20b", "GPT-OSS 20B - fastest (can't see the screen)"),
]
GROQ_VISION = ["qwen/qwen3.8-27b"]  # Groq models that can see screenshots (separate free limits)
_SKIP = ("image", "tts", "audio", "embedding", "live", "veo", "imagen", "lyria", "aqa", "learnlm", "robotics")


def _version(mid):
    import re

    m = re.search(r"gemini-(\d+(?:\.\d+)?)", mid)
    return float(m.group(1)) if m else 0.0


def list_gemini(key, timeout=30):
    r = httpx.get(f"{GEMINI_BASE}/models", headers={"Authorization": f"Bearer {key}"}, timeout=timeout)
    _raise_for(r)
    ids = []
    for m in r.json().get("data", []):
        mid = m.get("id", "").replace("models/", "")
        if "gemini" in mid and "flash" in mid and not any(s in mid for s in _SKIP):
            ids.append(mid)
    # newest first; full Flash before Flash-Lite; stable before preview/experimental
    ids.sort(key=lambda m: (-_version(m), "lite" in m, "preview" in m or "exp" in m, m))
    ids = [m for m in ids if not m.startswith("gemini-2.")]  # older models listed but often no longer served

    def label(m):
        return m + ("  (recommended)" if m == ids[0] else ("  (lighter, more free requests)" if "lite" in m else ""))
    return [(m, label(m)) for m in ids]


def list_mistral(key, timeout=30):
    """Proves the key works (Mistral answers with its model list) and returns the models Tin can use."""
    r = httpx.get(f"{MISTRAL_BASE}/models", headers={"Authorization": f"Bearer {key}"}, timeout=timeout)
    _raise_for(r)
    have = {m.get("id", "") for m in r.json().get("data", [])}
    found = [(mid, lbl) for mid, lbl in MISTRAL_MODELS if mid in have]
    return found or MISTRAL_MODELS


def list_groq(key, timeout=30):
    r = httpx.get(f"{GROQ_BASE}/models", headers={"Authorization": f"Bearer {key}"}, timeout=timeout)
    _raise_for(r)
    have = {m.get("id", "") for m in r.json().get("data", [])}
    found = [(mid, lbl) for mid, lbl in GROQ_MODELS if mid in have]
    extra = []
    return found + [(m, m) for m in extra] or GROQ_MODELS


# ---------------- offline: Ollama on this PC (free, unlimited, works without internet) ----------------
OLLAMA_URL = "http://127.0.0.1:11434"
OLLAMA_RECOMMENDED = "qwen3-vl:8b"   # sees the screen + uses tools; ~6 GB
OLLAMA_SMALL = "qwen3-vl:2b"         # laptops without a graphics card: quickest
OLLAMA_CTX = 16384                    # Tin's tools + a screenshot need more than Ollama's default context
_ctx_models = {}


def _ollama_get(path, timeout=5):
    try:
        r = httpx.get(f"{OLLAMA_URL}{path}", timeout=timeout)
    except httpx.ConnectError:
        raise OpenRouterError("OLLAMA_DOWN")
    _raise_for(r)
    return r.json()


def _ollama_caps(name):
    try:
        r = httpx.post(f"{OLLAMA_URL}/api/show", json={"model": name}, timeout=10)
        return set(r.json().get("capabilities") or [])
    except Exception:  # noqa: BLE001
        return set()


def list_ollama(_key=None, timeout=5):
    """Models installed in Ollama, best for Tin first (sees the screen + uses tools)."""
    names = [m.get("name", "") for m in _ollama_get("/api/tags", timeout).get("models", [])]
    names = [n for n in names if n and not n.startswith("tin-")]  # our own bigger-context copies
    if not names:
        raise OpenRouterError("OLLAMA_EMPTY")
    out = []
    for n in names:
        caps = _ollama_caps(n)
        if caps and "tools" not in caps:
            continue  # can't press buttons or use Tin's tools
        sees = "vision" in caps
        out.append((n, n + ("  - sees the screen" if sees else "  - can't see the screen"), sees))
    if not out:
        raise OpenRouterError("OLLAMA_NO_TOOLS")
    out.sort(key=lambda x: (not x[2], x[0] not in (OLLAMA_RECOMMENDED, OLLAMA_SMALL), x[0]))
    return [(n, lbl) for n, lbl, _ in out]


def ollama_ctx_model(name):
    """A copy of `name` with a bigger context window (made once, takes no extra disk), else `name`."""
    if not name or name.startswith("tin-"):
        return name
    if name in _ctx_models:
        return _ctx_models[name]
    alias = "tin-" + name.replace(":", "-").replace("/", "-")
    try:
        r = httpx.post(f"{OLLAMA_URL}/api/create", json={"model": alias, "from": name, "stream": False,
                                                         "parameters": {"num_ctx": OLLAMA_CTX}}, timeout=60)
        _ctx_models[name] = alias if r.status_code < 400 else name
    except Exception:  # noqa: BLE001
        return name  # try again next time
    return _ctx_models[name]


def ollama_warm(name, keep="15m"):
    """Load the model now (so the first answer is quick); Ollama frees the memory after `keep` idle."""
    if not name:
        return
    try:
        httpx.post(f"{OLLAMA_URL}/api/generate", json={"model": ollama_ctx_model(name), "keep_alive": keep},
                   timeout=120)
    except Exception:  # noqa: BLE001
        pass


def ollama_running():
    try:
        return httpx.get(f"{OLLAMA_URL}/api/version", timeout=1.5).status_code == 200
    except Exception:  # noqa: BLE001
        return False


# ---------------- one registry for every provider ----------------
# kind: "anthropic" (own client) or "compat" (OpenAI-style). models: fixed list, or a function key -> list.
INFO = {
    "gemini": dict(label="Google Gemini - FREE (recommended free option)", prefix=None, free=True,
                   models=list_gemini, key_url="https://aistudio.google.com/apikey", key_url2=None,
                   steps=["Open Google AI Studio and sign in with your Google account.",
                          "Click 'Create API key' (no card needed).",
                          "Copy the key (it starts with AIza or AQ.)."],
                   note="Free, with daily limits. On the free tier Google may use what you send to improve its products."),
    "groq": dict(label="Groq - FREE (fastest, sees the screen)", prefix="gsk_", free=True, models=list_groq,
                 key_url="https://console.groq.com/keys", key_url2=None,
                 steps=["Open console.groq.com and sign in (Google or GitHub works, no card).",
                        "Go to API Keys → Create API Key.",
                        "Copy the key (starts with gsk_)."],
                 note="Free and the fastest. With a Groq key, Tin answers with Groq first - including questions "
                      "about your screen (Qwen) - and switches to Gemini by itself when Groq's free limit is reached."),
    "cloudflare": dict(label="Cloudflare Workers AI - free daily allowance", prefix=None, free=True, models=CF_MODELS,
                       key_url="https://dash.cloudflare.com/?to=/:account/ai/workers-ai", key_url2=None,
                       steps=["Log in to the Cloudflare dashboard (a free account works).",
                              "Go to AI → Workers AI and click 'Use REST API'.",
                              "Copy your Account ID, then 'Create a Workers AI API Token' and copy it."],
                       note="Free 10,000 'neurons' a day. Needs the Account ID (32 characters, in the dashboard "
                            "address) and the token. Pick the Qwen model - it can see the screen."),
    "ollama": dict(label="Offline - Ollama on this PC (free, unlimited)", prefix=None, free=True,
                   models=list_ollama, key_url="https://ollama.com/download", key_url2=None, local=True,
                   steps=["Install Ollama from ollama.com/download and open it.",
                          f"Open a terminal and run:  ollama pull {OLLAMA_RECOMMENDED}",
                          f"(No graphics card - e.g. Intel Iris/UHD? Use {OLLAMA_SMALL} instead: much quicker.)"],
                   note=f"Runs on your own PC: free, no limits, no internet needed, and nothing you show it "
                        f"leaves the PC. Needs Ollama running with a model that sees the screen - "
                        f"'ollama pull {OLLAMA_RECOMMENDED}'. Fast with a graphics card; slow on CPU only."),
    "mistral": dict(label="Mistral - FREE plan (sees the screen)", prefix=None, free=True, models=list_mistral,
                    key_url="https://console.mistral.ai/api-keys", key_url2=None,
                    steps=["Open console.mistral.ai and sign in (choose the free 'Experiment' plan, no card).",
                           "Go to API Keys and create a key.",
                           "Copy the key and paste it here."],
                    note="Free plan with monthly limits; it can see the screen. Tin also uses it by itself as a "
                         "backup when Gemini or Groq are busy or out of free requests."),
    "openrouter": dict(label="OpenRouter - paid, many models", prefix="sk-or-", free=False, models=list_models,
                       key_url="https://openrouter.ai/settings/keys", key_url2="https://openrouter.ai/settings/credits",
                       steps=["Open openrouter.ai and sign in.", "Credits: add a little credit (e.g. $5).",
                              "Keys → Create Key → copy it (starts with sk-or-)."],
                       note="About 1-3 cents per question on good models."),
    "anthropic": dict(label="Claude (Anthropic) - paid, best results", prefix="sk-ant-", free=False, models=None,
                      key_url="https://console.anthropic.com/settings/keys",
                      key_url2="https://console.anthropic.com/settings/billing",
                      steps=["Open the Anthropic Console and sign in.", "Billing: add a little credit (e.g. $5).",
                             "API Keys → Create Key → copy it (starts with sk-ant-)."],
                      note="About 1-3 cents per question."),
}
ORDER = ["gemini", "groq", "mistral", "ollama", "cloudflare", "openrouter", "anthropic"]


def static_models(provider):
    """Fixed model list for a provider, or None if it has to be fetched with the key."""
    m = INFO[provider]["models"]
    if provider == "anthropic":
        import config

        return list(config.MODELS)
    return list(m) if isinstance(m, list) else None


def fetch_models(provider, key):
    m = INFO[provider]["models"]
    return m(key) if callable(m) else static_models(provider)


def pick_default_for(provider, models):
    if provider == "openrouter":
        return pick_default(models)
    return models[0][0] if models else ""


def _strip_oa(messages):
    """Copy of the history without provider-specific raw tool calls (so another provider accepts it)."""
    out = []
    for m in messages:
        c = m.get("content")
        if isinstance(c, list):
            c = [{k: v for k, v in b.items() if k != "_oa"} if isinstance(b, dict) else b for b in c]
            m = {**m, "content": c}
        out.append(m)
    return out


def _is_overload(e):
    """True for errors where trying a different AI service makes sense (busy, limit hit, slow, offline)."""
    msg = str(e).lower()
    name = type(e).__name__.lower()
    if any(x in name for x in ("timeout", "connect", "network")):
        return True
    return msg[:3] in ("429", "500", "502", "503", "504", "529") or any(
        w in msg for w in ("high demand", "overloaded", "quota", "exhausted", "rate limit", "too long"))


class _BackupMessages:
    def __init__(self, parent):
        self.p = parent

    def create(self, model, max_tokens, messages, system=None, tools=None, **kw):
        p = self.p
        try:
            return p.primary.messages.create(model=model, max_tokens=max_tokens, messages=messages,
                                             system=system, tools=tools, **kw)
        except Exception as e:  # noqa: BLE001
            if not p.backups or not (p.any_error or _is_overload(e)):
                raise
            if p.on_fail:
                try:
                    p.on_fail(e)
                except Exception:  # noqa: BLE001
                    pass
            first = e
        for name, client, bmodel in p.backups:
            try:
                r = client.messages.create(model=bmodel, max_tokens=max_tokens, messages=_strip_oa(messages),
                                           system=system, tools=tools, **kw)
                p.last_used = name
                if p.on_switch:
                    try:
                        p.on_switch(name)
                    except Exception:  # noqa: BLE001
                        pass
                return r
            except Exception:  # noqa: BLE001
                continue
        raise first


class BackupClient:
    """Tries the main AI service; if it is busy, out of free quota or not answering, quietly uses a backup
    service you've also added a key for (Gemini, Groq, Cloudflare or OpenRouter) - or Ollama on this PC
    when you're offline."""

    def __init__(self, primary, backups, on_switch=None, any_error=False, on_fail=None):
        self.primary = primary
        self.backups = list(backups)  # [(provider_name, client, model)]
        self.on_switch = on_switch
        self.any_error = any_error  # use the backup for ANY failure, not only "busy / limit reached"
        self.on_fail = on_fail
        self.last_used = None
        self.messages = _BackupMessages(self)


def make_client(provider, key, account="", timeout=90, fallbacks=None):
    if provider == "openrouter":
        return OpenRouterClient(key, timeout, fallbacks)
    if provider == "cloudflare":
        fb = [m for m in CF_FREE if m != fallbacks] if isinstance(fallbacks, str) else (fallbacks or CF_FREE)
        return CloudflareClient(account, key, timeout, fallbacks=fb)
    if provider == "gemini":
        return OpenAICompatClient(GEMINI_BASE, key, None, timeout, extra={"reasoning_effort": "low"},
                                  fallbacks=fallbacks)
    if provider == "groq":
        return OpenAICompatClient(GROQ_BASE, key, None, timeout, fallbacks=fallbacks)
    if provider == "mistral":
        return OpenAICompatClient(MISTRAL_BASE, key, None, timeout, fallbacks=fallbacks or ["mistral-small-latest"])
    if provider == "ollama":
        # no quota, no key; a slow PC may take minutes, so wait up to 5
        return OpenAICompatClient(f"{OLLAMA_URL}/v1", "ollama", None, max(timeout, 300), local=True)
    raise ValueError(provider)
