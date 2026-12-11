"""Voice: record from the mic, turn speech into text, and read answers aloud."""
import re
import threading
import time

SAMPLE_RATE = 16000


class Recorder:
    """Push-to-talk recorder.

    With keep_open=True the microphone stays ready and the last ~0.8 s of sound is kept in memory
    (and thrown away continually), so the first words aren't cut off when you press the key.
    Nothing is saved or sent unless you're holding the talk key."""

    PREROLL_BLOCKS = 8  # x 0.1 s

    def __init__(self, keep_open=False, device=""):
        import collections

        self.device = device or ""  # "" = Windows' default microphone
        self.dead_count = 0
        self.keep_open = keep_open
        self._frames = []
        self._ring = collections.deque(maxlen=self.PREROLL_BLOCKS)
        self._stream = None
        self._rec = False
        self.level = 0.0
        self._lock = threading.Lock()

    @property
    def recording(self):
        return self._rec

    def _ensure_stream(self):
        import sounddevice as sd

        if self._stream is not None:
            return

        def cb(indata, frames, t, status):
            self._last_cb = __import__("time").time()
            data = bytes(indata)
            if self._rec:
                try:
                    import numpy as np

                    a = np.frombuffer(data, dtype=np.int16).astype(np.float32)
                    self.level = min(1.0, float(np.sqrt(np.mean(a * a))) / 4000.0) if a.size else 0.0
                except Exception:
                    self.level = 0.0
            with self._lock:
                if self._rec:
                    self._frames.append(data)
                else:
                    self._ring.append(data)

        dev = None
        if self.device:
            try:  # the microphone chosen in Settings, if it's still connected (by index: names repeat per driver)
                ins = [(i, d["name"]) for i, d in enumerate(sd.query_devices()) if d.get("max_input_channels", 0) > 0]
                dev = next((i for i, n in ins if n == self.device), None)
                if dev is None:
                    dev = next((i for i, n in ins if self.device.lower() in n.lower()), None)
            except Exception:  # noqa: BLE001
                dev = None
        try:
            self._stream = sd.RawInputStream(samplerate=SAMPLE_RATE, channels=1, dtype="int16", device=dev,
                                             blocksize=SAMPLE_RATE // 10, callback=cb)
        except Exception:  # noqa: BLE001
            if dev is None:
                raise
            self._stream = sd.RawInputStream(samplerate=SAMPLE_RATE, channels=1, dtype="int16",
                                             blocksize=SAMPLE_RATE // 10, callback=cb)  # fall back to the default
        self._last_cb = __import__("time").time()
        self._stream.start()

    def warm(self):
        """Open the mic now so the talk key starts instantly."""
        self._ensure_stream()

    def _close(self):
        if self._stream is not None:
            try:
                self._stream.stop()
                self._stream.close()
            finally:
                self._stream = None
        with self._lock:
            self._ring.clear()

    def set_keep_open(self, on):
        self.keep_open = bool(on)
        if on:
            try:
                self._ensure_stream()
            except Exception:
                pass
        elif not self._rec:
            self._close()

    def set_device(self, name):
        name = name or ""
        if name != self.device:
            self.device = name
            if not self._rec:
                self._close()
                if self.keep_open:
                    try:
                        self._ensure_stream()
                    except Exception:  # noqa: BLE001
                        pass

    def start(self):
        if self._rec:
            return
        import time

        # a mic that stopped sending sound (unplugged, Bluetooth switched, Windows changed the default...)
        # is reopened instead of silently recording nothing
        if self._stream is not None and (not getattr(self._stream, "active", True)
                                         or time.time() - getattr(self, "_last_cb", time.time()) > 1.5):
            self._close()
        self._ensure_stream()
        with self._lock:
            self._frames = list(self._ring) if self.keep_open else []
            self._ring.clear()
            self._rec = True

    def snapshot(self) -> bytes:
        """Everything recorded so far, while still recording (for live words on the island)."""
        with self._lock:
            return b"".join(self._frames) if self._rec else b""

    def stop(self) -> bytes:
        if not self._rec:
            return b""
        import time

        time.sleep(0.25)  # catch the end of the last word too
        with self._lock:
            self._rec = False
            data = b"".join(self._frames)
            self._frames = []
        try:  # all silence (a dead mic): reopen it next time, and tell the caller
            import numpy as np

            a = np.frombuffer(data, dtype="<i2")
            silent = a.size == 0 or int(np.abs(a).max()) < 40
        except Exception:  # noqa: BLE001
            silent = False
        self.dead_count = self.dead_count + 1 if silent else 0
        if not self.keep_open or silent:
            self._close()
        return data

    @staticmethod
    def microphones():
        """Names of the microphones Windows has (for Settings)."""
        try:
            import sounddevice as sd

            hostapis = sd.query_hostapis()
            mme = next((i for i, h in enumerate(hostapis) if "MME" in h["name"]), None)
            out = []
            for d in sd.query_devices():
                if d.get("max_input_channels", 0) > 0 and (mme is None or d.get("hostapi") == mme):
                    if d["name"] not in out and "Sound Mapper" not in d["name"]:
                        out.append(d["name"])
            return out
        except Exception:  # noqa: BLE001
            return []


def _frame_levels(pcm, step):
    """Loudness (RMS) of each `step`-byte frame of 16-bit mono audio."""
    try:
        import numpy as np

        a = np.frombuffer(pcm, dtype="<i2").astype(np.float64).reshape(-1, step // 2)
        return [float(x) for x in np.sqrt((a * a).mean(axis=1))]
    except Exception:  # noqa: BLE001
        import array
        import sys

        a = array.array("h", pcm)
        if sys.byteorder == "big":
            a.byteswap()
        n = step // 2
        return [(sum(v * v for v in a[i:i + n]) / n) ** 0.5 for i in range(0, len(a) - n + 1, n)]


def trim_silence(pcm, frame_ms=30, pad_s=0.3):
    """Cut the quiet before and after what was said, so less audio goes to speech-to-text (faster).

    Returns b"" when the whole clip is silence (nothing to send at all). The threshold follows the
    room's own noise floor, and a gap of quiet inside the sentence is always kept."""
    step = int(SAMPLE_RATE * frame_ms / 1000) * 2
    if len(pcm) < step * 4:
        return pcm
    levels = _frame_levels(pcm[:len(pcm) - len(pcm) % step], step)
    if not levels:
        return pcm
    if max(levels) < 120:
        return b""  # nothing but silence
    floor = sorted(levels)[len(levels) // 5]
    thresh = max(250, floor * 2.5)
    loud = [i for i, lv in enumerate(levels) if lv >= thresh]
    if not loud:
        return pcm  # quiet speaker: keep everything rather than risk cutting words
    pad = int(pad_s * 1000 / frame_ms)
    first, last = max(0, loud[0] - pad), min(len(levels), loud[-1] + 1 + pad)
    return pcm[first * step:last * step]


# ---------------- cleaning up the recording before speech-to-text (noisy rooms, crowds) ----------------
def noise_ratio(pcm):
    """How noisy the recording is: quiet-part loudness / speech loudness (0 = silent room, ~0.5+ = crowd)."""
    try:
        import numpy as np

        step = int(SAMPLE_RATE * 0.03) * 2
        lv = np.array(_frame_levels(pcm[:len(pcm) - len(pcm) % step], step))
        if lv.size < 8:
            return 0.0
        return float(np.percentile(lv, 20) / max(1.0, np.percentile(lv, 95)))
    except Exception:  # noqa: BLE001
        return 0.0


def clean_speech(pcm):
    """Make your voice stand out for speech-to-text, using only numpy (no extra installs):
      1. cut low rumble (traffic, AC, desk bumps) below ~90 Hz
      2. spectral noise reduction: steady background noise is learned from the recording itself and turned down
      3. a "near voice" gate: moments much quieter than your own speech (people talking further away) are
         turned down, while your words stay untouched
      4. even out the volume (quiet mic or far from it)
    Mild on purpose - over-cleaning hurts recognition more than a little noise does."""
    try:
        import numpy as np
    except Exception:  # noqa: BLE001
        return pcm
    x = np.frombuffer(pcm, dtype="<i2").astype(np.float32) / 32768.0
    if x.size < SAMPLE_RATE // 2:
        return pcm
    n_fft, hop = 512, 128
    win = np.hanning(n_fft).astype(np.float32)
    pad = np.concatenate([np.zeros(n_fft, np.float32), x, np.zeros(n_fft, np.float32)])
    frames = 1 + (len(pad) - n_fft) // hop
    idx = np.arange(n_fft)[None, :] + hop * np.arange(frames)[:, None]
    spec = np.fft.rfft(pad[idx] * win, axis=1)
    mag = np.abs(spec)
    freqs = np.fft.rfftfreq(n_fft, 1.0 / SAMPLE_RATE)
    gain = np.ones_like(mag)
    gain[:, freqs < 90] = 0.0                                   # 1) rumble
    noise = np.percentile(mag, 15, axis=0)[None, :]            # 2) the steady noise in each pitch band
    g = 1.0 - 1.3 * noise / np.maximum(mag, 1e-9)
    g = np.clip(g, 0.18, 1.0)
    k = np.ones(5, np.float32) / 5                              # smooth over time (no "watery" sound)
    g = np.apply_along_axis(lambda c: np.convolve(c, k, mode="same"), 0, g)
    gain *= g
    speech_band = (freqs >= 250) & (freqs <= 3800)              # 3) near-voice gate
    e = np.sqrt((mag[:, speech_band] ** 2).mean(axis=1))
    ref = np.percentile(e, 90) if e.size else 0.0
    if ref > 0:
        rel = e / ref
        fg = np.clip((rel - 0.12) / 0.23, 0.25, 1.0)            # under ~12% of your level -> x0.25
        fg = np.convolve(fg, np.ones(9) / 9, mode="same")        # smooth, so word edges aren't clipped
        gain *= fg[:, None]
    out_frames = np.fft.irfft(spec * gain, n=n_fft, axis=1) * win
    y = np.zeros(len(pad), np.float32)
    norm = np.zeros(len(pad), np.float32)
    for i in range(frames):                                     # overlap-add
        y[i * hop:i * hop + n_fft] += out_frames[i]
        norm[i * hop:i * hop + n_fft] += win * win
    y = (y / np.maximum(norm, 1e-6))[n_fft:n_fft + x.size]
    peak = float(np.max(np.abs(y))) or 1.0                      # 4) volume
    y = y * min(12.0, 0.7 / peak)
    return (np.clip(y, -1, 1) * 32767).astype("<i2").tobytes()


# things Whisper "hears" in noise or silence that nobody said
_HALLUCINATIONS = {"thank you", "thank you.", "thanks for watching", "thanks for watching!", "thank you for watching",
                   "you", "bye", "bye.", "so", "okay", "شكرا", "شكرا.", "شكراً", "اشتركوا في القناة",
                   "ترجمة نانسي قنقر", "سبحان الله", "موسيقى", "[music]", "(music)"}
# YouTube-outro phrases Whisper invents from video sound / noise (matched anywhere in a short result)
_YT_PHANTOMS = ("subscribe", "thanks for watching", "thank you for watching", "see you in the next video",
                "see you next time", "like and share", "hit the bell", "the channel", "اشترك", "القناة",
                "لا تنسوا", "شكرا للمشاهدة", "شكراً للمشاهدة")


def _bump(kind):
    try:
        import usage

        usage.bump(kind)
    except Exception:
        pass


def _wav(pcm):
    import io
    import wave

    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SAMPLE_RATE)
        w.writeframes(pcm)
    return buf.getvalue()


_STT_REST_UNTIL = 0.0


def _clean_transcript(out):
    """Remove subtitle-style timestamps and 'nothing said' markers that the model sometimes adds."""
    import re as _re

    out = (out or "").strip().strip('"')
    # drop leading/standalone time codes like "00:00:00 - 00:00:02" or "[00:12]"
    out = _re.sub(r"^\s*[\[(]?\d{1,2}:\d{2}(?::\d{2})?[\])]?\s*[-–>]*\s*(?:\d{1,2}:\d{2}(?::\d{2})?)?\s*[\])]?",
                  "", out).strip()
    out = _re.sub(r"\b\d{1,2}:\d{2}:\d{2}\b", "", out).strip(" -–\t")
    if _re.fullmatch(r"[\d:.\s\-\[\]()]*|\(?(silence|no speech|inaudible|music|background noise)\)?\.?",
                     out, _re.I):
        return ""
    if out.lower().strip(" .!") in {h.strip(" .!") for h in _HALLUCINATIONS} or "نانسي قنقر" in out:
        return ""  # a "phantom" phrase from background noise, not you
    low = out.lower()
    if len(out.split()) <= 12 and any(p in low for p in _YT_PHANTOMS):
        return ""  # a YouTube-style outro: video sound or noise, not you
    if _re.search(r"\b(write|written) (in )?english( (words|letters))?\b|english letters|arabic letters", out, _re.I) \
            and len(out.split()) <= 6:
        return ""  # an echo of an old instruction, not something you said
    return out


def _my_words():
    """Names and terms you taught Tin (so they're heard and spelled right)."""
    try:
        import learn

        return [w for w in learn.vocab_words() if w][:60]
    except Exception:  # noqa: BLE001
        return []


def _langs(language):
    """'en-US+ar-EG' -> ['en', 'ar']"""
    return [c.split("-")[0].lower() for c in (language or "en-US").split("+") if c] or ["en"]


def _lang_rule(language):
    """The sentence that tells speech-to-text which language(s) to expect."""
    names = {"en": "English", "ar": "Egyptian Arabic", "fr": "French", "de": "German", "es": "Spanish",
             "it": "Italian", "tr": "Turkish", "hi": "Hindi", "ur": "Urdu", "zh": "Chinese"}
    ls = _langs(language)
    if len(ls) == 1:
        n = names.get(ls[0], ls[0])
        return (f"The speaker ONLY speaks {n}. Write every word in {n}"
                + (" (Latin letters) - never write Arabic letters; if a word sounds unclear, write the English word "
                   "it most likely is." if ls[0] == "en" else "."))
    return ("The speaker mixes " + " and ".join(names.get(x, x) for x in ls) + ": write each word in its own language "
            "(English words in English letters).")


def transcribe_gemini(pcm, key, models, language="en-US"):
    """Speech to text with Gemini: much better with names, mixed languages and technical words."""
    import base64

    import httpx

    body = {
        "contents": [{"parts": [
            {"inline_data": {"mime_type": "audio/wav", "data": base64.b64encode(_wav(pcm)).decode("ascii")}},
            {"text": "Transcribe exactly what the MAIN speaker says - the person closest to the microphone, "
                     "talking to a desktop assistant called Tin. There may be other people, a TV or a crowd in the "
                     "background: ignore all background voices and noise completely. " + _lang_rule(language) + " Output ONLY "
                     "their words - no timestamps, no speaker labels, no quotes, no notes. If the main speaker says "
                     "nothing, output nothing." + (" Names and terms they often use (spell them exactly like this): "
                                                   + ", ".join(_my_words()) + "." if _my_words() else "")}]}],
        "generationConfig": {"temperature": 0, "maxOutputTokens": 2048},
    }
    import time as _time

    global _STT_REST_UNTIL
    if _time.time() < _STT_REST_UNTIL:
        raise RuntimeError("Gemini listening is resting (free limit reached)")
    last = None
    busy = 0
    tried = [m for m in dict.fromkeys(models) if m][:1]  # one try only: a slow model must not hold up listening
    for m in tried:
        try:
            import net  # (one shared, already-open connection: no new handshake each time)

            r = net.post(f"https://generativelanguage.googleapis.com/v1beta/models/{m}:generateContent",
                         headers={"x-goog-api-key": key}, json=body, timeout=httpx.Timeout(6, connect=4))
        except httpx.HTTPError as e:
            last = e
            continue
        if r.status_code != 200:
            last = RuntimeError(f"{r.status_code}")
            busy += r.status_code in (429, 503)
            if busy == len(tried):  # all out of quota / busy: use Google's basic service for 15 minutes
                _STT_REST_UNTIL = _time.time() + 15 * 60
            continue
        parts = (((r.json().get("candidates") or [{}])[0].get("content") or {}).get("parts") or [])
        _bump("listen")
        out = "".join(p.get("text", "") for p in parts if not p.get("thought")).strip()
        return _clean_transcript(out)
    raise last or RuntimeError("no model")


_GROQ_REST_UNTIL = 0.0


def transcribe_groq(pcm, key, language="", live=False):
    """Speech to text with Whisper on Groq: free, very fast, and it hears which language you speak - English,
    Arabic (Egyptian too) or a mix - instead of forcing one language."""
    import time as _time

    import httpx

    global _GROQ_REST_UNTIL
    if _time.time() < _GROQ_REST_UNTIL:
        raise RuntimeError("Groq listening is resting (free limit reached)")
    # Whisper treats the prompt as "what was said just before" - so give it words it may hear, never an
    # instruction (it used to copy "write English" from the old instruction into short commands).
    ls = _langs(language)
    hint = "Tin, open Word, open Excel, Outlook, Chrome, WhatsApp, PowerPoint, PDF."
    if "ar" in ls:
        hint += " افتح الوورد."
    if _my_words():
        hint += " " + ", ".join(_my_words()[:40]) + "."
    lang_field = {"language": ls[0]} if len(ls) == 1 else {}  # one language: Whisper doesn't guess (no Arabic surprises)
    last = None
    for model in (("whisper-large-v3-turbo",) if live else ("whisper-large-v3-turbo", "whisper-large-v3")):
        try:
            import net

            r = net.post("https://api.groq.com/openai/v1/audio/transcriptions",
                           headers={"Authorization": f"Bearer {key}"},
                           files={"file": ("speech.wav", _wav(pcm), "audio/wav")},
                           data={"model": model, "response_format": "json", "temperature": "0", "prompt": hint,
                                 **lang_field},
                           timeout=httpx.Timeout(15, connect=6))
        except httpx.HTTPError as e:
            last = e
            continue
        if r.status_code == 429:
            last = RuntimeError("429")
            continue
        if r.status_code in (401, 403):  # key disabled / blocked: don't keep asking (and waiting) every time
            _GROQ_REST_UNTIL = _time.time() + 30 * 60
            raise RuntimeError(f"Groq refused ({r.status_code}) - check the Groq key")
        if r.status_code != 200:
            last = RuntimeError(f"{r.status_code} {r.text[:120]}")
            continue
        _bump("listen")
        return _clean_transcript((r.json().get("text") or "").strip())
    if str(last).startswith("429") and not live:  # (live words just stop; real listening keeps Groq)
        _GROQ_REST_UNTIL = _time.time() + 10 * 60
    raise last or RuntimeError("no model")


def transcribe(pcm: bytes, language: str, gemini_key=None, gemini_models=(), groq_key=None) -> str:
    """Speech to text: Groq Whisper first (fastest, detects the language), then Gemini, then Google's free
    service (which only understands the one language set in Settings)."""
    if len(pcm) < SAMPLE_RATE * 2 * 0.4:  # under 0.4 s: nothing said
        return ""
    noisy = noise_ratio(pcm) > 0.18
    if noisy and gemini_key and not groq_key:  # noisy room and no Groq: Gemini can follow only YOUR voice
        try:
            out = transcribe_gemini(pcm, gemini_key, list(gemini_models), language)
            if out:
                return out
        except Exception:
            pass
    try:
        pcm = clean_speech(pcm)  # turn background noise and far-away voices down
    except Exception:
        pass
    if groq_key:
        try:
            return transcribe_groq(pcm, groq_key, language)
        except Exception:
            pass  # try Gemini / Google below
    if gemini_key:
        try:
            return transcribe_gemini(pcm, gemini_key, list(gemini_models), language)
        except Exception:
            pass  # fall back to Google below
    import speech_recognition as sr

    audio = sr.AudioData(pcm, SAMPLE_RATE, 2)
    try:
        return _clean_transcript(sr.Recognizer().recognize_google(audio, language=(language or "en-US").split("+")[0]))
    except sr.UnknownValueError:
        return ""
    except sr.RequestError as e:
        raise RuntimeError(f"Speech service not reachable: {e}")


class Speaker:
    """Reads text aloud with the voices installed in Windows. Use from the main (UI) thread."""

    LANG_IDS = {"en": 0x09, "ar": 0x01, "fr": 0x0C}
    # Calm, assistant-like voices first (British/Irish accents), then other good defaults.
    PREFERRED = {
        "female": ["Emily", "Hazel", "Libby", "Sonia", "Susan", "Aria", "Jenny", "Zira"],
        "male": ["George", "Ryan", "Sean", "Thomas", "Guy", "David", "Mark"],
    }
    AUTO = {"": "female", "auto-female": "female", "auto-male": "male"}

    def __init__(self):
        self._voice = None
        self._tokens = {}  # name -> token
        self._lang_of = {}  # name -> primary language id
        self._gender = {}  # name -> "female" / "male"
        try:
            import comtypes.client

            self._voice = comtypes.client.CreateObject("SAPI.SpVoice")
            tokens = self._voice.GetVoices()
            for i in range(tokens.Count):
                tok = tokens.Item(i)
                name = tok.GetDescription()
                self._tokens[name] = tok
                try:
                    self._gender[name] = (tok.GetAttribute("Gender") or "").lower()
                except Exception:
                    self._gender[name] = ""
                try:
                    self._lang_of[name] = int(tok.GetAttribute("Language").split(";")[0], 16) & 0x3FF
                except Exception:
                    self._lang_of[name] = 0x09
        except Exception:
            self._voice = None

    @property
    def available(self):
        return self._voice is not None

    def voices(self):
        """Names of installed voices, e.g. 'Microsoft George - English (United Kingdom)'."""
        return sorted(self._tokens)

    def has_voice_for(self, language: str) -> bool:
        return self.LANG_IDS.get(language[:2]) in self._lang_of.values()

    def default_voice(self, gender="female"):
        english = [n for n in self._tokens if self._lang_of.get(n) == 0x09]
        for pref in self.PREFERRED.get(gender, []):
            for n in english:
                if pref.lower() in n.lower():
                    return n
        same = [n for n in english if self._gender.get(n) == gender]
        if same:
            return same[0]
        return english[0] if english else (self.voices()[0] if self._tokens else "")

    def _pick(self, text, language, voice_name):
        if _looks_arabic(text) or (language.startswith("ar") and not voice_name):
            for n, lang in self._lang_of.items():
                if lang == 0x01:
                    return n
        if voice_name in self._tokens:
            return voice_name
        return self.default_voice(self.AUTO.get(voice_name, "female"))

    def speak(self, text: str, language: str = "en-US", voice_name: str = "", rate: int = 0):
        if not self._voice or not text:
            return
        try:
            name = self._pick(text, language, voice_name)
            if name:
                self._voice.Voice = self._tokens[name]
            self._voice.Rate = max(-10, min(10, int(rate)))
            self._voice.Speak(text, 1 | 2)  # async + cut off anything already playing
        except Exception:
            pass

    def stop(self):
        if self._voice:
            try:
                self._voice.Speak("", 1 | 2)
            except Exception:
                pass


def speakable(text):
    """Text ready to be read aloud: no markdown symbols, links, code or emoji - just words and punctuation."""
    t = text or ""
    t = re.sub(r"```.*?```", " ", t, flags=re.S)
    t = re.sub(r"https?://\S+", "a link", t)
    t = re.sub(r"[*_`#>|~]+", " ", t)
    t = re.sub(r"^\s*[-•]\s+", "", t, flags=re.M)
    t = re.sub(r"[\U0001F000-\U0001FFFF\u2600-\u27BF\u2B00-\u2BFF\uFE0F]", " ", t)  # emoji / symbols
    t = re.sub(r"\s+", " ", t).strip()
    return t if re.search(r"\w", t) else ""


def _log_voice(what, e):
    try:
        import logging

        logging.getLogger("nix").warning("%s: %s", what, e)
    except Exception:  # noqa: BLE001
        pass


def _looks_arabic(text):
    return any("؀" <= c <= "ۿ" for c in text)


# ---------------- edge voice (Microsoft neural voices - free, online, no key) ----------------
# These are the same natural voices the Edge browser's "Read aloud" uses. They sound far better
# than the classic Windows voices and need no API key. They do need the `edge-tts` package and an
# internet connection; if either is missing we quietly fall back to the Windows voice.

EDGE_VOICES = {
    "warm":    "en-US-AvaMultilingualNeural",     # friendly female (default) - speaks English AND Arabic
    "guy":     "en-US-AndrewMultilingualNeural",  # calm male - English AND Arabic, even mixed in one sentence
    "aria":    "en-US-AriaNeural",      # clear US female
    "jenny":   "en-US-JennyNeural",     # assistant-style US female
    "sonia":   "en-GB-SoniaNeural",     # British female
    "ryan":    "en-GB-RyanNeural",      # British male
    "ar":      "ar-EG-SalmaNeural",     # Egyptian Arabic female
    "ar-male": "ar-EG-ShakirNeural",    # Egyptian Arabic male
}
EDGE_DEFAULT = "en-US-AvaMultilingualNeural"


_STREAM_OK = None
_INSTALLING = False


def stream_ok():
    """True when the smooth streaming player can be used (sounddevice + soundfile). If soundfile is missing,
    it is installed quietly in the background once (about 1 MB) - until then the older player is used."""
    global _STREAM_OK, _INSTALLING
    if _STREAM_OK:
        return True
    try:
        import sounddevice  # noqa: F401
        import soundfile as _sf

        _STREAM_OK = "MP3" in _sf.available_formats()
    except Exception:  # noqa: BLE001
        _STREAM_OK = False
        if not _INSTALLING:
            _INSTALLING = True
            threading.Thread(target=_install_soundfile, daemon=True).start()
    return bool(_STREAM_OK)


def _install_soundfile():
    global _STREAM_OK
    try:
        import os
        import subprocess
        import sys

        exe = sys.executable
        cand = os.path.join(os.path.dirname(exe), "python.exe")
        if os.path.exists(cand):
            exe = cand
        subprocess.run([exe, "-m", "pip", "install", "soundfile", "--quiet", "--disable-pip-version-check"],
                       timeout=300, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        import importlib

        importlib.invalidate_caches()
        _STREAM_OK = None  # check again next time
    except Exception as e:  # noqa: BLE001
        _log_voice("couldn't install soundfile", e)


_DEVICE_LOCK = threading.Lock()
_CURRENT = [None]


def _wait_previous(me):
    """(holding _DEVICE_LOCK) If another player still owns the sound device, ask it to stop and wait briefly for its
    own thread to close it."""
    prev = _CURRENT[0]
    if prev is None or prev is me:
        return
    prev.stopped = True
    _DEVICE_LOCK.release()
    try:
        t0 = time.time()
        while not getattr(prev, "closed", False) and time.time() - t0 < 0.6:
            time.sleep(0.01)
    finally:
        _DEVICE_LOCK.acquire()


_ACTIVE = [0]
_ACTIVE_LOCK = threading.Lock()


def _track(fn):
    """Run fn counting it as 'Tin is talking' (from making the sound until it has finished playing)."""
    def run():
        with _ACTIVE_LOCK:
            _ACTIVE[0] += 1
        try:
            fn()
        finally:
            with _ACTIVE_LOCK:
                _ACTIVE[0] -= 1
    return run


def talking():
    """True while a voice is being made or played - so the mic doesn't open (and cut it off) too soon."""
    return _ACTIVE[0] > 0


class StreamPlayer:
    """Plays an mp3 while it is still arriving: decodes what has come so far and feeds the sound card.
    Starts as soon as ~0.2 s of sound is ready; quiet gaps (never clicks) if the internet is slow."""

    def __init__(self, rate=24000):
        import collections

        self.rate = rate
        self.buf = collections.deque()
        self.cur = None
        self.pos = 0
        self.queued = 0
        self.played = 0
        self.lock = threading.Lock()
        self.stopped = False
        self.done = False
        self.error = None
        self.stream = None

    def stop(self):
        """Only raises a flag: the player's own thread stops and closes the sound device (stopping it from two
        threads at once can crash the whole app on Windows)."""
        self.stopped = True

    def _cb(self, out, frames, _t, _status):
        o = out[:, 0]
        if self.stopped:
            o[:] = 0
            import sounddevice as sd

            raise sd.CallbackStop
        i = 0
        with self.lock:
            while i < frames:
                if self.cur is None or self.pos >= len(self.cur):
                    if not self.buf:
                        break
                    self.cur, self.pos = self.buf.popleft(), 0
                n = min(frames - i, len(self.cur) - self.pos)
                o[i:i + n] = self.cur[self.pos:self.pos + n]
                self.pos += n
                i += n
            self.played += i
        if i < frames:
            o[i:] = 0
        if self.done and i == 0 and not self.buf:
            import sounddevice as sd

            raise sd.CallbackStop

    def _push(self, samples):
        if len(samples):
            with self.lock:
                self.buf.append(samples)
            self.queued += len(samples)

    def play_pcm(self, samples, on_started=None):
        """Play finished sound (int16 numpy) and wait - opened, stopped and closed by this one thread."""
        import sounddevice as sd

        try:
            self._push(samples)
            self.done = True
            with _DEVICE_LOCK:
                _wait_previous(self)
                if self.stopped:
                    return False
                self.stream = sd.OutputStream(samplerate=self.rate, channels=1, dtype="int16", callback=self._cb,
                                              latency="high")
                self.stream.start()
                _CURRENT[0] = self
            if on_started:
                on_started()
            while not self.stopped and self.stream is not None and self.stream.active:
                time.sleep(0.03)
            return not self.stopped
        finally:
            self._close()

    def run_edge(self, text, voice_id, rate_str, owner, gen, on_started, tries=3):
        """Download + play. Returns False if nothing could be played (so the caller can fall back)."""
        try:
            return self._run_edge(text, voice_id, rate_str, owner, gen, on_started, tries)
        finally:
            self._close()  # whatever happened, this thread closes its own sound stream

    def _run_edge(self, text, voice_id, rate_str, owner, gen, on_started, tries=3):
        import asyncio
        import io

        import sounddevice as sd
        import soundfile as sf

        data = bytearray()
        words = []
        state = {"decoded": 0, "last": 0.0}

        def decode(final=False):
            try:
                a, _sr = sf.read(io.BytesIO(bytes(data)), dtype="int16")
            except Exception:  # noqa: BLE001
                return
            if a.ndim > 1:
                a = a[:, 0]
            upto = len(a) if final else max(0, len(a) - 1152)  # the last frame may still be incomplete
            if upto > state["decoded"]:
                self._push(a[state["decoded"]:upto].copy())
                state["decoded"] = upto

        def maybe_start():
            if self.stream is None and not self.stopped and (self.queued >= self.rate * 0.22 or self.done):
                if not self.queued:
                    return
                with _DEVICE_LOCK:  # one sound stream at a time, opened/closed by one thread each
                    _wait_previous(self)
                    if self.stopped:
                        return
                    self.stream = sd.OutputStream(samplerate=self.rate, channels=1, dtype="int16",
                                                  callback=self._cb, latency="high")
                    self.stream.start()
                    _CURRENT[0] = self
                on_started(max(1.0, len(text) / 14.0))

        async def go(vid, rs):
            import edge_tts

            try:
                com = edge_tts.Communicate(text, vid, rate=rs, boundary="WordBoundary", connect_timeout=6,
                                           receive_timeout=20)
            except TypeError:
                com = edge_tts.Communicate(text, vid, rate=rs)
            agen = com.stream()
            try:
                async for chunk in agen:
                    if self.stopped or gen != owner._gen:
                        return
                    await on_chunk(chunk)
            finally:
                try:
                    await agen.aclose()  # close the connection properly (no "Unclosed client session")
                except Exception:  # noqa: BLE001
                    pass

        async def on_chunk(chunk):
            if True:
                if chunk.get("type") == "audio":
                    data.extend(chunk["data"])
                    now = time.time()
                    if now - state["last"] > 0.08 or self.stream is None:
                        state["last"] = now
                        decode()
                        maybe_start()
                elif chunk.get("type") == "WordBoundary":
                    words.append((chunk.get("offset", 0) / 1e7, chunk.get("text", "")))
                    owner.last_words = list(words)

        loop = asyncio.new_event_loop()
        try:
            tries = [(voice_id, rate_str), (voice_id, rate_str),
                     (EDGE_VOICES["ar"] if _looks_arabic(text) else EDGE_DEFAULT, "+0%")][:max(1, tries)]
            for n, (vv, rr) in enumerate(tries):
                if self.stopped or gen != owner._gen:
                    return True
                try:
                    loop.run_until_complete(go(vv, rr))
                    break
                except Exception as e:  # noqa: BLE001
                    self.error = e
                    if data:  # it broke half-way: play what came
                        break
                    if n == len(tries) - 1:
                        return False
                    time.sleep(0.15)
        finally:
            loop.close()
        if self.stopped or gen != owner._gen:
            return True
        decode(final=True)
        self.done = True
        if not self.queued:
            return False
        try:
            maybe_start()
            while not self.stopped and gen == owner._gen and self.stream is not None and self.stream.active:
                time.sleep(0.03)
        except Exception as e:  # noqa: BLE001
            self.error = e
            return self.played > 0
        finally:
            self._close()
        return True

    def _close(self):
        """Stop + close the sound stream - always from this player's own thread."""
        with _DEVICE_LOCK:
            st, self.stream = self.stream, None
            if st is not None:
                try:
                    if st.active:
                        st.abort()
                except Exception:  # noqa: BLE001
                    pass
                try:
                    st.close()
                except Exception:  # noqa: BLE001
                    pass
            if _CURRENT[0] is self:
                _CURRENT[0] = None
        self.closed = True


class EdgeVoice:
    """Speaks with Microsoft's neural voices via edge-tts. speak() returns at once; audio plays in
    the background and is played through Windows' own media player (MCI) so no audio library is needed."""

    def __init__(self):
        self._gen = 0
        self._alias = None
        self.reason = ""
        self.last_words = []
        try:
            import edge_tts  # noqa: F401
            self.available = True
        except Exception:
            self.available = False
            self.reason = "edge-tts not installed"

    @staticmethod
    def pick_voice(name, text=""):
        if not name:
            v = EDGE_DEFAULT
        elif "neural" in name.lower():   # already a full voice id
            v = name
        else:
            v = EDGE_VOICES.get(name.lower(), EDGE_DEFAULT)
        if _looks_arabic(text) and "multilingual" not in v.lower() and not v.lower().startswith("ar-"):
            return EDGE_VOICES["ar"]  # (an English-only voice can't read Arabic)
        return v

    def _mci(self, cmd):
        import ctypes
        return ctypes.windll.winmm.mciSendStringW(cmd, None, 0, None)

    def speak(self, text, voice="", rate=0, on_start=None, on_fail=None, quick=False):
        """on_start(seconds) the moment audio really starts; on_fail() if it couldn't speak.
        quick: one try only (short "Clicking X" notes while working - not worth waiting for retries).
        Streams: playing starts ~0.2 s after the first sound arrives, while the rest is still downloading, in one
        piece (no gaps between sentences). self.last_words has every word's start time, measured from
        self.started_at (for captions that appear exactly as each word is said)."""
        if self.available and text and stream_ok():
            self.stop()
            self._gen += 1
            gen = self._gen
            t = speakable(text)
            if not t:
                if on_fail:
                    on_fail()
                return
            v = self.pick_voice(voice, t)
            pct = max(-40, min(40, int(rate) * 8))
            rate_str = f"{'+' if pct >= 0 else ''}{pct}%"
            self.last_words = []
            self.started_at = None
            player = StreamPlayer(24000)
            self._player = player

            def started(est):
                self.started_at = time.time()
                if on_start and gen == self._gen:
                    on_start(est)

            def work():
                ok = player.run_edge(t, v, rate_str, self, gen, started, tries=1 if quick else 3)
                if not ok and gen == self._gen:
                    self.last_fail = time.time()
                    _log_voice("edge voice failed" + (" (quick note)" if quick else ""), player.error)
                    if on_fail:
                        on_fail()  # (the service answered with no sound: the older player would fail too)
            threading.Thread(target=_track(work), daemon=True).start()
            return
        if quick and time.time() - getattr(self, "last_fail", 0) < 90:
            return
        self._speak_mci(text, voice, rate, on_start, on_fail)

    def _speak_mci(self, text, voice="", rate=0, on_start=None, on_fail=None):
        """Older player (Windows MCI): each part is a finished mp3 file. The next part is opened while the
        current one plays, so there's (almost) no gap between them."""
        if not self.available or not text:
            if on_fail:
                on_fail()
            return
        self.stop()
        self._gen += 1
        gen = self._gen
        text = speakable(text)
        if not text:
            if on_fail:
                on_fail()
            return
        v = self.pick_voice(voice, text)
        pct = max(-40, min(40, int(rate) * 8))      # app rate (-5..5) -> edge percent
        rate_str = f"{'+' if pct >= 0 else ''}{pct}%"
        first, rest = _split_first(text)
        if rest and not re.search(r"\w", rest):
            first, rest = text, ""
        parts = [first] + ([rest] if rest else [])
        results = {}

        def synth(i, t):
            import asyncio
            import os
            import tempfile

            path = os.path.join(tempfile.gettempdir(), f"tin_edge_{gen}_{i}.mp3")
            words = []
            try:
                import edge_tts

                async def _save(voice_id=v, rate_s=rate_str):
                    words.clear()
                    try:
                        com = edge_tts.Communicate(t, voice_id, rate=rate_s, boundary="WordBoundary",
                                                   connect_timeout=6, receive_timeout=20)
                    except TypeError:  # (older edge-tts)
                        com = edge_tts.Communicate(t, voice_id, rate=rate_s)
                    with open(path, "wb") as f:
                        async for chunk in com.stream():
                            if chunk.get("type") == "audio":
                                f.write(chunk["data"])
                            elif chunk.get("type") == "WordBoundary":
                                words.append((chunk.get("offset", 0) / 1e7, chunk.get("text", ""),
                                              chunk.get("duration", 0) / 1e7))

                loop = asyncio.new_event_loop()
                try:
                    tries = [(v, rate_str), (v, rate_str),  # the voice service sometimes just sends nothing: retry
                             (EDGE_VOICES["ar"] if _looks_arabic(t) else EDGE_DEFAULT, "+0%")]
                    for n, (vv, rr) in enumerate(tries):
                        try:
                            loop.run_until_complete(_save(vv, rr))
                            break
                        except Exception as e1:  # noqa: BLE001
                            if n == len(tries) - 1:
                                raise
                            _log_voice(f"edge voice retry {n + 1} ({vv}) for {t[:50]!r}", e1)
                            time.sleep(0.15)
                finally:
                    loop.close()
                if not os.path.exists(path) or os.path.getsize(path) < 256:
                    raise RuntimeError("no audio")
                results[i] = (path, words)
            except Exception as e:  # noqa: BLE001
                results[i] = e
                _log_voice(f"edge voice failed for {t[:60]!r}", e)

        def length(words, t):
            if words:
                st, _w, du = words[-1]
                return st + du + 0.35
            return len(t) / 15.0

        def work():
            import os

            threads = [threading.Thread(target=synth, args=(i, t), daemon=True) for i, t in enumerate(parts)]
            for th in threads:
                th.start()
            threads[0].join(30)
            r0 = results.get(0)
            if not isinstance(r0, tuple):
                self.last_fail = time.time()
                if gen == self._gen and on_fail:
                    on_fail()
                return
            secs0 = length(r0[1], parts[0])
            total = secs0 + (len(parts[1]) / 15.0 if len(parts) > 1 else 0)
            self.last_words = []
            opened = set()

            def open_part(i):
                r = results.get(i)
                if isinstance(r, tuple) and i not in opened:
                    self._mci(f'open "{r[0]}" type mpegvideo alias tin{gen}_{i}')
                    opened.add(i)
            try:
                t0 = None
                for i in range(len(parts)):
                    if gen != self._gen:
                        return
                    if i > 0:
                        threads[i].join(30)
                    r = results.get(i)
                    if not isinstance(r, tuple):
                        return
                    open_part(i)
                    alias = f"tin{gen}_{i}"
                    self._alias = alias
                    self._mci(f"play {alias}")
                    now = time.time()
                    if t0 is None:
                        t0 = now
                        self.started_at = now
                        if on_start:
                            on_start(max(1.0, total))
                    base = now - t0  # captions: each word at the time its part really started
                    self.last_words = self.last_words + [(base + st, w) for st, w, _d in r[1]]
                    if i + 1 < len(parts):  # get the next part ready while this one plays
                        threads[i + 1].join(0.01)
                        if isinstance(results.get(i + 1), tuple):
                            open_part(i + 1)
                    self._wait_mci(alias, gen)
                    self._mci(f"close {alias}")
            finally:
                for i in range(len(parts)):
                    r = results.get(i)
                    if isinstance(r, tuple):
                        try:
                            os.remove(r[0])
                        except Exception:  # noqa: BLE001
                            pass

        threading.Thread(target=work, daemon=True).start()

    def _wait_mci(self, alias, gen):
        import ctypes

        buf = ctypes.create_unicode_buffer(32)
        while gen == self._gen:
            buf.value = ""
            ctypes.windll.winmm.mciSendStringW(f"status {alias} mode", buf, 32, None)
            if buf.value not in ("playing", "seeking", "not ready", ""):
                return
            if buf.value == "":
                time.sleep(0.02)
                buf.value = ""
                ctypes.windll.winmm.mciSendStringW(f"status {alias} mode", buf, 32, None)
                if buf.value == "":
                    return
            time.sleep(0.015)

    def stop(self):
        self._gen += 1
        p = getattr(self, "_player", None)
        if p is not None:
            p.stop()
            self._player = None
        if self._alias:
            try:
                self._mci(f"stop {self._alias}")
                self._mci(f"close {self._alias}")
            except Exception:
                pass
            self._alias = None


# ---------------- natural voice (Gemini text-to-speech, free with a Gemini key) ----------------
GEMINI_TTS_MODELS = ["gemini-3.8-flash-lite-tts", "gemini-3.8-flash-tts", "gemini-3.1-flash-tts-preview",
                     "gemini-2.5-flash-preview-tts"]
# (name, description) - Gemini's built-in voices
NATURAL_VOICES = [
    ("Kore", "Kore - calm, confident (female)"),
    ("Aoede", "Aoede - light, friendly (female)"),
    ("Zephyr", "Zephyr - bright (female)"),
    ("Leda", "Leda - young, clear (female)"),
    ("Charon", "Charon - steady, informative (male)"),
    ("Orus", "Orus - firm (male)"),
    ("Puck", "Puck - upbeat (male)"),
    ("Fenrir", "Fenrir - energetic (male)"),
]
TTS_RATE = 24000


def _smooth(pcm):
    """Fade in/out and pad with silence so playback doesn't click or cut off at the end."""
    import numpy as np

    if len(pcm) % 2:
        pcm = pcm[:-1]
    a = np.frombuffer(pcm, dtype=np.int16).astype(np.float32)
    n_in, n_out = min(len(a), int(TTS_RATE * 0.01)), min(len(a), int(TTS_RATE * 0.06))
    if n_in:
        a[:n_in] *= np.linspace(0.0, 1.0, n_in)
    if n_out:
        a[-n_out:] *= np.linspace(1.0, 0.0, n_out)
    pad = np.zeros(int(TTS_RATE * 0.25), dtype=np.float32)
    return np.concatenate([a, pad]).astype(np.int16)


def _split_first(text):
    """Split off the first sentence (if the text is long enough to be worth it)."""
    import re as _re
    text = text.strip()
    if len(text) < 90:
        return text, ""
    m = _re.search(r"[.!?\u061f](\s+)", text[25:])
    if not m:
        return text, ""
    cut = 25 + m.end()
    return text[:cut].strip(), text[cut:].strip()


class NaturalVoice:
    """Speaks with Gemini's natural voices. speak() returns immediately; audio plays in the background."""

    def __init__(self):
        self._gen = 0
        self._model_ok = None  # remember the TTS model that works
        self.last_words = []    # [(seconds from started_at, word)] - for captions in time with the voice
        self.started_at = None

    @staticmethod
    def _word_times(text, secs, offset=0.0):
        """Gemini's voice doesn't say when each word is spoken, so spread the words over the real length of the
        audio, weighted by letters (long words take longer) - close enough that each word shows as it's said."""
        words = (text or "").split()
        if not words or secs <= 0:
            return []
        lead = min(0.12, secs * 0.05)  # the short fade-in before the first word
        span = max(0.1, secs - lead - 0.15)
        total = sum(len(w) + 1 for w in words)
        out, acc = [], 0
        for w in words:
            out.append((offset + lead + span * acc / total, w))
            acc += len(w) + 1
        return out

    def stop(self):
        """Only raises a flag - the playing thread itself stops and closes the sound (stopping sound from another
        thread is what crashed Tin)."""
        self._gen += 1
        p = getattr(self, "_player", None)
        if p is not None:
            p.stop()

    def _play(self, audio, gen):
        if gen != self._gen:
            return False
        p = StreamPlayer(TTS_RATE)
        self._player = p
        if gen != self._gen:
            return False
        return p.play_pcm(audio)

    def speak(self, text, key, voice="Kore", on_start=None, on_fail=None, on_rest_fail=None):
        """on_start(seconds) when audio begins; on_fail() if Gemini couldn't speak (use the Windows voice).
        The first sentence is made and played on its own, so talking starts sooner. If only the rest fails,
        on_rest_fail(rest_text) lets another voice finish the sentence instead of going silent."""
        self.stop()
        gen = self._gen
        first, rest = _split_first(text)
        parts = {}

        def make(name, t):
            try:
                parts[name] = self._synth(t, key, voice)
            except Exception as e:
                parts[name] = e

        def work():
            try:
                t2 = None
                if rest:
                    t2 = threading.Thread(target=make, args=("rest", rest), daemon=True)
                    t2.start()
                make("first", first)
                pcm = parts.get("first")
                if isinstance(pcm, Exception) or not pcm:
                    raise pcm if isinstance(pcm, Exception) else RuntimeError("no audio")
                if gen != self._gen:
                    return
                audio = _smooth(pcm)
                self.started_at = time.time()
                self.last_words = self._word_times(first, len(audio) / TTS_RATE)
                if on_start:
                    on_start(len(audio) / TTS_RATE + len(rest) / 15.0)
                if not self._play(audio, gen) or not rest:
                    return
                t2.join(timeout=25)
                pcm2 = parts.get("rest")
                if gen != self._gen:
                    return
                if isinstance(pcm2, Exception) or not pcm2:
                    if on_rest_fail:
                        on_rest_fail(rest)  # finish in another voice rather than stopping mid-answer
                    return
                audio2 = _smooth(pcm2)
                if self.started_at:  # the rest starts now: its words follow on from here
                    self.last_words = self.last_words + self._word_times(
                        rest, len(audio2) / TTS_RATE, time.time() - self.started_at)
                self._play(audio2, gen)
            except Exception:
                if gen == self._gen and on_fail:
                    on_fail()

        threading.Thread(target=_track(work), daemon=True).start()

    def _synth(self, text, key, voice):
        import base64

        import httpx

        body = {
            "contents": [{"parts": [{"text": text}]}],
            "generationConfig": {
                "responseModalities": ["AUDIO"],
                "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": voice or "Kore"}}},
            },
        }
        import time as _time

        if _time.time() < getattr(self, "_quota_until", 0):
            raise RuntimeError("natural voice resting (free daily limit reached)")
        models = [self._model_ok] + [m for m in GEMINI_TTS_MODELS if m != self._model_ok] if self._model_ok \
            else list(GEMINI_TTS_MODELS)
        last = None
        n429 = 0
        for model in models:
            try:
                import net

                r = net.post(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                             headers={"x-goog-api-key": key}, json=body, timeout=httpx.Timeout(20, connect=8))
            except httpx.TimeoutException as e:
                last = e
                continue
            if r.status_code != 200:
                last = RuntimeError(f"{r.status_code} {r.text[:200]}")
                n429 += r.status_code == 429
                if n429 >= 2:  # out of free quota: use the other voice for a while (no waiting through every model)
                    self._quota_until = _time.time() + 15 * 60
                    break
                continue
            parts = (((r.json().get("candidates") or [{}])[0].get("content") or {}).get("parts") or [])
            for p in parts:
                data = (p.get("inlineData") or p.get("inline_data") or {}).get("data")
                if data:
                    self._model_ok = model
                    _bump("voice")
                    return base64.b64decode(data)
            last = RuntimeError("no audio in reply")
        raise last or RuntimeError("TTS failed")


# ---------------- is something else playing sound? (YouTube, music, a call...) ----------------
_METER = None


def _meter():
    global _METER
    if _METER is not None:
        return _METER
    from ctypes import POINTER, c_float, c_uint, c_void_p

    import comtypes
    from comtypes import COMMETHOD, GUID, HRESULT, IUnknown

    class IAudioMeterInformation(IUnknown):
        _iid_ = GUID("{C02216F6-8C67-4B5B-9D00-D008E73E0064}")
        _methods_ = [COMMETHOD([], HRESULT, "GetPeakValue", (["out"], POINTER(c_float), "pfPeak"))]

    class IMMDevice(IUnknown):
        _iid_ = GUID("{D666063F-1587-4E43-81F1-B948E807363F}")
        _methods_ = [COMMETHOD([], HRESULT, "Activate", (["in"], POINTER(GUID), "iid"), (["in"], c_uint, "ctx"),
                               (["in"], c_void_p, "params"), (["out"], POINTER(POINTER(IUnknown)), "out"))]

    class IMMDeviceEnumerator(IUnknown):
        _iid_ = GUID("{A95664D2-9614-4F35-A746-DE8DB63617E6}")
        _methods_ = [COMMETHOD([], HRESULT, "EnumAudioEndpoints", (["in"], c_uint, "flow"), (["in"], c_uint, "mask"),
                               (["out"], POINTER(POINTER(IUnknown)), "out")),
                     COMMETHOD([], HRESULT, "GetDefaultAudioEndpoint", (["in"], c_uint, "flow"),
                               (["in"], c_uint, "role"), (["out"], POINTER(POINTER(IMMDevice)), "out"))]

    try:
        comtypes.CoInitialize()
    except Exception:  # noqa: BLE001
        pass
    en = comtypes.CoCreateInstance(GUID("{BCDE0395-E52F-467C-8E3D-C4579291692E}"), IMMDeviceEnumerator,
                                   comtypes.CLSCTX_ALL)
    dev = en.GetDefaultAudioEndpoint(0, 1)  # speakers, "multimedia"
    _METER = dev.Activate(IAudioMeterInformation._iid_, comtypes.CLSCTX_ALL, None).QueryInterface(
        IAudioMeterInformation)
    return _METER


def other_audio_playing(threshold=0.01):
    """True when the speakers are playing something (and Tin itself isn't talking) - e.g. a YouTube video.
    Used so Tin never opens the mic by itself while a video plays. Any problem -> False (never blocks you)."""
    try:
        if talking():
            return False
        m = _meter()
        return max(m.GetPeakValue() for _ in range(3)) > threshold
    except Exception:  # noqa: BLE001
        return False
