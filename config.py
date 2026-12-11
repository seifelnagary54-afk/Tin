"""Settings storage for Tin.

Settings live in %APPDATA%\\NixBuddy\\settings.json.
The API key is encrypted with Windows DPAPI, so only your Windows
user account on this PC can decrypt it.
"""
import base64
import ctypes
import json
import os
import sys
from ctypes import wintypes

APP_NAME = "Tin"
APP_DIR = os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), "NixBuddy")
SETTINGS_PATH = os.path.join(APP_DIR, "settings.json")
LOG_PATH = os.path.join(APP_DIR, "nix.log")

MODELS = [
    ("claude-sonnet-5-5", "Sonnet 5.5 - balanced (recommended)"),
    ("claude-haiku-5-5", "Haiku 5.5 - fastest and cheapest"),
    ("claude-opus-5-5", "Opus 5.5 - smartest, costs more"),
]

PROVIDERS = [
    ("gemini", "Google Gemini (free)"),
    ("groq", "Groq (free)"),
    ("cloudflare", "Cloudflare Workers AI (free allowance)"),
    ("ollama", "Offline - Ollama on this PC (free, unlimited)"),
    ("mistral", "Mistral (free plan)"),
    ("openrouter", "OpenRouter (paid)"),
    ("anthropic", "Claude (paid)"),
]

PERSONALITIES = [
    ("pro", "Professional - calm, precise assistant"),
    ("teacher", "Teacher - patient, step by step, checks you got it"),
    ("short", "Short - as few words as possible"),
    ("friend", "Friendly - casual and warm, like a mate"),
    ("coach", "Coach - supportive, pushes you forward in clear steps"),
    ("butler", "Butler - refined, polite valet with dry wit"),
    ("zen", "Zen - calm, grounded, one step at a time"),
    ("nerd", "Nerd - cheerful science/tech enthusiast"),
    ("hype", "Hype - over-the-top, high-energy cheerleader"),
    ("genz", "Gen-Z - casual texting energy and slang"),
    ("deadpan", "Deadpan - dry, flat, minimal one-liners"),
    ("pirate", "Pirate - jolly 'arr matey' flavour"),
    ("roast", "Roast me - sarcastic friend who teases you (still helps)"),
    ("savage", "Savage - swears like a real mate (no slurs, still helps)"),
]

APPROVAL_MODES = [
    ("every", "Ask me before every action"),
    ("risky", "Only ask before risky actions (send, delete, buy, submit...)"),
]

VOICE_ENGINES = [
    ("edge", "Neural voice (free, online, no key - sounds natural)"),
    ("natural", "Natural voice (Gemini - free, needs your Gemini key)"),
    ("windows", "Windows voice (works offline, more robotic)"),
]

VOICE_LANGUAGES = [  # what you speak to Tin. English only by default - add Arabic (or another language) yourself
    ("en-US", "English"),
    ("en-US+ar-EG", "English + Arabic (I mix both)"),
    ("ar-EG", "Arabic (Egypt) only"),
    ("en-GB", "English (UK)"),
    ("fr-FR", "French"),
    ("en-US+fr-FR", "English + French"),
    ("de-DE", "German"),
    ("es-ES", "Spanish"),
    ("it-IT", "Italian"),
    ("tr-TR", "Turkish"),
    ("hi-IN", "Hindi"),
    ("ur-PK", "Urdu"),
    ("zh-CN", "Chinese"),
]
LANG_NAMES = {"en": "English", "ar": "Egyptian Arabic", "fr": "French", "de": "German", "es": "Spanish",
              "it": "Italian", "tr": "Turkish", "hi": "Hindi", "ur": "Urdu", "zh": "Chinese"}

SKINS = [
    ("core", "Core - glowing orb that opens into a face"),
    ("blob", "Blob - a squishy jelly that hops after you"),
    ("robot", "Mini robot - screen face, antenna and jets"),
    ("ghost", "Ghost - floaty, with a wavy tail"),
]

PTT_KEYS = ["left alt", "ctrl+alt+v", "f4", "f8", "f9", "f10", "f7"]

DEFAULTS = {
    "onboarded": False,
    "api_key_enc": "",
    "provider": "gemini",
    "gemini_key_enc": "",
    "gemini_model": "",
    "groq_key_enc": "",
    "groq_model": "",
    "or_key_enc": "",
    "or_model": "",
    "cf_account": "",
    "cf_key_enc": "",
    "cf_model": "@cf/moonshotai/kimi-k2.6",
    "mistral_key_enc": "",
    "mistral_model": "mistral-small-latest",
    "ollama_model": "",       # offline brain (a model installed in Ollama); also the backup when you're offline
    "personality": "pro",
    "skin": "core",
    "voice_name": "auto-female",  # a Windows voice name, or auto-female / auto-male
    "voice_rate": 2,    # Windows voice speed: -4 (slow) .. 4 (fast)
    "voice_engine": "edge",  # edge = Microsoft neural voices (free, online), natural = Gemini, windows = built-in
    "natural_voice": "Kore",
    "edge_voice": "warm",       # a key from voice.EDGE_VOICES, or a full voice id
    "edge_default_set": False,  # one-time: switch existing users over to the neural voice once
    "model": "claude-sonnet-5-5",
    "approval": "every",
    "voice_lang": "en-US",
    "speak_answers": True,
    "ptt_key": "left alt",
    "buddy_visible": True,
    "show_island": True,
    "island_pos": "center",
    "buddy_size": "medium",   # companion size: small / medium / large / xl
    "buddy_gap": "normal",    # distance from the mouse pointer: close / normal / far
    "narrate": True,
    "mini_mode": False,
    "stealth_mode": False,  # School mode: tiny corner dot, silent, blue cursor, no floating orb  # orb only shows while Tin is busy
    "daily_brief": True,
    "last_brief": None,
    "island_xy": None,
    "fast_brain": True,  # use Groq (very fast) for requests that don't need the screen
    "stt_engine": "gemini",  # gemini (accurate) or google (basic)
    "city": "Cairo",
    "country": "Egypt",
    "wake_word": False,  # read short progress lines aloud during multi-step tasks
    "accent": "blue",
    "light_mode": False,
    "instant_mic": True,
    "keep_listening": True,
    "error_helper": True,  # an "Explain this error" button next to error pop-ups
    "power_tips": True,    # battery / Wi-Fi heads-ups, and battery-saving mode when the battery is low
    "theme": "onyx",        # onyx / navy / midnight / ocean / graphite / plum
    "whisper_mode": False,
    "simple_mode": False,   # "explain like I'm 10"  # text-only answers (no voice)
    "learn_habits": True,
    "tips": True,           # "a faster way" tips (from Ctrl+V / Alt+Tab counts only)
    "prayer_nudges": True,  # 🕌 a quiet countdown on the bar 5 minutes before each prayer  # learn usual apps, words and corrections - always asks before using them
    "mic_device": "",  # the microphone to use ("" = Windows' default)  # after answering something you said, listen a few more seconds for a follow-up
    "tray_tip_shown": False,
    "start_hidden": False,  # keep the mic ready so the first words aren't cut off
    "start_with_windows": False,
}


# ---------- Windows DPAPI ----------
class _Blob(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]


def _to_blob(data: bytes) -> _Blob:
    buf = ctypes.create_string_buffer(data, len(data))
    return _Blob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))


def _from_blob(blob: _Blob) -> bytes:
    data = ctypes.string_at(blob.pbData, blob.cbData)
    ctypes.windll.kernel32.LocalFree(blob.pbData)
    return data


def _protect(data: bytes) -> bytes:
    if sys.platform != "win32":
        return data
    out = _Blob()
    inp = _to_blob(data)
    if not ctypes.windll.crypt32.CryptProtectData(
        ctypes.byref(inp), "NixBuddy", None, None, None, 0, ctypes.byref(out)
    ):
        raise OSError("Could not encrypt the API key")
    return _from_blob(out)


def _unprotect(data: bytes) -> bytes:
    if sys.platform != "win32":
        return data
    out = _Blob()
    inp = _to_blob(data)
    if not ctypes.windll.crypt32.CryptUnprotectData(
        ctypes.byref(inp), None, None, None, None, 0, ctypes.byref(out)
    ):
        raise OSError("Could not decrypt the API key")
    return _from_blob(out)


class Settings:
    def __init__(self):
        self.data = dict(DEFAULTS)
        self.forced = {}  # values overridden for this run only (safe mode); never saved
        self.load()

    def load(self):
        try:
            with open(SETTINGS_PATH, "r", encoding="utf-8") as f:
                self.data.update(json.load(f))
        except FileNotFoundError:
            pass
        except Exception:
            pass  # corrupted file: fall back to defaults

    def save(self):
        os.makedirs(APP_DIR, exist_ok=True)
        tmp = SETTINGS_PATH + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.data, f, indent=2)
        os.replace(tmp, SETTINGS_PATH)

    def __getitem__(self, k):
        if k in self.forced:
            return self.forced[k]
        return self.data.get(k, DEFAULTS.get(k))

    def get(self, k, default=None):
        v = self.forced[k] if k in self.forced else self.data.get(k, DEFAULTS.get(k))
        return default if v is None else v

    def __setitem__(self, k, v):
        self.forced.pop(k, None)  # changing it yourself ends the safe-mode override
        self.data[k] = v

    # ----- secrets (encrypted) -----
    def _get_secret(self, field):
        enc = self.data.get(field) or ""
        if not enc:
            return ""
        try:
            return _unprotect(base64.b64decode(enc)).decode("utf-8")
        except Exception:
            return ""

    def _set_secret(self, field, value):
        value = (value or "").strip()
        self.data[field] = base64.b64encode(_protect(value.encode("utf-8"))).decode("ascii") if value else ""

    @property
    def api_key(self) -> str:
        """Anthropic (Claude) key."""
        return self._get_secret("api_key_enc")

    @api_key.setter
    def api_key(self, value: str):
        self._set_secret("api_key_enc", value)

    @property
    def or_key(self) -> str:
        """OpenRouter key."""
        return self._get_secret("or_key_enc")

    @or_key.setter
    def or_key(self, value: str):
        self._set_secret("or_key_enc", value)

    @property
    def cf_key(self) -> str:
        """Cloudflare API token."""
        return self._get_secret("cf_key_enc")

    @cf_key.setter
    def cf_key(self, value: str):
        self._set_secret("cf_key_enc", value)

    # ----- generic access by provider -----
    _KEY_FIELD = {"anthropic": "api_key_enc", "openrouter": "or_key_enc", "cloudflare": "cf_key_enc",
                  "gemini": "gemini_key_enc", "groq": "groq_key_enc", "mistral": "mistral_key_enc"}
    _MODEL_FIELD = {"anthropic": "model", "openrouter": "or_model", "cloudflare": "cf_model",
                    "gemini": "gemini_model", "groq": "groq_model", "ollama": "ollama_model",
                    "mistral": "mistral_model"}
    NO_KEY = {"ollama"}  # runs on this PC: nothing to sign up for

    def key_for(self, provider):
        if provider in self.NO_KEY:
            return "local"
        return self._get_secret(self._KEY_FIELD[provider])

    def set_key_for(self, provider, value):
        if provider in self.NO_KEY:
            return
        self._set_secret(self._KEY_FIELD[provider], value)

    def model_for(self, provider):
        return self.data.get(self._MODEL_FIELD[provider]) or ""

    def set_model_for(self, provider, model):
        self.data[self._MODEL_FIELD[provider]] = model

    # ----- what the agent should use right now -----
    @property
    def active_key(self) -> str:
        p = self["provider"]
        if p == "cloudflare" and not self["cf_account"]:
            return ""
        return self.key_for(p)

    @property
    def active_model(self) -> str:
        return self.model_for(self["provider"])

    @property
    def has_key(self) -> bool:
        return bool(self.active_key)
