"""Real pictures for Tin's drawings: illustrations, 3D-style models, sketches - made by an image AI in a few seconds.

generate(settings, prompt, style) -> PIL image
  1. Gemini's image model (with your Gemini key), if your key has one
  2. otherwise a free image service (no key; about one picture every 45 seconds)
locate(settings, img, parts) -> {part: (x, y)} where each named part is in the picture (0..1), so labels and arrows
  point at the right place.
cutout(img) -> the picture with its white background removed (for stickers on the screen).
Pictures are cached on disk, so the same drawing again is instant.
"""
import base64
import hashlib
import io
import json
import os
import re
import threading
import time
import urllib.parse

STYLES = {
    "3d": "3D render, glossy clay and plastic materials, soft studio lighting, three-quarter view, one object centered, "
          "plain pure white background, no text, no shadow clutter",
    "illustration": "clean flat vector illustration, bright friendly colours, clear shapes, textbook style, "
                    "plain pure white background, no text",
    "sketch": "simple clean black ink line drawing, hand-drawn style, no shading, plain white background, no text",
    "diagram": "clear educational diagram illustration, labelled parts are visible but NO text or letters, flat colours, "
               "plain white background",
    "photo": "realistic photo, sharp, well lit, plain white background, no text",
    "sticker": "cute flat cartoon sticker, bold shapes, thick white outline around it, plain pure white background, "
               "no text, centered",
}
_lock = threading.Lock()
_gemini_models = None
_gemini_rest_until = 0.0
_free_last = 0.0


def _cache_dir():
    d = os.path.join(os.environ.get("APPDATA") or os.path.expanduser("~"), "NixBuddy", "pictures")
    os.makedirs(d, exist_ok=True)
    return d


def _cache_path(prompt, style):
    h = hashlib.sha1(f"{style}|{prompt.strip().lower()}".encode("utf-8")).hexdigest()[:20]
    return os.path.join(_cache_dir(), h + ".png")


def full_prompt(prompt, style):
    return f"{prompt.strip().rstrip('.')}. {STYLES.get(style, STYLES['illustration'])}"


# ---------------- 1. Gemini image models ----------------
def _gemini_image_models(key):
    global _gemini_models
    if _gemini_models is not None:
        return _gemini_models
    import httpx

    found = []
    try:
        r = httpx.get("https://generativelanguage.googleapis.com/v1beta/models", params={"pageSize": 200},
                      headers={"x-goog-api-key": key}, timeout=10)
        for m in (r.json().get("models") or []):
            name = m.get("name", "").split("/")[-1]
            if "image" in name and "generateContent" in (m.get("supportedGenerationMethods") or []) \
                    and not re.search(r"imagen|edit|tts|live", name):
                found.append(name)
    except Exception:  # noqa: BLE001
        pass
    # fastest first: flash, then the rest
    found.sort(key=lambda n: (("flash" not in n), ("preview" in n), n))
    _gemini_models = found[:3]
    return _gemini_models


def _gemini(key, text):
    global _gemini_rest_until
    import httpx

    if time.time() < _gemini_rest_until:
        return None
    for model in _gemini_image_models(key):
        for modal in (["IMAGE"], ["TEXT", "IMAGE"]):
            body = {"contents": [{"parts": [{"text": text}]}], "generationConfig": {"responseModalities": modal}}
            try:
                r = httpx.post(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                               headers={"x-goog-api-key": key}, json=body, timeout=httpx.Timeout(40, connect=8))
            except httpx.HTTPError:
                break
            if r.status_code == 400 and modal == ["IMAGE"]:
                continue  # this model wants TEXT+IMAGE
            if r.status_code in (429, 403):
                _gemini_rest_until = time.time() + 15 * 60  # out of free pictures for now: use the free service
                return None
            if r.status_code != 200:
                break
            for p in (((r.json().get("candidates") or [{}])[0].get("content") or {}).get("parts") or []):
                data = (p.get("inlineData") or p.get("inline_data") or {}).get("data")
                if data:
                    from PIL import Image

                    return Image.open(io.BytesIO(base64.b64decode(data))).convert("RGB")
            break
    return None


# ---------------- 2. the free service ----------------
def _free(text, w, h, seed):
    global _free_last
    import httpx
    from PIL import Image

    wait = 46 - (time.time() - _free_last)
    if wait > 0:
        if wait > 25:
            raise RuntimeError(f"the free picture service allows one picture every 45 s - try again in {int(wait)} s")
        time.sleep(wait)
    _free_last = time.time()
    url = ("https://image.pollinations.ai/prompt/" + urllib.parse.quote(text[:900]) +
           f"?width={w}&height={h}&nologo=true&seed={seed}&model=flux")
    r = httpx.get(url, timeout=httpx.Timeout(45, connect=8), follow_redirects=True)
    if r.status_code != 200 or not r.headers.get("content-type", "").startswith("image"):
        raise RuntimeError(f"the picture service said {r.status_code}")
    return Image.open(io.BytesIO(r.content)).convert("RGB")


def generate(settings, prompt, style="illustration", size=(768, 768)):
    """A picture for this prompt (cached). Raises RuntimeError with a friendly reason if it can't."""
    from PIL import Image

    p = _cache_path(prompt, style)
    if os.path.exists(p):
        try:
            return Image.open(p).convert("RGB")
        except Exception:  # noqa: BLE001
            pass
    text = full_prompt(prompt, style)
    img = None
    key = settings.key_for("gemini") if settings else None
    if key:
        try:
            img = _gemini(key, text)
        except Exception:  # noqa: BLE001
            img = None
    if img is None:
        seed = int(hashlib.md5(text.encode()).hexdigest()[:6], 16)
        img = _free(text, size[0], size[1], seed)
    try:
        img.save(p)
    except Exception:  # noqa: BLE001
        pass
    return img


# ---------------- where are the parts? (for labels and arrows) ----------------
def locate(settings, img, parts):
    """{part: (x, y)} in 0..1 picture coordinates, found by looking at the picture. {} if it can't."""
    import httpx

    key = settings.key_for("gemini") if settings else None
    if not key or not parts:
        return {}
    im = img.copy()
    im.thumbnail((768, 768))
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=85)
    ask = ("Find these parts in the picture: " + "; ".join(parts[:8]) + ". For each, give the point that best shows it "
           "(its middle). Reply ONLY with JSON like {\"part name\": [x, y]} where x and y go from 0 to 1000 "
           "(0,0 = top-left). Skip parts that aren't visible.")
    body = {"contents": [{"parts": [{"inline_data": {"mime_type": "image/jpeg",
                                                     "data": base64.b64encode(buf.getvalue()).decode("ascii")}},
                                    {"text": ask}]}],
            "generationConfig": {"temperature": 0, "maxOutputTokens": 600, "responseMimeType": "application/json"}}
    models = [m for m in dict.fromkeys([settings.model_for("gemini"), "gemini-3.8-flash", "gemini-3.5-flash",
                                        "gemini-2.5-flash"]) if m]
    for m in models[:2]:
        try:
            r = httpx.post(f"https://generativelanguage.googleapis.com/v1beta/models/{m}:generateContent",
                           headers={"x-goog-api-key": key}, json=body, timeout=httpx.Timeout(20, connect=6))
            if r.status_code != 200:
                continue
            ps = (((r.json().get("candidates") or [{}])[0].get("content") or {}).get("parts") or [])
            txt = "".join(p.get("text", "") for p in ps if not p.get("thought"))
            mm = re.search(r"\{.*\}", txt, re.S)
            data = json.loads(mm.group()) if mm else {}
            out = {}
            for k, v in data.items():
                if isinstance(v, (list, tuple)) and len(v) >= 2:
                    out[k] = (max(0.0, min(1.0, float(v[0]) / 1000)), max(0.0, min(1.0, float(v[1]) / 1000)))
            return out
        except Exception:  # noqa: BLE001
            continue
    return {}


# ---------------- cut-outs ----------------
def cutout(img, tol=28):
    """Remove the plain white background (flood-filled from the edges, so white INSIDE the drawing stays)."""
    from PIL import Image, ImageDraw, ImageFilter

    full = img.convert("RGB")
    W0, H0 = full.size
    im = full.copy()
    im.thumbnail((256, 256))  # find the background on a small copy (fast), then scale the mask back up
    w, h = im.size
    mask = Image.new("L", (w + 2, h + 2), 0)
    big = Image.new("RGB", (w + 2, h + 2), (255, 255, 255))
    big.paste(im, (1, 1))
    ImageDraw.floodfill(big, (0, 0), (255, 0, 255), thresh=tol)  # magenta = background
    try:
        import numpy as np

        a = np.asarray(big)
        bg = (a[:, :, 0] == 255) & (a[:, :, 1] == 0) & (a[:, :, 2] == 255)
        mask = Image.fromarray(np.where(bg, 0, 255).astype("uint8"), "L")
    except Exception:  # noqa: BLE001
        px = big.load()
        mp = mask.load()
        for y in range(h + 2):
            for x in range(w + 2):
                if px[x, y] != (255, 0, 255):
                    mp[x, y] = 255
    mask = mask.crop((1, 1, w + 1, h + 1)).resize((W0, H0), Image.BILINEAR).filter(ImageFilter.GaussianBlur(1.2))
    out = full.convert("RGBA")
    out.putalpha(mask)
    bbox = mask.point(lambda v: 255 if v > 30 else 0).getbbox()
    return out.crop(bbox) if bbox else out
